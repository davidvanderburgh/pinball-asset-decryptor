"""PAD-2483: the games on any maker's multi-boot file (webui/multi_games.py), read once by its builder's ``inspect``
and used in three places: My machines' rows, Select card's boot menu picture, and a multi-boot picked on Extract
opening in Multi-boot.  The builders are faked at the one place every tool step runs (card_preview.Runner.run)."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest
from PIL import Image

from pinball_decryptor.core import runtime
from pinball_decryptor.webui import card_preview as CP
from pinball_decryptor.webui import multi_games as MG
from pinball_decryptor.webui.multiboot_backend import BACKENDS
from tests.webui_harness import web_app

ROOT = Path(__file__).resolve().parents[1]
#: What each builder says of an ordinary file, all with exit 2
REFUSALS = {
    "jjp": "x.iso carries no /jjp/padselect: it is not a multi-boot ISO",
    "bof": "x.fun carries no boot menu: it is not a multi-boot",
    "dp": "x.zip is not a zip",
    "s1": "the card has not been read for a menu",
    "spooky": "x is not a Spooky update the menu takes",
}


class Tools:
    """Stands in for every tool step: what ``inspect`` says of each file, and a menu picture."""

    def __init__(self):
        self.cards, self.runs, self.out = {}, [], ""

    def multi(self, path, *titles, art=True):
        self.cards[os.path.basename(path)] = {"titles": titles, "art": art}

    def refuse(self, path, text, code=2):
        self.cards[os.path.basename(path)] = {"code": code, "text": text}

    @property
    def reads(self):
        return [a for label, a in self.runs if label == "Reading the games"]

    def __call__(self, runner, label, argv, timeout=0):
        if runner.cancelled:
            raise CP.Cancelled()
        line = " ".join(map(str, argv))
        self.runs.append((label, line))
        if label == "Finding the menu program":
            return "selector: /x/padselect\n"
        if label == "Drawing the menu":
            raise CP.StepFailed("Drawing the menu failed (exit 1)", 1, "")
        name, card = next((n, c) for n, c in self.cards.items() if n in line)
        if "text" in card:
            raise CP.StepFailed("Reading the games failed: " + card["text"], card["code"], card["text"])
        folder = next(Path(CP.cache_root()) / d / "media" for d in os.listdir(CP.cache_root())
                      if self.folders.get(d) == name)
        images = []
        for i, t in enumerate(card["titles"]):
            if card["art"]:
                Image.new("RGB", (320, 180), (40 * i, 90, 120)).save(folder / ("g%d.png" % i))
            images.append({"device": "b%d" % i, "title": t, "subtitle": "", "art": "g%d.png" % i if card["art"] else ""})
        return "a line from the shell\n" + json.dumps({"images": images, "groups": [], "default": 0, "timeout": 10})


@pytest.fixture
def tools(tmp_path, monkeypatch):
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    t = Tools()
    t.folders = {}
    real = CP.card_key

    def key(path):
        k = real(path)
        if k:
            t.folders[k] = os.path.basename(path)
        return k
    monkeypatch.setattr(CP, "card_key", key)
    monkeypatch.setattr(CP.Runner, "run", lambda self, label, argv, timeout=0: t(self, label, argv, timeout))
    # this PC's own Linux is not asked, and what it would say is not left for the next test
    monkeypatch.setattr(runtime, "_STATUS_CACHE", {"when": 0.0, "value": None})
    monkeypatch.setattr(runtime, "_status", lambda runner=None: ("absent", "not installed"))
    monkeypatch.setattr(CP, "rig_off", lambda: False)
    monkeypatch.setattr(CP, "tool_steps", lambda path, out, runner: runner.run)
    return t


def _file(tmp_path, name):
    p = tmp_path / name
    p.write_bytes(name.encode() * 400)
    return str(p)


def _until(w, ok, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        if ok():
            return True
        time.sleep(0.03)
    return ok()


# -- the shared reader -------------------------------------------------------------------------------------------

def test_the_games_are_read_once_and_kept(tmp_path, tools):
    path = _file(tmp_path, "two.iso")
    tools.multi(path, "Wonka", "Wonka modded")
    assert MG.cached(path, "jjp") is None and tools.reads == []          # asking never reads
    got = MG.look(path, "jjp")
    assert got["titles"] == ["Wonka", "Wonka modded"]
    assert [Path(a).name for a in got["art"]] == ["g0.png", "g1.png"]
    assert len(got["thumbs"]) == 2 and all(os.path.isfile(t) for t in got["thumbs"])
    assert MG.look(path, "jjp") == got == MG.cached(path, "jjp") and len(tools.reads) == 1
    # a changed file is another card
    time.sleep(0.01)
    with open(path, "ab") as f:
        f.write(b"more")
    assert MG.cached(path, "jjp") is None


@pytest.mark.parametrize("platform", sorted(REFUSALS))
def test_an_ordinary_file_is_kept_as_one_game(tmp_path, tools, monkeypatch, platform):
    path = _file(tmp_path, "one.bin")
    tools.refuse(path, REFUSALS[platform])
    assert MG.look(path, platform) == {} == MG.look(path, platform) and len(tools.reads) == 1
    # a newer app may know a menu this one does not
    monkeypatch.setattr(MG, "__version__", "99.0.0")
    assert MG.cached(path, platform) is None


@pytest.mark.parametrize("code,text", [(1, "wsl: no distribution"), (2, "no board key for this card"),
                                       (1, "carries no boot menu")])
def test_a_file_that_could_not_be_read_is_asked_again(tmp_path, tools, code, text):
    path = _file(tmp_path, "cut.fun")
    tools.refuse(path, text, code)
    for n in (1, 2):
        with pytest.raises(RuntimeError):
            MG.look(path, "bof")
        assert MG.cached(path, "bof") is None and len(tools.reads) == n


def test_a_picture_cleaned_out_of_the_temp_folder_is_read_again(tmp_path, tools):
    path = _file(tmp_path, "two.fun")
    tools.multi(path, "A", "B")
    os.remove(MG.look(path, "bof")["thumbs"][1])
    assert MG.cached(path, "bof") is None
    assert len(MG.look(path, "bof")["thumbs"]) == 2 and len(tools.reads) == 2


@pytest.mark.parametrize("platform", sorted(set(BACKENDS) - {"stern"}))
def test_each_maker_is_read_by_its_own_builder(tmp_path, tools, platform):
    path = _file(tmp_path, "two.bin")
    tools.multi(path, "A", "", art=False)
    assert MG.look(path, platform)["titles"] == ["A", "Game 2"]          # no name on the card: still a row
    be = BACKENDS[platform]
    assert Path(be.tool).name in tools.reads[0] and be.card_flag in tools.reads[0] and "--json" in tools.reads[0]


def test_no_tool_runs_with_the_rig_off(tmp_path, tools, monkeypatch):
    monkeypatch.setattr(CP, "rig_off", lambda: True)
    with pytest.raises(RuntimeError):
        MG.look(_file(tmp_path, "x.iso"), "jjp")
    assert tools.runs == []


def test_the_platform_is_the_makers_or_what_is_on_a_stern_card(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import formats, spike3
    path = _file(tmp_path, "x.raw")
    assert [MG.platform_of(k, path) for k in ("jjp", "ap", "stern", "williams")] == ["jjp", "ap", "stern", ""]
    monkeypatch.setattr(formats, "detect_spike1_game", lambda p: "wn")
    assert MG.platform_of("stern", path) == "s1"
    monkeypatch.setattr(spike3, "is_spike3_card", lambda p: True)
    assert MG.platform_of("stern", path) == "s3"


# -- the menu's picture ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("platform", ["s1", "cgc"])
def test_a_words_only_menu_is_drawn_without_any_tool(tmp_path, tools, platform):
    path = _file(tmp_path, "two.img")
    tools.multi(path, "FIRST", "SECOND", art=False)
    got = MG.look(path, platform)
    out = os.path.join(CP.cache_root(), CP.card_key(path))
    before = len(tools.runs)
    shot = CP.menu_png(path, out, CP.Runner(), platform=platform, info=got["info"])
    assert len(tools.runs) == before
    with Image.open(shot["src"]) as im:
        assert im.size == (shot["w"], shot["h"]) and len(im.convert("RGB").getcolors(1 << 20)) > 1


def test_picking_a_file_never_asks_for_a_password_on_linux(tmp_path, tools, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    for platform in ("jjp", "s3"):
        with pytest.raises(RuntimeError, match="password"):
            CP.menu_png("x", str(tmp_path / "out"), CP.Runner(), platform=platform, info={"images": [{}, {}]})
    assert tools.runs == []


# -- Select card -------------------------------------------------------------------------------------------------

def _shown(w, path):
    w.call("card.look", path)
    assert _until(w, lambda: (w.state("card")["preview"] or {}).get("state") != "loading"
                  and not getattr(w.window.service("card"), "_preview_busy", False))
    return w.state("card")["preview"]


def test_select_card_shows_the_boot_menu_of_another_maker(tmp_path, tools, monkeypatch):
    path = _file(tmp_path, "two.pkg")
    tools.multi(path, "Lovecraft", "Lovecraft B")
    asked = []

    def draw(p, out, runner, platform="stern", info=None):
        asked.append(platform)
        dst = os.path.join(out, "menu.png")
        Image.new("RGB", (640, 360)).save(dst)
        return {"src": dst, "w": 640, "h": 360}
    monkeypatch.setattr(CP, "menu_png", draw)
    with web_app(tmp_path, mfr="ap") as w:
        w.call("card.look", path)
        assert _until(w, lambda: (w.state("card")["preview"] or {}).get("state") == "ready")
        p = w.state("card")["preview"]
        assert (p["kind"], p["games"], p["titles"], p["w"]) == ("menu", 2, ["Lovecraft", "Lovecraft B"], 640)
        assert asked == ["ap"]
        # Refresh asks the file again
        w.call("card.refresh")
        assert _until(w, lambda: len(tools.reads) == 2)


def test_select_card_falls_back_to_a_games_picture(tmp_path, tools):
    path = _file(tmp_path, "two.fun")
    tools.multi(path, "Labyrinth", "Labyrinth B")
    with web_app(tmp_path, mfr="bof") as w:
        w.call("card.look", path)
        assert _until(w, lambda: (w.state("card")["preview"] or {}).get("state") == "ready")
        p = w.state("card")["preview"]
        assert p["kind"] == "game" and p["note"].startswith("Showing a game's picture instead of the menu")
        assert (p["w"], p["h"]) == (320, 180) and p["games"] == 2


def test_select_card_says_nothing_new_about_an_ordinary_file(tmp_path, tools, monkeypatch):
    path = _file(tmp_path, "one.fun")
    tools.refuse(path, REFUSALS["bof"])
    monkeypatch.setattr(CP, "menu_png", lambda *a, **k: pytest.fail("no menu to draw"))
    with web_app(tmp_path, mfr="bof") as w:
        w.call("card.look", path)
        assert _until(w, lambda: len(tools.reads) == 1 and MG.cached(path, "bof") == {})
        w.drain()
        p = w.state("card")["preview"]
        assert p["state"] == "none" and not p.get("games") and not p.get("note")


# -- My machines -------------------------------------------------------------------------------------------------

def test_a_machines_row_names_the_games_once_the_page_opens(tmp_path, tools):
    two, one = _file(tmp_path, "two.iso"), _file(tmp_path, "one.iso")
    tools.multi(two, "Wonka", "Wonka modded")
    tools.refuse(one, REFUSALS["jjp"])
    saved = [{"id": "a", "name": "Wonka", "manufacturer": "jjp", "card": two},
             {"id": "b", "name": "Hobbit", "manufacturer": "jjp", "card": one}]
    with web_app(tmp_path, settings={"machines": saved}) as w:
        rows = lambda: {r["id"]: r for r in w.state("shellx")["machines"]["rows"]}     # noqa: E731
        assert _until(w, lambda: len(rows()) == 2)
        assert rows()["a"]["games"] == [] and tools.reads == []          # nobody is looking: nothing is read
        w.call("shellx.machines_open")
        assert _until(w, lambda: rows()["a"]["games"])
        assert rows()["a"]["games"] == ["Wonka", "Wonka modded"] and len(rows()["a"]["art"]) == 2
        assert _until(w, lambda: len(tools.reads) == 2)
        assert _until(w, lambda: not w.window.service("shellx")._mach_looking)
        assert rows()["b"]["games"] == [] and len(tools.reads) == 2


# -- Extract to Multi-boot ---------------------------------------------------------------------------------------

def _loads(w, monkeypatch):
    panel = w.window.service("multiboot")._multiboot_panel
    loads = []
    monkeypatch.setattr(panel, "load_card", lambda p, asked=True: loads.append(p) or True)
    return loads


@pytest.mark.parametrize("mfr,name", [("ap", "two.pkg"), ("jjp", "two.iso"), ("bof", "two.fun")])
def test_a_multi_boot_picked_on_extract_opens_in_multi_boot(tmp_path, tools, monkeypatch, mfr, name):
    path = _file(tmp_path, name)
    tools.multi(path, "A", "B")
    with web_app(tmp_path, mfr=mfr) as w:
        loads = _loads(w, monkeypatch)
        w.call("ui.set", "extract", "input", path)
        w.call("ui.select_tab", "multiboot")
        assert _until(w, lambda: loads)
        assert loads == [os.path.normpath(path)]


def test_a_spike_3_card_picked_on_extract_opens_too(tmp_path, tools, monkeypatch):
    path = _file(tmp_path, "two.raw")
    tools.multi(path, "Fallout", "Fallout B")
    with web_app(tmp_path, mfr="stern", era="spike3") as w:
        assert w.window.service("multiboot")._multiboot_panel.platform == "s3"
        loads = _loads(w, monkeypatch)
        w.call("ui.set", "extract", "input", path)
        w.call("ui.select_tab", "multiboot")
        assert _until(w, lambda: loads) and loads == [os.path.normpath(path)]


def test_an_ordinary_file_is_not_opened_and_a_failed_read_is_tried_again(tmp_path, tools, monkeypatch):
    path = _file(tmp_path, "one.pkg")
    tools.refuse(path, "wsl: no distribution", 1)
    with web_app(tmp_path, mfr="ap") as w:
        loads, svc = _loads(w, monkeypatch), w.window.service("multiboot")
        w.call("ui.set", "extract", "input", path)
        w.call("ui.select_tab", "multiboot")
        assert _until(w, lambda: tools.reads and not svc._reading_pick)
        before = len(tools.reads)
        tools.refuse(path, "it is not a multi-boot")
        w.call("ui.select_tab", "card")
        w.call("ui.select_tab", "multiboot")
        assert _until(w, lambda: len(tools.reads) > before and not svc._reading_pick)
        assert loads == [] and MG.cached(path, "ap") == {}


def test_a_late_answer_does_not_open_a_tab_that_was_left(tmp_path, tools, monkeypatch):
    path = _file(tmp_path, "two.pkg")
    with web_app(tmp_path, mfr="ap") as w:
        loads, svc = _loads(w, monkeypatch), w.window.service("multiboot")
        monkeypatch.setattr(MG, "cached", lambda p, pf: {"titles": ["A", "B"]})
        w.call("ui.set", "extract", "input", path)
        w.call("ui.select_tab", "card")
        w.run(svc._pick_read, path, True)
        w.drain()
        assert loads == []



def test_another_maker_does_not_wait_for_the_size_check(tmp_path, tools, monkeypatch):
    """The size check reads every byte of the games; a read of the next file
    waited behind it, a minute and more, on "Reading the card"."""
    monkeypatch.setattr("pinball_decryptor.webui.multiboot_docker.enabled", lambda: False)   # no container on a Mac
    with web_app(tmp_path, mfr="bof") as w:
        panel, said, ran = w.window._multiboot_panel, [], []
        monkeypatch.setattr("pinball_decryptor.webui.multiboot_panel.no_rig", lambda: False)
        panel._auto_plan = False
        monkeypatch.setattr(panel, "schedule_preview", lambda *a, **k: None)

        def start():
            panel._run_commands([("plan", [sys.executable, "-c", "import time; time.sleep(60)"])],
                                on_done=lambda *a: said.append("plan"), preview=True)
            panel._measuring = panel._plan_key()
        w.run(start)
        _until(w, lambda: panel._proc is not None)
        proc = panel._proc

        def move_on():
            assert panel.set_platform("jjp")
            panel._run_commands([("inspect", [sys.executable, "-c", "print('read')"])],
                                on_done=lambda rc, failed, texts: ran.append((rc, texts["inspect"].strip())))
        t = time.time()
        w.run(move_on)
        _until(w, lambda: ran)
        assert ran == [(0, "read")] and not said
        assert time.time() - t < 20 and proc.poll() not in (None, 0)
        _until(w, lambda: not panel._busy)
        assert panel._measuring is None
