"""PAD-1700: cut the Mac installer wait after a release.

Two causes, both pinned here:

* Every push to main started a 35-45 minute macOS test leg, and the
  account's few macOS runners were full of them when a release's DMG
  builds queued (68-84 minutes on 2026-11-29).  test.yml now runs the macOS
  leg on a push to main only for a release commit ("v1.2.3 - ..."), the one
  /release watches as its tripwire; pull requests and manual runs keep both
  legs.

* A release runs on its v* tag, and a tag's run restores only caches saved
  on that tag or on main.  Nothing saved the release jobs' caches on main,
  so every release missed them.  release-caches.yml makes them on main
  under the release jobs' own keys; these tests keep the two in step.
"""
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
BUILD = (ROOT / "installer" / "build.ps1").read_text(encoding="utf-8")


def _load(name):
    data = yaml.safe_load((WF / name).read_text(encoding="utf-8"))
    # PyYAML reads the bare key `on` as True.
    data["on"] = data.pop(True, data.get("on"))
    return data


TESTS = _load("test.yml")
RELEASE = _load("release.yml")
INTEL = _load("release-intel-mac.yml")
CACHES = _load("release-caches.yml")


def _step(job, uses=None, name=None):
    for s in job["steps"]:
        if uses and str(s.get("uses", "")).startswith(uses):
            return s
        if name and s.get("name") == name:
            return s
    raise AssertionError(f"no step {uses or name!r}")


# --- test.yml: the macOS leg ------------------------------------------------

def _matrix_os(event_name, head_message):
    """Evaluate test.yml's matrix expression for one event.

    The expression is `fromJSON((A || B || ...) && 'both' || 'linux')`; its
    terms are evaluated here the way GitHub does (startsWith ignores case).
    """
    expr = TESTS["jobs"]["test"]["strategy"]["matrix"]["os"]
    m = re.fullmatch(r"\$\{\{\s*fromJSON\(\((.*)\)\s*&&\s*'([^']*)'\s*\|\|\s*'([^']*)'\)\s*\}\}",
                     expr.strip(), re.S)
    assert m, expr
    cond, both, linux_only = m.groups()
    terms = [t.strip() for t in cond.split("||")]
    hit = False
    for t in terms:
        if t == "github.event_name != 'push'":
            hit |= event_name != "push"
            continue
        sw = re.fullmatch(r"startsWith\(github\.event\.head_commit\.message, '([^']*)'\)", t)
        assert sw, f"unexpected term {t!r}"
        hit |= (head_message or "").lower().startswith(sw.group(1).lower())
    return json.loads(both if hit else linux_only)


def test_merge_to_main_runs_linux_only():
    for msg in ("PAD-1699: merge ticket branch",
                "Merge commit 'refs/pr/58' into ticket/PAD-1699",
                "PR #58 review: Metal model download shows its progress",
                "validate the card header before reading it"):
        assert _matrix_os("push", msg) == ["ubuntu-latest"], msg


def test_release_commit_runs_both_legs():
    for msg in ("v1.671.0 - Metal speech transcription on Apple Silicon",
                "v1.670.1 - fix", "v2.0.0 - next major", "v10.1.0 - far off"):
        assert _matrix_os("push", msg) == ["ubuntu-latest", "macos-latest"], msg


def test_pull_requests_and_manual_runs_keep_macos():
    for event in ("pull_request", "workflow_dispatch"):
        assert "macos-latest" in _matrix_os(event, None)


def test_every_release_subject_in_history_counts_as_one():
    # /release's bump commit subject is "v<version> - <what>".
    import subprocess
    out = subprocess.run(["git", "log", "--first-parent", "-200", "--format=%s"],
                         cwd=ROOT, capture_output=True, text=True)
    subjects = [s for s in out.stdout.splitlines() if re.match(r"v\d+\.\d+\.\d+ ", s)]
    for s in subjects:
        assert "macos-latest" in _matrix_os("push", s), s


def test_tripwire_runs_are_never_cancelled_by_later_pushes():
    # The PAD-1700 change must not undo the per-SHA group on main.
    conc = TESTS["concurrency"]
    assert "github.sha" in conc["group"]
    assert "pull_request" in str(conc["cancel-in-progress"])


# --- release-caches.yml keeps the release jobs' keys -----------------------

RELEASE_PIP_JOBS = {
    RELEASE["jobs"]["build-macos"]["runs-on"]: RELEASE["jobs"]["build-macos"],
    INTEL["jobs"]["build-macos-intel"]["runs-on"]: INTEL["jobs"]["build-macos-intel"],
    RELEASE["jobs"]["build-linux"]["runs-on"]: RELEASE["jobs"]["build-linux"],
}


def test_warms_every_release_pip_runner():
    warm = CACHES["jobs"]["pip"]
    assert sorted(warm["strategy"]["matrix"]["os"]) == sorted(RELEASE_PIP_JOBS)
    assert warm["runs-on"] == "${{ matrix.os }}"


def test_pip_cache_inputs_match_the_release_jobs():
    # setup-python's key is OS + arch + Python + hash of the requirement
    # files: the same inputs on the same label give the same key.
    warm = CACHES["jobs"]["pip"]
    warm_py = _step(warm, uses="actions/setup-python@")
    warm_install = _step(warm, name="Install build dependencies")["run"]
    for label, job in RELEASE_PIP_JOBS.items():
        py = _step(job, uses="actions/setup-python@")
        assert py["uses"] == warm_py["uses"], label
        assert py["with"] == warm_py["with"], label
        install = _step(job, name="Install build dependencies")["run"]
        pip_line = next(l.strip() for l in install.splitlines() if l.strip().startswith("pip install"))
        assert pip_line == warm_install.strip(), label


def test_windows_caches_match_build_windows():
    rel = RELEASE["jobs"]["build-windows"]
    warm = CACHES["jobs"]["windows"]
    assert warm["runs-on"] == rel["runs-on"]
    rel_py, warm_py = _step(rel, uses="actions/setup-python@"), _step(warm, uses="actions/setup-python@")
    assert (rel_py["uses"], rel_py["with"], rel_py["id"]) == (warm_py["uses"], warm_py["with"], warm_py["id"])
    assert _step(rel, name="Bundled Python cache key") == _step(warm, name="Bundled Python cache key")
    assert _step(rel, uses="actions/cache@") == _step(warm, uses="actions/cache@")
    run = _step(warm, name="Make the bundled Python")["run"]
    assert "-PythonCacheOnly" in run and "pad-python" in run


def test_runs_on_main_when_a_key_input_changes():
    on = CACHES["on"]
    assert on["push"]["branches"] == ["main"]
    paths = on["push"]["paths"]
    key = _step(CACHES["jobs"]["windows"], uses="actions/cache@")["with"]["key"]
    hashed = re.findall(r"'([^']+)'", key[key.index("hashFiles("):])
    for f in hashed + ["requirements/requirements.txt", "requirements/requirements-build.txt"]:
        assert any(Path(f).match(p) for p in paths), f
    crons = [c["cron"] for c in on["schedule"]]
    # The bundled Python's key names the month: something must run on the 1st.
    assert any(c.split()[2] == "1" for c in crons)
    assert "workflow_dispatch" in on


def test_never_on_a_tag():
    # On a tag it would save where no release can read, the very bug.
    assert "tags" not in CACHES["on"]["push"]


# --- build.ps1 -PythonCacheOnly --------------------------------------------

def test_cache_only_stops_after_the_bundle_is_kept():
    stop = BUILD.index("if ($PythonCacheOnly) {")
    assert BUILD.index("Keeping the bundled Python") < stop
    assert stop < BUILD.index("# --- Visual C++ runtime, app-local")
    assert "exit 0" in BUILD[stop:stop + 300]


def test_cache_only_needs_no_inno_setup():
    guard = BUILD.index("Inno Setup compiler (ISCC.exe) not found")
    assert "-not $PythonCacheOnly -and" in BUILD[guard - 300:guard]
    assert "[switch]$PythonCacheOnly" in BUILD
