"""Themes with a video look and a music mode (Simon, 2026-12-16).

Simon: "a graphic theme can also have a video theme attached to it - note that we will need to have a theme without
graphics, just video. I also want audio also brought in optionally"; "it should pick from an existing music mode";
"The video look should leverage the colour profile setup". The look is a colour profile kept where a clip's own is,
under the theme's key; the card carries it as GLSL the runtime adds to the game's video shaders (THEME VIDEO in
pad_mode_runtime.c), and a theme's music mode as a `music` line of scenes.cfg.
"""
import os
import re

import pytest

from pinball_decryptor.core import colour_profile as cp, staged_changes
from pinball_decryptor.core.colour_profile import Profile
from pinball_decryptor.plugins.stern import scene_variants as SV

RUNTIME = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")

# the game's two video shaders as Godzilla LE 1.16 carries them (read off the stock program, 2026-12-15)
YUV = ("precision highp float;varying vec2 textureCoordinate;uniform sampler2D textureYSampler;uniform sampler2D "
       "textureUSampler;uniform sampler2D textureVSampler;uniform vec4 colorTransformMultiply;uniform vec4 "
       "colorTransformAdd;void main(){float y = texture2D(textureYSampler, textureCoordinate).r;float u = "
       "texture2D(textureUSampler, textureCoordinate).r;float v = texture2D(textureVSampler, textureCoordinate).r;"
       "y = 1.1643 * (y - 0.0625);u = u - 0.5;v = v - 0.5;float r = y + 1.5958  * v;float g = y - 0.39173 * u - "
       "0.81290 * v;float b = y + 2.017   * u;vec4 fragmentColor = vec4(r, g, b, 1.0);fragmentColor = clamp(("
       "colorTransformMultiply * fragmentColor) + colorTransformAdd, 0.0, 1.0);gl_FragColor = fragmentColor;}")


def _project(tmp_path, side):
    p = str(tmp_path)
    staged_changes.save(p, side)
    return p


def _look_on(side, n, prof):
    raw = side.setdefault(SV.STAGED_KEY, {})
    raw["video_on"] = sorted(set(raw.get("video_on") or []) | {n})
    side.setdefault(cp.FILE_PROFILES_KEY["videos"], {})[SV.video_key(n)] = cp._profile_dict(prof)
    return side


def test_a_theme_of_only_a_video_look_is_a_theme(tmp_path):
    side = _look_on({SV.STAGED_KEY: {"names": ["Standard", "Old film"]}}, 2, Profile(saturation=0.0))
    p = _project(tmp_path, side)
    sets = SV.load(p)
    assert sets is not None and sets["video"] == {2} and sets["names"] == ["Standard", "Old film"]
    assert SV.video_look(p, 2).saturation == 0.0


def test_a_look_switched_off_or_changing_nothing_is_none(tmp_path):
    side = _look_on({SV.STAGED_KEY: {"names": ["Standard", "Two"]}}, 2, Profile(saturation=0.0))
    side[SV.STAGED_KEY]["video_on"] = []
    p = _project(tmp_path, side)
    assert SV.video_look(p, 2) is None and SV.load(p) is None
    side = _look_on({SV.STAGED_KEY: {"names": ["Standard", "Two"]}}, 2, Profile())
    p = _project(tmp_path / "b", side) if os.makedirs(tmp_path / "b") is None else None
    assert SV.video_look(p, 2) is None


def test_a_theme_of_only_music_is_a_theme_and_counts_in_the_names(tmp_path):
    p = _project(tmp_path, {SV.STAGED_KEY: {"music": {"3": 2}}})
    sets = SV.load(p)
    assert sets["music"] == {3: 2}
    assert len(SV.set_names(p)) == 3


def test_removing_a_theme_moves_its_neighbours_music_and_look(tmp_path):
    side = _look_on({SV.STAGED_KEY: {"names": ["Standard", "Two", "Three"], "music": {"3": 2}}}, 3,
                    Profile(saturation=0.0))
    p = _project(tmp_path, side)
    SV.remove_set(p, 2)
    side = staged_changes.load(p)
    assert side[SV.STAGED_KEY]["music"] == {"2": 2}
    assert side[SV.STAGED_KEY]["video_on"] == [2]
    assert SV.video_key(2) in side[cp.FILE_PROFILES_KEY["videos"]]
    assert SV.video_key(3) not in side[cp.FILE_PROFILES_KEY["videos"]]


def test_the_look_is_premultiplied_glsl_with_names_of_its_own():
    glsl = SV.video_look_glsl(Profile(saturation=0.0, gain=(1.0, 0.82, 0.58)))
    assert "vec4 padv_cp(vec4 f)" in glsl and "f.rgb/max(a" in glsl and "\n" not in glsl
    assert not re.search(r"\bpad_", glsl)


def test_the_cfg_carries_music_pieces_and_looks():
    slots = {"fopen64": 0x7090A4, "eglSwapBuffers": 0x709564, "glShaderSource": 0x70972C}
    text = SV.cfg_text(slots, 0x1234, 3, [], music={2: 3}, marks=["void main(){x"], looks={2: "vec4 padv_cp(vec4 f){}"})
    lines = text.splitlines()
    assert "got\tglShaderSource\t0x0070972c" in lines
    assert "music\t2\t3" in lines
    assert "vmark\t%s" % "void main(){x".encode().hex() in lines
    assert "vlook\t2\t%s" % "vec4 padv_cp(vec4 f){}".encode().hex() in lines
    # no look: no shader slot and no pieces (a card of music alone never re-points glShaderSource)
    plain = SV.cfg_text(slots, 0, 2, [], music={2: 2})
    assert "glShaderSource" not in plain and "vmark" not in plain


def test_the_video_pieces_are_main_up_to_the_last_colour_write():
    elf = b"\x00junk\x00" + YUV.encode() + b"\x00"
    marks = SV.video_marks(elf)
    assert marks == [YUV[YUV.index("void main"):YUV.rindex("gl_FragColor")]]


def test_the_stock_program_shows_both_video_shaders():
    game = os.environ.get("PAD_GODZILLA_116_GAME") or ""
    if not os.path.isfile(game):
        pytest.skip("no Godzilla 1.16 game program at $PAD_GODZILLA_116_GAME")
    with open(game, "rb") as f:
        marks = SV.video_marks(f.read())
    assert len(marks) == 2
    assert any("textureYSampler" in m for m in marks)


def test_the_runtime_knows_the_lines_and_puts_the_theme_before_music_mode():
    with open(RUNTIME, encoding="utf-8") as f:
        src = f.read()
    for key in ('"music"', '"vmark"', '"vlook"', '"glShaderSource"'):
        assert key in src
    music = src[re.search(r"static unsigned sndm_music\(void\)\r?\n\{", src).start():]
    music = music[:re.search(r"\r?\n}\r?\n", music).start()]
    assert music.index("scnv_music_now()") < music.index("sndm_live")
    # the music is the theme the start shows, as its pictures - not IMAGE SET's live value (emulator, 2026-12-16)
    now = src[re.search(r"static unsigned scnv_music_now\(void\)\r?\n\{", src).start():]
    now = now[:re.search(r"\r?\n}\r?\n", now).start()]
    assert "scnv_boot" in now and "scnv_value" not in now
    # a theme of no scene file still arms
    assert "a theme of only a video look and / or music has no scene file" in src


def test_the_video_tab_never_holds_the_switch(tmp_path):
    """The Video tab rebuilds video_color_slots from its own clips at every save: the switch is the themes' own."""
    side = _look_on({SV.STAGED_KEY: {"names": ["Standard", "Two"]}}, 2, Profile(saturation=0.0))
    p = _project(tmp_path, side)
    side = staged_changes.load(p)
    side.pop(cp.VIDEO_SLOTS_KEY, None)
    staged_changes.save(p, side)
    assert SV.video_look(p, 2) is not None
    SV.set_video_on(p, 2, False)
    assert SV.video_look(p, 2) is None and SV.load(p) is None
