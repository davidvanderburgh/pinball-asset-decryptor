"""PAD-1690: a Send names the new setting defaults a machine keeps its own value for.

The rule (emulator-proven on Iron Maiden LE 1.18, see plugins/stern/machine_settings.py): a stored setting still at
its stored default follows the card's new default; one changed on the machine keeps its value.  These tests build a
settings store the way the machine writes it and check the Send's reading of it.
"""
import hashlib
import struct

import pytest

from pinball_decryptor.plugins.stern import adjustments
from pinball_decryptor.plugins.stern import machine_settings as M


def _record(caption, default, live, rid=1, lo=0, hi=255):
    key = hashlib.sha1(caption.encode("latin-1")).digest()
    return key + struct.pack("<6I", default & 0xFFFFFFFF, lo, hi, rid, live & 0xFFFFFFFF,
                             0xFF - (live & 0xFF))


def _store(records, audits=3, table=True):
    """A Spike 2 store: 'MAP0' header, counts at 0x3c, the section table at 0x7c, audits at 208."""
    head = bytearray(208)
    head[:4] = b"MAP0"
    struct.pack_into("<HH", head, 0x3C, audits, len(records))
    at = 208 + audits * 40
    if table:
        struct.pack_into("<II", head, 0x7C, 208, at)
    return bytes(head) + b"\0" * (audits * 40) + b"".join(records)


class _Table:
    """The part of AdjustmentTable compare() uses: names by id and each one's default."""

    def __init__(self, defaults):
        self.names = [None] + [n for n, _c, _d in defaults]
        self.by_name = {n: i for i, n in enumerate(self.names) if n}
        self.captions = {i + 1: c for i, (_n, c, _d) in enumerate(defaults)}
        self.defaults = {i + 1: d for i, (_n, _c, d) in enumerate(defaults)}

    def entry(self, idx):
        return {"id": idx, "name": self.names[idx], "default": self.defaults[idx], "min": 0, "max": 255, "step": 1}

    def get(self, name):
        return self.entry(self.by_name[name])


@pytest.fixture(autouse=True)
def _captions(monkeypatch):
    monkeypatch.setattr(adjustments, "menu_label", lambda table, idx: table.captions[idx])


STOCK = [("AD_FREE_PLAY", "FREE PLAY", 0), ("AD_BALL_SAVE_TIME", "BALL SAVE TIME", 5),
         ("AD_SOUND_MASTER_VOLUME_SETTING", "MASTER VOLUME SETTING", 64), ("AD_SHAKER_MOTOR", "SHAKER MOTOR", 4),
         ("AD_TILT_WARNINGS", "TILT WARNINGS", 2)]
CARD = [("AD_FREE_PLAY", "FREE PLAY", 1), ("AD_BALL_SAVE_TIME", "BALL SAVE TIME", 1),
        ("AD_SOUND_MASTER_VOLUME_SETTING", "MASTER VOLUME SETTING", 4), ("AD_SHAKER_MOTOR", "SHAKER MOTOR", 4),
        ("AD_TILT_WARNINGS", "TILT WARNINGS", 2)]


def _machine_before():
    """A machine on the stock card: free play untouched, ball save set to 8 in Guided Setup, the master volume at
    the factory byte's 15 under Stern's stored 64, shaker untouched, tilt warnings changed to 3 by the operator."""
    return M.parse_store(_store([
        _record("FREE PLAY", 0, 0), _record("BALL SAVE TIME", 5, 8), _record("MASTER VOLUME SETTING", 64, 15),
        _record("SHAKER MOTOR", 4, 4), _record("TILT WARNINGS", 2, 3)]))


def test_the_store_reads_as_the_machine_writes_it():
    store = M.parse_store(_store([_record("FREE PLAY", 0, 1, rid=7)]))
    rec = store[hashlib.sha1(b"FREE PLAY").digest()]
    assert rec == {"default": 0, "min": 0, "max": 255, "id": 7, "live": 1}
    # no section table: the fixed layout after the audits
    assert M.parse_store(_store([_record("FREE PLAY", 0, 1)], table=False)) == M.parse_store(
        _store([_record("FREE PLAY", 0, 1)]))


def test_a_record_failing_its_check_and_a_file_that_is_no_store():
    bad = bytearray(_record("FREE PLAY", 0, 1))
    bad[40] ^= 0xFF
    assert M.parse_store(_store([bytes(bad)])) == {}
    with pytest.raises(ValueError):
        M.parse_store(b"NOPE" + b"\0" * 100)


def test_the_newest_generation_skips_the_crc_files():
    assert M.newest_generation(["00000002", "00000002.crc32", "00000003", "00000003.crc32", "x"]) == "00000003"
    assert M.newest_generation(["00000001.crc32"]) is None


def test_first_send_a_setting_still_at_its_default_follows_and_a_changed_one_is_kept():
    r = M.compare(_Table(CARD), _machine_before(), _Table(STOCK))
    assert [x["name"] for x in r["taken"]] == ["AD_FREE_PLAY"]
    kept = {x["name"]: (x["machine"], x["card"]) for x in r["kept"]}
    assert kept == {"AD_BALL_SAVE_TIME": (8, 1), "AD_SOUND_MASTER_VOLUME_SETTING": (15, 4)}
    # without the original card: the same, from the defaults the machine has stored
    r2 = M.compare(_Table(CARD), _machine_before(), None)
    assert r2 == r


def test_a_setting_the_card_does_not_change_is_never_listed():
    """TILT WARNINGS is the operator's 3 and the card leaves its default alone: not this card's business."""
    r = M.compare(_Table(CARD), _machine_before(), _Table(STOCK))
    assert "AD_TILT_WARNINGS" not in [x["name"] for x in r["kept"] + r["taken"]]


def test_a_second_send_still_names_the_kept_ones():
    """After the machine booted the card once its stored defaults are the card's; with the original card the Send
    still knows which settings the build changed."""
    after = M.parse_store(_store([
        _record("FREE PLAY", 1, 1), _record("BALL SAVE TIME", 1, 8), _record("MASTER VOLUME SETTING", 4, 15),
        _record("SHAKER MOTOR", 4, 4), _record("TILT WARNINGS", 2, 3)]))
    r = M.compare(_Table(CARD), after, _Table(STOCK))
    assert r["taken"] == []
    assert sorted(x["name"] for x in r["kept"]) == ["AD_BALL_SAVE_TIME", "AD_SOUND_MASTER_VOLUME_SETTING"]


def test_the_log_says_what_is_kept_and_how_to_take_it():
    lines = M.describe(M.compare(_Table(CARD), _machine_before(), _Table(STOCK)))
    assert [lv for _t, lv in lines] == ["info", "warning"]
    text = lines[1][0]
    assert "BALL SAVE TIME stays 8 (card: 1)" in text
    assert M.RESET_PATH in text
    assert M.describe({"kept": [], "taken": []}) == []


def test_the_send_note_never_fails_a_send(monkeypatch, tmp_path):
    from pinball_decryptor.core import remote_send
    image = tmp_path / "card.raw"
    image.write_bytes(b"\0" * 1024)
    p = remote_send.SendPipeline.__new__(remote_send.SendPipeline)
    p.image = str(image)
    # not a Stern card this reads: nothing to say
    assert p._settings_note(object()) == []

    def boom(*a, **k):
        raise OSError("connection dropped")
    monkeypatch.setattr(M, "card_table", lambda image: (_Table(CARD), "iron_maiden_le"))
    monkeypatch.setattr(M, "read_machine_store", boom)
    assert p._settings_note(object()) == []
    # read: the lines describe() gives
    monkeypatch.setattr(M, "read_machine_store", lambda machine, title: _machine_before())
    from pinball_decryptor.plugins.stern import engine
    monkeypatch.setattr(engine, "read_build_manifest", lambda path: {})
    lines = p._settings_note(object())
    assert [lv for _t, lv in lines] == ["info", "warning"]


def test_the_newest_store_is_read_off_the_machine():
    data = _store([_record("FREE PLAY", 0, 1)])

    class Stand:
        def __init__(self):
            self.asked = []

        def raw(self, command):
            self.asked.append(command)
            if command.startswith("ls "):
                return b"00000001\n00000001.crc32\n00000002\n00000002.crc32\n"
            return data
    m = Stand()
    store = M.read_machine_store(m, "iron_maiden_le")
    assert store[hashlib.sha1(b"FREE PLAY").digest()]["live"] == 1
    assert m.asked[1] == "cat /data/nv/iron_maiden_le/NVM/00000002"
    # a title name that is not a plain folder name is not put into a command
    assert M.read_machine_store(Stand(), "x; rm -rf /") is None
