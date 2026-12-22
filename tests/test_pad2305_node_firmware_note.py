"""PAD-2305: the Multi-boot tab says when the images in the list ship
different node board firmware, before anything is built.

The builder's plan step reads it and prints it; these run that printing and
follow it to the page, so a change to the tool's wording fails here."""

import os
import sys

import pytest

from pinball_decryptor.webui import multiboot_core as mt
from tests.test_webui_multiboot import (_add, _no_tools, _panel, _raw,  # noqa: F401
                                        _st)
from tests.webui_harness import web_app

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools", "spike2_emu"))
import mkmulticard as mk  # noqa: E402


def _rec(index, version, fw, title="godzilla_le"):
    names = ["coil4node-LPC1313-%s.hex" % fw.replace(".", "_")] if fw else []
    return {"index": index, "device": "/dev/mmcblk0p%d" % (3 + index),
            "title": title, "version": version, "version_source": "sidx + ELF",
            "node_fw": names, "node_fw_version": fw, "node_fw_digest": "abc",
            "notes": []}


def _plan(capsys, *recs):
    # the same steps as the tool's own `plan`: the table, then why build refuses
    capsys.readouterr()
    try:
        mk.report_versions(list(recs))
    except mk.Refused as e:
        print("\n== build will REFUSE this card\n%s" % e)
    return capsys.readouterr().out


def test_the_plan_names_each_images_firmware(capsys):
    info = mt.parse_plan(_plan(capsys, _rec(0, "1.17.0", "1.44.0"),
                               _rec(1, "1.16.0", "1.36.0")))
    assert info["versions"] == {0: "1.17.0", 1: "1.16.0"}
    assert info["node_fw"] == {0: "1.44.0", 1: "1.36.0"}
    note = mt.firmware_note(info)
    assert "firmware: 1.36.0, 1.44.0." in note


def test_the_warning_under_the_table_counts_too(capsys):
    # a card built with the override prints the verdict as a WARNING instead
    capsys.readouterr()
    mk.print_version_table([_rec(0, "1.17.0", "1.44.0"),
                            _rec(1, "1.16.0", "1.36.0")])
    out = capsys.readouterr().out
    assert "WARNING: the images ship DIFFERENT NODE" in out
    assert mt.firmware_note(mt.parse_plan(out))


def test_no_note_when_the_firmware_matches(capsys):
    # one version, and two versions that ship the same firmware
    for other in ("1.17.0", "1.16.0"):
        info = mt.parse_plan(_plan(capsys, _rec(0, "1.17.0", "1.44.0"),
                                   _rec(1, other, "1.44.0")))
        assert mt.firmware_note(info) == ""
    assert mt.firmware_note(None) == mt.firmware_note(mt.parse_plan("")) == ""


def test_a_difference_without_two_numbers_is_still_said(capsys):
    info = mt.parse_plan(_plan(capsys, _rec(0, "1.17.0", "1.44.0"),
                               _rec(1, "1.17.0", None)))
    note = mt.firmware_note(info)
    assert note.startswith("These images have different node board firmware. ")


def test_the_page_gets_the_note_and_loses_it_with_the_image(tmp_path, capsys):
    text = _plan(capsys, _rec(0, "1.17.0", "1.44.0"),
                 _rec(1, "1.16.0", "1.36.0"))
    with web_app(tmp_path, mfr="stern") as w:
        _add(w, _raw(tmp_path, "godzilla_le-1_17_0.raw"))
        _add(w, _raw(tmp_path, "godzilla_le-1_16_0.raw"))
        assert _st(w)["fw_note"] == ""
        _panel(w)._plan_step("plan", 0, text)
        s = _st(w)
        assert "1.36.0, 1.44.0" in s["fw_note"]
        assert "Update to" in s["fw_tip"]
        w.call("multiboot.row_action", 1, "del")
        assert _st(w)["fw_note"] == ""


@pytest.mark.parametrize("lang", ["de", "es", "fr"])
def test_the_note_is_translated(lang):
    import json
    path = os.path.join(os.path.dirname(mt.__file__), "static", "i18n",
                        lang + ".json")
    with open(path, encoding="utf-8") as f:
        have = json.load(f)
    two = {"node_fw_differs": True, "node_fw": {0: "1.36.0", 1: "1.44.0"}}
    assert mt.firmware_note(two).replace("1.36.0, 1.44.0", "{}") in have
    assert mt.firmware_note({"node_fw_differs": True}) in have
    assert mt.FIRMWARE_TIP in have
