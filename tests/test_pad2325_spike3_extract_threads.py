"""PAD-2325: a Spike 3 extract decodes and saves on the PC's other cores, and
GDRE Tools makes the Godot project beside it - with the same files, names,
manifest rows and warnings as one job at a time.

Synthetic data only: no Stern files.
"""
import io
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from pinball_decryptor.core import gdre_linux  # noqa: E402
from pinball_decryptor.core.executor import CommandError  # noqa: E402
from pinball_decryptor.core.ordered_threads import OrderedThreads  # noqa: E402
from pinball_decryptor.plugins.bof import pipeline as bof  # noqa: E402
from pinball_decryptor.plugins.stern import spike3  # noqa: E402
from pinball_decryptor.plugins.stern import spike3_extract as SX  # noqa: E402
from pinball_decryptor.plugins.stern import spike3_godot as SG  # noqa: E402
from pinball_decryptor.plugins.stern import (  # noqa: E402
    spike3_godot_project as GP)
from tests import test_pad1621_spike3_godot as packs  # noqa: E402
from tests import test_pad2090_godot_project as projects  # noqa: E402
from tests import test_spike3 as luks  # noqa: E402
from tests import test_spike3_sound as sounds  # noqa: E402

CARD_PACK = "/pokemon_pro/assets/godot/main.pck"


def _threads():
    return [t for t in threading.enumerate()
            if t.name.startswith(("ordered", "godot-project"))]


# --- the helper -----------------------------------------------------------

def test_results_come_back_in_order_on_the_callers_thread():
    got, on = [], set()

    def job(i):
        time.sleep(0.002 * (7 - i % 8))              # later ones end first
        return i

    def done(i):
        got.append(i)
        on.add(threading.get_ident())
    with OrderedThreads(4) as pool:
        for i in range(40):
            pool.submit(job, i, done=done)
    assert got == list(range(40))
    assert on == {threading.get_ident()}
    assert not _threads()


def test_only_so_many_jobs_hold_their_bytes_at_once():
    gate, started = threading.Event(), []
    with OrderedThreads(2, queue=3) as pool:
        for i in range(3):
            pool.submit(lambda i=i: (started.append(i), gate.wait(10)))
        threading.Timer(0.1, gate.set).start()
        t0 = time.monotonic()
        pool.submit(started.append, 3)               # waits for the oldest
        assert time.monotonic() - t0 > 0.05
    assert sorted(started) == [0, 1, 2, 3]


def test_a_jobs_error_reaches_the_caller_and_nothing_runs_on():
    ran = []

    def bad():
        raise OSError("disk full")
    with pytest.raises(OSError, match="disk full"):
        with OrderedThreads(1, queue=50) as pool:
            pool.submit(bad)
            for i in range(20):
                pool.submit(lambda i=i: (time.sleep(0.02), ran.append(i)))
    n = len(ran)
    assert n < 20 and not _threads()
    time.sleep(0.05)
    assert len(ran) == n


def test_drop_forgets_the_jobs_not_started():
    ran, done = [], []
    with OrderedThreads(1, queue=50) as pool:
        for i in range(20):
            pool.submit(lambda i=i: (time.sleep(0.02), ran.append(i)),
                        done=done.append)
        pool.drop()
    assert len(ran) < 20 and done == []


# --- the card, from several threads ---------------------------------------

class _SlowCard(io.BytesIO):
    """Another thread always gets its turn between a seek and its read."""

    def seek(self, *a):
        got = super().seek(*a)
        time.sleep(0.001)
        return got


@pytest.mark.parametrize("sector", [512, 4096])
def test_views_of_the_segment_read_the_same_bytes_side_by_side(sector):
    key, base = bytes(range(64)), 3
    plain = os.urandom(4096 * 64)
    step = max(1, sector // 512)
    ct = b"".join(spike3._luks_otp().aes_xts_encrypt(
        key, plain[i:i + sector], i // sector * step, sector)
        for i in range(0, len(plain), sector))
    hdr = luks._FakeHeader(sector_size=sector)
    hdr._pad_part_sectors = len(ct) // 512
    r = spike3.DecryptingSegmentReader(
        _SlowCard(bytes(base * 512) + ct), base, hdr, key)
    r.seek(700)
    views = [r.view() for _ in range(6)]
    assert all(v.tell() == 0 for v in views) and r.tell() == 700

    def read(seed):
        for i in range(6):
            at = (seed * 7919 + i * 50003) % (len(plain) - 9000)
            views[seed].seek(at)
            assert views[seed].read(9000) == plain[at:at + 9000]
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(read, range(6)))               # raises what they raise
    assert r.read(50) == plain[700:750]


def test_sounds_written_on_threads_are_the_same_files(tmp_path):
    """A reader with a volume to view writes on threads, one without does
    not: the same WAVs, log and counts."""
    class _Volume:
        views = 0

        def view(self):
            type(self).views += 1
            return self

    def run(name, volume):
        work = tmp_path / name
        work.mkdir()
        reader = sounds._FakeReader(sounds._files(work, bad=True))
        if volume:
            reader.f = volume
        p, logs = sounds._pipe(SX.Spike3ExtractPipeline, work / "proj")
        got = p._extract_sounds(reader)
        tree = {str(f.relative_to(work)): f.read_bytes()
                for f in sorted((work / "proj").rglob("*")) if f.is_file()}
        return got, logs, tree
    one, many = run("one", None), run("many", _Volume())
    assert _Volume.views >= 2                        # the lock's, a thread's
    assert many == one and one[0][0] == 4
    assert not [f for f in many[2] if f.endswith(".part")]


# --- the Godot game's pictures --------------------------------------------

def _many(n=24, broken=(5,)):
    """A pack of *n* pictures of different widths, the last two named like
    the first two, and the entries in the pack's order."""
    files, ctexes = [], []
    for i in range(n):
        name = "p%02d.png" % (i % (n - 2))
        ctex = ".godot/imported/%s-%032x.ctex" % (name, i)
        files += [("scenes/a/%d/%s.import" % (i // (n - 2), name),
                   packs.IMPORT.replace(packs.CTEX, ctex).encode()),
                  (ctex, b"GST2junk" if i in broken else
                   packs._ctex(packs._picture(8 + i, 6), mips=0))]
        ctexes.append(ctex)
    return files, ctexes


def test_pictures_keep_the_packs_order_and_a_bad_one_is_left_out(tmp_path):
    files, ctexes = _many()
    logs = []
    n_img, _ = SG.extract_packs(
        [(CARD_PACK, packs._reader(packs._pack(files)))], str(tmp_path),
        log=lambda m, *a: logs.append(m))
    rows = SG.read_manifest(str(tmp_path), SG.IMAGE_DIR)
    assert n_img == len(rows) == len(ctexes) - 1
    assert {r[2] for r in rows} == set(ctexes) - {ctexes[5]}
    for rel, _pack, entry in rows:
        i = ctexes.index(entry)
        assert Image.open(tmp_path / "images" / rel).size == (8 + i, 6)
    assert any("1 texture(s) are not pictures" in m for m in logs)
    # the same again, one thread: the same rows in the same order
    again = tmp_path / "again"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(SG, "OrderedThreads", lambda: OrderedThreads(1, queue=1))
        SG.extract_packs([(CARD_PACK, packs._reader(packs._pack(files)))],
                         str(again))
    assert SG.read_manifest(str(again), SG.IMAGE_DIR) == rows


def test_cancel_mid_pictures_leaves_no_thread_behind(tmp_path):
    files, _ = _many()
    asked = []

    def cancel():
        asked.append(1)
        return len(asked) > 8
    SG.extract_packs([(CARD_PACK, packs._reader(packs._pack(files)))],
                     str(tmp_path), cancel=cancel)
    assert not _threads()
    before = sorted(tmp_path.rglob("*.png"))
    time.sleep(0.05)
    assert sorted(tmp_path.rglob("*.png")) == before and len(before) < 23


# --- GDRE Tools beside the rest -------------------------------------------

def _start(tmp_path, monkeypatch, gdre, logs, **k):
    monkeypatch.setattr(GP, "gdre_missing", lambda ex, log=None: None)
    data = projects._pack([("project.binary", b"cfg"), ("x.gdc", b"GDSC")])
    return GP.start_projects(
        [(CARD_PACK, projects._reader(data))], str(tmp_path),
        log=lambda m, lvl="info": logs.append((lvl, m)), executor=gdre, **k)


def test_the_project_is_made_beside_the_caller(tmp_path, monkeypatch):
    gate = threading.Event()

    class Slow(projects._FakeGdre):
        def run(self, cmd, timeout=120):
            if "--recover=" in cmd:
                assert gate.wait(10)
            return super().run(cmd, timeout)
    logs = []
    run = _start(tmp_path, monkeypatch, Slow(), logs)
    assert not (tmp_path / "godot_project" / "project.godot").exists()
    gate.set()                                       # the caller got here
    assert run.result() == 1
    assert (tmp_path / "godot_project" / "scenes" / "a.tscn").exists()
    assert not (tmp_path / ".pad_godot_tmp").exists() and not _threads()


def test_a_failing_gdre_is_told_and_tidied(tmp_path, monkeypatch):
    class Broken(projects._FakeGdre):
        def run(self, cmd, timeout=120):
            if "--recover=" in cmd:
                raise RuntimeError("gdre fell over")
            return super().run(cmd, timeout)
    logs = []
    run = _start(tmp_path, monkeypatch, Broken(), logs)
    try:
        made = run.result()
    except RuntimeError as e:                        # the extract's step()
        made, logs = 0, logs + [("warning", str(e))]
    assert made == 0
    assert any(lvl == "warning" and "gdre fell over" in m for lvl, m in logs)
    assert not (tmp_path / ".pad_godot_tmp").exists() and not _threads()


def test_a_cancel_ends_gdre_and_takes_the_half_project_away(
        tmp_path, monkeypatch):
    class Endless(projects._FakeGdre):
        def run(self, cmd, timeout=120):
            if "--recover=" not in cmd:
                return super().run(cmd, timeout)
            super().run(cmd, timeout)                # some of it is written
            stop = tmp_path / ".pad_godot_tmp" / "stop"
            assert "[ -e %s ]" % GP._q(self, str(stop)) in cmd
            for _ in range(500):
                if stop.exists():
                    raise CommandError(cmd, 137, "Killed")
                time.sleep(0.02)
            raise AssertionError("never told to stop")
    logs, asked = [], []
    run = _start(tmp_path, monkeypatch, Endless(), logs)

    def cancel():
        asked.append(1)
        return len(asked) > 1
    assert run.result(cancel=cancel) == 0
    assert not (tmp_path / "godot_project").exists()
    assert not (tmp_path / ".pad_godot_tmp").exists() and not _threads()
    assert not [m for lvl, m in logs if lvl == "warning"]


def test_a_stop_as_the_folder_goes_leaves_no_folder(tmp_path):
    """Cancel made its stop file while the thread was taking the folder
    away, and an extract folder kept a ``.pad_godot_tmp``."""
    tmp = tmp_path / ".pad_godot_tmp"
    tmp.mkdir()
    stop = tmp / "stop"

    def recover():
        while not stop.exists():        # as if emptied just before the stop
            time.sleep(0.01)
        return 0
    GP.ProjectRun(recover, str(stop)).finish()
    assert not tmp.exists()


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
def test_only_wsl_has_its_variables_escaped(monkeypatch, platform):
    """wsl.exe's own shell empties a bare ``$p``: GDRE then ran on to its end
    after a Cancel."""
    monkeypatch.setattr(sys, "platform", platform)
    cmd = GP._until_stopped("xvfb-run -a gdre", "/tmp/stop")
    assert cmd.count("$") == 4
    assert cmd.count("\\$") == (4 if platform == "win32" else 0)


@pytest.mark.skipif(sys.platform != "linux", reason="needs a Linux shell")
@pytest.mark.parametrize("stopped", [False, True])
def test_the_command_ends_when_the_stop_file_appears(tmp_path, stopped):
    stop = tmp_path / "st op"
    if stopped:
        threading.Timer(0.3, stop.touch).start()
    t0 = time.monotonic()
    got = subprocess.run(["bash", "-c", GP._until_stopped(
        "A=b sleep %s 2>&1" % (30 if stopped else 0.1), "'%s'" % stop)])
    assert (got.returncode == 0) == (not stopped)
    assert time.monotonic() - t0 < 10


def test_nothing_to_start_without_a_pack_or_gdre(tmp_path, monkeypatch):
    assert GP.start_projects([], str(tmp_path), log=lambda *a: None) is None
    monkeypatch.setattr(GP, "gdre_missing", lambda ex, log=None: "no GDRE here")
    logs = []
    assert GP.start_projects(
        [("/a/main.pck", projects._reader(b""))], str(tmp_path),
        log=lambda m, lvl="info": logs.append((lvl, m)),
        executor=object()) is None
    assert logs == [("warning", "Godot project left out: no GDRE here.")]


@pytest.mark.parametrize("how", ["error", "cancel"])
def test_the_extract_never_ends_while_the_project_is_still_written(
        tmp_path, how):
    """A Cancel or an error in a stage waits for the run beside it."""
    ended = []

    class Run:
        def finish(self):
            ended.append(1)
    p, _ = sounds._pipe(SX.Spike3ExtractPipeline, tmp_path)

    def stages(reader, background):
        background.append(Run())
        raise (KeyError("stage") if how == "error" else SX.PipelineError(
            "Extract", "Cancelled by user."))
    p._extract_stages = stages
    with pytest.raises(Exception):
        p._extract_project(None)
    assert ended == [1]


# --- GDRE's commands inside WSL -------------------------------------------

@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_only_wsl_gets_a_path_without_the_windows_folders(
        monkeypatch, platform):
    """WSL adds every Windows PATH folder to Linux's; GDRE Tools looks a
    missing program up in all of them, again and again."""
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(bof, "_platform", lambda: platform)
    pipe = bof.DecryptPipeline.__new__(bof.DecryptPipeline)
    want = platform == "win32"
    for cmd in (GP.gdre_prefix(), pipe._gdre_prefix()):
        assert cmd.startswith(gdre_linux.WSL_PATH) == want
        assert ("PATH=/usr" in cmd) == want and "/mnt/" not in cmd
        assert "--headless" in cmd
