"""Check the versionless local install, backup and no-overwrite behavior."""
from pathlib import Path
import tempfile
import unittest

from mcforge import install
from mcforge.workbench import ROOT


class InstallTests(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / "local/test-temp"
        base.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "install"

    def test_install_copies_product_and_writes_launcher(self):
        result = install.install_toolkit(self.root)
        self.assertEqual(result["root"], str(self.root.resolve()))
        self.assertTrue((self.root / "mcforge/__init__.py").is_file())
        self.assertTrue((self.root / "docs/ASSETS.md").is_file())
        self.assertTrue((self.root / "vendor/neoforge-1.21.1-mdk.zip").is_file())
        self.assertTrue(install.launcher_path(self.root).is_file())
        # local/ holds at most the private guides of this checkout (never caches, reports or ledgers)
        local = self.root / "local"
        self.assertEqual({path.relative_to(local).parts[0] for path in local.rglob("*")} if local.exists() else set(),
                         {"guides"} if result["guides_synced"] else set())
        self.assertFalse((self.root / "dist").exists())
        self.assertFalse((self.root / "STATE.md").exists())
        self.assertGreater(result["files"], 40)

    def test_existing_install_requires_force_and_keeps_backup(self):
        install.install_toolkit(self.root)
        with self.assertRaises(ValueError):
            install.install_toolkit(self.root)
        result = install.install_toolkit(self.root, force=True)
        self.assertIsNotNone(result["backup"])
        self.assertTrue(Path(result["backup"]).is_dir())
        self.assertTrue((self.root / "mcforge/__init__.py").is_file())

    def test_update_keeps_the_previous_local_folder(self):
        install.install_toolkit(self.root)
        cache = self.root / "local/gradle/marker.txt"
        cache.parent.mkdir(parents=True)
        cache.write_text("cached")
        result = install.install_toolkit(self.root, force=True)
        self.assertEqual(cache.read_text(), "cached")
        self.assertEqual(result["kept"], ["local"])
        self.assertFalse((Path(result["backup"]) / "local").exists())

    def test_changed_private_guides_are_synced_and_the_old_copy_kept(self):
        source, target = Path(self.temp.name) / "src", Path(self.temp.name) / "dst"
        (source / "local/guides").mkdir(parents=True)
        (target / "local/guides").mkdir(parents=True)
        (source / "local/guides/house.md").write_text("new rules\n", encoding="utf-8")
        (source / "local/guides/same.md").write_text("same\n", encoding="utf-8")
        (source / "local/guides/fresh.md").write_text("fresh\n", encoding="utf-8")
        (target / "local/guides/house.md").write_text("old rules\n", encoding="utf-8")
        (target / "local/guides/same.md").write_text("same\n", encoding="utf-8")
        (target / "local/guides/mine.md").write_text("installed only\n", encoding="utf-8")
        written = install.sync_guides(source, target, stamp="20261215-000000")
        self.assertEqual(written, ["fresh.md", "house.md"])
        self.assertEqual((target / "local/guides/house.md").read_text(encoding="utf-8"), "new rules\n")
        self.assertEqual((target / "local/guides/house.md.bak-20261215-000000").read_text(encoding="utf-8"), "old rules\n")
        self.assertEqual((target / "local/guides/mine.md").read_text(encoding="utf-8"), "installed only\n")
        self.assertFalse((target / "local/guides/same.md.bak-20261215-000000").exists())
        self.assertEqual(install.sync_guides(source, target), [])            # nothing differs any more

    def test_a_tree_without_private_guides_changes_nothing(self):
        source, target = Path(self.temp.name) / "zip", Path(self.temp.name) / "dst"
        (source / "mcforge").mkdir(parents=True)
        (target / "local/guides").mkdir(parents=True)
        (target / "local/guides/house.md").write_text("installed\n", encoding="utf-8")
        self.assertEqual(install.sync_guides(source, target), [])
        self.assertEqual([path.name for path in (target / "local/guides").iterdir()], ["house.md"])

    def test_source_root_is_rejected(self):
        with self.assertRaises(ValueError):
            install.install_toolkit(ROOT.resolve())


if __name__ == "__main__":
    unittest.main()
