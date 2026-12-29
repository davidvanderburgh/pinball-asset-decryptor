"""PAD-2667 The cutting room: parts of films, clips and pictures joined into one clip for a slot."""
import json
import os
import random
import shutil
import subprocess
import threading
import time

import pytest

from pinball_decryptor.core import checksums, clip_cut, cutting_room, film_picture, original_match, staged_changes, still_clip, video
from tests.test_pad2344_clip_cut import _clip, _ff, _frame, _has_sound, _makers, _near, _real_project
from tests.test_webui_video import _project, _rels, _scan, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")
pytestmark = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")
SLOT = (320, 240)
RED, GREEN, BLUE, BLACK = (255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 0, 0)


@pytest.fixture(autouse=True)
def _own_cache(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("PAD_DRAFT_CACHE", str(tmp_path_factory.mktemp("rooms")))


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    """Two clips of other sizes, rates and sounds, and a picture: red, green and blue."""
    from PIL import Image
    d = tmp_path_factory.mktemp("media")
    _ff("-f", "lavfi", "-i", "color=red:s=640x360:r=24000/1001:d=4,format=gbrp", "-f", "lavfi", "-i", "sine=f=440:d=4",
        "-c:v", "ffv1", "-c:a", "pcm_s16le", d / "Red film.mkv")
    _ff("-f", "lavfi", "-i", "color=lime:s=300x200:r=25:d=3,format=gbrp", "-c:v", "ffv1", d / "Green clip.mkv")
    Image.new("RGB", (400, 100), BLUE).save(d / "Blue picture.png")
    return [str(d / n) for n in ("Red film.mkv", "Green clip.mkv", "Blue picture.png")]


def _facts(*sources):
    return {s: cutting_room.read(s) for s in sources}


def _part(source, start=0.0, end=1.0, **more):
    return {"source": source, "start": start, "end": end, "box": [0, 0, 0, 0], **more}     # a box that never works: the largest


def _recipe(slot, *parts):
    facts = _facts(*{p["source"] for p in parts})
    return cutting_room.clean({"parts": list(parts)}, slot, facts.get), facts


def _frames(path):
    out = subprocess.run([video.find_ffmpeg(), "-v", "error", "-i", path, "-map", "0:v", "-f", "framecrc", "-"],
                         stdout=subprocess.PIPE, check=True).stdout.decode()
    return sum(1 for ln in out.splitlines() if ln and ln[0] != "#")


def _made(tmp_path, slot, fps, *parts, **more):
    recipe, facts = _recipe(slot, *parts)
    path = str(tmp_path / "out.mp4")
    assert cutting_room.render(recipe["parts"], facts, slot, fps, path, **more)
    return path


# --------------------------------------------------------------------- the clip
@pytest.mark.parametrize("slot,fps", [((1360, 768), 29.97), ((128, 32), 30), (SLOT, 24), ((720, 540), 60), ((640, 480), 23.976)])
def test_three_parts_two_fades_and_a_title(tmp_path, media, slot, fps):
    red, green, blue = media
    path = _made(tmp_path, slot, fps, _part(red, .5, 2.5, words={"text": "GO"}), _part(green, 0, 2, join="fade", fade=.5),
                 _part(blue, 0, 1.5, join="fade", fade=.5))
    rate = still_clip.shape(slot, fps, 1, slot)[2]
    n = round(2 * rate) * 2 + round(1.5 * rate) - 2 * round(.5 * rate)
    assert abs(_frames(path) - n) <= 1 and video.probe_video_duration(path) == pytest.approx(4.5, abs=.05)
    w, h, at = _frame(path, .2)
    assert (w, h) == slot and abs(video.detect_video_info(path).fps - float(rate)) < .02
    _near(at(.5, .3), RED, 14)
    _near(_frame(path, 2.6)[2](.5, .3), GREEN, 14)
    _near(_frame(path, 4.2)[2](.5, .3), BLUE, 14)
    _near(_frame(path, 1.75)[2](.5, .3), (127, 127, 0), 26)         # half way in a fade
    _near(_frame(path, 3.25)[2](.5, .3), (0, 127, 127), 26)
    # the words are there, and only on their own part
    def white(t):
        pixel = _frame(path, t)[2]
        return sum(min(pixel(x / 200, y / 40)) > 200 for x in range(200) for y in range(28, 40))
    assert white(.2) > 20 and white(2.6) == 0 and white(4.2) == 0


def test_a_cut_is_between_two_frames(tmp_path, media):
    path = _made(tmp_path, SLOT, 30, _part(media[0], 0, 1), _part(media[1], 0, 1), _part(media[2], 0, 1))
    assert _frames(path) == 90
    for t, color in ((29.4 / 30, RED), (30.4 / 30, GREEN), (59.4 / 30, GREEN), (60.4 / 30, BLUE)):
        _near(_frame(path, t - .5 / 30)[2](.5, .5), color, 14)


def test_the_moment_the_box_and_the_whole_picture(tmp_path):
    clip = _clip(tmp_path / "grows.mkv")                            # red grows to the right, blue by 50 every second
    path = _made(tmp_path, SLOT, 20, _part(clip, 3, 4), {"source": clip, "start": 1, "end": 2, "box": None},
                 {"source": clip, "start": 2, "end": 3, "box": [.25, .25, .375, .5]})
    _near(_frame(path, .1)[2](.5, .5), (127, 127, 150), 12)
    at = _frame(path, 1.1)[2]
    _near(at(.9, .5), (230, 127, 50), 12)
    _near(at(.5, .03), BLACK, 6)                                    # bars, as 16:9 does not fill 4:3
    _near(_frame(path, 2.1)[2](.9, .9), (255 * (.25 + .9 * .375), 255 * .7, 100), 12)


@pytest.mark.parametrize("picks,loud", [((1, 2), False), ((0, 2), True), ((1, 0), True)])
def test_the_sound_is_as_long_as_the_picture(tmp_path, media, picks, loud):
    path = _made(tmp_path, SLOT, 30, *[_part(media[i], 0, 1.5, join="fade") for i in picks])
    assert _has_sound(path) is loud
    if loud:
        raw = subprocess.run([video.find_ffmpeg(), "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                             stdout=subprocess.PIPE, check=True).stdout
        import numpy as np
        wave = np.abs(np.frombuffer(raw, "<i2").astype(int))
        assert len(wave) / 8000 == pytest.approx(2.5, abs=.06)
        first, last = wave[:6000].max(), wave[-6000:].max()
        assert (first > 1000, last > 1000) == ((True, False) if picks[0] == 0 else (False, True))


def test_a_part_with_its_sound_off(tmp_path, media):
    assert not _has_sound(_made(tmp_path, SLOT, 30, _part(media[0], sound=False), _part(media[1])))


def test_see_through_only_where_the_slot_is(tmp_path, media):
    from PIL import Image
    im = Image.new("RGBA", (320, 240), (255, 255, 0, 0))
    im.paste((255, 0, 0, 255), (0, 0, 160, 240))
    im.save(tmp_path / "half.png")
    half = str(tmp_path / "half.png")
    recipe, facts = _recipe(SLOT, _part(half), _part(half, join="fade"))
    for alpha in (True, False):
        path = str(tmp_path / ("a.mov" if alpha else "b.mp4"))
        assert cutting_room.render(recipe["parts"], facts, SLOT, 30, path, slot_alpha=alpha)
        assert bool(video.detect_video_info(path).has_alpha) is alpha
        raw = subprocess.run([video.find_ffmpeg(), "-v", "error", "-ss", "0.75", "-i", path, "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "rgba", "-"], stdout=subprocess.PIPE, check=True).stdout
        left, right = (tuple(raw[4 * (120 * 320 + x):][:4]) for x in (80, 240))
        _near(left, (255, 0, 0, 255), 14)                           # in the middle of the fade: no darker for the clear parts
        _near(right[3:] if alpha else right, (0,) if alpha else (0, 0, 0, 255), 14)


def test_a_part_that_ends_after_its_source_is_held(tmp_path, media):
    recipe, facts = _recipe(SLOT, _part(media[1], 2, 3))
    recipe["parts"][0]["end"] = 5
    path = str(tmp_path / "o.mp4")
    assert cutting_room.render(recipe["parts"], facts, SLOT, 30, path) and _frames(path) == 90
    _near(_frame(path, 2.8)[2](.5, .5), GREEN, 14)


@pytest.mark.skipif(not (video.find_ffmpeg() and film_picture.can_convert()), reason="this ffmpeg has no zscale")
def test_an_hdr_film_comes_out_in_ordinary_colors(tmp_path, media):
    hdr = tmp_path / "hdr.mkv"
    try:
        _ff("-f", "lavfi", "-i", "color=gray:s=320x240:r=24:d=1,format=yuv420p10le,setparams="
            "color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc:range=tv", "-c:v", "libx265", "-x265-params", "log-level=none",
            "-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc", hdr)
    except subprocess.CalledProcessError:
        pytest.skip("this ffmpeg has no x265")
    assert cutting_room.read(str(hdr))["hdr"] == "smpte2084"
    path = _made(tmp_path, SLOT, 24, _part(str(hdr)), _part(media[0], join="fade"))
    assert min(_frame(path, .1)[2](.5, .5)) > 150                   # 92 nits: near a machine's white, and not a flat gray
    _near(_frame(path, 1.2)[2](.5, .5), RED, 14)


def test_stopping_and_failing_leave_nothing(tmp_path, media, monkeypatch):
    recipe, facts = _recipe(SLOT, _part(media[0]), _part(media[2]))
    room = tmp_path / "Cutting room"
    assert cutting_room.save(recipe, facts, SLOT, 30, str(tmp_path), "Intro", cancelled=lambda: True) is None
    assert os.listdir(room) == []
    monkeypatch.setattr(clip_cut, "_run", lambda *a, **k: (False, "it broke"))
    with pytest.raises(cutting_room.RoomError, match="it broke"):
        cutting_room.save(recipe, facts, SLOT, 30, str(tmp_path), "Intro")
    assert os.listdir(room) == []
    with pytest.raises(cutting_room.RoomError, match="Add a film"):
        cutting_room.save({"parts": []}, {}, SLOT, 30, str(tmp_path), "Intro")


def test_the_preview_is_small_and_kept(tmp_path, media):
    slot = (1360, 768)
    recipe, facts = _recipe(slot, _part(media[0]), _part(media[1], join="fade"))
    path = cutting_room.preview(recipe["parts"], facts, slot, 30)
    assert _frame(path)[:2] == (640, 362) and _frames(path) == 45
    was = os.stat(path).st_ino, os.path.getsize(path)
    assert cutting_room.preview(recipe["parts"], facts, slot, 30) == path and (os.stat(path).st_ino, os.path.getsize(path)) == was
    recipe["parts"][1]["words"]["text"] = "NEW"
    assert cutting_room.preview(recipe["parts"], facts, slot, 30) != path


# --------------------------------------------------------------------- the words
@pytest.mark.parametrize("place", cutting_room.PLACES)
@pytest.mark.parametrize("text", ["A", "ONE MORE BALL", "W" * 40, "怪獣 Ünïcode"])
@pytest.mark.parametrize("size", [(1360, 768), (128, 32)])
def test_the_words_fit_the_picture(place, text, size):
    if size[0] < 200 and len(text) > 20:
        text = "WAVE COMPLETED"                                     # 40 of them have no room there at any size
    im = cutting_room.title({"text": text, "place": place, "size": "large" if size[1] > 99 else "small", "color": "#ffcc00"}, size)
    left, top, right, bottom = im.getchannel("A").getbbox()
    assert im.size == size and left > 0 and right < size[0] and top >= 0 and bottom <= size[1]
    assert abs((left + right) / 2 - size[0] / 2) <= 2
    middle = (top + bottom) / 2 / size[1]
    assert {"top": middle < .5, "middle": .3 < middle < .7, "bottom": middle > .5}[place]


def test_no_words_no_picture():
    assert cutting_room.title({"text": "", "place": "top", "size": "small", "color": "#ffffff"}, SLOT) is None


# --------------------------------------------------------------------- the recipe
def test_any_recipe_is_made_whole():
    facts = {"a": {"kind": "clip", "seconds": 4.0, "w": 640, "h": 360}, "p": {"kind": "picture", "seconds": 0, "w": 10, "h": 10}}
    got = cutting_room.clean({"parts": [
        {"id": 3, "source": "a", "start": 9, "end": 1, "box": [2, 2, 1, 1], "join": "wipe", "fade": "x",
         "words": {"text": "  two\n lines ", "place": "left", "color": "red"}},
        {"id": 3, "source": "p", "start": 2, "end": 7, "box": None, "join": "fade", "fade": 99},
        {"source": "gone", "start": 1, "end": 500, "box": [0, 0, .5, .5]}, None, {"source": 4}, {}]}, SLOT, facts.get)["parts"]
    a, p, gone = got
    assert len({x["id"] for x in got}) == 3
    assert (a["start"], a["end"]) == (3.9, 4.0) and a["box"] == list(clip_cut.largest_box((640, 360), SLOT)) and a["join"] == "cut"
    assert a["words"] == {"text": "two lines", "place": "bottom", "size": "medium", "color": "#ffffff"}
    assert (p["start"], p["end"], p["box"], p["fade"]) == (0, 5, None, 5.0)
    assert (gone["start"], gone["end"], gone["box"]) == (1, 500, [0, 0, .5, .5])
    assert cutting_room.clean(None, SLOT, facts.get) == cutting_room.clean({"parts": 3}, SLOT, facts.get) == {"v": 1, "parts": []}
    assert len(cutting_room.clean({"parts": [{"source": "a"}] * 50}, SLOT, facts.get)["parts"]) == cutting_room.MOST


def test_two_fades_never_meet_in_a_part():
    part = lambda s, join="fade", fade=1.0: {"start": 0, "end": s, "join": join, "fade": fade}         # noqa: E731
    assert cutting_room.lengths([part(2), part(1), part(2)], 30) == ([60, 30, 60], [0, 29, 0], 121)
    assert cutting_room.lengths([part(2), part(2, "cut"), part(2)], 30) == ([60, 60, 60], [0, 0, 30], 150)
    assert cutting_room.lengths([], 30) == ([], [], 0)


def test_fades_that_do_not_fit_still_make_a_clip(tmp_path, media):
    path = _made(tmp_path, SLOT, 30, *[_part(media[i % 3], 0, .2, join="fade", fade=5) for i in range(5)])
    recipe, _f = _recipe(SLOT, *[_part(media[i % 3], 0, .2, join="fade", fade=5) for i in range(5)])
    assert _frames(path) == cutting_room.lengths(recipe["parts"], 30)[2]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_page_counts_as_the_app_does(tmp_path):
    rnd = random.Random(7)
    cases = []
    for _ in range(300):
        parts = [{"start": 0, "end": round(rnd.uniform(.1, 6), 4), "join": rnd.choice(["cut", "fade"]), "fade": round(rnd.uniform(.1, 5), 3)}
                 for _ in range(rnd.randint(0, 8))]
        rate = still_clip.shape(SLOT, rnd.choice([23.976, 24, 25, 29.97, 30, 60]), 1, SLOT)[2]
        long, fades, total = cutting_room.lengths(parts, rate)
        cases.append({"parts": parts, "rate": float(rate), "want": {"long": long, "fades": fades, "total": total}})
    shutil.copy(os.path.join(JS, "core", "cutroom.js"), tmp_path / "cutroom.mjs")
    (tmp_path / "cases.json").write_text(json.dumps(cases))
    (tmp_path / "t.mjs").write_text("""
import assert from "node:assert"; import fs from "node:fs";
import { filled, lengths, moved, starts } from "./cutroom.mjs";
for (const c of JSON.parse(fs.readFileSync(new URL("./cases.json", import.meta.url)))) {
  assert.deepEqual(lengths(c.parts, c.rate), c.want);
  const at = starts(c.want);
  if (at.length) assert.equal(at[at.length - 1] + c.want.long[at.length - 1], c.want.total);
}
assert.deepEqual(moved([1, 2, 3, 4], 0, 2), [2, 3, 1, 4]); assert.deepEqual(moved([1, 2, 3, 4], 3, 0), [4, 1, 2, 3]);
const p = (kind, start, end, seconds) => ({ kind, start, end, seconds, join: "cut", fade: 0.5 });
const total = (parts) => lengths(parts, 30).total / 30, fill = (parts) => filled(parts, 5, 30, (x) => (x.kind === "picture" ? 600 : x.seconds));
assert.equal(total(fill([p("clip", 0, 2, 9), p("picture", 0, 1)])), 5);
assert.equal(total(fill([p("clip", 0, 2, 2.1), p("picture", 0, 1)])), 5);        // the picture gives what the clip cannot
assert.equal(total(fill([p("picture", 0, 1), p("clip", 0, 2, 2.1)])), 5);
assert.equal(total(fill([p("clip", 0, 7, 9), { ...p("clip", 0, 1, 9), join: "fade" }, p("picture", 0, 3)])), 5);
assert.equal(total(fill([p("clip", 0, 2, 9), p("picture", 0, 6)])), 5);
assert.deepEqual(fill([p("clip", 1, 2, 2.5)])[0].end, 2.5);     // no more of the clip than there is
""")
    subprocess.run(["node", str(tmp_path / "t.mjs")], check=True)


# --------------------------------------------------------------------- kept in the project
def test_a_moved_project_finds_its_parts(tmp_path, media):
    old, new = tmp_path / "old", tmp_path / "new"
    (old / "Recorded clips").mkdir(parents=True)
    inside = str(shutil.copy(media[1], old / "Recorded clips" / "mine.mkv"))
    recipe, facts = _recipe(SLOT, _part(media[0]), _part(inside, 0, 1, join="fade", words={"text": "Hi"}))
    path = cutting_room.save(recipe, facts, SLOT, 30, str(old), "Intro")
    again = cutting_room.save(recipe, facts, SLOT, 30, str(old), "Intro")
    assert [os.path.basename(p) for p in (path, again)] == ["Intro (joined).mp4", "Intro (joined) 2.mp4"]
    cutting_room.save_draft(str(old), "video/a.mp4", recipe)
    shutil.move(str(old), str(new))
    want = [os.path.normpath(media[0]), str(new / "Recorded clips" / "mine.mkv")]
    got = cutting_room.find(str(new), str(new / "Cutting room" / "Intro (joined).mp4"))
    assert [p["source"] for p in got["parts"]] == want and got["parts"][1]["words"]["text"] == "Hi"
    assert [p["source"] for p in cutting_room.draft(str(new), "video/a.mp4")["parts"]] == want
    os.remove(want[1])                                              # a part that is gone is still in the recipe
    assert len(cutting_room.find(str(new), str(new / "Cutting room" / "Intro (joined).mp4"))["parts"]) == 2
    cutting_room.save_draft(str(new), "video/a.mp4", None)
    assert cutting_room.draft(str(new), "video/a.mp4") is None and cutting_room.find(str(new), media[0]) is None
    (new / "Cutting room" / cutting_room.INDEX).write_text("[]")
    assert cutting_room.find(str(new), str(new / "Cutting room" / "Intro (joined).mp4")) is None


def test_the_folder_is_not_the_games():
    name = checksums.CUTTING_ROOM_DIR
    assert name in checksums.NON_ASSET_DIRS and name in staged_changes.OWN_DIRS and name in original_match._EXTRACT_SKIP


# --------------------------------------------------------------------- the window
def _tab(w):
    return w.window.service("video")


def _room(w):
    return w.state("video").get("cut_room")


def _still(w, more=lambda r: True):
    """The open window, once it has read its files and made its preview."""
    return _wait(w, lambda st: (lambda r: r and not r["busy"] and not r["play"]["busy"] and r["seq"] and more(r))(st.get("cut_room")))["cut_room"]


def _asks(monkeypatch, tab, *paths):
    monkeypatch.setattr(tab, "_cr_ask", lambda multiple: list(paths))


@pytest.mark.parametrize("mfr", _makers())
def test_the_cutting_room_on_every_maker(tmp_path, monkeypatch, media, mfr):
    where = {"pedretti": "update/pinball/assets/fh2/videos/%s.mp4", "bof": "video/%s.ogv"}.get(mfr, "video/%s.mp4")
    folder = _real_project(tmp_path, [where % n for n in "ab"])
    with web_app(tmp_path, mfr=mfr, era="spike2" if mfr == "stern" else None) as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        assert w.call("video.row_menu", [rel])["cut"] is True
        assert w.call("video.room_open", rel) is True
        shown = _still(w)
        assert (shown["rel"], shown["sw"], shown["sh"], shown["rate"], shown["parts"], shown["error"]) == (rel, 320, 240, 20, [], "")
        assert shown["stock"] == pytest.approx(2, abs=.05)
        assert "first" in w.call("video.room_use")
        _asks(monkeypatch, tab, *media)
        assert w.call("video.room_add", 0) is True
        shown = _still(w, lambda r: len(r["parts"]) == 3 and r["play"]["path"])
        parts = shown["parts"]
        assert [p["source"] for p in parts] == [os.path.normpath(m) for m in media] and shown["pick"] == parts[0]["id"]
        assert [p["kind"] for p in parts] == ["clip", "clip", "picture"]
        for p in parts:                                     # half a second each, the last one fades in
            p["end"] = p["start"] + .5
        parts[2].update(join="fade", fade=.25)
        parts[1]["words"].update(text="Hello")
        assert w.call("video.room_change", parts) is True
        old = shown["play"]["path"]
        _still(w, lambda r: r["play"]["path"] != old)
        assert w.call("video.room_use") is True
        _wait(w, lambda st: not st.get("cut_room") and tab._assign.get(rel))
        path = tab._assign[rel]
        name = os.path.splitext(os.path.basename(rel))[0]
        assert path == os.path.join(str(folder), "Cutting room", name + " (joined).mp4")
        about = cutting_room.read(path)
        assert (about["w"], about["h"]) == (320, 240) and about["seconds"] == pytest.approx(1.25, abs=.03)

        assert w.call("video.room_open", rel) is True       # again: the parts, their order and the words are back
        again = _still(w, lambda r: len(r["parts"]) == 3)["parts"]
        assert [(p["source"], p["end"], p["join"], p["words"]["text"]) for p in again] == [
            (p["source"], p["end"], p["join"], p["words"]["text"]) for p in parts]
        w.call("video.room_change", again[::-1])            # and changed again
        _still(w, lambda r: r["parts"][0]["kind"] == "picture")
        assert w.call("video.room_use") is True
        _wait(w, lambda st: not st.get("cut_room") and tab._assign.get(rel) != path)
        w.call("video.undo")
        _wait(w, lambda st: tab._assign.get(rel) == path)
        w.call("video.undo")
        _wait(w, lambda st: not tab._assign.get(rel))


def test_parts_that_were_not_used_are_kept(tmp_path, monkeypatch, media):
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        rel, other = _rels(_scan(w, folder))[:2]
        tab = _tab(w)
        w.call("video.room_open", rel)
        _still(w)
        _asks(monkeypatch, tab, media[0], media[2])
        w.call("video.room_add", 0)
        parts = _still(w, lambda r: len(r["parts"]) == 2)["parts"]
        w.call("video.room_close")
        assert _room(w) is None and not tab._assign.get(rel)
        w.call("video.room_open", other)
        assert _still(w)["parts"] == []                     # each slot has its own
        w.call("video.room_open", rel)
        assert _still(w, lambda r: r["parts"])["parts"] == parts
        w.call("video.room_change", [])                     # Start over
        w.call("video.room_close")
        w.call("video.room_open", rel)
        assert _still(w)["parts"] == []


def test_a_file_that_moved_is_asked_for(tmp_path, monkeypatch, media):
    folder, mine = _real_project(tmp_path), tmp_path / "mine"
    mine.mkdir()
    was = os.path.normpath(shutil.copy(media[0], mine / "Film.mkv"))
    with web_app(tmp_path, mfr="jjp") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        w.call("video.room_open", rel)
        _still(w)
        _asks(monkeypatch, tab, was, media[2])
        w.call("video.room_add", 0)
        parts = _still(w, lambda r: len(r["parts"]) == 2)["parts"]
        w.call("video.room_close")
        now = str(mine / "Moved.mkv")
        os.rename(was, now)
        w.call("video.room_open", rel)
        shown = _still(w, lambda r: r["parts"])
        assert shown["sources"][was]["missing"] and shown["sources"][was]["name"] == "Film.mkv"
        assert w.call("video.room_use") == "Film.mkv is missing. Find it, or take its part out."
        _asks(monkeypatch, tab, now)
        assert w.call("video.room_find", parts[0]["id"]) is True
        shown = _still(w, lambda r: r["parts"][0]["source"] == now)
        assert not shown["sources"][now]["missing"] and shown["play"]["path"]
        assert (shown["parts"][0]["start"], shown["parts"][0]["end"]) == (parts[0]["start"], parts[0]["end"])


def test_files_that_cannot_be_read_and_unknown_files(tmp_path, monkeypatch, media):
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"nothing" * 50)
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        w.call("video.room_open", rel)
        _still(w)
        _asks(monkeypatch, tab, str(junk), media[1])
        w.call("video.room_add", 0)
        shown = _still(w, lambda r: r["parts"])
        assert "junk.mp4" in shown["error"] and [p["source"] for p in shown["parts"]] == [os.path.normpath(media[1])]
        w.call("video.room_change", [dict(shown["parts"][0], source=str(junk))])        # only files picked in the window
        assert _room(w)["parts"] == []


def test_closed_while_it_saves_leaves_nothing(tmp_path, monkeypatch, media):
    folder = _real_project(tmp_path)
    go, real = threading.Event(), cutting_room.save

    def slow(*a, **k):
        go.wait(20)
        return real(*a, **k)
    monkeypatch.setattr(cutting_room, "save", slow)
    with web_app(tmp_path, mfr="jjp") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        w.call("video.room_open", rel)
        _still(w)
        _asks(monkeypatch, tab, media[0])
        w.call("video.room_add", 0)
        _still(w, lambda r: r["parts"])
        assert w.call("video.room_use") is True
        assert _room(w)["saving"] and w.call("video.room_change", []) is False
        w.call("video.room_close")
        go.set()
        for t in threading.enumerate():
            if t.name.startswith("pad-cutting-room-save"):
                t.join(30)
        time.sleep(.3)
        assert not tab._assign.get(rel)
        made = folder / "Cutting room"
        assert not made.exists() or not [n for n in os.listdir(made) if not n.startswith(".")]
        w.call("video.room_open", rel)
        assert len(_still(w, lambda r: r["parts"])["parts"]) == 1


def test_a_long_film_is_shown_a_stretch_at_a_time(tmp_path, monkeypatch):
    film = str(tmp_path / "Long.mp4")
    _ff("-f", "lavfi", "-i", "testsrc=s=320x180:r=5:d=400", "-c:v", "libx264", "-preset", "ultrafast", "-g", "25", film)
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        w.call("video.room_open", rel)
        _still(w)
        _asks(monkeypatch, tab, film)
        w.call("video.room_add", 0)
        part = _still(w, lambda r: r["parts"])["parts"][0]
        w.call("video.room_change", [dict(part, start=200, end=202)])
        assert w.call("video.room_part", part["id"]) is True
        clip = _wait(w, lambda st: (lambda c: c and not c["busy"])((st.get("cut_room") or {}).get("clip")))["cut_room"]["clip"]
        assert not clip["error"] and clip["film"] == pytest.approx(400, abs=.5)
        assert clip["at"] == pytest.approx(170, abs=.5) and clip["seconds"] == pytest.approx(62, abs=1)
        assert (clip["w"], clip["h"]) == (320, 180) and os.path.isfile(clip["path"])
