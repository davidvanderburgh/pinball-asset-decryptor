"""PAD-1676: video modes on Chicago Gaming's remakes - the dots renderer, the app's dots preview and the CGC build.

The emulator proof (Night Harbour in dots style inside Medieval Madness 3.0, a win and a loss) is
scripts/proof_pad1676_rig.py; docs/plans/pad1676_cgc_video_modes.md has its results.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor.core.video_mode import compiler, document, dots as DT, harness  # noqa: E402
from pinball_decryptor.plugins.cgc import mods as M, video_modes as VM  # noqa: E402

EXAMPLE = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "examples", "night_harbour.json")
LAUNCH_SH = ("#!/bin/bash\nHOME_PATH=/home/debian/emumm/\ncd $HOME_PATH\nBIN_NAME=./emumm\n$HOME_PATH/gpio.sh\n"
             "$HOME_PATH/spi.sh\nexport LD_LIBRARY_PATH=./lib:$LD_LIBRARY_PATH\necho IN STARTUP SCRIPT\n"
             "nice -n -20 $BIN_NAME &\n#sleep 10\n")


def _img(w, h, fill):
    from PIL import Image
    return Image.new("RGBA", (w, h), fill)


# ---- the dots picture set (core/video_mode/dots.py) -------------------------------------------------------------

def test_a_picture_at_one_eighth_is_the_mean_of_its_premultiplied_blocks():
    from PIL import Image
    im = Image.new("RGBA", (16, 8), (0, 0, 0, 0))
    for x in range(8):
        for y in range(8):
            im.putpixel((x, y), (255, 0, 0, 255))              # the left block: opaque red
    for x in range(8, 16):
        for y in range(4):
            im.putpixel((x, y), (0, 0, 255, 128))              # the right block: half of it half-clear blue
    w, h, px = DT.eighth(im)
    assert (w, h) == (2, 1)
    assert px[:4] == bytes((255, 0, 0, 255))
    blue = (255 * 128 + 127) // 255                             # premultiplied, then half the block
    assert px[4:] == bytes((0, 0, (blue * 32 + 32) // 64, (128 * 32 + 32) // 64))


def test_a_picture_not_a_multiple_of_eight_rounds_up_with_clear_edges():
    w, h, px = DT.eighth(_img(9, 17, (10, 20, 30, 255)))
    assert (w, h) == (2, 3) and len(px) == w * h * 4
    assert px[3] == 255 and px[7] == (8 * 255 + 32) // 64      # the second column holds 1 of 8 columns


def test_the_set_round_trips_and_leaves_font_sheets_out():
    pics = [("a0", _img(8, 8, (255, 255, 255, 255))), ("a3", _img(24, 16, (0, 255, 0, 255))),
            ("a%d" % DT.FONT_ATLAS_BASE, _img(64, 64, (255, 255, 255, 255)))]
    pset = DT.picture_set(pics)
    assert [p[0] for p in pset] == [0, 3]
    back = DT.read_set(DT.set_blob(pset))
    assert back == pset
    assert DT.set_bytes(pset) == 1 * 1 * 4 + 3 * 2 * 4


def test_bands_are_kept_on_the_stage():
    assert DT.band_top({}) == DT.BAND_TOP_DEFAULT
    assert DT.band_top({"stage": {"height": 768, "dots": {"band_top": 900}}}) == 768 - DT.BAND_H
    doc = {"phases": [{"id": "a", "dots_band_top": 500}, {"id": "b"}, {"id": "c", "dots_band_top": 12.4}]}
    assert DT.phase_bands(doc, ["a", "b", "c"]) == [(0, 428), (2, 12)]


def test_the_worked_example_gives_each_phase_its_own_band():
    doc = document.load(EXAMPLE)
    comp = compiler.compile_doc(doc, os.path.dirname(EXAMPLE))
    assert DT.band_top(doc) == 300
    assert DT.phase_bands(doc, comp.names["phases"]) == [(0, 428), (1, 200), (2, 400)]


# ---- the renderer: native and the app's WebAssembly -------------------------------------------------------------

def _example_set(tmp):
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    md = os.path.dirname(EXAMPLE)
    doc = document.load(EXAMPLE)
    comp = compiler.compile_doc(doc, md)
    assert comp.ok, comp.problems
    blob = DT.set_blob(DT.picture_set(VMB.pictures(md, doc, comp, {})))
    paths = {"pack": os.path.join(tmp, "m.pack"), "set": os.path.join(tmp, "dots.set")}
    with open(paths["pack"], "wb") as f:
        f.write(comp.pack)
    with open(paths["set"], "wb") as f:
        f.write(blob)
    bands = []
    for i, top in DT.phase_bands(doc, comp.names["phases"]):
        bands += ["--band-phase", "%d:%d" % (i, top)]
    return paths, ["--band", str(DT.band_top(doc))] + bands


STEPS = [30, 200, 600, 1000, 1500, 2000, 2600, 3000]


def _dots_lines(runner, paths, band_args, tmp):
    r = subprocess.run(runner + [paths["pack"], "--bot", "--quiet", "--dots", paths["set"], "--dots-at",
                                 ",".join(map(str, STEPS)), "--dots-out", os.path.join(tmp, "d")] + band_args,
                       capture_output=True, text=True, check=True)
    return r.stdout.splitlines()


def test_the_app_and_the_machine_draw_the_same_dots():
    native = harness.native_runner(os.path.join(tempfile.gettempdir(), "pad_vmrun_tests"))
    wasm = harness.wasm_runner()
    if not native or not wasm:
        pytest.skip("needs a C compiler and Node")
    with tempfile.TemporaryDirectory() as tmp:
        paths, band = _example_set(tmp)
        a = [x for x in _dots_lines(native, paths, band, tmp) if x.startswith(("DOTS", "END"))]
        b = [x for x in _dots_lines(wasm, paths, band, tmp) if x.startswith(("DOTS", "END"))]
        assert len([x for x in a if x.startswith("DOTS")]) == len(STEPS)
        assert a == b
        with open(os.path.join(tmp, "d_%d.rgb" % STEPS[3]), "rb") as f:
            px = f.read()
        assert len(px) == 128 * 32 * 3 and len(set(px)) > 8          # a picture, not a blank panel


def test_words_are_runs_drawn_in_the_dot_font_and_the_hash_is_unchanged():
    native = harness.native_runner(os.path.join(tempfile.gettempdir(), "pad_vmrun_tests"))
    if not native:
        pytest.skip("needs a C compiler")
    with tempfile.TemporaryDirectory() as tmp:
        paths, band = _example_set(tmp)
        out = _dots_lines(native, paths, band, tmp)
        words = [x.split(None, 5) for x in out if x.startswith("W ")]
        assert any(w[5].strip() for w in words)
        plain = subprocess.run(native + [paths["pack"], "--bot", "--quiet"], capture_output=True, text=True,
                               check=True).stdout
        assert [x for x in out if x.startswith("END")] == [x for x in plain.splitlines() if x.startswith("END")]


def test_the_dots_preview_tables_come_from_the_generator():
    sys.path.insert(0, os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine"))
    import gen_dots
    with open(os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine", "vm_dots_tables.h"),
              encoding="ascii") as f:
        assert f.read() == gen_dots.text()


# ---- the CGC build ------------------------------------------------------------------------------------------------

def _project(tmp, rom="mm_10.rom", modes=True):
    os.makedirs(os.path.join(tmp, "appdata", "rom"))
    open(os.path.join(tmp, "appdata", "rom", rom), "wb").close()
    with open(os.path.join(tmp, "launch.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write(LAUNCH_SH)
    if modes:                                                     # the worked example with its placeholder art
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import vm_demo_art
        md = os.path.join(tmp, "modes", "night_harbour")
        os.makedirs(md)
        vm_demo_art.make_mode(md)
    return tmp


def test_launch_sh_preloads_the_library_before_the_program_and_puts_it_back_out():
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp, modes=False)
        assert VM.set_launch(tmp, True)
        assert not VM.set_launch(tmp, True)                          # once
        with open(os.path.join(tmp, "launch.sh"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        i = next(k for k, ln in enumerate(lines) if "PAD: video modes" in ln)
        assert lines[i + 1].startswith("nice -n -20 $BIN_NAME") and "LD_PRELOAD" in lines[i]
        assert VM.set_launch(tmp, False)
        with open(os.path.join(tmp, "launch.sh"), encoding="utf-8") as f:
            assert f.read() == LAUNCH_SH


def test_the_write_builds_the_video_mode_into_pad_mods_and_clears_it_when_gone():
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp)
        assert VM.refresh(tmp) == "night_harbour"
        gen = os.path.join(tmp, *VM.GEN_DIR.split("/"))
        with open(os.path.join(gen, "include", "vmc_data.h"), encoding="utf-8") as f:
            data = f.read()
        for want in ("VMC_RAM_SCORE 0x16A0", "VMC_RAM_LIT 0x02CB", "VMC_HOLD_SW 36", "VMC_BAND_TOP 300",
                     "VMC_PHASE_BANDS { { 0, 428 }, { 1, 200 }, { 2, 400 } }", 'VMC_PROGRAM "emumm"',
                     "VMC_NPAYS"):
            assert want in data
        plan = M.mod_sources(tmp)
        assert list(plan) == [VM.LIB]                                 # include/ is #included, never built alone
        assert [os.path.basename(s) for s in plan[VM.LIB]] == ["pad_video_modes.c"]
        with open(os.path.join(tmp, "launch.sh"), encoding="utf-8") as f:
            assert "pad_video_modes.so" in f.read()
        shutil.rmtree(os.path.join(tmp, "modes"))
        assert VM.refresh(tmp) == ""
        assert not os.path.exists(gen)
        with open(os.path.join(tmp, "launch.sh"), encoding="utf-8") as f:
            assert f.read() == LAUNCH_SH


def test_a_remake_pad_has_not_mapped_is_refused_by_name():
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp, rom="afm_113b.bin")
        with pytest.raises(VM.CGCVideoModeError, match="Medieval Madness"):
            VM.refresh(tmp)


def test_the_card_pays_with_the_app_players_own_calculator():
    """PAD-1668's pays table goes in the library as the words vm_pays.h reads, so the remake pays what the player shows."""
    from pinball_decryptor.core.video_mode import pays as PAYS
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp)
        VM.refresh(tmp)
        gen = os.path.join(tmp, *VM.GEN_DIR.split("/"))
        words = PAYS.compile_pays(document.load(os.path.join(tmp, "modes", "night_harbour", "video_mode.json"))).words
        with open(os.path.join(gen, "include", "vmc_data.h"), encoding="utf-8") as f:
            data = f.read()
        assert "#define VMC_NPAYS %d" % len(words) in data and len(words) > 10
        assert "{ %s }" % ", ".join(str(w) for w in words) in data
        assert os.path.isfile(os.path.join(gen, "include", "vm_pays.h"))
        with open(os.path.join(gen, "pad_video_modes.c"), encoding="utf-8") as f:
            assert '#include "include/vm_pays.h"' in f.read()


def test_the_modes_folder_and_the_sources_never_go_on_the_card():
    from pinball_decryptor.plugins.cgc import pipeline as P
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp)
        VM.refresh(tmp)
        changed, _ = P._diff_assets(tmp, {}, log=lambda *a, **k: None)
        rels = {k.replace("\\", "/") for k in changed}
        assert "launch.sh" in rels
        assert not any(r.startswith(("modes/", "pad_mods/")) for r in rels)


@pytest.mark.skipif(not shutil.which("arm-linux-gnueabihf-gcc"), reason="needs the ARM cross compiler")
def test_the_runtime_compiles_for_the_machine():
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp)
        VM.refresh(tmp)
        gen = os.path.join(tmp, *VM.GEN_DIR.split("/"))
        flags = [f for f in M.CFLAGS if f not in ("-shared",)]
        r = subprocess.run([M.CROSS_CC, *flags, "-Wall", "-Werror=implicit-function-declaration", "-fsyntax-only",
                            "-I", gen, os.path.join(gen, "pad_video_modes.c")], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-2000:]
