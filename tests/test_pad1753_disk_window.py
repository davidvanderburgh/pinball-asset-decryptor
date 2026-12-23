"""PAD-1753: Manage disk space, made legible.

The window was one long scroll whose body squeezed every section on a
normal-height app window, so the list of leftovers showed a row and a half
under two paragraphs of grey text.  It is three tabs now, and the service
hands the page the PARTS of what it used to send as sentences: a meter's
label / amount / free, a row's name / count / size in bytes / "in use", what
each location is, the virtual disks as a table.  (The page itself is proven
in a browser by scripts/shot_pad1753_disk.py.)
"""

import os
import re
import time

from tests.webui_harness import web_app

GB = 2 ** 30
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "pinball_decryptor", "webui", "static")


def until(w, pred, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain(0.05)
        if pred():
            return True
    return pred()


def _scan(w, **more):
    svc = w.window.service("shellx")
    w.call("shellx.disk_open")
    assert until(w, lambda: not w.state("shellx")["disk"]["busy"])
    svc._disk_scan_id += 1
    data = {
        "wsl_ok": True,
        "wsl_usage": {"total": 196 * GB, "used": 120 * GB, "free": 67 * GB,
                      "pct": 61},
        "host_usage": {"total": 1846 * GB, "used": 1790 * GB, "free": 56 * GB,
                       "pct": 97, "drive": "C:"},
        "wsl_entries": [{"path": "/tmp/jjp_x", "size": 6 * GB,
                         "manufacturer": "Jersey Jack",
                         "detail": "Extract staging (jjp_x)"}],
        "rig_entries": [
            {"path": "/var/tmp/pad_ap/cache/tank", "size": 7 * GB,
             "manufacturer": "American Pinball",
             "detail": "Unpacked game: tank", "kind": "game", "live": False},
            {"path": "/var/tmp/pad_spooky/rig0", "size": 5 * GB,
             "manufacturer": "Spooky Pinball",
             "detail": "Last run's folder (rig 0)", "kind": "run",
             "live": True}],
        "host_entries": [], "emu_entries": []}
    data.update(more)
    svc._disk_apply_scan(svc._disk_scan_id, data)
    return w.state("shellx")["disk"]


def test_the_meters_come_in_parts(tmp_path, monkeypatch):
    from pinball_decryptor.core import host_temp
    monkeypatch.setattr(host_temp, "usage", lambda: None)
    monkeypatch.setattr(host_temp, "scan", lambda: [])
    with web_app(tmp_path, mfr="stern") as w:
        d = _scan(w)
        wsl, host, emu = d["bars"]
        assert (wsl["label"], wsl["amount"], wsl["free"], wsl["full"]) == (
            "The app's Linux (WSL)", "120.00 GiB of 196.00 GiB",
            "67.00 GiB free", "61% full")
        assert host["label"] == "Windows drive (C:)" and host["pct"] == 97
        assert host["full"] == "97% full"
        # nothing to measure: the tile says so where the amount goes
        assert (emu["label"], emu["amount"], emu["pct"], emu["free"]) == (
            "Spike 2 card disk", "Nothing cached", None, "")
        # the sentence each one used to be is still there (its tooltip)
        assert wsl["text"].startswith("WSL disk: 120.00 GiB used of 196.00 GiB")


def test_rows_carry_what_the_list_draws(tmp_path, monkeypatch):
    from pinball_decryptor.core import host_temp
    from pinball_decryptor.webui import shellx_disk
    monkeypatch.setattr(host_temp, "usage", lambda: None)
    monkeypatch.setattr(host_temp, "scan", lambda: [])
    with web_app(tmp_path, mfr="stern") as w:
        rows = _scan(w)["rows"]
        by = {r["id"]: r for r in rows}
        top = [r for r in rows if r["level"] == 0]
        assert [(r["name"], r["count"]) for r in top] == [
            ("WSL staging", "1 item"), ("Emulators' files in WSL", "2 items")]
        # what the location is, and what deleting from it costs
        assert top[0]["hint"] == shellx_disk.LOC_HINT["wsl"]
        assert "next Start or build slower" in top[1]["hint"]
        mfr = by["M:rig:American Pinball"]
        assert (mfr["name"], mfr["count"], mfr["parent"]) == (
            "American Pinball", "1", "L:rig")
        tank = by["I:rig:/var/tmp/pad_ap/cache/tank"]
        assert (tank["name"], tank["bytes"], tank["live"], tank["parent"]) == (
            "Unpacked game: tank", 7 * GB, False, "M:rig:American Pinball")
        # a running emulator's files: marked, the name without the sentence
        run = by["I:rig:/var/tmp/pad_spooky/rig0"]
        assert run["live"] is True and run["name"] == "Last run's folder (rig 0)"
        # every row's parent is a row, and a leaf's id is what the page
        # rebuilds from a group's leaves ("I:" + location + ":" + path)
        for r in rows:
            assert r["parent"] == "" or r["parent"] in by
            for loc, path in r["leaves"]:
                assert "I:%s:%s" % (loc, path) in by


def test_the_virtual_disks_are_a_table(tmp_path, monkeypatch):
    from pinball_decryptor.core import host_temp
    monkeypatch.setattr(host_temp, "usage", lambda: None)
    monkeypatch.setattr(host_temp, "scan", lambda: [])
    disks = [
        {"kind": "distro", "name": "PAD-Runtime", "drive": "C:",
         "size": 140 * GB, "used": 120 * GB, "back": 20 * GB},
        {"kind": "cards", "name": "", "drive": "", "size": 354 * GB,
         "used": None, "back": 0}]
    place = [
        {"key": "distro", "label": "the app's Linux (PAD-Runtime)",
         "path": r"C:\pad\ext4.vhdx", "size": 140 * GB, "pinned": ""},
        {"key": "cards", "label": "the Spike 2 card store",
         "path": r"D:\pad\padcards.vhdx", "size": 354 * GB, "pinned": ""}]
    with web_app(tmp_path, mfr="stern") as w:
        vhdx = {"distro": "PAD-Runtime", "path": r"C:\pad\ext4.vhdx",
                "size": 140 * GB, "reclaimable": 20 * GB}
        d = _scan(w, disks=disks, place=place, low=[("C:", 3 * GB)],
                  vhdx=vhdx)
        assert d["disks"] == [
            {"label": "The app's Linux (PAD-Runtime)", "drive": "C:",
             "size": "140.00 GiB", "used": "120.00 GiB", "back": "20.00 GiB",
             "path": r"C:\pad\ext4.vhdx"},
            # unmeasured: blanks, and the drive read off where its file is
            {"label": "Spike 2 card store", "drive": "D:",
             "size": "354.00 GiB", "used": "", "back": "",
             "path": r"D:\pad\padcards.vhdx"}]
        # a nearly full drive is a warning of its own at the top
        assert len(d["low"]) == 1 and d["low"][0].startswith(
            "C: has only 3.00 GiB free.")
        assert d["reclaim_short"] and d["no_admin"]
        # the long form still says it all (the status line and Tk read it)
        assert "The app's virtual disks on Windows:" in d["reclaim_note"]
        assert "(see Clean up automatically, at the top)" in d["reclaim_note"]
    # the disk file not found: Reclaim is not offered, so no table beside it
    with web_app(tmp_path, mfr="stern") as w:
        d = _scan(w, disks=disks, place=place)
        assert d["disks"] == [] and "cleaning up staging still works" in d["reclaim_note"]
    with web_app(tmp_path, mfr="stern") as w:
        d = _scan(w, wsl_ok=False, wsl_msg="WSL is not installed.",
                  disks=disks, place=place)
        assert d["disks"] == []
        assert d["bars"][0]["amount"] == "Not available — WSL is not installed."


def test_the_clean_up_rules_are_points_not_a_paragraph(tmp_path, monkeypatch):
    from pinball_decryptor.core import host_temp
    from pinball_decryptor.webui import shellx_disk
    monkeypatch.setattr(host_temp, "usage", lambda: None)
    monkeypatch.setattr(host_temp, "scan", lambda: [])
    assert len(shellx_disk.AUTO_POINTS) == 5
    assert shellx_disk.AUTO_NOTE == " ".join(shellx_disk.AUTO_POINTS)
    assert all(p.endswith(".") for p in shellx_disk.AUTO_POINTS)
    # the window's standing text is short now: a line, not a paragraph
    for text in (shellx_disk.INTRO, shellx_disk.TREE_NOTE,
                 shellx_disk.RESIZE_NOTE, shellx_disk.MOVE_NOTE,
                 shellx_disk.RECLAIM_SHORT):
        assert len(text) < 200, text
    with web_app(tmp_path, mfr="stern") as w:
        d = _scan(w)            # a finished scan: the drive's tile is named for the drive once it is measured
        assert d["auto_points"] == list(shellx_disk.AUTO_POINTS)
        assert [b["label"] for b in d["bars"]] == [
            "The app's Linux (WSL)", "Windows drive (C:)", "Spike 2 card disk"]


def test_the_page_never_squeezes_the_list():
    """The fault: `.modal > .bd` is a column that shrinks its children, so on
    a window shorter than the content the list fell to its minimum (90 px).
    The disk window's parts keep their height and the list takes the rest."""
    with open(os.path.join(STATIC, "css", "tabs", "shellx.css"),
              encoding="utf-8") as f:
        css = f.read()
    assert re.search(r"\.modal\.sx-disk > \.bd > \* \{ flex: 0 0 auto; \}", css)
    # ... inside the open tab's folder, which is the part that takes the room
    book = re.search(r"\.modal\.sx-disk > \.bd > \.sx-book \{([^}]*)\}", css)
    assert book and "flex: 1 1 auto" in book.group(1)
    assert re.search(r"\.sx-folder > \* \{ flex: 0 0 auto; \}", css)
    folder = re.search(r"\.sx-folder \{([^}]*)\}", css).group(1)
    m = re.search(r"\.sx-folder > \.sx-list \{([^}]*)\}", css)
    assert m and "flex: 1 1 auto" in m.group(1)
    assert int(re.search(r"min-height: (\d+)px", m.group(1)).group(1)) >= 240
    # the Open-project list shares the class name and is capped at 180 px
    assert "max-height: none" in m.group(1)
    # a page taller than the folder scrolls inside it, under its tabs
    assert "overflow: auto" in folder and int(re.search(
        r"min-height: (\d+)px", folder).group(1)) >= 320
    assert not re.search(r"\.sx-tree \{[^}]*max-height", css)
    with open(os.path.join(STATIC, "js", "shellx_dialogs.js"),
              encoding="utf-8") as f:
        js = f.read()
    # folder tabs (David: pill buttons did not say the page below changes):
    # the open tab loses its bottom edge to the panel it belongs to
    on = re.search(r"\.sx-tab\.on \{([^}]*)\}", css).group(1)
    assert "border-bottom-color: var(--bg-2)" in on
    assert "background: var(--bg-2)" in on and "background: var(--bg-2)" in folder
    assert "margin-bottom: -1px" in re.search(r"\.sx-tab \{([^}]*)\}", css).group(1)
    disk = js[js.index("function DiskTree("):js.index(
        'registerDialog("disk_space"')]
    assert 'cx(uid, "sx-disk")' in disk
    # one tooltip (tip), never a native title
    assert "title=${" not in disk
    # the usage tiles are the tabs, one per place: three tiles above three
    # tabs named for jobs did not say which tile a tab acted on
    for value in ("wsl", "clean", "cards"):
        assert 'value: "%s"' % value in disk
    assert 'cx("sx-tab", "sx-meter"' in disk and 'class="sx-meters"' not in disk
    assert 'useState("wsl")' in disk
    assert 'role="tablist"' in disk and 'role="tabpanel"' in disk
    assert "<${Seg}" not in disk
