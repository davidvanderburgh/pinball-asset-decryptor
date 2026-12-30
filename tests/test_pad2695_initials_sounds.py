"""PAD-2695: the sounds of the Spike 1 score feed's "Send scores?" and initials pages: the game's own tune and clicks, a
voice that says "Enter your initials", and the owner's own files in their place."""
import json
import os
import re
import shutil
import subprocess
import sys
import types
import wave

import pytest

from pinball_decryptor.core import ext4_grow, project_parts
from pinball_decryptor.plugins.stern import score_feed as SF
from pinball_decryptor.plugins.stern import spike1
from pinball_decryptor.plugins.stern import spike1_initials_sounds as IS
from pinball_decryptor.plugins.stern import spike1_score_feed as F
from pinball_decryptor.plugins.stern import spike1_video_modes as S1V

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S1 = os.path.join(REPO, "tools", "padvm", "s1")
ENGINE = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "engine")
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs gcc on Linux")


def _wav(path, frames=400, ch=1, rate=44100, level=3000):
    import numpy as np
    pcm = (level * np.sin(np.arange(frames * ch) / 7.0)).astype("<i2")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return str(path)


@pytest.fixture
def project(tmp_path, monkeypatch):
    p = str(tmp_path / "proj")
    os.makedirs(p)
    SF.save(p, True)
    F.save_initials(p, True)
    monkeypatch.setattr(IS, "_convert", lambda source, to, seconds: (os.makedirs(os.path.dirname(to), exist_ok=True),
                                                                     shutil.copyfile(source, to)))
    return p


# ---- the choice ------------------------------------------------------------------------------------------------------
def test_nothing_picked_is_the_games_own(project):
    assert IS.choices(project) == dict.fromkeys(IS.KINDS, "") and IS.names(project) == {} and IS.said(project) == ""


def test_a_file_none_and_back(project, tmp_path):
    song = _wav(str(tmp_path / "My Song.wav"))
    IS.choose(project, "tune", song)
    IS.choose(project, "move", IS.NONE)
    got = IS.choices(project)
    assert os.path.isfile(got["tune"]) and got["tune"].startswith(project) and got["move"] == IS.NONE and got["say"] == ""
    assert IS.names(project) == {"tune": "My Song.wav"}
    assert IS.said(project) == "1 sound of your own, 1 sound off"
    assert SF._tick(project, "initials") or F.initials_on(project)           # the feed's own choices are still there
    kept = got["tune"]
    IS.choose(project, "tune", "")
    IS.choose(project, "move", "")
    assert not os.path.exists(kept) and IS.choices(project) == dict.fromkeys(IS.KINDS, "")
    assert F.wanted(project) and F.initials_on(project)


def test_turning_the_feed_off_and_on_keeps_the_sounds(project, tmp_path):
    IS.choose(project, "say", _wav(str(tmp_path / "hi.wav")))
    IS.choose(project, "enter", IS.NONE)
    SF.save(project, False)
    F.save_initials(project, False)
    SF.save(project, True)
    F.save_initials(project, True)
    assert IS.names(project) == {"say": "hi.wav"} and IS.choices(project)["enter"] == IS.NONE


def test_a_file_that_is_gone_is_the_games_own(project, tmp_path):
    IS.choose(project, "enter", _wav(str(tmp_path / "x.wav")))
    os.remove(IS.choices(project)["enter"])
    assert IS.choices(project)["enter"] == "" and IS.names(project) == {}


def test_a_file_with_no_sound_is_refused(tmp_path):
    from pinball_decryptor.core.audio import find_ffmpeg
    if not find_ffmpeg():
        pytest.skip("needs ffmpeg")
    p = str(tmp_path / "p")
    os.makedirs(p)
    bad = tmp_path / "not.wav"
    bad.write_bytes(b"this is no sound at all")
    with pytest.raises(IS.SoundError):
        IS.choose(p, "tune", str(bad))
    assert IS.choices(p)["tune"] == ""
    long = _wav(str(tmp_path / "long.wav"), 44100 * 5)
    IS.choose(p, "move", long)                                               # cut at the longest it may play
    assert 2.5 * 44100 < IS._frames(IS.choices(p)["move"]) <= 3.1 * 44100


def test_the_projects_parts_take_the_files_along(project, tmp_path):
    assert "score_feed" in project_parts._FOLDERS and IS.FOLDER in project_parts._FOLDERS["score_feed"]


def test_the_shipped_line_is_there():
    with wave.open(IS._LINE) as w:
        assert w.getnchannels() == 1 and 0.8 < w.getnframes() / w.getframerate() < 2.5


# ---- on the card -----------------------------------------------------------------------------------------------------
def _own(np, kinds, size=50):
    out = []
    for i, k in enumerate(kinds):
        body = (size + i).to_bytes(4, "little") + b"\1\0\1\0" + (np.arange(size + i) + 1000 * i).astype("<i2").tobytes()
        out.append((k, body + b"\0" * (-len(body) % 8), 77 + i))
    return out


def _write(tmp_path, monkeypatch, own, image=None, longer=False):
    """A card written with *own* on it: its new image.bin (None when it stayed as it was), and the one before."""
    from tests import synthetic
    from pinball_decryptor.core import checksums
    from pinball_decryptor.plugins.stern.formats import spike1_linux_partitions
    grown = []

    def fake(image_path, part_offset, jobs, log=None, **kw):
        for _rel, src in jobs:
            with open(src, "rb") as f:
                grown.append(f.read())
        return len(jobs)
    monkeypatch.setattr(ext4_grow, "grow_files", fake)
    monkeypatch.setattr(spike1, "_page_sounds", lambda *a, **k: own)
    monkeypatch.setattr(spike1, "_check_card", lambda *a, **k: None)          # the made-up card has no room to spare
    monkeypatch.setenv("PAD_STERN_MATCH_LOUDNESS", "0")
    monkeypatch.delenv("PAD_STERN_AUDIO_GROW", raising=False)
    if image is not None:
        exp = synthetic.make_spike1_image_bin()[1]
        monkeypatch.setattr(synthetic, "make_spike1_image_bin", lambda **k: (image, exp))
    work = tmp_path / ("w%d" % len(os.listdir(tmp_path)))
    os.makedirs(work)
    card = str(work / "c.iso")
    synthetic.make_spike1_card(card)
    out = str(work / "p")
    os.makedirs(out)
    spike1.extract_all(card, spike1_linux_partitions(card), out)
    checksums.generate_checksums(out)
    if longer:
        _wav(os.path.join(out, "audio", "idx0000.wav"), 700)
    with open(card, "rb") as f:
        reader, _g, node, _s, _n = spike1.locate_assets(f, spike1_linux_partitions(card))
        m = spike1._FileMap(reader, node)
        before = m.read(f, 0, m.size)
    spike1.write_image(card, out, str(work / "o.iso"), video_mode=True)
    return (grown[-1] if grown else None), before


def _sounds_of(image):
    return [[image[o:o + 8 + 2 * f * c] for o, f, c, _d in r["tracks"]] for r in spike1.parse_master(image)["records"]]


def test_the_pages_sounds_go_behind_the_games_own(tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    own = _own(np, ("tune", "enter"))
    new, old = _write(tmp_path, monkeypatch, own)
    assert _sounds_of(new) == _sounds_of(old)                                # every record as it was
    have, start = IS.trailer(new, spike1.parse_master(new))
    assert sorted(have) == ["enter", "tune"] and start == spike1.parse_master(old)["md_start"]
    for kind, body, crc in own:
        at, c = have[kind]
        assert new[at:at + len(body)] == body and c == crc
    assert IS.trailer(old, spike1.parse_master(old)) == ({}, spike1.parse_master(old)["md_start"])


def test_a_second_write_does_not_pile_them_up(tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    one, old = _write(tmp_path, monkeypatch, _own(np, ("tune", "say", "move"), 60))
    two, _ = _write(tmp_path, monkeypatch, _own(np, ("say",), 40), image=one)
    assert len(two) == len(one) and _sounds_of(two) == _sounds_of(old)
    assert list(IS.trailer(two, spike1.parse_master(two))[0]) == ["say"]
    three, _ = _write(tmp_path, monkeypatch, _own(np, ("tune",), 5000), image=two)
    assert len(three) - len(old) < 2 * 5000 + 300 and _sounds_of(three) == _sounds_of(old)


def test_beside_a_longer_sound(tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    new, old = _write(tmp_path, monkeypatch, _own(np, ("tune",)), longer=True)
    assert _sounds_of(new)[1:] == _sounds_of(old)[1:]
    assert spike1.parse_master(new)["records"][0]["tracks"][0][1] == 700
    assert list(IS.trailer(new, spike1.parse_master(new))[0]) == ["tune"]


# ---- what the build is told ------------------------------------------------------------------------------------------
class _Game:
    ok, tune, say = True, (45, 2), (412, 1)
    neutral, heads = 0x500, ""

    def __init__(self, *_a):
        self.plays = {"tune": [0x100, 0x200], "say": [0x300], "move": [0x400], "enter": [0x480]}


@pytest.fixture
def game(monkeypatch):
    monkeypatch.setattr(IS, "Sounds", _Game)
    have = {}
    monkeypatch.setattr(IS, "trailer", lambda m, master: (have, 0))
    monkeypatch.setattr(_Game, "neutral", 0x500)
    return have


def _defines(project):
    said = []
    text, swaps = IS.defines(project, b"", b"", {}, lambda m, level="info": said.append((level, m)))
    return dict(re.findall(r"#define S1_INI_(\w+) (\d+)", text)), re.findall(r"\{(0x\w+)ULL, (0x\w+)ULL\}", text), swaps, said


def test_the_games_own_with_its_plain_line(project, game):
    got, swap, swaps, said = _defines(project)
    assert got == {"TUNE": "45", "TUNE_AT": "2", "SAY": "412", "SAY_AT": "1", "MOVE": "1", "ENTER": "1", "SWAPS": "1"}
    assert swap == [("0x300", "0x500")] and swaps and [x[0] for x in said] == ["info"]


def test_a_newer_program_is_told_where_its_list_of_recordings_is(project, game, monkeypatch):
    assert "HEADS" not in IS.defines(project, b"", b"", {})[0]
    monkeypatch.setattr(_Game, "heads", "_Zfind")
    assert '#define S1_INI_HEADS "_Zfind"\n' in IS.defines(project, b"", b"", {})[0]


def test_own_files_are_swapped_in_and_none_is_off(project, game, tmp_path):
    IS.choose(project, "tune", _wav(str(tmp_path / "a.wav")))
    IS.choose(project, "move", IS.NONE)
    IS.choose(project, "say", IS.NONE)
    game["tune"] = (0x9000, IS._crc(IS.choices(project)["tune"]))
    got, swap, _s, said = _defines(project)
    assert got["MOVE"] == "0" and got["SAY"] == "0" and got["ENTER"] == "1" and got["TUNE"] == "45"
    assert swap == [("0x100", "0x9000"), ("0x200", "0x9000")]
    assert "tune your own" in said[-1][1] and "spoken line off" in said[-1][1]


def test_a_file_that_is_not_on_the_card_is_said(project, game, tmp_path):
    IS.choose(project, "tune", _wav(str(tmp_path / "a.wav")))
    game["tune"] = (0x9000, 1)                                               # another file's
    _g, swap, _s, said = _defines(project)
    assert ("0x100", "0x9000") not in swap and said[0][0] == "warning"


def test_a_game_with_no_plain_line_never_plays_its_praise(project, game, monkeypatch):
    monkeypatch.setattr(_Game, "neutral", 0)
    assert _defines(project)[0]["SAY"] == "0"
    assert IS.files(IS.choices(project), _Game()) == {"say": IS._LINE}
    game["say"] = (0x9100, IS._crc(IS._LINE))
    got, swap, _s, said = _defines(project)
    assert got["SAY"] == "412" and swap == [("0x300", "0x9100")] and "Enter your initials" in said[-1][1]


def test_without_the_tick_the_program_is_todays(tmp_path):
    """No line of the build's data names the sounds, so the machine code falls back to playing none of them."""
    feed = {"game": "X", "port": "x", "initials": False}
    src = open(S1V.__file__, encoding="utf-8").read()
    assert 'if feed and feed["initials"]:' in src
    assert "sounds" not in feed


# ---- the machine's code ----------------------------------------------------------------------------------------------
def _harness(folder, sounds):
    exe = str(folder / ("h%d" % sounds))
    subprocess.run(["gcc", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-DSOUNDS=%d" % sounds, "-I", S1, "-I", ENGINE,
                    "-o", exe, os.path.join(REPO, "tests", "s1_initials_harness.c"), "-lutil"], check=True)

    def run(*words):
        out = subprocess.run([exe, *words], check=True, capture_output=True, text=True, timeout=60, cwd=folder).stdout
        assert "LEAKS 0" in out, out
        return re.findall(r"(?m)^(?:SOUND|QUIET) [\d.]+", out), out
    return run


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    return _harness(tmp_path_factory.mktemp("snd"), 1)


@on_linux
def test_the_tune_from_the_question_and_the_line_at_each_player(page):
    got, _ = page("s=500,70", "sounds", "k=s" + "rsss" + "sss", "over", "read")
    assert got == ["SOUND 45.2", "SOUND 3", "SOUND 412.0", "SOUND 2", "SOUND 3", "SOUND 3", "SOUND 3", "QUIET 412",
                   "SOUND 412.0", "SOUND 3", "SOUND 3", "SOUND 3", "QUIET 45", "QUIET 412"]


@on_linux
@pytest.mark.parametrize("words", [["k=ls", "over"], ["over"], ["die", "over"]])
def test_no_and_no_answer_and_a_game_that_ends_it_are_quiet_after(page, words):
    got, _ = page("s=500", "sounds", *words, "read")
    assert got[0] == "SOUND 45.2" and got[-1] == "QUIET 45" and "SOUND 412.0" not in got


@on_linux
def test_signed_at_the_high_score_already(page):
    got, _ = page("s=500", "sounds", "hs=1:KAT", "k=s", "over", "read")
    assert got == ["SOUND 45.2", "SOUND 3", "QUIET 45"]


@on_linux
def test_no_clicks(tmp_path):
    got, _ = _harness(tmp_path, 2)("s=500", "sounds", "k=s" + "rsss", "over", "read")
    assert got == ["SOUND 45.2", "SOUND 412.0", "QUIET 45", "QUIET 412"]


@on_linux
def test_the_games_own_list_has_the_length_of_what_plays(page):
    out = page("heads")[1]
    assert "HEAD 99 99" in out and "HEAD 11 11" in out


@on_linux
def test_a_recording_is_swapped_only_while_the_page_is_up(page):
    assert "SWAP 11111" in page("swap")[1]


# ---- the app ---------------------------------------------------------------------------------------------------------
def test_the_network_tab_sets_them(project, tmp_path):
    from pinball_decryptor.webui import write_settings
    from pinball_decryptor.webui.tabs import modes as M
    said, shown, asked = [], [], []
    song = _wav(str(tmp_path / "mine.wav"))
    pick = [song]
    tab = types.SimpleNamespace(
        _project_feed=lambda: F, _title_feed=lambda: None, project=lambda: project, _say=said.append, _publish_feed=shown.append,
        window=types.SimpleNamespace(ask_open=lambda *a: asked.append(a) or pick[0]))
    set_it = M.ModesTab.set_score_feed_sound
    set_it = getattr(set_it, "__wrapped__", set_it)
    assert set_it(tab, "tune", "file") and set_it(tab, "enter", "none") and len(asked) == 1 and shown == [project] * 2
    rows = {r["kind"]: r for r in M.ModesTab._feed_sounds(project)}
    assert (rows["tune"]["value"], rows["tune"]["name"]) == ("file", "mine.wav") and os.path.isfile(rows["tune"]["path"])
    assert rows["enter"]["value"] == "none" and rows["say"]["value"] == "" and rows["say"]["path"] == ""
    assert "(1 sound of your own, 1 sound off, fire on the playfield lights)" in write_settings._feed_spike1(project)
    pick[0] = ""                                                             # the file box cancelled: as it was
    assert set_it(tab, "tune", "file") is False and IS.names(project) == {"tune": "mine.wav"}
    assert set_it(tab, "tune", "") and set_it(tab, "enter", "") and IS.said(project) == ""
    assert set_it(tab, "nothing", "none") is False
    tab._project_feed = lambda: SF                                           # Spike 2 has no such page
    assert set_it(tab, "tune", "none") is False


def test_every_catalog_has_the_rows():
    for lang in ("de", "es", "fr"):
        with open(os.path.join(REPO, "pinball_decryptor", "webui", "static", "i18n", lang + ".json"), encoding="utf-8") as f:
            d = json.load(f)
        for label, stock, tip in IS.ROWS.values():
            assert label in d and tip in d and stock in d
        assert F.INITIALS_TIP in d
