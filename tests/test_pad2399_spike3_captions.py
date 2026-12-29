"""PAD-2399: Captions (PAD-2337) on Stern Spike 3: which titles take them, the sounds' keys (Extract's and the card's
own), the CAPTIONS row and the plan that carries the words onto the card."""
import csv
import os
import struct
import types

import pytest

from pinball_decryptor.plugins.stern import accessibility as AC
from pinball_decryptor.core import captions as CC
from pinball_decryptor.plugins.stern import captions as CAP
from pinball_decryptor.plugins.stern import clip_sounds as CS
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern import spike3_menu, spike3_modes as S3M, spike3_sound as SND, spike3_write as W

ROWS = [("audio", "idx0000.wav", "1.5", "speech", "Shoot the ramp!"),
        ("audio", "idx0001.wav", "2.0", "speech", "Jackpot!"),
        ("audio", "idx0002.wav", "9.0", "music", "la la la"),
        ("audio_connect", "idx0001.wav", "3.0", "speech", "Your app is up to date.")]
RECORDS = [SND.SoundRecord(i, 0x80, 1, 100, 0x482 + i, 0x20000082, 7 + i) for i in range(3)]
KEYS = [struct.pack("<II", r.flags_lo, r.param).hex() for r in RECORDS]


def _spike3_profiles():
    return {k: p for k, p in MP.profiles().items() if getattr(p, "arch", "arm") == "a64"}


@pytest.fixture
def project(tmp_path):
    """A Spike 3 project extracted before Extract kept the sounds' keys."""
    p = tmp_path / "proj"
    p.mkdir()
    with open(p / "callouts.csv", "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows([("folder", "file", "seconds", "classification", "text"), *ROWS])
    return str(p)


@pytest.fixture
def card(monkeypatch):
    """The card's image.bin files: another program's first, then the game's own."""
    other = [SND.SoundRecord(1, 0x80, 1, 100, 0xbad, 0xbad, 1)]
    monkeypatch.setattr(W, "project_sound_dirs", lambda r: [
        ("/usr/connect/image.bin", "other", "audio_connect", None), ("/games/x/image-sc01.bin", "bank", "audio", "music_cat01"),
        ("/games/x/image.bin", "main", "audio", None)])
    monkeypatch.setattr(W, "read_container", lambda r, node: (
        None, types.SimpleNamespace(records=RECORDS if node == "main" else other)))
    monkeypatch.setattr(W, "_changed_wavs", lambda *a: {})
    return object()


# ---- which titles --------------------------------------------------------------------------------------------------
def test_every_spike3_title_takes_captions():
    profs = _spike3_profiles()
    assert len(profs) >= 17
    for key, prof in profs.items():
        assert AC.title_refusal(prof, "captions") == "", key


def test_access_wanted_with_captions_alone(monkeypatch):
    from pinball_decryptor.plugins.stern import handicap as HC
    prof = _spike3_profiles()["star_wars_elg_1_10_spike3"]
    monkeypatch.setattr(MW, "host_refusal", lambda: "")
    monkeypatch.setattr(AC, "load_cvd", lambda p: "")
    monkeypatch.setattr(AC, "load_spoken", lambda p: False)
    monkeypatch.setattr(AC, "load_captions", lambda p: True)
    monkeypatch.setattr(HC, "project_title", lambda p, probe=False: prof)
    assert S3M.access_wanted("p", real_card=False) == ({"cvd": "", "spoken": False, "captions": True, "colors": {}}, prof)
    monkeypatch.setattr(AC, "load_captions", lambda p: False)
    assert S3M.access_wanted("p", real_card=False) is None


# ---- the keys ------------------------------------------------------------------------------------------------------
def test_extract_keeps_the_games_own_keys(tmp_path):
    from pinball_decryptor.plugins.stern import spike3_extract as X
    (tmp_path / CS.KEYS_TSV).write_text("7\t%s\n" % ("0" * 16), encoding="utf-8")       # a previous extract's
    me = types.SimpleNamespace(pipe=types.SimpleNamespace(output_dir=str(tmp_path)))
    X._CardSounds._keys(me, RECORDS)
    assert CS.read_keys(str(tmp_path)) == {k: i for i, k in enumerate(KEYS)}
    X._CardSounds._keys(me, [])                                       # none to write: the old ones are gone all the same
    assert not (tmp_path / CS.KEYS_TSV).exists()


def test_the_cards_keys_are_the_games_own_image_bin(card):
    assert [(k["idx"], k["findkey"].hex()) for k in W.game_sound_keys(card)] == list(enumerate(KEYS))


def test_another_programs_sound_is_no_callout(project):
    assert {i: c["text"] for i, c in CAP.callouts(project).items()} == {0: "Shoot the ramp!", 1: "Jackpot!"}
    assert CAP.save_words(project, 1, "Super jackpot!")
    rows = list(csv.DictReader(open(os.path.join(project, "callouts.csv"), encoding="utf-8")))
    assert [r["text"] for r in rows if r["file"] == "idx0001.wav"] == ["Super jackpot!", "Your app is up to date."]


def test_a_project_with_no_keys_has_captions_at_write(project, card):
    assert CAP.refusal(project) == CAP.NO_KEYS and CAP.refusal(project, keys=False) == ""
    said = []
    rows = S3M.caption_rows(project, card, lambda t, lvl="info": said.append((lvl, t)))
    assert {k: r[:2] for k, r in rows.items()} == {KEYS[0]: (1500, "Shoot the ramp!"), KEYS[1]: (2000, "Jackpot!")}


def test_a_replaced_callout_waits_for_its_words(project, card, monkeypatch, tmp_path):
    new = tmp_path / "proj" / "audio" / "idx0001.wav"
    new.parent.mkdir()
    new.write_bytes(b"new")
    monkeypatch.setattr(W, "_changed_wavs", lambda *a: {1: str(new)})
    said = []
    rows = S3M.caption_rows(project, card, lambda t, lvl="info": said.append(t))
    assert set(rows) == {KEYS[0]} and any(t.startswith("Captions: ") for t in said)


def test_a_card_that_cannot_be_read_never_fails_the_build(project, monkeypatch):
    def boom(r):
        raise ValueError("bad directory")
    monkeypatch.setattr(W, "project_sound_dirs", boom)
    said = []
    assert S3M.caption_rows(project, None, lambda t, lvl="info": said.append((lvl, t))) == {}
    assert said and said[0][0] == "warning" and said[0][1].startswith("Captions: left out of this build:")


# ---- the operator menu ---------------------------------------------------------------------------------------------
def test_the_captions_row_is_off_by_default(project, monkeypatch):
    monkeypatch.setattr(S3M, "access_wanted", lambda p, real_card=True: (
        {"cvd": "", "spoken": False, "captions": True}, None))
    row, *looks = spike3_menu.access_rows(project)
    assert [r[0] for r in looks] == list(MS.CAPTION_LOOKS) and all(r[3]["yields"] for r in looks)      # PAD-2410
    assert row[:2] == (MS.CAPTIONS, 2)
    assert row[3] == {"default": 1, "help_text": AC.CAPTIONS_MENU_HELP, "onoff": True}
    assert MS.CAPTIONS in [r[0] for r in spike3_menu.rows_wanted(project)]
    os.remove(os.path.join(project, "callouts.csv"))                  # nothing to show, no row
    assert spike3_menu.access_rows(project) == []


# ---- the plan ------------------------------------------------------------------------------------------------------
@pytest.fixture
def plan(monkeypatch, tmp_path, project, card):
    prof = _spike3_profiles()["pokemon_le_0_87_spike3"]
    monkeypatch.setattr(S3M, "access_wanted", lambda p, real_card=True: (
        {"cvd": "", "spoken": False, "captions": True}, prof))
    for name in ("variants_wanted", "records_wanted", "cabs_wanted"):
        monkeypatch.setattr(S3M, name, lambda p, real_card=True: ([], None))
    monkeypatch.setattr(S3M, "feed_wanted", lambda p, real_card=True: (0, None))
    for name in ("coop_wanted", "hand_wanted", "comp_wanted", "attract_wanted"):
        monkeypatch.setattr(S3M, name, lambda p, real_card=True: None)
    from pinball_decryptor.plugins.stern import spike3_music as S3MU
    monkeypatch.setattr(S3MU, "wanted", lambda p, real_card=True: (None, None))
    monkeypatch.setattr(S3MU, "left_out_lines", lambda p: [])
    monkeypatch.setattr(MW, "preview_on", lambda: False)
    monkeypatch.setattr(MW, "preview_left_out", lambda p: "")
    monkeypatch.setattr(S3M, "card_state", lambda r: ("stock", "/games/pokemon_le/game"))
    monkeypatch.setattr(S3M, "game_program", lambda r, t: object())
    monkeypatch.setattr(MW, "find_port", lambda prof, elf: MP.port_path(prof))
    reader = types.SimpleNamespace(read_file_bytes=lambda node: b"\x7fELF" + b"\0" * 64)

    def run(**kw):
        return S3M.plan(project, reader, str(tmp_path / "s"), **kw)
    return run


def test_a_card_of_captions_alone_carries_the_words_and_the_letters(plan):
    mplan = plan(real_card=True, cap_setting=0x70b000)
    files = {name: path for name, path, _mode in mplan.files()}
    text = open(files[AC.CFG_NAME], encoding="utf-8").read()
    assert "captions\t0x70b000\tcaptions.padgfx" in text and "\nonly\n" in text
    assert "sounds.cfg" not in files
    words = open(files["captions.cfg"], encoding="utf-8").read()
    assert "%s\t1500\tShoot the ramp!" % KEYS[0] in words and "app is up to date" not in words
    assert os.path.getsize(files["captions.padgfx"]) > 1000
    assert any(line.startswith("Captions: ") for line in mplan.lines)


def test_no_row_on_a_real_card_means_no_captions(plan):
    assert plan(real_card=True, cap_setting=0) is None
    assert plan(real_card=False) is not None                          # Try it has no menu row: always on there


# ---- how they look (PAD-2410) --------------------------------------------------------------------------------------
def test_the_look_rows_start_on_the_projects_choice(project, monkeypatch):
    monkeypatch.setattr(S3M, "access_wanted", lambda p, real_card=True: (
        {"cvd": "", "spoken": False, "captions": True}, None))
    AC.save_caption_look(project, {"size": 3, "place": 1})
    got = {r[0]: r[3]["default"] for r in spike3_menu.access_rows(project)}
    assert (got["caption_size"], got["caption_place"], got["caption_color"], got["caption_back"]) == (4, 2, 1, 2)


def test_the_card_carries_the_look_and_its_rows(plan, project):
    AC.save_caption_look(project, {"size": 3})
    mplan = plan(real_card=True, cap_setting=0x70b000, look_settings={"size": 0x70c000})
    files = {name: path for name, path, _mode in mplan.files()}
    looks = [ln.split("\t") for ln in open(files[AC.CFG_NAME], encoding="utf-8").read().splitlines()
             if ln.startswith("caplook")]
    by = {f[1]: (int(f[2]), int(f[3], 0)) for f in looks}
    assert by["size"] == (3, 0x70c000)
    assert all(at == 0 for k, (_v, at) in by.items() if k != "size")   # no row: the project's choice


def test_look_rows_with_no_room_are_said_once():
    said = []
    spike3_menu.looks_left({"caption_back": "x", "caption_color": "x", MS.CAPTIONS: "x"}, lambda t, lvl="": said.append(t))
    assert len(said) == 1 and "CAPTION COLOR, CAPTION BACKGROUND" in said[0]
    spike3_menu.looks_left({}, lambda t, lvl="": said.append(t))
    assert len(said) == 1


def test_captions_are_offered_on_all_three_spike_platforms():
    offered = {era: CC.offered(types.SimpleNamespace(key="stern", current_era=era)) for era in ("spike2", "spike3", "spike1")}
    assert offered == {"spike2": True, "spike3": True, "spike1": True}
