"""PAD-2612: the machine that fills beside the bar while a card is sent to it (core/send_map.py, sendpicture.js)."""

import json
import pathlib
import random
import shutil
import subprocess
import types

import pytest

from pinball_decryptor.core import remote_send as R
from pinball_decryptor.core import remote_send_jjp as J
from pinball_decryptor.core import send_pieces as SP
from pinball_decryptor.core.send_map import CELLS, SendMap, picture_of
from pinball_decryptor.webui.window import WebWindow
from tests.test_pad1587_jjp_remote_access import PIC, Jjp, _build
from tests.test_remote_send import (BUILD_RANGES, NEW_ROOT, NEW_VERSION, SSH_ROOT, STOCK_GAMES, FakeMachine,
                                    FakeTarget, FullMachine, build_games, make_plan)
from tests.test_send_pieces import P, PieceMachine

STATIC = pathlib.Path(__file__).resolve().parents[1] / "pinball_decryptor" / "webui" / "static"


def rnd(n, seed):
    return random.Random(seed).randbytes(n)


class Watched:
    """A picture and the bar of one Send; every step of the bar that counts files must be what the picture has."""

    def __init__(self, machine):
        self.snaps, self.steps, self.wrong = [], [], []
        self.pic = machine.picture = SendMap(emit=self.snaps.append)

    def bar(self, done, total, what=""):
        if what.startswith(("Updating", "Uploading")):
            self.steps.append((done, total))
            if self.pic.sent + self.pic.kept != done:
                self.wrong.append((what, done, self.pic.sent, self.pic.kept))

    def check(self):
        assert self.steps and not self.wrong
        assert self.steps[-1][0] == self.steps[-1][1]
        assert "-" not in self.snaps[-1]["cells"]       # all of it landed, before finish() says so


# ---- the map -------------------------------------------------------------------

def test_sent_and_kept_fill_the_machine_apart():
    got = []
    m = SendMap(emit=got.append)
    m.show()
    assert got[-1]["phase"] == "compare" and set(got[-1]["cells"]) == {"-"} and got[-1]["file"] == -1
    m.plan([("/a", CELLS * 5), ("/empty", 0), ("/b", CELLS * 5)])
    m.held("/a", 0, CELLS * 5)
    assert got[-1]["file"] == -1                        # nothing on the wire for a piece that was there
    m.landed("/b", 0, CELLS)
    half = CELLS // 2
    assert got[-1]["cells"][:half] == "t" * half and "w" in got[-1]["cells"][half:] and "-" in got[-1]["cells"]
    assert got[-1]["file"] == 1 and got[-1]["frac"] == .2 and got[-1]["kind"] == "send"


def test_an_upload_started_again_never_goes_back_or_counts_twice():
    m = SendMap()
    m.plan([("/a", 1000)])
    for done in (300, 600, 100, 500, 700, 1000, 1000):
        m.upto("/a", done)
    assert m.sent == 1000 and set(m.cells) == {"w"}
    m.landed("/a", 0, 400)                              # put right after its check: it was all there
    m.upto("/nobody", 5)
    assert m.sent == 1000


def test_a_file_on_its_way_says_how_much_of_what_is_sent_is_over():
    m = SendMap()
    m.plan([("/a", 1000)])
    m.held("/a", 0, 600)
    m.landed("/a", 600, 100)
    assert m.frac == .25


def test_a_send_that_starts_over_starts_empty_and_a_finished_one_is_whole():
    m = SendMap()
    m.plan([("/a", 1000)])
    m.upto("/a", 500)
    m.plan([("/b", 500)])
    assert set(m.cells) == {"-"} and m.sent == 0 and m.file == -1
    m.finish()
    assert set(m.cells) == {"w"}
    m = SendMap()
    m.plan([])
    m.finish()
    assert m.cells == ["t"] * CELLS                     # nothing to send: it had it all


def test_the_file_on_the_wire_does_not_flood_the_page():
    now, got = [0.0], []
    m = SendMap(emit=got.append, clock=lambda: now[0])
    m.plan([("/a", 10 ** 9)])
    for i in range(1, 1001):
        now[0] += .001
        m.upto("/a", i * 1000)
    assert 5 <= len(got) <= 15


def test_a_send_nobody_watches_has_no_picture():
    pic = picture_of(object())
    pic.plan([("/a", 1)])
    pic.upto("/a", 1)
    pic.held("/a", 0, 1)


# ---- in step with the bar, on every engine ---------------------------------------

def test_the_quick_send_moves_the_picture_with_the_bar():
    m = FakeMachine()
    w = Watched(m)
    R.send(make_plan(STOCK_GAMES, build_games(), BUILD_RANGES), m, progress=w.bar)
    w.check()
    assert w.pic.sent and not w.pic.kept                # whole files, beside the old ones


def test_the_whole_image_send_moves_the_picture_with_the_bar(monkeypatch):
    monkeypatch.setattr(R, "DELTA_BLOCK", 1024)
    monkeypatch.setattr(R, "DELTA_BATCH", 2)
    root = dict(NEW_ROOT, **{"etc/big": ("file", rnd(9000, 3)[:4000] + rnd(5000, 4))})
    m = FullMachine(root=dict(SSH_ROOT, **{"etc/big": ("file", rnd(9000, 3))}))
    w = Watched(m)
    R.sync(FakeTarget(NEW_VERSION, root), m, progress=w.bar)
    w.check()
    assert w.pic.sent and w.pic.kept


def test_a_send_with_no_room_beside_shows_the_parts_kept_in_place(monkeypatch):
    monkeypatch.setattr(SP, "PIECE", P)
    big = rnd(P * 40, 16)
    src = dict(STOCK_GAMES, **{"kingkong/scene.asset": ("file", big, {"block": 500})})
    out = dict(src, **{"kingkong/scene.asset": ("file", rnd(P * 3, 17) + big[P * 3:], {"block": 500, "mtime": 9})})
    used = sum(len(e[1]) for p, e in PieceMachine(games=src).fs.items() if e[0] == "file" and p.startswith("/games/"))
    m = PieceMachine(games=src, free=used + R.SPARE + 10)
    w = Watched(m)
    R.send(make_plan(src, out, {"/games/kingkong/scene.asset": [(0, P * 40)]}), m, progress=w.bar)
    w.check()
    assert (w.pic.sent, w.pic.kept) == (P * 3, P * 37)


def test_a_machine_that_reports_no_upload_progress_still_fills():
    m = FullMachine(root=SSH_ROOT)
    real = m.upload
    m.upload = lambda path, f, size, mode, uid, gid, callback=None: real(path, f, size, mode, uid, gid)
    pic = m.picture = SendMap()
    R.sync(FakeTarget(NEW_VERSION, NEW_ROOT), m)
    assert "-" not in pic.cells


def _pieces_case():
    a, b = rnd(P * 40, 1), rnd(P * 30, 2)
    old = {"g": ("dir",), "g/a.bin": ("file", a), "g/b.bin": ("file", b)}
    new = {"g": ("dir",), "g/a.bin": ("file", a[:P * 10] + rnd(P * 8, 5) + a[P * 18:]),
           "g/b.bin": ("file", a[P * 10:P * 18] + b[P * 8:]), "g/new.mov": ("file", rnd(P * 12 + 7, 6))}
    return old, new


def test_pieces_kept_copied_and_sent_each_show_as_what_they_are(monkeypatch):
    monkeypatch.setattr(SP, "PIECE", P)
    monkeypatch.setattr(R, "DELTA_BATCH", 1)
    old, new = _pieces_case()
    m = PieceMachine(games=old, root=SSH_ROOT)
    w = Watched(m)
    R.sync(FakeTarget(new, SSH_ROOT), m, progress=w.bar)
    w.check()
    assert w.pic.sent == P * 8 + P * 12 + 7             # what the machine had nowhere
    assert w.pic.kept == P * 32 + P * 30                # in place, and the 8 pieces copied out of a.bin
    assert {"w", "t"} == set(w.snaps[-1]["cells"])


def test_every_other_makers_send_moves_the_picture_with_the_bar(tmp_path):
    m = Jjp()
    w = Watched(m)
    J.send_build(_build(tmp_path, {PIC: rnd(5000, 1), "/jjpe/gen1/Wonka/extra.dat": rnd(3000, 2)}), m, progress=w.bar)
    w.check()
    assert w.pic.sent == 8000


def test_the_plan_knows_where_the_kept_pieces_are(monkeypatch):
    monkeypatch.setattr(SP, "PIECE", 4)
    h = "abcdef"
    plan = SP.plan({"/f": (22, list(h))}, [("/f", [(c, 2 if i == 5 else 4) for i, c in enumerate("abXdef")])])
    assert plan.keeps == {"/f": [(0, 8), (12, 10)]} and plan.kept == 18


# ---- the run, the window and the page --------------------------------------------

def _pipeline(monkeypatch, machine, snaps, done, target):
    pipe = R.SendPipeline("card.raw", "192.168.4.130", lambda *a, **k: None, lambda *a: None, lambda *a, **k: None,
                          lambda ok, said: done.append(ok), connect_fn=lambda address: machine)
    pipe.set_card_cb(snaps.append)
    monkeypatch.setattr(R, "send_image", lambda image, m, log, progress, cancel, **k: R.sync(target, m, log, progress, cancel))
    return pipe


def test_a_stopped_send_keeps_the_machine_part_filled(monkeypatch):
    monkeypatch.setattr(SP, "PIECE", P)
    monkeypatch.setattr(R, "DELTA_BATCH", 1)
    old, new = _pieces_case()
    m = PieceMachine(games=old, root=SSH_ROOT)
    m.close = lambda: None
    snaps, done = [], []
    pipe = _pipeline(monkeypatch, m, snaps, done, FakeTarget(new, SSH_ROOT))
    monkeypatch.setattr(pipe, "_card_cb", lambda s: (snaps.append(s), "w" in s["cells"] and pipe.cancel()))
    pipe.run()
    assert done == [False]
    assert snaps[0]["phase"] == "compare" and {"-", "w", "t"} == set(snaps[-1]["cells"])


def test_a_finished_run_lights_the_whole_machine_even_with_nothing_to_send(monkeypatch):
    _old, new = _pieces_case()
    m = PieceMachine(games=new, root=SSH_ROOT)
    m.close = lambda: None
    snaps, done = [], []
    _pipeline(monkeypatch, m, snaps, done, FakeTarget(new, SSH_ROOT)).run()
    assert done == [True] and set(snaps[-1]["cells"]) == {"t"}


@pytest.mark.parametrize("kind,ok,left", [("send", True, "done"), ("send", False, "stopped"), ("save", True, "done"),
                                          ("save", False, None), ("flash", False, None)])
def test_only_a_stopped_send_keeps_its_picture(kind, ok, left):
    foot = {"card": {"kind": kind, "phase": "send", "cells": "w-"}}
    store = types.SimpleNamespace(get=lambda *a: None, set=lambda *a, **k: None)
    w = types.SimpleNamespace(_footer=lambda: dict(foot), _set_footer=lambda **k: foot.update(k), _run_mode="write",
                              ctx=types.SimpleNamespace(store=store))
    WebWindow.end_card(w, ok)
    assert (foot["card"] or {}).get("phase") == left


def test_the_app_shows_the_picture_of_a_send(tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    monkeypatch.setattr(R.SendPipeline, "run", lambda self: None)
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.app._start_send, str(tmp_path / "card.raw"), "192.168.4.130")
        assert w.app.pipeline._card_cb == w.app._post_card
        w.run(lambda: w.window.set_running(False, mode="write"))


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_page_draws_what_the_map_says():
    src = (STATIC / "js" / "core" / "sendpicture.js").read_text(encoding="utf-8")
    body = "\n".join(x for x in src[:src.index("const Dot =")].splitlines() if not x.startswith("import "))
    script = body.replace("export ", "") + """
      const card = (phase, cells, file, frac, at) => ({ phase, cells, file, frac, at });
      const kinds = (c) => machineDots(c).reduce((a, k) => ({ ...a, [k]: (a[k] || 0) + 1 }), {});
      console.log(JSON.stringify({ n: MACHINE.length, wide: Math.max(...MACHINE.map((d) => d[0])) < COLS,
        feet: MACHINE[0][1], top: MACHINE[MACHINE.length - 1][1],
        part: kinds(card("send", "tw--", 0, .5, 1)), stop: kinds(card("stopped", "tw--", 0, .5, 1)),
        tiles: [0, .5, 1].map((f) => tileAt(card("send", "w-", 0, f, 0))),
        none: [tileAt(card("done", "ww", 0, 1, 1)), tileAt(card("compare", "--", -1, 0, 0))],
        stopped: tileAt(card("stopped", "w-", 0, .5, 0)) }));"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["n"] == CELLS and got["wide"] and got["feet"] == 14 and got["top"] == 0
    assert set(got["part"]) == {"had", "new at", ""} and set(got["stop"]) == {"had", "new", ""}
    assert got["tiles"] == sorted(set(got["tiles"])) and got["none"] == [-1, -1]
    assert got["stopped"] == got["tiles"][1]            # it stays where it was


def test_nothing_moves_when_motion_is_off():
    src = (STATIC / "js" / "core" / "sendpicture.js").read_text(encoding="utf-8")
    assert "still() && !stopped ? -1" in src and "useFinish(card.phase === \"done\")" in src
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    assert "infinite" not in "\n".join(x for x in css.splitlines() if ".sendpic" in x)
