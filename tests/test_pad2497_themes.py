"""PAD-2497: themes on American Pinball, Barrels of Fun, Spooky, Pinball Brothers, Dutch Pinball and Jersey Jack.  The
project's themes become themes.cfg and themes/ in the title's mode folder, every packer takes them along, and the
machine's runtimes read them."""
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys

import pytest

pytest.importorskip("PIL.Image")
pytest.importorskip("numpy")
from PIL import Image  # noqa: E402

from pinball_decryptor.core import colour_profile as cp  # noqa: E402
from pinball_decryptor.core import registry  # noqa: E402
from pinball_decryptor.plugins import mode_themes as MT  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GREY = {"name": "Grey", "gamma": [1, 1, 1], "gain": [1, 1, 1], "lift": [0, 0, 0], "saturation": 0.0}
#: maker, title, a picture and a clip as that game keeps them
TITLES = [("ap", "galactic_tank_force-26.07.27B", "assets/screen/a/bg.png", "assets/screen/a/x.mp4"),
          ("bof", "labyrinth-2026.01.30", "images/bg.png", "videos/attract/x.ogv"),
          ("spooky", "rick_and_morty-2022.09.02", "assets/dmd/bg.png", "assets/dmd/x.mp4"),
          ("pb", "abba-1.41", "media/pics/bg.png", "media/Animations/x.mp4"),
          ("dp", "big_lebowski-1.15", "a/sequences/bg.png", "a/sequences/x.cdmd"),
          ("jjp", "Wonka-v03.03", "graphics/UI/bg.png", "graphics/UI/x.webm")]


@pytest.fixture(scope="module", autouse=True)
def _plugins():
    registry.load_plugins()


def _load(path):
    spec = importlib.util.spec_from_file_location(os.path.basename(path)[:-3] + "_2497", os.path.join(ROOT, *path.split("/")))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _project(tmp_path, pic, look=False, music=True, clip=None):
    p = tmp_path / "project"
    (p / os.path.dirname(pic)).mkdir(parents=True)
    Image.new("RGBA", (40, 20), (200, 10, 10, 255)).save(p / pic)
    new = tmp_path / "blue.png"
    Image.new("RGBA", (80, 80), (0, 0, 255, 255)).save(new)
    side = {"scene_variants": {"names": ["Standard", "Winter"], "on": True, "images": {"2": {pic: str(new)}},
                               "video_on": [2] if look else [], "music": {"2": 2} if music else {},
                               "clips": {"2": clip} if clip else {}}}
    if look:
        side["video_color_profiles"] = {"@2:theme video": GREY}
    if music:
        side["sound_modes"] = {"names": ["Stock", "Winter songs"], "slots": {"a.wav": {"2": str(new)}}}
    (p / ".staged_changes.json").write_text(json.dumps(side), encoding="utf-8")
    return str(p)


def _cfg(d):
    with open(os.path.join(d, "themes.cfg"), encoding="utf-8") as f:
        return [ln.rstrip("\n").split("\t") for ln in f]


@pytest.mark.parametrize("key,label,pic,_clip", TITLES)
def test_a_themes_picture_and_music_reach_the_mode_folder(tmp_path, key, label, pic, _clip):
    d = tmp_path / "modes"
    d.mkdir()
    p = _project(tmp_path, pic)
    assert MT.sync(key, label, p, str(d)) == 2
    rows = _cfg(d)
    assert ["names", "2", "Standard|Winter"] in rows
    assert ["music", "2", "2"] in rows
    (row,) = [r for r in rows if r[0] == "picture"]
    assert row[:3] == ["picture", "2", pic]
    made = Image.open(d / "themes" / row[3])
    assert made.size == (40, 20)                      # its original's size: nothing on the machine scales
    assert made.convert("RGB").getpixel((20, 10))[2] > 200


def test_no_themes_takes_the_old_ones_out(tmp_path):
    d = tmp_path / "modes"
    d.mkdir()
    p = _project(tmp_path, "images/bg.png")
    assert MT.sync("bof", "labyrinth-2026.01.30", p, str(d)) == 2 and MT.wanted(str(d))
    with open(os.path.join(p, ".staged_changes.json"), "w") as f:
        f.write("{}")
    assert MT.sync("bof", "labyrinth-2026.01.30", p, str(d)) == 0
    assert not MT.wanted(str(d)) and not (d / "themes").exists()


def test_a_second_write_makes_nothing_again(tmp_path):
    d = tmp_path / "modes"
    d.mkdir()
    p = _project(tmp_path, "images/bg.png")
    MT.sync("bof", "labyrinth-2026.01.30", p, str(d))
    before = {f: os.stat(d / "themes" / f).st_mtime_ns for f in os.listdir(d / "themes")}
    MT.sync("bof", "labyrinth-2026.01.30", p, str(d))
    assert before == {f: os.stat(d / "themes" / f).st_mtime_ns for f in os.listdir(d / "themes")}


def test_godot_draws_the_look_itself(tmp_path):
    d = tmp_path / "modes"
    d.mkdir()
    p = _project(tmp_path, "images/bg.png", look=True)
    MT.sync("bof", "labyrinth-2026.01.30", p, str(d))
    (row,) = [r for r in _cfg(d) if r[0] == "look"]
    text = (d / "themes" / row[2]).read_text(encoding="utf-8")
    assert text.startswith("shader_type canvas_item;") and "void fragment()" in text


@pytest.mark.parametrize("key,label,part", [
    ("spooky", "rob_zombie-V026", "why"), ("spooky", "jetsons-V004", "why"), ("spooky", "alice_cooper-1.1.0.5", "why"),
    ("ap", "houdini-21.10.25", "clips"), ("ap", "houdini-21.10.25", "look")])
def test_what_a_game_cannot_carry_says_why(key, label, part):
    assert len(MT.refusals(key, label)[part]) > 40


def test_a_refused_game_gets_nothing(tmp_path):
    d, said = tmp_path / "modes", []
    d.mkdir()
    p = _project(tmp_path, "images/bg.png")
    assert MT.sync("spooky", "rob_zombie-V026", p, str(d), log=lambda t, *_a: said.append(t)) == 0
    assert not MT.wanted(str(d)) and any("stay out" in t for t in said)


def test_two_unity_pictures_of_one_name_and_size_are_twins(tmp_path):
    folder = tmp_path / "_extracted_assets" / "textures"
    folder.mkdir(parents=True)
    for fn, size in (("logo.png", (8, 8)), ("logo~2.png", (8, 8)), ("card.png", (8, 8)), ("card~2.png", (9, 9))):
        Image.new("RGB", size).save(folder / fn)
    assert MT.twins(str(tmp_path), MT.UNITY_PICTURES + "logo.png")
    assert not MT.twins(str(tmp_path), MT.UNITY_PICTURES + "card.png")


@pytest.mark.parametrize("path", ["tools/jjp_emu/mkjjpmodes.py", "tools/pb_modes/mkpbmodes.py",
                                  "tools/spooky_emu/modes/mkspkmodes.py", "tools/dp_emu/mkdpmulti.py"])
def test_every_packer_knows_the_themes(path):
    with open(os.path.join(ROOT, *path.split("/")), encoding="utf-8") as f:
        assert "themes" in f.read()


def _folder(tmp_path):
    d = tmp_path / "modes"
    (d / "themes").mkdir(parents=True)
    (d / "themes" / "pic_a.png").write_bytes(b"x")
    (d / "themes" / "clip_b.webm").write_bytes(b"x")
    (d / "themes.cfg").write_text("names\t2\tStandard|Winter, cold\npicture\t2\tgraphics/UI/bg.png\tpic_a.png\n"
                                  "clip\t2\tgraphics/UI/x.webm\tclip_b.webm\nmusic\t2\t2\n", encoding="utf-8")
    return d


def test_jersey_jacks_packer_takes_a_folder_of_only_themes(tmp_path):
    mk = _load("tools/jjp_emu/mkjjpmodes.py")
    d = _folder(tmp_path)
    assert [r for r, _p in mk.folder_files(str(d))] == ["themes.cfg", "themes/clip_b.webm", "themes/pic_a.png"]


def test_jersey_jacks_theme_row(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.jjp import service_menu as JSM
    d = _folder(tmp_path)
    monkeypatch.setattr(JSM.CM, "title_dir", lambda label, seed=True: str(d))
    (row,) = JSM.theme_rows("Wonka-v03.03")
    assert row["values"] == ["Standard", "Winter  cold"] and row["default"] == "Standard"
    with open(os.path.join(ROOT, "tools", "jjp_emu", "jjpmodes.c"), encoding="utf-8") as f:
        c = f.read()
    assert re.search(r'#define TH_HELP "(.*)"', c).group(1) == JSM.THEME_HELP
    assert int(re.search(r"#define TH_NAMES (\d+)", c).group(1)) == JSM.THEMES_MAX
    assert int(re.search(r"#define TH_NAME (\d+)", c).group(1)) == JSM._THEME_NAME_MAX + 1


def test_the_makers_and_where_the_player_picks():
    for key in MT.KEYS:
        m = registry.get_manufacturer(key)
        assert MT.offered(m) and MT.by_page(m), key
        assert MT.menu(m) == ("jjp" if key == "jjp" else "page")
    assert not MT.by_page(registry.get_manufacturer("stern")) and MT.menu(registry.get_manufacturer("stern")) == ""


def test_a_lebowski_clip_keeps_its_frames_under_a_look(tmp_path):
    from pinball_decryptor.plugins.dp import cdmd
    src, dst = tmp_path / "a.cdmd", tmp_path / "b.cdmd"
    cdmd.write_cdmd(str(src), [bytes((200, 0, 0)) * 32, bytes((0, 0, 200)) * 32], 2, 8, 4)
    cdmd.recolour(str(src), str(dst), cp.Profile(saturation=0.0))
    a, b = src.read_bytes(), dst.read_bytes()
    assert len(a) == len(b) and a[:32] == b[:32]      # the header and the first frame's place
    alpha, r, g, bl = struct.unpack("4B", b[32:36])
    assert alpha == 255 and r == g == bl and 0 < r < 200


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                    reason="the harness builds with gcc on Linux")
def test_the_c_reader_picks_by_theme(tmp_path):
    d, exe, state = _folder(tmp_path), str(tmp_path / "h"), tmp_path / "now"
    subprocess.run(["gcc", "-D_GNU_SOURCE", "-o", exe, os.path.join(ROOT, "tests", "pad2497_themes_harness.c")], check=True)

    def ask():
        out = subprocess.run([exe, str(d), str(state), "/jjpe/gen1/Wonka/graphics/UI/bg.png", "graphics/UI/x.webm",
                              "/jjpe/xgraphics/UI/bg.png"], capture_output=True, text=True, check=True).stdout
        return out.split()
    assert ask() == ["2", "-", "-", "-"]              # no choice made: the game as it was written
    state.write_text("2\n")
    assert ask() == ["2", "pic_a.png", "clip_b.webm", "-"]


def test_a_lebowski_random_clip_converts_on_a_first_build(tmp_path):
    """The clip's original is read from the project itself when no build has kept a copy yet."""
    from pinball_decryptor.plugins.dp import cdmd
    from pinball_decryptor.plugins.stern import clip_variants as CV
    if not cdmd.find_ffmpeg():
        pytest.skip("no ffmpeg")
    rel = "a/sequences/x.cdmd"
    (tmp_path / "p" / "a" / "sequences").mkdir(parents=True)
    cdmd.write_cdmd(str(tmp_path / "p" / rel), [bytes((200, 0, 0)) * 192 * 64] * 6, 6, 192, 64)
    new = tmp_path / "new.mp4"
    subprocess.run([cdmd.find_ffmpeg(), "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=blue:s=192x64:r=30:d=1",
                    "-pix_fmt", "yuv420p", str(new)], check=True)
    (made,) = CV.stage(str(tmp_path / "p"), rel, [str(new)])
    assert cdmd.cdmd_video_info(made)[:3] == (192, 64, 6)


def test_jjp_lists_the_games_files_by_their_bytes(tmp_path):
    """Guns N' Roses opens its pictures and clips from memory, with no path: the runtime tells them by size and hash."""
    import sys
    from pinball_decryptor.plugins.jjp import pipeline
    project, folder = tmp_path / "project", tmp_path / "modes"
    (project / "graphics").mkdir(parents=True), folder.mkdir()
    (project / "graphics/a.png").write_bytes(b"a")
    (project / "graphics/b.webm").write_bytes(b"x" * 5000)
    (folder / "themes.cfg").write_text("names\t2\tOne|Two\npicture\t2\tgraphics/a.png\tpic_1.png\nmusic\t2\t2\n"
                                       "picture\t2\tgraphics/gone.png\tpic_2.png\n", encoding="utf-8")
    (folder / "clips.cfg").write_text("# note\ngraphics/b.webm\tb.webm\n", encoding="utf-8")
    assert pipeline._jjp_game_files(str(project), str(folder)) == 2
    rows = [r.split("\t") for r in (folder / "gamefiles.cfg").read_text(encoding="utf-8").splitlines()[1:]]
    assert rows[0] == ["1", "af63dc4c8601ec8c", "graphics/a.png"]           # FNV-1a 64 of "a"
    assert rows[1][0] == "5000" and rows[1][2] == "graphics/b.webm"
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu"))
    import mkjjpmodes
    (folder / "clips").mkdir(), (folder / "themes").mkdir()
    assert "gamefiles.cfg" in [n for n, _p in mkjjpmodes.folder_files(str(folder))]
    (folder / "themes.cfg").unlink(), (folder / "clips.cfg").unlink()
    assert "gamefiles.cfg" not in [n for n, _p in mkjjpmodes.folder_files(str(folder))]
    assert pipeline._jjp_game_files(str(project), str(folder)) == 0 and not (folder / "gamefiles.cfg").exists()


@pytest.mark.parametrize("key", ["ap", "bof", "dp", "jjp", "pb", "spooky"])
def test_a_project_whose_title_is_not_known_has_no_refusals(key, tmp_path):
    """The Themes tab asks this for every project; a Pinball Brothers one used to raise and leave the tab empty."""
    from pinball_decryptor.core import registry
    from pinball_decryptor.plugins import mode_themes
    registry.load_plugins()
    (tmp_path / "game" / "abba" / "media").mkdir(parents=True)
    assert mode_themes.project_refusals(registry.get_manufacturer(key), str(tmp_path)) == {}
