"""Reject public-source hygiene defects before they reach a commit or release.

The scan covers files tracked by Git: ignored local reports, build outputs and
caches are not part of the public tree. Binary files are checked by path only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Each pattern is a defect with a concrete public consequence: a stale account
# link, an unexpanded manifest placeholder, a machine-local path or a
# credential-shaped string. Literal fragments are assembled so this file does
# not match its own scan.
FORBIDDEN_TEXT = {
    "stale legacy account link": re.compile("Shugoki" + "Fable"),
    "unexpanded manifest version": re.compile(r"0\.0" + "NONE"),
    # Either slash, single or JSON-escaped (doubled).
    "machine-local Windows path": re.compile(r"[A-Za-z]:[\\/]{1,2}Users[\\/]", re.IGNORECASE),
    "machine-local backup path": re.compile(r"[A-Za-z]:[\\/]{1,2}Backup[\\/]", re.IGNORECASE),
    "credential-shaped GitHub token": re.compile(
        r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})\b"
    ),
}

# Public text stays family-friendly: none of the blocked vocabulary in any tracked
# file. The words are stored as SHA-256 prefixes of lowercase whole words, so
# this file contains none of the words it rejects.
BLOCKED_WORD_HASHES = frozenset({
    "0033728f0fbc83a0", "01b3c1269215e1a0", "0508a634445d4016", "0add1fe38f967689", "0f28c4960d96647e", "102626eace2d1293",
    "12a667c9be6ff8f6", "22082517effcaaaa", "25390976ce87338a", "2a6060b5e21aacf2", "38136d6e343860f6", "3a7a3762ef7b56d0",
    "3f319f095c6630cd", "4140197ec7959b1c", "4ae1915834846378", "4bb60e47e119588e", "594810adcbee20bd", "6556c1a58444e10f",
    "6577be77529947bf", "6672b930d5d08ec0", "6b247754a7cbff78", "6ccffa4977d4246e", "6cd1442aa2721a94", "796e43a5a8cdb73b",
    "7e03b174115e2c78", "7e85c676fd97d370", "7f5a9ba14cb89dc2", "7fdc3e8038e87ff5", "83ebccea9fff4079", "8c5c04391361cbf4",
    "94a2b576a9f577e9", "98d44e13f455d916", "9a4eac2dfadaf64a", "9c5ba01ca08e6b8a", "9ddcab3ac3610db0", "a02d538d50989a60",
    "a368606514955567", "acf45488978d9ff4", "b29d65697289995a", "ba79229c14881e61", "c6603565c5159fbe", "cd2eb0837c9b4c96",
    "d516dbecbf6a8cb4", "d84f691fc4981d9d", "d92f4cf1e2d7e812", "e1b73076698c35dc", "e25e2951d83772d4", "e683679358a5aea3",
    "e99d55248f67be76", "ebec03d80c0d3bff", "eff26b18165ece9c", "f6952d6eef555ddd", "ff5ae7e8d206066d",
})
WORD = re.compile(r"[a-z]+")


def blocked_words(text: str, blocked=BLOCKED_WORD_HASHES) -> int:
    """Number of distinct whole words in text whose hash is on the blocked list."""
    return sum(1 for word in set(WORD.findall(text.lower()))
               if hashlib.sha256(word.encode()).hexdigest()[:16] in blocked)


# Public text names only the SenjuWoo account: the owner's machine user name and private folder layout never
# appear. Stored as SHA-256 prefixes of lowercase whole words / phrases, like the vocabulary above; the user name
# of the machine running the scan is checked as well.
IDENTITY_HASHES = frozenset({"97ab98874db123d8"})
IDENTITY_PHRASES = frozenset({"e4b952cf38a36228"})


def identity_leaks(text: str) -> list[str]:
    """Owner identity found in text: hashed user names, hashed folder phrases, this machine's user name."""
    tokens = WORD.findall(text.lower())
    words = set(tokens)
    found = [f"user name ({hashlib.sha256(word.encode()).hexdigest()[:8]})" for word in sorted(words)
             if hashlib.sha256(word.encode()).hexdigest()[:16] in IDENTITY_HASHES]
    phrases = {" ".join(pair) for pair in zip(tokens, tokens[1:])}
    found += [f"private folder name ({hashlib.sha256(p.encode()).hexdigest()[:8]})" for p in sorted(phrases)
              if hashlib.sha256(p.encode()).hexdigest()[:16] in IDENTITY_PHRASES]
    user = (os.environ.get("USERNAME") or os.environ.get("USER") or "").lower()
    if len(user) >= 4 and user.isalpha() and user not in {"runner", "user", "admin", "root", "build"} and user in words:
        found.append("this machine's user name")
    return found


class DuplicateKey(ValueError):
    """A JSON object names the same key twice: the parser keeps the last one and silently drops the other."""


def _no_duplicates(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise DuplicateKey(f"duplicate key {key!r}")
        seen[key] = value
    return seen


def duplicate_json_key(text: str) -> str | None:
    """The first duplicate key in a JSON document, or None (also None for text that is not JSON)."""
    try:
        json.loads(text, object_pairs_hook=_no_duplicates)
    except DuplicateKey as error:
        return str(error)
    except ValueError:
        return None
    return None


# Built mods, compiled classes, logs, environment files and stray archives are
# never source. The vendored MDK ZIP is the one allowed archive: package.py
# pins and verifies its bytes against vendor/manifest.json.
FORBIDDEN_SUFFIXES = {".jar", ".class", ".log", ".env", ".zip"}
FORBIDDEN_PARTS = {"local", "dist", "build", ".gradle", "__pycache__"}


def tracked_files(root: Path = ROOT) -> list[Path]:
    """Return tracked files, or raise if Git cannot list them."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"],
        check=True,
        capture_output=True,
    )
    # Decoded as UTF-8 here: the locale's code page would mangle a non-ASCII name and the file would go unscanned.
    return [root / name for name in result.stdout.decode("utf-8", errors="surrogateescape").split("\0") if name]


def scan(paths: list[Path], root: Path = ROOT, blocked=BLOCKED_WORD_HASHES) -> list[str]:
    """Return human-readable problems for the supplied files."""
    problems: list[str] = []
    for path in paths:
        relative = path.relative_to(root)
        if any(part in FORBIDDEN_PARTS for part in relative.parts):
            problems.append(f"{relative}: local or build output must not be tracked")
            continue
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            vendored = relative.parts[0] == "vendor" and path.suffix.lower() == ".zip"
            if not vendored:
                problems.append(f"{relative}: disallowed tracked file type")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # binary: checked by path only
        except OSError as error:
            problems.append(f"{relative}: tracked file cannot be read ({error.__class__.__name__})")
            continue
        for label, pattern in FORBIDDEN_TEXT.items():
            if pattern.search(text):
                problems.append(f"{relative}: {label}")
        count = blocked_words(text, blocked)
        if count:
            problems.append(f"{relative}: {count} word(s) not allowed in public text (blocked vocabulary)")
        problems += [f"{relative}: {leak} in public text; public text names only SenjuWoo" for leak in identity_leaks(text)]
        if path.suffix.lower() == ".json":
            duplicate = duplicate_json_key(text)
            if duplicate:
                problems.append(f"{relative}: {duplicate} (the first value is silently lost)")
    return problems


def main() -> int:
    try:
        files = tracked_files()
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"hygiene: cannot list tracked files: {error}", file=sys.stderr)
        return 2
    problems = scan(files)
    if problems:
        print("Release hygiene failed:", file=sys.stderr)
        for problem in problems:
            print(f"- {problem}", file=sys.stderr)
        return 1
    print(f"Release hygiene passed ({len(files)} tracked files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
