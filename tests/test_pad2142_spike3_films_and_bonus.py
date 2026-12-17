"""PAD-2142: on Spike 3 the co-op character videos and the awards ceremony video play from film files beside mode.so
that the runtime streams (full quality, up to 2 minutes), and each character's card shows on its teammate's End of
Ball Bonus, as on Spike 2."""
import pathlib
import shutil
import struct
import subprocess
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import gfx_set

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tools/spike2_emu/modes/sdk/pad_mode_runtime.c"


def _body(head):
    src = RUNTIME.read_text(encoding="utf-8")
    body = src[src.index(head):]
    return body[:body.index("\n}\n")]


def _ffmpeg():
    ff = shutil.which("ffmpeg")
    if not ff:
        pytest.skip("no ffmpeg")
    return ff


def _video(tmp_path, ff, seconds=3):
    src = str(tmp_path / "v.mp4")
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30", "-t", str(seconds),
                    "-pix_fmt", "yuv420p", "-y", src], check=True)
    return src


def test_a_film_file_holds_jpeg_frames_in_order(tmp_path):
    ff = _ffmpeg()
    out = str(tmp_path / "f.padfilm")
    n = CP.film_file(_video(tmp_path, ff), out, 200, 100, ff)
    raw = pathlib.Path(out).read_bytes()
    assert raw[:8] == CP.FILM_MAGIC
    w, h, fps, count = struct.unpack_from("<4I", raw, 8)
    assert (w, h, fps, count) == (200, 100, CP.DRAWN_FILM_FPS, n) and 3 * fps - 2 <= n <= 3 * fps + 1
    got = CP.film_read(out)
    assert got["w"] == 200 and len(got["frames"]) == n
    assert all(f[:2] == b"\xff\xd8" for f in got["frames"])


def test_a_film_stops_at_its_limit(tmp_path):
    ff = _ffmpeg()
    out = str(tmp_path / "f.padfilm")
    assert CP.film_file(_video(tmp_path, ff), out, 64, 64, ff, max_seconds=1) <= CP.DRAWN_FILM_FPS + 1


def test_videos_play_for_minutes_now():
    assert CP.DRAWN_FILM_SECONDS == 120


def _bonus_project(tmp_path, with_video):
    from PIL import Image
    project = str(tmp_path / "proj")
    (tmp_path / "proj").mkdir()
    CP.save_characters(project, {"pick": True, "bonus": True, "list": [
        {"name": "BLAZE", "ability": "longer_save"}, {"name": "TIDE", "ability": "addball"},
        {"name": "PLAIN", "ability": "addball"}]})
    pic = str(tmp_path / "p.png")
    Image.new("RGB", (200, 160), (200, 80, 20)).save(pic)
    CP.save_picture(project, 0, pic)
    if with_video:
        CP.save_video(project, 1, with_video)
    return project


def test_each_character_gets_a_bonus_card_on_spike3(tmp_path):
    from pinball_decryptor.plugins.stern import mode_write as MW
    ff = _ffmpeg()
    project = _bonus_project(tmp_path, _video(tmp_path, ff, 2))
    result = SimpleNamespace(asset_files=[], lines=[])
    lines = MW.coop_drawn_into(result, project, str(tmp_path / "s"), ffmpeg=ff).splitlines()
    # BLAZE has a picture (in its card), TIDE a video (playing in its card's portrait), PLAIN neither (no card)
    assert "bonus_card 1 coop_bonus_1 -" in lines
    assert "bonus_card 2 coop_bonus_2 @PadCoopBonusFilm2" in lines
    assert not any(line.startswith("bonus_card 3 ") for line in lines)
    x, y, w, h = CP.bonus_film_window()
    assert "drawn_video PadCoopBonusFilm2 %d %d %d %d %s" % (x * 10, y * 10, w * 10, h * 10, CP.FILM_FILE % 2) in lines
    drawn = {line.split()[1]: line.split() for line in lines if line.startswith("drawn ")}
    sx, sy, sw, sh = CP.bonus_strip()
    assert drawn["coop_bonus_1"][2:4] == [str(sx * 10), str(sy * 10)] and drawn["coop_bonus_1"][7] == "500"
    pics = {p["name"]: p for p in gfx_set.read(pathlib.Path(dict(result.asset_files)[CP.DRAWN_SET]).read_bytes())
            ["pictures"]}
    store = float(drawn["coop_bonus_1"][8]) / 1000 if len(drawn["coop_bonus_1"]) > 8 else 1.0
    assert abs(pics["coop_bonus_1"]["w"] / store * 0.5 - sw) <= 2         # kept at twice its size, drawn at half
    # TIDE's video is one film file, shared by its pick card and its bonus card
    assert [a for a, _ in result.asset_files].count(CP.FILM_FILE % 2) == 1
    assert any("End of Ball Bonus" in line for line in result.lines)


def test_no_bonus_option_means_no_bonus_card(tmp_path):
    from pinball_decryptor.plugins.stern import mode_write as MW
    project = _bonus_project(tmp_path, None)
    chars = CP.load_characters(project)
    chars["bonus"] = False
    CP.save_characters(project, chars)
    text = MW.coop_drawn_into(SimpleNamespace(asset_files=[], lines=[]), project, str(tmp_path / "s"))
    assert "bonus_card" not in text and "coop_bonus_" not in text


def test_the_runtime_shows_the_card_on_the_bonus_events():
    src = RUNTIME.read_text(encoding="utf-8")
    assert 'str_starts(s, "bonus_card ")' in src
    arm = _body("static void bcard_arm(void)\n{")
    for ev in ('"bonus_start"', '"bonus_end"', '"ball_start"', '"game_over"'):
        assert ev in arm
    ev = _body("static void bcard_event(unsigned id)\n{")
    assert "bcard_on()" in ev and "bcard_off(" in ev
    on = _body("static void bcard_on(void)\n{")
    assert "coop_pick_of[coop.turn]" in on and "drawn_film_show(" in on
    assert "if (bcard_armed) bcard_event((unsigned)r[0]);" in src
    assert 'bcard_off("the awards ceremony began")' in _body("static void coop_cer_begin(void)\n{")


def test_the_runtime_streams_films_with_the_games_ffmpeg():
    src = RUNTIME.read_text(encoding="utf-8")
    assert "libavcodec.so.59" in src and "m[6] != 'M' || m[7] != '1'" in src
    # every character's film (shared by its pick and bonus cards) and the ceremony's stream at once
    assert "#define GFX_STREAMS     20" in src and CP.MAX_CHARACTERS + 1 <= 20
    assert "#define DRAWN_FILMS 36 " in src and 2 * CP.MAX_CHARACTERS + 1 <= 36
    assert "glTexSubImage2D" in src or "TexSubImage2D" in src
    show = _body("static int drawn_film_show(const char *name, int on)\n{")
    assert "skipped (late)" in show


def test_the_dialog_lets_spike3_have_the_bonus():
    js = (ROOT / "pinball_decryptor/webui/static/js/tabs/modes_dialogs.js").read_text(encoding="utf-8")
    assert "This game keeps its own End of Ball Bonus" not in js
    assert 'End of Ball Bonus" disabled=${!rows.length}' in js
    assert "seconds play, looped" not in js


def test_sixteen_characters_cards_all_fit_the_runtime(tmp_path):
    from PIL import Image
    from pinball_decryptor.plugins.stern import mode_write as MW
    project = str(tmp_path / "proj")
    (tmp_path / "proj").mkdir()
    CP.save_characters(project, {"pick": True, "bonus": True, "list": [{"name": "H%d" % i, "ability": "addball"}
                                                                        for i in range(CP.MAX_CHARACTERS)]})
    pic = str(tmp_path / "a.png")
    Image.new("RGB", (100, 80), (9, 9, 9)).save(pic)
    for i in range(CP.MAX_CHARACTERS):
        CP.save_picture(project, i, pic)
    text = MW.coop_drawn_into(SimpleNamespace(asset_files=[], lines=[]), project, str(tmp_path / "s"))
    drawn = sum(line.startswith("drawn ") for line in text.splitlines())
    cap = int(RUNTIME.read_text(encoding="utf-8").split("#define DRAWN_MAX", 1)[1].split()[0])
    assert drawn <= cap
