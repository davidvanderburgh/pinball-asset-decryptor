"""PAD-2443: My machines gets Stern's newer build and puts it to use: which
build a machine says it runs, Get, and what is offered once it is here."""

import json
import os
import threading
import time

import pytest

from pinball_decryptor.core import big_download, code_watch, machine_build, machine_survey, pad_ssh_key
from pinball_decryptor.plugins.stern import stern_downloads as sd
from pinball_decryptor.webui import shellx_machines, shellx_get
from tests.test_pad2443_stern_downloads import CARD, stern  # noqa: F401 - the stand-in for Stern

IP = "192.168.1.41"


def test_build_from_the_index_names():
    assert machine_build.read("x\n@@sidx\ngodzilla_le-1_16_0.sidx\n", "godzilla_le") == "godzilla_le-1_16_0"
    # an index of an earlier release left behind: the newest is what runs
    assert machine_build.pick(["godzilla_le-1_15_0.sidx", "godzilla_le-1_16_0.sidx"],
                              "godzilla_le") == "godzilla_le-1_16_0"
    # the index's name does not say the board; the machine does
    assert machine_build.pick(["fallout_le-0_82_0.sidx"], "fallout_le", True) == "fallout_le-0_82_0_spike3"
    # a card with several games says nothing about one it can't name
    assert machine_build.pick(["a_le-1_0_0.sidx", "b_le-1_0_0.sidx"], "c_le") == ""
    assert machine_build.read("no such mark", "godzilla_le") == ""
    assert machine_build.split("nonsense") is None


def test_the_machine_keeps_its_build(tmp_path, monkeypatch):
    monkeypatch.setattr(pad_ssh_key, "KEY_DIR", str(tmp_path))
    pad_ssh_key.remember_machine(IP, game="godzilla_le", build="godzilla_le-1_16_0")
    assert pad_ssh_key.machines()[0]["build"] == "godzilla_le-1_16_0"
    # answering without saying keeps it; another game in its place drops it
    pad_ssh_key.remember_machine(IP, game="godzilla_le")
    assert pad_ssh_key.machines()[0]["build"] == "godzilla_le-1_16_0"
    assert not pad_ssh_key.set_build(IP, "godzilla_le-1_16_0")
    assert pad_ssh_key.set_build(IP, "godzilla_le-1_17_0")
    pad_ssh_key.remember_machine(IP, game="deadpool_le")
    assert pad_ssh_key.machines()[0]["build"] == ""


def test_the_row_follows_what_the_machine_runs():
    row = {"address": IP, "game": "godzilla_le", "version": [1, 16, 0], "newer": "1.17", "project": ""}
    net = {"address": IP, "game": "godzilla_le", "build": "1.17", "version": [1, 17, 0], "newer": ""}
    got = shellx_machines.machine_runs([row], [net])[0]
    assert (got["runs"], got["newer"]) == ("1.17", "")          # updated: nothing to get
    # a project still has to go onto the new build
    got = shellx_machines.machine_runs([dict(row, project="C:/p")], [net])[0]
    assert (got["runs"], got["newer"]) == ("1.17", "1.17")
    same = dict(net, build="1.16", version=[1, 16, 0], newer="1.17")
    assert shellx_machines.machine_runs([row], [same])[0]["runs"] == ""


@pytest.mark.parametrize("card,spk,kind,have,says", [
    ((1, 17, 0), (1, 17, 0), "card", (1, 16, 0), ""),
    ((1, 16, 0), (1, 17, 0), "card", (1, 16, 0), "only as a USB update for now"),
    (None, (1, 17, 0), "card", (1, 16, 0), "has no card image"),
    ((1, 17, 0), None, "stick", (1, 16, 0), "only as a card image"),
    ((1, 17, 0), (1, 17, 0), "card", (1, 17, 0), "already has it"),
    (None, None, "card", (1, 16, 0), "list nothing"),
])
def test_why_there_is_nothing_to_get(card, spk, kind, have, says):
    offer = {k: {"version": v} for k, v in (("card", card), ("spk", spk)) if v}
    no = shellx_get.refusal(offer, kind, have, "Godzilla LE")
    assert (says in no) if says else no == ""


def test_pace_says_how_long_is_left():
    now = [0.0]
    p = shellx_get.Pace(lambda: now[0])
    p.words("download", 0, 1000 << 20)
    now[0] = 5.0
    said = p.words("download", 50 << 20, 1000 << 20)
    assert "/s" in said and "about 2 min left" in said


def _until(w, pred, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def app(tmp_path, stern, monkeypatch):  # noqa: F811
    """The app with one networked Godzilla on 1.16 that no row runs."""
    from tests.webui_harness import web_app
    monkeypatch.setenv(code_watch.ENV_URL, stern.base + "/code")
    monkeypatch.setattr(pad_ssh_key, "machines", lambda: [
        {"address": IP, "game": "godzilla_le", "host_key": "k", "name": "", "build": "godzilla_le-1_16_0"}])
    monkeypatch.setattr(shellx_machines.MachinesMixin, "_machines_read_builds", lambda self: False)
    (tmp_path / "down").mkdir()
    with web_app(tmp_path) as w:
        yield w


def _get(w):
    return w.state("shellx").get("maker_get") or {}


def test_get_the_card_for_a_networked_machine(app, stern, tmp_path, monkeypatch):  # noqa: F811
    w = app
    # nothing is read until Check now
    assert not [a for a in stern.asked]
    assert w.call("shellx.machines_check_now")
    assert _until(w, lambda: any(n.get("newer") == "1.17" for n in w.state("shellx")["machines"]["network"]))
    n = w.state("shellx")["machines"]["network"][0]
    assert (n["build"], n["newer"]) == ("1.16", "1.17")
    assert w.state("shellx")["machines"]["newer_count"] == 1
    # Get: the folder is asked, the card comes down
    w.answers.append(str(tmp_path / "down"))
    assert w.call("shellx.machines_get", IP, "card")
    assert _until(w, lambda: _get(w).get("step") in ("done", "failed")), _get(w)
    g = _get(w)
    assert g["step"] == "done", g
    assert g["can"] == ["send", "flash"] and g["newer"] == "1.17"
    assert (tmp_path / "down" / CARD).read_bytes() == stern.image
    saved = json.loads((tmp_path / "cfg" / "settings.json").read_text(encoding="utf-8"))
    assert os.path.normcase(saved[shellx_get.DIR_KEY]) == os.path.normcase(str(tmp_path / "down"))
    # Send to machine: the Network tab's send, with this file and this machine
    sent = []
    from pinball_decryptor.webui.tabs.network import NetworkTab
    monkeypatch.setattr(NetworkTab, "send_card", lambda self, p, a: sent.append((p, a)))
    assert w.call("shellx.machines_get_send")
    assert _until(w, lambda: sent)
    assert sent == [(g["path"], IP)]
    assert w.call("shellx.machines_get_close") and not _get(w)


def test_update_to_hands_the_download_over(app, stern, tmp_path, monkeypatch):  # noqa: F811
    """Update to with the downloaded card: the row's project update gets that file, and nothing is picked by hand."""
    w = app
    got = []
    monkeypatch.setattr(shellx_machines.MachinesMixin, "_row", lambda self, mid: {
        "id": mid, "mfr": "stern", "transfer": True, "card_missing": False, "card": "old.raw", "name": "", "multi": False})
    monkeypatch.setattr(shellx_machines.MachinesMixin, "_open_machine_project", lambda self, mid: {
        "id": mid, "mfr": "stern", "card": "old.raw", "project": "proj", "name": "", "multi": False})
    monkeypatch.setattr(type(w.app), "_start_machine_update",
                        lambda self, *a, **k: got.append((a[0], k.get("raw"))) or True)
    card = tmp_path / "down" / CARD
    card.write_bytes(b"x")
    w.window.service("shellx")._sg = {"step": "done", "kind": "card", "path": str(card), "target": "m1", "address": ""}
    assert w.call("shellx.machines_get_update")
    assert got == [("m1", str(card))]


def test_get_the_stick_and_cancel(app, stern, tmp_path, monkeypatch):  # noqa: F811
    w = app
    stick = tmp_path / "stick"
    stick.mkdir()
    assert _until(w, lambda: w.state("shellx")["machines"]["network"])     # the page lists its machines first
    w.answers.append(str(stick))
    assert w.call("shellx.machines_get", IP, "stick")
    assert _until(w, lambda: _get(w).get("step") in ("done", "failed"))
    assert _get(w)["step"] == "done" and _get(w)["can"] == [], _get(w)
    assert sorted(os.listdir(stick)) == sorted(n for n, _d in stern.pieces)
    # Cancel ends it, and says so
    gate = threading.Event()

    def slow(offer, folder, *, progress, cancel, **kw):
        gate.set()
        while not cancel():
            time.sleep(0.02)
        raise big_download.Cancelled()
    monkeypatch.setattr(sd, "get_card", slow)
    w.answers.append(str(tmp_path / "down"))
    assert w.call("shellx.machines_get", IP, "card") and gate.wait(10)
    # one at a time
    assert not w.call("shellx.machines_get", IP, "card")
    assert "still downloading" in w.asked[-1]["message"]
    w.call("shellx.machines_get_cancel")
    assert _until(w, lambda: _get(w).get("step") == "stopped")
    assert not w.call("shellx.machines_get_send")


def test_no_folder_no_download(app, stern):  # noqa: F811
    app.answers.append("")
    assert not app.call("shellx.machines_get", IP, "card")
    assert not app.call("shellx.machines_get", "192.168.9.9", "card")
    assert not stern.asked and not _get(app)


def test_the_survey_asks_for_the_build():
    assert "@@sidx" in machine_survey.SURVEY_SCRIPT and "@@sidx" in machine_build.SCRIPT


def test_a_send_of_sterns_own_card_reads_it_with_the_card_check_off(tmp_path, monkeypatch):
    """The machine keeps its remote access files, which Stern's SD-card check would refuse; the image stays Stern's."""
    from pinball_decryptor.core import remote_send as R
    from pinball_decryptor.plugins.stern import engine, valpatch
    image = tmp_path / "card.raw"
    image.write_bytes(bytes(range(200)))
    monkeypatch.setattr(engine, "_locate", lambda f, parts: ("reader", None, None))
    monkeypatch.setattr(valpatch, "compute_writes", lambda reader, log: ([(50, b"ABCD"), (10, b"xy")], None))
    with open(image, "rb") as f:
        g = R._check_switched_off(f, [{"start_lba": 0, "sectors": 1, "ptype": 0x83}], lambda *a: None)
        want = bytearray(range(200))
        want[50:54], want[10:12] = b"ABCD", b"xy"
        assert g.read() == bytes(want)
        for off, n in ((0, 11), (11, 40), (52, 1), (53, 60), (199, 5)):
            g.seek(off)
            assert g.read(n) == bytes(want[off:off + n])
        monkeypatch.setattr(valpatch, "compute_writes", lambda reader, log: ([], None))
        assert R._check_switched_off(f, [], lambda *a: None) is f
    assert image.read_bytes() == bytes(range(200))
