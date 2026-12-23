"""Run with Python 3.11+ or the PowerShell entrypoint. JSON goes to stdout.

Network access is explicit. Debug tracebacks are opt-in; Gradle writes durable
logs and exits with its own status. Nothing registers an MCP or service.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

# Startup cost is paid by every command: the network stack, logging, archive readers and the pack inspector are
# imported by the commands that use them (about 80 ms of a 175 ms start before).
from . import __version__
from .names import CONTENT_KINDS, DEFAULT_EXAMPLE, EXAMPLES as EXAMPLES_AVAILABLE, PALETTES, STYLES
from .workbench import ROOT, check_java, guard_output, init_project, java_candidates, quickstart_project, run_gradle, verify_vendor

GUIDES = {"workflow": "WORKFLOW.md", "neoforge": "NEOFORGE.md", "fabric": "FABRIC.md", "forge": "FORGE.md", "content": "CONTENT.md",
          "assets": "ASSETS.md", "libraries": "LIBRARIES.md", "launchers": "LAUNCHERS.md", "packs": "PACKS.md",
          "tools": "TOOLS.md", "testing": "TESTING.md", "entities": "ENTITIES.md", "audio": "AUDIO.md", "api": "API.md",
          "mobs": "MOBS.md", "modelling": "MODELLING.md", "animation": "ANIMATION.md", "behaviour": "BEHAVIOUR.md",
          "boss": "BOSSES.md", "worldgen": "WORLDGEN.md", "backport": "BACKPORT.md", "performance": "PERFORMANCE.md"}
GUIDE_OUTLINE_BYTES = 14_000       # a longer guide opens as its introduction and section list; --full or a section word prints text
LOCAL_GUIDE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_-")


def _local_guide_name(name: str) -> bool:
    return 0 < len(name) <= 41 and name[0] not in "_-" and set(name) <= LOCAL_GUIDE_CHARS


def local_guide_dirs() -> list[Path]:
    """Folders of private, machine-local guides: MCFORGE_GUIDES (path list) and local/guides beside the toolkit.

    They are never packaged or installed over: notes that belong to one machine or one owner (house style,
    private project lessons) load through the same `guide NAME` as the bundled ones.
    """
    folders = [Path(part) for part in os.environ.get("MCFORGE_GUIDES", "").split(os.pathsep) if part]
    return folders + [ROOT / "local" / "guides"]


def local_guides() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for folder in local_guide_dirs():
        if folder.is_dir():
            for path in sorted(folder.glob("*.md")):
                name = path.stem.lower()
                if _local_guide_name(name) and name not in GUIDES and name not in found:
                    found[name] = path
    return found


def guide_text(topic: str) -> str:
    if topic in GUIDES:
        return (ROOT / "docs" / GUIDES[topic]).read_text(encoding="utf-8")
    extra = local_guides()
    if topic in extra:
        if extra[topic].stat().st_size > 2 * 1024 * 1024:
            raise ValueError("Local guide exceeds 2 MiB")
        return extra[topic].read_text(encoding="utf-8-sig")
    raise ValueError(f"Unknown guide {topic!r}: bundled {', '.join(sorted(GUIDES))}"
                     + (f"; local {', '.join(sorted(extra))}" if extra else ""))


def guide_sections(text: str) -> tuple[str, list[tuple[str, str]]]:
    """(introduction, [(heading, block with its heading)]) at the `## ` level; headings inside code fences do not count."""
    intro, blocks, fenced = [], [], False
    for line in text.splitlines():
        fenced ^= line.lstrip().startswith("```")
        if line.startswith("## ") and not fenced:
            blocks.append((line[3:].strip(), [line]))
        else:
            (blocks[-1][1] if blocks else intro).append(line)
    return "\n".join(intro).strip(), [(name, "\n".join(lines).strip()) for name, lines in blocks]


def guide_view(topic: str, words: list[str] | None = None, full: bool = False) -> dict:
    """What `guide` prints: one section, the whole text, or for a long guide the introduction and an outline."""
    text = guide_text(topic)
    intro, blocks = guide_sections(text)
    names = [name for name, _ in blocks]
    if words:
        want = [word.casefold() for word in words]
        hits = [block for name, block in blocks if all(word in name.casefold() for word in want)]
        if not hits:        # no heading says it: the sections whose text does
            hits = [block for _, block in blocks if all(word in block.casefold() for word in want)]
            if not hits:
                raise ValueError(f"guide {topic} has no section about {' '.join(words)!r}; sections: {'; '.join(names)}")
        return {"text": "\n\n".join(hits), "sections": names, "complete": False}
    if full or len(text.encode("utf-8")) <= GUIDE_OUTLINE_BYTES or len(blocks) < 3:
        return {"text": text, "sections": names, "complete": True}
    rows = [f"- {name}  ({max(1, round(len(block) / 1000))} KB)" for name, block in blocks]
    return {"text": f"{intro}\n\nSections (`guide {topic} WORD` prints the ones whose heading has the word, "
                    f"`guide {topic} --full` everything):\n\n" + "\n".join(rows), "sections": names, "complete": False}


def guide_find(words: list[str]) -> list[dict]:
    """Sections of every guide that mention all the words: heading hits first."""
    want, found = [word.casefold() for word in words], []
    for topic in [*sorted(GUIDES), *sorted(local_guides())]:
        for name, block in guide_sections(guide_text(topic))[1]:
            low = block.casefold()
            if all(word in low for word in want):
                line = next((row.strip() for row in block.splitlines()[1:] if any(word in row.casefold() for word in want)), "")
                found.append({"guide": topic, "section": name, "heading": all(word in name.casefold() for word in want),
                              "hits": sum(low.count(word) for word in want), "line": line[:160]})
    return sorted(found, key=lambda row: (not row["heading"], -row["hits"]))[:15]


OPTIONAL_TOOLS = ("blockbench", "magick", "ffmpeg", "krita", "gimp", "aseprite", "audacity", "blender", "rg")


def _ai_installed() -> dict:
    """Doctor's view of the optional pinned MCP servers (`ai-tools`): entrypoint when provisioned, else None."""
    try:
        from .aitools import installed_entrypoints
        return installed_entrypoints()
    except (ImportError, OSError, ValueError):
        return {"blockbench_headless": None, "minecraft_modding": None, "blockbench_live": None, "spyglass": None,
                "blockbench_app": None}


def _stdout_is_terminal() -> bool:
    try:
        return sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def emit(value, output: Path | None = None):
    """JSON on stdout: indented for a person at a terminal, compact for a caller that captures it."""
    if output:
        guard_output(output)
        with output.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
        print(json.dumps({"report": str(output)}))
    elif _stdout_is_terminal():
        print(json.dumps(value, indent=2, ensure_ascii=False))
    else:
        print(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def error_text(error: BaseException) -> str:
    """One readable line for the error JSON; a bare KeyError or IndexError says nothing on its own."""
    if isinstance(error, KeyError):
        return f"Missing key {error} in the file being read (--debug shows where)"
    if isinstance(error, (LookupError, ArithmeticError, struct.error)) or not str(error):
        return f"{type(error).__name__}: {error} (malformed input; --debug shows where)"
    return str(error)


def parse_asset_specs(values: list[str]) -> list[tuple[str, str]] | None:
    """Parse repeated ``ID:KIND`` arguments; no specs means the example pair."""
    if not values:
        return None
    specs = []
    for value in values:
        if value.count(":") != 1:
            raise ValueError("--id must be ID:KIND, e.g. ruby_block:block or ruby:item")
        asset_id, kind = value.split(":", 1)
        specs.append((asset_id, kind))
    return specs


def _gradle_cache() -> dict:
    """Which Gradle user home builds use (shared by default, isolated on request or as a fallback)."""
    from .workbench import gradle_home_info
    info = gradle_home_info()
    result = {"path": str(info["path"]), "mode": info["mode"], "source": info["source"]}
    if info.get("reason"):
        result["reason"] = info["reason"]
    legacy = ROOT / "local/gradle"
    if info["mode"] == "shared" and legacy.is_dir():
        result["note"] = f"{legacy} is no longer used by default (set MCFORGE_GRADLE_ISOLATED=1 to use it); it can be deleted"
    return result


def _worldpainter() -> dict:
    """WorldPainter (desktop map editor) and its headless scripting host. Its install4j installer puts nothing on
    PATH, so the default per-user and machine folders are checked; MCFORGE_WORLDPAINTER_HOME names another."""
    homes = [os.environ.get("MCFORGE_WORLDPAINTER_HOME")]
    if os.name == "nt":
        homes += [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "WorldPainter"),
                  os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "WorldPainter")]
    else:
        homes += [os.path.expanduser("~/worldpainter"), "/opt/worldpainter", "/Applications/WorldPainter.app/Contents/MacOS"]
    suffix = ".exe" if os.name == "nt" else ""
    for home in filter(None, homes):
        app, script = Path(home) / f"worldpainter{suffix}", Path(home) / f"wpscript{suffix}"
        if app.is_file() or script.is_file():
            return {"worldpainter": str(app) if app.is_file() else None, "wpscript": str(script) if script.is_file() else None}
    return {"worldpainter": shutil.which("worldpainter"), "wpscript": shutil.which("wpscript")}


def doctor(java_home: Path | None = None, project: Path | None = None) -> dict:
    from .project import inspect_project
    info = inspect_project(project) if project else None
    required_java = (info.get("gradle_java_major") or info["target"].get("java_major")) if info else 21
    from .workbench import check_javas
    from concurrent.futures import ThreadPoolExecutor
    # PATH lookups stat every PATH folder per name (most of doctor's own time on a long PATH): run them, once per
    # name, while the JDK probes wait on their processes.
    names = ("git", *OPTIONAL_TOOLS)
    with ThreadPoolExecutor(max_workers=4) as pool:
        lookups = pool.map(shutil.which, names)
        java = check_javas([java_home.resolve()] if java_home else java_candidates(), check_java)
        tools = dict(zip(names, lookups))
    jdk_ready = any(p["jdk"] and p["major"] == required_java and p.get("exit_code") == 0 for p in java)
    ready = jdk_ready
    if info and (info["errors"] or info["drift"]):
        ready = False
    template = verify_vendor()
    majors = {entry["major"] for entry in java if entry["jdk"] and entry.get("exit_code") == 0}
    from .targets import list_targets
    # Loom compiles with --release, so Fabric needs only the JDK that runs Gradle.
    targets = [dict(row, java_ready=row["gradle_java_major"] in majors and (row["loader"] == "fabric" or row["java_major"] in majors),
                    run_tasks_ready=row.get("run_java_major") in majors | {None})
               for row in list_targets()]
    ai_tools = _ai_installed()  # Blockbench's installer puts no launcher on PATH: the app path comes from here
    result = {"version": __version__, "python": sys.version.split()[0], "python_executable": sys.executable,
            "target": {"minecraft": info["target"].get("minecraft") if info else "1.21.1",
                       "neoforge": info["target"].get("neo_version") if info else template["neo_version"], "java": required_java},
            "ready": ready, "java": java, "targets": targets, "git": tools["git"], "rg": tools["rg"],
            "optional_tools": {**{name: tools[name] for name in OPTIONAL_TOOLS}, **ai_tools, **_worldpainter(),
                               "blockbench": tools["blockbench"] or ai_tools.get("blockbench_app")},
            "template": {"verified": True, "commit": template["commit"], "sha256": template["sha256"]},
            "gradle_cache": _gradle_cache(), "mcp": "none registered by the toolkit; optional pinned servers on demand via ai-tools (guide tools)",
            "missing": [] if ready else [f"JDK {required_java} with javac and a resolved project target; run setup-java --major {required_java}, inspect project errors/drift or guide tools"]}
    if info:
        result["target"]["loader"] = info.get("loader", "neoforge")
        result["project"] = info
    result["checks"] = doctor_checks(result, jdk_ready, required_java, info)
    failed = [check for group in result["checks"].values() for check in group if not check["ok"]]
    if any(check["id"].startswith("payload.") for check in failed):
        result["ready"] = False
    result["failures"] = [{"check": check["id"], "cause": check["detail"], "fix": check["fix"]} for check in failed]
    return result


def doctor_checks(result: dict, jdk_ready: bool, required_java: int, info: dict | None) -> dict:
    """Health split by cause: the toolchain, this toolkit's own files, and what it can find on the machine.

    They fail for different reasons and have different fixes; one `ready` flag hid which. Discovery rows never make
    the toolkit unready: a machine without a launcher can still build mods.
    """
    def row(name, ok, detail, fix=None):
        return {"id": name, "ok": bool(ok), "detail": detail, "fix": None if ok else fix}

    majors = sorted({entry["major"] for entry in result["java"] if entry["jdk"] and entry.get("exit_code") == 0})
    toolchain = [
        row("toolchain.python", sys.version_info >= (3, 11), f"Python {result['python']}", "install Python 3.11 or newer"),
        row("toolchain.jdk", jdk_ready, f"JDK {required_java} needed; found {majors or 'none'}",
            f"setup-java --major {required_java} (or set MCFORGE_JAVA_HOME)"),
        row("toolchain.git", result["git"], result["git"] or "git not on PATH",
            "install Git: new projects are created as repositories and packaging reads tracked files"),
    ]
    not_ready = [target["id"] for target in result["targets"] if not target["java_ready"]]
    if not_ready:
        toolchain.append(row("toolchain.other_targets", True, "no JDK yet for: " + ", ".join(not_ready)
                             + " (setup-java --major N when you use them)"))
    payload = []
    try:
        from .targets import verify_all_templates
        payload.append(row("payload.templates", True, f"{len(verify_all_templates())} bundled templates match their hashes"))
    except (OSError, ValueError) as error:
        payload.append(row("payload.templates", False, str(error), "reinstall from a release ZIP: install --force"))
    absent = [name for name in GUIDES.values() if not (ROOT / "docs" / name).is_file()]
    absent += [name for name in ("templates/kit", "templates/pipeline", "templates/testing", "vendor/targets.json")
               if not (ROOT / name).exists()]
    payload.append(row("payload.files", not absent, "guides and templates present" if not absent else "missing: " + ", ".join(absent),
                       "reinstall from a release ZIP: install --force"))
    discovery = []
    try:
        from .launchers import discover
        found = discover("all", None)
        count = len(found.get("instances", [])) if isinstance(found, dict) else len(found)
        discovery.append(row("discovery.instances", True, f"{count} launcher instance(s) found"
                             + ("" if count else "; pass a launcher folder with: instances --root DIR")))
    except (OSError, ValueError, KeyError) as error:
        discovery.append(row("discovery.instances", True, f"launcher scan failed: {error}"))
    discovery.append(skill_copies_row(row))
    discovery.append(configured_paths_row(row))
    if info is not None:
        problems = list(info.get("errors") or []) + list(info.get("drift") or [])
        discovery.append(row("discovery.project", not problems, "project pins match its lock" if not problems
                             else "; ".join(str(item) for item in problems),
                             "compare build files with mcforge-project.json; updates PATH lists candidates"))
    return {"toolchain": toolchain, "payload": payload, "discovery": discovery}


SKILL = Path("skills/minecraft-forge")
# Folders where agent hosts keep installed skills; MCFORGE_SKILL_DIRS (path list) names more skill roots.
SKILL_HOMES = (".claude/skills", ".codex/skills", ".agents/skills")
# Settings that name a file or folder the toolkit reads (roots that are created on demand are not listed).
PATH_SETTINGS = ("MCFORGE_JAVA_HOME", "MCFORGE_WORLDPAINTER_HOME", "MCFORGE_BLOCKBENCH_EXE", "UABS_PYTHON")


def _tree_digest(folder: Path) -> str | None:
    """sha256 over a folder's files (relative name + bytes): content, never a version stamp."""
    import hashlib
    if not folder.is_dir():
        return None
    digest = hashlib.sha256()
    for path in sorted(item for item in folder.rglob("*") if item.is_file() and "__pycache__" not in item.parts):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def skill_copy_dirs() -> list[Path]:
    """Installed copies of this toolkit's skill: the installed runtime's and those in agent skill folders."""
    from .install import default_root
    homes = [Path.home() / home for home in SKILL_HOMES]
    homes += [Path(part) for part in os.environ.get("MCFORGE_SKILL_DIRS", "").split(os.pathsep) if part]
    copies = [home / SKILL.name for home in homes]
    installed = default_root()
    if installed.resolve() != ROOT.resolve():
        copies.insert(0, installed / SKILL)
    return [folder for folder in copies if folder.is_dir()]


def skill_copies_row(row) -> dict:
    """Doctor row: every installed skill copy matches this toolkit's skill byte for byte (a warning, never unready)."""
    source = _tree_digest(ROOT / SKILL)
    copies = skill_copy_dirs()
    drifted = [str(folder) for folder in copies if _tree_digest(folder) != source]
    detail = (f"{len(copies)} installed skill cop{'y matches' if len(copies) == 1 else 'ies match'} this toolkit by content hash"
              if not drifted else "skill copies differ from this toolkit by content hash: " + ", ".join(drifted))
    return row("discovery.skill_copies", not drifted, detail,
               "run install --force from the source tree (installed runtime), or copy skills/minecraft-forge over the agent copy")


def configured_paths_row(row) -> dict:
    """Doctor row: settings that name a file or folder still point at something (a warning, never unready)."""
    gone = [f"{name}={os.environ[name]}" for name in PATH_SETTINGS if os.environ.get(name) and not Path(os.environ[name]).exists()]
    gone += [f"MCFORGE_GUIDES entry {part}" for part in os.environ.get("MCFORGE_GUIDES", "").split(os.pathsep)
             if part and not Path(part).is_dir()]
    gone += [f"MCFORGE_SKILL_DIRS entry {part}" for part in os.environ.get("MCFORGE_SKILL_DIRS", "").split(os.pathsep)
             if part and not Path(part).is_dir()]
    return row("discovery.configured_paths", not gone, "configured paths exist" if not gone else "missing: " + "; ".join(gone),
               "point the setting at an existing file or folder, or unset it")


def search_mods(query: str, minecraft: str, loader: str = "neoforge") -> dict:
    import urllib.error
    import urllib.parse
    import urllib.request
    parameters = urllib.parse.urlencode({"query": query, "limit": 10,
        "facets": json.dumps([[f"categories:{loader}"], [f"versions:{minecraft}"], ["project_type:mod"]])})
    url = "https://api.modrinth.com/v2/search?" + parameters
    request = urllib.request.Request(url, headers={"User-Agent": f"Minecraft-Forge/{__version__} (local CLI mod-authoring workbench)"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("API response exceeds 2 MiB")
        data = json.loads(raw)
        return {"source": url, "loader": loader, "minecraft": minecraft, "hits": [{key: hit.get(key) for key in ("project_id", "slug", "title", "description", "author", "categories")} for hit in data["hits"]],
                "next": "Inspect the project's exact version, loader, license, dependencies and file hash before adding it; search hits are not compatibility proof."}
    except urllib.error.HTTPError as error:
        if error.code == 429:
            raise ValueError(f"Modrinth rate limit; retry after {error.headers.get('Retry-After', 'the server reset')} (no automatic retry)") from error
        raise


def search_sources(path: Path, query: str, collect: list | None = None) -> int:
    """Print up to 50 matches (text lines for a folder, JSON for an archive); with `collect`, append one JSON-ready
    result per source to it instead of printing."""
    if path.is_dir():
        command = shutil.which("rg")
        if not command:
            raise ValueError("ripgrep is required for directory source search; install it with your package manager, or supply a source JAR")
        process = subprocess.Popen([command, "-n", "-F", "--glob", "*.java", "--max-count", "5", "--max-filesize", "2M", "--", query, str(path)], stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        found = []
        try:
            for number, line in enumerate(process.stdout, 1):
                if collect is None:
                    print(line.rstrip()[:1000])
                else:
                    import re
                    hit = re.match(r"(.*?):(\d+):(.*)", line.rstrip())
                    found.append({"file": hit[1], "line": int(hit[2]), "text": hit[3][:500]} if hit else {"text": line.rstrip()[:500]})
                if number == 50:
                    process.terminate()
                    process.wait()
                    code = 0
                    break
            else:
                code = process.wait()
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait()
            process.stdout.close()
        if collect is not None:
            collect.append({"source": str(path), "query": query, "matches": found, "limit": 50})
        return code
    import zipfile
    from .inventory import MAX_ARCHIVE_BYTES, MAX_ARCHIVE_ENTRIES, MAX_METADATA_BYTES
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError(f"Source archive exceeds 512 MiB limit: {path}")
    matches = []
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist()) > MAX_ARCHIVE_ENTRIES:
            raise ValueError("Source archive has too many entries")
        inspected = 0
        for info in archive.infolist():
            if not info.filename.endswith(".java") or info.file_size > MAX_METADATA_BYTES:
                continue
            inspected += info.file_size
            if inspected > 256 * 1024 * 1024:
                raise ValueError("Source scan exceeds 256 MiB budget; select a narrower source archive")
            with archive.open(info) as stream:
                data = stream.read(MAX_METADATA_BYTES + 1)
            if len(data) > MAX_METADATA_BYTES:
                raise ValueError("Source entry exceeds inspection limit")
            for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
                if query in line:
                    matches.append({"file": info.filename, "line": number, "text": line[:500]})
                    if len(matches) >= 50:
                        break
            if len(matches) >= 50:
                break
    result = {"archive": str(path), "query": query, "matches": matches, "limit": 50}
    if collect is None:
        emit(result)
    else:
        collect.append(result)
    return 0 if matches else 1


def preview_file(project: Path, source: Path, output: Path | None, size: int, *, light: str | None = None,
                 texture: Path | None = None, animation: Path | None = None, clip: str | None = None, time: float = 0.0,
                 view: str = "quarter") -> dict:
    from . import preview, shapes
    from .pixelart import png_bytes, read_png, scale
    project = project.resolve()
    output = output or project / "build/mcforge/previews" / (source.stem + ".png")
    guard_output(output)
    if source.suffix == ".png":
        image = read_png(source.read_bytes())
        factor = max(1, size // max(len(image), len(image[0]) // 4))
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(png_bytes(scale(image, factor)))
        return {"preview": str(output), "texture": [len(image[0]) // 4, len(image)], "zoom": factor}
    if source.name.endswith(".geo.json"):
        if texture is None:
            # Convention: assets/<ns>/geo/entity/NAME.geo.json -> assets/<ns>/textures/entity/NAME.png
            guess = source.parent.parent.parent / "textures" / source.parent.name / (source.name[:-len(".geo.json")] + ".png")
            if not guess.is_file():
                raise ValueError("Pass --texture PNG for this geometry (no matching textures/entity PNG found)")
            texture = guess
        return preview.preview_geo(source, read_png(texture.read_bytes()), output, size, light=light or "vanilla",
                                   animation=animation, clip=clip, time=time, view=view) | {"texture": str(texture)}
    if animation is not None:
        raise ValueError("--animation poses GeckoLib geometry (.geo.json) only")
    if source.suffix == ".bbmodel":
        parsed = shapes.read_bbmodel(json.loads(source.read_text(encoding="utf-8-sig")))
        if not parsed["textures"]:
            raise ValueError("The Blockbench project embeds no texture to render with")
        texture = read_png(parsed["textures"][0]["png"])
        if parsed["format"] == "java_block":
            # The texture the faces name, which is not always the first one embedded.
            texture = read_png(shapes.block_texture(parsed))
            model = shapes.bbmodel_to_block_model(parsed, "preview:texture")
            return preview.finish_block(model, {"preview:texture": texture}, output, size, view) | {
                "format": parsed["format"], "elements": len(model["elements"])}
        return preview.preview_rig(shapes.bbmodel_to_rig(parsed), texture, output, size, view) | {"format": parsed["format"]}
    lock = json.loads((project / "mcforge-project.json").read_text(encoding="utf-8-sig"))
    return preview.preview_block_model(project, lock["mod_id"], source, output, size, view)


CAPABILITIES_BRIEF_HELP = 90  # characters of each command's help line in the brief listing


def _brief_help(text: str | None) -> str:
    text = (text or "").split("; ")[0].split(" (")[0].strip()
    return text if len(text) <= CAPABILITIES_BRIEF_HELP else text[:CAPABILITIES_BRIEF_HELP - 3].rstrip() + "..."


def capabilities(command: str | None = None, full: bool = False) -> dict:
    """Generated from the argument parser, so it always matches this version.

    Brief by default (each command with a short help line, a few KB); `command` gives that command's options;
    `full` gives every command with every option (tens of KB).
    """
    cli = parser()
    sub = next(action for action in cli._actions if isinstance(action, argparse._SubParsersAction))
    helps = {choice.dest: choice.help for choice in sub._choices_actions}

    def arguments(parsed):
        options = []
        for action in parsed._actions:
            if isinstance(action, argparse._HelpAction):
                continue
            options.append({"name": action.option_strings[0] if action.option_strings else action.dest, "help": action.help,
                            "choices": list(action.choices) if action.choices else None, "required": bool(action.required)})
        return options

    if command:
        return {"version": __version__, "command": command, "help": helps.get(command), "arguments": arguments(sub.choices[command]),
                "example": EXAMPLES.get(command), "next": EXAMPLES.get(command) or f"minecraft-forge {command} --help"}
    from .targets import list_targets
    from .kit import KITS
    if full:
        commands = {name: {"help": helps.get(name), "arguments": arguments(parsed)} for name, parsed in sub.choices.items()}
    else:
        commands = {name: _brief_help(helps.get(name)) for name in sub.choices}
    result = {"version": __version__, "commands": commands, "guides": sorted(GUIDES), "local_guides": sorted(local_guides()),
              "targets": [row["id"] for row in list_targets()], "content_kinds": list(CONTENT_KINDS), "kits": list(KITS),
              "mcp": "opt-in stdio bridge forge_mcp.py (plan, capabilities, doctor, run); never started automatically"}
    if not full:
        result["next"] = "minecraft-forge capabilities COMMAND (that command's options); capabilities --full (everything)"
    return result


def target_options(command):
    command.add_argument("--loader", choices=("neoforge", "fabric", "forge"), help="mod loader; default neoforge")
    command.add_argument("--minecraft", help="Minecraft version, e.g. 1.20.1, 1.21.1 or 26.3; default 1.21.1")
    command.add_argument("--loader-version", help="exact loader build; default is the pinned one")
    command.add_argument("--neo-version", help="alias of --loader-version for NeoForge")
    command.add_argument("--target", dest="target_id", help="bundled target id from: targets")
    command.add_argument("--fetch", action="store_true", help="resolve the official template for a version that is not bundled (network)")


def target_arguments(args) -> tuple[str | None, dict]:
    """Keep the historical call shape when no loader option is given."""
    options = {key: value for key, value in (("loader", args.loader), ("minecraft", args.minecraft),
               ("target_id", args.target_id), ("fetch", args.fetch)) if value}
    version = args.loader_version or args.neo_version
    return (version if options or version else "21.1.265"), options


class UsageError(ValueError):
    """A command line argparse rejected: reported as JSON with the usage line and a call that works."""

    def __init__(self, message: str, usage: str, command: str | None):
        super().__init__(message)
        self.usage, self.command = usage, command


class Parser(argparse.ArgumentParser):
    def error(self, message):
        words = self.prog.split()
        raise UsageError(message, " ".join(self.format_usage().split()).removeprefix("usage: "),
                         words[-1] if len(words) > 1 else None)


# One call per command that works as written (a test parses every one): the error for a wrong call shows it.
EXAMPLES = {
    "doctor": "minecraft-forge doctor --project PATH",
    "updates": "minecraft-forge updates PATH",
    "verify": "minecraft-forge verify PATH --load",
    "instances": "minecraft-forge instances --launcher prism",
    "deploy": "minecraft-forge deploy PATH --instance INSTANCE_DIR",
    "mod-add": "minecraft-forge mod-add worldedit --instance INSTANCE",
    "packcheck": "minecraft-forge packcheck PATH",
    "worldpainter": "minecraft-forge worldpainter HEIGHTMAP.png --out DIR --minecraft 1.21.1",
    "inventory": "minecraft-forge inventory --instance INSTANCE_DIR --links",
    "links": "minecraft-forge links --instance INSTANCE_DIR --json",
    "preflight": "minecraft-forge preflight --instance INSTANCE_DIR --no-links",
    "study": "minecraft-forge study MOD.jar --json",
    "lag": "minecraft-forge lag --log latest.log --instance INSTANCE_DIR",
    "jar": "minecraft-forge jar MOD.jar --hash",
    "init": 'minecraft-forge init PATH --mod-id ruby --package dev.owner.ruby --name "Ruby" --loader fabric --minecraft 1.21.1',
    "asset": "minecraft-forge asset PATH --id ruby_block:block --id ruby:item --style gem",
    "add": "minecraft-forge add PATH mob cave_boar --shape quadruped --hostile",
    "preview": "minecraft-forge preview PATH blockbench/cave_boar.bbmodel --size 512",
    "bbmodel": "minecraft-forge bbmodel PATH blockbench/cave_boar.bbmodel --entity cave_boar",
    "voxel": "minecraft-forge voxel SPEC.json --project PATH",
    "ground": "minecraft-forge ground walk.animation.json --geo mob.geo.json --legs leg_l,leg_r --clips walk,run",
    "devshots": "minecraft-forge devshots PATH --subject ruby:cave_boar",
    "devlog": "minecraft-forge devlog PATH --gate final",
    "kit": "minecraft-forge kit PATH geomob --mob cave_stalker --hitbox 0.7x1.9",
    "pipeline": "minecraft-forge pipeline PATH --mob cave_stalker",
    "audio-check": "minecraft-forge audio-check PATH --no-loudness",
    "texture-check": "minecraft-forge texture-check PATH",
    "model-check": "minecraft-forge model-check mob.geo.json",
    "quickstart": 'minecraft-forge quickstart PATH --mod-id ruby --package dev.owner.ruby --name "Ruby" --no-examples',
    "install": "minecraft-forge install --force",
    "gradle": "minecraft-forge gradle PATH build --stacktrace",
    "guide": "minecraft-forge guide mobs",
    "search": "minecraft-forge search geckolib --loader neoforge --minecraft 1.21.1",
    "sources": "minecraft-forge sources --project PATH DeferredRegister",
    "setup-java": "minecraft-forge setup-java --major 21 --plan",
    "ai-tools": "minecraft-forge ai-tools blockbench-headless --install",
    "tests": "minecraft-forge tests PATH",
    "libs": "minecraft-forge libs --add geckolib --project PATH",
    "pack": 'minecraft-forge pack PATH --kind resource --name "Stone Age" --retexture block/stone',
    "packcompat": "minecraft-forge packcompat PACK.zip --minecraft 1.21.1 --out OUT_DIR",
    "plan": 'minecraft-forge plan "a hostile cave mob with a custom model"',
    "capabilities": "minecraft-forge capabilities verify",
    "targets": "minecraft-forge targets",
    "self-test": "minecraft-forge self-test --quick",
}
PLAN_NEXT = 'minecraft-forge plan "<what you want to do>"'


def usage_error(error: UsageError) -> dict:
    """The JSON for a rejected command line: what was wrong, the usage, a working example, near matches."""
    import re
    message = str(error)
    result = {"error": message, "usage": error.usage}
    wrong = re.search(r"invalid choice: '([^']*)' \(choose from (.*)\)", message)
    if wrong:
        import difflib
        choices = [choice.strip(" '") for choice in wrong[2].split(",")]
        near = difflib.get_close_matches(wrong[1], choices, n=3, cutoff=0.5)
        argument = message.split(":")[0].replace("argument ", "")
        result["error"] = f"{argument}: {wrong[1]!r} is not one of the {len(choices)} choices"
        result["did_you_mean"] = near
        if len(choices) <= 12:
            result["choices"] = choices
    command = error.command if error.command in EXAMPLES else None
    result["example"] = EXAMPLES[command] if command else EXAMPLES["plan"]
    result["help"] = f"minecraft-forge {command} --help" if command else "minecraft-forge capabilities (the commands as JSON)"
    if command:
        result["fix"] = f"call {command} as its usage line shows; `example` is a call that works"
        result["next"] = f"minecraft-forge capabilities {command}"
    elif result.get("did_you_mean") and result["did_you_mean"][0] in EXAMPLES:
        result["fix"] = f"use an existing command; the nearest is {result['did_you_mean'][0]}"
        result["next"] = f"minecraft-forge capabilities {result['did_you_mean'][0]}"
    else:
        result["fix"] = "name one of the commands first; plan routes a plain-language request to the right one"
        result["next"] = PLAN_NEXT
    return result


def run_error(error: BaseException, command: str | None) -> dict:
    """The JSON for a command that could not run: the cause, what to change, the call to make next."""
    text = error_text(error)
    if isinstance(error, FileNotFoundError) and Path(str(error.filename or "")).name == "mcforge-project.json":
        folder = Path(error.filename).parent
        text = (f"{folder} is not a toolkit project (no mcforge-project.json)" if folder.is_dir()
                else f"Project directory does not exist: {folder}")
        return {"error": text, "fix": "pass the folder that holds mcforge-project.json, or create one with quickstart",
                "next": "minecraft-forge capabilities quickstart"}
    return {"error": text, "fix": "correct the input the error names (--debug adds the traceback on stderr)",
            "next": "minecraft-forge guide list" if command == "guide"
            else f"minecraft-forge capabilities {command}" if command in EXAMPLES else PLAN_NEXT}


def parser() -> argparse.ArgumentParser:
    cli = Parser(prog="minecraft-forge", description="Minecraft Forge: CLI workbench for NeoForge, Fabric and Forge mods; no always-on MCP")
    cli.add_argument("--version", action="version", version=__version__)
    cli.add_argument("--debug", action="store_true", help="debug tracebacks on stderr")
    commands = cli.add_subparsers(dest="command", required=True)
    check = commands.add_parser("doctor", help="check runtimes and verify bundled template")
    check.add_argument("--java-home", type=Path)
    check.add_argument("--project", type=Path, help="inspect actual project pins and target-lock drift offline")
    updates = commands.add_parser("updates", help="read compatible upstream version candidates without changing project pins")
    updates.add_argument("path", type=Path)
    verify = commands.add_parser("verify", help="build fresh evidence or recheck a previous verification receipt")
    verify.add_argument("path", type=Path)
    verify.add_argument("--java-home", type=Path)
    verify_mode = verify.add_mutually_exclusive_group()
    verify_mode.add_argument("--check", action="store_true", help="rehash prior evidence without rebuilding")
    verify_mode.add_argument("--starter", action="store_true", help="also assert the bundled example recipe and test identities")
    verify.add_argument("--load", action="store_true", help="also boot the headless game-test server: proves the mod and its data load")
    verify.add_argument("--client", action="store_true", help="also run the devShots client (devshots PROJECT) and record its screenshots: client_load")
    verify.add_argument("--scenes", help="with --client: run only these DevScenes scenes (comma-separated), e.g. turntable,night")
    verify.add_argument("--world", choices=("flat", "normal"), help="with --client: flat test world (default, structures off) or "
                        "normal terrain with structure generation on (proves worldgen: structures, locate)")
    verify.add_argument("--tests", metavar="NAME[,NAME]",
                        help="fix loop: the game-test server runs only these GameTests (method, @GameTestHolder class or Class.method; "
                             "NeoForge 1.21.1 test mod). The receipt does not count for deploy or --check: finish with a full verify")
    verify.add_argument("--repeat", type=int, default=1, metavar="N",
                        help="run verify up to N times and stop at the first failing run (timing flakes in GameTests show "
                             "in a fraction of runs): the standard close for a behaviour milestone, e.g. --repeat 20")
    instances = commands.add_parser("instances", help="list launcher instances read-only: ATLauncher, Prism/MultiMC, CurseForge, Modrinth, official")
    instances.add_argument("--atlauncher", type=Path, help="ATLauncher folder; lists only that launcher")
    instances.add_argument("--launcher", default="all", choices=("all", "atlauncher", "prism", "curseforge", "modrinth", "vanilla"))
    instances.add_argument("--root", type=Path, action="append", help="launcher folder to read instead of the default locations; repeatable")
    ship = commands.add_parser("deploy", help="plan (or with --apply perform) copying the verified mod JAR into one instance")
    ship.add_argument("path", type=Path, help="project directory")
    ship.add_argument("--instance", type=Path, required=True, help="instance folder or name from: instances")
    ship.add_argument("--apply", action="store_true", help="write into the instance; without it only the plan is printed")
    ship.add_argument("--allow-mismatch", action="store_true", help="deploy although loader, Minecraft version or a required dependency differ")
    ship.add_argument("--allow-running", action="store_true", help="apply although a game is running from the instance")
    ship.add_argument("--unverified", action="store_true", help="use the newest built JAR without a fresh verification receipt")
    modadd = commands.add_parser("mod-add", help="plan (or with --apply perform) adding a Modrinth mod to an instance or a mods folder (sha512-checked, backup, deploy ledger)")
    modadd.add_argument("slug", help="Modrinth project slug or id, e.g. worldedit")
    modadd.add_argument("--instance", type=Path, help="instance folder or name from: instances")
    modadd.add_argument("--mods-dir", type=Path, help="any mods folder instead (a dev run's runs/client/mods, a server); needs --minecraft and --loader")
    modadd.add_argument("--minecraft", help="Minecraft version (default: the instance's)")
    modadd.add_argument("--loader", choices=("neoforge", "forge", "fabric", "quilt"), help="loader (default: the instance's)")
    modadd.add_argument("--version", dest="mod_version", help="a Modrinth version number or id instead of the newest release")
    modadd.add_argument("--apply", action="store_true", help="write into the target; without it only the plan is printed")
    modadd.add_argument("--allow-prerelease", action="store_true", help="take a beta/alpha when no release exists")
    modadd.add_argument("--allow-mismatch", action="store_true", help="apply although a required dependency is missing")
    modadd.add_argument("--allow-running", action="store_true", help="apply although a game is running from the instance")
    wpaint = commands.add_parser("worldpainter", help="a Minecraft world from a heightmap image via WorldPainter's headless wpscript (map format follows the game version)")
    wpaint.add_argument("heightmap", type=Path, help="grayscale heightmap image (PNG, TIFF, ...)")
    wpaint.add_argument("--out", type=Path, help="folder to export the world into")
    wpaint.add_argument("--instance", type=Path, help="export into this instance's saves as a new world (needs --apply)")
    wpaint.add_argument("--apply", action="store_true", help="write into the instance; without it only the plan is printed")
    wpaint.add_argument("--minecraft", help="game version (default: the instance's; required with --out)")
    wpaint.add_argument("--name", default="worldpainter-map", help="world folder name (never overwritten)")
    wpaint.add_argument("--scale", type=int, default=100, help="heightmap scale in percent (default 100: one pixel per block)")
    wpaint.add_argument("--levels-in", type=int, nargs=2, default=(0, 255), metavar=("LOW", "HIGH"), help="image values to map (default 0 255)")
    wpaint.add_argument("--levels-out", type=int, nargs=2, default=(0, 255), metavar=("LOW", "HIGH"), help="world heights they map to (default 0 255)")
    pcheck = commands.add_parser("packcheck", help="validate pack commands and JSON against vanilla for one version with Spyglass (a pack, or a mod project's resources)")
    pcheck.add_argument("path", type=Path, help="pack folder or mod project")
    pcheck.add_argument("--minecraft", help="version to check against (default: the project's, or the pack.mcmeta format)")
    scan = commands.add_parser("inventory", help="inspect installed JARs and bounded crash summaries (read-only)")
    scan.add_argument("--instance", type=Path, required=True)
    scan.add_argument("--hash", action="store_true", help="hash JAR bytes for an exact local pack snapshot")
    scan.add_argument("--output", type=Path, help="create a new report; never overwrite a file")
    scan.add_argument("--links", action="store_true", help="also check member references between the JARs (see: links)")
    link = commands.add_parser("links", help="predict NoSuchMethodError / AbstractMethodError / NoClassDefFoundError between "
                               "installed mods, and classes compiled for a newer Java than the game runs, from their class files (read-only)")
    link_source = link.add_mutually_exclusive_group(required=True)
    link_source.add_argument("--instance", type=Path, help="instance folder or name from: instances")
    link_source.add_argument("--mods-dir", type=Path, help="any folder of JARs, e.g. a copy of mods/ with an update applied")
    link.add_argument("--java", type=int, help="Java feature version the game runs on (class versions, multi-release JARs); default: "
                      "the instance's Java path, else the Java its Minecraft version requires; 21 for --mods-dir")
    link.add_argument("--json", action="store_true", help="print the full JSON report instead of the summary")
    flight = commands.add_parser("preflight", help="before launching: FML dependency failures (nested JARs included), mixin collisions "
                                 "between mods, what ended the last launch, and the link check (read-only)")
    flight_source = flight.add_mutually_exclusive_group(required=True)
    flight_source.add_argument("--instance", type=Path, help="instance folder or name from: instances")
    flight_source.add_argument("--mods-dir", type=Path, help="any folder of JARs, e.g. a copy of mods/ with a change applied")
    flight.add_argument("--minecraft", help="Minecraft version for minecraft dependency rows (default: the instance's)")
    flight.add_argument("--loader-version", help="NeoForge/Forge version for neoforge/forge dependency rows (default: the instance's)")
    flight.add_argument("--no-links", action="store_true", help="skip the class-file link check (the slow part)")
    flight.add_argument("--all", action="store_true", help="print every risk row in full (default: a count and the first 5 per kind)")
    flight.add_argument("--json", action="store_true", help="print the full JSON report instead of the summary")
    study = commands.add_parser("study", help="measure what finished mods ship before designing your own: per JAR the model cube and "
                                "bone counts, clips, textures, sounds, particles, mob and goal classes, boss bars, structures "
                                "(read-only; class headers only, nothing is executed)")
    study.add_argument("jars", type=Path, nargs="+", help="mod JAR files")
    study.add_argument("--mobs", type=int, default=6, help="mob rows listed per JAR in the summary (default 6)")
    study.add_argument("--json", action="store_true", help="print the full JSON report instead of the summary")
    lag = commands.add_parser("lag", help="server tick lag (slow mob AI, crops, machines at high FPS): read Can't-keep-up lines, a spark "
                              "profile, thread dumps and the instance's thread budget; names freezes and their cause (read-only)")
    lag.add_argument("--log", type=Path, help="latest.log, debug.log or a launcher console paste")
    lag.add_argument("--profile", type=Path, help="spark .sparkprofile (spark profiler start --thread *, stop --save-to-file)")
    lag.add_argument("--dumps", type=Path, nargs="+", help="jstack / jcmd Thread.print dumps (files or folders) taken during freezes")
    lag.add_argument("--instance", type=Path, help="instance folder: CPU threads, Distant Horizons and C2ME threads, distances, tick-heavy mods")
    lag.add_argument("--json", action="store_true", help="print the full JSON report instead of the summary")
    jar = commands.add_parser("jar", help="inspect mod IDs, versions, sides and dependency declarations")
    jar.add_argument("path", type=Path)
    jar.add_argument("--hash", action="store_true")
    init = commands.add_parser("init", help="create an owned mod project from the pinned official MDK")
    init.add_argument("path", type=Path)
    init.add_argument("--mod-id", required=True)
    init.add_argument("--package", required=True)
    init.add_argument("--name", required=True)
    target_options(init)
    init.add_argument("--with-tests", action="store_true", help="add isolated GameTests and a working recipe data provider (neoforge-1.21.1)")
    init.add_argument("--no-examples", action="store_true", help="start without the template's example block, item and tab; "
                      "with --with-tests keep only the test mod, arena, report and load/arena tests")
    init.add_argument("--no-git", action="store_true", help="do not make the new project a Git repository with a first commit (also MCFORGE_GIT=0)")
    init.add_argument("--description", help="the mod's description in its metadata (default: the name); replaces the template's example text")
    init.add_argument("--author", help="author name(s) for the mod metadata")
    asset = commands.add_parser("asset", help="generate free procedural textures, models, blockstates, lang and loot tables")
    asset.add_argument("path", type=Path)
    asset.add_argument("--id", action="append", dest="ids", default=[], metavar="ID:KIND", help="asset id and kind, e.g. ruby_block:block; repeatable")
    asset.add_argument("--style", choices=STYLES, default="auto")
    asset.add_argument("--size", type=int, choices=(16, 32), default=16)
    asset.add_argument("--force", action="store_true", help="overwrite existing generated files")
    add = commands.add_parser("add", help="add one piece of content: textures, models, data and (where a kit exists) Java")
    add.add_argument("path", type=Path)
    add.add_argument("kind", choices=CONTENT_KINDS)
    add.add_argument("name", help="lowercase id, e.g. ruby_block, ruby (toolset/armor), cave_boar, oak_chair")
    add.add_argument("--style", default="auto", help="palette: auto, " + ", ".join(sorted(PALETTES)))
    add.add_argument("--size", type=int, choices=(16, 32), default=16)
    add.add_argument("--tier", default="iron", help="tool/armor numbers start from vanilla: wood, stone, iron, diamond, netherite")
    add.add_argument("--repair", help="repair item id, e.g. minecraft:iron_ingot or mymod:ruby")
    add.add_argument("--shape", help="furniture: chair, table, stool, bench, shelf, cabinet, lamp, pedestal; mob: quadruped, biped, blob; item: ingot, gemstone, orb")
    add.add_argument("--hostile", action="store_true", help="mob attacks players")
    add.add_argument("--force", action="store_true", help="overwrite files this command generates")
    look = commands.add_parser("preview", help="render a block model, texture, Blockbench project or GeckoLib geometry to PNG without the game")
    look.add_argument("path", type=Path, help="project directory")
    look.add_argument("file", type=Path, help="block model .json, texture .png, .bbmodel or GeckoLib .geo.json")
    look.add_argument("--output", type=Path, help="PNG to write; default PROJECT/build/mcforge/previews/NAME.png")
    look.add_argument("--size", type=int, default=256, choices=(128, 256, 384, 512, 768, 1024), help="pixels per view")
    look.add_argument("--view", default="quarter", choices=("quarter", "front", "right", "back", "left", "top", "bottom", "sheet"),
                      help="camera (sides are the model's own); sheet: front, right, back / left, top, quarter at one scale")
    look.add_argument("--vanilla-light", action="store_const", const="vanilla", dest="light",
                      help="shade with the game's entity lighting (default for .geo.json)")
    look.add_argument("--texture", type=Path, help=".geo.json: texture PNG (default: the matching textures/entity PNG)")
    look.add_argument("--animation", type=Path, help=".geo.json: animation file to pose from")
    look.add_argument("--clip", help="animation name (full or last segment, e.g. walk)")
    look.add_argument("--time", type=float, default=0.0, help="seconds into the clip")
    bench = commands.add_parser("bbmodel", help="import a Blockbench project as a block model or an entity model class")
    bench.add_argument("path", type=Path, help="project directory")
    bench.add_argument("file", type=Path, help=".bbmodel file")
    bench_kind = bench.add_mutually_exclusive_group(required=True)
    bench_kind.add_argument("--block", metavar="ID")
    bench_kind.add_argument("--entity", metavar="ID")
    bench.add_argument("--force", action="store_true", help="replace a model class that was edited by hand")
    vox = commands.add_parser("voxel", help="implicit shapes -> voxel GeckoLib geometry, texture and Blockbench project (z-fighting-free blobs)")
    vox.add_argument("spec", type=Path, help="voxel spec JSON (example: templates/voxel/example.json)")
    vox_where = vox.add_mutually_exclusive_group(required=True)
    vox_where.add_argument("--project", type=Path, help="write geo/texture into the project's assets and the .bbmodel into blockbench/")
    vox_where.add_argument("--out", type=Path, help="write all files into this directory")
    vox.add_argument("--force", action="store_true", help="replace files this command generated")
    ground = commands.add_parser("ground", help="key the root bone so the lowest leg point sits at y = 0 in GeckoLib animation clips")
    ground.add_argument("animation", type=Path, help=".animation.json")
    ground.add_argument("--geo", type=Path, required=True, help="the model's .geo.json")
    ground.add_argument("--legs", required=True, help="comma-separated leg bones (their child bones count too)")
    ground.add_argument("--clips", required=True, help="comma-separated clip names (full or last segment, e.g. walk,run)")
    ground.add_argument("--root", default="root", help="bone to key (default root)")
    ground.add_argument("--fps", type=float, help="also sample at this rate (default: the clip's own keyframe times)")
    ground.add_argument("--output", type=Path, help="new file to write (default NAME.grounded.animation.json beside the input)")
    ground.add_argument("--force", action="store_true", help="replace an existing output file")
    shots = commands.add_parser("devshots", help="scaffold a development-only client screenshot run (NeoForge 1.21.1 test mod)")
    shots.add_argument("path", type=Path)
    shots.add_argument("--subject", help="entity id to photograph (default: the project's first mob, else minecraft:pig)")
    shots.add_argument("--force", action="store_true", help="replace the DevShots.java engine (DevScenes.java, your scene script, is kept)")
    devlog = commands.add_parser("devlog", help="gate the dev client log: script finished, no mod errors, no missing sounds/assets, trace rules")
    devlog.add_argument("path", type=Path, help="project directory")
    devlog.add_argument("--log", type=Path, help="log file (default: run-devshots/logs/latest.log or the newest receipt's client.log)")
    devlog.add_argument("--rules", type=Path, help="rules JSON (default: PROJECT/devlog-rules.json when present)")
    devlog.add_argument("--gate", help="run only this gate of the rules (default: all)")
    devlog.add_argument("--run", help="read an archived client run by its scenes and world (verify --client keeps "
                        "build/mcforge/logs/<scenes>-<world>.log), e.g. lay-flat or all-normal; checks with \"world\" skip other worlds")
    kit = commands.add_parser("kit", help="copy a Java kit for GeckoLib mobs: bonemath, trace, springs, layer, passes, actions, geomob, home, boss")
    kit.add_argument("path", type=Path, help="project directory")
    kit.add_argument("kit", choices=("bonemath", "trace", "springs", "layer", "passes", "actions", "geomob", "home", "boss"))
    kit.add_argument("--mob", help="geomob, home, boss: the mob's id, e.g. cave_stalker")
    kit.add_argument("--hitbox", help="geomob: WIDTHxHEIGHT in blocks (default 0.7x1.9)")
    kit.add_argument("--force", action="store_true", help="replace kit classes that already exist (generated gen/ placeholders are kept)")
    pipe = commands.add_parser("pipeline", help="scaffold a code-driven asset pipeline (model, texture, animation, sounds) for a GeckoLib mob")
    pipe.add_argument("path", type=Path, help="project directory")
    pipe.add_argument("--mob", required=True, help="the mob's id, e.g. cave_stalker")
    pipe.add_argument("--dir", type=Path, dest="directory", help="pipeline folder (default: asset-pipeline beside the project)")
    pipe.add_argument("--force", action="store_true", help="refresh lib/ and the entry script; mob/, palette.json and pipeline.json are kept")
    pipe.add_argument("--add", action="store_true", help="add another mob to an existing pipeline (mobs/NAME/, one shared lib)")
    pipe.add_argument("--example", nargs="?", const=DEFAULT_EXAMPLE, choices=EXAMPLES_AVAILABLE, metavar="NAME",
                      help=f"write a worked creature into mob/ instead of the blockout skeleton: {', '.join(EXAMPLES_AVAILABLE)} (default "
                           f"{DEFAULT_EXAMPLE}: smooth surfaces, horns, cards; wisp: voxel sculpt). To read for API usage: a "
                           "finished example anchors a new design to its body plan")
    pipe.add_argument("--layout", choices=["mobs", "primary"], help="mobs: every mob in its own mobs/NAME/ folder, the first one "
                      "too (on an existing flat pipeline: moves the first mob there); primary (default for new pipelines): the "
                      "first mob in mob/")
    audio = commands.add_parser("audio-check", help="sounds.json vs registered SoundEvents vs OGG files: format, duration, loudness")
    audio.add_argument("path", type=Path, help="project directory")
    audio.add_argument("--no-loudness", action="store_true", help="skip FFmpeg loudness measurement")
    audio.add_argument("--level", action="store_true", help="EBU R128 pass per file: integrated loudness against --target-lufs "
                       "(problem beyond --tolerance) and true peak; skipped with a hint when FFmpeg is absent")
    audio.add_argument("--target-lufs", type=float, default=-16.0, help="loudness target for --level (default -16 LUFS)")
    audio.add_argument("--tolerance", type=float, default=3.0, help="allowed deviation for --level in LU (default 3)")
    textures = commands.add_parser("texture-check", help="entity textures before the build: every glow mask has its base texture, "
                                   "the same size and a lit texel; a glow layer in the code has a mask")
    textures.add_argument("path", type=Path, help="project directory")
    check = commands.add_parser("model-check", help="find z-fighting (same-facing coplanar overlapping faces) in a .bbmodel, .geo.json or block model, or every model under a folder")
    check.add_argument("file", type=Path, help="model file, or a folder to walk (.bbmodel/.geo.json anywhere, .json under models/ or geo/)")
    check.add_argument("--eps", type=float, default=0.01, help="plane tolerance in pixels (default 0.01)")
    quick = commands.add_parser("quickstart", help="create a pinned project and generate starter assets in one command")
    quick.add_argument("path", type=Path)
    quick.add_argument("--mod-id", required=True)
    quick.add_argument("--package", required=True)
    quick.add_argument("--name", required=True)
    target_options(quick)
    quick.add_argument("--no-tests", action="store_true", help="skip the optional GameTest/datagen starter")
    quick.add_argument("--no-examples", action="store_true", help="no example block/item/tab or example tests (mob-only and other "
                       "projects that start from scratch); the test mod, arena and load/arena tests stay")
    quick.add_argument("--no-git", action="store_true", help="do not make the new project a Git repository with a first commit (also MCFORGE_GIT=0)")
    quick.add_argument("--description", help="the mod's description in its metadata (default: the name); replaces the template's example text")
    quick.add_argument("--author", help="author name(s) for the mod metadata")
    quick.add_argument("--style", choices=STYLES, default="auto")
    quick.add_argument("--size", type=int, choices=(16, 32), default=16)
    install = commands.add_parser("install", help="install or update this toolkit in a versionless local root")
    install.add_argument("--root", type=Path)
    install.add_argument("--force", action="store_true", help="replace an existing install; the replaced one becomes the backup")
    install.add_argument("--keep-backups", type=int, default=1, metavar="N",
                         help="backups kept beside the install after an update (default 1: the rollback); older ones are removed")
    gradle = commands.add_parser("gradle", help="run foreground Gradle tasks with the project's JDK and the shared Gradle cache; "
                                 "output goes to a log file, its path and the exit status are printed")
    gradle.add_argument("path", type=Path)
    gradle.add_argument("tasks", nargs="+")
    gradle.add_argument("--java-home", type=Path)
    for option in ("--stacktrace", "--offline", "--info", "--all", "--rerun-tasks"):
        gradle.add_argument(option, action="append_const", const=option, dest="gradle_options", default=[])
    gradle.add_argument("--log", type=Path, help="write to a new log file; default is a unique file in PROJECT/build/mcforge/logs")
    gradle.add_argument("--json", action="store_true", help="one JSON result (exit_code, log, failure tail) instead of progress lines")
    guide = commands.add_parser("guide", help="load just one focused agent reference (guide list shows bundled and local ones)")
    guide.add_argument("topic", help="one of: " + ", ".join(sorted(GUIDES)) + ", list, find, or a local guide name")
    guide.add_argument("section", nargs="*", help="only the sections about these words (after find: words to look for in every guide)")
    guide.add_argument("--full", action="store_true", help="a long guide whole instead of its outline")
    guide.add_argument("--json", action="store_true", help="the guide as JSON {topic, path, text} instead of plain text")
    search = commands.add_parser("search", help="query Modrinth, filtered to one loader and an exact Minecraft version")
    search.add_argument("query")
    search.add_argument("--minecraft", default="1.21.1")
    search.add_argument("--loader", default="neoforge", choices=("neoforge", "fabric", "forge", "quilt"),
                        help="loader the hits must support; default neoforge")
    sources = commands.add_parser("sources", help="literal search of local Java source directory or sources JAR")
    sources.add_argument("path", nargs="?", help="source path, or query when --project is used")
    sources.add_argument("query", nargs="?")
    sources.add_argument("--project", type=Path, help="resolve exact prepared project sources; omit query to print their location")
    sources.add_argument("--json", action="store_true", help="matches as one JSON object (a folder search prints text lines otherwise)")
    setup = commands.add_parser("setup-java", help="explicitly provision a verified local JDK (8, 17, 21 or 25)")
    setup.add_argument("--plan", action="store_true", help="resolve official package identity without downloading it")
    setup.add_argument("--major", type=int, choices=(8, 17, 21, 25), default=21, help="17: Forge 1.20.1; 21: NeoForge 1.21.x; 25: 26.x and Fabric Loom; 8: ForgeGradle 7 run tasks")
    aitools = commands.add_parser("ai-tools", help="pinned optional AI tools (Blockbench .bbmodel editing with or without the app; Minecraft source/mapping lookup; Spyglass pack validation): status, or --install to provision")
    aitools.add_argument("name", nargs="?", choices=("blockbench-headless", "blockbench-live", "minecraft-modding", "spyglass", "all"), help="tool to inspect or install; default: all")
    aitools.add_argument("--install", action="store_true", help="fetch the pin into the per-user ai-tools root (git commit built with npm, or release assets checked by sha256) and probe it over MCP stdio; blockbench-live also installs Blockbench when absent (Windows), registers its bridge plugin and proves a live connection (network; Node, plus git and npm for built tools)")
    aitools.add_argument("--force", action="store_true", help="with --install: move an existing install aside and replace it with the pin")
    tests = commands.add_parser("tests", help="add game-test wiring and a load smoke test to a NeoForge project before Minecraft 1.21.5 "
                                "(a project that has them gets only the TestFilter that verify --tests needs)")
    tests.add_argument("path", type=Path)
    libs = commands.add_parser("libs", help="catalog of popular libraries; resolve or add an exact release (network)")
    libs.add_argument("--loader", choices=("neoforge", "fabric", "forge", "quilt"))
    libs.add_argument("--minecraft")
    libs.add_argument("--category")
    libs.add_argument("--query")
    libs_mode = libs.add_mutually_exclusive_group()
    libs_mode.add_argument("--resolve", metavar="SLUG", help="newest Modrinth release for the project's loader and version")
    libs_mode.add_argument("--add", metavar="SLUG", help="write the resolved release into build.gradle")
    libs.add_argument("--project", type=Path, help="project for --resolve/--add")
    libs.add_argument("--version", dest="library_version", help="exact release for --add instead of the newest")
    libs.add_argument("--full", action="store_true", help="catalog rows with title, category, purpose, licence and page (large)")
    pack = commands.add_parser("pack", help="create a resource, data or shader pack (no compiled mod)")
    pack.add_argument("path", type=Path)
    pack.add_argument("--kind", required=True, choices=("resource", "data", "shader"))
    pack.add_argument("--name", required=True)
    pack.add_argument("--minecraft", default="1.21.1")
    pack.add_argument("--retexture", action="append", default=[], metavar="TEXTURE", help="vanilla texture path, e.g. block/stone; repeatable")
    pack.add_argument("--style", default="auto")
    pack.add_argument("--size", type=int, choices=(16, 32), default=16)
    pack.add_argument("--zip", action="store_true", help="also write PATH.zip")
    compat = commands.add_parser("packcompat", help="rewrite a resource pack's newer-format block/item models (and mismatched "
                                 "blockstates) into a small overlay pack placed above it, for an older game")
    compat.add_argument("pack", type=Path, help="resource pack ZIP or folder (read-only)")
    compat.add_argument("--minecraft", required=True, help="Minecraft version the pack is loaded by, e.g. 1.21.1")
    compat.add_argument("--mod-jar", type=Path, action="append", default=[], dest="mod_jars",
                        help="mod JAR whose own blockstates win where the pack's use other property names; repeatable")
    compat_where = compat.add_mutually_exclusive_group(required=True)
    compat_where.add_argument("--out", type=Path, help="folder to write the overlay pack into (refused inside a launcher instance)")
    compat_where.add_argument("--instance", type=Path, help="instance folder: plan resourcepacks/<pack>-compat there (write with --apply)")
    compat.add_argument("--apply", action="store_true", help="with --instance: write the overlay pack into the instance")
    route = commands.add_parser("plan", help="route a plain-language request to commands, guides and pitfalls; writes nothing")
    route.add_argument("request")
    caps = commands.add_parser("capabilities", help="list the commands of this version as JSON: brief by default, one command's "
                               "options with COMMAND, everything with --full")
    caps_command = caps.add_argument("name", nargs="?", metavar="COMMAND", help="show this command's options")
    caps.add_argument("--full", action="store_true", help="every command with every option (large)")
    commands.add_parser("targets", help="list the bundled loader/Minecraft targets and their pins")
    selftest = commands.add_parser("self-test", help="run the bundled offline tests in parallel; ends with a JSON verdict and a failures list")
    selftest.add_argument("--quick", action="store_true", help="skip the slow modules (asset pipeline builds, install copies); for iterating")
    selftest.add_argument("--jobs", type=int, default=0, metavar="N", help="parallel test processes (default: CPU count, at most 8)")
    selftest.add_argument("--serial", action="store_true", help="one unittest process with verbose output, as before 1.10")
    selftest.add_argument("--only", action="append", default=[], metavar="MODULE", help="run only this test module, e.g. test_links; repeatable")
    caps_command.choices = list(commands.choices)
    for name, command in commands.choices.items():
        # Every other command prints JSON already; a habitual --json must not be a usage error. Under --json an error
        # is one JSON envelope on stdout and stderr stays empty.
        if not any("--json" in action.option_strings for action in command._actions):
            command.add_argument("--json", action="store_true", help="JSON on stdout (the default here); errors as one JSON envelope on stdout")
    return cli


def main(argv=None) -> int:
    cli = parser()
    words = [str(word) for word in (sys.argv[1:] if argv is None else argv)]
    # Under --json a failure is one JSON envelope on stdout and stderr stays empty; without it the envelope goes to
    # stderr, apart from the command's own stdout.
    error_stream = sys.stdout if "--json" in words else sys.stderr
    try:
        args = cli.parse_args(argv)
    except UsageError as error:
        if error.command is None:
            # An unknown option is rejected by the root parser: name the command it was given to all the same.
            given = next((word for word in words if not word.startswith("-")), None)
            commands = next(action.choices for action in cli._actions if isinstance(action, argparse._SubParsersAction))
            if given in commands:
                error.command = given
                error.usage = " ".join(commands[given].format_usage().split()).removeprefix("usage: ")
        print(json.dumps(usage_error(error), ensure_ascii=False), file=error_stream)
        return 2
    # A mod file name outside the console's code page (a piped cp1252 stdout) must not end the command.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError, OSError):
            pass
    try:
        if getattr(args, "instance", None) is not None:
            # --instance accepts a bare instance name as written in plans (WooVoid), not only a full path.
            from .launchers import resolve_instance
            args.instance = resolve_instance(args.instance)
        if args.command in ("preview", "bbmodel"):
            # The documented call names the file as the project sees it (preview PROJECT blockbench/NAME.bbmodel).
            for name in ("file", "texture", "animation"):
                given = getattr(args, name, None)
                if given is not None and not given.exists() and (args.path / given).exists():
                    setattr(args, name, args.path / given)
        if args.command == "doctor":
            result = doctor(args.java_home, args.project)
            emit(result)
            return 0 if result["ready"] else 1
        if args.command == "updates":
            from .project import check_updates
            result = check_updates(args.path)
            emit(result)
            return 1 if result["errors"] else 0
        elif args.command == "verify":
            from .verification import check_receipt, verify_project
            if args.check and args.java_home:
                raise ValueError("--java-home selects a new run; it cannot be combined with --check")
            if args.check and (args.load or args.client or args.tests):
                raise ValueError("--load, --client and --tests start a new run; they cannot be combined with --check")
            if args.check:
                if args.repeat != 1:
                    raise ValueError("--repeat reruns the build; --check only rechecks the last receipt")
                emit(check_receipt(args.path))
            else:
                extra = {key: True for key in ("load", "client") if getattr(args, key)}
                if args.scenes and not args.client:
                    raise ValueError("--scenes filters the client run; use it with --client")
                if args.world and not args.client:
                    raise ValueError("--world chooses the client run's world; use it with --client")
                if args.scenes:
                    extra["scenes"] = args.scenes
                if args.world:
                    extra["world"] = args.world
                if args.tests is not None:
                    extra["tests"] = args.tests
                from .verification import VerificationFailed
                if not 1 <= args.repeat <= 200:
                    raise ValueError("--repeat takes 1 to 200 runs")
                runs = []
                for number in range(1, args.repeat + 1):
                    try:
                        result = verify_project(args.path, args.java_home, starter=args.starter, **extra)
                    except VerificationFailed as failure:
                        # The run started and failed: its report (failures: check, file, cause) is the result on stdout.
                        if args.repeat > 1:
                            failure.report["repeat"] = {"run": number, "of": args.repeat, "passed_before": number - 1, "run_ids": runs}
                        emit(failure.report)
                        if error_stream is sys.stderr:  # under --json the report on stdout is the whole answer
                            print(json.dumps({"error": failure.report["error"]}, ensure_ascii=False), file=sys.stderr)
                        return 2
                    runs.append(result.get("run_id"))
                if args.repeat > 1:
                    result["repeat"] = {"runs": args.repeat, "passed": args.repeat, "run_ids": runs}
                emit(result)
        elif args.command == "instances":
            from .launchers import discover
            if args.atlauncher:
                emit(discover("atlauncher", [args.atlauncher]))
            else:
                emit(discover(args.launcher, args.root))
        elif args.command == "deploy":
            from .launchers import deploy
            emit(deploy(args.path, args.instance, apply=args.apply, allow_mismatch=args.allow_mismatch, unverified=args.unverified,
                        allow_running=args.allow_running))
        elif args.command == "mod-add":
            from .modget import mod_add
            emit(mod_add(args.slug, instance=args.instance, mods_dir=args.mods_dir, minecraft=args.minecraft, loader=args.loader,
                         version=args.mod_version, apply=args.apply, allow_prerelease=args.allow_prerelease,
                         allow_mismatch=args.allow_mismatch, allow_running=args.allow_running))
        elif args.command == "worldpainter":
            from .worldpainter import export_world
            emit(export_world(args.heightmap, minecraft=args.minecraft, name=args.name, out=args.out, instance=args.instance,
                              apply=args.apply, scale=args.scale, levels_in=tuple(args.levels_in), levels_out=tuple(args.levels_out)))
        elif args.command == "packcheck":
            from .packcheck import packcheck
            result = packcheck(args.path, args.minecraft)
            emit(result)
            return 1 if result["problems"] else 0
        elif args.command == "inventory":
            from .inventory import inventory
            result = inventory(args.instance, args.hash)
            if args.links:
                from .links import check_instance
                try:
                    result["links"] = check_instance(args.instance)
                except ValueError as error:
                    result["links"] = {"error": str(error)}
            emit(result, args.output)
            return 1 if result["errors"] or any(jar["errors"] for jar in result["enabled"]) else 0
        elif args.command == "links":
            from .links import blocking, check_instance, check_mods_dir, summary_lines
            result = check_mods_dir(args.mods_dir, args.java) if args.mods_dir else check_instance(args.instance, args.java)
            if args.json:
                emit(result)
            else:
                print("\n".join(summary_lines(result)))
            return 1 if blocking(result) else 0
        elif args.command == "preflight":
            from .preflight import preflight, summary_lines as preflight_lines
            result = preflight(args.instance, args.mods_dir, args.minecraft, args.loader_version, links=not args.no_links)
            if args.json:
                emit(result)
            else:
                print("\n".join(preflight_lines(result, full=args.all)))
            return 1 if result["blocking"] else 0
        elif args.command == "study":
            from .study import study as study_run, summary_lines as study_lines
            result = study_run(args.jars)
            if args.json:
                emit(result)
            else:
                print("\n".join(study_lines(result, args.mobs)))
            return 1 if any(not jar["opened"] for jar in result["jars"]) else 0
        elif args.command == "lag":
            from .lag import run as lag_run, summary_lines as lag_lines
            if not (args.log or args.profile or args.dumps or args.instance):
                raise ValueError("lag needs at least one of --log, --profile, --dumps, --instance")
            result = lag_run(args.log, args.profile, args.instance, args.dumps)
            if args.json:
                emit(result)
            else:
                print("\n".join(lag_lines(result)))
            return 1 if result["findings"] else 0
        elif args.command == "jar":
            from .inventory import inspect_jar
            result = inspect_jar(args.path, args.hash)
            emit(result)
            return 1 if result["errors"] else 0
        elif args.command == "init":
            version, options = target_arguments(args)
            options |= {"git": False} if args.no_git else {}
            options |= {key: value for key, value in (("description", args.description), ("authors", args.author)) if value}
            emit(init_project(args.path, args.mod_id, args.package, args.name, version, with_tests=args.with_tests,
                              examples=not args.no_examples, **options))
        elif args.command == "asset":
            from .assets import generate_assets
            emit(generate_assets(args.path, parse_asset_specs(args.ids), style=args.style, size=args.size, force=args.force))
        elif args.command == "add":
            from .content import add_content
            emit(add_content(args.path, args.kind, args.name, style=args.style, size=args.size, tier=args.tier,
                             repair=args.repair, shape=args.shape, hostile=args.hostile, force=args.force))
        elif args.command == "preview":
            emit(preview_file(args.path, args.file, args.output, args.size, light=args.light, texture=args.texture,
                              animation=args.animation, clip=args.clip, time=args.time, view=args.view))
        elif args.command == "bbmodel":
            from .content import import_bbmodel
            emit(import_bbmodel(args.path, args.file, block=args.block, entity=args.entity, force=args.force))
        elif args.command == "voxel":
            from .voxel import write_voxel_model
            emit(write_voxel_model(args.spec, project=args.project, out=args.out, force=args.force))
        elif args.command == "ground":
            from .geckopose import ground_animations
            output = args.output or args.animation.with_name(args.animation.name.replace(".animation.json", "") + ".grounded.animation.json")
            guard_output(output)
            if output.exists() and not args.force:
                raise ValueError(f"{output} exists; pass --force to replace it")
            if output.resolve() == args.animation.resolve():
                raise ValueError("--output must differ from the input animation file")
            data, report = ground_animations(args.geo, args.animation, [b for b in args.legs.split(",") if b],
                                             [c for c in args.clips.split(",") if c], root=args.root, fps=args.fps)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
            emit(report | {"output": str(output)})
        elif args.command == "devshots":
            from .devshots import add_devshots
            emit(add_devshots(args.path, args.subject, force=args.force))
        elif args.command == "devlog":
            from .devlog import check_devlog
            result = check_devlog(args.path, args.log, args.rules, args.gate, args.run)
            emit(result)
            return 1 if result["problems"] else 0
        elif args.command == "kit":
            from .kit import add_kit
            hitbox = (0.7, 1.9)
            if args.hitbox:
                parts = args.hitbox.lower().split("x")
                if len(parts) != 2:
                    raise ValueError("--hitbox is WIDTHxHEIGHT in blocks, e.g. 0.9x2.0")
                hitbox = (float(parts[0]), float(parts[1]))
            emit(add_kit(args.path, args.kit, args.mob, force=args.force, hitbox=hitbox))
        elif args.command == "pipeline":
            from .pipeline import add_pipeline
            emit(add_pipeline(args.path, args.mob, args.directory, force=args.force, add=args.add, example=args.example,
                              layout=args.layout))
        elif args.command == "audio-check":
            from .audiocheck import check_audio
            result = check_audio(args.path, measure=not args.no_loudness, levels=args.level, target_lufs=args.target_lufs,
                                 tolerance=args.tolerance)
            emit(result)
            return 1 if result["problems"] else 0
        elif args.command == "model-check":
            from .modelcheck import check_path
            result = check_path(args.file, args.eps)
            emit(result)
            return 2 if result["status"] == "error" else 1 if result["status"] == "z_fighting" else 0
        elif args.command == "quickstart":
            version, options = target_arguments(args)
            options |= {"git": False} if args.no_git else {}
            options |= {key: value for key, value in (("description", args.description), ("authors", args.author)) if value}
            emit(quickstart_project(args.path, args.mod_id, args.package, args.name, version,
                                    with_tests=not args.no_tests, examples=not args.no_examples, style=args.style,
                                    size=args.size, **options))
        elif args.command == "install":
            from .install import install_toolkit
            emit(install_toolkit(args.root, args.force, args.keep_backups))
        elif args.command == "gradle":
            if not args.json:
                # stdout carries nothing else for this command, so its progress lines go there.
                return run_gradle(args.path, args.tasks, args.java_home, options=args.gradle_options, log_path=args.log, out=sys.stdout)
            import contextlib
            import io
            import uuid
            log = args.log or args.path / "build/mcforge/logs" / f"gradle-{uuid.uuid4().hex}.log"
            tail = io.StringIO()
            with contextlib.redirect_stderr(tail):
                code = run_gradle(args.path, args.tasks, args.java_home, options=args.gradle_options, log_path=log, out=io.StringIO())
            emit({"project": str(args.path), "tasks": args.tasks, "exit_code": code, "log": str(log),
                  "failure_tail": tail.getvalue().splitlines()[-40:] if code else []})
            return code
        elif args.command == "guide":
            if args.topic == "list":
                emit({"bundled": sorted(GUIDES), "local": {name: str(path) for name, path in sorted(local_guides().items())},
                      "local_folders": [str(folder) for folder in local_guide_dirs()]})
            elif args.topic == "find":
                if not args.section:
                    raise ValueError("guide find needs the words to look for, e.g. guide find glow mask")
                emit({"find": args.section, "sections": guide_find(args.section), "read": "guide TOPIC WORDS-OF-THE-SECTION"})
            elif args.json:
                path = ROOT / "docs" / GUIDES[args.topic] if args.topic in GUIDES else local_guides().get(args.topic)
                emit({"topic": args.topic, "path": str(path) if path else None, **guide_view(args.topic, args.section, args.full)})
            else:
                print(guide_view(args.topic, args.section, args.full)["text"])
        elif args.command == "search":
            emit(search_mods(args.query, args.minecraft, args.loader))
        elif args.command == "sources":
            if args.project:
                from .sources import resolve_sources
                if args.query is not None:
                    raise ValueError("Use sources --project PROJECT [QUERY], or sources SOURCE_PATH QUERY")
                source = resolve_sources(args.project)
                if args.path is None:
                    emit(source)
                    return 0
                codes, collected = [], ([] if args.json else None)
                for archive in source.get("sources", [source["source"]]):
                    if collected is None:
                        print(f"Source: {archive}", flush=True)
                    codes.append(search_sources(Path(archive), args.path) if collected is None
                                 else search_sources(Path(archive), args.path, collected))
                extra = {}
                if 0 not in codes:                           # not in the game or loader: say where in the libraries it is
                    from .sources import library_classes
                    extra = library_classes(Path(args.project), args.path)
                if collected is not None:
                    emit({"query": args.path, "results": collected} | extra)
                elif extra:
                    emit(extra)
                return 0 if 0 in codes or extra.get("library_classes") else max(codes)
            if args.path is None or args.query is None:
                raise ValueError("Use sources SOURCE_PATH QUERY or sources --project PROJECT [QUERY]")
            if args.json:
                collected = []
                code = search_sources(Path(args.path), args.query, collected)
                emit(collected[0])
                return code
            return search_sources(Path(args.path), args.query)
        elif args.command == "self-test":
            if args.serial:
                return subprocess.call([sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests"), "-v"], cwd=ROOT)
            from .selftest import run_tests
            result = run_tests(ROOT, quick=args.quick, jobs=args.jobs, only=args.only)
            emit(result)
            return 0 if result["status"] == "passed" else 1
        elif args.command == "texture-check":
            from .texturecheck import check_textures
            result = check_textures(args.path)
            emit(result)
            return 1 if result["problems"] else 0
        elif args.command == "ai-tools":
            from .aitools import install as ai_install, status as ai_status
            emit(ai_install(args.name, force=args.force) if args.install else ai_status(args.name))
        elif args.command == "setup-java":
            from .provision import setup_java
            emit(setup_java(args.plan, args.major) if args.major != 21 else setup_java(args.plan))
        elif args.command == "tests":
            from .workbench import add_load_tests
            emit(add_load_tests(args.path))
        elif args.command == "libs":
            from . import libs
            if args.resolve or args.add:
                if not args.project:
                    raise ValueError("--resolve and --add need --project PATH")
                if args.add:
                    emit(libs.add(args.project, args.add, args.library_version))
                else:
                    loader, minecraft, _ = libs._project_target(args.project)
                    emit(libs.resolve(args.resolve, loader, minecraft, args.library_version))
            else:
                emit(libs.list_libraries(args.loader, args.minecraft, args.category, args.query, full=args.full))
        elif args.command == "pack":
            from .packs import create_pack
            emit(create_pack(args.path, args.kind, args.name, args.minecraft, retexture=args.retexture, style=args.style,
                             size=args.size, archive=args.zip))
        elif args.command == "packcompat":
            from .packcompat import build
            emit(build(args.pack, args.minecraft, out=args.out, instance=args.instance, apply=args.apply, mod_jars=args.mod_jars))
        elif args.command == "plan":
            from .plan import plan
            emit(plan(args.request))
        elif args.command == "capabilities":
            emit(capabilities(args.name, full=args.full))
        elif args.command == "targets":
            from .targets import list_targets
            emit(list_targets())
        return 0
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130
    except Exception as error:
        # Exit 1 means "the command ran and found problems"; a command that could not run is always JSON on stderr and
        # exit 2. Bad input surfaces as these types; anything else is a bug and keeps its traceback.
        expected = (OSError, ValueError, LookupError, ArithmeticError, RuntimeError, TypeError, AttributeError, EOFError,
                    struct.error, subprocess.SubprocessError)
        if not isinstance(error, expected):
            import zipfile
            import zlib
            if not isinstance(error, (zlib.error, zipfile.BadZipFile)):
                raise
        if args.debug:
            import traceback
            traceback.print_exception(error, file=sys.stderr)
        print(json.dumps(run_error(error, args.command), ensure_ascii=False), file=error_stream)
        return 2


if __name__ == "__main__":
    sys.exit(main())
