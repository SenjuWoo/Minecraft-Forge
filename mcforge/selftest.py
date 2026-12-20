"""Run the bundled offline tests: one process per test module, several at once.

The suite was one serial unittest process (about 77 s). Test modules do not share state (each works in its own
temporary folder), so they run side by side and the result is a JSON verdict with a `failures` list instead of a
verbose log to search. `--quick` leaves out the modules that build the asset-pipeline example or copy whole
installs: what an agent runs while iterating; the full run stays the gate.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess
import sys
import time

# Modules dominated by real builds or whole-tree copies (measured: each 5-25 s of a serial run).
SLOW = ("test_pipeline_look", "test_v140", "test_v150", "test_v152", "test_v1180", "test_install_040", "test_v131", "test_v100",
        "test_hygiene", "test_launcher")
RAN = re.compile(r"^Ran (\d+) tests? in ([\d.]+)s", re.M)
SKIPPED = re.compile(r"skipped=(\d+)")
BROKEN = re.compile(r"^(FAIL|ERROR): (\S+) \(([^)]*)\)", re.M)


def _cause(output: str, test: str) -> str:
    """Last line of the traceback block of one failed test: the assertion or exception message."""
    start = output.find(test)
    block = output[start:output.find("\n======", start + 1) if "\n======" in output[start + 1:] else len(output)]
    block = block.split("\n----------------------------------------------------------------------\nRan", 1)[0]
    lines = [line.strip() for line in block.splitlines() if line.strip() and not set(line.strip()) <= {"-", "="}]
    return lines[-1][:300] if lines else "see the module's output"


def _run_module(root: Path, module: str, timeout: float) -> dict:
    started = time.perf_counter()
    command = [sys.executable, "-m", "unittest", "discover", "-s", str(root / "tests"), "-p", module + ".py"]
    try:
        # The tests never start a game client: keep them away from this machine's real screen lock. Scaffolds made by
        # the tests are not committed (about 0.4 s each); the Git tests opt back in.
        done = subprocess.run(command, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                              env=os.environ | {"MCFORGE_MACHINE_LOCK": "off"} | ({} if "MCFORGE_GIT" in os.environ else {"MCFORGE_GIT": "0"}))
        output, code = done.stdout + done.stderr, done.returncode
    except subprocess.TimeoutExpired as error:
        partial = error.stderr.decode("utf-8", "replace") if isinstance(error.stderr, bytes) else (error.stderr or "")
        output, code = partial + f"\nmcforge: stopped after the {timeout:.0f} s timeout\n", 124
    ran = RAN.search(output)
    skipped = SKIPPED.search(output.rsplit("\n", 3)[-1] if ran else "") or SKIPPED.search(output[-200:])
    failures = [{"check": match[3], "file": f"tests/{module}.py", "cause": _cause(output, match[0])}
                for match in BROKEN.finditer(output)]
    if code and not failures:
        tail = [line for line in output.strip().splitlines() if line.strip()]
        failures.append({"check": module, "file": f"tests/{module}.py", "cause": (tail[-1] if tail else f"exit {code}")[:300]})
    return {"module": module, "exit_code": code, "tests": int(ran[1]) if ran else 0, "skipped": int(skipped[1]) if skipped else 0,
            "seconds": round(time.perf_counter() - started, 1), "failures": failures}


def run_tests(root: Path, *, quick: bool = False, jobs: int = 0, only: list[str] | None = None, timeout: float = 900) -> dict:
    started = time.perf_counter()
    modules = sorted(path.stem for path in (root / "tests").glob("test_*.py"))
    if only:
        wanted = [name.removesuffix(".py").removeprefix("tests.") for name in only]
        unknown = sorted(set(wanted) - set(modules))
        if unknown:
            raise ValueError(f"Unknown test module(s): {', '.join(unknown)}; available: {', '.join(modules)}")
        modules = [name for name in modules if name in wanted]
    left_out = [name for name in modules if quick and not only and name in SLOW]
    modules = [name for name in modules if name not in left_out]
    if not modules:
        raise ValueError(f"No test modules under {root / 'tests'}")
    workers = jobs if jobs > 0 else min(8, os.cpu_count() or 2)
    # Slowest first, so the long modules do not end up alone at the tail of the run.
    order = sorted(modules, key=lambda name: (name not in SLOW, name))
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(order)))) as pool:
        results = sorted(pool.map(lambda name: _run_module(root, name, timeout), order), key=lambda row: row["module"])
    failures = [failure for row in results for failure in row["failures"]]
    return {"status": "failed" if failures or any(row["exit_code"] for row in results) else "passed",
            "mode": "quick" if left_out else "full",
            "tests": sum(row["tests"] for row in results), "skipped": sum(row["skipped"] for row in results),
            "modules": len(results), "jobs": workers, "seconds": round(time.perf_counter() - started, 1),
            "skipped_modules": left_out,
            "slowest": [{"module": row["module"], "seconds": row["seconds"]}
                        for row in sorted(results, key=lambda row: -row["seconds"])[:5]],
            "failures": failures}
