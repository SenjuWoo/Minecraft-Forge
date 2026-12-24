"""A scaffolded pipeline filled with one of the finished test creatures (tests/fixtures/pipeline).

The fixtures exist in the repository only. In a package or an install they are absent and the tests that build them skip."""
from pathlib import Path
import unittest

from mcforge import pipeline

FOLDER = Path(__file__).resolve().parent / "fixtures" / "pipeline"


def add_pipeline(project, mob, directory=None, *, example, add=False) -> dict:
    source = FOLDER / example
    if not FOLDER.is_dir():
        raise unittest.SkipTest("the test creatures are not part of the package")
    files = sorted(path for path in source.iterdir() if path.is_file())
    result = pipeline.add_pipeline(project, mob, directory, add=add)
    target = Path(result["pipeline"])
    home = target / "mobs" / mob if add else target / "mob"
    for path in files:
        (home if add or path.name != "palette.json" else target).joinpath(path.name).write_bytes(path.read_bytes())
    return result
