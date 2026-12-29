"""`packcheck`: validate data/resource pack files against vanilla for one Minecraft version, with Spyglass.

Spyglass (SpyglassMC, MIT) parses every ``.mcfunction`` command and checks every pack JSON (recipes, loot
tables, advancements, tags, worldgen, models, blockstates, ...) against the vanilla data and mcdoc schemas
of the exact version. It is provisioned by ``ai-tools spyglass --install`` (pinned npm packages in the
per-user ai-tools root, never in this package); this module drives its core API through a small script
written into that folder. Works on a pack folder or a mod project's resources (``src/main/resources`` and
``src/generated/resources``), where references to the mod's own namespace are registered in Java, so
Spyglass cannot see them: those are reported apart, not as problems.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

from .aitools import TOOLS, ai_tools_root

SCRIPT_NAME = "mcforge-packcheck.mjs"

# Our MIT driver for Spyglass's core API (not part of Spyglass). argv: version (or ""), root...; prints one JSON line.
CHECK_SCRIPT = r"""
import * as core from '@spyglassmc/core';
import { fileUtil } from '@spyglassmc/core';
import { getNodeJsExternals } from '@spyglassmc/core/lib/nodejs.js';
import * as je from '@spyglassmc/java-edition';
import * as mcdoc from '@spyglassmc/mcdoc';
import * as locales from '@spyglassmc/locales';
import { fetchMcmetaVersions } from '@spyglassmc/java-edition/lib/dependency/index.js';
import envPaths from 'env-paths';
import fs from 'node:fs';
import path from 'node:path';
import url from 'node:url';

const [version, ...roots] = process.argv.slice(2);
const cacheRoot = fileUtil.ensureEndingSlash(url.pathToFileURL(envPaths('spyglassmc').cache).toString());
const logs = [];
const logger = { error: (...a) => logs.push(a.join(' ')), info: () => {}, log: () => {}, warn: () => {} };
await locales.loadLocale('en');
if (version) {
  // Spyglass falls back to another version for an id it does not know; refuse instead of checking the wrong one.
  const known = await fetchMcmetaVersions(getNodeJsExternals({ cacheRoot, logger }), logger);
  if (known && !known.some(v => v.id === version)) {
    console.log(JSON.stringify({ ok: false, unknown_version: version,
      known_releases: known.filter(v => v.type === 'release').slice(0, 12).map(v => v.id) }));
    process.exit(0);
  }
}
const errors = new Map();
const service = new core.Service({
  logger,
  project: {
    cacheRoot,
    defaultConfig: core.ConfigService.merge(core.VanillaConfig, version ? { env: { gameVersion: version } } : {}),
    externals: getNodeJsExternals({ cacheRoot, logger }),
    initializers: [mcdoc.initialize, je.initialize],
    projectRoots: roots.map(r => fileUtil.ensureEndingSlash(url.pathToFileURL(path.resolve(r)).toString())),
  },
});
service.project.on('documentErrored', ({ uri, errors: list }) => { if (!uri.startsWith('archive:')) errors.set(uri, list); });
const walk = d => fs.readdirSync(d, { withFileTypes: true }).flatMap(e => e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
// Spyglass learns a project's files from its watcher. Without one it knew none of them, and every function, loot
// table and predicate of the pack itself was reported as missing.
class StaticFiles extends core.EventDispatcher {
  constructor(uris) { super(); this.watchedFiles = new core.UriStore(); for (const uri of uris) this.watchedFiles.add(uri); }
  async ready() {}
  async close() {}
}
await service.project.init();
await service.project.ready({ projectRootsWatcher: new StaticFiles(roots.flatMap(r => walk(path.resolve(r)))
  .map(f => service.project.normalizeUri(url.pathToFileURL(f).toString()))) });
const out = [];
let count = 0;
for (const root of roots) {
  const base = path.resolve(root);
  const files = walk(base).filter(f => /\.(mcfunction|json)$/.test(f) && ['data', 'assets'].includes(path.relative(base, f).split(path.sep)[0]));
  for (const file of files) {
    count++;
    const uri = url.pathToFileURL(file).toString();
    const lang = file.endsWith('.mcfunction') ? 'mcfunction' : 'json';
    await service.project.onDidOpen(uri, lang, 1, fs.readFileSync(file, 'utf8'));
    const checked = await service.project.ensureClientManagedChecked(uri);
    const doc = checked?.doc;
    for (const e of errors.get(service.project.normalizeUri(uri)) ?? errors.get(uri) ?? []) {
      const start = e.posRange?.start ?? e.range?.start;
      const pos = typeof start === 'number' && doc ? doc.positionAt(start) : (start ?? { line: 0, character: 0 });
      out.push({ root, file: path.relative(base, file).split(path.sep).join('/'), line: pos.line + 1, column: pos.character + 1,
                 severity: ['hint', 'information', 'warning', 'error'][e.severity] ?? String(e.severity), message: e.message });
    }
    await service.project.onDidClose(uri);
  }
}
console.log(JSON.stringify({ ok: true, files: count, diagnostics: out, errors_logged: logs.slice(0, 5) }));
await service.project.close();
process.exit(0);
"""

UNDECLARED = "(rule: undeclaredSymbol)"


def script_path(folder: Path | None = None) -> Path:
    spec = TOOLS["spyglass"]
    folder = folder or ai_tools_root() / "spyglass"
    if not (folder / spec["entry"]).is_file():
        raise ValueError("Spyglass is not provisioned; run: ai-tools spyglass --install")
    script = folder / SCRIPT_NAME
    if not script.is_file() or script.read_text(encoding="utf-8") != CHECK_SCRIPT:
        script.write_text(CHECK_SCRIPT, encoding="utf-8")
    return script


def run_spyglass(roots: list[Path], version: str | None, timeout: int = 900, folder: Path | None = None) -> dict:
    node = shutil.which("node")
    if not node:
        raise ValueError("node is not on PATH; Spyglass runs on Node")
    script = script_path(folder)
    done = subprocess.run([node, str(script), version or "", *[str(r) for r in roots]], cwd=str(script.parent),
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout)
    lines = [line for line in (done.stdout or "").splitlines() if line.startswith("{")]
    if done.returncode != 0 or not lines:
        raise ValueError(f"Spyglass check failed (exit {done.returncode}): {(done.stderr or done.stdout)[-1500:]}")
    result = json.loads(lines[-1])
    if result.get("unknown_version"):
        raise ValueError(f"Spyglass does not know Minecraft {result['unknown_version']}; newest releases it knows: "
                         + ", ".join(result.get("known_releases") or []))
    return result


def _owner_namespace(message: str, namespaces: set[str]) -> bool:
    return UNDECLARED in message and any(f"“{ns}:" in message or f"\"{ns}:" in message for ns in namespaces)


def packcheck(path: Path, minecraft: str | None = None) -> dict:
    path = Path(path).resolve()
    lock_file = path / "mcforge-project.json"
    namespaces: set[str] = set()
    if lock_file.is_file():
        lock = json.loads(lock_file.read_text(encoding="utf-8-sig"))
        minecraft = minecraft or lock.get("minecraft")
        namespaces.add(lock.get("mod_id", ""))
        roots = [path / rel for rel in ("src/main/resources", "src/generated/resources") if (path / rel).is_dir()]
        kind = "mod project"
    elif (path / "pack.mcmeta").is_file() or (path / "data").is_dir() or (path / "assets").is_dir():
        roots = [path]
        kind = "pack"
    else:
        raise ValueError(f"{path} is neither a mod project (mcforge-project.json) nor a pack (pack.mcmeta, data/ or assets/)")
    if not roots:
        raise ValueError(f"{path} has no resources folder to check")
    result = run_spyglass(roots, minecraft)
    problems, own, warnings = [], [], []
    for row in result["diagnostics"]:
        row["root"] = str(Path(row["root"]).resolve().relative_to(path)) if Path(row["root"]).resolve() != path else "."
        if namespaces and _owner_namespace(row["message"], namespaces):
            own.append(row)
        elif row["severity"] == "error":
            problems.append(row)
        else:
            warnings.append(row)
    return {"path": str(path), "kind": kind, "minecraft": minecraft or "detected from pack.mcmeta",
            "tool": f"Spyglass {TOOLS['spyglass']['version']}", "files": result["files"],
            "problems": problems, "warnings": warnings, "own_namespace_refs": own,
            "status": "problems" if problems else ("warnings" if warnings else "clean"),
            "note": "Spyglass checks commands and JSON against vanilla data and mcdoc schemas for this version. "
                    "IDs another mod adds are unknown to it (warnings); IDs in the project's own namespace are "
                    "registered in Java and listed apart. Load in a client or server for the runtime claim."}
