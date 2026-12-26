"""Run project checks and bind their evidence to the current inputs and outputs.

Receipts and logs stay under the owned project's build/mcforge directory. A
previous passing XML file never substitutes for a new test run.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import uuid
import xml.etree.ElementTree as ET

from . import __version__
from .failcause import gametest_failures, with_cause
from .inventory import MAX_ARCHIVE_BYTES, MAX_METADATA_BYTES, inspect_jar
from .workbench import check_gradle_context, check_java, digest, guard_output, read_json, run_gradle, select_java


def _now():
    return datetime.now(timezone.utc).isoformat()


def _plain(path: Path, project: Path):
    for part in (path, *path.parents):
        if part.is_symlink() or (part.exists() and getattr(part.lstat(), "st_file_attributes", 0) & 0x400):
            raise ValueError(f"Verification does not follow links: {path}")
        if part == project:
            break


def _relative(project: Path, name: str) -> Path:
    parts = PurePosixPath(name)
    if parts.is_absolute() or ".." in parts.parts or "\\" in name or ":" in name:
        raise ValueError("Unsafe evidence path")
    path = project.joinpath(*parts.parts)
    _plain(path, project)
    return path


def _hashes(project: Path, roots: list[str]) -> dict:
    files = []
    for name in roots:
        path = _relative(project, name)
        if path.is_dir():
            for base, directories, entries in os.walk(path, followlinks=False):
                directories[:] = sorted(d for d in directories if d not in {".cache", "__pycache__"})
                for child in directories + sorted(entries):
                    candidate = Path(base) / child
                    _plain(candidate, project)
                    if candidate.is_file():
                        files.append(candidate)
        elif path.is_file():
            files.append(path)
    files = sorted(set(files))
    if len(files) > 10000 or sum(p.stat().st_size for p in files) > MAX_ARCHIVE_BYTES:
        raise ValueError("Verification inputs exceed the 10000-file/512 MiB budget")
    return {p.relative_to(project).as_posix(): digest(p) for p in files}


def _own_repo_git(project: Path) -> str | None:
    """git executable when the project is the top of its own work tree, else None.

    Ignore filtering must only apply to the project's own repository: a project
    that merely sits inside a parent repository (a test temp folder, say) would
    otherwise see every file of its own swallowed by the parent's .gitignore.
    """
    git = shutil.which("git")
    if not git:
        return None
    try:
        done = subprocess.run([git, "-C", str(project), "rev-parse", "--show-toplevel"],
                              capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    top = done.stdout.decode("utf-8", "replace").strip()
    if os.path.normcase(str(Path(top).resolve())) != os.path.normcase(str(project.resolve())):
        return None
    return git


def _git_ignored(project: Path, git: str | None) -> set[str]:
    """Every untracked path (posix, to the project) that the project's own git ignores, from one git call.

    ``status --ignored=matching`` names an ignored folder once (no trailing slash here)
    and lists ignored files one by one inside a folder that is not itself ignored, also
    an untracked one; a folder that holds a tracked file is entered, so a force-added
    file stays a verification input. (``ls-files --others --ignored --directory`` omits
    ignored files inside untracked folders.) Any git failure means "nothing ignored":
    the walk then behaves exactly as it did before ignore awareness.
    """
    if not git:
        return set()
    try:
        done = subprocess.run([git, "--no-optional-locks", "-C", str(project), "status", "--porcelain=v1", "-z",
                               "--ignored=matching", "--untracked-files=all", "--ignore-submodules=all"],
                              capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return set()
    if done.returncode != 0:
        return set()
    ignored, tokens = set(), iter(done.stdout.decode("utf-8", "replace").split("\0"))
    for token in tokens:
        if token.startswith("!! "):
            ignored.add(token[3:].rstrip("/"))
        elif token[:1] in "RC" and len(token) > 3:
            next(tokens, None)   # a rename or copy carries its source path as the next field
    return ignored


def _glob_regex(pattern: str) -> re.Pattern:
    """One gitignore glob (leading slash already stripped) as a regex over a posix path."""
    out, i, n = [], 0, len(pattern)
    while i < n:
        char = pattern[i]
        if char == "*":
            if pattern[i:i + 2] == "**":
                if pattern[i:i + 3] == "**/":
                    out.append("(?:.*/)?")
                    i += 3
                else:
                    out.append(".*")
                    i += 2
            else:
                out.append("[^/]*")
                i += 1
        elif char == "?":
            out.append("[^/]")
            i += 1
        elif char == "[":
            j = i + 1
            if j < n and pattern[j] == "!":
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 1
            if j >= n:
                out.append(re.escape("["))
                i += 1
            else:
                stuff = pattern[i + 1:j].replace("\\", "\\\\")
                out.append("[" + ("^" + stuff[1:] if stuff.startswith("!") else stuff) + "]")
                i = j + 1
        elif char == "\\" and i + 1 < n:
            out.append(re.escape(pattern[i + 1]))
            i += 2
        else:
            out.append(re.escape(char))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def _link_dir_ignored(project: Path, rel: str) -> bool:
    """Whether the project's own ignore patterns ignore the directory at rel (posix, to the project).

    git check-ignore will not match a symlink-to-folder against a dir-only pattern on
    Linux (the link is not a directory to git, and a child path through the link resolves
    outside the work tree), so a link folder is decided here from the pattern files
    themselves: .git/info/exclude, then each .gitignore from the root down to the folder's
    parent, last match wins. Only folders are evaluated: every candidate here is a directory.
    """
    parts = rel.split("/")

    def git_dir() -> Path:
        dotgit = project / ".git"
        try:
            if dotgit.is_file():
                text = dotgit.read_text(encoding="utf-8", errors="replace").strip()
                if text.startswith("gitdir:"):
                    target = Path(text.split(":", 1)[1].strip())
                    return target if target.is_absolute() else project / target
        except OSError:
            pass
        return dotgit

    sources = [(0, git_dir() / "info" / "exclude")]
    sources += [(depth, project.joinpath(*parts[:depth]) / ".gitignore") for depth in range(len(parts))]
    verdict = False
    for base_depth, path in sources:
        try:
            lines = path.read_bytes()[:1_000_000].decode("utf-8", "replace").splitlines()
        except OSError:
            continue
        candidates = ["/".join(parts[base_depth:k]) for k in range(base_depth + 1, len(parts) + 1)]
        for line in lines:
            line = line.rstrip()
            if not line.strip() or line.startswith("#"):
                continue
            negated = line.startswith("!")
            pattern = line[1:] if negated else line
            anchored = pattern.startswith("/")
            pattern = pattern.lstrip("/")
            if pattern.endswith("/"):
                pattern = pattern[:-1]
            anchored = anchored or "/" in pattern
            if not pattern:
                continue
            regex = _glob_regex(pattern)
            if anchored:
                matched = any(regex.match(candidate) for candidate in candidates)
            else:
                matched = any(regex.match(candidate.rsplit("/", 1)[-1]) for candidate in candidates)
            if matched:
                verdict = not negated
    return verdict


def _inputs(project: Path) -> dict:
    from .project import _without_comments
    files = []
    ledgers = {"STATE.md", "PLAN.md", "VALIDATION.md", "WORKSPACE_OWNERSHIP.md"}
    git = _own_repo_git(project)
    # One git call lists every ignored untracked path; asking per directory cost a process each.
    git_ignored = _git_ignored(project, git)
    for base, directories, entries in os.walk(project, followlinks=False):
        relative = Path(base).relative_to(project)
        directories[:] = sorted(name for name in directories
                                if name != "__pycache__"
                                and not (relative in {Path("."), Path("buildSrc"), Path("build-logic")}
                                         and name in {".git", ".gradle", "build"})
                                # Game directories of runs (run/, run-data/, run-gametest/, run-devshots/ ...).
                                and not (relative == Path(".") and (name == "run" or name.startswith("run-")))
                                and not (relative == Path("src") and name == "generated"))
        # Git-ignored working folders (a reference extract, a nested worktree, a junction
        # to either) are not verification inputs: prune them before the link check and
        # before they eat the file budget. A link that is not ignored still refuses.
        ignored = {rel for rel in ((relative / name).as_posix() for name in directories + entries) if rel in git_ignored}
        if git is not None:
            # git does not list a link to a folder under a dir-only pattern ("linked/"): it is no
            # directory to git. Decide those links from the pattern files (see _link_dir_ignored).
            for name in directories:
                rel = (relative / name).as_posix()
                path = Path(base) / name
                if rel not in ignored and (path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400) \
                        and _link_dir_ignored(project, rel):
                    ignored.add(rel)
        if ignored:
            directories[:] = [name for name in directories if (relative / name).as_posix() not in ignored]
        for name in directories + sorted(entries):
            if (relative / name).as_posix() in ignored:
                continue
            path = Path(base) / name
            _plain(path, project)
            if not path.is_file() or (relative == Path(".") and name in ledgers):
                continue
            files.append(path.relative_to(project).as_posix())
            if len(files) > 10000:
                raise ValueError("Verification inputs exceed the 10000-file/512 MiB budget")
            if path.suffix not in {".gradle", ".kts"}:
                continue
            if path.stat().st_size > MAX_METADATA_BYTES:
                raise ValueError("Build script exceeds inspection limit")
            text = _without_comments(path.read_text(encoding="utf-8-sig"))
            if (re.search(r"\bincludeBuild\s*(?:\(|['\"])", text)
                    or (name.startswith("settings.gradle") and re.search(r"\binclude\s*(?:\(|['\"])", text))
                    or re.search(r"\bapply\s*(?:\(\s*)?from\s*[:=]", text)):
                raise ValueError("Verification supports one project without external included/applied build scripts")
            # Arbitrary Groovy cannot be evaluated safely; literal filesystem inputs must remain local.
            for match in re.finditer(r"(['\"])((?:\\.|(?!\1)[^\\])*)\1", text, re.DOTALL):
                value = match[2].replace("\\", "/")
                # A lone "/" (a separator passed to replace or split) is not a path; "/opt/x" and "C:/x" are.
                if (".." in value.split("/") or re.match(r"/[^/\s]", value) or re.match(r"[A-Za-z]:/", value)
                        or (value.startswith("file:/") and not value.startswith("file://${project.projectDir}/"))):
                    raise ValueError(f"Verification requires project-local file inputs: {name} holds the external path "
                                     f"{match[2][:120]!r}; use a path inside the project (for example file('libs/x.jar'))")
    return _hashes(project, files)


def _generated(project: Path) -> dict:
    return _hashes(project, ["src/generated"])


def _project_info(project: Path) -> dict:
    from .project import inspect_project
    check_gradle_context(project)
    info = inspect_project(project)
    if info.get("errors") or info.get("drift") or info.get("lock_status") in {"drift", "unresolved"}:
        found = info.get("errors") or info.get("drift") or [f"lock status {info.get('lock_status')}"]
        raise ValueError("Project inspection failed: " + "; ".join(str(item) for item in found)
                         + f" (details: doctor --project {project})")
    return info


# The headless game-test server loads the mod, freezes registries and reads its data pack, then exits.
LOAD_TASKS = {"neoforge-mdg": ["runGameTestServer"], "forge-fg": ["runGameTestServer"]}


def _steps(family: str, lock: dict, load: bool) -> list[tuple[str, list[str]]]:
    if lock.get("with_tests"):
        return [("datagen", ["runData"]), ("tests-build", ["runGameTestServer", "build"])]
    steps = [("datagen", ["runData"])] if family == "neoforge-mdg" else []
    # Fabric's official test wiring makes `build` run the game-test server itself.
    steps.append(("tests-build" if lock.get("game_tests") == "fabric" else "build", ["build"]))
    if load and family in LOAD_TASKS:
        from .workbench import needs_load_test
        if needs_load_test(dict(lock, family=family)):
            # Before 1.21.5 the game refuses to start a game-test server that has no tests.
            raise ValueError(f"NeoForge on Minecraft {lock.get('minecraft')} needs one game test to boot its test server: "
                             "run `tests PROJECT`, then `verify PROJECT`")
        steps.append(("server-load", LOAD_TASKS[family]))
    return steps


def _identity(project: Path):
    lock_path = _relative(project, "mcforge-project.json")
    if lock_path.stat().st_size > MAX_METADATA_BYTES:
        raise ValueError("Project lock exceeds inspection limit")
    lock = read_json(lock_path)
    mod_id, package = lock["mod_id"], lock["package"]
    if not isinstance(mod_id, str) or not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", mod_id):
        raise ValueError("Invalid locked mod ID")
    if not isinstance(package, str) or not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+", package):
        raise ValueError("Invalid locked Java package")
    props = _relative(project, "gradle.properties").read_text(encoding="utf-8-sig")
    ids = re.findall(r"(?m)^\s*mod_id\s*=\s*([^\r\n]+)", props)
    # Templates name the version differently: mod_version (NeoForge, Forge 1.20), version (Fabric) or a build.gradle literal.
    versions = (re.findall(r"(?m)^\s*mod_version\s*=\s*([^\r\n]+)", props)
                or re.findall(r"(?m)^\s*version\s*=\s*([^\r\n]+)", props)
                or re.findall(r"(?m)^\s*version\s*=\s*['\"]([^'\"\r\n]+)['\"]\s*$", _relative(project, "build.gradle").read_text(encoding="utf-8-sig")))
    if len(versions) != 1 or len(ids) > 1 or (ids and ids[0].strip() != mod_id):
        raise ValueError("Project identity/properties are missing, ambiguous or differ from the lock")
    version = versions[0].strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+\-]*", version):
        raise ValueError("Unsupported mod_version for artifact selection")
    return lock, version


def _keep_server_report(project: Path, run_dir: Path) -> Path | None:
    """This run's copy of the server tier's GameTest report: a later run or the client tier rewrites the original."""
    report = _relative(project, "build/reports/gametest/results.xml")
    if not report.is_file():
        return None
    kept = run_dir / "gametest-server.xml"
    shutil.copyfile(report, kept)
    return kept


def _test_result(project: Path, kept: Path | None) -> dict:
    path = _relative(project, "build/reports/gametest/results.xml")
    if not path.is_file() or path.stat().st_size > MAX_METADATA_BYTES:
        raise ValueError("Fresh GameTest XML report missing or exceeds inspection limit")
    raw = path.read_bytes()
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("Unexpected DTD/entity in GameTest report")
    try:
        report = ET.fromstring(raw)
    except ET.ParseError as error:
        raise ValueError(f"GameTest report is not valid XML: {error}") from error
    tags = [node.tag.rsplit("}", 1)[-1] for node in report.iter()]
    if any(tag in {"failure", "error", "skipped"} for tag in tags):
        failed = gametest_failures(kept or path)
        raise ValueError("GameTest report contains failed, errored or skipped results" + "".join(f"\n  cause: {line}" for line in failed))
    cases = [node for node in report.iter() if node.tag.rsplit("}", 1)[-1] == "testcase"]
    if not cases:
        raise ValueError("GameTest report contains zero actual test cases")
    return {"status": "passed", "count": len(cases), "names": [node.get("name", "") for node in cases]}


def _artifact(project: Path, lock: dict, version: str) -> Path:
    artifact = _relative(project, f"build/libs/{lock['mod_id']}-{version}.jar")
    if not artifact.is_file():
        raise ValueError(f"The build produced no mod JAR at {artifact}; check the mod version and archive name in gradle.properties")
    result = inspect_jar(artifact)
    if result["errors"] or len(result["mods"]) != 1:
        raise ValueError(f"Compiled mod JAR invalid: {result['errors'] or 'expected one main mod'}")
    mod = result["mods"][0]
    if mod["mod_id"] != lock["mod_id"] or mod["version"] != version:
        raise ValueError("Compiled mod identity/version differs from the current project")
    if lock.get("with_tests"):
        import zipfile
        with zipfile.ZipFile(artifact) as archive:
            prefix = lock["package"].replace(".", "/") + "/testing/"
            from .workbench import TEST_STRUCTURES
            structures = {f"data/{lock['mod_id']}/structure/{name}.nbt" for name in TEST_STRUCTURES}
            if any(name.startswith(prefix) or name in structures for name in archive.namelist()):
                raise ValueError("Development test content leaked into the mod JAR")
    return artifact


def _content_warnings(project: Path, lock: dict, receipt: dict) -> list[str]:
    """Things every release would carry: template metadata, and coplanar faces in the mod's own models."""
    from .scaffold import metadata_warnings
    found = metadata_warnings(project)
    assets = project / "src/main/resources/assets" / lock["mod_id"]
    if assets.is_dir():
        from .modelcheck import check_path
        try:
            result = check_path(assets)
        except ValueError:
            result = None       # no model files yet
        if result:
            receipt["model_check"] = {"status": result["status"], "models": result["models"], "z_fighting": result["z_fighting"],
                                      "files": sorted({Path(f["file"]).name for f in result["findings"]})[:12]}
            if result["z_fighting"]:
                found.append(f"model-check {assets.relative_to(project).as_posix()}: {result['z_fighting']} z-fighting pair(s) in "
                             f"{len(receipt['model_check']['files'])} model(s); run model-check on that folder for the faces")
    return found


def _atomic(path: Path, value: dict):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(value, indent=2) + "\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _save(project: Path, run_dir: Path, receipt: dict):
    _atomic(run_dir / "receipt.json", receipt)
    _atomic(project / "build/mcforge/verification.json", receipt)


class VerificationFailed(ValueError):
    """A verification run that started and failed; `report` is the JSON a caller reads instead of the log."""

    def __init__(self, message: str, report: dict):
        super().__init__(message)
        self.report = report


GAMETEST_ROW = re.compile(r"GameTest \S|\+\d+ more failed GameTests")   # rows whose messages are in the GameTest report
FILE_LINE = re.compile(r"^([\w$.-]+\.(?:java|kt|groovy|json|toml|gradle)):(\d+): (.+)$")


def failure_report(project: Path, receipt: dict, message: str) -> dict:
    """The failed run as a list an agent can act on: one row per cause (check, file, cause), plus where the rest is."""
    head, *rest = message.split("\n")
    stage = receipt.get("stage", "setup")
    logs = [step["log"] for step in receipt.get("commands", [])]
    log = logs[-1] if logs else None
    run_dir = project / "build/mcforge/verification" / str(receipt.get("run_id"))
    tests = str(run_dir / "gametest-server.xml") if (run_dir / "gametest-server.xml").is_file() else log
    failures = []
    for line in rest:
        line = line.strip()
        if not line.startswith("cause: "):
            continue
        cause = line[len("cause: "):]
        match = FILE_LINE.match(cause)
        failures.append({"check": stage, "file": f"{match[1]}:{match[2]}" if match else tests if GAMETEST_ROW.match(cause) else log,
                         "cause": match[3] if match else cause})
    if not failures:
        failures.append({"check": stage, "file": log, "cause": head})
    return {"status": receipt.get("status", "failed"), "run_id": receipt.get("run_id"), "project": str(project),
            "failed_check": stage, "error": head, "failures": failures,
            "tiers": receipt.get("tiers", {}), "log": log, "logs": logs,
            "receipt": str(run_dir / "receipt.json")}


def _summary(project: Path, receipt: dict) -> dict:
    keys = ("status", "run_id", "project", "target", "tiers", "tests", "artifact", "warnings", "client_evidence", "model_check")
    client = receipt.get("client")
    extra = {"client": {"screenshots": len(client.get("screenshots", [])),
                        **{k: client[k] for k in ("scenes", "world", "log", "tests_report", "identical_frames") if k in client}}} if client else {}
    return {key: receipt[key] for key in keys if key in receipt} | extra | {
        "receipt": str(project / "build/mcforge/verification.json"),
        # cite this one: verification.json is replaced by the next run, the per-run receipt is not
        "run_receipt": str(project / "build/mcforge/verification" / str(receipt.get("run_id")) / "receipt.json"),
        "logs": [step["log"] for step in receipt.get("commands", [])]}


def _process_alive(pid: int) -> bool:
    """Whether a process with this id exists. Unknown counts as alive: only a provably dead owner frees a lock."""
    if os.name == "nt":
        # Never os.kill(pid, 0) here: on Windows that terminates the process.
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER: no such process
        try:
            code = wintypes.DWORD()
            kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
            return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _acquire(lock_path: Path):
    """Open the run lock; a lock whose recorded process is gone (a killed run) is replaced and reported."""
    try:
        return lock_path.open("x", encoding="utf-8"), None
    except FileExistsError:
        pass
    try:
        owner = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        owner = None
    pid = owner.get("pid") if isinstance(owner, dict) else None
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and not _process_alive(pid):
        lock_path.unlink()
        try:
            return lock_path.open("x", encoding="utf-8"), (f"Replaced a stale verification lock: run {owner.get('run_id')} "
                                                            f"(process {pid}) ended without releasing it")
        except FileExistsError:
            pass
    who = f"run {owner.get('run_id')}, process {pid}" if isinstance(owner, dict) else "an unreadable lock file"
    raise ValueError(f"Verification is already locked ({who}): {lock_path}. Wait for that run; "
                     "if it is gone, delete the lock file")


CLIENT_TIMEOUT = 1800  # seconds; the first client run also downloads the game assets


def frozen_frames(paths: list[Path], run: int = 3) -> list[str]:
    """First name of every run of at least `run` byte-identical consecutive screenshots.

    A clicked or focused game window stops following the driver's camera teleports: every later frame is the same
    picture. Identical neighbours are the cheap, reliable sign of it.
    """
    found, streak, previous = [], 1, None
    for path in paths:
        current = digest(path)
        streak = streak + 1 if current == previous else 1
        if streak == run:
            found.append(path.name)
        previous = current
    return found


def machine_lock_tool() -> Path | None:
    """The shared-machine lock script, when this PC has one; `MCFORGE_MACHINE_LOCK=off` turns the lock off.

    A game client takes the screen, the mouse and the GPU: two agents launching one at the same time wreck both
    runs. `MCFORGE_MACHINE_LOCK` names a script with the `acquire|release RESOURCE --holder NAME` interface (exit 3
    = held by someone else); without it the Ultimate AI Starter Bundle's own is used when that bundle is installed.
    No lock tool is not an error: the run goes ahead and the receipt says it ran unlocked.
    """
    named = os.environ.get("MCFORGE_MACHINE_LOCK", "").strip()
    if named.lower() in {"off", "0", "no", "false"}:
        return None
    if named:
        return Path(named) if Path(named).is_file() else None
    state = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/state") / "Ultimate-AI-Starter-Bundle/install-state.json"
    try:
        tool = Path(json.loads(state.read_text(encoding="utf-8-sig"))["pack_root"]) / "TOOLS/machine_lock.py"
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return tool if tool.is_file() else None


def _machine_lock(action: str, tool: Path, holder: str, wait: int = 0) -> tuple[int, str]:
    import subprocess
    import sys
    command = [sys.executable, str(tool), action, "screen", "--holder", holder]
    if action == "acquire":
        command += ["--ttl", str(CLIENT_TIMEOUT + 300), "--wait", str(wait), "--pid", str(os.getpid())]
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=wait + 60)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)
    return done.returncode, (done.stdout + done.stderr).strip()


def _client_run(project: Path, run_dir: Path, receipt: dict, home: Path, inputs: dict, scenes: str | None = None,
                world: str | None = None) -> list[str]:
    """Run the devShots client, require its done marker and fresh screenshots, keep copies as evidence."""
    import shutil
    import time
    from .devshots import set_early_window, set_scenes, set_world
    set_early_window(project)
    scenes = set_scenes(project, scenes)
    world = set_world(project, world)
    log = run_dir / "client.log"
    step = {"tasks": ["runDevShots"], "started_at": _now(), "log": str(log)}
    receipt["commands"].append(step)
    _save(project, run_dir, receipt)
    tool, holder, locked = machine_lock_tool(), f"minecraft-forge verify ({project.name})", False
    if tool:
        wait = os.environ.get("MCFORGE_MACHINE_LOCK_WAIT", "")
        code, said = _machine_lock("acquire", tool, holder, int(wait) if wait.isdigit() else 600)
        if code == 3:
            raise ValueError(f"The screen is in use by another run ({said}); the client was not started. Run again when "
                             "it is free, raise MCFORGE_MACHINE_LOCK_WAIT (seconds), or set MCFORGE_MACHINE_LOCK=off")
        locked = code == 0
        if not locked:
            receipt["warnings"].append(f"Machine lock tool failed ({said[:200]}); the client ran without the screen lock")
    receipt["machine_lock"] = "held" if locked else "none"
    started = time.time()
    try:
        code = run_gradle(project, ["runDevShots"], home, log_path=log, timeout=CLIENT_TIMEOUT)
    finally:
        if locked:
            _machine_lock("release", tool, holder)
    step.update(exit_code=code, finished_at=_now())
    text = log.read_text(encoding="utf-8", errors="replace")
    failed = re.search(r"MCFORGE-DEVSHOTS failed: ([^\r\n]+)", text)
    done = re.search(r"MCFORGE-DEVSHOTS done (\d+) subject=(\S+)", text)
    if failed or not done or code != 0:
        receipt["tiers"]["client_load"] = "failed"
        reason = failed.group(1) if failed else ("timeout" if code == 124 else f"exit {code}" if code else "no done marker")
        raise ValueError(with_cause(f"Client screenshot run failed ({reason}); see {log}", log))
    if _inputs(project) != inputs:
        raise ValueError("Project inputs changed during the client run")
    count = int(done.group(1))
    names = re.findall(r"MCFORGE-DEVSHOTS shot (devshots_[a-z0-9_]+\.png)", text)
    folder = project / "run-devshots" / "screenshots"
    shots = []
    for name in names:
        path = folder / name
        if not path.is_file() or path.stat().st_mtime < started - 1:
            raise ValueError(f"Screenshot {name} was not written by this run")
        copy = run_dir / "devshots" / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, copy)
        shots.append(copy.relative_to(project).as_posix())
    if count < 1 and not shots:
        # Not a capture fault: the script asked for no shot. The starter DevScenes returns no steps in its
        # NORMAL_WORLD branch, so a plain `--world normal` run lands here until a scene is added there.
        steps = re.search(r"MCFORGE-DEVSHOTS script steps=(\d+)", text)
        if steps and steps.group(1) == "0":
            where = ("the NORMAL_WORLD branch of DevScenes.java returns no steps: add a locate/snap scene there "
                     "(guide worldgen, Proving worldgen)" if world == "normal" else "DevScenes.build() returned no steps")
            raise ValueError(f"The client run took no screenshots: client.log says 'MCFORGE-DEVSHOTS script steps=0' "
                             f"(world {world}); {where}")
        chosen = f"--scenes {scenes}" if scenes else "the default scenes"
        raise ValueError(f"The client run took no screenshots: no scene in DevScenes shot anything for {chosen} "
                         f"(world {world}); check the scene names (DevShots.wanted/named) or add a shot to the scene")
    if count < 1 or len(shots) != count:
        raise ValueError(f"The client reported {count} screenshots but {len(shots)} were found")
    receipt["client"] = {"run": "runDevShots", "subject": done.group(2), "scenes": scenes or "all", "world": world, "screenshots": shots}
    game_log = project / "run-devshots" / "logs" / "latest.log"
    if game_log.is_file():
        # The next client run replaces latest.log: keep this one per run and per scenes+world, so devlog and
        # plan reprove read the run a gate needs (a flat-world gate on a normal-world log reports phantom problems).
        shutil.copyfile(game_log, run_dir / "client-game.log")
        archive = project / "build/mcforge/logs" / f"{(scenes or 'all').replace(',', '+')}-{world}.log"
        archive.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(game_log, archive)
        receipt["client"]["log"] = archive.relative_to(project).as_posix()
    client_tests = project / "build/reports/gametest/results.xml"
    if client_tests.is_file() and client_tests.stat().st_mtime >= started - 1:
        # the client run's own GameTest pass, kept apart from the server tier's gametest-server.xml
        shutil.copyfile(client_tests, run_dir / "gametest-client.xml")
        receipt["client"]["tests_report"] = (run_dir / "gametest-client.xml").relative_to(project).as_posix()
    frozen = frozen_frames([project / shot for shot in shots])
    if frozen:
        receipt["client"]["identical_frames"] = frozen
        receipt["warnings"].append(f"{len(frozen)} run(s) of identical consecutive screenshots (first: {frozen[0]}): the camera "
                                   "or the client froze, usually because the game window was clicked; rerun without touching it")
    receipt["tiers"]["client_load"] = "passed"
    return shots


TEST_NAMES = re.compile(r"[A-Za-z0-9_$.]+(,[A-Za-z0-9_$.]+)*")
FILTER_LINE = re.compile(r"MCFORGE-TESTS kept=(\d+) of=(\d+) filter=\S* tests=\[([^\]\r\n]*)\]")


def _test_filter(project: Path, lock: dict, tests: str | None) -> str | None:
    """The normalised --tests value; the project must carry the test mod's TestFilter (tests PROJECT adds it)."""
    if tests is None:
        return None
    value = tests.replace(" ", "")
    if not TEST_NAMES.fullmatch(value):
        raise ValueError("--tests is a comma-separated list of GameTests: a method (mobStands), a @GameTestHolder class "
                         "(ArenaTests) or both (ArenaTests.mobStands)")
    if not lock.get("with_tests"):
        raise ValueError("--tests selects GameTests of the NeoForge 1.21.1 test mod (tests PROJECT or init --with-tests); "
                         "this project has none, so verify PROJECT runs everything it has")
    testing = project.joinpath("src/gameTest/java", *lock["package"].split("."), "testing")
    if not (testing / "TestFilter.java").is_file():
        raise ValueError(f"--tests needs {testing / 'TestFilter.java'} (added by toolkit 1.17.0): run tests PROJECT, which adds "
                         "only that file to this project")
    return value


def _filter_result(log: Path, value: str) -> dict:
    """What the game-test server kept, from the TestFilter line in the Gradle log; a missing line means it never ran."""
    found = FILTER_LINE.findall(log.read_text(encoding="utf-8", errors="replace"))
    if not found:
        raise ValueError(f"--tests {value}: the TestFilter line is missing from {log}, so every GameTest ran; check that "
                         "TestFilter.java compiles in the test mod and that MCFORGE_TESTS reaches the game")
    kept, total, names = found[-1]
    if int(kept) == 0:
        raise ValueError(f"--tests {value} matched none of the {total} GameTests; give a method, a @GameTestHolder class "
                         "or Class.method (tests.names of a full verify receipt lists the methods)")
    return {"names": value.split(","), "kept": int(kept), "of": int(total),
            "tests": [name.strip() for name in names.split(",") if name.strip()]}


def verify_project(project: Path, java_home: Path | None = None, *, starter: bool = False, load: bool = False,
                   client: bool = False, scenes: str | None = None, world: str | None = None, tests: str | None = None) -> dict:
    project = Path(os.path.abspath(project))
    guard_output(project)
    if not project.is_dir():
        here = Path.cwd()
        if (here / "mcforge-project.json").is_file() and project.parent == here and project.name == here.name:
            raise ValueError(f"Project directory does not exist: {project}. You are already inside the project "
                             f"({here}): pass . as PATH")
        raise ValueError(f"Project directory does not exist: {project}. Pass the folder that holds mcforge-project.json "
                         "(create one with: quickstart PATH --mod-id ID --package dev.owner.mod --name \"Name\")")
    if not (project / "mcforge-project.json").is_file():
        # Before anything is written: a wrong folder must not get a build/mcforge tree.
        raise ValueError(f"{project} is not a toolkit project (no mcforge-project.json). Pass a project created by "
                         "init or quickstart")
    base = project / "build/mcforge"
    _plain(base, project)
    base.mkdir(parents=True, exist_ok=True)
    lock_path = base / "verification.lock"
    lease, stale = _acquire(lock_path)
    run_id = uuid.uuid4().hex
    run_dir = base / "verification" / run_id
    receipt = {"schema": 1, "toolkit_version": __version__, "run_id": run_id, "project": str(project),
               "status": "running", "started_at": _now(), "commands": [], "warnings": []}
    try:
        lease.write(json.dumps({"pid": os.getpid(), "run_id": run_id}) + "\n")
        lease.flush()
        _plain(run_dir, project)
        run_dir.mkdir(parents=True)
        _save(project, run_dir, receipt)
        receipt["stage"] = "inputs"
        inputs = _inputs(project)
        info = _project_info(project)
        lock, version = _identity(project)
        if starter and not (lock.get("with_tests") and lock.get("starter", True)):
            raise ValueError("Starter assertions require a project created with --with-tests")
        selected = _test_filter(project, lock, tests)
        if selected and (client or starter):
            raise ValueError("--tests is a fix loop on the game-test server; run --client and --starter as a full verify")
        if client and not lock.get("devshots"):
            raise ValueError("verify --client runs the devShots client: scaffold it first with devshots PROJECT")
        home = select_java(java_home, info.get("gradle_java_major") or info["target"]["java_major"])
        receipt.update(inputs=inputs, target=info["target"], java=check_java(home),
                       warnings=list(info.get("warnings", [])) + ([stale] if stale else []))
        tested = bool(lock.get("with_tests") or lock.get("game_tests"))
        receipt["tests"] = {"status": "pending"} if tested else {"status": "not_configured", "count": 0}
        if not tested:
            receipt["warnings"].append("No configured GameTests; successful build is not behavioral coverage")
        family = info.get("family", "neoforge-mdg")
        steps = _steps(family, lock, load)
        # Each tier is a separate claim; anything not exercised stays named as not run.
        receipt["tiers"] = {"compile": "pending", "package": "pending",
                            "server_load": "pending" if load or tested else "not_run",
                            "client_load": "not_run", "gameplay": "not_run"}
        for name, tasks in steps:
            if name == "tests-build":
                report = _relative(project, "build/reports/gametest/results.xml")
                if report.exists():
                    if not report.is_file():
                        raise ValueError("GameTest report path is not a regular file")
                    report.replace(run_dir / "previous-gametest.xml")
            log = run_dir / f"{name}.log"
            receipt["stage"] = name
            step = {"tasks": tasks, "started_at": _now(), "log": str(log)}
            receipt["commands"].append(step)
            _save(project, run_dir, receipt)
            # MCFORGE_TESTS is set only for a filtered run and removed otherwise (a stray shell value never filters a receipt).
            code = run_gradle(project, tasks, home, log_path=log, environment={"MCFORGE_TESTS": selected})
            step.update(exit_code=code, finished_at=_now())
            if code != 0:
                report = _keep_server_report(project, run_dir) if name == "tests-build" else None
                raise ValueError(with_cause(f"Gradle {' '.join(tasks)} exited {code}; see {log}", log, report))
            if _inputs(project) != inputs:
                raise ValueError("Project inputs changed during verification; rerun with stable sources")
            if name == "datagen" or "generated" not in receipt:
                receipt["generated"] = _generated(project)
            elif _generated(project) != receipt["generated"]:
                raise ValueError("Generated data changed after datagen; verification evidence is inconsistent")
            if name == "server-load":
                # Gradle can exit 0 although the server never started (NeoForge 1.21.1 with zero tests does).
                text = log.read_text(encoding="utf-8", errors="replace")
                if "Failed to start the minecraft server" in text or "Started game test server" not in text:
                    receipt["tiers"]["server_load"] = "failed"
                    raise ValueError(with_cause(f"The game-test server did not start; see {log}", log))
                receipt["tiers"]["server_load"] = "passed"
        if tested:
            receipt["stage"] = "gametests"
            server_report = _keep_server_report(project, run_dir)
            receipt["tests"] = _test_result(project, server_report)
            receipt["tiers"]["server_load"] = "passed"
            receipt["tests"]["report"] = server_report.relative_to(project).as_posix()
            if selected:
                tests_log = Path(next(step["log"] for step in receipt["commands"] if "runGameTestServer" in step["tasks"]))
                receipt["tests"]["filter"] = _filter_result(tests_log, selected)
                receipt["warnings"].append(f"--tests {selected}: {receipt['tests']['filter']['kept']} of "
                                           f"{receipt['tests']['filter']['of']} GameTests ran; this receipt does not count "
                                           "for deploy or verify --check: run verify PROJECT for the full receipt")
        receipt["stage"] = "artifact"
        artifact = _artifact(project, lock, version)
        receipt["tiers"].update(compile="passed", package="passed")
        receipt["warnings"] += _content_warnings(project, lock, receipt)
        if starter:
            receipt["stage"] = "starter"
            from scripts.verify_starter import verify
            receipt["starter"] = verify(project)
        if client:
            receipt["stage"] = "client"
        client_shots = _client_run(project, run_dir, receipt, home, inputs, scenes, world) if client else []
        receipt["stage"] = "evidence"
        if _inputs(project) != inputs or _generated(project) != receipt["generated"]:
            raise ValueError("Project inputs/generated data changed while collecting verification evidence")
        outputs = [artifact.relative_to(project).as_posix()]
        if tested:
            outputs.append(receipt["tests"]["report"])
        outputs += [Path(step["log"]).relative_to(project).as_posix() for step in receipt["commands"]]
        outputs += client_shots
        receipt.update(outputs=_hashes(project, outputs), artifact={"path": str(artifact), "sha256": digest(artifact)}, status="passed", finished_at=_now())
        client_receipt = base / "verification-client.json"
        if client:
            # verification.json is the newest run; a later run without --client must not erase the client evidence
            _atomic(client_receipt, receipt)
        elif client_receipt.is_file():
            previous = read_json(client_receipt)
            if (previous.get("status") == "passed" and previous.get("inputs") == receipt["inputs"]
                    and previous.get("generated") == receipt["generated"] and previous.get("target") == receipt["target"]):
                receipt["client_evidence"] = {"run_id": previous.get("run_id"), "tiers": {"client_load": previous["tiers"].get("client_load")},
                                              "receipt": str(base / "verification" / str(previous.get("run_id")) / "receipt.json")}
        _save(project, run_dir, receipt)
        return _summary(project, receipt)
    except BaseException as error:
        receipt.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", error=str(error), finished_at=_now())
        if run_dir.is_dir():
            _save(project, run_dir, receipt)
        if isinstance(error, ValueError) and not isinstance(error, VerificationFailed):
            raise VerificationFailed(str(error), failure_report(project, receipt, str(error))) from error
        raise
    finally:
        lease.close()
        if lock_path.is_file() and read_json(lock_path).get("run_id") == run_id:
            lock_path.unlink()


def check_receipt(project: Path) -> dict:
    project = Path(os.path.abspath(project))
    guard_output(project)
    path = _relative(project, "build/mcforge/verification.json")
    if not path.is_file() or path.stat().st_size > 8 * MAX_METADATA_BYTES:
        raise ValueError("Verification receipt missing or exceeds inspection limit; run verify first")
    receipt = read_json(path)
    # normcase: on Windows z:\Mods\Ruby and Z:\mods\ruby are one folder.
    if (receipt.get("schema") != 1 or receipt.get("status") != "passed"
            or os.path.normcase(str(receipt.get("project"))) != os.path.normcase(str(project))):
        raise ValueError("No successful verification receipt for this project")
    if isinstance(receipt.get("tests"), dict) and receipt["tests"].get("filter"):
        raise ValueError("The last verify ran only some GameTests (--tests): run verify PROJECT for the full receipt")
    if _inputs(project) != receipt["inputs"] or _generated(project) != receipt["generated"]:
        raise ValueError("Verification receipt is stale: project inputs or generated data changed")
    if _project_info(project)["target"] != receipt["target"]:
        raise ValueError("Verification receipt is stale: target changed")
    outputs = receipt["outputs"]
    if not isinstance(outputs, dict) or not outputs or _hashes(project, list(outputs)) != outputs:
        raise ValueError("Verification receipt is stale: artifact, test report or logs changed")
    return _summary(project, receipt)
