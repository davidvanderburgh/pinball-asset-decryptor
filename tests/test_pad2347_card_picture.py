"""PAD-2347: the picture of the card that fills as it is flashed or saved: what each cell says, that it keeps step with the
bytes the bar counts, and that it reaches the page from every way a card is written."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import types

import pytest

from pinball_decryptor.core import elevated_flash as ef
from pinball_decryptor.core import rawdevice as rd
from pinball_decryptor.core.card_map import CELLS, CardMap
from pinball_decryptor.webui.window import WebWindow
from tests.test_flash_card_read_errors import _menu_case
from tests.test_flash_rewrite_changed import _CH, _N, _case, _poke

STATIC = pathlib.Path(__file__).resolve().parents[1] / "pinball_decryptor" / "webui" / "static"


class Rec:
    """What a run says, in order: ``("card", snapshot)`` and ``("bar", done, total)``."""

    def __init__(self):
        self.all = []

    def card(self, snap):
        self.all.append(("card", snap))

    def bar(self, done, total, msg=""):
        self.all.append(("bar", done, total))

    @property
    def cards(self):
        return [e[1] for e in self.all if e[0] == "card"]

    def pairs(self):
        """Each bar position with the picture on show at that moment."""
        card = None
        for e in self.all:
            if e[0] == "card":
                card = e[1]
            elif card is not None:
                yield card, e[1], e[2]


@pytest.fixture(autouse=True)
def _small_chunks(monkeypatch):
    monkeypatch.setattr(rd, "_FLASH_CHUNK", _CH)
    monkeypatch.setattr(rd, "_VERIFY_CHUNK", _CH)


# ---- the map ----------------------------------------------------------------

def test_a_cell_fills_only_when_all_of_it_is_done():
    m = CardMap(100, cells=4)
    m.wrote(0, 24)
    assert m.snapshot()["cells"] == "----"
    m.wrote(24, 30)
    assert m.snapshot()["cells"] == "ww--"
    m.wrote(54, 46)
    assert m.snapshot()["cells"] == "wwww"


def test_free_space_there_already_and_a_cell_that_is_partly_new():
    m = CardMap(100, ranges=[(0, 50), (80, 5)], cells=4)
    assert m.snapshot()["cells"] == "--.-"
    m.wrote(0, 25, held=True)
    m.wrote(25, 20, held=True)
    m.wrote(45, 5)
    m.wrote(80, 5, held=True)
    assert m.snapshot()["cells"] == "tw.t"
    m.start_check()
    assert (m.snapshot()["cells"], m.snapshot()["phase"], m.snapshot()["at"]) == ("tw.t", "check", 0)
    m.checked(0, 50)
    assert m.snapshot()["cells"] == "TW.t"
    m.checked(80, 5)
    assert m.snapshot()["cells"] == "TW.T"


def test_a_card_smaller_than_the_picture_and_odd_sizes_come_out_whole():
    for size in (1, 7, 167, 168, 169, 999_983, 31_914_983_424):
        m = CardMap(size)
        step = max(1, size // 37)
        for at in range(0, size, step):
            m.wrote(at, min(step, size - at))
        assert set(m.snapshot()["cells"]) == {"w"}, size


def test_a_run_that_only_knows_how_much_never_goes_back():
    m = CardMap(100, cells=10)
    m.fill_to(35, 100)
    m.fill_to(20, 100)
    m.fill_to(0, 0)
    assert m.snapshot()["cells"] == "www-------"
    m.fill_to(500, 100)
    assert m.snapshot()["cells"] == "w" * 10


def test_a_picture_that_cannot_be_shown_never_stops_the_write():
    def broken(_snap):
        raise RuntimeError("no window")
    m = CardMap(10, emit=broken)
    m.wrote(0, 10)
    assert set(m.cells) == {"w"}


# ---- the real write, check and save, on a plain file -------------------------

def _in_step(rec, total_cells, phase, marks):
    """The picture is where the bar is, at every bar position of *phase*, to within the one cell being filled."""
    seen = 0
    for card, done, total in rec.pairs():
        if card["phase"] != phase:
            continue
        have = sum(card["cells"].count(c) for c in marks)
        assert abs(have - done / total * total_cells) <= 1.0001, (done, total, have)
        seen += 1
    assert seen > 10


def test_a_flash_fills_the_card_in_step_with_the_bar(tmp_path):
    img, card = _case(tmp_path)
    rec = Rec()
    rd.flash_image_to_device(img, card, progress=rec.bar, on_card=rec.card)
    n = len(rec.cards[0]["cells"])
    assert set(rec.cards[0]["cells"]) == {"-"} and rec.cards[0]["phase"] == "write"
    assert rec.cards[-1]["phase"] == "check" and set(rec.cards[-1]["cells"]) == {"W"}
    _in_step(rec, n, "write", "w")
    # the last bar line of all is the write's own "Flash complete"
    _in_step(rec, n, "check", "W")


def test_a_rewrite_shows_what_was_there_already(tmp_path):
    img, card = _case(tmp_path)
    rd.flash_image_to_device(img, card)
    _poke(img, 17 * _CH + 5, b"NEW")
    rec = Rec()
    rd.flash_image_to_device(img, card, progress=rec.bar, on_card=rec.card)
    wrote = [c for c in rec.cards if c["phase"] == "write"][-1]["cells"]
    n = len(wrote)
    new = range(17 * n // _N, -(-18 * n // _N))     # every cell the changed chunk reaches into
    assert [i for i, c in enumerate(wrote) if c == "w"] == list(new)
    assert wrote.count("t") == n - len(new)
    assert set(rec.cards[-1]["cells"]) == {"T", "W"}
    _in_step(rec, n, "write", "wt")


def test_the_check_without_write_hashes_sweeps_too(tmp_path):
    img, card = _case(tmp_path)
    shutil.copyfile(img, card)
    m = CardMap(_N * _CH)
    m.wrote(0, _N * _CH)
    m.start_check()
    rd._verify_card_and_image(card, img, [(0, _N * _CH)], _N * _CH, _N * _CH, card_map=m)
    assert set(m.cells) == {"W"}


def test_the_menu_only_flash_fills_just_the_menu(tmp_path):
    img, card = _menu_case(tmp_path)
    rec = Rec()
    rd.flash_menu_to_device(img, str(card), progress=rec.bar, on_card=rec.card)
    first, last = rec.cards[0]["cells"], rec.cards[-1]["cells"]
    assert set(first) == {"t", "-"}
    assert "-" not in last and set(last) & {"W", "T"}
    assert all((a == "t") == (b == "t") for a, b in zip(first, last))      # the rest was never touched


def test_saving_a_card_fills_the_picture(tmp_path):
    _img, card = _case(tmp_path)
    rec = Rec()
    rd.read_device_to_image(card, str(tmp_path / "out.img"), progress=rec.bar, on_card=rec.card)
    assert rec.cards[0]["kind"] == "save"
    assert set(rec.cards[-1]["cells"]) == {"w"}
    _in_step(rec, len(rec.cards[0]["cells"]), "write", "w")


# ---- the ways it travels ------------------------------------------------------

class _HelperHere:
    """The elevated helper, run in this process on the parent's first look."""
    declined, exit_code, stderr = False, 0, ""

    def __init__(self, ipc):
        self.ipc, self.done = ipc, False

    def poll(self):
        if not self.done:
            self.done = True
            ef.run_helper_main(["x", "--flash-helper", self.ipc])
            return None
        return 0


@pytest.mark.parametrize("save", [False, True])
def test_the_elevated_helper_sends_the_picture_back(tmp_path, monkeypatch, save):
    img, card = _case(tmp_path)
    monkeypatch.setattr(ef, "is_admin", lambda: False)
    monkeypatch.setattr(ef, "is_device_path", lambda p: True)
    monkeypatch.setattr(ef, "_spawn_elevated_helper", _HelperHere)
    monkeypatch.setattr(rd, "_eject_device", lambda *a, **k: None)
    rec = Rec()
    if save:
        ef.read_device_with_privileges(card, str(tmp_path / "out.img"), progress=rec.bar, on_card=rec.card)
        assert set(rec.cards[-1]["cells"]) == {"w"}
    else:
        ef.flash_image_with_privileges(img, card, progress=rec.bar, on_card=rec.card)
        assert rec.cards[-1]["phase"] == "check" and set(rec.cards[-1]["cells"]) == {"W"}
    assert rec.all[0][0] == "card"                 # the picture is never behind the bar


def test_the_pipelines_hand_it_on(tmp_path, monkeypatch):
    from pinball_decryptor.core import pipeline_base
    from pinball_decryptor.plugins.cgc import pipeline as cgc
    from pinball_decryptor.plugins.stern import pipeline as stern
    got = {}

    def flash(*_a, on_card=None, **_k):
        got["flash"] = on_card
        return 1

    def read(*_a, on_card=None, **_k):
        got["read"] = on_card
        return 1
    show = object()
    monkeypatch.setattr(stern, "flash_image_with_privileges", flash)
    monkeypatch.setattr(ef, "read_device_with_privileges", read)
    monkeypatch.setattr(rd, "is_device_path", lambda p: True)
    none = [lambda *a, **k: None] * 4
    p = pipeline_base.ReadCardPipeline("dev", str(tmp_path / "o.img"), *none)
    p.set_card_cb(show)
    p._run()
    assert got["read"] is show
    for mod in (stern, cgc):
        src = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
        call = src[src.index("written = flash_image_with_privileges("):]
        assert "card_kw(self._card_cb)" in call[:call.index("except")]


def test_a_jjp_ssd_fills_with_its_percent(tmp_path):
    from tests.test_jjp_install_to_disk import DISK, TOOL_LINES, _Sink, _Wsl
    from pinball_decryptor.plugins.jjp.pipeline import RestoreToSSDPipeline
    iso = tmp_path / "multi.iso"
    iso.write_bytes(b"iso")

    def cards(**kw):
        rec = Rec()
        p = RestoreToSSDPipeline(str(iso), DISK, *_Sink().cbs(), tool_path="/t.py",
                                 executor=_Wsl({"sda"}, {"sda", "sdc"}, TOOL_LINES), **kw)
        p.set_card_cb(rec.card)
        p.run()
        return rec.cards
    got = cards()
    filled = [c["cells"].count("w") for c in got]
    assert filled[0] == 0 and 58 in filled and filled[-1] == CELLS
    assert got[-1]["phase"] == "check"
    assert cards(menu_only=True) == []             # one unknown part of the disk: no picture rather than a wrong one


def test_a_jjp_stick_fills_file_by_file(tmp_path):
    from pinball_decryptor.plugins.jjp import usbstick
    from tests.test_jjp_usbstick_copy_order import _iso
    dev = tmp_path / "dev"
    dev.mkdir()
    rec, end = Rec(), {}
    p = usbstick.UsbStickPreparePipeline(str(_iso(tmp_path)), str(dev), lambda *a: None, lambda i: None,
                                         rec.bar, lambda ok, msg="": end.update(ok=ok))
    p.set_card_cb(rec.card)
    p.run()
    assert end["ok"] is True
    assert set(rec.cards[0]["cells"]) == {"-"}
    assert set([c for c in rec.cards if c["phase"] == "write"][-1]["cells"]) == {"w"}
    assert rec.cards[-1]["phase"] == "check" and set(rec.cards[-1]["cells"]) == {"W"}


def test_the_helper_pipeline_relays_it(tmp_path, monkeypatch):
    from pinball_decryptor.core import elevated_pipeline as ep, registry

    class Pipe:
        def __init__(self, log, phase, progress, done):
            self.log, self.progress, self.done = log, progress, done

        def set_card_cb(self, cb):
            self.card = cb

        def cancel(self):
            pass

        def run(self):
            for i in range(50):
                self.card({"cells": "w" * i})
                self.progress(i, 50)
            self.done(True, "end")
    monkeypatch.setattr(registry, "load_plugins", lambda: None)
    monkeypatch.setattr(registry, "get_manufacturer", lambda k: types.SimpleNamespace(
        **{sorted(ep.FACTORIES)[0]: Pipe}))
    ep.run_in_helper({"mfr": "x", "factory": sorted(ep.FACTORIES)[0]}, str(tmp_path))
    recs = [json.loads(x) for x in (tmp_path / ep._EVENTS).read_text(encoding="utf-8").splitlines()]
    cards = [i for i, r in enumerate(recs) if r["cb"] == "card"]
    assert recs[cards[-1]]["a"] == [{"cells": "w" * 49}] and recs[-1]["cb"] == "done"
    assert len(cards) < 50 and recs[cards[0] + 1]["cb"] == "progress"      # held back with the bar, one line per tick


# ---- the window and the page ---------------------------------------------------

def _window():
    foot = {}
    store = types.SimpleNamespace(get=lambda *a: None, set=lambda *a, **k: None)      # how the run ended (PAD-2606)
    w = types.SimpleNamespace(_running=True, _footer=lambda: dict(foot), _set_footer=lambda **k: foot.update(k),
                              ctx=types.SimpleNamespace(store=store), _run_mode="flash")
    return w, foot


def test_a_finished_card_stays_and_a_failed_one_goes():
    snap = {"kind": "flash", "phase": "check", "cells": "WW", "at": 1}
    w, foot = _window()
    WebWindow.set_card(w, snap)
    WebWindow.end_card(w, True)
    assert foot["card"] == dict(snap, phase="done")
    WebWindow.set_card(w, snap)
    WebWindow.end_card(w, False)
    assert foot["card"] is None
    w, foot = _window()
    WebWindow.end_card(w, True)                # a run without a card has none at its end either
    assert "card" not in foot
    w._running = False
    WebWindow.set_card(w, snap)                # and a late one doesn't bring it back
    assert "card" not in foot


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_lit_dots_follow_the_work():
    src = (STATIC / "js" / "core" / "cardpicture.js").read_text(encoding="utf-8")
    body = re.search(r"export const ROWS.*?\n", src)[0] + src[src.index("export function litCells"):src.index("// A finished card")]
    script = body.replace("export ", "") + """
      const c = (phase, cells, at) => litCells({ phase, cells, at });
      console.log(JSON.stringify([c("write", "w---", 0), c("write", "----", 0), c("check", "wwww", 0),
        c("check", "W".repeat(13) + "w".repeat(17), 12), c("done", "WWWW", 3)]));"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [[0, 0], [-1, -1], [-1, -1], [12, 23], [-1, -1]]


def test_the_card_has_the_shape_of_an_sd_card():
    """32 x 24 mm, on its side; and the dots fill it, with no short last column."""
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    w, h = map(int, re.search(r"\.cardpic-body \{[^}]*?width: (\d+)px; height: (\d+)px", css).groups())
    assert w * 24 == h * 32
    rows = int(re.search(r"ROWS = (\d+)", (STATIC / "js" / "core" / "cardpicture.js").read_text(encoding="utf-8"))[1])
    assert "repeat(%d, 3px)" % rows in css and CELLS % rows == 0
    cols = CELLS // rows
    assert cols * 4 - 1 + 6 + 5 + 7 + 11 == w and rows * 4 - 1 + 6 + 10 == h


def test_nothing_lights_or_flashes_when_motion_is_off():
    src = (STATIC / "js" / "core" / "cardpicture.js").read_text(encoding="utf-8")
    assert "still() ? [-1, -1]" in src and "if (!still()) setOn(true)" in src
    assert 'if (document.querySelector(".scrim")) return;' in src       # the finish flash waits for the last dialog
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    rules = "\n".join(x for x in css.splitlines() if "cardpic" in x or "card-finish" in x)
    assert "infinite" not in rules and "calc(var(--dur-slow) * 3)" in rules
