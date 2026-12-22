"""PAD-2278: picks are converted while the app is idle, so a build finds them
done; and nothing of it shows, or costs anything, anywhere else."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

from pinball_decryptor.core import (audio_slots, background, colour_profile,
                                    convert_ahead, image_slots, staged_changes,
                                    staged_originals, video_slots)
from pinball_decryptor.webui.early_convert import EarlyConverter, Job
from pinball_decryptor.webui.loop import UiLoop

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="needs ffmpeg")

MODULE = {"audio": audio_slots, "video": video_slots, "image": image_slots}
SCAN = {"audio": audio_slots.scan_audio_slots,
        "video": video_slots.scan_video_slots,
        "image": image_slots.scan_image_slots}
LEVEL = {"how": "rms", "project": 0}


def _ff(*args):
    subprocess.run([FFMPEG, "-y", "-v", "error", *map(str, args)], check=True)


def _sound(path, seconds, freq, rate=44100):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _ff("-f", "lavfi", "-i", f"sine=f={freq}:d={seconds}:r={rate}", path)


def _clip(path, seconds, size, color):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _ff("-f", "lavfi", "-i", f"testsrc=s={size}:d={seconds}:r=30",
        "-vf", f"drawbox=c={color}:t=20", "-pix_fmt", "yuv420p", path)


def _picture(path, size, color):
    from PIL import Image
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new("RGBA", size, color).save(path)


def _project(tmp_path, kind, n=2):
    """``(assets, staging)``: a freshly extracted project and picks."""
    from pinball_decryptor.core.checksums import generate_checksums
    assets, reps = str(tmp_path / "proj"), {}
    for i in range(n):
        ext = {"audio": "wav", "video": "mp4", "image": "png"}[kind]
        slot = os.path.join(assets, kind, f"s{i:02d}.{ext}")
        rep = str(tmp_path / "picks" / f"r{i:02d}.{ext}")
        if kind == "audio":
            _sound(slot, 0.3, 200 + i, 22050)
            _sound(rep, 0.6, 500 + i)
        elif kind == "video":
            _clip(slot, 0.5, "64x48", "red")
            _clip(rep, 0.8, "128x72", "blue")
        else:
            _picture(slot, (16, 12), (i, 0, 0, 255))
            _picture(rep, (40, 40), (0, 200, i, 255))
        reps[f"{kind}/s{i:02d}.{ext}"] = rep
    generate_checksums(assets)
    return assets, _staging(kind, assets, reps)


def _staging(kind, assets, reps, **more):
    slots = {s.rel_path: s for s in SCAN[kind](assets)}
    return dict(slots_by_rel=slots, assignments=reps, **more)


def _tree(assets, skip=(".write_cache",)):
    out = {}
    for folder, dirs, names in os.walk(assets):
        dirs[:] = [d for d in dirs if d not in skip]
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "rb") as f:
                out[os.path.relpath(path, assets)] = (
                    hashlib.md5(f.read()).hexdigest(),
                    os.stat(path).st_mtime_ns)
    return out


def _bytes(assets):
    return {rel: md5 for rel, (md5, _t) in _tree(assets).items()}


def _ahead(kind, assets, staging, **kw):
    kw.setdefault("cancel_cb", lambda: False)
    return convert_ahead.run(assets, {kind: staging},
                             convert_ahead.project_colour(assets, False), **kw)


def _build(kind, assets, staging):
    """What a build does: ``(adopted, converted, failures)``."""
    module, real, seen = MODULE[kind], MODULE[kind].stage_replacement, []

    def counted(slot, rep, *a, **kw):
        seen.append(slot.rel_path)
        return real(slot, rep, *a, **kw)
    adopted = convert_ahead.adopt(kind, assets, staging,
                                  colour_profile.active(assets))
    module.stage_replacement = counted
    try:
        _staged, failures = module.stage_replacements(assets_dir=assets,
                                                      **staging)
    finally:
        module.stage_replacement = real
    return adopted, len(seen), failures


OPTIONS = [("audio", {}), ("audio", {"trim_to_length": True}),
           ("audio", {"level_by_rel": {}, "level_rule": LEVEL}),
           ("video", {}), ("video", {"trim_to_length": True}),
           ("video", {"best_quality": True}), ("video", {"pin_byte_size": True}),
           ("image", {}), ("image", {"keep_size": {"image/s00.png"}})]


@needs_ffmpeg
@pytest.mark.parametrize("kind,options", OPTIONS)
def test_a_build_finds_them_converted_and_the_same(tmp_path, kind, options):
    assets, staging = _project(tmp_path, kind)
    staging.update(options)
    plain = str(tmp_path / "plain")
    shutil.copytree(assets, plain)
    before = _tree(assets)

    assert _ahead(kind, assets, staging) == 2
    assert _tree(assets) == before              # nothing to see in the project
    assert convert_ahead.ready(kind, assets, staging, None) == set(
        staging["assignments"])
    assert _ahead(kind, assets, staging) == 0   # and nothing done twice

    adopted, converted, failures = _build(kind, assets, staging)
    assert (adopted, converted, failures) == (2, 0, [])

    other = dict(staging, slots_by_rel=_staging(kind, plain, {})["slots_by_rel"])
    assert _build(kind, plain, other) == (0, 2, [])
    assert _bytes(assets) == _bytes(plain)
    # the next build keeps them, and there is nothing left to do or to keep
    assert _build(kind, assets, staging) == (0, 0, [])
    assert _ahead(kind, assets, staging) == 0
    assert convert_ahead.Store(assets, kind).empty()
    # and Revert has the stock files
    assert len(staged_originals.revert_all(assets)) == 2


@pytest.mark.parametrize("n", [50])
def test_fifty_new_pictures_and_the_build_converts_none(tmp_path, n):
    assets, staging = _project(tmp_path, "image", n)
    assert _ahead("image", assets, staging) == n
    assert _build("image", assets, staging) == (n, 0, [])


def test_another_pick_drops_the_first_and_is_converted(tmp_path):
    assets, staging = _project(tmp_path, "image")
    _ahead("image", assets, staging)
    old = set(os.listdir(convert_ahead.Store(assets, "image").folder))
    new = str(tmp_path / "picks" / "new.png")
    _picture(new, (30, 20), (9, 9, 9, 255))
    staging["assignments"] = {"image/s00.png": new}
    assert _ahead("image", assets, staging) == 1
    left = set(os.listdir(convert_ahead.Store(assets, "image").folder))
    assert len(left) == 2 and not left & old    # a picture and its note
    assert _build("image", assets, staging) == (1, 0, [])
    # a pick over a slot an earlier build already filled
    staging["assignments"] = {"image/s00.png": str(
        tmp_path / "picks" / "r01.png")}
    assert _ahead("image", assets, staging) == 1
    assert _build("image", assets, staging) == (1, 0, [])
    # no picks: nothing kept
    _ahead("image", assets, dict(staging, assignments={
        "image/s01.png": new}))
    _ahead("image", assets, None)
    assert convert_ahead.Store(assets, "image").empty()


def test_a_changed_source_or_a_damaged_result_is_converted_by_the_build(
        tmp_path):
    assets, staging = _project(tmp_path, "image")
    _ahead("image", assets, staging)
    _picture(staging["assignments"]["image/s00.png"], (22, 22), (1, 2, 3, 255))
    store = convert_ahead.Store(assets, "image")
    assert _build("image", assets, staging) == (1, 1, [])
    staged_originals.revert_all(assets)
    _ahead("image", assets, staging)
    for name in os.listdir(store.folder):
        if name.endswith(".png"):
            with open(os.path.join(store.folder, name), "ab") as f:
                f.write(b"x")
    assert _build("image", assets, staging) == (0, 2, [])


def test_a_slot_changed_by_hand_is_left_to_the_build(tmp_path):
    assets, staging = _project(tmp_path, "image")
    _picture(os.path.join(assets, "image", "s00.png"), (16, 12), (7, 7, 7, 255))
    assert _ahead("image", assets, staging) == 1


def test_a_pick_that_does_not_convert_is_tried_once(tmp_path, monkeypatch):
    assets, staging = _project(tmp_path, "image")
    calls = []
    monkeypatch.setattr(image_slots, "stage_replacement",
                        lambda *a, **k: calls.append(1) or (False, "no"))
    failed = set()
    assert _ahead("image", assets, staging, failed=failed) == 0
    assert _ahead("image", assets, staging, failed=failed) == 0
    assert len(calls) == 2


def test_a_nearly_full_drive_is_left_alone(tmp_path, monkeypatch):
    assets, staging = _project(tmp_path, "image")
    monkeypatch.setattr(convert_ahead, "MIN_FREE", 1 << 60)
    assert _ahead("image", assets, staging) == 0


def test_the_colour_is_the_projects_and_not_an_open_windows(tmp_path):
    with colour_profile.forced(False):
        assert convert_ahead.project_colour(str(tmp_path), True) is None
        assert convert_ahead.project_colour(str(tmp_path), False) is None


# -- programs in the background ----------------------------------------------

SLEEP = [sys.executable, "-c", "import time; time.sleep(30)"]


def test_a_scope_lowers_and_stops_its_programs_and_no_others():
    scope, got = background.Scope(), []

    def work():
        with scope:
            try:
                subprocess.run(SLEEP)
                subprocess.run(SLEEP)
            except OSError as e:
                got.append(e)
    t = threading.Thread(target=work)
    t.start()
    other = subprocess.Popen(SLEEP)
    try:
        time.sleep(1)
        t0 = time.monotonic()
        scope.cancel()
        t.join(5)
        assert not t.is_alive() and time.monotonic() - t0 < 2
        assert got and scope.failed
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()
    code = ("import os,sys\n"
            "if os.name=='nt':\n import ctypes as c\n k=c.windll.kernel32\n"
            " k.GetCurrentProcess.restype=c.c_void_p\n"
            " k.GetPriorityClass.argtypes=[c.c_void_p]\n"
            " print(k.GetPriorityClass(k.GetCurrentProcess()))\n"
            "else:\n import time; time.sleep(.5); print(os.getpriority(0,0))")
    plain = subprocess.check_output([sys.executable, "-c", code])
    with background.Scope() as s:
        low = subprocess.check_output([sys.executable, "-c", code])
    assert int(low) == 0x4000 if os.name == "nt" else int(low) > int(plain)
    assert not s.failed


@needs_ffmpeg
def test_a_program_that_failed_leaves_nothing_to_use(tmp_path, monkeypatch):
    assets, staging = _project(tmp_path, "image", 1)
    real = image_slots.stage_replacement

    def with_a_failure(*a, **kw):
        subprocess.run([sys.executable, "-c", "raise SystemExit(3)"])
        return real(*a, **kw)
    monkeypatch.setattr(image_slots, "stage_replacement", with_a_failure)
    assert _ahead("image", assets, staging) == 0


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["audio", "video"])
def test_it_works_where_there_is_no_ffprobe(tmp_path, monkeypatch, kind):
    """The Mac and Linux apps: lengths are read with ``ffmpeg -i``, which
    always ends with an error."""
    from pinball_decryptor.core import audio, video
    assets, staging = _project(tmp_path, kind)
    for module in (audio, video):
        if hasattr(module, "find_ffprobe"):
            monkeypatch.setattr(module, "find_ffprobe", lambda: None)
    staging = _staging(kind, assets, staging["assignments"])
    assert _ahead(kind, assets, staging) == 2
    assert _build(kind, assets, staging) == (2, 0, [])


# -- the worker in the app ----------------------------------------------------

class Rig:
    def __init__(self, assets, kind, staging):
        self.loop = UiLoop()
        self.up = False
        self.assets, self.kind, self.staging = assets, kind, staging
        self.early = EarlyConverter(self.loop, self.job, lambda: self.up)

    def job(self):
        s = self.staging
        return Job(self.assets, {self.kind: s and (lambda: s)},
                   {self.kind: [dict(s["assignments"])] if s else []}, False)

    def settle(self, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.early.idle():
                return True
            time.sleep(0.02)
        return False

    def ready(self):
        return len(convert_ahead.ready(self.kind, self.assets, self.staging,
                                       None))


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr("pinball_decryptor.webui.early_convert.SETTLE_MS", 50)
    monkeypatch.setattr("pinball_decryptor.webui.early_convert.EMULATOR_MS", 80)
    made = []

    def make(kind="image", n=3):
        r = Rig(*(lambda p: (p[0], kind, p[1]))(_project(tmp_path, kind, n)))
        r.loop.start()
        made.append(r)
        return r
    yield make
    for r in made:
        r.early.close()
        r.loop.stop()


def _slow(monkeypatch, gate):
    """Every picture's conversion waits in a program until *gate* is set."""
    real, started = image_slots.stage_replacement, []

    def slow(slot, rep, *a, **kw):
        started.append(slot.rel_path)
        if not gate.is_set():
            subprocess.run(SLEEP)
        return real(slot, rep, *a, **kw)
    monkeypatch.setattr(image_slots, "stage_replacement", slow)
    return started


def _until(what, seconds=10):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end
        time.sleep(0.01)


def test_the_worker_converts_after_a_save(rig):
    r = rig()
    staged_changes.watch(r.early.poke)
    try:
        staged_changes.save(r.assets, {"image": r.staging["assignments"]})
    finally:
        staged_changes.unwatch(r.early.poke)
    time.sleep(0.3)
    assert r.settle() and r.ready() == 3


def test_a_job_stops_it_at_once_and_it_goes_on_after(rig, monkeypatch):
    r, gate = rig(), threading.Event()
    started = _slow(monkeypatch, gate)
    r.early.poke(delay=0)
    _until(lambda: started)
    t0 = time.monotonic()
    r.early.set_running(True)
    assert r.settle(5) and time.monotonic() - t0 < 2
    r.early.poke(delay=0)
    time.sleep(0.3)
    assert len(started) == 1 and r.ready() == 0
    gate.set()
    r.early.set_running(False)
    _until(lambda: r.ready() == 3)


def test_a_staging_waits_for_it_to_stop(rig, monkeypatch):
    r, gate = rig(), threading.Event()
    started = _slow(monkeypatch, gate)
    r.early.poke(delay=0)
    _until(lambda: started)
    t0 = time.monotonic()
    with r.early.pause():
        assert time.monotonic() - t0 < 2
        assert not r.early._working
        with r.early.pause():
            pass
        time.sleep(0.3)
        assert len(started) == 1
        gate.set()
    _until(lambda: r.ready() == 3)


def test_a_new_pick_stops_only_what_it_replaces(rig, monkeypatch):
    r, gate = rig(), threading.Event()
    started = _slow(monkeypatch, gate)
    r.early.poke(delay=0)
    _until(lambda: r.early._in_hand)
    scope = r.early._scope
    first = r.early._in_hand[1]
    picks = r.staging["assignments"]
    other = next(rel for rel in picks if rel != first)
    r.staging = dict(r.staging, assignments=dict(
        picks, **{other: picks[first]}))
    r.early.poke(delay=0)
    time.sleep(0.4)
    assert not scope.cancelled                  # still wanted
    r.staging = dict(r.staging, assignments=dict(
        r.staging["assignments"], **{first: picks[other]}))
    gate.set()
    r.early.poke(delay=0)
    _until(lambda: scope.cancelled)
    _until(lambda: r.ready() == 3)


def test_it_waits_while_an_emulator_is_up(rig):
    r = rig()
    r.up = True
    r.early.poke(delay=0)
    time.sleep(0.4)
    assert r.ready() == 0
    r.up = False
    _until(lambda: r.ready() == 3)


def test_closing_the_app_waits_for_nothing(rig, monkeypatch):
    r = rig()
    started = _slow(monkeypatch, threading.Event())
    r.early.poke(delay=0)
    _until(lambda: started)
    t0 = time.monotonic()
    r.early.close()
    assert time.monotonic() - t0 < 0.5
    r.early._thread.join(5)
    assert not r.early._thread.is_alive()


# -- the app's own side --------------------------------------------------------

def _app(assets, picks):
    from types import SimpleNamespace
    from pinball_decryptor.app import App
    import queue
    app = App.__new__(App)
    none = lambda folder: None
    slots = {s.rel_path: s for s in image_slots.scan_image_slots(assets)}
    app.window = SimpleNamespace(
        write_assets_var=SimpleNamespace(get=lambda: assets),
        pending_audio_assignments=none, pending_video_assignments=none,
        pending_image_assignments=lambda f: (
            (slots, dict(picks), frozenset()) if picks else None))
    app._current_mfr = SimpleNamespace(
        capabilities=SimpleNamespace(audio_level_at_staging=False),
        colour_profile_on_display=lambda: False)
    app._settings = {}
    app.msg_queue = queue.Queue()
    return app


def test_the_app_hands_over_its_picks_and_its_build_uses_them(tmp_path):
    assets, staging = _project(tmp_path, "image", 4)
    app = _app(assets, staging["assignments"])
    job = app._early_job()
    assert job.stagings["audio"] is None and callable(job.stagings["image"])
    convert_ahead.run(assets, {k: s and s() for k, s in job.stagings.items()},
                      None, lambda: False)
    picked, staged, failures = app._stage_pending_image(assets)
    assert (picked, staged, failures) == (4, 4, [])
    said = []
    while not app.msg_queue.empty():
        said.append(getattr(app.msg_queue.get(), "text", ""))
    assert any("4 of them were already converted while you worked." in t
               for t in said), said


def test_a_kind_with_picks_its_tab_has_not_listed_yet_is_left_alone(tmp_path):
    assets, staging = _project(tmp_path, "image", 1)
    staged_changes.save(assets, {"image": staging["assignments"]})
    app = _app(assets, None)
    assert "image" not in app._early_job().stagings
