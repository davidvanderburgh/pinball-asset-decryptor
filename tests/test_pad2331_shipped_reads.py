"""PAD-2331: what the app would work out for Stern's own releases comes with it.

* the shipped file is current: every answer is what this code would work out. When this fails after a change to a
  shipped port, a recipe, ``portgen.REVISION`` or ``stock_reader.READER_REV``, run ``REBUILD`` below;
* the shipped answers equal the ones worked out: on made-up programs, and on real cards where they are here;
* a shipped port is a DERIVED one (never proven, never "ran here"), and one from other references is not used;
* a card whose program was changed finds its original without the original card ever being opened.
"""
import hashlib
import importlib.util
import json
import lzma
import os
import pathlib

import pytest

from pinball_decryptor.plugins.stern import port_derive as D
from pinball_decryptor.plugins.stern import portgen as G
from pinball_decryptor.plugins.stern import shipped_reads as S
from pinball_decryptor.plugins.stern import stock_modes, stock_reader as R
from tests.stern_cards import in_library
from tests.test_stern_port_derive import NOP, POP, PORT_TEXT, PUSH, _program
from tests.test_stern_stock_reader import _written, c_title

ROOT = pathlib.Path(__file__).resolve().parent.parent
REBUILD = ("run `python scripts/make_shipped_reads.py <the Spike 2 card folder> <the Spike 3 card folder>`, or with "
           "no cards here `python scripts/make_shipped_reads.py --drop-stale` (those builds are then worked out "
           "on the user's computer until it is run)")
LIBRARY = "D:\\Pinball\\images\\Stern\\"

_spec = importlib.util.spec_from_file_location("make_shipped_reads", ROOT / "scripts" / "make_shipped_reads.py")
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_TITLE_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv(S.OFF_ENV, raising=False)
    monkeypatch.setattr(R, "_CACHE", {"index_key": None, "builds": [], "parsed": {}})
    return tmp_path / "cache"


@pytest.fixture
def ship(tmp_path, monkeypatch):
    """ship(entry of a program, its bytes): the app ships that one answer."""
    def put(entry, elf):
        path = str(tmp_path / "shipped.json.xz")
        S.save({hashlib.sha1(elf).hexdigest(): dict(entry, card="a.raw")}, path)
        monkeypatch.setattr(S, "DATA_PATH", path)
    return put


def _no_reading(monkeypatch):
    def never(*a, **k):
        raise AssertionError("worked out, though the answer was shipped")
    monkeypatch.setattr(R, "generate", never)
    monkeypatch.setattr(D, "_derive_now", never)


# ---- the file ------------------------------------------------------------------------------------
def test_every_shipped_answer_is_what_this_code_would_work_out():
    builds = S.builds()
    assert len(builds) > 40, "the shipped answers are missing or unreadable: " + REBUILD
    stale = ["%s %s: %s" % (e["game"], e["version"], why)
             for sha1, e in builds.items() for why in [M.out_of_date(sha1, e)] if why]
    assert not stale, "out of date:\n%s\n%s" % ("\n".join(stale), REBUILD)


def test_the_shipped_tables_are_the_builds_they_name():
    seen = set()
    for sha1, e in S.builds().items():
        assert e["game"] not in seen, "two builds of %s" % e["game"]
        seen.add(e["game"])
        if "table" in e:
            (b,) = stock_modes.parse(e["table"])
            assert b.sha1 == sha1 and b.same_title(e["game"], e["version"])
        if e.get("port"):
            assert e["side"]["ok"] and e["side"]["key"]["elf_sha1"] == sha1
            assert e["port"].splitlines()[1].startswith("# NOT RUN")
            assert D._header_game(e["port"]) == (e["game"], D.port_version(e["version"]))


def test_the_shipped_file_names_no_computer():
    raw = lzma.decompress(pathlib.Path(S.DATA_PATH).read_bytes()).decode("utf-8")
    assert "Users" not in raw and ":\\\\" not in raw and "/home/" not in raw


@pytest.mark.parametrize("data", [b"", b"not a file of ours", lzma.compress(b"[1]"),
                                  lzma.compress(b'{"format": 99, "builds": {}}'),
                                  lzma.compress(b'{"format": 1, "builds": 3}')],
                         ids=["empty", "not xz", "not ours", "newer format", "no builds"])
def test_a_damaged_file_only_means_working_it_out(tmp_path, monkeypatch, data):
    p = tmp_path / "x.json.xz"
    p.write_bytes(data)
    monkeypatch.setattr(S, "DATA_PATH", str(p))
    assert S.builds() == {} and S.label("0" * 40) is None and S.port("0" * 40, {}) is None
    monkeypatch.setattr(S, "DATA_PATH", str(tmp_path / "gone"))
    assert S.builds() == {}


# ---- the table and the menu words ----------------------------------------------------------------
def test_a_shipped_table_equals_the_worked_out_one_and_is_used_unread(ship, monkeypatch, cache):
    elf, _sites = c_title()
    sha1 = hashlib.sha1(elf).hexdigest()
    monkeypatch.setitem(R.KNOWN_STOCK, sha1, "synthc 1.00")
    here = R.ensure_table(elf, "synthc", "1.00")
    words = R.captions_for(elf, here.build, sha1)
    text = pathlib.Path(R.table_path(sha1)).read_text(encoding="utf-8")
    assert words
    entry = M.worked_out(elf, "synthc", "1.00")
    assert entry["table"] == text and {n: entry["captions"][n] for n in words} == words

    # a fresh install that knows the build from the shipped answer alone
    monkeypatch.delitem(R.KNOWN_STOCK, sha1)
    monkeypatch.setenv("PAD_TITLE_CACHE", str(cache) + "2")
    monkeypatch.setattr(R, "_CACHE", {"index_key": None, "builds": [], "parsed": {}})
    ship(entry, elf)
    _no_reading(monkeypatch)
    res = R.ensure_table(elf, "synthc", "1.00")
    assert res.build.sha1 == sha1
    assert not [n for n in res.notes if "doesn't know" in n or "isn't the one" in n]
    assert pathlib.Path(R.table_path(sha1)).read_text(encoding="utf-8") == text
    assert R.captions_for(elf, res.build, sha1) == words


def test_an_older_readers_table_is_not_used(ship):
    elf, _sites = c_title()
    entry = M.worked_out(elf, "synthc", "1.00")
    sha1 = hashlib.sha1(elf).hexdigest()
    ship(dict(entry, rev=R.READER_REV - 1, table="nonsense"), elf)
    assert S.table(sha1) is None and S.captions(sha1) is None
    assert "reader" in M.out_of_date(sha1, S.builds()[sha1])
    assert R.ensure_table(elf, "synthc", "1.00").build.sha1 == sha1      # read, as before


def test_a_changed_card_finds_its_original_without_the_original_card(ship, monkeypatch):
    elf, _sites = c_title()
    ship(M.worked_out(elf, "synthc", "1.00"), elf)
    _no_reading(monkeypatch)
    res = R.ensure_table(_written(elf), "synthc", "1.00")
    assert res.build.sha1 == hashlib.sha1(elf).hexdigest() and "original synthc 1.00" in res.notes[0]


def test_a_changed_card_that_fits_no_original_is_refused_in_plain_words(ship, monkeypatch):
    elf, _sites = c_title()
    ship(M.worked_out(elf, "synthc", "1.00"), elf)
    # rebuilt by someone else: a plain-C program is told by its operator settings, and one has another name
    changed = elf.replace(b"AD_MODE_ALPHA_TIMER", b"AD_MODE_ALPHA_OTHER")
    assert changed != elf
    res = R.ensure_table(changed, "synthc", "1.00")
    assert res.build is None
    assert "doesn't match the original synthc 1.00" in res.notes[0] and "open the original" not in res.notes[0].lower()


# ---- the port ------------------------------------------------------------------------------------
ZZZ = _program([PUSH, NOP, POP])


def _port_entry(**side):
    sha1 = hashlib.sha1(ZZZ).hexdigest()
    gen = G.generation(G.bus_bound(G.Elf(ZZZ)))
    key = D.derive_key(sha1, D.usable_references(gen)[0])
    return {"game": "zzz_test", "version": "1.00.0", "rev": R.READER_REV, "port": PORT_TEXT,
            "side": dict(dict(ok=True, key=key, notes=["n"], missing=[], generation=gen), **side)}


def test_a_shipped_port_is_a_derived_one(ship, monkeypatch, cache):
    ship(_port_entry(), ZZZ)
    _no_reading(monkeypatch)
    r = D.ensure_port(ZZZ, "zzz_test", "1.00.0")
    assert r.origin == "derived" and r.proven is False and r.notes == ("n",)
    assert pathlib.Path(r.path).read_text(encoding="utf-8") == PORT_TEXT
    assert D.is_derived(r.path) and not D.ran_live(r.path)
    # the second look is the kept one, with the shipped file gone too
    monkeypatch.setenv(S.OFF_ENV, "1")
    assert D.ensure_port(ZZZ, "zzz_test", "1.00.0").path == r.path


def test_a_shipped_no_is_a_no(ship, monkeypatch):
    ship(dict(_port_entry(ok=False, missing=["the shots"]), port=""), ZZZ)
    _no_reading(monkeypatch)
    r = D.ensure_port(ZZZ, "zzz_test", "1.00.0")
    assert r.path == "" and r.missing == ("the shots",)


def test_a_port_from_other_references_is_derived_again(ship, monkeypatch):
    e = _port_entry()
    e["side"]["key"] = dict(e["side"]["key"], revision=-1)
    ship(e, ZZZ)
    sha1 = hashlib.sha1(ZZZ).hexdigest()
    assert "REVISION" in M.out_of_date(sha1, S.builds()[sha1])
    ran = []
    monkeypatch.setattr(D, "_derive_now", lambda *a, **k: ran.append(1) or D.PortResult())
    assert D.ensure_port(ZZZ, "zzz_test", "1.00.0").path == "" and ran == [1]


def test_the_timings_are_not_shipped():
    side = {"ok": True, "seconds": 9, "drafts": {"a": {"seconds": 1.5, "placed": 3}}}
    assert S.without_timings(side) == {"ok": True, "drafts": {"a": {"placed": 3}}}
    for e in S.builds().values():
        assert "side" not in e or S.without_timings(e["side"]) == e["side"]


# ---- the builder ---------------------------------------------------------------------------------
def test_the_builder_takes_the_newest_official_card_of_each_game(tmp_path):
    for n in ("jaws_le-1_02_0_spike2.Release.16G.sdcard.raw", "jaws_le-1_10_0_spike2.Release.16G.sdcard.raw",
              "jaws_pro-1_02_0_spike2.Release.16G.sdcard.raw", "jaws_le-1_20_0 my mod.raw", "jaws_le-1_30.img"):
        (tmp_path / n).write_bytes(b"")
    assert [os.path.basename(p)[:14] for p in M.official_cards([str(tmp_path)])] == ["jaws_le-1_10_0", "jaws_pro-1_02_"]


def test_the_builder_refuses_a_card_the_app_wrote(tmp_path):
    from pinball_decryptor.plugins.stern.engine import BUILD_MANIFEST_SUFFIX
    card = tmp_path / "a.raw"
    card.write_bytes(b"")
    (tmp_path / ("a.raw" + BUILD_MANIFEST_SUFFIX)).write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="PAD built"):
        M.stock_program(str(card))


# ---- real cards ----------------------------------------------------------------------------------
def _shipped_card(game):
    hit = [(k, e) for k, e in S.builds().items() if e["game"] == game]
    if not hit:
        pytest.skip("no answer shipped for %s" % game)
    # parity: dispatch, the library keeps each platform's cards in its own folder
    for folder in ("spike2", "spike3"):
        card = in_library(LIBRARY + folder, hit[0][1]["card"])
        if os.path.isfile(card):
            return hit[0] + (card,)
    pytest.skip("the %s card is not here" % game)


@pytest.mark.parametrize("game", ["jaws_le", "turtles_pro", "pokemon_le"])
def test_a_real_cards_answer_is_the_shipped_one(game):
    sha1, entry, card = _shipped_card(game)
    g, version, elf = M.stock_program(card)
    assert hashlib.sha1(elf).hexdigest() == sha1
    assert M.differences(entry, dict(M.worked_out(elf, g, version), card=entry["card"])) == []


@pytest.mark.slow
def test_a_real_derived_port_is_the_shipped_one():
    """The whole comparison, a derivation of about a minute; `make_shipped_reads.py --check` does it for every card."""
    games = [e["game"] for e in S.builds().values() if e.get("side")]
    if not games:
        pytest.skip("every shipped build has a port of its own")
    sha1, entry, card = _shipped_card(games[0])
    g, version, elf = M.stock_program(card)
    assert M.differences(entry, dict(M.worked_out(elf, g, version), card=entry["card"])) == []
