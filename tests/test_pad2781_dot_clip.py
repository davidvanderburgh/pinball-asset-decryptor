"""PAD-2781: any clip as an animation of a dot-matrix display (Stern Spike 1 and S.A.M.).

The pictures between two flagged ones make one animation; a stretch of a clip becomes exactly that many pictures, in the
display's own shades, at the pace the game shows them; Write says where they went; one Undo takes them all back.
"""
import base64
import json
import os
import struct
import subprocess
import sys
import types

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import synthetic                                                                                     # noqa: E402
from pinball_decryptor.core import clip_cut, dot_clip, video                                         # noqa: E402
from pinball_decryptor.core.extract_source import write_extract_source                               # noqa: E402
from pinball_decryptor.plugins.pinmame_classic import sam_anim                                       # noqa: E402
from pinball_decryptor.plugins.stern import dot_anims, sam_anim_assets, spike1                       # noqa: E402
from pinball_decryptor.plugins.stern import spike1_images as si                                      # noqa: E402
from pinball_decryptor.plugins.stern.formats import spike1_linux_partitions                          # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")
RUN = ["images/pictures/img0002.png"] + ["animations/img%04d.png" % n for n in (3, 4, 5, 6)]


# ------------------------------------------------------------------ which pictures
def _art(*pics):
    """A picture table of ``(width, height, flags)``."""
    recs = [types.SimpleNamespace(number=i, width=w, height=h, flags=f, fmt=0, offset=0) for i, (w, h, f) in enumerate(pics)]
    return types.SimpleNamespace(records=recs)


def test_an_animation_ends_at_the_flag_and_where_the_size_changes(monkeypatch):
    monkeypatch.setattr(sam_anim, "bases", lambda art: {})
    a, end = (128, 32, 0), (128, 32, 2)
    assert dot_anims.runs(_art(a, a, a, end, a, a, end)) == [[0, 1, 2, 3], [4, 5, 6]]
    # another size starts another animation; one that never reaches the flag is no animation unless it has changes in it
    assert dot_anims.runs(_art(a, a, a, (64, 32, 0), (64, 32, 0), (64, 32, 2))) == [[3, 4, 5]]
    monkeypatch.setattr(sam_anim, "bases", lambda art: {1: 0})
    assert dot_anims.runs(_art(a, a, a, (64, 32, 2))) == [[0, 1, 2]]
    # letters of a font belong to none
    assert dot_anims.runs(_art(a, a, a, a, end), glyphs=[1]) == [[2, 3, 4]]


def _program(*code):
    """ARM words at address 0x1000; ``("bl", address)`` is a call."""
    out = []
    for i, c in enumerate(code):
        out.append(0xEB000000 | (((c[1] - 0x1000) // 4 - i - 2) & 0xFFFFFF) if isinstance(c, tuple) else c)
    return dot_anims.Program(out, 0x1000, starts=[0], sleepers=[0x8000])


def test_the_pace_is_the_sleep_of_the_loop_that_ends_on_the_last_picture():
    code = [0xE3540E12, 0xE3A00004, ("bl", 0x8000), 0xE1A00000]         # cmp r4, #0x120; r0 = 4; sleep
    known, usual = dot_anims.paces(_program(*code), [list(range(0x100, 0x121))])
    assert known == {0x120: 4} and usual == dot_anims.USUAL
    # two places that do not agree say nothing
    code += [0xE3540E12, 0xE3A00006, ("bl", 0x8000)]
    assert dot_anims.paces(_program(*code), [list(range(0x100, 0x121))])[0] == {}


# ------------------------------------------------------------------ the dots
def test_dots_are_the_shades_of_the_display():
    ramp = np.tile(np.linspace(0, 255, 128).astype(np.uint8), (1, 32, 1))
    for dither in (True, False):
        d = dot_clip.dots(ramp, 16, dither)
        assert d.dtype == np.uint8 and d.min() == 0 and d.max() == 15 and len(np.unique(d)) == 16
        assert abs(float(d.mean()) * 17 - float(ramp.mean())) < 4
    assert np.unique(dot_clip.dots(ramp, 16, False, 4)).tolist() == [0, 5, 10, 15]
    assert np.unique(dot_clip.dots(ramp, 16, False, 2)).tolist() == [0, 15]
    still = np.full((2, 32, 128), 90, np.uint8)                         # what stands still does not crawl
    d = dot_clip.dots(still)
    assert np.array_equal(d[0], d[1]) and len(np.unique(d[0])) == 2


def test_packed_is_two_dots_a_byte():
    rng = np.random.default_rng(1)
    for w, h in ((128, 32), (5, 3)):
        pics = rng.integers(0, 16, (3, h, w)).astype(np.uint8)
        raw = np.frombuffer(dot_clip.packed(pics), np.uint8).reshape(3, -1)
        back = np.stack([raw & 15, raw >> 4], axis=2).reshape(3, -1)[:, :w * h].reshape(3, h, w)
        assert np.array_equal(back, pics)


def test_a_dark_clip_is_still_seen_in_a_few_shades():
    dark = np.tile(np.linspace(0, 1, 128) ** 3 * 200, (2, 32, 1)).astype(np.uint8)
    assert (dot_clip.dots(dark, 16, False, 2) > 0).mean() < 0.25
    assert 0.4 < (dot_clip.dots(dot_clip.balanced(dark), 16, False, 2) > 0).mean() < 0.6


def test_the_first_look_that_fits_is_taken():
    grey = np.random.default_rng(2).integers(0, 255, (4, 32, 128)).astype(np.uint8)
    asked = []

    def fits(few):
        def _fits(pics):
            asked.append(len(np.unique(pics)))
            return {"exact": 4 if asked[-1] <= few else 1, "away": 0, "left": 0}
        return _fits
    assert dot_clip.fitted(grey, fits(16))[1] == (16, True, False)
    asked.clear()
    pics, look, room = dot_clip.fitted(grey, fits(4))
    assert look[0] == 4 and room["exact"] == 4 and len(np.unique(pics)) <= 4 and asked == sorted(asked, reverse=True)
    assert dot_clip.fitted(grey, fits(0))[1] == dot_clip.LOOKS[-1]      # none fits: the plainest, and it says so
    assert dot_clip.fitted(grey, lambda p: None)[1][0] == 16            # no card to measure against
    assert dot_clip.fitted(grey, fits(16), dither=False)[1] == (16, False, False)
    assert dot_clip.fitted(grey, fits(16), cancelled=lambda: True) is None


# ------------------------------------------------------------------ a stretch of a clip
@pytest.fixture(scope="module")
def steps(tmp_path_factory):
    """4 seconds: every half second 32 lighter, the left half only."""
    path = str(tmp_path_factory.mktemp("PAD-2781") / "steps.mkv")
    subprocess.run([video.find_ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                    "color=black:s=320x80:r=20:d=4,format=gbrp,geq=r='if(lt(X,W/2),30*floor(T*2),0)'"
                    ":g='if(lt(X,W/2),30*floor(T*2),0)':b='if(lt(X,W/2),30*floor(T*2),0)'", "-c:v", "ffv1", path], check=True)
    return path


def _left(grey):
    return [int(round(float(g[8:24, 8:56].mean()) / 30)) for g in grey]


@needs_ffmpeg
def test_a_stretch_is_cut_held_or_made_to_fit(steps):
    size = (128, 32)
    # 1 s to 4 s, 20 pictures at 10 a second: the first two seconds of it
    g = dot_clip.greys(steps, 1, 4, None, size, 20, 10)
    assert g.shape == (20, 32, 128) and _left(g) == [n for n in (2, 3, 4, 5) for _ in range(5)]
    assert g[:, :, 72:].max() == 0
    # the same made faster: all three seconds are in it
    fit = _left(dot_clip.greys(steps, 1, 4, None, size, 20, 10, dot_clip.FIT))
    assert fit[0] == 2 and fit[-1] == 7 and fit == sorted(fit) and len(fit) == 20
    # one second of clip for two of animation: the last picture stays
    g = dot_clip.greys(steps, 1, 2, None, size, 20, 10)
    assert _left(g) == [2] * 5 + [3] * 15
    # slower to fill it
    assert _left(dot_clip.greys(steps, 1, 2, None, size, 20, 10, dot_clip.FIT)) == [2] * 10 + [3] * 10
    # a piece of the picture fills the display
    g = dot_clip.greys(steps, 3, 4, (0, 0, 0.5, 0.5), size, 2, 10)
    assert g.min() > 150
    assert dot_clip.greys(steps, 0, 4, None, size, 5, 10, cancelled=lambda: True) is None


@needs_ffmpeg
def test_what_cannot_be_cut_says_why(steps):
    with pytest.raises(clip_cut.CutError, match="between the two handles"):
        dot_clip.greys(steps, 2, 2, None, (128, 32), 5, 10)
    with pytest.raises(clip_cut.CutError, match="no pictures"):
        dot_clip.greys(steps, 0, 2, None, (128, 32), 0, 10)


# ------------------------------------------------------------------ a card
@pytest.fixture
def project(tmp_path, monkeypatch):
    """``(card, extracted project)``: pictures 2 to 6 of the card are one animation."""
    make = synthetic.make_spike1_pictures

    def flagged(base):
        area, lay, frames = make(base)
        area = bytearray(area)
        at = struct.unpack_from("<Q", area, lay["table"] - base + 6 * 8)[0] - base
        area[at + 4] |= dot_anims.LAST_FLAG
        return bytes(area), lay, frames
    monkeypatch.setattr(synthetic, "make_spike1_pictures", flagged)
    _blob, lay, _frames = synthetic.add_spike1_pictures(synthetic.make_spike1_image_bin()[0])
    elf = synthetic.make_spike1_picture_elf({
        "hook_image_table_flash_offset": (lay["table"], 8), "hook_image_table_entry_count": (lay["count"], 4),
        "hook_font_table_flash_offset": (lay["fonts"], 8), "hook_font_table_entry_count": (lay["font_count"], 4),
        "hook_sound_script_table_flash_offset": (0xC0, 8)})
    card, out = str(tmp_path / "synth.iso"), str(tmp_path / "proj")
    synthetic.make_spike1_card(card, game_elf=elf, pictures=True)
    os.makedirs(out)
    spike1.extract_all(card, spike1_linux_partitions(card), out)
    write_extract_source(out, card)
    dot_anims.forget_card()
    yield card, out
    dot_anims.forget_card()


def test_extract_keeps_the_animations(project):
    card, out = project
    frames = dot_anims.frames_of(out, "spike1")
    assert set(frames) == set(RUN)
    fr = frames[RUN[2]]
    assert (fr.name, fr.index, fr.count, list(fr.rels)) == ("2 to 6", 3, 5, RUN)
    assert dot_anims.pace_of(out, "spike1", "2 to 6") == (60 / dot_anims.USUAL, False)
    # a project from before PAD kept them: read from the card it came from
    os.remove(os.path.join(out, dot_anims.RECORD))
    assert set(dot_anims.frames_of(out, "spike1")) == set(RUN)
    assert os.path.isfile(os.path.join(out, dot_anims.RECORD))


def test_room_is_what_the_card_has(project):
    card, out = project
    flat = np.zeros((5, 8, 16), np.uint8)
    room = dot_anims.room_for(out, "spike1", RUN, flat)
    assert room["exact"] == 5 and room["away"] == 0
    noise = np.random.default_rng(3).integers(0, 16, (5, 8, 16)).astype(np.uint8)
    full = dot_anims.room_for(out, "spike1", RUN, noise)
    assert full["exact"] < 5 or full["away"]
    os.remove(card)
    assert dot_anims.room_for(out, "spike1", RUN, flat) is None


def test_write_says_where_the_pictures_went(project, tmp_path):
    card, out = project
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(out)
    pics = np.zeros((5, 8, 16), np.uint8)
    for i, rel in enumerate(RUN):
        pics[i, :, :3 * i + 1] = 3 * i + 3
        Image.fromarray(sam_anim_assets.to_la(pics[i]), "LA").save(os.path.join(out, *rel.split("/")))
    said, built = [], str(tmp_path / "out.iso")
    spike1.write_image(card, out, built, log=lambda text, *a, **k: said.append(text))
    assert any("5 picture(s): 5 fit their own bytes, 0 went to the card's free page" in s for s in said), said
    art, _elf, data, _size = spike1.read_picture_art(built)
    got = sam_anim.decode_all(data, art)
    for i in range(5):
        assert np.array_equal(got[i + 2], pics[i]), i
    assert [r.flags & 2 for r in art.records] == [0, 0, 0, 0, 0, 0, 2]   # it still ends where it did


def test_the_sum_counts_every_picture_once():
    plan = types.SimpleNamespace(away={3, 9}, how={1: "exact", 2: "4 shades", 3: "exact", 4: "original"})
    line = si.totals({1: 0, 2: 0, 3: 0, 4: 0}, plan, types.SimpleNamespace(room=10240))
    assert line.strip() == ("4 picture(s): 2 fit their own bytes, 1 went to the card's free page (10 KB of it left), "
                            "1 of them with fewer shades, 1 did not fit and keep the game's own")


# ------------------------------------------------------------------ the window
@needs_ffmpeg
def test_a_clip_becomes_the_animation_and_one_undo_takes_it_back(project, steps, tmp_path):
    from test_webui_images import _by_rel, _set_folder, _settled, _wait
    from webui_harness import web_app
    _card, out = project
    with web_app(tmp_path / "app", mfr="stern", era="spike1") as w:
        _set_folder(w, out)
        w.call("images.scan")
        _wait(w, lambda s: _settled(s) and RUN[3] in _by_rel(s))
        assert w.call("images.dotclip_open", "images/fonts/font00 (3 px)/img0001-B.png", steps) is False
        assert w.call("images.dotclip_open", RUN[3], steps) is True
        dc = _wait(w, lambda s: (s["dot_clip"] or {}).get("clip"))["dot_clip"]
        assert (dc["name"], dc["count"], dc["first"], dc["last"], dc["sw"], dc["sh"]) == ("2 to 6", 5, 1, 5, 16, 8)
        assert dc["clip"]["seconds"] == pytest.approx(4, abs=0.1) and not dc["known"]
        opts = {"start": 0.5, "end": 4, "box": None, "first": 1, "last": 5, "pace": 20, "how": "fit", "dither": True}
        assert w.call("images.dotclip_preview", opts) is True
        made = _wait(w, lambda s: s["dot_clip"]["made"])["dot_clip"]["made"]
        assert made["count"] == 5 and made["room"]["exact"] == 5
        shown = base64.b64decode(w.call("images.dotclip_frames", made["n"]))
        assert len(shown) == 5 * 64 and w.call("images.dotclip_frames", made["n"] - 1) is None
        stock = base64.b64decode(w.call("images.dotclip_stock", 1, 5))
        assert len(stock) == 5 * 64 and stock != shown
        assert w.call("images.dotclip_use", opts) is True
        _wait(w, lambda s: s["dot_clip"] is None)
        picked = _picks(w, out)
        assert set(picked) == set(RUN)
        pics = np.stack([sam_anim_assets.from_image(Image.open(picked[r])) for r in RUN])
        assert dot_clip.packed(pics) == shown                           # what was shown is what is kept
        assert w.call("images.undo", False) is True
        w.drain()
        assert _picks(w, out) == {}
        assert w.call("images.undo", True) is True
        w.drain()
        assert _picks(w, out) == picked


def _picks(w, out):
    """The replacements the project has, from its own file."""
    with open(os.path.join(out, ".staged_changes.json"), encoding="utf-8") as f:
        return {k: v for k, v in json.load(f)["image"].items() if v}
