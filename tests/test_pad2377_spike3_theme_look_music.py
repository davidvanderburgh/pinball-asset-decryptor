"""PAD-2377: a theme's video look, music mode and own clips on Spike 3. The THEMES row goes in the 64-bit program's
menu, scenes.cfg names the game's video shaders by the line that declares their external texture, and mode64.so finds
glShaderSource's slot itself."""
import inspect
import os
import re
import struct

from pinball_decryptor.core import staged_changes
from pinball_decryptor.core.colour_profile import Profile
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import scene_variants as SV
from pinball_decryptor.plugins.stern import service_menu as SM
from pinball_decryptor.plugins.stern import shader_profile
from pinball_decryptor.plugins.stern import spike3_menu as S3Menu
from pinball_decryptor.plugins.stern import spike3_modes as S3M
from tests.test_theme_video_music import YUV, _look_on

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
PREBUILT64 = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "prebuilt", "mode64.so")
NAMES = ["Standard", "Night"]

# the shapes of a Spike 3 game's external-texture shaders: the sprites' and the clips'
SPRITE = ("#extension GL_OES_EGL_image_external : require\nprecision highp float;varying vec2 uv;"
          "uniform samplerExternalOES image;void main(){gl_FragColor = texture2D(image, uv);}")
CLIP = ("#extension GL_OES_EGL_image_external : require\nprecision highp float;varying vec2 uv;"
        "uniform samplerExternalOES textureSampler;void main(){vec4 c = texture2D(textureSampler, uv);gl_FragColor = c;}")
PLAIN = "precision highp float;varying vec2 uv;uniform sampler2D image;void main(){gl_FragColor = texture2D(image, uv);}"


def _elf64(*shaders):
    head = bytearray(0x40)
    head[:5] = b"\x7fELF\x02"
    struct.pack_into("<H", head, 0x12, 183)
    return bytes(head) + b"".join(b"\x00" + s.encode() + b"\x00" for s in shaders)


def _themed(tmp_path, on=("themes",)):
    side = _look_on({SV.STAGED_KEY: {"names": NAMES, "music": {"2": 2}}}, 2, Profile(saturation=0.0))
    staged_changes.save(str(tmp_path), side)
    SM.save(str(tmp_path), {"on": list(on)})
    return str(tmp_path)


def test_the_external_shaders_are_known_by_their_declaration():
    marks = SV.video_marks(_elf64(SPRITE, CLIP, PLAIN, YUV))
    assert "uniform samplerExternalOES image;" in marks and "uniform samplerExternalOES textureSampler;" in marks
    assert any("textureYSampler" in m for m in marks)
    assert not any(m in PLAIN for m in marks)
    src = open(RUNTIME, encoding="utf-8").read()
    assert len(marks) <= int(re.search(r"#define SCNV_MARKS\s+(\d+)", src).group(1))


def test_a_32_bit_program_gets_no_external_marks():
    assert not any("samplerExternalOES" in m for m in SV.video_marks(b"\x00" + SPRITE.encode() + b"\x00"))


def test_staging_a_look_and_music_with_the_themes_row(tmp_path):
    p = _themed(tmp_path)
    said = []
    cfg, files = SV.stage(p, SV.load(p), _elf64(SPRITE, CLIP), lambda rel: None, str(tmp_path / "w"), theme=0x55660,
                          arch="a64", log=lambda s, *a: said.append(s))
    text = open(cfg, encoding="ascii").read()
    assert files == [] and "got\t" not in text
    assert "theme\t0x00055660\t2\n" in text and "music\t2\t2\n" in text
    assert text.count("vmark\t") == 2 and "vlook\t2\t" in text
    assert not any("left out" in s for s in said)


def test_without_the_themes_row_the_look_and_music_stay_off(tmp_path):
    p = _themed(tmp_path)
    said = []
    assert SV.stage(p, SV.load(p), _elf64(SPRITE), lambda rel: None, str(tmp_path / "w"), live=0x55660, arch="a64",
                    log=lambda s, *a: said.append(s)) == ("", [])
    assert any("THEMES" in s for s in said)


def test_the_themes_row_follows_its_tick_box(tmp_path):
    p = _themed(tmp_path)
    assert S3Menu.themes_row_asked(p) == NAMES
    rows = {r[0]: r for r in S3Menu.rows_wanted(p)}
    assert rows[MS.THEMES][1:] == (2, tuple(NAMES), {"default": 1})
    assert MS.IMAGE_SET not in rows                 # no theme has pictures
    SM.save(p, {"on": []})
    assert S3Menu.themes_row_asked(p) == []


def test_a_project_with_only_image_set_ticked_keeps_its_pictures(tmp_path):
    """A Spike 3 project from before the THEMES row: IMAGE SET ticked, a theme with a picture of its own."""
    p = str(tmp_path)
    staged_changes.save(p, {SV.STAGED_KEY: {"names": NAMES, "images": {"2": {"images/a.png": "b.png"}}}})
    SM.save(p, {"on": ["image_set"]})
    assert S3Menu.image_row_asked(p) == NAMES
    SM.save(p, {"on": ["image_set", "themes"]})     # THEMES carries the pictures, as on Spike 2
    assert S3Menu.image_row_asked(p) == [] and S3Menu.themes_row_asked(p) == NAMES


def test_a_themes_own_clips_ride_the_random_clips_road(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import clip_variants as CV
    monkeypatch.setattr(CV, "load", lambda p: {})
    monkeypatch.setattr(CV, "theme_clips", lambda p: {"video/a.mp4": {2: "b.mp4"}})
    monkeypatch.setattr(CV, "enabled", lambda: True)
    monkeypatch.setattr(CV, "project_title", lambda p, probe=False: "prof")
    monkeypatch.setattr(CV, "title_refusal", lambda prof: "")
    monkeypatch.setattr(S3M.MW, "spike3_host_refusal", lambda: "")
    assert S3M.variants_wanted(str(tmp_path), real_card=False) == ({"video/a.mp4": []}, "prof")


def test_the_plan_takes_the_themes_row():
    assert "theme_setting" in inspect.signature(S3M.plan).parameters
    assert "theme_names" in inspect.signature(S3Menu.plan).parameters


def test_the_64_bit_runtime_arms_the_look_through_its_own_slot():
    src = open(RUNTIME, encoding="utf-8").read()
    arm = src[src.index("static void vth_arm(void)"):]
    arm = arm[:arm.index("\n}\n")]
    assert re.search(r'#if PM_A64.*hl_slot\(\s*"glShaderSource", "libGLESv2.so.2".*#else.*scnv_shader_got', arm, re.S)
    scnv = src[src.index("static void scnv_arm(void)"):]
    a64 = scnv[scnv.index("#if PM_A64"):scnv.index("#else")]
    assert "vth_arm();" in a64 and "if (!scnv_n)" not in a64
    assert b"theme video: armed" in open(PREBUILT64, "rb").read()


def test_the_marks_hold_on_a_program_with_a_whole_screen_profile():
    """The Color profile tab rewrites a shader's last colour write; the declaration line is untouched by it."""
    for text in (SPRITE, CLIP):
        assert text.index("samplerExternalOES") < text.rindex("gl_FragColor")
    assert shader_profile.is_a64(_elf64(SPRITE))


def test_themes_tab_names_nothing_that_is_gone():
    """Every plain name the Themes tab puts in its page (``${name}``) is made somewhere in the file. A leftover one
    stops the whole page from drawing, on every game."""
    import pathlib
    import re
    js = (pathlib.Path(__file__).resolve().parents[1] / "pinball_decryptor/webui/static/js/tabs/themes.js").read_text(
        encoding="utf-8")
    used = set(re.findall(r"\$\{\s*([A-Za-z_]\w*)\s*(?:[}.(?]|&&|\|\|)", js))
    made = set(re.findall(r"\b(?:const|let|function)\s+([A-Za-z_]\w*)", js))
    for names in re.findall(r"import\s*\{([^}]*)\}", js) + re.findall(r"\(\{([^}]*)\}\)", js) \
            + re.findall(r"(?:const|let)\s*[\[{]([^\]}]*)[\]}]\s*=", js) + re.findall(r"\(([\w\s,]*)\)\s*=>", js) \
            + re.findall(r"function\s+\w+\(([\w\s,]*)\)", js):
        made |= {n.split(" as ")[-1].split(":")[-1].split("=")[0].strip() for n in names.split(",")}
    made |= set(re.findall(r"\b(\w+)\s*=>", js))
    assert used - made - {"String", "async"} == set()
