"""PAD-2358: music modes, sounds, attract items, random clips and light shows on Barrels of Fun, American Pinball and
Dutch Pinball. Stand-ins only; the rig proof is in the ticket."""
import hashlib
import os
import shutil
import struct
import sys
import types
import wave
import zipfile

import pytest

from pinball_decryptor.core import staged_changes, staged_modes
from pinball_decryptor.plugins import maker_lights as ML
from pinball_decryptor.plugins import mode_clips as MC
from pinball_decryptor.plugins import mode_extras as ME
from pinball_decryptor.plugins import mode_sounds as MS
from pinball_decryptor.plugins.jjp import maker_attract as MA

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools", "dp_emu"))
import mkdpmulti  # noqa: E402

LABEL = {"bof": "labyrinth-2026.01.30", "ap": "houdini-21.10.25", "dp": "big_lebowski-1.15"}
every = pytest.mark.parametrize("key", sorted(LABEL))


@pytest.fixture(autouse=True)
def own_folders(monkeypatch, tmp_path):
    for k in LABEL:
        monkeypatch.setenv("PAD_%s_MODES_DIR" % k.upper(), str(tmp_path / (k + "_modes")))


def _wav(path, rate=22050):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", 3000) * (rate // 5))
    return str(path)


def _sounds(key):
    """Six of the title's sounds as an extracted project holds them -> {rel: the end of the game's own path}."""
    port = ME.module(key).load_port(LABEL[key])
    if key == "bof":
        res = sorted(port["sound_paths"].values())[40:46]
        return {"pck/_EDITABLE ASSETS/%s-%s.wav" % (os.path.splitext(os.path.basename(r))[0], hashlib.md5(
            ("res://" + r).encode()).hexdigest()[:6]): r for r in res}
    if key == "ap":
        return {"assets/sounds/music/%s.wav" % n: "assets/sounds/music/%s.wav" % n for n in port["music"][:6]}
    return {"1.15/assets/sound/%s/%s.wav" % (n, n): "assets/sound/%s/%s.wav" % (n, n) for n in port["sounds"][:6]}


@pytest.fixture
def project(request, tmp_path):
    key = request.param
    root = tmp_path / "project"
    names = _sounds(key)
    for rel in names:
        _wav(root / rel)
    return key, str(root), names


every_project = pytest.mark.parametrize("project", sorted(LABEL), indirect=True)


# ---------------------------------------------------------------------------------------- the Audio and Video tabs
@every_project
def test_the_audio_tab_offers_music_modes(project, manufacturers_by_key):
    key, root, names = project
    o = manufacturers_by_key[key].sound_modes_offer(root, list(names))
    assert o["why"] == "" and set(o["slots"]) == set(names) and not any(o["slots"].values())
    assert o["shots_why"] == "" and len(o["shot_switches"]) > 10
    # sounds of another game: said plainly, none offered
    o = manufacturers_by_key[key].sound_modes_offer(root, ["audio/what_is_this.wav"])
    assert o["why"] and not o["slots"]


@every_project
def test_the_project_says_which_title_it_is(project):
    key, root, _names = project
    assert ME.module(key).label_for_extract(root) == LABEL[key]


def test_houdini_is_known_by_the_few_sounds_named_as_their_files():
    port = ME.module("ap").load_port(LABEL["ap"])
    files = ["assets/sounds/voice/%d.wav" % n for n in range(1400)]
    assert ME.guess_label("ap", files) == ""
    assert ME.guess_label("ap", files + ["assets/sounds/effects/%s.wav" % n for n in port["sounds"][:130]]) == LABEL["ap"]


def test_random_clips_where_the_game_has_clips(manufacturers_by_key, monkeypatch):
    monkeypatch.setattr(ME, "label_for_project", lambda key, _p: LABEL[key])
    o = manufacturers_by_key["bof"].video_variants_offer("x", ["pck/assets/videos/attract.ogv"])
    assert o["why"] == "" and o["slots"] == {"pck/assets/videos/attract.ogv": ""}
    o = manufacturers_by_key["dp"].video_variants_offer("x", ["1.15/assets/sequences/a/a.cdmd"])
    assert o["why"] == "" and o["slots"] == {"1.15/assets/sequences/a/a.cdmd": ""}
    o = manufacturers_by_key["ap"].video_variants_offer("x", ["room.mov"])
    assert "plays no clips" in o["why"] and not o["slots"]


def test_a_sound_the_game_keeps_nowhere_is_left_out(manufacturers_by_key):
    names = _sounds("bof")
    odd = "pck/_EDITABLE ASSETS/%s-000000.wav" % list(names)[0].rsplit("/", 1)[1].rsplit("-", 1)[0]
    o = manufacturers_by_key["bof"].sound_modes_offer("x", list(names) + [odd])
    assert o["slots"][odd] and not o["slots"][list(names)[0]]


SONG = "assets/sounds/music/rooms/a_song_01.wav"         # as the games' music: in no list of the title's port


def _with_song(tmp_path):
    """(the project's root, its files) of a Barrels of Fun extract with a song of the game's in it."""
    root = tmp_path / "extract"
    song = "pck/_EDITABLE ASSETS/a_song_01-%s.wav" % hashlib.md5(("res://" + SONG).encode()).hexdigest()[:6]
    names = list(_sounds("bof")) + [song]
    for rel in names:
        _wav(root / rel)
    side = root / "pck" / (SONG + ".import")
    side.parent.mkdir(parents=True)
    side.write_text("")
    return str(root), names, song


def test_a_song_the_port_does_not_list_is_found_in_the_project(manufacturers_by_key, tmp_path):
    root, names, song = _with_song(tmp_path)
    assert SONG not in ME.module("bof").load_port(LABEL["bof"])["sound_paths"].values()
    assert ME.game_path("bof", LABEL["bof"])(song) == ""
    assert ME.game_path("bof", LABEL["bof"], root)(song) == SONG
    assert not manufacturers_by_key["bof"].sound_modes_offer(root, names)["slots"][song]
    staged_changes.save(root, {"sound_modes": {"count": 2, "names": ["Stock", "Mine"],
                                               "slots": {song: {"2": _wav(tmp_path / "mine.wav")}}}})
    ME.sync("bof", LABEL["bof"], root)
    cfg = open(MS.cfg_path(ME.module("bof").title_dir(LABEL["bof"])), encoding="utf-8").read()
    assert SONG in cfg


def test_the_lights_page_names_a_song_as_the_game_plays_it(tmp_path):
    from pinball_decryptor.webui.tabs import lights as L
    root, _names, song = _with_song(tmp_path)
    slot = types.SimpleNamespace(rel_path=song, abs_path=os.path.join(root, song), duration=90.0, info=object())
    audio = types.SimpleNamespace(_scan_dir=root, _slots=[slot], _assign={})
    page = types.SimpleNamespace(_maker_port=ME.module("bof").load_port(LABEL["bof"]), _maker_label=LABEL["bof"],
                                 _project_folder=lambda: root,
                                 window=types.SimpleNamespace(service=lambda name: audio))
    for name in ("_maker_at", "_maker_files"):
        setattr(page, name, types.MethodType(getattr(L.LightsTab, name), page))
    got, _files = L.LightsTab._maker_songs(page, "bof")
    assert [(s["key"], s["name"]) for s in got] == [("a_song_01", "a_song_01")]


# ------------------------------------------------------------------------------------------------------- the Write
@every_project
def test_a_write_names_each_sound_as_the_game_does(project, tmp_path):
    key, root, names = project
    a, b, c = sorted(names)[:3]
    mine = _wav(tmp_path / "mine.wav")
    staged_changes.save(root, {"sound_modes": {
        "count": 2, "names": ["Stock", "Loud"], "slots": {a: {"2": mine}}, "turns": {b: [mine]}, "random": [b]},
        "jukebox": {"songs": [{"audio": mine, "weight": 1, "pool": "songs"}]}, MS.MUSIC_KEY: [c]})
    CM = ME.module(key)
    assert ME.sync(key, LABEL[key], root) > 0
    folder = CM.title_dir(LABEL[key], seed=False)
    with open(MS.cfg_path(folder), encoding="utf-8") as f:
        cfg = MS.parse(f.read())
    assert list(cfg["turn"]) == [names[b]] and names[b] in cfg["random"]
    assert cfg["jpool"] == {"songs": [names[c]]}
    assert names[a] in str(cfg["set"])
    assert staged_modes.anything(CM, LABEL[key]) and "music and sound options" in staged_modes.carries(CM, LABEL[key])
    # a build of the sounds alone takes them, and none of the example modes the folder starts with
    pack = staged_modes.pack_folder(CM, LABEL[key], str(tmp_path / "scratch"))
    if key == "bof":
        out = CM.build(LABEL[key], str(tmp_path / "out"), folder=pack)
        got = {os.path.relpath(os.path.join(d, f), out).replace(os.sep, "/") for d, _x, fs in os.walk(out) for f in fs}
    else:
        got = {rel for rel, _s, _m in CM.mk().pad_files(pack, CM.load_port(LABEL[key]))} if key == "ap" else {
            "modes/" + f for f in os.listdir(pack)}
    assert any(g.endswith("modes/sounds.cfg") for g in got) and not any(g.endswith(".mode") for g in got), sorted(got)
    # and they leave the folder when the project drops them
    staged_changes.save(root, {})
    ME.sync(key, LABEL[key], root)
    assert not MS.wanted(folder)


@pytest.mark.parametrize("key, rel, want", [
    ("bof", "pck/assets/videos/attract.ogv", "assets/videos/attract.ogv"),
    ("dp", "1.15/assets/sequences/a/a.cdmd", "assets/sequences/a/a.cdmd")])
def test_a_write_names_each_clip_as_the_game_does(key, rel, want, monkeypatch, tmp_path):
    from pinball_decryptor.plugins.stern import clip_variants as CV
    extra = tmp_path / ("extra" + os.path.splitext(rel)[1])
    extra.write_bytes(b"clip")
    monkeypatch.setattr(CV, "load", lambda _p: {rel: [str(extra)]})
    monkeypatch.setattr(CV, "stage", lambda *_a, **_k: [str(extra)])
    assert ME.sync(key, LABEL[key], str(tmp_path)) == 1
    with open(MC.cfg_path(ME.module(key).title_dir(LABEL[key], seed=False)), encoding="utf-8") as f:
        assert f.read().split("\n")[1].split("\t")[0] == want


def test_a_version_with_no_runtime_is_said(monkeypatch):
    said = []
    monkeypatch.setattr(MS, "any_wanted", lambda _p: True)
    assert ME.sync("ap", "", "nowhere", log=lambda m, lv="info": said.append((lv, m))) == 0
    assert said and said[0][0] == "warning"


# ----------------------------------------------------------------------------------------------- the Attract tab
@every
def test_the_attract_tab_keeps_items_with_the_title(key, manufacturers_by_key, tmp_path):
    CM = MA.maker(manufacturers_by_key[key])
    label = LABEL[key]
    assert CM is ME.module(key) and MA.why_not(CM, label) == ""
    from pinball_decryptor.webui.tabs import attract as T
    assert next(v for k, v in T.MK_MAKERS.items() if k in CM.__name__) == {
        "bof": "Barrels of Fun", "ap": "American Pinball", "dp": "Dutch Pinball"}[key]
    assert not staged_modes.anything(CM, label)
    MA.write(CM, label, [{"kind": "text", "file": "", "seconds": 5, "text": "HELLO THERE"}], every=30)
    got = MA.read(CM, label)
    assert [it["text"] for it in got["items"]] == ["HELLO THERE"] and got["every"] == 30
    # attract items alone are something to write, and are not in the way of what is not staged
    assert staged_modes.anything(CM, label) and staged_modes.carries(CM, label) == "attract mode items (1 text card)"
    pack = staged_modes.pack_folder(CM, label, str(tmp_path / "s"))
    assert "title.cfg" in os.listdir(pack) and not any(n.endswith(".mode") for n in os.listdir(pack))
    _modes, problems = CM.mk().check(pack, CM.load_port(label))
    assert not problems


# ------------------------------------------------------------------------------------------------- Dutch Pinball's card
def _menu(tmp_path, modes):
    sd = tmp_path / "sel"
    sd.mkdir(exist_ok=True)
    for n in ("dpselect", "dpprocsw", "padselect.sh", "font.ttf", "padvm_py.so"):
        (sd / n).write_bytes(b"x")
    a = types.SimpleNamespace(selector_dir=str(sd), video_mode=None, modes=str(modes))
    out = tmp_path / "u.zip"
    with zipfile.ZipFile(str(out), "w") as z:
        mkdpmulti._write_menu(z, "V", a, "conf", "builds", {}, None, None)
    with zipfile.ZipFile(str(out)) as z:
        return set(z.namelist())


@pytest.mark.parametrize("name, text", [("sounds.cfg", "turn\ta\ts001.wav\n"), ("clips.cfg", "a\tclip001_01.cdmd\n"),
                                        ("title.cfg", "attract_item = text HELLO\n")])
def test_one_thing_alone_rides_the_dutch_pinball_card(tmp_path, name, text):
    md = tmp_path / "modes"
    md.mkdir()
    (md / name).write_text(text)
    assert "V/pad/vm/modes/" + name in _menu(tmp_path, md)


# ------------------------------------------------------------------------------------------------------- light shows
def test_light_shows_are_where_the_strips_are():
    assert ML.MAKERS["bof"][0] == "bof_modes" and "ap" not in ML.MAKERS and "dp" not in ML.MAKERS
    lab = ML.rows(ME.module("bof").load_port(LABEL["bof"])["lamps"])
    assert [(r["row"], len(r["lamps"])) for r in lab] == [("SPEAKER_LEFT", 28), ("SPEAKER_RIGHT", 28)]
    for key in ("ap", "dp"):
        assert ML.rows(ME.module(key).load_port(LABEL[key])["lamps"]) == []


def test_the_lights_page_has_no_row_for_lights_the_game_lacks(tmp_path):
    """Barrels of Fun's strips are on the backbox: a new show there gets no cabinet steps, and the page says so."""
    from pinball_decryptor.webui.tabs import lights as L

    class Page(L.LightsTab):
        def __init__(self):
            self.got = {}

        def set(self, **kw):
            self.got.update(kw)

        def get(self, k, d=None):
            return self.got.get(k, d)

        _paint = _songs_now = lambda self, *a: None
        _save = lambda self, what="": True
        _song_keys = lambda self: {}
        _maker = lambda self: "bof"
        _maker_title = lambda self: (LABEL["bof"], str(tmp_path))
        _project_folder = lambda self: ""

    p = Page()
    p._maker_read("bof")
    assert p.got["intro"].startswith("Light shows of your own for the lights around the game's speakers") and {x["lane"] for x in p.got["lights"]} == {1}
    assert p.new_show("rainbow") == 0
    assert p._shows[0]["blades"] == [] and p._shows[0]["speakers"]
    p._maker_lights = [dict(x, lane=i % 2) for i, x in enumerate(p.got["lights"])]
    p.new_show("rainbow")
    assert p._shows[1]["blades"] and p._shows[1]["speakers"]
