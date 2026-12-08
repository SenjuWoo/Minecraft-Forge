"""Optional AI MCP tools, pinned and provisioned on explicit request.

Two stdio servers that fill the two gaps the CLI cannot: editing Blockbench
``.bbmodel`` files directly (bones, cubes, textures, keyframes, validation,
renders, Bedrock/Java exports) and looking Minecraft/loader source and
mappings up across versions. Nothing here is vendored into the toolkit
package (the Blockbench server is GPL-3.0; this toolkit is MIT) and nothing
is registered with any AI client: ``ai-tools --install`` clones the pinned
commit into the per-user ai-tools root (``workbench.ai_tools_root``), builds
it there, probes it over MCP stdio, and reports the exact server command for
the client to register. Like ``setup-java``, provisioning is the only network
operation and it never edits global PATH or another app's config.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .workbench import ai_tools_root, guard_output

PROVENANCE_FILE = "MCFORGE-AI-TOOL.json"

TOOLS = {
    "blockbench-headless": {
        "title": "Blockbench headless MCP (.bbmodel create/edit/animate/validate/render/export)",
        "upstream": "https://github.com/jasonjgardner/blockbench-mcp-plugin",
        "commit": "97a8a80d3a37bf95c5e136d93d2c7da399fff753",
        "version": "1.10.1+97a8a80",
        "license": "GPL-3.0-or-later (external; never vendored into this MIT toolkit)",
        "entry": "bin/blockbench-mcp-headless.mjs",
        "server_name": "blockbench-mcp-headless",
        "node_major": None,  # any Node; Bun comes from the tool's own npm dependency
        "build": (("npm", "install", "--no-audit", "--no-fund"),),
        "needs_root": True,
        "notes": "Edits .bbmodel files on disk with no Blockbench app; --root confines it to one project folder "
                 "(the registration below passes {project}). Several agents can run at once; pass the revision a "
                 "read returned as expected_revision so parallel edits are refused instead of overwritten. The live "
                 "Blockbench desktop plugin ships with the same upstream release if the desktop app is installed.",
    },
    "minecraft-modding": {
        "title": "Minecraft modding MCP (source/mapping lookup, jar inspect, mixin/access validation, version diff, NBT)",
        "upstream": "https://github.com/adhi-jp/minecraft-modding-mcp",
        "commit": "5d0a135fee7f978a922f68da10cf5c4f6ff1b9ba",
        "version": "9.0.0-rc.2",
        "license": "MIT (external; never vendored into this toolkit)",
        "entry": "dist/cli.js",
        "server_name": "@adhisang/minecraft-modding-mcp",
        "node_major": 22,
        "build": (("npm", "install", "--no-audit", "--no-fund"), ("npm", "run", "build")),
        "needs_root": False,
        "notes": "Complements `sources` (which reads a project's prepared artifacts): this server keeps its own "
                 "source cache and answers mapping translation, class/version diffs and mixin-target checks. "
                 "Pinned at an RC commit: recheck before bumping the pin.",
    },
}


def _wrap(command: list[str]) -> list[str]:
    # Windows .cmd/.bat shims cannot be started directly; go through cmd /c.
    if os.name == "nt" and command and command[0].lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", *command]
    return command


def _run(command: list[str], cwd: Path, timeout: int = 1200) -> tuple[int, str]:
    resolved = shutil.which(command[0]) or command[0]
    try:
        done = subprocess.run(_wrap([resolved, *command[1:]]), cwd=str(cwd), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except OSError as error:
        raise ValueError(f"could not start {' '.join(command)}: {error}") from error
    return done.returncode, (done.stdout or "")[-4000:]


def node_info() -> dict:
    path = shutil.which("node")
    major = None
    if path:
        try:
            out = subprocess.run([path, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
            text = (out.stdout or "").strip().lstrip("v")
            major = int(text.split(".")[0]) if text else None
        except (OSError, ValueError, subprocess.SubprocessError):
            major = None
    return {"path": path, "major": major}


def _installed_commit(folder: Path) -> str | None:
    try:
        data = json.loads((folder / PROVENANCE_FILE).read_text(encoding="utf-8"))
        return data.get("commit")
    except (OSError, ValueError):
        return None


def _entry_ok(spec: dict, folder: Path) -> bool:
    return (folder / spec["entry"]).is_file()


def tool_status(tool_id: str, node: dict | None = None) -> dict:
    spec = TOOLS[tool_id]
    folder = ai_tools_root() / tool_id
    entry = folder / spec["entry"]
    node = node or node_info()
    need = spec["node_major"]
    node_ok = node["path"] is not None and (need is None or (node["major"] or 0) >= need)
    committed = _installed_commit(folder)
    installed = _entry_ok(spec, folder)
    args = [spec["entry"]]
    if spec["needs_root"]:
        args += ["--root", "{project}"]
    server_args = [str(entry), *(["--root", "{project}"] if spec["needs_root"] else [])]
    return {
        "id": tool_id,
        "title": spec["title"],
        "upstream": spec["upstream"],
        "version": spec["version"],
        "commit": spec["commit"],
        "license": spec["license"],
        "installed": installed,
        "installed_commit": committed,
        "pin_current": installed and committed == spec["commit"],
        "path": str(folder) if folder.exists() else None,
        "entrypoint": str(entry) if installed else None,
        "node": {"path": node["path"], "major": node["major"],
                 "need_major": need, "ok": node_ok},
        "server": {"command": node["path"] or "node", "args": server_args,
                   "name": spec["server_name"]},
        "mcp_config": {spec["server_name"]: {"command": node["path"] or "node", "args": server_args}},
        "install": f"ai-tools {tool_id} --install",
        "notes": spec["notes"],
    }


def status(name: str | None = None) -> dict:
    node = node_info()
    ids = [name] if name and name != "all" else list(TOOLS)
    return {"root": str(ai_tools_root()), "tools": [tool_status(t, node) for t in ids]}


def installed_entrypoints() -> dict:
    """Doctor's light view: id (underscored) -> installed entrypoint or None. Never raises."""
    found = {}
    for tool_id, spec in TOOLS.items():
        folder = ai_tools_root() / tool_id
        found[tool_id.replace("-", "_")] = str(folder / spec["entry"]) if _entry_ok(spec, folder) else None
    return found


def _probe(entry: Path, needs_root: bool, expect_name: str) -> dict:
    """One real MCP stdio round trip (initialize + tools/list) against the built server."""
    node = shutil.which("node")
    if not node:
        raise ValueError("node is not on PATH; the MCP servers run on Node")
    args = [node, str(entry)]
    scratch = None
    if needs_root:
        scratch = tempfile.TemporaryDirectory(prefix="mcforge-bbroot-")
        args += ["--root", scratch.name]
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", bufsize=1)
    try:
        lines: queue.Queue = queue.Queue()

        def drain(stream):
            for line in stream:
                lines.put(line)

        threading.Thread(target=drain, args=(proc.stdout,), daemon=True).start()
        threading.Thread(target=drain, args=(proc.stderr,), daemon=True).start()

        def send(obj):
            assert proc.stdin is not None
            proc.stdin.write(json.dumps(obj) + "\n")
            proc.stdin.flush()

        def recv(want, timeout=180):
            deadline = time.time() + timeout
            tail = []
            while time.time() < deadline:
                try:
                    line = lines.get(timeout=max(1.0, deadline - time.time()))
                except queue.Empty:
                    break
                tail.append(line[-500:])
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if message.get("id") == want:
                    return message
            raise ValueError(f"MCP probe got no reply (id {want}); server output tail: {''.join(tail[-5:])[-1200:]}")

        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "minecraft-forge ai-tools", "version": "1"}}})
        init = recv(1)
        info = (init.get("result") or {}).get("serverInfo") or {}
        if expect_name not in str(info.get("name", "")):
            raise ValueError(f"MCP probe: unexpected server {info!r} (expected {expect_name!r})")
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        listing = recv(2)
        tools = (listing.get("result") or {}).get("tools") or []
        return {"server": info.get("name"), "version": info.get("version"),
                "tools": len(tools), "tool_names": [t.get("name") for t in tools][:40]}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.SubprocessError:
            proc.kill()
        if scratch:
            scratch.cleanup()


def _preflight(spec: dict, tool_id: str) -> dict:
    node = node_info()
    checks = {"git": shutil.which("git"), "node": node["path"], "npm": shutil.which("npm")}
    missing = [key for key, value in checks.items() if not value]
    if missing:
        raise ValueError(f"ai-tools {tool_id} --install needs {', '.join(missing)} on PATH; missing: {', '.join(missing)}")
    need = spec["node_major"]
    if need and (node["major"] or 0) < need:
        raise ValueError(f"ai-tools {tool_id} needs Node >= {need}; found {node['major']}")
    return checks


def _remove_tree(path: Path):
    """Delete a folder that may hold read-only files (git objects on Windows)."""
    import stat
    import sys

    def writable(function, target, _error):
        os.chmod(target, stat.S_IWRITE)
        function(target)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=writable)
    else:
        shutil.rmtree(path, onerror=writable)


def _prune_asides(root: Path, tool_id: str, keep: Path) -> list[str]:
    """One rollback is kept: the copy just moved aside. Older set-aside copies of this tool are removed."""
    removed = []
    for old in sorted(root.glob(f"{tool_id}.bak-*")):
        if old != keep and old.is_dir():
            _remove_tree(old)
            removed.append(str(old))
    return removed


def install_one(tool_id: str, force: bool = False) -> dict:
    spec = TOOLS[tool_id]
    checks = _preflight(spec, tool_id)
    root = ai_tools_root()
    target = root / tool_id
    guard_output(target)
    if target.exists() and not force:
        raise ValueError(f"{target} already exists; inspect it, or pass --force to move it aside and reinstall the pin")
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{tool_id}-", dir=root) as scratch:
        stage = Path(scratch) / "tool"
        code, tail = _run(["git", "clone", "--quiet", spec["upstream"], str(stage)], root, timeout=600)
        if code != 0:
            raise ValueError(f"clone of {spec['upstream']} failed:\n{tail}")
        code, tail = _run(["git", "checkout", "--quiet", spec["commit"]], stage, timeout=300)
        if code != 0:
            raise ValueError(f"checkout of pinned commit {spec['commit'][:12]} failed:\n{tail}")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(stage),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout.strip()
        if head != spec["commit"]:
            raise ValueError(f"checkout resolved to {head or 'nothing'}, expected the pin {spec['commit']}")
        for step in spec["build"]:
            code, tail = _run(list(step), stage)
            if code != 0:
                raise ValueError(f"{' '.join(step)} failed for {tool_id}:\n{tail}")
        entry = stage / spec["entry"]
        if not entry.is_file():
            raise ValueError(f"{tool_id} built without its entrypoint {spec['entry']}")
        probe = _probe(entry, spec["needs_root"], spec["server_name"])
        (stage / PROVENANCE_FILE).write_text(json.dumps({
            "id": tool_id, "upstream": spec["upstream"], "commit": spec["commit"],
            "version": spec["version"], "license": spec["license"],
            "provisioned_by": "minecraft-forge ai-tools", "probe": probe}, indent=2) + "\n", encoding="utf-8")
        aside = None
        if target.exists():
            aside = root / f"{tool_id}.bak-{time.strftime('%Y%m%d%H%M%S')}"
            target.rename(aside)
        stage.rename(target)
    removed = _prune_asides(root, tool_id, aside) if aside else []
    row = tool_status(tool_id)
    row["probe"] = probe
    row["checks"] = checks
    if aside:
        row["moved_aside"] = str(aside)
    if removed:
        row["removed_older_backups"] = removed
    return row


def install(name: str | None = None, force: bool = False) -> dict:
    ids = [name] if name and name != "all" else list(TOOLS)
    return {"root": str(ai_tools_root()),
            "installed": [install_one(t, force=force) for t in ids],
            "next": "Register each server with your AI client (the mcp_config in `ai-tools` output), "
                    "or enable the bundle's game-minecraft profile for the project; then start a fresh chat there."}
