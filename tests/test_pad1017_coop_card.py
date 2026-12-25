"""PAD-1017: co-op play on the card - the Write tab's tick, the build's gate, coop.cfg beside the runtime, and the
titles it is offered on (the latest of each title without co-op of its own)."""
import os
import re

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import sound_modes as SMo

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GZ_ELF = next((p for p in ("C:/tmp/PAD-1010/elfs/godzilla_le-1_16_0_spike2.elf", "C:/tmp/PAD-1108/elfs/godzilla_le-1_16_0_spike2.elf") if os.path.isfile(p)), "")


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def _latest():
    """The newest profile of each title."""
    best = {}
    for p in MP.profiles().values():
        v = tuple(int(x) for x in p.version.split("."))
        if p.game_dir not in best or v > best[p.game_dir][0]:
            best[p.game_dir] = (v, p)
    return [p for _v, p in best.values()]


def test_offered_on_every_latest_title_without_its_own_coop():
    latest = _latest()
    own = [p for p in latest if SMo.title_key(p).startswith(CP.OWN_COOP)]
    offered = [p for p in latest if not CP.title_refusal(p)]
    assert len(latest) == 61 and len(own) == 15       # PAD-2150: + AC/DC Remastered 0.87 (Spike 3), refused; PAD-1287: + Walking Dead Remastered (Spike 3), refused;
    # PAD-1289: + Pokemon LE (Spike 3), refused; PAD-1288: + Fallout LE (Spike 3), refused
    # PAD-1290: + Star Wars 2025 LE (Spike 3), refused
    # PAD-1291: + Star Wars 2025 Pro (Spike 3), refused
    # PAD-1553: + Pokemon Pro 0.87 (Spike 3), refused like the LE
    # PAD-1293: + Transformers LE (Spike 3), refused; PAD-1326: + Fallout LE and Walking Dead Remastered LE (Spike 3:
    # their ports read the button) and Transformers LE (Spike 3, the same), offered
    # PAD-2002: + Pokemon Pro 0.87, Star Wars 2025 LE 0.96 and Pro 0.84 (Spike 3: their ports carry co-op now), offered;
    # + Pokemon LE 0.87 (its own co-op sites, read off its program), offered
    # PAD-2378: + AC/DC Remastered 0.87, offered
    assert len(offered) == 46
    assert {SMo.title_key(p) for p in offered} >= {"godzilla_le-1.17", "james_bond_le-1.06", "jurassic_park_the_pin-1.05"}
    for p in own:
        assert CP.title_refusal(p) == CP.OWN % p.label
    assert CP.title_refusal(None) == CP.NO_TITLE


@pytest.mark.skipif(not os.path.isfile(GZ_ELF), reason="no Godzilla LE 1.16 program here")
def test_coop_cfg_names_the_right_flipper_button():
    with open(GZ_ELF, "rb") as f:
        elf = f.read()
    assert re.match(r"coop on\nbutton 59\n(users .*\n)?(achievements .*\n)?award ", CP.cfg_text(elf))   # PAD-1108, PAD-1028


def test_no_flipper_buttons_no_cfg():
    with pytest.raises(CP.CoopError):
        CP.cfg_text(b"not a program")


def test_the_plan_puts_coop_cfg_beside_the_runtime(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_write as MW
    prof = MP.profile_for_card("godzilla", "1.16") if hasattr(MP, "profile_for_card") else None
    prof = prof or next(p for p in MP.profiles().values() if SMo.title_key(p) == "godzilla_le-1.16")
    monkeypatch.setattr(CP, "cfg_text", lambda elf, awards=None, characters=None, sites=(), values=None, setting=0,
                        only=False, port=None: "coop on\nbutton 59\n")
    monkeypatch.setattr(MW, "find_port", lambda prof, elf: MP.port_path(prof))
    result = MW.plan(str(tmp_path), b"", b"", b"elf", str(tmp_path / "scratch"), modes_on=False,
                     coop=True, coop_prof=prof)
    assert result is not None and result.build is None
    assert _read(result.coop_file) == "coop on\nbutton 59\n"
    assert any(line.startswith("co-op play: hold both flipper buttons in attract for the start menu")   # PAD-1443
               for line in result.lines)


def test_the_card_install_and_the_emulator_carry_coop_cfg():
    install = _read(os.path.join(REPO, "tools", "spike2_emu", "mode_install.py"))
    assert '("coop.cfg", 0o100644)' in install
    assert re.search(r'STANDALONE_FILES = \([^)]*"coop\.cfg"', install)
    for rel in ("cardmodes.sh", "tryit.sh"):
        text = _read(os.path.join(REPO, "tools", "spike2_emu", "modes", rel))
        assert '"$DUMP/coop.cfg"' in text or '"$DUMP"/coop.cfg' in text
    stage = _read(os.path.join(REPO, "pinball_decryptor", "plugins", "stern", "mode_write.py"))
    assert 'if getattr(result, "coop_file", ""):' in stage


def test_the_modes_tab_tick_saves_the_choice_and_says_how_teammates_join(tmp_path, monkeypatch):
    """David (PAD-1017): co-op is a part of the mode maker - its tick is on the Modes tab, not the Write tab."""
    from pinball_decryptor.webui.tabs import modes as M
    from pinball_decryptor.webui.tabs import write as W
    from pinball_decryptor.core import staged_changes

    svc = M.ModesTab.__new__(M.ModesTab)
    state = {}
    monkeypatch.setattr(svc, "set", lambda **kw: state.update(kw), raising=False)
    monkeypatch.setattr(svc, "project", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(svc, "_say", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(CP, "project_title", lambda project, probe=False: object())
    monkeypatch.setattr(CP, "title_refusal", lambda prof: "")
    staged_changes.save(str(tmp_path), {"audio": {"x": "y"}})
    assert svc.set_coop(True) is True
    data = staged_changes.load(str(tmp_path))
    assert data[CP.STAGED_KEY] == {"on": True} and data["audio"] == {"x": "y"}
    assert state["coop_shown"] is True and state["coop_on"] is True
    assert state["coop_note"].startswith("On the card: Hold both flipper buttons in attract for the start menu")
    assert "NORMAL, CHARACTERS" in state["coop_note"] and "ENHANCED (each character" in state["coop_note"]   # PAD-1449
    assert "or hold the right flipper button and press Start to add a teammate" in state["coop_note"]
    assert state["coop_note"].endswith("Every other game reports to it as usual.")   # PAD-1449, PAD-1764: plain
    assert "coop_menu" not in state
    monkeypatch.setattr(CP, "title_refusal", lambda prof: "Venom LE 1.07 has co-op play of its own.")
    svc._publish_coop(str(tmp_path))
    assert state["coop_note_kind"] == "err"
    assert svc.set_coop(False) is True
    assert CP.STAGED_KEY not in staged_changes.load(str(tmp_path))
    assert state["coop_on"] is False and state["coop_locked"] is True    # PAD-1062: greyed out, why under it
    assert state["coop_note"] == "Venom LE 1.07 has co-op play of its own." and state["coop_note_kind"] == ""
    # the Write tab has no co-op tick any more
    assert not hasattr(W.WriteTab, "set_coop")
    js = _read(os.path.join(REPO, "pinball_decryptor", "webui", "static", "js", "tabs", "write.js"))
    assert "coop" not in js
    # Simon (2026-12-02): co-op's home is Play options > Co-op & Teams (moved from the Modes tab)
    assert 'call("modes.set_coop", v)' in _read(os.path.join(REPO, "pinball_decryptor", "webui", "static", "js",
                                                              "tabs", "playopts.js"))


def test_a_game_with_its_own_coop_greys_the_tick_out(tmp_path, monkeypatch):
    """Peanutsfr (PAD-1062): the Co-op play tick is greyed out on a game with co-op of its own, with why under it,
    and cannot be ticked there; a project ticked before still unticks; a game the app can give co-op is untouched."""
    from pinball_decryptor.webui.tabs import modes as M
    from pinball_decryptor.core import staged_changes

    svc = M.ModesTab.__new__(M.ModesTab)
    state = {}
    monkeypatch.setattr(svc, "set", lambda **kw: state.update(kw), raising=False)
    monkeypatch.setattr(svc, "get", lambda k: state.get(k), raising=False)
    monkeypatch.setattr(svc, "project", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(svc, "_say", lambda *a, **k: None, raising=False)
    latest = {SMo.title_key(p): p for p in _latest()}
    own = next(p for k, p in latest.items() if k.startswith("jaws_"))
    gz = next(p for k, p in latest.items() if k.startswith("godzilla_") and not CP.title_refusal(p))
    title = {"prof": own}
    monkeypatch.setattr(CP, "project_title", lambda project, probe=False: title["prof"])
    svc._publish_coop(str(tmp_path))
    assert state["coop_locked"] is True and state["coop_on"] is False
    assert state["coop_note"] == CP.OWN % own.label and state["coop_note_kind"] == ""
    assert svc.set_coop(True) is False
    assert CP.STAGED_KEY not in staged_changes.load(str(tmp_path))
    # ticked before this release: still shown on, in red, and can be unticked
    CP.save(str(tmp_path), True)
    svc._publish_coop(str(tmp_path))
    assert state["coop_locked"] is False and state["coop_on"] is True and state["coop_note_kind"] == "err"
    assert svc.set_coop(False) is True and state["coop_locked"] is True
    # a game the app can give co-op, and an unread title, keep the tick
    for prof in (gz, None):
        title["prof"] = prof
        svc._publish_coop(str(tmp_path))
        assert state["coop_locked"] is False and state["coop_note"] == ""
    assert "disabled=${s.coop_locked}" in _read(os.path.join(REPO, "pinball_decryptor", "webui", "static", "js",
                                                             "tabs", "playopts.js"))


def test_the_public_help_and_guide_do_not_name_it():
    """A part of the mode maker, so only its (preview) help names it."""
    from pinball_decryptor.webui import help_content as H
    assert "Co-op play" not in _read(os.path.join(REPO, "docs", "guide", "using-the-app.md"))
    src = _read(os.path.join(REPO, "pinball_decryptor", "webui", "help_content.py"))
    assert src.count('"### Co-op play') == 0
    assert any(t == "Co-op play" for t, _b in H.PREVIEW_HELP["modes"]["Modes"])


def test_the_build_gate_leaves_it_out_of_a_direct_write(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import mode_write as MW
    monkeypatch.setattr(MW, "preview_on", lambda: True)
    said = []
    assert E._coop_for_build(str(tmp_path), False, lambda m, *a: said.append(m)) is None and not said
    CP.save(str(tmp_path), True)
    assert E._coop_for_build(str(tmp_path), True, lambda m, *a: said.append(m)) is None
    assert "direct-SD write" in said[-1]


def test_the_build_leaves_it_out_without_the_mode_maker(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import mode_write as MW
    monkeypatch.setattr(MW, "preview_on", lambda: False)
    CP.save(str(tmp_path), True)
    said = []
    assert E._coop_for_build(str(tmp_path), False, lambda m, *a: said.append(m)) is None
    assert "mode maker" in said[-1]


# ---- round 2 (DoomWalrus666, David): co-op switched in the game's own service menu ----------------------------------
@pytest.mark.skipif(not os.path.isfile(GZ_ELF), reason="no Godzilla LE 1.16 program here")
def test_the_service_menu_row_and_the_cfg_name_its_live_value():
    from pinball_decryptor.plugins.stern import menu_settings as M
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    with open(GZ_ELF, "rb") as f:
        elf = f.read()
    settings, writes, _cat, refused = M.plan_many(
        AdjustmentTable(elf), [__import__("pinball_decryptor.plugins.stern.engine", fromlist=["_"])._CoopMenu(lambda *a: None).wanted()])
    assert not refused and len(settings) == 1
    s = settings[0]
    # 584afcc5e: an Off / On row again, On by default (Team 2v2 and the Classic / Enhanced pick are the start menu's)
    table = AdjustmentTable(elf)
    assert (s.caption, s.values, s.low, s.default, s.kind) == ("Co-op Play", CP.MENU_VALUES, 0, 1, M.onoff_kind(table))
    assert CP.MENU_VALUES == 2 and len(CP.MENU_HELP) <= 63 and "Insider" in CP.MENU_HELP
    assert s.help == CP.MENU_HELP and s.where == "Adjustments > Machine Settings > Special Settings"
    raw = bytearray(elf)
    for off, data in writes.items():
        raw[off:off + len(data)] = data
    assert M.check(bytes(raw), s) in ([], ["no menu page lists it"])           # the page record is placed by the Write
    head = lambda text: "".join(l for l in text[:text.find("award ")].splitlines(True)   # PAD-1028's awards follow,
                                if not l.startswith(("users ", "achievements ")))         # PAD-1108's lines before
    # Simon: the row is Off / On, so coop.cfg says `switch` (the runtime's coop_row_styles)
    assert head(CP.cfg_text(elf, setting=s.live)) == "coop on\nbutton 59\nsetting 0x%08x\nswitch\n" % s.live
    assert head(CP.cfg_text(elf, setting=s.live, only=True)) == (
        "coop on\nbutton 59\nsetting 0x%08x\nswitch\nonly\n" % s.live)
    assert head(CP.cfg_text(elf)) == "coop on\nbutton 59\n"                    # always on: no setting line
    assert head(CP.cfg_text(elf, only=True)) == "coop on\nbutton 59\nonly\n"    # PAD-1443: the per-game gate


def test_the_service_menu_row_is_asked_for_only_when_ticked(tmp_path):
    """PAD-1443 took the row away; Simon (2026-11-27, agreed with daveyvandy: "PAD - Item for coop play in service
    menu OFF/ON") put it back: the sidecar's ``menu`` (the Service menu tab's tick), only while co-op play is on.
    Unticked, the games are always on the start menu as PAD-1443 has it."""
    assert not CP.menu_asked(str(tmp_path))
    CP.save(str(tmp_path), True)
    assert CP.load(str(tmp_path)) and not CP.menu_asked(str(tmp_path))     # co-op on, no row: always on
    CP.save(str(tmp_path), True, menu=True)
    assert CP.load(str(tmp_path)) and CP.menu_asked(str(tmp_path))
    CP.save(str(tmp_path), False)
    assert not CP.load(str(tmp_path)) and not CP.menu_asked(str(tmp_path))


def test_a_spare_the_program_cannot_give_is_passed_over():
    """Iron Maiden Pro 1.18's first spare adjustment shares its row caption: the next one takes CO-OP PLAY."""
    elf = "C:/tmp/PAD-1010/elfs/iron_maiden_pro-1_18_0.elf"
    if not os.path.isfile(elf):
        pytest.skip("no Iron Maiden Pro 1.18 program here")
    from pinball_decryptor.plugins.stern import menu_settings as M
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    with open(elf, "rb") as f:
        t = AdjustmentTable(f.read())
    settings, _w, _c, refused = M.plan_many(t, [(M.COOP_PLAY, 4, (), {"help_text": CP.MENU_HELP, "from_zero": True})])
    assert not refused and settings[0].key == M.COOP_PLAY


def test_the_modes_tab_has_no_service_menu_sub_tick():
    """PAD-1443: no "Switch it on and off in the service menu" under the Co-op play tick."""
    from pinball_decryptor.webui.tabs import modes as M
    assert not hasattr(M.ModesTab, "set_coop_menu") and not hasattr(M.ModesTab, "COOP_MENU_TIP")
    js = _read(os.path.join(REPO, "pinball_decryptor", "webui", "static", "js", "tabs", "modes.js"))
    assert "set_coop_menu" not in js and "Switch it on and off in the service menu" not in js


def test_the_build_takes_the_row_and_leaves_co_op_out_without_it():
    src = _read(os.path.join(REPO, "pinball_decryptor", "plugins", "stern", "engine.py"))
    # Simon (2026-12-02): Spike 3's CO-OP PLAY only; Spike 2's co-op rows are the three, each ticked alone
    assert ("coop_menu = (_CoopMenu(log, assets_dir) if _coop_on and _CP_m.menu_asked(assets_dir) and _is_spike3(disk_f)"
            in src)
    assert "_coop_on = False" in src and "coop_setting = coop_menu.setting.live" in src
    assert "coop_setting=coop_setting," in src


def test_the_co_op_row_off_is_the_games_own_start_button():
    """PAD-2422: the row says whether co-op may be picked. What Insider Connected gets is the game's, not the row's."""
    from tests import test_spike2_mode_roster as R
    src = _read(os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"))
    assert "insider_while" not in src and "insider_per_game" not in src
    add = R._lift(src, "static unsigned coop_add_wrap(unsigned r0, unsigned r1, unsigned r2, unsigned r3)")
    assert "coop_switched_on() && coop_start_button_held()" in add             # Off: Start adds a competing player
    assert "return coop_row_mode(*(volatile const unsigned *)(unsigned long)coop.setting) != 0u;" in R._lift(
        src, "static int coop_switched_on(void)")


# ---- the gate itself, lifted and run: tests/test_pad2422_insider_per_game.py ----


# ---- PAD-1552: the emulator knows every form of the card's hook ---------------------------------------------------
def _hook_check(monitor):
    """cardmodes.sh's own ``hooked`` run on a game_monitor's text: True when it says the card loads its modes."""
    import shutil
    import subprocess
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("no bash here")
    text = _read(os.path.join(REPO, "tools", "spike2_emu", "modes", "cardmodes.sh")).replace("\r\n", "\n")
    fn = text[text.index("hooked() {"):]
    fn = fn[:fn.index("\n}\n") + 3]
    script = ('CARD_DIR=/usr/local/padmode\nHOOK="LD_PRELOAD=$CARD_DIR/mode.so"\nMONITOR=$(cat)\n' + fn
              + "hooked && echo yes || echo no\n")
    out = subprocess.run([bash, "-c", script], input=monitor.encode(), capture_output=True, timeout=60)
    return out.stdout.decode().strip() == "yes"


def test_the_emulator_loads_the_modes_of_a_card_with_any_form_of_the_hook():
    """A multi-boot card's game_monitor (PAD-1309) and a remote-buttons card's (PAD-1467) gather what they preload
    into PADPRE; the emulator looked for the single card's line alone, so a multi-boot card booted there without
    its modes - no co-op, no music modes - while a machine ran them."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "pad1552_modehook", os.path.join(REPO, "tools", "spike2_emu", "modehook.py"))
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    stock = "#!/bin/sh\nwhile [ true ] ;\ndo\n\t$1\n\t/usr/local/bin/boot_display&\ndone\n"
    assert not _hook_check(stock)
    for block in hook.BLOCKS:
        assert _hook_check(stock.replace("\t$1\n", "\n".join(block) + "\n")), block[0]
    # a card whose menu block has no mode object in it does not load one
    menu_only = [line for line in hook.MENU_HOOK_LINES if hook.MODE_SO not in line]
    assert not _hook_check(stock.replace("\t$1\n", "\n".join(menu_only) + "\n"))
