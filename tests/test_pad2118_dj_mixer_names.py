"""PAD-2118: music tracks named from the game's own DJ Mixer song lists.

A synthetic Spike 2 program proves the reader (text ids counted from the end of the text
table, lists ended by an all-zero record at any 4-byte alignment, lookalike wire tables and
"UNUSED" placeholders left out); the extract wiring is checked with the program and the
resolver faked; the library cards (skipped when ``D:/Pinball/images/Stern`` is not here)
prove real titles read as their DJ Mixer shows them, Pokemon's newer-framework list
(PAD-2118 reopened) among them.
"""

import glob
import os
import struct

import pytest

from pinball_decryptor.plugins.stern import clip_sounds as CS
from pinball_decryptor.plugins.stern import dj_mixer as DJ

SEG1_VA, SEG1_OFF = 0x100000, 0x1000
N_TEXT = 300


def _program(songs, decoy=(), unaligned=False):
    """A 32-bit ELF with a 300-entry text table and one song list (*songs*
    ``[(request, name, fade ms)]``) plus an optional *decoy* list of the same shape with
    every fade 0.  Returns ``(raw, text id of each name)``."""
    body = bytearray()
    strings = {}

    def string(s):
        if s not in strings:
            strings[s] = SEG1_VA + len(body)
            body.extend(s.encode() + b"\0")
        return strings[s]
    names = ["FILLER %d" % i for i in range(N_TEXT)]
    ids = {}
    for k, (_r, name, _f) in enumerate(list(songs) + list(decoy)):
        ids[name] = 10 + k
        names[N_TEXT - 1 - ids[name]] = name     # ids count back from the end
    ptrs = [string(n) for n in names]
    while len(body) % 16:
        body.append(0)
    for p in ptrs:
        body.extend(struct.pack("<6I", p, p, p, p, p, 0))
    body.extend(b"\xff" * (16 + (8 if unaligned else 0)))
    for lst in (songs, decoy):
        if not lst:
            continue
        for r, name, fade in lst:
            body.extend(struct.pack("<HHIII", r, ids[name], 0, fade, fade))
        body.extend(b"\0" * 16)
        body.extend(b"\xee" * 16)
    hdr = bytearray(SEG1_OFF)
    hdr[0:4] = b"\x7fELF"
    hdr[4] = 1
    struct.pack_into("<I", hdr, 0x1c, 0x34)
    struct.pack_into("<HH", hdr, 0x2a, 32, 2)
    for i, (va, off, size) in enumerate(((0x8000, 0, SEG1_OFF), (SEG1_VA, SEG1_OFF, len(body)))):
        struct.pack_into("<8I", hdr, 0x34 + 32 * i, 1, off, va, va, size, size, 5, 0x1000)
    return bytes(hdr + body), ids


SONGS = [(127, "GODZILLA", 0), (132, "SHOOTER GROOVE", 1000), (129, "MAIN PLAY THEME", 3000),
         (156, "MECHAGODZILLA BATTLE", 2000)]


@pytest.mark.parametrize("unaligned", [False, True])
def test_the_song_list_names_its_requests(unaligned):
    raw, _ids = _program(SONGS, unaligned=unaligned)
    assert DJ.names_from_program(raw) == {r: n for r, n, _f in SONGS}


def test_wire_tables_placeholders_and_unknown_requests_are_left_out():
    decoy = [(7, "Red-Grn", 0), (8, "Red-Yel", 0), (9, "Red-Org", 0)]
    songs = SONGS + [(160, "UNUSED 1", 1000)]
    raw, _ids = _program(songs, decoy=decoy)
    got = DJ.names_from_program(raw)
    assert got == {r: n for r, n, _f in SONGS}
    assert 156 not in DJ.names_from_program(raw, max_request=150)


def test_a_program_without_a_mixer_or_not_a_program_gives_nothing():
    raw, _ids = _program([])
    assert DJ.names_from_program(raw) == {}
    assert DJ.names_from_program(b"not an elf at all") == {}


def test_the_longest_list_names_a_request_both_lists_have():
    assert DJ.merge_lists([[(1, "A"), (2, "B")], [(1, "X"), (2, "Y"), (3, "Z")]]) == \
        {1: "X", 2: "Y", 3: "Z"}


def test_spike2_extract_writes_mixer_names_where_the_sound_test_has_none(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import info
    raw, _ids = _program(SONGS)
    monkeypatch.setattr(E, "_params_cache_dir", lambda: str(tmp_path))
    monkeypatch.setattr(E, "_fingerprint", lambda g, i: "b" * 32)
    monkeypatch.setattr(info, "container_counts", lambda head: (10, 10))
    lists = [[i] for i in range(200)]
    monkeypatch.setattr(CS, "request_table", lambda fw, frags: (200, lists, None, None))
    monkeypatch.setattr(CS, "menu_names", lambda fw, lists: {129: "SOUND TEST NAME"})
    monkeypatch.setattr(CS, "resolve_requests",
                        lambda emu, params, lists, fw, also=None, ceiling=None:
                        {127: [2095], 129: [179], 132: [2308]})
    gr, img = tmp_path / "game", tmp_path / "image.bin"
    gr.write_bytes(raw)
    img.write_bytes(b"\0" * 256)
    out = tmp_path / "proj"
    out.mkdir()
    songs = {}
    assert E._write_sound_requests(None, str(gr), str(img), [], str(out), None,
                                   song_names=songs) == 3
    got = CS.read_requests(str(out))
    assert got[127]["name"] == "GODZILLA"
    assert got[156]["name"] == "MECHAGODZILLA BATTLE"     # named, though no sound resolved
    assert got[129]["name"] == "SOUND TEST NAME"          # the Sound Test's name wins
    # files to name: the first sound of each mixer-named request that has one
    assert songs == {2095: "GODZILLA", 2308: "SHOOTER GROOVE"}


def test_spike3_extract_names_the_mixer_songs_files(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_requests as S3
    from pinball_decryptor.plugins.stern import info
    monkeypatch.setattr(info, "container_counts", lambda head: (10, 10))
    monkeypatch.setattr(S3, "Program", lambda raw: None)
    monkeypatch.setattr(S3, "request_table", lambda prog, frags: [[1], [2], [3], [4]])
    monkeypatch.setattr(S3, "sound_parts", lambda image: {})
    monkeypatch.setattr(S3, "menu_entries", lambda prog, lists: [(3, "MENU NAME")])
    monkeypatch.setattr(S3, "resolve", lambda lists, parts: ({1: [11], 2: [12], 3: [13]}, {}))
    monkeypatch.setattr(S3, "seconds_by_idx", lambda image: {})
    monkeypatch.setattr(S3, "sound_names", lambda *a, **k: {13: "MENU NAME"})
    monkeypatch.setattr(DJ, "names_from_program",
                        lambda raw, max_request=None: {1: "Main Play", 2: "Orbits", 3: "Other"})
    img = tmp_path / "image.bin"
    img.write_bytes(b"\0" * 256)
    audio = tmp_path / "audio"
    audio.mkdir()
    for i in (11, 12, 13):
        (audio / ("idx%04d.wav" % i)).write_bytes(b"RIFF")
    mapped, named = S3.map_sounds(b"", str(img), str(tmp_path), audio_dir=str(audio))
    assert (mapped, named) == (3, 3)
    assert sorted(os.listdir(audio)) == ["idx0011 - Main Play.wav", "idx0012 - Orbits.wav",
                                         "idx0013 - MENU NAME.wav"]
    names = {r: v["name"] for r, v in CS.read_requests(str(tmp_path)).items()}
    assert names == {0: "", 1: "Main Play", 2: "Orbits", 3: "MENU NAME"}


# ---- the library's cards -----------------------------------------------------------------
LIB = "D:/Pinball/images/Stern"


def _card(era, prefix):
    got = sorted(glob.glob(os.path.join(LIB, era, prefix + "*.raw")))
    if not got:
        pytest.skip("no %s card in the library" % prefix)
    return got[-1]


def _spike2_program(prefix, tmp_path):
    from pinball_decryptor.plugins.stern import engine
    from pinball_decryptor.plugins.stern.formats import linux_partitions
    card = _card("spike2", prefix)
    with open(card, "rb") as f:
        reader, fw, _img = engine._locate(f, linux_partitions(card))
        reader.extract_file(fw, str(tmp_path / "game"))
    return (tmp_path / "game").read_bytes()


def test_godzilla_reads_its_forty_dj_mixer_songs(tmp_path):
    names = DJ.names_from_program(_spike2_program("godzilla_pro-1_16", tmp_path))
    assert sorted(names) == sorted({
        127, 132, 129, 156, 178, 136, 139, 141, 137, 144, 147, 179, 128, 138, 158, 143, 148,
        152, 130, 134, 151, 140, 131, 135, 146, 154, 159, 164, 163, 133, 160, 174, 177, 161,
        175, 171, 145, 167, 166, 149})
    assert names[127] == "GODZILLA" and names[158] == "GODZILLA VS. EBIRAH"
    assert names[134] == "GODZILLA + MOTHRA + RODAN VS. KING GHIDORAH"


def test_band_titles_read_their_song_titles(tmp_path):
    assert DJ.names_from_program(_spike2_program("metallica", tmp_path))[62] == "BATTERY"
    assert DJ.names_from_program(_spike2_program("rush_pro", tmp_path))[89] == "BASTILLE DAY"


def test_a_title_without_a_dj_mixer_reads_none(tmp_path):
    assert DJ.names_from_program(_spike2_program("deadpool_pro", tmp_path)) == {}


def _spike3_program(prefix):
    from pinball_decryptor.plugins.stern import spike3_card, spike3_modes
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    from pinball_decryptor.plugins.stern.spike3_extract import _node_at
    card = _card("spike3", prefix)
    try:
        vol = spike3_card.open_games(card)
    except Exception as e:                                  # noqa: BLE001 - no key here
        pytest.skip("the card could not be opened: %s" % e)
    try:
        r = Ext4Reader(vol, 0, vol.size)
        _st, target = spike3_modes.card_state(r)
        node = _node_at(r, os.path.dirname(target.rstrip("/")) + "/game") or _node_at(r, target)
        raw = bytes(r.read_file_bytes(node))
    finally:
        vol.close()
    return raw


def test_star_wars_elg_spike3_reads_its_songs():
    names = DJ.names_from_program(_spike3_program("star_wars_elg"))
    assert len(names) == 15
    assert names[802] == "Main Play" and names[803] == "Main Play Ball 2"


def test_pokemon_reads_its_dj_mixer_titles():
    # the newer framework's one list, as the rig's DJ Mixer shows it: NOW PLAYING
    # BULBASAUR 1, then BULBASAUR 2, then SQUIRTLE 1 on the right flipper
    names = DJ.names_from_program(_spike3_program("pokemon_pro"))
    assert len(names) == 23
    assert names[126] == "BULBASAUR 1" and names[127] == "BULBASAUR 2"
    assert names[128] == "SQUIRTLE 1" and names[123] == "MAINPLAY"
    assert names[122] == "POK\u00c9MON THEME" and names[146] == "POK\u00c9MON COLLECTION"


@pytest.mark.parametrize("prefix", ["fallout_le", "star_wars_2025_le"])
def test_newer_titles_whose_mixer_has_no_song_names_read_none(prefix):
    assert DJ.names_from_program(_spike3_program(prefix)) == {}


class _NewerProgram:
    """Just enough of :class:`.spike3_requests.Program` for :func:`DJ.spike3_song_lists`:
    VA = file offset, ``rel`` the relocated pointer slots."""

    def __init__(self):
        self.raw, self.rel = bytearray(64), {}

    def string(self, s):
        va = len(self.raw)
        self.raw.extend(s + b"\0")
        return va

    def record(self, req, txt, clip, zero=0):
        while len(self.raw) % 16:
            self.raw.append(0)
        va = len(self.raw)
        self.raw.extend(struct.pack("<HHIQ", req, txt, zero, 0))
        self.rel[va + 8] = clip
        return va

    def off(self, va):
        return va if 0 <= va < len(self.raw) else None

    def cstr(self, va, limit=96):
        end = self.raw.find(b"\0", va, va + limit)
        s = bytes(self.raw[va:end]) if end > va else b""
        return s.decode("latin1") if s and all(32 <= c < 127 for c in s) else None


def test_the_newer_spike3_list_reads_until_its_first_non_song_record():
    prog = _NewerProgram()
    names = {7: "BULBASAUR 1", 8: "BULBASAUR 2", 9: "POK\xc9MON THEME".encode("latin1"),
             10: "CATCH", 11: "DECOY 1", 12: "DECOY 2"}
    texts = {t: prog.string(n if isinstance(n, bytes) else n.encode()) for t, n in names.items()}
    clip = prog.string(b"PK_Bulbasaur1_LoopingBG")
    for req, txt in ((126, 7), (127, 8), (122, 9)):
        prog.record(req, txt, clip)
    prog.record(5, 0, clip)                  # not a song: the list ends here
    prog.record(132, 10, clip)
    # a lookalike run too short to be a list
    prog.record(140, 11, clip)
    prog.raw.extend(b"\xee" * 32)
    prog.record(141, 12, clip, zero=1)       # a set third word is not a song record
    prog.raw = bytes(prog.raw)

    text_of = lambda i: DJ._utf8(prog, texts[i]) if i in texts else None   # noqa: E731
    lists = DJ.spike3_song_lists(prog, 100, text_of)
    assert lists == [[(126, "BULBASAUR 1"), (127, "BULBASAUR 2"), (122, "POK\u00c9MON THEME")]]


def test_the_audio_tab_files_mixer_songs_under_music_and_keeps_the_length_rule(tmp_path):
    from pinball_decryptor.core import audio_categories as AC
    DJ.write_songs(str(tmp_path), [(127, 403, "GODZILLA"), (152, 571, "GODZILLA VS. MEGALON")])
    rels = ["audio/idx0403 - GODZILLA.wav", "audio/idx0571 - SE GZ MX TUNE 16.wav",
            "audio/idx0019.wav", "audio/idx0002 - SE GZ FX TANK FIRE.wav",
            "audio_spike_menu/idx0403.wav"]
    cats = AC.classify(str(tmp_path), rels)
    assert cats["audio/idx0403 - GODZILLA.wav"] == AC.MUSIC
    assert cats["audio/idx0571 - SE GZ MX TUNE 16.wav"] == AC.MUSIC   # Sound Test named it
    assert cats["audio_spike_menu/idx0403.wav"] != AC.MUSIC           # another image's 403
    songs = AC.mixer_songs(str(tmp_path), rels)
    assert len(songs) == 2
    # the mixer names only some of the music: long unnamed tracks still count by length
    assert AC.needs_length_fallback(cats, songs)
    assert not AC.needs_length_fallback(cats)
    # a re-extract that finds no mixer removes the old list
    DJ.write_songs(str(tmp_path), [])
    assert AC.mixer_songs(str(tmp_path), rels) == set()
