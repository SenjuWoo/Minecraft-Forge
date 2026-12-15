"""Bundled data stays exact: no JSON object names a key twice, and the version facts keep every release.

A release-bump string replace once renamed the Minecraft 1.15.1 facts key to 1.15.2: the file then held two
"1.15.2" objects, json.load kept the older one and 1.15.1 vanished. The guard below would have stopped it.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_hygiene", ROOT / "scripts" / "check_hygiene.py")
check_hygiene = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_hygiene)


class DataIntegrity(unittest.TestCase):
    def test_bundled_json_has_no_duplicate_keys(self):
        files = sorted((ROOT / "mcforge" / "data").glob("*.json")) + sorted((ROOT / "vendor").glob("*.json"))
        files += [ROOT / "uabs-companion.json"]
        self.assertTrue(files)
        for path in files:
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8-sig")
                json.loads(text, object_pairs_hook=check_hygiene._no_duplicates)

    def test_duplicate_key_is_reported_by_the_hygiene_scan(self):
        self.assertIn("'1.15.2'", check_hygiene.duplicate_json_key('{"1.15.2": 1, "1.15.2": 2}'))
        self.assertIsNone(check_hygiene.duplicate_json_key('{"1.15.1": 1, "1.15.2": 2}'))
        self.assertIsNone(check_hygiene.duplicate_json_key("not json"))

    def test_version_facts_keep_both_patch_releases(self):
        from mcforge import resources
        self.assertTrue(resources.facts("1.15.1")["exact"])
        self.assertEqual(resources.facts("1.15.1")["released"], "2019-12-16")
        self.assertEqual(resources.facts("1.15.2")["released"], "2020-01-17")


class PublicIdentity(unittest.TestCase):
    def test_identity_guard_flags_hashed_names_only(self):
        self.assertEqual(check_hygiene.identity_leaks("Made by SenjuWoo for NeoForge."), [])
        leaked = check_hygiene.identity_leaks("see the Ai " + "Docu" + "mentation folder")   # split: this file is scanned too
        self.assertEqual(len(leaked), 1)


if __name__ == "__main__":
    unittest.main()
