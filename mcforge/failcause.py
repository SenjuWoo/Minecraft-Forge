"""The lines of a Gradle, game-test or client log that say why it failed.

A failed step used to end in "exited 1; see <log>": the cause sat in a file under a hashed run folder and the next
command was a reader for it. `failure_cause` pulls the few lines that name the cause so the failure message itself
carries them. Order: compiler errors, failed GameTests, mod-loading and mixin failures, the crash description and
its innermost exceptions, then Gradle's own "What went wrong" block."""

from __future__ import annotations

from pathlib import Path
import re

MAX_LINES = 8
MAX_GAMETESTS = 40
MAX_WIDTH = 300
MAX_LOG_BYTES = 32 * 1024 * 1024

JAVAC = re.compile(r"^(?:\[[^\]]*\]\s*)?(\S.*?\.(?:java|kt|groovy)):(\d+): error: (.+)$")
KOTLINC = re.compile(r"^e: (?:file:///)?(\S.*?\.kt):(\d+):\d+ (.+)$")
GAMETEST = re.compile(r"(?:\]: |^)([A-Za-z0-9_.:/$-]+) failed(?: at [^!]*)?! (.+)$")
FAILED_TESTS = re.compile(r"(\d+) required tests failed")
FAILED_NAME = re.compile(r"\]:\s+- (\S+)\s*$")
PATTERNS = (
    re.compile(r"Mixin apply for mod \S+ failed .*$"),
    re.compile(r"Critical injection failure: .*$"),
    re.compile(r"(?:Missing or unsupported mandatory dependencies|Mod loading has failed).*$"),
    re.compile(r"Mod ID: '[^']+', Requested by: '[^']+'.*$"),
    re.compile(r"Failed to (?:start the minecraft server|create mod instance|load datapacks).*$"),
    re.compile(r"MCFORGE-DEVSHOTS failed: .*$"),
    re.compile(r"^Description: .*$"),
)
THROWABLE = re.compile(r"^(?:Caused by: |Exception in thread \"[^\"]*\" )?((?:[a-zA-Z_][\w$]*\.)+[A-Z][\w$]*(?:Exception|Error|Throwable)(?:: .*)?)$")
# A game directory used for the first time: every server logs this once and goes on.
HARMLESS = "java.nio.file.NoSuchFileException: server.properties"
TIMESTAMP = re.compile(r"^\[[^\]]*\] \[[^\]]*\] (?:\[[^\]]*\]: )?")


def _cut(line: str) -> str:
    line = line.strip()
    return line if len(line) <= MAX_WIDTH else line[:MAX_WIDTH - 3] + "..."


def failure_cause(text: str, limit: int = MAX_LINES) -> list[str]:
    """Up to `limit` distinct lines that name the cause of a failed build, test or game run; empty when none is found."""
    found: list[str] = []
    later: list[str] = []
    throwables: list[str] = []
    seen: set[str] = set()   # every line in the three buckets: a list scan per line was quadratic on long logs

    def add(bucket, line):
        line = _cut(line)
        if line and line not in seen:
            seen.add(line)
            bucket.append(line)

    lines = text.splitlines()
    for index, raw in enumerate(lines):
        line = raw.rstrip()
        match = JAVAC.match(line)
        if match:
            add(found, f"{Path(match.group(1)).name}:{match.group(2)}: {match.group(3)}")
            continue
        match = KOTLINC.match(line)
        if match:
            add(found, f"{Path(match.group(1)).name}:{match.group(2)}: {match.group(3)}")
            continue
        match = GAMETEST.search(line)
        if match and "BUILD" not in line:
            add(found, f"GameTest {match.group(1)} failed: {match.group(2)}")
            continue
        match = FAILED_TESTS.search(line)
        if match:
            # The game-test server lists the failed names under this line; the messages are in the XML report.
            names = []
            for follow in lines[index + 1:index + 200]:
                item = FAILED_NAME.search(follow)
                if not item:
                    break
                names.append(item.group(1))
            shown = ", ".join(names[:6]) + (f", +{len(names) - 6} more" if len(names) > 6 else "")
            add(found, f"{match.group(1)} required GameTests failed: {shown}" if names else f"{match.group(1)} required GameTests failed")
            continue
        plain = TIMESTAMP.sub("", line)
        for pattern in PATTERNS:
            match = pattern.search(plain)
            if match:
                add(later, match.group(0))
                break
        else:
            match = THROWABLE.match(plain.strip())
            if match and match.group(1) != HARMLESS:
                add(throwables, match.group(1))
        if line.startswith("* What went wrong:"):
            block = []
            for follow in lines[index + 1:index + 8]:
                if follow.startswith("* ") or follow.startswith("BUILD FAILED"):
                    break
                if follow.strip() and not follow.lstrip().startswith((">", "Note:")) and ": error: " not in follow:
                    block.append(follow.strip())
            for item in block[:3]:
                add(later, item)
    # The innermost exception is the cause; the outermost is usually a wrapper. Keep the last two.
    # The buckets hold distinct lines, so nothing below can repeat.
    out = found[:limit]
    for line in later + throwables[-2:]:
        if len(out) >= limit:
            break
        out.append(line)
    return out


def log_cause(path: Path, limit: int = MAX_LINES) -> list[str]:
    """`failure_cause` of a log file; a missing, unreadable or oversized log gives no lines rather than an error."""
    try:
        path = Path(path)
        if path.stat().st_size > MAX_LOG_BYTES:
            with path.open("rb") as handle:
                handle.seek(-MAX_LOG_BYTES, 2)
                text = handle.read().decode("utf-8", errors="replace")
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return failure_cause(text, limit)


def gametest_failures(report: Path, limit: int = MAX_GAMETESTS) -> list[str]:
    """`name: message` of the failed cases in a GameTest XML report (the game-test server logs only their names).
    Past `limit` the last row names the report, the one file that holds the other messages."""
    import xml.etree.ElementTree as ET
    try:
        report = Path(report)
        raw = report.read_bytes() if report.stat().st_size <= 4 * 1024 * 1024 else b""
        if not raw or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            return []
        root = ET.fromstring(raw)
    except (OSError, ET.ParseError):
        return []
    rows = []
    for case in root.iter():
        if case.tag.rsplit("}", 1)[-1] != "testcase":
            continue
        for child in case:
            tag = child.tag.rsplit("}", 1)[-1]
            if tag in ("failure", "error", "skipped"):
                # A message of several lines becomes one row; of a stack trace only the first line says something.
                message = " ".join((child.get("message") or "").split()) or next(iter((child.text or "").strip().splitlines()), "")
                # The game writes a failed test with required = false as "skipped".
                name = f"GameTest {case.get('name', '?')}" + (" (not required)" if tag == "skipped" else "")
                rows.append(_cut(f"{name}: {message}" if message else f"{name} failed"))
                break
    return rows[:limit] + ([f"+{len(rows) - limit} more failed GameTests; every message is in {report}"] if len(rows) > limit else [])


def with_cause(message: str, log: Path, report: Path | None = None) -> str:
    """The failure message followed by the cause lines of its log, and of a GameTest report when one is given
    (one per line, indented)."""
    cause = log_cause(log)
    if report is not None:
        cause += [line for line in gametest_failures(report) if line not in cause]
    return message + "".join(f"\n  cause: {line}" for line in cause) if cause else message
