"""Build the portable toolkit from an explicit product allowlist.

No installed mods, local reports, Gradle caches or ownership ledgers enter it.
Every entry is hashed in the package manifest; archives use stable timestamps
and one host id, so the same commit gives the same bytes on every platform.

In a Git checkout only tracked files ship: an untracked file the allowlist
would match stops the build. The archive is built twice and compared, a build
receipt names the commit, and `dist/` keeps this release and the previous one
(`--no-prune` keeps everything).
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcforge import __version__
from mcforge.product import product_files
from mcforge.targets import verify_all_templates
from mcforge.workbench import verify_vendor

ARCHIVE = re.compile(r"Minecraft-Forge-(\d+)\.(\d+)\.(\d+)\.zip(?:\.sha256|\.receipt\.json)?")


def git_lines(root: Path, *arguments: str) -> list[str] | None:
    """NUL-separated Git output as UTF-8 names; None when the folder is not a checkout or Git is absent."""
    if not (root / ".git").exists():
        return None
    try:
        done = subprocess.run(["git", "-C", str(root), *arguments, "-z"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return [name for name in done.stdout.decode("utf-8", errors="surrogateescape").split("\0") if name]


def source_state(root: Path, names: list[str]) -> dict:
    """Commit and uncommitted product files of a checkout; refuses product files Git does not track."""
    tracked = git_lines(root, "ls-files")
    if tracked is None:
        return {"checkout": False}
    untracked = sorted(set(names) - set(tracked))
    if untracked:
        raise ValueError("Untracked files would ship; commit or remove them: " + ", ".join(untracked))
    status = git_lines(root, "status", "--porcelain", "--untracked-files=no") or []
    dirty = sorted(name for name in (entry[3:] for entry in status) if name in set(names))
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True)
    return {"checkout": True, "commit": head.stdout.strip() or None, "uncommitted": dirty}


def build_archive(payload: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(payload.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 10, 27, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            # ZipInfo records the build host (0 on Windows, 3 elsewhere): pin it so the bytes do not depend on it.
            info.create_system = 3
            archive.writestr(info, data)
    return buffer.getvalue()


def prune(dist: Path, keep: int = 2) -> list[str]:
    """Delete release archives, checksums and receipts of all but the newest `keep` versions that still have a ZIP."""
    versions: dict[tuple, list[Path]] = {}
    for path in dist.iterdir():
        match = ARCHIVE.fullmatch(path.name)
        if match and path.is_file():
            versions.setdefault(tuple(int(part) for part in match.groups()), []).append(path)
    with_zip = sorted(version for version, paths in versions.items() if any(path.suffix == ".zip" for path in paths))
    kept = set(with_zip[-keep:])
    removed = []
    for version, paths in sorted(versions.items()):
        if version not in kept:
            for path in sorted(paths):
                path.unlink()
                removed.append(path.name)
    return removed


def main(argv=None) -> int:
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("--no-prune", action="store_true", help="keep every older archive in dist/")
    args = cli.parse_args(argv or [])
    verify_vendor()
    # Every bundled template, not only the default one: a damaged archive must not reach a release.
    verify_all_templates()
    payload = {path.relative_to(ROOT).as_posix(): path.read_bytes() for path in product_files(ROOT)}
    if "skills/minecraft-forge/SKILL.md" not in payload:
        raise ValueError("Agent skill missing from toolkit source")
    source = source_state(ROOT, sorted(payload))
    payload["PACKAGE-MANIFEST.json"] = (json.dumps({"version": __version__, "files": {key: hashlib.sha256(data).hexdigest() for key, data in payload.items()}}, indent=2) + "\n").encode()
    data = build_archive(payload)
    if build_archive(payload) != data:
        raise ValueError("Two builds of the same payload differ; the archive is not reproducible on this Python")
    output = ROOT / "dist" / f"Minecraft-Forge-{__version__}.zip"
    output.parent.mkdir(exist_ok=True)
    output.write_bytes(data)
    checksum = hashlib.sha256(data).hexdigest()
    # LF on every platform so `sha256sum -c` works on Linux and macOS too.
    output.with_suffix(".zip.sha256").write_text(f"{checksum}  {output.name}\n", encoding="utf-8", newline="\n")
    result = {"archive": str(output), "sha256": checksum, "files": len(payload), "size_bytes": len(data), "source": source,
              "built_twice_identical": True}
    receipt = {key: value for key, value in result.items() if key != "archive"} | {
        "archive": output.name, "version": __version__, "python": sys.version.split()[0]}
    output.with_suffix(".zip.receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    result["removed"] = [] if args.no_prune else prune(output.parent)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except ValueError as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(2)
