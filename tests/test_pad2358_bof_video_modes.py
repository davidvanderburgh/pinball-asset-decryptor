"""PAD-2358: a video mode in a Barrels of Fun custom mode: made, built, checked and staged, the page's button, the
editor's place, and the Dune switches one must not start from."""
import json
import os

import pytest

from pinball_decryptor.plugins.bof import custom_modes as BM
from pinball_decryptor.plugins.spooky import video_modes as SV
from pinball_decryptor.webui.modes_bof import BofModesMixin

LAB = next(x for x in BM.labels() if x.startswith("labyrinth"))
DUNE = next(x for x in BM.labels() if x.startswith("dune"))


@pytest.fixture(autouse=True)
def modes_home(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "modes_root", lambda: str(tmp_path / "modes"))


def test_every_title_plays_one_with_its_own_buttons():
    for label in BM.labels():
        if label.startswith("bonjovi-"):        # a video mode is not on its network boards (PAD-2516)
            ok, why = SV.can_play(label)
            assert not ok and "Bon Jovi" in why
            continue
        assert SV.can_play(label) == (True, ""), label
        pl = SV.place(label)
        assert pl["kind"] == "bof" and pl["maker"] == "Barrels of Fun", label
        assert pl["left"] and pl["right"] and pl["switch"], label
        assert pl["holders"], label


def test_a_new_one_starts_at_a_ball_holder_and_stages():
    slug, fn = SV.new_video_mode(LAB, "Goblin Dash", "chase")
    v = BM.read_mode(LAB, fn)
    assert v["video_mode"] == slug and v["start"] in SV.holder_switches(LAB)
    assert BM.mode_kind(LAB, fn) == "video"
    modes, problems = BM.check(LAB)                          # builds it first, as the page does
    assert problems == [] and fn in [m["file"] for m in modes]
    out = BM.stage_try(LAB, os.path.join(BM.modes_root(), "try"))
    files = {n for _d, _s, f in os.walk(out) for n in f}
    assert {slug + ".vmcfg", slug + ".vmpack", "padvm_gd.so", "pad_video.gd"} <= files


def test_dunes_sand_trap_cannot_start_one():
    never = BM.load_port(DUNE)["video_mode_never"]
    assert "sand_trap_trigger" in never and "pain_box" in never
    assert SV.holder_switches(DUNE) == ["scoop"]
    _slug, fn = SV.new_video_mode(DUNE, "Worm Run", "chase")
    assert BM.check(DUNE)[1] == []
    v = BM.read_mode(DUNE, fn)
    v["start"] = "sand_trap_trigger"
    BM.write_mode(DUNE, fn, v)
    problems = BM.check(DUNE)[1]
    assert len(problems) == 1 and "sand_trap_trigger cannot start a video mode" in problems[0]
    v["video_mode"] = ""                                     # an ordinary mode still may
    BM.write_mode(DUNE, fn, v)
    assert BM.check(DUNE)[1] == []


class _Vmodes:
    def __init__(self):
        self.seen = []

    def use_bof(self, label):
        self.seen.append(label)

    def refresh(self):
        pass

    def select(self, slug):
        self.seen.append(slug)


class _Window:
    def __init__(self):
        self.vm, self.tab = _Vmodes(), ""

    def service(self, name):
        return self.vm if name == "vmodes" else None

    def select_tab(self, name):
        self.tab = name


class _Page(BofModesMixin):
    def __init__(self):
        self.window, self._bof_label, self._bof_file = _Window(), LAB, ""

    def bof_refresh(self):
        pass


def test_the_pages_button_makes_one_and_opens_the_editor():
    pg = _Page()
    fn = pg.bof_new_video_mode("Goblin Dash")
    slug = BM.read_mode(LAB, fn)["video_mode"]
    assert pg.window.vm.seen == [LAB, slug] and pg.window.tab == "vmodes"
    st = pg._bof_video_state()
    assert st["slug"] == slug and st["title"] == "Goblin Dash" and st["phases"] and not st["broken"]
    assert pg.bof_open_video() is True
    BM.check(LAB)
    assert pg._bof_video_state()["built"]["digest"]
    json.dumps(pg._bof_video_state())                        # it goes to the page


def test_the_editor_packs_it_for_the_runtime_that_plays_it():
    from pinball_decryptor.webui.tabs.vmodes import VideoModesTab as T
    assert T._place_machine("bof") == "spooky" and T._place_machine("jjp") == "jjp"
    CM, VM = T._place_mods(object.__new__(T), "bof")
    assert CM is BM and VM is SV
