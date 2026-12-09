"""Binary-compatibility ("link") check between the JARs of one mods folder, read from class files only.

A mod compiled against another mod's API calls exact members: owner class, name and JVM descriptor. When the
other mod changes that member while every declared version range is still satisfied, the game fails at runtime
with NoSuchMethodError, NoSuchFieldError, AbstractMethodError or NoClassDefFoundError. This module predicts those
failures from the JAR bytes: it never extracts to disk and never runs installed code.
"""

from __future__ import annotations

import io
from pathlib import Path
import struct
import time
import zipfile
import zlib

from .inventory import MAX_ARCHIVE_BYTES, MAX_ARCHIVE_ENTRIES


MAX_CLASS_BYTES = 16 * 1024 * 1024
MAX_NESTED_BYTES = 128 * 1024 * 1024
MAX_NESTED_DEPTH = 3
MAX_ERRORS = 100
MAX_UNRESOLVED_EXAMPLES = 5
# NeoForge/Forge jar-in-jar and Fabric nested JARs.
NESTED_DIRS = ("META-INF/jarjar/", "META-INF/jars/")
VERSIONS_DIR = "META-INF/versions/"
# Members owned by the JDK, the game, the loaders and Mixin are not between two mods; mods do not ship them.
# Libraries on the game and loader classpath (the library list of a vanilla + NeoForge 1.21.1 instance) are not in
# mods/ either; a mod that shades a few of their classes must not make the rest look missing.
PLATFORM_PREFIXES = ("java/", "javax/", "jdk/", "sun/", "net/minecraft/", "com/mojang/", "net/neoforged/",
                     "net/minecraftforge/", "net/fabricmc/", "org/spongepowered/", "[",
                     "com/google/common/", "com/google/gson/", "com/google/thirdparty/", "com/google/errorprone/",
                     "com/ibm/icu/", "oshi/", "com/sun/jna/", "io/netty/", "it/unimi/dsi/fastutil/", "joptsimple/",
                     "org/apache/commons/lang3/", "org/apache/commons/io/", "org/apache/commons/codec/",
                     "org/apache/commons/compress/", "org/apache/commons/logging/", "org/apache/http/",
                     "org/apache/logging/log4j/", "org/slf4j/", "org/joml/", "org/lwjgl/", "com/jcraft/", "net/jpountz/",
                     "org/objectweb/asm/", "com/electronwill/nightconfig/", "cpw/mods/", "net/jodah/typetools/",
                     "org/antlr/", "org/apache/maven/", "org/codehaus/plexus/", "net/minecrell/terminalconsole/",
                     "org/jline/", "org/openjdk/nashorn/", "com/machinezoo/noexception/", "org/checkerframework/")
MIXIN_ANNOTATION = b"Lorg/spongepowered/asm/mixin/Mixin;"
# mixin-*: only mixin classes make the reference. A mixin config plugin may drop such a mixin when the target mod
# version does not match, but nothing in the JARs proves that, so they count as problems too.
BLOCKING = ("class-not-loaded", "missing", "abstract-missing", "class-missing", "mixin-missing", "mixin-class-missing")
# A class whose owner is defined only inside nested JARs the loader never loads (see nested_listing).
NOT_LOADED = "only in a nested jar the loader does not load"
# Platform code of another loader inside a multi-loader JAR, by the API package its classes extend.
OTHER_LOADER = "another loader's platform code in a multi-loader jar"
OTHER_LOADER_API = {"fml": ("net/fabricmc/", "org/quiltmc/"), "fabric": ("net/neoforged/", "net/minecraftforge/")}

# A corrupt entry or nested JAR is recorded and skipped; it never aborts the scan of the other JARs.
READ_ERRORS = (ValueError, OSError, EOFError, zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error)
try:
    import lzma
    READ_ERRORS += (lzma.LZMAError,)
except ImportError:
    pass

ACC_STATIC = 0x0008
ACC_INTERFACE = 0x0200
ACC_ABSTRACT = 0x0400

_OBJECT = {("toString", "()Ljava/lang/String;"), ("hashCode", "()I"), ("equals", "(Ljava/lang/Object;)Z"),
           ("getClass", "()Ljava/lang/Class;"), ("notify", "()V"), ("notifyAll", "()V"), ("wait", "()V"),
           ("wait", "(J)V"), ("wait", "(JI)V"), ("clone", "()Ljava/lang/Object;"), ("finalize", "()V")}
# The few JDK roots every mod class ends in; their members are fixed, so a lookup that reaches them is decided
# instead of counted as unresolved.
JDK_ROOTS = {
    "java/lang/Object": _OBJECT,
    "java/lang/Record": _OBJECT,
    "java/lang/Enum": _OBJECT | {("name", "()Ljava/lang/String;"), ("ordinal", "()I"),
                                 ("compareTo", "(Ljava/lang/Enum;)I"), ("compareTo", "(Ljava/lang/Object;)I"),
                                 ("getDeclaringClass", "()Ljava/lang/Class;"),
                                 ("valueOf", "(Ljava/lang/Class;Ljava/lang/String;)Ljava/lang/Enum;"),
                                 ("describeConstable", "()Ljava/util/Optional;")},
}


class ClassInfo:
    __slots__ = ("jar", "access", "super", "interfaces", "methods", "fields", "mixin")

    def __init__(self, jar, access, super_name, interfaces, methods, fields, mixin):
        self.jar, self.access, self.super, self.interfaces = jar, access, super_name, interfaces
        self.methods, self.fields, self.mixin = methods, fields, mixin


def _u2(data, pos):
    return (data[pos] << 8) | data[pos + 1]


def _skip_attributes(data, pos):
    count = _u2(data, pos)
    pos += 2
    for _ in range(count):
        pos += 6 + int.from_bytes(data[pos + 2:pos + 6], "big")
    return pos


def _pool(data: bytes):
    """Read the constant pool once: (text(index), class_name(index), name-and-type {index: (name, descriptor)},
    member references [(tag, owner, name-and-type)], numeric constants {index: (tag, position)}, end position)."""
    if len(data) < 10 or data[:4] != b"\xca\xfe\xba\xbe":
        raise ValueError("not a class file")
    count = _u2(data, 8)
    utf = [None] * count
    classes = [0] * count
    nat = {}
    member_refs = []
    numbers = {}
    pos, i = 10, 1
    while i < count:
        tag = data[pos]
        if tag == 1:
            size = _u2(data, pos + 1)
            utf[i] = data[pos + 3:pos + 3 + size]
            pos += 3 + size
        elif tag == 7:
            classes[i] = _u2(data, pos + 1)
            pos += 3
        elif tag in (9, 10, 11):
            member_refs.append((tag, _u2(data, pos + 1), _u2(data, pos + 3)))
            pos += 5
        elif tag == 12:
            nat[i] = (_u2(data, pos + 1), _u2(data, pos + 3))
            pos += 5
        elif tag in (3, 4):
            numbers[i] = (tag, pos)  # annotation values (ordinal, require, priority) live here
            pos += 5
        elif tag in (17, 18):
            pos += 5
        elif tag in (5, 6):
            numbers[i] = (tag, pos)
            pos += 9
            i += 1  # long and double take two constant-pool slots
        elif tag in (8, 16, 19, 20):
            pos += 3
        elif tag == 15:
            pos += 4
        else:
            raise ValueError(f"unknown constant-pool tag {tag} at entry {i}")
        i += 1
    decoded = {}

    def text(index):
        value = decoded.get(index)
        if value is None:
            raw = utf[index]
            if raw is None:
                raise ValueError(f"constant-pool entry {index} is not UTF-8")
            value = decoded[index] = raw.decode("utf-8", "replace")
        return value

    def class_name(index):
        return text(classes[index]) if index else None

    return text, class_name, nat, member_refs, numbers, pos


def parse_class(data: bytes):
    """Return (name, access, super, interfaces, methods {(name, descriptor): access}, fields {(name, descriptor)},
    @Mixin targets or None, member references to non-platform owners) from the class header, constant pool, fields
    and methods tables and the class annotations of a mixin. Code and other attributes are skipped, never interpreted."""
    try:
        text, class_name, nat, member_refs, numbers, pos = _pool(data)
        access = _u2(data, pos)
        name = class_name(_u2(data, pos + 2))
        super_name = class_name(_u2(data, pos + 4))
        pos += 6
        interfaces = tuple(class_name(_u2(data, pos + 2 + 2 * n)) for n in range(_u2(data, pos)))
        if None in interfaces:
            raise ValueError("interface entry points at constant-pool index 0")
        pos += 2 + 2 * len(interfaces)
        fields = set()
        field_count = _u2(data, pos)
        pos += 2
        for _ in range(field_count):
            fields.add((text(_u2(data, pos + 2)), text(_u2(data, pos + 4))))
            pos = _skip_attributes(data, pos + 6)
        methods = {}
        method_count = _u2(data, pos)
        pos += 2
        for _ in range(method_count):
            methods[(text(_u2(data, pos + 2)), text(_u2(data, pos + 4)))] = _u2(data, pos)
            pos = _skip_attributes(data, pos + 6)
        if pos > len(data):
            raise ValueError("truncated class file")
        # The descriptor in the constant pool alone (a plugin or a class naming Mixin.class) does not make a mixin:
        # only a class annotation @Mixin with targets does.
        targets = (_mixin_targets(data, pos, text, numbers) or None) if MIXIN_ANNOTATION in data else None
        refs = []
        for tag, owner_index, nat_index in member_refs:
            owner = class_name(owner_index)
            if owner is None or owner.startswith(PLATFORM_PREFIXES):
                continue
            member, descriptor = nat[nat_index]
            refs.append(("field" if tag == 9 else "method", owner, text(member), text(descriptor)))
    except (IndexError, KeyError) as error:
        raise ValueError(f"truncated or inconsistent class file ({type(error).__name__})") from None
    return name, access, super_name, interfaces, methods, fields, targets, refs


def _number(data, numbers, index):
    tag, pos = numbers[index]
    if tag == 3:
        return int.from_bytes(data[pos + 1:pos + 5], "big", signed=True)
    if tag == 5:
        return int.from_bytes(data[pos + 1:pos + 9], "big", signed=True)
    return struct.unpack(">f" if tag == 4 else ">d", data[pos + 1:pos + (5 if tag == 4 else 9)])[0]


def _element(data, pos, text, numbers):
    """One annotation element_value -> (value, next position). Strings and class descriptors ('c', e.g.
    "Lpkg/Cls;") are str, numbers int/float, booleans bool, enums "Ltype;.NAME", nested annotations dicts, arrays lists."""
    tag = data[pos]
    if tag in (0x73, 0x63):  # 's', 'c'
        return text(_u2(data, pos + 1)), pos + 3
    if tag in b"BCIJSZDF":
        value = _number(data, numbers, _u2(data, pos + 1))
        return (bool(value) if tag == 0x5A else value), pos + 3
    if tag == 0x65:  # 'e'
        return f"{text(_u2(data, pos + 1))}.{text(_u2(data, pos + 3))}", pos + 5
    if tag == 0x40:  # '@'
        return _annotation(data, pos + 1, text, numbers)
    if tag == 0x5B:  # '['
        count = _u2(data, pos + 1)
        pos += 3
        values = []
        for _ in range(count):
            value, pos = _element(data, pos, text, numbers)
            values.append(value)
        return values, pos
    raise ValueError(f"unknown annotation element tag {tag}")


def _annotation(data, pos, text, numbers):
    """One annotation -> ({"@": type descriptor, element: value, ...}, next position)."""
    found = {"@": text(_u2(data, pos))}
    pairs = _u2(data, pos + 2)
    pos += 4
    for _ in range(pairs):
        key = text(_u2(data, pos))
        found[key], pos = _element(data, pos + 2, text, numbers)
    return found, pos


def _annotations(data, pos, text, numbers) -> tuple[list[dict], int]:
    """Visible and invisible annotations of one attributes table (class, field or method) -> (list, end position)."""
    found = []
    count = _u2(data, pos)
    pos += 2
    for _ in range(count):
        name = text(_u2(data, pos))
        end = pos + 6 + int.from_bytes(data[pos + 2:pos + 6], "big")
        if name in ("RuntimeInvisibleAnnotations", "RuntimeVisibleAnnotations"):
            cursor = pos + 8
            for _ in range(_u2(data, pos + 6)):
                annotation, cursor = _annotation(data, cursor, text, numbers)
                found.append(annotation)
        pos = end
    return found, pos


def _as_list(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def _mixin_targets(data, pos, text, numbers) -> tuple:
    """Target classes named by the class's @Mixin annotation (value = classes, targets = names)."""
    return _targets_of(_annotations(data, pos, text, numbers)[0])


def _targets_of(annotations: list[dict]) -> tuple:
    targets = []
    for annotation in annotations:
        if annotation["@"] != "Lorg/spongepowered/asm/mixin/Mixin;":
            continue
        for value in _as_list(annotation.get("value")) + _as_list(annotation.get("targets")):
            if not isinstance(value, str):
                continue
            if value.startswith("L") and value.endswith(";"):
                value = value[1:-1]
            targets.append(value.replace(".", "/"))
    return tuple(targets)


def parse_mixin(data: bytes) -> dict:
    """Mixin detail for one class: {name, targets, priority (from @Mixin, None when absent), methods: [{name,
    descriptor, annotations}]}. Same constant-pool reader as parse_class; only used for classes a mixin config lists."""
    try:
        text, class_name, _, _, numbers, pos = _pool(data)
        name = class_name(_u2(data, pos + 2))
        pos += 6
        pos += 2 + 2 * _u2(data, pos)  # interfaces
        field_count = _u2(data, pos)
        pos += 2
        for _ in range(field_count):
            pos = _skip_attributes(data, pos + 6)
        methods = []
        method_count = _u2(data, pos)
        pos += 2
        for _ in range(method_count):
            member, descriptor = text(_u2(data, pos + 2)), text(_u2(data, pos + 4))
            annotations, pos = _annotations(data, pos + 6, text, numbers)
            if annotations:
                methods.append({"name": member, "descriptor": descriptor, "annotations": annotations})
        if pos > len(data):
            raise ValueError("truncated class file")
        priority = None
        annotations = _annotations(data, pos, text, numbers)[0]
        for annotation in annotations:
            if annotation["@"] == "Lorg/spongepowered/asm/mixin/Mixin;":
                priority = annotation.get("priority")
        targets = list(_targets_of(annotations))
    except (IndexError, KeyError, struct.error) as error:
        raise ValueError(f"truncated or inconsistent class file ({type(error).__name__})") from None
    return {"name": name, "targets": targets, "priority": priority, "methods": methods}


def _bounded_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    if info.file_size > limit:
        raise ValueError(f"exceeds {limit} byte inspection limit")
    with archive.open(info) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"exceeds {limit} byte read limit")
    return data


# Class file major version = Java feature version + 44 (Java 8 = 52, 17 = 61, 21 = 65, 25 = 69).
CLASS_MAJOR_OFFSET = 44


class _Scanner:
    def __init__(self, java: int):
        self.java = java
        # label -> [classes above the running Java, highest major, first such class]: the JVM refuses to load them
        # (UnsupportedClassVersionError), which during mod loading can end the game without a crash report.
        self.too_new: dict[str, list] = {}
        self.jars: list[str] = []
        self.index: dict[str, list[ClassInfo]] = {}
        self.refs: list[dict] = []
        self.prefixes: dict[str, set[int]] = {}
        self.packages: dict[str, set[int]] = {}
        # target class -> (name, descriptor) of members that mixins aimed at it declare (and may add at runtime)
        self.mixin_members: dict[str, set[tuple[str, str]]] = {}
        self.mixin_entries: list[tuple[int, tuple, set]] = []  # (jar, targets, members) before loadability is known
        self.errors: list[str] = []
        self.error_total = 0
        self.classes = 0
        # Per JAR: the JAR that contains it (None at top level), its path inside that JAR, and the nested paths it
        # lists for the loader (nested_listing). votes: which loader family the top-level JARs carry metadata for.
        self.parent: list[int | None] = []
        self.entry: list[str | None] = []
        self.listing: list[dict | None] = []
        self.jarjar: list[dict | None] = []  # per JAR: nested path -> (identifier, artifactVersion, range) from metadata.json
        self.votes = {"fml": 0, "fabric": 0}
        self.multi_loader: set[int] = set()  # top-level JARs that carry both FML and Fabric/Quilt metadata

    def error(self, text: str):
        self.error_total += 1
        if len(self.errors) < MAX_ERRORS:
            self.errors.append(text)

    def absorb(self, other: "_Scanner"):
        """Append another scanner's JARs after this one's, as if `scan` had run on them here, in this order."""
        offset = len(self.jars)
        self.jars += other.jars
        self.refs += other.refs
        self.parent += [None if parent is None else parent + offset for parent in other.parent]
        self.entry += other.entry
        self.listing += other.listing
        self.jarjar += other.jarjar
        for name, infos in other.index.items():
            for info in infos:
                info.jar += offset
            self.index.setdefault(name, []).extend(infos)
        for mine, theirs in ((self.prefixes, other.prefixes), (self.packages, other.packages)):
            for key, owners in theirs.items():
                mine.setdefault(key, set()).update(jar + offset for jar in owners)
        self.mixin_entries += [(jar + offset, targets, members) for jar, targets, members in other.mixin_entries]
        for label, row in other.too_new.items():
            known = self.too_new.get(label)
            if known is None:
                self.too_new[label] = row
                continue
            known["count"] += row["count"]
            known["classes"] |= row["classes"]
            if row["major"] > known["major"]:
                known["major"], known["example"] = row["major"], row["example"]
            known.update({key: value for key, value in row.items() if key not in {"count", "major", "example", "classes"}})
        for text in other.errors:
            if len(self.errors) < MAX_ERRORS:
                self.errors.append(text)
        self.error_total += other.error_total
        self.classes += other.classes
        for family, votes in other.votes.items():
            self.votes[family] += votes
        self.multi_loader |= {jar + offset for jar in other.multi_loader}

    def loadable(self, family: str | None) -> list[bool]:
        """Per JAR: does the loader load it? Top-level JARs always; a nested JAR only when its parent is loaded and
        lists its path for that loader family. No known family: every JAR (the historical behaviour)."""
        result: list[bool] = []
        for jar in range(len(self.jars)):
            parent = self.parent[jar]
            if parent is None or family is None:
                result.append(True)
            else:
                listing = self.listing[parent] or {}
                result.append(result[parent] and self.entry[jar] in listing.get(family, ()))
        if family == "fml":
            candidates = [(jar, *(self.jarjar[self.parent[jar]] or {})[self.entry[jar]]) for jar in range(len(self.jars))
                          if result[jar] and self.parent[jar] is not None and self.entry[jar] in (self.jarjar[self.parent[jar]] or {})]
            dropped = jarjar_dropped(candidates)
            for jar in range(len(self.jars)):  # parents come before their children
                if jar in dropped or (self.parent[jar] is not None and not result[self.parent[jar]]):
                    result[jar] = False
        return result

    def scan(self, archive: zipfile.ZipFile, label: str, depth: int = 0, parent: int | None = None, entry: str | None = None):
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_ENTRIES:
            raise ValueError("archive exceeds entry inspection limit")
        jar = len(self.jars)
        self.jars.append(label)
        self.refs.append({})
        self.parent.append(parent)
        self.entry.append(entry)
        self.listing.append(None)
        self.jarjar.append(None)
        if depth == 0:
            names = {info.filename for info in entries}
            fml, fabric = bool(names & {"META-INF/neoforge.mods.toml", "META-INF/mods.toml"}), bool(names & {"fabric.mod.json", "quilt.mod.json"})
            if fml:
                self.votes["fml"] += 1
            elif fabric:
                self.votes["fabric"] += 1
            if fml and fabric:
                self.multi_loader.add(jar)
        chosen: dict[str, tuple[int, zipfile.ZipInfo]] = {}
        nested = []
        for info in entries:
            name = info.filename
            if name.endswith(".class"):
                release = 0
                if name.startswith("META-INF/"):
                    # Multi-release JARs: the JVM uses the highest versions/N/ copy with N <= the running Java.
                    if not name.startswith(VERSIONS_DIR):
                        continue
                    number, _, rest = name[len(VERSIONS_DIR):].partition("/")
                    if not (number.isascii() and number.isdigit()) or int(number) > self.java or not rest:
                        continue
                    release, name = int(number), rest
                base = name.rpartition("/")[2]
                if base in ("module-info.class", "package-info.class"):
                    continue
                if name not in chosen or chosen[name][0] < release:
                    chosen[name] = (release, info)
            elif depth < MAX_NESTED_DEPTH and name.endswith(".jar") and name.startswith(NESTED_DIRS):
                nested.append(info)
        refs = self.refs[jar]
        limit = self.java + CLASS_MAJOR_OFFSET
        for entry, (_, info) in chosen.items():
            try:
                data = _bounded_member(archive, info, MAX_CLASS_BYTES)
                name, access, super_name, interfaces, methods, fields, targets, class_refs = parse_class(data)
            except READ_ERRORS as error:
                self.error(f"{label}: {info.filename}: {error}")
                continue
            if not name:
                self.error(f"{label}: {info.filename}: class has no name")
                continue
            self.classes += 1
            major = _u2(data, 6)
            if major > limit:
                row = self.too_new.setdefault(label, {"count": 0, "major": major, "example": name, "classes": set()})
                row["count"] += 1
                row["classes"].add(name)
                if major > row["major"]:
                    row["major"], row["example"] = major, name
            mixin = targets is not None
            if mixin:
                self.mixin_entries.append((jar, tuple(targets), set(methods) | set(fields)))
            self.index.setdefault(name, []).append(ClassInfo(jar, access, super_name, interfaces, methods, fields, mixin))
            self.prefixes.setdefault(_prefix(name), set()).add(jar)
            self.packages.setdefault(name.rpartition("/")[0], set()).add(jar)
            for ref in class_refs:
                seen = refs.get(ref)
                if seen is None:
                    refs[ref] = [1, name, mixin]
                else:
                    seen[0] += 1
                    if seen[2] and not mixin:
                        seen[1], seen[2] = name, False
        if label in self.too_new:
            self.too_new[label].update(_load_paths(archive))
        if nested:
            self.listing[jar] = nested_listing(archive)
            self.jarjar[jar] = jarjar_versions(archive)
        for info in nested:
            child = f"{label}!/{info.filename}"
            try:
                with zipfile.ZipFile(io.BytesIO(_bounded_member(archive, info, MAX_NESTED_BYTES))) as inner:
                    self.scan(inner, child, depth + 1, jar, info.filename)
            except READ_ERRORS as error:
                self.error(f"{child}: {error}")


def _read_text(archive: zipfile.ZipFile, name: str) -> str | None:
    try:
        return _bounded_member(archive, archive.getinfo(name), 1024 * 1024).decode("utf-8", "replace")
    except (KeyError, *READ_ERRORS):
        return None


def _json(archive: zipfile.ZipFile, name: str):
    import json
    text = _read_text(archive, name)
    try:
        return json.loads(text.lstrip("\ufeff")) if text else None
    except ValueError:
        return None


def nested_listing(archive: zipfile.ZipFile) -> dict:
    """Nested JAR paths a JAR asks its loader to load. FML (NeoForge, Forge) loads only what
    META-INF/jarjar/metadata.json lists; Fabric only fabric.mod.json `jars` ([{"file": path}]), Quilt only
    quilt.mod.json quilt_loader.jars (paths or {"file": path}; Quilt also honours fabric.mod.json). Anything else
    under META-INF/jarjar/ or META-INF/jars/ is dead weight to that loader: a merged multi-loader JAR can carry a
    whole Fabric API there that NeoForge never loads."""
    listing = {"fml": set(), "fabric": set()}
    data = _json(archive, "META-INF/jarjar/metadata.json")
    for item in (data.get("jars") if isinstance(data, dict) else None) or ():
        if isinstance(item, dict) and isinstance(item.get("path"), str):
            listing["fml"].add(item["path"])
    fabric = _json(archive, "fabric.mod.json")
    quilt = _json(archive, "quilt.mod.json")
    quilt_loader = quilt.get("quilt_loader") if isinstance(quilt, dict) else None
    lists = [fabric.get("jars") if isinstance(fabric, dict) else None,
             quilt_loader.get("jars") if isinstance(quilt_loader, dict) else None]
    for items in lists:
        for item in items if isinstance(items, list) else ():
            path = item.get("file") if isinstance(item, dict) else item
            if isinstance(path, str):
                listing["fabric"].add(path)
    return listing


def jarjar_versions(archive: zipfile.ZipFile) -> dict:
    """Nested path -> (group:artifact, artifactVersion, range) from META-INF/jarjar/metadata.json (FML's JarJar)."""
    data = _json(archive, "META-INF/jarjar/metadata.json")
    return jarjar_entries((data.get("jars") if isinstance(data, dict) else None) or ())


def jarjar_entries(items) -> dict:
    found = {}
    for item in items if isinstance(items, (list, tuple)) else ():
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            continue
        ident, version = item.get("identifier"), item.get("version")
        ident = f"{ident.get('group')}:{ident.get('artifact')}" if isinstance(ident, dict) else ident
        artifact = version.get("artifactVersion") if isinstance(version, dict) else version
        spec = version.get("range") if isinstance(version, dict) else None
        if isinstance(ident, str) and isinstance(artifact, str):
            found[item["path"]] = (ident, artifact, spec if isinstance(spec, str) else None)
    return found


def jarjar_dropped(candidates) -> set:
    """FML's JarJar keeps one nested copy per group:artifact across every loaded JAR: the highest artifactVersion that
    every requested range contains (JarSelector.select). candidates: (key, identifier, version, range). Returns the
    keys of the copies it leaves out. No version fits every range: the launch fails there; the highest is kept so the
    remaining checks still run."""
    import functools
    from .preflight import compare_versions, in_range
    groups: dict[str, list] = {}
    for candidate in candidates:
        groups.setdefault(candidate[1], []).append(candidate)
    dropped = set()
    for group in groups.values():
        if len(group) < 2:
            continue
        ranges = [candidate[3] for candidate in group if candidate[3]]
        fit = [candidate for candidate in group if all(in_range(candidate[2], spec) is not False for spec in ranges)] or group
        best = max(fit, key=functools.cmp_to_key(lambda a, b: compare_versions(a[2], b[2])))
        dropped.update(candidate[0] for candidate in group if candidate is not best)
    return dropped


def loader_family(loader: str | None) -> str | None:
    loader = (loader or "").lower()
    return "fml" if loader in ("neoforge", "forge") else "fabric" if loader in ("fabric", "quilt") else None


def _load_paths(archive: zipfile.ZipFile) -> dict:
    """How the loader reaches a JAR's classes: its mod loader, the mixin configs with their plugin classes, and the
    implementations it registers as Java services (FML and the JDK load those at startup, before any mod code runs)."""
    import json
    import re
    toml = _read_text(archive, "META-INF/neoforge.mods.toml") or _read_text(archive, "META-INF/mods.toml")
    loader = None
    configs: list[str] = []
    if toml is not None:
        match = re.search(r'(?m)^\s*modLoader\s*=\s*"([^"]+)"', toml)
        loader = match[1] if match else "javafml"
        configs += re.findall(r'(?m)^\s*config\s*=\s*"([^"]+)"', toml)
    manifest = _read_text(archive, "META-INF/MANIFEST.MF") or ""
    for line in re.findall(r"(?m)^MixinConfigs:\s*(.+)$", manifest):
        configs += [part.strip() for part in line.split(",") if part.strip()]
    plugins = {}
    for config in dict.fromkeys(configs):
        text = _read_text(archive, config)
        try:
            plugin = json.loads(text).get("plugin") if text else None
        except (ValueError, AttributeError):
            plugin = None
        plugins[config] = plugin.replace(".", "/") if isinstance(plugin, str) else None
    services = {}
    for info in archive.infolist():
        if info.filename.startswith("META-INF/services/") and not info.filename.endswith("/"):
            text = _read_text(archive, info.filename) or ""
            names = [line.split("#")[0].strip().replace(".", "/") for line in text.splitlines()]
            services[info.filename[len("META-INF/services/"):]] = [name for name in names if name]
    return {"loader": loader, "plugins": plugins, "services": services}


def _too_new_rows(too_new: dict, index: dict, java: int) -> list[dict]:
    """One row per JAR with classes above the running Java. A row is guarded (reported, not blocking) when nothing
    is known to load those classes unconditionally: the JAR declares a low-code mod loader (`lowcode...` in its
    mods.toml; FML constructs no @Mod class for it), it has at least one mixin config, every mixin config names a
    plugin class that the scan found and that is not itself too new, and no Java service it registers is too new.
    Such a plugin can turn the mixins off (a module may log "Disabling ... due to incompatible Java version"); the
    JAR may still contain other too-new classes (a natives module can ship its own entry point), so a guarded row is
    confirmed by that log line, not by the JAR. A too-new service implementation (instantiated at startup, where the
    game can exit without a crash report), a missing or too-new plugin, or a javafml mod or plain library is not
    guarded."""
    every = set().union(*(row["classes"] for row in too_new.values())) if too_new else set()
    rows = []
    for label, row in sorted(too_new.items()):
        startup = [f"{service} -> {impl}" for service, impls in sorted(row.get("services", {}).items())
                   for impl in impls if impl in row["classes"]]
        plugins = row.get("plugins", {})
        weak = [config for config, plugin in plugins.items() if plugin is None or plugin in every or plugin not in index]
        guarded = bool(str(row.get("loader") or "").startswith("lowcode") and plugins and not weak and not startup)
        rows.append({"jar": label, "classes": row["count"], "class_major": row["major"],
                     "needs_java": row["major"] - CLASS_MAJOR_OFFSET, "runs_java": java, "example_class": row["example"],
                     "loader": row.get("loader"), "loaded_at_startup": startup, "mixin_plugins": plugins, "guarded": guarded})
    return rows


def _prefix(name: str) -> str:
    return "/".join(name.split("/")[:3])


class _Resolver:
    def __init__(self, index: dict[str, list[ClassInfo]], mixin_members: dict[str, set]):
        self.index = index
        self.mixin_members = mixin_members
        self.cache: dict[tuple, tuple] = {}

    def lookup(self, kind: str, owner: str, member: str, descriptor: str) -> tuple:
        """("ok",) | ("missing",) | ("unresolved", why): a supertype outside the scanned JARs, or a mixin aimed at
        the owner or a supertype declares the member (it may be added at runtime)."""
        key = (kind, owner, member, descriptor)
        hit = self.cache.get(key)
        if hit is not None:
            return hit
        wanted = (member, descriptor)
        queue, seen, outside, targeted = [owner], {owner}, None, None
        result = None
        while queue and result is None:
            name = queue.pop()
            root = JDK_ROOTS.get(name)
            if root is not None:
                if kind == "method" and wanted in root:
                    result = ("ok",)
                continue
            infos = self.index.get(name)
            if not infos:
                outside = outside or name
                continue
            if wanted in self.mixin_members.get(name, ()):
                targeted = targeted or name
            for info in infos:
                if wanted in (info.methods if kind == "method" else info.fields):
                    result = ("ok",)
                    break
                for parent in (info.super, *info.interfaces):
                    if parent and parent not in seen:
                        seen.add(parent)
                        queue.append(parent)
        if result is None:
            result = (("unresolved", outside) if outside else ("unresolved", f"declared by a mixin into {targeted}") if targeted
                      else ("missing",))
        self.cache[key] = result
        return result


def _definer_jars(infos: list[ClassInfo]) -> set[int]:
    return {info.jar for info in infos}


PARALLEL_MIN_JARS = 8
PARALLEL_MIN_BYTES = 64 * 1024 * 1024


def _scan_one(path: Path, java: int) -> tuple["_Scanner", int]:
    """One top-level JAR (and its nested JARs) in a scanner of its own; 1 when it was read."""
    scanner = _Scanner(java)
    try:
        if path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise ValueError("archive exceeds 512 MiB inspection limit")
        with zipfile.ZipFile(path) as archive:
            scanner.scan(archive, path.name)
        return scanner, 1
    except READ_ERRORS as error:
        scanner.error(f"{path.name}: {error}")
        return scanner, 0


def _workers(paths: list[Path]) -> int:
    """Processes for the class scan: parsing is pure Python and CPU-bound, so a pack of hundreds of JARs splits
    across cores; a few small JARs stay in this process (starting workers costs more than they save).
    MCFORGE_LINKS_WORKERS overrides (1 = serial)."""
    import os
    wanted = os.environ.get("MCFORGE_LINKS_WORKERS", "").strip()
    if wanted.isdigit():
        return max(1, min(int(wanted), len(paths)))
    try:
        size = sum(path.stat().st_size for path in paths)
    except OSError:
        size = 0
    if len(paths) < PARALLEL_MIN_JARS or size < PARALLEL_MIN_BYTES:
        return 1
    return max(1, min(os.cpu_count() or 1, len(paths), 16))


def _scan_all(paths: list[Path], java: int) -> tuple["_Scanner", int]:
    """Scan every top-level JAR in path order. The result is the same with or without worker processes: each JAR
    is scanned alone and the scanners are joined in path order; a pool that cannot start falls back to serial."""
    workers = _workers(paths)
    results = None
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        from concurrent.futures.process import BrokenProcessPool
        try:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                # Largest first keeps the cores busy to the end; the join below restores path order.
                order = sorted(range(len(paths)), key=lambda index: -_size(paths[index]))
                futures = {index: pool.submit(_scan_one, paths[index], java) for index in order}
                results = [futures[index].result() for index in range(len(paths))]
        except (BrokenProcessPool, OSError, NotImplementedError, PermissionError):
            results = None
    if results is None:
        results = (_scan_one(path, java) for path in paths)
    scanner, top = _Scanner(java), 0
    for part, read in results:
        scanner.absorb(part)
        top += read
    return scanner, top


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def check_jars(paths, java: int = 21, loader: str | None = None) -> dict:
    """Check member references between the given JARs (plus their nested JARs) for one runtime.

    loader (neoforge, forge, fabric, quilt; None: the family most top-level JARs carry metadata for) decides which
    nested JARs count: one the loader does not load is scanned but provides nothing. A class in a loaded JAR whose
    superclass or interface exists only in such a JAR is a class-not-loaded row (NoClassDefFoundError when the class
    loads); a member reference to such a class is counted as unresolved (optional compat code is common)."""
    started = time.perf_counter()
    scanner, top = _scan_all(sorted(Path(item) for item in paths), java)
    jars = scanner.jars
    family = loader_family(loader)
    if family is None and loader is None and any(scanner.votes.values()):
        family = "fml" if scanner.votes["fml"] >= scanner.votes["fabric"] else "fabric"
    live = scanner.loadable(family)
    every = scanner.index
    # Everything below resolves against loaded code only; `every` still knows the classes of unloaded JARs.
    index = {name: kept for name, infos in every.items() if (kept := [info for info in infos if live[info.jar]])}
    packages = {key: kept for key, owners in scanner.packages.items() if (kept := {jar for jar in owners if live[jar]})}
    prefixes = {key: kept for key, owners in scanner.prefixes.items() if (kept := {jar for jar in owners if live[jar]})}
    for jar, targets, members in scanner.mixin_entries:
        if live[jar]:
            for target in targets:
                scanner.mixin_members.setdefault(target, set()).update(members)
    resolver = _Resolver(index, scanner.mixin_members)
    problems: dict[tuple, dict] = {}
    unresolved = 0
    reasons: dict[str, int] = {}
    examples: list[dict] = []
    checked = 0

    def report(kind, jar, from_class, owner_jars, owner, member, descriptor, count=1):
        key = (kind, jars[jar], owner, member, descriptor)
        row = problems.get(key)
        if row is None:
            problems[key] = {"kind": kind, "from_jar": jars[jar], "from_class": from_class,
                             "owner_jar": ", ".join(sorted(jars[n] for n in owner_jars)) or None,
                             "owner": owner, "member": member, "descriptor": descriptor, "count": count}
        else:
            row["count"] += count

    def note_unresolved(jar, from_class, owner, member, descriptor, via):
        nonlocal unresolved
        unresolved += 1
        reason = (OTHER_LOADER if via == OTHER_LOADER else "declared by a mixin" if via.startswith("declared by a mixin") else
                  "package not shipped" if via.startswith("package not shipped") else NOT_LOADED if via == NOT_LOADED
                  else "supertype outside the scanned JARs")
        reasons[reason] = reasons.get(reason, 0) + 1
        if len(examples) < MAX_UNRESOLVED_EXAMPLES:
            examples.append({"from_jar": jars[jar], "from_class": from_class, "owner": owner, "member": member,
                             "descriptor": descriptor, "via": via})

    for jar, refs in enumerate(scanner.refs):
        if not live[jar]:
            continue  # the loader never loads this JAR, so its references are never linked
        for (kind, owner, member, descriptor), (count, from_class, mixin_only) in refs.items():
            infos = index.get(owner)
            if not infos and owner in every:
                note_unresolved(jar, from_class, owner, member, descriptor, NOT_LOADED)
                continue
            if not infos:
                # A class nobody ships, in a package another scanned JAR defines: NoClassDefFoundError when reached.
                # Only the same package counts: a missing sibling package is usually optional compat code for a mod
                # that is not installed (same group, other artifact), so it is counted as unresolved.
                owners = packages.get(owner.rpartition("/")[0], set()) - {jar}
                if owners:
                    report("mixin-class-missing" if mixin_only else "class-missing", jar, from_class, owners, owner, "", "", count)
                elif prefixes.get(_prefix(owner), set()) - {jar}:
                    note_unresolved(jar, from_class, owner, member, descriptor, "package not shipped by any scanned JAR")
                continue
            definers = _definer_jars(infos)
            if jar in definers:
                continue
            checked += 1
            result = resolver.lookup(kind, owner, member, descriptor)
            if result[0] == "ok":
                continue
            if result[0] == "unresolved":
                note_unresolved(jar, from_class, owner, member, descriptor, result[1])
            else:
                report("mixin-missing" if mixin_only else "missing", jar, from_class, definers, owner, member, descriptor, count)

    for name, infos in index.items():
        for info in infos:
            if not info.mixin:
                # Mixin classes are left out: their config plugin decides whether they apply at all.
                for parent in (info.super, *info.interfaces):
                    if parent and parent not in index and parent in every:
                        if info.jar in scanner.multi_loader and parent.startswith(OTHER_LOADER_API.get(family, ())):
                            # One JAR for several loaders (WorldEdit's worldedit-mod): its other loader's platform
                            # classes are never loaded by this one, so their missing supertypes cannot fail.
                            note_unresolved(info.jar, name, parent, "", "", OTHER_LOADER)
                            continue
                        report("class-not-loaded", info.jar, name, {item.jar for item in every[parent]}, parent, "", "")
            if info.access & (ACC_INTERFACE | ACC_ABSTRACT) or info.mixin:
                continue
            _abstract_check(index, scanner.mixin_members, name, info, report, note_unresolved)

    order = {kind: n for n, kind in enumerate(BLOCKING)}
    rows = sorted(problems.values(), key=lambda row: (order[row["kind"]], row["from_jar"], row["owner"], row["member"]))
    errors = list(scanner.errors)
    if scanner.error_total > len(errors):
        errors.append(f"... {scanner.error_total - len(errors)} more errors")
    position = {label: jar for jar, label in enumerate(jars)}
    too_new = _too_new_rows({label: row for label, row in scanner.too_new.items() if live[position[label]]}, index, java)
    return {"jars": top, "nested_jars": len(jars) - top, "nested_not_loaded": live.count(False), "loader_family": family,
            "classes": scanner.classes, "checked_refs": checked,
            "problems": rows, "java_too_new": too_new, "unresolved": unresolved, "unresolved_reasons": reasons,
            "unresolved_examples": examples, "errors": errors, "java": java, "seconds": round(time.perf_counter() - started, 2)}


def _abstract_check(index, mixin_members, name, info, report, note_unresolved):
    """A concrete class that implements another JAR's interface but lacks one of its abstract methods throws
    AbstractMethodError when that method is called."""
    concrete = set()
    interfaces = list(info.interfaces)
    leaves = None
    current = info
    seen_supers = {name}
    # A mixin aimed at the class or one of its superclasses that declares the method can add it at runtime, so
    # that gap is unresolved rather than a predicted AbstractMethodError. A prefixed name (mod$method) alone is
    # not evidence: an API may declare such a name itself (an abstract mod$push, for example).
    mixed = set(mixin_members.get(name, ()))
    while True:
        concrete.update(key for key, access in current.methods.items() if not access & ACC_ABSTRACT)
        parent = current.super
        if parent is None:
            break
        if parent in JDK_ROOTS:
            concrete.update(JDK_ROOTS[parent])
            break
        if parent in seen_supers:
            break
        seen_supers.add(parent)
        candidates = index.get(parent)
        if not candidates:
            leaves = parent
            break
        current = next((item for item in candidates if item.jar == info.jar), candidates[0])
        interfaces.extend(current.interfaces)
        mixed.update(mixin_members.get(parent, ()))
    if not interfaces:
        return
    closure: dict[str, list[ClassInfo]] = {}
    queue = list(interfaces)
    while queue:
        iface = queue.pop()
        if iface in closure or iface.startswith(PLATFORM_PREFIXES):
            continue
        definers = index.get(iface)
        if not definers:
            continue
        closure[iface] = definers
        for item in definers:
            queue.extend(item.interfaces)
    defaults = {key for definers in closure.values() for item in definers
                for key, access in item.methods.items() if not access & (ACC_ABSTRACT | ACC_STATIC)}
    for iface, definers in closure.items():
        owner_jars = {item.jar for item in definers}
        if info.jar in owner_jars:
            continue
        abstract = None
        for item in definers:
            keys = {key for key, access in item.methods.items() if access & ACC_ABSTRACT and not access & ACC_STATIC}
            abstract = keys if abstract is None else abstract & keys
        for member, descriptor in sorted(abstract or ()):
            if (member, descriptor) in concrete or (member, descriptor) in defaults:
                continue
            if leaves:
                note_unresolved(info.jar, name, iface, member, descriptor, leaves)
            elif (member, descriptor) in mixed:
                note_unresolved(info.jar, name, iface, member, descriptor, "declared by a mixin into the class")
            else:
                report("abstract-missing", info.jar, name, owner_jars, iface, member, descriptor)


def check_mods_dir(mods: Path, java: int | None = None, loader: str | None = None) -> dict:
    """java None: 21 (the NeoForge 1.21.x runtime); an instance resolves its own through check_instance."""
    mods = Path(mods)
    if not mods.is_dir():
        raise ValueError(f"mods folder does not exist: {mods}")
    result = check_jars(sorted(mods.glob("*.jar")), DEFAULT_JAVA if java is None else java, loader)
    result["mods_dir"] = str(mods)
    result["java_source"] = f"default {DEFAULT_JAVA} (pass --java N for another runtime)" if java is None else "--java"
    return result


DEFAULT_JAVA = 21
MAX_RELEASE_BYTES = 64 * 1024


def java_home_major(home: Path) -> int | None:
    """Feature version of a JDK/JRE folder from its `release` file (JAVA_VERSION="21.0.13" or "1.8.0_392").

    The file is read, never the java executable run. A path to bin/java(.exe) or bin/ is accepted too."""
    home = Path(home)
    for candidate in (home, home.parent, home.parent.parent):
        release = candidate / "release"
        try:
            if release.is_file() and release.stat().st_size <= MAX_RELEASE_BYTES:
                for line in release.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.startswith("JAVA_VERSION="):
                        parts = line.split("=", 1)[1].strip().strip('"').split(".")
                        major = int(parts[1] if parts[0] == "1" and len(parts) > 1 else parts[0])
                        return major
        except (OSError, ValueError):
            continue
    return None


def instance_java(instance: Path) -> tuple[int, str]:
    """(Java feature version, where it came from) for a launcher instance: the instance's own Java path (its
    `release` file), then the launcher metadata's required Java, then the Minecraft version's required Java."""
    import json
    import re
    from .launchers import describe
    instance = Path(instance)
    try:
        if (instance / "instance.json").is_file():  # ATLauncher
            data = json.loads((instance / "instance.json").read_text(encoding="utf-8-sig"))
            launcher = data.get("launcher") or {}
            path = launcher.get("javaPath")
            if path and launcher.get("useJavaProvidedByMinecraft") is not True:
                major = java_home_major(Path(path))
                if major:
                    return major, f"instance Java path ({path})"
            major = (data.get("javaVersion") or {}).get("majorVersion")
            if isinstance(major, int):
                return major, "instance.json javaVersion.majorVersion"
        config = instance / "instance.cfg"  # Prism / MultiMC
        if config.is_file():
            text = config.read_text(encoding="utf-8", errors="replace")
            path = re.search(r"(?m)^JavaPath=(.+)$", text)
            override = re.search(r"(?m)^OverrideJavaLocation=(\w+)", text)
            if path and (override is None or override[1].lower() == "true"):
                major = java_home_major(Path(path[1].strip()))
                if major:
                    return major, f"instance.cfg JavaPath ({path[1].strip()})"
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    minecraft = describe(instance).get("minecraft")
    if minecraft:
        from .resources import facts
        try:
            row = facts(str(minecraft))
            if row.get("java_major"):
                return int(row["java_major"]), f"Minecraft {minecraft} requires Java {row['java_major']}"
        except (ValueError, TypeError):
            pass
    return DEFAULT_JAVA, f"default {DEFAULT_JAVA} (no Java setting found in the instance; pass --java N)"


def check_instance(instance: Path, java: int | None = None, loader: str | None = None) -> dict:
    from .launchers import describe, game_dir
    source = "--java"
    if java is None:
        java, source = instance_java(Path(instance))
    if loader is None:
        try:
            loader = (describe(Path(instance)).get("loader") or {}).get("type")
        except (OSError, ValueError, TypeError, AttributeError):
            loader = None
    result = check_mods_dir(game_dir(Path(instance)) / "mods", java, loader)
    result["java_source"] = source
    return result


def blocking(result: dict) -> bool:
    return any(not row.get("guarded") for row in result.get("java_too_new", ())) or any(row["kind"] in BLOCKING for row in result["problems"])


def row_line(row: dict) -> str:
    """One text line for a java_too_new or problem row (links and preflight print the same words)."""
    if "needs_java" in row:  # java_too_new
        kind = "JAVA-TOO-NEW" + (" (guarded)" if row.get("guarded") else "")
        why = (f"; loaded at startup: {', '.join(row['loaded_at_startup'])}" if row.get("loaded_at_startup") else
               "; a mixin plugin on this Java decides whether they load" if row.get("guarded") else "")
        return (f"{kind:<24}{row['jar']}  {row['classes']} classes need Java {row['needs_java']} (class file "
                f"{row['class_major']}, e.g. {row['example_class']}); the game runs Java {row['runs_java']}{why}")
    named = "  [named by the last launch]" if row.get("confirmed") else ""
    if row["kind"] == "class-not-loaded":
        return (f"{'CLASS-NOT-LOADED':<20}{row['from_jar']}  {row['from_class']} extends {row['owner']}, which exists only in "
                f"{row['owner_jar']} (a nested JAR the loader does not load); fix: install the library as a mod, "
                f"or remove {row['from_jar']}{named}")
    target = row["owner"] + (f".{row['member']}" if row["member"] else "")
    if row["member"]:
        target += row["descriptor"] if row["descriptor"].startswith("(") else f":{row['descriptor']}"
    times = f"  (x{row['count']})" if row["count"] > 1 else ""
    return f"{row['kind'].upper():<20}{row['from_jar']} -> {row['owner_jar'] or '?'}  {target}{times}{named}"


def summary_lines(result: dict) -> list[str]:
    """Short human report: problems first, one line each."""
    lines = [row_line(row) for row in sorted(result.get("java_too_new", ()), key=lambda item: bool(item.get("guarded")))]
    lines += [row_line(row) for row in result["problems"]]
    not_loaded = f", {result['nested_not_loaded']} not loaded" if result.get("nested_not_loaded") else ""
    lines.append(f"{result['jars']} jars (+{result['nested_jars']} nested{not_loaded}), {result['classes']} classes, "
                 f"{result['checked_refs']} cross-jar references checked in {result['seconds']} s")
    reasons = ", ".join(f"{key} {value}" for key, value in sorted(result.get("unresolved_reasons", {}).items()))
    lines.append(f"problems: {len(result['problems'])}; unresolved (not decidable from the JARs): {result['unresolved']}"
                 f"{f' ({reasons})' if reasons else ''}; read errors: {len(result['errors'])}")
    lines.extend(f"  read error: {text[:200]}" for text in result["errors"][:5])
    rows = result.get("java_too_new", ())
    lines.append(f"java: {result['java']} ({result.get('java_source', '--java')}); classes too new for it: "
                 f"{sum(row['classes'] for row in rows)} in {len(rows)} jars "
                 f"({sum(1 for row in rows if row.get('guarded'))} guarded by a mixin plugin)")
    return lines
