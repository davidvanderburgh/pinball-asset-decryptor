"""PAD-2745: practice and the other play options that change the game itself go on the machine with no custom mode."""
import importlib.util
import os
import sys

import pytest

from pinball_decryptor.core import staged_modes
from pinball_decryptor.plugins import title_store as TS
from pinball_decryptor.webui import title_tab, write_scan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ON = {"practice": "on", "idle_pause": "on", "coop": "on", "competition": "on", "handicap": "on", "difficulty": "on",
      "handicap_ball_save": "-3 -2 -1 1 2 3"}
MAKERS = {"jjp": "jjp_modes", "spooky": "spooky_modes", "pb": "pb_modes", "bof": "bof_modes", "ap": "ap_modes", "dp": "dp_modes"}


def _load(name, *path):
    p = os.path.join(ROOT, *path)
    spec = importlib.util.spec_from_file_location(name, p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


@pytest.fixture(scope="module")
def MJ():
    return TS.checker()


def _alone(MJ, key, start, cfg=ON):
    SM = TS.store(key)
    label = [t["label"] for t in SM.titles() if t["label"].startswith(start)][-1]
    return set(MJ.play_alone(cfg, SM.load_port(label)))


@pytest.mark.parametrize("key,start,practice", [
    ("jjp", "Wonka", True), ("jjp", "GunsNRoses", True), ("pb", "queen", True), ("pb", "alien", True),
    ("jjp", "WizardOfOz", False), ("spooky", "beetlejuice", True), ("spooky", "legends_of_tera", True),
    ("bof", "dune", True), ("ap", "houdini", True), ("dp", "big_lebowski", True)])            # PAD-2747: these makers too
def test_practice_goes_alone_where_its_menu_lists_the_games_own_modes(MJ, key, start, practice):
    got = _alone(MJ, key, start)
    assert ("practice" in got) == practice
    assert {"coop", "handicap"} <= got and "difficulty" not in got


def test_the_options_that_do_nothing_alone_are_left_out(MJ):
    assert "competition" not in _alone(MJ, "bof", "dune") and "competition" in _alone(MJ, "spooky", "legends_of_tera")
    assert "idle_pause" not in _alone(MJ, "dp", "big_lebowski") and "idle_pause" not in _alone(MJ, "spooky", "alice")
    assert "idle_pause" in _alone(MJ, "jjp", "Godfather") and "idle_pause" not in _alone(MJ, "jjp", "GunsNRoses")
    assert "idle_pause" in _alone(MJ, "ap", "houdini") and "idle_pause" in _alone(MJ, "bof", "dune")
    for key, start in (("jjp", "Avatar"), ("spooky", "rob_zombie"), ("dp", "AAIW"), ("s1m", "WN"), ("cgm", "MM"), ("pgm", "FH2")):
        assert not _alone(MJ, key, start), start
    assert MJ.play_alone({"handicap": "on"}) == []                      # no ball save seconds: custom modes only
    assert MJ.play_alone({"handicap": "on", "handicap_ball_save": "0 0 0 0 0 0"}) == []
    assert MJ.play_alone({k: "off" for k in ON}) == [] and MJ.play_alone({}) == []


@pytest.mark.parametrize("key,start", [("jjp", "GunsNRoses"), ("pb", "queen"), ("spooky", "beetlejuice")])
def test_an_option_alone_is_a_row_and_is_written(monkeypatch, tmp_path, MJ, key, start):
    from types import SimpleNamespace
    monkeypatch.setenv("PAD_%s_MODES_DIR" % key.upper(), str(tmp_path / "modes"))
    mod = staged_modes.module(MAKERS[key])
    label = [t["label"] for t in mod.titles() if t["label"].startswith(start)][-1]
    monkeypatch.setattr(mod, "label_for_card", lambda path: label if path else "")
    mfr = SimpleNamespace(key=key, capabilities=SimpleNamespace(**{MAKERS[key]: True}))
    project = str(tmp_path / "project")
    os.makedirs(project)
    folder = mod.title_dir(label)
    assert staged_modes.title_extras(mod, label) == []
    option, said = ("coop", "co-op play") if key == "spooky" else ("practice", "practice mode")
    with open(os.path.join(folder, "title.cfg"), "a", encoding="utf-8") as f:
        f.write("\n%s = on\n" % option)
    assert staged_modes.title_extras(mod, label) == [("play", said)]
    assert staged_modes.anything(mod, label)
    if key != "spooky":                                     # a Spooky Write packs the example modes too
        assert staged_modes.carries(mod, label) == said
    assert ("Play options: " + said, "program", write_scan.PENDING_PLAY, "pending") in \
        write_scan.title_extra_rows(mfr, project, "x.upd")


def test_the_builders_take_a_folder_of_options_only(tmp_path, MJ):
    spk = TS.store("spooky").mk()
    cfg = tmp_path / "title.cfg"
    port = {k: TS.store(k).load_port([t["label"] for t in TS.store(k).titles() if t["label"].startswith(s)][-1])
            for k, s in (("jjp", "GunsNRoses"), ("pb", "queen"), ("spooky", "beetlejuice"))}
    port["bare"] = dict(port["spooky"], game="no_such_game")               # a title with no modes of its own to list

    def refused(problems):
        return any(p.startswith("no .mode") for p in problems)
    cfg.write_text("practice = on\n")
    assert not refused(MJ.check_modes(str(tmp_path), port["jjp"])[1])
    assert not refused(spk.check_modes(str(tmp_path), port["pb"])[1])
    assert not refused(spk.check_modes(str(tmp_path), port["spooky"])[1])
    assert refused(spk.check_modes(str(tmp_path), port["bare"])[1])
    cfg.write_text("coop = on\n")
    assert not refused(spk.check_modes(str(tmp_path), port["spooky"])[1])
    cfg.write_text("practice = off\ndifficulty = on\n")
    assert refused(MJ.check_modes(str(tmp_path), port["jjp"])[1])
    assert refused(spk.check_modes(str(tmp_path), port["pb"])[1])


def test_pinball_brothers_config_with_no_mode_has_the_practice_menu():
    pb = _load("pad_mkpbmodes_t2745", "tools", "pb_modes", "mkpbmodes.py")
    port = pb.load_port("queen-2.1G")
    lines = pb.cfg_text([], port, title={"practice": "on"}).splitlines()
    assert "practice 1" in lines and any(ln.startswith("prgame ") for ln in lines)
    assert any(ln.startswith("pbuttons ") for ln in lines)          # both flippers open the menu
    assert not any(ln.startswith(("practice", "prgame", "pbuttons")) for ln in pb.cfg_text([], port, title={}).splitlines())
    assert any(ln.startswith("levels 1 ") for ln in pb.cfg_text([], port, title={"handicap": "on"}).splitlines())


def test_the_runtimes_install_for_an_option_alone(monkeypatch):
    c = _read("tools", "jjp_emu", "jjpmodes.c")
    assert "!pr_on && !ac_wanted() && !play_wanted()) { watch_only();" in c
    assert "if (cr_on || save) rules_on = 1;" in _read("tools", "jjp_emu", "jjp_cards.c")
    assert c.index("cd_install();    ") < c.index("    install_rules();")      # the ball save is kept on the rules' tick
    py = _load("pad_padmodes_proc_t2745", "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
    for d in (py.COOP, py.COMP, py.IDLE):
        monkeypatch.setitem(d, "on", False)
    monkeypatch.setitem(py.LEVELS, "hc_on", True)
    monkeypatch.setitem(py.HC, "save", (0,) * 7)
    assert not py.plays_alone()
    monkeypatch.setitem(py.HC, "save", (0, 0, 0, 0, 0, 0, 5))
    assert py.plays_alone()
    monkeypatch.setitem(py.LEVELS, "hc_on", False)
    assert not py.plays_alone()
    monkeypatch.setitem(py.COOP, "on", True)
    assert py.plays_alone()


def test_the_play_options_tab_says_which_still_need_a_mode(tmp_path, monkeypatch):
    from pinball_decryptor.core import preview
    from tests.webui_harness import web_app
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "modes"))
    SM = TS.store("jjp")
    now = {"label": "GunsNRoses-v03.03"}
    monkeypatch.setattr(SM, "label_for_card", lambda path: now["label"] if path else "")
    card = tmp_path / "card.iso"
    card.write_bytes(b"x")
    with web_app(tmp_path, mfr="jjp") as w:
        w.run(lambda: w.window.extract_input_var.set(str(card)))
        w.drain()
        svc = w.window.service("titleopts")

        def notes():
            w.run(svc.publish)
            return {o["key"]: o["note"] for o in w.state("titleopts")["options"]}
        for k in ("practice", "coop", "handicap", "difficulty"):
            assert w.call("titleopts.set_option", k, "on")
        got = notes()
        assert got["practice"] == got["coop"] == ""
        assert got["handicap"] == title_tab.NEED_SAVE and got["difficulty"] == title_tab.NEED_MODE
        cfg = SM.read_title(now["label"])
        SM.write_title(now["label"], dict(cfg, handicap_ball_save="-3 -2 -1 1 2 3"))
        assert notes()["handicap"] == ""
        now["label"] = "WizardOfOz-v08.02"                  # no mode of its own to put on the menu
        SM.write_title(now["label"], dict(SM.read_title(now["label"]) or {}, practice="on"))
        w.run(lambda: w.window.extract_input_var.set(""))
        w.run(lambda: w.window.extract_input_var.set(str(card)))
        w.drain()
        assert notes()["practice"] == title_tab.NEED_MODE


def test_the_wizard_of_oz_menu_lists_no_modes_of_the_game():
    assert TS.practice_menu("jjp", "WizardOfOz-v08.02", {})[2] is False
    assert TS.practice_menu("jjp", "GunsNRoses-v03.03", {})[2] is True


def test_practice_goes_on_a_card_whose_menu_has_no_room_for_its_row(tmp_path):
    """Bond LE 1.06 and Star Wars LE 1.31: the game program cannot grow, so no row - practice mode is always on."""
    from pinball_decryptor.plugins.stern import engine as E, menu_settings as MS
    ports = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "ports")
    for title, modes in (("james_bond_le-1.06", 28), ("star_wars_le-1.31", 29)):
        assert title in MS.NO_ROOM
        said = []
        job = E._ModeSelectMenu(lambda *a, **k: said.append(a[0]))
        job.fail("no free address space")
        assert job.ok and said[0].endswith("so practice mode is always on for this card.")
        path = E._mode_select_cfg(job, str(tmp_path), os.path.join(ports, title + ".port"), only=True)
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        assert lines[0] == "row\t0x00000000"             # the runtime's "has no row: always on"
        assert len([ln for ln in lines if ln.startswith("mode\t")]) == modes


def test_the_service_menu_tab_says_the_menu_has_no_room(monkeypatch):
    from pinball_decryptor.plugins.stern import editions as Ed, sound_modes as SMo
    from pinball_decryptor.webui.tabs import svcmenu
    cls = next(c for c in vars(svcmenu).values() if isinstance(c, type) and "_no_room" in vars(c))
    monkeypatch.setattr(Ed, "project_title", lambda project, probe=False: project)
    monkeypatch.setattr(SMo, "title_key", lambda prof: prof)
    assert cls._no_room("james_bond_le-1.06") and cls._no_room("star_wars_le-1.31")
    assert not cls._no_room("james_bond_pro-1.06") and not cls._no_room("")
