"""1.7.0: builds share the user's Gradle cache by default, and NeoForge jars no longer carry the datagen cache file."""
from __future__ import annotations

import unittest

from tests.test_v100 import Temp


class DatagenCacheExcluded(Temp):
    def test_neoforge_projects_exclude_the_datagen_cache_from_the_jar(self):
        for target_id in ("neoforge-1.21.1", "neoforge-26.3"):
            with self.subTest(target_id=target_id):
                text = (self.make(target_id) / "build.gradle").read_text(encoding="utf-8")
                # resource patterns are relative to the source dir: this one matches src/generated/resources/.cache/*
                self.assertIn('exclude(".cache/**")', text)
                self.assertNotIn('exclude("src/generated/**/.cache")', text)


if __name__ == "__main__":
    unittest.main()
