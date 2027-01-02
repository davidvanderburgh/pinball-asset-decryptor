"""PAD-2470: play times - outside the hours an owner picks, or past a day's minutes, a game needs the PIN."""
import importlib.util
import inspect
import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import play_times as P
from pinball_decryptor.plugins.stern import cabinet_buttons, menu_settings as MS, play_times as PT
from pinball_decryptor.plugins.stern import quiet_hours as QH, service_menu as SM, spike3_menu, spike3_modes, spike3_write

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "spike2_emu")
RUNTIME = os.path.join(EMU, "modes", "sdk", "pad_mode_runtime.c")
DEFAULTS = {"open": "08:00", "close": "22:00", "pin": "0000", "minutes": 0}
FACTS = PT.Facts(0x455b30, {"start": 36, "left": 60, "right": 59, "action": 34, "door": 33})
needs_cc = pytest.mark.skipif(not (shutil.which("gcc") and os.name == "posix"), reason="needs a C compiler (WSL or Linux)")


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    return str(p)


@pytest.fixture
def game(monkeypatch):
    """A made-up game program: ``game(clock=0)`` has no clock, ``game(start=None)`` no Start button."""
    def use(clock=0x455b30, **gone):
        ids = dict(FACTS.buttons, **gone)
        monkeypatch.setattr(QH, "find_clock", lambda elf: clock)
        monkeypatch.setattr(QH, "_code64", lambda elf: elf)
        monkeypatch.setattr(QH, "_clock64", lambda code: clock)
        monkeypatch.setattr(cabinet_buttons, "switch_ids", lambda elf: ids)
    use()
    return use


def test_a_project_keeps_the_times_the_pin_and_the_minutes(project):
    assert P.load(project) == DEFAULTS and P.load("") == DEFAULTS
    P.save(project, "9:30", "17:05", "0412", "90")
    assert P.load(project) == {"open": "09:30", "close": "17:05", "pin": "0412", "minutes": 90}
    for bad in (("", "22:00", "0000", 0), ("08:00", "24:00", "0000", 0), ("08:00", "22:00", "123", 0),
                ("08:00", "22:00", "12a4", 0), ("08:00", "22:00", "\u0661234", 0), ("08:00", "22:00", "0000", "")):
        with pytest.raises((TypeError, ValueError)):
            P.save(project, *bad)
    assert P.load(project)["pin"] == "0412"
    P.save(project, "09:00", "10:00", "1111", 5000)
    assert P.load(project)["minutes"] == P.MINUTES_MAX
    assert P.clean({"open": "x", "pin": 7, "minutes": "y"}) == DEFAULTS


def test_when_a_game_needs_the_pin():
    day = P.clean(None)
    assert [P.allowed(m, day) for m in (479, 480, 1319, 1320, 0)] == [False, True, True, False, False]
    late = P.clean({"open": "18:00", "close": "01:00"})
    assert [P.allowed(m, late) for m in (1079, 1080, 1439, 0, 59, 60)] == [False, True, True, True, True, False]
    only_minutes = P.clean({"open": "08:00", "close": "08:00", "minutes": 30})
    assert all(P.allowed(m, only_minutes, 1799) for m in range(1440))
    assert not any(P.allowed(m, only_minutes, 1800) for m in range(1440))


def _lift(src, start):
    fn = src[src.index(start):]
    line = fn[:fn.index("\n") + 1]
    return line if "}" in line else fn[:fn.index("\n}") + 3]


@needs_cc
def test_the_machine_decides_as_the_app_does(tmp_path):
    src = _read("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    cases = [("08:00", "22:00", 0, 0), ("18:00", "01:00", 0, 0), ("08:00", "08:00", 0, 9999), ("08:00", "08:00", 30, 1799),
             ("08:00", "08:00", 30, 1800), ("08:00", "22:00", 30, 1800), ("00:00", "23:59", 1440, 86399)]
    body = "".join("for (m = 0; m < 1440; m++) putchar('0' + (lock_why(m, %d, %d, %du, %d) == LOCK_NO));\n"
                   % (P.minutes(a), P.minutes(b), used, most) for a, b, most, used in cases)
    (tmp_path / "l.c").write_text(
        "#include <stdio.h>\nenum { LOCK_NO, LOCK_HOURS, LOCK_USED };\n%s%s\nint main(void) { int m;\n%s"
        "printf(\" %%d%%d%%d%%d\", lock_step(0, -1), lock_step(9, 1), lock_step(4, 1), lock_step(4, -1)); return 0; }\n"
        % (_lift(src, "static int lock_why("), _lift(src, "static int lock_step("), body))
    subprocess.run(["gcc", "-o", str(tmp_path / "l"), str(tmp_path / "l.c")], check=True)
    got = subprocess.run([str(tmp_path / "l")], check=True, capture_output=True, text=True).stdout
    want = "".join("%d" % P.allowed(m, P.clean({"open": a, "close": b, "minutes": most}), used)
                   for a, b, most, used in cases for m in range(1440))
    assert got == want + " 9053"


def test_the_card_file():
    spec = {"open": "09:00", "close": "21:30", "pin": "0412", "minutes": 90}
    assert PT.cfg_text(0xa1b2c4, spec, FACTS) == (
        "row\t0xa1b2c4\nopen 540\nclose 1290\npin 412\nminutes 90\nclock 0x455b30\ngfx playtimes.padgfx\n"
        "sw_start 36\nsw_left 60\nsw_right 59\nsw_action 34\nsw_door 33\n")
    assert PT.cfg_text(1, spec, FACTS, only=True).endswith("\nonly\n")
    src = _read("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    arm = src[src.index("static void lock_arm(void)\n{"):]
    arm = arm[:arm.index("\n}")]
    for line in PT.cfg_text(1, spec, FACTS, only=True).splitlines():     # the runtime knows every word the app writes
        assert '"%s' % line.split()[0] in arm, line


def test_what_the_program_must_have(game):
    assert PT.facts(b"\x7fELF\x01") == FACTS == PT.facts(b"\x7fELF\x02")
    game(action=None, door=None)                                     # Iron Maiden has no Action button
    assert set(PT.facts(b"\x7fELF\x01").buttons) == {"start", "left", "right"}
    game(clock=0)
    assert "clock was not found" in PT.refusal(b"\x7fELF\x01")
    game(start=None)
    assert "Start and flipper buttons" in PT.refusal(b"\x7fELF\x02")


def test_the_row_is_off_by_default_and_in_every_list():
    from pinball_decryptor.webui.tabs import svcmenu
    assert PT.MENU_NAMES[PT.MENU_DEFAULT - 1] == "Off" and len(PT.MENU_HELP) <= 63
    assert PT.KEY == SM.PLAY_KEY == MS.PLAY_TIMES == P.STAGED_KEY
    assert MS.SETTINGS[PT.KEY][1] == "PLAY TIMES" and PT.KEY in MS.NOT_START_MENU and PT.KEY in MS.FIXED_OK
    assert PT.KEY in SM.TICK_KEYS and PT.KEY in SM.ENGINE_ORDER
    assert dict((k, n) for k, n, _w in svcmenu.SETTINGS)[PT.KEY] == "Play Times"


def test_a_ticked_row_is_wanted(project):
    assert not [w for w in SM.wanted(project) if w[0] == PT.KEY]
    SM.save(project, {"on": [PT.KEY]})
    assert [w for w in SM.wanted(project) if w[0] == PT.KEY] == [
        (PT.KEY, 2, (), {"default": 1, "help_text": PT.MENU_HELP, "onoff": True})]


def test_the_write_puts_the_projects_times_on_the_card(project, tmp_path):
    from pinball_decryptor.plugins.stern import engine as E
    P.save(project, "10:00", "20:00", "2580", 60)
    said = []
    job = E._PlayTimesMenu(lambda *a, **k: said.append(a[0]), FACTS)
    job.setting = SimpleNamespace(live=0x5AD00004, where="Extras")
    job.done()
    assert job.ok and "Off by default" in said[0] and "2580" not in said[0]
    cfg, gfx = E._play_times_cfg(job, str(tmp_path / "w"), project)
    assert (os.path.basename(cfg), os.path.basename(gfx)) == ("playtimes.cfg", "playtimes.padgfx")
    assert "row\t0x5ad00004\nopen 600\nclose 1200\npin 2580\nminutes 60\n" in open(cfg, encoding="utf-8").read()
    assert os.path.getsize(gfx) > 1000


def test_a_game_it_cannot_run_on_gets_no_row_and_the_log_says_so(game):
    from pinball_decryptor.plugins.stern import engine as E
    game(clock=0)
    reader = SimpleNamespace(find_spike_assets=lambda: (1, 7), read_file_bytes=lambda n: b"\x7fELF\x01",
                             iter_regular_files=lambda min_size=1: [("game", 7, object())])
    said = []
    assert E._play_times_job(reader, lambda: False, lambda *a, **k: said.append(a)) is None
    assert len(said) == 1 and "no play times" in said[0][0] and said[0][1] == "warning"


def test_the_installer_and_the_emulator_carry_the_files():
    spec = importlib.util.spec_from_file_location("mode_install_pt", os.path.join(EMU, "mode_install.py"))
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    assert ("playtimes.cfg", 0o100644) in mi.EXTRA_FILES and "playtimes.cfg" in mi.STANDALONE_FILES
    assert "playtimes.cfg" in _read("tools", "spike2_emu", "modes", "tryit.sh")
    card = _read("tools", "spike2_emu", "modes", "cardmodes.sh")
    assert 'PLAYROW=$(grep -c "^row\t" "$S/playtimes.cfg"' in card and '[ "$PLAYROW" = 0 ] &&' in card
    from pinball_decryptor.plugins.stern import mode_write as MW
    src = inspect.getsource(MW)
    assert "playtimes_file" in src and "playtimes_gfx" in src


def test_the_operators_settings_are_never_written():
    src = _read("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    body = src[src.index("static int lock_wanted(void) { return"):src.index("static void lock_arm(void)\n{")]
    assert "adj_set" not in body and "coil_fire" not in body


def test_the_tab_sets_the_times(project):
    from pinball_decryptor.webui.tabs import svcmenu

    class Tab(svcmenu.ServiceMenuTab):
        def __init__(self):
            self.published, self.said = 0, []

        def _project(self):
            return project

        def _modes(self):                # PAD-2778: a save refreshes the Modes tab; there is none here
            return None

        def log(self, text, *_a, **_k):
            self.said.append(text)

        def publish(self):
            self.published += 1

    tab = Tab()
    assert tab.set_play_times("07:15", "20:00", "2580", "45") is True
    assert P.load(project) == {"open": "07:15", "close": "20:00", "pin": "2580", "minutes": 45}
    assert tab.set_play_times("07:15", "20:00", "25", "45") is False and tab.published == 2     # the kept PIN shows again
    assert P.load(project)["pin"] == "2580" and not any("2580" in t for t in tab.said)


def test_it_is_offered_on_stern_spike_2_and_3():
    assert P.offered(SimpleNamespace(key="stern", _era="spike2")) and P.offered(SimpleNamespace(key="stern", _era="spike3"))
    assert not P.offered(SimpleNamespace(key="stern", _era="whitestar")) and not P.offered(SimpleNamespace(key="jjp"))
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js")
    assert js.count("<${PlayTimes}") == 2                            # the map's tile, and the list a Spike 3 game shows


def test_a_shared_project_keeps_the_pin_to_itself():
    from pinball_decryptor.core import project_bundle as B, project_carry
    assert P.STAGED_KEY not in B.SETTINGS_CARRY and P.STAGED_KEY in project_carry.NAMES
    keep = B.SETTINGS_PART[P.STAGED_KEY]
    assert [k for k in DEFAULTS if keep(k)] == ["open", "close", "minutes"]


def _only_play(monkeypatch):
    monkeypatch.setattr(SM, "on_keys", lambda p: {SM.PLAY_KEY})
    monkeypatch.setattr(spike3_menu, "video_row_asked", lambda p: False)
    monkeypatch.setattr(spike3_menu, "coop_more_rows", lambda p: [])
    monkeypatch.setattr(spike3_menu, "comp_rows", lambda p: [])


def test_spike_3_adds_the_row_where_it_can_run(monkeypatch, game):
    _only_play(monkeypatch)
    raw = b"\x7fELF\x02"
    (row,) = spike3_menu.more_rows("x")
    assert row == (MS.PLAY_TIMES, 2, (), {"default": 1, "help_text": PT.MENU_HELP, "onoff": True})
    assert spike3_menu.more_rows("x", raw) == [row]
    game(clock=0)
    assert spike3_menu.more_rows("x", raw) == []
    grown, told = [], []
    monkeypatch.setattr(spike3_menu, "grow", lambda raw, wanted: grown.append(wanted))
    monkeypatch.setattr(spike3_modes, "game_program", lambda *a: 1)
    monkeypatch.setattr(spike3_modes, "card_state", lambda r: ("stock", "game"))
    got = spike3_menu.plan("x", SimpleNamespace(read_file_bytes=lambda n: raw), "scratch",
                           log=lambda text, *a: told.append(text))
    assert got is None and not grown
    assert any(t.startswith("Play times: ") and "clock was not found" in t for t in told)


def test_play_times_alone_is_enough_to_write_on_spike_3(monkeypatch):
    src = inspect.getsource(spike3_modes.plan)
    assert src.count("not play_setting") == src.count("not quiet_setting") >= 4
    assert "play_setting = menu.live(MS.PLAY_TIMES)" in inspect.getsource(spike3_write)
    from pinball_decryptor.plugins.stern import clip_variants
    monkeypatch.setattr(clip_variants, "project_title", lambda p, probe=False: "title")
    assert spike3_modes._menu_prof("x", 0) is None and spike3_modes._menu_prof("x", 0, play_setting=1) == "title"


def test_a_start_the_drain_does_not_gate_is_stopped_at_its_handler():
    """Star Wars Home (Spike 3) gives Start no handler bits, so hiding the edge alone let a game begin behind the panel."""
    sdk = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu", "modes", "sdk")
    with open(os.path.join(sdk, "ports", "spike3", "star_wars_elg-1.10.port"), encoding="utf-8") as f:
        sites = {t[1]: t[2] for t in map(str.split, f) if t[:1] == ["site"]}
    assert (sites["start_press"], sites["start_press_2"]) == ("0x001f8950", "0x001f8f50")
    with open(os.path.join(sdk, "pad_mode_runtime.c"), encoding="utf-8") as f:
        c = f.read()
    assert "if (!lock_hides(lock.sw_start)) return 0;" in c
    for k, wrap in enumerate(("lock_start_wrap", "lock_start_wrap_2")):
        assert "return lock_eats_start() ? 0u : lock_start_game[%d](r0, r1, r2, r3);" % k in c and "(void *)%s" % wrap in c
