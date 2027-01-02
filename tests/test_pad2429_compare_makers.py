"""PAD-2429: Compare projects, Merge and packs on every maker's projects, not only Stern's."""
import json
import os
import shutil
import wave
import zipfile

import numpy as np
import pytest
from PIL import Image

from pinball_decryptor.core import (project_compare as PC, project_layout as PL, project_merge as PM, project_pack as PP,
                                    project_parts as parts, registry, staged_changes, text_manifest)

registry.load_plugins()
MAKERS = sorted(m.key for m in registry.all_manufacturers() if PL.offered(m) and m.key != PL.STERN)
#: where a maker's Extract puts what its tabs can replace, when it is not simply anywhere in the project
TOPS = {"williams": "attack_from_mars", "bof": "_EDITABLE ASSETS", "spooky": "_extracted_assets"}
KINDS = ("pictures", "text", "video", "audio", "service")


@pytest.fixture(autouse=True)
def _no_leftovers():
    PL._HINTS.clear()
    PL._LABELS.clear()
    yield
    PL._HINTS.clear()


def _pic(path, color, size=(24, 16)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new("RGBA", size, color).save(path)


def _tone(path, hz, secs=0.5):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes((np.sin(np.arange(int(22050 * secs)) * hz * 6.283 / 22050) * 9000).astype("<i2").tobytes())


def _places(maker):
    caps, top = registry.get_manufacturer(maker).capabilities, TOPS.get(maker, "game")
    clip = ".ogv" if maker == "bof" else ".mp4"
    pics = top + "/pics"
    if maker == "williams":                             # PAD-2782: the folder its Images tab lists
        pics = top + "/pictures"
    if maker == "spooky":
        from pinball_decryptor.plugins.spooky.unity import TEXTURES_DIR
        pics = "_extracted_assets/" + TEXTURES_DIR
    if maker == "pedretti":                              # as the Totan remake has them, which has no clips
        return (["pictures/a/logo.png", "pictures/b/logo.png", "pictures/ball.png"],
                ["sounds/a/hit.wav", "sounds/b/hit.wav"], [])
    if maker == "pinball2000":                           # sounds only, all in the Extract's one folder
        from pinball_decryptor.plugins.pinball2000.manufacturer import AUDIO_DIR
        return [], ["%s/%s/hit.wav" % (AUDIO_DIR, d) for d in "ab"], []
    if maker in ("data_east", "sega"):                   # sounds only, read from the chips (PAD-2712)
        return [], ["audio/%s/hit.wav" % d for d in ("songs", "sounds")], []
    if maker == "capcom":
        return [], ["audio/%s/hit.wav" % d for d in "ab"], []
    clips = "game/clips" if maker == "spooky" else top + "/clips"
    return (["%s/%s/logo.png" % (pics, d) for d in "ab"] + [pics + "/ball.png"] if caps.replace_image else [],
            ["%s/%s/hit.wav" % (top + "/audio", d) for d in "ab"] if caps.replace_audio else [],
            [clips + "/intro" + clip, clips + "/outro" + clip] if caps.replace_video else [])


@pytest.fixture
def two(tmp_path):
    def build(maker, names=("A", "B")):
        out = []
        for name in names:
            root = str(tmp_path / name)
            os.makedirs(root)
            pics, sounds, clips = _places(maker)
            for i, r in enumerate(pics):
                _pic(os.path.join(root, r), (40 * i + 20, 90, 200, 255))
            for i, r in enumerate(sounds):
                _tone(os.path.join(root, r), 300 + 200 * i)
            for i, r in enumerate(clips):
                os.makedirs(os.path.dirname(os.path.join(root, r)), exist_ok=True)
                with open(os.path.join(root, r), "wb") as f:
                    f.write(b"clip %d" % i * 50)
            text_manifest.save(root, [{"path": "game/words", "original": "HELLO", "replacement": ""}])
            PL.remember(root, maker)
            out.append(root)
        return out
    return build


def _snap(root):
    out = {}
    for d, _s, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            with open(p, "rb") as h:
                out[os.path.relpath(p, root)] = h.read()
    return out


def _compare(a, b):
    return PC.Comparison(a, b, "", "", list(KINDS))


def _rows(cmp):
    out = list(cmp.pictures["rows"]) if cmp.pictures else []
    for res in cmp.more.values():
        out += res["rows"]
    return out


def _change(maker, b, tmp_path):
    """One change of each kind in *b*, picks and files changed in place; the names of the rows they make."""
    pics, sounds, clips = _places(maker)
    data = {}
    if pics:
        _pic(str(tmp_path / "mine.png"), (250, 10, 10, 255))
        data["image"] = {pics[0]: str(tmp_path / "mine.png")}
        _pic(os.path.join(b, pics[2]), (10, 250, 10, 255))
    if sounds:
        _tone(str(tmp_path / "mine.wav"), 990, 0.8)
        data["audio"] = {sounds[0]: str(tmp_path / "mine.wav")}
    if clips:
        (tmp_path / "mine.mp4").write_bytes(b"another clip" * 40)
        data["video"] = {clips[0]: str(tmp_path / "mine.mp4")}
    staged_changes.save(b, data)
    text_manifest.save(b, [{"path": "game/words", "original": "HELLO", "replacement": "HI"}])
    return len(pics and [1, 1]) + bool(sounds) + bool(clips) + 1


def test_every_maker_with_something_to_replace_is_offered():
    assert {"ap", "bof", "cgc", "dp", "jjp", "pb", "pedretti", "spooky"} <= set(MAKERS)
    assert PL.offered(registry.get_manufacturer("stern"))


@pytest.mark.parametrize("maker", MAKERS)
def test_changes_are_listed_merged_and_undone(maker, two, tmp_path):
    a, b = two(maker)
    assert not _rows(_compare(a, b))
    n = _change(maker, b, tmp_path)
    before, theirs = _snap(a), _snap(b)
    cmp = _compare(a, b)
    rows = _rows(cmp)
    assert len(rows) == n, [r["name"] for r in rows]
    slots = {k: PL.Layout(a).files(k) for k in PL.KINDS}
    rep = PM.merge(cmp, [r["id"] for r in rows])
    assert not rep["left"]
    assert not _rows(_compare(a, b))
    assert _snap(b) == theirs
    # what came in is a pick on the tabs, never a new slot of the game
    assert {k: PL.Layout(a).files(k) for k in PL.KINDS} == slots
    for k in PL.KINDS:
        for rel, p in ((staged_changes.load(a) or {}).get(k) or {}).items():
            assert rel in slots[k] and os.path.isfile(os.path.join(a, p))
            assert os.path.normcase(os.path.join(a, p)).startswith(os.path.normcase(a))
    rep["undo"].put_back()
    assert _snap(a) == before


@pytest.mark.parametrize("maker", MAKERS)
def test_a_pack_stands_in_for_the_project_it_was_made_of(maker, two, tmp_path):
    a, b, c = two(maker, "ABC")
    n = _change(maker, b, tmp_path)
    cmp = _compare(a, b)
    ids = [r["id"] for r in _rows(cmp)]
    path = str(tmp_path / "x.padpack")
    assert sum(PP.write(cmp, ids, path)["rows"].values()) == n
    with zipfile.ZipFile(path) as z:
        man = json.loads(z.read(PP.MANIFEST))
        assert (man["version"], man["maker"]) == (2, maker)
        assert not any(str(tmp_path).encode() in z.read(i) for i in z.namelist())
    opened = PP.unpack(path, str(tmp_path / "open"))
    assert PL.Layout(opened).maker == maker
    cmp = _compare(c, opened)
    assert len(_rows(cmp)) == n
    PM.merge(cmp, [r["id"] for r in _rows(cmp)])
    assert not _rows(_compare(c, b))


def test_two_files_of_one_name_stay_two_rows(two, tmp_path):
    a, b = two("pedretti")
    _pics, sounds, _clips = _places("pedretti")
    for i, rel in enumerate(sounds):
        _tone(os.path.join(b, rel), 1500 + 300 * i)
    rows = _rows(_compare(a, b))
    assert sorted(r["a"] for r in rows) == sorted(sounds)


def test_another_makers_project_is_refused(two):
    a, b = two("jjp")
    PL._HINTS[PL._norm(b)] = "pb"
    with pytest.raises(PC.CompareError, match="two different games"):
        PC.check(a, b)


def test_another_game_of_the_maker_is_refused(two, tmp_path):
    """Neither says its game: what they have in common does."""
    a, b = two("jjp")
    PC.check(a, b)
    os.rename(os.path.join(b, "game"), os.path.join(b, "other"))
    with pytest.raises(PC.CompareError, match="almost no files in common"):
        PC.check(a, b)


def test_a_folder_without_anything_to_compare_is_refused(two, tmp_path):
    a, = two("jjp", "A")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(PC.CompareError, match="nothing to compare"):
        PC.check(a, str(empty))


def test_unknown_versions_are_not_taken_for_the_same_off_stern(two):
    """Numbered settings mean another thing in another version, so they are not copied on a guess."""
    a, b = two("cgc")
    assert not parts.Pair(a, b, maker="cgc").same_version


@pytest.mark.parametrize("rel", ["../../evil.png", "/etc/x.png", "C:/x.png", "a\\..\\b.png", "a//b.png", 7])
def test_a_pack_cannot_name_a_slot_outside_itself(rel, tmp_path):
    (tmp_path / PP.MANIFEST).write_text(json.dumps(
        {"kind": PP.KIND, "version": 2, "maker": "jjp", "only": {}, "slots": {"image": [rel, "game/ok.png"], "audio": "x"}}))
    lay = PL.Layout(str(tmp_path))
    assert (lay.files("image"), lay.files("audio"), lay.files("video")) == (["game/ok.png"], [], [])


def test_an_ogg_is_compared_by_what_it_plays(tmp_path):
    ff = shutil.which("ffmpeg")
    if not ff:
        pytest.skip("no ffmpeg")
    import subprocess
    for name, hz in (("a", 300), ("b", 300), ("c", 900)):
        _tone(str(tmp_path / (name + ".wav")), hz, 1.0)
        subprocess.run([ff, "-v", "error", "-y", "-i", str(tmp_path / (name + ".wav")), "-q:a", "2" if name == "a" else "6",
                        str(tmp_path / (name + ".ogg"))], check=True)
    p = lambda n: str(tmp_path / (n + ".ogg"))           # noqa: E731
    assert parts._heard(p("a"), p("b")) != "Another sound"
    assert parts._heard(p("a"), p("c")) == "Another sound"
    assert parts._sound_words(p("a")) == "1.0 s"


def test_a_stern_pack_keeps_its_format(tmp_path):
    """An older PAD still opens a Stern pack: no other version, no maker in it."""
    for name in "AB":
        _pic(str(tmp_path / name / "images" / "scene_textures" / "logo.png"), (60, 60, 60 if name == "A" else 200, 255))
    cmp = PC.Comparison(str(tmp_path / "A"), str(tmp_path / "B"), "", "", ["pictures"])
    path = str(tmp_path / "s.padpack")
    PP.write(cmp, [r["id"] for r in cmp.pictures["rows"]], path)
    with zipfile.ZipFile(path) as z:
        man = json.loads(z.read(PP.MANIFEST))
    assert man["version"] == 1 and not {"maker", "slots", "sam", "label"} & set(man)
