"""Procedural sound effects: numpy-only building blocks and a renderer for mob/sfx.py.

    python -I build_assets.py sfx                 # render every recipe into audio/export/sfx/<event>_<n>.wav
    python -I build_assets.py sfx hurt death      # only these events
    python -I build_assets.py audio export        # level, trim and encode the staged set into the mod

A mob needs hurt, death, ambient, attack and step sounds before audio-check passes. Synthesis gives a complete,
correctly formatted set on day one, with no GPU and no network; a generator (AssetForge, ComfyUI) or recorded takes
then replace single events one at a time (drop the staged WAVs of that event, stage the new takes, export again).
Start a slow generator in the background at the beginning of a mob and give it a no-takes timeout of about ten
minutes before falling back to these recipes.

Pieces (each returns a mono float array at SR):
  wet_grain(rng, dur, f0, f1, q)    noise through a resonant band-pass that sweeps f0 -> f1: squelch, suction, smack
  bubble(rng, f0, rise, dur)        a sine chirp rising as the bubble closes
  modal_hit(rng, partials, bright)  inharmonic decaying partials plus a click: shell, bone, metal, wood
  thump(rng, f0, dur)               a pitched-down body hit: footfalls, landings, heavy blows
  whoosh(rng, dur, f0, f1)          band-passed noise swelling and sweeping: swings, lunges, wings
  growl(rng, dur, f0)               a rough voiced tone (pulse train with jitter through a vowel band): creature voice
  place(buf, sig, at)               mix a piece into a buffer at a time in seconds

mob/sfx.py holds RECIPES: event stem -> function(rng) -> array, and VARIANTS (takes per event, default 2). Each
variant gets its own seed, so takes differ (audio --validate fails on variants that are copies). Machine checks
only: report the set as unheard until a person has listened.
"""
from __future__ import annotations

import importlib
import math
import wave

import numpy as np

from . import paths

SR = 44100
STAGING = paths.PIPE / "audio" / "export" / "sfx"


def _t(sec):
    return np.arange(int(sec * SR)) / SR


def bandpass(x, f, q):
    """RBJ biquad band-pass, constant 0 dB peak gain; f may be an array (a per-sample sweep)."""
    f = np.broadcast_to(np.asarray(f, float), x.shape)
    w = 2 * np.pi * np.clip(f, 20, SR * 0.45) / SR
    alpha = np.sin(w) / (2 * q)
    a0 = 1 + alpha
    b0, a1, a2 = alpha / a0, -2 * np.cos(w) / a0, (1 - alpha) / a0
    y = np.zeros_like(x)
    x1 = x2 = y1 = y2 = 0.0
    for i in range(len(x)):          # a recursive filter: one pass, coefficients precomputed
        yi = b0[i] * (x[i] - x2) - a1[i] * y1 - a2[i] * y2
        x2, x1, y2, y1 = x1, x[i], y1, yi
        y[i] = yi
    return y


def lowpass(x, f):
    """One-pole low-pass."""
    a = math.exp(-2 * math.pi * f / SR)
    y = np.zeros_like(x)
    acc = 0.0
    for i in range(len(x)):
        acc = (1 - a) * x[i] + a * acc
        y[i] = acc
    return y


def highpass(x, f):
    return x - lowpass(x, f)


def env(n, attack, decay):
    t = np.arange(n) / SR
    return np.clip(t / max(attack, 1e-4), 0, 1) * np.exp(-np.maximum(t - attack, 0) / max(decay, 1e-4))


def place(buf, sig, at):
    i = int(at * SR)
    n = min(len(sig), len(buf) - i)
    if n > 0 and i >= 0:
        buf[i:i + n] += sig[:n]
    return buf


def wet_grain(rng, dur, f0, f1, q=6.0, amp=1.0):
    n = int(dur * SR)
    return bandpass(rng.standard_normal(n), np.geomspace(f0, f1, n), q) * env(n, dur * 0.12, dur * 0.35) * amp


def bubble(rng, f0, rise=2.2, dur=0.05, amp=0.6):
    t = _t(dur)
    f = f0 * (1 + (rise - 1) * (t / dur) ** 1.5)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * env(len(t), 0.002, dur * 0.35) * amp


SHELL = ((1850, 0.045, 1.0), (2930, 0.03, 0.7), (4310, 0.02, 0.5), (6120, 0.012, 0.35))
BONE = ((620, 0.05, 1.0), (1390, 0.03, 0.6), (2410, 0.018, 0.4))
METAL = ((410, 0.6, 1.0), (1093, 0.4, 0.6), (2046, 0.25, 0.4), (3271, 0.15, 0.25))
WOOD = ((280, 0.06, 1.0), (760, 0.035, 0.5), (1520, 0.02, 0.3))


def modal_hit(rng, partials=SHELL, bright=1.0, dur=None, amp=1.0):
    """(frequency Hz, decay s, amplitude) partials, detuned per take, plus a short noise click."""
    dur = dur or min(1.5, max(d for _, d, _ in partials) * 5)
    t = _t(dur)
    out = np.zeros_like(t)
    for f, d, a in partials:
        f = f * bright * (1 + rng.uniform(-0.04, 0.04))
        out += a * np.sin(2 * np.pi * f * t + rng.uniform(0, 2 * np.pi)) * np.exp(-t / d)
    click = highpass(rng.standard_normal(len(t)), 2500) * np.exp(-t / 0.002) * 0.6
    return (out + click) * amp


def thump(rng, f0=90.0, dur=0.18, amp=1.0):
    t = _t(dur)
    f = f0 * (1 + 1.5 * np.exp(-t * 40)) * (1 + rng.uniform(-0.05, 0.05))
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * env(len(t), 0.002, dur * 0.25)
    dirt = lowpass(rng.standard_normal(len(t)), 1200) * env(len(t), 0.001, 0.02) * 0.5
    return (body + dirt) * amp


def whoosh(rng, dur=0.35, f0=500.0, f1=2200.0, q=1.4, amp=1.0):
    n = int(dur * SR)
    shape = np.sin(np.linspace(0, np.pi, n)) ** 2
    return bandpass(rng.standard_normal(n), np.geomspace(f0, f1, n), q) * shape * amp


def growl(rng, dur=0.6, f0=95.0, vowel=650.0, rough=0.08, amp=1.0):
    t = _t(dur)
    jitter = 1 + rough * lowpass(rng.standard_normal(len(t)), 30) * 8
    f = f0 * jitter * (1 + 0.1 * np.sin(2 * np.pi * 3.1 * t))
    phase = np.cumsum(f) / SR
    pulse = (phase % 1.0 < 0.18).astype(float) - 0.18
    voiced = bandpass(pulse, vowel, 3.0) + 0.5 * bandpass(pulse, vowel * 1.9, 4.0)
    return voiced * env(len(t), 0.04, dur * 0.6) * amp


def silence(sec):
    return np.zeros(int(sec * SR))


def normalise(x, rms_db=-18.0, ceiling_db=-1.0):
    """Remove DC, fade the tail, level by RMS and soft-limit under the ceiling (audio export levels again)."""
    x = np.asarray(x, float) - float(np.mean(x))
    fade = min(len(x) // 10, int(0.01 * SR))
    if fade:
        x[-fade:] *= np.linspace(1, 0, fade)
    rms = math.sqrt(float(np.mean(x ** 2)) + 1e-12)
    x = x * (10 ** (rms_db / 20) / rms)
    lim = 10 ** (ceiling_db / 20)
    return np.tanh(x / lim) * lim if np.abs(x).max() > lim else x


def write_wav(x, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def _recipes():
    module = importlib.import_module("mob.sfx")     # lib/__init__.py points "mob" at mobs/<name>/ for other mobs
    return dict(getattr(module, "RECIPES", {})), int(getattr(module, "VARIANTS", 2))


def seed(name: str, variant: int) -> int:
    return sum(ord(c) * 31 ** i for i, c in enumerate(name)) % 100000 * 10 + variant


def run(args) -> int:
    try:
        recipes, variants = _recipes()
    except ModuleNotFoundError as error:
        print(f"sfx: no recipes ({error.name}); copy the template mob/sfx.py")
        return 1
    wanted = [a for a in (getattr(args, "rest", []) or [])]
    unknown = [w for w in wanted if w not in recipes]
    if unknown:
        print(f"sfx: unknown event(s) {', '.join(unknown)}; recipes: {', '.join(recipes)}")
        return 1
    count = 0
    for name, fn in recipes.items():
        if wanted and name not in wanted:
            continue
        for variant in range(1, variants + 1):
            x = normalise(fn(np.random.default_rng(seed(name, variant))))
            write_wav(x, STAGING / f"{name}_{variant}.wav")
            count += 1
            print(f"  {name}_{variant}.wav {len(x) / SR:.2f}s")
    print(f"sfx: {count} take(s) staged in {STAGING.relative_to(paths.PIPE).as_posix()}; next: build_assets.py audio export")
    return 0


def validate(args) -> int:
    recipes, variants = _recipes()
    errs = []
    for name in recipes:
        takes = [STAGING / f"{name}_{v}.wav" for v in range(1, variants + 1)]
        errs += [f"{t.name}: not staged" for t in takes if not t.is_file()]
    for e in errs:
        print("SFX ERROR:", e)
    print(f"sfx validate: {len(recipes)} recipe(s), {len(errs)} error(s)")
    return 1 if errs else 0
