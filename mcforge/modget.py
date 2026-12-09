"""`mod-add`: put a published mod from Modrinth into a launcher instance or any mods folder.

The version is chosen from Modrinth's own record for the target's loader and Minecraft version, the file is
refused unless its sha512 matches that record, and the plan names what it replaces and which required
dependencies the target lacks before anything is written. Like `deploy`, the write needs `--apply`, a closed
game, and moves whatever it replaces into a dated backup folder; the instance's deploy ledger records it.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import time
import urllib.parse
import urllib.request

from .inventory import inspect_jar

API = "https://api.modrinth.com/v2"
USER_AGENT = "minecraft-forge-toolkit (mod-add)"
LOADER_ALIASES = {"neoforge": "neoforge", "forge": "forge", "fabric": "fabric", "quilt": "quilt"}


def _get(url: str, timeout: int = 60):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except OSError as error:
        raise ValueError(f"Modrinth request failed ({url}): {error}") from error


def choose_version(versions: list[dict], allow_prerelease: bool = False) -> dict | None:
    """Newest release (by publish date); betas/alphas only when asked or when nothing else exists and asked."""
    ranked = sorted(versions, key=lambda row: row.get("date_published") or "", reverse=True)
    for row in ranked:
        if row.get("version_type") == "release":
            return row
    return ranked[0] if (ranked and allow_prerelease) else None


def safe_filename(name: str) -> bool:
    """A bare JAR file name: no folder parts, no drive, nothing that could leave the mods folder."""
    return (bool(name) and name.endswith(".jar") and Path(name).name == name and name not in (".", "..")
            and not any(mark in name for mark in ("/", "\\", ":", "..", "\x00")))


def primary_file(version: dict) -> dict:
    files = [row for row in version.get("files") or [] if row.get("filename", "").endswith(".jar")]
    if not files:
        raise ValueError(f"Modrinth version {version.get('version_number')} has no JAR file")
    chosen = next((row for row in files if row.get("primary")), files[0])
    if not safe_filename(chosen["filename"]):
        raise ValueError(f"refusing Modrinth file name {chosen['filename']!r}: not a bare .jar name")
    return chosen


def _sha512(path: Path) -> str:
    digest = hashlib.sha512()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def installed_projects(mods: Path) -> set[str]:
    """Modrinth project ids of the JARs in the folder, by file hash (one request); empty when the lookup fails."""
    hashes = [_sha512(path) for path in sorted(mods.glob("*.jar"))]
    if not hashes:
        return set()
    body = json.dumps({"hashes": hashes, "algorithm": "sha512"}).encode()
    request = urllib.request.Request(f"{API}/version_files", data=body, method="POST",
                                     headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            found = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return set()
    return {row.get("project_id") for row in found.values() if isinstance(row, dict)} - {None}


def _installed(mods: Path) -> dict:
    """mod id -> (file, version) for every readable JAR in the folder."""
    found = {}
    for path in sorted(mods.glob("*.jar")):
        try:
            for mod in inspect_jar(path)["mods"]:
                found.setdefault(mod["mod_id"], (path, mod.get("version")))
        except (OSError, ValueError, KeyError):
            continue
    return found


def _target(instance: Path | None, mods_dir: Path | None, minecraft: str | None, loader: str | None) -> dict:
    if instance:
        from .launchers import describe
        summary = describe(Path(instance))
        game_dir = Path(summary["game_dir"])
        mods = game_dir / "mods"
        minecraft = minecraft or summary.get("minecraft")
        loader = loader or (summary.get("loader") or {}).get("type")
        name = summary["name"]
    else:
        mods = Path(mods_dir).resolve()
        game_dir = mods.parent
        name = str(mods)
    if not mods.is_dir():
        raise ValueError(f"No mods folder at {mods}")
    loader = LOADER_ALIASES.get((loader or "").lower())
    if not minecraft or not loader:
        raise ValueError("The target's Minecraft version and loader are unknown; pass --minecraft and --loader")
    return {"name": name, "mods": mods, "game_dir": game_dir, "minecraft": minecraft, "loader": loader,
            "is_instance": bool(instance)}


def mod_add(slug: str, *, instance: Path | None = None, mods_dir: Path | None = None, minecraft: str | None = None,
            loader: str | None = None, version: str | None = None, apply: bool = False, allow_prerelease: bool = False,
            allow_mismatch: bool = False, allow_running: bool = False) -> dict:
    if bool(instance) == bool(mods_dir):
        raise ValueError("Give exactly one target: --instance INSTANCE or --mods-dir DIR")
    target = _target(instance, mods_dir, minecraft, loader)
    project = _get(f"{API}/project/{urllib.parse.quote(slug)}")
    query = urllib.parse.urlencode({"loaders": json.dumps([target["loader"]]),
                                    "game_versions": json.dumps([target["minecraft"]])})
    versions = _get(f"{API}/project/{urllib.parse.quote(slug)}/version?{query}")
    if version:
        versions = [row for row in versions if version in (row.get("version_number"), row.get("id"))]
    chosen = choose_version(versions, allow_prerelease or bool(version))
    if not chosen:
        raise ValueError(f"{project.get('title', slug)} has no {'matching ' if version else ''}release for "
                         f"{target['loader']} {target['minecraft']} on Modrinth"
                         + ("" if allow_prerelease else " (betas: --allow-prerelease)"))
    file = primary_file(chosen)
    installed = _installed(target["mods"])
    dependencies = []
    required = [row for row in chosen.get("dependencies") or []
                if row.get("dependency_type") == "required" and row.get("project_id")]
    # Installed JARs are matched to Modrinth projects by file hash; a slug that equals a mod id is the fallback for
    # JARs Modrinth does not know (other sites, local builds).
    projects = installed_projects(target["mods"]) if required else set()
    for row in required:
        dep = _get(f"{API}/project/{row['project_id']}")
        dep_slug = dep.get("slug", row["project_id"])
        present = (row["project_id"] in projects or dep_slug in installed or dep_slug.replace("-", "_") in installed)
        dependencies.append({"slug": dep_slug, "title": dep.get("title"), "status": "present" if present else "missing"})
    mismatch = [f"required dependency {row['slug']} is not in the target" for row in dependencies if row["status"] == "missing"]
    plan = {"mod": project.get("title", slug), "slug": slug, "license": (project.get("license") or {}).get("id"),
            "source": project.get("source_url"), "target": target["name"], "mods_dir": str(target["mods"]),
            "loader": target["loader"], "minecraft": target["minecraft"],
            "version": chosen.get("version_number"), "version_type": chosen.get("version_type"),
            "published": chosen.get("date_published"), "file": file["filename"], "size": file.get("size"),
            "sha512": file["hashes"]["sha512"], "dependencies": dependencies, "mismatch": mismatch, "applied": False,
            "note": "Close the game first. The mod loads on the next launch; run preflight on the target to check the set."}
    destination = target["mods"] / file["filename"]
    with tempfile.TemporaryDirectory(prefix="mcforge-modadd-") as scratch:
        download = Path(scratch) / file["filename"]
        request = urllib.request.Request(file["url"], headers={"User-Agent": USER_AGENT})
        if not file["url"].startswith("https://"):
            raise ValueError(f"refusing a non-HTTPS download: {file['url']}")
        digest = hashlib.sha512()
        try:
            with urllib.request.urlopen(request, timeout=300) as response, open(download, "wb") as handle:
                for block in iter(lambda: response.read(1 << 20), b""):
                    digest.update(block)
                    handle.write(block)
        except OSError as error:
            raise ValueError(f"download of {file['url']} failed: {error}") from error
        if digest.hexdigest() != file["hashes"]["sha512"]:
            raise ValueError(f"{file['filename']} does not match Modrinth's sha512; nothing was written")
        mod_ids = [mod["mod_id"] for mod in inspect_jar(download)["mods"]]
        plan["mod_ids"] = mod_ids
        same = [installed[mod_id][0] for mod_id in mod_ids if mod_id in installed]
        replaced = sorted({path for path in same})
        if destination.exists() and destination not in replaced:
            replaced.append(destination)
        unchanged = (len(replaced) == 1 and replaced[0] == destination
                     and hashlib.sha512(destination.read_bytes()).hexdigest() == file["hashes"]["sha512"])
        plan["replaces"] = [str(path) for path in replaced]
        if unchanged:
            plan.update(already_installed=True, replaces=[], next="Nothing to do: this exact file is installed")
            return plan
        backup = target["game_dir"] / "mcforge-backups" / time.strftime("%Y%m%d-%H%M%S")
        plan["backup"] = str(backup) if replaced else None
        running = None
        if target["is_instance"]:
            from .launchers import running_games
            running = running_games(target["game_dir"])
            plan["game_running"] = running if running is not None else "unknown"
        if not apply:
            plan["next"] = "Review the plan, then repeat with --apply"
            return plan
        if mismatch and not allow_mismatch:
            raise ValueError("Target lacks what the mod needs: " + "; ".join(mismatch) + ". Add those first, or pass --allow-mismatch")
        if running and not allow_running:
            raise ValueError(f"The game is running from this instance (java PID {', '.join(map(str, running))}); close it first, "
                             "or pass --allow-running")
        if replaced:
            backup.mkdir(parents=True)
            for path in replaced:
                shutil.move(str(path), str(backup / path.name))
        shutil.copy2(download, destination)
    if hashlib.sha512(destination.read_bytes()).hexdigest() != file["hashes"]["sha512"]:
        raise ValueError("Copied JAR differs from the verified download; restore from the backup folder")
    if target["is_instance"]:
        from .launchers import _record_deploy
        sha256 = hashlib.sha256(destination.read_bytes()).hexdigest()
        _record_deploy(target["game_dir"], mod_ids[0] if mod_ids else slug, destination, sha256,
                       Path(f"modrinth:{slug}@{chosen.get('version_number')}"))
    plan.update(applied=True, next=f"preflight --instance \"{target['name']}\"" if target["is_instance"]
                else f"preflight --mods-dir {target['mods']} --minecraft {target['minecraft']}")
    return plan
