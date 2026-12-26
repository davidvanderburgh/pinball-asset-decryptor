"""PAD-2155: custom modes on American Pinball (and Dutch Pinball) games - Spooky's P-ROC runtime
(tools/spooky_emu/modes/proc) inside the game's own procgame, by the loader at the top of its
launcher (tools/proc_modes/procloader.py), built into the game's own update (mkprocmodes.py), and
the Modes tab (webui/modes_proc.py + plugins/proc_modes.py).  The runtime in the game is proven on
the AP rig (Houdini 21.10.25); here the pieces it stands on."""
import importlib.util
import os
import sys
import time
import types
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "tools", "proc_modes")
RUNTIME = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc")
LABEL = "houdini-21.10.25"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mk():
    return _load("pad_mkprocmodes_t2155", os.path.join(PROC, "mkprocmodes.py"))


@pytest.fixture(scope="module")
def PL():
    return _load("pad_procloader_t2155", os.path.join(PROC, "procloader.py"))


@pytest.fixture(scope="module")
def pm():
    return _load("pad_padmodes_proc_t2155", os.path.join(RUNTIME, "padmodes_proc.py"))


# ============================================================================ the loader
def test_loader_goes_on_once_and_comes_off(PL):
    src = "#!/usr/bin/env python\n# -*- coding: utf-8 -*-\nimport procgame\nprint('game')\n"
    one = PL.add_loader(src, "pad")
    assert one.startswith("#!/usr/bin/env python\n# -*- coding: utf-8 -*-\n")     # the first lines stay first
    assert one.count(PL.MARK) == 1 and one.endswith("print('game')\n")
    assert PL.add_loader(one, "pad").count(PL.MARK) == 1                         # a modes build built again
    assert PL.remove_loader(one) == src
    compile(one, "launcher.py", "exec")


# ============================================================================ the runtime on a stand-in
class _Font:
    def __init__(self, name):
        self.name = name

    def draw(self, *_a):
        return None


def test_display_size_falls_back_to_config(pm, monkeypatch):
    assert pm._display_size(types.SimpleNamespace(display_width=1920, display_height=1080)) == (1920, 1080)
    cfg = types.SimpleNamespace(value_for_key_path=lambda k, d=0: {"dmd_dots_w": 1366, "dmd_dots_h": 768}.get(k, d))
    pg = types.ModuleType("procgame")
    pg.config = cfg
    monkeypatch.setitem(sys.modules, "procgame", pg)
    monkeypatch.setitem(sys.modules, "procgame.config", cfg)
    assert pm._display_size(object()) == (1366, 768)                             # Houdini's older procgame


def test_font_skips_bitmap_dmd_fonts(pm):
    bitmap = object()                                   # Houdini's "default": a DMD font, no name to size by
    g = types.SimpleNamespace(fonts={"default": bitmap, "medhd": _Font("medhd"), "largehd": _Font("largehd")})
    assert pm._font(g, "medhd").name == "medhd"
    assert pm._font(g, "nope").name == "largehd"        # the first HD one, as the port report lists them
    assert pm._font(types.SimpleNamespace(fonts={"default": bitmap}), "x") is None


def test_voice_from_a_list_of_sounds(pm, monkeypatch):
    mod = types.ModuleType("pad_fake_sound_t2155")
    mod.TYPE_VOICE = 2
    monkeypatch.setitem(sys.modules, mod.__name__, mod)
    snd = type("Snd", (), {"__module__": mod.__name__})()
    assert pm._is_voice(snd, [types.SimpleNamespace(sound_type=2)])
    assert not pm._is_voice(snd, [types.SimpleNamespace(sound_type=1)])
    assert pm._is_voice(None, {"is_voice": True}) and not pm._is_voice(None, {"is_voice": False})


def test_attach_hands_the_game_over_once(pm, monkeypatch, tmp_path):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    made = []

    class GC:
        def create_pinproc(self):
            made.append(self)
            return "board"
    game_mod = types.ModuleType("procgame.game")
    game_mod.GameController = GC
    pg = types.ModuleType("procgame")
    pg.game = game_mod
    monkeypatch.setitem(sys.modules, "procgame", pg)
    monkeypatch.setitem(sys.modules, "procgame.game", game_mod)
    monkeypatch.setattr(pm, "_hook_run_loop", lambda g: None)
    monkeypatch.setattr(pm, "_health", lambda: None)
    monkeypatch.setitem(pm._state, "game", None)
    pm.attach()
    pm.attach()                                          # twice: wrapped once
    g = GC()
    proc = g.create_pinproc()
    assert pm._state["game"] is g and made == [g] and proc != "board"
    assert "loaded: PadModes runtime" in (tmp_path / "padmodes.log").read_text()
    assert GC().create_pinproc() == "board"              # a second game object: stock


# ============================================================================ check and build
def test_port_and_starter_modes(mk):
    port = mk.load_port(LABEL)
    assert port["maker"] == "ap" and port["marker"] == "houdini.py" and port["points_scale"] == 1
    assert "spinner" in port["switches"] and "LetTheShowBegin" in port["sounds"]
    assert "medhd" in port["fonts"] and "houdini_72" in port["fonts"]
    modes, problems = mk.check(os.path.join(PROC, "examples", LABEL), port)
    assert problems == [] and [m["name"] for m in modes] == ["Pop Rush", "Sling Spell"]


def test_apiav_titles_take_a_font_and_refuse_a_duck(mk, tmp_path):
    port = dict(mk.load_port(LABEL), screen="apiav")
    d = tmp_path / "m"
    d.mkdir()
    (d / "title.cfg").write_text("game = houdini\n")
    (d / "1_a.mode").write_text("name = A\nstart = spinner\nshots = leftPop\npoints = 1000\nfont_title = medhd\n"
                               "music_duck = 50\n")
    _m, problems = mk.check(str(d), port)
    assert any("music_duck" in p for p in problems) and not any("font_title" in p for p in problems)


def _stock(tmp_path, mk):
    z = tmp_path / "stock.zip"
    with zipfile.ZipFile(str(z), "w") as f:
        f.writestr("houdini.py", "#!/usr/bin/env python\nimport procgame.game\nprint('houdini')\n")
        f.writestr("assets/sound/x.wav", b"RIFF")
    pkg = tmp_path / "houdini-gamecode_21.10.25.pkg"
    mk._ap_crypto().encrypt_aes_pkg(str(z), str(pkg))
    return str(pkg)


def _members(mk, pkg, tmp_path):
    out = str(tmp_path / ("plain_%d.zip" % time.time_ns()))
    mk._ap_crypto().decrypt_aes_pkg(pkg, out)
    with zipfile.ZipFile(out) as f:
        return {n: f.read(n) for n in f.namelist()}


def test_build_puts_the_loader_and_pad_in_the_pkg(mk, PL, tmp_path):
    pytest.importorskip("Crypto")
    port = mk.load_port(LABEL)
    stock = _stock(tmp_path, mk)
    out = str(tmp_path / "out" / "houdini-gamecode_21.10.25.pkg")
    os.makedirs(os.path.dirname(out))
    mk.build(stock, os.path.join(PROC, "examples", LABEL), out, port, log=lambda *_a: None)
    m = _members(mk, out, tmp_path)
    launcher = m["houdini.py"].decode()
    assert launcher.startswith("#!/usr/bin/env python\n") and launcher.count(PL.MARK) == 1
    assert m["assets/sound/x.wav"] == b"RIFF"
    for f in ("pad/padmodes_proc.py", "pad/padblocks_proc.py", "pad/padcode_proc.py", "pad/modes/title.cfg", "pad/modes/1_pop_rush.mode"):
        assert f in m, f
    # a modes build built again: one loader, the modes replaced
    again = str(tmp_path / "again.pkg")
    mk.build(out, os.path.join(PROC, "examples", LABEL), again, port, log=lambda *_a: None)
    m2 = _members(mk, again, tmp_path)
    assert m2["houdini.py"].decode().count(PL.MARK) == 1 and sorted(m2) == sorted(m)


def test_build_refuses_another_titles_pkg(mk, tmp_path):
    pytest.importorskip("Crypto")
    z = tmp_path / "z.zip"
    with zipfile.ZipFile(str(z), "w") as f:
        f.writestr("oktoberfest/oktoberfest.py", "print(1)\n")
    pkg = tmp_path / "okto.pkg"
    mk._ap_crypto().encrypt_aes_pkg(str(z), str(pkg))
    with pytest.raises(mk.Refused, match="houdini.py"):
        mk.build(str(pkg), os.path.join(PROC, "examples", LABEL), str(tmp_path / "o.pkg"), mk.load_port(LABEL),
                 log=lambda *_a: None)


# ============================================================================ the app
def test_maker_module_is_its_own(monkeypatch, tmp_path):
    from pinball_decryptor.plugins import proc_modes as P
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    monkeypatch.setenv("PAD_AP_MODES_DIR", str(tmp_path / "apm"))
    A = P.maker("ap")
    assert [t["label"] for t in A.titles()] == [LABEL] or LABEL in [t["label"] for t in A.titles()]
    for name, want in (("houdini-gamecode_21.10.25.pkg", LABEL), ("houdini-gamecode_20.01.01.pkg", "")):
        (tmp_path / name).write_bytes(b"\0")
        assert A.label_for_card(str(tmp_path / name)) == want
    assert [m["name"] for m in A.list_modes(LABEL)] == ["Pop Rush", "Sling Spell"]      # the starter folder
    assert A.check(LABEL)[1] == []
    assert "USB" in A.install_note(LABEL)
    assert SM.ports_dir().endswith(os.path.join("spooky_emu", "modes", "ports"))       # Spooky's own untouched
    assert P.maker("dp").titles() == [] or all(t["label"] != LABEL for t in P.maker("dp").titles())


@pytest.fixture
def _env(monkeypatch, tmp_path):
    from pinball_decryptor.core import preview
    from pinball_decryptor.webui import theme
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    monkeypatch.setattr(theme, "detect_system_theme", lambda: "light")
    monkeypatch.setenv("PAD_AP_MODES_DIR", str(tmp_path / "ap_modes"))
    monkeypatch.setenv("PAD_AP_TRY_DIR", str(tmp_path / "try"))


def _wait(w, cond, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def test_the_tab_on_an_ap_game(_env, tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    pkg = tmp_path / "lib" / "houdini-gamecode_21.10.25.pkg"
    pkg.parent.mkdir()
    pkg.write_bytes(b"\0" * 64)
    with web_app(tmp_path, mfr="ap") as w:
        svc = w.window.service("modes")
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs["modes"]["visible"] and svc.rail_needs() == "none"
        w.call("ui.select_tab", "modes")
        w.run(lambda: w.window.extract_input_var.set(str(pkg)))
        w.drain()
        w.run(svc.apm_refresh)
        s = w.state("modes")["apm"]
        assert s["on"] and s["ns"] == "apm" and s["maker"] == "American Pinball" and s["label"] == LABEL
        assert s["can_run"] and [m["name"] for m in s["modes"]] == ["Pop Rush", "Sling Spell"]
        assert s["check"]["ok"] and s["video_ok"]
        assert not (w.state("modes").get("spk") or {}).get("on")
        assert "spinner" in s["names"]["switches"] and "LetTheShowBegin" in s["names"]["sound"]
        assert s["build"]["iso"] == str(pkg) and os.path.basename(s["build"]["out"]) == pkg.name
        # editing saves and checks
        w.run(lambda: svc.apm_set("shots", "noSuchSwitch"))
        assert not w.state("modes")["apm"]["check"]["ok"]
        w.run(lambda: svc.apm_set("shots", "leftPop rightPop"))
        assert w.state("modes")["apm"]["check"]["ok"]
        # Try it: the Emulate AP tab gets the stock .pkg and the staged pad/ folder
        emu = w.window.service("emulate_ap")
        got = []
        monkeypatch.setattr(emu, "launch_file", lambda path, pad_overlay="": got.append((path, pad_overlay)) or True)
        assert w.run(svc.apm_try)
        assert got and got[0][0] == str(pkg)
        pad = got[0][1]
        assert os.path.isfile(os.path.join(pad, "padmodes_proc.py")) and os.path.isdir(os.path.join(pad, "modes"))


def test_emulate_ap_passes_the_overlay(_env):
    src = open(os.path.join(ROOT, "pinball_decryptor", "webui", "tabs", "emulate_ap.py"), encoding="utf-8").read()
    assert '"PADMODES_DIR=%s" % _rig.wsl_path(pad)' in src and "+ rigslot.quiet_env() + overlay" in src
    sh = open(os.path.join(ROOT, "tools", "ap_emu", "run_game.sh"), encoding="utf-8").read()
    assert "PADMODES_DIR" in sh


def test_score_feed_is_kept_with_the_ap_modes(monkeypatch, tmp_path, mk):
    from pinball_decryptor.plugins import proc_modes as P
    from pinball_decryptor.plugins.spooky import score_feed as KF
    monkeypatch.setenv("PAD_AP_MODES_DIR", str(tmp_path / "apm"))
    F = P.score_feed("ap")
    assert F is not KF and F.title_refusal(LABEL) == "" and "American Pinball" in F.title_refusal("")
    P.maker("ap").list_modes(LABEL)                       # seeds the folder
    F.save(LABEL, True, "http://192.168.1.50:8080/scores")
    assert F.cfg_path(LABEL).startswith(str(tmp_path / "apm"))
    assert F.load(LABEL) == (True, "http://192.168.1.50:8080/scores")
    files = [rel for rel, _s, _m in mk.pad_files(os.path.join(str(tmp_path / "apm"), LABEL), mk.load_port(LABEL))]
    assert "modes/scorefeed.cfg" in files


# ============================================================================ .stock: the game's own modes
def test_stock_check_and_ship(mk, tmp_path):
    port = mk.load_port(LABEL)
    d = tmp_path / "m"
    d.mkdir()
    (d / "magic.stock").write_text("mode = MagicShop\npoints_x = 3\nshots_off = spinner\n")
    _m, problems = mk.check(str(d), port)
    assert problems == []                                    # .stock files alone are a mode folder
    names = [rel for rel, _s, _mo in mk.pad_files(str(d), port)]
    assert "modes/magic.stock" in names
    (d / "bad.stock").write_text("mode = Nope\nseconds = 5\nshots_off = zzz\npoints = -2\n")
    (d / "idle.stock").write_text("mode = Seance\n")
    _m, problems = mk.check(str(d), port)
    text = "\n".join(problems)
    assert "seconds works on Jersey Jack games only" in text and "Nope is not one of" in text
    assert "zzz is not one of" in text and "points must be a whole number" in text
    assert "idle.stock: changes nothing" in text


def test_stock_runtime_points_and_shots_off(pm, monkeypatch, tmp_path):
    class Mode(object):
        def handle_event(self, event):
            self.heard.append(event["value"])
            return True

    class MagicShop(Mode):
        def __init__(self, game):
            self.game, self.heard = game, []

        def award(self):
            self.game.score(1000)

    class Other(MagicShop):
        pass

    game_mod = types.ModuleType("procgame.game")
    game_mod.Mode = Mode
    monkeypatch.setitem(sys.modules, "procgame.game", game_mod)
    monkeypatch.setattr(pm, "_stock_state", {"on": False})
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    orig_event = Mode.handle_event

    class Sw(object):
        def __init__(self, name, number):
            self.name, self.number = name, number

    class Game(object):
        def __init__(self):
            self.total = 0
            self.switches = {7: Sw("spinner", 7), 8: Sw("leftPop", 8)}

        def score(self, points):
            self.total += points

    g = Game()
    (tmp_path / "magic.stock").write_text("mode = MagicShop\npoints_x = 3\nshots_off = spinner\n")
    try:
        pm.install_stock(g, pm.load_stock(str(tmp_path)))
        shop, other = MagicShop(g), Other(g)
        shop.award()
        assert g.total == 3000                               # the mode's award, times 3
        other.award()
        g.score(500)
        assert g.total == 4500                               # another mode's and nobody's: as they were
        assert shop.handle_event({"value": 7}) is False and shop.heard == []      # spinner goes by it
        assert shop.handle_event({"value": 8}) is True and shop.heard == [8]
        assert other.handle_event({"value": 7}) is True                          # the other mode still hears it
    finally:
        Mode.handle_event = orig_event
