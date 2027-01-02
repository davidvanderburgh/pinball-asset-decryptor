"""PAD-2136: the owner's photos, clips and text cards in attract on JJP, Spooky and Pinball Brothers -
the title.cfg keys and their checkers, the shared helper behind the Attract tab, the tab's maker page and
the JJP runtime's source."""
import os
import re
import time

import pytest

from tests.webui_harness import web_app

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _mj():
    from pinball_decryptor.plugins.jjp import custom_modes as JCM
    return JCM.mk()


def _sk():
    from pinball_decryptor.plugins.spooky import custom_modes as SCM
    return SCM.mk()


# ---- the value checker -------------------------------------------------------------------------------------

def test_items_parse_by_kind():
    mj = _mj()
    p, it = mj.parse_attract_item("arcade.png")
    assert p is None and it["kind"] == "picture" and it["seconds"] == 6
    p, it = mj.parse_attract_item("team.mp4 12")
    assert p is None and it["kind"] == "clip" and it["seconds"] == 12
    p, it = mj.parse_attract_item("team.mp4")
    assert p is None and it["seconds"] == 0                 # a clip plays to its end
    p, it = mj.parse_attract_item("text 8 WELCOME TO|THE ARCADE")
    assert p is None and it["kind"] == "text" and it["seconds"] == 8 and it["lines"] == ["WELCOME TO", "THE ARCADE"]


@pytest.mark.parametrize("value, says", [
    ("text 5 a|b|c|d|e|f|g", "6 lines"),
    ("arcade.png 0", "1 to 600"),
    ("arcade.png 601", "1 to 600"),
    ("pics/arcade.png", "by its name alone"),
    ("notes.txt", "not a picture or clip"),
])
def test_bad_items_say_why(value, says):
    p, _ = _mj().parse_attract_item(value)
    assert p and says in p


def test_every_is_5_to_3600():
    mj = _mj()
    assert mj.check_value("attract_every", "60") is None
    assert "5 to 3600" in (mj.check_value("attract_every", "4") or "")
    assert "5 to 3600" in (mj.check_value("attract_every", "3601") or "")


def _said(d):
    errors, warnings = _mj().check_modes(d)
    return list(errors) + list(warnings)


def _folder(tmp_path, lines, files=()):
    d = tmp_path / "modes"
    d.mkdir()
    (d / "title.cfg").write_text("game = Godfather\n" + "".join(l + "\n" for l in lines), encoding="utf-8")
    for f in files:
        (d / f).write_bytes(b"x")
    return str(d)


def test_jjp_checker_passes_a_folder_of_attract_items_alone(tmp_path):
    mj = _mj()
    d = _folder(tmp_path, ["attract_item = a.png", "attract_item = text WELCOME", "attract_every = 30"], ["a.png"])
    assert not [p for p in _said(d) if "attract" in p or "no .mode" in p]


def test_jjp_checker_says_a_file_is_missing(tmp_path):
    d = _folder(tmp_path, ["attract_item = gone.png"])
    probs = _said(d)
    assert any("there is no gone.png in the mode folder" in p for p in probs)


def test_jjp_checker_stops_at_16(tmp_path):
    d = _folder(tmp_path, ["attract_item = text %d HI" % (n % 9 + 1) for n in range(17)])
    assert any("more than 16 attract_item" in p for p in _said(d))


def test_spooky_says_why_pinheck_and_alice_cooper_cannot():
    sk = _sk()
    assert "attract_item" in sk.keys_not_here({"engine": "pinheck"})
    assert "attract_item" in sk.keys_not_here({"engine": "unity", "screen": "unity_player"})
    assert "attract_item" not in sk.keys_not_here({"engine": "godot"})
    assert "attract_champions" not in sk.keys_not_here({"engine": "godot"})             # PAD-2367: its score tables
    assert "attract_champions" in sk.keys_not_here({"engine": "pinheck"})
    why = sk._not_here("attract_item", {"engine": "pinheck"}, "x")
    assert why and "dot" in why.lower()


# ---- the shared helper -------------------------------------------------------------------------------------

@pytest.fixture
def jjp_title(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "jjp_modes"))
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    card = tmp_path / "Godfather-v02.03.iso"
    card.write_bytes(b"")
    label = CM.label_for_card(str(card))
    assert label
    CM.title_dir(label)
    return CM, label


def test_write_then_read_round_trips(jjp_title):
    from pinball_decryptor.plugins.jjp import maker_attract as MA
    CM, label = jjp_title
    d = CM.title_dir(label)
    open(os.path.join(d, "a.png"), "wb").close()
    items = [{"kind": "picture", "file": "a.png", "seconds": 9, "text": ""},
             {"kind": "text", "file": "", "seconds": 5, "text": "WELCOME\nPRESS START"}]
    MA.write(CM, label, items, every=45, champions=False)
    got = MA.read(CM, label)
    assert [(i["kind"], i["seconds"]) for i in got["items"]] == [("picture", 9), ("text", 5)]
    assert got["items"][1]["text"] == "WELCOME\nPRESS START"
    assert got["every"] == 45 and got["champions"] is False and not got["items"][0]["missing"]
    MA.write(CM, label, got["items"], every=60, champions=True)
    t = CM.read_title(label)
    assert "attract_every" not in t and "attract_champions" not in t     # defaults are left out


def test_bring_in_makes_a_picture_into_one_the_game_shows(jjp_title, tmp_path):
    from PIL import Image
    from pinball_decryptor.plugins.jjp import maker_attract as MA
    CM, label = jjp_title
    ex = MA.exts(CM, label)
    src = tmp_path / "my photo.tif"
    Image.new("RGB", (8, 8), (200, 0, 0)).save(src)
    it, why = MA.bring_in(CM, label, str(src))
    assert why is None and it["kind"] == "picture" and " " not in it["file"]
    assert it["file"].rsplit(".", 1)[1] in ex["picture_file"]
    assert os.path.isfile(os.path.join(CM.title_dir(label), it["file"]))
    it, why = MA.bring_in(CM, label, str(tmp_path / "notes.txt"))
    assert it is None and "not a picture or a clip" in why


# ---- the Attract tab ---------------------------------------------------------------------------------------

def test_the_attract_tab_edits_a_jjp_title(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "jjp_modes"))
    card = tmp_path / "Godfather-v02.03.iso"
    card.write_bytes(b"")
    with web_app(tmp_path, mfr="jjp") as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs["attract"]["visible"]
        w.run(lambda: w.window.extract_input_var.set(str(card)))
        w.call("attract.refresh")
        mk = w.state("attract")["mk"]
        assert mk and mk["label"] and mk["champions_shown"] and not mk["why"]
        assert w.call("attract.mk_add_text", "WELCOME\nTO THE ARCADE") is True
        assert w.call("attract.mk_add_text", "SECOND") is True
        assert w.call("attract.mk_seconds", 0, "9") is True
        assert w.call("attract.mk_move", 1, -1) is True
        assert w.call("attract.mk_set_every", "120") is True
        assert w.call("attract.mk_champions", False) is True
        mk = w.state("attract")["mk"]
        assert [i["text"] for i in mk["items"]] == ["SECOND", "WELCOME\nTO THE ARCADE"]
        assert mk["items"][1]["seconds"] == 9 and mk["every"] == 120 and mk["champions"] is False
        assert w.call("attract.mk_remove", 0) is True
        assert len(w.state("attract")["mk"]["items"]) == 1


@pytest.mark.parametrize("maker, label, on", [("spooky", "scooby_doo", True), ("spooky", "rob_zombie", False)])
def test_the_champions_switch_is_there_where_a_mode_has_a_score_table(tmp_path, monkeypatch, maker, label, on):
    """PAD-2367: score tables work on the other makers' games too, but not on pinHeck's."""
    from pinball_decryptor.plugins.jjp import maker_attract as MA
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    monkeypatch.setenv("PAD_SPOOKY_MODES_DIR", str(tmp_path))
    label = {"scooby_doo": "scooby_doo-2025.12.01.09", "rob_zombie": "rob_zombie-V026"}[label]
    assert MA.has_champions(SM, label) is on
    MA.write(SM, label, [], champions=False)
    assert MA.read(SM, label)["champions"] is not on


# ---- PAD-2836: an item's sound, on JJP ----------------------------------------------------------------------

def test_a_sound_goes_after_the_seconds():
    mj = _mj()
    for value, kind, secs, sound in [
            ("team.mp4 sound=team_mp4_own.ogg", "clip", 0, "team_mp4_own.ogg"),
            ("a.png 9 sound=m.wav", "picture", 9, "m.wav"),
            ("text 8 sound=m.ogg HELLO|THERE", "text", 8, "m.ogg"),
            ("a.png 9", "picture", 9, "")]:
        p, it = mj.parse_attract_item(value)
        assert p is None and (it["kind"], it["seconds"], it["sound"]) == (kind, secs, sound), value
    assert "nothing goes after the sound" in mj.parse_attract_item("a.png sound=m.ogg 9")[0]


def test_the_checker_wants_the_sound_in_the_folder(tmp_path):
    d = _folder(tmp_path, ["attract_item = a.png sound=m.ogg"], ["a.png"])
    assert [p for p in _said(d) if "m.ogg" in p]
    open(os.path.join(d, "m.ogg"), "wb").close()
    assert not [p for p in _said(d) if "attract" in p]


def test_only_jjp_items_have_a_sound():
    from pinball_decryptor.plugins.jjp import custom_modes as CM, maker_attract as MA
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    assert MA.has_sounds(CM) and not MA.has_sounds(SM)


def test_a_sound_round_trips_and_goes_when_nothing_names_it(jjp_title):
    from pinball_decryptor.plugins.jjp import maker_attract as MA
    CM, label = jjp_title
    d = CM.title_dir(label)
    for f in ("team.mp4", "a.png", "team_mp4_own.ogg", "mine.ogg"):
        open(os.path.join(d, f), "wb").close()
    MA.write(CM, label, [
        {"kind": "clip", "file": "team.mp4", "seconds": 0, "text": "", "sound_file": "team_mp4_own.ogg"},
        {"kind": "picture", "file": "a.png", "seconds": 9, "text": "", "sound_file": "gone.ogg"}])
    got = MA.read(CM, label)["items"]
    assert got[0]["sound"] == "own" and not got[0]["sound_missing"]
    assert got[1]["sound_file"] == "gone.ogg" and got[1]["sound"] != "own" and got[1]["sound_missing"]
    MA.drop_sound(CM, label, "team_mp4_own.ogg")
    assert os.path.exists(os.path.join(d, "team_mp4_own.ogg"))      # title.cfg names it
    MA.write(CM, label, [])
    MA.drop_sound(CM, label, "team_mp4_own.ogg")
    MA.drop_sound(CM, label, "mine.ogg")
    assert not os.path.exists(os.path.join(d, "team_mp4_own.ogg"))
    assert os.path.exists(os.path.join(d, "mine.ogg"))              # not one the app made


def test_the_attract_tab_gives_an_item_a_sound(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.jjp import maker_attract as MA
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "jjp_modes"))
    made = []

    def make(CM, label, name):
        made.append(name)
        open(os.path.join(CM.title_dir(label), name), "wb").close()
        return name, None
    monkeypatch.setattr(MA, "make_own", lambda CM, label, clip, secs, ffmpeg=None: make(CM, label, MA.own_name(clip) + ".ogg"))
    monkeypatch.setattr(MA, "make_picked", lambda CM, label, path, ffmpeg=None: (None, "song.txt has no sound in it."))
    card = tmp_path / "Godfather-v02.03.iso"
    card.write_bytes(b"")
    with web_app(tmp_path, mfr="jjp") as w:
        w.run(lambda: w.window.extract_input_var.set(str(card)))
        w.call("attract.refresh")
        from pinball_decryptor.plugins.jjp import custom_modes as CM
        label = CM.label_for_card(str(card))
        d = CM.title_dir(label)
        open(os.path.join(d, "team.mp4"), "wb").close()
        MA.write(CM, label, [{"kind": "clip", "file": "team.mp4", "seconds": 0, "text": ""}])
        w.call("attract.refresh")
        item = lambda: w.state("attract")["mk"]["items"][0]         # noqa: E731

        def until(cond):
            end = time.time() + 10
            while not cond() and time.time() < end:
                time.sleep(0.02)
            assert cond(), w.state("attract")["mk"]
        assert w.state("attract")["mk"]["sounds"] and item()["sound"] == ""      # silent to begin with
        assert w.call("attract.mk_sound", 0, "own") is True
        until(lambda: item()["sound"] == "own" and not item()["sound_busy"])
        assert made == ["team_mp4_own.ogg"]
        monkeypatch.setattr("pinball_decryptor.webui.tabs.attract.AttractTab._ask_sound", lambda self, what: "song.txt")
        assert w.call("attract.mk_sound", 0, "file") is True
        until(lambda: not item()["sound_busy"])
        assert item()["sound"] == "own"                                         # a bad pick changes nothing
        assert w.call("attract.mk_sound", 0, "off") is True
        assert item()["sound"] == "" and not os.path.exists(os.path.join(d, "team_mp4_own.ogg"))


def test_a_clips_own_track_is_cut_out_of_it(jjp_title):
    import subprocess
    from pinball_decryptor.core import audio
    from pinball_decryptor.plugins.jjp import maker_attract as MA
    ff = audio.find_ffmpeg()
    if not ff:
        pytest.skip("no ffmpeg here")
    CM, label = jjp_title
    d = CM.title_dir(label)
    for name, sound in (("loud.mkv", ["-f", "lavfi", "-i", "sine=440:d=3"]), ("mute.mkv", [])):
        subprocess.run([ff, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=red:s=32x32:d=3"] + sound
                       + ["-c:v", "mpeg4", os.path.join(d, name)], check=True)
    name, why = MA.make_own(CM, label, "loud.mkv", 2)
    assert why is None and name.startswith("loud_mkv_own.") and os.path.getsize(os.path.join(d, name)) > 500
    name, why = MA.make_own(CM, label, "mute.mkv", 2)
    assert name is None and why == "mute.mkv has no sound in it."


def test_the_runtime_leaves_the_games_effects_heard():
    """A coin and Start are effects: muted with the rest, a coin put in during a clip made no sound."""
    src = open(os.path.join(ROOT, "tools", "jjp_emu", "jjp_attract.c"), encoding="utf-8").read()
    hush = src[src.index("static void at_hush"):]
    hush = hush[:hush.index("\n}")]
    assert "SG_FANFARE | SG_SPEECH" in hush and "SG_FX" not in hush and "SG_ALL" not in src


# ---- the JJP runtime ---------------------------------------------------------------------------------------

def test_jjp_runtime_parses_without_newer_glibc_calls():
    src = open(os.path.join(ROOT, "tools", "jjp_emu", "jjp_attract.c"), encoding="utf-8").read()
    code = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    for call in ("sscanf(", "strtol(", "atol(", "atoi("):  # the game image's glibc lacks __isoc23_*
        assert call not in code
    for line in ("attract item %d up:", "attract item %d down:", "a flipper button", "the clip ended"):
        assert line in src
    assert '#include "jjp_attract.c"' in open(os.path.join(ROOT, "tools", "jjp_emu", "jjpmodes.c"),
                                              encoding="utf-8").read()
