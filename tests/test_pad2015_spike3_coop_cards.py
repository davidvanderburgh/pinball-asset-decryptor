"""PAD-2015: a Spike 3 card's co-op pick, view, style and award cards are drawn over the game's display by the runtime
(the picture layer), since Spike 3 draws its screens through Godot and a grafted HUD screen has no place there."""
import pathlib
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import gfx_set

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tools/spike2_emu/modes/sdk/pad_mode_runtime.c"
CHARS = [{"name": "SAVER", "ability": "longer_save"}, {"name": "GUARD", "ability": "action_save"},
         {"name": "LOADER", "ability": "addball"}]


def _project(tmp_path):
    project = str(tmp_path / "proj")
    (tmp_path / "proj").mkdir()
    CP.save_characters(project, {"pick": True, "list": CHARS})
    return project


def _runtime_body(head):
    src = RUNTIME.read_text(encoding="utf-8")
    body = src[src.index(head):]
    return body[:body.index("\n}\n")]


def test_drawn_lines_place_each_screen_and_its_words():
    import numpy as np
    art = np.zeros((300, 400, 4), dtype=np.uint8)
    lines = CP.drawn_lines([
        {"name": "coop_pick_0", "art_rgba": art, "x": 480, "y": 120.5, "words_name": "coop_pick_0_Words",
         "words_at": (200, 260), "words_scale": 1.25},
        {"name": "coop_award_1", "art_rgba": art, "scale": 0.5},
    ])
    assert lines[0] == "drawn coop_pick_0 4800 1205 2000 2600 1250 1000"
    # no words line: words scale 0; the defaults sit under the picture, as a grafted screen's do
    assert lines[1] == "drawn coop_award_1 3600 2000 200 3500 0 500"


def test_a_spike3_card_gets_one_picture_set_and_its_drawn_lines(tmp_path):
    project = _project(tmp_path)
    result = SimpleNamespace(asset_files=[], lines=[])
    from pinball_decryptor.plugins.stern import mode_write as MW
    text = MW.coop_drawn_into(result, project, str(tmp_path / "scratch"))
    lines = text.splitlines()
    assert lines[0] == "screens @" + CP.DRAWN_SET and lines[-1] == "award_cards on"
    drawn = [line.split()[1] for line in lines if line.startswith("drawn ")]
    assert [a for a, _ in result.asset_files] == [CP.DRAWN_SET]
    got = gfx_set.read(pathlib.Path(result.asset_files[0][1]).read_bytes())
    # each drawn line names a picture in the set, short enough for the runtime's 24-byte names, and one font
    assert set(drawn) <= {p["name"] for p in got["pictures"]} and all(len(n) < 24 for n in drawn)
    assert len(got["fonts"]) == 1
    assert {s["name"] for s in CP.award_screens(project)} <= set(drawn)         # the award cards too
    assert len(drawn) <= 64                                             # DRAWN_MAX
    assert "drawn over the game's display" in result.lines[-1]


def test_no_pick_means_no_set(tmp_path):
    project = str(tmp_path)
    CP.save_characters(project, {"pick": False, "list": CHARS})
    result = SimpleNamespace(asset_files=[], lines=[])
    from pinball_decryptor.plugins.stern import mode_write as MW
    assert MW.coop_drawn_into(result, project, str(tmp_path / "s")) == "" and result.asset_files == []


def test_coop_into_adds_the_drawn_cards_and_the_intro_on_spike3():
    src = (ROOT / "pinball_decryptor/plugins/stern/mode_write.py").read_text(encoding="utf-8")
    body = src[src.index("def coop_into("):]
    body = body[:body.index("\ndef ")]
    assert "if a64:\n            text += coop_drawn_into(result, project, scratch, ffmpeg=ffmpeg, progress=progress)" in body.replace("\r\n", "\n")
    assert "None if a64 else coop_intro_into" not in body          # the intro and picked clips play on Spike 3
    assert "[] if a64 else coop_picked_into" not in body
    assert "None if a64 else coop_bonus_into" in body              # no backdrop for the bonus loop


def test_the_runtime_routes_at_screens_to_the_drawn_cards():
    assert "if (drawn_show(node, on)) return;" in _runtime_body("void pm_show(void *node, int on)")
    src = RUNTIME.read_text(encoding="utf-8")
    assert 'str_starts(s, "drawn ")' in src
    # the drawn cards have their own owner that always runs, so gfx_tick never drops them
    src_line = [ln for ln in src.splitlines() if ln.startswith("static int runs_now(const struct pm_mode *m) {")]
    assert src_line and "m == &drawn_owner" in src_line[0]
    # the ceremony covers the game under the award cards, and uncovers it after
    assert "drawn_cover_set(1, COOP_CER_COVER)" in _runtime_body("static void coop_cer_begin(void)\n{")
    assert "drawn_cover_set(0, 0)" in _runtime_body("static void coop_cer_end(void)\n{")
    # a 64-bit clip pointer is not cut to 32 bits
    assert "r[0] = (pm_reg)(unsigned long)ci.clip;" in src


def test_the_spike3_note_says_what_is_left_out():
    note = CP.A64_LEFT_OUT
    assert "picture card" in note and "award cards" in note
    # PAD-2015: the videos are drawn as short loops now; only the End of Ball Bonus video stays out
    assert "video plays in its card's window" in note and "behind the award cards" in note
    assert "up to its first 6 seconds" in note and "End of Ball Bonus video is left out" in note
    assert "cannot play a video" not in note


@pytest.mark.parametrize("name", ["coop_pick_0", "coop_award_2"])
def test_drawn_names_fit_the_runtime(name):
    src = RUNTIME.read_text(encoding="utf-8")
    assert "char name[24];" in src[src.index("struct drawn_scr"):]
    assert len(name) < 24


# ---- the co-op videos drawn as films (frame sheets the runtime steps through)

def test_film_sheet_and_line():
    from PIL import Image
    frames = [Image.new("RGBA", (100, 50), (i, 0, 0, 255)) for i in range(7)]
    sheet, n, cols = CP.film_sheet(frames, 256)
    assert (n, cols) == (7, 2) and sheet.size == (200, 200)       # 2 across, 4 down
    assert sheet.getpixel((150, 120))[:3] == (5, 0, 0)            # frame 5: column 1, row 2
    line = CP.film_line("PadCoopFilm0", (80, 170.5, 380, 306), (100, 50), n, cols, 10)
    assert line == "drawn_film PadCoopFilm0 800 1705 3800 3060 100 50 7 2 10"
    assert CP.film_window() == (80, 170, 380, 306)


def test_spike3_cards_can_have_videos():
    assert CP.can_video(SimpleNamespace(arch="a64", label="x"))
    assert not CP.can_video(None)


def test_a_spike3_card_draws_its_videos_as_films(tmp_path):
    import shutil
    import subprocess
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("no ffmpeg")
    project = _project(tmp_path)
    src = str(tmp_path / "v.mp4")
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25", "-t", "2", "-pix_fmt",
                    "yuv420p", "-y", src], check=True)
    CP.save_video(project, 1, src)
    CP.save_ceremony(project, src)
    n1 = CP.clip_entries(project)[0][0] + 1          # the one character with a video, by its char_clip number (from 1)
    result = SimpleNamespace(asset_files=[], lines=[])
    from pinball_decryptor.plugins.stern import mode_write as MW
    text = MW.coop_drawn_into(result, project, str(tmp_path / "scratch"), ffmpeg=ffmpeg)
    lines = text.splitlines()
    films = {line.split()[1]: line.split() for line in lines if line.startswith("drawn_film ")}
    assert set(films) == {CP.DRAWN_FILM % n1, CP.DRAWN_CER_FILM}
    assert "char_clip %d @%s" % (n1, CP.DRAWN_FILM % n1) in lines and "ceremony @%s -" % CP.DRAWN_CER_FILM in lines
    assert sum(line.startswith("char_clip ") for line in lines) == 1      # no video, no film
    got = gfx_set.read(pathlib.Path(result.asset_files[0][1]).read_bytes())
    pics = {p["name"]: p for p in got["pictures"]}
    for name, f in films.items():
        fw, fh, n, cols = (int(v) for v in f[6:10])
        assert n >= CP.DRAWN_FILM_FPS and cols * fw <= pics[name]["w"] <= CP.DRAWN_SHEET_SIDE
        assert -(-n // cols) * fh <= pics[name]["h"]
    # a 2-second video gives at most 2 seconds of frames; the ceremony film fills the glass
    assert int(films[CP.DRAWN_FILM % n1][8]) <= 2 * CP.DRAWN_FILM_FPS
    assert films[CP.DRAWN_CER_FILM][2:6] == ["0", "0", "13600", "7680"]


def test_the_runtime_steps_films_and_routes_at_clips_to_them():
    src = RUNTIME.read_text(encoding="utf-8")
    assert 'if (str_starts(s, "drawn_film ")) { drawn_film_add(s + 11); return; }' in src
    assert src.index('str_starts(s, "drawn_film ")') < src.index('str_starts(s, "drawn ")')
    pub = _runtime_body("static void drawn_publish(void)\n{")
    assert "% f->frames" in pub and "f->drawn++" in pub
    show = _runtime_body("static void coop_clip_show(")
    assert "drawn_film_show(" in show
    assert "drawn_film_show(" in _runtime_body("static void coop_cards_show(")


def test_the_set_cap_is_the_runtimes():
    src = RUNTIME.read_text(encoding="utf-8")
    assert "#define GFX_FILE_MAX     (%dul << 20)" % (CP.DRAWN_SET_MAX >> 20) in src


def test_a_card_kept_smaller_says_so_and_is_drawn_back_up():
    import numpy as np
    art = np.zeros((150, 200, 4), dtype=np.uint8)              # a 300x400 card kept at half its size
    line, = CP.drawn_lines([{"name": "coop_pick_0", "art_rgba": art, "x": 10, "y": 20, "store": 0.5}])
    assert line == "drawn coop_pick_0 100 200 200 3500 0 1000 500"   # the words' default place is the full card's
    add = _runtime_body("static void drawn_add(const char *line)\n{")
    assert "d->store = drawn_num(&p) / 1000.0f;" in add and "d->store > 1) d->store = 1;" in add
    pub = _runtime_body("static void drawn_publish(void)\n{")
    assert "q.scale_x = q.scale_y = d->scale / d->store;" in pub and "d->w / d->store * d->ws" in pub


def test_many_characters_still_fit_the_set(tmp_path):
    project = str(tmp_path / "proj")
    (tmp_path / "proj").mkdir()
    many = [{"name": "HERO%d" % i, "ability": "longer_save"} for i in range(CP.MAX_CHARACTERS)]
    CP.save_characters(project, {"pick": True, "list": many})
    result = SimpleNamespace(asset_files=[], lines=[])
    from pinball_decryptor.plugins.stern import mode_write as MW
    text = MW.coop_drawn_into(result, project, str(tmp_path / "scratch"))
    size = pathlib.Path(result.asset_files[0][1]).stat().st_size
    assert size <= CP.DRAWN_SET_MAX
    kept = [line.split() for line in text.splitlines() if line.startswith("drawn ")]
    if any(len(k) == 9 for k in kept):                          # kept smaller: the Write log says so
        assert any("of their size in the picture set" in line for line in result.lines)
