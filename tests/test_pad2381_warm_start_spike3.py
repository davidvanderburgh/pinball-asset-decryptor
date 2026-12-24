"""PAD-2381: a Spike 3 game starts an edited card from the boot it saved."""
import importlib.util
import io
import os
import random
import struct
import sys
import time
import types

import pytest

from pinball_decryptor.core import warm_start as W
from pinball_decryptor.plugins.stern import warm_start3 as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike3_emu")


def _tool(name):
    spec = importlib.util.spec_from_file_location("pad2381_" + name, os.path.join(RIG, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _read(name):
    with open(os.path.join(RIG, name), encoding="utf-8") as f:
        return f.read()


def _bytes(seed, n):
    return random.Random(seed).randbytes(n)


# -- which file is which -----------------------------------------------------
def _bank(sounds, directory=b"D" * 64):
    head = bytearray(0x80)
    struct.pack_into("<Q", head, 0x40, 0x80 + len(sounds))
    return bytes(head) + sounds + directory


def test_a_sound_may_change_in_place_but_not_the_directory(tmp_path):
    p = tmp_path / "image.bin"
    got = []
    for data in (_bank(b"a" * 500), _bank(b"b" * 500), _bank(b"a" * 500, b"E" * 64)):
        p.write_bytes(data)
        got.append(S.describe(str(p), "pokemon_le/image.bin"))
    assert got[0].kind == W.SAME_SIZE
    assert got[0].digest == got[1].digest != got[2].digest


def test_a_clip_may_change_unless_it_was_playing(tmp_path):
    p = tmp_path / "12.asset"
    p.write_bytes(b"\0\0\0\x18ftypisom" + b"x" * 200)
    assert S.describe(str(p), "t/12.asset").kind == W.LATE
    assert S.describe(str(p), "t/12.asset", held=["t/12.asset"]).kind == W.FROZEN


def test_only_the_pictures_of_a_scene_may_change(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "pictures", lambda path, data=None: [(10, 100), (120, 100)])
    old, new, text = (tmp_path / n / "scene.radium" for n in ("a", "b", "c"))
    base = bytearray(_bytes(1, 240))
    for p in (old, new, text):
        p.parent.mkdir()
    old.write_bytes(base)
    new.write_bytes(bytes(base[:120]) + b"N" * 100 + bytes(base[220:]))
    text.write_bytes(bytes(base[:230]) + b"T" * 10)
    a, b, c = (S.describe(str(p), "t/scene.radium") for p in (old, new, text))
    assert a.kind == W.SWAP and a.digest == b.digest != c.digest and a.stamp != b.stamp
    (swap,) = S.swaps(str(old), str(new), "x")
    assert (swap.old, swap.new) == (bytes(base[120:220]), b"N" * 100)


def test_anything_unknown_is_part_of_the_boot(tmp_path):
    p = tmp_path / "game"
    p.write_bytes(b"\x7fELF" + b"x" * 90)
    assert S.describe(str(p), "pokemon_le/game").kind == W.FROZEN


# -- the shared rule ---------------------------------------------------------
def _decide(now):
    was = {"t/scene.radium": W.File(W.SWAP, 10, "d", "picture", "one")}
    return W.decide(W.make_record({}, was, {"1": 5}), {}, {"t/scene.radium": now}, {"1": 5})


def test_a_changed_picture_loads_and_is_named_for_the_swap():
    got = _decide(W.File(W.SWAP, 10, "d", "picture", "two"))
    assert got.load and got.swap == ("t/scene.radium",)
    assert _decide(W.File(W.SWAP, 10, "d", "picture", "one")).swap == ()


@pytest.mark.parametrize("now", [W.File(W.SWAP, 11, "d", "picture", "two"),
                                 W.File(W.SWAP, 10, "e", "picture", "two")])
def test_a_scene_changed_in_any_other_way_boots(now):
    assert not _decide(now).load


# -- pictures into the save --------------------------------------------------
OLD, NEW = _bytes(2, 4096), _bytes(3, 4096)


@pytest.fixture
def swap(monkeypatch):
    m = _tool("s3swap")
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: {0}, raising=False)
    return m


def _save(folder, memory, journal=b"j" * 64):
    (folder / "glstate.bin").write_bytes(journal)
    (folder / "pages-1.img").write_bytes(memory)
    return str(folder)


def _put(swap, folder, **kw):
    return swap.put(folder, [S.Swap(OLD, NEW, "p")], **kw)


def _chunk(first, before, flags):
    """A 4096 byte buffer in a malloc chunk, its first 16 bytes *first*, and
    the header of the chunk after it."""
    return (struct.pack("<2Q", 0, 4112 | 1) + first + OLD[16:]
            + struct.pack("<2Q", before, 0x100 | flags) + b"\0" * 64)


LINKS = struct.pack("<2Q", 0x7F1234567890, 0x7F12345678A0)


def test_every_copy_is_written_over(swap, tmp_path):
    folder = _save(tmp_path, b"a" * 32 + OLD + b"b" * 32 + OLD, b"j" * 24 + OLD)
    assert _put(swap, folder) == 1
    assert (tmp_path / "glstate.bin").read_bytes() == b"j" * 24 + NEW
    assert (tmp_path / "pages-1.img").read_bytes() == b"a" * 32 + NEW + b"b" * 32 + NEW


def test_a_picture_not_loaded_yet_needs_nothing(swap, tmp_path):
    assert _put(swap, _save(tmp_path, b"a" * 9000)) == 0


@pytest.mark.parametrize("chunk", [_chunk(LINKS, 4112, 0), _chunk(LINKS, 4112, 1)],
                         ids=["freed", "handed out again, not written"])
def test_a_copy_in_freed_memory_is_left_alone(swap, tmp_path, chunk):
    folder = _save(tmp_path, OLD + chunk)
    assert _put(swap, folder) == 1
    assert (tmp_path / "pages-1.img").read_bytes() == NEW + chunk


@pytest.mark.parametrize("chunk", [_chunk(b"\1" * 16, 4112, 1), _chunk(LINKS, 4096, 1)],
                         ids=["in use", "sizes disagree"])
def test_only_a_broken_copy_in_use_is_refused_and_nothing_written(swap, tmp_path, chunk):
    folder = _save(tmp_path, chunk)
    with pytest.raises(swap.Refused, match="could not be put"):
        _put(swap, folder)
    assert (tmp_path / "pages-1.img").read_bytes() == chunk


def test_a_lookalike_picture_is_not_a_broken_copy(swap, tmp_path):
    other = OLD[:4000] + b"z" * 96
    folder = _save(tmp_path, OLD + other)
    assert _put(swap, folder, known=lambda data: data == other) == 1
    assert (tmp_path / "pages-1.img").read_bytes() == NEW + other


def test_a_picture_another_scene_uses_too_is_refused(swap, tmp_path):
    with pytest.raises(swap.Refused, match="another place"):
        _put(swap, _save(tmp_path, OLD), shared=lambda old, n: True)


def test_a_plain_picture_is_refused(swap, tmp_path):
    with pytest.raises(swap.Refused, match="too plain"):
        swap.put(_save(tmp_path, OLD), [S.Swap(b"\1" * 4096, NEW, "p")])


# -- video frames ------------------------------------------------------------
def test_the_frames_on_screen_and_waiting_come_back(tmp_path):
    m, host = _tool("s3frames"), _tool("s3vidhost")
    assert (m.RING, m.SLOTS, m.CHANNELS, m.MAX_FRAME) == (host.P_HDR, host.P_SLOTS, host.CH, host.P_SLOT_BYTES)
    assert (m.RING_CHAN, m.FRAME_BYTES) == (host.P_CHAN_SZ, host.P_FB)
    assert (m.FEED_CHAN, m.BUSY) == (host.CHAN_SZ, host.SLOT_BUSY)
    a, b, folder = tmp_path / "a", tmp_path / "b", tmp_path / "save"
    for d in (a, b, folder):
        d.mkdir()
    feed = bytearray(16 + m.CHANNELS * m.FEED_CHAN)
    feed[16 + m.BUSY + 1] = 2                   # channel 0 still holds slot 1
    (a / "s3vid.feed").write_bytes(feed)
    ring = bytearray(m.RING)
    struct.pack_into("<I", ring, 12 + m.FRAME_BYTES * 4, 6)
    with open(a / "padvid.shm", "wb") as f:
        f.write(ring + b"screen")
        f.seek(m.RING + m.MAX_FRAME)
        f.write(b"queued")
    on_screen = struct.pack("<2I6I", m.TEXDIRECT, 24, 2, 2, 0, m.VIDSHM, 0, 6)
    (folder / "glstate.bin").write_bytes(struct.pack("<4I", m.MAGIC, 0, 0, 0) + struct.pack("<2I", 7, 3)
                                         + b"abc\0\0\0\0\0" + on_screen)
    with open(b / "padvid.shm", "wb") as f:
        f.truncate(m.RING + 2 * m.MAX_FRAME)
    assert m.save(str(folder), str(a)) == m.load(str(folder), str(b)) == 2
    with open(b / "padvid.shm", "rb") as f:
        f.seek(m.RING)
        assert f.read(6) == b"screen"
        f.seek(m.RING + m.MAX_FRAME)
        assert f.read(6) == b"queued"


def test_the_op_number_is_the_renderers():
    import re
    with open(os.path.join(ROOT, "tools", "spike2_emu", "padgl.h"), encoding="utf-8") as f:
        text = re.sub(r"/\*.*?\*/", "", f.read(), flags=re.S)
    body = next(b for b in re.findall(r"enum[^{]*\{(.*?)\}", text, re.S) if "PADGL_TEXDIRECT" in b)
    n = -1
    for item in filter(None, (i.strip() for i in body.split(","))):
        name, _, value = (p.strip() for p in item.partition("="))
        n = int(value, 0) if value else n + 1
        if name == "PADGL_TEXDIRECT":
            break
    assert n == _tool("s3frames").TEXDIRECT


def _box(kind, body):
    return struct.pack(">I", 8 + len(body)) + kind + body


def test_a_clip_opened_again_half_way_starts_from_its_key_frame(tmp_path):
    host = _tool("s3vidhost")
    packets = [bytes([n]) * (20 + n) for n in range(6)]

    def full(kind, *words):
        return _box(kind, struct.pack(">%dI" % (1 + len(words)), 0, *words))
    ftyp = _box(b"ftyp", b"isom")
    stbl = _box(b"stbl", full(b"stsz", 0, 6, *map(len, packets)) + full(b"stss", 2, 1, 4)
                + full(b"stco", 1, len(ftyp) + 8))
    moov = _box(b"moov", _box(b"trak", _box(b"mdia", _box(b"minf", _box(b"vmhd", b"") + stbl))))
    p = tmp_path / "1.asset"
    p.write_bytes(ftyp + _box(b"mdat", b"".join(packets)) + moov)
    assert host.lead_in(str(p), packets[2]) == packets[:2]
    assert host.lead_in(str(p), packets[5]) == packets[3:5]
    assert host.lead_in(str(p), packets[3]) == []
    assert host.lead_in(str(p), b"not in this clip") == []
    assert host.lead_in(str(tmp_path / "gone"), packets[2]) == []


# -- the node bus ------------------------------------------------------------
class _Node:
    def __init__(self):
        self.registered, self.in_service, self.rx = 0, False, 0
        self.scans, self.reported, self.queue = 5, bytes(8), []


def _bus():
    m = _tool("s3bridge")
    cls = next(c for c in vars(m).values() if isinstance(c, type) and "saved" in vars(c) and "load" in vars(c)
               and c.__module__ == m.__name__)
    br = cls.__new__(cls)
    br.nodes, br.discovered, br.offered, br.rules = {1: _Node(), 8: _Node()}, set(), {}, None
    br.log = io.StringIO()
    return br


def test_the_bridge_knows_the_boards_after_a_load():
    a, b = _bus(), _bus()
    a.nodes[8].registered, a.nodes[8].in_service, a.nodes[8].rx = 12.5, True, 77
    a.nodes[8].reported, a.discovered = b"\1" * 8, {8}
    b.load(a.saved())
    n = b.nodes[8]
    assert n.registered and n.in_service and n.rx == 77 and n.reported == b"\1" * 8 and n.scans == 0
    assert not b.nodes[1].registered and b.discovered == {8}


def test_a_save_from_before_this_still_takes_coins():
    br = _bus()
    br.load({})
    assert all(n.registered and n.in_service for n in br.nodes.values())


def test_a_save_and_a_load_carry_the_frames_and_the_boards():
    save, load = _read("s3save.sh"), _read("s3restore.sh")
    assert 's3frames.py" save' in save and 's3frames.py" load' in load
    assert "bridge.req" in save and "bridge.load" in load


# -- the games recorded in the slot stay (PAD-2353's timeline) ------------------
FIRST = 1764000000


def _rec(start, *marks, cont=False):
    out = struct.pack("<IBBHII", 0, 3 if cont else 1, 1, 16, 0x52444150, start)
    for ms, node, a in marks:
        out += struct.pack("<IBBHII", ms, 0x60, node, 1, a, 0)
    return out


def _dump(folder, history, **logs):
    (folder / "pad_history").mkdir(parents=True)
    for name, blob in history.items():
        (folder / "pad_history" / name).write_bytes(blob)
    for name, text in logs.items():
        (folder / name.replace("_log", ".log")).write_text(text)
    return folder


def _load(rec, tmp_path, n, old):
    """The save (made at FIRST in attract) put in, then the slot's own carried over."""
    new = _dump(tmp_path / ("load%d" % n), {"%d-000.part" % FIRST: _rec(FIRST - 40)}, mode_log="0 boot\n")
    rec.carry(str(old), str(new))
    return new


def _played(folder, at):
    """What the recorder does as a game starts: its file ends, the game gets one of its own."""
    h = folder / "pad_history"
    os.replace(h / ("%d-000.part" % FIRST), h / ("%d-000.rec" % FIRST))
    (h / ("%d-001.part" % at)).write_bytes(_rec(FIRST - 40, (50000, 1, at), (90000, 2, 0), cont=True))
    with open(folder / "mode.log", "a") as f:
        f.write("%d played\n" % at)
    return folder


def test_games_played_since_the_save_stay_and_are_never_joined(tmp_path):
    from pinball_decryptor.core import game_timeline as T
    rec = _tool("s3rec")
    slot = _dump(tmp_path / "boot", {"%d-000.part" % FIRST: _rec(FIRST - 40)}, mode_log="0 boot\n")
    for n in range(4):                      # played, then started again from the same save, four times
        slot = _load(rec, tmp_path, n, _played(slot, FIRST + 100 * (n + 1)))
    history = {p.name: p.read_bytes() for p in (slot / "pad_history").iterdir()}
    assert sorted(history) == ["%d-000.part" % FIRST] + ["%d-001.cut" % (FIRST + 100 * n) for n in (1, 2, 3, 4)]
    assert history["%d-000.part" % FIRST] == _rec(FIRST - 40)       # the file the loaded recorder goes on with
    b = T.Bundle(origin="t")
    b.history = history
    assert [g["started"] for g in T.games(b)] == [FIRST + 100 * n for n in (1, 2, 3, 4)]
    assert len(b.sessions()) == 5
    assert (slot / "mode.log").read_text() == "0 boot\n"            # held open by the loaded game: as it was saved
    assert (slot / "mode.log.1").read_text().count("played") == 4


def test_a_game_in_the_file_the_save_goes_on_with_is_kept_beside_it(tmp_path):
    rec, name = _tool("s3rec"), "%d-000" % FIRST
    game = _rec(FIRST - 40, (50000, 1, FIRST), (90000, 2, 0))
    old = _dump(tmp_path / "old", {name + ".rec": game})
    new = _load(rec, tmp_path, 0, old)
    assert sorted(p.name for p in (new / "pad_history").iterdir()) == [name + ".part", "%d-999.rec" % FIRST]


def test_a_cleared_or_switched_off_history_stays_so(tmp_path):
    rec = _tool("s3rec")
    old = _dump(tmp_path / "old", {"off": b""})
    new = _dump(tmp_path / "new", {"%d-000.rec" % (FIRST - 900): _rec(FIRST - 950, (1, 1, 1))})
    rec.carry(str(old), str(new))
    assert [p.name for p in (new / "pad_history").iterdir()] == ["off"]


def test_a_save_with_nothing_recorded_yet_still_tells_the_runs_apart(tmp_path):
    rec = _tool("s3rec")
    old = _dump(tmp_path / "old", {"%d-001.rec" % (FIRST + 9): _rec(FIRST - 40, (1, 1, 1), cont=True)})
    new = tmp_path / "new"
    new.mkdir()
    rec.carry(str(old), str(new))
    assert rec.session((new / "pad_history" / ("%d-001.rec" % (FIRST + 9))).read_bytes()) == FIRST + 9


def test_every_load_carries_them_before_the_old_disk_goes():
    load = _read("s3restore.sh")
    assert 0 < load.index("s3rec.py\" carry") < load.index('|| rm -rf "$SD/aside"')
    run = _read("s3run.sh")                 # and a load that failed boots with the recorder PAD-2353 adds
    assert run.index('if [ -z "$RESTORE" ]; then\nexport REC_SRC=') < run.index("<<'INNER' &")


def test_a_start_with_no_edited_game_file_still_has_a_games_layer_to_mount():
    """s3slot.sh drops games.up as each run ends, and only an edit makes it again before the load: without it the
    overlay on /games would not mount, and the start booted every time."""
    assert "games.up" in _read("s3slot.sh").split('SCRATCH="', 1)[1].split('"', 1)[0].split()
    load = _read("s3restore.sh")
    skip = [ln for ln in load.splitlines() if '"$l" = games' in ln and "continue" in ln]
    assert len(skip) == 1 and 'mkdir -p "$SD/games.up"; continue' in skip[0]


@pytest.fixture
def rig(tmp_path, monkeypatch):
    """A slot in attract, its save step ready to run (the save itself faked)."""
    monkeypatch.setitem(sys.modules, "fcntl", types.SimpleNamespace(flock=lambda *a: None, LOCK_EX=2))
    monkeypatch.setattr(os, "nice", lambda n: 0, raising=False)
    warm = _tool("s3warm")
    monkeypatch.setattr(warm, "_alive", lambda pid: True)
    monkeypatch.setattr(warm, "FREE_BYTES", 0)
    monkeypatch.setattr(warm.stern, "picture_index", lambda *a: {})
    said = []
    monkeypatch.setattr(warm, "say", said.append)
    r = warm.Rig("8", str(tmp_path / "tree"), str(tmp_path / "title" / "game"), "b")
    r.sd, r.saves = str(tmp_path / "slot"), str(tmp_path / "saves")
    r.record = os.path.join(r.saves, warm.SLOT, "record.json")
    for name in ("facts", "settings"):
        monkeypatch.setattr(r, name, lambda: {})
    monkeypatch.setattr(r, "edited", lambda: [])
    monkeypatch.setattr(r, "attract", lambda pid: True)
    slot = tmp_path / "slot"
    slot.mkdir()
    (slot / "switches.json").write_text('{"START BUTTON": [1, 10], "SERVICE SELECT": [0, 16]}')
    (slot / "nodesw").write_bytes(bytes(64))
    (slot / "spi.in").write_bytes(b"\xff" * 4)
    (slot / "s3held").write_text("")
    r.press = {"node": lambda: (slot / "nodesw").write_bytes(bytes(9) + b"\x04" + bytes(54)),
               "cpu": lambda: (slot / "spi.in").write_bytes(b"\xff\xfe\xff\xff"),
               "up": lambda: (slot / "nodesw").write_bytes(bytes(64))}
    r.during, r.waiting, r.runs, r.said, r.fails = [], [], [], said, 0

    def save(cmd, **kw):
        r.runs.append(cmd)
        if len(r.runs) <= r.fails:
            return types.SimpleNamespace(returncode=1, stdout=b"[save] could not save: a thread was busy\n")
        os.makedirs(os.path.dirname(r.record))
        for f in r.during:
            f()
        return types.SimpleNamespace(returncode=0)

    nap = time.sleep

    def sleep(s):
        if s > 1:                       # the wait between attract and the save
            for f in r.waiting:
                f()
                nap(0.3)
        else:
            nap(s)
    monkeypatch.setattr(warm, "subprocess", types.SimpleNamespace(run=save, PIPE=-1, STDOUT=-2))
    monkeypatch.setattr(warm, "time", types.SimpleNamespace(sleep=sleep, time=time.time))
    return r


def test_a_boot_left_alone_in_attract_is_saved(rig):
    assert rig.keep(1) == 0
    assert os.path.exists(rig.record) and rig.said[-1].startswith("Saved this boot")


@pytest.mark.parametrize("board", ["node", "cpu"])
def test_a_boot_is_not_saved_once_a_game_was_started(rig, board):
    rig.waiting = [rig.press[board], rig.press["up"]]
    assert rig.keep(1) == 1
    assert not rig.runs and "a game was started before" in rig.said[-1]


def test_a_save_that_trips_is_tried_again(rig):
    rig.fails = 2
    assert rig.keep(1) == 0
    assert len(rig.runs) == 3 and rig.said[-1].startswith("Saved this boot")


def test_a_save_that_never_works_says_why(rig):
    rig.fails = 9
    assert rig.keep(1) == 1
    assert len(rig.runs) == 3 and not os.path.exists(rig.record)
    assert "a thread was busy" in rig.said[-2] and "could not be saved" in rig.said[-1]


def test_a_game_started_during_the_save_drops_that_save(rig):
    rig.during = [rig.press["node"]]
    assert rig.keep(1) == 1
    assert rig.runs and not os.path.exists(os.path.dirname(rig.record))
    assert "while this boot was being saved" in rig.said[-1]
