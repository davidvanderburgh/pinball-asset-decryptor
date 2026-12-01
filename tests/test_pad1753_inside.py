"""PAD-1753: everything inside the app's Linux is listed, and can be removed.

David, of a Linux disk with 94 GiB in use of which the window listed 70: "I
don't want any hidden files taking up space.  The 'in use' should be able to
be drilled down and remove items like we do on the first tab."

core/wsl_inside measures the whole disk and sorts it into five groups that
add up to what is in use; the WSL disks tab draws them as a tick-box tree,
with Remove ticked and Shrink to smallest.  What is removed is decided here,
not on the page: only what the last scan offered, nothing in use, saved data
(settings, high scores) only when ticked by itself, the Linux never.
"""

import pytest

from pinball_decryptor.core import wsl_disk, wsl_inside
from pinball_decryptor.webui import shellx_disk
from tests.test_pad1753_disk_window import _scan, until
from tests.webui_harness import web_app

GB = 2 ** 30
MB = 2 ** 20

OUT = "\n".join("%d\t%s" % (s, p) for s, p in (
    (40 * GB, "/"), (1 * GB, "/usr"), (3 * MB, "/etc"),
    (25 * GB, "/var"), (200 * MB, "/var/lib"), (24 * GB, "/var/tmp"),
    (20 * GB, "/var/tmp/pad_spooky"), (12 * GB, "/var/tmp/pad_spooky/nv1"),
    (5 * GB, "/var/tmp/pad_spooky/nv1/bj"),
    (7 * GB, "/var/tmp/pad_spooky/nv1/scooby"),
    (8 * GB, "/var/tmp/pad_spooky/cache"),
    (64 * MB, "/var/tmp/spkselect_build"), (12 * MB, "/var/tmp/mystery"),
    (3 * GB, "/var/tmp/pad-s3"), (3 * GB, "/var/tmp/pad-s3/slot1"),
    (9 * GB, "/tmp"), (8 * GB, "/tmp/dpsim2"), (900 * MB, "/tmp/qroot.img"),
    (300 * 1024, "/tmp/a.log"), (900 * 1024, "/tmp/b.log"),
    (200 * 1024, "/tmp/.X11-unix"),
    (4 * GB, "/home"), (4 * GB, "/home/pad"),
    (3 * GB, "/home/pad/padslots"), (3 * GB, "/home/pad/padslots/2"),
    (2 * GB, "/home/pad/padslots/2/override"),
    (180 * MB, "/home/pad/padslots/2/upper"),
    (400 * MB, "/home/pad/padslots/2/rigjob.gz-1_06"),
    (90 * MB, "/home/pad/padslots/2/runs"),
    (4096, "/home/pad/padslots/2/work"),
    (350 * MB, "/home/pad/spike2root"), (300 * MB, "/root"),
    (300 * MB, "/root/.cache"),
)) + "\n#busy\n/tmp/qroot.img\n/home/pad/padslots/2/root/usr/bin\nnot a path\n"

KNOWN = [{"location": "rig", "path": "/var/tmp/pad_spooky/cache/bj",
          "size": 8 * GB, "manufacturer": "Spooky Pinball",
          "detail": "Unpacked game: bj", "live": False},
         {"location": "host", "path": r"C:\T\x", "size": GB,
          "manufacturer": "Stern", "detail": "x"}]


def _data(own=True):
    return dict(wsl_inside.parse(OUT), own=own)


def _items(cats):
    return {i["path"]: dict(i, cat=c["key"], group=g["name"])
            for c in cats for g in c["groups"] for i in g["items"]}


def test_the_groups_add_up_to_what_is_in_use():
    cats = wsl_inside.build(_data(), known=KNOWN)
    assert [c["key"] for c in cats] == ["games", "scratch", "keep", "system"]
    assert sum(c["size"] for c in cats) == 40 * GB
    for c in cats:
        assert c["size"] == sum(g["size"] for g in c["groups"])
        assert c["hint"]
    # what nothing claims is still on the list
    rest = [g for g in cats[-1]["groups"] if g["name"] == "Everything else"]
    assert rest and rest[0]["size"] > 0


def test_a_game_is_sized_by_the_one_measure_of_the_whole_disk():
    """The emulator scan measures each game by itself, so files two games
    share were in both: 110 GiB listed where 94 were in use."""
    data = _data()
    data["sizes"]["/var/tmp/pad_spooky/cache/bj"] = 2 * GB
    cats = wsl_inside.build(data, known=KNOWN)
    assert _items(cats)["/var/tmp/pad_spooky/cache/bj"]["size"] == 2 * GB
    assert sum(c["size"] for c in cats) == 40 * GB


def test_each_thing_lands_where_it_belongs():
    it = _items(wsl_inside.build(_data(), known=KNOWN))
    # the emulator scan's own entry keeps its location: the same tick
    assert it["/var/tmp/pad_spooky/cache/bj"]["loc"] == "rig"
    assert it["/var/tmp/pad_spooky/cache/bj"]["cat"] == "games"
    # the "settings" folder that had grown to 17 GiB, unseen: a game apiece
    assert it["/var/tmp/pad_spooky/nv1/scooby"]["cat"] == "keep"
    assert it["/var/tmp/pad_spooky/nv1/scooby"]["loc"] == wsl_inside.LOC_KEEP
    assert it["/var/tmp/pad-s3/slot1"]["cat"] == "keep"
    # a Spike 2 slot: job leftovers go, its saves and overrides are kept
    assert it["/home/pad/padslots/2/rigjob.gz-1_06"]["cat"] == "scratch"
    assert it["/home/pad/padslots/2/runs"]["loc"] == wsl_inside.LOC_IN
    assert it["/home/pad/padslots/2/upper"]["cat"] == "keep"
    assert "settings" in it["/home/pad/padslots/2/upper"]["name"]
    assert it["/home/pad/padslots/2/override"]["loc"] == wsl_inside.LOC_KEEP
    # working files; the one a loop device uses reads "in use"
    assert it["/tmp/dpsim2"]["cat"] == "scratch" and not it["/tmp/dpsim2"]["live"]
    assert it["/tmp/qroot.img"]["live"]
    assert it["/var/tmp/spkselect_build"]["loc"] == wsl_inside.LOC_IN
    assert it["/root/.cache"]["cat"] == "scratch"
    # a name the app is not known to make again is not thrown in with them
    assert it["/var/tmp/mystery"]["loc"] == wsl_inside.LOC_KEEP
    # the small things in /tmp are one row (and the display's socket is not)
    assert it[wsl_inside.SMALL]["size"] == 1200 * 1024
    assert it[wsl_inside.SMALL]["name"].startswith("2 ")
    # the Linux and the emulator's root: shown, never offered
    for path in ("/usr", "/home/pad/spike2root", "/var"):
        assert it[path]["cat"] == "system" and not it[path]["loc"]
        assert it[path]["why"]
    assert "/home/pad/padslots/2/work" not in it


def test_a_linux_that_is_the_users_own_keeps_his_files():
    """No PAD-Runtime (or PAD_RUNTIME=0): /tmp there is his."""
    it = _items(wsl_inside.build(_data(own=False), known=KNOWN))
    for path in ("/tmp/dpsim2", "/root/.cache", "/var/tmp/mystery"):
        assert not it[path]["loc"] and it[path]["cat"] == "system", path
    assert wsl_inside.SMALL not in it
    # what the app made there is still his to remove
    assert it["/home/pad/padslots/2/runs"]["loc"] == wsl_inside.LOC_IN
    assert it["/var/tmp/pad_spooky/nv1/bj"]["loc"] == wsl_inside.LOC_KEEP


@pytest.mark.parametrize("path", [
    "/", "/usr", "/tmp", "/var/tmp", "/home/pad", "/home/pad/padslots",
    "/home/pad/padslots/2", "/home/pad/padslots/2/root",
    "/home/pad/padslots/2/work", "/home/pad/spike2root", "/var/tmp/pad_ap",
    "/var/tmp/pad-s3", "/tmp/.X11-unix", "/tmp/a/../../usr", "/tmp/a/b",
    "/tmp/x;rm -rf $HOME", "/tmp/it's", "/etc/passwd", "/root",
    "/var/tmp/pad_ap/lower", "/mnt/c/Users"])
def test_what_is_never_deleted(path):
    assert wsl_inside.deletable(path, True) is None


def test_delete_refuses_before_anything_is_removed(monkeypatch):
    ran = []
    monkeypatch.setattr(wsl_inside, "own", lambda: True)
    monkeypatch.setattr(wsl_disk, "_wsl_bash",
                        lambda cmd, **kw: ran.append(cmd) or "0")
    monkeypatch.setattr(
        wsl_disk, "_wsl_script",
        lambda s, **kw: ran.append(s) or "#busy\n/tmp/dpsim2/work\n")
    with pytest.raises(wsl_disk.WslDiskError, match="not something"):
        wsl_inside.delete(["/tmp/ok", "/usr"])
    assert not ran
    with pytest.raises(wsl_disk.WslDiskError, match="Still in use"):
        wsl_inside.delete(["/tmp/dpsim2", "/tmp/ok"])
    assert not any("rm -rf" in c for c in ran)
    # in a Linux that is the user's own, /tmp is not the app's to empty
    monkeypatch.setattr(wsl_inside, "own", lambda: False)
    with pytest.raises(wsl_disk.WslDiskError):
        wsl_inside.delete(["/tmp/ok"])


def test_delete_removes_what_was_asked_and_a_slots_work_folder(monkeypatch):
    ran = []
    monkeypatch.setattr(wsl_inside, "own", lambda: True)
    monkeypatch.setattr(wsl_disk, "_wsl_bash",
                        lambda cmd, **kw: ran.append(cmd) or "123\n")

    def script(s, **kw):
        ran.append(s)
        return "#busy\n" if s.startswith('echo "#busy"') else ""
    monkeypatch.setattr(wsl_disk, "_wsl_script", script)
    assert wsl_inside.delete(["/home/pad/padslots/2/upper"]) == 123
    rm = [c for c in ran if "rm -rf --one-file-system" in c]
    assert len(rm) == 1
    assert "'/home/pad/padslots/2/upper' '/home/pad/padslots/2/work'" in rm[0]


class _Box:
    def __init__(self, answer=False):
        self.asked, self.answer = [], answer

    def askyesno(self, title, text):
        self.asked.append((title, text))
        return self.answer

    def showinfo(self, *a):
        self.asked.append(a)

    showerror = showinfo


def test_the_tab_lists_it_and_removes_only_what_was_offered(
        tmp_path, monkeypatch):
    box = _Box()
    monkeypatch.setattr(shellx_disk, "_mb", lambda: box)
    with web_app(tmp_path) as w:
        d = _scan(w, inside=_data(), rig_entries=[dict(KNOWN[0])],
                  wsl_entries=[], vhdx={"path": r"C:\x.vhdx", "size": 50 * GB,
                                        "reclaimable": GB})
        rows = {r["id"]: r for r in d["inside"]}
        assert [r["name"] for r in d["inside"] if r["level"] == 0] == [
            "Emulators' unpacked games", "Working files",
            "Settings, high scores and saves", "Linux and the app's tools"]
        # saved data: no group tick, an item's own
        assert rows["C:keep"]["leaves"] == []
        saved = rows["I:keep:/var/tmp/pad_spooky/nv1/scooby"]
        assert saved["saved"] and saved["leaves"] == [
            ["keep", "/var/tmp/pad_spooky/nv1/scooby"]]
        # the Linux: listed, folded, nothing to tick
        assert rows["C:system"]["kept"] and rows["C:system"]["shut"]
        assert rows["I:x:/usr"]["kept"] and rows["I:x:/usr"]["leaves"] == []
        assert rows["I:in:/tmp/qroot.img"]["live"]
        assert "can be removed. Smallest it can be: about" in d["inside_sum"]
        assert d["can_shrink"]
        # a path the scan never offered is not deleted on the page's word
        assert w.call("shellx.disk_clean", [["in", "/usr"],
                                            ["keep", "/etc"]]) is False
        assert w.call("shellx.disk_clean",
                      [["in", "/tmp/qroot.img"]]) is False     # in use
        assert not [a for a in box.asked if a[0] == "Delete staging"]
        # saved data says so before it goes
        w.call("shellx.disk_clean", [saved["leaves"][0], ["in", "/tmp/dpsim2"]])
        title, text = box.asked[-1]
        assert "Saved data: 1 (7.00 GiB)" in text and "NOT made again" in text
        assert "Working files: 1 (8.00 GiB)" in text
        assert "saved settings and high scores are not touched" not in text


def test_shrink_to_smallest_removes_what_comes_back_then_compacts(
        tmp_path, monkeypatch):
    box = _Box(answer=True)
    monkeypatch.setattr(shellx_disk, "_mb", lambda: box)
    calls = []
    monkeypatch.setattr(wsl_disk, "delete",
                        lambda p: calls.append(("old", sorted(p))) or GB)
    monkeypatch.setattr(wsl_inside, "delete",
                        lambda p: calls.append(("new", sorted(p))) or GB)
    monkeypatch.setattr(wsl_disk, "reclaim",
                        lambda progress=None: calls.append(("reclaim",)) or 5 * GB)
    with web_app(tmp_path) as w:
        svc = w.window.service("shellx")
        _scan(w, inside=_data(), rig_entries=[dict(KNOWN[0])], wsl_entries=[],
              vhdx={"path": r"C:\x.vhdx", "size": 50 * GB, "reclaimable": GB})
        monkeypatch.setattr(svc, "disk_refresh", lambda: calls.append(("refresh",)))
        assert w.call("shellx.disk_shrink") is True
        title, text = box.asked[0]
        assert title == "Shrink to smallest"
        assert "Left alone, in use by a running game or job: 1." in text
        assert "Keeps your settings, high scores and saves" in text
        assert until(w, lambda: ("refresh",) in calls)
        assert calls[0] == ("old", ["/var/tmp/pad_spooky/cache/bj"])
        new = calls[1][1]
        assert calls[1][0] == "new" and "/tmp/dpsim2" in new
        assert wsl_inside.SMALL in new and "/root/.cache" in new
        # never saved data, the Linux, or what is in use
        assert not [p for p in new if "/nv1" in p or p.endswith("/upper")
                    or p.endswith("/override") or p == "/tmp/qroot.img"]
        assert calls[2] == ("reclaim",)
        assert "returned 5.00 GiB to Windows" in box.asked[-1][1]


def test_each_tile_says_what_can_be_had_back_in_its_place(tmp_path):
    """The tiles are the window's tabs, one per place.  David could not tie
    three tiles to three tabs named for jobs: "I want to free space back to
    Windows but I don't easily understand the relationships"."""
    with web_app(tmp_path) as w:
        d = _scan(w, inside=_data(), wsl_entries=[],
                  rig_entries=[dict(KNOWN[0])],
                  host_entries=[dict(KNOWN[1], location="host")],
                  wsl_usage={"used": 40 * GB, "total": 100 * GB,
                             "free": 60 * GB, "pct": 40},
                  host_usage={"used": 9 * GB, "total": 10 * GB, "free": GB,
                              "pct": 90, "drive": "C:"},
                  vhdx={"path": r"C:\x.vhdx", "size": 50 * GB,
                        "reclaimable": 10 * GB})
        linux, windows, cards = d["bars"]
        assert linux["extra"] == "10.00 GiB can go back to Windows"
        assert linux["good"]
        # the whole C: drive, not a space of the app's: free space leads
        assert windows["label"] == "Windows drive (C:)"
        assert windows["amount"] == "1.00 GiB free of 10.00 GiB"
        assert windows["extra"] == "1.00 GiB of app leftovers"
        assert not cards["extra"]
        # nothing to give back: the tile says what the Linux takes instead
        d = _scan(w, inside=_data(), wsl_entries=[], rig_entries=[],
                  wsl_usage={"used": 40 * GB, "total": 100 * GB,
                             "free": 60 * GB, "pct": 40},
                  vhdx={"path": r"C:\x.vhdx", "size": 50 * GB,
                        "reclaimable": 0})
        assert d["bars"][0]["extra"] == "50.00 GiB on Windows"
        assert not d["bars"][0]["good"]
