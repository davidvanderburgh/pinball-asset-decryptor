"""DragonRR (2026-12-07): "no long delays where there is no movement whilst work is being done" - PR 3 of
PLAN-progress-bar.md, the Stern Spike 2 Write.  The Write showed "Starting..." while the Replace tabs' files were
converted (the code itself says that can take an hour), one "Re-encode" chip for the whole build, and sat at 96% while
the card was copied, resized and filled.  The Write now names each stage it runs, and the conversions and the card
copy count."""
import inspect
import re
import threading

import pytest

from pinball_decryptor import app as A
from pinball_decryptor.core import progress_plan as PP
from pinball_decryptor.plugins.stern import engine
from pinball_decryptor.plugins.stern import pipeline as P


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_a_step_reads_its_slice_of_the_old_bar():
    lines = []
    p = PP.ProgressPlan("k", [("music", "Music banks", 10, (85, 90)), ("encode", "Sounds", 10, (None, 75))],
                        lambda *a: None, step_cb=lambda *a: lines.append(a), times=None, clock=Clock())
    p.step("music")
    p.progress(87.5, 100, "half way")
    assert lines[-1][3] == round(50 * p.count_top())    # the step's last count leaves its tail (PR 4)
    p.close()
    q = PP.ProgressPlan("k", [("encode", "Sounds", 10, (None, 75))], lambda *a: None,
                        step_cb=lambda *a: lines.append(a), times=None, clock=Clock())
    q.step("encode")
    q.progress(31, 100, "first")             # the sounds start at 31 on a build that grows the bank, 10 on one that
    assert lines[-1][3] == 0                 # does not: the step counts from wherever its first count is
    q.progress(53, 100, "half")
    assert lines[-1][3] == round(50 * q.count_top())
    q.close()


def test_every_stage_the_engine_names_is_a_write_step_in_run_order():
    src = inspect.getsource(engine._compute_patches_inner) + inspect.getsource(engine.write_image)
    named = re.findall(r'_step\("([a-z_]+)"\)', src)
    keys = [st[0] for st in P.SternWritePipeline.PLAN_STEPS]
    assert named and set(named) <= set(keys)
    # the engine writes the card one of two ways, each starting at "patch": the last build updated in place, or a whole
    # build.  A Write runs one of them, so each is in order by itself.
    at = [i for i, k in enumerate(named) if k == "patch"]
    assert len(at) == 2
    update, whole = named[at[0]:at[1]], named[at[1]:]
    assert "runtime" in update and "copy_in" in whole
    for way in (update, whole):
        order = [keys.index(k) for k in dict.fromkeys(named[:at[0]] + way)]
        assert order == sorted(order), "the engine names its stages in the order of the Write's steps"


def test_the_step_hook_never_fails_a_build_and_is_per_thread():
    said = []
    engine._STEP.cb = said.append
    try:
        engine._step("encode")
        seen = []
        t = threading.Thread(target=lambda: seen.append(getattr(engine._STEP, "cb", None)))
        t.start()
        t.join()
        assert said == ["encode"] and seen == [None]       # another thread (the card copy) has none

        def broken(key):
            raise RuntimeError("the footer went away")
        engine._STEP.cb = broken
        engine._step("music")                               # said nothing, failed nothing
    finally:
        engine._STEP.cb = None


def test_the_app_starts_the_plan_before_the_checks_and_counts_the_conversions():
    src = inspect.getsource(A.App._run_pipeline_with_audio)
    assert src.index('_plan_step("preflight")') < src.index("why = mfr.write_preflight(")
    for key in ("stage_audio", "stage_video", "stage_images"):
        assert '_plan_step("%s")' % key in src
    assert src.count("**counted") == 3
    assert src.count("_plan_off()") >= 3                    # a Write refused or canceled before it runs stops it


def test_the_pipeline_names_its_own_steps_and_clears_the_hook():
    src = inspect.getsource(P.SternWritePipeline)
    for key in ("detect", "clean", "project_prepare", "extras", "project"):
        assert 'self.plan.step("%s")' % key in src
    assert "hook.cb = self.plan.step" in src and "hook.cb = None" in src


def test_the_write_plan_is_started_once_and_again_for_a_new_run(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PROGRESS_TIMES", str(tmp_path / "t.json"))
    pipe = P.SternWritePipeline("a.raw", str(tmp_path), "out.raw", lambda *a, **k: None, lambda *a: None,
                                lambda *a, **k: None, lambda *a: None)
    first = pipe.begin_plan()
    assert pipe.begin_plan() is first
    first.close()
    assert pipe.begin_plan() is not first
    pipe.plan.close()


def test_the_flashs_own_write_keeps_plain_progress():
    """PR #74 review: the Write inside a flash (plan_progress off) is part of the flash's bar - its plan does nothing
    and its progress calls go straight through."""
    from pinball_decryptor.core.progress_plan import QuietPlan
    from pinball_decryptor.plugins.stern.pipeline import SternWritePipeline
    bars = []
    pipe = SternWritePipeline("in.raw", "proj", "out.raw", lambda *a, **k: None, lambda *a, **k: None,
                              lambda d, t, w="": bars.append((d, t)), lambda *a, **k: None)
    pipe.plan_progress = False
    raw = pipe._progress
    plan = pipe.begin_plan()
    assert isinstance(plan, QuietPlan) and pipe._progress is raw
    assert plan.step("detect") is False
    plan.skip("music")
    plan.count(1, 2)
    pipe._progress(5, 10)
    assert bars == [(5, 10)]


def test_a_conversion_that_raises_stops_the_plan():
    """PR #76 review: the app starts the plan before the conversions; one that raises must stop it, or the plan's
    watchdog creeps the bar on in the footer with nothing running."""
    stopped, steps = [], []

    class Plan:
        def step(self, key):
            steps.append(key)

        def progress(self, *a):
            pass

        def close(self):
            stopped.append(True)

    class Pipe:
        def begin_plan(self):
            return Plan()

    app = A.App.__new__(A.App)
    app.pipeline = Pipe()

    def boom(*a, **k):
        raise OSError("the encoder went away")
    app._stage_pending_audio = boom
    with pytest.raises(OSError):
        app._run_pipeline_with_audio("proj")
    assert steps == ["preflight", "stage_audio"] and stopped == [True]
