"""Slice B tests: SPEC/bench/CLI, tolerant of core absence.

The core (Slice A, barometer/core.py) may or may not be present when
these run. Either way:
  - help exits 0, unknown commands exit 1;
  - with no core, bench/demo/sim refuse with exit 2 and fabricate
    nothing (proven in an isolated copy with no core, so the check
    holds even after Slice A lands);
  - with a core providing run_benchmark() -> dict, bench exits 0 and
    writes bench/results.json, and demo/sim exit 0 (proven against a
    fake core in an isolated copy).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI = REPO_ROOT / "bin" / "barometer"
BENCH = REPO_ROOT / "bench" / "bench.py"


def run(cmd, cwd=None):
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)  # never leak a core in from outside
    return subprocess.run(
        cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=60
    )


def core_present():
    return (REPO_ROOT / "barometer" / "core.py").is_file()


class IsolatedTree:
    """A temp copy of bin/ + bench/ with no core, optionally faked."""

    def __init__(self, fake_core=None):
        self.dir = Path(tempfile.mkdtemp(prefix="barometer-cli-test-"))
        (self.dir / "bin").mkdir()
        (self.dir / "bench").mkdir()
        shutil.copy(CLI, self.dir / "bin" / "barometer")
        shutil.copy(BENCH, self.dir / "bench" / "bench.py")
        os.chmod(self.dir / "bin" / "barometer", 0o755)
        if fake_core is not None:
            pkg = self.dir / "barometer"
            pkg.mkdir()
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "core.py").write_text(fake_core, encoding="utf-8")

    def cli(self, *args):
        return run([sys.executable, str(self.dir / "bin" / "barometer"), *args],
                   cwd=self.dir)

    def bench(self):
        return run([sys.executable, str(self.dir / "bench" / "bench.py")],
                   cwd=self.dir)

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class TestUsage(unittest.TestCase):
    def test_help_exits_0(self):
        for flag in ("--help", "-h", "help"):
            proc = run([sys.executable, str(CLI), flag])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("demo", proc.stdout)

    def test_no_args_exits_1(self):
        proc = run([sys.executable, str(CLI)])
        self.assertEqual(proc.returncode, 1)

    def test_unknown_command_exits_1(self):
        proc = run([sys.executable, str(CLI), "frobnicate"])
        self.assertEqual(proc.returncode, 1)

    def test_extra_args_exit_1(self):
        proc = run([sys.executable, str(CLI), "bench", "extra"])
        self.assertEqual(proc.returncode, 1)

    def test_bench_bad_args_exit_1(self):
        proc = run([sys.executable, str(BENCH), "extra"])
        self.assertEqual(proc.returncode, 1)

    @unittest.skipUnless(os.name == "posix", "exec bit is a POSIX concept")
    def test_cli_is_executable_and_runs_directly(self):
        self.assertTrue(os.access(CLI, os.X_OK), "bin/barometer not executable")
        proc = run([str(CLI), "--help"])
        self.assertEqual(proc.returncode, 0, proc.stderr)


class TestCoreAbsentRefusal(unittest.TestCase):
    """No core: exit 2, and bench writes no results file."""

    def setUp(self):
        self.tree = IsolatedTree()
        self.addCleanup(self.tree.cleanup)

    def test_bench_refuses_without_core(self):
        proc = self.tree.bench()
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertFalse((self.tree.dir / "bench" / "results.json").exists())

    def test_cli_commands_refuse_without_core(self):
        for command in ("demo", "bench", "sim"):
            proc = self.tree.cli(command)
            self.assertEqual(proc.returncode, 2,
                             f"{command}: {proc.stdout} {proc.stderr}")
        self.assertFalse((self.tree.dir / "bench" / "results.json").exists())


class TestCorePresent(unittest.TestCase):
    """Fake core with run_benchmark() -> dict: everything exits 0."""

    FAKE = (
        "def run_benchmark():\n"
        "    return {'seed': 0, 'scenarios': "
        "{'stable': {'policies': {'tendency': {'skill': 0.1}}}}}\n"
    )

    def setUp(self):
        self.tree = IsolatedTree(fake_core=self.FAKE)
        self.addCleanup(self.tree.cleanup)

    def test_bench_writes_results_json(self):
        proc = self.tree.bench()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        results = self.tree.dir / "bench" / "results.json"
        data = json.loads(results.read_text(encoding="utf-8"))
        self.assertEqual(data["seed"], 0)
        self.assertIn("stable", data["scenarios"])

    def test_cli_bench_demo_sim_exit_0(self):
        for command in ("bench", "demo", "sim"):
            proc = self.tree.cli(command)
            self.assertEqual(proc.returncode, 0,
                             f"{command}: {proc.stdout} {proc.stderr}")
        self.assertTrue((self.tree.dir / "bench" / "results.json").exists())


class TestCoreBroken(unittest.TestCase):
    def test_raising_core_exits_1_and_writes_nothing(self):
        tree = IsolatedTree(
            fake_core="def run_benchmark():\n    raise RuntimeError('boom')\n"
        )
        self.addCleanup(tree.cleanup)
        proc = tree.bench()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertFalse((tree.dir / "bench" / "results.json").exists())

    def test_non_dict_core_exits_1(self):
        tree = IsolatedTree(fake_core="def run_benchmark():\n    return [1, 2]\n")
        self.addCleanup(tree.cleanup)
        proc = tree.bench()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertFalse((tree.dir / "bench" / "results.json").exists())


class TestRepoTree(unittest.TestCase):
    """Whatever state Slice A is in, the real tree behaves."""

    def test_bench_matches_core_presence(self):
        proc = run([sys.executable, str(BENCH)], cwd=REPO_ROOT)
        if core_present():
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(
                (REPO_ROOT / "bench" / "results.json").read_text(encoding="utf-8")
            )
            self.assertIsInstance(data, dict)
        else:
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)

    def test_cli_matches_core_presence(self):
        for command in ("demo", "sim"):
            proc = run([sys.executable, str(CLI), command], cwd=REPO_ROOT)
            expected = 0 if core_present() else 2
            self.assertEqual(proc.returncode, expected,
                             f"{command}: {proc.stdout} {proc.stderr}")

    def test_spec_exists_and_disclaims_ietf(self):
        spec = (REPO_ROOT / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("not", spec.lower())
        self.assertIn("IETF", spec)
        self.assertIn("run_benchmark", spec)


if __name__ == "__main__":
    unittest.main()
