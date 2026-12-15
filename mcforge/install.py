"""Install or update the portable toolkit in a versionless local root.

The install is a plain file copy from the explicit product allowlist, followed
by an atomic directory swap. The previous install is kept as one timestamped
backup (the rollback); older backups are removed. No PATH, registry, launcher
or global Python settings are changed.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid

from . import __version__
from .product import product_files
from .workbench import ROOT


def default_root() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        return base / "Minecraft-Tools" / "Minecraft-Forge"
    return Path.home() / ".local/share/minecraft-forge"


def launcher_path(root: Path) -> Path:
    return root / ("Minecraft-Forge.cmd" if os.name == "nt" else "Minecraft-Forge")


def _write_launcher(stage: Path):
    # The launcher stays in the caller's folder, so a relative path means what the caller wrote; the
    # package is found through PYTHONPATH. -P keeps a folder named mcforge beside the caller off the
    # import path. No parenthesised blocks in the .cmd: a path or argument with ")" would end them early.
    if os.name == "nt":
        (stage / "Minecraft-Forge.cmd").write_text(
            "@echo off\n"
            "setlocal\n"
            "if defined PYTHONPATH set \"PYTHONPATH=%~dp0;%PYTHONPATH%\"\n"
            "if not defined PYTHONPATH set \"PYTHONPATH=%~dp0\"\n"
            "set \"MCFORGE_PYTHON=python\"\n"
            "if defined UABS_PYTHON set \"MCFORGE_PYTHON=%UABS_PYTHON%\"\n"
            "\"%MCFORGE_PYTHON%\" -P -m mcforge %*\n"
            "exit /b %ERRORLEVEL%\n",
            encoding="utf-8",
            newline="\r\n",
        )
    else:
        launcher = stage / "Minecraft-Forge"
        launcher.write_text(
            "#!/bin/sh\n"
            "root=\"$(cd \"$(dirname \"$0\")\" && pwd)\" || exit 1\n"
            "PYTHONPATH=\"$root${PYTHONPATH:+:$PYTHONPATH}\" exec \"${UABS_PYTHON:-python3}\" -P -m mcforge \"$@\"\n",
            encoding="utf-8",
            newline="\n",
        )
        launcher.chmod(0o755)


def _redirected_copies(folder: Path) -> list[Path]:
    """Copies of a top-level AppData folder inside a packaged app's private container.

    A packaged desktop app (MSIX) redirects a NEW top-level folder under %LOCALAPPDATA% or %APPDATA% to
    Packages/<app>/LocalCache/(Local|Roaming): the folder then exists for that app only and every other shell
    sees nothing. Writes inside a top-level folder that already exists for real are not redirected.
    """
    found = []
    for variable, cache in (("LOCALAPPDATA", "Local"), ("APPDATA", "Roaming")):
        base = os.environ.get(variable)
        if not base or os.path.normcase(str(folder.parent)) != os.path.normcase(str(Path(base))):
            continue
        packages = Path(os.environ.get("LOCALAPPDATA", "")) / "Packages"
        if packages.is_dir():
            found += [path for path in packages.glob(f"*/LocalCache/{cache}/{folder.name}") if path.is_dir()]
    return found


def ensure_real_dir(folder: Path) -> dict:
    """Create `folder` so every process sees it, also when this process runs inside a packaged app.

    Only a missing top-level folder directly under %LOCALAPPDATA% / %APPDATA% needs care (see `_redirected_copies`).
    It is created by a process started through WMI, which runs outside the container; without WMI the plain mkdir
    is used and a redirect is reported instead of installing where nobody else can find it.
    """
    result = {"path": str(folder), "created": False, "method": None}
    if folder.is_dir() and not _redirected_copies(folder):
        return result
    top_level = os.name == "nt" and any(
        os.environ.get(variable) and os.path.normcase(str(folder.parent)) == os.path.normcase(str(Path(os.environ[variable])))
        for variable in ("LOCALAPPDATA", "APPDATA"))
    before = set(_redirected_copies(folder)) if top_level else set()
    if before:
        raise ValueError(f"{folder} exists only inside a packaged app's private storage ({sorted(before)[0]}): "
                         "move that folder to the real location, or pass --root DIR outside AppData")
    if top_level and "'" not in str(folder):
        command = ("Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments "
                   f"@{{CommandLine='cmd /c mkdir \"{folder}\"'}} | Out-Null")
        try:
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                           capture_output=True, timeout=30, check=False)
            for _ in range(40):  # the WMI process is asynchronous
                if folder.is_dir():
                    break
                time.sleep(0.05)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if folder.is_dir() and not _redirected_copies(folder):
            return result | {"created": True, "method": "wmi"}
    folder.mkdir(parents=True, exist_ok=True)
    redirected = set(_redirected_copies(folder)) - before
    if redirected:
        copy = sorted(redirected)[0]
        try:
            copy.rmdir()  # the empty folder this call just made
        except OSError:
            pass
        raise ValueError(f"{folder} was redirected into a packaged app's private storage ({copy}); run the install "
                         "from a normal terminal once, or pass --root DIR outside AppData")
    return result | {"created": True, "method": "mkdir"}


def prune_backups(target: Path, keep: int, newest: Path | None = None) -> list[str]:
    """Remove all but the newest `keep` backups of this install root; returns the removed paths.

    `newest` is the backup this run just made: names carry a one-second stamp, so two installs in the same second
    sort by their random suffix and the fresh rollback could be the one removed.
    """
    prefix = target.name + ".bak-"
    backups = sorted(path for path in target.parent.iterdir() if path.is_dir() and path.name.startswith(prefix) and path != newest)
    if newest is not None and newest.is_dir():
        backups.append(newest)
    removed = []
    for path in backups[:max(0, len(backups) - keep)]:
        if (path / "local").exists():
            continue  # a backup that still holds user files is not ours to delete
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            removed.append(str(path))
    return removed


def sync_guides(source: Path, target: Path, stamp: str | None = None) -> list[str]:
    """Copy the source tree's private guides (local/guides/*.md, never packaged) into the install when their bytes
    differ; the replaced installed copy is kept beside it as <name>.md.bak-<stamp> (not read as a guide).

    An install from a checkout used to keep the previous install's local/ and never refresh these guides, so the
    installed `guide NAME` served an older copy than the one the owner edits. A release ZIP has no local/guides:
    nothing changes then. Returns the guide file names written.
    """
    folder = source / "local" / "guides"
    if not folder.is_dir():
        return []
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    written = []
    for guide in sorted(folder.glob("*.md")):
        if not guide.is_file():
            continue
        destination = target / "local" / "guides" / guide.name
        data = guide.read_bytes()
        if destination.is_file():
            if destination.read_bytes() == data:
                continue
            destination.replace(destination.with_name(f"{guide.name}.bak-{stamp}"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        written.append(guide.name)
    return written


def install_toolkit(root: Path | None = None, force: bool = False, keep_backups: int = 1) -> dict:
    """Copy the product to ``root``; replace an existing install only with force."""
    source = ROOT
    target = Path(root).expanduser().resolve() if root else default_root().resolve()
    if target == source or target in source.parents or (source in target.parents and (source / "local") not in target.parents):
        raise ValueError(f"Install root {target} must be outside the source tree {source} (not the tree, a folder in it or "
                         "a folder above it); use --root for a dedicated location")
    if target.exists() and not target.is_dir():
        raise ValueError(f"Install root {target} is a file; --root takes a folder")
    if keep_backups < 0:
        raise ValueError("--keep-backups must be 0 or more")
    if target.exists() and not force:
        raise ValueError(f"Install root already exists: {target}; pass --force to replace it")
    if target.exists() and not ((target / "mcforge").is_dir() or not any(target.iterdir())):
        raise ValueError(f"{target} is not a Minecraft Forge install (no mcforge/ inside); it is not replaced. "
                         "Pass --root for an empty or dedicated folder")
    made = ensure_real_dir(target.parent)
    stage = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=target.parent))
    backup = None
    kept_local = False
    try:
        files = product_files(source)
        for path in files:
            relative = path.relative_to(source)
            destination = stage / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
        _write_launcher(stage)
        if target.exists():
            backup = target.with_name(target.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
            target.rename(backup)
        stage.rename(target)
        # The previous install's local/ holds the Gradle cache, fetched templates and test scratch: keep it.
        if backup is not None and (backup / "local").is_dir():
            (backup / "local").rename(target / "local")
            kept_local = True
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        if backup is not None and not target.exists():
            backup.rename(target)
        raise
    guides = sync_guides(source, target)
    removed = prune_backups(target, keep_backups, backup)
    launcher = launcher_path(target)
    prefix = target.name + ".bak-"
    return {
        "root": str(target),
        "version": __version__,
        "files": len(files),
        "launcher": str(launcher),
        "backup": str(backup) if backup and backup.exists() else None,
        # One rollback is kept (--keep-backups N for more); older ones are removed and listed here.
        "backups": sorted(str(path) for path in target.parent.iterdir() if path.is_dir() and path.name.startswith(prefix)),
        "removed_backups": removed,
        "parent_created": made["method"],
        "kept": ["local"] if kept_local else [],
        "guides_synced": guides,
        "next": f"{launcher} doctor",
    }
