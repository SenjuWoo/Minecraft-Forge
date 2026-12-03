"""The explicit portable-product allowlist shared by packaging and local install.

Only runtime code, guides, tests, templates and pinned vendor bytes are
included. Private ledgers, local reports, caches and release archives never are.
"""

from __future__ import annotations

from pathlib import Path

from .workbench import LOAD_TEST, TESTING_FILES

PRODUCT_NAMES = (
    "Minecraft-Forge.ps1",
    "README.md",
    "AGENTS.md",
    "LICENSE",
    "THIRD-PARTY.md",
    "CREDITS.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SECURITY.md",
    "uabs-companion.json",
)

# Templates the commands copy: the devshots driver and scene script and the voxel example spec.
EXTRA_TEMPLATES = ("templates/devshots/DevShots.java", "templates/devshots/DevScenes.java", "templates/voxel/example.json")

PRODUCT_GLOBS = {
    "assets": ("*.svg", "*.png"),
    "mcforge": ("*.py", "*.json"),
    "docs": ("*.md",),
    "skills": ("*.md",),
    "vendor": ("*.json", "*.zip", "*.txt"),
    "tests": ("*.py",),
    "scripts": ("*.py",),
}


def product_files(root: Path) -> list[Path]:
    """Return the exact portable payload, failing on a missing required file."""
    files = [root / name for name in PRODUCT_NAMES]
    files.extend(root / "templates/testing" / name for name in TESTING_FILES)
    files.append(root / LOAD_TEST)
    files.extend(root / name for name in EXTRA_TEMPLATES)
    from .kit import template_files as kit_templates
    from .pipeline import template_files as pipeline_templates
    files.extend(root / name for name in kit_templates() + pipeline_templates())
    for directory, patterns in PRODUCT_GLOBS.items():
        for pattern in patterns:
            files.extend((root / directory).rglob(pattern))
    unique = sorted(set(files))
    missing = [path.relative_to(root).as_posix() for path in unique if not path.is_file()]
    if missing:
        raise ValueError("Portable product is missing required files: " + ", ".join(missing))
    return unique
