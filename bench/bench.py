#!/usr/bin/env python3
"""Benchmark harness for the Barometer Protocol (see SPEC.md §8.1).

Discovers the simulation core at runtime and runs it:

    barometer.core.run_benchmark() -> JSON-serialisable dict

Exit codes:
    0  benchmark ran; results written to bench/results.json
    2  core absent (no barometer package / no run_benchmark):
       refused, nothing written, no fabricated results
    1  core present but failed, or returned something that is not a
       JSON-serialisable dict; nothing written

Python standard library only.
"""

import importlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_PATH = Path(__file__).resolve().parent / "results.json"

# Names tried, in order, on barometer.core. run_benchmark is the
# documented expectation (SPEC.md §8.1); the rest are defensive
# fallbacks so a slightly differently-named core still runs.
BENCH_NAMES = ("run_benchmark", "run_benchmarks", "benchmark")


class CoreAbsent(Exception):
    """The simulation core is not present; refuse rather than invent."""


class CoreFailed(Exception):
    """The core is present but raised or returned unusable output."""


def load_core():
    """Import barometer.core, raising CoreAbsent if it is not there."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    try:
        return importlib.import_module("barometer.core")
    except ModuleNotFoundError as exc:
        # Only treat "barometer itself is missing" as absence. A missing
        # submodule/dependency inside a present core is a core failure.
        if exc.name in ("barometer", "barometer.core"):
            raise CoreAbsent(
                "barometer core not found (no barometer/core.py); "
                "refusing to fabricate benchmark results"
            ) from exc
        raise CoreFailed(f"barometer core failed to import: {exc}") from exc
    except Exception as exc:  # core present but broken on import
        raise CoreFailed(f"barometer core failed to import: {exc!r}") from exc


def find_callable(core, names):
    for name in names:
        fn = getattr(core, name, None)
        if callable(fn):
            return name, fn
    return None, None


def run_core_benchmark():
    """Run the core benchmark and return its dict, or raise.

    Raises CoreAbsent if there is no core / no benchmark entry point,
    CoreFailed if the core raises or returns a non-dict / non-JSON
    result.
    """
    core = load_core()
    name, fn = find_callable(core, BENCH_NAMES)
    if fn is None:
        raise CoreAbsent(
            "barometer.core has no run_benchmark() entry point "
            f"(tried: {', '.join(BENCH_NAMES)}); "
            "refusing to fabricate benchmark results"
        )
    try:
        result = fn()
    except TypeError:
        # Defensive: a core that requires a seed argument.
        try:
            result = fn(seed=0)
        except Exception as exc:
            raise CoreFailed(f"barometer.core.{name}() failed: {exc!r}") from exc
    except Exception as exc:
        raise CoreFailed(f"barometer.core.{name}() failed: {exc!r}") from exc

    if not isinstance(result, dict):
        raise CoreFailed(
            f"barometer.core.{name}() returned {type(result).__name__}, "
            "expected a JSON-serialisable dict (SPEC.md §8.1)"
        )
    try:
        # allow_nan=False: NaN/Infinity are not valid JSON.
        json.dumps(result, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise CoreFailed(
            f"barometer.core.{name}() result is not JSON-serialisable: {exc}"
        ) from exc
    return result


def summarise(result):
    """One-line-per-scenario human summary; tolerant of result shape."""
    lines = []
    scenarios = result.get("scenarios")
    if isinstance(scenarios, dict):
        for scenario in sorted(scenarios):
            entry = scenarios[scenario]
            if isinstance(entry, dict):
                policies = entry.get("policies", entry)
                if isinstance(policies, dict):
                    names = ", ".join(sorted(policies))
                    lines.append(f"  {scenario}: policies [{names}]")
                    continue
            lines.append(f"  {scenario}: {entry!r}")
    if not lines:
        lines.append(f"  top-level keys: {', '.join(sorted(result)) or '(none)'}")
    return lines


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv in (["-h"], ["--help"], ["help"]):
        print(__doc__.strip())
        return 0
    if argv:
        print(f"bench: unexpected arguments: {' '.join(argv)}", file=sys.stderr)
        print("usage: bench.py [--help]", file=sys.stderr)
        return 1

    try:
        result = run_core_benchmark()
    except CoreAbsent as exc:
        print(f"bench: {exc}", file=sys.stderr)
        return 2
    except CoreFailed as exc:
        print(f"bench: {exc}", file=sys.stderr)
        return 1

    RESULTS_PATH.write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(f"bench: wrote {RESULTS_PATH}")
    for line in summarise(result):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
