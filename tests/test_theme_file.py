"""Theme files: one theme saved and loaded again (Simon, 2026-12-16).

Simon: "save everything that theme would contain"; "Colour profile information should be saved with the theme. On a
load the saved Themes would be loaded into images and video as well as the theme tab"; "if there are conflicts - ask
user to replace or skip (like a file copy)"; a list of "any missing files - where they should be".
"""
import os

from pinball_decryptor.core import colour_profile as cp, staged_changes
from pinball_decryptor.core.colour_profile import Profile
from pinball_decryptor.plugins.stern import scene_variants as SV, theme_file as TF

PIC = "images/scene_textures/radimg_530x726_90dbdeb2.png"
PIC2 = "images/scene_textures/radimg_530x726_3621969f.png"
CLIP = "video/intro2.mp4"
SLOT = "audio/idx1071.wav"


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def _source(tmp_path):
    """A project with theme 2 "Mono": a picture of its own (Keep size), a color profile on another picture, a black
    and white video look, a clip of its own and music mode 2 "Concrete"."""
    files = tmp_path / "files"
    pic = _write(str(files / "DEST-CARD.png"), b"\x89PNG picture")
    clip = _write(str(files / "tilt.mp4"), b"clip" * 100)
    song = _write(str(files / "concrete.wav"), b"RIFF song")
    p = str(tmp_path / "src")
    os.makedirs(p)
    side = {
        SV.STAGED_KEY: {"names": ["Standard", "Mono"], "on": True, "images": {"2": {PIC: pic}},
                        "keep": {"2": [PIC]}, "video_on": [2], "music": {"2": 2},
                        "clips": {"2": {CLIP: clip}}},
        "image_color_slots": {"@2:" + PIC2: True},
        "image_color_profiles": {"@2:" + PIC2: cp._profile_dict(Profile(name="Warm", saturation=0.5))},
        cp.FILE_PROFILES_KEY["videos"]: {SV.video_key(2): cp._profile_dict(Profile(name="Black and white",
                                                                                     saturation=0.0))},
        "sound_modes": {"names": ["Standard", "Concrete"], "slots": {SLOT: {"2": song}}},
    }
    staged_changes.save(p, side)
    return p, {"pic": pic, "clip": clip, "song": song}


def _empty(tmp_path, name="dst"):
    p = str(tmp_path / name)
    os.makedirs(p)
    staged_changes.save(p, {})
    return p


def test_a_theme_saved_and_loaded_into_another_project_is_whole(tmp_path):
    src, files = _source(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    man = TF.save(src, 2, out)
    assert man["name"] == "Mono" and man["pictures"][0]["file"].startswith("pictures/")
    assert man["inside"] == {"pictures": True, "videos": False, "music": False}   # pictures inside by default
    dst = _empty(tmp_path)
    got = TF.load(dst, out)
    assert got["n"] == 2 and got["name"] == "Mono" and not got["skipped"]
    # the picture is in the project's own folder now, with its Keep size
    pic = SV.set_pictures(dst, 2)[PIC]
    assert pic.startswith(os.path.join(dst, TF.FILES_DIR)) and open(pic, "rb").read() == b"\x89PNG picture"
    assert SV.keeps_size(dst, 2, PIC)
    side = staged_changes.load(dst)
    assert side["image_color_profiles"]["@2:" + PIC2]["name"] == "Warm"
    assert side["image_color_slots"]["@2:" + PIC2] is True
    assert SV.video_look(dst, 2).saturation == 0.0          # the look, switched on
    assert SV.set_clips(dst, 2) == {CLIP: files["clip"]}   # where it was: on this PC, so not missing
    m = SV.music_of(dst, 2)
    assert side["sound_modes"]["names"][m - 1] == "Concrete"
    assert side["sound_modes"]["slots"][SLOT][str(m)] == files["song"]
    assert got["missing"] == []


def test_files_that_are_not_there_are_listed_with_where_they_should_be(tmp_path):
    src, files = _source(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    TF.save(src, 2, out)
    os.remove(files["clip"])
    os.remove(files["song"])
    dst = _empty(tmp_path)
    got = TF.load(dst, out)
    gone = {(x["what"], x["rel"]): x for x in got["missing"]}
    assert set(gone) == {("video", CLIP), ("music", SLOT)}
    assert gone[("video", CLIP)]["path"] == files["clip"]
    assert gone[("video", CLIP)]["folder"] == os.path.dirname(files["clip"])   # the nearest folder that is there


def test_media_go_inside_when_asked(tmp_path):
    src, files = _source(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    TF.save(src, 2, out, videos=True, music=True)
    os.remove(files["clip"])
    os.remove(files["song"])
    dst = _empty(tmp_path)
    got = TF.load(dst, out)
    assert got["missing"] == []
    clip = SV.set_clips(dst, 2)[CLIP]
    assert clip.startswith(os.path.join(dst, TF.FILES_DIR)) and open(clip, "rb").read() == b"clip" * 100


def test_loading_into_a_theme_asks_replace_or_skip(tmp_path):
    src, files = _source(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    TF.save(src, 2, out)
    # the same project: theme 2 already holds all of it, but its clip is another file and its look another profile
    other = _write(str(tmp_path / "files" / "other.mp4"), b"other")
    SV.set_clip(src, 2, CLIP, other)
    side = staged_changes.load(src)
    side[cp.FILE_PROFILES_KEY["videos"]][SV.video_key(2)] = cp._profile_dict(Profile(name="Sepia", saturation=0.3))
    staged_changes.save(src, side)
    info = TF.check(src, out, into=2)
    ids = {c["id"] for c in info["conflicts"]}
    assert {"clip:" + CLIP, "look"} <= ids
    assert "music" not in ids                    # its music mode is the project's own "Concrete": nothing to ask
    got = TF.load(src, out, into=2, answers={"clip:" + CLIP: "replace", "look": "skip"})
    assert SV.set_clips(src, 2)[CLIP] == files["clip"]                       # replaced
    assert SV.video_look(src, 2).saturation == 0.3                             # skipped: the project's stays
    assert "video look" in got["skipped"]


def test_a_new_theme_of_a_name_the_project_has_gets_its_own(tmp_path):
    src, _files = _source(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    TF.save(src, 2, out)
    assert TF.check(src, out)["same_name"] == 2
    got = TF.load(src, out)
    assert got["n"] == 3 and got["name"] == "Mono 2"
    assert TF.free_name(["Standard", "A" * 24], "A" * 24) == "A" * 22 + " 2"


def test_not_a_theme_file_says_so(tmp_path):
    bad = _write(str(tmp_path / "x.padtheme"), b"nope")
    try:
        TF.read(bad)
    except TF.ThemeFileError as e:
        assert "not a theme file" in str(e)
    else:
        raise AssertionError("read a bad file")


def test_pictures_left_out_are_found_where_they_were_or_listed(tmp_path):
    """Simon: "three ticks - graphics, video, audio please" - pictures unticked are named, not carried."""
    src, files = _source(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    man = TF.save(src, 2, out, pictures=False)
    assert "file" not in man["pictures"][0] and man["inside"]["pictures"] is False
    dst = _empty(tmp_path)
    TF.load(dst, out)
    assert SV.set_pictures(dst, 2)[PIC] == files["pic"]      # where it was, on this PC
    os.remove(files["pic"])
    assert [(x["what"], x["rel"]) for x in TF.missing(dst, 2)] == [("picture", PIC)]


def test_a_file_several_clips_use_is_stored_once(tmp_path):
    src, files = _source(tmp_path)
    SV.set_clip(src, 2, "video/intro3.mp4", files["clip"])
    out = str(tmp_path / "Mono.padtheme")
    man = TF.save(src, 2, out, videos=True)
    import zipfile
    assert len([n for n in zipfile.ZipFile(out).namelist() if n.startswith("media/")]) == 1
    assert {c["file"] for c in man["clips"]} == {"media/1_tilt.mp4"}


def test_loading_the_same_theme_again_asks_about_nothing_that_is_the_same(tmp_path):
    """Simon (2026-12-16): the second load asked about a picture that was the same picture under another file name."""
    src, files = _source(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    TF.save(src, 2, out, videos=True)
    dst = _empty(tmp_path)
    got = TF.load(dst, out)
    again = TF.check(dst, out, into=got["n"])
    assert again["conflicts"] == []


def test_a_saved_theme_reads_saved_until_it_changes(tmp_path):
    """Simon: Save "grey if already saved but clickable, orange if not saved"."""
    src, files = _source(tmp_path)
    assert TF.saved(src, 2) == (False, "")
    out = str(tmp_path / "Mono.padtheme")
    TF.save(src, 2, out)
    TF.remember(src, 2, out)
    assert TF.saved(src, 2) == (True, out)
    SV.set_clip(src, 2, "video/intro3.mp4", files["clip"])      # a change: not saved any more
    assert TF.saved(src, 2) == (False, out)
    dst = _empty(tmp_path)
    got = TF.load(dst, out)
    TF.remember(dst, got["n"], out)                             # loaded: as the file holds it
    assert TF.saved(dst, got["n"])[0]


def test_loading_an_old_theme_back_asks_about_what_was_added_since(tmp_path):
    """Simon (2026-12-16): "I changed a video, then loaded the old theme into the existing one - no questions were
    asked" - a clip the theme gained since it was saved is asked about: Replace takes it away, Skip keeps it."""
    src, files = _source(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    TF.save(src, 2, out)
    new = _write(str(tmp_path / "files" / "new.mp4"), b"new")
    SV.set_clip(src, 2, "video/adv_fighter2.mp4", new)
    ids = {c["id"] for c in TF.check(src, out, into=2)["conflicts"]}
    assert "clip-:video/adv_fighter2.mp4" in ids
    TF.load(src, out, into=2, answers={"clip-:video/adv_fighter2.mp4": "skip"})
    assert "video/adv_fighter2.mp4" in SV.set_clips(src, 2)
    TF.load(src, out, into=2, answers={"clip-:video/adv_fighter2.mp4": "replace"})
    assert "video/adv_fighter2.mp4" not in SV.set_clips(src, 2)
    assert SV.set_clips(src, 2) == {CLIP: files["clip"]}      # the file's own stays


def test_entries_named_dot_dot_are_left_out(tmp_path):
    """A theme file with "pictures/.." or "media/." in it (made by hand, or by another zip tool) loads the rest:
    nothing is written above the theme's own folder and nothing tries to replace a folder with a file."""
    import zipfile
    src, _ = _source(tmp_path)
    out = str(tmp_path / "Mono.padtheme")
    TF.save(src, 2, out)
    with zipfile.ZipFile(out, "a") as z:
        z.writestr("pictures/..", b"up one")
        z.writestr("media/.", b"here")
    dst = _empty(tmp_path)
    TF.check(dst, out)
    got = TF.load(dst, out)
    assert got["n"] == 2
    files = os.path.join(dst, TF.FILES_DIR)
    assert all(os.path.isdir(os.path.join(files, d)) for d in os.listdir(files))   # only the theme's folder
    assert sorted(os.listdir(dst)) == sorted(set(os.listdir(dst)))
    assert not any(open(os.path.join(r, f), "rb").read() in (b"up one", b"here")
                   for r, _, fs in os.walk(str(tmp_path)) for f in fs)
