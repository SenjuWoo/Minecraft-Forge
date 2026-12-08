"""`preflight`: predict the next launch failure of a pack from its JARs and say what killed the last launch.

Three read-only parts, one walk over every enabled JAR and its nested (jar-in-jar) JARs:

- resolve_dependencies: the loader's own dependency check (missing, outside_range, incompatible, discouraged),
  with nested providers, the highest version among duplicates, and the instance's minecraft/neoforge versions.
- mixin_conflicts: injectors of different mods that collide on the same target method (two @Redirect of one call,
  two @Overwrite, an @Overwrite over another mod's injector, two @ModifyConstant of one constant).
- last_launch: which file holds the newest evidence (crash report, latest.log, hs_err) and what it says.

Nothing is extracted to disk or executed; reads are bounded like inventory and links.
"""
from __future__ import annotations

import functools
import io
import json
import os
from pathlib import Path
import re
import time
import zipfile

from .inventory import MAX_ARCHIVE_BYTES, _manifest, new_result, read_metadata
from .links import (MAX_CLASS_BYTES, MAX_NESTED_BYTES, MAX_NESTED_DEPTH, NESTED_DIRS, PLATFORM_PREFIXES, READ_ERRORS, _bounded_member,
                    jarjar_dropped, jarjar_entries, loader_family, nested_listing, parse_mixin)

MAX_CONFIG_BYTES = 1024 * 1024
MAX_LOG_TAIL = 2 * 1024 * 1024
MAX_REPORT_BYTES = 512 * 1024
MAX_ERRORS = 100
# A crash report written by the launch that also wrote latest.log is a few seconds older than the log's last line.
SAME_LAUNCH_SECONDS = 30
RUNNING_SECONDS = 120  # a log this fresh with no verdict: the game is still open
BLOCKING_DEPENDENCIES = ("missing", "outside_range", "bad_range", "incompatible")
FABRIC_PLATFORM = {"minecraft", "java", "fabricloader", "quilt_loader"}  # "fabric" is a mod: Fabric API provides it

MIXIN = "Lorg/spongepowered/asm/mixin/"
INJECTION = MIXIN + "injection/"
INJECTORS = {INJECTION + "Redirect;": "Redirect", INJECTION + "ModifyConstant;": "ModifyConstant", INJECTION + "Inject;": "Inject",
             INJECTION + "ModifyArg;": "ModifyArg", INJECTION + "ModifyArgs;": "ModifyArgs",
             INJECTION + "ModifyVariable;": "ModifyVariable", MIXIN + "Overwrite;": "Overwrite"}
MIXINEXTRAS = "Lcom/llamalad7/mixinextras/injector/"
ALWAYS_PRESENT = {"HEAD", "RETURN", "TAIL"}


# ---------------------------------------------------------------- versions
# Maven ComparableVersion / VersionRange, which FML uses for every dependency check (neoforgespi MavenVersionAdapter).

_QUALIFIERS = ("alpha", "beta", "milestone", "rc", "snapshot", "", "sp")
_ALIASES = {"ga": "", "final": "", "release": "", "cr": "rc"}


def _qualifier(text: str) -> tuple:
    return (_QUALIFIERS.index(text), "") if text in _QUALIFIERS else (len(_QUALIFIERS), text)


def _string_item(text: str, followed_by_digit: bool) -> tuple:
    if followed_by_digit and len(text) == 1:
        text = {"a": "alpha", "b": "beta", "m": "milestone"}.get(text, text)
    return ("s", _ALIASES.get(text, text))


def _parse_version(version: str) -> list:
    """Items: ("i", int), ("s", qualifier) or a nested list ('-' and digit/letter transitions open one)."""
    text = str(version).lower()
    root = current = []
    stack = [root]
    digit, start = False, 0

    def item(is_digit, value, followed=False):
        return ("i", int(value)) if is_digit else _string_item(value, followed)

    for index, char in enumerate(text):
        if char == ".":
            current.append(("i", 0) if index == start else item(digit, text[start:index]))
            start = index + 1
        elif char == "-":
            current.append(("i", 0) if index == start else item(digit, text[start:index]))
            start = index + 1
            child = []
            current.append(child)
            current = child
            stack.append(child)
        elif char.isascii() and char.isdigit():  # int() rejects superscript and other Unicode digits
            if not digit and index > start:
                current.append(item(False, text[start:index], True))
                start = index
                child = []
                current.append(child)
                current = child
                stack.append(child)
            digit = True
        else:
            if digit and index > start:
                current.append(item(True, text[start:index]))
                start = index
                child = []
                current.append(child)
                current = child
                stack.append(child)
            digit = False
    if len(text) > start:
        current.append(item(digit, text[start:]))
    for items in reversed(stack):
        # ListItem.normalize: from the end, drop null items (0, release qualifiers, empty lists); stop at the first
        # other non-list item, look past non-empty lists.
        for index in range(len(items) - 1, -1, -1):
            value = items[index]
            if value in (("i", 0), ("s", "")) or value == []:
                del items[index]
            elif not isinstance(value, list):
                break
    return root


def _cmp_item(left, right) -> int:
    if left is None:
        return -_cmp_item(right, None) if right is not None else 0
    if isinstance(left, list):
        if right is None:
            return _cmp_item(left[0], None) if left else 0
        if not isinstance(right, list):
            return -1 if right[0] == "i" else 1
        for index in range(max(len(left), len(right))):
            a = left[index] if index < len(left) else None
            b = right[index] if index < len(right) else None
            result = _cmp_item(a, b) if a is not None else -_cmp_item(b, None)
            if result:
                return result
        return 0
    kind, value = left
    if kind == "i":
        if right is None:
            return 0 if value == 0 else 1
        if isinstance(right, list) or right[0] == "s":
            return 1
        return (value > right[1]) - (value < right[1])
    if right is None:
        a, b = _qualifier(value), _qualifier("")
        return (a > b) - (a < b)
    if isinstance(right, list) or right[0] == "i":
        return -1
    a, b = _qualifier(value), _qualifier(right[1])
    return (a > b) - (a < b)


@functools.lru_cache(maxsize=4096)
def _parsed(version: str) -> list:
    return _parse_version(version)


def compare_versions(left: str, right: str) -> int:
    """Maven ComparableVersion order (what FML compares with): -1, 0 or 1."""
    return _cmp_item(_parsed(str(left)), _parsed(str(right)))


# FML passes every range for a mod whose version is this placeholder (an unexpanded jar version); assembled so the
# release hygiene scan does not take it for one of ours.
NONE_VERSION = "0.0" + "NONE"


def range_valid(spec: str | None) -> bool:
    """Whether a Maven range parses as VersionRange.createFromVersionSpec does: a bare version, or bracketed
    restrictions ("[1.2,)", "(,2.0]", "[1.2]", comma-joined) with nothing left over and at most one comma in each."""
    text = re.sub(r"\s+", "", str(spec or ""))
    if not text or text == "*" or text[0] not in "[(":
        return not any(char in text for char in "[](),") or text == "*"
    while text:
        if text[0] not in "[(":
            return False
        close = min((index for index in (text.find("]"), text.find(")")) if index >= 0), default=-1)
        if close < 0:
            return False
        body = text[1:close]
        if body.count(",") > 1 or ("," not in body and (not body or text[0] != "[" or text[close] != "]")):
            return False
        text = text[close + 1:]
        if text.startswith(","):
            text = text[1:]
            if not text:
                return False
    return True


def in_range(version: str | None, spec: str | None) -> bool | None:
    """Maven VersionRange.containsVersion. A bare version ("1.2") is a soft requirement that matches anything, as in
    FML; "[1.2,)", "(,2.0]", "[1.2]" and comma-joined groups are restrictions. None: version or spec unreadable."""
    if spec is None or not str(spec).strip() or str(spec).strip() == "*":
        return True
    if str(version) == NONE_VERSION:
        return True
    if not _known(version):
        return None
    spec = re.sub(r"\s+", "", str(spec))
    restrictions = []
    while spec and spec[0] in "[(":
        close = min((index for index in (spec.find("]"), spec.find(")")) if index >= 0), default=-1)
        if close < 0:
            return None
        restrictions.append(spec[:close + 1])
        spec = spec[close + 1:].lstrip(",")
    if not restrictions:
        return True if spec else None
    for item in restrictions:
        body = item[1:-1]
        if "," not in body:
            if compare_versions(version, body) == 0:
                return True
            continue
        low, _, high = body.partition(",")
        if low:
            result = compare_versions(low, version)
            if result > 0 or (result == 0 and item[0] == "("):
                continue
        if high:
            result = compare_versions(high, version)
            if result < 0 or (result == 0 and item[-1] == ")"):
                continue
        return True
    return False


# FML's VersionSupportMatrix: on Minecraft 1.21.1 a range that fails for the real version also passes when it
# contains minecraft 1.21 or neoforge 21.0.166 (mods built for 1.21 keep loading).
SUPPORT_MATRIX = {"1.21.1": {"minecraft": ("1.21",), "neoforge": ("21.0.166",)}}


def _known(version) -> bool:
    return bool(version) and "${" not in str(version) and bool(re.search(r"\d", str(version)))


# ---------------------------------------------------------------- the walk

class _Scan:
    def __init__(self, side: str, mixins: bool):
        self.side, self.want_mixins = side, mixins
        self.archives: list[dict] = []
        self.unreadable: list[str] = []
        self.unreadable_rows: list[dict] = []
        self.errors: list[str] = []
        self.read_errors = 0
        self.configs = 0
        self.classes = 0
        self.top = 0
        self.config_data: dict[str, dict] = {}  # mixin config name -> JSON (a child config may name a parent in another JAR)
        self.loader: str | None = None  # set by mark()

    def error(self, text: str):
        self.read_errors += 1
        if len(self.errors) < MAX_ERRORS:
            self.errors.append(text)

    def unread(self, label: str, error: Exception):
        """A JAR (top-level or nested) that could not be opened: nothing in it was checked."""
        self.error(f"{label}: {error}")
        self.unreadable.append(label)
        self.unreadable_rows.append({"file": label, "error": str(error)[:300]})

    def walk(self, archive: zipfile.ZipFile, label: str, top: str, depth: int, versions: dict | None = None,
             parent: dict | None = None, listed: dict | None = None):
        meta = new_result(label, label.rsplit("/", 1)[-1])
        try:
            manifest = read_metadata(archive, meta)
        except READ_ERRORS as error:
            self.unread(label, error)
            return
        # The archive opened but a metadata file did not parse: what it declares was not checked. Errors in metadata the
        # loader skips (fabric.mod.json beside a mods.toml) are read errors only, not a row.
        for text in meta["errors"]:
            self.error(f"{label}: {text}")
        if meta["errors"]:
            skipped = [name for name in meta["metadata"] if name.endswith(".json") or name == "META-INF/mods.toml"] \
                if "META-INF/neoforge.mods.toml" in meta["metadata"] else \
                [name for name in meta["metadata"] if name.endswith(".json")] if "META-INF/mods.toml" in meta["metadata"] else []
            relevant = [text for text in meta["errors"] if not any(text.startswith(name + ":") for name in skipped)]
            if relevant:
                self.unreadable_rows.append({"file": label, "error": "; ".join(relevant)[:300]})
        # A nested mods.toml with version ${file.jarVersion} and no manifest version: the parent's jarjar metadata.json
        # names the artifact version FML resolves it to.
        for mod in meta["mods"]:
            if not _known(mod["version"]) and versions and versions.get(label):
                mod["version"] = versions[label]
        # parent/listed: whether the containing JAR lists this one for FML (jarjar metadata.json) or Fabric/Quilt
        # (`jars`); mark() turns that into "loadable" once the loader is known.
        record = {"label": label, "top": top, "depth": depth, "meta": meta, "injectors": [], "parent": parent,
                  "listed": listed or {}, "loadable": True, "configs": [],
                  "classes": {name[:-6] for name in archive.namelist() if name.endswith(".class") and not name.startswith("META-INF/")}}
        self.archives.append(record)
        if self.want_mixins:
            configs = list(meta["mixins"])
            configs += [part.strip() for part in manifest.get("MixinConfigs", "").split(",") if part.strip()]
            mod_id = meta["mods"][0]["mod_id"] if meta["mods"] else meta["file"]
            for config in dict.fromkeys(name for name in configs if isinstance(name, str)):
                self.read_config(archive, record, mod_id, config)
        nested_versions = {}
        for entry in meta.get("nested_jars", []):
            version = entry.get("version")
            version = version.get("artifactVersion") if isinstance(version, dict) else version
            if entry.get("path") and isinstance(version, str):
                nested_versions[f"{label}!/{entry['path']}"] = version
        if depth >= MAX_NESTED_DEPTH:
            return
        nested = [info for info in archive.infolist() if info.filename.endswith(".jar") and info.filename.startswith(NESTED_DIRS)]
        listing = nested_listing(archive) if nested else {}
        for info in nested:
            name = info.filename
            child = f"{label}!/{name}"
            listed = {family: name in paths for family, paths in listing.items()}
            try:
                with zipfile.ZipFile(io.BytesIO(_bounded_member(archive, info, MAX_NESTED_BYTES))) as inner:
                    self.walk(inner, child, top, depth + 1, nested_versions, record, listed)
            except READ_ERRORS as error:
                self.unread(child, error)

    def read_config(self, archive: zipfile.ZipFile, record: dict, mod_id: str, config: str):
        try:
            data = json.loads(_bounded_member(archive, archive.getinfo(config), MAX_CONFIG_BYTES).decode("utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("mixin config root must be an object")
        except KeyError:
            return  # a config another loader's metadata names (not shipped in this JAR) is not an error here
        except (*READ_ERRORS, UnicodeError) as error:
            self.error(f"{record['label']}: {config}: {error}")
            return
        self.configs += 1
        self.config_data.setdefault(config, data)
        package = str(data.get("package") or "").replace(".", "/").strip("/")
        lists = ["mixins", "client" if self.side == "client" else "server"]
        for key in lists:
            if data.get(key) is not None and not isinstance(data[key], list):
                self.error(f"{record['label']}: {config}: \"{key}\" is not a list")
        names = [name for key in lists if isinstance(data.get(key), list) for name in data[key] if isinstance(name, str)]
        # priority and default_require are filled by resolve() once every config (and so every parent) is known
        settings = {"mod_id": mod_id, "file": record["label"], "config": config, "plugin": data.get("plugin"),
                    "default_require": 0, "priority": 1000}
        summary = {"mod_id": mod_id, "file": record["label"], "config": config, "plugin": data.get("plugin"),
                   "required": data.get("required") is True, "mixins": [], "refmap": self.read_refmap(archive, record, config, data)}
        record["configs"].append(summary)
        for name in dict.fromkeys(names):
            path = (package + "/" if package else "") + name.replace(".", "/") + ".class"
            try:
                parsed = parse_mixin(_bounded_member(archive, archive.getinfo(path), MAX_CLASS_BYTES))
            except KeyError:
                self.error(f"{record['label']}: {config}: listed mixin {name} is not in the JAR")
                continue
            except READ_ERRORS as error:
                self.error(f"{record['label']}: {path}: {error}")
                continue
            self.classes += 1
            summary["mixins"].append((name, parsed["targets"]))
            record["injectors"].extend(_injectors(parsed, name, settings))

    def read_refmap(self, archive: zipfile.ZipFile, record: dict, config: str, data: dict) -> dict | None:
        """{name, values, intermediary, named_intermediary, example} of the refmap a mixin config names, or None."""
        name = data.get("refmap")
        if not isinstance(name, str):
            return None
        try:
            refmap = json.loads(_bounded_member(archive, archive.getinfo(name), MAX_CONFIG_BYTES).decode("utf-8-sig"))
        except KeyError:
            return None  # a missing refmap is normal for Mojang-mapped (NeoForge 1.20.5+) builds
        except (*READ_ERRORS, UnicodeError) as error:
            self.error(f"{record['label']}: {config}: refmap {name}: {error}")
            return None
        mappings = refmap.get("mappings") if isinstance(refmap, dict) else None
        if mappings is not None and not isinstance(mappings, dict):
            self.error(f"{record['label']}: {config}: refmap {name}: \"mappings\" is not an object")
            mappings = None
        values = [value for table in (mappings or {}).values() if isinstance(table, dict) for value in table.values() if isinstance(value, str)]
        foreign = [value for value in values if _INTERMEDIARY.search(value)]
        environments = list((refmap.get("data") or {}).keys()) if isinstance(refmap, dict) and isinstance(refmap.get("data"), dict) else []
        return {"name": name, "values": len(values), "intermediary": len(foreign), "example": foreign[0] if foreign else None,
                "named_intermediary": any(key.endswith(":intermediary") for key in environments)}

    def mark(self, loader: str | None):
        """Set each record's "loadable" for this loader: top-level JARs always; a nested JAR only when its parent is
        loadable and lists it for the loader family (FML ignores unlisted JARs under META-INF/jars/, Fabric unlisted
        ones under META-INF/jarjar/). An unknown loader keeps every JAR (the historical behaviour)."""
        self.loader = loader
        family = loader_family(loader)
        for record in self.archives:  # parents are walked (and appended) before their children
            parent = record["parent"]
            record["loadable"] = parent is None or family is None or bool(parent["loadable"] and record["listed"].get(family))
        if family == "fml":  # one nested copy per group:artifact (FML JarJar), the same rule links applies
            candidates = []
            for index, record in enumerate(self.archives):
                parent = record["parent"]
                if record["loadable"] and parent is not None:
                    entry = jarjar_entries(parent["meta"]["nested_jars"]).get(record["label"].rsplit("!/", 1)[-1])
                    if entry:
                        candidates.append((index, *entry))
            dropped = jarjar_dropped(candidates)
            for index, record in enumerate(self.archives):
                parent = record["parent"]
                if index in dropped or (parent is not None and not parent["loadable"]):
                    record["loadable"] = False

    def setting(self, config: str, read) -> int | None:
        """A config value, else its parent's (Mixin copies mixinPriority and injector options from a parent config)."""
        seen = set()
        while config and config not in seen and config in self.config_data:
            seen.add(config)
            data = self.config_data[config]
            value = read(data)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
            config = data.get("parent") if isinstance(data.get("parent"), str) else None
        return None

    def resolve(self):
        def require(data):
            return data.get("injectors", {}).get("defaultRequire") if isinstance(data.get("injectors"), dict) else None
        for record in self.archives:
            for entry in record["injectors"]:
                priority = self.setting(entry["config"], lambda data: data.get("mixinPriority"))
                entry["priority"] = entry["class_priority"] if entry["class_priority"] is not None else (1000 if priority is None else priority)
                entry["default_require"] = self.setting(entry["config"], require) or 0
                entry["effective_require"] = entry["require"] if entry["require"] >= 0 else entry["default_require"]


def scan(paths, side: str = "client", mixins: bool = True) -> _Scan:
    """One bounded walk over the JARs and their nested JARs (metadata, and with mixins the listed mixin classes)."""
    result = _Scan(side, mixins)
    for path in sorted(Path(item) for item in paths):
        try:
            if path.stat().st_size > MAX_ARCHIVE_BYTES:
                raise ValueError("archive exceeds 512 MiB inspection limit")
            with zipfile.ZipFile(path) as archive:
                result.walk(archive, path.name, path.name, 0)
            result.top += 1
        except READ_ERRORS as error:
            result.unread(path.name, error)
    result.resolve()
    return result


# ---------------------------------------------------------------- A. dependencies

def _platform(platform: dict | None, archives: list[dict]) -> dict:
    platform = dict(platform or {})
    loader = (platform.get("loader") or "").lower() or None
    if loader is None:
        # No launcher metadata (a bare mods folder): the metadata most JARs carry names the loader family.
        counts = {"neoforge": 0, "forge": 0, "fabric": 0}
        for record in archives:
            if record["depth"]:
                continue
            found = record["meta"]["metadata"]
            key = ("neoforge" if "META-INF/neoforge.mods.toml" in found else "forge" if "META-INF/mods.toml" in found
                   else "fabric" if found else None)
            if key:
                counts[key] += 1
        loader = max(counts, key=counts.get) if any(counts.values()) else None
    platform["loader"] = loader
    return platform


def resolve_dependencies(jars, platform: dict | None = None, side: str = "client", _scanned: _Scan | None = None) -> list[dict]:
    """The loader's dependency check over JAR paths (top-level and nested providers).

    platform: {"loader": neoforge|forge|fabric|quilt|None, "loader_version": V|None, "minecraft": V|None}; an unknown
    version skips that platform's rows instead of guessing. side "client" skips SERVER-only rows, "server" CLIENT-only.
    Rows: {owner, owner_file, needs, type, version_range, installed, installed_file, status, reason, side} plus the
    historical inventory keys (jar = owner_file). status: missing, outside_range, incompatible, discouraged (not
    blocking), nested? (only when a nested archive could not be read and its name matches).

    NeoForge/Forge: only FML metadata counts (neoforge.mods.toml before mods.toml); an optional dependency that is
    installed outside its range fails FML too and is reported as outside_range. Fabric/Quilt: depends -> missing,
    breaks with "*" -> incompatible; Fabric version predicates are not evaluated."""
    scanned = _scanned or scan(jars, side, mixins=False)
    platform = _platform(platform, scanned.archives)
    loader = platform["loader"]
    scanned.mark(loader)
    archives = [record for record in scanned.archives if record["loadable"]]
    fabric = loader in ("fabric", "quilt")

    def view(record):
        """What this loader reads from the JAR: FML the mods.toml block; Fabric/Quilt the fabric.mod.json block, which a
        multi-loader JAR keeps under meta["fabric"] beside its mods.toml. None: nothing this loader reads."""
        meta = record["meta"]
        toml = any(name.endswith(".toml") for name in meta["metadata"])
        if not fabric:
            return meta if toml else None
        return meta.get("fabric") if toml else meta

    provided: dict[str, tuple[str | None, str]] = {}
    for record in archives:
        meta = view(record)
        if meta is None:
            if fabric:  # a Forge-only JAR on Fabric still answers to its ids for presence (the historical behaviour)
                meta = record["meta"]
            else:
                continue
        for mod in meta["mods"]:
            current = provided.get(mod["mod_id"])
            version = mod["version"] if _known(mod["version"]) else None
            if current is None or (version and (current[0] is None or compare_versions(version, current[0]) > 0)):
                provided[mod["mod_id"]] = (version, record["label"])
        if fabric:  # an id another mod answers to (`provides`): a renamed or bundled mod
            for alias in meta.get("provides", []):
                version = alias["version"] if _known(alias.get("version")) else None
                provided.setdefault(alias["mod_id"], (version, record["label"]))
    from .launchers import PLATFORM_IDS
    platform_versions = {}
    if not fabric:
        if platform.get("minecraft"):
            platform_versions["minecraft"] = str(platform["minecraft"])
        if platform.get("loader_version") and loader in ("neoforge", "forge"):
            platform_versions[loader] = str(platform["loader_version"])
    squash = lambda text: re.sub(r"[^a-z0-9]", "", str(text).lower())
    unreadable = " ".join(squash(label.rsplit("/", 1)[-1]) for label in scanned.unreadable)
    rows, seen = [], set()
    for record in archives:
        meta = view(record)
        if meta is None:
            continue
        own = {mod["mod_id"] for mod in meta["mods"]}
        for dependency in meta["dependencies"]:
            needs, owner = dependency.get("mod_id"), dependency.get("owner")
            if not isinstance(needs, str) or not needs:
                continue
            # A losing duplicate (lower version of the same mod) is not loaded: its declarations do not count.
            if owner in own and provided.get(owner, (None, record["label"]))[1] != record["label"]:
                continue
            wanted = str(dependency.get("type") or "").lower()
            if fabric:
                wanted = {"depends": "required", "breaks": "incompatible"}.get(wanted)
                if wanted is None or needs in FABRIC_PLATFORM:
                    continue
            elif wanted not in ("required", "optional", "incompatible", "discouraged"):
                continue
            dep_side = str(dependency.get("side") or "BOTH").upper()
            if (side == "client" and dep_side == "SERVER") or (side == "server" and dep_side == "CLIENT"):
                continue
            spec = dependency.get("version_range")
            spec = spec if isinstance(spec, str) else None if spec is None else json.dumps(spec)
            if needs in PLATFORM_IDS or needs in platform_versions:
                if needs not in platform_versions:
                    continue
                installed, installed_file = platform_versions[needs], f"{needs} (instance)"
            elif needs in provided:
                installed, installed_file = provided[needs]
            else:
                installed = installed_file = None
            present = installed_file is not None
            if fabric and spec not in (None, "*", "") and wanted == "incompatible":
                continue
            inside = None
            if present:
                inside = True if fabric else in_range(installed, spec)
                if inside is False and needs in platform_versions:
                    extra = SUPPORT_MATRIX.get(platform_versions.get("minecraft"), {}).get(needs, ())
                    inside = True if any(in_range(version, spec) for version in extra) else False
            status = None
            if not fabric and spec and not range_valid(spec):
                status = "bad_range"  # FML refuses the whole mod file when a versionRange does not parse
            elif wanted == "required":
                if not present:
                    status = "nested?" if squash(needs) in unreadable else "missing"
                elif inside is False:
                    status = "outside_range"
            elif wanted == "optional":
                status = "outside_range" if present and inside is False else None
            elif present and inside is True:
                status = wanted  # incompatible or discouraged
            if status is None:
                continue
            key = (owner, record["label"], needs, wanted, status)
            if key in seen:
                continue
            seen.add(key)
            rows.append({"owner": owner, "owner_file": record["label"], "needs": needs, "type": wanted, "version_range": spec,
                         "installed": installed, "installed_file": installed_file, "status": status,
                         "reason": dependency.get("reason"), "side": dependency.get("side"), "jar": record["label"]})
    order = {"missing": 0, "outside_range": 1, "bad_range": 2, "incompatible": 3, "nested?": 4, "discouraged": 5}
    rows.sort(key=lambda row: (order.get(row["status"], 9), str(row["owner"]), row["needs"]))
    return rows


# ---------------------------------------------------------------- B. mixins

def _member(text) -> tuple[str | None, str, str | None]:
    """Selector or @At target -> (owner or None, name, descriptor or None). Whitespace and an Lpkg/Cls; owner prefix
    are split off; "name:desc" (field) and "name(args)ret" (method) both give a descriptor."""
    text = re.sub(r"\s+", "", str(text))
    owner = None
    match = re.match(r"L([^;(]+);", text)
    if match:
        owner, text = match[1], text[match.end():]
    name, paren, rest = text.partition("(")
    descriptor = "(" + rest if paren else None
    if descriptor is None and ":" in name:
        name, descriptor = name.split(":", 1)
    return owner, name, descriptor or None


def _same(a, b) -> bool:
    return a is None or b is None or a == b


def _injectors(parsed: dict, mixin: str, settings: dict) -> list[dict]:
    rows = []
    priority = parsed["priority"] if isinstance(parsed["priority"], int) and not isinstance(parsed["priority"], bool) else None
    for method in parsed["methods"]:
        for annotation in method["annotations"]:
            kind = annotation["@"]
            kind = INJECTORS.get(kind) or (kind[len(MIXINEXTRAS):].rstrip(";").rsplit("/", 1)[-1] if kind.startswith(MIXINEXTRAS) else None)
            if kind is None:
                continue
            if kind == "Overwrite":
                selectors = [(None, method["name"], method["descriptor"])]
            else:
                selectors = [_member(value) for value in _as_list(annotation.get("method")) if isinstance(value, str)]
            ats = []
            for at in _as_list(annotation.get("at")):
                if isinstance(at, dict):
                    ats.append({"value": str(at.get("value", "")).upper(), "target": _member(at["target"]) if at.get("target") else None,
                                "target_text": at.get("target"), "ordinal": at.get("ordinal", -1)})
            constants = [{key: value for key, value in constant.items() if key not in ("@", "log")}
                         for constant in _as_list(annotation.get("constant")) if isinstance(constant, dict)]
            require = annotation.get("require", -1)
            require = require if isinstance(require, int) else -1
            rows.append({**settings, "kind": kind, "targets": parsed["targets"], "selectors": selectors, "at": ats, "constants": constants,
                         "slice": "slice" in annotation, "mixin": mixin, "handler": method["name"],
                         "handler_descriptor": method["descriptor"], "class_priority": priority, "priority": priority or 1000,
                         "require": require, "effective_require": require if require >= 0 else settings["default_require"]})
    return rows


def _as_list(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def _method_match(a: dict, b: dict) -> tuple | None:
    for _, name_a, desc_a in a["selectors"]:
        if not name_a or any(char in name_a for char in "*/^$"):
            continue  # wildcard and regex selectors are not compared
        for _, name_b, desc_b in b["selectors"]:
            if name_a == name_b and _same(desc_a, desc_b):
                return name_a, desc_a or desc_b
    return None


def _ordinals_overlap(x, y) -> bool:
    # -1 (absent) selects every match, so it overlaps any ordinal; only two explicit, different ordinals are disjoint.
    return not (isinstance(x, int) and isinstance(y, int) and x >= 0 and y >= 0 and x != y)


def _at_match(a: dict, b: dict) -> dict | None:
    for x in a["at"]:
        for y in b["at"]:
            if x["value"] != y["value"] or not x["target"] or not y["target"]:
                continue
            (owner_x, name_x, desc_x), (owner_y, name_y, desc_y) = x["target"], y["target"]
            if name_x == name_y and _same(owner_x, owner_y) and _same(desc_x, desc_y) and _ordinals_overlap(x["ordinal"], y["ordinal"]):
                return x if x["target_text"] and len(x["target_text"]) >= len(y["target_text"] or "") else y
    return None


def _constant_match(a: dict, b: dict) -> dict | None:
    for x in a["constants"]:
        for y in b["constants"]:
            keys_x = {key: value for key, value in x.items() if key not in ("ordinal", "expandZeroConditions")}
            keys_y = {key: value for key, value in y.items() if key not in ("ordinal", "expandZeroConditions")}
            if keys_x and keys_x == keys_y and _ordinals_overlap(x.get("ordinal", -1), y.get("ordinal", -1)):
                return x
    return None


def _side(entry: dict) -> dict:
    return {key: entry[key] for key in ("mod_id", "file", "config", "mixin", "handler", "priority")} | {
        "require": entry["effective_require"], "plugin": entry["plugin"]}


def _lithium_rule(entry: dict) -> str | None:
    if entry["mod_id"] != "lithium" or "." not in entry["mixin"]:
        return None
    return "mixin." + entry["mixin"].rsplit(".", 1)[0]


def _hint(a: dict, b: dict) -> str:
    text = f"remove {a['mod_id']} or {b['mod_id']}"
    switchable = [side for side in (a, b) if side["plugin"]]
    for side in switchable:
        rule = _lithium_rule(side)
        if rule:
            text += f", or switch {side['mod_id']}'s mixin off: {rule}=false in config/lithium.properties"
            break
    else:
        if switchable:
            text += f", or switch the mixin off in {' or '.join(side['mod_id'] + chr(39) + 's' for side in switchable)} config if it offers one"
    return text


def mixin_conflicts(jars=None, _scanned: _Scan | None = None, side: str = "client", last: dict | None = None) -> dict:
    """Injector collisions between different mods on the same target method. Returns {conflicts, configs, classes,
    read_errors, errors}. Severity: crash (the losing injector requires a match and loses it), skipped (one mod's
    change silently does not apply), crash?/skipped? (undecidable from the JARs: a config plugin may switch a mixin
    off, a slice may separate the calls, or the overwritten body may still hold the injection point). A conflict the
    last launch's log names is marked confirmed and reported as crash."""
    scanned = _scanned or scan(jars or [], side, mixins=True)
    if _scanned is None:
        scanned.mark(_platform(None, scanned.archives)["loader"])
    buckets: dict[tuple, list[dict]] = {}
    for record in scanned.archives:
        if not record["loadable"]:
            continue  # mixin configs of a nested JAR the loader never loads are never applied
        for entry in record["injectors"]:
            for target in entry["targets"]:
                for _, name, _ in entry["selectors"]:
                    buckets.setdefault((target, name), []).append(entry)
    rows, seen = [], set()
    for (target, _), entries in buckets.items():
        for i, x in enumerate(entries):
            for y in entries[i + 1:]:
                if x["mod_id"] == y["mod_id"] or x is y:
                    continue
                row = _collide(x, y, target)
                if row is None:
                    continue
                key = (row["kind"], target, row["method"], *sorted((f"{e['file']}:{e['mixin']}.{e['handler']}" for e in (x, y))))
                if key not in seen:
                    seen.add(key)
                    rows.append(row)
    if last and last.get("kind") == "mixin_injection":
        for detail in last.get("conflicts", []):
            for row in rows:
                if _confirms(detail, row):
                    row["confirmed"] = True
                    row["severity"] = "crash"
                    row["loser"] = "a" if row["a"]["mod_id"] == detail.get("loser_mod") else "b"
                    winner = detail.get("winner_mod") or row["a" if row["loser"] == "b" else "b"]["mod_id"]
                    row["note"] = (row["note"] + "; " if row.get("note") else "") + \
                        f"the last launch failed on this ({detail.get('loser_mod')} lost to {winner})"
    order = {"crash": 0, "crash?": 1, "skipped": 2, "skipped?": 3, "warn": 4}
    rows.sort(key=lambda row: (order.get(row["severity"], 9), row["kind"], row["target_class"], row["method"]))
    problems = config_problems(scanned)
    problems.sort(key=lambda row: (order.get(row["severity"], 9), row["kind"], row["mod_id"], row["config"]))
    return {"conflicts": rows, "config_problems": problems, "configs": scanned.configs, "classes": scanned.classes,
            "read_errors": scanned.read_errors}


# Fabric intermediary names (class_1959, method_24376, field_20898): they exist only on Fabric/Quilt. Old Forge SRG
# names (field_70170_p, func_..._a) end in _<letter> and do not match.
_INTERMEDIARY = re.compile(r"\b(?:class|method|field)_\d+\b")
# Hooks into the game's crash path: a mod that exits there ends the process before the crash report is written.
CRASH_PATH = {"net/minecraft/client/Minecraft": {"crash", "emergencySave", "emergencySaveAndCrash"},
              "net/minecraft/CrashReport": {"saveToFile"}}


def config_problems(scanned: _Scan) -> list[dict]:
    """Defects of one mod's own mixins, read from its JAR alone (loaded JARs only):

    refmap-intermediary (FML loaders only): the config's refmap maps to Fabric intermediary names, which do not exist
    on NeoForge/Forge; its accessors and injectors fail at apply. crash for a required config without a plugin,
    crash? otherwise. target-missing: a config whose every mixin targets classes absent from the installed JARs (an
    addon whose base mod is not installed); Mixin logs a warning and skips them, so the mod's changes never happen.
    crash-handler-hook: an injector or overwrite in the game's crash path; a mod that exits there ends the game
    without a crash report (warn)."""
    fml = loader_family(scanned.loader) == "fml"
    live = [record for record in scanned.archives if record["loadable"]]
    known = set().union(*(record["classes"] for record in live)) if live else set()
    rows = []
    for record in live:
        for config in record["configs"]:
            guarded = bool(config["plugin"])
            base = {"mod_id": config["mod_id"], "file": record["label"], "config": config["config"], "guarded": guarded}
            refmap = config["refmap"]
            # The intermediary values decide: a "named:intermediary" key alone also appears in working NeoForge builds.
            if fml and refmap and refmap["intermediary"]:
                severity = "crash" if config["required"] and not guarded else "crash?"
                rows.append({**base, "kind": "refmap-intermediary", "severity": severity, "count": refmap["intermediary"],
                             "total": refmap["values"], "example": refmap["example"],
                             "detail": f"{config['config']} uses refmap {refmap['name']} with {refmap['intermediary']}/{refmap['values']} "
                                       f"Fabric intermediary names" + (f" (e.g. {refmap['example']})" if refmap["example"] else "")
                                       + "; they do not exist on this loader",
                             "hint": f"a broken port: remove {_short(record['label'])} or install a build made for this loader"})
            absent = [(name, targets) for name, targets in config["mixins"]
                      if targets and all(not target.startswith(PLATFORM_PREFIXES) and target not in known for target in targets)]
            # Only a config whose every mixin misses its target (an addon without its base mod); a few absent targets
            # among many are optional compat mixins, which Mixin skips harmlessly.
            if config["mixins"] and len(absent) == len(config["mixins"]):
                example = absent[0][1][0]
                rows.append({**base, "kind": "target-missing", "severity": "skipped" + ("?" if guarded else ""),
                             "count": len(absent), "total": len(config["mixins"]), "example": example,
                             "detail": f"{len(absent)}/{len(config['mixins'])} mixins of {config['config']} target classes no installed "
                                       f"JAR ships (e.g. {example}); Mixin skips them",
                             "hint": f"install the mod that ships {example.rsplit('/', 1)[0]}, or remove {_short(record['label'])}"})
        hooks = sorted({(entry["config"], entry["mixin"], entry["handler"], target, name) for entry in record["injectors"]
                        for target in entry["targets"] for _, name, _ in entry["selectors"] if name in CRASH_PATH.get(target, ())})
        for config, mixin, handler, target, name in hooks:
            settings = next(entry for entry in record["injectors"] if entry["config"] == config)
            rows.append({"mod_id": settings["mod_id"], "file": record["label"], "config": config, "guarded": bool(settings["plugin"]),
                         "kind": "crash-handler-hook", "severity": "warn", "count": 1, "total": 1, "example": f"{target}.{name}",
                         "detail": f"{config}:{mixin}.{handler} hooks {target.rsplit('/', 1)[-1]}.{name}; a crash may end the game "
                                   "before the crash report is written",
                         "hint": f"if the game closes without a crash report, remove {_short(record['label'])} and launch again"})
    return rows


def _confirms(detail: dict, row: dict) -> bool:
    """The last launch's mixin failure is this row: a redirect conflict between the same two mods (and handler), or an
    injector refused in a method merged by the row's overwriting mixin class."""
    loser = detail.get("loser_mod")
    if row["kind"] == "redirect-conflict":
        return {row["a"]["mod_id"], row["b"]["mod_id"]} == {loser, detail.get("winner_mod")} and \
            detail.get("handler") in (row["a"]["handler"], row["b"]["handler"], None)
    if row["kind"] == "overwrite-shadowed" and detail.get("merged_by"):
        merged = detail["merged_by"].replace("/", ".")
        return row["b"]["mod_id"] == loser and (merged == row["a"]["mixin"] or merged.endswith("." + row["a"]["mixin"]))
    return False


def _collide(x: dict, y: dict, target: str) -> dict | None:
    kinds = {x["kind"], y["kind"]}
    method = _method_match(x, y)
    if method is None:
        return None
    guarded = bool(x["plugin"] or y["plugin"])
    note = []
    if guarded:
        note.append("a mixin config plugin may switch one of these mixins off")
    if kinds == {"Redirect"}:
        at = _at_match(x, y)
        if at is None:
            return None
        if x["priority"] == y["priority"]:
            losers, loser = (x, y), "either"
            a, b = sorted((x, y), key=lambda e: (e["mod_id"], e["mixin"]))
        else:
            b, a = sorted((x, y), key=lambda e: e["priority"])
            losers, loser = (b,), "b"
            note.append("the higher priority redirect takes the call; the lower one does not apply")
        crash = any(entry["effective_require"] >= 1 for entry in losers)
        uncertain = guarded or x["slice"] or y["slice"]
        if x["slice"] or y["slice"]:
            note.append("a slice may select different calls")
        severity = ("crash" if crash else "skipped") + ("?" if uncertain else "")
        return _row("redirect-conflict", severity, guarded, target, method, f"{at['value']} {at['target_text']}", a, b, loser, note)
    if kinds == {"ModifyConstant"}:
        constant = _constant_match(x, y)
        if constant is None:
            return None
        # Mixin wraps the constant, so two modifiers usually chain; a zero-condition expansion replaces the jump instead.
        zero = any(c.get("expandZeroConditions") for e in (x, y) for c in e["constants"])
        note.append("the two modifiers usually chain; check that both values still apply")
        a, b = sorted((x, y), key=lambda e: (-e["priority"], e["mod_id"]))
        at = "CONSTANT " + ", ".join(f"{key}={value}" for key, value in constant.items())
        return _row("constant-conflict", "crash?" if zero else "skipped?", guarded, target, method, at, a, b, "either", note)
    if kinds == {"Overwrite"}:
        if not (x["selectors"][0][2] == y["selectors"][0][2]):
            return None
        a, b = sorted((x, y), key=lambda e: (-e["priority"], e["mod_id"]))
        note.append("the higher priority overwrite wins" if x["priority"] != y["priority"] else "equal priority: either overwrite may win")
        return _row("overwrite-conflict", "skipped" + ("?" if guarded else ""), guarded, target,
                    method, None, a, b, "b" if x["priority"] != y["priority"] else "either", note)
    if "Overwrite" in kinds:
        a, b = (x, y) if x["kind"] == "Overwrite" else (y, x)
        points = [at for at in b["at"] if at["value"] not in ALWAYS_PRESENT]
        if b["at"] and not points:
            return None  # HEAD, RETURN and TAIL pass Mixin's merged-target check and exist in any body
        if a["priority"] >= b["priority"]:
            # Injector.findTargetNodes: an injection point other than HEAD/RETURN/TAIL in a method another mixin merged
            # with equal or higher priority throws InvalidInjectionException, whatever the require count.
            note.append(f"Mixin refuses {b['mod_id']}'s {b['kind']} in a method {a['mod_id']} overwrote with equal or higher priority")
            severity = "crash" + ("?" if guarded else "")
        else:
            note.append(f"{b['mod_id']}'s {b['kind']} must still find its injection point in {a['mod_id']}'s replacement body")
            severity = "crash?" if b["effective_require"] >= 1 else "skipped?"
        at = f"{points[0]['value']} {points[0]['target_text'] or ''}".strip() if points else "CONSTANT" if b["constants"] else None
        return _row("overwrite-shadowed", severity, guarded, target, method, at, a, b, "b", note)
    return None  # Redirect + MixinExtras wrappers, wrappers with each other, Inject with anything: they chain


def _row(kind, severity, guarded, target, method, at, a, b, loser, note) -> dict:
    name, descriptor = method
    return {"kind": kind, "severity": severity, "guarded": guarded, "target_class": target,
            "method": name + (descriptor or ""), "at": at, "a": _side(a), "b": _side(b), "loser": loser,
            "note": "; ".join(note), "hint": _hint(_side(a), _side(b))}


# ---------------------------------------------------------------- C. last launch

# The unanchored STDERR alternative excludes "[" inside brackets: with [^\]]* a long run of "[" made it quadratic.
_PREFIX = re.compile(r"\[[^\[\]]*\] \[[^\[\]]*\] \[STDERR/?\]: \[[^\[\]]*\]: |^\s*\[[^\]]*\]\s*\[[^\]]*\]\s*(?:\[[^\]]*\]\s*)?:\s*")
_CRITICAL = re.compile(r"Critical injection failure: \w+ ([\w$<>]+)(\([^)\s]*\)\S*)? in ([\w.$/-]+?):([\w.$]+) from mod ([\w.-]+)")
_CONFLICT = re.compile(r"@Redirect conflict\. Skipping ([\w.$/-]+?):([\w.$]+) from mod ([\w.-]+)->@Redirect::([\w$<>]+)(\S*)"
                       r".*?already redirected by ([\w.$/-]+?):([\w.$]+) from mod ([\w.-]+)->@Redirect::([\w$<>]+)")
_APPLY = re.compile(r"(?:Mixin apply failed|MixinApplyError|FAILED during APPLY|InvalidInjectionException).*?from mod ([\w.-]+)")
_APPLY_MOD = re.compile(r"Mixin apply for mod ([\w.-]+) failed ([\w.$/-]+?):([\w.$]+) from mod")
_MERGED = re.compile(r"on (\S+?)::([\w$<>]+) with priority (-?\d+) cannot inject into (\S+?) merged by ([\w.$/]+) with priority (-?\d+)")
_LINK = re.compile(r"(?:^|\]: |Caused by: |Exception in thread \"[^\"]*\" )(java\.lang\.(?:NoSuchMethodError|NoSuchFieldError|"
                   r"AbstractMethodError|NoClassDefFoundError|IncompatibleClassChangeError))\b(?::\s*(.*))?$")
_OOM = re.compile(r"java\.lang\.OutOfMemoryError")
_MODLOAD = re.compile(r"Mod loading has failed|ModLoadingException|Mod loading failures have occurred")
_CLEAN = re.compile(r"\]: Stopping!\s*$")
# Joining a world failed: the client was dropped with an exception from its own (integrated) server connection.
# Client-side lines only: the server's "<profile> lost connection" line carries the player profile, not the cause.
_DISCONNECT = re.compile(r"(?:Client disconnected with reason|Disconnected from server): Internal Exception: (.*)$")
_LOGGED_IN = re.compile(r"\]: \S+ logged in with entity id ")
_PAYLOAD = re.compile(r"(?:Failed encoding|Failed to decode|Failed to encode|Error decoding) (?:custom )?payload (?:for )?([a-z0-9_.-]+:[a-z0-9_./-]+)")
_FRAME = re.compile(r"^\s*at (?:[\w-]+/)?(?:([\w.-]+)@[^/\s]*/)?([\w$./<>]+)\(")
_PLATFORM_FRAMES = ("java.", "javax.", "jdk.", "sun.", "net.minecraft.", "com.mojang.", "net.neoforged.", "net.minecraftforge.",
                    "org.spongepowered.", "cpw.mods.", "net.fabricmc.", "org.objectweb.", "com.llamalad7.mixinextras.")


def _clean_line(line: str) -> str:
    return _PREFIX.sub("", line.rstrip("\r\n"), count=1).strip()[:400]


def _read_tail(path: Path, limit: int = MAX_LOG_TAIL) -> str:
    with path.open("rb") as handle:
        size = handle.seek(0, os.SEEK_END)
        handle.seek(max(0, size - limit))
        data = handle.read(limit)
    return data.decode("utf-8", errors="replace")


def _read_head(path: Path, limit: int) -> str:
    with path.open("rb") as handle:
        return handle.read(limit).decode("utf-8", errors="replace")


def _first_mod_frame(lines: list[str], start: int) -> tuple[str | None, str | None]:
    for line in lines[start + 1:start + 80]:
        match = _FRAME.match(_PREFIX.sub("", line, count=1))
        if not match:
            continue
        module, frame = match.groups()
        if frame.startswith(_PLATFORM_FRAMES) or module in ("minecraft", "neoforge", "forge", "fml_loader", "fmlloader"):
            continue
        return frame, module
    return None, None


def classify(text: str) -> dict | None:
    """Verdict of one log or crash report text: the LAST fatal signature wins (a launch that recovered from an earlier
    error and then stopped normally is clean). None when the text has no verdict."""
    lines = text.splitlines()
    verdict = None
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        if "Critical injection failure:" in line or _APPLY.search(line):
            verdict = ("mixin_injection", index)
        elif _LINK.search(_clean_line(line)) or _LINK.search(line):
            verdict = ("link_error", index)
        elif _OOM.search(line):
            verdict = ("out_of_memory", index)
        elif "-- Mod loading issue for:" in line or _MODLOAD.search(line):
            verdict = ("mod_loading", index)
        elif _DISCONNECT.search(line):
            verdict = ("disconnect", index)
        elif _CLEAN.search(line):
            # A normal exit after a failed world join is still that failure, unless a later join succeeded.
            verdict = ("clean", index)
            for back in range(index - 1, -1, -1):
                if _LOGGED_IN.search(lines[back]):
                    break
                if _DISCONNECT.search(lines[back]):
                    verdict = ("disconnect", back)
                    break
        if verdict:
            break
    if verdict is None:
        if "---- Minecraft Crash Report ----" in text or "Exception in thread" in text:
            verdict = ("exception", max((i for i, line in enumerate(lines) if "Caused by:" in line or "Exception" in line), default=0))
        else:
            return None
    kind, index = verdict
    disconnect = kind == "disconnect"
    kind = "exception" if disconnect else kind
    result = {"kind": kind, "mods": [], "lines": []}
    evidence = []
    if kind == "mixin_injection":
        conflicts = []
        # The fatal one is the last of: a failed require check (Critical injection failure), an injector refused in a
        # merged method (cannot inject into ... merged by), any other apply failure naming its mod.
        critical = merged = applied = None
        for number, line in enumerate(lines):
            if "Critical injection failure" in line:
                match = _CRITICAL.search(line)
                critical = (number, match) if match else critical
            if "cannot inject into" in line:
                match = _MERGED.search(line)
                merged = (number, match, line) if match else merged
            match = _APPLY_MOD.search(line) or _APPLY.search(line)
            if match and (applied is None or match.re is _APPLY_MOD or applied[1].re is not _APPLY_MOD):
                applied = (number, match, line)
        last_critical = critical[0] if critical else -1
        if merged and merged[0] > last_critical:
            match, owner = merged[1], (applied[1] if applied else None)
            named = re.search(r"from mod ([\w.-]+)", merged[2])
            mod_id = owner[1] if owner else named[1] if named else None
            conflicts.append({"loser_mod": mod_id, "winner_mod": None, "handler": match[2],
                              "loser_mixin": f"{owner[2]}:{owner[3]}" if owner and owner.re is _APPLY_MOD else None,
                              "winner_mixin": None, "winner_handler": None, "target": match[4],
                              "merged_by": match[5].replace("/", "."), "merged_priority": int(match[6]), "priority": int(match[3])})
            if applied and applied[1].re is _APPLY_MOD:
                evidence.append(applied[2])
            evidence.append(merged[2])
        elif critical:
            fatal = critical[1]
            for line in lines:
                match = _CONFLICT.search(line)
                if match and match[3] == fatal[5] and match[2] == fatal[4]:
                    detail = {"loser_mod": match[3], "winner_mod": match[8], "handler": match[4],
                              "loser_mixin": f"{match[1]}:{match[2]}", "winner_mixin": f"{match[6]}:{match[7]}",
                              "winner_handler": match[9], "target": match[5] or None}
                    if detail not in conflicts:
                        conflicts.append(detail)
                        evidence.append(line)
            if not conflicts:
                conflicts.append({"loser_mod": fatal[5], "winner_mod": None, "handler": fatal[1],
                                  "loser_mixin": f"{fatal[3]}:{fatal[4]}", "winner_mixin": None, "winner_handler": None,
                                  "target": fatal[2]})
            evidence.append(lines[critical[0]])
        elif applied:
            match = applied[1]
            evidence.append(applied[2])
            conflicts.append({"loser_mod": match[1], "winner_mod": None, "handler": None,
                              "loser_mixin": f"{match[2]}:{match[3]}" if match.re is _APPLY_MOD else None,
                              "winner_mixin": None, "winner_handler": None, "target": None})
        result["conflicts"] = conflicts
        result["mods"] = sorted({mod for detail in conflicts for mod in (detail["loser_mod"], detail["winner_mod"]) if mod})
        for line in lines:
            if "MixinTransformerError" in line and "Caused by" in line:
                evidence.append(line)
                break
    elif kind == "link_error":
        match = _LINK.search(_clean_line(lines[index])) or _LINK.search(lines[index])
        frame, module = _first_mod_frame(lines, index)
        result.update(error=match[1].rsplit(".", 1)[-1], member=(match[2] or "").strip()[:400] or None, frame=frame, frame_mod=module)
        result["mods"] = [module] if module else []
        evidence.append(lines[index])
        if frame:
            evidence.append(f"first mod frame: {frame}" + (f" ({module})" if module else ""))
    elif kind == "mod_loading":
        issues = _mod_loading_issues(lines)
        result["issues"] = issues
        result["mods"] = sorted({issue["mod"] for issue in issues if issue.get("mod")})
        evidence += [issue["message"] + (f" | {issue['currently']}" if issue.get("currently") else "") for issue in issues] or [lines[index]]
    elif kind in ("out_of_memory", "clean"):
        evidence.append(lines[index])
    elif disconnect:
        # The root cause is the deepest "Caused by" of the trace logged just before the disconnect line.
        start = max(0, index - 400)
        causes = [number for number in range(start, index) if lines[number].lstrip().startswith("Caused by:")]
        root = causes[-1] if causes else None
        frame, module = _first_mod_frame(lines, root) if root is not None else (None, None)
        channel = next((match[1] for number in range(start, index) for match in [_PAYLOAD.search(lines[number])] if match), None)
        result.update(phase="world join", reason=_DISCONNECT.search(lines[index])[1].strip()[:400],
                      root=_clean_line(lines[root]) if root is not None else None, frame=frame, frame_mod=module, channel=channel)
        result["mods"] = [module] if module else []
        lead = module or (channel.split(":")[0] if channel else None)
        result["next"] = ("the world join failed: the game dropped its own connection" +
                          (f" on network channel {channel}" if channel else "") +
                          (f"; {lead} is the lead: update it, or remove it and the mods that need it" if lead else
                           "; read the root cause above the disconnect line in logs/latest.log"))
        evidence.append(lines[index])
        if channel:
            evidence.append(next(lines[number] for number in range(start, index) if channel in lines[number] and _PAYLOAD.search(lines[number])))
        if root is not None:
            evidence.append(lines[root])
        if frame:
            evidence.append(f"first mod frame: {frame}" + (f" ({module})" if module else ""))
    else:
        description = next((line[13:] for line in lines if line.startswith("Description: ")), None)
        causes = [line for line in lines if "Caused by:" in line]
        root = causes[-1] if causes else lines[index] if lines else ""
        result.update(description=description, root=_clean_line(root))
        evidence += ([f"Description: {description}"] if description else []) + [root]
    result["lines"] = [_clean_line(line) for line in dict.fromkeys(evidence) if line.strip()][:8]
    return result


def _mod_loading_issues(lines: list[str]) -> list[dict]:
    issues = []
    current = None
    for line in lines:
        stripped = line.strip()
        header = re.match(r"-- Mod loading issue for: (\S+) --", stripped)
        if header:
            current = {"mod": header[1], "message": None, "currently": None, "reason": None, "file": None}
            issues.append(current)
            continue
        if current is None:
            match = re.search(r"\bMod ([\w.-]+) (requires|is incompatible with|only supports|discourages) .+", stripped)
            if match and not any(issue["message"] == match[0] for issue in issues):
                issues.append({"mod": match[1], "message": match[0][:400], "currently": None, "reason": None, "file": None})
            continue
        if stripped.startswith("Mod file:"):
            current["file"] = stripped[9:].strip().rsplit("/", 1)[-1][:200]
        elif stripped.startswith("Failure message:"):
            current["message"] = stripped[16:].strip()[:400]
        elif stripped.startswith("Currently,") and current["currently"] is None:
            current["currently"] = stripped[:400]
        elif stripped.startswith("The reason is:"):
            current["reason"] = stripped[14:].strip()[:400]
        elif stripped.startswith("-- ") and "Mod loading issue" not in stripped:
            current = None
    return [issue for issue in issues if issue["message"]][:20]


def _jvm_crash(path: Path) -> dict:
    text = _read_head(path, 256 * 1024)
    lines = text.splitlines()
    evidence = [line for line in lines[:12] if line.startswith("#") and line.strip("# ").strip()]
    frame = None
    for index, line in enumerate(lines):
        if line.startswith("# Problematic frame:") and index + 1 < len(lines):
            frame = lines[index + 1].lstrip("# ").strip()
            evidence.append(f"Problematic frame: {frame}")
            break
    return {"kind": "jvm_crash", "frame": frame, "mods": [], "lines": [line[:400] for line in evidence][:8]}


NEXT = {
    "mod_loading": "add or remove the mods the dependency section names, then run preflight again before launching",
    "mixin_injection": "remove one of the two mods, or switch the losing mixin off in its owner's config (see the mixins section)",
    "link_error": "links --instance INSTANCE  (finds the mod compiled against another version of the named member)",
    "jvm_crash": "read the hs_err file's problematic frame: a native library (GPU driver, a mod's natives) crashed the JVM",
    "out_of_memory": "raise the instance's maximum memory (-Xmx) or remove memory-heavy mods",
    "exception": "read the crash report's Description and the first mod frame of its stack trace",
    "clean": "nothing to fix: the last launch closed normally",
    "unknown": "the log has no verdict: the game may still be running or was killed; relaunch and read logs/latest.log",
}


def _mtime(path: Path | None) -> float | None:
    try:
        return path.stat().st_mtime if path else None
    except OSError:
        return None


def _stamp(seconds: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(seconds))


def last_launch(game_dir) -> dict | None:
    """What ended the last launch, from the newest of crash-reports/*.txt, logs/latest.log and hs_err_pid*.log.

    A crash report counts for the launch in latest.log when the log names it or was last written within
    SAME_LAUNCH_SECONDS of it; older ones go to stale_reports. None when the game folder has none of those files."""
    game = Path(game_dir)
    # Each report is timed on its own: one that cannot be stat'ed (deleted mid-run, a broken link) sorts last and is
    # skipped below with a note, instead of dropping every report.
    try:
        reports = sorted((game / "crash-reports").glob("*.txt"), key=lambda path: _mtime(path) or 0.0, reverse=True)
    except OSError:
        reports = []
    log = game / "logs" / "latest.log"
    log = log if log.is_file() else None
    try:
        hs = max(game.glob("hs_err_pid*.log"), key=lambda path: _mtime(path) or 0.0, default=None)
    except OSError:
        hs = None
    # A file that cannot be read (a folder named like a report, a locked file) is skipped with a note, before the
    # newest-evidence choice, so it neither wins that choice nor aborts the run.
    skipped = []
    report = report_text = None
    for path in list(reports):
        try:
            report_text = _read_head(path, MAX_REPORT_BYTES)
        except OSError as error:
            skipped.append(f"{path.name}: {error}")
            reports.remove(path)
            continue
        report = path
        break
    hs_verdict = None
    if hs is not None:
        try:
            hs_verdict = _jvm_crash(hs)
        except OSError as error:
            skipped.append(f"{hs.name}: {error}")
            hs = None
    log_text = ""
    if log is not None:
        try:
            log_text = _read_tail(log)
        except OSError as error:
            skipped.append(f"logs/latest.log: {error}")
            log = None
    if not reports and log is None and hs is None:
        return None if not skipped else {"kind": "unknown", "source_file": None, "time": None, "stale_reports": [], "mods": [],
                                         "lines": [], "skipped": skipped, "next": NEXT["unknown"]}
    log_time, hs_time = _mtime(log), _mtime(hs)
    report_time = _mtime(report)

    def same_launch(path, when):
        return log_time is not None and when is not None and (path.name in log_text or abs(log_time - when) <= SAME_LAUNCH_SECONDS)

    newest = max(time_ for time_ in (log_time, hs_time, report_time) if time_ is not None)
    verdict, source, when = None, None, None
    if hs is not None and hs_time == newest and not (log_time and log_time > hs_time + SAME_LAUNCH_SECONDS):
        verdict, source, when = hs_verdict, hs, hs_time
    elif report is not None and (log is None or report_time >= log_time or same_launch(report, report_time)):
        verdict = classify(report_text) or {"kind": "exception", "mods": [], "lines": []}
        source, when = report, report_time
        if verdict["kind"] == "exception" and log_text:
            # A generic report of the same launch: the log may name the mixin or member behind it.
            detail = classify(log_text)
            if detail and detail["kind"] in ("mixin_injection", "link_error"):
                verdict, source, when = detail, log, log_time
    else:
        verdict, source, when = classify(log_text), log, log_time
        if verdict is None:
            debug = game / "logs" / "debug.log"
            if debug.is_file():
                try:
                    verdict = classify(_read_tail(debug))
                except OSError as error:
                    skipped.append(f"logs/debug.log: {error}")
                if verdict is not None:
                    source = debug
        if verdict is None:
            verdict = {"kind": "unknown", "mods": [], "lines": [_clean_line(line) for line in log_text.splitlines()[-3:]]}
    stale = [path.name for path in reports if path != source and log_time is not None and (_mtime(path) or 0.0) < log_time
             and not same_launch(path, _mtime(path))]
    kind = verdict["kind"]
    try:
        shown = str(source.relative_to(game)).replace("\\", "/")
    except ValueError:
        shown = str(source)
    result = {"kind": kind, "source_file": shown, "time": _stamp(when) if when else None, "stale_reports": stale}
    result.update({key: value for key, value in verdict.items() if key != "kind"})
    if skipped:
        result["skipped"] = skipped
    result["next"] = verdict.get("next") or NEXT[kind]
    if kind == "unknown":
        # A log written moments ago (debug.log keeps ticking at the title screen) means the game is still open.
        written = max((t for t in (log_time, _mtime(game / "logs" / "debug.log")) if t is not None), default=None)
        if written is not None and time.time() - written <= RUNNING_SECONDS:
            result["running"] = True
            result["next"] = (f"no verdict yet: a log was written at {_stamp(written)}, so the game may still be open (or was just "
                              "killed); close it, then run preflight again")
    return result


# ---------------------------------------------------------------- command

def preflight(instance: Path | None = None, mods_dir: Path | None = None, minecraft: str | None = None,
              loader_version: str | None = None, links: bool = True, side: str = "client") -> dict:
    started = time.perf_counter()
    from .launchers import describe, game_dir
    if instance is not None:
        summary = describe(Path(instance))
        game = game_dir(Path(instance))
        mods = game / "mods"
        platform = {"loader": summary["loader"].get("type"), "loader_version": summary["loader"].get("version"),
                    "minecraft": summary.get("minecraft")}
    else:
        game, mods, summary = None, Path(mods_dir), None
        platform = {"loader": None, "loader_version": None, "minecraft": None}
    if minecraft:
        platform["minecraft"] = minecraft
    if loader_version:
        platform["loader_version"] = loader_version
    if not mods.is_dir():
        raise ValueError(f"mods folder does not exist: {mods}")
    scanned = scan(sorted(mods.glob("*.jar")), side, mixins=True)
    scan_seconds = time.perf_counter() - started
    platform = _platform(platform, scanned.archives)
    last = last_launch(game) if game is not None else None
    if _failed(last) and _changed_since(mods, game, last):
        # The failure was recorded before mods/ changed: it is stale evidence (risk), and it neither blocks nor
        # confirms mixin or link rows until the next launch shows whether it is gone.
        last["mods_changed_since"] = True
    evidence = last if _current_failure(last) else None
    dependencies = resolve_dependencies(None, platform, side, _scanned=scanned)
    mixins = mixin_conflicts(_scanned=scanned, side=side, last=evidence)
    result = {"instance": str(instance) if instance is not None else None, "mods_dir": str(mods), "platform": platform,
              "side": side, "jars": scanned.top, "nested_jars": sum(1 for record in scanned.archives if record["depth"]),
              "last_launch": last, "dependencies": dependencies, "mixins": mixins,
              "read_errors": scanned.read_errors, "errors": scanned.errors, "unreadable": scanned.unreadable_rows}
    if links:
        from .links import check_instance, check_mods_dir
        loader = platform.get("loader")
        result["links"] = (check_instance(Path(instance), loader=loader) if instance is not None
                           else check_mods_dir(mods, loader=loader))
        for row in result["links"]["problems"]:
            if row["kind"] in LINK_RISK and _named_by(evidence, row):
                row["confirmed"] = True
    hard, soft = _partition(result)
    result["blocking"] = bool(hard)
    result["blocking_count"] = len(hard)
    result["risk"] = len(soft)
    result["seconds"] = {"scan": round(scan_seconds, 2), "total": round(time.perf_counter() - started, 2)}
    return result


# Link rows that fail only when their code runs (optional compat code often references other mods' members); they
# block only when the last launch's log names the same class or member. Other link kinds (class-not-loaded) block.
LINK_RISK = ("missing", "abstract-missing", "class-missing", "mixin-missing", "mixin-class-missing")
FAILED_KINDS = ("mod_loading", "mixin_injection", "link_error", "jvm_crash", "out_of_memory", "exception")
SAMPLE_ROWS = 5
ROW_CHARS = 200


def _failed(last: dict | None) -> bool:
    return bool(last) and last.get("kind") in FAILED_KINDS


def _current_failure(last: dict | None) -> bool:
    """A failed last launch recorded after the last change to mods/ (blocking and usable as confirmation)."""
    return _failed(last) and not last.get("mods_changed_since")


def _last_text(last: dict) -> str:
    parts = list(last.get("lines") or [])
    parts += [str(last.get(key)) for key in ("member", "root", "description", "reason", "frame") if last.get(key)]
    parts += [str(issue.get("message", "")) for issue in last.get("issues") or []]
    return "\n".join(parts)


def _named_by(last: dict | None, row: dict) -> bool:
    """The failed last launch names this link row's class (slashed or dotted) and, for a member row, the member."""
    if not _failed(last):
        return False
    text = _last_text(last)
    owner = row["owner"]
    if owner not in text and owner.replace("/", ".") not in text:
        return False
    return not row.get("member") or row["member"] in text


def _changed_since(mods: Path, game: Path | None, last: dict) -> bool:
    """mods/ (an added, removed or replaced JAR) changed after the file that recorded the failure was written. Read
    from the folder's and the JARs' modification times: a JAR replaced under the same name by a copy that keeps an
    older date is not seen."""
    if game is None or not last.get("source_file"):
        return False
    when = _mtime(game / last["source_file"])
    if when is None:
        return False
    try:
        newest = max([mods.stat().st_mtime] + [path.stat().st_mtime for path in mods.glob("*.jar")])
    except OSError:
        return False
    return newest > when


def _link_blocks(row: dict) -> bool:
    return row["kind"] not in LINK_RISK or bool(row.get("confirmed"))


def _partition(result: dict) -> tuple[list, list]:
    """(blocking, risk) as (section, row) pairs. Blocking: a blocking dependency row, a mixin crash (unguarded or
    confirmed by the log), an unguarded java_too_new or class-not-loaded row, a link row the failed last launch
    names, and the failed last launch itself. Every other row is risk."""
    hard, soft = [], []
    last = result.get("last_launch")
    if _failed(last):
        (hard if _current_failure(last) else soft).append(("last launch", last))
    for row in result["dependencies"]:
        (hard if row["status"] in BLOCKING_DEPENDENCIES else soft).append(("dependencies", row))
    for row in result["mixins"]["conflicts"] + result["mixins"].get("config_problems", []):
        (hard if row["severity"] == "crash" else soft).append(("mixins", row))
    links = result.get("links")
    if links:
        for row in links.get("java_too_new", ()):
            (soft if row.get("guarded") else hard).append(("links", row))
        for row in links["problems"]:
            (hard if _link_blocks(row) else soft).append(("links", row))
    # A JAR that could not be opened was not checked at all: never "clean", and the loader may refuse it too.
    soft.extend(("unreadable", row) for row in result.get("unreadable", ()))
    return hard, soft


def blocking(result: dict) -> bool:
    return bool(_partition(result)[0])


def _short(label: str) -> str:
    return label if "!/" not in label else label.split("!/", 1)[0] + "!/" + label.rsplit("/", 1)[-1]


def _cut(text: str, limit: int = ROW_CHARS) -> str:
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _grouped(lines: list[str], rows: list[dict], key, label, render, full: bool):
    """full: every row in full. Otherwise per group a count line, its first SAMPLE_ROWS rows cut to ROW_CHARS, and
    a "+N more" line (the JSON output always has every row)."""
    groups: dict = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    for name, items in groups.items():
        if full:
            for row in items:
                lines.extend("  " + line for line in render(row))
            continue
        lines.append(f"  {label(name, len(items))}")
        lines.extend("    " + _cut(render(row)[0]) for row in items[:SAMPLE_ROWS])
        if len(items) > SAMPLE_ROWS:
            lines.append(f"    (+{len(items) - SAMPLE_ROWS} more: --all)")


def _dependency_lines(row: dict) -> list[str]:
    spec = row["version_range"] or "any"
    if row["status"] == "missing":
        text = f"{row['owner']} requires {row['needs']} {spec}; not installed"
    elif row["status"] == "outside_range":
        text = f"{row['owner']} requires {row['needs']} {spec}; installed {row['installed']}"
    elif row["status"] == "nested?":
        text = f"{row['owner']} requires {row['needs']} {spec}; maybe inside an unreadable nested JAR"
    elif row["status"] == "bad_range":
        text = f"{row['owner']} declares {row['needs']} with version range {spec!r}, which does not parse; the loader refuses the mod"
    else:
        text = f"{row['owner']} is {row['status']} with {row['needs']} {spec}; installed {row['installed']}"
    if row.get("reason"):
        text += f" - {row['reason']}"
    return [f"{row['status'].upper():<14}{text}  [{_short(row['owner_file'])}]"]


def _mixin_lines(row: dict) -> list[str]:
    a, b = row["a"], row["b"]
    flags = (" confirmed" if row.get("confirmed") else "") + (" guarded" if row["guarded"] else "")
    target = row["target_class"].rsplit("/", 1)[-1] + "." + row["method"].split("(", 1)[0]
    loser = {"a": f"{a['mod_id']} loses", "b": f"{b['mod_id']} loses", "either": "either may lose"}[row["loser"]]
    return [f"{row['severity'].upper():<9}{row['kind']}{flags}: {target}" + (f" at {row['at']}" if row["at"] else "")
            + f"; {a['mod_id']} ({a['config']}:{a['mixin']}, priority {a['priority']}, require {a['require']}) vs "
              f"{b['mod_id']} ({b['config']}:{b['mixin']}, priority {b['priority']}, require {b['require']}); {loser}",
            f"         fix: {row['hint']}" + (f"  ({row['note']})" if row.get("note") else "")]


def _config_lines(row: dict) -> list[str]:
    flags = " guarded" if row["guarded"] else ""
    return [f"{row['severity'].upper():<9}{row['kind']}{flags}: {row['mod_id']} [{_short(row['file'])}] {row['detail']}",
            f"         fix: {row['hint']}"]


def _mixin_or_config_lines(row: dict) -> list[str]:
    return _mixin_lines(row) if "a" in row else _config_lines(row)


def _link_lines(row: dict) -> list[str]:
    if "needs_java" in row:  # java_too_new
        kind = "JAVA-TOO-NEW" + (" (guarded)" if row.get("guarded") else "")
        why = (f"; loaded at startup: {', '.join(row['loaded_at_startup'])}" if row.get("loaded_at_startup") else
               "; a mixin plugin on this Java decides whether they load" if row.get("guarded") else "")
        return [f"{kind:<24}{row['jar']}  {row['classes']} classes need Java {row['needs_java']} (class file "
                f"{row['class_major']}, e.g. {row['example_class']}); the game runs Java {row['runs_java']}{why}"]
    named = "  [named by the last launch]" if row.get("confirmed") else ""
    if row["kind"] == "class-not-loaded":
        return [f"{'CLASS-NOT-LOADED':<20}{row['from_jar']}  {row['from_class']} extends {row['owner']}, which exists only in "
                f"{row['owner_jar']} (a nested JAR the loader does not load); fix: install the library as a mod, "
                f"or remove {row['from_jar']}{named}"]
    target = row["owner"] + (f".{row['member']}" if row["member"] else "")
    if row["member"]:
        target += row["descriptor"] if row["descriptor"].startswith("(") else f":{row['descriptor']}"
    times = f"  (x{row['count']})" if row["count"] > 1 else ""
    return [f"{row['kind'].upper():<20}{row['from_jar']} -> {row['owner_jar'] or '?'}  {target}{times}{named}"]


def _last_launch_lines(result: dict) -> list[str]:
    last = result.get("last_launch")
    if last is None:
        return ["last launch: no crash report, latest.log or hs_err file" if result.get("instance") else
                "last launch: not read (--mods-dir has no game folder)"]
    what = last["kind"].upper()
    if last["kind"] == "mixin_injection":
        parts = [f"{d['loser_mod']} lost {d['handler'] or 'a mixin'}" + (f" to {d['winner_mod']}" if d.get("winner_mod") else "")
                 for d in last.get("conflicts", [])]
        what += ": " + "; ".join(parts)
    elif last["kind"] == "mod_loading":
        what += ": " + "; ".join(issue["message"] + (f" ({issue['currently']})" if issue.get("currently") else "")
                                 for issue in last.get("issues", [])[:6])
    elif last["kind"] == "link_error":
        what += f": {last.get('error')} {last.get('member') or ''}" + (f" from {last['frame']}" if last.get("frame") else "")
    elif last["kind"] == "jvm_crash":
        what += f": {last.get('frame') or 'see the hs_err file'}"
    elif last["kind"] == "exception" and last.get("phase") == "world join":
        what += ": world join failed" + (f" on channel {last['channel']}" if last.get("channel") else "") + \
            (f" in {last['frame_mod']}" if last.get("frame_mod") else "") + (f" ({last['root']})" if last.get("root") else "")
    elif last["kind"] == "exception":
        what += f": {last.get('description') or last.get('root') or ''}"
    lines = [f"last launch: {what.strip()}" + (f"  [{last['source_file']}, {last['time']}]" if last.get("source_file") else "")]
    if last.get("skipped"):
        lines.append(f"  skipped (unreadable): {'; '.join(last['skipped'][:5])}")
    if last.get("stale_reports"):
        lines.append(f"  stale crash reports (earlier launches, not this failure): {', '.join(last['stale_reports'][:5])}"
                     + (f" +{len(last['stale_reports']) - 5} more" if len(last["stale_reports"]) > 5 else ""))
    if last.get("mods_changed_since"):
        lines.append("  note: mods/ changed after this failure; launch again to confirm it is gone")
    lines.append(f"  next: {last['next']}")
    return lines


def summary_lines(result: dict, full: bool = False) -> list[str]:
    """Human report, cause first. Blocking rows are printed in full; risk rows (guarded or undecidable mixin rows,
    link rows that fail only when their code runs, non-blocking dependency rows) as a count line per kind plus a
    sample, unless full (--all)."""
    lines = _last_launch_lines(result)
    rows = result["dependencies"]
    hard = [row for row in rows if row["status"] in BLOCKING_DEPENDENCIES]
    platform = result["platform"]
    lines.append(f"dependencies: {len(hard)} blocking, {len(rows) - len(hard)} other  "
                 f"(loader {platform.get('loader') or '?'} {platform.get('loader_version') or '?'}, minecraft {platform.get('minecraft') or '?'})")
    lines.extend("  " + line for row in hard for line in _dependency_lines(row))
    _grouped(lines, [row for row in rows if row not in hard], lambda row: row["status"],
             lambda name, count: f"{name.upper()}: {count} rows", _dependency_lines, full)
    mixins = result["mixins"]
    conflicts = mixins["conflicts"] + mixins.get("config_problems", [])
    crash = [row for row in conflicts if row["severity"] == "crash"]
    lines.append(f"mixins: {len(crash)} blocking, {len(conflicts) - len(crash)} other  "
                 f"({mixins['configs']} configs, {mixins['classes']} mixin classes, read errors {mixins['read_errors']})")
    lines.extend("  " + line for row in crash for line in _mixin_or_config_lines(row))
    _grouped(lines, [row for row in conflicts if row["severity"] != "crash"], lambda row: (row["severity"], row["kind"]),
             lambda name, count: f"{name[0].upper()} {name[1]}: {count} rows", _mixin_or_config_lines, full)
    links = result.get("links")
    if links:
        found = list(links.get("java_too_new", ())) + list(links["problems"])
        stops = [row for row in found if (not row.get("guarded") if "needs_java" in row else _link_blocks(row))]
        risks = [row for row in found if not any(row is item for item in stops)]
        head = f"{len(risks)} risk rows (each fails only when its code runs)"
        lines.append(f"links: {len(stops)} blocking, {head}" if stops else f"links: {head}")
        lines.extend("  " + line for row in stops for line in _link_lines(row))
        _grouped(lines, risks, lambda row: "java-too-new (guarded)" if "needs_java" in row else row["kind"],
                 lambda name, count: f"{name.upper()}: {count} risk rows", _link_lines, full)
        reasons = ", ".join(f"{key} {value}" for key, value in sorted(links.get("unresolved_reasons", {}).items()))
        not_loaded = f", {links['nested_not_loaded']} not loaded" if links.get("nested_not_loaded") else ""
        lines.append(f"  {links['jars']} jars (+{links['nested_jars']} nested{not_loaded}), {links['classes']} classes, "
                     f"{links['checked_refs']} cross-jar references; unresolved {links['unresolved']}"
                     f"{f' ({reasons})' if reasons else ''}; read errors {len(links['errors'])}; "
                     f"java {links['java']} ({links.get('java_source', '--java')}); {links['seconds']} s")
        lines.extend(f"    read error: {_cut(text)}" for text in links["errors"][:SAMPLE_ROWS])
    unreadable = result.get("unreadable") or []
    if unreadable:
        lines.append(f"unreadable: {len(unreadable)} JARs not checked (open each one; the loader may refuse it as well)")
        shown = unreadable if full else unreadable[:SAMPLE_ROWS]
        lines.extend(f"  {row['file']}: {_cut(row['error'])}" for row in shown)
        if len(unreadable) > len(shown):
            lines.append(f"  (+{len(unreadable) - len(shown)} more: --all)")
    errors = result.get("errors") or []
    if errors:
        lines.append(f"read errors: {result['read_errors']} (first {min(SAMPLE_ROWS, len(errors))}; the JSON output lists up to {MAX_ERRORS})")
        lines.extend(f"  {_cut(text)}" for text in errors[:SAMPLE_ROWS])
    hard_rows, soft_rows = _partition(result)
    stats = (f"{result['jars']} jars (+{result['nested_jars']} nested), read errors {result['read_errors']}, "
             f"{result['seconds']['total']} s")
    if hard_rows:
        sections: dict[str, int] = {}
        for section, _ in hard_rows:
            sections[section] = sections.get(section, 0) + 1
        parts = ", ".join(f"{count} {section}" for section, count in sections.items())
        lines.append(f"preflight: BLOCKING: {len(hard_rows)} rows ({parts}), {len(soft_rows)} risk rows; {stats}")
    elif soft_rows:
        lines.append(f"preflight: {len(soft_rows)} risk rows, nothing predicted to stop the launch; {stats}")
    else:
        lines.append(f"preflight: clean; {stats}")
    return lines
