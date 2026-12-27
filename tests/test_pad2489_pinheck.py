"""PAD-2489: the callouts' words on the pinHeck games: what the build packs (padcaptions.c draws it; the games
themselves are run by scripts/proof_pad2489_pinheck.py)."""
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "spooky_emu", "modes"))
import mkspkmodes as M      # noqa: E402

P = M.ph()


def _read(sec):
    magic, size, n = struct.unpack_from("<3I", sec)
    assert magic == P.CAP_MAGIC and size == len(sec) and size % 4 == 0
    out = {}
    for i in range(n):
        key, pages, at = struct.unpack_from("<3sBI", sec, 12 + 8 * i)
        rows = []
        for _p in range(pages):
            ms, steps = struct.unpack_from("<HB", sec, at)
            at += 3 + 3 * steps                         # when each word comes up (PAD-2578)
            a, b = sec[at:].split(b"\0", 2)[:2]
            rows.append((ms, a.decode(), b.decode()))
            at += 2 + len(a) + len(b)
        out[key.decode()] = rows
    return out


def test_the_words_are_cut_to_the_games_lines_and_timed():
    cfg = "jetsons/sfx/_fz/zab.wav\t4000\tGeorge, you’re fired! Get to work on the café sprockets right now, or else\n" \
          "sfx/_fa/a01.wav\t900\tHi\nsfx/_fa/b01.wav\t900\tnot a sound\nmusic/x.wav\t900\tnor this\n"
    wide = _read(P.pack_captions(cfg, "JET_V004"))
    assert list(wide) == ["A01", "ZAB"]                 # in order: the runtime halves its way to a name
    assert wide["A01"] == [(1050, "HI", "")]
    assert wide["ZAB"][0][1] == "GEORGE, YOU'RE FIRED! GET TO"
    assert "CAFE" in wide["ZAB"][0][2] and wide["ZAB"][-1][0] == 4150
    narrow = _read(P.pack_captions(cfg, "DOM_V006"))["ZAB"]
    assert all(len(a) <= 13 and len(b) <= 13 for _ms, a, b in narrow) and len(narrow) > len(wide["ZAB"])
    assert [ms for ms, _a, _b in narrow] == sorted(ms for ms, _a, _b in narrow)


def test_a_word_longer_than_the_line_is_cut_and_no_words_is_no_section():
    assert P.caption_lines("Supercalifragilistic day", 13) == ["SUPERCALIFRA-", "GILISTIC DAY"]
    assert P.pack_captions("", "JET_V004") == b"" == P.pack_captions("sfx/_fa/a01.wav\t900\t \n", "JET_V004")


@pytest.mark.parametrize("name", ["jetsons-V004", "dominos-V006", "rob_zombie-V026"])
def test_captions_go_in_with_no_mode_at_all(tmp_path, monkeypatch, name):
    port, got = M.load_port(name), {}
    monkeypatch.setattr(P, "build_prg", lambda _stock, modes, _port, **k: got.update(k, modes=modes) or b"")
    monkeypatch.setattr(P, "stock_of", lambda prg: prg)
    (tmp_path / "captions.cfg").write_text("sfx/_fa/a01.wav\t900\tHi\n", encoding="utf-8")
    (tmp_path / "title.cfg").write_text("captions = on\n", encoding="utf-8")
    assert M.check_modes(str(tmp_path), port) == ([], [])
    M.build_prg_of(b"", [], port, str(tmp_path))
    assert got["modes"] == [] and "Hi" in got["captions"]
    (tmp_path / "title.cfg").write_text("captions = off\n", encoding="utf-8")
    M.build_prg_of(b"", [], port, str(tmp_path))
    assert got["captions"] is None


def test_the_app_sends_captions_alone_on_a_pinheck_game():
    from pinball_decryptor.plugins.spooky import custom_modes as C
    label = "jetsons-V004"
    assert C.only_captions(label) and not C.has_access(label)
