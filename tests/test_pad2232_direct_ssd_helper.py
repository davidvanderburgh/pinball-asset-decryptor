"""PAD-2232: a Direct-SD read or write runs its card work in the elevated helper, and the window stays as it is.

WebView2 never runs elevated, so Restart as administrator could not work (TazDevl: "Microsoft Edge can't read
and write to its data directory").  core/elevated_pipeline.py hands the pipeline to the ``--flash-helper``
child instead.  Here the "elevated" child is a plain subprocess running the real helper entry point with a fake
manufacturer, so the whole relay (job file, events, cancel file, result) is exercised for real.
"""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pinball_decryptor.core import elevated_flash as ef          # noqa: E402
from pinball_decryptor.core import elevated_pipeline as ep       # noqa: E402

# The fake maker, shared by the app side (exec'd here) and the helper subprocess (written into its bootstrap).
FAKE_SRC = r'''
import json, os, time

class FakePipeline:
    def __init__(self, device, out_dir, log, phase, progress, done, behaviour="ok", names=frozenset(), **kw):
        self.device, self.out_dir, self.behaviour, self.names = device, out_dir, behaviour, names
        self.kw = kw
        self.log, self.phase, self.progress, self.done = log, phase, progress, done
        self.cancelled = False
        self.restore_project = None
        self.log_line = None
        self.step = None
        self.shadow_only = "from the app side"

    def set_log_line_cb(self, cb):
        self.log_line = cb

    def set_step_cb(self, cb):
        self.step = cb

    def cancel(self):
        self.cancelled = True

    def run(self):
        if self.behaviour == "raise":
            raise RuntimeError("the card reader went away")
        self.log("fake: opening %s" % self.device, "info")
        self.phase(1)
        if self.step:
            self.step(1, 2, "Writing", 50)
        if self.log_line:
            self.log_line("snd", "sound 3 of 9", "info")
        for i in range(1, 51):
            self.progress(i, 50, "blocks")
        if self.behaviour == "wait_cancel":
            self.log("fake: waiting", "info")
            end = time.time() + 20
            while not self.cancelled and time.time() < end:
                time.sleep(0.05)
            self.done(False, "cancelled" if self.cancelled else "never cancelled")
            return
        if self.behaviour == "no_done":
            return
        with open(os.path.join(self.out_dir, "written.json"), "w") as f:
            json.dump({"names": sorted(self.names), "names_type": type(self.names).__name__,
                       "restore": self.restore_project, "kw": self.kw}, f)
        self.done(True, "wrote the card")

class FakeMaker:
    key = "fake"
    def __init__(self):
        self.era = None
    def current_era(self):
        return "spike2"
    def set_era(self, era):
        self.era = era
    def make_direct_ssd_write_pipeline(self, device, out_dir, log, phase, progress, done, **kw):
        return FakePipeline(device, out_dir, log, phase, progress, done, **kw)
'''

BOOT_MAIN = r'''
import sys
sys.path.insert(0, sys.argv[1])
from pinball_decryptor.core import registry
registry.load_plugins = lambda: None
registry.get_manufacturer = lambda key: FakeMaker() if key == "fake" else None
from pinball_decryptor.core.elevated_flash import run_helper_main
sys.exit(run_helper_main(["--flash-helper", sys.argv[2]]))
'''

_ns = {}
exec(FAKE_SRC, _ns)
FakeMaker = _ns["FakeMaker"]


class _PlainRun:
    """The helper as an unelevated subprocess, with the face of elevated_flash's runs."""
    declined = False
    stderr = ""

    def __init__(self, boot, ipc):
        self.exit_code = None
        self._p = subprocess.Popen([sys.executable, str(boot), str(ROOT), ipc],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def poll(self):
        rc = self._p.poll()
        if rc is not None and self.exit_code is None:
            self.exit_code = rc
            self.stderr = self._p.stderr.read()
        return rc


class _Calls:
    def __init__(self):
        self.logs, self.phases, self.progress, self.done = [], [], [], []
        self.lines, self.steps = [], []
        self.ended = threading.Event()

    def log(self, text, level="info"):
        self.logs.append((text, level))

    def phase(self, i):
        self.phases.append(i)

    def prog(self, cur, total, desc=""):
        self.progress.append((cur, total, desc))

    def fin(self, ok, summary=""):
        self.done.append((ok, summary))
        self.ended.set()


@pytest.fixture
def helper(tmp_path, monkeypatch):
    boot = tmp_path / "boot_helper.py"
    boot.write_text(FAKE_SRC + BOOT_MAIN, encoding="utf-8")
    ipcs = []

    def spawn(ipc):
        ipcs.append(ipc)
        return _PlainRun(boot, ipc)
    monkeypatch.setattr(ef, "_spawn_elevated_helper", spawn)
    monkeypatch.setattr(ep, "needs_elevated_job", lambda: True)
    return ipcs


def _make(calls, out_dir, **kw):
    return ep.make_pipeline(FakeMaker(), "make_direct_ssd_write_pipeline", (r"\\.\PHYSICALDRIVE9", str(out_dir)),
                            kw, calls.log, calls.phase, calls.prog, calls.fin)


def test_card_work_runs_in_the_helper_and_every_callback_comes_back(helper, tmp_path):
    calls = _Calls()
    p = _make(calls, tmp_path, names=frozenset({"b.wav", "a.wav"}), partition_override=3)
    assert isinstance(p, ep.ElevatedPipeline)
    assert p.shadow_only == "from the app side"          # the app still reads the pipeline it built
    p.restore_project = {"settings": True}               # set after making it, as app.py does
    lines, steps = [], []
    p.set_log_line_cb(lambda *a: lines.append(a))
    p.set_step_cb(lambda *a: steps.append(a))
    p.run()

    assert calls.done == [(True, "wrote the card")]
    assert ("fake: opening \\\\.\\PHYSICALDRIVE9", "info") in calls.logs
    assert calls.logs[0][0].startswith("Windows asks for administrator permission now")
    assert calls.phases == [1]
    assert steps == [(1, 2, "Writing", 50)]
    assert lines == [("snd", "sound 3 of 9", "info")]
    assert calls.progress[-1] == (50, 50, "blocks")      # throttled, but the last tick always arrives
    assert len(calls.progress) < 50
    import json
    written = json.loads((tmp_path / "written.json").read_text())
    assert written == {"names": ["a.wav", "b.wav"], "names_type": "frozenset",
                       "restore": {"settings": True}, "kw": {"partition_override": 3}}
    assert not os.path.exists(helper[0])                 # the IPC folder is cleaned up


def test_keyed_log_lines_fall_back_to_the_log_without_a_hook(helper, tmp_path):
    calls = _Calls()
    _make(calls, tmp_path).run()
    assert ("sound 3 of 9", "info") in calls.logs


def test_cancel_reaches_the_pipeline_in_the_helper(helper, tmp_path):
    calls = _Calls()
    p = _make(calls, tmp_path, behaviour="wait_cancel")
    t = threading.Thread(target=p.run, daemon=True)
    t.start()
    end = time.time() + 30
    while not any(t == "fake: waiting" for t, _ in calls.logs) and time.time() < end:
        time.sleep(0.05)
    p.cancel()
    assert calls.ended.wait(30)
    assert calls.done == [(False, "cancelled")]


def test_a_helper_that_never_says_done_still_ends_the_run(helper, tmp_path):
    calls = _Calls()
    _make(calls, tmp_path, behaviour="no_done").run()
    assert calls.done == [(False, "The card work ended without a result.")]


def test_a_crash_in_the_helper_is_one_plain_failure(helper, tmp_path):
    calls = _Calls()
    _make(calls, tmp_path, behaviour="raise").run()
    assert len(calls.done) == 1
    ok, summary = calls.done[0]
    assert not ok and "the card reader went away" in summary
    assert any("Traceback" in t for t, _ in calls.logs)


def test_declined_prompt_leaves_the_card_alone(tmp_path, monkeypatch):
    class Declined:
        declined, exit_code, stderr = True, 1223, ""

        def poll(self):
            return 1223
    monkeypatch.setattr(ef, "_spawn_elevated_helper", lambda ipc: Declined())
    monkeypatch.setattr(ep, "needs_elevated_job", lambda: True)
    calls = _Calls()
    _make(calls, tmp_path).run()
    assert calls.done == [(False, "Administrator permission was declined, so the card was not touched.")]
    assert not (tmp_path / "written.json").exists()


def test_no_prompt_possible_is_a_plain_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(ef, "_spawn_elevated_helper", lambda ipc: None)
    monkeypatch.setattr(ep, "needs_elevated_job", lambda: True)
    calls = _Calls()
    _make(calls, tmp_path).run()
    assert calls.done == [(False, "Windows could not be asked for administrator permission, so the card was "
                                  "not touched.")]


def test_an_elevated_or_non_windows_run_keeps_the_pipeline_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(ep, "needs_elevated_job", lambda: False)
    calls = _Calls()
    p = _make(calls, tmp_path)
    assert type(p).__name__ == "FakePipeline"
    monkeypatch.undo()
    monkeypatch.setattr(ep.sys, "platform", "linux")
    assert ep.needs_elevated_job() is False


def test_other_factories_are_never_wrapped(tmp_path, monkeypatch):
    monkeypatch.setattr(ep, "needs_elevated_job", lambda: True)
    maker = FakeMaker()
    maker.make_extract_pipeline = maker.make_direct_ssd_write_pipeline
    calls = _Calls()
    p = ep.make_pipeline(maker, "make_extract_pipeline", ("x.img", str(tmp_path)), {}, calls.log, calls.phase,
                         calls.prog, calls.fin)
    assert type(p).__name__ == "FakePipeline"


def test_the_app_side_counts_the_conversions_and_the_helper_the_card_work(tmp_path, monkeypatch):
    # PAD-2610: the checks and conversions before the card work are the bar's first steps, counted on this side; from
    # `run` on the helper's own plan is the only one, and its bar and step numbers go on from where this side got to
    monkeypatch.setattr(ep, "needs_elevated_job", lambda: True)
    monkeypatch.setattr(ef, "_spawn_elevated_helper", lambda ipc: None)
    calls = _Calls()
    p = _make(calls, tmp_path)

    class Plan:
        fraction, number = 0.4, 2

    class Adapter:
        over, plan = False, Plan()

        def close(self):
            self.over = True
    staging = Adapter()
    object.__setattr__(p._shadow, "begin_plan", lambda: staging)
    assert p.begin_plan() is staging
    for name in ("use_plan", "end_plan", "plan_step", "plan_skip"):
        assert not hasattr(p, name), "a plan started on the app side's copy never sees the run"
    p.run()
    assert staging.over, "its watchdog would creep the bar against the helper's"
    del calls.progress[:]
    p._dispatch({"cb": "progress", "a": [10, 100, "a"]})
    p._dispatch({"cb": "progress", "a": [50, 100, "b"]})
    p._dispatch({"cb": "progress", "a": [100, 100, "c"]})
    assert [c[0] for c in calls.progress] == [46, 70, 100]
    steps = []
    p.set_step_cb(lambda *a: steps.append(a))
    p._dispatch({"cb": "step", "a": [1, 4, "Checking the card", 0]})
    assert steps == [(3, 6, "Checking the card", 0)]


def test_arguments_cross_as_json():
    value = {"names": frozenset({"z", "a"}), "path": Path("C:/x"), "t": (1, 2), "none": None}
    back = ep._decode(ep._encode(value))
    assert back == {"names": frozenset({"a", "z"}), "path": str(Path("C:/x")), "t": [1, 2], "none": None}


def test_partial_lines_wait_for_the_next_read(tmp_path):
    f = tmp_path / "events.jsonl"
    f.write_bytes(b'{"a": 1}\n{"b"')
    lines, off = ep._read_new_lines(str(f), 0)
    assert lines == ['{"a": 1}'] and off == 9
    with open(f, "ab") as h:
        h.write(b': 2}\n')
    lines, off = ep._read_new_lines(str(f), off)
    assert lines == ['{"b": 2}']


def test_the_restart_is_gone():
    from pinball_decryptor.core import admin
    assert not hasattr(admin, "relaunch_as_admin") and not hasattr(admin, "restart_args")
    src = (ROOT / "pinball_decryptor" / "app.py").read_text(encoding="utf-8")
    assert "def restart_as_admin" not in src and "_confirm_admin_for_ssd" not in src
