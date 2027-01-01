"""PAD-2156: the Modes tab's mode maker for Barrels of Fun.

BoF's games are Godot 4 programs on the same "cooper" framework, so their modes run in Spooky's Godot
runtime (tools/spooky_emu/modes/godot/pad_modes.gd), loaded by an override.cfg autoload beside the game.
Ports come from the runtime itself on the BoF rig (tools/bof_emu/modes/mkbofmodes.py port)."""

import os

import pytest

from pinball_decryptor.plugins.bof import custom_modes as BM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIN = "winchester-2026.04.29"
EXAMPLES = os.path.join(ROOT, "tools", "bof_emu", "modes", "examples", WIN)


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def modes_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_BOF_MODES_DIR", str(tmp_path / "home"))
    return tmp_path / "home"


# ---------------------------------------------------------------------------- the flag
def test_bof_has_its_own_modes_flag():
    from pinball_decryptor.core.registry import Capabilities
    from pinball_decryptor.plugins.bof.manufacturer import BOFManufacturer

    assert Capabilities().bof_modes is False
    caps = BOFManufacturer().capabilities
    assert caps.bof_modes and not getattr(caps, "modes", False)


# ---------------------------------------------------------------------------- the ports
def test_every_port_holds_what_the_runtime_needs():
    labels = BM.labels()
    assert WIN in labels
    for label in labels:
        p = BM.load_port(label)
        assert p["engine"] == "godot" and p["maker"] == "bof" and p["update_ext"] == ".fun", label
        assert p["switches"] and p["game_modes"] and p["coils"], label
        assert set(p["coil_holds"]) <= set(p["coils"]), label
        assert p["points_scale"] >= 1 and p["points_round"] == 10, label
        # a start_hold and a penalty are not on BoF: the check names them; a video mode is (PAD-2358)
        assert {"start_hold", "penalty"} <= set(BM.ms().keys_not_here(p)), label
        # (Bon Jovi's network boards have no driver for its ball holders in the game yet: PAD-2516)
        assert ("video_mode" in BM.ms().keys_not_here(p)) == (p["game"] == "bonjovi"), label
        # in the place of the game's modes is: cooper's Modes.add is looked at first
        assert "in_place_of" not in BM.ms().keys_not_here(p), label


def test_the_examples_pass_the_check():
    modes, problems = BM.mk().check(EXAMPLES, BM.load_port(WIN))
    assert problems == []
    assert [m["file"] for m in modes] == ["1_spirit_rush.mode", "2_seance_frenzy.mode"]


def test_the_check_names_what_bof_cannot_do(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    (d / "title.cfg").write_text("game = winchester\n")
    (d / "1_x.mode").write_text("name = X\nstart = sling_left\nshots = sling_right\nstart_hold = yes\n"
                                "coil_hold = MAGNET_WEB 1000\n")
    _modes, problems = BM.mk().check(str(d), BM.load_port(WIN))
    text = " ".join(problems)
    assert "start_hold" in text
    assert "coil_holds" in text                        # a hold needs coil_holds = on in title.cfg


def test_a_port_is_made_from_the_runtimes_report():
    mk = BM.mk()
    raw = {"engine": "godot", "game_title": "Winchester", "game_version": "2026.04.29",
           "switches": ["sling_left"], "game_modes": ["skillshot"],
           "coil_names": {"KNOCKER": 1, "MAGNET_WEB": 2, "SLING_LEFT": 3, "TROUGH_EJECT": 4},
           "points_scale_measured": {"asked": 100, "scored": 100, "multiplier": 1}}
    p = mk.make_port(raw, WIN, "Winchester Mystery House")
    assert p["title"] == "Winchester Mystery House" and p["game"] == "winchester" and p["version"] == "2026.04.29"
    assert p["points_scale"] == 1 and "video_mode" not in p["keys_not_here"]
    assert "KNOCKER" in p["coils"] and "MAGNET_WEB" in p["coil_holds"]
    assert "coil_names" not in p and "points_scale_measured" not in p
    for bad in (dict(raw, engine="unity"), dict(raw, points_scale_measured={}),
                dict(raw, points_scale_measured={"asked": 100, "scored": 200, "multiplier": 2}),
                dict(raw, game_version="2025.01.01")):
        with pytest.raises(Exception):
            mk.make_port(bad, WIN, "Winchester Mystery House")


# ---------------------------------------------------------------------------- the mode folder
def test_a_title_folder_is_seeded_from_the_examples(modes_home):
    files = [m["file"] for m in BM.list_modes(WIN)]
    assert files == ["1_spirit_rush.mode", "2_seance_frenzy.mode"]
    fn = BM.new_mode(WIN, "Hall Hunt")
    assert fn == "3_hall_hunt.mode"
    assert BM.read_mode(WIN, fn)["title"] == "HALL HUNT"
    BM.delete_mode(WIN, fn)
    assert BM.read_title(WIN)["game"] == "winchester"


def test_the_form_has_no_start_hold_and_in_place_names_the_games_modes():
    shown = {k for _g, ks in BM.form_groups() for k in ks}
    assert "start_hold" not in shown and "in_place_of" in shown
    assert "skillshot" in BM.names_for(BM.load_port(WIN), "in_place")


def test_which_card_names_which_title(tmp_path):
    fun = tmp_path / "winchester.fun"
    fun.write_bytes(b"x")
    assert BM.label_for_card(str(fun)) == WIN
    other = tmp_path / "pinball.fun"
    other.write_bytes(b"x")
    assert BM.label_for_card(str(other)) == ""


def test_every_title_takes_modes_to_the_machine(monkeypatch):
    real = BM.load_port
    monkeypatch.setattr(BM, "load_port", lambda label: {"game": "labyrinth", "title": "Labyrinth"}
                        if label.startswith("labyrinth") else real(label))
    assert BM.on_machine("labyrinth-2026.01.30") and BM.on_machine(WIN)
    assert BM.route("labyrinth-2026.01.30") == "folder" and BM.route(WIN) == "update"
    assert BM.build_why("labyrinth-2026.01.30") == BM.build_why(WIN) == ""
    assert "install the stock update" in BM.install_note(WIN)
    assert "Custom modes" in BM.install_note("labyrinth-2026.01.30")


def test_staging_writes_the_runtime_and_the_modes(tmp_path, modes_home):
    out = BM.stage_try(WIN, str(tmp_path / "try"))
    names = set(os.listdir(out))
    assert {"pad_modes.gd", "modes", "README.txt"} <= names
    assert sorted(os.listdir(os.path.join(out, "modes")))[:1]


# ---------------------------------------------------------------------------- the tab
class _Var:
    def __init__(self, v=""):
        self.v = v

    def get(self):
        return self.v

    def trace_add(self, *_a):
        pass


class _Caps:
    bof_modes = True


class _Mfr:
    capabilities = _Caps()


class _Window:
    def __init__(self, card):
        self.current_mfr = _Mfr()
        self.extract_input_var = _Var(card)
        self.write_output_var = _Var("")


def _tab(card):
    from pinball_decryptor.webui.modes_bof import BofModesMixin

    class Tab(BofModesMixin):
        _change_saved = lambda self, *_a: None              # noqa: E731 - PAD-2746: no game of this is up
        def __init__(self):
            self.window, self.app, self.state = _Window(card), object(), {}

        def set(self, **kw):
            self.state.update(kw)

        def get(self, k):
            return self.state.get(k)

        def _watch_show(self):
            pass
    return Tab()


def test_the_tab_opens_the_selected_games_title(tmp_path, modes_home):
    fun = tmp_path / "winchester.fun"
    fun.write_bytes(b"x")
    t = _tab(str(fun))
    assert t._bof_on()
    t.bof_refresh()
    st = t.state["bof"]
    assert st["on"] and st["ns"] == "bof" and st["label"] == WIN and st["maker"] == "Barrels of Fun"
    assert [m["file"] for m in st["modes"]] == ["2_seance_frenzy.mode", "1_spirit_rush.mode"]      # PAD-2265: by name
    assert st["check"]["ok"] and st["video_ok"] is True
    assert "skillshot" in st["names"]["in_place"]
    b = st["build"]
    assert b["iso"] == str(fun) and b["in_project"] and b["button"] == "Go to Write"
    assert b["no_build"] == ""
    t.bof_set("points", "750000")
    assert t.state["bof"]["form"]["points"] == "750000"
    with pytest.raises(ValueError):
        t.bof_set("no_such_key", "1")


def test_an_unknown_game_names_no_title(tmp_path, modes_home):
    other = tmp_path / "pinball.fun"
    other.write_bytes(b"x")
    t = _tab(str(other))
    t.bof_refresh()
    assert t.state["bof"]["label"] == "" and t.state["bof"]["card_name"] == "pinball.fun"


def test_the_tab_shows_the_bof_maker_and_help():
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes.js")
    assert "BofModes" in js and "s.bof && s.bof.on" in js
    from pinball_decryptor.webui import help_content as H

    class Caps:
        bof_modes, modes = True, False

    class Mfr:
        capabilities = Caps()
    text = str(H.sections_for("Modes", Mfr()))
    assert "Winchester Mystery House" in text


# ---------------------------------------------------------------------------- the emulator + the machine
def test_try_it_loads_the_modes_in_the_emulator():
    src = _read("pinball_decryptor", "webui", "tabs", "emulate_bof.py")
    assert "def launch_fun(self, path, pad_dir=None)" in src
    assert '"BOF_PAD_OVERLAY=" + _rig.wsl_path(pad_dir)' in src
    sh = _read("tools", "bof_emu", "run_game.sh")
    assert "BOF_PAD_OVERLAY" in sh and 'PadModes=\\"*' in sh and "PAD_MODES_LOG=" in sh


def test_the_runtime_joins_a_cooper_game():
    gd = _read("tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
    assert '"cooper"' in gd and '"gdtoons"' in gd and "game_tilted" in gd


def test_the_multiboot_update_carries_the_modes():
    from pinball_decryptor.webui import multiboot_core as mt
    from pinball_decryptor.webui.multiboot_backend import BOF, JJP, STERN

    assert BOF.custom_modes and not JJP.custom_modes and not STERN.custom_modes
    fun = "D:/Pinball/images/BoF/lab.fun"
    rows = [mt.ImageRow(path=fun, title="LABYRINTH"), mt.ImageRow(path=fun, title="AGAIN")]
    form = mt.MultibootForm(images=rows, out="D:/x/lab.fun", platform="bof", custom_modes="C:/m/pad")
    args = mt.build_args(form)
    assert args[args.index("--modes") + 1] == mt.wsl("C:/m/pad")
    errs = mt.validate_form(form, sources=False)
    assert any("holds no modes" in e for e in errs)
    assert "--modes" not in mt.build_args(mt.MultibootForm(images=rows, out="D:/x/lab.fun", platform="bof"))
    stern = mt.MultibootForm(images=rows, out="D:/x/a.raw", custom_modes="C:/m/pad")
    assert any("Barrels of Fun" in e for e in mt.validate_form(stern, sources=False))


def test_the_card_hook_loads_the_modes_runtime():
    import importlib.util
    spec = importlib.util.spec_from_file_location("mkbofmulti_t", os.path.join(ROOT, "tools", "bof_emu",
                                                                               "mkbofmulti.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    hook = "\n".join(m.HOOK_BLOCK)
    assert 'PadModes="*/home/pinball/extracted/decrypt/padselect/pad/pad_modes.gd"' in hook
    assert "padselect/pad/pad_modes.gd" in hook and "PAD video mode (PAD-1677)" in hook
    assert "--modes" in _read("tools", "bof_emu", "mkbofmulti.py")


def test_nothing_takes_the_place_of_the_games_own_running():
    p = BM.load_port(WIN)
    offered = BM.names_for(p, "in_place")
    assert "skillshot" in offered and "seance_multiball" in offered
    for system in ("trough", "service_menu", "attract", "base", "ball_search", "high_score_entry", "coinop",
                   "spider_web"):
        assert system not in offered
        assert "part of how the game runs" in BM.ms().check_value("in_place", system, p)
    assert BM.ms().check_value("in_place", "skillshot", p) is None
    never = BM.mk().place_never({"trough": [0, 9000], "settings_editor": [3, 9751], "kitchen": [3, 150],
                                 "attract": [3, 20], "drops": [1, 15]})
    assert list(never) == ["trough", "settings_editor", "attract", "drops"]


def test_only_safe_coils_are_offered_and_held():
    pulse, hold = BM.mk().pick_coils({"KNOCKER": 15, "TICKET": 240, "COIL5": 0, "COIL_23": 0, "TROUGH_EJECT": 20,
                                       "FLIPPER_MAIN_LL": 10, "MAGNET_ORBIT": 0, "CITY_GATE_KNOCKDOWN": 30,
                                       "UTURN_DIVERTER_RESET": 30, "POST_OUTLANE": 0})
    assert pulse == ["CITY_GATE_KNOCKDOWN", "KNOCKER", "MAGNET_ORBIT", "POST_OUTLANE", "UTURN_DIVERTER_RESET"]
    assert hold == ["MAGNET_ORBIT", "POST_OUTLANE"]


# ---------------------------------------------------------------------------- the score feed
def test_the_score_feed_goes_with_the_modes(tmp_path, modes_home):
    from pinball_decryptor.plugins.bof import score_feed as BF
    lab = "labyrinth-2026.01.30"
    assert BF.title_refusal("") == BF.NO_TITLE
    assert BF.title_refusal(WIN) == ""
    assert BF.note(WIN) != BF.note(lab) and "Multi-boot" not in BF.note(WIN)
    assert BF.title_refusal(lab) == ""
    BF.save(lab, True, "http://192.168.1.50:8080/scores")
    BF.save_live(lab, True)
    assert BF.load(lab) == (True, "http://192.168.1.50:8080/scores") and BF.live_on(lab)
    text = open(BF.cfg_path(lab), encoding="utf-8").read()
    assert "feed http://192.168.1.50:8080/scores" in text and "port labyrinth 2026.01.30" in text and "live" in text
    out = BM.stage(lab, str(tmp_path / "pad"))
    assert os.path.isfile(os.path.join(out, "modes", "scorefeed.cfg"))
    c = BF.contract("http://192.168.1.50:8080/scores")
    assert "Labyrinth 2026.01.30" in str(c)


def test_the_network_tab_shows_for_bof():
    w = _read("pinball_decryptor", "webui", "window.py")
    assert 'g("bof_modes")' in w
    src = _read("pinball_decryptor", "webui", "tabs", "modes.py")
    assert "from ...plugins.bof import custom_modes as _CM, score_feed as _BF" in src
