"""PAD-2080: packs that leave out media cut from a movie / album, rebuilt from the owner's own copy.

A made-up 30 s "film" (three looks, two tones over noise) is ripped twice: the modder's rip (bars, 1280x720,
h264, aac, starting 3.2 s in) and the owner's (no bars, 854x364, HEVC at 25 fps, vorbis at 44.1 kHz, the
whole film).  Clips, sounds and a still cut from the modder's rip and put in a mod pack must be left out of
the pack and made again from the owner's rip, at the right place; the modder's own work must stay in.
PAD-2086: a clip, sound or still edited after the cut (caption, greyscale, slow motion, echo, a tone mixed
under) is still found in the film, but must stay in the pack, since a recipe would give back the plain cut.
"""

import hashlib
import json
import os
import subprocess
import zipfile

import numpy as np
import pytest

from pinball_decryptor.core import modpack, own_media as om
from pinball_decryptor.core.audio import find_ffmpeg

FF = find_ffmpeg()
needs_ffmpeg = pytest.mark.skipif(not FF, reason="needs ffmpeg")

SHIFT = 3.2      # the modder's rip starts this far into the owner's


def _ff(*args):
    subprocess.run([FF, "-v", "error", "-nostdin", "-y"] + [str(a) for a in args], check=True)


# --------------------------------------------------------------------------- bits

def test_picture_bits_shrug_off_brightness_and_size():
    rng = np.random.default_rng(1)
    t = rng.integers(0, 255, (1, 9, 9)).astype(np.uint8)
    h, v, act = om._thumb_bits(t)
    brighter = np.clip(t.astype(int) * 0.8 + 30, 0, 255).astype(np.uint8)
    h2, v2, _ = om._thumb_bits(brighter)
    assert act[0]
    assert int(om._popcount(h ^ h2)[0]) + int(om._popcount(v ^ v2)[0]) <= 4
    other = rng.integers(0, 255, (1, 9, 9)).astype(np.uint8)
    h3, v3, _ = om._thumb_bits(other)
    assert int(om._popcount(h ^ h3)[0]) + int(om._popcount(v ^ v3)[0]) > 40


def test_flat_frames_and_silence_are_not_fingerprinted():
    flat = np.full((2, 9, 9), 3, np.uint8)
    assert not om._thumb_bits(flat)[2].any()
    _bits, loud, _prev = om._sound_bits(np.zeros((5, om.om.N_BANDS), np.float32))
    assert not loud.any()


def test_prints_survive_the_recipe():
    rng = np.random.default_rng(2)
    p = om.Prints(om.VIDEO, fps=10.0, h=rng.integers(0, 2 ** 63, 37, dtype=np.uint64),
                  v=rng.integers(0, 2 ** 63, 37, dtype=np.uint64), active=rng.random(37) > 0.3,
                  head=rng.integers(0, 2 ** 63, 30, dtype=np.uint64), head_fps=30.0)
    q = om.Prints.from_json(json.loads(json.dumps(p.to_json())))
    assert (q.h == p.h).all() and (q.v == p.v).all() and (q.active == p.active).all()
    assert (q.head == p.head).all() and q.head_fps == 30.0
    s = om.Prints(om.SOUND, fps=50.0, bits=rng.integers(0, 2 ** 19, 101, dtype=np.uint32),
                  active=np.ones(101, bool))
    r = om.Prints.from_json(s.to_json())
    assert (r.bits == s.bits).all() and len(r) == 101


def test_find_span_finds_a_stretch_by_votes():
    rng = np.random.default_rng(3)
    s = rng.integers(0, 2 ** 63, 5000, dtype=np.uint64)
    q = s[1234:1334].copy()
    flips = rng.integers(0, 64, 100).astype(np.uint64)
    q ^= (np.uint64(1) << flips)                 # one bit in 64 wrong on every frame
    got = om.find_span(q, np.ones(100, bool), s, np.ones(5000, bool), 64)
    assert got and got[0][0] == 1234 and got[0][1] < 0.03
    other = om.find_span(rng.integers(0, 2 ** 63, 100, dtype=np.uint64), np.ones(100, bool),
                         s, np.ones(5000, bool), 64)
    assert not other or other[0][1] > 0.4


def test_sources_words_name_the_film_and_its_length():
    ab = {"sources": [{"name": "Film.mkv", "duration": 5772.0}, {"name": "Song.flac",
                                                                "duration": 201.0}]}
    assert om.sources_words(ab) == ["Film.mkv (1:36:12)", "Song.flac (3:21)"]


def test_count_words_name_each_kind():
    assert om.count_words(["a.mp4"]) == "1 video"
    assert om.count_words(["a.mp4", "b.mov", "c.wav", "d.png"]) == "2 videos, 1 sound and 1 picture"
    assert om.count_words(["x.txt"]) == "no files"


def test_a_failed_file_is_dropped_from_the_manifest():
    data = json.dumps({"files": ["a.mp4", "b.wav"], "file_count": 2}).encode()
    man = json.loads(om._drop_from_manifest(data, {"a.mp4"}))
    assert man["files"] == ["b.wav"] and man["file_count"] == 1


# --------------------------------------------------------------------------- media

@pytest.fixture(scope="module")
def film(tmp_path_factory):
    if not FF:
        pytest.skip("needs ffmpeg")
    d = tmp_path_factory.mktemp("own_media")
    os.environ["PAD_OWN_MEDIA_CACHE"] = str(d / "cache")
    master = d / "master.mkv"
    _ff("-f", "lavfi", "-i", "mandelbrot=s=480x204:r=24,trim=duration=10",
        "-f", "lavfi", "-i", "life=s=120x51:mold=10:r=24:ratio=0.1:seed=7:death_color=#C83232:"
        "life_color=#00ff00,scale=480:204:flags=neighbor,trim=duration=10",
        "-f", "lavfi", "-i", "testsrc2=s=480x204:r=24,hue=H=t,trim=duration=10",
        "-f", "lavfi", "-i", "aevalsrc=0.3*sin(2*PI*(220+180*sin(t*0.7))*t)*abs(sin(t*2.3))"
        "+0.2*sin(2*PI*(660+300*sin(t*1.3))*t)*abs(cos(t*3.1)):s=48000:d=30",
        "-f", "lavfi", "-i", "anoisesrc=d=30:c=pink:a=0.08:r=48000:seed=5",
        "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0,format=yuv420p[v];"
        "[3:a][4:a]amix=inputs=2:normalize=0[a]", "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-crf", "10", "-c:a", "flac", master)
    modder, owner, parts = d / "modder", d / "owner", d / "parts"
    for p in (modder, owner, parts):
        p.mkdir()
    rip = modder / "Film (modder rip).mp4"
    _ff("-ss", SHIFT, "-i", master, "-vf", "scale=1280:544,pad=1280:720:0:88", "-c:v", "libx264",
        "-crf", "20", "-c:a", "aac", "-b:a", "192k", rip)
    _ff("-i", master, "-vf", "scale=854:364", "-r", "25", "-c:v", "libx265", "-crf", "28",
        "-c:a", "libvorbis", "-ar", "44100", owner / "my copy.mkv")
    _ff("-ss", 12.3, "-i", rip, "-t", 5, "-vf", "scale=1360:578,pad=1360:768:0:95", "-r", 30,
        "-c:v", "libx264", "-an", parts / "clip.mp4")
    _ff("-ss", 5.0, "-i", rip, "-t", 3, "-vn", "-ac", 1, "-ar", 44100, "-af", "volume=-6dB",
        "-c:a", "pcm_s16le", parts / "line.wav")
    _ff("-ss", 21.0, "-i", rip, "-t", 2.5, "-vn", "-c:a", "libvorbis", parts / "hit.ogg")
    _ff("-ss", 3.5, "-i", rip, "-frames:v", 1, "-vf", "crop=1280:544:0:88,scale=800:340",
        parts / "still.png")
    _ff("-f", "lavfi", "-i", "cellauto=s=320x200:rule=110", "-frames:v", 1, parts / "own_art.png")
    _ff("-f", "lavfi", "-i", "sine=f=523:d=2", "-c:a", "pcm_s16le", parts / "own_sound.wav")
    _ff("-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=3", "-c:v", "libx264", parts / "own_clip.mp4")
    from PIL import Image
    see_through = Image.open(parts / "still.png").convert("RGBA")
    see_through.putalpha(0)
    see_through.paste((200, 40, 40, 255), (100, 100, 300, 200))
    see_through.save(parts / "cut_out.png")
    return {"dir": d, "modder": str(modder), "owner": str(owner), "parts": parts}


@needs_ffmpeg
def test_clips_are_found_in_another_rip_of_the_film(film):
    lib = om.Library([film["owner"]])
    clip = om.member_prints(str(film["parts"] / "clip.mp4"), om.VIDEO)[0]
    hit = lib.find(clip)
    assert hit is not None and hit.ber < om.VIDEO_BER
    assert abs(lib.refine(hit, clip) - (12.3 + SHIFT)) <= 0.1
    for name, at in (("line.wav", 5.0), ("hit.ogg", 21.0)):
        pr = om.member_prints(str(film["parts"] / name), om.SOUND)[0]
        hit = lib.find(pr)
        assert hit is not None and abs(hit.start - (at + SHIFT)) <= 0.04, name
    still = om.member_prints(str(film["parts"] / "still.png"), om.PICTURE)[0]
    hit = lib.find(still)
    assert hit is not None and abs(hit.start - (3.5 + SHIFT)) <= 0.3


@needs_ffmpeg
def test_own_work_is_not_found(film):
    lib = om.Library([film["modder"]])
    for name, kind in (("own_art.png", om.PICTURE), ("own_sound.wav", om.SOUND),
                       ("own_clip.mp4", om.VIDEO)):
        got = om.member_prints(str(film["parts"] / name), kind)
        assert got is None or lib.find(got[0]) is None, name
    assert om.member_prints(str(film["parts"] / "cut_out.png"), om.PICTURE) is None


def _project(folder, parts):
    """A stand-in project whose stock files are placeholders and whose changes are *parts*."""
    stock = {"video/attract/intro.mp4": "clip.mp4", "audio/speech/line.wav": "line.wav",
             "audio/sfx/hit.ogg": "hit.ogg", "images/title.png": "still.png",
             "images/logo.png": "own_art.png", "audio/sfx/own.wav": "own_sound.wav",
             "video/attract/own.mp4": "own_clip.mp4"}
    lines = []
    for rel in stock:
        p = os.path.join(folder, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"stock " + rel.encode())
        lines.append("%s *./%s" % (hashlib.md5(b"stock " + rel.encode()).hexdigest(), rel))
    with open(os.path.join(folder, ".checksums.md5"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    for rel, part in stock.items():
        with open(os.path.join(parts, part), "rb") as src, \
                open(os.path.join(folder, *rel.split("/")), "wb") as dst:
            dst.write(src.read())
    return stock


@needs_ffmpeg
def test_a_pack_leaves_the_film_out_and_the_owner_gets_it_back(film, tmp_path):
    from pinball_decryptor.core.video import detect_video_info
    proj = tmp_path / "proj"
    stock = _project(str(proj), str(film["parts"]))
    pack = str(tmp_path / "mods.zip")
    modpack.export_mod_pack(str(proj), pack)
    full = os.path.getsize(pack)

    res = om.strip_zip(pack, [film["modder"]])
    assert sorted(res.left_out) == ["audio/sfx/hit.ogg", "audio/speech/line.wav",
                                    "images/title.png", "video/attract/intro.mp4"]
    assert sorted(res.kept) == ["audio/sfx/own.wav", "images/logo.png", "video/attract/own.mp4"]
    assert os.path.getsize(pack) < full / 3
    with zipfile.ZipFile(pack) as z:
        names = set(z.namelist())
        assert "video/attract/intro.mp4" not in names and "images/logo.png" in names
        assert modpack.MANIFEST_NAME in names
    ab = om.about(pack)
    assert ab["count"] == 4 and [s["name"] for s in ab["sources"]] == ["Film (modder rip).mp4"]

    out = str(tmp_path / "rebuilt.zip")
    rb = om.rebuild_zip(pack, out, [film["owner"]])
    assert not rb.missing and sorted(rb.rebuilt) == sorted(res.left_out)
    with zipfile.ZipFile(out) as z:
        assert om.RECIPE not in z.namelist()

    dest = tmp_path / "dest"
    _project(str(dest), str(film["parts"]))
    for rel in stock:                          # back to stock, as a fresh extract would be
        with open(os.path.join(dest, *rel.split("/")), "wb") as f:
            f.write(b"stock " + rel.encode())
    modpack.import_mod_pack(out, str(dest))

    clip = str(dest / "video" / "attract" / "intro.mp4")
    info = detect_video_info(clip)
    assert (info.width, info.height) == (1360, 768) and abs(info.duration - 5.0) < 0.15
    lib = om.Library([str(film["parts"])], want=(om.VIDEO,))
    got = om.member_prints(clip, om.VIDEO)[0]
    hit = lib.find(got)
    assert hit is not None and os.path.basename(lib.entries[hit.index].path) == "clip.mp4"
    assert hit.start < 0.15
    line = om.probe(str(dest / "audio" / "speech" / "line.wav"))
    assert (line.rate, line.channels) == (44100, 1) and line.acodec == "pcm_s16le"
    assert abs(line.duration - 3.0) < 0.05
    want = om._rms_db(str(film["parts"] / "line.wav"))
    assert abs(om._rms_db(str(dest / "audio" / "speech" / "line.wav")) - want) < 1.0
    from PIL import Image
    with Image.open(dest / "images" / "title.png") as im:
        assert im.size == (800, 340)
    with open(dest / "images" / "logo.png", "rb") as a, open(film["parts"] / "own_art.png", "rb") as b:
        assert a.read() == b.read()


@needs_ffmpeg
def test_without_the_film_the_rest_still_imports(film, tmp_path):
    proj = tmp_path / "proj"
    _project(str(proj), str(film["parts"]))
    pack = str(tmp_path / "mods.zip")
    modpack.export_mod_pack(str(proj), pack)
    om.strip_zip(pack, [film["modder"]])
    empty = tmp_path / "nothing"
    empty.mkdir()
    out = str(tmp_path / "rebuilt.zip")
    rb = om.rebuild_zip(pack, out, [str(empty)])
    assert len(rb.missing) == 4 and rb.needed == ["Film (modder rip).mp4"]
    with zipfile.ZipFile(out) as z:
        man = json.loads(z.read(modpack.MANIFEST_NAME))
    assert "video/attract/intro.mp4" not in man["files"] and "images/logo.png" in man["files"]


@needs_ffmpeg
def test_packs_inside_a_pack_are_done_too(film, tmp_path):
    """A shared game file carries its mod pack as a zip inside the zip."""
    proj = tmp_path / "proj"
    _project(str(proj), str(film["parts"]))
    inner = str(tmp_path / "mod_pack.zip")
    modpack.export_mod_pack(str(proj), inner)
    outer = str(tmp_path / "game.zip")
    with zipfile.ZipFile(outer, "w") as z:
        z.writestr("pad_game.json", "{}")
        z.write(inner, "mod_pack.zip")
    res = om.strip_zip(outer, [film["modder"]])
    assert "mod_pack.zip/video/attract/intro.mp4" in res.left_out
    assert om.about(outer)["count"] == 4
    out = str(tmp_path / "rebuilt.zip")
    rb = om.rebuild_zip(outer, out, [film["owner"]])
    assert not rb.missing and len(rb.rebuilt) == 4
    with zipfile.ZipFile(out) as z:
        assert z.read("pad_game.json") == b"{}"
        z.extract("mod_pack.zip", str(tmp_path / "x"))
    with zipfile.ZipFile(tmp_path / "x" / "mod_pack.zip") as z:
        assert "video/attract/intro.mp4" in z.namelist() and om.RECIPE not in z.namelist()


# --------------------------------------------------------------------------- the app

class _Var:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v


class _Stub:
    pass


def _app_stub():
    st = _Stub()
    st.window = _Stub()
    st.msgs = []

    class Q:
        def put(self, m):
            st.msgs.append(m)

    st.msg_queue = Q()
    st.later = []
    st.root = _Stub()
    st.root.after = lambda _ms, fn: st.later.append(fn)
    return st


def test_the_tick_is_off_by_default_and_on_the_tab():
    from pinball_decryptor import app as A
    from pinball_decryptor.webui.tabs import modpack as tab
    assert "pack_own_media_var" in tab.ModPackTab.exports
    src = open(tab.__file__, encoding="utf-8").read()
    assert 'self.var("pack_own_media", "bool", False)' in src
    js = open(os.path.join(os.path.dirname(tab.__file__), "..", "static", "js", "tabs",
                           "modpack.js"), encoding="utf-8").read()
    assert 'k="pack_own_media"' in js and "Off by default." in js
    st = _app_stub()
    assert A.App._pack_own_media(st) is False                 # an older window: no box
    st.window.pack_own_media_var = _Var(True)
    assert A.App._pack_own_media(st) is True


@needs_ffmpeg
def test_export_says_what_was_left_out(film, tmp_path):
    from pinball_decryptor import app as A
    proj = tmp_path / "proj"
    _project(str(proj), str(film["parts"]))
    pack = str(tmp_path / "mods.zip")
    modpack.export_mod_pack(str(proj), pack)
    st = _app_stub()
    assert A.App._strip_own_media(st, pack, None) == ""
    words = A.App._strip_own_media(st, pack, film["modder"])
    assert "Left out: 1 video, 2 sounds and 1 picture, cut from Film (modder rip).mp4." in words
    assert "3 file(s) not found there are in the pack" in words
    empty = tmp_path / "empty"
    empty.mkdir()
    pack2 = str(tmp_path / "mods2.zip")
    modpack.export_mod_pack(str(proj), pack2)
    words = A.App._strip_own_media(st, pack2, str(empty))
    assert "Nothing was left out" in words and "holds every file" in words


@needs_ffmpeg
def test_import_asks_for_the_owners_copy_first(film, tmp_path):
    from pinball_decryptor import app as A
    proj = tmp_path / "proj"
    _project(str(proj), str(film["parts"]))
    pack = str(tmp_path / "mods.zip")
    modpack.export_mod_pack(str(proj), pack)
    om.strip_zip(pack, [film["modder"]])
    st = _app_stub()
    asked = []
    st._ask_own_media = lambda z, d, ab: asked.append((z, d, ab))
    A.App._import_inspect_worker(st, pack, str(proj))
    assert len(st.later) == 1
    st.later[0]()
    assert asked and asked[0][2]["count"] == 4


# ------------------------------------------------- PAD-2086: a clip changed after the cut stays

#: edits a modder makes after cutting a clip: each is still found in the film (the fingerprints
#: shrug off a grade, a caption or a new speed), but its recipe would rebuild the plain cut
_VIDEO_EDITS = {
    "caption.mp4": "drawbox=x=0:y=560:w=1360:h=100:color=black@0.8:t=fill,"
                   "drawbox=x=400:y=590:w=560:h=40:color=white:t=fill",
    "small_text.mp4": "drawbox=x=500:y=600:w=300:h=28:color=white:t=fill",
    "grey.mp4": "hue=s=0",
    "slow.mp4": "setpts=2*PTS",
}
_SOUND_EDITS = {"echo.wav": "aecho=0.8:0.7:120:0.5", "music_under.wav": None}


@pytest.fixture(scope="module")
def edited(film):
    rip = os.path.join(film["modder"], "Film (modder rip).mp4")
    d = film["dir"] / "edited"
    d.mkdir(exist_ok=True)
    for name, vf in _VIDEO_EDITS.items():
        _ff("-ss", 12.3, "-i", rip, "-t", 5, "-vf", "scale=1360:578,pad=1360:768:0:95," + vf,
            "-r", 30, "-c:v", "libx264", "-an", d / name)
    _ff("-ss", 5.0, "-i", rip, "-t", 3, "-vn", "-ac", 1, "-ar", 44100, "-af",
        _SOUND_EDITS["echo.wav"], "-c:a", "pcm_s16le", d / "echo.wav")
    _ff("-ss", 5.0, "-i", rip, "-f", "lavfi", "-i", "sine=f=330:d=3", "-t", 3, "-filter_complex",
        "[0:a]aresample=44100[x];[1:a]volume=0.5[y];[x][y]amix=inputs=2:normalize=0",
        "-ac", 1, "-ar", 44100, "-c:a", "pcm_s16le", d / "music_under.wav")
    _ff("-ss", 5.0, "-i", rip, "-t", 3, "-vn", "-ac", 1, "-ar", 44100, "-af", "volume=6dB",
        "-c:a", "pcm_s16le", d / "louder.wav")
    from PIL import Image, ImageDraw
    im = Image.open(film["parts"] / "still.png").convert("RGB")
    ImageDraw.Draw(im).rectangle((20, 270, 300, 320), fill=(255, 255, 255))
    im.save(d / "caption.png")
    return d


@needs_ffmpeg
def test_a_clip_changed_after_the_cut_stays_in_the_pack(film, edited, tmp_path):
    pack = str(tmp_path / "pack.zip")
    plain = {"plain.mp4": film["parts"] / "clip.mp4", "plain.wav": film["parts"] / "line.wav",
             "plain.png": film["parts"] / "still.png", "louder.wav": edited / "louder.wav"}
    changed = sorted(list(_VIDEO_EDITS) + list(_SOUND_EDITS) + ["caption.png"])
    with zipfile.ZipFile(pack, "w") as z:
        for name, p in plain.items():
            z.write(p, name)
        for name in changed:
            z.write(edited / name, name)
    res = om.strip_zip(pack, [film["modder"]])
    assert sorted(res.left_out) == sorted(plain)          # a louder line is still the line
    assert sorted(res.changed) == changed
    assert sorted(res.kept) == changed
    with zipfile.ZipFile(pack) as z:
        names = set(z.namelist())
        rec = json.loads(z.read(om.RECIPE))
    assert set(changed) <= names and not (set(plain) & names)
    assert sorted(e["member"] for e in rec["entries"]) == sorted(plain)
    assert [e["from"]["source"] for e in rec["entries"]] == [0] * len(plain)
    # the owner still gets every plain cut back from their own rip
    out = str(tmp_path / "rebuilt.zip")
    rb = om.rebuild_zip(pack, out, [film["owner"]])
    assert not rb.missing and sorted(rb.rebuilt) == sorted(plain)


@needs_ffmpeg
def test_only_changed_clips_found_names_no_source(film, edited, tmp_path):
    """A pack whose only find was changed after the cut keeps it and asks the importer for no film."""
    pack = str(tmp_path / "pack.zip")
    with zipfile.ZipFile(pack, "w") as z:
        z.write(edited / "grey.mp4", "grey.mp4")
    res = om.strip_zip(pack, [film["modder"]])
    assert res.changed == ["grey.mp4"] and not res.left_out and not res.sources
    with zipfile.ZipFile(pack) as z:
        assert z.namelist() == ["grey.mp4"]


def test_frame_and_band_checks_tell_noise_from_an_edit():
    rng = np.random.default_rng(3)
    a = rng.integers(0, 255, (6, om._CHECK_H, om._CHECK_W, 3), dtype=np.uint8)
    # a re-encode: a little noise everywhere, and fine detail a pixel to the side
    noisy = np.clip(a.astype(int) + rng.integers(-12, 13, a.shape), 0, 255).astype(np.uint8)
    assert om.frames_differ(a, noisy) == 0.0
    assert om.frames_differ(a, np.roll(a, 1, axis=2)) == 0.0
    boxed = a.copy()
    boxed[:, 80:100, 40:150] = 255                        # a caption box
    assert om.frames_differ(boxed, a) == 1.0
    assert om.frames_differ(a, a[:0]) == 1.0
    s = rng.normal(-40, 8, (200, 20)).astype(np.float32)
    assert om.sounds_differ(s, s - 6.0) == 0.0            # louder all over is the same sound
    tone = s.copy()
    tone[:, 4] += 25                                      # a tone mixed under it
    tone[:, 9] += 25
    assert om.sounds_differ(tone, s) > 0.5
    assert om.sounds_differ(s, s[:150]) == 1.0            # a rebuild a second short


@needs_ffmpeg
def test_export_names_what_it_kept_as_changed(film, edited, tmp_path):
    from pinball_decryptor import app as A
    proj = tmp_path / "proj"
    _project(str(proj), str(film["parts"]))
    import shutil
    shutil.copyfile(edited / "grey.mp4", proj / "video" / "attract" / "intro.mp4")
    pack = str(tmp_path / "mods.zip")
    modpack.export_mod_pack(str(proj), pack)
    st = _app_stub()
    words = A.App._strip_own_media(st, pack, film["modder"])
    assert "Left out: 2 sounds and 1 picture, cut from Film (modder rip).mp4." in words
    assert ("1 file(s) you changed after cutting them (a caption, a colour grade, a new speed) "
            "stay in the pack as you made them.") in words
    assert "3 file(s) not found there are in the pack" in words
