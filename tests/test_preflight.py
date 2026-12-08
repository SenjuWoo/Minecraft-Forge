"""preflight: FML dependency resolution with nested providers, mixin collisions between mods, the last launch's cause."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
import zipfile

from mcforge import __main__ as cli
from mcforge import inventory
from mcforge.plan import plan
from mcforge.preflight import compare_versions, in_range, last_launch, mixin_conflicts, resolve_dependencies
from tests.test_links import ClassFile, Cls

MIXIN = "Lorg/spongepowered/asm/mixin/"
REDIRECT, INJECT, AT = MIXIN + "injection/Redirect;", MIXIN + "injection/Inject;", MIXIN + "injection/At;"
OVERWRITE, CONSTANT, MODIFY_CONSTANT = MIXIN + "Overwrite;", MIXIN + "injection/Constant;", MIXIN + "injection/ModifyConstant;"
WRAP = "Lcom/llamalad7/mixinextras/injector/wrapoperation/WrapOperation;"
ENTITY = "net/minecraft/world/entity/Entity"
CALL = ("Lnet/minecraft/world/level/Level;getEntityCollisions(Lnet/minecraft/world/entity/Entity;"
        "Lnet/minecraft/world/phys/AABB;)Ljava/util/List;")
PLATFORM = {"loader": "NeoForge", "loader_version": "21.1.265", "minecraft": "1.21.1"}


def toml(mods, deps=(), configs=()):
    text = 'modLoader="javafml"\nloaderVersion="[4,)"\nlicense="MIT"\n'
    for mod_id, version in mods:
        text += f'[[mods]]\nmodId="{mod_id}"\nversion="{version}"\n'
    for config in configs:
        text += f'[[mixins]]\nconfig="{config}"\n'
    for dep in deps:
        dep = dict(dep)
        owner = dep.pop("owner", mods[0][0])
        text += f"[[dependencies.{owner}]]\n" + "".join(
            f"{key}={json.dumps(value) if not isinstance(value, bool) else str(value).lower()}\n" for key, value in dep.items())
    return text


def archive(entries: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as handle:
        for name, content in entries.items():
            handle.writestr(name, content)
    return buffer.getvalue()


def mod(mod_id, version="1.0.0", deps=(), nested=None, mixins=(), plugin=None, default_require=None, config=None, extra=None):
    """Entries of a NeoForge mod JAR; mixins = ClassFile objects in package dev.<mod_id>.mixin."""
    entries = {}
    configs = []
    if mixins:
        config = config or f"{mod_id}.mixins.json"
        package = f"dev.{mod_id}.mixin"
        prefix = package.replace(".", "/") + "/"
        data = {"required": True, "package": package, "mixins": [item.name[len(prefix):].replace("/", ".") for item in mixins]}
        if plugin:
            data["plugin"] = plugin
        if default_require is not None:
            data["injectors"] = {"defaultRequire": default_require}
        entries[config] = json.dumps(data)
        configs.append(config)
        for item in mixins:
            entries[item.name + ".class"] = item.build()
    entries["META-INF/neoforge.mods.toml"] = toml([(mod_id, version)], deps, configs)
    for path, content in (nested or {}).items():
        entries[path] = content
    listed = [path for path in nested or {} if path.startswith("META-INF/jarjar/")]
    if listed:  # FML loads only the nested JARs metadata.json lists; `extra` may replace this listing
        entries["META-INF/jarjar/metadata.json"] = json.dumps({"jars": [{"path": path} for path in listed]})
    entries.update(extra or {})
    return entries


def mixin_class(mod_id, name, handler, *annotations, priority=None, target=ENTITY):
    return ClassFile(f"dev/{mod_id}/mixin/{name}").annotate(handler, "()V", *annotations).mixin_into(target, priority=priority)


def redirect(method="collide", target=CALL, ordinal=None, require=None):
    at = {"@": AT, "value": "INVOKE", "target": target}
    if ordinal is not None:
        at["ordinal"] = ordinal
    annotation = {"@": REDIRECT, "method": [method], "at": at}
    if require is not None:
        annotation["require"] = require
    return annotation


class Temp(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / "local" / "test-temp"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.mods = self.root / "mods"
        self.mods.mkdir()

    def jar(self, name, entries):
        path = self.mods / name
        path.write_bytes(archive(entries))
        return path

    def deps(self, platform=PLATFORM, side="client"):
        return resolve_dependencies(sorted(self.mods.glob("*.jar")), platform, side)

    def statuses(self, rows):
        return {(row["owner"], row["needs"]): row["status"] for row in rows}

    def invoke(self, arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cli.main(arguments)
        return code, stdout.getvalue(), stderr.getvalue()


class Versions(unittest.TestCase):
    def test_maven_order_and_ranges(self):
        self.assertEqual(compare_versions("1.21.1-3.16.4", "1.21-3.4.4"), 1)  # '-' opens a sub-list, as in Maven
        self.assertEqual(compare_versions("1.0-beta", "1.0"), -1)
        self.assertEqual(compare_versions("1.0", "1.0.0"), 0)
        self.assertEqual(compare_versions("0.8.13+mc1.21.1", "0.8.14-beta.3+mc1.21.1"), -1)
        self.assertFalse(in_range("21.1.265", "[21.1.266,)"))
        self.assertFalse(in_range("0.8.13+mc1.21.1", "[0.8.14-beta.3+mc1.21.1]"))
        self.assertTrue(in_range("2.0.6", "[2.0.0,3.0.0)"))
        self.assertFalse(in_range("1.21.1-3.16.4", "(,1.21-3.4.4]"))
        self.assertTrue(in_range("0.1", "5.0"))  # a bare version is a soft requirement in Maven and FML
        self.assertIsNone(in_range("${file.jarVersion}", "[1,)"))


class Dependencies(Temp):
    def test_required_mod_not_installed_is_missing(self):
        self.jar("alpha_options_api.jar", mod("alpha_options_api", deps=[{"modId": "beta_options", "type": "required"}]))
        rows = self.deps()
        self.assertEqual(self.statuses(rows), {("alpha_options_api", "beta_options"): "missing"})
        self.assertEqual(rows[0]["jar"], "alpha_options_api.jar")  # historical inventory key

    def test_incompatible_any_and_with_reason_and_range(self):
        self.jar("epsilon.jar", mod("epsilon", "2.0.6", deps=[{"modId": "lightmod", "type": "incompatible"}]))
        self.jar("lightmod.jar", mod("lightmod", "0.1.3"))
        self.jar("shaders.jar", mod("shaders", "1.8.14", deps=[{"modId": "fastrender", "type": "incompatible", "versionRange": "[0.0.1,)",
                                                          "reason": "Shaders and Fastrender cannot be used together."}]))
        self.jar("fastrender.jar", mod("fastrender", "1.0.15+mc1.21.1"))
        rows = {row["owner"]: row for row in self.deps()}
        self.assertEqual((rows["epsilon"]["status"], rows["epsilon"]["installed"]), ("incompatible", "0.1.3"))
        self.assertEqual((rows["shaders"]["status"], rows["shaders"]["reason"]), ("incompatible", "Shaders and Fastrender cannot be used together."))
        self.assertEqual(rows["shaders"]["installed_file"], "fastrender.jar")

    def test_platform_neoforge_outside_range_only_when_the_version_is_known(self):
        self.jar("compat.jar", mod("gamma_light_compat", deps=[{"modId": "neoforge", "type": "required", "versionRange": "[21.1.266,)"},
                                                                     {"modId": "minecraft", "type": "required", "versionRange": "[1.21,1.21.1)"}]))
        rows = self.deps()
        # minecraft [1.21,1.21.1) passes on 1.21.1 through FML's support matrix (it contains 1.21)
        self.assertEqual(self.statuses(rows), {("gamma_light_compat", "neoforge"): "outside_range"})
        self.assertEqual((rows[0]["installed"], rows[0]["installed_file"]), ("21.1.265", "neoforge (instance)"))
        self.assertEqual(self.deps({"loader": "NeoForge", "loader_version": None, "minecraft": None}), [])

    def test_required_version_outside_range(self):
        self.jar("rso.jar", mod("beta_options", deps=[{"modId": "omega", "type": "required", "versionRange": "[0.8.14-beta.3+mc1.21.1]"}]))
        self.jar("omega.jar", mod("omega", "0.8.13+mc1.21.1"))
        self.assertEqual(self.statuses(self.deps()), {("beta_options", "omega"): "outside_range"})

    def test_nested_mod_requiring_a_missing_mod_and_nested_provider(self):
        inner = archive(mod("zeta", "1.3.3", deps=[{"modId": "epsilon", "type": "required", "versionRange": "[2.0.0,3.0.0)"},
                                                          {"modId": "render_lib", "type": "required", "versionRange": "[1.0,)"}]))
        render_lib = archive(mod("render_lib", "1.0.4"))
        path = "META-INF/jarjar/dev.example.zeta.zeta-neoforge-1.21.1-1.3.3.jar"
        self.jar("zeta-bundled-1.21.1-1.3.3.jar", mod("zeta_bundled", nested={path: inner, "META-INF/jarjar/render_lib.jar": render_lib}))
        rows = self.deps()
        self.assertEqual(self.statuses(rows), {("zeta", "epsilon"): "missing"})
        self.assertEqual(rows[0]["owner_file"], f"zeta-bundled-1.21.1-1.3.3.jar!/{path}")

    def test_duplicate_providers_keep_the_highest_version_and_its_declarations(self):
        self.jar("lib-old.jar", mod("lib", "1.0.0", deps=[{"modId": "ghost", "type": "required"}]))
        self.jar("bundle.jar", mod("bundle", nested={"META-INF/jarjar/lib.jar": archive(mod("lib", "2.1.0"))}))
        self.jar("user.jar", mod("user", deps=[{"modId": "lib", "type": "required", "versionRange": "[2.0,)"}]))
        self.assertEqual(self.deps(), [])

    def test_a_nested_jar_the_loader_does_not_load_provides_nothing(self):
        self.jar("merged.jar", mod("merged", nested={"META-INF/jars/lib.jar": archive(mod("lib", "2.0"))}))
        self.jar("user.jar", mod("user", deps=[{"modId": "lib", "type": "required"}]))
        self.assertEqual(self.statuses(self.deps()), {("user", "lib"): "missing"})
        listed = json.dumps({"jars": [{"path": "META-INF/jars/lib.jar"}]})
        self.jar("merged.jar", mod("merged", nested={"META-INF/jars/lib.jar": archive(mod("lib", "2.0"))},
                                   extra={"META-INF/jarjar/metadata.json": listed}))
        self.assertEqual(self.deps(), [])

    def test_discouraged_side_and_legacy_mandatory(self):
        self.jar("a.jar", mod("alpha", deps=[{"modId": "beta", "type": "discouraged"},
                                             {"modId": "serveronly", "type": "required", "side": "SERVER"},
                                             {"modId": "clientonly", "type": "required", "side": "CLIENT"},
                                             {"modId": "legacy", "mandatory": True, "versionRange": "[1,)"}]))
        self.jar("b.jar", mod("beta"))
        self.assertEqual(self.statuses(self.deps()), {("alpha", "clientonly"): "missing", ("alpha", "legacy"): "missing",
                                                      ("alpha", "beta"): "discouraged"})
        self.assertEqual(self.statuses(self.deps(side="server")), {("alpha", "serveronly"): "missing", ("alpha", "legacy"): "missing",
                                                                   ("alpha", "beta"): "discouraged"})

    def test_installed_optional_dependency_outside_range_fails_like_fml(self):
        self.jar("a.jar", mod("alpha", deps=[{"modId": "beta", "type": "optional", "versionRange": "[2,)"},
                                             {"modId": "absent", "type": "optional", "versionRange": "[2,)"}]))
        self.jar("b.jar", mod("beta", "1.5"))
        self.assertEqual(self.statuses(self.deps()), {("alpha", "beta"): "outside_range"})

    def test_inventory_nested_provider_is_no_longer_nested_guess(self):
        (self.root / "instance.json").write_text(json.dumps({"launcher": {"name": "I", "version": "1.21.1",
                                                                          "loaderVersion": {"type": "NeoForge", "version": "21.1.265"}}}))
        self.jar("kappa.jar", mod("kappa", deps=[{"modId": "render_lib", "type": "required"}, {"modId": "scene_lib", "type": "required"}],
                                   nested={"META-INF/jarjar/render_lib-1.0.jar": archive(mod("render_lib", "1.0.4")),
                                           "META-INF/jarjar/scene_lib-1.0.jar": archive(mod("scene_lib", "1.0.0"))},
                                   extra={"META-INF/jarjar/metadata.json": json.dumps({"jars": [{"path": "META-INF/jarjar/render_lib-1.0.jar"},
                                                                                                {"path": "META-INF/jarjar/scene_lib-1.0.jar"}]})}))
        self.jar("broken.jar", mod("needy", deps=[{"modId": "theta_lib", "type": "required"}],
                                   nested={"META-INF/jarjar/theta_lib-1.0.jar": b"not a zip"}))
        rows = inventory.inventory(self.root)["dependency_problems"]
        self.assertEqual({(row["jar"], row["needs"]): row["status"] for row in rows}, {("broken.jar", "theta_lib"): "nested?"})


class FabricAndQuilt(Temp):
    FABRIC = {"loader": "fabric", "loader_version": "0.16.9", "minecraft": "1.21.1"}
    QUILT = {"loader": "quilt", "loader_version": "0.27.0", "minecraft": "1.21.1"}

    def fabric(self, mod_id, **extra):
        return {"fabric.mod.json": json.dumps({"schemaVersion": 1, "id": mod_id, "version": "1.0.0", **extra})}

    def quilt(self, mod_id, **loader):
        return {"quilt.mod.json": json.dumps({"schema_version": 1, "quilt_loader": {"group": "dev.x", "id": mod_id, "version": "1.0.0", **loader}})}

    def test_a_fabric_provides_id_satisfies_a_dependency(self):
        self.jar("a.jar", self.fabric("alpha", depends={"oldname": "*", "other": "*", "absent": "*"}))
        self.jar("b.jar", self.fabric("newname", provides=["oldname"]))
        self.jar("c.jar", self.quilt("third", provides=[{"id": "other", "version": "2.0.0"}]))
        self.assertEqual(self.statuses(self.deps(self.FABRIC)), {("alpha", "absent"): "missing"})

    def test_quilt_depends_are_resolved(self):
        self.jar("q.jar", self.quilt("quilted", depends=[
            "present", {"id": "group:namespaced", "versions": ">=1.0.0"}, {"id": "soft", "optional": True},
            {"id": "gone", "versions": "*", "reason": "needs it"}, "quilt_loader", "minecraft"],
            breaks=[{"id": "present"}, {"id": "ranged", "versions": "<1.0.0"}]))
        self.jar("p.jar", self.fabric("present"))
        self.jar("n.jar", self.quilt("namespaced"))
        self.jar("r.jar", self.fabric("ranged"))
        self.assertEqual(self.statuses(self.deps(self.QUILT)), {("quilted", "gone"): "missing", ("quilted", "present"): "incompatible"})


    def test_a_multi_loader_jar_counts_its_fabric_block_on_fabric_only(self):
        both = mod("common") | self.fabric("common", provides=["alias"], depends={"fabric_only_dep": "*"})
        self.jar("common.jar", both)
        self.jar("a.jar", self.fabric("alpha", depends={"common": "*", "alias": "*"}))
        self.assertEqual(self.statuses(self.deps(self.FABRIC)), {("common", "fabric_only_dep"): "missing"})
        self.assertEqual(self.statuses(self.deps({"loader": "neoforge", "minecraft": "1.21.1"})), {})
        jar = inventory.inspect_jar(self.mods / "common.jar")
        self.assertEqual([m["mod_id"] for m in jar["mods"]], ["common"])
        self.assertEqual(jar["fabric"]["provides"], [{"mod_id": "alias", "version": "1.0.0"}])

class Mixins(Temp):
    def pair(self, a_kwargs=None, b_kwargs=None, a=None, b=None):
        a = a or redirect()
        b = b or redirect(method="collide(Lnet/minecraft/world/phys/Vec3;)Lnet/minecraft/world/phys/Vec3;")
        self.jar("lithium.jar", mod("lithium", mixins=[mixin_class("lithium", "entity/collisions/movement/EntityMixin", "postponeGetEntities", a)],
                                    **({"default_require": 1} | (a_kwargs or {}))))
        self.jar("optimizer.jar", mod("optimizer", mixins=[mixin_class("optimizer", "EntityCollideMixin",
                                                                            "opt$entityCollisions", b)],
                               **({"default_require": 1} | (b_kwargs or {}))))
        return mixin_conflicts(sorted(self.mods.glob("*.jar")))["conflicts"]

    def test_redirect_conflict_with_default_require_crashes(self):
        rows = self.pair()
        self.assertEqual([(row["kind"], row["severity"], row["guarded"], row["loser"]) for row in rows],
                         [("redirect-conflict", "crash", False, "either")])
        row = rows[0]
        self.assertEqual((row["target_class"], row["method"]), (ENTITY, "collide(Lnet/minecraft/world/phys/Vec3;)Lnet/minecraft/world/phys/Vec3;"))
        self.assertEqual(row["at"], "INVOKE " + CALL)
        self.assertEqual({row["a"]["mod_id"], row["b"]["mod_id"]}, {"lithium", "optimizer"})
        self.assertEqual(row["a"]["require"], 1)

    def test_require_zero_is_skipped_and_owner_less_target_matches(self):
        target = "getEntityCollisions(Lnet/minecraft/world/entity/Entity;Lnet/minecraft/world/phys/AABB;)Ljava/util/List;"
        rows = self.pair({"default_require": 0}, {"default_require": 0}, b=redirect(target=target))
        self.assertEqual([(row["kind"], row["severity"]) for row in rows], [("redirect-conflict", "skipped")])

    def test_lower_priority_loses(self):
        loses = mixin_class("lithium", "EntityMixin", "low", redirect(require=1), priority=900)
        wins = mixin_class("optimizer", "EntityCollideMixin", "high", redirect(require=0), priority=1100)
        self.jar("a.jar", mod("lithium", mixins=[loses]))
        self.jar("b.jar", mod("optimizer", mixins=[wins]))
        row = mixin_conflicts(sorted(self.mods.glob("*.jar")))["conflicts"][0]
        self.assertEqual((row["severity"], row["b"]["mod_id"], row["loser"]), ("crash", "lithium", "b"))

    def test_plugin_marks_the_row_guarded_and_lithium_rule_is_named(self):
        rows = self.pair({"plugin": "dev.lithium.Plugin"})
        self.assertEqual([(row["severity"], row["guarded"]) for row in rows], [("crash?", True)])
        self.assertIn("mixin.entity.collisions.movement=false in config/lithium.properties", rows[0]["hint"])

    def test_different_ordinals_do_not_collide(self):
        self.assertEqual(self.pair(a=redirect(ordinal=0), b=redirect(ordinal=1)), [])
        self.assertEqual(len(self.pair(a=redirect(ordinal=1), b=redirect())), 1)  # no ordinal = every call, including 1

    def test_same_mod_twice_is_not_a_conflict(self):
        self.jar("a.jar", mod("lithium", default_require=1, mixins=[mixin_class("lithium", "One", "one", redirect()),
                                                                     mixin_class("lithium", "Two", "two", redirect())]))
        self.assertEqual(mixin_conflicts(sorted(self.mods.glob("*.jar")))["conflicts"], [])

    def test_wrap_operation_and_redirect_chain(self):
        wrap = {"@": WRAP, "method": ["collide"], "at": [{"@": AT, "value": "INVOKE", "target": CALL}]}
        self.assertEqual(self.pair(b=wrap), [])

    def test_overwrite_against_overwrite_and_injector(self):
        over = ClassFile("dev/omega/mixin/EntityMixin").annotate("collide", "(Lnet/minecraft/world/phys/Vec3;)Lnet/minecraft/world/phys/Vec3;",
                                                                   {"@": OVERWRITE}).mixin_into(ENTITY)
        other = ClassFile("dev/other/mixin/EntityMixin").annotate("collide", "(Lnet/minecraft/world/phys/Vec3;)Lnet/minecraft/world/phys/Vec3;",
                                                                   {"@": OVERWRITE}).mixin_into(ENTITY)
        inject = mixin_class("injector", "EntityMixin", "onCollide", {"@": INJECT, "method": ["collide"], "require": 1,
                                                                      "at": [{"@": AT, "value": "INVOKE", "target": CALL}]})
        head = mixin_class("header", "EntityMixin", "onHead", {"@": INJECT, "method": ["collide"], "at": [{"@": AT, "value": "HEAD"}]})
        later = mixin_class("later", "EntityMixin", "onLater", {"@": INJECT, "method": ["collide"], "require": 1,
                                                                "at": [{"@": AT, "value": "INVOKE", "target": CALL}]}, priority=1500)
        self.jar("omega.jar", mod("omega", mixins=[over]))
        self.jar("other.jar", mod("other", mixins=[other]))
        self.jar("injector.jar", mod("injector", mixins=[inject]))
        self.jar("header.jar", mod("header", mixins=[head]))
        self.jar("later.jar", mod("later", mixins=[later]))
        rows = {(row["kind"], row["a"]["mod_id"], row["b"]["mod_id"]): row["severity"]
                for row in mixin_conflicts(sorted(self.mods.glob("*.jar")))["conflicts"]}
        # equal priority: Mixin refuses the injector in the merged method (InvalidInjectionException); a higher priority
        # injector is allowed and has to find its point in the replacement body; HEAD always passes
        self.assertEqual(rows, {("overwrite-conflict", "omega", "other"): "skipped",
                                ("overwrite-shadowed", "omega", "injector"): "crash",
                                ("overwrite-shadowed", "other", "injector"): "crash",
                                ("overwrite-shadowed", "omega", "later"): "crash?",
                                ("overwrite-shadowed", "other", "later"): "crash?"})

    def test_parent_config_supplies_priority_and_default_require(self):
        parent = json.dumps({"package": "dev.base.mixin", "mixinPriority": 1100, "injectors": {"defaultRequire": 1}, "mixins": []})
        self.jar("base.jar", mod("base", extra={"base.mixins.json": parent,
                                                "META-INF/neoforge.mods.toml": toml([("base", "1")], configs=["base.mixins.json"])}))
        child = mixin_class("child", "M", "redirectSize", redirect())
        self.jar("child.jar", mod("child", extra={"child.mixins.json": json.dumps({"parent": "base.mixins.json", "package": "dev.child.mixin",
                                                                                   "mixins": ["M"]}),
                                                  child.name + ".class": child.build(),
                                                  "META-INF/neoforge.mods.toml": toml([("child", "1")], configs=["child.mixins.json"])}))
        self.jar("other.jar", mod("other", mixins=[mixin_class("other", "M", "getSize", redirect())]))
        row = mixin_conflicts(sorted(self.mods.glob("*.jar")))["conflicts"][0]
        self.assertEqual((row["a"]["mod_id"], row["a"]["priority"], row["a"]["require"]), ("child", 1100, 1))
        self.assertEqual((row["b"]["mod_id"], row["loser"], row["severity"]), ("other", "b", "skipped"))

    def test_last_launch_confirms_an_injector_refused_in_a_merged_method(self):
        over = ClassFile("dev/spawnfix/mixin/entity_spawn/MixinSpawnState").annotate("canSpawnForCategory", "()Z", {"@": OVERWRITE}) \
            .mixin_into("net/minecraft/world/level/NaturalSpawner$SpawnState")
        self.jar("spawnfix.jar", mod("spawnfix", mixins=[over], plugin="dev.spawnfix.Plugin"))
        value = {"@": "Lcom/llamalad7/mixinextras/injector/ModifyExpressionValue;", "method": ["canSpawnForCategory"],
                 "at": [{"@": AT, "value": "INVOKE", "target": "Lnet/minecraft/world/entity/MobCategory;getMaxInstancesPerChunk()I"}]}
        self.jar("ec.jar", mod("lunar_core", mixins=[mixin_class("lunar_core", "SpawnStateMixin",
                                                                                "applyLunarSpawnCapMultiplier", value,
                                                                                target="net/minecraft/world/level/NaturalSpawner$SpawnState")]))
        rows = mixin_conflicts(sorted(self.mods.glob("*.jar")))["conflicts"]
        self.assertEqual([(row["kind"], row["severity"]) for row in rows], [("overwrite-shadowed", "crash?")])
        from mcforge.preflight import classify
        last = classify(LOG_MERGED)
        self.assertEqual(last["conflicts"][0]["merged_by"], "dev.spawnfix.mixin.entity_spawn.MixinSpawnState")
        self.assertEqual(last["conflicts"][0]["loser_mod"], "lunar_core")
        row = mixin_conflicts(sorted(self.mods.glob("*.jar")), last=last)["conflicts"][0]
        self.assertEqual((row["severity"], row["confirmed"], row["b"]["mod_id"]), ("crash", True, "lunar_core"))

    def test_constant_conflict_is_reported_not_blocking(self):
        def modify(value):
            return {"@": MODIFY_CONSTANT, "method": ["tick"], "constant": [{"@": CONSTANT, "doubleValue": value}]}
        self.jar("a.jar", mod("alpha", mixins=[mixin_class("alpha", "M", "a", modify(0.0625))]))
        self.jar("b.jar", mod("beta", mixins=[mixin_class("beta", "M", "b", modify(0.0625))]))
        self.jar("c.jar", mod("gamma", mixins=[mixin_class("gamma", "M", "c", modify(0.5))]))
        rows = mixin_conflicts(sorted(self.mods.glob("*.jar")))["conflicts"]
        self.assertEqual([(row["kind"], row["severity"], {row["a"]["mod_id"], row["b"]["mod_id"]}) for row in rows],
                         [("constant-conflict", "skipped?", {"alpha", "beta"})])

    def test_last_launch_confirms_a_guarded_conflict(self):
        self.pair({"plugin": "dev.lithium.Plugin"})
        last = {"kind": "mixin_injection", "conflicts": [{"loser_mod": "optimizer", "winner_mod": "lithium",
                                                          "handler": "opt$entityCollisions"}]}
        row = mixin_conflicts(sorted(self.mods.glob("*.jar")), last=last)["conflicts"][0]
        self.assertEqual((row["severity"], row["confirmed"], row[row["loser"]]["mod_id"]), ("crash", True, "optimizer"))

    def config_jar(self, name, mod_id, mixins, refmap=None, plugin=None):
        package = f"dev.{mod_id}.mixin"
        prefix = package.replace(".", "/") + "/"
        data = {"required": True, "package": package, "mixins": [item.name[len(prefix):].replace("/", ".") for item in mixins]}
        extra = {}
        if refmap is not None:
            data["refmap"] = f"{mod_id}-refmap.json"
            extra[data["refmap"]] = json.dumps(refmap)
        if plugin:
            data["plugin"] = plugin
        extra[f"{mod_id}.mixins.json"] = json.dumps(data)
        extra.update({item.name + ".class": item.build() for item in mixins})
        extra["META-INF/neoforge.mods.toml"] = toml([(mod_id, "1.0")], configs=[f"{mod_id}.mixins.json"])
        return self.jar(name, extra)

    def problems(self, platform_loader=None):
        from mcforge.preflight import _platform, config_problems, scan
        scanned = scan(sorted(self.mods.glob("*.jar")))
        scanned.mark(platform_loader or _platform(None, scanned.archives)["loader"])
        return {(row["kind"], row["mod_id"]): row["severity"] for row in config_problems(scanned)}

    def test_fabric_intermediary_refmap_in_a_neoforge_jar_is_a_crash(self):
        accessor = mixin_class("port", "PoseStackMixin", "getPose", {"@": INJECT, "method": ["pushPose"], "at": [{"@": AT, "value": "HEAD"}]})
        broken = {"mappings": {"dev/port/mixin/PoseStackMixin": {"pushPose": "Lnet/minecraft/class_4587;method_22903()V"}},
                  "data": {"named:intermediary": {}}}
        self.config_jar("port.jar", "port", [accessor], refmap=broken)
        self.assertEqual(self.problems(), {("refmap-intermediary", "port"): "crash"})
        self.assertEqual(self.problems("fabric"), {})  # intermediary names are right on Fabric
        code, output, _ = self.invoke(["preflight", "--mods-dir", str(self.mods), "--no-links"])
        self.assertEqual(code, 1, output)
        self.assertIn("CRASH    refmap-intermediary: port [port.jar] port.mixins.json uses refmap port-refmap.json with 1/1 "
                      "Fabric intermediary names", output)
        # the environment key alone is not evidence: working NeoForge builds carry it with Mojang names
        (self.mods / "port.jar").unlink()
        self.config_jar("port.jar", "port", [accessor], refmap={"mappings": {"dev/port/mixin/PoseStackMixin": {"pushPose": "pushPose()V"}},
                                                                "data": {"named:intermediary": {}}})
        self.assertEqual(self.problems(), {})

    def test_an_addon_whose_every_mixin_targets_an_absent_mod_is_skipped(self):
        base = "io/example/base/Thing"
        self.config_jar("addon.jar", "addon", [mixin_class("addon", "ThingMixin", "tweak", redirect(), target=base)])
        self.config_jar("compat.jar", "compat", [mixin_class("compat", "ThingMixin", "tweak", redirect(), target=base),
                                                 mixin_class("compat", "EntityMixin", "tweak", redirect())])
        self.assertEqual(self.problems(), {("target-missing", "addon"): "skipped"})  # compat: one absent target among others
        self.jar("base.jar", {base + ".class": ClassFile(base).build(), "META-INF/neoforge.mods.toml": toml([("base", "1.0")])})
        self.assertEqual(self.problems(), {})

    def test_a_hook_in_the_crash_path_is_a_warning(self):
        hook = mixin_class("exit", "MinecraftCrashMixin", "instantExit", {"@": INJECT, "method": ["crash"], "at": [{"@": AT, "value": "HEAD"}]},
                           target="net/minecraft/client/Minecraft")
        self.config_jar("exit.jar", "exit", [hook])
        self.assertEqual(self.problems(), {("crash-handler-hook", "exit"): "warn"})
        code, output, _ = self.invoke(["preflight", "--mods-dir", str(self.mods), "--no-links"])
        self.assertEqual(code, 0, output)
        self.assertIn("WARN crash-handler-hook: 1 rows", output)
        self.assertIn("preflight: 1 risk rows, nothing predicted to stop the launch", output)

    def test_unreadable_config_and_class_are_counted(self):
        self.jar("a.jar", mod("alpha", extra={"alpha.mixins.json": "{not json", "META-INF/neoforge.mods.toml":
                                              toml([("alpha", "1")], configs=["alpha.mixins.json", "absent.mixins.json"])}))
        self.jar("b.jar", mod("beta", extra={"beta.mixins.json": json.dumps({"package": "dev.beta", "mixins": ["Gone", "Bad"]}),
                                             "dev/beta/Bad.class": b"\xca\xfe\xba\xbe\x00\x00\x00\x41\x00\x09",
                                             "META-INF/neoforge.mods.toml": toml([("beta", "1")], configs=["beta.mixins.json"])}))
        result = mixin_conflicts(sorted(self.mods.glob("*.jar")))
        self.assertEqual((result["conflicts"], result["read_errors"]), ([], 3))


LOG_INJECTION = """[13:18:31] [main/INFO]: ModLauncher running: args [--version, 1.21.1, --gameDir, C:/games/inst]
[13:18:40] [main/WARN]: Error loading class: dev/other/Thing (java.lang.ClassNotFoundException: dev.other.Thing)
[13:18:42] [main/ERROR]: The specified mixin 'dev.example.mixins.MissingMixin' was not found
org.spongepowered.asm.mixin.transformer.throwables.InvalidMixinException: The specified mixin 'dev.example.mixins.MissingMixin' was not found
Caused by: java.lang.ClassNotFoundException: The specified mixin 'dev.example.mixins.MissingMixin' was not found
[02Dec2026 13:18:44.931] [main/WARN] [mixin/]: @Redirect conflict. Skipping optimizer.mixins.json:EntityCollideMixin from mod optimizer->@Redirect::opt$entityCollisions(Lnet/minecraft/world/level/Level;Lnet/minecraft/world/entity/Entity;Lnet/minecraft/world/phys/AABB;)Ljava/util/List; with priority 1000, already redirected by lithium.mixins.json:entity.collisions.movement.EntityMixin from mod lithium->@Redirect::postponeGetEntities(Lnet/minecraft/world/level/Level;Lnet/minecraft/world/entity/Entity;Lnet/minecraft/world/phys/AABB;)Ljava/util/List; with priority 1000
[02Dec2026 13:18:45.576] [main/WARN] [mixin/]: @Redirect conflict. Skipping optimizer.mixins.json:EntityCollideMixin from mod optimizer->@Redirect::opt$entityCollisions(Lnet/minecraft/world/level/Level;Lnet/minecraft/world/entity/Entity;Lnet/minecraft/world/phys/AABB;)Ljava/util/List; with priority 1000, already redirected by lithium.mixins.json:entity.collisions.movement.EntityMixin from mod lithium->@Redirect::postponeGetEntities(Lnet/minecraft/world/level/Level;Lnet/minecraft/world/entity/Entity;Lnet/minecraft/world/phys/AABB;)Ljava/util/List; with priority 1000
[02Dec2026 13:18:45.589] [main/INFO] [STDERR/]: [java.lang.Throwable:printStackTrace:673]: Caused by: org.spongepowered.asm.mixin.transformer.throwables.MixinTransformerError: An unexpected critical error was encountered
[02Dec2026 13:18:45.592] [main/INFO] [STDERR/]: [java.lang.Throwable:lockedPrintStackTrace:696]: Caused by: org.spongepowered.asm.mixin.injection.throwables.InjectionError: Critical injection failure: Redirector opt$entityCollisions(Lnet/minecraft/world/level/Level;Lnet/minecraft/world/entity/Entity;Lnet/minecraft/world/phys/AABB;)Ljava/util/List; in optimizer.mixins.json:EntityCollideMixin from mod optimizer failed injection check, (0/1) succeeded. Scanned 0 target(s). No refMap loaded.
[02Dec2026 13:18:45.593] [main/INFO] [STDERR/]: [java.lang.Throwable:lockedPrintStackTrace:696]: \tat MC-BOOTSTRAP/org.spongepowered.mixin@0.16.4+mixin.0.8.7/org.spongepowered.asm.mixin.transformer.MixinApplicatorStandard.apply(MixinApplicatorStandard.java:246)
"""

REPORT_MOD_LOADING = """---- Minecraft Crash Report ----
// Don't do that.

Time: 2026-12-02 13:17:00
Description: Mod loading failures have occurred; consult the issue messages for more details

net.neoforged.neoforge.logging.CrashReportExtender$ModLoadingCrashException: Mod loading has failed


A detailed walkthrough of the error, its code path and all known details is as follows:
---------------------------------------------------------------------------------------

-- Mod loading issue for: alpha_options_api --
Details:
\tMod file: /C:/games/inst/mods/alpha_options_api-neoforge-1.0.10-1.21.1.jar
\tFailure message: Mod alpha_options_api requires beta_options any
\t\tCurrently, beta_options is not installed
\t\t
\tMod version: 1.0.10
\tException message: <No associated exception found>

-- Mod loading issue for: shaders --
Details:
\tMod file: /C:/games/inst/mods/shaders-neoforge-1.8.14-beta.1+mc1.21.1.jar
\tFailure message: Mod shaders is incompatible with fastrender 0.0.1 or above
\t\tCurrently, fastrender is 1.0.15+mc1.21.1
\t\tThe reason is: Shaders and Fastrender cannot be used together.
\tMod version: 1.8.14-beta.1+mc1.21.1

-- System Details --
Details:
\tMinecraft Version: 1.21.1
\tJava Version: 21.0.13.1, Eclipse Adoptium
"""

LOG_MERGED = """[02Dec2026 15:27:37.682] [Render thread/WARN] [mixin/]: @Redirect conflict. Skipping unloadmod.mixins.json:ChunkMapSlowUnload from mod unloadmod->@Redirect::getSize(Ljava/util/Queue;)I with priority 1000, already redirected by chunkopt-scheduling.mixins.json:general_overheads.MixinThreadedAnvilChunkStorage from mod chunkopt_scheduling->@Redirect::redirectUnloadSize(Ljava/util/Queue;)I with priority 1100
[02Dec2026 15:28:46.010] [Server thread/FATAL] [mixin/]: Mixin apply for mod lunar_core failed lunar_core.mixins.json:NaturalSpawner$SpawnStateMixin from mod lunar_core -> net.minecraft.world.level.NaturalSpawner$SpawnState: org.spongepowered.asm.mixin.injection.throwables.InvalidInjectionException @At("INVOKE") on net/minecraft/world/level/NaturalSpawner$SpawnState::applyLunarSpawnCapMultiplier with priority 1000 cannot inject into net/minecraft/world/level/NaturalSpawner$SpawnState::canSpawnForCategory(Lnet/minecraft/world/entity/MobCategory;Lnet/minecraft/world/level/ChunkPos;)Z merged by dev.spawnfix.mixin.entity_spawn.MixinSpawnState with priority 1000
Caused by: org.spongepowered.asm.mixin.throwables.MixinApplyError: Mixin [lunar_core.mixins.json:NaturalSpawner$SpawnStateMixin from mod lunar_core] from phase [DEFAULT] in config [lunar_core.mixins.json] FAILED during APPLY
"""

LOG_DISCONNECT = """[02Dec2026 15:40:25.520] [Netty Server IO #2/ERROR] [net.minecraft.network.PacketEncoder/]: Error sending packet clientbound/minecraft:custom_payload
io.netty.handler.codec.EncoderException: Failed to encode packet 'clientbound/minecraft:custom_payload'
\tat TRANSFORMER/minecraft@1.21.1/net.minecraft.network.codec.IdDispatchCodec.encode(IdDispatchCodec.java:55) ~[client-1.21.1-srg.jar:?]
\tat MC-BOOTSTRAP/io.netty.codec@4.1.97.Final/io.netty.handler.codec.MessageToByteEncoder.write(MessageToByteEncoder.java:107) ~[netty-codec.jar:?]
Caused by: java.lang.RuntimeException: Failed encoding custom payload fabric:accepted_attachments_v1: java.lang.UnsupportedOperationException
\tat TRANSFORMER/minecraft@1.21.1/net.minecraft.network.protocol.common.custom.CustomPacketPayload$1.writeCap(CustomPacketPayload.java:42) ~[client-1.21.1-srg.jar:?]
\t... 34 more
Caused by: java.lang.UnsupportedOperationException
\tat TRANSFORMER/fabric_port_networking@4.3.0+4f690eb619/dev.example.fabricport.networking.NeoNetworkRegistrar.lambda$static$0(NeoNetworkRegistrar.java:27) ~[fabric-port-networking.jar:?]
\tat TRANSFORMER/minecraft@1.21.1/net.minecraft.network.codec.StreamCodec$1.encode(StreamCodec.java:25) ~[client-1.21.1-srg.jar:?]
\t... 34 more
[02Dec2026 15:40:25.566] [Render thread/WARN] [net.minecraft.client.multiplayer.ClientCommonPacketListenerImpl/]: Client disconnected with reason: Internal Exception: io.netty.handler.codec.EncoderException: Failed to encode packet 'clientbound/minecraft:custom_payload'
[02Dec2026 15:40:25.575] [Server thread/INFO] [net.minecraft.server.network.ServerCommonPacketListenerImpl/]: Stopping singleplayer server as player logged out
"""

LOG_LINK = """[12:00:00] [main/INFO]: ModLauncher running
[12:00:05] [Render thread/ERROR]: Unreported exception thrown!
java.lang.NoSuchMethodError: 'void dev.api.Api.run(int)'
\tat TRANSFORMER/minecraft@1.21.1/net.minecraft.client.Minecraft.tick(Minecraft.java:1)
\tat TRANSFORMER/usermod@1.0/dev.user.UserThing.go(UserThing.java:10)
"""


class LastLaunch(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.game = Path(self.temp.name)

    def write(self, relative, text, age):
        path = self.game / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
        return path

    def test_newer_log_with_injection_failure_marks_the_old_report_stale(self):
        self.write("crash-reports/crash-2026-12-02_13.17.00-fml.txt", REPORT_MOD_LOADING, 300)
        self.write("logs/latest.log", LOG_INJECTION, 10)
        result = last_launch(self.game)
        self.assertEqual((result["kind"], result["source_file"]), ("mixin_injection", "logs/latest.log"))
        self.assertEqual(result["conflicts"], [{"loser_mod": "optimizer", "winner_mod": "lithium",
                                                "handler": "opt$entityCollisions",
                                                "loser_mixin": "optimizer.mixins.json:EntityCollideMixin",
                                                "winner_mixin": "lithium.mixins.json:entity.collisions.movement.EntityMixin",
                                                "winner_handler": "postponeGetEntities",
                                                "target": "(Lnet/minecraft/world/level/Level;Lnet/minecraft/world/entity/Entity;"
                                                          "Lnet/minecraft/world/phys/AABB;)Ljava/util/List;"}])
        self.assertEqual(result["stale_reports"], ["crash-2026-12-02_13.17.00-fml.txt"])
        self.assertTrue(1 <= len(result["lines"]) <= 8 and all(len(line) <= 400 for line in result["lines"]))
        self.assertTrue(result["lines"][0].startswith("@Redirect conflict."))  # log prefix removed, duplicate dropped

    def test_newest_mod_loading_report_and_same_launch_report_is_not_stale(self):
        self.write("logs/latest.log", "[13:16:59] [main/INFO]: loading\n", 3)
        self.write("crash-reports/crash-2026-12-02_13.17.00-fml.txt", REPORT_MOD_LOADING, 5)
        self.write("crash-reports/crash-2026-12-02_12.00.00-fml.txt", REPORT_MOD_LOADING, 3600)
        result = last_launch(self.game)
        self.assertEqual(result["kind"], "mod_loading")
        self.assertEqual(result["source_file"], "crash-reports/crash-2026-12-02_13.17.00-fml.txt")
        self.assertEqual(result["stale_reports"], ["crash-2026-12-02_12.00.00-fml.txt"])
        issues = {issue["mod"]: issue for issue in result["issues"]}
        self.assertEqual(issues["alpha_options_api"]["currently"], "Currently, beta_options is not installed")
        self.assertEqual(issues["shaders"]["reason"], "Shaders and Fastrender cannot be used together.")
        self.assertEqual(result["mods"], ["alpha_options_api", "shaders"])

    def test_one_report_without_a_stat_hides_nothing(self):
        from unittest import mock
        self.write("logs/latest.log", "[13:16:59] [main/INFO]: loading\n", 3)
        self.write("crash-reports/crash-2026-12-02_13.17.00-fml.txt", REPORT_MOD_LOADING, 5)
        self.write("crash-reports/crash-2026-12-02_09.00.00-gone.txt", REPORT_MOD_LOADING, 9000)
        real = Path.stat

        def stat(path, *args, **kwargs):
            if path.name.endswith("-gone.txt"):
                raise FileNotFoundError(path.name)
            return real(path, *args, **kwargs)
        with mock.patch.object(Path, "stat", stat):
            result = last_launch(self.game)
            summaries = inventory._crashes(self.game)
        self.assertEqual((result["kind"], result["source_file"]), ("mod_loading", "crash-reports/crash-2026-12-02_13.17.00-fml.txt"))
        self.assertEqual(summaries[0]["file"], "crash-2026-12-02_13.17.00-fml.txt")

    def test_link_error_names_the_first_mod_frame(self):
        self.write("logs/latest.log", LOG_LINK, 1)
        result = last_launch(self.game)
        self.assertEqual((result["kind"], result["error"], result["frame"], result["frame_mod"]),
                         ("link_error", "NoSuchMethodError", "dev.user.UserThing.go", "usermod"))
        self.assertIn("links --instance", result["next"])

    def test_clean_exit_jvm_crash_and_nothing(self):
        self.assertIsNone(last_launch(self.game))
        self.write("crash-reports/crash-old-client.txt", REPORT_MOD_LOADING, 900)
        self.write("logs/latest.log", LOG_INJECTION + "[13:20:00] [Render thread/INFO]: Stopping!\n", 60)
        result = last_launch(self.game)
        self.assertEqual((result["kind"], result["stale_reports"]), ("clean", ["crash-old-client.txt"]))
        self.write("hs_err_pid1234.log", "#\n# A fatal error has been detected by the Java Runtime Environment:\n#\n"
                                         "# Problematic frame:\n# C  [nvoglv64.dll+0x123]\n", 1)
        result = last_launch(self.game)
        self.assertEqual((result["kind"], result["frame"]), ("jvm_crash", "C  [nvoglv64.dll+0x123]"))

    def test_a_log_without_a_verdict_says_whether_the_game_is_still_open(self):
        self.write("logs/latest.log", "[15:31:14] [Server thread/INFO]: Dispatching unloading event\n", 3600)
        result = last_launch(self.game)
        self.assertEqual(result["kind"], "unknown")
        self.assertNotIn("running", result)
        self.write("logs/debug.log", "[15:35:57] [Worker-ResourceReload-3/DEBUG]: shutdown\n", 5)
        result = last_launch(self.game)
        self.assertEqual((result["kind"], result["running"]), ("unknown", True))
        self.assertIn("may still be open", result["next"])

    def test_a_failed_world_join_is_the_verdict_even_after_a_normal_exit(self):
        from mcforge.preflight import classify
        result = classify(LOG_DISCONNECT)
        self.assertEqual((result["kind"], result["phase"], result["channel"], result["frame_mod"]),
                         ("exception", "world join", "fabric:accepted_attachments_v1", "fabric_port_networking"))
        self.assertEqual(result["mods"], ["fabric_port_networking"])
        self.assertIn("fabric_port_networking is the lead", result["next"])
        self.assertTrue(any("Client disconnected" in line for line in result["lines"]))
        closed = LOG_DISCONNECT + "[02Dec2026 15:42:00.000] [Render thread/INFO] [net.minecraft.client.Minecraft/]: Stopping!\n"
        self.assertEqual(classify(closed)["phase"], "world join")
        rejoined = (LOG_DISCONNECT + "[02Dec2026 15:41:00.000] [Server thread/INFO] [net.minecraft.server.players.PlayerList/]: "
                    "Dev[local:E:1] logged in with entity id 7 at (0.5, 64.0, 0.5)\n" + closed.splitlines(keepends=True)[-1])
        self.assertEqual(classify(rejoined)["kind"], "clean")
        self.write("logs/latest.log", LOG_DISCONNECT, 3600)
        result = last_launch(self.game)
        self.assertEqual((result["kind"], result["phase"]), ("exception", "world join"))
        self.assertIn("world join failed", result["next"])

    def test_inventory_reports_last_launch_and_stale_crashes(self):
        (self.game / "mods").mkdir()
        self.write("crash-reports/crash-2026-12-02_13.17.00-fml.txt", REPORT_MOD_LOADING, 300)
        self.write("logs/latest.log", LOG_INJECTION, 10)
        result = inventory.inventory(self.game)
        self.assertEqual(result["last_launch"]["kind"], "mixin_injection")
        self.assertEqual([crash.get("stale") for crash in result["crashes"]], [True])


class Command(Temp):
    def test_preflight_exit_codes_and_json(self):
        self.jar("a.jar", mod("alpha", deps=[{"modId": "ghost", "type": "required"}]))
        code, output, _ = self.invoke(["preflight", "--mods-dir", str(self.mods), "--no-links"])
        self.assertEqual(code, 1)
        self.assertIn("MISSING", output)
        self.assertIn("alpha requires ghost any; not installed", output)
        (self.mods / "a.jar").unlink()
        self.jar("a.jar", mod("alpha", deps=[{"modId": "beta", "type": "required"}]))
        self.jar("b.jar", mod("beta"))
        code, output, _ = self.invoke(["preflight", "--mods-dir", str(self.mods)])
        self.assertEqual(code, 0, output)
        self.assertIn("links:", output)
        code, output, _ = self.invoke(["preflight", "--mods-dir", str(self.mods), "--json"])
        data = json.loads(output)
        self.assertEqual((code, data["dependencies"], data["blocking"], data["platform"]["loader"]), (0, [], False, "neoforge"))
        self.assertIn("links", data)

    def class_jar(self, name, mod_id, classes, extra=None):
        entries = {item.name + ".class": item.build() for item in classes}
        entries["META-INF/neoforge.mods.toml"] = toml([(mod_id, "1.0")])
        entries.update(extra or {})
        return self.jar(name, entries)

    def test_failed_last_launch_blocks_until_a_later_clean_exit(self):
        self.jar("b.jar", mod("beta"))
        (self.root / "logs").mkdir()
        log = self.root / "logs" / "latest.log"
        log.write_text(LOG_INJECTION, encoding="utf-8")
        code, output, _ = self.invoke(["preflight", "--instance", str(self.root), "--no-links"])
        self.assertEqual(code, 1, output)
        self.assertTrue(output.startswith("last launch: MIXIN_INJECTION: optimizer lost opt$entityCollisions to lithium"), output)
        self.assertIn("preflight: BLOCKING: 1 rows (1 last launch), 0 risk rows", output)
        log.write_text(LOG_INJECTION + "[13:20:00] [Render thread/INFO]: Stopping!\n", encoding="utf-8")
        code, output, _ = self.invoke(["preflight", "--instance", str(self.root), "--no-links"])
        self.assertEqual(code, 0, output)
        self.assertIn("\npreflight: clean; ", output)
        self.assertIn("preflight", cli.capabilities()["commands"])

    def test_a_failure_logged_before_mods_changed_is_stale_risk(self):
        self.jar("b.jar", mod("beta"))
        (self.root / "logs").mkdir()
        log = self.root / "logs" / "latest.log"
        log.write_text(LOG_INJECTION, encoding="utf-8")
        hour_ago = time.time() - 3600
        os.utime(log, (hour_ago, hour_ago))
        for path in (self.mods / "b.jar", self.mods):
            os.utime(path, (hour_ago - 60, hour_ago - 60))
        code, output, _ = self.invoke(["preflight", "--instance", str(self.root), "--no-links"])
        self.assertEqual(code, 1, output)  # mods/ unchanged since the failing log: still blocking
        self.jar("c.jar", mod("gamma"))  # a JAR added after the failure
        code, output, _ = self.invoke(["preflight", "--instance", str(self.root), "--no-links"])
        self.assertEqual(code, 0, output)
        self.assertIn("note: mods/ changed after this failure; launch again to confirm it is gone", output)
        self.assertIn("preflight: 1 risk rows, nothing predicted to stop the launch", output)
        data = json.loads(self.invoke(["preflight", "--instance", str(self.root), "--no-links", "--json"])[1])
        self.assertEqual((data["blocking"], data["risk"], data["last_launch"]["mods_changed_since"]), (False, 1, True))

    def test_an_unreadable_jar_is_a_named_risk_row_not_clean(self):
        self.jar("good.jar", mod("beta"))
        (self.mods / "broken.jar").write_bytes(b"this is not a zip archive")
        self.jar("outer.jar", mod("outer", nested={"META-INF/jarjar/inner.jar": b"neither is this"}))
        code, output, _ = self.invoke(["preflight", "--mods-dir", str(self.mods), "--no-links"])
        self.assertEqual(code, 0, output)
        self.assertNotIn("preflight: clean", output)
        self.assertIn("unreadable: 2 JARs not checked", output)
        self.assertIn("broken.jar", output)
        self.assertIn("outer.jar!/META-INF/jarjar/inner.jar", output)
        self.assertIn("preflight: 2 risk rows, nothing predicted to stop the launch", output)
        data = json.loads(self.invoke(["preflight", "--mods-dir", str(self.mods), "--no-links", "--json"])[1])
        self.assertEqual((data["blocking"], data["risk"]), (False, 2))
        self.assertEqual(sorted(row["file"] for row in data["unreadable"]), ["broken.jar", "outer.jar!/META-INF/jarjar/inner.jar"])
        self.assertTrue(all(row["error"] for row in data["unreadable"]))

    def test_a_jar_changed_seconds_after_the_failure_makes_it_stale(self):
        self.jar("b.jar", mod("beta"))
        (self.root / "logs").mkdir()
        log = self.root / "logs" / "latest.log"
        log.write_text(LOG_INJECTION, encoding="utf-8")
        hour_ago = time.time() - 3600
        os.utime(log, (hour_ago, hour_ago))
        for path in (self.mods / "b.jar", self.mods):
            os.utime(path, (hour_ago - 60, hour_ago - 60))
        self.assertEqual(self.invoke(["preflight", "--instance", str(self.root), "--no-links"])[0], 1)
        os.utime(self.mods / "b.jar", (hour_ago + 5, hour_ago + 5))  # replaced five seconds after the crash
        code, output, _ = self.invoke(["preflight", "--instance", str(self.root), "--no-links"])
        self.assertEqual(code, 0, output)
        self.assertIn("note: mods/ changed after this failure", output)

    def test_names_outside_the_console_encoding_do_not_crash_the_summary(self):
        self.jar("b.jar", mod("beta"))
        (self.mods / "m\u00f6d-\u4e2d.jar").write_bytes(b"not a zip")
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
        with contextlib.redirect_stdout(stream):
            code = cli.main(["preflight", "--mods-dir", str(self.mods), "--no-links"])
            stream.flush()
        self.assertEqual(code, 0, raw.getvalue())
        self.assertIn(b"unreadable: 1 JARs not checked", raw.getvalue())

    def test_link_rows_are_risk_until_the_last_launch_names_them(self):
        self.class_jar("api.jar", "api", [ClassFile("com/example/api/Api").method("run", "(J)V")])
        self.class_jar("user.jar", "user", [ClassFile("com/example/user/User").call("com/example/api/Api", "run", "(I)V")])
        code, output, _ = self.invoke(["preflight", "--mods-dir", str(self.mods)])
        self.assertEqual(code, 0, output)
        self.assertIn("links: 1 risk rows (each fails only when its code runs)", output)
        self.assertIn("preflight: 1 risk rows, nothing predicted to stop the launch", output)
        data = json.loads(self.invoke(["preflight", "--mods-dir", str(self.mods), "--json"])[1])
        self.assertEqual((data["blocking"], data["risk"]), (False, 1))
        (self.root / "logs").mkdir()
        (self.root / "logs" / "latest.log").write_text(
            "[12:00:00] [Render thread/ERROR]: Unreported exception thrown!\n"
            "java.lang.NoSuchMethodError: 'void com.example.api.Api.run(int)'\n"
            "\tat TRANSFORMER/user@1.0/com.example.user.User.go(User.java:1)\n", encoding="utf-8")
        code, output, _ = self.invoke(["preflight", "--instance", str(self.root), "--json"])
        data = json.loads(output)
        self.assertEqual((code, data["blocking"], data["blocking_count"], data["risk"]), (1, True, 2, 0))
        self.assertTrue(data["links"]["problems"][0]["confirmed"])
        code, output, _ = self.invoke(["preflight", "--instance", str(self.root)])
        self.assertIn("links: 1 blocking, 0 risk rows", output)
        self.assertIn("[named by the last launch]", output)
        # The same log, but mods/ changed after it: no confirmation, nothing blocks.
        hour_ago = time.time() - 3600
        os.utime(self.root / "logs" / "latest.log", (hour_ago, hour_ago))
        code, output, _ = self.invoke(["preflight", "--instance", str(self.root), "--json"])
        data = json.loads(output)
        self.assertEqual((code, data["blocking"], data["risk"]), (0, False, 2))
        self.assertNotIn("confirmed", data["links"]["problems"][0])

    def test_each_blocking_kind_exits_one(self):
        too_new = ClassFile("com/example/fresh/Fresh").build()
        too_new = too_new[:6] + (69).to_bytes(2, "big") + too_new[8:]
        lib = archive({"org/lib/Base.class": ClassFile("org/lib/Base").build()})
        cases = {
            "dependency": lambda: self.jar("a.jar", mod("alpha", deps=[{"modId": "ghost", "type": "required"}])),
            "mixin crash": lambda: (self.jar("x.jar", mod("lithium", mixins=[mixin_class("lithium", "M", "a", redirect(require=1))])),
                                    self.jar("y.jar", mod("other", mixins=[mixin_class("other", "M", "b", redirect())]))),
            "java too new": lambda: self.class_jar("fresh.jar", "fresh", [], {"com/example/fresh/Fresh.class": too_new}),
            "class not loaded": lambda: (self.class_jar("merged.jar", "merged", [], {"META-INF/jars/lib.jar": lib}),
                                         self.class_jar("tips.jar", "tips", [ClassFile("com/example/tips/Listener", "org/lib/Base")])),
        }
        for name, build in cases.items():
            with self.subTest(name):
                for path in self.mods.glob("*.jar"):
                    path.unlink()
                build()
                code, output, _ = self.invoke(["preflight", "--mods-dir", str(self.mods)])
                self.assertEqual(code, 1, output)
                self.assertIn("\npreflight: BLOCKING: 1 rows", output)

    def test_risk_rows_are_capped_unless_all(self):
        user = ClassFile("com/example/user/User")
        for number in range(7):
            user.call("com/example/api/Api", f"gone{number}", "(" + "Ljava/lang/String;" * 12 + ")V")
        self.class_jar("api.jar", "api", [ClassFile("com/example/api/Api").method("run", "()V")])
        self.class_jar("user.jar", "user", [user])
        code, output, _ = self.invoke(["preflight", "--mods-dir", str(self.mods)])
        lines = output.splitlines()
        self.assertEqual(code, 0, output)
        self.assertIn("  MISSING: 7 risk rows", lines)
        sample = [line for line in lines if line.startswith("    MISSING")]
        self.assertEqual(len(sample), 5)
        self.assertTrue(all(len(line) <= 204 and line.endswith("...") for line in sample), sample)
        self.assertIn("    (+2 more: --all)", lines)
        code, output, _ = self.invoke(["preflight", "--mods-dir", str(self.mods), "--all"])
        self.assertEqual(len([line for line in output.splitlines() if line.startswith("  MISSING ")]), 7)
        self.assertNotIn("more: --all", output)
        data = json.loads(self.invoke(["preflight", "--mods-dir", str(self.mods), "--json"])[1])
        self.assertEqual((len(data["links"]["problems"]), data["risk"]), (7, 7))


class Routing(unittest.TestCase):
    def test_launch_failures_route_to_preflight(self):
        for request in ("my game crashes on startup", "game crashes after adding mods", "Mod loading has failed",
                        "mixin conflict between two mods", "Critical injection failure when I launch"):
            with self.subTest(request=request):
                result = plan(request)
                self.assertFalse(result["mod_needed"])
                steps = [step for step in result["steps"] if step.get("route")]
                self.assertEqual([step["route"] for step in steps], ["launch failure"])
                self.assertTrue(steps[0]["commands"][0].startswith("preflight --instance"))

    def test_a_new_mod_request_is_not_hijacked(self):
        for request in ("make a mod that fixes the mixin conflict", "create a new neoforge mod that reports missing dependencies"):
            with self.subTest(request=request):
                result = plan(request)
                self.assertTrue(result["mod_needed"])
                self.assertNotIn("launch failure", [step.get("route") for step in result["steps"]])


if __name__ == "__main__":
    unittest.main()
