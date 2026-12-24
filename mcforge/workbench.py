"""Pinned template creation and foreground Gradle runs. No background service.

Uses only the standard library and discovered JDKs. Generated projects and the
local Gradle cache are writable; launcher installations remain read-only.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import signal
import shutil
import subprocess
import sys
import time
import uuid
from collections import deque

ROOT = Path(__file__).resolve().parents[1]
TESTING_FILES = ("build.gradle", "src/gameTest/java/TestMod.java", "src/gameTest/java/SmokeTests.java",
                 "src/gameTest/java/ArenaTests.java", "src/gameTest/java/TestFilter.java",
                 "src/gameTest/java/ExampleRecipes.java", "src/gameTest/resources/META-INF/neoforge.mods.toml",
                 "src/gameTest/resources/data/@MOD_ID@/structure/empty.nbt",
                 "src/gameTest/resources/data/@MOD_ID@/structure/arena.nbt")
# GameTest structures shipped by the starter; development-only, never in the mod JAR.
TEST_STRUCTURES = ("empty", "arena")
JAVA_WORDS = set("abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for goto if implements import instanceof int interface long native new package private protected public return short static strictfp super switch synchronized this throw throws transient try void volatile while true false null var record sealed permits yield _".split())


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def default_launcher() -> Path:
    return Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming")) / "ATLauncher"


def jdk_root() -> Path:
    """Where setup-java puts JDKs: shared by every copy of the toolkit for this user (MCFORGE_JDK_ROOT overrides)."""
    if os.environ.get("MCFORGE_JDK_ROOT"):
        return Path(os.environ["MCFORGE_JDK_ROOT"])
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Minecraft-Tools" / "jdks"
    return Path.home() / ".local/share/minecraft-forge-jdks"


def ai_tools_root() -> Path:
    """Where `ai-tools --install` puts the optional pinned MCP servers: shared by every toolkit copy
    (MCFORGE_AI_TOOLS_ROOT overrides), beside the provisioned JDKs."""
    if os.environ.get("MCFORGE_AI_TOOLS_ROOT"):
        return Path(os.environ["MCFORGE_AI_TOOLS_ROOT"])
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Minecraft-Tools" / "ai-tools"
    return Path.home() / ".local/share/minecraft-forge/ai-tools"


def java_candidates(explicit: Path | None = None) -> list[Path]:
    candidates = [explicit] if explicit else []
    candidates += [Path(os.environ[key]) for key in ("MCFORGE_JAVA_HOME", "JAVA_HOME") if os.environ.get(key)]
    executable = shutil.which("javac")
    if executable:
        candidates.append(Path(executable).resolve().parent.parent)
    # ATLauncher runtimes are input-only; some include javac and can be reused.
    runtimes = default_launcher() / "runtimes/minecraft"
    if runtimes.is_dir():
        candidates.extend(p.parent.parent for p in sorted(runtimes.glob("*/windows-x64/*/bin/javac.exe")))
    # CI images and version managers publish one home per major.
    candidates += [Path(value) for key, value in sorted(os.environ.items()) if re.fullmatch(r"JAVA_HOME_\d+_\w+", key) and value]
    program_files = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
    for base in (program_files / "Eclipse Adoptium", program_files / "Microsoft", program_files / "Java",
                 program_files / "Zulu", program_files / "Amazon Corretto", program_files / "BellSoft",
                 Path.home() / ".jdks", jdk_root(), ROOT / "local/tools", Path("/usr/lib/jvm"), Path.home() / ".sdkman/candidates/java"):
        if base.is_dir():
            candidates.extend(sorted(path for path in base.iterdir() if path.is_dir() and path.name != "current"))
    mac = Path("/Library/Java/JavaVirtualMachines")
    if mac.is_dir():
        candidates.extend(sorted(path / "Contents/Home" for path in mac.iterdir()))
    return list(dict.fromkeys(p.resolve() for p in candidates if p))


def check_java(home: Path) -> dict:
    suffix = ".exe" if os.name == "nt" else ""
    java = home / "bin" / ("java" + suffix)
    compiler = home / "bin" / ("javac" + suffix)
    result = {"home": str(home), "jdk": compiler.is_file(), "major": None}
    if not java.is_file():
        result["error"] = "java executable missing"
        return result
    try:
        completed = subprocess.run([str(java), "-version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
                                   stdin=subprocess.DEVNULL)
        output = completed.stderr + completed.stdout
        match = re.search(r'version "(?:1\.)?(\d+)', output)
        result.update(major=int(match[1]) if match else None, version=output.splitlines()[0] if output else "", exit_code=completed.returncode)
    except (OSError, subprocess.TimeoutExpired) as error:
        result["error"] = str(error)
    return result


def check_javas(homes: list[Path], probe=None) -> list[dict]:
    """check_java for several homes at once, in order: each probe is a ~60 ms process start."""
    probe = probe or check_java
    if len(homes) < 2:
        return [probe(home) for home in homes]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(4, len(homes))) as pool:
        results = list(pool.map(probe, homes))
    # Several cold JVM starts at once can each outlast the probe timeout on a slow or scanned disk (seen on a hosted
    # Windows runner: every probe timed out together). A probe that timed out is asked again, alone.
    return [probe(home) if "timed out" in str(result.get("error", "")) else result for home, result in zip(homes, results)]


def select_java(explicit: Path | None = None, major: int = 21) -> Path:
    for path in java_candidates(explicit):
        info = check_java(path)
        if info["jdk"] and info["major"] == major and info.get("exit_code") == 0:
            return path
        if explicit:
            break
    raise ValueError(f"JDK {major} with javac is required. Run setup-java --major {major}, set MCFORGE_JAVA_HOME or use --java-home; see guide tools. No global Java settings were changed.")


def verify_vendor() -> dict:
    manifest = read_json(ROOT / "vendor/manifest.json")
    if digest(ROOT / "vendor" / manifest["archive"]) != manifest["sha256"]:
        raise ValueError("Bundled MDK hash mismatch; restore the toolkit or run the maintainer vendor script")
    return manifest


def guard_output(path: Path):
    # Absolute first: a relative path has no ancestors above the working directory, so `report.json` written from
    # inside an instance, or `--instance ..`, passed every check below.
    path = Path(os.path.abspath(path))
    resolved = path.resolve()
    launcher = default_launcher().resolve()
    if resolved == launcher or launcher in resolved.parents:
        raise ValueError(f"{path} is inside ATLauncher ({launcher}), which is read-only; select an owned development directory")
    for parent in (path, *path.parents):
        if parent.is_symlink() or (parent.exists() and getattr(parent.lstat(), "st_file_attributes", 0) & 0x400):
            raise ValueError(f"{parent} (in the path of {path}) is a symlink or junction; select a direct owned path")
        for marker in ("instance.json", "mmc-pack.json", "minecraftinstance.json", "launcher_profiles.json"):
            if (parent / marker).exists():
                raise ValueError(f"{path} is inside a launcher instance ({parent} holds {marker}); instances are read-only: "
                                 "select an owned development directory")


def init_project(destination: Path, mod_id: str, package: str, name: str, neo_version: str | None = None, **options) -> dict:
    """Create a pinned project; see scaffold.init_project for the loader/version options."""
    from .scaffold import init_project as create
    return create(destination, mod_id, package, name, neo_version, **options)


def quickstart_project(destination: Path, mod_id: str, package: str, name: str, neo_version: str | None = None,
                       *, with_tests: bool = True, examples: bool = True, style: str = "auto", size: int = 16,
                       **options) -> dict:
    """Create the pinned scaffold and dress its example content in one command."""
    from .targets import select_target
    if options.get("fetch"):
        # A fetched target is never neoforge-1.21.1 (that one is bundled); the GameTest starter exists only there.
        with_tests = False
    elif select_target(options.get("loader"), options.get("minecraft"), options.get("target_id"))["id"] != "neoforge-1.21.1":
        with_tests = False
    # The dressing below adds files: the first commit is made after it, so a new project starts with a clean tree.
    git = options.pop("git", True)
    result = init_project(destination, mod_id, package, name, neo_version, with_tests=with_tests, examples=examples,
                          git=False, **options)
    family = result["lock"]["family"]
    if not examples:
        result["assets"] = []
    elif family == "fabric-loom":
        # The Fabric template registers no example content: add a real block and item (Java on kit targets).
        from .content import add_content
        result["assets"] = [add_content(destination, "block", "example_block", style=style, size=size),
                            add_content(destination, "item", "example_item", style=style, size=size)]
    else:
        # The NeoForge and Forge MDKs register example_block and example_item; dress those.
        from .assets import generate_assets
        result["assets"] = generate_assets(destination, style=style, size=size)
    if git:
        from .scaffold import commit_scaffold
        result["git"] = commit_scaffold(destination)
    result["next"] = "verify PROJECT --starter" if with_tests and examples else "verify PROJECT"
    return result


def testing_templates() -> list[Path]:
    files = [ROOT / "templates/testing" / name for name in TESTING_FILES]
    for path in files:
        if not path.is_file():
            raise ValueError(f"Testing starter template missing: {path.relative_to(ROOT)}")
    return files


def publish_project(stage: Path, destination: Path):
    # Windows readers without FILE_SHARE_DELETE can briefly block an otherwise valid rename.
    for delay in (0.02, 0.05, 0.1, 0):
        try:
            stage.rename(destination)
            return
        except PermissionError as error:
            if (os.name != "nt" or getattr(error, "winerror", None) not in (5, 32)
                    or not delay or not stage.is_dir() or destination.exists()):
                raise
            time.sleep(delay)


LOAD_TEST = "templates/testing-load/LoadSmokeTest.java"


def needs_load_test(lock: dict) -> bool:
    """NeoForge before 1.21.5 (the classic GameTest framework) refuses to start a test server with zero tests."""
    if lock.get("family", "neoforge-mdg") != "neoforge-mdg":
        return False
    version = tuple(int(part) for part in str(lock.get("minecraft", "1.21.1")).split(".") if part.isdigit())
    return version < (1, 21, 5)
STARTER_ONLY = {"SmokeTests.java", "ExampleRecipes.java"}


def add_load_tests(project: Path) -> dict:
    """Add the game-test wiring and one load smoke test to an existing NeoForge 1.21.1 project."""
    project = Path(project).resolve()
    guard_output(project)
    lock_path = project / "mcforge-project.json"
    lock = read_json(lock_path)
    if lock.get("game_tests") or lock.get("with_tests"):
        if "run-gametest" in (project / "build.gradle").read_text(encoding="utf-8"):
            ignore_run_folder(project, *GAMETEST_RUN)        # projects from before 1.22.1
        testing = project.joinpath("src/gameTest/java", *lock["package"].split("."), "testing")
        if lock.get("with_tests") and (testing / "TestMod.java").is_file() and not (testing / "TestFilter.java").exists():
            # Projects from before 1.17.0: add the filter verify --tests needs; nothing else is touched.
            source = ROOT / "templates/testing/src/gameTest/java/TestFilter.java"
            (testing / "TestFilter.java").write_text(source.read_text(encoding="utf-8").replace("@PACKAGE@", lock["package"]),
                                                     encoding="utf-8", newline="\n")
            return {"project": str(project), "status": "filter_added", "file": str(testing / "TestFilter.java"),
                    "next": "verify PROJECT --tests NAME[,NAME] (a fix loop); verify PROJECT for the receipt"}
        return {"project": str(project), "status": "already_configured", "next": "verify PROJECT"}
    if not needs_load_test(lock):
        raise ValueError("Only NeoForge before Minecraft 1.21.5 needs this: Fabric projects ship a smoke test, and the other "
                         "targets start their game-test server without one (verify PROJECT --load)")
    if (project / "src/gameTest").exists():
        raise ValueError("src/gameTest already exists; wire your own tests instead of overwriting them")
    if len(lock["mod_id"]) > 58:
        raise ValueError("The test mod id needs room for _tests: mod-id must be at most 58 characters")
    add_testing_starter(project, lock["mod_id"], lock["package"], load_only=True)
    lock.update(with_tests=True, starter=False)
    lock_path.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    return {"project": str(project), "status": "added", "tests": ["LoadSmokeTest.modLoads", "ArenaTests.largeMobStandsUnhurtOnTheArenaFloor"],
            "next": "verify PROJECT (runs datagen, the game-test server and the build)"}


def progress(message: str, stream=None):
    """Progress lines (log paths; they are also in the JSON result).

    To an explicit stream always. To stderr only for a person at a terminal or with MCFORGE_INFO=on: stderr stays
    empty on success for a caller that captures it (Windows PowerShell turns each stderr line into an error record).
    MCFORGE_INFO=off hides them everywhere.
    """
    setting = os.environ.get("MCFORGE_INFO", "").lower()
    if setting in {"off", "0", "false", "no"}:
        return
    if stream is None and setting not in {"on", "1", "true", "yes"} and not sys.stderr.isatty():
        return
    print(message, file=stream or sys.stderr, flush=True)


def ignore_run_folder(project: Path, folder: str, why: str) -> bool:
    """Name a generated game directory in the project's .gitignore once: worlds, logs and configs of a run are never source."""
    path = Path(project) / ".gitignore"
    data = path.read_bytes() if path.is_file() else b""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):          # UTF-16: git cannot read it either
        return False
    name = folder.encode()                                   # bytes: the file may be in any 8-bit encoding
    if any(line.strip().lstrip(b"!").strip(b"/") == name for line in data.removeprefix(b"\xef\xbb\xbf").split(b"\n")):
        return False                                         # there already, or kept in git on purpose (!folder/)
    end = b"\r\n" if b"\r\n" in data else b"\n"
    data = data.rstrip(b"\r\n")
    path.write_bytes(data + (end * 2 if data else b"") + b"# " + why.encode() + end + name + b"/" + end)
    return True


GAMETEST_RUN = ("run-gametest", "minecraft-forge game-test server directory")
DEVSHOTS_RUN = ("run-devshots", "minecraft-forge devshots game directory")


def add_testing_starter(stage: Path, mod_id: str, package: str, *, load_only: bool = False):
    overlay = ROOT / "templates/testing"
    files = testing_templates()
    snippet = files[0].read_text(encoding="utf-8")
    if load_only:
        files = [path for path in files if path.name not in STARTER_ONLY]
        source = ROOT / LOAD_TEST
        target = stage.joinpath("src/gameTest/java", *package.split("."), "testing", source.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source.read_text(encoding="utf-8").replace("@PACKAGE@", package).replace("@MOD_ID@", mod_id),
                          encoding="utf-8", newline="\n")
    for source in files[1:]:
        relative = source.relative_to(overlay)
        target = stage / str(relative).replace("@MOD_ID@", mod_id)
        if relative.parts[:3] == ("src", "gameTest", "java"):
            target = stage.joinpath("src/gameTest/java", *package.split("."), "testing", *relative.parts[3:])
        target.parent.mkdir(parents=True, exist_ok=True)
        data = source.read_bytes()
        if source.suffix != ".nbt":
            data = data.decode("utf-8").replace("@PACKAGE@", package).replace("@MOD_ID@", mod_id).encode("utf-8")
        target.write_bytes(data)
    with (stage / "build.gradle").open("a", encoding="utf-8") as stream:
        stream.write("\n" + snippet)
    ignore_run_folder(stage, *GAMETEST_RUN)


GRADLE_OPTIONS = ("--stacktrace", "--offline", "--info", "--all", "--rerun-tasks")
GRADLE_CUSTOM_FILES = ("gradle.properties", "init.gradle", "init.gradle.kts")


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def gradle_custom_config(home: Path) -> list[Path]:
    """Properties and init scripts in a Gradle user home: they change every build outside target inspection."""
    custom = [home / name for name in GRADLE_CUSTOM_FILES if (home / name).is_file()]
    if (home / "init.d").is_dir():
        custom += sorted((home / "init.d").glob("*.gradle*"))
    return custom


def gradle_home_info() -> dict:
    """The GRADLE_USER_HOME builds use, and why.

    Default: the user's shared Gradle cache (GRADLE_USER_HOME when set, else ~/.gradle), so the toolkit, its installed
    copy and other Gradle builds download Minecraft, loaders and libraries once. Gradle keys its caches by content
    and version, so the location does not change build outputs. MCFORGE_GRADLE_HOME names another folder;
    MCFORGE_GRADLE_ISOLATED=1 uses the toolkit's own local/gradle (CI, or a cache no other build touches). When the
    shared home carries properties or init scripts, builds fall back to local/gradle instead of inheriting them.
    """
    if os.environ.get("MCFORGE_GRADLE_HOME"):
        return {"path": Path(os.environ["MCFORGE_GRADLE_HOME"]), "mode": "explicit", "source": "MCFORGE_GRADLE_HOME"}
    isolated = ROOT / "local/gradle"
    if _truthy(os.environ.get("MCFORGE_GRADLE_ISOLATED")):
        return {"path": isolated, "mode": "isolated", "source": "MCFORGE_GRADLE_ISOLATED"}
    shared = Path(os.environ["GRADLE_USER_HOME"]) if os.environ.get("GRADLE_USER_HOME") else Path.home() / ".gradle"
    custom = gradle_custom_config(shared)
    if custom:
        return {"path": isolated, "mode": "isolated", "source": "fallback",
                "reason": "the shared Gradle home has properties or init scripts: " + ", ".join(str(p) for p in custom)}
    return {"path": shared, "mode": "shared", "source": "GRADLE_USER_HOME" if os.environ.get("GRADLE_USER_HOME") else "~/.gradle"}


def gradle_home() -> Path:
    return gradle_home_info()["path"]


def gradle_homes() -> list[Path]:
    """The active Gradle home first, then the toolkit's local/gradle (caches prepared before 1.7.0 live there)."""
    return list(dict.fromkeys([gradle_home(), ROOT / "local/gradle"]))


def check_gradle_context(project: Path):
    """Refuse implicit build overrides rather than claim file pins describe them."""
    overrides = [key for key, value in os.environ.items() if value and (
        key.upper().startswith("ORG_GRADLE_PROJECT_") or key.upper() in {"JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS"})]
    if overrides:
        raise ValueError("Unresolved Gradle environment overrides; unset for this process: " + ", ".join(sorted(overrides)))
    custom = gradle_custom_config(gradle_home())
    if custom:
        raise ValueError("Custom shared Gradle properties/init scripts are outside target inspection; inspect: " + ", ".join(str(p) for p in custom))
    properties = project / "gradle.properties"
    if properties.is_file() and re.search(r"(?m)^\s*systemProp\.", properties.read_text(encoding="utf-8-sig")):
        raise ValueError("Project systemProp overrides are outside target inspection")


def stop_gradle(process):
    """Stop only this foreground build's process group, including its game worker."""
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(process.pid, signal.SIGINT)
        process.wait(timeout=10)
        return
    except (OSError, subprocess.TimeoutExpired):
        pass
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=10)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=10)


def run_gradle(project: Path, tasks: list[str], java_home: Path | None = None, *, options=(), log_path: Path | None = None,
               out=None, timeout: float | None = None, environment: dict | None = None) -> int:
    """`environment`: variables for the Gradle process and the game it starts; a None value removes the variable."""
    guard_output(project)
    project = project.resolve()
    lock = read_json(project / "mcforge-project.json")
    if not tasks or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_:]*", task) for task in tasks):
        raise ValueError("Pass Gradle task names only; select native diagnostic options separately")
    if any(option not in GRADLE_OPTIONS for option in options):
        raise ValueError("Unsupported Gradle option; only --stacktrace, --offline, --info, --all and --rerun-tasks are allowed")
    check_gradle_context(project)
    from .project import inspect_project
    info = inspect_project(project)
    if info["errors"] or info["drift"]:
        raise ValueError(f"Project target is unresolved or changed: {info['errors'] or info['drift']}; inspect doctor --project before updating its lock")
    wrapper = project / "gradle/wrapper/gradle-wrapper.jar"
    if digest(wrapper) != lock["gradle_wrapper_sha256"]:
        raise ValueError("Project wrapper changed; verify provenance before updating mcforge-project.json")
    home = select_java(java_home, info.get("gradle_java_major") or info["target"]["java_major"])
    # Gradle may need further toolchains (ForgeGradle 7 launches its run tool on Java 8); offer every local JDK.
    suffix = ".exe" if os.name == "nt" else ""
    installations = ",".join(dict.fromkeys(str(path) for path in [home, *java_candidates()]
                                           if (path / "bin" / ("javac" + suffix)).is_file() and "," not in str(path)))
    env = os.environ.copy()
    env["JAVA_HOME"] = str(home)
    env["PATH"] = str(home / "bin") + os.pathsep + env.get("PATH", "")
    env["GRADLE_USER_HOME"] = str(gradle_home())
    for key, value in (environment or {}).items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = str(value)
    command = [str(home / "bin" / ("java" + suffix)), "-classpath", str(wrapper), "org.gradle.wrapper.GradleWrapperMain",
               "--console=plain", "--no-daemon", f"-Dorg.gradle.java.installations.paths={installations}",
               "-Dorg.gradle.java.installations.auto-download=false", *(option for option in options if option != "--all"), *tasks,
               *(option for option in options if option == "--all")]
    log_path = Path(log_path) if log_path else project / "build/mcforge/logs" / f"gradle-{uuid.uuid4().hex}.log"
    guard_output(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    progress(f"Gradle log: {log_path}", out)
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    with log_path.open("x", encoding="utf-8") as log:
        process = subprocess.Popen(command, cwd=project, env=env, stdout=log, stderr=subprocess.STDOUT, **group)
        try:
            result = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            # A client run that never quits must not hang verification forever.
            stop_gradle(process)
            log.write(f"\nmcforge: stopped after the {timeout:.0f} s timeout\n")
            result = 124
        except BaseException:
            stop_gradle(process)
            raise
    if not result:
        progress(f"Gradle exit: {result}", out)
    else:
        print(f"Gradle exit: {result}", file=sys.stderr)
        with log_path.open(encoding="utf-8", errors="replace") as log:
            tail = deque(log, maxlen=20)
        print("".join(line[:500] for line in tail), end="", file=sys.stderr)
    return result
