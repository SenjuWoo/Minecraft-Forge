"""Spring tuning from the client trace: one step of "measure, scale, rerun".

The SpringBones kit prints, once per 20 entity ticks, `MCFORGE-TRACE spring id=<scene> name=<bone> peak=<p90> ...` where
peak is the spring's unclamped output as a fraction of its clamp during ordinary motion (hits and landings are
left out). Ordinary motion should peak at 65-85 %: lower looks stiff, higher rides the clamp.

`build_assets.py springs [scene] [log=FILE ...]` reads the dev client log (several log= files: the mean of each
bone's peak over those runs, since one bone moves up to 0.17 between identical runs), takes each bone's last peak
in that scene (default: the `springs` scene when the log has one, else any) and writes spring_gains.json so the peak lands on 75 %.
Below the clamp a bone's peak is proportional to its gain (peak = k * gain), but one run's k is noisy: retuning
from the last run alone ping-ponged (a thigh 0.63 -> 1.36 -> ..., a belly 0.44 -> 1.27). So every run is kept per
bone in spring_history.json (gain, peak, and the spring's k/c/clamps: a changed spring starts a fresh history) and
the new gain is TARGET / mean(k) over the last HISTORY runs (the first run takes the plain proportional step).
Rerun `rig`, the client scene and this command until `springs --validate` passes. `--validate` only reads: it never rewrites spring_gains.json (a validate after an aborted run would retune
from a stale log). A bone still above the band at the gain floor is kick-dominated (footfall or hit impulses, not
gain): it is reported, not retuned; lower the kick in the client code instead.
Record peaks from the template's opt-in `springs` scene (`--scenes springs`): the subject glides on a sine path
(peak 0.21 block/tick), the one measurement that converged (one retune; two when a bone starts far above its
clamp). A standing subject under-reads
(gains 3-30x too high) and per-tick teleports with instant reversals over-read 10-80x; AI wandering differs from run
to run.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import paths, rigtools

TARGET, LOW, HIGH = 0.75, 0.65, 0.85
FLOOR = 0.05
HISTORY = 4                     # runs per bone the sensitivity is pooled over
READ_ONLY_VALIDATE = True       # build_assets.py springs --validate runs validate() alone (cli.py)
LINE = re.compile(r"MCFORGE-TRACE spring (.*)")
KV = re.compile(r"(\w+)=(\S+)")


def options(args):
    """(scene or None, [log paths]) from `springs [scene] [log=FILE ...]`."""
    scene, logs = None, []
    for token in getattr(args, "rest", []) or []:
        if token.startswith("log="):
            logs.append(Path(token[4:]))
        else:
            scene = token
    return scene, logs or [paths.PROJECT / "run-devshots/logs/latest.log"]


def _one(log: Path, scene) -> dict:
    if not log.is_file():
        raise SystemExit(f"no dev client log at {log}: run the client scene first (minecraft-forge verify PROJECT --client)")
    out = {}
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE.search(line)
        if m:
            rec = dict(KV.findall(m.group(1)))
            if scene is None or rec.get("id") == scene:
                out[rec.get("name")] = float(rec.get("peak", "nan"))
    return out


def peaks(args) -> dict:
    """Each bone's peak: the last in the scene, averaged over every log given."""
    scene, logs = options(args)
    if scene is None and any(_one(log, "springs") for log in logs):
        scene = "springs"
        print("springs: measuring the springs scene (pass another scene id to override)")
    runs = [_one(log, scene) for log in logs]
    names = set().union(*runs)
    return {n: sum(r[n] for r in runs if n in r) / sum(1 for r in runs if n in r) for n in names}


def history_path() -> Path:
    return rigtools.GAINS.with_name("spring_history.json")


def _signature(spring: dict) -> list:
    """What a bone's sensitivity depends on besides its gain: a changed spring starts a fresh history."""
    return [spring["k"], spring["c"], spring["clamp_rot_deg"], spring["clamp_pos_px"], spring["clamp_scale"], list(spring["r"])]


def step(gain: float, peak: float, history: list) -> float:
    """The next gain from this run (gain, peak) and the earlier runs of the same spring ([gain, peak] pairs)."""
    runs = [(g, p) for g, p in [*history, (gain, peak)] if g > 0 and p == p and p > 1e-4][-HISTORY:]
    k = sum(p / g for g, p in runs) / len(runs)         # pooled sensitivity: peak per unit gain
    return TARGET / k                                   # one run on record: the proportional step


def run(args) -> int:
    measured = peaks(args)
    if not measured:
        print("springs: no spring trace in the log (start the client with -Dmcforge.trace=true; the devShots run sets it)")
        return 1
    springs = {s["bone"]: s for s in rigtools.manifest()["springs"]}
    current = {bone: s["gain"] for bone, s in springs.items()}
    tuned = dict(rigtools.gains())
    hist_file = history_path()
    history = json.loads(hist_file.read_text(encoding="utf-8")) if hist_file.is_file() else {}
    for bone, peak in sorted(measured.items()):
        if bone not in current:
            continue
        gain = current[bone]
        record = history.get(bone, {})
        if record.get("spring") != _signature(springs[bone]):
            record = {"spring": _signature(springs[bone]), "runs": []}
        earlier = record["runs"]
        if peak == peak and peak > 1e-4:
            record["runs"] = [*earlier, [gain, round(peak, 4)]][-HISTORY:]
        history[bone] = record
        if peak != peak or peak <= 1e-4:
            new = gain * 4.0            # never excited: push hard, the next run measures it
        elif LOW + 0.03 <= peak <= HIGH - 0.03:
            new = gain                  # inside the band with a margin for run-to-run frame timing
        else:
            new = step(gain, peak, earlier)
        if new < FLOOR and peak > HIGH and gain <= FLOOR * 1.01:
            print(f"  {bone:24s} peak {peak:6.3f}  gain {gain:8.4f}  kick-dominated: gain is at the floor, lower the kick")
            continue
        new = max(FLOOR, min(400.0, new))
        tuned[bone] = round(new, 4)
        print(f"  {bone:24s} peak {peak:6.3f}  gain {gain:8.4f} -> {new:8.4f}{'' if new == gain else '  (retuned)'}")
    paths.write_json(rigtools.GAINS, tuned)
    paths.write_json(hist_file, history)
    print(f"springs: wrote {rigtools.GAINS.name}; rerun `build_assets.py rig`, rebuild and trace again")
    return 0


def validate(args) -> int:
    measured = peaks(args)
    wanted = {s["bone"] for s in rigtools.manifest()["springs"]}
    errs = [f"{bone}: no trace" for bone in sorted(wanted - set(measured))]
    gains = {s["bone"]: s["gain"] for s in rigtools.manifest()["springs"]}
    for bone, peak in sorted(measured.items()):
        if bone in wanted and not (LOW <= peak <= HIGH):
            kick = peak > HIGH and gains.get(bone, 1) <= FLOOR * 1.01
            errs.append(f"{bone}: peak {peak:.3f} outside {LOW}-{HIGH}" + (" (kick-dominated: gain at the floor; lower the kick)" if kick else ""))
    scene, logs = options(args)
    if len(logs) == 1:
        print("springs validate: one run; single bones move up to 0.17 between identical runs, pass several log= files for a mean")
    for e in errs:
        print("SPRING ERROR:", e)
    print(f"springs validate: {len(errs)} error(s)")
    return 1 if errs else 0
