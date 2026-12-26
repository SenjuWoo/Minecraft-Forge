"""The sound events of this mob (lib/soundtools.py turns them into sounds.json, subtitles and
gen/<Mob>Sounds.java).

EVENTS are live: each is in the Java class and needs its OGG files in the end (`sounds --validate` fails on one
without; until then it is silent). List an event here as soon as code names it. PLANNED holds the ones no code names
yet: listed in the report, never an error, never in sounds.json or the Java class.

event id -> (subtitle, file stem or glob under assets/<mod>/sounds/, options)
  options: {"stream": True} for music and other long files; {"volume": 0.8}; {"pitch": 1.0};
           {"attenuation_distance": 24}.
Variants are files that share a stem: step_1.ogg, step_2.ogg ... The game picks one at random.
A pattern "other_mob/step_*" uses another mob's files (a shared bank: same effects, {"pitch": 1.15} for a smaller
body); only the voice needs its own takes.

Practice that held up:
- Positional sounds are mono OGG Vorbis; stereo plays at full volume everywhere. A music disc that should fade
  with distance is mono too.
- One event per spoken line when the subtitle must match the words; grouped events for interchangeable cues.
- Level by measurement, not by ear in an editor: trim silence, cap each take at its event's length, level short
  sounds by RMS (loudness normalisation needs seconds of signal), then limit peaks. Check the whole set with
  `minecraft-forge audio-check PROJECT`; report it as unheard until a person has listened.
- Generate into a staging folder and copy finished files into the mod: a running job must never change mod
  sources mid-verify.
"""

PLANNED = {}

EVENTS = {
    # "ambient": ("Sentinel hums", "ambient_*", {}),
    # "hurt": ("Sentinel grunts", "hurt_*", {}),
    # "death": ("Sentinel falls", "death", {}),
    # "step": ("Footsteps", "step_*", {"volume": 0.6}),
}

# `audio export` cuts per sound, keyed by the stem without its _N suffix: onset (start at the hit, not the take's
# head), max_s (length cap with a fade), split (every onset of a multi-hit take becomes <stem>_1.._n).
CUTS = {
    # "step": {"onset": True, "max_s": 0.4, "split": True},
    # "hurt": {"onset": True, "max_s": 0.8},
}

# Sounds meant to be much quieter than the set (`audio --validate` fails a file 10 dB under the median otherwise).
QUIET: set = set()
