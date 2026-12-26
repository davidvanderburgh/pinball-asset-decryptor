"""PAD-2516: custom modes on Pedretti's Funhouse 2.0 (versions 1.0 and 1.0.10).

Write puts them inside the game program of the update it builds (tools/pedretti_emu/modes/mkfh2modes.py).  The program
here is a made-up 32-bit ARM one with the parts the builder reads."""

import hashlib
import json
import os
import struct
import tarfile
import types

import pytest

from pinball_decryptor.core import padrules as PR
from pinball_decryptor.plugins import padrules_modes as RM
from tests import synthetic
from tests._runner import run_pipeline_sync

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools", "pedretti_emu", "modes")
EXAMPLES = os.path.join(TOOLS, "examples", "FH2")
PROGRAM = "update/pinball/pinterface"
M = RM.maker("pgm")
MK = M.mk()
DATA, INIT, FIRST = 0x2000, 0x2200, 0x1040
NOP = dict(log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None, progress_cb=lambda *a, **k: None,
           done_cb=lambda *a, **k: None)


def _program(names=b"\0_ZN4game5startEv\0", tail=b""):
    """A 32-bit ARM program: a note, code, then data with the dynamic table and the list of init functions."""
    raw = bytearray(0x4000)
    raw[:20] = b"\x7fELF\x01\x01" + bytes(10) + struct.pack("<HH", 2, 40)
    phoff, shoff = 52, 0x3000
    struct.pack_into("<II", raw, 28, phoff, shoff)
    struct.pack_into("<HHHHH", raw, 42, 32, 4, 40, 4, 3)
    dyn = 0x2100
    tags = [(6, 0x10500), (5, 0x10600), (0x19, 0x10000 + INIT), (0x1b, 8), (0, 0)]
    for i, seg in enumerate(((1, 0, 0x10000, 0x10000, DATA, DATA, 5, 0x1000),
                             (1, DATA, 0x10000 + DATA, 0x10000 + DATA, 0x1000, 0x5000, 6, 0x1000),
                             (2, dyn, 0x10000 + dyn, 0x10000 + dyn, 8 * len(tags), 8 * len(tags), 6, 4),
                             (4, 0x200, 0x10200, 0x10200, 0x20, 0x20, 4, 4))):
        struct.pack_into("<8I", raw, phoff + 32 * i, *seg)
    for i, t in enumerate(tags):
        struct.pack_into("<II", raw, dyn + 8 * i, *t)
    struct.pack_into("<II", raw, INIT, 0x10000 + FIRST, 0x10000 + FIRST + 8)
    raw[0x600:0x600 + len(names)] = names
    strs = b"\0.dynsym\0.dynstr\0.shstrtab\0"
    raw[0x700:0x700 + len(strs)] = strs
    for i, (nm, at, size) in enumerate(((0, 0, 0), (1, 0x500, 0x20), (9, 0x600, len(names)),
                                        (17, 0x700, len(strs)))):
        struct.pack_into("<10I", raw, shoff + 40 * i, nm, 1, 0, 0, at, size, 0, 0, 0, 0)
    checks = b"".join(n.encode() + b"\0" + hashlib.sha256(b).hexdigest().encode() + b"\0"
                      for n, (b, hashed) in synthetic.FH2_ASSETS.items() if hashed)
    raw[0x2400:0x2400 + len(checks)] = checks
    return bytes(raw) + tail


def _sum(raw):
    return hashlib.sha256(raw[0x500:0x520] + raw[0x600:0x600 + struct.unpack_from("<I", raw, 0x3000 + 80 + 20)[0]]
                          ).hexdigest()


@pytest.fixture
def port(monkeypatch):
    """The game's port, made to accept the made-up program."""
    p = dict(MK.load_port("FH2"), code_sha256=[_sum(_program()), _sum(_program(b"\0newer\0"))])
    monkeypatch.setattr(M, "load_port", lambda label: p)
    return p


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PGM_MODES_DIR", str(tmp_path / "home"))
    return tmp_path / "home"


def _code(path, program, mtime=1700000000):
    """An update holding *program* and the made-up clips and pictures."""
    import io
    with tarfile.open(path, "w:gz", format=tarfile.GNU_FORMAT) as tar:
        def add(name, blob, mode):
            i = tarfile.TarInfo(name)
            i.size, i.mode, i.mtime = len(blob), mode, mtime
            tar.addfile(i, io.BytesIO(blob))
        root = tarfile.TarInfo("update")
        root.type, root.mode = tarfile.DIRTYPE, 0o755
        tar.addfile(root)
        for n, (b, _) in synthetic.FH2_ASSETS.items():
            add(n, b, 0o644)
        add(PROGRAM, program, 0o755)


@pytest.fixture
def project(tmp_path, home):
    from pinball_decryptor.core.checksums import generate_checksums
    d = tmp_path / "proj"
    for n, (b, _) in list(synthetic.FH2_ASSETS.items()) + [(PROGRAM, (_program(), 0))]:
        (d / n).parent.mkdir(parents=True, exist_ok=True)
        (d / n).write_bytes(b)
    generate_checksums(str(d))
    _code(tmp_path / "pinball-fh2-10.code", _program())
    return d


def _add_modes():
    import shutil
    folder = M.title_dir("FH2", seed=False)
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(EXAMPLES):
        shutil.copy(os.path.join(EXAMPLES, f), folder)


def _write(project, tmp_path, log=None):
    from pinball_decryptor.plugins.pedretti.manufacturer import PedrettiManufacturer
    out = tmp_path / "pinball-fh2-99.code"
    kw = dict(NOP, log_cb=lambda t, *a: log.append(t)) if log is not None else NOP
    res = run_pipeline_sync(PedrettiManufacturer().make_write_pipeline(
        str(tmp_path / "pinball-fh2-10.code"), str(project), str(out), **kw))
    return res, out


def _made(out):
    with tarfile.open(out) as tar:
        return {m.name: (m, tar.extractfile(m).read()) for m in tar if m.isfile()}


# ------------------------------------------------------------------------------------------------ port and starters


def test_the_port_has_the_games_own_parts():
    p = MK.load_port("FH2")
    assert p["versions"] == ["1.0", "1.0.10"] and len(p["code_sha256"]) == 2
    assert p["switch_ids"]["left_jet"] == 8 and p["switch_ids"]["steps_superdog"] == 37
    assert p["coils"] == ["knocker"] and p["coil_ids"] == {"knocker": 6}
    assert p["lamp_ids"]["shoot_again"] == 6            # bulb 7 of the program: the board counts from 0
    # 1.0.10 has no Magic Mirror inserts of its own, so a mode is not offered them
    assert not {48, 51, 52, 53, 54, 55} & set(p["lamp_ids"].values())
    assert len(p["sound_files"]) == len(p["sounds"]) == 309
    assert all(p["sound_ids"][s] == i for i, s in enumerate(p["sounds"]))
    assert {"start_button", "tilt", "left_flipper", "coin_1"} <= {
        k for k, n in p["switch_ids"].items() if n in p["cabinet_ids"]}
    for k in p["switch_names"].values():
        assert "Tgt" not in k and not k.startswith(("Lt ", "Rt "))


def test_the_starters_pass_the_check_and_are_what_the_builder_writes():
    p = MK.load_port("FH2")
    modes, problems = MK.check_modes(EXAMPLES, p)
    assert len(modes) == 2 and problems == []
    for name, text in MK.examples(p).items():
        with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
            assert f.read().strip() == text.strip()


def test_a_ball_save_and_a_panel_are_offered_here_and_not_on_the_other_game():
    here, other = (set(MK.keys_not_here(MK.load_port(x))) for x in ("FH2", "TOTAN"))
    assert not {"ball_save", "panel"} & here and {"ball_save", "panel"} <= other


def test_the_built_library_is_from_these_sources():
    """A change to the library's source needs tools/pedretti_emu/modes/build_fh2.py run again."""
    with open(os.path.join(TOOLS, "prebuilt", "fh2_sources.json"), encoding="utf-8") as f:
        made_from = json.load(f)
    fh = MK._load("pad_mkfh2modes", os.path.join(TOOLS, "mkfh2modes.py"))
    assert made_from.get("sources", made_from) == fh.source_sums()
    with open(os.path.join(TOOLS, "prebuilt", "fh2_rules.so"), "rb") as f:
        lib = f.read()
    assert lib[:6] == b"\x7fELF\x01\x01" and struct.unpack_from("<H", lib, 18)[0] == 40
    assert b" id %d name " not in lib and b"Flashers" not in lib      # not a trace build


# ------------------------------------------------------------------------------------------------ in the program


def test_the_data_is_laid_out_for_a_32_bit_program():
    p = MK.load_port("FH2")
    small = MK.data(EXAMPLES, p)
    rules = MK.rules()
    big = rules.data_blob(MK.check_modes(EXAMPLES, p)[0], rules.checked_port(p))
    assert b"JET FEVER" in small and len(small) < len(big)
    assert PR.data_blob is not None


def test_the_modes_go_in_and_the_stock_program_is_still_there(port):
    raw = _program()
    blob = MK.data(EXAMPLES, port)
    out = MK.embed(raw, blob, port)
    assert out[-8:] == b"PADRULES" and blob in out
    changed = [i for i in range(len(raw)) if raw[i] != out[i]]
    # only the init function's address and the note's program header (now the stub's) are not the maker's
    assert changed and all(INIT <= i < INIT + 4 or 52 + 96 <= i < 52 + 128 for i in changed)
    kind, at, va, _pa, size, mem, flags, align = struct.unpack_from("<8I", out, 52 + 96)
    assert kind == 1 and flags == 5 and size == mem and at % align == va % align
    assert va >= 0x10000 + DATA + 0x5000                # past the program's own memory
    entry, = struct.unpack_from("<I", out, INIT)
    assert va <= entry & ~1 < va + size
    with pytest.raises(MK.Refused, match="already has custom modes"):
        MK.embed(out, blob, port)


def test_an_unknown_version_is_refused_and_the_newer_one_is_not(port):
    blob = MK.data(EXAMPLES, port)
    MK.embed(_program(b"\0newer\0"), blob, port)
    with pytest.raises(MK.Refused, match="1.0 or 1.0.10"):
        MK.embed(_program(b"\0another\0"), blob, port)
    with pytest.raises(MK.Refused, match="no Funhouse 2.0 game program"):
        MK.embed(b"\x7fELF" + bytes(100), blob, port)


# ------------------------------------------------------------------------------------------------ Write


def test_which_project_is_which_game(project, tmp_path):
    assert M.label_for_extract(str(project)) == "FH2"
    assert not M.label_for_extract(str(tmp_path))


def test_write_puts_the_modes_in_the_updates_program(project, port, tmp_path):
    _add_modes()
    before = (project / PROGRAM).read_bytes()
    res, out = _write(project, tmp_path)
    assert res.success and "Custom modes: 2" in res.summary, res.summary
    files = _made(out)
    assert set(files) == {PROGRAM}                      # nothing else was changed
    m, prog = files[PROGRAM]
    assert m.mode == 0o755 and prog.endswith(b"PADRULES") and b"SUPERDOG RUSH" in prog
    assert (project / PROGRAM).read_bytes() == before


def test_a_changed_picture_and_the_modes_go_together(project, port, tmp_path):
    from pinball_decryptor.plugins.pedretti import assetcheck
    _add_modes()
    pic = "update/pinball/assets/fh2/pictures/rudy.png"
    (project / pic).write_bytes(b"\x89PNG-new-rudy")
    res, out = _write(project, tmp_path)
    assert res.success, res.summary
    files = _made(out)
    prog = files[PROGRAM][1]
    assert files[pic][1] == b"\x89PNG-new-rudy" and prog.endswith(b"PADRULES")
    assert assetcheck.checked(prog, hashlib.sha256(b"\x89PNG-new-rudy").hexdigest()) == 1


def test_the_newer_patch_beside_it_gets_the_modes(project, port, tmp_path):
    _add_modes()
    _code(tmp_path / "pinball-fh2-1010_1.code", _program(b"\0newer\0"), 1800000000)
    res, out = _write(project, tmp_path)
    assert res.success and "pinball-fh2-1010_1.code" in res.summary, res.summary
    prog = _made(out)[PROGRAM][1]
    assert prog.endswith(b"PADRULES") and b"newer" in prog


def test_write_says_why_a_refusal_wrote_nothing(project, port, tmp_path):
    _add_modes()
    port["code_sha256"] = ["0" * 64]
    res, out = _write(project, tmp_path)
    assert not res.success and "1.0 or 1.0.10" in res.summary and "Nothing was written" in res.summary
    assert not out.exists()


def test_write_with_no_modes_and_nothing_changed_still_says_so(project, port, tmp_path):
    res, _out = _write(project, tmp_path)
    assert not res.success and "Nothing has been changed" in res.summary


# ------------------------------------------------------------------------------------------------ the tab


def test_the_button_checks_this_games_program_and_try_it_says_why_not(project, port, monkeypatch):
    from pinball_decryptor.webui import modes_proc
    shown = []
    monkeypatch.setattr(M, "check", lambda label: ([1], []))
    tab = types.SimpleNamespace(
        _pgm_need=lambda: "FH2", project=lambda: str(project), log=lambda *a: None, _pgm_build_state=lambda: {},
        _pgm_publish=lambda **k: None, window=types.SimpleNamespace(select_tab=shown.append))
    modes_proc.PgModesMixin.pgm_build(tab)
    assert shown == ["write"] and tab._pgm_build["ok"]
    with pytest.raises(ValueError, match="can't run Funhouse 2.0"):
        modes_proc.PgModesMixin.pgm_try(tab)


@pytest.mark.parametrize("key,label", [("pgm", "FH2"), ("cgm", "PF102"), ("cgm", "PF104"),
                                       ("s1m", "transformers_pin-1_0_18")])
def test_a_game_with_no_settings_page_says_so_and_still_takes_the_values(key, label):
    from pinball_decryptor.core import machine_page, padrules
    from pinball_decryptor.plugins import title_store
    port = title_store.store(key).load_port(label)
    assert port["no_page"] is True
    assert not machine_page.has_page(title_store.engine(key, label))
    title = {"handicap": "1 0 0 -2", "difficulty": "medium", "coop": "on", "idle_pause": "on"}
    assert padrules.page_table([], port, title)[0] == 0
