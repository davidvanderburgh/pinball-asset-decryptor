"""Tests for the Image Info collector (core.image_info) and the Stern Spike 2
card probe behind it (plugins.stern.info) — the read-only "Image Info" tab
(a tester).  All fixtures are tiny synthetic files; the Spike 2 probe runs over
the same in-memory fake ext4 the Partition Explorer tests use."""

import os
import struct

import pytest

from pinball_decryptor.core import image_info
from pinball_decryptor.core.registry import Game


def _section(sections, title):
    for name, rows in sections:
        if name == title:
            return dict(rows)
    return None


class _FakeMfr:
    display = "FakeCo"

    def __init__(self, claims=True, extra=()):
        self._claims = claims
        self._extra = list(extra)

    def detect(self, path):
        if not self._claims:
            return None
        return Game(key="g", display="Some Game", manufacturer_key="fake",
                    notes="Fake image")

    def image_info(self, path, assets_dir=None):
        return self._extra


# ---------------------------------------------------------------------------
# core.image_info
# ---------------------------------------------------------------------------

def test_human_size_steps():
    assert image_info.human_size(512) == "512 B"
    assert image_info.human_size(1536) == "1.5 KB"
    assert image_info.human_size(8 * 1024 * 1024 * 1024) == "8.0 GB"
    assert image_info.human_size(None) == "?"


def test_collect_file_and_detection(tmp_path):
    img = tmp_path / "game.img"
    img.write_bytes(b"\x00" * 100)
    sections = image_info.collect(
        _FakeMfr(extra=[("Firmware", [("Version", "1.2.3")])]), str(img))
    f = _section(sections, "File")
    assert f["Name"] == "game.img" and "100 bytes" in f["Size"]
    d = _section(sections, "Detection")
    assert d["Manufacturer"] == "FakeCo" and d["Game"] == "Some Game"
    assert d["Format"] == "Fake image"
    # The plugin's own sections are appended after the generic ones.
    assert _section(sections, "Firmware")["Version"] == "1.2.3"


def test_collect_unclaimed_file_skips_platform_details(tmp_path):
    img = tmp_path / "other.bin"
    img.write_bytes(b"\x00")
    sections = image_info.collect(
        _FakeMfr(claims=False, extra=[("Firmware", [("Version", "9")])]),
        str(img))
    d = _section(sections, "Detection")
    assert "Not recognized" in d["Detected"]
    # A foreign image must not get the plugin's Firmware section.
    assert _section(sections, "Firmware") is None


def test_collect_missing_file_reports_not_crashes(tmp_path):
    sections = image_info.collect(_FakeMfr(), str(tmp_path / "nope.img"))
    assert "Error" in _section(sections, "File")


def test_collect_passes_assets_dir_to_plugin_hook_only(tmp_path):
    """assets_dir feeds the plugin hook (BOF's update-version date needs it)
    but produces no section of its own — the old "Extracted Assets" counts
    described whatever folder lingered in the pickers, not the selected
    image, so they were dropped (David)."""
    img = tmp_path / "game.img"
    img.write_bytes(b"\x00")
    assets = tmp_path / "out"
    (assets / "audio").mkdir(parents=True)
    (assets / "audio" / "idx0001.wav").write_bytes(b"RIFF")

    seen = {}

    class _Mfr(_FakeMfr):
        def image_info(self, path, assets_dir=None):
            seen["assets_dir"] = assets_dir
            return []

    sections = image_info.collect(_Mfr(), str(img), assets_dir=str(assets))
    assert seen["assets_dir"] == str(assets)
    assert _section(sections, "Extracted Assets") is None


def test_as_text_report(tmp_path):
    img = tmp_path / "game.img"
    img.write_bytes(b"\x00" * 10)
    text = image_info.as_text(image_info.collect(_FakeMfr(), str(img)))
    assert text.startswith("Image Info\n==========")
    assert "Detection" in text and "Manufacturer" in text and "FakeCo" in text


# ---------------------------------------------------------------------------
# plugins.stern.info — the Spike 2 card probe
# ---------------------------------------------------------------------------

from pinball_decryptor.plugins.stern.info import (card_info, container_counts,
                                                  title_code_from_firmware,
                                                  version_from_filename,
                                                  version_id)


@pytest.mark.parametrize("name,expected", [
    ("munsters_le-1_27_0.Release.8G.sdcard.raw", ("1.27.0", "LE")),
    ("tmnt_pro-1_53.Release.8G.sdcard.raw", ("1.53", "Pro")),
    ("godzilla_prem-0_87_0.Release.16G.sdcard.raw", ("0.87.0", "Premium")),
    ("jurassic_park-2_02_0.Release.8G.sdcard.raw", ("2.02.0", None)),
    ("my_backup_card.raw", (None, None)),          # renamed: nothing to parse
    ("card-final.raw", (None, None)),              # dash but not a version
    # PAD-2173: Stern's newer builds tag the platform after the version
    ("foo_fighters_le-1_05_0_spike2.Release.16G.sdcard.raw", ("1.05.0", "LE")),
    ("godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw", ("1.16.0", "Pro")),
    ("turtles_le-1_58_1.1987.sdcard.raw", ("1.58.1", "LE")),
    ("x-abc_spike2.raw", (None, None)),            # the tag alone is not a version
])
def test_version_from_filename(name, expected):
    assert version_from_filename("D:\\cards\\" + name) == expected


def _make_sidx(paths, tag=b"FI64", payload_len=80):
    """Minimal valid .sidx: 0x38 header, STRS path block, one record/path."""
    blob = bytearray(0x38)
    struct.pack_into("<I", blob, 0x34, 0x12345678)
    strs = b"".join(p.encode() + b"\x00" for p in paths)
    blob += b"STRS" + struct.pack("<I", len(strs)) + strs
    for _ in paths:
        blob += tag + struct.pack("<I", payload_len) + b"\x00" * payload_len
    return bytes(blob)


# A sniffable fake MP4: size >= 0x1000 with "ftyp" at offset 4, the same
# signature engine.extract_videos keys on (Spike 2 videos are extensionless
# .asset files, so the probe counts by magic, not name).
_FAKE_MP4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 0x1000

SIDX_TREE = {
    "spk": {"index": {"turtles.sidx": _make_sidx(
        ["turtles_pro/image.bin", "turtles_pro/game/scenes.pack"])}},
    "turtles_pro": {
        "image.bin": b"\x01" * 2048,
        "game": {"assets": {
            "0a1b2c": {"scene.radium": b"RAD",
                       "scene.assets": {"0.asset": _FAKE_MP4}},
            "logo.png": b"png!",
            "score.png": b"png!",
        }},
    },
}


def test_card_info_probe(tmp_path, monkeypatch):
    from tests._ext4_fake import install_fake_reader, write_fake_card
    install_fake_reader(monkeypatch, spec=SIDX_TREE)
    img = write_fake_card(tmp_path / "turtles_le-1_23_0.Release.8G.sdcard.raw")

    sections = dict(card_info(img))
    fw = dict(sections["Firmware"])
    assert fw["System"] == "Stern Spike 2"
    assert fw["Version"].startswith("1.23.0")
    # This fixture's name and contents disagree on purpose: the FILE is named
    # turtles_le, the card's own game folder is turtles_pro.  The card wins
    # (resolve_version) — the edition is a fact about the image.  The version
    # still comes from the name here because "turtles.sidx" carries none.
    assert fw["Edition"] == "Pro"
    assert fw["Version"].endswith("(from the filename)")
    assert fw["Game folder"] == "turtles_pro"
    assert fw["Validated files"] == "2 (FI64 manifest)"
    assert "image.bin — 2.0 KB (2,048 bytes)" == fw["Asset container"]
    # On-card counts, no Extract needed: the ftyp-sniffed .asset video, the
    # loose PNGs, the scene.radium — and an honest note for the packed sounds.
    assets = dict(sections["Assets on Card"])
    assert assets["Videos"] == "1" and assets["Images"] == "2"
    assert assets["Scenes"] == "1"
    assert "image.bin" in assets["Sounds"]
    parts = dict(sections["Partitions"])
    assert len(parts) == 4 and "FAT (boot)" in parts["Partition 0"]
    assert dict(sections["Sound System"])["Sample rate"] == "44,100 Hz"


def _container_header(fragments, sounds):
    """A minimal valid image.bin header: size word 0xb0 + the two plaintext
    count words the probe reads (sound fragments @0x5c, sounds @0x60)."""
    b = bytearray(0xB0)
    struct.pack_into("<Q", b, 0, 0xB0)
    struct.pack_into("<I", b, 0x5C, fragments)
    struct.pack_into("<I", b, 0x60, sounds)
    return bytes(b)


def test_container_counts():
    assert container_counts(_container_header(578, 549)) == (578, 549)
    # Metallica's bigger header (0x4d0) keeps the counts at the same offsets.
    big = bytearray(_container_header(5832, 2991))
    struct.pack_into("<Q", big, 0, 0x4D0)
    assert container_counts(bytes(big)) == (5832, 2991)
    # PAD-445: a grown bank reads more sounds than fragments (Godzilla 1.16's
    # 2534 + 69 code-mode sounds past its 2599 fragments); its fragment word
    # is still the card's, so the pair is reported, not refused.
    assert container_counts(_container_header(2599, 2603)) == (2599, 2603)
    # Unaligned/absurd header-size word, non-zero pad word, a sounds word no
    # bank could hold, no counts, short buffer: all refuse rather than report
    # a junk number.
    bad = bytearray(_container_header(578, 549))
    struct.pack_into("<Q", bad, 0, 0xB1)
    assert container_counts(bytes(bad)) == (None, None)
    bad = bytearray(_container_header(578, 549))
    struct.pack_into("<I", bad, 0x58, 7)
    assert container_counts(bytes(bad)) == (None, None)
    assert container_counts(_container_header(578, (1 << 16) + 1)) == (None, None)
    assert container_counts(_container_header(0, 549)) == (None, None)
    assert container_counts(_container_header(578, 0)) == (None, None)
    assert container_counts(b"\x01" * 2048) == (None, None)
    assert container_counts(b"") == (None, None)


def test_card_info_reports_all_three_sound_counts(tmp_path, monkeypatch):
    """Sounds and fragments come off the container header, requests off the
    game ELF sitting beside it — the third tally a tester asked for, and the
    one no header word carries."""
    from tests._ext4_fake import install_fake_reader, write_fake_card
    from tests.test_stern_sound_requests import _lists, make_elf
    elf, _reg = make_elf(_lists(310, 900))
    install_fake_reader(monkeypatch, spec={
        "spk": {"index": {"venom.sidx": _make_sidx(["venom_le/image.bin"])}},
        "venom_le": {"image.bin": _container_header(900, 880), "game": elf},
    })
    img = write_fake_card(tmp_path / "venom_le-1_07_0.Release.8G.sdcard.raw")

    assets = dict(dict(card_info(img))["Assets on Card"])
    assert assets["Sounds"].startswith("880 ")
    assert assets["Sound fragments"].startswith("900 ")
    assert assets["Sound requests"].startswith("310 ")


def test_card_info_omits_sound_requests_without_a_readable_table(
        tmp_path, monkeypatch):
    """No game ELF (or one this scan can't read) drops the row rather than
    printing a guess — the header counts still show."""
    from tests._ext4_fake import install_fake_reader, write_fake_card
    install_fake_reader(monkeypatch, spec={
        "spk": {"index": {"venom.sidx": _make_sidx(["venom_le/image.bin"])}},
        "venom_le": {"image.bin": _container_header(900, 880)},
    })
    img = write_fake_card(tmp_path / "venom_le-1_07_0.Release.8G.sdcard.raw")

    assets = dict(dict(card_info(img))["Assets on Card"])
    assert assets["Sound fragments"].startswith("900 ")
    assert "Sound requests" not in assets


def test_title_code_from_firmware():
    # The real code dominates the OB_/FG_ namespace (VEN 102 vs BEAT 20 on
    # the Venom card); SYS is the shared system namespace and never counts.
    fw = b"OB_TUR_A\x00" * 20 + b"FG_TUR_B\x00" * 10 + \
         b"OB_SYS_C\x00" * 40 + b"OB_LEFT_D\x00" * 5
    assert title_code_from_firmware(fw) == "TUR"
    # No clear winner (top < 3x runner-up) or too few hits: refuse.
    assert title_code_from_firmware(
        b"OB_AAA_X\x00" * 30 + b"OB_BBB_Y\x00" * 15) is None
    assert title_code_from_firmware(b"OB_TUR_A\x00" * 5) is None
    assert title_code_from_firmware(b"") is None


def test_version_id():
    assert version_id("VEN", "1.06.0", "LE") == "VEN106LE"
    assert version_id("STR", "1.13.0", "LE") == "STR113LE"
    assert version_id("TUR", "1.58.1", "Pro") == "TUR158PRO"
    assert version_id("ZIL", "0.96.0", "Premium") == "ZIL096PREM"
    assert version_id("BAT", "1.13.0", None) == "BAT113"
    assert version_id(None, "1.06.0", "LE") is None
    assert version_id("VEN", None, "LE") is None
    assert version_id("VEN", "1", "LE") is None


# A card whose image.bin has a real (synthetic) container header, a game ELF
# next to it, a music bank, and a version-carrying sidx name — everything the
# probe can mine.  The card FILE is renamed (no version in its name), so the
# version must come from the on-card sidx.
_FAKE_ELF = b"\x7fELF" + b"OB_TUR_HIT\x00" * 30 + b"OB_SYS_X\x00" * 5
COUNTED_TREE = {
    "spk": {"index": {"turtles_pro-1_58_0.sidx": _make_sidx(
        ["turtles_pro/image.bin", "turtles_pro/game"])}},
    "turtles_pro": {
        "image.bin": _container_header(578, 549),
        "game": _FAKE_ELF,
        "image-sc09.bin": b"\x00" * 64,
        "assets": {"0a1b2c": {"scene.radium": b"RAD"}},
    },
}


def test_card_info_counts_version_id_and_sidx_version(tmp_path, monkeypatch):
    from tests._ext4_fake import install_fake_reader, write_fake_card
    install_fake_reader(monkeypatch, spec=COUNTED_TREE)
    img = write_fake_card(tmp_path / "backup_of_my_card.raw")

    sections = dict(card_info(img))
    fw = dict(sections["Firmware"])
    # Renamed card: the version + edition come from the on-card sidx name.
    assert fw["Version"] == "1.58.0  (from the card's update index)"
    assert fw["Edition"] == "Pro"
    # Title code mined from the ELF + version + edition = Stern's short id.
    assert fw["Version ID"] == "TUR158PRO"
    assets = dict(sections["Assets on Card"])
    assert assets["Sounds"].startswith("549 — ")
    assert assets["Sound fragments"].startswith("578 — ")
    assert assets["Music banks"].startswith("1 ")


def test_card_info_prefers_the_card_over_a_disagreeing_filename(tmp_path,
                                                                monkeypatch):
    """A MODDED/relabelled card: the file is named 1_58_1, the card's own
    update index says 1.58.0.  The card wins and the name is reported, not
    silently dropped — the version is inside the image (a tester)."""
    from tests._ext4_fake import install_fake_reader, write_fake_card
    install_fake_reader(monkeypatch, spec=COUNTED_TREE)
    img = write_fake_card(tmp_path / "turtles_pro-1_58_1.1987.8G.sdcard.raw")

    fw = dict(dict(card_info(img))["Firmware"])
    assert fw["Version"] == "1.58.0  (from the card's update index)"
    assert fw["Filename version"].startswith("1.58.1 — ")
    # The short id follows the card too, not the name.
    assert fw["Version ID"] == "TUR158PRO"


def test_card_info_says_nothing_when_the_filename_agrees(tmp_path,
                                                         monkeypatch):
    """The extra row is for disagreement only — a normally-named vendor card
    must not grow a redundant 'Filename version' row."""
    from tests._ext4_fake import install_fake_reader, write_fake_card
    install_fake_reader(monkeypatch, spec=COUNTED_TREE)
    img = write_fake_card(
        tmp_path / "turtles_pro-1_58_0.Release.8G.sdcard.raw")

    fw = dict(dict(card_info(img))["Firmware"])
    assert fw["Version"] == "1.58.0  (from the card's update index)"
    assert "Filename version" not in fw


@pytest.mark.parametrize("path,sidx,folder,expected", [
    # The card's index wins over any name, however the file is called.
    ("D:\\backup.raw", "venom_le-1_07_0.sidx", "venom_le",
     ("1.07.0", "LE", "the card's update index", None)),
    # A name that disagrees comes back as the fourth element.
    ("D:\\turtles_le-1_58_1.1987.8G.sdcard.raw", "turtles_le-1_58_0.sidx",
     "turtles_le", ("1.58.0", "LE", "the card's update index", "1.58.1")),
    # godzilla_pro's real vendor name has no parsable version (trailing
    # "_spike2"); the index supplies it, and there's nothing to disagree.
    ("D:\\godzilla_pro-1_15_0_spike2.Release.8G.sdcard.raw",
     "godzilla_pro-1_15_0.sidx", "godzilla_pro",
     ("1.15.0", "Pro", "the card's update index", None)),
    # No readable index: the filename is still the fallback.
    ("D:\\munsters_le-1_27_0.Release.8G.sdcard.raw", "", "",
     ("1.27.0", "LE", "the filename", None)),
    # Nothing anywhere.
    ("D:\\card.raw", "", "", (None, None, "", None)),
    # The on-card game folder alone can name the edition.
    ("D:\\card.raw", "", "deadpool_pro", (None, "Pro", "", None)),
])
def test_resolve_version(path, sidx, folder, expected):
    from pinball_decryptor.plugins.stern.info import resolve_version
    assert resolve_version(path, sidx, folder) == expected


def test_card_info_skips_counts_when_the_elf_is_unreadable(tmp_path,
                                                           monkeypatch):
    """COUNTED_TREE's stub ELF has no program headers, so the adjustment table
    can't be located — the probe drops those two rows rather than guessing."""
    from tests._ext4_fake import install_fake_reader, write_fake_card
    install_fake_reader(monkeypatch, spec=COUNTED_TREE)
    img = write_fake_card(tmp_path / "backup_of_my_card.raw")
    fw = dict(dict(card_info(img))["Firmware"])
    assert "Adjustments" not in fw and "High scores" not in fw


# A firmware carrying a real (synthetic) adjustment table: two settings, the
# Grand Champion + a high-score place + a mode champion, and the award
# counters that go with them but are not themselves scores.
_ADJ_SPECS = [
    ("AD_INVALID", 0, 0, 0),
    ("AD_FREE_PLAY", 0, 0, 1),
    ("AD_ALLOW_HIGH_SCORES", 1, 0, 1),
    ("AD_GRAND_CHAMPION_SCORE", 75000000, 1000000, 1000000000),
    ("AD_HIGH_SCORE_1_SCORE", 55000000, 1000000, 1000000000),
    ("AD_HIGH_SCORE_1_AWARDS", 1, 0, 4),
    ("AD_KASHMIR_CHAMPION", 10000000, 5000000, 1000000000),
    ("AD_KASHMIR_CHAMPION_AWARD", 0, 0, 2),
]


def test_card_info_adjustment_and_high_score_counts(tmp_path, monkeypatch):
    """a tester: how many settings does this machine's menu have, and how many
    high scores does it keep?  Both come off the game firmware, no Extract."""
    from tests._ext4_fake import install_fake_reader, write_fake_card
    from tests.test_stern_adjustments import make_elf
    install_fake_reader(monkeypatch, spec={
        "spk": {"index": {"turtles_pro-1_58_0.sidx": _make_sidx(
            ["turtles_pro/image.bin", "turtles_pro/game"])}},
        "turtles_pro": {"image.bin": _container_header(578, 549),
                        "game": make_elf(_ADJ_SPECS)},
    })
    img = write_fake_card(tmp_path / "backup_of_my_card.raw")

    fw = dict(dict(card_info(img))["Firmware"])
    # 8 entries less the AD_INVALID placeholder id 0.
    assert fw["Adjustments"].startswith("7 — ")
    assert "Defaults tab" in fw["Adjustments"]
    # GC + High Score #1 + Kashmir; the two _AWARD(S) counters and the
    # allow-high-scores toggle are not places on the board.
    assert fw["High scores"].startswith("3 — ")
    assert "not on the card" in fw["High scores"]


def test_card_info_unopenable_image_degrades(tmp_path):
    img = tmp_path / "not_a_card.raw"
    img.write_bytes(b"junk")
    sections = dict(card_info(str(img)))
    rows = dict(sections["Firmware"])
    # No partitions/sidx, but the section still renders with an explanation.
    assert rows["System"] == "Stern Spike 2"


def test_high_score_count_comes_from_the_board_the_defaults_tab_edits():
    """The Image Info "High scores" row and the Defaults tab's High Scores
    block must report the SAME number of places.

    Counting adjustment names instead undercounts badly wherever a place has
    no score adjustment of its own: TMNT keeps separate boards for co-op and
    for 2- and 3-player team play, only 14 of its 57 places carry an
    adjustment, and the name census reported 27 against the 57 the editor
    lists.  This fixture is that shape in miniature — 6 board records, only 3
    of which have a score adjustment.
    """
    from pinball_decryptor.plugins.stern.adjustments import (AdjustmentTable,
                                                             high_score_names)
    from pinball_decryptor.plugins.stern.high_scores import HighScoreDefaults
    from pinball_decryptor.plugins.stern.info import _adjustment_rows
    from tests.test_stern_high_scores import make_elf as hs_elf

    elf, _off = hs_elf()
    editable = len(HighScoreDefaults(elf, AdjustmentTable(elf)).rows)
    census = len(high_score_names(AdjustmentTable(elf).names))
    assert editable == 6 and census == 3, "fixture must exercise the divergence"

    fw = dict(_adjustment_rows(elf))
    assert fw["High scores"].startswith("%d — " % editable)


def test_high_score_count_falls_back_when_there_is_no_board_table():
    """A build whose board table can't be located still reports a count from
    the adjustment names rather than dropping the row entirely."""
    from pinball_decryptor.plugins.stern.info import _adjustment_rows
    from tests.test_stern_adjustments import make_elf

    fw = dict(_adjustment_rows(make_elf(_ADJ_SPECS)))
    assert fw["High scores"].startswith("3 — ")
