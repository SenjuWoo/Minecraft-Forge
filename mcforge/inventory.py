"""Read-only launcher and JAR metadata inspection; declarations are not compatibility proof."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import tomllib
import zipfile
import zlib


MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 50_000
MAX_METADATA_BYTES = 2 * 1024 * 1024
MAX_INSTANCE_BYTES = 16 * 1024 * 1024
MAX_CRASH_BYTES = 128 * 1024


def _bounded_read(path: Path, limit: int) -> bytes:
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"file exceeds {limit} byte inspection limit")
    return data


def _zip_read(archive: zipfile.ZipFile, name: str) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > MAX_METADATA_BYTES:
        raise ValueError(f"{name} exceeds metadata size limit")
    with archive.open(info) as handle:
        data = handle.read(MAX_METADATA_BYTES + 1)
    if len(data) > MAX_METADATA_BYTES:
        raise ValueError(f"{name} exceeds metadata read limit")
    return data


def _manifest(data: bytes) -> dict:
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    # Manifest continuation lines belong to the preceding attribute.
    text = text.replace("\n ", "")
    return dict(line.split(": ", 1) for line in text.split("\n\n", 1)[0].splitlines() if ": " in line)


def inspect_jar(path: Path, hash_file: bool = False) -> dict:
    """Inspect bounded metadata, never extract or execute an installed mod."""
    path = Path(path)
    # Nothing at the path is a usage error; a file that exists but cannot be read (or a dangling link) is a result row.
    if not path.exists() and not path.is_symlink():
        raise ValueError(f"No such file: {path}")
    result = new_result(str(path), path.name)
    try:
        result["size_bytes"] = path.stat().st_size
        if result["size_bytes"] > MAX_ARCHIVE_BYTES:
            raise ValueError("archive exceeds 512 MiB inspection limit")
        if hash_file:
            with path.open("rb") as handle:
                result["sha256"] = hashlib.file_digest(handle, "sha256").hexdigest()
        with zipfile.ZipFile(path) as archive:
            read_metadata(archive, result)
    except (OSError, ValueError, RuntimeError, NotImplementedError, EOFError, zlib.error, zipfile.BadZipFile, zipfile.LargeZipFile) as error:
        result["errors"].append(str(error))
    return result


def new_result(label: str, file: str) -> dict:
    return {"path": label, "file": file, "size_bytes": None, "metadata": [], "mods": [], "dependencies": [], "nested_jars": [],
            "mixins": [], "provides": [], "foreign_fabric_only": False, "errors": []}


def read_metadata(archive: zipfile.ZipFile, result: dict) -> dict:
    """Fill result (new_result shape) from an open archive: a JAR on disk or a nested JAR read into memory.
    Returns the parsed manifest. Raises for an archive that cannot be inspected at all."""
    if len(archive.infolist()) > MAX_ARCHIVE_ENTRIES:
        raise ValueError("archive has too many entries")
    names = archive.namelist()
    expected = ["META-INF/neoforge.mods.toml", "META-INF/mods.toml", "fabric.mod.json", "quilt.mod.json"]
    result["metadata"] = [name for name in expected if name in names]
    manifest = {}
    if "META-INF/MANIFEST.MF" in names:
        try:
            manifest = _manifest(_zip_read(archive, "META-INF/MANIFEST.MF"))
        except (ValueError, OSError, RuntimeError, zlib.error, zipfile.BadZipFile) as error:
            result["errors"].append(str(error))
    preferred = next((name for name in expected[:2] if name in names), None)
    # A multi-loader library may carry only fabric.mod.json and still be a (Neo)Forge library: FML reads the
    # manifest's FMLModType or a loader service (locator) instead of a mods.toml.
    native = sorted(name for name in names if name.startswith(("META-INF/services/net.neoforged.", "META-INF/services/net.minecraftforge.")))
    if manifest.get("FMLModType") or native:
        result["fml"] = {"mod_type": manifest.get("FMLModType"), "services": native}
    result["foreign_fabric_only"] = "fabric.mod.json" in names and preferred is None and "fml" not in result
    for name in result["metadata"]:
        if names.count(name) > 1:
            result["errors"].append(f"duplicate archive entry: {name}")
            continue
        try:
            raw = _zip_read(archive, name).decode("utf-8-sig")
            data = json.loads(raw) if name.endswith(".json") else tomllib.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("metadata root must be an object")
            if name.endswith(".toml"):
                if name != preferred:
                    continue
                for mod in data.get("mods", []):
                    if not isinstance(mod, dict) or not isinstance(mod.get("modId"), str):
                        raise ValueError("mods entries require modId")
                    version = mod.get("version")
                    if version == "${file.jarVersion}":
                        version = manifest.get("Implementation-Version", version)
                    result["mods"].append({
                        "mod_id": mod["modId"], "version": version,
                        "name": mod.get("displayName"), "side": None,
                        "description": str(mod.get("description", ""))[:1000],
                    })
                dependencies = data.get("dependencies", {})
                if not isinstance(dependencies, dict):
                    raise ValueError("dependencies must be a table")
                for owner, declarations in dependencies.items():
                    if not isinstance(declarations, list):
                        raise ValueError(f"dependencies.{owner} must be an array")
                    for dependency in declarations:
                        if not isinstance(dependency, dict):
                            raise ValueError("dependency must be a table")
                        # NeoForge defaults a dependency without `type` to required; Forge's mods.toml uses `mandatory`.
                        default = ("required" if dependency["mandatory"] else "optional") if "mandatory" in dependency else \
                            "required" if name == "META-INF/neoforge.mods.toml" else None
                        result["dependencies"].append({
                            "owner": owner, "mod_id": dependency.get("modId"),
                            "type": dependency.get("type", default),
                            "version_range": dependency.get("versionRange"),
                            "side": dependency.get("side"), "ordering": dependency.get("ordering"),
                            **({"reason": str(dependency["reason"])[:400]} if dependency.get("reason") else {}),
                        })
                result["mixins"].extend(entry.get("config") for entry in data.get("mixins", []) if isinstance(entry, dict) and entry.get("config"))
            else:
                if name == "quilt.mod.json" and "fabric.mod.json" in names:
                    continue  # Quilt loads fabric.mod.json when both are present
                # A multi-loader JAR: the (Neo)Forge view stays at the top level; what Fabric/Quilt read is kept
                # beside it under "fabric", so a Fabric instance sees its ids, provides and dependencies too.
                target = result if preferred is None else result.setdefault(
                    "fabric", {"mods": [], "provides": [], "dependencies": [], "mixins": []})
                block = _quilt_block(data) if name == "quilt.mod.json" else _fabric_block(data)
                for key, values in block.items():
                    target[key].extend(values)
        except (ValueError, UnicodeError, OSError, RuntimeError, TypeError, AttributeError, NotImplementedError, EOFError, zlib.error, zipfile.BadZipFile) as error:
            result["errors"].append(f"{name}: {error}")
    jarjar = "META-INF/jarjar/metadata.json"
    if jarjar in names:
        try:
            data = json.loads(_zip_read(archive, jarjar))
            entries = data.get("jars", [])
            if not isinstance(entries, list):
                raise ValueError("jars must be an array")
            for entry in entries:
                if not isinstance(entry, dict):
                    raise ValueError("nested JAR descriptor must be an object")
                result["nested_jars"].append({key: entry.get(key) for key in ("path", "identifier", "version")})
        except (ValueError, UnicodeError, OSError, RuntimeError, TypeError, AttributeError, NotImplementedError, EOFError, zlib.error, zipfile.BadZipFile) as error:
            result["errors"].append(f"{jarjar}: {error}")
    return manifest


def _quilt_block(data: dict) -> dict:
    """mods/provides/dependencies of a quilt.mod.json. Quilt ids may carry a Maven group ("group:id"); an entry is a
    string or {id, versions, optional}. An any-of entry (a list) is not evaluated."""
    loader = data.get("quilt_loader") or {}
    if not isinstance(loader.get("id"), str):
        raise ValueError("Quilt metadata requires quilt_loader.id")
    block = {"mods": [{"mod_id": loader["id"], "version": loader.get("version"),
                       "name": (loader.get("metadata") or {}).get("name"), "side": None,
                       "description": str((loader.get("metadata") or {}).get("description", ""))[:1000]}],
             "provides": [], "dependencies": [], "mixins": []}
    for entry in loader.get("provides") or []:
        provided = entry if isinstance(entry, str) else entry.get("id") if isinstance(entry, dict) else None
        if isinstance(provided, str) and provided:
            block["provides"].append({"mod_id": provided.rsplit(":", 1)[-1],
                                      "version": entry.get("version") if isinstance(entry, dict) else None})
    for key in ("depends", "breaks"):
        for entry in loader.get(key) or []:
            needed = entry if isinstance(entry, str) else entry.get("id") if isinstance(entry, dict) else None
            if not isinstance(needed, str) or not needed:
                continue
            details = entry if isinstance(entry, dict) else {}
            block["dependencies"].append({
                "owner": loader["id"], "mod_id": needed.rsplit(":", 1)[-1],
                "type": "recommends" if key == "depends" and details.get("optional") is True else key,
                "version_range": details.get("versions"), "side": None, "ordering": None,
                **({"reason": str(details["reason"])[:400]} if details.get("reason") else {})})
    return block


def _fabric_block(data: dict) -> dict:
    """mods/provides/dependencies/mixins of a fabric.mod.json."""
    if not isinstance(data.get("id"), str):
        raise ValueError("Fabric metadata requires id")
    block = {"mods": [{"mod_id": data["id"], "version": data.get("version"), "name": data.get("name"),
                       "side": data.get("environment", "*"), "description": str(data.get("description", ""))[:1000]}],
             "provides": [], "dependencies": [], "mixins": []}
    for provided in data.get("provides") or []:
        if isinstance(provided, str) and provided:
            block["provides"].append({"mod_id": provided, "version": data.get("version")})
    for key in ("depends", "recommends", "suggests", "breaks", "conflicts"):
        for dependency, constraint in data.get(key, {}).items():
            block["dependencies"].append({"owner": data["id"], "mod_id": dependency, "type": key,
                                          "version_range": constraint, "side": None, "ordering": None})
    block["mixins"].extend(entry if isinstance(entry, str) else entry.get("config")
                           for entry in data.get("mixins", []) if isinstance(entry, (str, dict)))
    return block


def _instance_summary(instance: Path) -> dict:
    result = {"path": str(instance), "name": instance.name, "minecraft": None, "loader": {}, "java_major": None, "errors": []}
    try:
        data = json.loads(_bounded_read(instance / "instance.json", MAX_INSTANCE_BYTES))
        launcher = data.get("launcher", {})
        loader = launcher.get("loaderVersion") or {}
        result.update({
            "name": launcher.get("name", instance.name),
            "minecraft": launcher.get("version") or data.get("id"),
            "loader": {"type": loader.get("type"), "version": loader.get("version")},
            "java_major": (data.get("javaVersion") or {}).get("majorVersion"),
        })
    except (OSError, ValueError, TypeError, AttributeError) as error:
        result["errors"].append(f"instance.json: {error}")
    return result


def discover_instances(atlauncher: Path) -> list[dict]:
    """List instance descriptors without reading accounts or launcher credentials."""
    directory = Path(atlauncher) / "instances"
    return [_instance_summary(path) for path in sorted(directory.iterdir()) if path.is_dir() and (path / "instance.json").is_file()]


def _crashes(instance: Path) -> list[dict]:
    directory = instance / "crash-reports"
    if not directory.is_dir():
        return []
    def modified(path):  # one report that cannot be stat'ed sorts last instead of aborting the inventory
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return -1
    reports = sorted(directory.glob("*.txt"), key=modified, reverse=True)[:3]
    summaries = []
    for path in reports:
        summary = {"file": path.name, "description": None, "exception": None, "signals": []}
        try:
            with path.open("rb") as handle:
                text = handle.read(MAX_CRASH_BYTES).decode("utf-8", errors="replace")
            for line in text.splitlines():
                if line.startswith("Description: "):
                    summary["description"] = line[13:413]
                if summary["exception"] is None and re.match(r"^(?:[\w$]+\.)+[\w$]*(?:Exception|Error)(?::|$)", line):
                    summary["exception"] = line[:400]
                if "Failure message:" in line:
                    summary["signals"].append(line.strip()[:400])
                    if len(summary["signals"]) >= 5:
                        break
        except OSError as error:
            summary["error"] = str(error)
        summaries.append(summary)
    return summaries


def inventory(instance: Path, hash_files: bool = False) -> dict:
    """Inventory actual files, independently of potentially stale launcher listings."""
    instance = Path(instance)
    if not instance.is_dir():
        raise ValueError(f"No such instance folder: {instance}")
    from .launchers import describe, game_dir
    result = _instance_summary(instance) if (instance / "instance.json").is_file() else describe(instance)
    result["instance"] = result.pop("path")
    mods = game_dir(instance) / "mods"
    instance = game_dir(instance)
    result["enabled"] = [inspect_jar(path, hash_files) for path in sorted(mods.glob("*.jar"))]
    if not mods.is_dir():
        result["errors"].append("mods directory does not exist")
    disabled = instance / "disabledmods"
    result["disabled"] = sorted(path.name for path in disabled.iterdir() if path.is_file()) if disabled.is_dir() else []
    result["disabled"].extend(sorted(path.name for path in mods.glob("*.disabled")))
    providers: dict[str, list[str]] = {}
    for jar in result["enabled"]:
        for mod_id in {mod["mod_id"] for mod in jar["mods"]}:
            providers.setdefault(mod_id, []).append(jar["file"])
    result["duplicates"] = [{"mod_id": mod_id, "files": files} for mod_id, files in sorted(providers.items()) if len(files) > 1]
    result["foreign_fabric_only"] = [jar["file"] for jar in result["enabled"] if jar["foreign_fabric_only"]]
    platform = {"loader": (result.get("loader") or {}).get("type"), "loader_version": (result.get("loader") or {}).get("version"),
                "minecraft": result.get("minecraft")}
    result["dependency_problems"] = dependency_problems(result["enabled"], platform)
    result["deployed_missing"] = deployed_missing(instance, result["enabled"])
    result["crashes"] = _crashes(instance)
    from .preflight import last_launch
    result["last_launch"] = last_launch(instance)
    # A report older than the log that does not describe the log's failure belongs to an earlier launch.
    failed = result["last_launch"] and result["last_launch"]["kind"] not in ("clean", "unknown")
    for crash in result["crashes"]:
        if failed and crash["file"] in result["last_launch"]["stale_reports"]:
            crash["stale"] = True
    return result


def deployed_missing(game_dir: Path, jars: list[dict]) -> list[dict]:
    """Mods that deploy put into this instance (mcforge-deployed.json) and that no enabled JAR provides any more."""
    try:
        ledger = json.loads((Path(game_dir) / "mcforge-deployed.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    present = {mod["mod_id"] for jar in jars for mod in jar["mods"]}
    return [{"mod_id": mod_id, **entry} for mod_id, entry in sorted(ledger.items()) if mod_id not in present]


def dependency_problems(jars: list[dict], platform: dict | None = None, side: str = "client") -> list[dict]:
    """Dependency rows of the loader's own check (preflight.resolve_dependencies) for inspected JARs: required mods
    nobody provides (nested JARs read, not guessed), versions outside the declared range (minecraft and the loader
    included when the platform versions are known), incompatible and discouraged mods. "nested?" remains only for a
    nested archive that could not be read."""
    from .preflight import resolve_dependencies
    return resolve_dependencies([jar["path"] for jar in jars], platform, side)
