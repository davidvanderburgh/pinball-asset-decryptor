"""PAD-2489: a callout's words on a Stern Spike 1 game's dot display.

The table of words is made here from captions.cfg and the card's own list of recordings; the machine's side
(tools/padvm/s1/s1_captions.h) is compiled and driven like the settings page.  Needs gcc: Linux CI runs that part."""
import pytest

from pinball_decryptor.core import captions as CC
from pinball_decryptor.plugins import title_store as TS
from pinball_decryptor.plugins.stern import spike1_captions as SC
from tests.test_pad2450_s1_page import CHANGE, NEXT, OPEN, SAVE, Rig, needs_gcc

ON = "captions = on medium bottom white see_through\n"
TABLE = ('#define S1_CAPTIONS 3\nstatic const struct { uint64_t off; uint32_t ms; const char *words; const uint16_t *due; } S1_CAP[3] = {\n'
         '    {0x1000ULL, 1000u, "HODOR", 0},\n'
         '    {0x2000ULL, 3000u, "YOU KNOW NOTHING JON SNOW AND I AM ONLY HERE TO SAY SO AGAIN", 0},\n'
         '    {0x100003000ULL, 0u, "FAR ALONG THE CARD", 0},\n};\n')


def test_the_words_fit_the_displays_letters():
    assert SC.plain("Caf\u00e9 \u2013 d\u00e9j\u00e0 vu; it's  [big]_\u00df") == "CAFE DEJA VU, IT'S (BIG) SS"
    assert SC.plain("\u4e16\u754c") == ""


def _cfg(tmp_path, title, *rows):
    (tmp_path / "title.cfg").write_text(title, encoding="utf-8")
    (tmp_path / CC.CFG_NAME).write_text("".join("%s\t%d\t%s\n" % r for r in rows), encoding="utf-8")
    return str(tmp_path)


def test_the_words_are_read_only_when_captions_are_on(tmp_path):
    row = ("callouts/idx0021-t2.wav", 1500, "Hodor!")
    assert SC.lines(_cfg(tmp_path, ON, row)) == {(21, 1): (1500, "HODOR!", ())}
    assert SC.lines(_cfg(tmp_path, "captions = off\n", row)) == {}
    assert SC.lines("") == {}


def test_a_recording_is_found_by_its_place_on_the_card():
    found = {(1, 0): (10, "ONE"), (2, 1): (20, "TWO"), (3, 0): (30, "ONE"), (4, 0): (40, "OTHER"), (9, 0): (9, "GONE")}
    records = [{"idx": 1, "tracks": [(900, 1)]}, {"idx": 2, "tracks": [(500, 1), (300, 1)]},
               {"idx": 3, "tracks": [(900, 1)]}]
    assert SC.by_offset(found, records) == [(300, 20, "TWO"), (900, 10, "ONE")]
    # the same recording with other words on another entry: nobody knows which is right
    assert SC.by_offset(found, records + [{"idx": 4, "tracks": [(900, 1)]}]) == [(300, 20, "TWO")]


def test_the_table_quotes_the_words(tmp_path, monkeypatch):
    d = _cfg(tmp_path, ON, ("a/idx0001.wav", 700, 'He said "what??"'))
    card = tmp_path / "card.iso"
    said = []
    assert SC.table_c(d, str(card), log=lambda t, *a: said.append(t)) == "" and "no card image" in said[0]
    card.write_bytes(b"x")
    monkeypatch.setattr(SC, "_records", lambda c: [{"idx": 1, "tracks": [(0x1234, 1)]}])
    text = SC.table_c(d, str(card))
    assert "#define S1_CAPTIONS 1\n" in text and '{0x1234ULL, 700u, "HE SAID \\"WHAT?\\?\\"", 0}' in text


def _rig(tmp_path, monkeypatch, title=ON, modes=True):
    mk = TS.store("s1m").mk()
    real = mk.rules_h
    if not modes:
        monkeypatch.setattr("tests.test_pad2450_s1_page.MODES", {})
    monkeypatch.setattr(mk, "rules_h", lambda d, port: real(d, port) + TABLE)
    return Rig(tmp_path, title)


def _on(rig):
    """Off to start with: switched on on the page."""
    assert rig("say=1000", "words") == ["no words"]
    rig(OPEN, CHANGE, SAVE)
    return rig


@needs_gcc
def test_the_words_come_and_go_with_the_callout(tmp_path, monkeypatch):
    rig = _on(_rig(tmp_path, monkeypatch))
    assert rig("words", "say=1000", "words", "t500", "words", "over", "t100", "words", "t100", "words") == [
        "no words", "words on rows 23-31", "words on rows 23-31", "words on rows 23-31", "no words"]
    assert "captions: HODOR" in rig.log
    assert rig("say=1001", "words", "say=100003000", "words") == ["no words", "words on rows 23-31"]
    assert rig("say=1000", "words", "say=1001", "words") == ["words on rows 23-31", "no words"]    # replaced on its channel


@needs_gcc
def test_long_words_go_by_two_lines_at_a_time(tmp_path, monkeypatch):
    rig = _on(_rig(tmp_path, monkeypatch))
    got = rig("say=2000", *[w for _ in range(6) for w in ("words", "t500")])
    assert got[0] == "words on rows 15-31" and all(g.startswith("words") for g in got)


@needs_gcc
def test_captions_and_quiet_hours_share_the_page(tmp_path, monkeypatch):
    """PAD-2545: a row each, in the app's order; one does not switch the other."""
    from pinball_decryptor.core import machine_page as MP
    title = "colour_blind = red_green\nquiet_hours = 22:00 08:00 10\n" + ON
    rig = _rig(tmp_path, monkeypatch, title)
    night = ["vol=30", "clock=23:00", "t1000", "amp", "say=1000", "words"]
    rows = rig(OPEN, "show", NEXT, "show", NEXT, "show", NEXT, "show")
    assert rows == ["OPEN COLOR BLIND  1/4 = RED-GREEN", "OPEN QUIET HOURS  2/4 = OFF", "OPEN CAPTIONS  3/4 = OFF",
                    "OPEN CAPTION PLACE  4/4 = BOTTOM"]
    cfg = dict(x.split(" = ") for x in title.splitlines())
    page = MP.page(TS.checker(), "spike1", cfg, parts=TS.caption_parts("s1m", "GOT_LE-1_37"))
    assert ["OPEN %s = %s" % (r["heading"], r["values"][r["at"]]) for r in page["rows"]] == rows
    assert rig(night) == ["main 30 center 30 knocks 0 shakes 0", "no words"]
    rig(OPEN, NEXT, CHANGE, SAVE)
    assert rig(night) == ["main 10 center 10 knocks 0 shakes 0", "no words"]
    rig(OPEN, NEXT, NEXT, CHANGE, SAVE)
    assert rig(night) == ["main 10 center 10 knocks 0 shakes 0", "words on rows 23-31"]
    rig(OPEN, NEXT, CHANGE, SAVE)
    assert rig(night) == ["main 30 center 30 knocks 0 shakes 0", "words on rows 23-31"]
    assert "quiet_hours = 0" in rig.saved.read_text() and "captions = 1" in rig.saved.read_text()


@needs_gcc
def test_the_page_switches_captions_with_no_mode_at_all(tmp_path, monkeypatch):
    rig = _rig(tmp_path, monkeypatch, modes=False)
    assert rig(OPEN, "show", NEXT, "show", NEXT, "show") == [
        "OPEN CAPTIONS  1/2 = OFF", "OPEN CAPTION PLACE  2/2 = BOTTOM", "OPEN CAPTIONS  1/2 = OFF"]
    assert _on(rig)("say=1000", "words") == ["words on rows 23-31"]          # kept over a restart
    assert rig(OPEN, NEXT, CHANGE, SAVE, "say=1000", "words") == ["words on rows 0-8"]
    assert "capplace = 1" in rig.saved.read_text()
    assert rig(OPEN, CHANGE, SAVE, "say=1000", "words") == ["no words"]
