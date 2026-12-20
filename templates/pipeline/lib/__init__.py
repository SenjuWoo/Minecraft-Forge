"""Pipeline machinery (scaffolded by the Minecraft Forge toolkit). Yours to edit.

Several mobs can share this lib: pipeline.json "mob" is the first one (package mob/, or mobs/<name>/ with layout
"mobs"), the others live in mobs/<name>/ and are discovered from their rig.py by lib/paths.py. build_assets.py runs each selected mob in its own process with PIPELINE_MOB=<name>;
here that mob's package is installed as `mob` before any generator imports it.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

_PIPE = Path(__file__).resolve().parent.parent
if "mob" not in sys.modules and (_PIPE / "pipeline.json").is_file():
    _CONFIG = json.loads((_PIPE / "pipeline.json").read_text(encoding="utf-8"))
    # layout "mobs" (lib/paths.py): the first mob lives in mobs/<name>/ too, so it is aliased like the others
    _ALL_IN_MOBS = _CONFIG.get("layout") == "mobs" or (
        _CONFIG.get("layout") != "primary" and (_PIPE / "mobs" / _CONFIG["mob"] / "rig.py").is_file()
        and not (_PIPE / "mob" / "rig.py").is_file())
    _MOB = os.environ.get("PIPELINE_MOB") or (_CONFIG["mob"] if _ALL_IN_MOBS else None)
    if _MOB and (_MOB != _CONFIG["mob"] or _ALL_IN_MOBS):
        sys.modules["mob"] = importlib.import_module(f"mobs.{_MOB}")
