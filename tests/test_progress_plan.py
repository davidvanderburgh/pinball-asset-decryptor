"""DragonRR (2026-12-07): "the progress bar ... work out a plan for making it properly reflect progress! - no long delays
where there is no movement whilst work is being done."  PR 1 of PLAN-progress-bar.md: core/progress_plan.py and the
footer's step line."""
import pytest

from pinball_decryptor.core import progress_plan as PP
from pinball_decryptor.core.pipeline_base import BasePipeline

STEPS = [("read", "Reading the card", 10), ("decode", "Decoding sounds", 60), ("check", "Checksums", 30)]


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _plan(times=None, steps=STEPS, clock=None):
    bars, lines = [], []
    p = PP.ProgressPlan("test-run", steps, lambda d, t, w="": bars.append((d, t, w)),
                        step_cb=lambda *a: lines.append(a), times=times, clock=clock or Clock())
    return p, bars, lines


def test_the_shares_add_up_and_follow_the_guesses():
    s = PP.shares(STEPS)
    assert sum(s) == pytest.approx(1.0)
    assert s == pytest.approx([0.1, 0.6, 0.3])


def test_the_bar_never_goes_back_over_steps():
    p, bars, lines = _plan()
    p.step("read")
    p.count(5, 10)
    p.count(10, 10)
    p.step("decode")                         # each step's own count starts at 0, the bar does not
    p.count(0, 100)
    p.count(50, 100, "Decoding sound 50/100")
    p.count(20, 100)                         # a step that counts back does not move the bar back
    p.step("check")
    p.count(1, 2)
    done = [d for d, _t, _w in bars]
    assert done == sorted(done)
    # half the counts of the last step: half of the way to where its last count goes (the rest is its tail, PR 4)
    assert bars[-1][0] == pytest.approx(1000 * (p._start[2] + p.share[2] * 0.5 * p.count_top()), abs=1)
    assert lines[-1] == (3, 3, "Checksums", round(50 * p.count_top()))
    assert ("Decoding sound 50/100") in [w for _d, _t, w in bars]


def test_a_step_passed_over_counts_as_done():
    p, bars, _ = _plan()
    p.step("read")
    p.step("check")                          # no sounds this time
    assert bars[-1][0] == pytest.approx(700, abs=1)
    assert p.step("decode") is False         # no going back - and never an error that stops the run
    assert p.step("no such step") is False
    assert bars[-1][0] == pytest.approx(700, abs=1)


def test_pulse_creeps_but_never_reaches_the_steps_end():
    clock = Clock()
    p, bars, lines = _plan(clock=clock)
    p.step("read")
    p.step("decode")
    p.pulse("Decoding music banks", expect_s=60)
    for t in (10, 60, 600, 6000):
        clock.t = t
        p._tick()
    end_of_decode = 700
    assert bars[-1][0] < end_of_decode
    assert bars[-1][0] >= 100 + 600 * PP.PULSE_CAP - 1
    # a step already near its end still creeps
    q, qbars, _ = _plan(clock=clock)
    q.step("decode")
    q.count(99, 100)
    held = qbars[-1][0]
    q.pulse("Decoding music banks", expect_s=60)
    clock.t += 60
    q._tick()
    assert held < qbars[-1][0] < 700
    q.close()
    assert bars[-1][2] == "Decoding music banks · 1:40:00"
    p.close()


def test_a_count_after_a_pulse_keeps_the_bar_where_it_was():
    clock = Clock()
    p, bars, _ = _plan(clock=clock)
    p.step("decode")
    p.pulse("Working", expect_s=10)
    clock.t = 10
    p._tick()
    high = bars[-1][0]
    p.count(1, 100)                          # an early count does not pull the bar back: counting goes on from there
    assert high <= bars[-1][0] <= high + 10
    p.close()


def test_the_times_are_kept_and_size_the_next_run(tmp_path):
    times = PP.StepTimes(str(tmp_path / "times.json"))
    clock = Clock()
    p, _, _ = _plan(times=times, clock=clock)
    p.step("read")
    clock.t = 10
    p.step("decode")
    clock.t = 30                             # sounds took 20 s, not 6x reading
    p.step("check")
    clock.t = 100                            # checksums took 70 s
    took = p.finish()
    assert took == {"read": 10, "decode": 20, "check": 70}
    assert times.seconds("test-run") == {"read": 10, "decode": 20, "check": 70}
    p2, _, _ = _plan(times=times)
    assert p2.share == pytest.approx([0.1, 0.2, 0.7])


def test_a_new_step_is_sized_against_the_learned_ones(tmp_path):
    times = PP.StepTimes(str(tmp_path / "times.json"))
    times.record("test-run", {"read": 20, "decode": 120})         # 2 s a share point, both
    steps = STEPS + [("project", "Project", 10)]
    p, _, _ = _plan(times=times, steps=steps)
    # check and project have no times: 30 and 10 points at 2 s a point = 60 s and 20 s
    assert p.share == pytest.approx([20 / 220, 120 / 220, 60 / 220, 20 / 220])


def test_only_the_last_runs_are_kept(tmp_path):
    times = PP.StepTimes(str(tmp_path / "times.json"))
    for s in (100, 1, 2, 3, 4, 5):
        times.record("k", {"a": s})
    assert times.load()["k"]["a"] == [1, 2, 3, 4, 5]
    assert times.seconds("k") == {"a": 4}                # the median of the latest 3


def test_a_failed_run_keeps_no_times(tmp_path):
    times = PP.StepTimes(str(tmp_path / "times.json"))
    p, _, _ = _plan(times=times)
    p.step("read")
    p.finish(record=False)
    assert times.load() == {}


def test_bad_plans_are_refused():
    with pytest.raises(ValueError):
        PP.ProgressPlan("k", [], lambda *a: None, times=None)
    with pytest.raises(ValueError):
        PP.ProgressPlan("k", [("a", "A", 1), ("a", "B", 1)], lambda *a: None, times=None)
    p, _, _ = _plan()
    with pytest.raises(RuntimeError):
        p.count(1, 2)


def test_a_pipeline_hands_its_plan_the_footer_hooks():
    bars, lines = [], []
    pipe = BasePipeline(lambda *a: None, lambda *a: None, lambda d, t, w="": bars.append(d), lambda *a: None)
    plan = pipe.progress_plan("k", STEPS, times=None)
    plan.step("read")                        # no step hook yet: the bar still moves
    pipe.set_step_cb(lambda *a: lines.append(a))
    plan.step("decode", "Decoding")
    assert bars == [0, 100] and lines == [(2, 3, "Decoding sounds", 0)]


def _adapter(clock):
    p, bars, lines = _plan(clock=clock)
    return PP.PhaseAdapter(p, watch=False), p, bars, lines


def test_chips_and_plain_counts_make_one_forward_bar():
    clock = Clock()
    a, p, bars, lines = _adapter(clock)
    a.phase(0)
    a.progress(1, 1, "Read")
    a.phase(1)
    a.progress(100, 100, "Derive")          # first job of the step
    after_first = bars[-1][0]
    a.progress(15, 100, "Decoding sound 1")  # the next job counts again: a new job, not a step back
    a.progress(100, 100, "Decoding sound 2534")
    a.phase(2)
    done = [d for d, _t, _w in bars]
    assert done == sorted(done)
    assert after_first < bars[-2][0] < 700   # the second job moved the bar on, inside the step
    assert lines[-1][:3] == (3, 3, "Checksums")
    a.stop()


def test_a_slice_of_the_old_bar_reads_as_the_steps_own():
    clock = Clock()
    p, bars, lines = _plan(clock=clock)
    a = PP.PhaseAdapter(p, watch=False, ranges={1: (0.05, 0.13)})
    a.phase(1)
    a.progress(9, 100, "Extracting video 329/658")   # half way through 5-13
    assert lines[-1][3] == 50                          # one slice, ending before the old bar's end: the whole step
    a.stop()


def test_a_first_job_can_leave_room_for_what_follows():
    clock = Clock()
    p, bars, lines = _plan(clock=clock)
    a = PP.PhaseAdapter(p, watch=False, ranges={1: (0.15, 1.0, 0.3)})
    a.phase(1)
    a.progress(15, 100, "")                            # the engine's "15 of 100" as the step opens: not a job yet
    clock.t = 5
    a.check_quiet()                                    # quiet before its first count: it pulses a little
    clock.t = 6
    p._tick()
    a.progress(100, 100, "Decoding sound 2534/2534")
    assert lines[-1][3] == 30                          # the music banks after it still have the other 70%
    a.stop()


def test_a_quiet_step_starts_to_move_on_its_own():
    clock = Clock()
    a, p, bars, _ = _adapter(clock)
    a.phase(1)
    a.progress(100, 100, "Decoding sound 2534/2534")
    held = bars[-1][0]
    clock.t = 1.0
    a.check_quiet()
    assert bars[-1][0] == held               # under 2 s: still
    clock.t = 3.0
    a.check_quiet()
    clock.t = 30.0
    p._tick()
    assert bars[-1][0] > held and bars[-1][0] < 700
    assert bars[-1][2].startswith("Decoding sound 2534/2534 · ")
    a.progress(1, 44, "Music bank 1 of 44")  # counting again picks up from where the pulse got to
    assert bars[-1][0] >= bars[-2][0]
    a.stop()


def test_a_pause_inside_a_job_keeps_the_jobs_room():
    clock = Clock()
    p, bars, lines = _plan(clock=clock)
    a = PP.PhaseAdapter(p, watch=False, ranges={1: (0.15, 1.0, 0.3)})
    a.phase(1)
    a.progress(40, 100, "Decoding sound 700/2534")
    clock.t = 3
    a.check_quiet()                                    # a pause in the middle: the watchdog creeps
    clock.t = 6
    p._tick()
    for n in range(41, 101):                           # then it counts on to its end
        a.progress(n, 100, "Decoding sound")
    assert lines[-1][3] <= 31                          # the job ends at its 30%, the music banks keep the rest
    a.stop()


def test_a_last_count_just_after_a_pulse_does_not_leap():
    clock = Clock()
    p, bars, lines = _plan(clock=clock)
    a = PP.PhaseAdapter(p, watch=False, ranges={1: (0.15, 1.0, 0.3)})
    a.phase(1)
    a.progress(99, 100, "Decoding sound 2524/2534")
    clock.t = 3
    a.check_quiet()                                    # 2 s quiet: it pulses
    a.progress(100, 100, "Decoding sound 2534/2534")   # then the last count
    assert lines[-1][3] <= 31                          # not the room the music banks need
    a.stop()


def test_new_words_on_a_still_bar_do_not_hide_it():
    clock = Clock()
    a, p, bars, _ = _adapter(clock)
    a.phase(1)
    a.progress(50, 100, "Texture 1/897")
    held = bars[-1][0]
    for i, t in enumerate((1.0, 2.5, 4.0)):            # the words change every second, the count does not
        clock.t = t
        a.progress(50, 100, "Texture %d/897" % (i + 2))
        a.check_quiet()
    clock.t = 20
    p._tick()
    assert bars[-1][0] > held                          # it crept
    assert bars[-1][2].startswith("Texture 4/897 · ")  # with the newest words
    a.stop()


def test_no_count_known_pulses():
    clock = Clock()
    a, p, bars, _ = _adapter(clock)
    a.phase(0)
    a.progress(0, 0, "Generating checksums...")
    clock.t = 20
    p._tick()
    assert 0 < bars[-1][0] < 100
    a.stop()


def test_a_pipeline_plans_its_chips_and_keeps_the_times(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PROGRESS_TIMES", str(tmp_path / "t.json"))
    bars, said = [], []
    pipe = BasePipeline(lambda *a: None, lambda *a: None, lambda d, t, w="": bars.append(d),
                        lambda ok, msg: said.append((ok, msg)))
    pipe.plan_phases("k", [("A", 1), ("B", 1)], watch=False)
    pipe._set_phase(0)
    pipe._progress(5, 10)
    pipe._set_phase(1)
    pipe._done(True, "fine")
    assert said == [(True, "fine")] and bars[-1] == PP.SCALE
    assert set(PP.StepTimes().seconds("k")) == {"0", "1"}


def test_a_failed_pipeline_keeps_no_times(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PROGRESS_TIMES", str(tmp_path / "t.json"))
    pipe = BasePipeline(lambda *a: None, lambda *a: None, lambda *a: None, lambda *a: None)
    pipe.plan_phases("k", [("A", 1)], watch=False)
    pipe._set_phase(0)
    pipe._done(False, "broke")
    assert PP.StepTimes().load() == {}


def test_a_watched_step_creeps_only_to_the_next_count():
    clock = Clock()
    bars, lines = [], []
    p = PP.ProgressPlan("k", STEPS, lambda d, t, w="": bars.append(d), step_cb=lambda *a: lines.append(a),
                        times=None, clock=clock, watch=True)
    p.step("decode")
    for i in range(1, 5):                    # banks finish every 10 s: 4 of 44
        clock.t = 10.0 * i
        p.count(i, 44, "Music mode files: bank %d of 44" % i)
    at4 = lines[-1][3]
    clock.t = 45
    p.check_quiet()                          # quiet for 5 s: it creeps
    clock.t = 400                            # a long wait for bank 5
    p._tick()
    assert at4 < lines[-1][3] <= round(5 / 44 * 100)   # never past where bank 5 will put it
    p.count(5, 44)
    assert lines[-1][3] == round(5 / 44 * 100)
    p.close()


def test_the_old_progress_call_counts_or_creeps():
    clock = Clock()
    p, bars, _ = _plan(clock=clock)
    p.progress(0, 0, "Reading the sound directory")   # no step yet: the first one, creeping
    clock.t = 30
    p._tick()
    assert 0 < bars[-1][0] < 100
    p.step("decode")
    p.progress(50, 100, "half")
    assert bars[-1][0] == round(1000 * (p._start[1] + p.share[1] * 0.5 * p.count_top())) and bars[-1][2] == "half"
    p.close()


def test_a_step_with_no_time_yet_creeps_on_its_guess(tmp_path):
    times = PP.StepTimes(str(tmp_path / "t.json"))
    times.record("test-run", {"read": 20})            # read: guessed 10, took 20 - steps run twice their guesses
    clock = Clock()
    p, bars, lines = _plan(times=times, clock=clock)
    assert p.guess_seconds("read") == 20
    assert p.guess_seconds("decode") == 120           # 60 guessed, at twice
    p.step("decode")
    p.pulse("Music")
    clock.t = 30
    p._tick()
    assert lines[-1][3] < 25                           # 30 s of an expected 120: about a fifth, not most of it
    p.close()


def test_a_pipeline_run_inside_another_keeps_plain_progress(tmp_path, monkeypatch):
    """PR #74 review: the flash's "keep my network settings" Write runs inside the flash (its ``_run`` called
    directly), so a plan's watchdog would outlive a failure there and its times would pass for a whole Write's."""
    monkeypatch.setenv("PAD_PROGRESS_TIMES", str(tmp_path / "t.json"))
    bars = []
    pipe = BasePipeline(lambda *a: None, lambda *a: None, lambda d, t, w="": bars.append((d, t)), lambda *a: None)
    pipe.plan_progress = False
    assert pipe.plan_phases("k", [("A", 1), ("B", 1)]) is None
    assert pipe._phase_plan is None
    pipe._set_phase(0)
    pipe._progress(5, 10)
    pipe._done(True, "fine")
    assert bars == [(5, 10)]
    assert PP.StepTimes().load() == {}


def test_the_flash_runs_its_inner_write_without_a_plan():
    import inspect
    from pinball_decryptor.plugins.stern import pipeline as SP
    src = inspect.getsource(SP.SternFlashImagePipeline)
    assert "inner = SternWritePipeline(" in src and "inner.plan_progress = False" in src


def test_the_step_line_has_one_tooltip():
    """The step ETA has its own tooltip, so the line around it carries none (PAD-293: never two at once)."""
    import os
    js = open(os.path.join(os.path.dirname(PP.__file__), "..", "webui", "static", "js", "shell.js"),
              encoding="utf-8").read()
    assert '<div class="lstep">' in js and 'class="lstep" title' not in js


def test_a_new_step_does_not_keep_the_last_steps_words():
    """PR #74 review: on a real Extract the line under "Extract video" read "Reading image.bin · 0:02" for 5 s."""
    clock = Clock()
    said = []
    plan = PP.ProgressPlan("k", [("0", "Locate", 1), ("1", "Extract video", 1)],
                           lambda d, t, w="": said.append(w), times=None, clock=clock)
    ad = PP.PhaseAdapter(plan, watch=False)
    ad.phase(0)
    ad.progress(5, 10, "Reading image.bin")
    ad.phase(1)
    assert said[-1] == "Extract video"
    clock.t += PP.QUIET_S + 1
    ad.check_quiet()
    assert said[-1].startswith("Extract video · ") and "image.bin" not in said[-1]
    ad.phase(1)                                         # the same chip again keeps the words it has
    ad.progress(1, 10, "Extracting video 1/658")
    ad.phase(1)
    assert "Extracting video 1/658" in said[-1]
    ad.stop()


def _audio_run(times, clock, banks):
    """One run of a two-step plan whose second step is the Stern "Decode audio": sounds counted as 15-100 of an
    old bar, planned to fill 30% of the step, then (when *banks*) music banks counting 0-100 again."""
    plan = PP.ProgressPlan("k", [("0", "Images", 1), ("1", "Decode audio", 1)], lambda *a: None, times=times,
                           clock=clock)
    ad = PP.PhaseAdapter(plan, watch=False, ranges={1: (0.15, 1.0, 0.3)})
    ad.phase(0)
    clock.t += 10
    ad.phase(1)
    seen = []
    for i in range(0, 101, 10):                         # the sounds: 10 s
        clock.t += 1
        ad.progress(15 + int(i * 0.85), 100, "Decoding sound")
        seen.append(plan._step_frac)
    if banks:
        for i in range(10, 101, 10):                    # the banks: 30 s
            clock.t += 3
            ad.progress(i, 100, "Decoding music bank")
    ad.stop()
    plan.finish(record=True)
    return seen


def test_the_first_jobs_share_of_a_step_is_learned(tmp_path):
    """PR #74 review: a stock Godzilla LE has no music banks, so its sounds are all of "Decode audio"; held to the
    planned 30% the bar leapt at the step's end and the step's time-left read five times too long."""
    times = PP.StepTimes(str(tmp_path / "t.json"))
    clock = Clock()
    first = _audio_run(times, clock, banks=False)
    assert abs(first[-1] - 0.3) < 0.01                  # no times yet: the planned 30%
    assert times.seconds("k")["1.first"] == 1.0
    second = _audio_run(times, clock, banks=False)
    assert abs(second[-1] - PP.FIRST_ROOM_CAP) < 0.01   # learned: the sounds fill the step, short of its very end
    times = PP.StepTimes(str(tmp_path / "banks.json"))
    _audio_run(times, clock, banks=True)
    assert 0.2 < times.seconds("k")["1.first"] < 0.35   # 10 s of sounds in a 40 s step


def test_a_second_job_that_only_talks_still_leaves_the_first_its_share(tmp_path):
    """On a real Extract "Extract images" counts its pictures (13-15 of the old bar) in 2 s, then names 897 textures
    and 194 Radium pictures for 40 s with the count standing at 15: the first job is the 2 s, not the step."""
    times = PP.StepTimes(str(tmp_path / "t.json"))
    clock = Clock()
    plan = PP.ProgressPlan("k", [("0", "Extract images", 1)], lambda *a: None, times=times, clock=clock)
    ad = PP.PhaseAdapter(plan, watch=False, ranges={0: (0.13, 0.15, 0.3)})
    ad.phase(0)
    for i in (13, 14, 15):
        clock.t += 1
        ad.progress(i, 100, "Extracting image")
    for n in range(40):
        clock.t += 1
        ad.progress(15, 100, "Texture %d/897" % n)
        ad.check_quiet()
    ad.stop()
    plan.finish(record=True)
    assert times.seconds("k")["0.first"] < 0.1


def test_a_failed_run_keeps_no_first_job_share(tmp_path):
    times = PP.StepTimes(str(tmp_path / "t.json"))
    clock = Clock()
    plan = PP.ProgressPlan("k", [("0", "Decode audio", 1)], lambda *a: None, times=times, clock=clock)
    ad = PP.PhaseAdapter(plan, watch=False, ranges={0: (0.15, 1.0, 0.3)})
    ad.phase(0)
    clock.t += 5
    ad.progress(50, 100)
    ad.stop()
    plan.close()
    assert times.load() == {}
def test_a_pipeline_run_again_starts_a_new_plan(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PROGRESS_TIMES", str(tmp_path / "t.json"))
    bars, said = [], []
    pipe = BasePipeline(lambda *a: None, lambda *a: None, lambda d, t, w="": bars.append(d),
                        lambda ok, msg: said.append(ok))
    first = pipe.use_plan("k", STEPS)
    first.step("check")
    pipe._done(True, "one")
    second = pipe.use_plan("k", STEPS)
    assert second is not first and first.over
    assert second.step("read") is True       # from the start again
    pipe._done(True, "two")
    assert said == [True, True]              # each end once
    second.close()


class _Store:
    def __init__(self):
        self.ns = {}

    def get(self, ns, key):
        return self.ns.get(ns, {}).get(key)

    def set(self, ns, **kw):
        self.ns.setdefault(ns, {}).update(kw)


def test_the_footer_takes_the_step():
    from pinball_decryptor.webui import window as W

    cls = next(v for v in vars(W).values() if isinstance(v, type) and hasattr(v, "set_step"))
    win = cls.__new__(cls)
    win.ctx = type("C", (), {"store": _Store()})()
    win.set_step(2, 7, "Decoding sounds", 140)
    f = win.ctx.store.get("shell", "footer")
    assert (f["step_no"], f["step_of"], f["step_label"], f["step_pct"]) == (2, 7, "Decoding sounds", 100)


def test_the_page_draws_the_step_line():
    import os
    js = open(os.path.join(os.path.dirname(PP.__file__), "..", "webui", "static", "js", "shell.js"),
              encoding="utf-8").read()
    for bit in ("step_no", "step_of", "step_label", "step_pct", "Step ${f.step_no} of ${f.step_of}", "step ETA"):
        assert bit in js


MUSIC = [("read", "Reading the card", 10), ("sounds", "Decoding sounds", 40), ("music", "Music mode files", 40),
         ("check", "Checksums", 10)]


def test_a_step_that_will_not_run_gives_its_share_to_the_steps_that_do():
    """PR #75 review: a stock card has no music modes' banks; told so early, the bar does not sit short of that
    step and then jump over it at the end, and "step N of M" counts only the steps that run."""
    p, bars, lines = _plan(steps=MUSIC)
    p.step("read")
    p.count(10, 10)
    p.skip("music")
    assert lines[-1][:2] == (1, 3)
    p.step("sounds")
    for i in range(0, 101, 10):
        p.count(i, 100)
    end_of_sounds = bars[-1][0]
    p.step("check")
    assert lines[-1][:3] == (3, 3, "Checksums")
    assert bars[-1][0] - end_of_sounds < 50            # under 5% of the bar: no jump over the passed step
    p.count(1, 1)
    p.finish()
    done = [d for d, _t, _w in bars]
    assert done == sorted(done) and done[-1] == 1000


def test_skipping_a_step_already_running_or_unknown_changes_nothing():
    p, bars, lines = _plan(steps=MUSIC)
    p.step("sounds")
    p.count(50, 100)
    before = list(p.share)
    p.skip("sounds")
    p.skip("read")
    p.skip("no-such-step")
    assert list(p.share) == before
    p.skip("music", "check")                           # nothing left after it: the step running takes the rest
    p.count(100, 100)
    assert bars[-1][0] == 1000 - 1000 * PP.TAIL_BAR       # all but the tail (PR 4)
    p.finish()
    assert bars[-1][0] == 1000


def test_the_estimate_is_the_median_of_the_latest_three_runs(tmp_path):
    """PR 4: two slow runs (another job on the PC) took three clean runs to forget with the median of 5 - the Heisei
    Extract's ETA ran 25% high.  The latest 3 forget them after two, and still ignore one odd run."""
    st = PP.StepTimes(str(tmp_path / "t.json"))
    for secs in (430, 370, 233, 230):
        st.record("k", {"music": secs})
    assert st.seconds("k")["music"] == 233
    st.record("k", {"music": 900})                       # one odd run
    assert st.seconds("k")["music"] == 233
    assert len(st.load()["k"]["music"]) == PP.KEEP_RUNS


def test_the_footer_bar_takes_tenths_and_shows_whole_percent():
    """PR 4: a creep inside a long step moves the bar in fractions; whole percent hid it (21 s at 57%)."""
    import os
    from pinball_decryptor.webui import window
    got = []
    w = window.WebWindow.__new__(window.WebWindow)
    w.cb = {}                                           # no app listening for the taskbar button (PAD-2291)
    w._set_footer = lambda **kw: got.append(kw)
    w.set_status = lambda text: None
    w.set_progress(573, 1000)
    assert got[-1]["pct"] == 57.3
    w.set_progress(1000, 1000)
    assert got[-1]["pct"] == 100.0
    js = open(os.path.join(os.path.dirname(PP.__file__), "..", "webui", "static", "js", "shell.js"),
              encoding="utf-8").read()
    assert "const whole = pct == null ? null : Math.floor(pct);" in js and 'whole + "%"' in js


def test_a_step_that_goes_on_after_its_last_count_creeps_through_its_tail():
    """PR 4: the Write's grown sound bank counted every sound, then re-pointed the play tables for 30 s - the step
    sat at 100% with nothing on screen moving.  Its last count now leaves a tail the watchdog creeps through, with the
    time spent added to the words."""
    clock = Clock()
    bars, lines = [], []
    p = PP.ProgressPlan("k", STEPS, lambda d, t, w="": bars.append((d, w)), step_cb=lambda *a: lines.append(a),
                        times=None, clock=clock, watch=True)
    p.step("decode")
    for i in range(1, 11):
        clock.t = float(i)
        p.count(i, 10, "Deriving the grown sound bank")
    p.say("Re-pointing the game's play tables")
    at_last = bars[-1][0]
    assert lines[-1][3] < 100                          # the last count leaves the tail
    clock.t = 13
    p.check_quiet()
    for t in (15, 20, 30, 40):
        clock.t = t
        p._tick()
    assert bars[-1][0] > at_last and bars[-1][1].startswith("Re-pointing the game's play tables · ")
    assert bars[-1][0] < round(1000 * (p._start[1] + p.share[1]))    # never past the step's end
    p.close()


def test_a_big_step_leaves_a_tail_of_at_most_one_percent_of_the_bar():
    p, bars, _ = _plan()
    p.step("decode")                                   # 60% of the bar: 8% of it would be 4.8%, so 1%
    assert p.share[1] * (1 - p.count_top()) == pytest.approx(PP.TAIL_BAR)
    p.step("check")                                    # 30%: 8% of it would be 2.4%, so 1%
    assert p.share[2] * (1 - p.count_top()) <= PP.TAIL_BAR + 1e-9


def test_a_step_counting_bytes_creeps_a_usual_count_on():
    """PR 4: the Extract's music banks count bytes (PR 2), so "one more count" was one byte and the creep's ceiling
    sat on the bar - 21 s still inside one big bank.  The next count is now expected one usual step on."""
    clock = Clock()
    bars = []
    p = PP.ProgressPlan("k", STEPS, lambda d, t, w="": bars.append(d), times=None, clock=clock, watch=True)
    p.step("decode")
    total = 44 * 5_000_000
    for i in range(1, 8):
        clock.t = 10.0 * i
        p.count(i * 5_000_000, total, "Music mode files: bank %d of 44" % i)
    at7 = bars[-1]
    clock.t = 75
    p.check_quiet()
    clock.t = 90
    p._tick()
    assert bars[-1] - at7 >= 5                          # half a percent and more of the bar in 15 s
    p.count(8 * 5_000_000, total)
    assert bars[-1] >= max(bars[:-1])                   # and the next count still moves it on, never back
    p.close()


# --- PAD-2296: a lamp per step, and one flash of them all when the run is done -----------------------------------------
def _window():
    from pinball_decryptor.webui import window as W

    cls = next(v for v in vars(W).values() if isinstance(v, type) and hasattr(v, "set_step"))
    win = cls.__new__(cls)
    win.ctx = type("C", (), {"store": _Store()})()
    win._running = False
    win.cb = {}
    win._phases = {"multiboot": ("Read", "Copy", "Check")}
    win._phase_index = {}
    return win, lambda: win.ctx.store.get("shell", "footer")


def test_a_planned_run_that_is_done_lights_one_lamp_per_step():
    win, foot = _window()
    win.set_step(30, 30, "Putting the project on the card", 100)
    win.lamps_ready()
    assert foot()["lamps_done"]["n"] == 30


def test_a_run_without_a_plan_has_a_lamp_per_step_chip():
    win, foot = _window()
    win._set_footer(phases=["Write image", "Verify card"], index=1)
    win.lamps_ready()
    assert foot()["lamps_done"]["n"] == 2


def test_a_run_that_named_no_step_has_no_lamps():
    win, foot = _window()
    win._set_footer(phases=["Detect", "Extract"], index=-1)
    win.lamps_ready()
    assert not foot().get("lamps_done")


def test_the_card_check_after_an_extract_leaves_the_finished_lamps():
    win, foot = _window()
    win.set_step(5, 5, "Checksums", 100)
    win.lamps_ready()
    win.set_progress(1, 1)
    win.set_task(True, "Checking the card")
    win.set_task(False, "Completed at 2:45 PM")
    assert foot()["lamps_done"]["n"] == 5 and foot()["pct"] == 100


def test_a_later_task_or_a_reset_bar_puts_the_lamps_out():
    win, foot = _window()
    for clear in (lambda: win.set_task(True, "Comparing"), lambda: win._set_footer(pct=0)):
        win._set_footer(lamps_done={"n": 5, "at": 1.0})
        clear()
        assert foot()["lamps_done"] is None


def test_multi_boot_lights_its_lamps_at_the_end_and_drops_them_on_the_next_build():
    win, foot = _window()
    win.set_multiboot_phase(1)
    assert foot()["lamps_done"] is None
    win.set_multiboot_phase(-1)
    assert foot()["lamps_done"]["n"] == 3
    win.set_multiboot_phase(0)
    assert foot()["lamps_done"] is None


def test_the_lamps_hold_still_under_reduced_motion():
    import os
    import re
    css = open(os.path.join(os.path.dirname(PP.__file__), "..", "webui", "static", "css", "app.css"),
               encoding="utf-8").read()
    still = "".join(re.findall(r"@media \(prefers-reduced-motion: reduce\) \{(.*?)\n", css)) \
        + "".join(re.findall(r"@media \(prefers-reduced-motion: reduce\) \{\n.*?\n\}", css, re.S))
    for moving in (".bsteps.mini li.now i", ".bsteps.mini.jackpot li i", "html:has(.bsteps.jackpot) .scrim"):
        assert re.search(re.escape(moving) + r"[^{}]*\{ animation: none; \}", still), moving


def test_only_a_run_that_ended_well_flashes(tmp_path, monkeypatch):
    import pinball_decryptor.app as app_mod
    from tests.webui_harness import web_app

    for name in ("showinfo", "showerror", "showwarning"):
        monkeypatch.setattr(app_mod.messagebox, name, lambda *a, **k: None)
    with web_app(tmp_path, mfr="stern") as w:
        def end(success, cancelled):
            w.window.set_running(True, mode="extract")
            assert w.window._footer().get("lamps_done") is None        # a new run starts dark
            w.app._active_mode = "extract"
            w.app._cancel_requested = cancelled
            w.window.set_step(5, 5, "Checksums", 100)
            w.app._on_done(success, "done")
            return w.window._footer().get("lamps_done")
        assert w.run(lambda: end(True, False))["n"] == 5
        assert w.run(lambda: end(False, False)) is None
        assert w.run(lambda: end(True, True)) is None
