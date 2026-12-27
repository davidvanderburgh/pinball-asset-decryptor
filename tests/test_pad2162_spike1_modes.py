"""PAD-2162: the Modes tab's mode maker for Stern Spike 1.

The modes are the shared padrules engine's (core/padrules.py): the compiled rules ride inside the card's game
program (tools/padvm/s1, grown by the Write).  This covers the Tab's side: the flag, the ports, the check, the
form, which card is which title, staging, Try it and the Write carrying the rules."""

import os

import pytest

from pinball_decryptor.plugins import padrules_modes as RM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S1 = os.path.join(ROOT, "tools", "padvm", "s1")
GOT = "GOT_LE-1_37"
M = RM.maker("s1m")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def modes_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_S1M_MODES_DIR", str(tmp_path / "home"))
    return tmp_path / "home"


# ---------------------------------------------------------------------------- the flag
def test_only_spike1_has_the_flag():
    from pinball_decryptor.core.registry import Capabilities
    from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer

    assert Capabilities().spike1_modes is False
    for era, want in (("spike1", True), ("spike2", False), ("spike3", False), ("sam", False), ("whitestar", False)):
        m = SternManufacturer()
        m.set_era(era)
        caps = m.capabilities
        assert bool(caps.spike1_modes) is want, era


# ---------------------------------------------------------------------------- the ports
def test_every_port_has_its_examples_and_they_pass_the_check():
    labels = [t["label"] for t in M.titles()]
    assert len(labels) == 8 and GOT in labels
    for label in labels:
        p = M.load_port(label)
        assert p["engine"] == "padrules" and p["maker"] == "s1m", label
        assert M.mk().ports().count(label) == 1
        d = os.path.join(S1, "examples", label)
        modes, problems = M.mk().check_modes(d, p)
        assert problems == [], (label, problems)
        assert modes, label


def test_the_check_names_what_spike1_cannot_do(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    (d / "title.cfg").write_text("game = GOT_LE\n")
    (d / "1_x.mode").write_text("name = X\nstart = no_such_switch\nvideo_mode = a.vmode\nmusic = a.ogg\n")
    _modes, problems = M.mk().check_modes(str(d), M.load_port(GOT))
    text = " ".join(problems)
    assert "video_mode" in text or "music" in text
    assert "no_such_switch" in text


def test_the_form_hides_what_the_engine_cannot_do():
    port = M.load_port(GOT)
    out = M.screen_keys_out(port)
    assert set(M.mk().keys_not_here(port)) <= out and "video_mode" in out
    shown = {k for _g, ks in M.form_groups(port) if ks for k in ks}
    assert shown and not (shown & set(M.mk().keys_not_here(port)))
    assert "start" in shown or "shots" in shown


# ---------------------------------------------------------------------------- the mode folder and the card
def test_a_title_folder_is_seeded_from_the_examples(modes_home):
    files = [m["file"] for m in M.list_modes(GOT)]
    assert set(files) == {f for f in os.listdir(os.path.join(S1, "examples", GOT)) if f.endswith(".mode")}
    assert M.read_title(GOT)["game"]


def test_a_card_names_its_title_by_its_file_name(tmp_path):
    card = tmp_path / (GOT + ".iso")
    card.write_bytes(b"x")
    assert M.label_for_card(str(card)) == GOT
    copy = tmp_path / (GOT + " copy.iso")
    copy.write_bytes(b"x")
    assert M.label_for_card(str(copy)) == GOT
    other = tmp_path / "pinball.iso"
    other.write_bytes(b"x")
    assert M.label_for_card(str(other)) == "" and M.label_for_card(str(tmp_path / "missing.iso")) == ""
    assert M.find_stock(GOT, [str(tmp_path)]) == str(card)


def test_staging_grows_the_program_into_the_try_folder(tmp_path, modes_home, monkeypatch):
    mk = M.mk()
    seen = {}

    class _S1V:
        @staticmethod
        def card_program(path):
            return b"GAME", "got", M.load_port(GOT)["card_sha256"], False

    def grow(mode_dir, port, elf, out, log=None, chain=None, checked=False, card=None):
        seen.update(mode_dir=mode_dir, elf=open(elf, "rb").read(), out=out)

    monkeypatch.setattr(mk, "_s1v", lambda: _S1V)
    monkeypatch.setattr(mk, "grow", grow)
    card = tmp_path / (GOT + ".iso")
    card.write_bytes(b"x")
    pad = M.stage_try(GOT, str(tmp_path / "try"), str(card))
    assert pad == os.path.join(str(tmp_path / "try"), GOT, "pad")
    assert seen["elf"] == b"GAME" and seen["out"] == pad and seen["mode_dir"] == M.title_dir(GOT)


# ---------------------------------------------------------------------------- the tab
class _Var:
    def __init__(self, v=""):
        self.v = v

    def get(self):
        return self.v

    def trace_add(self, *_a):
        pass


class _Caps:
    spike1_modes = True


class _Mfr:
    capabilities = _Caps()


class _Window:
    def __init__(self, card):
        self.current_mfr = _Mfr()
        self.extract_input_var = _Var(card)
        self.write_output_var = _Var("")


def _tab(card):
    from pinball_decryptor.webui.modes_proc import S1ModesMixin

    class Tab(S1ModesMixin):
        def __init__(self):
            self.window, self.app, self.state = _Window(card), object(), {}

        def set(self, **kw):
            self.state.update(kw)

        def get(self, k):
            return self.state.get(k)

        def _watch_show(self):
            pass
    return Tab()


def test_the_tab_opens_the_selected_cards_title(tmp_path, modes_home):
    card = tmp_path / (GOT + ".iso")
    card.write_bytes(b"x")
    t = _tab(str(card))
    assert t._s1m_on()
    t.s1m_refresh()
    st = t.state["s1m"]
    assert st["on"] and st["ns"] == "s1m" and st["label"] == GOT and st["maker"] == "Stern Spike 1"
    assert st["modes"] and st["check"]["ok"]
    assert "video_mode" not in {k for g in st["groups"] for k in g["keys"]}
    assert st["build"]["iso"] == str(card)


def test_an_unknown_card_names_no_title(tmp_path, modes_home):
    other = tmp_path / "pinball.iso"
    other.write_bytes(b"x")
    t = _tab(str(other))
    t.s1m_refresh()
    assert t.state["s1m"]["label"] == ""


def test_the_tab_is_routed_and_helped():
    assert "S1Modes" in _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes.js")
    assert 'ns === "s1m"' in _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js")
    src = _read("pinball_decryptor", "webui", "tabs", "modes.py")
    assert "S1ModesMixin" in src and '"s1m"' in src
    from pinball_decryptor.webui import help_content as H

    class Caps:
        spike1_modes, modes = True, False

    class Mfr:
        capabilities = Caps()
    text = str(H.sections_for("Modes", Mfr()))
    assert "Game of Thrones LE" in text and "Spike 1" in text


def test_the_rail_shows_the_tab_for_spike1(tmp_path):
    from tests.test_webui_modes import web_app           # noqa: F401  (the same harness)
    with web_app(tmp_path, mfr="stern", era="spike1") as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs["modes"]["visible"]


# ---------------------------------------------------------------------------- Try it
def test_try_it_plays_the_grown_program_in_the_emulator():
    src = _read("pinball_decryptor", "webui", "tabs", "emulate_spike1.py")
    assert "def launch_file(self, path, pad_overlay" in src
    assert '"S1_PAD_OVERLAY=" + _rig.wsl_path(pad)' in src
    sh = _read("tools", "spike1_emu", "start.sh")
    assert "S1_PAD_OVERLAY" in sh and '"$S1_EXE.stock"' in sh and "padvm" in sh


# ---------------------------------------------------------------------------- the Write
def test_the_write_carries_the_rules_into_the_card(tmp_path, modes_home, monkeypatch):
    from pinball_decryptor.plugins.stern import spike1_video_modes as S1V

    card = tmp_path / (GOT + ".iso")
    card.write_bytes(b"x")
    M.list_modes(GOT)                                   # the title's folder, seeded
    got = {}
    monkeypatch.setattr(S1V, "_card_game", lambda path: (b"GAME", "got"))
    monkeypatch.setattr(S1V, "project_mode", lambda assets: None)
    monkeypatch.setattr(S1V, "variant", lambda path: {})
    monkeypatch.setattr(M.mk(), "_same_program", lambda raw, port: None)

    def build(folder, doc, out, slug, title, game_elf=None, log=None, chain=None, rules=None, feed=None):
        got.update(doc=doc, slug=slug, title=title, rules=rules)
        os.makedirs(os.path.join(out, "padvm"), exist_ok=True)
        with open(os.path.join(out, "game"), "wb") as f:
            f.write(b"G")
    monkeypatch.setattr(S1V, "build", build)
    monkeypatch.setattr(S1V, "write_card", lambda path, game, log=None: got.update(card=path))
    plan = S1V.plan(str(card), str(tmp_path))
    assert plan["modes"] == GOT and plan["slug"] == ""
    out = tmp_path / "out.iso"
    out.write_bytes(b"y")                               # a copy under another name
    assert S1V.write_project_mode(str(out), str(tmp_path), title=plan["title"], source=str(card)) == "modes"
    assert got["doc"] is None and got["card"] == str(out)
    assert got["rules"]


def test_a_card_without_modes_is_written_as_before(tmp_path, modes_home, monkeypatch):
    from pinball_decryptor.plugins.stern import spike1_video_modes as S1V

    card = tmp_path / (GOT + ".iso")
    card.write_bytes(b"x")
    monkeypatch.setattr(S1V, "_card_game", lambda path: (b"GAME", "got"))
    monkeypatch.setattr(S1V, "project_mode", lambda assets: None)
    assert S1V.plan(str(card), str(tmp_path)) is None   # no folder for this title: nothing to grow


def test_modes_that_fail_the_check_stop_the_write_before_the_copy(tmp_path, modes_home, monkeypatch):
    from pinball_decryptor.plugins.stern import spike1_video_modes as S1V

    card = tmp_path / (GOT + ".iso")
    card.write_bytes(b"x")
    d = M.title_dir(GOT)
    with open(os.path.join(d, "9_bad.mode"), "w") as f:
        f.write("name = Bad\nstart = no_such_switch\n")
    monkeypatch.setattr(S1V, "_card_game", lambda path: (b"GAME", "got"))
    monkeypatch.setattr(S1V, "project_mode", lambda assets: None)
    monkeypatch.setattr(M.mk(), "_same_program", lambda raw, port: None)
    with pytest.raises(S1V.Spike1VideoModeError) as e:
        S1V.plan(str(card), str(tmp_path))
    assert "no_such_switch" in str(e.value)
