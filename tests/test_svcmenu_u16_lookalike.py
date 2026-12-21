"""Simon (2026-12-20): on Godzilla Pro 1.17 a table of rising 16-bit numbers in the program held the words 0x005e005c -
the address of the spare row's caption, DEPRECATED FLASHER LED MAX BRIGHTNESS. Counted as a second use of the caption,
it made PAD refuse the row, and the service menu's folders could not be made. A match inside such a run is not a use."""

import os
import struct

import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS


def _words(*ws):
    return b"".join(struct.pack("<I", w) for w in ws)


CAPTION = 0x005E005C


def test_a_rising_u16_table_is_not_a_use():
    data = _words(0, 0x12345678, CAPTION) + b"\x00" * 8 + _words(0x00560054, 0x005A0058, CAPTION, 0, 0x00040003)
    assert MS._refs(data, CAPTION) == 1


def test_a_real_second_pointer_still_counts():
    # two literal pools naming the caption, each beside other pointers (which share their high half)
    data = _words(0x005E0084, 0x005E0010, CAPTION) + _words(0x005D1000, 0x005E2000, CAPTION)
    assert MS._refs(data, CAPTION) == 2


def test_a_single_use_is_left_alone():
    data = _words(0x00560054, 0x005A0058, CAPTION)
    assert MS._refs(data, CAPTION) == 1


def test_a_lookalike_in_a_skipped_span_is_taken_off_once():
    run = _words(0x00560054, 0x005A0058, CAPTION)
    data = _words(0x12345678, CAPTION) + run + run
    assert MS._refs(data, CAPTION, skip=[(8, 20)]) == 1


PRO_117 = os.environ.get("PAD_GODZILLA_PRO_117_GAME", "")


@pytest.mark.skipif(not os.path.isfile(PRO_117), reason="needs Godzilla Pro 1.17's game program (PAD_GODZILLA_PRO_117_GAME)")
def test_pro_117_lays_out_folders(tmp_path):
    import json
    from pinball_decryptor.plugins.stern import service_menu as SM
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    pages = [{"name": "Look & Sound", "keys": ["image_set", "music_mode", "audio_profile"], "under": "machine",
              "id": "a"},
             {"name": "Players", "keys": ["difficulty", "handicap", "prolonged_comp"], "under": "machine", "id": "b"},
             {"name": "Boot Menu", "keys": ["boot_show", "boot_timer", "boot_flip"], "under": "machine", "id": "c"}]
    on = [k for pg in pages for k in pg["keys"]]
    (tmp_path / ".staged_changes.json").write_text(json.dumps({"service_menu": {"on": on, "pages": pages}}))
    t = AdjustmentTable(open(PRO_117, "rb").read(), wide_ok=True)
    rows = [tuple(w) + ({},) if len(w) == 3 else tuple(w) for w in SM.wanted(str(tmp_path))]
    settings, _w, _c, refused = MS.plan_pages(t, rows)
    assert not refused
    where = {s.key: s.where for s in settings}
    assert where["boot_flip"].endswith("> Boot Menu")

