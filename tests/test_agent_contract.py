"""Agent contract: the checks every forge CLI and its MCP bridge must pass.

Shared shape across forges; only BASE (how to start this CLI) differs. Runs under
unittest and pytest, standard library only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ["-m", "mcforge"]
PYTHONPATH = ["."]
BRIDGE = ROOT / "forge_mcp.py"


def cli(*args: str, timeout: float = 180) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if PYTHONPATH:
        env["PYTHONPATH"] = os.pathsep.join([str(ROOT / p) for p in PYTHONPATH] + [env.get("PYTHONPATH", "")])
    return subprocess.run([sys.executable, *BASE, *args], cwd=ROOT, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)


class AgentContract(unittest.TestCase):
    def test_version_exits_zero(self):
        r = cli("--version")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"\d+\.\d+\.\d+")

    def test_capabilities_and_plan_accept_json(self):
        for args in (("capabilities", "--json"), ("plan", "make a new thing", "--json")):
            r = cli(*args)
            self.assertNotEqual(r.returncode, 2, f"{args}: usage error\n{r.stdout}\n{r.stderr}")
            json.loads(r.stdout[r.stdout.index("{") if "{" in r.stdout else 0:] or "null")

    def test_unknown_command_fails_with_usage(self):
        r = cli("no-such-command-xyz")
        self.assertNotEqual(r.returncode, 0)

    def test_json_usage_error_is_one_envelope_on_stdout(self):
        # AGENTS.md: under --json a usage error is one JSON envelope on stdout, stderr empty, exit 2, with the next call.
        for args, names in ((("no-such-command-xyz", "--json"), "plan"), (("add", "x", "widget", "y", "--json"), "add"),
                            (("verify", ".", "--bogus", "--json"), "verify")):
            with self.subTest(args=args):
                r = cli(*args)
                self.assertEqual((r.returncode, r.stderr), (2, ""), r.stdout)
                envelope = json.loads(r.stdout)
                self.assertEqual(len(r.stdout.strip().splitlines()), 1)
                for key in ("error", "fix", "next"):
                    self.assertTrue(envelope[key], key)
                self.assertIn(names, envelope["next"])
                self.assertNotEqual(envelope["next"].strip(), "minecraft-forge capabilities")

    def test_json_run_error_is_on_stdout_too(self):
        r = cli("guide", "no-such-guide", "--json")
        self.assertEqual((r.returncode, r.stderr), (2, ""))
        self.assertEqual(json.loads(r.stdout)["next"], "minecraft-forge guide list")

    def test_every_command_accepts_json(self):
        commands = json.loads(cli("capabilities", "--full").stdout)["commands"]
        missing = [name for name, command in commands.items() if "--json" not in {a["name"] for a in command["arguments"]}]
        self.assertEqual(missing, [])
        guide = json.loads(cli("guide", "workflow", "--json").stdout)
        self.assertEqual(guide["topic"], "workflow")
        self.assertIn("#", guide["text"])

    def test_listings_stay_under_8_kb(self):
        # AGENTS.md: listing commands are bounded by default; --full (or a narrower call) gives the rest.
        for args in (("capabilities",), ("doctor",), ("guide", "list"), ("libs",), ("targets",), ("ai-tools",),
                     ("plan", "a hostile cave mob with a custom model")):
            with self.subTest(args=args):
                r = cli(*args)
                self.assertIn(r.returncode, (0, 1), r.stdout + r.stderr)
                json.loads(r.stdout)
                self.assertLess(len(r.stdout.encode("utf-8")), 8192, f"{args}: {len(r.stdout.encode('utf-8'))} bytes")
        self.assertGreater(len(cli("capabilities", "--full").stdout), 8192)

    def test_captured_json_is_compact(self):
        r = cli("targets")
        self.assertEqual(len(r.stdout.strip().splitlines()), 1)
        json.loads(r.stdout)

    def test_help_and_version_start_nothing(self):
        for args in (("--help",), ("doctor", "--help"), ("self-test", "--help"), ("--version",)):
            r = cli(*args, timeout=30)
            self.assertEqual(r.returncode, 0, args)
            self.assertEqual(r.stderr, "", args)

    @unittest.skipUnless(BRIDGE.is_file(), "this forge ships its own MCP server")
    def test_mcp_bridge_stdio_handshake(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "x_capabilities", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "no/such"}]
        feed = "".join(json.dumps(m) + "\n" for m in msgs)
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT / x) for x in PYTHONPATH] + [os.environ.get("PYTHONPATH", "")]))
        r = subprocess.run([sys.executable, str(BRIDGE)], input=feed, capture_output=True, text=True,
                           encoding="utf-8", timeout=240, cwd=ROOT, env=env)
        replies = {m["id"]: m for m in map(json.loads, r.stdout.splitlines())}
        init = replies[1]["result"]
        self.assertEqual(init["protocolVersion"], "2025-06-18")
        tid = init["serverInfo"]["name"]
        names = [t["name"] for t in replies[2]["result"]["tools"]]
        for k in ("plan", "capabilities", "doctor", "run"):  # a richer server may add tools; these four are the contract
            self.assertIn(f"{tid}_{k}", names)
        self.assertIn("error", replies[3])  # wrong prefix is refused, not guessed
        self.assertEqual(replies[4]["error"]["code"], -32601)
        call = {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": f"{tid}_capabilities", "arguments": {}}}
        r = subprocess.run([sys.executable, str(BRIDGE)], input=json.dumps(call) + "\n", capture_output=True,
                           text=True, encoding="utf-8", timeout=240, cwd=ROOT, env=env)
        res = json.loads(r.stdout)["result"]
        self.assertFalse(res["isError"], res)
        self.assertTrue(res["structuredContent"]["commands"])


if __name__ == "__main__":
    unittest.main()
