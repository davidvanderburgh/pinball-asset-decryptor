"""PAD-2784: a Send of nothing but clips and same-size sounds goes in while the game runs; any other holds it and
restarts it, and says why."""

import contextlib
import mmap
import struct
import sys

import pytest

from pinball_decryptor.core import remote_send as R
from pinball_decryptor.plugins.stern import engine, live_send
from tests.test_remote_send import FakeReader, HeldFull, patched

DIR = 12288
BANK = bytearray(bytes(range(256)) * 64)
struct.pack_into("<Q", BANK, 0x40, DIR)
BANK = bytes(BANK)
CLIP = b"\0\0\0\x20ftypisom stock clip"
NEW_CLIP = b"\0\0\0\x20ftypisom another clip, and a longer one"
IMG, VID = "/games/kk/image.bin", "/games/kk/scene/7.asset"
STOCK = {
    "kk": ("dir",), "kk/scene": ("dir",), "spk": ("dir",), "spk/index": ("dir",),
    "kk/game_real": ("file", b"ELF program", {"mode": 0o755}),
    "kk/image.bin": ("file", BANK, {"block": 50}),
    "kk/scene/7.asset": ("file", CLIP, {"block": 80}),
    "kk/scene/8.asset": ("file", b"DXT1 a picture", {"block": 85}),
    "kk/scene/scene.radium": ("file", b"scene", {"block": 90}),
    "spk/index/kk-1_0_0.sidx": ("file", b"sums", {"block": 95}),
}
ROOT = {"etc": ("dir",), "etc/fstab": ("file", b"fstab"), "etc/pad-update-guard.programs": ("file", b"1", {"block": 7})}


class Target:
    platform, info, layout = "stern-spike2", {}, {}

    def __init__(self, plan):
        self.plan = plan


class LiveMachine(HeldFull):
    """A machine with a game running; ``seen`` is the game's process id at every change of its card."""

    def __init__(self, **k):
        super().__init__(games=STOCK, root=ROOT, **k)
        self.pids, self.kept, self.beside, self.loaded = {77}, [], [], ()

    def game_pids(self):
        return set(self.pids)

    def file_sha1s(self, paths):
        self.beside.append((self.game_held(), self.background))
        return super().file_sha1s(paths)

    def state(self, paths):
        self.beside.append((self.game_held(), self.background))
        return super().state(paths)

    def keep_open_copies(self, pairs):
        self.kept += pairs
        self.events.append(("keep",))
        return [a for a, _b in pairs if a in self.loaded]

    def resume_game(self, text=None):
        self.pids = {78}
        return super().resume_game(text)


def changed(**kw):
    """The stock games with some files new: ``clip``, ``bank=(offset, bytes)``, or any path."""
    out = dict(STOCK)
    for path, data in kw.pop("files", {}).items():
        mode = {"mode": 0o755} if path.endswith("game_real") else {}
        out[path] = ("file", data, dict(mode, block=300 + len(out) + len(data), mtime=9))
    return out


def plan_of(out, bank=None, root=ROOT, platform="stern-spike2"):
    ranges = {}
    if bank:
        out["kk/image.bin"] = ("file", patched(BANK, *bank), {"block": 50})
        ranges[IMG] = [(bank[0], len(bank[1]))]
    trees = {R.ROOT: (R._Tree(FakeReader(root), R.ROOT), R._Tree(FakeReader(ROOT), R.ROOT)),
             R.GAMES: (R._Tree(FakeReader(out), R.GAMES), R._Tree(FakeReader(STOCK), R.GAMES))}
    return R.Plan("b.raw", "s.raw", platform, trees, ranges, [], {"name": "kk.raw", "size": 1})


def go(monkeypatch, m, plan, cancel=None):
    monkeypatch.setattr(R, "open_target", lambda image, log: contextlib.nullcontext(Target(plan)))
    monkeypatch.setattr(R, "check_layout", lambda *a: None)
    monkeypatch.setattr(R, "check_test_card_target", lambda *a: None)
    said = []
    line = R.send_image("b.raw", m, log=lambda t, *_a: said.append(t), cancel=cancel)
    return line, said


TOUCHED = {"pause", "resume", "stop", "reboot", "restart", "changing"}


def live(m):
    return not TOUCHED & {e[0] for e in m.events}


CLIP_FILES = {"kk/scene/7.asset": NEW_CLIP}
SIDX = {"spk/index/kk-1_0_0.sidx": b"sums, new"}


@pytest.mark.parametrize("files, bank", [
    (CLIP_FILES, None), ({}, (5000, b"NEW SOUND")), (dict(CLIP_FILES, **SIDX), (5000, b"NEW SOUND")),
])
def test_clips_and_sounds_go_in_while_the_game_runs(monkeypatch, files, bank):
    m, plan = LiveMachine(), plan_of(changed(files=files), bank)
    line, said = go(monkeypatch, m, plan)
    assert live(m) and m.pids == {77}
    assert line.endswith("the game kept running.") and any("The game kept running" in s for s in said)
    for path, data in files.items():
        assert m.fs["/games/" + path][1] == data
    if bank:
        assert m.fs[IMG][1] == patched(BANK, *bank)
    assert m.rw == {R.GAMES: False, R.ROOT: False} and m.ledger["pending"] is False
    assert all(b == (False, True) for b in m.beside)            # compared after the game's own work
    if files:
        assert m.events.index(("keep",)) < m.events.index(("mv", VID))
    m.events.clear()
    assert go(monkeypatch, m, plan)[0] == "The machine already has this build." and live(m)


def test_a_clip_changed_in_place_goes_on_whole(monkeypatch):
    out, m = dict(STOCK), LiveMachine()
    out["kk/scene/7.asset"] = ("file", patched(CLIP, 12, b"STOCK"), {"block": 80})
    plan = plan_of(out)
    plan.ops = [R._patch(VID, *plan.trees[R.GAMES], plan.trees[R.GAMES][0].get(VID)[1],
                         plan.trees[R.GAMES][1].get(VID)[1], [(12, 5)])]
    go(monkeypatch, m, plan)
    assert live(m) and ("mv", VID) in m.events and m.fs[VID][1] == patched(CLIP, 12, b"STOCK")


def _strip(raw):
    at = raw.find(b"|cave")
    if at >= 0:
        del raw[at:]


@pytest.mark.parametrize("before", [b"ELF program", b"ELF program|cave one"])
def test_a_program_with_only_another_sound_table_may_come_along(monkeypatch, before):
    monkeypatch.setattr(engine, "_strip_pad_cave", _strip)
    monkeypatch.setattr(R, "DELTA_BLOCK", 8)
    m = LiveMachine()
    m.fs["/games/kk/game_real"] = ("file", before, 0o755)
    if before != STOCK["kk/game_real"][1]:
        m.ledger = {"card": {"name": "kk.raw", "size": 1}, "pending": False, "paths": ["/games/kk/game_real"]}
    root = dict(ROOT, **{"etc/pad-update-guard.programs": ("file", b"22", {"block": 8, "mtime": 9})})
    plan = plan_of(changed(files={"kk/game_real": b"ELF program|cave two, longer"}), (5000, b"NEW"), root)
    go(monkeypatch, m, plan)
    assert live(m) and m.fs["/games/kk/game_real"][1].endswith(b"longer")
    assert m.fs["/etc/pad-update-guard.programs"][1] == b"22"


@pytest.mark.parametrize("files, bank, why", [
    ({"kk/scene/scene.radium": b"scene 2"}, None, "a scene changed"),
    ({"kk/scene/8.asset": b"DXT1 another"}, None, "a picture changed"),
    ({"kk/scene/9.asset": NEW_CLIP}, None, "a new file is added"),
    ({"kk/game_real": b"ELF other program"}, None, "part of the game program changed"),
    (SIDX, None, "no video clip or sound changed"),
    ({"kk/image.bin": BANK + b"longer"}, None, "the sounds no longer fit where they were"),
    ({}, (100, b"HEAD"), "the list of sounds changed"),
    ({}, (DIR - 2, b"OVER"), "the list of sounds changed"),
])
def test_anything_else_holds_and_restarts_the_game_and_says_why(monkeypatch, files, bank, why):
    for more in ({}, CLIP_FILES):                       # a clip along with it changes nothing
        if more and files is SIDX:
            continue
        m = LiveMachine()
        line, said = go(monkeypatch, m, plan_of(changed(files=dict(files, **more)), bank))
        assert m.events[0] == ("pause",) and ("resume",) in m.events
        assert any(s.startswith("This Send restarts the game: " + why) for s in said), said
        assert line.endswith("the game restarted on the new files.")


def test_no_room_an_earlier_half_send_and_no_game_restart_too(monkeypatch):
    def reasons(m):
        said = go(monkeypatch, m, plan_of(changed(files=CLIP_FILES)))[1]
        assert ("pause",) in m.events
        return [s for s in said if s.startswith("This Send restarts")][0]
    full = LiveMachine()
    full.free = lambda mount: R.SPARE + 10
    assert "no room" in reasons(full)
    cut = LiveMachine()
    cut.ledger = {"card": {"name": "kk.raw", "size": 1}, "pending": True, "paths": [], "ranges": {}}
    assert "stopped part way" in reasons(cut)
    off = LiveMachine()
    off.pids = set()
    assert "isn't running" in reasons(off)


def test_a_platform_without_the_rule_restarts(monkeypatch):
    said = go(monkeypatch, LiveMachine(), plan_of(changed(files=CLIP_FILES), platform="other"))[1]
    assert any("isn't known to pick changes up" in s for s in said)


def test_another_card_is_held_before_the_full_send(monkeypatch):
    m = LiveMachine()
    m.fs["/games/kk/scene/scene.radium"] = ("file", b"another size", 0o644)
    called = []
    monkeypatch.setattr(R, "sync", lambda *a, **k: called.append(m.game_held()) or "synced")
    assert go(monkeypatch, m, plan_of(changed(files=CLIP_FILES)))[0] == "synced"
    assert called == [True] and m.background is False


def test_a_live_send_canceled_changes_nothing_and_the_next_goes_live(monkeypatch):
    m, plan = LiveMachine(), plan_of(changed(files=CLIP_FILES))
    was = m.view()
    uploading = []
    up = m.upload
    m.upload = lambda *a, **k: (uploading.append(1), up(*a, **k))
    with pytest.raises(R.SendError):
        go(monkeypatch, m, plan, cancel=lambda: bool(uploading))
    assert m.view() == was and m.ledger is None and ("commit",) not in m.events
    go(monkeypatch, m, plan)
    assert ("pause",) not in m.events and m.fs[VID][1] == NEW_CLIP


def test_a_live_send_that_breaks_after_a_change_is_marked(monkeypatch):
    m, plan = LiveMachine(), plan_of(changed(files=CLIP_FILES), (5000, b"NEW"))

    def fail(*a):
        raise R.SendError("gone")
    write, m.write_ranges = m.write_ranges, fail
    with pytest.raises(R.SendError):
        go(monkeypatch, m, plan)
    assert m.ledger["pending"] is True
    m.write_ranges = write
    said = go(monkeypatch, m, plan)[1]
    assert any("stopped part way" in s for s in said) and m.fs[IMG][1] == patched(BANK, 5000, b"NEW")


@pytest.mark.parametrize("after, words", [({5}, "restarted by itself"), (set(), "isn't running")])
def test_it_only_says_kept_running_when_it_did(monkeypatch, after, words):
    m = LiveMachine()
    sync = m.sync
    m.sync = lambda: (sync(), setattr(m, "pids", after))
    line, _said = go(monkeypatch, m, plan_of(changed(files=CLIP_FILES)))
    assert words in line


def test_what_an_earlier_send_left_is_taken_away(monkeypatch):
    m, dropped = LiveMachine(), []
    m.fs["/games/kk/.game_real" + R.KEPT_TAG] = ("file", b"old", 0o755)
    m.fs["/games/kk/scene/.7.asset" + R.TMP_TAG] = ("file", b"half", 0o644)
    m.drop_kept = dropped.extend
    go(monkeypatch, m, plan_of(changed(files=CLIP_FILES)))
    assert sorted(dropped) == ["/games/kk/.game_real" + R.KEPT_TAG, "/games/kk/scene/.7.asset" + R.TMP_TAG]


def test_the_pace_keeps_to_its_rate():
    now, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        now[0] += s
    pace = R._Pace(4 << 20, clock=lambda: now[0], sleep=sleep)
    for _ in range(80):
        pace(1 << 20)
    assert 19 < now[0] <= 20.01


def test_a_clip_loaded_in_the_game_is_named_in_the_log(monkeypatch):
    for loaded, seen in (((), False), (("/games/kk/scene/7.asset",), True)):
        m, plan = LiveMachine(), plan_of(changed(files=CLIP_FILES))
        m.loaded = loaded
        _line, said = go(monkeypatch, m, plan)
        assert live(m) and any(s.startswith("1 clip was loaded in the game") for s in said) == seen


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /proc")
def test_an_open_file_keeps_a_name_and_loses_it_when_closed(tmp_path):
    import subprocess

    class Here(R.SshMachine):
        def __init__(self):
            pass

        def sh(self, script, stdin=b"", timeout=600, check=True):
            script = "stat() { return 127; }\n" + script        # a Spike 3 card has no stat
            r = subprocess.run(["sh", "-c", script], input=stdin, stdout=subprocess.PIPE, timeout=timeout)
            return r.returncode, r.stdout.decode()
    a, b, ka, kb = (str(tmp_path / n) for n in ("a", "b", ".a.pad-was", ".b.pad-was"))
    for p in (a, b):
        open(p, "w").write(p)
    m = Here()
    with open(a):
        assert m.keep_open_copies([(a, ka), (b, kb)]) == [a]
        assert (tmp_path / ".a.pad-was").exists() and not (tmp_path / ".b.pad-was").exists()
        (tmp_path / "new").write_text("n")
        (tmp_path / "new").replace(a)
        m.drop_kept([ka])
        assert (tmp_path / ".a.pad-was").exists()
    m.drop_kept([ka])
    assert not (tmp_path / ".a.pad-was").exists()
    with open(b, "rb") as f:                            # mapped, its descriptor closed
        held = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    m.keep_open_copies([(b, kb)])
    assert (tmp_path / ".b.pad-was").exists()
    held.close()
    assert m.game_pids() is not None


def test_spike3_reads_its_own_header():
    assert live_send.covers("stern-spike3") and not live_send.covers("jjp")
    plan = plan_of(dict(STOCK), (0x90, b"body"), platform="stern-spike3")
    op = plan.ops[0]
    assert live_send.sort(plan, [op], None) == ([op], "")
    plan.platform = "stern-spike2"                      # inside Spike 2's longer header
    assert live_send.sort(plan, [op], None)[1]
