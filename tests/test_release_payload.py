"""What the agent docs name ships: the package and the install carry every documented toolkit file.

The opt-in MCP bridge was documented in AGENTS.md and the skill while no package or install contained it.
"""
from __future__ import annotations

from pathlib import Path
import unittest

from mcforge.product import documented_files, product_files

ROOT = Path(__file__).resolve().parents[1]


class ReleasePayload(unittest.TestCase):
    def test_every_documented_file_is_in_the_product(self):
        shipped = {path.relative_to(ROOT).as_posix() for path in product_files(ROOT)}
        named = documented_files(ROOT)
        self.assertIn("forge_mcp.py", named)
        self.assertEqual([name for name in named if name not in shipped], [])
        for name in ("forge_mcp.py", "CLAUDE.md", "AGENTS.md", "skills/minecraft-forge/SKILL.md", "uabs-companion.json"):
            self.assertIn(name, shipped)

    def test_ledgers_never_ship(self):
        shipped = {path.relative_to(ROOT).as_posix() for path in product_files(ROOT)}
        for ledger in ("STATE.md", "PLAN.md", "QUALITY.md", "VALIDATION.md", "WORKSPACE_OWNERSHIP.md"):
            self.assertNotIn(ledger, shipped)
        self.assertFalse(any(name.startswith(("local/", "lesson-inbox/", "dist/")) for name in shipped))

    def test_claude_md_is_the_one_line_pointer(self):
        self.assertEqual((ROOT / "CLAUDE.md").read_text(encoding="utf-8"), "@AGENTS.md\n")


if __name__ == "__main__":
    unittest.main()
