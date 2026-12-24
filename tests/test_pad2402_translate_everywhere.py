"""PAD-2402: Translate on every maker with a Text or an Audio tab.  The words here are our own, not a game's."""

import dataclasses
import os
import struct

import pytest

from pinball_decryptor.core import registry, voice_world
from pinball_decryptor.core import translate as T
from pinball_decryptor.webui import text_rules
from pinball_decryptor.webui import translate_text as X
from tests import test_webui_audio as A
from tests.test_pad2336_translate import _idle, _rows, _table, _tr, fakes  # noqa: F401 (fixture)
from tests.webui_harness import web_app

REAL = [("SHOOT THE TOWER", "SCHIESS AUF DEN TURM", "TIREZ SUR LA TOUR", "TIRA A LA TORRE", "TIRA ALLA TORRE"),
        ("THE TOWER IS OPEN", "DER TURM IST OFFEN", "LA TOUR EST OUVERTE", "LA TORRE ESTA ABIERTA", "LA TORRE E APERTA"),
        ("TILT",) * 5]
#: five names have a line's shape too, and stand alone
NAMES = ("ANNA", "BERTA", "CARLA", "DORIS", "EDITH")


def _sam():
    from pinball_decryptor.plugins.stern.sam_text import BASE
    data, at = bytearray(0x100), []
    for five in REAL + [NAMES]:
        at.append([])
        for s in five:
            at[-1].append(BASE + len(data))
            data += s.encode() + b"\0"
    data += b"\0" * (-len(data) % 4 + 16)
    for i, five in enumerate(at):
        if i == len(REAL):
            data += b"\xff" * 64
        data += struct.pack("<6I", *five, 0)
    return bytes(data + b"\xff" * 64)


def _a64():
    """A 64-bit program: its file holds zeros where the pointers go, and the relocations say what they are."""
    va, data, rel = 0x400000, bytearray(0x200), []
    at = []
    for five in REAL + [NAMES]:
        at.append([])
        for s in five:
            at[-1].append(va + len(data))
            data += s.encode() + b"\0"
    data += b"\0" * (-len(data) % 8)
    for i, five in enumerate(at):
        if i == len(REAL):
            data += b"\0" * 64
        for p in five:
            rel.append((va + len(data), 1027, p))
            data += b"\0" * 8
        data += b"\0" * 8
    text = len(data)
    data += b"\x1f\x20\x03\xd5" * 4
    rela = len(data)
    for r in rel:
        data += struct.pack("<QQq", *r)
    names = len(data)
    data += b"\0.text\0.rela.dyn\0.shstrtab\0"
    data += b"\0" * (-len(data) % 8)
    sh = len(data)
    for name, start, size in ((0, 0, 0), (1, text, 16), (7, rela, 24 * len(rel)), (17, names, 27)):
        data += struct.pack("<IIQQQQIIQQ", name, 1, 0, va + start, start, size, 0, 0, 0, 0)
    data[:64] = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 3, 183, 1, va, 64, sh, 0, 64, 56, 1, 64, 4, 3)
    data[64:120] = struct.pack("<IIQQQQQQ", 1, 7, 0, va, va, len(data), len(data), 0x1000)
    return bytes(data)


@pytest.mark.parametrize("make", [_sam, lambda: _table(REAL + [("%d", ) * 5, NAMES])[0], _a64], ids=["sam", "spike1", "spike3"])
def test_a_game_without_a_line_table_gives_its_own_translations(make):
    from pinball_decryptor.plugins.stern import line_groups
    said = line_groups.read(make())
    assert said["de"]["SHOOT THE TOWER"] == "SCHIESS AUF DEN TURM"
    assert said["it"]["THE TOWER IS OPEN"] == "LA TORRE E APERTA"
    assert {"SHOOT THE TOWER", "THE TOWER IS OPEN", "TILT"} <= set(said["en"])


@pytest.mark.parametrize("make", [_sam, _a64], ids=["sam", "spike3"])
def test_a_list_of_names_is_not_a_translation(make):
    from pinball_decryptor.plugins.stern import line_groups
    assert "ANNA" not in line_groups.read(make())["en"]


MAKERS = [("stern", "spike1"), ("stern", "spike2"), ("stern", "spike3"), ("stern", "sam"), ("spooky", None), ("bof", None),
          ("pb", None), ("dp", None), ("ap", None), ("cgc", None), ("pedretti", None)]


@pytest.mark.parametrize("key,era", MAKERS)
def test_every_maker_with_the_tabs_has_both_halves(key, era):
    registry.load_plugins()
    mfr = registry.get_manufacturer(key)
    if era:
        mfr.set_era(era)
    try:
        assert T.text_offered(mfr) and T.audio_offered(mfr)
    finally:
        if era:
            mfr.set_era("")


def test_jersey_jack_has_the_callouts_only(tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        A._open(w, A._project(tmp_path))
        assert w.state("audio")["tr_offered"]
        assert not T.text_offered(w.window.service("audio").mfr)


class _Ear:
    """The listener, without its model: it hears the same words in every sound."""
    asked = how = None

    def __init__(self, folder, log, phase, progress, done, sounds=None, **how):
        self.folder, self.done, self.log = folder, done, log
        _Ear.how = how
        _Ear.asked = list(sounds or ("audio/vo_0001.wav", "audio/vo_0002.wav"))

    def cancel(self):
        pass

    def run(self):
        self.log("Listening")
        with open(os.path.join(self.folder, "callouts.csv"), "w", encoding="utf-8", newline="") as f:
            f.write("folder,file,seconds,classification,text\r\n")
            for rel in _Ear.asked:
                f.write("%s,%s,0.3,speech,The tower falls!\r\n" % (os.path.dirname(rel), os.path.basename(rel)))
        self.done(True, "")


@pytest.mark.parametrize("comments", [False, True])
def test_a_maker_that_renames_no_sound_listens_from_the_window(tmp_path, fakes, monkeypatch, comments):  # noqa: F811
    """With Auto-name on its Extract tab too (PAD-2360) it is that same run: the words are the sounds' comments."""
    from pinball_decryptor.core import transcribe
    from pinball_decryptor.plugins.dp import manufacturer as dp
    cls = next(c for c in vars(dp).values() if isinstance(c, type) and c.__module__ == dp.__name__)
    monkeypatch.setattr(cls, "capabilities", dataclasses.replace(cls.capabilities, transcribe=comments))
    monkeypatch.setattr(transcribe, "TranscribePipeline", _Ear)
    folder = A._project(tmp_path, ("audio/vo_0001.wav", "audio/vo_0002.wav"))
    with web_app(tmp_path, mfr="dp") as w:
        A._open(w, folder)
        assert w.call("audio.tr_open")
        got = _idle(w, "audio")
        assert got["need"] == "words" and got["can_listen"]
        w.call("audio.tr_listen")
        got = _idle(w, "audio")
        assert not got["error"] and got["need"] == ""
        assert bool(_Ear.how.get("comment_after")) == comments
        rows = {r["key"]: r for r in w.call("audio.tr_rows", 0)["rows"]}
        assert {k: r["en"] for k, r in rows.items()} == {
            "audio/vo_0001.wav": "The tower falls!", "audio/vo_0002.wav": "The tower falls!"}
    assert sorted(os.listdir(os.path.join(folder, "audio"))) == ["vo_0001.wav", "vo_0002.wav"]     # no file is renamed


def test_stern_listens_on_the_extract_tab(tmp_path, fakes):  # noqa: F811
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        A._open(w, A._project(tmp_path))
        w.call("audio.tr_open")
        assert not _idle(w, "audio")["can_listen"] and not w.call("audio.tr_listen")


# ---------------------------------------------------------------- what each maker's lines allow
def test_what_is_filled_in_stays_in_its_order():
    row = {"original": "{0} of {name:02d}", "path": "/a.cs"}
    assert not text_rules.fill_in_message(row, "{0} von {name:02d}")
    assert text_rules.fill_in_message(row, "{name:02d} von {0}")
    assert text_rules.fill_in_message(row, "von {name:02d}")


def test_a_rom_line_keeps_its_codes_and_its_language():
    from pinball_decryptor.plugins.cgc.rom_words import RomWords
    game = RomWords()
    marked, kept = T.shield("LIGHT #1F# FOR %2D", game.codes)
    assert len(kept) == 2 and T.unshield(marked, kept) == "LIGHT #1F# FOR %2D"
    row = {"path": "/rom/a.rom", "original": "SHOOT AGAIN", "budget": 11}
    assert game.held(row, "nochmal") == "NOCHMAL"
    assert game.held(row, "nochmals schiessen") is None
    assert not game.leaves(row) and game.leaves(dict(row, original="KUGEL VERLOREN"))


def test_a_rom_named_at_the_start_is_still_found(tmp_path):
    """Medieval Madness and Attack from Mars gave no lines at all."""
    from pinball_decryptor.plugins.cgc import wpc_text
    for raw, names in ((b"\x7fELF\0./mbdata/rom/\0%s.rom\0other.bin\0", None), (b"\x7fELF\0mb_106b.bin\0", {"mb_106b.bin"})):
        (tmp_path / "emumm").write_bytes(raw)
        assert wpc_text._program_names(str(tmp_path)) == names


@pytest.mark.parametrize("words,left", [
    ("SHOOT THE TOWER", False), ("Ball %d", False), ("mount -o rw /dev/sda1", True), ("FF00AA11,FF00AA12", True),
    ("--fullscreen", True)])
def test_a_pinball_brothers_program_word_is_not_a_line(words, left):
    from pinball_decryptor.plugins.pb.text import ProgramWords
    assert ProgramWords().leaves({"original": words}) is left


def test_a_word_a_godot_script_compares_is_left(tmp_path):
    from pinball_decryptor.plugins.stern.godot_text import ScriptWords
    proj = tmp_path / "godot_project"
    proj.mkdir()
    from pinball_decryptor.plugins.stern import spike3_godot_project as S
    (proj / S.META_DIR).mkdir()
    (proj / S.META_DIR / S.META_FILE).write_text('{"pack": "game"}', encoding="utf-8")
    (proj / "a.gd").write_text('func a():\n\t$Label.text = "TOWER"\n\t$Label.text = "OPEN"\n\tif mode == "TOWER":\n\t\tpass\n',
                               encoding="utf-8")
    game = ScriptWords(str(tmp_path))
    assert game.leaves({"original": "TOWER"}) and not game.leaves({"original": "OPEN"})


def test_words_a_maker_refuses_wait_for_the_user():
    class Game(T.GameWords):
        def held(self, row, words):
            return words.upper() if len(words) < 9 else None
    row = {"path": "/a.py", "original": "GO UP", "replacement": "", "budget": 40}
    line, = X.lines([row], {}, None, lambda r: False)
    assert X.land(line, ["auf"], "de", None, Game())["places"][0][1] == "AUF"
    assert X.land(line, ["nach oben gehen"], "de", None, Game())["state"] == X.CODES


def test_the_projects_own_files_stay_out_of_the_game(tmp_path):
    """translation.json and callouts.csv sat in the project's root and were packed as new game files."""
    import zipfile
    from pinball_decryptor.core.checksums import generate_checksums
    from pinball_decryptor.plugins.ap.formats import create_zip
    from pinball_decryptor.plugins.dp.pipeline import TblWritePipeline as DP
    from pinball_decryptor.plugins.pb.pipeline import WritePipeline as PB
    from pinball_decryptor.plugins.spooky.pipeline import WritePipeline as SP
    d = tmp_path / "p"
    d.mkdir()
    (d / "game.bin").write_bytes(b"x")
    generate_checksums(str(d))
    for own in ("translation.json", "callouts.csv", "voices.json", "mine.wav"):
        (d / own).write_text("{}")
    create_zip(str(d), str(tmp_path / "o.zip"))
    assert sorted(zipfile.ZipFile(tmp_path / "o.zip").namelist()) == ["game.bin", "mine.wav"]
    for cls in (DP, PB):
        w = cls.__new__(cls)
        w.assets_dir = str(d)
        assert "translation.json" not in str(w._find_extra_files({"game.bin"})), cls
        assert "callouts.csv" not in str(w._find_extra_files({"game.bin"})), cls
        assert "mine.wav" in str(w._find_extra_files({"game.bin"})), cls
    w = SP.__new__(SP)
    w.assets_dir = str(d)
    changed, added, removed = w._scan_changes()
    assert (changed, added, removed) == ([], ["mine.wav"], [])


def test_a_roms_number_keeps_its_thousands():
    from pinball_decryptor.plugins.cgc.rom_words import RomWords
    assert RomWords.codes.findall(r"BONUS CRANE=%u\,000 %d UP") == [r"%u\,000", "%d"]
