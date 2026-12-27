"""PAD-2587: files in turn (and at random) for the songs of a game's MUSIC BANKS (``music_catNN_NNNN``), which only the
idx sounds of ``image.bin`` could have. Fallout LE keeps most of its music in 137 such songs, so "Play in turn" was
refused on nearly every song an owner would want it for.

On a Spike 3 card each file is a record of the song's own ``image-scNN.bin`` (as a music mode's, PAD-1358); on a Spike 2
card it goes into a sound bank of the app's, played by the game's own bank sound ids (as a music mode's, PAD-1378).
Rig proof: docs/plans/pad2587_bank_songs_in_turn.md.
"""
import hashlib
import os
import struct
import wave
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern import bank_songs as BS
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import media_share as MS
from pinball_decryptor.plugins.stern import sound_modes as SMo
from pinball_decryptor.plugins.stern import spike3_music as S3MU
from pinball_decryptor.plugins.stern import spike3_sounds as S3S
from pinball_decryptor.plugins.stern import spike3_write as W

SONG = "audio/music_cat41_0001 - Song.wav"
TURN2, TURN3 = SMo.turn_mode(2), SMo.turn_mode(3)


class _Rec:
    def __init__(self, flags_lo, param, param2=0, channels=2):
        self.flags_lo, self.param, self.param2, self.channels = flags_lo, param, param2, channels


class _Img:
    def __init__(self, recs):
        self.records, self.count = recs, len(recs)


#: Fallout LE 0.82's banks 02 (one song) and 41, as read off the card
SC02 = [_Rec(0x20446, 0x82600008)]
SC41 = [_Rec(0x20048, 0x006000a4), _Rec(0x20446, 0x826000a4), _Rec(0x20044, 0xc01000a4), _Rec(0x20044, 0xc20000a4)]
P41 = "games/x/image-sc41.bin"


def _key(rec):
    return struct.pack("<II", rec.flags_lo, rec.param)


def _wav(path, secs=0.1, ch=2):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\x01\x00" * ch * int(44100 * secs))
    return str(path)


@pytest.fixture
def card(monkeypatch):
    imgs = {"game": _Img([_Rec(0x44000220, 0x02002060 ^ (1 << (20 + i))) for i in range(6)]),
            "sc02": _Img(SC02), "sc41": _Img(SC41)}
    monkeypatch.setattr(W, "project_sound_dirs", lambda reader: [
        ("games/x/image.bin", "game", "audio", None), ("games/x/image-sc02.bin", "sc02", "audio", "music_cat02"),
        (P41, "sc41", "audio", "music_cat41")])
    monkeypatch.setattr(W, "read_container", lambda reader, node: (b"", imgs[node]))
    monkeypatch.setattr(SMo, "convert", lambda project, rel, m, src, log=None, eq=None: src)
    return imgs


# ---- what the Audio tab offers --------------------------------------------------------------------------------
@pytest.mark.parametrize("arch, game", [("a64", "fallout_le"), ("arm", "rush_le")])
def test_a_bank_song_can_play_files_in_turn(monkeypatch, arch, game):
    prof = SimpleNamespace(arch=arch, game_dir=game, version="1.0", label=game)
    monkeypatch.setattr(SMo, "project_title", lambda project, probe=True: prof)
    monkeypatch.setattr(SMo, "title_refusal", lambda prof, turns=False: "")
    assert SMo.offer_turns("p", [SONG, "audio/idx0001.wav", "audio/x.wav"]) == (
        "", {SONG: "", "audio/idx0001.wav": "", "audio/x.wav": SMo.NOT_SOUND_TURN})


def test_a_title_with_no_room_for_a_bank_songs_files_says_so(monkeypatch):
    dnd = SimpleNamespace(arch="arm", game_dir="dungeons_and_dragons_le", version="1.11", label="D&D LE 1.11")
    monkeypatch.setattr(SMo, "project_title", lambda project, probe=True: dnd)
    monkeypatch.setattr(SMo, "title_refusal", lambda prof, turns=False: "")
    slots = SMo.offer_turns("p", [SONG, "audio/idx0001.wav"])[1]
    assert slots == {SONG: SMo.NO_BANK_ROOM_TURNS % "D&D LE 1.11", "audio/idx0001.wav": ""}


# ---- Spike 3 --------------------------------------------------------------------------------------------------
def test_a_bank_songs_files_go_into_its_own_bank(tmp_path, card):
    a, b = _wav(tmp_path / "a.wav"), _wav(tmp_path / "b.wav")
    prior = W.NewRecord(a, 2, 0x20446, 0x826010a4, 5)       # a music mode's file, already in that bank
    modes = SMo.Modes(turns={SONG: [a, b], "audio/idx0003.wav": [a]}, random={SONG})
    lines, randoms, used, news = S3S.turns(str(tmp_path), modes, None, adds={P41: [prior]})
    stock = _key(SC41[1])
    assert [(k, s) for k, s, _h in lines if s == stock] == [(2, stock), (3, stock)] and randoms == [stock]
    assert sorted(news) == ["games/x/image-sc41.bin", "games/x/image.bin"] and len(news[P41]) == 2
    # the bank's number stays in each new key, and no key is one the bank or the build has
    assert all(n.param & 0xFFF == 0x0a4 for n in news[P41])
    taken = [(r.flags_lo, r.param) for r in SC41] + [(prior.flags_lo, prior.param)]
    got = [(n.flags_lo, n.param) for n in news[P41]]
    assert len(set(got)) == 2 and not set(got) & set(taken)
    assert [(u["bank"], u["host"]) for u in used if u["rel"] == SONG] == [(41, 5), (41, 6)]


def test_a_one_song_banks_file_gets_a_key(tmp_path, card):
    # its own record varies no bit: every bank's records say which may
    modes = SMo.Modes(turns={"audio/music_cat02_0000.wav": [_wav(tmp_path / "a.wav")]})
    lines, _r, _u, news = S3S.turns(str(tmp_path), modes, None)
    assert len(lines) == 1 and news["games/x/image-sc02.bin"][0].param & 0xFFF == 0x008


def test_a_music_modes_own_files_in_turn_on_a_bank_song_key_on_its_record(tmp_path, card):
    a, ours = _wav(tmp_path / "a.wav"), struct.pack("<II", 0x20446, 0x826010a4)
    modes = SMo.Modes(mode_turns={SONG: {2: [a]}}, mode_random={SONG: {2}})
    lines, randoms, used, _n = S3S.turns(str(tmp_path), modes, None, mswaps=[(2, _key(SC41[1]), ours)])
    assert [(k, s) for k, s, _h in lines] == [(2, ours)] and randoms == [ours]
    assert used[0]["mode"] == SMo.mode_turn(2, 2) and used[0]["bank"] == 41


def test_a_bank_or_song_the_card_lacks_is_said(tmp_path, card):
    said, a = [], _wav(tmp_path / "a.wav")
    modes = SMo.Modes(turns={"audio/music_cat09_0000.wav": [a], "audio/music_cat41_0009.wav": [a]})
    lines, *_ = S3S.turns(str(tmp_path), modes, None, log=lambda m, k="info": said.append(m))
    assert not lines and "no music bank image-sc09.bin" in said[0] and "image-sc41.bin has only 4 sounds" in said[1]


# ---- back out of a Spike 3 card -------------------------------------------------------------------------------
def _extract(tmp_path):
    proj = tmp_path / "proj"
    for name in ("idx0001.wav", "music_cat41_0001 - Song.wav", "music_cat41_0004.wav", "music_cat41_0005.wav"):
        _wav(proj / "audio" / name)
    return str(proj)


def test_a_spike3_card_gives_a_bank_songs_files_back_to_that_song(tmp_path, card):
    a, b = _wav(tmp_path / "Mine.wav"), _wav(tmp_path / "Yours.wav")
    modes = SMo.Modes(turns={SONG: [a, b]}, random={SONG})
    lines, randoms, used, _n = S3S.turns(str(tmp_path), modes, None)
    proj = _extract(tmp_path)
    rec, left = MS.music_from_card(proj, S3S.cfg_lines(modes, lines, randoms, None, used, True))
    assert not left and list(rec["slots"]) == [SONG]        # (idx0001.wav before: the song's bare record number)
    assert [os.path.basename(f) for _m, f in sorted(rec["slots"][SONG].items())] == ["Mine.wav", "Yours.wav"]
    assert rec["random"] == [SONG]


def test_a_card_written_with_the_bare_record_number_reads_back_as_its_song(tmp_path):
    line = "\t".join([SMo.REC_FILE, "2", "1", "41:4", "0", SONG, "Mine.wav"])
    rec, left = MS.music_from_card(_extract(tmp_path), line + "\n")
    assert not left and list(rec["slots"]) == [SONG]


def test_the_music_modes_record_names_the_song_too(tmp_path, card):
    modes = SMo.Modes(names=["S", "A"], slots={SONG: {2: _wav(tmp_path / "a.wav")}})
    _ms, _n, used = S3MU.records(str(tmp_path), modes, _Img(SC41), bank=41, like=SC02 + SC41)
    got = SMo.read_card_record("\n".join(SMo.card_record(modes, used)))["files"][0]
    assert got["slot"] == SMo.bank_slot_key(41, 1) and (got["bank"], got["host"]) == (41, 4)


@pytest.mark.parametrize("cats, flags", [(None, (True, True)), ({"audio": True, "video": False}, (True, False))])
def test_a_spike3_extract_reads_them_back(monkeypatch, cats, flags):
    from pinball_decryptor.plugins.stern import pipeline as P
    from pinball_decryptor.plugins.stern import spike3_extract as X
    seen, noop = [], (lambda *a, **k: None)
    monkeypatch.setattr(P, "_read_back", lambda card, out, fl, log: seen.append((card, out, fl)))
    pipe = X.Spike3ExtractPipeline("card.raw", "out", noop, noop, noop, noop, extract_categories=cats)
    monkeypatch.setattr(pipe, "_extract_card", lambda: "done")
    pipe._run()
    assert seen == [("card.raw", "out", {"do_audio": flags[0], "do_video": flags[1]})]


# ---- Spike 2: a bank of the app's, the game's bank sound ids ----------------------------------------------------
INTRO, LONG = "audio/music_cat07_0001.wav", "audio/music_cat07_0000.wav"


def _u(rel, mode, host, **kw):
    b = SMo.bank_slot(rel)
    return dict({"rel": rel, "slot": SMo.bank_slot_key(*b), "mode": mode, "host": host, "vbank": list(b)}, **kw)


def _place(tmp_path, monkeypatch, used):
    for n in ("game", "image.bin"):
        (tmp_path / n).write_bytes(b"\0" * 64)
    banks = {7: BS.BankSongs(7, {0: {"length": 44100 * 151}, 1: {"length": 44100 * 26}, 2: {"length": 44100}},
                             {0x70001: (b"", 45, [1, 0]), 0x70002: (b"", 45, [1])})}
    monkeypatch.setattr(E, "_BANK_SONGS_ONCE", [os.path.abspath(str(tmp_path / "game")), banks])
    monkeypatch.setattr(E, "_desc_key_mask", lambda *a, **k: 0xE0001FFF)
    monkeypatch.setattr(BB, "request_list_slots", lambda elf, head: {0x70001: [12], 0x70002: [16]})
    said = []
    frags, _s, _q = E._sound_modes_for_banks(str(tmp_path / "game"), str(tmp_path / "image.bin"), [], [], used, [], {},
                                             lambda m, *a: said.append(m))
    return {h: [s for _u2, s in f] for h, f in frags.items()}, "\n".join(said)


def test_a_sound_id_two_songs_share_turns_at_one_of_them(tmp_path, monkeypatch):
    # 0x70001 plays the intro, then the longer song: the longer song's files turn there, whatever their places
    frags, _t = _place(tmp_path, monkeypatch, [_u(INTRO, TURN2, 40), _u(INTRO, TURN3, 41), _u(LONG, TURN2, 42)])
    assert frags == {40: [0x70002], 41: [0x70002], 42: [0x70001]}


def test_a_modes_files_in_turn_go_with_its_bank_song_or_not_at_all(tmp_path, monkeypatch):
    t = SMo.mode_turn(2, 2)
    frags, _t = _place(tmp_path, monkeypatch, [_u(INTRO, 2, 40), _u(INTRO, t, 41)])
    assert frags == {40: [0x70001, 0x70002], 41: [0x70001, 0x70002]}
    song2 = "audio/music_cat07_0002.wav"                    # no sound id plays it
    frags, text = _place(tmp_path, monkeypatch, [_u(song2, 2, 40), _u(song2, t, 41)])
    assert frags == {} and "stays in image.bin" not in text and "is not put on this card" in text


def test_the_bank_lines_and_the_random_line_name_one_key():
    slot = SMo.bank_slot_key(7, 1)
    used = [_u(INTRO, TURN2, 40, bank=60, bank_sids={0x70002: 0x3C0000}),
            _u(INTRO, SMo.mode_turn(2, 2), 41, bank=60, bank_sids={0x70002: 0x3C0001})]
    bsids, tsids = E._bank_sid_lines([], used, {}, lambda *a: None)
    assert not bsids and sorted(tsids) == sorted([
        (2, SMo.bank_turn_key(slot), 0x70002, 0x3C0000), (2, SMo.mode_turn_key(slot, 2), 0x70002, 0x3C0001, 2)])
    keys = {SMo.bank_turn_key(slot), SMo.mode_turn_key(slot, 2), SMo.bank_turn_key(SMo.bank_slot_key(7, 0)),
            SMo.mode_turn_key(1, 1)}
    assert len(keys) == 4 and all(len(k) == 8 for k in keys)


def test_a_bank_song_at_random_gets_its_random_line(tmp_path):
    m = SMo.Modes(turns={INTRO: ["C:/x/a.wav"]}, random={INTRO})
    used = [_u(INTRO, TURN2, 40, bank=60, bank_idx=0, db=0, bank_sids={0x70002: 0x3C0000})]
    cfg = E._sound_modes_cfg("gr", {}, [{"idx": 40, "findkey": b"H" * 8}], {}, used, m, True, str(tmp_path),
                             lambda *a: None)
    text = cfg if isinstance(cfg, str) and "\n" in cfg else open(cfg, encoding="utf-8").read()
    key = SMo.bank_turn_key(SMo.bank_slot_key(7, 1)).hex()
    assert "tsid\t2\t%s\t%d\t%d" % (key, 0x70002, 0x3C0000) in text and "random\t%s" % key in text


def test_the_banks_of_songs_with_files_in_turn_are_read(monkeypatch):
    seen = []
    monkeypatch.setattr(E, "_game_banks_read", lambda gr, img, rd, cats, *a, **k: seen.append(cats) or {})
    E._game_bank_songs("gr", "img", None, SMo.Modes(turns={INTRO: ["a"]}, slots={SONG: {2: "b"}}), "w", None)
    assert seen == [[7, 41]]


# ---- a sounds file from another project -------------------------------------------------------------------------
def test_a_shared_music_file_brings_a_bank_songs_files_along(tmp_path):
    from pinball_decryptor.core import staged_changes as SC
    mine = _wav(tmp_path / "mine" / "a.wav", 0.5)
    projects = []
    for name in ("src", "dst"):
        p = tmp_path / name
        song = _wav(p / SONG, 0.3)
        (p / ".checksums.md5").write_text("%s\t%s\n" % (SONG, hashlib.md5(open(song, "rb").read()).hexdigest()))
        projects.append(str(p))
    src, dst = projects
    SC.save(src, {"sound_modes": {"names": [], "slots": {}, "turns": {SONG: [mine]}, "random": [SONG]}})
    path = str(tmp_path / "music.zip")
    MS.save_music_modes(src, path)
    got = MS.load_music_modes(dst, path)
    assert got["left"] == [] and MS.put_music(dst, got["record"])
    back = SMo.load(dst)
    assert [os.path.basename(x) for x in back.turns[SONG]] == ["a.wav"] and SONG in back.random
