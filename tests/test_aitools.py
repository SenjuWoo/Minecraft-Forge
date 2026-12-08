import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mcforge import aitools
from mcforge.__main__ import doctor, main
from mcforge.plan import plan


class AiToolsTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / "local" / "test-temp"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        patcher = patch.dict(os.environ, {"MCFORGE_AI_TOOLS_ROOT": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_install(self, tool_id, commit):
        spec = aitools.TOOLS[tool_id]
        folder = self.root / tool_id
        entry = folder / spec["entry"]
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text("// fake entrypoint\n", encoding="utf-8")
        (folder / aitools.PROVENANCE_FILE).write_text(
            json.dumps({"id": tool_id, "commit": commit}) + "\n", encoding="utf-8")
        return folder

    def test_pins_are_complete_and_external(self):
        for tool_id, spec in aitools.TOOLS.items():
            with self.subTest(tool=tool_id):
                self.assertEqual(len(spec["commit"]), 40)
                self.assertTrue(all(c in "0123456789abcdef" for c in spec["commit"]))
                self.assertTrue(spec["upstream"].startswith("https://github.com/"))
                self.assertTrue(spec["license"])
                self.assertTrue(spec["entry"].endswith((".mjs", ".js")))

    def test_status_without_installs_names_the_server_commands(self):
        result = aitools.status()
        self.assertEqual({row["id"] for row in result["tools"]},
                         {"blockbench-headless", "minecraft-modding"})
        for row in result["tools"]:
            with self.subTest(tool=row["id"]):
                self.assertFalse(row["installed"])
                self.assertFalse(row["pin_current"])
                self.assertIsNotNone(row["mcp_config"][row["server"]["name"]])
                self.assertIn("ai-tools " + row["id"] + " --install", row["install"])
        bb = next(r for r in result["tools"] if r["id"] == "blockbench-headless")
        self.assertEqual(bb["server"]["args"][-2:], ["--root", "{project}"])
        self.assertIsNone(bb["node"]["need_major"])
        modding = next(r for r in result["tools"] if r["id"] == "minecraft-modding")
        self.assertEqual(modding["node"]["need_major"], 22)
        self.assertNotIn("--root", modding["server"]["args"])

    def test_installed_detection_and_stale_pin(self):
        folder = self.fake_install("blockbench-headless", "0" * 40)
        row = aitools.tool_status("blockbench-headless")
        self.assertTrue(row["installed"])
        self.assertFalse(row["pin_current"])  # a provisioned older commit is stale, not current
        self.assertEqual(aitools.installed_entrypoints()["blockbench_headless"],
                         str(folder / aitools.TOOLS["blockbench-headless"]["entry"]))
        (folder / aitools.PROVENANCE_FILE).write_text(json.dumps(
            {"commit": aitools.TOOLS["blockbench-headless"]["commit"]}) + "\n", encoding="utf-8")
        self.assertTrue(aitools.tool_status("blockbench-headless")["pin_current"])
        self.assertIsNone(aitools.installed_entrypoints()["minecraft_modding"])

    def test_windows_cmd_shims_are_wrapped_and_launch_failures_named(self):
        if os.name == "nt":
            self.assertEqual(aitools._wrap(["C:/Program Files/nodejs/npm.cmd", "install"]),
                             ["cmd", "/c", "C:/Program Files/nodejs/npm.cmd", "install"])
        self.assertEqual(aitools._wrap(["git", "clone"]), ["git", "clone"])
        with self.assertRaisesRegex(ValueError, "could not start"):
            aitools._run(["mcforge-no-such-command-xyz"], self.root, timeout=30)

    def test_install_refuses_existing_folder_without_force(self):
        (self.root / "blockbench-headless").mkdir(parents=True)
        with patch.object(aitools, "_preflight", return_value={}):
            with self.assertRaisesRegex(ValueError, "already exists"):
                aitools.install_one("blockbench-headless")

    def test_plan_routes_mcp_requests_to_ai_tools(self):
        result = plan("set up blockbench mcp so the ai can animate my mob")
        labels = [step.get("route") for step in result["steps"] if isinstance(step, dict)]
        self.assertIn("AI MCP tools", labels)

    def test_cli_status_is_json(self):
        out = io.StringIO()
        import contextlib
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["ai-tools", "blockbench-headless"]), 0)
        data = json.loads(out.getvalue())
        self.assertEqual([row["id"] for row in data["tools"]], ["blockbench-headless"])

    def test_doctor_reports_ai_tool_entrypoints(self):
        self.fake_install("minecraft-modding", aitools.TOOLS["minecraft-modding"]["commit"])
        result = doctor()
        optional = result["optional_tools"]
        self.assertIn("blockbench_headless", optional)
        self.assertIsNone(optional["blockbench_headless"])
        self.assertTrue(str(optional["minecraft_modding"]).endswith("cli.js"))
        self.assertIn("ai-tools", result["mcp"])


class ChildOutputDecoding(unittest.TestCase):
    """npm/node print UTF-8; the console code page (cp1252 on Windows) cannot decode every byte of it."""

    def test_utf8_output_is_read_whatever_the_console_code_page(self):
        import sys
        script = "import sys; sys.stdout.buffer.write(bytes([0xC3, 0x81, 0x20, 0xE2, 0x9C, 0x93]))"  # "Á ✓"; 0x81 is undefined in cp1252
        with tempfile.TemporaryDirectory() as tmp:
            code, out = aitools._run([sys.executable, "-c", script], Path(tmp), timeout=60)
        self.assertEqual((code, out), (0, "Á ✓"))


if __name__ == "__main__":
    unittest.main()
