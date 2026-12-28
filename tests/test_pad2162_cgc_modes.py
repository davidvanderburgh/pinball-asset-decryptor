"""PAD-2162: the Modes tab's mode maker for Chicago Gaming remakes.

The modes are the shared padrules engine's (core/padrules.py), hosted in the remake's game program
(plugins/cgc/padrules_cgc.c).  This covers the tab's side: the flag, the ports, which project is which title, the
files refresh puts in the extract and the start script, and the Write's hook."""

import os
import shutil
import types

import pytest

from pinball_decryptor.plugins import padrules_modes as RM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(ROOT, "tools", "cgc_emu", "modes", "examples")
M = RM.maker("cgm")
MK = M.mk()
LAUNCH = "BIN_NAME=./emumm\nnice -n -20 $BIN_NAME &\n"


@pytest.fixture
def modes_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_CGM_MODES_DIR", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def extract(tmp_path):
    d = tmp_path / "extract"
    (d / "mbdata" / "rom").mkdir(parents=True)
    (d / "mbdata" / "rom" / "mb_106b.bin").write_bytes(b"not the real rom")
    (d / "launch.sh").write_text(LAUNCH)
    return d


def _port():
    """Monster Bash's port without its ROM hash: the fake ROM in the test extract is not the real one."""
    p = dict(MK.load_port("MB"))
    p.pop("rom_sha256", None)
    return p


def _modes(tmp_path):
    d = tmp_path / "modes"
    shutil.copytree(os.path.join(EXAMPLES, "MB"), d)
    return str(d)


# ---------------------------------------------------------------------------- the flag
def test_only_chicago_gaming_has_the_flag():
    from pinball_decryptor.core.registry import Capabilities
    from pinball_decryptor.plugins.cgc.manufacturer import CGCManufacturer
    from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer

    assert Capabilities().cgc_modes is False
    assert CGCManufacturer().capabilities.cgc_modes is True
    m = SternManufacturer()
    m.set_era("spike1")
    assert not m.capabilities.cgc_modes


def test_the_maker_is_registered():
    info = RM.MAKERS["cgm"]
    assert (info["name"], info["folder"], info["env"], info["cap"]) == (
        "Chicago Gaming", "cgm_modes", "PAD_CGM_MODES_DIR", "cgc_modes")
    assert MK.MAKER == "cgm"
    assert M.MAKER == "cgm"


def test_the_ports_list_monster_bash():
    titles = {t["label"]: t for t in M.titles()}
    assert "MB" in titles and titles["MB"]["can_run"]
    assert titles["MB"]["name"]


def test_the_examples_pass_the_check():
    modes, problems = MK.check_modes(os.path.join(EXAMPLES, "MB"), MK.load_port("MB"))
    assert modes and problems == []


def test_keys_not_here():
    assert {"ball_save", "start_on", "panel"} <= set(MK.keys_not_here(MK.load_port("MB")))
    assert {"ball_save", "start_on", "panel", "video_mode"} <= set(M.screen_keys_out(MK.load_port("MB")))


# ---------------------------------------------------------------------------- which title
def test_label_for_extract_reads_the_rom(extract, tmp_path, modes_home):
    assert M.label_for_extract(str(extract)) == "MB"
    assert M.label_for_card(str(extract)) == "MB"              # the tab hands over the project folder
    assert M.label_for_extract(str(tmp_path)) == ""
    assert M.label_for_card(str(tmp_path / "nothing.img")) == ""


def test_the_install_note_is_plain():
    note = M.install_note("MB")
    assert "Write tab" in note and "write the card again" in note


def test_project_modes_for_a_project(extract, modes_home):
    assert RM.project_modes("cgm", str(extract)) is None       # no modes made yet
    folder = M.title_dir("MB")                                  # seeds the starter modes
    got = RM.project_modes("cgm", str(extract))
    assert got == ("MB", folder) or (got and got[0] == "MB")


# ---------------------------------------------------------------------------- refresh
def test_refresh_writes_the_library_and_the_launch_line(extract, tmp_path):
    assert MK.refresh(str(extract), _modes(tmp_path), _port()) is True
    gen = extract / "pad_mods" / "pad_rules.so"
    for rel in ("pad_rules.c", "include/padrules.h", "include/padrules_data.h", "include/cgr_title.h"):
        assert (gen / rel).is_file(), rel
    lines = (extract / "launch.sh").read_text().split("\n")
    at = [i for i, ln in enumerate(lines) if MK.LAUNCH_MARK in ln]
    assert len(at) == 1
    assert lines[at[0]] == MK.LAUNCH_LINE
    assert lines[at[0] + 1] == "nice -n -20 $BIN_NAME &"
    assert lines[0] == "BIN_NAME=./emumm"
    assert MK.refresh(str(extract), _modes(tmp_path / "again"), _port()) is True    # again: still one line
    assert (extract / "launch.sh").read_text().count(MK.LAUNCH_MARK) == 1


def test_refresh_with_none_clears_both(extract, tmp_path):
    MK.refresh(str(extract), _modes(tmp_path), _port())
    assert MK.refresh(str(extract), None, None) is False
    assert not (extract / "pad_mods" / "pad_rules.so").exists()
    assert (extract / "launch.sh").read_text() == LAUNCH


def test_refresh_leaves_someone_elses_mod_alone(extract, tmp_path):
    other = extract / "pad_mods" / "pad_rules.so"
    other.mkdir(parents=True)
    (other / "pad_rules.c").write_text("/* somebody's own */\n")
    with pytest.raises(MK.Refused):
        MK.refresh(str(extract), _modes(tmp_path), _port())
    assert MK.refresh(str(extract), None, None) is False
    assert (other / "pad_rules.c").read_text() == "/* somebody's own */\n"


def test_launch_line_goes_after_the_video_mode_line(extract, tmp_path):
    from pinball_decryptor.plugins.cgc import video_modes as VM

    (extract / "launch.sh").write_text("BIN_NAME=./emumm\n%s\nnice -n -20 $BIN_NAME &\n" % VM.LAUNCH_LINE)
    MK.refresh(str(extract), _modes(tmp_path), _port())
    lines = (extract / "launch.sh").read_text().split("\n")
    v = next(i for i, ln in enumerate(lines) if "PAD: video modes" in ln)
    c = next(i for i, ln in enumerate(lines) if MK.LAUNCH_MARK in ln)
    assert v < c < next(i for i, ln in enumerate(lines) if ln.startswith("nice"))
    for ln in (lines[v], lines[c]):
        assert 'LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD }' in ln


def test_refused_for_the_wrong_rom(extract, tmp_path):
    p = _port()
    p["rom_sha256"] = "0" * 64
    with pytest.raises(MK.Refused):
        MK.refresh(str(extract), _modes(tmp_path), p)


# ---------------------------------------------------------------------------- the Write
def _hook(extract):
    from pinball_decryptor.plugins.cgc import pipeline

    cls = next(c for c in vars(pipeline).values()
               if isinstance(c, type) and "_put_custom_modes" in vars(c))
    logs = []
    return cls, types.SimpleNamespace(assets_dir=str(extract), _log=lambda *a, **k: logs.append(a[0])), logs


def test_the_write_puts_the_modes_in(extract, modes_home, monkeypatch):
    cls, me, logs = _hook(extract)
    monkeypatch.setattr(M, "load_port", lambda label: _port())
    M.title_dir("MB")                                           # the starter modes
    cls._put_custom_modes(me)
    assert (extract / "pad_mods" / "pad_rules.so" / "pad_rules.c").is_file()
    assert MK.LAUNCH_MARK in (extract / "launch.sh").read_text()
    assert any("Custom modes" in ln for ln in logs)


def test_the_write_clears_when_there_are_no_modes(extract, modes_home, monkeypatch, tmp_path):
    cls, me, _logs = _hook(extract)
    MK.refresh(str(extract), _modes(tmp_path), _port())
    for fn in os.listdir(M.title_dir("MB", seed=False)) if os.path.isdir(M.title_dir("MB", seed=False)) else ():
        os.remove(os.path.join(M.title_dir("MB", seed=False), fn))
    cls._put_custom_modes(me)
    assert not (extract / "pad_mods" / "pad_rules.so").exists()
    assert (extract / "launch.sh").read_text() == LAUNCH


def test_the_write_says_why_a_refusal_wrote_nothing(extract, modes_home, monkeypatch):
    from pinball_decryptor.core.pipeline_base import PipelineError

    cls, me, _logs = _hook(extract)
    bad = _port()
    bad["rom_sha256"] = "0" * 64
    monkeypatch.setattr(M, "load_port", lambda label: bad)
    M.title_dir("MB")
    with pytest.raises(PipelineError) as e:
        cls._put_custom_modes(me)
    assert "Nothing was written" in str(e.value)


# ---------------------------------------------------------------------------- the tab
def test_the_tab_has_a_build_into_the_project():
    from pinball_decryptor.webui import modes_proc

    for name in ("_cgm_card", "cgm_build", "cgm_try", "cgm_refresh"):
        assert hasattr(modes_proc.CgModesMixin, name), name


# ---------------------------------------------------------------------------- Try it (PAD-2382)
class _Emu:
    def __init__(self, image):
        self.image, self.started = image, []

    def file_path(self):
        return self.image

    def launch_file(self, path, mods_dir=None):
        self.started.append((path, mods_dir))
        return True


def _tab(emu, monkeypatch, tmp_path):
    from pinball_decryptor.webui import modes_proc

    monkeypatch.setenv("PAD_CGM_TRY_DIR", str(tmp_path / "try it"))
    shown = []
    tab = types.SimpleNamespace(
        _cgm_need=lambda: "MB", _cgm_try_base=lambda: modes_proc.CgModesMixin._cgm_try_base(None),
        window=types.SimpleNamespace(service=lambda n: emu if n == "emulate_cgc" else None, select_tab=shown.append))
    return (lambda: modes_proc.CgModesMixin.cgm_try(tab)), shown


def _image(monkeypatch, tmp_path, title):
    from pinball_decryptor.webui import emulate_cgc_core as cgc

    monkeypatch.setattr(cgc, "title_of", lambda _p: title)
    p = tmp_path / "card.img"
    p.write_bytes(b"x")
    return str(p)


def test_try_it_hands_the_emulator_the_same_sources_a_write_compiles(modes_home, monkeypatch, tmp_path):
    image = _image(monkeypatch, tmp_path, "Monster Bash (CGC)")
    emu = _Emu(image)
    go, shown = _tab(emu, monkeypatch, tmp_path)
    base = str(tmp_path / "try it")
    assert go() is True
    assert emu.started == [(image, base)] and shown == ["emulate_cgc"]
    have = set(os.listdir(base))
    assert {"pad_rules.c", "include", "pad_libc_compat.c", "build.cmd", "rom.txt"} <= have
    with open(os.path.join(base, "build.cmd"), encoding="utf-8") as f:
        cmd = f.read()
    # the card's own libraries, by relative path: the rig's folder has no fixed place
    assert "sysroot/lib/arm-linux-gnueabihf/libc.so.6" in cmd and "sysroot/lib/ld-linux-armhf.so.3" in cmd
    assert "-o pad_rules.so" in cmd and str(tmp_path) not in cmd
    with open(os.path.join(base, "rom.txt"), encoding="utf-8") as f:
        assert f.read().strip() == "mb_106b.bin"


def test_try_it_takes_an_image_with_an_unknown_name(modes_home, monkeypatch, tmp_path):
    emu = _Emu(_image(monkeypatch, tmp_path, ""))       # the rig looks for the ROM inside
    assert _tab(emu, monkeypatch, tmp_path)[0]() is True


def test_try_it_says_what_is_missing(modes_home, monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="on the Emulate tab first"):
        _tab(_Emu(""), monkeypatch, tmp_path)[0]()
    emu = _Emu(_image(monkeypatch, tmp_path, "Medieval Madness (CGC)"))
    with pytest.raises(ValueError, match="has Medieval Madness picked"):
        _tab(emu, monkeypatch, tmp_path)[0]()
    assert emu.started == []


def test_the_rig_compiles_before_the_game_starts_and_checks_the_rom():
    rig = os.path.join(ROOT, "tools", "cgc_emu")
    with open(os.path.join(rig, "watch.sh"), encoding="utf-8") as f:
        watch = f.read()
    assert watch.index("buildmods.sh\" \"$PAD_MODS") < watch.index("== Game ==")
    with open(os.path.join(rig, "buildmods.sh"), encoding="utf-8") as f:
        build = f.read()
    assert build.index("exit 9") < build.index("build.cmd) ||")


def test_the_help_says_what_it_does():
    from pinball_decryptor.plugins.cgc.manufacturer import CGCManufacturer
    from pinball_decryptor.webui import help_content

    text = " ".join(str(b) for _t, b in help_content.sections_for("Modes", CGCManufacturer()))
    for want in ("Monster Bash", "Attack From Mars", "Medieval Madness", "Lamp 11", "Cactus Canyon"):
        assert want in text, want


def test_empty_tab_asks_for_the_project_not_an_update():
    from pinball_decryptor.webui import modes_proc as MP
    assert MP.NO_CARD["cgm"][0] == "No project selected"
    assert MP.NO_CARD["s1m"][0] == "No card selected"
    src = MP._rewrite(MP._source(), "cgm")
    assert '"no_card": NO_CARD_WORDS' in src


# ---------------------------------------------------------------------------- the host's numbering (rig-proven)
def test_switches_and_lamps_are_wpc_matrix_numbers():
    """emu_getPF_Sw and wms_lamp_get take the WPC number (11..88, column then row), not a linear index."""
    p = MK.load_port("MB")
    for n in list(p["switch_ids"].values()) + list(p["lamp_ids"].values()):
        assert 11 <= n <= 88 and 1 <= n % 10 <= 8, n
    assert p["switch_ids"]["right_return"] == 17
    assert set(p["optos"]) >= {32, 33, 34, 35}                 # the trough optos, found by name


def test_the_host_writes_lamps_where_the_game_reads_them():
    """wms_lamp_get(n) reads emuio[n / 10] bit n % 10 - 1; the coils sit at emuio[9 + (n - 1) / 8]."""
    with open(os.path.join(ROOT, "pinball_decryptor", "plugins", "cgc", "padrules_cgc.c"), encoding="utf-8") as f:
        src = f.read()
    assert "cgr_bit(n / 10, n % 10 - 1, !pad_votes.dark && cgr_lamp_own[n])" in src
    assert "cgr_bit(9 + ((n - 1) >> 3), (n - 1) & 7, 1)" in src


def test_the_title_header_names_the_program_and_optos():
    h = MK.title_h(MK.load_port("MB"))
    assert "CGR_PROGRAM" in h and "CGR_OPTOS" in h and "32" in h


def test_a_key_not_here_says_why():
    from tools.spooky_emu.modes import mkspkmodes as SK
    assert "no ball save" in SK._pr_not_here("ball_save", "Monster Bash")
    assert "draws its display itself" in SK._pr_not_here("panel", "Monster Bash")


def test_attack_from_mars_has_modes_without_sounds():
    # its older remake program feeds the sound board only from the ROM: no audio_play_sound to call
    import json
    with open(os.path.join(ROOT, "tools", "cgc_emu", "modes", "ports", "AFM.json"), encoding="utf-8") as f:
        port = json.load(f)
    assert port["sounds"] == [] and port["switch_ids"]["right_return"] == 17
    assert {"sound_start", "sound_shot", "sound_complete"} <= set(port["keys_not_here"])
    from tools.spooky_emu.modes import mkspkmodes as SK
    assert "cannot play one" in SK._pr_not_here("sound_start", "Attack From Mars")
    with open(os.path.join(EXAMPLES, "AFM", "rush.mode"), encoding="utf-8") as f:
        assert "sound" not in f.read()


def test_the_modes_page_script_parses(tmp_path):
    # a misplaced template close made the whole Modes tab say "This tab could not load" on every maker
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on this PC")
    import subprocess
    js = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs")
    for name in ("modes_jjp.js", "modes.js"):
        mod = tmp_path / (name[:-3] + ".mjs")
        mod.write_text(open(os.path.join(js, name), encoding="utf-8").read(), encoding="utf-8")
        got = subprocess.run([node, "--check", str(mod)], capture_output=True, text=True, timeout=60)
        assert got.returncode == 0, name + ": " + got.stderr
