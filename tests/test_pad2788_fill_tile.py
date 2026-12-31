"""A boot menu picture that covers its whole tile (PAD-2788): the file's name carries the
choice, every card maker passes it on, and the tab asks for it, reads it back and previews it.
"""
import importlib
import json
import os
import sys

import pytest

from pinball_decryptor.core import audio
from pinball_decryptor.webui import multiboot_core as mt
from tests.test_multiboot_tab import _form
from tests.test_webui_multiboot import (_add, _no_tools, _raw, _st)      # noqa: F401
from tests.webui_harness import web_app

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
sys.path.insert(0, os.path.join(TOOLS, "spike2_emu"))
import selectmedia as sm                                                 # noqa: E402

Image = pytest.importorskip("PIL.Image")
needs_ffmpeg = pytest.mark.skipif(not audio.find_ffmpeg(), reason="needs ffmpeg")


def _pic(path, size=(400, 200), edge=255):
    im = Image.new("RGBA", size, (200, 40, 60, edge))
    im.paste((250, 220, 40, 255), (size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4))
    im.save(path)
    return str(path)


# ------------------------------------------------------------ the picture tool
@pytest.mark.parametrize("n,w", [(1, 1240), (2, 602), (3, 389), (4, 283), (5, 389), (9, 389)])
def test_a_tile_and_its_clip(n, w):
    assert sm.tile_size_for(n) == (w, 460)
    cw, ch = sm.full_gif_size(n)
    # the tile's shape, even sides, and never more pixels than any other clip
    assert cw % 2 == ch % 2 == 0 and cw * ch <= sm.GIF_MAX_W * sm.GIF_MAX_H
    assert abs(cw / ch - w / 460) < 0.02
    assert mt.tile_ratio(n) == "%d / 460" % w
    # a still has the tile's size on a 1920x1080 screen, so no menu has to enlarge it
    fw, fh = sm.full_still_size(n)
    assert fh == 647 and abs(fw / fh - w / 460) < 0.01


def _prepare(out, art, *fill):
    argv = ["prepare", "--primary", "a.raw", "--extra", "b.raw", "--out", str(out), "--visual-only",
            "--art", "0=" + art, "--art", "1=" + art, "--anim", "none"]
    for i in fill:
        argv += ["--fill", str(i)]
    assert sm.main(argv) == 0
    with open(out / "media.json") as f:
        return [im["art"] for im in json.load(f)["images"]]


@needs_ffmpeg
def test_fill_names_the_file_and_sweeps_the_other(tmp_path):
    art = _pic(tmp_path / "p.png")
    out = tmp_path / "set"
    assert _prepare(out, art, 1) == ["art0.png", "art1-full.png"]
    assert Image.open(out / "art1-full.png").size == sm.full_still_size(2)
    assert Image.open(out / "art0.png").size != sm.full_still_size(2)
    assert _prepare(out, art) == ["art0.png", "art1.png"]
    assert not (out / "art1-full.png").exists()
    assert _prepare(out, art, 0, 1) == ["art0-full.png", "art1-full.png"]
    assert not (out / "art0.png").exists() and not (out / "art1.png").exists()


@needs_ffmpeg
def test_a_logo_is_kept_whole_and_a_picture_is_cropped(tmp_path):
    out = tmp_path / "set"
    _prepare(out, _pic(tmp_path / "logo.png", edge=0), 0)
    im = Image.open(out / "art0-full.png").convert("RGBA")
    box = im.getchannel("A").getbbox()
    assert box[0] > 0 and box[2] < im.width and box[3] < im.height * 0.6    # whole, above the name
    _prepare(out, _pic(tmp_path / "photo.png"), 0)
    im = Image.open(out / "art0-full.png").convert("RGBA")
    assert im.getchannel("A").getextrema() == (255, 255)                    # edge to edge


def test_a_filled_clip_is_measured_by_its_area():
    info = {"w": 282, "h": 460, "frames": 10, "duration_ms": 1000, "seconds": 1.0, "bytes": 1000, "min_delay_ms": 100}
    assert sm.gif_fits(info) is not None and "288" in sm.gif_fits(info)
    assert sm.gif_fits(dict(info, w=600), full=True) is not None


# ------------------------------------------------------------ the card makers
@pytest.mark.parametrize("folder,mod", [
    ("bof_emu", "mkbofmulti"), ("dp_emu", "mkdpmulti"), ("jjp_emu", "mkjjpmulti"),
    ("spike3_emu", "mks3multi"), ("spooky_emu", "mkspkmulti"),
    ("ap_emu", "mkapmulti"), ("pbio_emu", "mkpbmulti")])
def test_every_maker_passes_fill_on(folder, mod, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(TOOLS, folder))
    maker = importlib.import_module(mod)
    seen = []
    monkeypatch.setattr(sm, "main", lambda argv: seen.append(argv) or 0)
    a, b = _raw(tmp_path, "a.raw"), _raw(tmp_path, "b.raw")
    argv = ["media", "--primary", a, "--extra", b, "--out", str(tmp_path / "set"),
            "--art", "0=none", "--art", "1=none", "--fill", "1"]
    assert not maker.main(argv)
    assert seen[0][seen[0].index("--fill") + 1] == "1" and seen[0].count("--fill") == 1
    maker.main(argv[:-2])
    assert "--fill" not in seen[1]


# ------------------------------------------------------------ the tab's form
def test_the_form_asks_for_it_and_names_the_files(tmp_path):
    form = _form(tmp_path, 3)
    pic = _pic(tmp_path / "p.png")
    for r in form.images:
        r.art, r.anim = pic, "none"
    assert "--fill" not in mt.prepare_args(form, "/m")
    form.images[2].full = True
    args = mt.prepare_args(form, "/m")
    assert args[args.index("--fill") + 1] == "2"
    assert [n[0] for n in mt.card_media_names(form)] == ["art0.png", "art1.png", "art2-full.png"]
    assert mt.cell_media(form.images[2]).endswith(", whole tile")
    # nothing to fill it with: the tick says nothing
    form.images[2].art = "none"
    assert not mt.row_fills(form.images[2]) and "--fill" not in mt.prepare_args(form, "/m")


def test_the_layer_over_the_clips_only_when_a_filled_tile_plays_one(tmp_path):
    form = _form(tmp_path, 2)
    for r in form.images:
        r.art, r.anim = "none", "auto"
    assert mt.form_over(form, "/p", "fp", 1) is None
    form.images[0].full = True
    over = mt.form_over(form, "/p", "fp", 1)
    assert os.path.normpath(over) == os.path.normpath("/p/over_fp_1.pam")
    args = mt.preview_snapshot_args("/cs", "/c", "/m", "/f.ppm", 1, 0, over=over)
    assert os.path.normpath(args[args.index("--over-out") + 1]) == os.path.normpath(over)
    assert "--over-out" not in mt.preview_snapshot_args("/cs", "/c", "/m", "/f.ppm", 1, 0)


def test_a_menu_program_without_the_layer_still_draws(tmp_path):
    line = mt.snapshot_commands("/cs", "/c", "/m", "/f.ppm", 1, 0, cwd="/r", over="/o.pam")[0][1][-1]
    yes, no = line.split("; else ")
    assert line.startswith("if grep -q -e --over-out /cs; then ") and "--over-out /o.pam" in yes
    assert "--snapshot /f.ppm" in no and "--over-out" not in no
    assert "over-out" not in mt.snapshot_commands("/cs", "/c", "/m", "/f.ppm", 1, 0, cwd="/r")[0][1][-1]


@pytest.mark.parametrize("script,binary", [
    ("spike3_emu/ensures3select.sh", "s3preview"), ("dp_emu/ensuredpselect.sh", "dpselect"),
    ("bof_emu/ensurebofselect.sh", "bofselect"), ("spooky_emu/ensurespkselect.sh", "spkselect"),
    ("ap_emu/ensureapselect.sh", "dpselect"), ("pbio_emu/ensurepbselect.sh", "dpselect")])
def test_the_preview_replaces_a_menu_from_before_it(script, binary):
    with open(os.path.join(TOOLS, script), encoding="utf-8") as f:
        text = f.read()
    assert 'grep -q -e --over-out "$SEL/%s" || stale=1' % binary in text
    assert '[ "$PREVIEW" = 1 ] && ok' not in text


def test_a_card_says_which_pictures_fill():
    info = {"images": [{"index": i, "title": "T%d" % i, "art": art, "anim": anim, "source": "s%d.raw" % i}
                       for i, (art, anim) in enumerate([("art0.png", ""), ("art1-full.png", ""),
                                                        ("", "anim2-full.gif")])]}
    rows, _w = mt.rows_from_inspect(info)
    assert [r.full for r in rows] == [False, True, True]


# ------------------------------------------------------------ the page
def test_the_tick_in_the_editor(tmp_path):
    pic = _pic(tmp_path / "p.png")
    with web_app(tmp_path, mfr="stern") as w:
        for name in ("a_pro-1_59_0.Release.8G.sdcard.raw", "b_pro-1_59_0.Other.8G.sdcard.raw"):
            _add(w, _raw(tmp_path, name))
        panel = w.window._multiboot_panel
        panel._rows[0].art, panel._rows[0].anim = pic, "none"
        w.call("multiboot.edit", 0)
        s = _st(w)
        assert s["ed"]["fill"]["label"] == mt.FULL_LABEL and s["ed_full"] is False
        assert s["ed"]["card"]["fill"] == ""
        w.call("ui.set", "multiboot", "ed_full", True)
        s = _st(w)
        assert s["ed"]["card"]["fill"] == "cover" and s["ed"]["card"]["ratio"] == "602 / 460"
        w.call("multiboot.edit_cancel")
        assert panel._rows[0].full is False
        w.call("multiboot.edit", 0)
        w.call("ui.set", "multiboot", "ed_full", True)
        w.call("multiboot.edit_ok")
        assert panel._rows[0].full is True and _st(w)["rows"][0]["media"].endswith(", whole tile")
        # text only has no picture to stretch
        w.call("multiboot.edit", 0)
        w.call("ui.set", "multiboot", "ed_media", "none")
        assert not _st(w)["ed"]["fill"]


def test_the_page_can_show_the_see_through_layer(tmp_path):
    """Pillow has no reader for the kind of file the menu program draws it as."""
    from pinball_decryptor.webui import multiboot_panel as mbp
    pam = tmp_path / "over.pam"
    pam.write_bytes(b"P7\nWIDTH 2\nHEIGHT 1\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n"
                    + bytes([255, 0, 0, 255, 0, 0, 0, 0]))
    png, w, h = mbp._png_of(str(pam))
    im = Image.open(png)
    assert (w, h, im.mode) == (2, 1, "RGBA")
    assert im.getpixel((0, 0)) == (255, 0, 0, 255) and im.getpixel((1, 0))[3] == 0
    pam.write_bytes(b"P7\nnot one")
    with pytest.raises(ValueError):
        mbp._png_of(str(pam))
