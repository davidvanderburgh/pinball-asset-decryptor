"""PAD-2144: the image sets (themes) on Spike 3. mode64.so swaps the scene files a Spike 3 game opens (its own
fopen/fopen64, as on Spike 2) and keeps the set for the next start by watching drmModePageFlip; spike3_menu grows the
IMAGE SET row and spike3_modes stages scenes.cfg without import slots (none are read on a 64-bit program)."""
import inspect
import os
import re

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import scene_variants as SV
from pinball_decryptor.plugins.stern import spike3_menu as S3Menu
from pinball_decryptor.plugins.stern import spike3_modes as S3M

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
PREBUILT64 = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "prebuilt", "mode64.so")
SCENE = "pokemon_le/auto_loaded/0123456789ab" + "0" * 28 + "/scene.radium"
NAMES = ["Standard", "Night", "Retro"]


def _sets(project):
    from pinball_decryptor.core import staged_changes
    staged_changes.save(project, {SV.STAGED_KEY: {"names": NAMES, "scenes": {SCENE: {"2": {"card": True},
                                                                                     "3": {"card": True}}}}})


def test_the_a64_cfg_has_no_import_slot_lines():
    text = SV.cfg_text(None, MS.SHARED_BASE + 4 * 3, 3, [(SCENE, 2, SV.file_name(SCENE, 2))])
    assert "got\t" not in text
    assert "setting\t0x%08x\t3\n" % (MS.SHARED_BASE + 12) in text
    assert "scene\t" in text


def test_staging_for_a64_reads_no_import_slots(tmp_path, monkeypatch):
    def boom(_elf):
        raise AssertionError("import_slots read on a Spike 3 program")
    monkeypatch.setattr(SV, "import_slots", boom)
    sets = {"names": NAMES, "scenes": {SCENE: {2: {"card": True}}}}
    cfg, files = SV.stage(str(tmp_path), sets, b"", lambda rel: b"R" * 64, str(tmp_path / "w"), live=0x1234,
                          arch="a64")
    assert cfg and len(files) == 1
    text = open(cfg, encoding="ascii").read()
    assert "got\t" not in text and "scene\t%s\t2\t%s" % (SV.tail(SCENE), SV.file_name(SCENE, 2)) in text


def test_image_set_waits_for_its_tick_box(tmp_path):
    from pinball_decryptor.plugins.stern import service_menu as SM
    project = str(tmp_path)
    assert S3Menu.image_row_asked(project) == []
    _sets(project)
    assert S3Menu.image_row_asked(project) == []                        # not until ticked, as on Spike 2
    assert all(w[0] != MS.IMAGE_SET for w in S3Menu.rows_wanted(project))
    SM.save(project, {"on": ["image_set"]})
    assert S3Menu.image_row_asked(project) == NAMES
    (row,) = [w for w in S3Menu.rows_wanted(project) if w[0] == MS.IMAGE_SET]
    assert row[1] == 3 and list(row[2]) == NAMES and row[3] == {"default": 1}


def test_spike3_builds_do_not_leave_image_sets_out():
    assert "image sets" not in S3M.FAMILY_LEFT_OUT
    params = inspect.signature(S3M.plan).parameters
    assert "scene_sets" in params and "image_setting" in params
    assert "image_names" in inspect.signature(S3Menu.plan).parameters


def test_the_engine_hands_the_theme_scenes_over_once():
    from pinball_decryptor.plugins.stern import engine as E
    assert E.spike3_scene_sets() == (None, "")
    E._SPIKE3_RUN.scene_sets = ({"names": NAMES}, "x")
    assert E.spike3_scene_sets() == ({"names": NAMES}, "x")
    assert E.spike3_scene_sets() == (None, "")


def test_user_words_fit():
    for words in (S3Menu._LEFT[MS.IMAGE_SET],):
        assert "—" not in words and "see " not in words.lower()


def _scnv_block(src):
    return src[src.index("IMAGE SETS"):src.index("static void scnv_arm(void)")]


def test_the_64_bit_runtime_swaps_scene_files_on_both_opens():
    src = open(RUNTIME, encoding="utf-8").read()
    block = _scnv_block(src)
    # the fopen64 export is on every build now, and the 64-bit one answers plain fopen too (its libc's own name)
    assert re.search(r"\)\) void \*fopen64\(const char \*path, const char \*mode\)\n\{", block)
    assert re.search(r"#if PM_A64[^#]*\)\) void \*fopen\(const char \*path, const char \*mode\)\n\{", block)
    # Spike 3's mode files sit in /games/pad/padmode (pm_card_open covers open() only, not fopen)
    assert '"/games/pad/padmode/"' in block


def test_the_64_bit_runtime_keeps_the_set_by_watching_page_flips():
    src = open(RUNTIME, encoding="utf-8").read()
    arm = src[src.index("static void scnv_arm(void)"):]
    arm = arm[:arm.index("\n}\n")]
    assert re.search(r'scnv_real_flip = [^;]*hl_slot\("drmModePageFlip", "libdrm.so.2",\s*\(void \*\)scnv_flip\)', arm)
    assert arm.index("#if PM_A64") < arm.index("drmModePageFlip") < arm.index("#else") < arm.index("eglSwapBuffers")


def test_the_pinned_mode64_exports_the_scene_hooks():
    data = open(PREBUILT64, "rb").read()
    assert data[:4] == b"\x7fELF" and data[4] == 2                    # a 64-bit object
    for name in (b"fopen64\x00", b"fopen\x00", b"drmModePageFlip\x00", b"image sets: armed"):
        assert name in data, name
