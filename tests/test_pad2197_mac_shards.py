"""PAD-2197: the macOS CI leg runs as two half-suite jobs.

On its 3-core runner the whole suite took 87 minutes by mid 2026-12 and
passed the 90-minute cap at 98% with nothing stuck, the fifth time the cap
ran out (PAD-550, 1368, 1638, 1830).  test.yml now runs the macOS leg as two
jobs side by side, each with PAD_TEST_SHARD=k/2, and tests/conftest.py keeps
only that part's test files.  Linux still runs the whole suite in one job.
"""
import itertools
import os
import subprocess
import sys
from pathlib import Path

import yaml

from tests.conftest import shard_of

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows" / "test.yml"


def _tests_job():
    data = yaml.safe_load(WF.read_text(encoding="utf-8"))
    return data["jobs"]["test"]


def _jobs(os_list):
    """The matrix's jobs for a given os list, the way GitHub expands it."""
    m = _tests_job()["strategy"]["matrix"]
    combos = [{"os": o, "shard": s} for o, s in itertools.product(os_list, m["shard"])]
    return [c for c in combos if not any(all(c[k] == v for k, v in ex.items())
                                         for ex in m.get("exclude", []))]


def test_a_release_runs_linux_whole_and_macos_in_two_halves():
    jobs = _jobs(["ubuntu-latest", "macos-latest"])
    assert sorted((j["os"], j["shard"]) for j in jobs) == [
        ("macos-latest", 1), ("macos-latest", 2), ("ubuntu-latest", 1)]


def test_a_merge_still_runs_one_linux_job_only():
    assert _jobs(["ubuntu-latest"]) == [{"os": "ubuntu-latest", "shard": 1}]


def test_only_the_macos_step_is_split():
    steps = {s.get("name"): s for s in _tests_job()["steps"]}
    mac, linux = steps["Test suite (macOS)"], steps["Test suite (Linux)"]
    assert mac["env"]["PAD_TEST_SHARD"] == "${{ matrix.shard }}/2"
    assert "PAD_TEST_SHARD" not in (linux.get("env") or {})
    assert "PAD_TEST_SHARD" not in linux["run"]


def test_the_two_macos_jobs_have_their_own_names():
    name = _tests_job()["name"]
    assert "matrix.shard" in name and "macos-latest" in name


def test_every_test_file_is_in_exactly_one_half_and_the_halves_are_even():
    files = sorted(p.relative_to(ROOT).as_posix()
                   for p in (ROOT / "tests").rglob("test_*.py"))
    parts = [shard_of(f, 2) for f in files]
    assert set(parts) == {1, 2}
    share = parts.count(1) / len(parts)
    assert 0.4 < share < 0.6, share
    # Windows and POSIX paths of the same file land in the same half.
    assert shard_of("tests\\test_x.py", 2) == shard_of("tests/test_x.py", 2)


def _collected(shard, files):
    env = dict(os.environ)
    env.pop("PAD_TEST_SHARD", None)
    if shard:
        env["PAD_TEST_SHARD"] = shard
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-n", "0",
         "-p", "no:randomly", *files],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert out.returncode in (0, 5), out.stdout[-2000:] + out.stderr[-2000:]
    return {l for l in out.stdout.splitlines() if "::" in l}


def test_a_real_collection_splits_into_two_disjoint_halves():
    files = ["tests/test_pad1700_release_caches.py",
             "tests/test_pad2197_mac_shards.py",
             "tests/test_pad2165_parity.py",
             "tests/test_pad1536_test_budget.py"]
    whole = _collected(None, files)
    one, two = _collected("1/2", files), _collected("2/2", files)
    assert whole and one and two
    assert one.isdisjoint(two)
    assert one | two == whole


def test_a_bad_shard_value_stops_the_run():
    env = dict(os.environ, PAD_TEST_SHARD="3/2")
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-n", "0",
         "tests/test_pad2197_mac_shards.py"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert out.returncode == 4, out.stdout[-1000:] + out.stderr[-1000:]
    assert "PAD_TEST_SHARD" in out.stdout + out.stderr
