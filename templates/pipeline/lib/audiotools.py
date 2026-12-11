"""Audio post-processing: a staged sound set -> the mod, and a validator for what the mod ships.

Generators (AssetForge, ComfyUI, synthesis) write into a staging folder that is never inside the mod
(default asset-pipeline/audio/export; a running job must not change mod sources while verify runs). Then

    python -I build_assets.py audio export [STAGING]     # write the processed set into assets/<mod>/sounds/<mob>/
    python -I build_assets.py audio --validate           # check what the mod ships

The class of a staged file is its first folder (voice/, sfx/, music/; anything else counts as sfx). Each class is
processed by mob/sounds.py AUDIO (defaults below): a 35 Hz high-pass (generated takes carry sub-audible rumble that
eats the level), silence trimmed at both ends, RMS levelling (short sounds cannot be loudness-normalised), a soft
limiter under -1 dBFS, mono OGG Vorbis (stereo plays without distance attenuation; a jukebox disc too). Files land
flat in sounds/<mob>/ under their own stem; only files whose bytes changed are written.

Per sound (mob/sounds.py CUTS, keyed by the stem without its _N variant suffix): `onset` starts the file 10 ms before
the first 10 ms window within 30 dB of the peak (generated takes run 2 s with the hit anywhere: a head trim kept the
silence and the level landed at -41 dB), `max_s` cuts it there with a 100 ms fade, `split` cuts every onset of a
multi-hit take into <stem>_1.._n, always numbered (three clean step variants from two takes). A staged variant
(step_2) is cut by its family's rule without split; two takes that would write one name fail the export. Example:
CUTS = {"step": {"onset": True, "max_s": 0.4, "split": True}, "hurt": {"onset": True, "max_s": 0.8}}

The validator fails on a file that is silent, clips, is shorter than 50 ms or is not mono Vorbis, and on variants
of one sound (step_1, step_2 ...) that are copies (correlation above 0.98). Generators have returned the same take
for every variant of a batch; one run per variant index with its own seed avoids it. It also fails a file whose
loudness (the louder half of its 10 ms windows) sits more than 10 dB under the set's median (QUIET in mob/sounds.py
lists deliberate exceptions, e.g. a whisper).

Needs ffmpeg on PATH (decode, filters, Vorbis). Machine checks only: report the set as unheard until a person has
listened.
"""
from __future__ import annotations

import re
import shutil
import subprocess

import numpy as np

from . import paths

SR = 44100
FOLDER = paths.SOUNDS / paths.MOB
STAGING = paths.PIPE / "audio" / "export"
DEFAULTS = {
    "voice": {"highpass": 35, "trim_db": -50, "rms_db": -24.0, "gain_db": (-14.0, 15.0), "ceiling_db": -1.0},
    "sfx": {"highpass": 35, "trim_db": -50, "rms_db": -22.0, "gain_db": (-14.0, 15.0), "ceiling_db": -1.0},
    "music": {"highpass": 0, "trim_db": None, "rms_db": None, "gain_db": (0.0, 0.0), "ceiling_db": -1.0},
}
EXTENSIONS = (".ogg", ".wav", ".flac", ".mp3")
VARIANT = re.compile(r"(.+?)_v?\d+$")


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise SystemExit("audio: ffmpeg is not on PATH (needed to decode, filter and encode)")
    return exe


def classes() -> dict:
    from mob import sounds as MS
    custom = getattr(MS, "AUDIO", {})
    return {name: DEFAULTS.get(name, DEFAULTS["sfx"]) | dict(custom.get(name, {})) for name in set(DEFAULTS) | set(custom)}


def decode(path, highpass: float = 0) -> np.ndarray:
    args = [_ffmpeg(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR)]
    if highpass:
        args += ["-af", f"highpass=f={highpass}"]
    raw = subprocess.run(args + ["-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).astype(np.float64)


def encode(x: np.ndarray, quality: int = 5) -> bytes:
    pcm = (np.clip(x, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    done = subprocess.run([_ffmpeg(), "-v", "error", "-f", "s16le", "-ar", str(SR), "-ac", "1", "-i", "-",
                           "-fflags", "+bitexact", "-flags:a", "+bitexact", "-map_metadata", "-1",
                           "-c:a", "libvorbis", "-q:a", str(quality), "-f", "ogg", "-"], input=pcm, capture_output=True)
    if done.returncode:
        raise RuntimeError("ffmpeg could not encode Vorbis: " + done.stderr.decode(errors="replace")[-300:])
    return done.stdout


def trim(x: np.ndarray, db: float, keep_s: float = 0.01) -> np.ndarray:
    if not len(x):
        return x
    loud = np.flatnonzero(np.abs(x) > 10 ** (db / 20))
    if not len(loud):
        return x
    pad = int(keep_s * SR)
    return x[max(0, loud[0] - pad): loud[-1] + pad + 1]


def level(x: np.ndarray, rms_db: float | None, gain_db=(-14.0, 15.0), ceiling_db: float = -1.0) -> np.ndarray:
    """Gain to one RMS level (clamped), then a soft-knee limiter under the ceiling so raised transients never clip."""
    y = x
    if rms_db is not None and len(x):
        rms = float(np.sqrt(np.mean(x ** 2))) or 1e-9
        y = x * 10 ** (float(np.clip(rms_db - 20 * np.log10(rms), *gain_db)) / 20)
    ceiling = 10 ** (ceiling_db / 20)
    knee = 0.6 * ceiling
    a = np.abs(y)
    over = a > knee
    a[over] = knee + (ceiling - knee) * np.tanh((a[over] - knee) / (ceiling - knee))
    return np.sign(y) * a


WINDOW = int(0.01 * SR)


def _windows_db(x: np.ndarray) -> np.ndarray:
    n = len(x) // WINDOW
    if not n:
        return np.array([20 * np.log10(float(np.sqrt(np.mean(x ** 2))) or 1e-9)]) if len(x) else np.array([-120.0])
    w = x[:n * WINDOW].reshape(n, WINDOW)
    return 20 * np.log10(np.sqrt((w ** 2).mean(1)) + 1e-9)


def onsets(x: np.ndarray, below_peak_db: float = 30.0, min_gap_s: float = 0.15) -> list[int]:
    """Sample index of each onset: a 10 ms window within below_peak_db of the loudest window that follows a quieter
    one, at least min_gap_s after the previous onset."""
    db = _windows_db(x)
    gate = db.max() - below_peak_db
    out, last = [], -10 ** 9
    for i, value in enumerate(db):
        if value >= gate and (i == 0 or db[i - 1] < gate) and (i - last) * WINDOW >= min_gap_s * SR:
            out.append(i * WINDOW)
            last = i
    return out


def cut(x: np.ndarray, start: int, max_s: float | None) -> np.ndarray:
    """From 10 ms before start; at most max_s long with a 100 ms fade at the cut."""
    y = x[max(0, start - WINDOW):]
    if max_s and len(y) > int(max_s * SR):
        y = y[:int(max_s * SR)].copy()
        fade = min(len(y), int(0.1 * SR))
        y[-fade:] *= np.linspace(1.0, 0.0, fade)
    return y


def cuts_for(stem: str) -> dict:
    """The CUTS rule of a staged take: its own stem's, else its base stem's (step_2 -> step) without split, so a staged
    variant is cut like its family but never split into names its siblings already use."""
    from mob import sounds as MS
    table = getattr(MS, "CUTS", {})
    if stem in table:
        return dict(table[stem])
    m = VARIANT.match(stem)
    rule = dict(table.get(m.group(1), {})) if m else {}
    rule.pop("split", None)
    return rule


def pieces(x: np.ndarray, rule: dict) -> list[np.ndarray]:
    """The take after its CUTS rule: one array, or one per onset with split."""
    if not rule:
        return [x]
    found = onsets(x) if (rule.get("onset") or rule.get("split")) and len(x) else []
    if rule.get("split") and found:
        return [cut(x[:found[i + 1]] if i + 1 < len(found) else x, at, rule.get("max_s")) for i, at in enumerate(found)]
    return [cut(x, found[0] if found else WINDOW, rule.get("max_s"))]


def process(path, options: dict, rule: dict | None = None) -> list[bytes]:
    x = decode(path, options.get("highpass") or 0)
    if options.get("trim_db") is not None and not (rule or {}).get("onset") and not (rule or {}).get("split"):
        x = trim(x, options["trim_db"])
    gain = tuple(options.get("gain_db", (0.0, 0.0)))
    return [encode(level(trim(y, options["trim_db"]) if options.get("trim_db") is not None else y, options.get("rms_db"), gain,
                         options.get("ceiling_db", -1.0)))
            for y in pieces(x, rule or {})]


def export(staging) -> int:
    staging = (paths.PIPE / staging).resolve() if staging else STAGING
    if not staging.is_dir():
        print(f"audio: no staging folder {staging}")
        return 2
    if FOLDER.resolve() == staging or staging in FOLDER.resolve().parents or FOLDER.resolve() in staging.parents:
        print("audio: the staging folder must be outside the mod")
        return 2
    opts = classes()
    sources = [p for p in sorted(staging.rglob("*")) if p.suffix.lower() in EXTENSIONS]
    seen, written, outputs, pending = {}, 0, {}, []
    for src in sources:
        kind = src.relative_to(staging).parts[0] if len(src.relative_to(staging).parts) > 1 else "sfx"
        if src.stem in seen:
            print(f"audio: {src.stem} is staged twice ({seen[src.stem]} and {src}); stems must be unique")
            return 1
        seen[src.stem] = src
        rule = cuts_for(src.stem)
        datas = process(src, opts.get(kind, opts["sfx"]), rule)
        # a split take is always numbered (<stem>_1.._n), however many hits this take has
        names = [f"{src.stem}_{i}" for i in range(1, len(datas) + 1)] if rule.get("split") else [src.stem]
        clash = [n for n in names if n in outputs]
        if clash:
            print(f"audio: {src} would write {clash[0]}.ogg, which {outputs[clash[0]]} also writes; rename one take (nothing was written)")
            return 1
        outputs.update({n: src for n in names})
        pending += list(zip(names, datas))
    for name, data in pending:                   # nothing is written until every name is known to be unique
        out = FOLDER / f"{name}.ogg"
        if not out.exists() or out.read_bytes() != data:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            written += 1
    print(f"audio export: {len(sources)} file(s) processed, {written} written into {FOLDER}")
    return 0


def channels(path) -> int | None:
    head = path.read_bytes()[:4096]
    at = head.find(b"\x01vorbis")
    return head[at + 11] if at >= 0 and len(head) > at + 11 else None


def copies(files) -> list[str]:
    groups: dict[str, list] = {}
    for f in files:
        m = VARIANT.match(f.stem)
        if m:
            groups.setdefault(m.group(1), []).append(f)
    out = []
    for stem, group in sorted(groups.items()):
        if len(group) < 2:
            continue
        xs = [decode(f) for f in group]
        worst, pair = 0.0, None
        for i in range(len(xs)):
            for j in range(i + 1, len(xs)):
                n = min(len(xs[i]), len(xs[j]))
                a, b = xs[i][:n], xs[j][:n]
                if n and a.std() > 0 and b.std() > 0:
                    c = float(np.corrcoef(a, b)[0, 1])
                    if c > worst:
                        worst, pair = c, (group[i].name, group[j].name)
        if worst > 0.98:
            out.append(f"{stem}: variants {pair[0]} and {pair[1]} are copies (correlation {worst:.3f}); regenerate one with its own seed")
    return out


def validate(args) -> int:
    files = sorted(FOLDER.glob("*.ogg")) if FOLDER.is_dir() else []
    errs = []
    loudness = {}
    for f in files:
        if channels(f) != 1:
            errs.append(f"{f.name}: not mono Vorbis (channels {channels(f)})")
            continue
        x = decode(f)
        if len(x) < 0.05 * SR:
            errs.append(f"{f.name}: {len(x) / SR:.3f} s (under 50 ms)")
        elif np.max(np.abs(x)) < 0.05:
            errs.append(f"{f.name}: silent (peak {np.max(np.abs(x)):.3f})")
        elif np.mean(np.abs(x) > 0.999) > 0.001:
            errs.append(f"{f.name}: clips")
        else:
            db = np.sort(_windows_db(x))
            loudness[f] = float(db[len(db) // 2:].mean())
    if len(loudness) >= 3:
        from mob import sounds as MS
        quiet_ok = set(getattr(MS, "QUIET", ()))
        median = float(np.median(list(loudness.values())))
        for f, value in sorted(loudness.items()):
            base = VARIANT.match(f.stem)
            if value < median - 10 and f.stem not in quiet_ok and not (base and base.group(1) in quiet_ok):
                errs.append(f"{f.name}: {value:.1f} dB, more than 10 dB under the set's median {median:.1f} dB "
                            "(onset-trim it with CUTS, or list it in mob/sounds.py QUIET if it is meant to be quiet)")
    errs += copies(files)
    for e in errs[:60]:
        print("AUDIO ERROR:", e)
    print(f"audio validate: {len(files)} file(s), {len(errs)} error(s)")
    return 1 if errs else 0


def run(args) -> int:
    rest = list(getattr(args, "rest", None) or [])
    if rest and rest[0] == "export":
        return export(rest[1] if len(rest) > 1 else None)
    if getattr(args, "validate", False):
        return 0                             # cli runs validate() next
    print("audio: `audio export [STAGING]` writes the processed set into the mod; `audio --validate` checks it")
    return 0
