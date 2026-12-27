"""PAD-2489: captions on Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball, Dutch Pinball and
Stern Spike 1: the words by a sound's path, one title.cfg line for every maker, the rows a game's screen can use, and a
build with captions and no custom mode.  The machines themselves: scripts/proof_pad2489*.sh."""
import os
import sys
import wave

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for d in (("tools", "jjp_emu"), ("tools", "spooky_emu", "modes"), ("tools", "spooky_emu", "modes", "proc"),
          ("tools", "pb_modes"), ("tools", "dp_emu")):
    sys.path.insert(0, os.path.join(ROOT, *d))
import mkjjpmodes as MJ  # noqa: E402

from pinball_decryptor.core import captions, machine_page, staged_modes, title_options  # noqa: E402
from pinball_decryptor.plugins import mode_access  # noqa: E402

GOOD = {"on": (1, 0, 0, 1), "yes": (1, 0, 0, 1), "on large": (2, 0, 0, 1), "on Extra-Large top": (3, 1, 0, 1),
        "on solid green top small": (0, 1, 3, 2), "on outline": (1, 0, 0, 0)}
OFF = ("", "off", "no")
BAD = ("large", "on huge", "on large small", "on top top", "maybe")


def wav(path, seconds=1.0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
        w.writeframes(b"\0\0" * int(8000 * seconds))


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "proj"
    for n, s in (("Voice/Hello.wav", 1.5), ("Voice/two.wav", 2), ("Voice/noise.wav", .5), ("Voice/empty.wav", 1)):
        wav(str(p / "audio" / n), s)
    (p / "callouts.csv").write_text(
        "folder,file,seconds,classification,text\n"
        "audio/Voice,Hello.wav,1.5,speech,Hello  there\n"
        "audio/Voice,two.wav,2.0,speech,\"Shoot the ramp, now!\"\n"
        "audio/Voice,noise.wav,0.5,speech,%s\n"
        "audio/Voice,empty.wav,1.0,music,\n" % ("made up words " * 20), encoding="utf-8")
    return str(p)


# ---- the line and the rows

def test_the_line():
    for v, want in GOOD.items():
        problem, look = MJ.parse_captions(v)
        assert problem is None and tuple(look[p] for p in ("size", "place", "color", "back")) == want, v
        assert MJ.parse_captions(MJ.captions_value(look)) == (None, look), v
        assert MJ.captions_on({"captions": v}) and captions.on({"captions": v})
    for v in OFF:
        assert MJ.parse_captions(v) == (None, None) and not captions.on({"captions": v}), v
    for v in BAD:
        assert MJ.parse_captions(v)[0] and MJ.parse_captions(v)[1] is None, v


def test_the_rows():
    rows = MJ.caption_rows({"captions": "on large top"})
    assert [r["key"] for r in rows] == ["captions", "capsize", "capplace", "capcolor", "capback"]
    assert [r["default"] for r in rows] == ["Off", "Large", "Top", "White", "See-through"]
    assert all(len(r["help"]) <= 63 and len(r["label"]) <= 32 and r["default"] in r["values"] for r in rows)
    assert [r["key"] for r in MJ.caption_rows({"captions": "on"}, ("place",))] == ["captions", "capplace"]
    assert MJ.caption_rows({}) == MJ.caption_rows({"captions": "off"}) == MJ.caption_rows({"captions": "on huge"}) == []


def test_the_look_the_app_offers():
    look = title_options.caption_look(MJ, "on large", ("size", "place"))
    assert [(p["part"], p["choices"][p["at"]]["value"], p["choices"][p["stock"]]["value"]) for p in look] == [
        ("size", "large", "medium"), ("place", "bottom", "bottom")]


def test_it_is_on_every_page_that_can_and_on_no_other():
    for name, look in machine_page.LOOKS.items():
        assert ("captions" in look["order"]) == (name not in ("cgc", "pedretti")), name


def test_no_mode_is_needed(tmp_path, monkeypatch):
    import mkdpmulti
    assert "captions" in mode_access.ALONE_KEYS and mkdpmulti.ALONE_KEYS == mode_access.ALONE_KEYS
    assert b"captions" in staged_modes._TITLE_KEYS
    from pinball_decryptor.plugins import padrules_modes
    M = padrules_modes.maker("s1m")
    monkeypatch.setattr(M, "title_dir", lambda label, seed=True: str(tmp_path))
    (tmp_path / "title.cfg").write_text("colour_blind = on\n", encoding="utf-8")
    assert staged_modes.title_extras(M, "x") == []
    (tmp_path / "title.cfg").write_text("colour_blind = on\ncaptions = on top\n", encoding="utf-8")
    assert staged_modes.title_extras(M, "x") == [("access", "captions")] and padrules_modes.captions_on(M, "x")
    assert captions.on_folder(str(tmp_path))


# ---- the words

def test_the_file(project, tmp_path):
    lines, old = captions.collect(project)
    assert old == [] and lines == {"audio/voice/hello.wav": (1500, "Hello there"),
                                   "audio/voice/two.wav": (2000, "Shoot the ramp, now!")}
    home = tmp_path / "modes"
    home.mkdir()
    said = []
    assert captions.sync(project, str(home), {"captions": "on"}, log=lambda t, *a: said.append(t)) == 2
    assert (home / "captions.cfg").read_bytes() == (
        b"audio/voice/hello.wav\t1500\tHello there\naudio/voice/two.wav\t2000\tShoot the ramp, now!\n")
    assert captions.sync("", str(home), {"captions": "on"}) == 2                 # no project open: the last words stay
    assert captions.sync(project, str(home), {"captions": "off"}) == 0
    assert not (home / "captions.cfg").exists() and "2 callouts" in said[0]


def test_two_recordings_one_path_get_no_caption(project):
    assert captions.collect(project, at=lambda rel: "same.wav")[0] == {}


def test_correcting_words(project):
    assert [r["rel"] for r in captions.word_list(project)][0].lower().startswith("audio/voice/")
    assert captions.save_words(project, "audio/Voice/Hello.wav", " Hi   you ")
    assert captions.collect(project)[0]["audio/voice/hello.wav"] == (1500, "Hi you")
    assert not captions.save_words(project, "audio/Voice/none.wav", "x")


def test_no_words(tmp_path):
    assert captions.refusal(str(tmp_path)) == captions.NO_WORDS
