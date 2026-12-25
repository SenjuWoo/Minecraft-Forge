"""Optional AI MCP tools, pinned and provisioned on explicit request.

Three stdio servers that fill the gaps the CLI cannot: editing Blockbench
``.bbmodel`` files directly with no app (bones, cubes, textures, keyframes,
validation, renders, Bedrock/Java exports), driving the real Blockbench
desktop editor (texture painting, screenshots, reference matching, meshes,
GeckoLib projects, every Blockbench codec) and looking Minecraft/loader
source and mappings up across versions. Nothing here is vendored into the
toolkit package (both Blockbench servers are GPL-3.0; this toolkit is MIT) and
nothing is registered with any AI client: ``ai-tools --install`` fetches the
pin into the per-user ai-tools root (``workbench.ai_tools_root``) - a git
commit that is built there, or release assets checked against their sha256 -
probes it over MCP stdio, and reports the exact server command for the client
to register. Like ``setup-java``, provisioning runs on request only (the
blockbench-headless server itself fetches its render packages at the first
render, and a skill text when a client opens one) and it never edits global PATH or another app's config; the live
bridge's one outside write is Blockbench's own plugin list, done through Blockbench itself.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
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
        "commit": "ee06a2d6acd8022ee5560e2f2c3c1b5e0f108ae1",
        "version": "1.10.1+ee06a2d",
        "license": "GPL-3.0-only (external; never vendored into this MIT toolkit)",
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
        "commit": "6af02ad407c6171bd94ddb7f8a51d2a8f47045b8",
        "version": "9.0.0",
        "license": "MIT (external; never vendored into this toolkit)",
        "entry": "dist/cli.js",
        "server_name": "@adhisang/minecraft-modding-mcp",
        "node_major": 22,
        "build": (("npm", "install", "--no-audit", "--no-fund"), ("npm", "run", "build")),
        "needs_root": False,
        "notes": "Complements `sources` (which reads a project's prepared artifacts): this server keeps its own "
                 "source cache and answers mapping translation, class/version diffs and mixin-target checks. "
                 "Pinned at the 9.0.0 release commit.",
    },
    "blockbench-live": {
        "kind": "release",
        "title": "Blockbench live MCP bridge (drives the desktop editor: paint, screenshots, reference match, meshes, GeckoLib, every codec)",
        "upstream": "https://github.com/RenasDemirbas/BlockBenchMCP",
        "commit": "820d0efc2d964e12a1bd8955a6b6834ab3f1410b",
        "version": "1.11.2",
        "release": "https://github.com/RenasDemirbas/BlockBenchMCP/releases/download/v1.11.2/",
        "assets": {
            "mcp-server.js": "46c7ef6cfaa30525a4bff6448fc59d905dc0a6d69fc723bbca24e392cd489c7a",
            "blockbench_mcp.js": "c0a244eabd8edae18b867ea211b1605278f71615db7cc32faaec0f1fd2b39fcd",
            "LICENSE": "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986",
            "THIRD_PARTY_LICENSES.txt": "a9d638c5b8df4c828b2005345b8160a5785239d4dfb4dc1c83d8a764d668bde6",
        },
        "plugin": "blockbench_mcp.js",
        "plugin_id": "blockbench_mcp",
        "store_plugins": ("geckolib",),
        "license": "GPL-3.0-only (external; never vendored into this MIT toolkit)",
        "entry": "mcp-server.js",
        "server_name": "blockbench",
        "node_major": 22,  # the server runs on 18+; registering the plugin uses Node's global WebSocket
        "needs_root": False,
        "env": {"BB_HEADLESS": "1"},
        "notes": "Needs the Blockbench desktop app (installed by --install when absent, Windows) with the bridge plugin "
                 "registered (done by --install through Blockbench's own devtools, plus the GeckoLib format plugin). "
                 "BB_HEADLESS=1 starts Blockbench with its window hidden when a tool needs it, so no one has to open it. "
                 "Use it for what the file-level headless server cannot do: painting and baking textures, screenshots "
                 "and multi-view captures, silhouette match against a reference picture, meshes/armatures, glTF/OBJ/FBX, "
                 "Blockbench's own codecs and eval_code. Paths in its tools are absolute. Never edit the same .bbmodel "
                 "with both Blockbench servers at once: save from the live editor, then let headless tools read it.",
    },
    "spyglass": {
        "kind": "npm",
        "protocol": "lsp",
        "title": "Spyglass (data/resource pack validator and language server: mcfunction commands, pack JSON against vanilla schemas)",
        "upstream": "https://github.com/SpyglassMC/Spyglass",
        "commit": "npm:@spyglassmc/language-server@0.4.74",
        "version": "0.4.74",
        "packages": {"@spyglassmc/language-server": "0.4.74"},
        "license": "MIT (external; installed from npm, never vendored)",
        "entry": "node_modules/@spyglassmc/language-server/bin/server.js",
        "server_name": "spyglass",
        "node_major": 20,
        "needs_root": False,
        "notes": "Used by `packcheck PATH` (a pack, or a mod project's resources). The same install is a stdio language "
                 "server (`--stdio`) for editors. Vanilla data, registries and mcdoc schemas for the checked version are "
                 "fetched once from Spyglass's API and cached per user (spyglassmc cache folder); later checks run offline.",
    },
}

# The Blockbench desktop app the live bridge drives. Official release, digest from the release's asset record.
BLOCKBENCH_APP = {
    "version": "5.2.4",
    "upstream": "https://github.com/JannisX11/blockbench",
    "license": "GPL-3.0 (external application)",
    "windows_installer": "https://github.com/JannisX11/blockbench/releases/download/v5.2.4/Blockbench_x64_5.2.4.exe",
    "windows_sha256": "b4b33778defb2062d491b028f4502f44db02aaf80ef3b9892c1cb09358350728",
    "min_version": (5, 1),  # the bridge needs 5.1.4+, 5.2 for its newest tools
}

# Registers a Blockbench plugin file (and store plugins) through Blockbench's devtools protocol, exactly what
# File > Plugins > Load Plugin from File does minus the confirm dialog. Written to a temp file at setup time.
_CDP_SETUP = r"""
const [port, pluginPath, storeList] = process.argv.slice(2);
const store = storeList ? storeList.split(',').filter(Boolean) : [];
const sleep = ms => new Promise(r => setTimeout(r, ms));
let page = null;
for (let i = 0; i < 240 && !page; i++) {
  try { page = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(t => t.type === 'page'); } catch {}
  if (!page) await sleep(500);
}
if (!page) { console.log(JSON.stringify({ ok: false, error: 'Blockbench exposed no page on the devtools port' })); process.exit(2); }
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = () => rej(new Error('devtools websocket failed')); });
let next = 0; const waiting = new Map();
ws.onmessage = ev => { const m = JSON.parse(ev.data); const done = waiting.get(m.id); if (done) { waiting.delete(m.id); done(m); } };
const evaluate = expression => new Promise(r => { const id = ++next; waiting.set(id, r); ws.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: { expression, awaitPromise: true, returnByValue: true } })); });
for (let i = 0; i < 240; i++) {
  const r = await evaluate("typeof Plugins !== 'undefined' && typeof Plugin !== 'undefined' && Array.isArray(Plugins.installed)");
  if (r.result?.result?.value) break; await sleep(500);
}
const body = `(async () => {
  const pluginPath = ${JSON.stringify(pluginPath)}; const store = ${JSON.stringify(store)}; const out = { store: {} };
  let own = Plugins.installed.find(p => p.source === 'file' && p.path === pluginPath);
  if (!own) { const plugin = new Plugin(); await plugin.loadFromFile({ path: pluginPath, name: pluginPath, content: '' }, false); }
  for (const id of store) {
    let entry = null;
    for (let i = 0; i < 60 && !(entry = Plugins.all.find(p => p.id === id)); i++) await new Promise(r => setTimeout(r, 500));
    if (!entry) { out.store[id] = 'not in the plugin store (offline?)'; continue; }
    if (!entry.installed) await entry.download(false);
    out.store[id] = entry.installed ? 'installed ' + entry.version : 'download failed';
  }
  await new Promise(r => setTimeout(r, 3000));
  out.blockbench = Blockbench.version;
  out.installed = Plugins.installed.map(p => ({ id: p.id, source: p.source, path: p.path || null }));
  out.formats = Object.keys(Formats);
  return out;
})()`;
const r = await evaluate(body);
const value = r.result?.result?.value;
console.log(JSON.stringify(value ? { ok: true, ...value } : { ok: false, error: JSON.stringify(r.result?.exceptionDetails || r).slice(0, 1500) }));
ws.close();
"""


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
    server_args = [str(entry), *(["--root", "{project}"] if spec["needs_root"] else [])]
    env = dict(spec.get("env") or {})
    app = None
    if spec.get("plugin"):
        app = blockbench_app()
        if app["path"] and not app["default_location"]:
            env["BB_EXECUTABLE"] = app["path"]  # the bridge only looks in the per-user default location by itself
    if spec.get("protocol") == "lsp":
        server_args = [str(entry), "--stdio"]
    server = {"command": node["path"] or "node", "args": server_args}
    if env:
        server["env"] = env
    row = {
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
        "server": {**server, "name": spec["server_name"]},
        "protocol": spec.get("protocol", "mcp"),
        "mcp_config": {spec["server_name"]: server} if spec.get("protocol", "mcp") == "mcp" else None,
        "install": f"ai-tools {tool_id} --install",
        "notes": spec["notes"],
    }
    if app is not None:
        row["app"] = app
    return row


def _app_candidates() -> list[Path]:
    paths = []
    override = os.environ.get("MCFORGE_BLOCKBENCH_EXE")
    if override:
        paths.append(Path(override))
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            paths.append(Path(local) / "Programs" / "Blockbench" / "Blockbench.exe")
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                paths.append(Path(base) / "Blockbench" / "Blockbench.exe")
    elif sys.platform == "darwin":
        paths.append(Path("/Applications/Blockbench.app/Contents/MacOS/Blockbench"))
    found = shutil.which("blockbench")
    if found:
        paths.append(Path(found))
    return paths


def _default_app_path() -> Path | None:
    """Where the bridge looks when BB_EXECUTABLE is unset (its headless.ts)."""
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        return Path(local) / "Programs" / "Blockbench" / "Blockbench.exe" if local else None
    return None


def _app_version(path: Path) -> str | None:
    """Windows: the executable's own ProductVersion (e.g. 5.2.4.0); elsewhere unknown (None)."""
    if os.name == "nt":
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                  "(Get-Item -LiteralPath '" + str(path).replace("'", "''") + "').VersionInfo.ProductVersion"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            text = (out.stdout or "").strip()
            return text or None
        except (OSError, subprocess.SubprocessError):
            return None
    return None


def blockbench_app(read_version: bool = False) -> dict:
    """The Blockbench desktop app the live bridge needs: first existing candidate, never installed here."""
    for candidate in _app_candidates():
        if candidate.is_file():
            default = _default_app_path()
            result = {"path": str(candidate), "default_location": bool(default and candidate == default),
                      "pinned_version": BLOCKBENCH_APP["version"]}
            if read_version:
                result["version"] = _app_version(candidate)
            return result
    return {"path": None, "default_location": False, "pinned_version": BLOCKBENCH_APP["version"],
            "install": "ai-tools blockbench-live --install (Windows: official installer, per user)"
                       if os.name == "nt" else f"install Blockbench {BLOCKBENCH_APP['version']}+ from {BLOCKBENCH_APP['upstream']}/releases"}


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
    found["blockbench_app"] = blockbench_app()["path"]
    return found


def _probe(entry: Path, needs_root: bool, expect_name: str, env: dict | None = None,
           call: tuple[str, dict] | None = None, call_timeout: int = 180) -> dict:
    """One real MCP stdio round trip (initialize + tools/list) against the built server; with `call`, also one
    tools/call whose text result is returned (a live bridge must prove its app connected, not only list tools)."""
    node = shutil.which("node")
    if not node:
        raise ValueError("node is not on PATH; the MCP servers run on Node")
    args = [node, str(entry)]
    scratch = None
    if needs_root:
        scratch = tempfile.TemporaryDirectory(prefix="mcforge-bbroot-")
        args += ["--root", scratch.name]
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", bufsize=1,
                            env={**os.environ, **(env or {})})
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
        result = {"server": info.get("name"), "version": info.get("version"),
                  "tools": len(tools), "tool_names": [t.get("name") for t in tools][:40]}
        if call:
            send({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": call[0], "arguments": call[1]}})
            reply = (recv(3, timeout=call_timeout).get("result") or {})
            text = "".join(part.get("text", "") for part in reply.get("content") or [] if part.get("type") == "text")
            result["call"] = {"tool": call[0], "is_error": bool(reply.get("isError")), "text": text[:4000]}
        return result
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
    if spec.get("kind") == "release":
        checks = {"node": node["path"]}
    elif spec.get("kind") == "npm":
        checks = {"node": node["path"], "npm": shutil.which("npm")}
    else:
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


def _download(url: str, target: Path, sha256: str, timeout: int = 600) -> dict:
    """Stream one HTTPS download to `target`, refusing it unless its sha256 matches the pin."""
    import hashlib
    import urllib.request
    if not url.startswith("https://"):
        raise ValueError(f"refusing a non-HTTPS download: {url}")
    digest = hashlib.sha256()
    size = 0
    request = urllib.request.Request(url, headers={"User-Agent": "minecraft-forge-ai-tools"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response, open(target, "wb") as handle:
            while True:
                block = response.read(1 << 20)
                if not block:
                    break
                digest.update(block)
                handle.write(block)
                size += len(block)
    except OSError as error:
        raise ValueError(f"download of {url} failed: {error}") from error
    if digest.hexdigest() != sha256:
        target.unlink(missing_ok=True)
        raise ValueError(f"{url} has sha256 {digest.hexdigest()}, expected the pin {sha256}; nothing was installed")
    return {"url": url, "bytes": size, "sha256": sha256}


def _blockbench_pids() -> list[int]:
    """Running Blockbench processes (every Electron process of it), [] when none or when the list cannot be read."""
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Blockbench.exe", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30).stdout
            return [int(line.split('","')[1]) for line in out.splitlines() if line.lower().startswith('"blockbench.exe"')]
        # Exact process name: a full-command-line match (-f) would also hit this installer and the bridge's node
        # process, whose arguments contain "blockbench-live".
        out = subprocess.run(["pgrep", "-ix", "blockbench"], capture_output=True, text=True, timeout=30).stdout
        return [int(pid) for pid in out.split()]
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return []


def _close_blockbench(timeout: float = 30.0) -> str:
    """Close Blockbench the way its window close does, so it flushes its plugin list to disk; force only as a last resort
    (a forced kill can lose a store plugin installed in that session)."""
    if not _blockbench_pids():
        return "not running"
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/IM", "Blockbench.exe"], capture_output=True, timeout=30)
        else:
            subprocess.run(["pkill", "-TERM", "-ix", "blockbench"], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _blockbench_pids():
            return "closed"
        time.sleep(0.5)
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/IM", "Blockbench.exe"], capture_output=True, timeout=30)
        else:
            subprocess.run(["pkill", "-KILL", "-ix", "blockbench"], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass
    return "forced"


def install_blockbench_app() -> dict:
    """Use an installed Blockbench, or install the pinned official release per user (Windows: silent NSIS, no admin)."""
    app = blockbench_app(read_version=True)
    if app["path"]:
        version = app.get("version") or ""
        try:
            parts = tuple(int(x) for x in version.split(".")[:2])
        except ValueError:
            parts = ()
        if parts and parts < BLOCKBENCH_APP["min_version"]:
            raise ValueError(f"Blockbench {version} at {app['path']} is older than the bridge needs "
                             f"({'.'.join(map(str, BLOCKBENCH_APP['min_version']))}+); update it, then rerun")
        app["action"] = "found"
        return app
    if os.name != "nt":
        raise ValueError(f"Blockbench desktop is not installed; install {BLOCKBENCH_APP['version']}+ from "
                         f"{BLOCKBENCH_APP['upstream']}/releases (or set MCFORGE_BLOCKBENCH_EXE), then rerun")
    with tempfile.TemporaryDirectory(prefix="mcforge-blockbench-") as scratch:
        installer = Path(scratch) / Path(BLOCKBENCH_APP["windows_installer"]).name
        fetched = _download(BLOCKBENCH_APP["windows_installer"], installer, BLOCKBENCH_APP["windows_sha256"], timeout=1800)
        code, tail = _run([str(installer), "/S", "/currentuser"], Path(scratch), timeout=900)
        if code != 0:
            raise ValueError(f"Blockbench installer exited {code}:\n{tail}")
    app = blockbench_app(read_version=True)
    if not app["path"]:
        raise ValueError("the Blockbench installer finished but Blockbench.exe is not in the per-user location")
    app["action"] = "installed"
    app["download"] = fetched
    return app


def register_blockbench_plugin(plugin: Path, store_plugins=(), plugin_id: str | None = None) -> dict:
    """Load `plugin` into Blockbench's plugin list (and install store plugins) through its devtools port.

    Blockbench must be closed: a second instance hands its arguments to the first and exits, so the devtools
    port would never open. The app is started, driven, then closed normally so it writes the list to disk."""
    import socket
    if _blockbench_pids():
        raise ValueError("Blockbench is running; close it (the plugin is registered on a fresh start), then rerun")
    app = blockbench_app()
    if not app["path"]:
        raise ValueError("Blockbench desktop is not installed")
    node = shutil.which("node")
    if not node:
        raise ValueError("node is not on PATH")
    with socket.socket() as probe_socket:
        probe_socket.bind(("127.0.0.1", 0))
        port = probe_socket.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="mcforge-bbsetup-") as scratch:
        script = Path(scratch) / "bb-setup.mjs"
        script.write_text(_CDP_SETUP, encoding="utf-8")
        try:
            launched = subprocess.Popen([app["path"], f"--remote-debugging-port={port}"],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as error:
            raise ValueError(f"could not start Blockbench at {app['path']}: {error}") from error
        try:
            code, out = _run([node, str(script), str(port), str(plugin), ",".join(store_plugins)], Path(scratch), timeout=300)
        finally:
            closed = _close_blockbench()
            try:
                launched.wait(timeout=10)
            except subprocess.SubprocessError:
                pass
    lines = [line for line in out.splitlines() if line.startswith("{")]
    try:
        result = json.loads(lines[-1])
    except (IndexError, ValueError):
        raise ValueError(f"plugin registration printed no result (exit {code}):\n{out[-1500:]}") from None
    if not result.get("ok"):
        raise ValueError(f"plugin registration failed: {result.get('error')}")
    wanted = plugin_id or plugin.stem
    if not any(row.get("id") == wanted for row in result.get("installed", [])):
        raise ValueError(f"Blockbench did not keep plugin {wanted!r}: {result.get('installed')}")
    result["closed"] = closed
    return result


def _install_npm(tool_id: str, spec: dict, stage: Path) -> dict:
    """Exact top-level pins from npm into the stage; the resolved tree is recorded, not vendored."""
    stage.mkdir(parents=True)
    (stage / "package.json").write_text(json.dumps({"name": f"mcforge-{tool_id}", "private": True, "type": "module",
                                                    "dependencies": spec["packages"]}, indent=2) + "\n", encoding="utf-8")
    code, tail = _run(["npm", "install", "--no-audit", "--no-fund", "--omit=dev", "--save-exact"], stage)
    if code != 0:
        raise ValueError(f"npm install failed for {tool_id}:\n{tail}")
    resolved = {}
    for name in spec["packages"]:
        try:
            resolved[name] = json.loads((stage / "node_modules" / name / "package.json").read_text(encoding="utf-8"))["version"]
        except (OSError, ValueError, KeyError):
            resolved[name] = None
    if resolved != spec["packages"]:
        raise ValueError(f"npm resolved {resolved}, expected the pins {spec['packages']}")
    return {"npm": resolved}


def _probe_spyglass(folder: Path) -> dict:
    """A real check on a two-file pack with known faults: Spyglass must find the bad command and the bad JSON."""
    from .packcheck import run_spyglass
    with tempfile.TemporaryDirectory(prefix="mcforge-spyglass-probe-") as scratch:
        pack = Path(scratch)
        (pack / "pack.mcmeta").write_text('{"pack":{"pack_format":48,"description":"probe"}}\n', encoding="utf-8")
        function = pack / "data" / "probe" / "function"
        function.mkdir(parents=True)
        (function / "ok.mcfunction").write_text("say hello\ngive @s minecraft:diamond 2\n", encoding="utf-8")
        (function / "bad.mcfunction").write_text("tp @s ~ ~\nnot_a_command\n", encoding="utf-8")
        result = run_spyglass([pack], "1.21.1", folder=folder)
    rows = result["diagnostics"]
    bad = {row["file"] for row in rows if row["severity"] == "error"}
    if bad != {"data/probe/function/bad.mcfunction"}:
        raise ValueError(f"Spyglass probe: expected errors only in bad.mcfunction, got {rows[:6]}")
    return {"files": result["files"], "errors": len(rows), "checked_version": "1.21.1"}


def _install_release(tool_id: str, spec: dict, stage: Path) -> dict:
    stage.mkdir(parents=True)
    fetched = [_download(spec["release"] + name, stage / name, sha) for name, sha in spec["assets"].items()]
    return {"downloads": fetched}


def install_one(tool_id: str, force: bool = False) -> dict:
    spec = TOOLS[tool_id]
    checks = _preflight(spec, tool_id)
    root = ai_tools_root()
    target = root / tool_id
    guard_output(target)
    if target.exists() and not force:
        raise ValueError(f"{target} already exists; inspect it, or pass --force to move it aside and reinstall the pin")
    if spec.get("plugin") and _blockbench_pids():
        raise ValueError("Blockbench is running; close it first (its plugin is registered on a fresh start)")
    root.mkdir(parents=True, exist_ok=True)
    fetched = None
    aside = None
    with tempfile.TemporaryDirectory(prefix=f".{tool_id}-", dir=root) as scratch:
        stage = Path(scratch) / "tool"
        if spec.get("kind") == "release":
            fetched = _install_release(tool_id, spec, stage)
        elif spec.get("kind") == "npm":
            fetched = _install_npm(tool_id, spec, stage)
        else:
            _clone_and_build(tool_id, spec, stage, root)
        entry = stage / spec["entry"]
        if not entry.is_file():
            raise ValueError(f"{tool_id} built without its entrypoint {spec['entry']}")
        if spec.get("protocol") == "lsp":
            probe = _probe_spyglass(stage)
        else:
            probe = _probe(entry, spec["needs_root"], spec["server_name"])
        if target.exists():
            aside = root / f"{tool_id}.bak-{time.strftime('%Y%m%d%H%M%S')}"
            target.rename(aside)
        stage.rename(target)
    # A live bridge's plugin is registered at its final path (Blockbench stores the absolute path), so it comes last.
    try:
        live = _setup_live(tool_id, spec, target) if spec.get("plugin") else None
    except Exception:
        _restore(root, tool_id, target, aside)
        raise
    record = {"id": tool_id, "upstream": spec["upstream"], "commit": spec["commit"],
              "version": spec["version"], "license": spec["license"],
              "provisioned_by": "minecraft-forge ai-tools", "probe": probe}
    if fetched:
        record.update(fetched)
    if live:
        record["live"] = live
    (target / PROVENANCE_FILE).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    removed = _prune_asides(root, tool_id, aside) if aside else []
    row = tool_status(tool_id)
    row["probe"] = probe
    if live:
        row["live"] = live
    row["checks"] = checks
    if aside:
        row["moved_aside"] = str(aside)
    if removed:
        row["removed_older_backups"] = removed
    return row


def _restore(root: Path, tool_id: str, target: Path, aside: Path | None):
    """A failed live step leaves no half install: the new copy goes, the moved-aside one comes back."""
    failed = root / f".{tool_id}.failed-{time.strftime('%Y%m%d%H%M%S')}"
    try:
        target.rename(failed)
        _remove_tree(failed)
    except OSError:
        return  # leave it for --force; it has no provenance, so status shows it as not pin_current
    if aside and aside.exists():
        aside.rename(target)


def _clone_and_build(tool_id: str, spec: dict, stage: Path, root: Path):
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


def _setup_live(tool_id: str, spec: dict, target: Path) -> dict:
    """App present, bridge plugin registered at its final path, then one live call that needs the app connected."""
    app = install_blockbench_app()
    registered = register_blockbench_plugin(target / spec["plugin"], spec.get("store_plugins", ()), spec.get("plugin_id"))
    env = dict(tool_status(tool_id)["server"].get("env") or {})
    try:
        probe = _probe(target / spec["entry"], spec["needs_root"], spec["server_name"], env=env,
                       call=("get_status", {}), call_timeout=150)
    finally:
        closed = _close_blockbench()
    call = probe.get("call") or {}
    try:
        state = json.loads(call.get("text") or "{}")
    except ValueError:
        state = {}
    if call.get("is_error") or not state.get("connected"):
        raise ValueError(f"{tool_id}: the bridge did not connect to Blockbench: {call.get('text', '')[:800]}")
    if state.get("plugin_version") != spec["version"]:
        raise ValueError(f"{tool_id}: Blockbench loaded bridge plugin {state.get('plugin_version')!r}, expected {spec['version']}")
    store = registered.get("store", {})
    return {"app": app, "plugins": [row["id"] for row in registered.get("installed", [])],
            "store_plugins": store,
            "store_missing": [p for p in spec.get("store_plugins", ()) if not str(store.get(p, "")).startswith("installed")],
            "formats": registered.get("formats", []), "connected": True,
            "blockbench_version": state.get("blockbench_version"), "plugin_version": state.get("plugin_version"),
            "closed_after_probe": closed}


def install(name: str | None = None, force: bool = False) -> dict:
    ids = [name] if name and name != "all" else list(TOOLS)
    return {"root": str(ai_tools_root()),
            "installed": [install_one(t, force=force) for t in ids],
            "next": "Register each server with your AI client (the mcp_config in `ai-tools` output), "
                    "or enable the bundle's game-minecraft profile for the project; then start a fresh chat there."}
