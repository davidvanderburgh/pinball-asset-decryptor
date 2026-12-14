"""PAD-2110: a release build GitHub never started is re-run.

On 2026-12-14 GitHub had no Apple Silicon runner for v1.797.0, v1.799.0 and
v1.803.0: build-macos ended "cancelled" with no steps ("not acquired by
Runner"), so those releases had no Apple Silicon DMG and the Mac builds
looked stuck.  The fakes below copy the shape of those real answers.
"""
import importlib.util
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "retry_unstarted_builds",
    ROOT / ".github" / "scripts" / "retry_unstarted_builds.py")
rub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rub)

NOT_ACQUIRED = ("The job was not acquired by Runner of type hosted even "
                "after multiple attempts")


def _job(name, conclusion, jid, steps=True, runner="GitHub Actions 1"):
    return {"name": name, "conclusion": conclusion,
            "runner_name": runner if steps else "",
            "steps": [{"name": "Build", "started_at": "2026-12-14T21:00:00Z"}]
            if steps else [],
            "check_run_url": "https://api.github.com/repos/x/y/check-runs/%d"
            % jid}


def _unstarted(name="build-macos", jid=152054928581):
    return _job(name, "cancelled", jid, steps=False)


class FakeGitHub:
    def __init__(self, jobs, tag="v1.803.0", attempt=1, conclusion="failure",
                 releases=("v1.803.0", "v1.802.0"), notes=None):
        self.jobs, self.tag, self.attempt = jobs, tag, attempt
        self.conclusion, self.releases = conclusion, list(releases)
        self.notes = notes if notes is not None else {
            152054928581: [{"message": NOT_ACQUIRED}],
            152054928582: [{"message": NOT_ACQUIRED}]}
        self.calls = []

    def call(self, method, path):
        self.calls.append((method, path))
        if method == "POST":
            return {}
        if path.endswith("/actions/runs/7"):
            return {"head_branch": self.tag, "run_attempt": self.attempt,
                    "conclusion": self.conclusion}
        if "/actions/runs/7/jobs" in path:
            return {"jobs": self.jobs}
        if "/check-runs/" in path:
            return self.notes.get(int(path.split("/")[-2]), [])
        if "/releases/tags/" in path:
            tag = path.rsplit("/", 1)[-1]
            return {"tag_name": tag} if tag in self.releases else None
        if "/releases?" in path:
            return [{"tag_name": t} for t in self.releases] + [
                {"tag_name": "installers", "prerelease": True}]
        raise AssertionError(path)

    @property
    def reran(self):
        return ("POST", "/repos/{repo}/actions/runs/7/rerun-failed-jobs") \
            in self.calls


def _run(gh):
    rub.main(["7"], gh=gh)
    return gh.reran


def test_reruns_a_mac_build_github_never_started():
    gh = FakeGitHub([_job("build-windows", "success", 1), _unstarted(),
                     _job("build-linux", "success", 3)])
    assert _run(gh)


def test_intel_workflow_single_job_too():
    gh = FakeGitHub([_unstarted("build-macos-intel", 152054928582)])
    assert _run(gh)


def test_real_failure_is_left_alone():
    gh = FakeGitHub([_job("build-macos", "failure", 152054928581)])
    assert not _run(gh)


def test_real_failure_beside_an_unstarted_job_is_left_alone():
    gh = FakeGitHub([_job("build-windows", "failure", 1), _unstarted()])
    assert not _run(gh)


def test_cancelled_by_a_person_is_not_retried():
    # no "not acquired" note: someone cancelled it (a yank, say)
    gh = FakeGitHub([_unstarted()], notes={})
    assert not _run(gh)


def test_cancelled_after_it_started_is_not_retried():
    gh = FakeGitHub([_job("build-macos", "cancelled", 152054928581)])
    assert not _run(gh)


def test_stops_after_two_retries():
    assert _run(FakeGitHub([_unstarted()], attempt=2))
    assert not _run(FakeGitHub([_unstarted()], attempt=3))


def test_yanked_release_is_not_recreated():
    gh = FakeGitHub([_unstarted()], releases=("v1.802.0",))
    assert not _run(gh)


def test_older_release_is_not_worth_a_runner():
    gh = FakeGitHub([_unstarted()],
                    releases=("v1.803.1", "v1.803.0", "v1.802.0"))
    assert not _run(gh)


def test_versions_compare_as_numbers():
    gh = FakeGitHub([_unstarted()], tag="v1.803.10",
                    releases=("v1.803.9", "v1.803.10"))
    assert _run(gh)


def test_branch_runs_and_green_runs_are_ignored():
    assert not _run(FakeGitHub([_unstarted()], tag="main"))
    assert not _run(FakeGitHub([_unstarted()], conclusion="success"))


def _load(name):
    data = yaml.safe_load((ROOT / ".github" / "workflows" / name)
                          .read_text(encoding="utf-8"))
    data["on"] = data.pop(True, data.get("on"))
    return data


def test_workflow_watches_both_release_workflows_by_their_names():
    wf = _load("release-retry.yml")
    names = {_load(f)["name"] for f in ("release.yml",
                                        "release-intel-mac.yml")}
    assert set(wf["on"]["workflow_run"]["workflows"]) == names
    assert wf["on"]["workflow_run"]["types"] == ["completed"]
    assert wf["permissions"]["actions"] == "write"
    step = wf["jobs"]["retry"]["steps"][-1]
    assert "retry_unstarted_builds.py" in step["run"]
    # the run id goes in through env, never pasted into the script
    assert "${{" not in step["run"]
