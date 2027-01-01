"""PAD-2666: "Repaint" changes the picture that is there, after a few words.  The painting program is swapped for a
stand-in that turns the picture it is given into a painting; nothing is downloaded."""

import os
import sys

import numpy as np
import pytest
from PIL import Image, ImageDraw

from pinball_decryptor.core import checksums, picture_maker as maker
from tests.test_webui_images import _set_folder, _settled, _wait
from tests.webui_harness import web_app

#: "all": every colour turned round.  Else the picture a touch brighter, with its red part painted over in green.
PROGRAM = """
import sys, time
import numpy as np
from PIL import Image
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
im = np.asarray(Image.open(a["-r"]).convert("RGB")).astype(float)
if a["--llm"] == "slow":
    print("sampling started", flush=True)
    time.sleep(60)
if a["--llm"] == "refuse" or a["--llm"] == "second" and im.mean() < 20:
    print("[E] no such model --- main.cpp:3")
    sys.exit(1)
assert im.shape[:2] == (int(a["-H"]), int(a["-W"]))
if a["--llm"] == "all" or "style" in a["-p"]:
    im = 255 - im
else:
    red = (im[..., 0] > 180) & (im[..., 1] < 80)
    im = im * 0.95 + 10
    im[red] = (0, 200, 0)
print("[I] sampling started", flush=True)
Image.fromarray(im.clip(0, 255).astype("uint8")).save(a["-o"])
"""
WIDE, DARK, SEAL = "pics/wide.png", "pics/dark.png", "pics/seal.png"


@pytest.fixture(autouse=True)
def painter(tmp_path, monkeypatch):
    """The stand-in, on a PC with a graphics card; ``how`` is what it does, ``said`` every command it got."""
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(maker, "_guess", lambda: True)
    script = tmp_path / "program.py"
    script.write_text(PROGRAM, encoding="utf-8")
    real, state = maker._command, {"how": "ok", "said": []}

    def command(files, *a):
        cmd = real(files, *a)
        state["said"].append(cmd)
        return [sys.executable, str(script)] + [c for c in cmd[1:] if c != "-v"]
    monkeypatch.setattr(maker, "_command", command)
    monkeypatch.setattr(maker, "problem", lambda: "")
    monkeypatch.setattr(maker, "download_size", lambda how=None: 0)

    def ensure(*_a, how=None):
        assert how is maker.REPAINT                     # never asks for the card
        return _files(state["how"])
    monkeypatch.setattr(maker, "ensure", ensure)
    return state


def _files(how="ok"):
    return maker.Files("p", how, "m", "d", None)


def _scene(path, w=640, h=360):
    """A soft background with a red thing at 480,60 to 560,120."""
    y, x = np.mgrid[0:h, 0:w]
    im = Image.fromarray(np.dstack([40 + x * 60 // w, 60 + y * 90 // h, 120 + x * 50 // w]).astype("uint8"))
    ImageDraw.Draw(im).rectangle((480, 60, 560, 120), fill=(230, 20, 20))
    im.save(path)
    return np.asarray(im)


def _go(tmp_path, words, *jobs, files=None, **kw):
    out, got = tmp_path / "out", []
    out.mkdir(exist_ok=True)
    maker.repaint(words, list(jobs), str(out), files or _files(), 5,
                  on_picture=lambda n, p, cut: got.append((n, p, cut)), **kw)
    return [(n, Image.open(p)) for n, p, cut in got if cut is None]


# --------------------------------------------------------------- the painting
def test_a_style_is_the_whole_picture_at_the_slots_size(tmp_path, painter):
    was = _scene(tmp_path / "a.png")
    (_n, one), (_m, two) = _go(tmp_path, "woodblock.", maker.Repaint(str(tmp_path / "a.png"), (640, 360)), versions=2)
    assert one.size == two.size == (640, 360) and one.mode == "RGB"
    assert np.abs(np.asarray(one).astype(int) - (255 - was.astype(int))).mean() < 4      # in its place, all of it
    a, b = painter["said"]
    assert a[a.index("-p") + 1] == maker.STYLE_WORDS % "woodblock"
    assert [c[c.index("-s") + 1] for c in (a, b)] == ["5", "6"]
    for c in (a, b):
        assert c[c.index("--backend") + 1] == "cpu"
    assert sorted(os.listdir(tmp_path / "out")) == ["picture-1.png", "picture-2.png"]


@pytest.mark.parametrize("box", [None, (470, 50, 100, 80)])
def test_one_thing_changes_and_the_rest_is_the_games_own(tmp_path, painter, box):
    was = _scene(tmp_path / "a.png")
    [(_n, im)] = _go(tmp_path, "make it green", maker.Repaint(str(tmp_path / "a.png"), (640, 360), False, box))
    now, same = np.asarray(im), np.ones((360, 640), bool)
    assert now[90, 520][1] > 150 and now[90, 520][0] < 60
    same[20:160, 440:600] = False
    assert (now[same] == was[same]).all()
    cmd = painter["said"][0]
    assert cmd[cmd.index("-p") + 1] == "make it green. Keep everything else exactly the same."
    if box:                     # only that part was painted
        assert int(cmd[cmd.index("-W") + 1]) < 500


def test_a_picture_that_is_all_new_is_kept_whole(tmp_path):
    was = _scene(tmp_path / "a.png")
    [(_n, im)] = _go(tmp_path, "night", maker.Repaint(str(tmp_path / "a.png"), (640, 360), False), files=_files("all"))
    assert (np.asarray(im) != was).any(2).mean() > .95


def test_see_through_stays_and_half_way_is_not_darkened(tmp_path):
    im = Image.new("RGBA", (300, 300), (200, 100, 50, 0))
    im.paste((200, 100, 50, 255), (50, 50, 150, 250))
    im.paste((200, 100, 50, 128), (150, 50, 250, 250))
    im.save(tmp_path / "a.png")
    [(_n, out)] = _go(tmp_path, "x", maker.Repaint(str(tmp_path / "a.png"), (300, 300), False))
    assert out.mode == "RGBA"
    assert out.getchannel("A").tobytes() == im.getchannel("A").tobytes()
    assert abs(out.getpixel((200, 150))[0] - 200) < 12


@pytest.mark.parametrize("w,h", [(1360, 768), (1000, 100), (90, 900), (20, 20), (3000, 100), (1, 1)])
def test_any_shape_goes_there_and_back(tmp_path, w, h):
    path = tmp_path / "a.png"
    Image.fromarray(np.full((h, w, 3), (90, 140, 60), "uint8")).save(path)
    s = maker._Start(maker.Repaint(str(path), (w, h)), maker.REPAINT)
    assert all(v % 16 == 0 and 256 <= v <= 1024 for v in s.canvas)
    s.save(tmp_path / "s.png")
    with Image.open(tmp_path / "s.png") as im:
        assert im.size == s.canvas
        back = s.lay(im)
    assert back.size == (w, h)
    assert np.abs(np.asarray(back).astype(int) - (90, 140, 60)).max() <= 2


def test_a_replacement_of_another_size_comes_back_at_the_slots(tmp_path):
    _scene(tmp_path / "a.png")
    [(_n, im)] = _go(tmp_path, "x", maker.Repaint(str(tmp_path / "a.png"), (200, 150)))
    assert im.size == (200, 150)


def test_a_box_at_the_edge_and_out_of_the_picture(tmp_path):
    was = _scene(tmp_path / "a.png")
    for box in ((600, 300, 400, 400), (-50, -50, 60, 60), (639, 359, 1, 1)):
        [(_n, im)] = _go(tmp_path, "x", maker.Repaint(str(tmp_path / "a.png"), (640, 360), False, box))
        assert im.size == (640, 360) and (np.asarray(im) == was).mean() > .7


def test_a_set_goes_on_past_one_failure_with_one_seed(tmp_path, painter):
    _scene(tmp_path / "a.png")
    (tmp_path / "bad.png").write_bytes(b"no picture")
    jobs = [maker.Repaint(str(tmp_path / n), (640, 360)) for n in ("a.png", "bad.png", "a.png")]
    lost = []
    got = _go(tmp_path, "x", *jobs, on_fail=lambda n, why: lost.append((n, why)))
    assert [n for n, _im in got] == [0, 2]
    assert lost[0][0] == 1 and "bad.png could not be read" in lost[0][1]
    assert len({c[c.index("-s") + 1] for c in painter["said"]}) == 1
    lost.clear()
    with pytest.raises(maker.MakeError, match="no such model"):     # nothing works: not a night of it
        _go(tmp_path, "x", *[jobs[0]] * 5, files=_files("refuse"), on_fail=lambda n, why: lost.append(n))
    assert lost == [0]


@pytest.mark.parametrize("text", [
    "remove her shirt", "take off the dress", "take her clothes off", "Remove the woman\u2019s top.", "no clothes",
    "put her in a bikini", "undress him", "without her clothes", "a nude", "strip the woman",
    "remove the shorts and add a tail"])
def test_undressing_is_refused(text, tmp_path):
    assert maker.refusal(text, repaint=True)
    with pytest.raises(maker.MakeError):
        maker.repaint(text, [], str(tmp_path), None, 1)


@pytest.mark.parametrize("text", [
    "remove the hat", "remove the logo", "remove the shirt logo", "remove the text on the shirt", "comic strip style",
    "change the shirt to red", "replace the car with a truck", "take the logo off the car", "a knight in full dress uniform"])
def test_other_changes_are_not(text):
    assert maker.refusal(text, repaint=True) == ""


# ------------------------------------------------------------------ the window
def _open(tmp_path):
    proj = tmp_path / "proj"
    (proj / "pics").mkdir(parents=True)
    _scene(proj / WIDE)
    Image.new("RGB", (300, 300), (5, 5, 5)).save(proj / DARK)
    im = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    im.paste((90, 90, 200, 255), (60, 60, 200, 200))
    im.save(proj / SEAL)
    checksums.generate_checksums(str(proj))
    return proj


def _tab(w, proj):
    svc = w.window.service("images")
    _set_folder(w, proj)
    w.call("images.scan")
    _wait(w, _settled)
    return svc


def _mk(svc):
    return svc.get("mkpic") or {}


def _until(w, svc, cond):
    import time
    end = time.monotonic() + 60
    while time.monotonic() < end:
        w.drain()
        if cond(_mk(svc)):
            return
        time.sleep(0.03)
    raise AssertionError("still %r" % _mk(svc))


def _done(d):
    return d["state"] != "work"


@pytest.mark.parametrize("mfr,era", [("stern", "spike2"), ("jjp", None), ("spooky", None)])
def test_one_thing_from_the_menu_to_the_slot(tmp_path, painter, mfr, era):
    proj = _open(tmp_path)
    was = np.asarray(Image.open(proj / WIDE))
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        svc = _tab(w, proj)
        assert {"label": "Repaint…", "act": "repaint"} in w.call("images.menu", WIDE, [WIDE])
        assert w.call("images.act", "repaint", WIDE, [WIDE])
        d = _mk(svc)
        assert d["repaint"] and (d["w"], d["h"]) == (640, 360) and not d["both"] and not d["card"]
        assert not w.call("images.rp_start", "remove her shirt", "thing", "game", None)
        assert "undress" in _mk(svc)["error"]
        assert w.call("images.rp_start", "make it green", "thing", "game", [.73, .13, .17, .25])
        _until(w, svc, _done)
        d = _mk(svc)
        assert d["state"] == "ask" and len(d["pics"]) == 2 and d["kind"] == "thing" and d["box"]
        assert [(j["title"], j["state"]) for j in w.state("dock")["jobs"]] == [("Repaint", "done")]
        assert w.call("images.rp_use", [1])
        new = svc._assignments[WIDE]
        assert os.path.dirname(new) == str(proj / checksums.MADE_PICTURES_DIR)
        now = np.asarray(Image.open(new).convert("RGB"))
        assert now.shape == was.shape and (now[:, :400] == was[:, :400]).all() and now[90, 520][1] > 150
        # again: it goes on from what was used
        assert w.call("images.rp_open", WIDE)
        d = _mk(svc)
        assert d["both"] and d["source"] == "mine" and d["starts"][0]["mine"] == new and len(d["pics"]) == 2
        # Make a picture on the same slot is its own window
        assert w.call("images.mp_open", WIDE)
        assert not _mk(svc).get("repaint")


def test_a_set_is_one_style_and_one_undo(tmp_path, painter):
    proj = _open(tmp_path)
    rels = [WIDE, DARK, SEAL]
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        svc = _tab(w, proj)
        assert {"label": "Repaint 3 pictures…", "act": "repaint_sel"} in w.call("images.menu", WIDE, rels)
        svc._view_groups = {"g": rels}
        assert {"label": "Repaint all 3 pictures…", "act": "group_repaint"} in w.call("images.menu", "::grp::g", [])
        assert w.call("images.act", "repaint_sel", WIDE, rels + ["not/there.png"])
        d = _mk(svc)
        assert d["many"] and d["undone"] == 3 and d["skipped"] == 1
        assert w.call("images.rp_start", "comic style", "thing", "game", None)       # a set is always a style
        _until(w, svc, _done)
        assert [bool(s["path"]) for s in _mk(svc)["set"]] == [True] * 3
        assert len({c[c.index("-s") + 1] for c in painter["said"]}) == 1
        assert w.call("images.rp_use", [0, 2])
        assert set(svc._assignments) == {WIDE, SEAL}
        for r in (WIDE, SEAL):
            assert Image.open(svc._assignments[r]).size == Image.open(proj / r).size
        w.call("images.undo")
        w.drain()
        assert not any(svc._assignments.get(r) for r in rels)


def test_a_stopped_set_goes_on_where_it_was(tmp_path, painter):
    proj = _open(tmp_path)
    painter["how"] = "second"                           # the dark one fails
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        svc = _tab(w, proj)
        w.call("images.rp_open_many", [WIDE, DARK, SEAL])
        w.call("images.rp_start", "x", "style", "game", None)
        _until(w, svc, _done)
        d = _mk(svc)
        assert d["state"] == "error" and d["error"].startswith("1 of the pictures")
        assert d["undone"] == 1 and d["went"] == {"text": "x", "source": "game"}
        first, kept = painter["said"][0], [s["path"] for s in d["set"]]
        painter["how"] = "ok"
        n = len(painter["said"])
        w.call("images.rp_start", "x", "style", "game", None)
        _until(w, svc, _done)
        d = _mk(svc)
        assert d["undone"] == 0 and len(painter["said"]) == n + 1 and d["set"][0]["path"] == kept[0]
        assert painter["said"][-1][first.index("-s") + 1] == first[first.index("-s") + 1]
        # other words: all of them again
        w.call("images.rp_start", "y", "style", "game", None)
        assert _mk(svc)["undone"] == 3
        _until(w, svc, _done)
        assert len(painter["said"]) == n + 4


def test_stop_ends_it_at_once(tmp_path, painter):
    proj = _open(tmp_path)
    painter["how"] = "slow"
    with web_app(tmp_path, mfr="jjp") as w:
        svc = _tab(w, proj)
        w.call("images.rp_open", WIDE)
        w.call("images.rp_start", "x", "style", "game", None)
        _until(w, svc, lambda _d: painter["said"])
        assert w.call("images.mp_cancel")
        _until(w, svc, _done)
        assert _mk(svc)["state"] == "ask" and not _mk(svc)["pics"]


def test_the_card_is_never_looked_for(monkeypatch, tmp_path):
    """The real ensure, with everything here already."""
    monkeypatch.undo()
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(maker, "_system", lambda: "win-x64")
    monkeypatch.setattr(maker, "_guess", lambda: True)
    monkeypatch.setattr(maker, "_find_card", lambda p: pytest.fail("looked for a card"))
    monkeypatch.setattr(maker, "download_size", lambda how=None: 0)
    monkeypatch.setattr(maker, "_good", lambda p, checked: True)
    os.makedirs(os.path.dirname(maker._program()))
    open(maker._program(), "w").close()
    got = maker.ensure(how=maker.REPAINT)
    assert got.card is None and "small-painter" in got.painter
