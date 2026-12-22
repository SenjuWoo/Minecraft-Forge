"""Create an owned mod project from a pinned official template.

One code path serves every loader family. Only the template's known example
namespace is renamed; binary files are copied untouched. The resulting pins are
read back from the staged files and written to the project lock.
"""
from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile
import zipfile

from . import __version__
from .workbench import JAVA_WORDS, add_testing_starter, digest, guard_output, publish_project, verify_vendor

VERSION_KEY = {"neoforge-mdg": "neo_version", "forge-fg": "forge_version", "fabric-loom": "loader_version"}
GUIDE = {"neoforge-mdg": "neoforge", "forge-fg": "forge", "fabric-loom": "fabric"}
# Fabric's official test wiring: a `gametest` source set and a headless server run that `build` depends on.
FABRIC_TESTS_GRADLE = """
// Game tests (toolkit: verify PROJECT). `build` runs them on a headless server; test code stays out of the mod JAR.
fabricApi {
	configureTests {
		createSourceSet = true
		modId = "@MOD_ID@_tests"
		enableClientGameTests = false
	}
}
loom.runs.named("gameTest") {
	vmArg "-Dfabric-api.gametest.report-file=${layout.buildDirectory.get().asFile}/reports/gametest/results.xml"
}
"""
FABRIC_TEST_MOD = """{
	"schemaVersion": 1,
	"id": "@MOD_ID@_tests",
	"version": "1.0.0",
	"name": "@NAME@ tests",
	"environment": "*",
	"entrypoints": {
		"fabric-gametest": [
			"@PACKAGE@.testing.LoadSmokeTest"
		]
	},
	"depends": {
		"@MOD_ID@": "*"
	}
}
"""
# Minecraft 1.21.5 replaced the structure-template tests with registered test instances.
FABRIC_TEST_CLASSIC = """package @PACKAGE@.testing;

import net.fabricmc.fabric.api.gametest.v1.FabricGameTest;
import net.minecraft.gametest.framework.GameTest;
import net.minecraft.gametest.framework.GameTestHelper;

/** Passes once the server has loaded this mod, its registries and its data pack. Add real assertions beside it. */
public class LoadSmokeTest implements FabricGameTest {
	@GameTest(template = EMPTY_STRUCTURE)
	public void modLoads(GameTestHelper helper) {
		helper.succeed();
	}
}
"""
FABRIC_TEST_MODERN = """package @PACKAGE@.testing;

import net.fabricmc.fabric.api.gametest.v1.GameTest;
import net.minecraft.gametest.framework.GameTestHelper;

/** Passes once the server has loaded this mod, its registries and its data pack. Add real assertions beside it. */
public class LoadSmokeTest {
	@GameTest
	public void modLoads(GameTestHelper helper) {
		helper.succeed();
	}
}
"""


def add_fabric_tests(stage: Path, mod_id: str, package: str, name: str, minecraft: str):
    fill = lambda value: value.replace("@MOD_ID@", mod_id).replace("@PACKAGE@", package).replace("@NAME@", name)
    with (stage / "build.gradle").open("a", encoding="utf-8") as stream:
        stream.write(fill(FABRIC_TESTS_GRADLE))
    version = tuple(int(part) for part in minecraft.split("."))
    source = FABRIC_TEST_MODERN if version >= (1, 21, 5) else FABRIC_TEST_CLASSIC
    target = stage.joinpath("src/gametest/java", *package.split("."), "testing/LoadSmokeTest.java")
    target.parent.mkdir(parents=True)
    target.write_text(fill(source), encoding="utf-8", newline="\n")
    resources = stage / "src/gametest/resources"
    resources.mkdir(parents=True)
    (resources / "fabric.mod.json").write_text(fill(FABRIC_TEST_MOD), encoding="utf-8", newline="\n")



def _drop_foojay(text: str) -> str:
    """Remove the JDK auto-provisioning settings plugin; builds use the selected local JDK."""
    match = re.search(r"(?m)^plugins\s*\{[^{}]*foojay[^{}]*\}\s*\n?", text)
    return text[:match.start()] + text[match.end():] if match else text


def _set_property(text: str, key: str, value: str, *, add: bool = False) -> str:
    pattern = r"(?m)^" + re.escape(key) + r"\s*=.*$"
    if re.search(pattern, text):
        return re.sub(pattern, lambda _: f"{key}={value}", text)
    return text.rstrip("\n") + f"\n{key}={value}\n" if add else text


# Quotes and backslashes break the TOML/JSON strings; $ and <% start Gradle `expand` templates in mods.toml and
# fabric.mod.json, so the build fails on them.
TEXT_FIELD = re.compile(r"(?!.*<%)[^\x00-\x1f\"'\\$]{1,300}")
TEMPLATE_DESCRIPTIONS = ("Example mod description.", "This is an example description! Tell everyone what your mod is about!")
TEMPLATE_AUTHORS = ("YourNameHere, OtherNameHere", "Me!")


def _metadata(path: Path, text: str, name: str, description: str | None, authors: str | None) -> str:
    """Replace the template's example description and authors (they shipped in release JARs otherwise)."""
    description = description or f"{name}."
    if path.name in {"mods.toml", "neoforge.mods.toml"}:
        text = re.sub(r"(?s)description='''.*?'''", lambda _: f"description='''{description}'''", text, count=1)
        if authors:
            text = re.sub(r'(?m)^#?authors="[^"\n]*"', lambda _: f'authors="{authors}"', text, count=1)
        else:
            text = re.sub(r'(?m)^authors="YourNameHere, OtherNameHere"', '#authors=""', text, count=1)
    elif path.name == "fabric.mod.json":
        text = text.replace(f'"description": "{TEMPLATE_DESCRIPTIONS[1]}"', f'"description": {json.dumps(description)}')
        text = re.sub(r'(?s)"authors": \[.*?\]', lambda _: '"authors": [' + (json.dumps(authors) if authors else "") + "]", text, count=1)
    elif path.name == "gradle.properties":
        text = _set_property(text, "mod_description", description)
        text = _set_property(text, "mod_authors", authors or "")
    return text


def metadata_warnings(project: Path) -> list[str]:
    """Template text left in the mod's metadata: an example description or authors ship in the release JAR."""
    found = []
    for rel in ("src/main/resources/META-INF/neoforge.mods.toml", "src/main/resources/META-INF/mods.toml",
                "src/main/templates/META-INF/neoforge.mods.toml", "src/main/resources/fabric.mod.json", "gradle.properties"):
        path = project / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if any(t in text for t in TEMPLATE_DESCRIPTIONS):
            found.append(f"{rel}: the template's example description is still there (it ships in the JAR)")
        if any(t in text for t in TEMPLATE_AUTHORS):
            found.append(f"{rel}: the template's example authors are still there")
    return found


def stage_template(target: dict, stage: Path, mod_id: str, package: str, name: str, loader_version: str | None,
                   description: str | None = None, authors: str | None = None):
    """Extract the pinned template, renaming only its known example namespace."""
    from .targets import archive_path
    family = target["family"]
    token, namespace = ("modid", "com.example") if family == "fabric-loom" else ("examplemod", "com.example.examplemod")
    namespace_parts = tuple(namespace.split("."))
    overrides = target.get("overrides", {})
    with zipfile.ZipFile(archive_path(target)) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        strip = len({entry.filename.split("/", 1)[0] for entry in entries}) == 1 and all("/" in entry.filename for entry in entries)
        for entry in entries:
            relative = PurePosixPath(entry.filename)
            # A ":" makes a drive-letter or alternate-stream part on Windows, which escapes the stage.
            if relative.is_absolute() or ".." in relative.parts or "\\" in entry.filename or ":" in entry.filename:
                raise ValueError(f"Unsafe template archive path: {entry.filename!r}")
            parts = relative.parts[1:] if strip else relative.parts
            if not parts or parts[0] == ".github" or (family == "fabric-loom" and parts == ("LICENSE",)):
                continue
            # Change only the known template namespace, never arbitrary binary bytes.
            if len(parts) > 3 and parts[0] == "src" and parts[2] == "java" and parts[3:3 + len(namespace_parts)] == namespace_parts:
                path = stage.joinpath(*parts[:3], *package.split("."), *parts[3 + len(namespace_parts):])
            else:
                path = stage.joinpath(*[mod_id + part[len(token):] if part == token or part.startswith(token + ".") else part
                                        for part in parts])
            path.parent.mkdir(parents=True, exist_ok=True)
            data = archive.read(entry)
            if path.suffix not in {".jar", ".png"}:
                text = data.decode("utf-8").replace(token, mod_id)
                # Rewrite the namespace last so literal template words in a chosen package survive.
                if family == "fabric-loom":
                    if path.suffix in {".java", ".json"}:
                        text = text.replace(namespace, package)
                elif path.suffix == ".java" or path.name == "build.gradle":
                    text = text.replace(f"com.example.{mod_id}", package)
                if path.name in {"mods.toml", "neoforge.mods.toml", "fabric.mod.json"}:
                    text = text.replace("Example Mod", name)
                if path.name in {"mods.toml", "neoforge.mods.toml", "fabric.mod.json", "gradle.properties"}:
                    text = _metadata(path, text, name, description, authors)
                if path.name == "fabric.mod.json":
                    # The template's CC0 notice covers the template, not the mod written from it.
                    text = text.replace('"license": "CC0-1.0"', '"license": "All-Rights-Reserved"')
                    text = re.sub(r'(?s)[ \t]*"contact": \{.*?\},\r?\n', "", text, count=1)
                if path.name == "gradle.properties":
                    values = {"mod_id": mod_id, "mod_name": name, "mod_group_id": package}
                    if family == "fabric-loom":
                        values = {"group": package}
                        if "loom_version" in overrides:
                            values["loom_version"] = overrides["loom_version"]
                    if loader_version:
                        values[VERSION_KEY[family]] = loader_version
                    for key, value in values.items():
                        text = _set_property(text, key, value)
                    text = _set_property(text, "org.gradle.daemon", "false", add=True)
                if path.name == "gradle-wrapper.properties":
                    text = text.rstrip("\n") + f"\ndistributionSha256Sum={target['gradle_distribution_sha256']}\n"
                if path.name == "settings.gradle":
                    # Normal builds should not silently provision a different JDK.
                    text = _drop_foojay(text)
                if path.name == "build.gradle":
                    # The NeoForge MDK's datagen-cache exclude is relative to the project, but resource patterns are
                    # relative to each source dir, so it never matched: .cache/<hash> (with the datagen run's time)
                    # went into every jar and two builds of the same sources differed.
                    text = text.replace('exclude("src/generated/**/.cache")', 'exclude(".cache/**")')
                if path.name == "build.gradle" and family == "forge-fg":
                    if "forgegradle" in overrides:
                        text = re.sub(r"(id\s+['\"]net\.minecraftforge\.gradle['\"]\s+version\s+)['\"][^'\"]+['\"]",
                                      lambda match: f"{match[1]}'{overrides['forgegradle']}'", text, count=1)
                    if loader_version and "forge_version" not in text:
                        text = re.sub(r"(net\.minecraftforge:forge:[0-9.]+-)[0-9.]+", lambda match: match[1] + loader_version, text, count=1)
                data = text.encode("utf-8")
            path.write_bytes(data)
    if family == "fabric-loom":
        add_fabric_tests(stage, mod_id, package, name, target["minecraft"])
    ignore = stage / ".gitignore"
    # devshots (verify --client) plays in run-devshots/: a whole game directory that must never be committed.
    existing = ignore.read_text(encoding="utf-8") if ignore.is_file() else ""
    if "run-devshots" not in existing:
        ignore.write_text(existing.rstrip("\n") + ("\n\n" if existing else "") + "# minecraft-forge devshots game directory\nrun-devshots/\n",
                          encoding="utf-8", newline="\n")
    if (stage / "gradlew").is_file():
        (stage / "gradlew").chmod(0o755)


EXAMPLE_FIELDS = ("EXAMPLE_BLOCK", "EXAMPLE_BLOCK_ITEM", "EXAMPLE_ITEM", "EXAMPLE_TAB")


def _skip_code(text: str, index: int, stop) -> int:
    """Scan Java from index, skipping strings and comments; return the index just past the first char where stop(depth, char)."""
    depth = 0
    quote = None
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif text.startswith("//", index):
            index = text.find("\n", index)
            if index < 0:
                break
            continue
        elif text.startswith("/*", index):
            index = text.find("*/", index) + 2
            if index < 2:
                break
            continue
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if stop(depth, char):
                return index + 1
        elif stop(depth, char):
            return index + 1
        index += 1
    raise ValueError("Unbalanced Java source")


def _cut(text: str, start: int, end: int) -> str:
    """Remove text[start:end] with its whole lines and the line comments directly above it."""
    start = text.rfind("\n", 0, start) + 1
    while start:
        above = text.rfind("\n", 0, start - 1) + 1
        if not text[above:start].strip().startswith("//"):
            break
        start = above
    newline = text.find("\n", end)
    return text[:start] + text[(newline + 1) if newline >= 0 else len(text):]


def strip_example_java(text: str) -> str:
    """Drop the MDK's example block, item, creative tab and addCreative listener; unused imports go with them."""
    for field in EXAMPLE_FIELDS:
        match = re.search(r"(?m)^[ \t]*public static final [^=;]*\b" + field + r"\s*=", text)
        if match:
            text = _cut(text, match.start(), _skip_code(text, match.end(), lambda depth, char: depth == 0 and char == ";") - 1)
    match = re.search(r"(?m)^[ \t]*(?:(?:private|public|protected|static)\s+)*void\s+addCreative\s*\(", text)
    if match:
        body = text.index("{", match.end())
        text = _cut(text, match.start(), _skip_code(text, body + 1, lambda depth, char: depth == -1 and char == "}") - 1)
    for line in [line for line in text.splitlines(keepends=True) if "::addCreative" in line]:
        position = text.index(line)
        text = _cut(text, position, position + len(line) - 1)
    if re.search(r"\bEXAMPLE_|addCreative", text):
        raise ValueError("example content is still referenced")
    return _prune_imports(text)


def _prune_imports(text: str, *, code_only: bool = False) -> str:
    """Drop single-type imports whose simple name the code no longer mentions; collapse blank runs.

    code_only: whole-line comments and qualified uses (DeferredRegister.Blocks) do not count as a use.
    """
    lines = [line for line in text.splitlines() if not line.startswith("import ")]
    if code_only:
        lines = [line for line in lines if not line.lstrip().startswith(("//", "*", "/*"))]
    body = "\n".join(lines)
    use = r"(?<![\w.])" if code_only else r"\b"
    kept = []
    for line in text.splitlines(keepends=True):
        imported = re.fullmatch(r"import ([\w.]+)\.(\w+);\s*", line)
        if imported and not re.search(use + imported[2] + r"\b", body):
            continue
        kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "".join(kept))


def strip_examples(stage: Path, mod_id: str, package: str) -> list[str]:
    """Remove the template's example content; returns warnings for anything left in place."""
    warnings = []
    source = stage.joinpath("src/main/java", *package.split("."), "ExampleMod.java")
    if source.is_file():
        original = source.read_text(encoding="utf-8")
        try:
            stripped = strip_example_java(original)
        except ValueError as error:
            # Never block the scaffold on an unexpected template: keep the examples and say so.
            warnings.append(f"Kept the example content in {source.name}: {error}")
        else:
            source.write_text(stripped, encoding="utf-8", newline="\n")
    lang = stage / "src/main/resources/assets" / mod_id / "lang/en_us.json"
    if lang.is_file():
        keys = (f'"itemGroup.{mod_id}"', f'"block.{mod_id}.example_block"', f'"item.{mod_id}.example_item"')
        original = lang.read_text(encoding="utf-8")
        text = "".join(line for line in original.splitlines(keepends=True) if not line.strip().startswith(keys))
        try:
            json.loads(text)
        except ValueError:
            warnings.append(f"Kept the example names in {lang.name}: removing them would break the JSON")
        else:
            lang.write_text(text, encoding="utf-8", newline="\n")
    return warnings


TEMPLATE_MAIN = "ExampleMod"
# A main class with one of these simple names would shadow java.lang inside the mod's package.
JAVA_LANG_NAMES = frozenset({"Boolean", "Byte", "Character", "Class", "Double", "Enum", "Error", "Exception", "Float", "Integer",
                             "Iterable", "Long", "Math", "Module", "Number", "Object", "Override", "Package", "Process", "Record",
                             "Runnable", "Runtime", "Short", "String", "System", "Thread", "Throwable", "Void"})
# Example code of the templates' main and client classes, removed without examples; any of it left means the template changed.
EXAMPLE_LEFTOVERS = re.compile(r"\bConfig\b|commonSetup|onServerStarting|onClientSetup|ClientModEvents|IConfigScreenFactory"
                               r"|HELLO|MINECRAFT NAME|getUser\(\)|Hello Fabric world|DIRT BLOCK")
FABRIC_EXAMPLE_MIXINS = ("ExampleMixin", "ExampleClientMixin")


def pascal_case(text: str) -> str:
    return "".join(word[:1].upper() + word[1:] for word in re.findall(r"[A-Za-z0-9]+", text))


def main_class_name(stage: Path, mod_id: str, name: str) -> str | None:
    """`<PascalName>`, else `<PascalModId>Mod`: a valid identifier that collides with no class or import the template has."""
    sources = list(stage.joinpath("src").rglob("*.java"))
    taken = set(JAVA_LANG_NAMES) | {"Config", TEMPLATE_MAIN + "Client"}
    taken |= {path.stem for path in sources if path.stem not in (TEMPLATE_MAIN, TEMPLATE_MAIN + "Client")}
    for path in sources:
        if path.stem in (TEMPLATE_MAIN, TEMPLATE_MAIN + "Client"):
            taken |= set(re.findall(r"(?m)^import\s+(?:static\s+)?[\w.]*\.(\w+)\s*;", path.read_text(encoding="utf-8")))
    for candidate in (pascal_case(name), pascal_case(mod_id) + "Mod"):
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,79}", candidate) and not {candidate, candidate + "Client"} & taken:
            return candidate
    return None


def _source_texts(stage: Path) -> dict[Path, str]:
    texts = {}
    for path in stage.joinpath("src").rglob("*"):
        if path.is_file() and path.suffix in {".java", ".json", ".toml", ".properties", ".mcmeta", ".md", ".txt"}:
            texts[path] = path.read_text(encoding="utf-8")
    return texts


def _apply(plan: dict[Path, str | None]):
    """Write the planned files (None deletes); every text was computed and checked before the first write."""
    for path, text in plan.items():
        if text is None:
            path.unlink()
    for path, text in plan.items():
        if text is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")


def rename_main_class(stage: Path, main: str) -> dict[Path, str | None]:
    """Plan `ExampleMod` -> main and `ExampleModClient` -> mainClient in every source text and file name under src."""
    word = re.compile(r"\b" + TEMPLATE_MAIN + r"(Client)?\b")
    plan: dict[Path, str | None] = {}
    for path, text in _source_texts(stage).items():
        target = path
        if path.suffix == ".java" and word.fullmatch(path.stem):
            target = path.with_name(word.sub(lambda match: main + (match[1] or ""), path.stem) + ".java")
            plan[path] = None
        if target != path or word.search(text):
            plan[target] = word.sub(lambda match: main + (match[1] or ""), text)
    return plan


def _member_start(text: str, start: int) -> int:
    """Move a match start up over the annotation lines directly above it."""
    start = text.rfind("\n", 0, start) + 1
    while start:
        above = text.rfind("\n", 0, start - 1) + 1
        if not text[above:start].strip().startswith("@"):
            break
        start = above
    return start


def _drop_member(text: str, kind: str, name: str) -> str:
    """Remove a method (kind "void") or nested class (kind "class") with its annotations and the line comments above them."""
    match = re.search(r"(?m)^[ \t]*(?:(?:public|private|protected|static|final)\s+)*" + kind + r"\s+" + name + r"\b", text)
    if not match:
        return text
    body = text.index("{", match.end())
    end = _skip_code(text, body + 1, lambda depth, char: depth == -1 and char == "}")
    return _cut(text, _member_start(text, match.start()), end - 1)


def _drop_statement(text: str, needle: str) -> str:
    """Remove the statement (or annotation) on the line holding needle, with the line comments directly above it."""
    while (position := text.find(needle)) >= 0:
        start = text.rfind("\n", 0, position) + 1
        if text[start:position].lstrip().startswith(("//", "/*", "*")) or '"' in text[start:position].replace(needle, ""):
            raise ValueError(f"{needle} sits in a comment or string")
        if needle.startswith("@"):
            if text[position + len(needle):position + len(needle) + 1] == "(":
                end = _skip_code(text, position + len(needle), lambda depth, char: depth == 0 and char == ")")
            else:
                end = position + len(needle)
        else:
            end = _skip_code(text, start, lambda depth, char: depth == 0 and char == ";")
        cut = _cut(text, start, end - 1)
        if len(cut) >= len(text):
            raise ValueError(f"could not remove {needle}")
        text = cut
    return text


def _tidy(text: str) -> str:
    # No blank line left right after an opening or before a closing brace.
    text = re.sub(r"\n(?:[ \t]*\n)+([ \t]*\})", r"\n\1", re.sub(r"(\{[ \t]*\n)(?:[ \t]*\n)+", r"\1", text))
    return _prune_imports(text, code_only=True)


def clean_template_java(text: str, role: str) -> str:
    """Strip the template's example config use, setup logging and their listeners from the main or client class."""
    for kind, name in (("void", "commonSetup"), ("void", "onServerStarting"), ("void", "onClientSetup"), ("class", "ClientModEvents")):
        text = _drop_member(text, kind, name)
    # The bus registrations go with their last handler: the buses reject a subscriber without @SubscribeEvent methods.
    for needle in ("this::commonSetup", "EVENT_BUS.register(this)", "Config.SPEC", "IConfigScreenFactory.class",
                   'LOGGER.info("Hello Fabric world!")'):
        text = _drop_statement(text, needle)
    if role == "client":
        text = _drop_statement(text, "@EventBusSubscriber")
    text = _tidy(text)
    if EXAMPLE_LEFTOVERS.search(text):
        raise ValueError(f"template example code is still referenced ({EXAMPLE_LEFTOVERS.search(text)[0]})")
    if text.count("{") != text.count("}"):
        raise ValueError("unbalanced braces after removing the example code")
    return text


def clean_template_examples(stage: Path, mod_id: str, package: str, main: str) -> dict[Path, str | None]:
    """Plan the removal of the example config, setup logs and Fabric example mixins; raises ValueError for a template it does not know."""
    plan: dict[Path, str | None] = {}
    java = stage.joinpath("src/main/java", *package.split("."))
    roles = {java / f"{main}.java": "main", java / f"{main}Client.java": "client",
             stage.joinpath("src/client/java", *package.split("."), "client", f"{main}Client.java"): "client"}
    if not (java / f"{main}.java").is_file():
        raise ValueError(f"{main}.java not found")
    for path, role in roles.items():
        if path.is_file():
            plan[path] = clean_template_java(path.read_text(encoding="utf-8"), role)
    if (java / "Config.java").is_file():
        plan[java / "Config.java"] = None
    for path in stage.joinpath("src").rglob("*.java"):
        if path.stem in FABRIC_EXAMPLE_MIXINS:
            plan[path] = None
    for path in stage.joinpath("src").glob("*/resources/*.mixins.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in ("mixins", "client", "server"):
            if isinstance(data.get(key), list):
                data[key] = [entry for entry in data[key] if entry not in FABRIC_EXAMPLE_MIXINS]
        plan[path] = json.dumps(data, indent="\t") + "\n"
    remaining = [path for path in stage.joinpath("src").rglob("*.java") if plan.get(path, "") is not None]
    for path in remaining:
        text = plan.get(path) or path.read_text(encoding="utf-8")
        if re.search(r"\bConfig\.|\b(?:" + "|".join(FABRIC_EXAMPLE_MIXINS) + r")\b", text):
            raise ValueError(f"{path.name} still uses the removed example config or mixins")
    lang = stage / "src/main/resources/assets" / mod_id / "lang/en_us.json"
    if lang.is_file():
        rows = json.loads(lang.read_text(encoding="utf-8"))
        kept = {key: value for key, value in rows.items() if not key.startswith(f"{mod_id}.configuration.")}
        if kept != rows:
            plan[lang] = json.dumps(kept, indent=2, ensure_ascii=False) + "\n"
    return plan


def clean_scaffold(stage: Path, mod_id: str, package: str, name: str) -> tuple[str, list[str]]:
    """Without examples: rename the template's main/client classes after the mod and remove the example code.

    Each step is planned in memory and written only when the whole plan checks out; an unexpected template keeps its
    files and adds a warning. Returns the main class's simple name and the warnings.
    """
    warnings = []
    main = TEMPLATE_MAIN
    if stage.joinpath("src/main/java", *package.split("."), TEMPLATE_MAIN + ".java").is_file():
        chosen = main_class_name(stage, mod_id, name)
        if chosen is None:
            warnings.append(f"Kept the class name {TEMPLATE_MAIN}: neither {pascal_case(name)!r} nor "
                            f"{pascal_case(mod_id) + 'Mod'!r} is a free Java class name")
        else:
            try:
                plan = rename_main_class(stage, chosen)
            except ValueError as error:  # a source text that is not UTF-8
                warnings.append(f"Kept the class name {TEMPLATE_MAIN}: {error}")
            else:
                _apply(plan)
                main = chosen
    try:
        plan = clean_template_examples(stage, mod_id, package, main)
    except (ValueError, KeyError) as error:
        # Never block the scaffold on an unexpected template: keep its example code and say so.
        warnings.append(f"Kept the template's example config and setup code: {error}")
    else:
        _apply(plan)
    return main, warnings


def _git_in_work_tree(path: Path) -> bool:
    if os.environ.get("GIT_DIR") or os.environ.get("GIT_WORK_TREE"):
        return True
    return any((parent / ".git").exists() for parent in (path, *path.parents))


def commit_scaffold(project: Path, message: str = "Initial scaffold") -> dict:
    """Make a new project a Git repository with one commit of everything in it. Never raises: failures are the reason.

    Skipped when MCFORGE_GIT=0, when git is not on PATH, or inside an existing work tree. The user's Git identity is
    used; only without one the commit is made as mcforge <mcforge@localhost> (never a name derived from the machine).
    """
    project = Path(os.path.abspath(project))
    result = {"initialized": False, "commit": None, "reason": None}
    if os.environ.get("MCFORGE_GIT", "").strip().lower() in {"0", "false", "no", "off"}:
        return dict(result, reason="MCFORGE_GIT=0")
    git = shutil.which("git")
    if not git:
        return dict(result, reason="no git executable on PATH")
    if _git_in_work_tree(project):
        return dict(result, reason="inside an existing Git work tree")

    def run(*arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run([git, *arguments], cwd=project, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL, timeout=120)

    try:
        identity = run("-c", "user.useConfigOnly=true", "var", "GIT_COMMITTER_IDENT").returncode == 0
        options = ["-c", "commit.gpgsign=false"]
        options += ["-c", "user.useConfigOnly=true"] if identity else ["-c", "user.name=mcforge", "-c", "user.email=mcforge@localhost"]
        steps = [("init", "-q", "-b", "main"), ("add", "-A")]
        if os.name == "nt" and (project / "gradlew").is_file():
            # Windows checkouts do not track the executable bit; Linux and macOS clones need it to run ./gradlew.
            steps.append(("add", "--chmod=+x", "--", "gradlew"))
        steps.append((*options, "commit", "-q", "-m", message))
        for step in steps:
            completed = run(*step)
            result["initialized"] = result["initialized"] or step[0] == "init" and completed.returncode == 0
            if completed.returncode:
                lines = (completed.stderr or completed.stdout).strip().splitlines()
                label = "commit" if "commit" in step else step[0]
                return dict(result, reason=f"git {label} failed: " + (lines[-1] if lines else f"exit {completed.returncode}"))
        head = run("rev-parse", "HEAD")
        result["commit"] = head.stdout.strip() if head.returncode == 0 else None
    except (OSError, subprocess.SubprocessError) as error:
        return dict(result, reason=f"git failed: {error}")
    return result


def loader_version_ok(target: dict, version: str) -> bool:
    if target["family"] == "neoforge-mdg":
        minecraft = target["minecraft"].split(".")
        # NeoForge drops the leading "1." of classic versions: 1.21.1 -> 21.1.x, 26.3 -> 26.3.x.
        prefix = ".".join((minecraft[1:] + ["0"])[:2]) if minecraft[0] == "1" else ".".join(minecraft[:2])
        return bool(re.fullmatch(re.escape(prefix) + r"\.\d+(?:\.\d+)?", version))
    return bool(re.fullmatch(r"\d+(?:\.\d+){1,3}", version))


def init_project(destination: Path, mod_id: str, package: str, name: str, neo_version: str | None = None, *,
                 with_tests: bool = False, examples: bool = True, loader: str | None = None, minecraft: str | None = None,
                 loader_version: str | None = None, target_id: str | None = None, fetch: bool = False, git: bool = True,
                 description: str | None = None, authors: str | None = None) -> dict:
    """Create a project; without examples the template's example code goes and its main class is named after the mod.

    git: make the published project a Git repository with one commit (also skipped by MCFORGE_GIT=0). A caller that
    writes more files after this returns passes git=False and calls commit_scaffold itself.
    """
    destination = Path(os.path.abspath(destination))
    guard_output(destination)
    if destination.exists():
        raise ValueError(f"Destination must not exist: {destination} (existing files are never overwritten); "
                         f"choose a new folder, e.g. {destination.with_name(destination.name + '-new')}")
    if not Path(destination.anchor).is_dir():
        raise ValueError(f"Drive or root {destination.anchor} does not exist (from {destination})")
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", mod_id):
        suggestion = re.sub(r"[^a-z0-9_]+", "_", mod_id.lower()).strip("_")[:64]
        suggestion = suggestion if re.fullmatch(r"[a-z][a-z0-9_]{1,63}", suggestion) else "my_mod"
        raise ValueError(f"mod-id {mod_id!r} must match [a-z][a-z0-9_]{{1,63}} (a lowercase letter, then lowercase letters, "
                         f"digits or underscores), e.g. {suggestion}")
    if (with_tests or loader == "fabric" or str(target_id).startswith("fabric")) and len(mod_id) > 58:
        raise ValueError(f"--with-tests requires mod-id at most 58 characters to leave room for _tests; {mod_id!r} has "
                         f"{len(mod_id)}, e.g. {mod_id[:58].rstrip('_')}")
    if not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+", package) or any(p in JAVA_WORDS for p in package.split(".")):
        raise ValueError(f"package {package!r} must be dotted lowercase Java identifiers, without Java keywords, "
                         f"e.g. dev.example.{mod_id if mod_id not in JAVA_WORDS else 'mymod'}")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}", name):
        suggestion = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 _.-]+", " ", name)).strip(" _.-")[:80]
        suggestion = suggestion if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}", suggestion) else "My Mod"
        raise ValueError(f"name {name!r} must be 1-80 plain letters, numbers, spaces, underscores, dots or hyphens, "
                         f"starting with a letter or digit, e.g. {suggestion!r}")
    for label, value in (("description", description), ("authors", authors)):
        if value is not None and not TEXT_FIELD.fullmatch(value):
            raise ValueError(f"--{label} must be 1-300 characters without quotes, backslashes, line breaks, $ or <% (Gradle expands those)")
    from .targets import resolve_remote, select_target
    if fetch:
        target = resolve_remote(loader or "neoforge", minecraft or "", loader_version or neo_version)
    else:
        target = select_target(loader, minecraft, target_id)
    family = target["family"]
    version = loader_version or neo_version or target.get("loader_version")
    if version and not loader_version_ok(target, version):
        if target["id"] == "neoforge-1.21.1":
            raise ValueError("This provider supports only Minecraft 1.21.1 / NeoForge 21.1.x")
        raise ValueError(f"Loader version {version} does not belong to {target['loader']} for Minecraft {target['minecraft']}")
    if with_tests and target["id"] != "neoforge-1.21.1":
        raise ValueError("The GameTest starter targets neoforge-1.21.1; other targets use verify PROJECT --load")
    if target["id"] == "neoforge-1.21.1":
        verify_vendor()
    destination.parent.mkdir(parents=True, exist_ok=True)      # after every argument check: a refused call writes nothing
    with tempfile.TemporaryDirectory(prefix=".mcforge-", dir=destination.parent) as scratch:
        stage = Path(scratch) / "project"
        stage.mkdir()
        stage_template(target, stage, mod_id, package, name, version, description, authors)
        if digest(stage / "gradle/wrapper/gradle-wrapper.jar") != target["gradle_wrapper_sha256"]:
            raise ValueError("Template wrapper differs from its recorded hash")
        warnings = [] if examples else strip_examples(stage, mod_id, package)
        if with_tests:
            # Without examples the test mod keeps its arena and reporter, plus a load test instead of the example tests.
            add_testing_starter(stage, mod_id, package, load_only=not examples)
        main = TEMPLATE_MAIN
        if not examples:
            # After the test overlay, so the rename also reaches any test class that names the main class.
            main, cleaned = clean_scaffold(stage, mod_id, package, name)
            warnings += cleaned
        from .project import read_target
        actual = read_target(stage)
        lock = {"toolkit_version": __version__, "minecraft": actual["minecraft"]}
        if family == "neoforge-mdg":
            lock["neo_version"] = actual["neo_version"]
        lock.update({"java_major": actual["java_major"], "mod_id": mod_id, "package": package,
                     "template_commit": target.get("commit"), "template_sha256": target["sha256"],
                     "gradle_wrapper_sha256": target["gradle_wrapper_sha256"],
                     "loader": target["loader"], "family": family, "target_id": target["id"], "template_tier": target["tier"]})
        if stage.joinpath("src/main/java", *package.split("."), main + ".java").is_file():
            lock["main_class"] = f"{package}.{main}"
        if with_tests:
            lock["with_tests"] = True
        if not examples:
            lock["examples"] = False
            if with_tests:
                lock["starter"] = False
        if family == "fabric-loom":
            lock["game_tests"] = "fabric"
        lock["target"] = actual
        loader_line = {"neoforge-mdg": "NeoForge", "forge-fg": "Forge", "fabric-loom": "Fabric loader"}[family] + f" {actual[VERSION_KEY[family]]}"
        (stage / "mcforge-project.json").write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
        (stage / "AGENTS.md").write_text(f"# Mod authoring\n\nRead mcforge-project.json and STATE.md first. Target Minecraft {actual['minecraft']} / {loader_line} / Java {actual['java_major']}.\nToolkit: `minecraft-forge` on PATH, or the folder holding Minecraft-Forge.ps1; `minecraft-forge doctor` checks it.\nRead that toolkit's AGENTS.md, then only the guide needed for this task (start with: guide {GUIDE[family]}).\nUse the pinned Gradle wrapper. Keep ATLauncher, installed mods, worlds and saves read-only.\nVerify signatures in exact generated sources; build success does not prove gameplay compatibility.\nDo not publish without explicit authorization.\n", encoding="utf-8")
        (stage / "WORKSPACE_OWNERSHIP.md").write_text("# Workspace ownership\n\nProject root and active source: this directory. One owner for all agents.\nLocal/private; no remote or publication authorized. Version: the project's Gradle version property.\nRead-only references: launcher instances and all installed mods/saves. Outputs: build/ and run/.\nRecovery: preserve source and read STATE.md before continuing.\n", encoding="utf-8")
        (stage / "STATE.md").write_text("# State\n\nGoal: replace the official example with the requested mod.\nDone: pinned template created; no builds or runtime checks yet.\nNext: inspect source and Gradle tasks; implement one feature and add meaningful tests.\nBuild: toolkit gradle command, project path, build. Output: build/libs/.\nRuntime: unverified.\n", encoding="utf-8")
        if target["tier"] != "bundled":
            with (stage / "STATE.md").open("a", encoding="utf-8") as stream:
                stream.write(f"\nTemplate: fetched on demand from {target['url']} (sha256 {target['sha256']}); no toolkit release built this target.\n")
        if with_tests and not examples:
            with (stage / "STATE.md").open("a", encoding="utf-8") as stream:
                stream.write("\nTest mod in src/gameTest: LoadSmokeTest and ArenaTests (arena template; stand at ArenaTests.STAND, y = 2). Not yet run.\nRun: toolkit verify PROJECT. Final JAR excludes the test mod.\n")
        elif with_tests:
            with (stage / "STATE.md").open("a", encoding="utf-8") as stream:
                stream.write("\nOpt-in starter: two GameTests and a recipe data provider included in src/gameTest (not yet run).\nRun: toolkit verify PROJECT --starter; verify PROJECT --check rechecks receipt freshness.\nReport: build/reports/gametest/results.xml. Receipt/logs: build/mcforge/. Final JAR excludes the test mod; generated recipe is included.\n")
        publish_project(stage, destination)
    next_step = "verify PROJECT --starter" if with_tests and examples else "gradle PROJECT tasks; verify PROJECT"
    result = {"project": str(destination), "lock": lock, "next": next_step}
    result["git"] = commit_scaffold(destination) if git else {"initialized": False, "commit": None, "reason": "not requested"}
    if result["git"]["reason"] and (result["git"]["initialized"] or result["git"]["reason"].startswith("git ")):
        # A failed Git step is reported, never fatal; skips (MCFORGE_GIT=0, no git, existing work tree) are only the reason.
        warnings.append(f"Git: {result['git']['reason']}")
    if warnings:
        result["warnings"] = warnings
    return result
