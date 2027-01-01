"""PAD-2510: Tales of the Arabian Nights (Pedretti) in the emulator, and its video modes.

The rig's own files are checked against what they were built from.  The program is the made-up one of
test_pad2384_totan_modes.py; the real game is proven on the rig."""

import hashlib
import json
import os
import struct
import types
import zipfile

import pytest

from pinball_decryptor.plugins import padrules_modes as RM
from pinball_decryptor.plugins.pedretti import video_modes as VM
from tests.test_pad2384_totan_modes import _add_modes, _pp, _write, port, project  # noqa: F401 (fixtures)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "pedretti_emu")
MK = RM.maker("pgm").mk()


def _sum(path, text=False):
    with open(path, "rb") as f:
        raw = f.read()
    return hashlib.sha256(raw.replace(b"\r\n", b"\n") if text else raw).hexdigest()


def _add_video(project, *slugs):
    from pinball_decryptor.core.video_mode import starters
    for slug in slugs:
        d = project / "modes" / slug
        d.mkdir(parents=True)
        starters.copy_into("star-hopper", str(d), slug, slug.upper())


# ---------------------------------------------------------------------------- the rig's files
def test_the_rigs_built_files_are_from_these_sources():
    """A change to totan_shim.c, or to the game's clock padspeed.c, needs tools/pedretti_emu/build_rig.py run again."""
    with open(os.path.join(RIG, "prebuilt", "sources.json"), encoding="utf-8") as f:
        want = json.load(f)
    assert _sum(os.path.join(RIG, "totan_shim.c"), text=True) == want.pop("totan_shim.c")
    assert _sum(os.path.join(ROOT, "tools", "replay", "padspeed.c"), text=True) == want.pop("padspeed.c")
    for name, digest in want.items():
        assert _sum(os.path.join(RIG, "prebuilt", *name.split("/"))) == digest, name


def test_only_an_arabian_nights_update_goes_in_the_rig(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("totan_rig", os.path.join(RIG, "totan.py"))
    rig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rig)
    good, bad = tmp_path / "a.zip", tmp_path / "b.zip"
    with zipfile.ZipFile(good, "w") as z:
        for n in rig.NEEDS:
            z.writestr("update/" + n, b"x")
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("update/pinterface", b"x")
    assert set(rig.members(str(good))) == set(rig.NEEDS)
    with pytest.raises(rig.Refused):
        rig.members(str(bad))


# ---------------------------------------------------------------------------- the video mode's data
def _compiled(**kw):
    m = {"slug": "star-hopper", "title": "Star Hopper", "pack": b"P" * 21, "set": b"S" * 33, "pictures": 1,
         "pays": types.SimpleNamespace(words=[7, 8, 9]), "band_top": 0, "bands": [(0, 32)]}
    return dict(m, **kw)


def test_the_video_block_says_where_each_part_is():
    b = VM.block(_compiled())
    mark, size, _top, bands, pays, pack, pics, _spare, slug, title = VM.HEAD.unpack_from(b)
    assert (mark, size) == (b"PVM1", len(b)) and (bands, pays, pack, pics) == (1, 3, 21, 33)
    assert slug.rstrip(b"\0") == b"star-hopper" and title.rstrip(b"\0") == b"Star Hopper"
    at = VM.HEAD.size
    assert struct.unpack_from("<2i", b, at) == (0, 32)
    assert struct.unpack_from("<3i", b, at + 16) == (7, 8, 9)
    assert b[at + 32:at + 53] == b"P" * 21 and b[at + 64:at + 97] == b"S" * 33 and len(b) % 16 == 0


def test_custom_modes_alone_are_the_same_data_as_before(port):  # noqa: F811
    ex = os.path.join(RIG, "modes", "examples", "TOTAN")
    alone, video = MK.data(ex, port), VM.block(_compiled())
    assert alone == MK._rules_data(ex, port) and alone[:4] != b"PRV1"
    both = MK.data(ex, port, video)
    mark, rules, size, _ = MK.BOTH.unpack_from(both)
    assert (mark, rules, size) == (b"PRV1", len(alone), len(video))
    assert both[16:16 + rules] == alone and both.endswith(video)
    only = MK.data("", port, video)
    assert MK.BOTH.unpack_from(only)[1] == 0 and only[16:] == video


def test_the_buttons_and_the_hold_are_the_games_own_numbers():
    ids = MK.load_port("TOTAN")["switch_ids"]
    linear = {k: (n // 10 - 1) * 8 + n % 10 + 8 for k, n in ids.items()}
    assert linear["bazaar_eject"] == MK.VIDEO["hold"]
    text = MK.video_title_h()
    assert "#define VMC_ACTION_LINEAR 11\n" in text and "#define VMC_DMD_Y -3\n" in text   # Start; the panel's top


# ---------------------------------------------------------------------------- Write
def test_a_video_mode_alone_is_a_change_and_goes_in(port, project, tmp_path):  # noqa: F811
    _add_video(project, "star-hopper")
    (ok, msg), out = _write(project, tmp_path)
    assert ok, msg
    pp = _pp(out)
    raw_len, _lib, _n, at, size, mark = MK.TAIL.unpack(pp[-MK.TAIL.size:])
    assert mark == MK.MARK and pp[at:at + 4] == b"PRV1" and b"PVM1" in pp[at:at + size]
    assert (project / "update" / "pp").stat().st_size == raw_len          # the project's own program has none of it
    assert MK.BOTH.unpack_from(pp, at)[1] == 0


def test_a_video_mode_goes_in_beside_custom_modes(port, project, tmp_path):  # noqa: F811
    _add_modes()
    _add_video(project, "star-hopper")
    (ok, msg), out = _write(project, tmp_path)
    assert ok, msg
    pp = _pp(out)
    at = MK.TAIL.unpack(pp[-MK.TAIL.size:])[3]
    assert MK.BOTH.unpack_from(pp, at)[1] > 0


def test_two_video_modes_say_which_one_goes_in(project):  # noqa: F811
    _add_video(project, "aa-one", "bb-two")
    said = []
    slug, data = VM.pack(str(project), MK, lambda s, *a: said.append(s))
    assert slug == "aa-one" and data[:4] == VM.MARK
    assert any("aa-one is in, bb-two left out" in s for s in said)


def test_a_broken_video_mode_stops_the_write(port, project, tmp_path):  # noqa: F811
    d = project / "modes" / "bad"
    d.mkdir(parents=True)
    (d / "video_mode.json").write_text("{")
    (ok, _msg), out = _write(project, tmp_path)
    assert not ok and not out.exists()


# ---------------------------------------------------------------------------- the tab
def test_the_note_names_the_game_that_cannot():
    from pinball_decryptor.webui.tabs import vmodes
    note = next(v.PEDRETTI_NOTE for v in vars(vmodes).values() if hasattr(v, "PEDRETTI_NOTE"))
    assert "Bazaar eject" in note and "Funhouse 2.0" in note


def test_the_tab_saves_through_its_own_scripts_not_cgcs():
    """PAD-2523: its rig is in the shared container; starting from the last boot is Chicago Gaming's alone."""
    from pinball_decryptor.webui.box_saves import BoxSavesMixin
    from pinball_decryptor.webui.tabs.emulate_cgc import EmulateCGCTab
    from pinball_decryptor.webui.tabs.emulate_pedretti import EmulatePedrettiTab
    assert issubclass(EmulatePedrettiTab, BoxSavesMixin) and EmulatePedrettiTab.SLOTS_LOAD == "boxload.sh"
    assert EmulateCGCTab.WARM_START and not EmulatePedrettiTab.WARM_START


def test_a_video_mode_with_no_custom_modes_has_no_colours_to_read():
    """PAD-2513: the insert colours come with the custom modes' data, and an update may hold a video mode alone: reading
    them then crashed the game at power-up."""
    with open(os.path.join(ROOT, "pinball_decryptor", "plugins", "cgc", "padrules_z5.c"), encoding="utf-8") as f:
        src = f.read()
    start = src.split("static void cgr_init(void)", 1)[1]
    # the tick, which reads them, only runs once cgr_ready is set
    assert "cgr_recolour" not in start and "CGR_DATA" not in start
    assert 0 < start.index("if (!cgr_data) return;") < start.index("cgr_ready = 1;")
    assert "cgr_recolour();" in src.split("static void cgr_tick(void)", 1)[1].split("\n}", 1)[0]
