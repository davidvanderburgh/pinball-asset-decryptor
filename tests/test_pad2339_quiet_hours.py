"""PAD-2339: quiet hours - between two times the machine is turned down, with the knocker and shaker off."""
import importlib.util
import inspect
import json
import os
import shutil
import struct
import subprocess
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import quiet_hours as Q
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import quiet_hours as QH
from pinball_decryptor.plugins.stern import service_menu as SM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "spike2_emu")
RUNTIME = os.path.join(EMU, "modes", "sdk", "pad_mode_runtime.c")
DEFAULTS = {"start": "22:00", "end": "08:00", "volume": 10}


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    return str(p)


def test_a_project_keeps_the_times_and_the_volume(project):
    assert Q.load(project) == DEFAULTS and Q.load("") == DEFAULTS
    Q.save(project, "9:30", "17:05", "70")
    assert Q.load(project) == {"start": "09:30", "end": "17:05", "volume": 63}
    for bad in ("", "24:00", "12:60", "noon", "7:5", None):
        with pytest.raises(ValueError):
            Q.save(project, bad, "08:00", 10)
    assert Q.load(project)["start"] == "09:30"
    assert Q.clean({"start": "x", "volume": "y"}) == DEFAULTS


def test_the_hours_may_pass_midnight():
    night = [m for m in range(1440) if Q.inside(m, 22 * 60, 8 * 60)]
    assert len(night) == 600 and 22 * 60 in night and 0 in night and 479 in night and 480 not in night
    assert [m for m in range(1440) if Q.inside(m, 60, 62)] == [60, 61]
    assert not any(Q.inside(m, 300, 300) for m in range(1440))          # the same time twice: never


@pytest.mark.skipif(not (shutil.which("gcc") and os.name == "posix"), reason="needs a C compiler (WSL or Linux)")
def test_the_machine_counts_the_hours_as_the_app_does(tmp_path):
    src = open(RUNTIME, encoding="utf-8").read()
    fn = src[src.index("static int quiet_inside("):]
    fn = fn[:fn.index("\n}") + 3]
    pairs = [(1320, 480), (60, 62), (0, 1439), (300, 300), (1439, 0), (480, 1320)]
    main = "".join("for (m = 0; m < 1440; m++) putchar('0' + !!quiet_inside(m, %d, %d));\n" % p for p in pairs)
    (tmp_path / "q.c").write_text("#include <stdio.h>\n%s\nint main(void) { int m;\n%s return 0; }\n" % (fn, main))
    subprocess.run(["gcc", "-o", str(tmp_path / "q"), str(tmp_path / "q.c")], check=True)
    got = subprocess.run([str(tmp_path / "q")], check=True, capture_output=True, text=True).stdout
    assert got == "".join("%d" % Q.inside(m, a, b) for a, b in pairs for m in range(1440))


@pytest.mark.skipif(not (shutil.which("gcc") and os.name == "posix"), reason="needs a C compiler (WSL or Linux)")
def test_only_a_caller_that_names_the_setting_gets_the_zero(tmp_path):
    """The operator menu and a settings backup read every setting by a variable: they get the stored value."""
    src = open(RUNTIME, encoding="utf-8").read()
    fn = src[src.index("static int quiet_asked("):]
    fn = fn[:fn.index("\n}") + 3]
    nop, bl, menu = 0xe1a01001, 0xeb000010, 0xe1a00004                    # mov r1, r1 / bl / mov r0, r4
    cases = [([nop, 0xe3a00055, nop, bl], 85), ([0xe300014d, bl], 333), ([0xe3a00f40, bl], 256),
             ([nop, menu, bl], -1), ([0xe3a00055, bl, nop, bl], -1), ([0x03a00055, menu, bl], -1)]
    main = "".join("{ unsigned c[] = {%s}; printf(\"%%d\\n\", quiet_asked(c + 20)); }\n"
                   % ", ".join(hex(w) for w in [nop] * (20 - len(c)) + c) for c, _want in cases)
    (tmp_path / "a.c").write_text("#include <stdio.h>\n%s\nint main(void) {\n%s return 0; }\n" % (fn, main))
    subprocess.run(["gcc", "-o", str(tmp_path / "a"), str(tmp_path / "a.c")], check=True)
    got = subprocess.run([str(tmp_path / "a")], check=True, capture_output=True, text=True).stdout
    assert [int(x) for x in got.split()] == [want for _c, want in cases]


def _program(*at, flags=5):
    """A small 32-bit program with the clock function's words at each file offset of *at*."""
    data = bytearray(0x400)
    data[:5] = b"\x7fELF\x01"
    struct.pack_into("<I", data, 28, 52)
    struct.pack_into("<2H", data, 42, 32, 1)
    struct.pack_into("<8I", data, 52, 1, 0, 0x10000, 0x10000, len(data), len(data), flags, 0)
    for off in at:
        struct.pack_into("<%dI" % len(QH._CLOCK), data, off, *(w | (0x123 & ~m) for w, m in QH._CLOCK))
    return bytes(data)


def test_the_clock_is_found_once_or_not_at_all():
    assert QH.find_clock(_program(0x100)) == 0x10100
    assert QH.find_clock(_program()) == 0
    assert QH.find_clock(_program(0x100, 0x200)) == 0                   # two places: not sure, so none
    assert QH.find_clock(_program(0x102)) == 0 and QH.find_clock(_program(0x100, flags=6)) == 0
    assert QH.find_clock(b"no program") == 0
    with pytest.raises(ValueError):
        QH.facts(_program())


def test_only_a_knocker_on_the_spare_coil_is_silenced():
    rows = {"AD_KNOCKER_VOLUME": (85, 0), "AD_Q24_OPTION": (98, 0), "AD_SHAKER_MOTOR": (333, 1)}
    table = SimpleNamespace(by_name={n: i for n, (i, _m) in rows.items()},
                            entry=lambda i: {"min": {i: m for i, m in rows.values()}[i]})
    assert QH.off_settings(table) == [(85, None), (98, 2)]              # a setting that cannot be 0 is left alone
    assert len(QH.OFF_SETTINGS) <= QH.OFF_MAX


def test_the_card_file():
    text = QH.cfg_text(0xa1b2c4, DEFAULTS, 0x455b30, [(85, None), (98, 2)])
    assert text == ("row\t0x00a1b2c4\nstart 1320\nend 480\npercent 69\nclock 0x455b30\noff 85\noff 98 2\n")
    assert [QH.percent(n) for n in (0, 63, 99)] == [0, 100, 100]
    longest = QH.cfg_text(0xffffffff, {"start": "23:59", "end": "23:58", "volume": 63}, 0xffffffff,
                          [(9999, 2)] * QH.OFF_MAX, [(9999, 0xffffffff)] * QH.READERS_MAX) + "only\n"
    assert len(longest) <= 1023                                         # the runtime's buffer


def test_the_row_is_off_by_default_and_in_every_list():
    from pinball_decryptor.webui.tabs import svcmenu
    assert QH.MENU_NAMES[QH.MENU_DEFAULT - 1] == "Off" and len(QH.MENU_HELP) <= 63
    assert QH.KEY == SM.QUIET_KEY == MS.QUIET_HOURS == Q.STAGED_KEY
    assert MS.SETTINGS[QH.KEY][1] == "QUIET HOURS" and QH.KEY in MS.NOT_START_MENU and QH.KEY in MS.FIXED_OK
    assert QH.KEY in SM.TICK_KEYS and QH.KEY in SM.ENGINE_ORDER
    assert dict((k, n) for k, n, _w in svcmenu.SETTINGS)[QH.KEY] == "Quiet Hours"


def test_a_ticked_row_is_wanted(project):
    assert not [w for w in SM.wanted(project) if w[0] == QH.KEY]
    SM.save(project, {"on": [QH.KEY]})
    got = [w for w in SM.wanted(project) if w[0] == QH.KEY]
    assert got == [(QH.KEY, 2, (), {"default": 1, "help_text": QH.MENU_HELP, "onoff": True})]
    # an onoff row is stored 0 Off / 1 On: the runtime must call 1 On
    assert "quiet.row == 1;" in open(RUNTIME, encoding="utf-8").read()


def test_the_write_puts_the_projects_times_on_the_card(project, tmp_path):
    from pinball_decryptor.plugins.stern import engine as E
    Q.save(project, "21:00", "07:30", 5)
    said = []
    job = E._QuietHoursMenu(lambda *a, **k: said.append(a[0]), (0x455b30, [(85, None)]))
    job.setting = SimpleNamespace(live=0x5AD00004, where="Extras")
    job.done()
    assert job.ok and "Off by default" in said[0]
    path = E._quiet_hours_cfg(job, str(tmp_path / "w"), project)
    text = open(path, encoding="utf-8").read()
    assert os.path.basename(path) == "quiet.cfg"
    assert "start 1260\nend 450\npercent %d\nclock 0x455b30\noff 85\n" % QH.percent(5) in text


def test_a_game_with_no_clock_gets_no_row_and_the_log_says_so():
    from pinball_decryptor.plugins.stern import engine as E
    node = object()
    reader = SimpleNamespace(find_spike_assets=lambda: (1, 7), read_file_bytes=lambda n: _program(),
                             iter_regular_files=lambda min_size=1: [("game", 7, node)])
    said = []
    assert E._quiet_hours_job(reader, lambda: False, lambda *a, **k: said.append(a)) is None
    assert len(said) == 1 and "no quiet hours" in said[0][0] and said[0][1] == "warning"


def test_the_installer_and_the_emulator_carry_the_file():
    spec = importlib.util.spec_from_file_location("mode_install_qh", os.path.join(EMU, "mode_install.py"))
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    assert ("quiet.cfg", 0o100644) in mi.EXTRA_FILES and "quiet.cfg" in mi.STANDALONE_FILES
    for name in ("tryit.sh", "cardmodes.sh"):
        assert "quiet.cfg" in open(os.path.join(EMU, "modes", name), encoding="utf-8").read()
    from pinball_decryptor.plugins.stern import mode_write as MW
    assert 'getattr(result, "quiet_file", "")' in inspect.getsource(MW)


def test_the_stored_settings_are_never_written():
    src = open(RUNTIME, encoding="utf-8").read()
    assert '"/usr/local/padmode/quiet.cfg"' in src and '"/dump/quiet.cfg"' in src
    body = src[src.index("static int quiet_inside("):src.index("static void quiet_arm(void)\n{")]
    assert "adj_set" not in body and "coil_fire" not in body


def test_the_tab_sets_the_times(project):
    from pinball_decryptor.webui.tabs import svcmenu

    class Tab(svcmenu.ServiceMenuTab):
        def __init__(self):
            self.published = 0

        def _project(self):
            return project

        def _modes(self):                # PAD-2778: a save refreshes the Modes tab; there is none here
            return None

        def log(self, *_a, **_k):
            pass

        def publish(self):
            self.published += 1

    tab = Tab()
    assert tab.set_quiet("23:15", "06:00", "4") is True
    assert Q.load(project) == {"start": "23:15", "end": "06:00", "volume": 4}
    assert tab.set_quiet("", "06:00", "4") is False and tab.published == 2      # shows the kept times again
    assert Q.load(project)["start"] == "23:15"


def test_it_is_offered_on_stern_spike_2_and_3_and_travels_with_the_project():
    from pinball_decryptor.core import project_bundle, project_carry
    assert Q.offered(SimpleNamespace(key="stern", _era="spike2"))
    assert Q.offered(SimpleNamespace(key="stern", _era="spike3"))       # PAD-2415
    assert not Q.offered(SimpleNamespace(key="stern", _era="whitestar")) and Q.offered(SimpleNamespace(key="jjp"))       # PAD-2488
    assert Q.STAGED_KEY in project_bundle.SETTINGS_CARRY and Q.STAGED_KEY in project_carry.NAMES
    assert json.dumps(Q.clean(None))


def test_a_card_with_only_quiet_hours_is_not_said_to_leave_insider_connected(monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E, mode_write as MW
    told = {}
    monkeypatch.setattr(MW, "install_p2", lambda *a, **k: told.update(k))
    E._install_modes("card.raw", {"names": [], "payload": {}, "p2_epoch": 0, "service_menu": True, "files": [], "sidx": ""},
                     set(), set(), lambda *a, **k: None)
    assert told["who"] == "Service menu settings" and told["modes"] is False
