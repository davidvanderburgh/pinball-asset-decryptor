"""PAD-1724: another Linux running (David's Ubuntu, nearly always up) stopped
the automatic give-back outright - 152 looks in a row said only "Ubuntu is
running" - because it shut all of WSL down.  Now the app's own attached
disks are given back one at a time with ``wsl --unmount`` once every
running Linux has been looked inside, and only the app's own Linux disk
(held by WSL until WSL stops) waits.  Proven on WSL 2.6.1 with a scratch
disk: free 0.1 s after the unmount, compacted 1449 -> 18 MB, Ubuntu and
PAD-Runtime still running; a terminated distro's disk stayed held."""

import pytest

from pinball_decryptor.core import disk_giveback as g
from pinball_decryptor.core import space_keeper, wsl_disk

from tests.test_pad1458_disk_giveback import GB, SIZES, Rig, _disk  # noqa: F401
from tests.test_pad1458_disk_giveback import _env, _sizes  # noqa: F401


class Other(Rig):
    """A run with Ubuntu up beside the app's PAD-Runtime."""

    def __init__(self, tmp_path, other_lines=("SCAN_DONE",), held=(), **kw):
        kw.setdefault("running", ("PAD-Runtime", "Ubuntu"))
        super().__init__(tmp_path, **kw)
        self.other_lines = other_lines
        self.held = set(held)
        self.detached, self.looked_in = [], []

    def other_script(self, name, script):
        self.looked_in.append(name)
        if isinstance(self.other_lines, Exception):
            raise self.other_lines
        return "\n".join(self.other_lines)

    def kw(self):
        k = super().kw()
        k.update(detach=self.detached.append, other_script=self.other_script,
                 locked=lambda p: p in self.held)
        return k


def _three(tmp_path):
    rt = _disk(tmp_path, "PAD-Runtime", 125 * GB, "/")
    rt["distro"] = True
    cs = _disk(tmp_path, "card store", 330 * GB, "/mnt/wsl/cards")
    cs["kind"] = "cards"
    dd = _disk(tmp_path, "rigs' data disk", 87 * GB, "/mnt/wsl/paddata")
    dd["kind"] = "data"
    used = {"/": 110 * GB, "/mnt/wsl/cards": 264 * GB,
            "/mnt/wsl/paddata": 71 * GB}
    return rt, cs, dd, used


def test_ubuntu_up_gives_back_the_attached_disks_alone(tmp_path):
    rt, cs, dd, used = _three(tmp_path)
    rig = Other(tmp_path, used=used, shrink_to=10 * GB)
    rec = g.run(disk_list=[rt, cs, dd], **rig.kw())
    assert rig.compacted == [cs["vhdx"], dd["vhdx"]]
    # each let go alone; WSL was never shut down
    assert rig.detached == [cs["vhdx"], dd["vhdx"]] and rig.released == []
    assert rig.looked_in == ["Ubuntu"] and rig.trimmed == 1
    assert SIZES[rt["vhdx"]] == 125 * GB                # waits for WSL down
    assert rec["freed"] == (330 - 10 + 87 - 10) * GB
    assert space_keeper.load_state()["giveback"]["freed"] == rec["freed"]


def test_nobody_else_running_still_shuts_wsl_down_for_all(tmp_path):
    rt, cs, dd, used = _three(tmp_path)
    rig = Other(tmp_path, used=used, running=("PAD-Runtime",))
    g.run(disk_list=[rt, cs, dd], **rig.kw())
    assert rig.compacted == [rt["vhdx"], cs["vhdx"], dd["vhdx"]]
    assert rig.released == rig.compacted and rig.detached == []
    assert rig.looked_in == []


@pytest.mark.parametrize("lines", [
    ("BUSY bash (PAD_SLOT=1)", "SCAN_DONE"),           # a rig in Ubuntu
    ("BUSY Xvfb has a game disk open", "SCAN_DONE"),
    ("DF /mnt/wsl/cards 1",),                          # scan cut short
    wsl_disk.WslDiskError("wsl exited 1"),
])
def test_anything_in_the_other_linux_changes_nothing(tmp_path, lines):
    rt, cs, dd, used = _three(tmp_path)
    rig = Other(tmp_path, used=used, other_lines=lines)
    rec = g.run(disk_list=[rt, cs, dd], **rig.kw())
    assert rec.get("busy") and rec["busy"][0].startswith("Ubuntu: ")
    assert rig.compacted == [] and rig.detached == [] and rig.trimmed == 0
    assert "giveback_checked" not in space_keeper.load_state()


def test_only_the_apps_linux_disk_waits_without_a_look_inside(tmp_path):
    rt, _cs, _dd, used = _three(tmp_path)
    rig = Other(tmp_path, used=used)
    rec = g.run(disk_list=[rt], **rig.kw())
    assert rec == {"busy": ["Ubuntu is running"]}
    assert rig.looked_in == [] and rig.compacted == []


def test_windows_side_reasons_still_come_first(tmp_path):
    rt, cs, dd, used = _three(tmp_path)
    rig = Other(tmp_path, used=used, host=["rig leases in use (slot-1.lock)"])
    rec = g.run(disk_list=[rt, cs, dd], **rig.kw())
    assert rec["busy"] == ["rig leases in use (slot-1.lock)"]
    assert rig.looked_in == [] and rig.compacted == []


def test_an_old_linux_is_given_back_only_when_nothing_holds_it(tmp_path):
    old = _disk(tmp_path, "Ubuntu-20 (what the app left there)", 40 * GB,
                None)
    old["old"] = "Ubuntu-20"
    rig = Other(tmp_path, held={old["vhdx"]})
    assert g.run(disk_list=[old], **rig.kw())["busy"] == ["Ubuntu is running"]
    rig = Other(tmp_path)
    rec = g.run(disk_list=[old], force=True, **rig.kw())
    assert rig.compacted == [old["vhdx"]] and rec["freed"] == 39 * GB


def test_unmount_until_free():
    held = {"d": 3}
    calls = []

    def locked(p):
        return held[p] > 0

    def unmount(p):
        calls.append(p)

    def sleep(_):
        held["d"] -= 1
    wsl_disk._unmount_until_free("d", sleep=sleep, unmount=unmount,
                                 locked=locked)
    assert calls == ["d"] and held["d"] == 0
    # nothing holds it: left alone
    wsl_disk._unmount_until_free("d", unmount=unmount, locked=locked)
    assert calls == ["d"]
    # stays held: an error, never a compact of a disk in use
    t = iter(range(0, 1000, 10))
    with pytest.raises(wsl_disk.WslDiskError):
        wsl_disk._unmount_until_free("x", sleep=lambda _: None,
                                     clock=lambda: next(t),
                                     unmount=unmount, locked=lambda p: True)


def test_trim_goes_across_as_a_script_never_through_wsl_bash(
        tmp_path, monkeypatch):
    """Through _wsl_bash wsl.exe's own shell expanded the trim loop's "$m"
    to nothing: the give-back and Reclaim trimmed no disk at all."""
    sent = []

    def bash(cmd, timeout=120):
        if "$m" in cmd:
            raise AssertionError("a $-script through _wsl_bash: " + cmd)
        return ""

    def script(s, timeout=120):
        sent.append(s)
        return "SCAN_DONE" if "SCAN_DONE" in s else "/: 1 GiB trimmed"
    monkeypatch.setattr(wsl_disk, "_wsl_bash", bash)
    monkeypatch.setattr(wsl_disk, "_wsl_script", script)
    rt, cs, dd, used = _three(tmp_path)
    rig = Other(tmp_path, used=used, running=("PAD-Runtime",))
    k = rig.kw()
    k.pop("trim")
    g.run(disk_list=[rt, cs, dd], **k)
    assert any("fstrim" in s and "/mnt/wsl/cards" in s for s in sent)
    sent.clear()
    monkeypatch.setattr(wsl_disk, "_app_disks", lambda: [cs])
    monkeypatch.setattr(g, "mount_missing", lambda *a, **kw: {})
    wsl_disk._trim()
    assert any("fstrim" in s and "/mnt/wsl/cards" in s for s in sent)
