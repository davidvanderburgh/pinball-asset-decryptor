"""PAD-2433: a newer push to main cancels the older push's Tests jobs.

Every merge ran its whole suite to the end, and a release's installer jobs
queued behind them.  These tests work out test.yml's own concurrency group
for each job and replay pushes through it the way GitHub does: a job that
joins a group cancels the job already in it.
"""
import itertools
import re
from pathlib import Path

import yaml

from tests.test_pad1700_release_caches import _matrix_os

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
TESTS = yaml.safe_load((WF / "test.yml").read_text(encoding="utf-8"))
JOB = TESTS["jobs"]["test"]


def _group(github, matrix):
    """The job's group; `&&` and `||` return an operand, as Python's do."""
    def value(m):
        expr = re.sub(r"\b(github|matrix)\.(\w+)", r"\1['\2']", m.group(1))
        expr = expr.replace("&&", " and ").replace("||", " or ")
        return str(eval(expr, {"__builtins__": {}},
                        {"github": github, "matrix": matrix}))
    return re.sub(r"\$\{\{(.*?)\}\}", value, JOB["concurrency"]["group"])


def _replay(events):
    """{(run id, os, shard)} still running after these events, in order.
    An event is (event name, ref, commit subject[, run attempt])."""
    held = {}
    for run_id, (event, ref, subject, *attempt) in enumerate(events, 1):
        github = {"event_name": event, "ref": ref, "run_id": run_id,
                  "run_attempt": attempt[0] if attempt else 1}
        matrix = JOB["strategy"]["matrix"]
        for os_, shard in itertools.product(_matrix_os(event, subject), matrix["shard"]):
            if {"os": os_, "shard": shard} in matrix["exclude"]:
                continue
            held[_group(github, {"os": os_, "shard": shard})] = (run_id, os_, shard)
    return set(held.values())


MAIN = "refs/heads/main"
MERGE = ("push", MAIN, "PAD-1: merge ticket branch")
RELEASE = ("push", MAIN, "v2.28.0 - a release")
LINUX, MAC = "ubuntu-latest", "macos-latest"


def test_jobs_cancel_and_nothing_cancels_a_whole_run():
    assert JOB["concurrency"]["cancel-in-progress"] is True
    # A run-wide group would let a merge cancel a release commit's macOS jobs.
    assert "concurrency" not in TESTS


def test_a_second_push_replaces_the_first_and_the_last_one_finishes():
    assert _replay([MERGE] * 2) == {(2, LINUX, 1)}
    assert _replay([MERGE] * 17) == {(17, LINUX, 1)}


def test_a_merge_after_a_release_leaves_its_macos_jobs_running():
    assert _replay([RELEASE, MERGE, MERGE]) == {
        (1, MAC, 1), (1, MAC, 2), (1, MAC, 3), (3, LINUX, 1)}


def test_the_next_release_replaces_the_last_ones_macos_jobs():
    assert _replay([RELEASE, MERGE, RELEASE]) == {
        (3, MAC, 1), (3, MAC, 2), (3, MAC, 3), (3, LINUX, 1)}


def test_manual_runs_and_reruns_are_left_alone_and_cancel_nothing():
    manual = ("workflow_dispatch", MAIN, None)
    branch = ("workflow_dispatch", "refs/heads/ticket/PAD-2", None)
    rerun = MERGE + (2,)
    left = _replay([manual, branch, MERGE, rerun, manual])
    assert {r for r, _, _ in left} == {1, 2, 3, 4, 5}


def test_pull_requests_cancel_only_their_own_older_run():
    one = ("pull_request", "refs/pull/1/merge", None)
    two = ("pull_request", "refs/pull/2/merge", None)
    left = _replay([MERGE, one, two, one])
    assert {r for r, _, _ in left} == {1, 3, 4}


def test_a_hang_fails_its_step_so_cancelled_only_means_replaced():
    # pad-triage's CI janitor takes a cancelled job with a "Run tests..."
    # step for a hung suite and opens a ticket for it.
    names = [s.get("name", "") for s in JOB["steps"]]
    assert not [n for n in names if n.startswith("Run tests")]
    suites = [s for s in JOB["steps"] if s.get("name", "").startswith("Test suite")]
    assert len(suites) == 2
    for s in suites:
        assert s["timeout-minutes"] + 10 <= JOB["timeout-minutes"]


def test_a_cancelled_job_gives_its_runner_back_at_once():
    assert not [s["name"] for s in JOB["steps"] if "always()" in str(s.get("if", ""))]


#: A run of these is never cut off: toolbox.yml publishes the images a release's
#: Macs download (PAD-2460), and the run it would replace may be the only one
#: that makes an earlier release's image.
FINISHES = {"toolbox.yml"}


def test_every_other_workflow_a_push_to_main_starts_replaces_its_older_run():
    seen = []
    for path in sorted(WF.glob("*.yml")):
        wf = yaml.safe_load(path.read_text(encoding="utf-8"))
        on = wf.get(True, wf.get("on"))     # PyYAML reads the key `on` as True
        push = on.get("push") if isinstance(on, dict) else None
        if path.name == "test.yml" or not push or "branches" not in push:
            continue
        seen.append(path.name)
        assert wf["concurrency"]["cancel-in-progress"] is (path.name not in FINISHES), path.name
        assert "github.sha" not in wf["concurrency"]["group"], path.name
    assert "pages.yml" in seen
