"""PAD-2336: Translate… on the Text and Audio tabs.  The words here are our own, not a game's."""

import json
import os
import re
import struct

import pytest

from pinball_decryptor.core import translate as T
from pinball_decryptor.core import translate_model, voice_groups, voice_world
from pinball_decryptor.core.text_manifest import fill_in_codes
from pinball_decryptor.webui import translate as W
from pinball_decryptor.webui import translate_text as X
from tests import test_webui_audio as A
from tests import test_webui_text as TT
from tests.webui_harness import web_app

LANGS = sorted(T.LANGS)


def _model(said, score=-0.2):
    asked = []

    def ask(text):
        asked.append(text)
        return said.get(text, "Wort " * len(text.split())).strip(), score
    ask.asked = asked
    return ask


# ---------------------------------------------------------------- the engine
def test_plain_spells_as_the_games_do():
    assert T.plain("Größe ÜBER Über", "de") == "Groesse UEBER Ueber"
    assert T.plain("¡Bola número 1 à côté!", "es") == "Bola numero 1 a cote!"


def test_codes_are_kept_in_order_or_refused():
    marked, kept = T.shield("PLAYER %d HAS %'d%%")
    assert "%" not in marked and len(kept) == 3
    assert T.unshield(marked, kept) == "PLAYER %d HAS %'d%%"
    assert T.unshield("<2> <1> <3>", kept) is None
    assert T.unshield("<1> <2>", kept) is None


@pytest.mark.parametrize("lang", LANGS)
def test_the_phrasebooks_hold_together(lang):
    path = os.path.join(os.path.dirname(T.__file__), "phrases", lang + ".json")
    entries = json.load(open(path, encoding="utf-8"))
    others = [json.load(open(path.replace(lang + ".json", o + ".json"), encoding="utf-8")) for o in LANGS]
    assert all(set(entries) == set(o) for o in others)
    for en, said in entries.items():
        said = [said] if isinstance(said, str) else said
        for w in said:
            assert w.strip() and w.count("{x}") == en.count("{x}"), (en, w)
            assert re.findall(r"<\d+>", w) == re.findall(r"<\d+>", en), (en, w)
            assert all(ord(c) < 128 for c in T.plain(w, lang)), (en, w)


@pytest.mark.parametrize("lang", LANGS)
def test_the_phrasebook_goes_before_the_model(lang):
    model = _model({})
    p = T.Proposer(lang, model=model)
    got = p.propose("EXTRA BALL")
    if got is not None:
        assert got["source"] == T.PHRASEBOOK
    assert p.propose("GAME OVER") is None or p.propose("GAME OVER")["source"] == T.PHRASEBOOK
    assert not model.asked


def test_the_games_own_words_go_first():
    p = T.Proposer("de", stock={"SHOOT AGAIN": "NOCHMAL SCHIESSEN"}, model=_model({}))
    got = p.propose("SHOOT AGAIN")
    assert (got["text"], got["source"], got["look"]) == ("NOCHMAL SCHIESSEN", T.GAME, "")


def test_what_has_no_words_is_left():
    p = T.Proposer("de", model=_model({}), names={"MOTHRA": "Mothra"})
    for s in ("%d", "1,000,000", "MOTHRA", "node_name_3", "clip.mp4"):
        assert p.propose(s) is None, s


def test_a_doubtful_answer_is_marked():
    sure, guess = (T.Proposer("fr", book=T.Phrasebook({}), model=_model({}, s)) for s in (-0.1, -2.0))
    assert sure.propose("The tower falls down now")["look"] == ""
    assert guess.propose("The tower falls down now")["look"] == T.UNSURE


@pytest.mark.parametrize("line, said", [
    (" ROW: %d    SUM: %d ", " WORT: %d    WORT: %d "),         # two columns
    ("SIGNAL: %d\\nNAME: %s", "WORT: %d\\nWORT: %s"),           # a label on each line
    ("LOOK AT %d\\n%s", "WORT %d\\n%s"),
    ("Part %s\\n  file %d", "Wort %s\\n  Wort %d"),
    ("Part %s\\n\\nfile %d", "Wort %s\\n\\nWort %d"),
])
def test_a_line_the_game_lays_out_keeps_its_gaps_and_breaks(line, said):
    def model(text):
        return re.sub(r"[A-Za-z][A-Za-z ]*[A-Za-z]", "Wort", text), -0.1
    assert T.Proposer("de", book=T.Phrasebook({}), model=model).propose(line)["text"] == said


def test_a_sentence_over_two_lines_is_translated_whole():
    asked = []
    T.Proposer("de", book=T.Phrasebook({}), model=lambda t: (asked.append(t), (t, -0.1))[1]).propose("SHOOT %d RAMPS\\nTO WIN")
    assert len(asked) == 1 and asked[0].endswith("<1> ramps to win")


def test_a_lost_code_is_not_offered():
    got = T.Proposer("fr", book=T.Phrasebook({}), model=lambda t: ("rien du tout", -0.1)).propose("COLLECT %d TOWERS NOW")
    assert got["text"] == "" and got["look"] == T.CODES


@pytest.mark.parametrize("lang", LANGS)
def test_every_proposal_keeps_what_the_game_fills_in(lang):
    p = T.Proposer(lang, model=lambda t: ("Wort " + " ".join(re.findall(r"<\d+>", t)), -0.1))
    for en in ("PLAYER %d", "BALL %d", "%d BALL%P1//S/% LEFT", "%s IS LIT", "%'d POINTS", "SHOOT %s FOR %d"):
        got = p.propose(en)
        for w in [got["text"]] + got["short"] if got and got["text"] else []:
            assert fill_in_codes(w) == fill_in_codes(en), (en, w)


def test_line_breaks_are_spread_again():
    got = T.Proposer("de", book=T.Phrasebook({}), model=lambda t: ("eins zwei drei vier", -0.1)).propose("ONE TWO\\nTHREE FOUR")
    assert got["text"] == "EINS ZWEI\\nDREI VIER"


def test_german_talks_to_a_friend():
    assert T.familiar("Drücken Sie den Knopf") == "Drücke den Knopf"


def test_translation_file_keeps_the_users_words_and_the_other_half(tmp_path):
    text, calls = T.Translation(str(tmp_path)), T.Translation(str(tmp_path))
    text.lang = calls.lang = "de"
    T.Translation.edit(text.text, "A", "Meins")
    T.Translation.put(text.text, "A", {"text": "Seins", "short": [], "source": T.MODEL, "look": ""})
    text.save("text")
    T.Translation.put(calls.callouts, "a.wav", {"text": "Ton", "short": [], "source": T.MODEL, "look": ""}, en="Sound")
    calls.save("callouts")                              # it was opened before the text was there
    got = T.Translation(str(tmp_path))
    assert got.text["A"]["to"] == "Meins" and got.callouts["a.wav"]["to"] == "Ton"
    (tmp_path / T.FILENAME).write_text("[broken", encoding="utf-8")
    assert T.Translation(str(tmp_path)).langs == {}


def test_a_new_wording_drops_the_old_take():
    where = {"a": {"to": "Alt", "take": "x.wav"}}
    T.Translation.put(where, "a", {"text": "Neu", "short": [], "source": T.MODEL, "look": ""})
    assert "take" not in where["a"]


@pytest.mark.parametrize("text", ["Thank you.", "Thank you for watching.", "7", "you", "I'm going to go to the next one.",
                                  "We will be right back. We will be right back."])
def test_what_a_listener_makes_of_noise(text):
    assert W.doubtful(text)


@pytest.mark.parametrize("text", ["Jackpot!", "Jackpot! Jackpot!", "Shoot the left ramp.", "Ball locked."])
def test_what_a_game_says(text):
    assert not W.doubtful(text)


def test_long_lines_are_spoken_in_pieces():
    text = "One two three. " * 60
    got = voice_world.pieces(text, 100)
    assert max(map(len, got)) <= 100 and " ".join(got) == text.strip()


# ---------------------------------------------------------------- how a line lands
class _Fit:
    """Boxes ten letters wide, that go down to half the size."""

    def drawn(self, path, original):
        return original != "NODE NAME"

    def check(self, path, original, words, stand_ins=()):
        n = len(words)
        return {"words": words, "state": X.FITS if n <= 10 else X.SHRINK if n <= 20 else X.LONG,
                "size": 100 if n <= 10 else max(50, 1000 // n)}


def _scene(en, **more):
    return dict({"path": "/g/aaaaaaaaaaaaaaaaaaaa/scene.radium", "original": en, "replacement": ""}, **more)


def test_only_words_a_player_reads_are_lines():
    rows = [_scene("BALL ONE"), _scene("NODE NAME"), _scene("BALL ONE"), _scene("123"),
            {"path": "/g/game", "original": "SHOWN", "replacement": "", "budget": 20},
            {"path": "/g/game", "original": "log: failed", "replacement": "", "budget": 20}]
    got = X.lines(rows, {"SHOWN": "SHOWN"}, _Fit())
    assert [(ln.en, len(ln.rows)) for ln in got] == [("BALL ONE", 2), ("SHOWN", 1)]


def test_a_program_word_that_names_a_text_box_stays(tmp_path):
    """The game looks the box up by that word: translated, it finds none and crashes.  A scene's own line is safe."""
    from pinball_decryptor.plugins.stern import scene_render
    folder = tmp_path / "images" / "scene_textures"
    folder.mkdir(parents=True)
    (folder / "scene_tree.json").write_text(json.dumps(
        {"/g/a/scene.radium": {"objects": {"1": {"name": "Bar.Region", "kids": [{"name": "Country"}]}}}}), "utf-8")
    fit = _Fit()
    fit.names = scene_render.box_names(str(tmp_path))
    assert {"Country", "Bar", "Region", "Bar.Region"} == set(fit.names)
    prog = [{"path": "/g/game", "original": w, "replacement": "", "budget": 20} for w in ("Country", "COUNTRY")]
    got = X.lines(prog + [_scene("Country")], None, fit)
    assert {ln.en: [r["path"] for r in ln.rows] for ln in got} == {
        "COUNTRY": ["/g/game"], "Country": [_scene("")["path"]]}


def test_a_box_the_layout_leaves_out_is_still_a_line(tmp_path):
    """"PRESS START" under the credits: hidden at the moment the layout shows, drawn later."""
    from pinball_decryptor.plugins.stern import text_fit
    folder = tmp_path / "images" / "scene_textures"
    folder.mkdir(parents=True)
    path = "/g/a/scene.radium"
    (folder / "scene_layout.json").write_text(json.dumps({path: {"texts": [], "sprites": []}}), "utf-8")
    (folder / "scene_tree.json").write_text(json.dumps({path: {"objects": {"1": {
        "name": "Hidden", "comps": [{"kind": "Text", "text": "GO NOW", "rect": [0, 0, 90, 20]}]}}}}), "utf-8")
    fit = text_fit.Fitter(str(tmp_path))
    assert fit.drawn(path, "GO NOW") and len(fit.boxes(path, "GO NOW")) == 1
    assert not fit.drawn(path, "Hidden")


def test_a_shorter_wording_is_taken_before_small_letters():
    line = X.lines([_scene("BALL ONE")], None, _Fit())[0]
    assert X.land(line, ["ACHTZEHN BUCHSTABEN", "KUGEL 1"], "de", _Fit())["to"] == "KUGEL 1"
    got = X.land(line, ["ELF ZEICHEN"], "de", _Fit())
    assert (got["state"], got["size"]) == (X.SHRINK, 90)
    assert X.land(line, ["X" * 30], "de", _Fit())["state"] == X.LONG


def test_a_line_over_its_slot_or_without_its_code_cannot_be_used():
    fixed = {"path": "/g/game", "original": "MOTHRA", "replacement": "", "budget": 6, "fixed": True}
    assert X.land(X.lines([fixed])[0], ["MOTHRA DIE GROSSE"], "de")["state"] == X.SLOT
    assert X.land(X.lines([{"path": "/g/game", "original": "%d LEFT", "replacement": "", "budget": 40}])[0], ["NOCH VIELE"], "de")["state"] == X.CODES


# ---------------------------------------------------------------- the game's own translations
def _table(lines):
    """A 32-bit ARM ELF with a table of *lines*, five pointers and a zero each."""
    base, data, ptrs = 0x10000, bytearray(0x100), []
    for entry in lines:
        ptrs.append([])
        for s in entry:
            ptrs[-1].append(base + len(data))
            data += s.encode("latin1") + b"\0"
    data += b"\0" * (-len(data) % 4)
    entries = []
    for p in ptrs:
        entries.append(base + len(data))
        data += struct.pack("<6I", *p, 0)
    table = base + len(data)
    data += struct.pack("<%dI" % len(entries), *entries)
    head = b"\x7fELF\x01\x01\x01" + b"\0" * 9 + struct.pack("<HHIIIIIHHHHHH", 2, 40, 1, base, 52, 0, 0, 52, 32, 1, 0, 0, 0)
    data[:len(head)] = head
    data[52:84] = struct.pack("<8I", 1, 0, base, base, len(data), len(data), 7, 0x1000)
    return bytes(data), table, len(entries)


def test_the_games_own_translations_are_read_and_kept(tmp_path):
    from pinball_decryptor.plugins.stern import stock_lines
    raw, at, n = _table([("SHOOT NOW", "JETZT", "TIREZ", "TIRA", "TIRA ORA"), ("TOWER",) * 5])
    said = stock_lines.read(raw, at, n, shown=("SHOWN LINE", "lamp name"))
    assert said["de"] == {"SHOOT NOW": "JETZT"} and set(said["en"]) == {"SHOOT NOW", "TOWER", "SHOWN LINE"}
    stock_lines.save(str(tmp_path), said)
    assert stock_lines.load(str(tmp_path)) == said
    assert stock_lines.stock_lines(str(tmp_path), "it") == {"SHOOT NOW": "TIRA ORA"}
    assert stock_lines.stock_lines(str(tmp_path / "none"), "it") == {}


# ---------------------------------------------------------------- the window
class _Translator:
    def __init__(self, lang):
        self.lang = lang

    def __call__(self, text):
        return "%s: %s" % (self.lang, text), -0.1

    def close(self):
        pass


class _Speaker:
    said = []

    def say(self, text, voice, speed, out, lang="de"):
        if "bad" in text:
            raise voice_world.VoiceError("The voice stopped.")
        _Speaker.said.append((text, voice, speed, lang))
        A._wav(out, 0.4 / speed)
        return {}

    def close(self):
        pass


@pytest.fixture
def fakes(monkeypatch):
    monkeypatch.setattr(translate_model, "Translator", _Translator)
    monkeypatch.setattr(translate_model, "missing", lambda lang: [])
    monkeypatch.setattr(voice_world, "Speaker", _Speaker)
    monkeypatch.setattr(voice_world, "missing", lambda: [])
    monkeypatch.setattr(voice_world, "why_not", lambda: "")
    _Speaker.said = []


def _tr(w, ns):
    return w.state(ns).get("tr")


def _idle(w, ns):
    TT._wait(w, lambda: _tr(w, ns) and not _tr(w, ns)["busy"])
    return _tr(w, ns)


def _rows(w, ns):
    return {r["en"]: r for r in w.call(ns + ".tr_rows", 0)["rows"]}


def _text_rows():
    return [_scene("THE TOWER FALLS"), _scene("BALL ONE", path="/g/bbbbbbbbbbbbbbbbbbbb/scene.radium"),
            _scene("BALL ONE")]


def test_text_from_proposal_to_the_text_tab_and_back(tmp_path, fakes):
    folder = TT._manifest(tmp_path, _text_rows())
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        TT._open(w, folder)
        assert w.state("text")["tr_offered"] and w.call("text.tr_open")
        assert _idle(w, "text")["lang"] == "de"
        w.call("text.tr_start")
        assert not _idle(w, "text")["error"]
        rows = _rows(w, "text")
        assert set(rows) == {"THE TOWER FALLS", "BALL ONE"} and rows["BALL ONE"]["n"] == 2
        w.call("text.tr_edit", "BALL ONE", "KUGEL 1")
        w.call("text.tr_tick", ["THE TOWER FALLS"], False)
        w.call("text.tr_apply")
        w.drain()
        svc = w.window.service("text")
        assert [r["replacement"] for r in svc._text_rows if r["original"] == "BALL ONE"] == ["KUGEL 1"] * 2
        assert not [r for r in svc._text_rows if r["original"] == "THE TOWER FALLS" and r["replacement"]]
        assert _rows(w, "text")["BALL ONE"]["used"]
        w.call("text.tr_close")
        w.call("text.tr_open")                          # it opens as it was left
        _idle(w, "text")
        assert _rows(w, "text")["BALL ONE"]["to"] == "KUGEL 1"
        w.call("text.tr_tick", ["BALL ONE"], False)
        w.call("text.tr_apply")
        w.drain()
        assert not any(r["replacement"] for r in svc._text_rows)


def test_a_line_the_user_changed_is_left_alone(tmp_path, fakes):
    rows = _text_rows()
    rows[1]["replacement"] = "MINE"
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        TT._open(w, TT._manifest(tmp_path, rows))
        w.call("text.tr_open")
        _idle(w, "text")
        w.call("text.tr_start")
        _idle(w, "text")
        assert not _rows(w, "text")["BALL ONE"]["on"]
        w.call("text.tr_apply")
        w.drain()
        assert "MINE" in [r["replacement"] for r in w.window.service("text")._text_rows]


def test_each_language_has_its_own_words(tmp_path, fakes):
    with web_app(tmp_path, mfr="stern", era="spike2", settings={"ui_language": "fr"}) as w:
        TT._open(w, TT._manifest(tmp_path, _text_rows()))
        w.call("text.tr_open")
        assert _idle(w, "text")["lang"] == "fr"
        w.call("text.tr_edit", "BALL ONE", "BILLE 1")
        w.call("text.tr_lang", "it")
        _idle(w, "text")
        assert _rows(w, "text")["BALL ONE"]["to"] == ""
        w.call("text.tr_lang", "fr")
        _idle(w, "text")
        assert _rows(w, "text")["BALL ONE"]["to"] == "BILLE 1"


def test_lines_in_one_scene_share_the_smaller_size(tmp_path, fakes, monkeypatch):
    from pinball_decryptor.plugins.stern import text_layout
    monkeypatch.setattr(X, "_place", lambda r, words, line, fitter: (X.FITS if r["original"] == "THIRD" else X.SHRINK, words,
                                                                       {"FIRST": 95, "SECOND": 90}.get(r["original"], 100)))
    folder = TT._manifest(tmp_path, [_scene(s) for s in ("FIRST", "SECOND", "THIRD")])
    path = _scene("FIRST")["path"]
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        TT._open(w, folder)
        w.call("text.tr_open")
        _idle(w, "text")
        for s in ("FIRST", "SECOND", "THIRD"):
            w.call("text.tr_edit", s, "WORT")
        w.call("text.tr_apply")
        assert {k: v["size"] for k, v in text_layout.load(folder)[path].items()} == {"FIRST": 90, "SECOND": 90}
        w.call("text.tr_tick", ["FIRST", "SECOND"], False)
        w.call("text.tr_apply")
        assert text_layout.load(folder) == {}


def test_a_line_the_scene_breaks_in_two_is_resized_too(monkeypatch):
    from pinball_decryptor.plugins.stern import scene_layout
    kf = {"rect": (0, 0, 9, 9), "rect_off": 0, "align_off": 16, "spacing_off": 20, "spacing": 1.0, "table": None, "font_name": ""}
    monkeypatch.setattr(scene_layout, "text_layout_offsets", lambda *a: {"TWO\nLINES": [kf]})
    _p, n, notes = scene_layout.text_layout_patches(b"\0" * 64, None, None, {"TWO LINES": {"dx": 4}})
    assert n == 1 and not notes


def _spoken_project(tmp_path):
    names = ("audio/idx0001.wav", "audio/idx0002.wav", "audio/idx0003 - SE GZ FX BOOM.wav", "audio/idx0004.wav",
             "audio/idx0005 - SE GZ VO TOWER FALLS.wav")
    folder = A._project(tmp_path, names)
    said = ("The tower falls!", "Thank you for watching.", "Boom boom", "", "")
    with open(os.path.join(folder, "callouts.csv"), "w", encoding="utf-8", newline="") as f:
        f.write("folder,file,seconds,classification,text\r\n")
        for rel, words in zip(names, said):
            f.write("audio,%s,0.3,%s,%s\r\n" % (os.path.basename(rel), "speech" if words else "non-speech", words))
    return folder


def test_callouts_are_spoken_into_their_sounds_and_back(tmp_path, fakes):
    folder = _spoken_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        A._open(w, folder)
        assert w.state("audio")["tr_offered"] and w.call("audio.tr_open")
        assert _idle(w, "audio")["need"] == ""
        w.call("audio.tr_start")
        _idle(w, "audio")
        rows = {r["key"]: r for r in w.call("audio.tr_rows", 0)["rows"]}
        # an effect is not a line, and neither noise nor a guess from a code name is ticked
        assert {os.path.basename(k)[:7]: r["on"] for k, r in rows.items()} == {"idx0001": True, "idx0002": False, "idx0005": False}
        key = "audio/idx0001.wav"
        w.call("audio.tr_hear", key)
        assert os.path.isfile(_idle(w, "audio")["heard"]["path"])
        w.call("audio.tr_apply")
        svc = A._svc(w)
        TT._wait(w, lambda: key in svc._assign)
        assert list(svc._assign) == [key] and os.path.isfile(svc._assign[key])
        assert os.path.dirname(svc._assign[key]).startswith(folder.rstrip("/\\"))
        _idle(w, "audio")
        assert _Speaker.said[-1][3] == "de"
        w.call("audio.tr_tick", [key], False)
        w.call("audio.tr_apply")
        TT._wait(w, lambda: not svc._assign)


def test_a_long_line_is_said_faster(tmp_path, fakes):
    folder = _spoken_project(tmp_path)                  # the original is 0.2 s and the voice takes 0.4 s
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        A._open(w, folder)
        w.call("audio.tr_open")
        _idle(w, "audio")
        w.call("audio.tr_edit", "audio/idx0001.wav", "Der Turm")
        w.call("audio.tr_hear", "audio/idx0001.wav")
        _idle(w, "audio")
        assert all(s[2] <= W._FASTEST for s in _Speaker.said)


def test_a_voice_that_fails_is_said_and_nothing_is_lost(tmp_path, fakes):
    folder = _spoken_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        A._open(w, folder)
        w.call("audio.tr_open")
        _idle(w, "audio")
        w.call("audio.tr_edit", "audio/idx0001.wav", "bad")
        w.call("audio.tr_edit", "audio/idx0002.wav", "gut")
        w.call("audio.tr_apply")
        svc = A._svc(w)
        TT._wait(w, lambda: "audio/idx0002.wav" in svc._assign)
        _idle(w, "audio")
        assert "audio/idx0001.wav" not in svc._assign and "could not be spoken" in _tr(w, "audio")["said"]


def test_without_a_transcript_it_says_what_to_do(tmp_path, fakes):
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        A._open(w, A._project(tmp_path))
        w.call("audio.tr_open")
        assert _idle(w, "audio")["need"] == "words"


@pytest.mark.parametrize("mfr,era", [("stern", "spike1"), ("jjp", None)])
def test_it_is_offered_where_it_works(tmp_path, mfr, era):
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        assert not T.offered(w.window.service("text").mfr)


def test_a_code_name_is_known_from_a_line():
    assert voice_groups.code_words("SE GZ VO TOWER FALLS") is not None
    assert W._CODE_NAME.match("SE GZ FX BOOM") and not W._CODE_NAME.match("The tower falls")


def test_to_light_is_a_thing_to_do_and_a_light_stays_a_light():
    """ "to light battle" came back as an easy fight in every language."""
    from pinball_decryptor.core.translate import clear
    assert clear("ramps to light battle") == "ramps to activate battle"
    assert clear("light lock") == "activate lock"
    assert clear("bonus and light ally") == "bonus and activate ally"
    for said in ("green light", "the flashing light", "light show", "light is on"):
        assert clear(said) == said
