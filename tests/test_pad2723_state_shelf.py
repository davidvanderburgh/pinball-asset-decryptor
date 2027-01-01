"""PAD-2723: a save state keeps a small picture of the game's screen, both
windows show the states as a shelf of them, and a rewind plays the last
moments backwards.

The drawing and the real save, load and rewind are proven on the rig; pinned
here is what goes wrong quietly: a slot with no picture (every older save), a
broken one, which pictures a rewind plays, and a rewind the game refused.
"""
import base64
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import types
import zlib

import pytest

from pinball_decryptor.webui import save_slots

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
RIG = os.path.join(TOOLS, "spike2_emu")
STATIC = os.path.join(ROOT, "pinball_decryptor", "webui", "static")
if RIG not in sys.path:
    sys.path.insert(0, RIG)

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="needs Node.js")
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the rig's scripts run on Linux")
JPG = b"\xff\xd8\xff\xe0 a small picture"


def _read(*name):
    with open(os.path.join(*name), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def pf():
    pytest.importorskip("PIL")
    import playfield
    return playfield


# ---- the slots' pictures, in the app ----------------------------------------

@pytest.fixture
def pics(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_SLOT_PICS", str(tmp_path / "pics"))
    return tmp_path / "pics"


def test_a_slots_picture_is_kept_as_a_file_named_after_what_is_in_it(pics):
    a = save_slots.keep_pic("jpg", base64.b64encode(JPG).decode())
    assert open(a, "rb").read() == JPG and a.endswith(".jpg")
    assert save_slots.keep_pic("jpg", base64.b64encode(JPG).decode()) == a
    # saved again: another name, so the page cannot show the old one
    assert save_slots.keep_pic("jpg", base64.b64encode(JPG + b"2").decode()) != a


@pytest.mark.parametrize("kind, words", [
    ("jpg", "not base64!"), ("jpg", ""), ("jpg", base64.b64encode(b"<svg>").decode()),
    ("png", base64.b64encode(JPG).decode())])
def test_what_is_no_picture_is_left_out(pics, kind, words):
    assert save_slots.keep_pic(kind, words) is None
    assert not pics.exists()


def test_pictures_no_list_showed_for_a_month_go(pics):
    old = save_slots.keep_pic("jpg", base64.b64encode(JPG).decode())
    new = save_slots.keep_pic("jpg", base64.b64encode(JPG + b"2").decode())
    now = os.path.getmtime(new)
    os.utime(old, (now - 31 * 86400,) * 2)
    save_slots.prune_pics(now)
    assert not os.path.exists(old) and os.path.exists(new)


# ---- and in the playfield window ---------------------------------------------

def test_the_window_reads_pictures_and_lives_with_slots_that_have_none(pf, monkeypatch):
    g = pf.GAME
    out = "\n".join(["slot|%s/slot1|5|%s|old one|1" % (g, g),
                     "slot|%s/slot2|5|%s|new one|2" % (g, g),
                     "pic|%s/slot2|jpg|%s" % (g, base64.b64encode(JPG).decode()),
                     "slot|%s/slot3|5|%s|broken|3" % (g, g),
                     "pic|%s/slot3|jpg|***" % g])
    monkeypatch.setattr(pf.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(stdout=out.encode(), stderr=b"", returncode=0))
    got = pf.state_slots()
    assert dict(got) == {"slot1": "old one", "slot2": "new one", "slot3": "broken"}
    assert list(got.pics) == ["slot2"] and got.pics["slot2"][0] == JPG


# ---- which pictures a rewind plays --------------------------------------------

def _hist(path, n, every=500, w=4, h=2, cap=128, cut=(0, 0, 0), head=None):
    """A padhist with picture i filled with the byte i."""
    stamps, body = [0.0] * cap, [bytes(w * h * 3)] * cap
    for i in range(n):
        stamps[i % cap] = 1000.0 + i * every
        body[i % cap] = bytes([i % 251]) * (w * h * 3)
    b = struct.pack("<9I", 0x54534850, 1, w, h, cap, n if head is None else head, *cut).ljust(64, b"\0")
    path.write_bytes(b + struct.pack("<%dd" % cap, *stamps) + b"".join(body))
    return str(path)


def _rows(strip):
    """The first byte of each picture in the strip, top one first."""
    data = strip["png"]
    at, idat = 8, b""
    while at < len(data):
        n, kind = struct.unpack(">I4s", data[at:at + 8])
        idat += data[at + 8:at + 8 + n] if kind == b"IDAT" else b""
        at += 12 + n
    raw = zlib.decompress(idat)
    row = 1 + strip["w"] * 3
    return [raw[i * strip["h"] * row + 1] for i in range(strip["n"])]


def test_a_rewind_plays_the_newest_first_back_to_where_it_lands(pf, tmp_path):
    got = pf.hist_strip(_hist(tmp_path / "h", 60), 5000)
    assert _rows(got) == list(range(59, 59 - got["n"], -1))
    assert got["ages"] == [500 * i for i in range(got["n"])]
    assert got["ages"][-1] == 5000 + pf.HIST_PAST_MS


def test_a_long_one_is_thinned_and_the_ring_going_round_is_no_matter(pf, tmp_path):
    got = pf.hist_strip(_hist(tmp_path / "h", 300), 10000)
    assert got["n"] == pf.HIST_MAX
    assert got["ages"][0] == 0 and got["ages"][-1] == 10000 + pf.HIST_PAST_MS
    assert got["ages"] == sorted(got["ages"]) and _rows(got)[0] == 299 % 251


def test_after_the_game_went_back_the_dropped_pictures_still_play(pf, tmp_path):
    """F8 in the game window: the window hears of it when it is done, and by
    then the renderer has taken the pictures off the end."""
    h = _hist(tmp_path / "h", 60, head=40, cut=(60, 40, 3))
    assert _rows(pf.hist_strip(h, 10000, cuts=2))[0] == 59
    # the next press, with that rewind already known, starts from where it landed
    assert _rows(pf.hist_strip(h, 10000, cuts=3))[0] == 39


@pytest.mark.parametrize("make", [
    lambda p: None, lambda p: p.write_bytes(b""), lambda p: p.write_bytes(b"x" * 5000),
    lambda p: _hist(p, 0), lambda p: (_hist(p, 60), p.write_bytes(p.read_bytes()[:1500]))])
def test_no_history_or_a_broken_one_plays_nothing(pf, tmp_path, make):
    make(tmp_path / "h")
    assert pf.hist_strip(str(tmp_path / "h"), 10000) is None


def test_the_reader_and_the_c_header_agree(pf):
    c = _read(RIG, "padhist.h")
    num = {k: int(v, 0) for k, v in re.findall(r"#define (PADHIST_\w+)\s+(0x[0-9a-f]+|\d+)u?\b", c)}
    assert num["PADHIST_MAGIC"] == pf.HIST_MAGIC and num["PADHIST_VER"] == 1
    assert struct.calcsize("<9I7I") == pf.HIST_STAMPS and "unsigned pad[7];" in c


# ---- the button ----------------------------------------------------------------

def _window(pf, avail):
    w = pf.Playfield.__new__(pf.Playfield)
    sent = []
    w.keys = types.SimpleNamespace(pipe=types.SimpleNamespace(rewind=lambda: sent.append("press") or True))
    w.run = types.SimpleNamespace(cuts=0, avail_ms=avail)
    w._tapes = []
    w.send_tape = lambda ms, cuts, landed=False: sent.append(("tape", ms, landed))
    w.publish = lambda what, data=None: sent.append((what, data))
    return w, sent


def test_the_press_goes_to_the_game_before_its_pictures_are_read(pf):
    w, sent = _window(pf, 30000)
    assert w.api_rewind() is True
    assert sent == ["press", ("tape", pf.REWIND_MS, False)]
    w.rewound(1, 10974, 0)
    assert sent[-1] == ("landed", {"back_ms": 10974}) and not w._tapes


def test_nothing_plays_for_a_press_the_game_will_refuse(pf):
    """padrewind.c goes back to nothing younger than a second."""
    assert "if (age < %d) continue;" % pf.REWIND_LEAST_MS in _read(RIG, "padrewind.c")
    w, sent = _window(pf, 513)
    assert w.api_rewind() is True and sent == ["press"]


def test_f8_in_the_game_window_sends_its_pictures_when_it_is_done(pf):
    w, sent = _window(pf, 30000)
    w.rewound(1, 9000, 0)
    assert sent == [("tape", 9000, True)]


# ---- the page's own sums -------------------------------------------------------

@needs_node
def test_the_shelf_knows_a_new_save_from_a_list_read_again(tmp_path):
    js = _read(STATIC, "js", "core", "stateshelf.js")
    body = js[js.index("const NEW_S"):js.index("// lift: {id, n}")].replace("export ", "")
    src = tmp_path / "t.mjs"
    src.write_text(body + """
      const id = (r) => r.ref, now = 1000000;
      const a = { ref: "a", pic: "1", at: now - 5000 }, b = { ref: "b", pic: "2", at: now - 2 };
      const old = { ref: "o", pic: "9", at: now - 90000 };
      const was = (...r) => new Map(r.map((x) => [id(x), stamp(x)]));
      console.log(JSON.stringify({
        first: landed(null, [a, b], id, now), fresh: landed(was(a), [a, b], id, now),
        again: landed(was(a, b), [a, b], id, now), other: landed(was(a), [old], id, now),
        over: landed(was({ ...b, pic: "1", at: now - 99 }), [b], id, now),
        keys: [stepTo("ArrowRight", 0, 5, 3), stepTo("ArrowDown", 1, 5, 3), stepTo("ArrowDown", 3, 5, 3),
               stepTo("End", 0, 5, 3), stepTo("Home", 4, 5, 3), stepTo("Enter", 1, 5, 3), stepTo("ArrowUp", -1, 5, 3)],
      }));""", encoding="utf-8")
    got = json.loads(subprocess.check_output([NODE, str(src)], timeout=60))
    assert got == {"first": [], "fresh": ["b"], "again": [], "other": [], "over": ["b"],
                   "keys": [1, 4, 3, 4, 0, -1, 0]}


def test_reduced_motion_is_asked_before_anything_moves():
    js = _read(RIG, "pfpage", "pf.js")
    tape = js[js.index("const tape = "):js.index("const tape = ") + 1800]
    assert "if (still()) return;" in tape
    assert _read(STATIC, "js", "core", "stateshelf.js").count("lessMotion()") >= 2


# ---- savepic.sh ------------------------------------------------------------------

def _savepic(*args, **env):
    r = subprocess.run(["bash", os.path.join(RIG, "savepic.sh")] + [str(a) for a in args],
                       capture_output=True, timeout=60, env=dict(os.environ, **env))
    assert r.returncode == 0, r.stderr
    return r.stdout.decode()


@on_linux
def test_a_slot_s_picture_is_listed_and_one_without_says_nothing(tmp_path):
    assert _savepic("record", tmp_path, "g/slot1") == ""
    (tmp_path / "slot.jpg").write_bytes(JPG)
    assert _savepic("record", tmp_path, "g/slot1") == "pic|g/slot1|jpg|%s\n" % base64.b64encode(JPG).decode()


@on_linux
def test_a_save_never_fails_or_waits_for_a_picture(tmp_path):
    dump, slot = tmp_path / "dump", tmp_path / "slot"
    dump.mkdir(), slot.mkdir()
    _savepic("ask", dump)
    assert (dump / "glthumb.req").exists()
    _savepic("keep", dump, slot)                    # nobody drew one
    assert not os.listdir(slot) and not (dump / "glthumb.req").exists()
    _savepic("ask", tmp_path / "gone")
    _savepic("keep", tmp_path / "gone", tmp_path / "gone")


def test_every_rig_that_saves_keeps_a_picture():
    for name in ("spike2_emu/savegame.sh", "spike1_emu/s1savestate.sh", "spike3_emu/s3state.sh",
                 "cgc_emu/cgcsavestate.sh", "xbox_emu/boxsave.sh"):
        assert "savepic.sh" in _read(TOOLS, *name.split("/")), name
    # (CGC and the boxed makers list theirs through the Spike 1 script)
    for name in ("spike2_emu/slots.sh", "spike1_emu/s1slots.sh"):
        assert "savepic.sh\" record" in _read(TOOLS, *name.split("/")), name


@on_linux
def test_a_save_being_made_is_not_listed_and_the_tab_hears_when_it_is_whole(tmp_path):
    """The tab read the list while the save was being packed, and showed a tile without its picture for good."""
    saves = tmp_path / "saves"
    slot = saves / "godzilla_le" / "slot1"
    slot.mkdir(parents=True)
    (slot / "slot.meta").write_text("game=godzilla_le\n")
    status = _read(TOOLS, "spike2_emu", "status.sh")
    part = status[status.index("S3SAVES="):status.index("    echo \"saves_mtime=$sm\"")] + "    echo \"saves_mtime=$sm\""
    lists = _read(TOOLS, "spike2_emu", "slots.sh")
    skip = [ln for ln in lists.splitlines() if ".saving" in ln and ln.strip().startswith("[")]
    assert len(skip) == 1

    def ask():
        sh = ("PAD_ROOT=%s PAD_S3_SAVES=%s/s3\n%s\nSAVES=$PAD_ROOT/saves\nfor d in \"$SAVES\"/*/*/; do\n"
              "s=${d%%/}; s=${s#\"$SAVES\"/}\n%s\necho slot=$s\ndone\n" % (tmp_path, tmp_path, part, skip[0]))
        return subprocess.run(["bash", "-c", sh], capture_output=True, text=True).stdout
    before = ask()
    assert "saves_mtime=" in before and "slot=godzilla_le/slot1" in before
    mark = saves / "godzilla_le" / ".slot1.saving"
    mark.write_text("")
    assert ask() == ""
    mark.unlink()
    after = ask()
    assert "slot=godzilla_le/slot1" in after and after != before
    # a Spike 3 save is told of as well
    (tmp_path / "s3" / "fallout_le" / "a").mkdir(parents=True)
    assert ask().split()[0] != after.split()[0]
    # one left behind by a PC that went down hides nothing for long
    mark.write_text("")
    os.utime(mark, (1, 1))
    assert "slot=godzilla_le/slot1" in ask()
