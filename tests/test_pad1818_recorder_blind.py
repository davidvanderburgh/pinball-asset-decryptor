"""PAD-1818: a card whose flight recorder sees none of the machine's boards says so in the machine's status.

The mode runtime of PAD v1.694.7 to v1.696.x (the NVRAM chip copy, PAD-1808) handed the game's open/read/write/close
on past the recorder, so on a card with modes it never saw the node bus. v1.697.0 (PAD-1802) fixed the runtime, but a
card keeps its old one until it is written again. The status asks the machine whether its mode.so is one of those
(machine_care.REC_BLIND, proven under the Spike 2 card's own busybox on the rig runtime) and the status says what to do.
"""
import pathlib

from pinball_decryptor.core import machine_care as mc

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"
PREBUILT = SDK / "prebuilt" / "mode.so"

HEALTH = ("health s 1796223945 up=50892 load=1991 cpu=618 game=- avail=25308116 rss=1106204 frame=33669/122857/301 "
          "slow=209 tick=17060/122897/593 late=374 xrun=0 self=2250 games=1 balls=3 ballms=90000\n")
REC = ("rec format 1\nrec bus_bytes 0\nrec lost_bytes 0\nrec dropped_records 0\nrec coil_fires 0\nrec coil_rules 0\n"
       "rec switch_edges 0\nrec faults 0\nrec retries 0\nrec coil_top -\n")


def test_the_status_and_the_report_both_ask_the_machine():
    assert mc.REC_BLIND in mc.STATUS
    assert mc.REC_BLIND in mc.REPORT
    assert 'echo "pad recorder-blind yes"' in mc.REC_BLIND
    # the machine's busybox grep stops at a NUL byte: the binary is split into lines first
    assert mc.REC_BLIND.count(r'tr "\000" "\n" < $m') == 2


def test_the_check_looks_for_the_strings_the_runtime_really_carries():
    """A blind runtime has the chip copy's file name and not the recorder hand-on's name; the runtime the app builds
    cards with today has both, so a card written now never reads as blind."""
    src = RUNTIME.read_text(encoding="utf-8", errors="replace")
    assert '#define CHIP_FILE "/dump/pad_nvram"' in src and 'CHIP_FILE ".new"' in src
    assert '"pad_rec_counts"' in src
    assert "-F /dump/pad_nvram.new" in mc.REC_BLIND and "! tr" in mc.REC_BLIND and "-F pad_rec_counts" in mc.REC_BLIND
    data = PREBUILT.read_bytes()
    assert b"/dump/pad_nvram.new\0" in data
    assert b"\0pad_rec_counts\0" in data


def test_a_blind_card_shows_one_flight_recorder_row_saying_how_to_fix_it():
    rows = mc.parse_status("game godzilla_le-1_16_0/godzilla_le\npad modes yes\npad recorder-blind yes\n" + HEALTH)
    said = [v for k, v in rows if k == "Flight recorder"]
    assert said == [mc.REC_BLIND_SAID]
    assert "older than 1.697" in said[0] and "Write the card again" in said[0]
    # not a feature on the card: the bullet list of what PAD put there does not name it
    pad = dict(rows)["From PAD on this card"]
    assert pad == ["Remote access", "PAD's mode runtime"]


def test_the_blind_row_replaces_a_recorder_row_that_would_say_nothing_was_missed():
    text = "pad modes yes\npad recorder-blind yes\n" + REC
    rows = mc.parse_status(text)
    assert [v for k, v in rows if k == "Flight recorder"] == [mc.REC_BLIND_SAID]
    assert "Nothing missed" not in [v for _, v in rows]


def test_a_card_that_sees_the_boards_is_unchanged():
    rows = mc.parse_status("pad modes yes\n" + REC)
    assert [v for k, v in rows if k == "Flight recorder"] == ["Nothing missed"]
    assert mc.REC_BLIND_SAID not in [v for _, v in mc.parse_status("pad modes yes\n" + HEALTH)]


def test_the_row_keeps_to_the_house_style():
    assert len(mc.REC_BLIND_SAID) < 160
    assert ";" not in mc.REC_BLIND_SAID
