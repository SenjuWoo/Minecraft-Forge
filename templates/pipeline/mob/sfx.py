"""Synthesised sound effects of this mob (lib/sfxsynth.py renders them: `build_assets.py sfx`, then `audio export`).

A complete, correctly formatted first set so audio-check passes from day one; replace single events with generated
or recorded takes as they arrive. Each recipe gets a seeded rng per variant, so takes differ. Shape the pieces to
the body: a heavy stone mob wants low thumps and bone or wood hits; a wet creature wet grains and bubbles; a
metal one METAL partials. Event stems match mob/sounds.py EVENTS file globs (hurt_* -> hurt_1, hurt_2).
"""
from lib.sfxsynth import (BONE, SHELL, WOOD, bubble, growl, modal_hit, place, silence, thump, wet_grain,  # noqa: F401
                          whoosh)

VARIANTS = 2


def ambient(rng):
    buf = silence(1.4)
    place(buf, growl(rng, 0.9, f0=rng.uniform(80, 110), vowel=rng.uniform(500, 700), amp=0.7), 0.1)
    return buf


def hurt(rng):
    buf = silence(0.5)
    place(buf, modal_hit(rng, BONE, bright=rng.uniform(0.9, 1.1), amp=0.7), 0.0)
    place(buf, growl(rng, 0.35, f0=rng.uniform(130, 160), vowel=800, rough=0.15), 0.02)
    return buf


def death(rng):
    buf = silence(1.4)
    place(buf, growl(rng, 0.9, f0=rng.uniform(110, 130), vowel=600, rough=0.12), 0.0)
    for k, at in enumerate((0.75, 0.95)):
        place(buf, thump(rng, f0=70 + 10 * k, dur=0.25, amp=0.9 / (k + 1)), at)
    return buf


def attack(rng):
    buf = silence(0.5)
    place(buf, whoosh(rng, 0.3, f0=rng.uniform(400, 600), f1=rng.uniform(1800, 2600), amp=0.8), 0.0)
    place(buf, modal_hit(rng, WOOD, amp=0.5), 0.27)
    return buf


def step(rng):
    buf = silence(0.25)
    place(buf, thump(rng, f0=rng.uniform(80, 110), dur=0.15), 0.0)
    return buf


RECIPES = {"ambient": ambient, "hurt": hurt, "death": death, "attack": attack, "step": step}
