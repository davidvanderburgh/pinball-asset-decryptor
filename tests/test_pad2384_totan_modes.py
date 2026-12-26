"""PAD-2384: custom modes on Pedretti's Tales of the Arabian Nights Remake.

Its USB update copies the game program and three data files to the machine, so Write puts the modes inside the program
(tools/pedretti_emu/modes/mkpedmodes.py).  The program here is a made-up one with the parts the builder reads."""

import json
import os
import shutil
import struct
import types
import zipfile

import pytest

from pinball_decryptor.plugins import padrules_modes as RM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(ROOT, "tools", "pedretti_emu", "modes", "examples", "TOTAN")
M = RM.maker("pgm")
MK = M.mk()
CODE_END, DATA = 0x2000, 0x8000


def _program(code=b"\x1f\x20\x03\xd5" * 64, text=b"EXTRA BALL"):
    """A 64-bit ARM program: code, room after it, then data with the dynamic table and a line of text."""
    raw = bytearray(DATA + 0x1000)
    raw[:20] = b"\x7fELF\x02\x01" + bytes(10) + struct.pack("<HH", 3, 183)
    phoff, shoff = 64, DATA + 0x800
    struct.pack_into("<QQ", raw, 32, phoff, shoff)
    struct.pack_into("<HHHHH", raw, 54, 56, 3, 64, 4, 3)
    dyn = DATA + 0x100
    tags = [(0xc, 0x1000), (5, 0x600), (6, 0x500), (0x15, 0), (0, 0)]
    for i, seg in enumerate(((1, 5, 0, 0, 0, CODE_END, CODE_END, 0x1000),
                             (1, 6, DATA, DATA, DATA, 0x1000, 0x1000, 0x1000),
                             (2, 6, dyn, dyn, dyn, 16 * len(tags), 16 * len(tags), 8))):
        struct.pack_into("<IIQQQQQQ", raw, phoff + 56 * i, *seg)
    for i, t in enumerate(tags):
        struct.pack_into("<QQ", raw, dyn + 16 * i, *t)
    raw[0x1000:0x1000 + len(code)] = code
    raw[DATA + 0x400:DATA + 0x400 + len(text)] = text
    names = b"\0.text\0.dynsym\0.shstrtab\0"
    raw[DATA + 0x700:DATA + 0x700 + len(names)] = names
    for i, (nm, at, size) in enumerate(((0, 0, 0), (1, 0x1000, len(code)), (7, 0x500, 0x100),
                                        (15, DATA + 0x700, len(names)))):
        struct.pack_into("<IIQQQQIIQQ", raw, shoff + 64 * i, nm, 1, 0, 0, at, size, 0, 0, 0, 0)
    return bytes(raw)


@pytest.fixture
def port(monkeypatch):
    """The game's port, made to accept the made-up program."""
    p = dict(MK.load_port("TOTAN"), code_sha256=MK.Program(_program()).code_sum())
    monkeypatch.setattr(M, "load_port", lambda label: p)
    return p


@pytest.fixture
def project(tmp_path, monkeypatch):
    """An extracted update, its zip and an empty modes folder."""
    from pinball_decryptor.core.checksums import generate_checksums
    monkeypatch.setenv("PAD_PGM_MODES_DIR", str(tmp_path / "home"))
    d = tmp_path / "proj"
    (d / "update" / "andata").mkdir(parents=True)
    (d / "update" / "pp").write_bytes(_program())
    for n in ("dtt", "i2c", "usb"):
        (d / "update" / "andata" / (n + ".so")).write_bytes(n.encode())
    (d / "update" / "version.json").write_text("{}")
    with zipfile.ZipFile(tmp_path / "u.zip", "w") as z:
        for p in sorted((d / "update").rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(d).as_posix())
    generate_checksums(str(d))
    return d


def _add_modes():
    folder = M.title_dir("TOTAN", seed=False)
    shutil.copytree(EXAMPLES, folder, dirs_exist_ok=True)
    return folder


def _write(project, tmp_path):
    from pinball_decryptor.plugins.pedretti import totan
    done, log = [], []
    out = tmp_path / "new.zip"
    pipe = totan.TotanWritePipeline(str(tmp_path / "u.zip"), str(project), str(out), lambda s, *a: log.append(s),
                                    lambda *a: None, lambda *a: None, lambda ok, msg: done.append((ok, msg)))
    pipe.run()
    return done[-1], out


def _pp(path):
    with zipfile.ZipFile(path) as z:
        return z.read("update/pp")


# ---------------------------------------------------------------------------- the maker and its port
def test_only_pedretti_has_the_flag():
    from pinball_decryptor.core.registry import Capabilities
    from pinball_decryptor.plugins.cgc.manufacturer import CGCManufacturer
    from pinball_decryptor.plugins.pedretti.manufacturer import PedrettiManufacturer
    assert Capabilities().pedretti_modes is False
    assert not CGCManufacturer().capabilities.pedretti_modes
    assert PedrettiManufacturer().capabilities.pedretti_modes is True


def test_the_port_has_the_games_own_parts():
    p = MK.load_port("TOTAN")
    assert p["version"] == "0.992" and p["host"] == "z5"
    assert p["switch_ids"]["left_loop"] == 43 and p["switch_ids"]["ramp_made_left"] in (41, 47)
    assert "ramp_arrow_left" in p["lamps"] and len(p["sounds"]) > 300
    # the ramp diverter's own hold winding is another coil: no mode may hold the pull-in one
    assert not [k for k in p["coil_holds"] if "divert" in k]


def test_the_starters_pass_the_check_and_are_what_the_builder_writes():
    p = MK.load_port("TOTAN")
    modes, problems = MK.check(EXAMPLES, p)
    assert len(modes) == 2 and problems == []
    for fn, text in MK.examples(p).items():
        with open(os.path.join(EXAMPLES, fn), encoding="utf-8") as f:
            assert f.read() == text


@pytest.mark.parametrize("line", ["ball_save = 10", "panel = on"])
def test_a_key_this_game_cannot_do_is_a_problem(tmp_path, line):
    (tmp_path / "a.mode").write_text("name = A\nstart = left_loop\nshots = left_loop\npoints = 1000\n%s\n" % line)
    assert MK.check(str(tmp_path), MK.load_port("TOTAN"))[1]


def test_the_built_library_is_from_these_sources():
    """A change to the library's source needs tools/pedretti_emu/modes/build_totan.py run again."""
    with open(os.path.join(MK.PREBUILT, "sources.json"), encoding="utf-8") as f:
        made_from = json.load(f)
    assert made_from.get("sources", made_from) == MK.source_sums()


# ---------------------------------------------------------------------------- into the game program
def test_the_modes_go_in_and_the_stock_program_is_still_there(port):
    raw, blob = _program(), MK.data(EXAMPLES, port)
    out = MK.embed(raw, blob, port)
    size, lib_at, lib_len, data_at, data_len, mark = MK.TAIL.unpack(out[-MK.TAIL.size:])
    assert mark == MK.MARK and size == len(raw)
    assert out[lib_at:lib_at + 4] == b"\x7fELF" and out[data_at:data_at + data_len] == blob
    assert not lib_at % 16 and not data_at % 16 and data_at >= lib_at + lib_len
    was, now = MK.Program(raw), MK.Program(out)
    assert now.tags[0xc][1] == CODE_END and was.tags[0xc][1] == 0x1000        # its first code is the stub
    assert struct.unpack_from("<Q", out, CODE_END + 16)[0] == 0x1000          # which goes on with the game's own
    # nothing else of the stock file moved: the stub's room, the segment's size and the one start address
    touched = {i for i in range(len(raw)) if raw[i] != out[i]}
    stub = range(CODE_END, now.load[0][6])
    init = range(was.tags[0xc][0] + 8, was.tags[0xc][0] + 16)
    seg = range(64 + 32, 64 + 48)
    assert all(i in stub or i in init or i in seg for i in touched)


def test_an_edited_line_of_text_is_fine_and_another_version_is_not(port):
    blob = MK.data(EXAMPLES, port)
    assert MK.embed(_program(text=b"MORE BALLS"), blob, port)
    with pytest.raises(MK.Refused, match="need version 0.992"):
        MK.embed(_program(code=b"\x00" * 256), blob, port)
    with pytest.raises(MK.Refused, match="already has custom modes"):
        MK.embed(MK.embed(_program(), blob, port), blob, port)
    with pytest.raises(MK.Refused):
        MK.embed(b"not a program", blob, port)


# ---------------------------------------------------------------------------- Write
def test_write_puts_the_modes_in_its_own_copy(project, port, tmp_path):
    _add_modes()
    (ok, msg), out = _write(project, tmp_path)
    assert ok, msg
    assert "Custom modes: 2" in msg
    assert _pp(out) == MK.embed(_program(), MK.data(EXAMPLES, port), port)
    assert (project / "update" / "pp").read_bytes() == _program()


def test_write_without_modes_carries_the_projects_own_program(project, port, tmp_path):
    (ok, msg), out = _write(project, tmp_path)
    assert not ok and "custom mode" in msg and not out.exists()
    edited = _program(text=b"MORE BALLS")
    (project / "update" / "pp").write_bytes(edited)
    (ok, msg), out = _write(project, tmp_path)
    assert ok and "Custom modes: 0" in msg and _pp(out) == edited
    _add_modes()
    (ok, msg), out = _write(project, tmp_path)
    assert ok and _pp(out).startswith(b"\x7fELF") and b"MORE BALLS" in _pp(out) and _pp(out).endswith(MK.MARK)


def test_write_says_why_a_refusal_wrote_nothing(project, port, tmp_path):
    folder = _add_modes()
    (project / "update" / "pp").write_bytes(_program(code=b"\x00" * 256))
    (ok, msg), out = _write(project, tmp_path)
    assert not ok and "0.992" in msg and "Nothing was written" in msg and not out.exists()
    (project / "update" / "pp").write_bytes(_program())
    with open(os.path.join(folder, "bad.mode"), "w") as f:
        f.write("name = Bad\nstart = no_such_switch\nshots = left_loop\npoints = 1\n")
    (ok, msg), out = _write(project, tmp_path)
    assert not ok and "Nothing was written" in msg and not out.exists()


# ---------------------------------------------------------------------------- the tab
def test_which_project_is_which_game(project, tmp_path):
    assert M.label_for_extract(str(project)) == "TOTAN"
    (tmp_path / "fh2" / "sound packs").mkdir(parents=True)              # Funhouse 2.0
    assert M.label_for_extract(str(tmp_path / "fh2")) == ""


def _tab(project, monkeypatch):
    from pinball_decryptor.webui import modes_proc
    shown = []
    monkeypatch.setattr(M, "check", lambda label: ([1], shown and shown[0] == "bad" and ["a problem"] or []))
    tab = types.SimpleNamespace(
        _pgm_need=lambda: "TOTAN", project=lambda: str(project), log=lambda *a: None, _pgm_build_state=lambda: {},
        _pgm_publish=lambda **k: None, window=types.SimpleNamespace(select_tab=shown.append))
    return (lambda: modes_proc.PgModesMixin.pgm_build(tab)), tab, shown


def test_the_button_checks_and_goes_to_write(project, port, monkeypatch):
    go, tab, shown = _tab(project, monkeypatch)
    go()
    assert shown == ["write"] and tab._pgm_build["ok"]
    (project / "update" / "pp").write_bytes(_program(code=b"\x00" * 256))
    with pytest.raises(ValueError, match="0.992"):
        go()
    shown[:] = ["bad"]
    with pytest.raises(ValueError, match="problem"):
        go()
    assert shown == ["bad"]


def test_try_it_plays_the_projects_program_with_the_modes_in(project, port, monkeypatch, tmp_path):
    """PAD-2510: Try it hands the picked update to the Emulate tab, with a folder holding its program with the modes."""
    from pinball_decryptor.webui import emulate_pedretti_core as core, modes_proc
    _go, tab, shown = _tab(project, monkeypatch)
    _add_modes()
    started, picked = [], [""]
    tab._pgm_try_base = lambda: str(tmp_path / "try")
    tab.window.service = lambda key: types.SimpleNamespace(
        key=key, file_path=lambda: picked[0], launch_file=lambda f, mods_dir: started.append((f, mods_dir)) or True)
    go = lambda: modes_proc.PgModesMixin.pgm_try(tab)                                       # noqa: E731
    with pytest.raises(ValueError, match="Pick the update"):
        go()
    picked[0] = str(tmp_path / "update.zip")
    (tmp_path / "update.zip").write_bytes(b"x")
    with pytest.raises(ValueError, match="another file"):
        go()
    monkeypatch.setattr(core, "supported_file", lambda p: True)
    before = (project / "update" / "pp").read_bytes()
    assert go() is True and shown == ["emulate_pedretti"]
    assert started == [(picked[0], str(tmp_path / "try"))]
    made = (tmp_path / "try" / "pp").read_bytes()
    assert made.endswith(MK.MARK) and b"SHOT RUSH" in made
    assert (project / "update" / "pp").read_bytes() == before
    state = types.SimpleNamespace(project=lambda: str(project), _pgm_label="TOTAN")
    state.__dict__.update(_pgm_card=lambda: "", _pgm_recall=lambda k: "", _pgm_stock_folders=lambda: [],
                          _pgm_out_folder=lambda s: "", _pgm_build=None, _pgm_running=False)
    assert not modes_proc.PgModesMixin._pgm_build_state(state).get("no_try")
    state._pgm_label = "FH2"            # PAD-2516: no emulator to try it in
    assert modes_proc.PgModesMixin._pgm_build_state(state)["no_try"]


def test_the_help_and_the_install_note_are_this_games():
    from pinball_decryptor.plugins.pedretti.manufacturer import PedrettiManufacturer
    from pinball_decryptor.webui import help_content
    text = str(help_content.sections_for("Modes", PedrettiManufacturer()))
    assert "0.992" in text and "1.0.10" in text and "emulator can't run Funhouse 2.0" in text.replace("\\'", "'")
    assert "official update" in M.install_note("TOTAN")


def test_the_windows_install_carries_the_built_library():
    import re
    with open(os.path.join(ROOT, "installer", "pinball_decryptor.iss"), encoding="utf-8", errors="replace") as f:
        m = re.search(r'\\tools\\pedretti_emu\\\*"; DestDir.*?Excludes: "([^"]*)"', f.read(), re.S)
    assert m and ".so" not in m.group(1) and ".bin" not in m.group(1)


def test_the_write_tab_lists_the_modes_its_update_carries(project, tmp_path):
    """PAD-2359's rows: the same modes Write puts in, the examples among them, and nothing before there are any."""
    from pinball_decryptor.core import staged_modes
    from pinball_decryptor.plugins.pedretti.manufacturer import PedrettiManufacturer
    from pinball_decryptor.webui import write_scan
    mfr, zip_ = PedrettiManufacturer(), str(tmp_path / "u.zip")
    assert write_scan.title_mode_rows(mfr, str(project), zip_) == []
    before = staged_modes.fingerprint(mfr)
    folder = _add_modes()
    rows = write_scan.title_mode_rows(mfr, str(project), zip_)
    files = sorted(n for n in os.listdir(folder) if n.endswith(".mode"))
    assert [r[0].rsplit("  \u2014  ", 1)[1] for r in rows] == files and len(files) == 2
    assert {r[2] for r in rows} == {write_scan.PENDING_MODE}
    assert staged_modes.fingerprint(mfr) != before


def test_every_maker_with_modes_of_this_kind_is_on_the_write_list():
    from pinball_decryptor.core import staged_modes
    from pinball_decryptor.plugins import padrules_modes
    for key, info in padrules_modes.MAKERS.items():
        assert staged_modes.MODULES[info["cap"]] == ("..plugins.padrules_modes", key)
