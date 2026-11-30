"""PAD-1708: the app's virtual disks give freed space back to Windows.

Disks are made with 1 MB blocks (a 32 MB-block disk is rebuilt once), every
app disk is mounted and trimmed before a compact, mounts use discard, and the
disk window lists each disk and warns when its drive runs low."""

import sys

import pytest

from pinball_decryptor.core import disk_giveback, vhdx_file

GB = 1000 ** 3
win = pytest.mark.skipif(sys.platform != "win32", reason="virtdisk is Windows")


# ---------------------------------------------------------------------------
# core/vhdx_file on real (tiny) VHDX files
# ---------------------------------------------------------------------------

@win
def test_create_makes_1mb_blocks(tmp_path):
    p = str(tmp_path / "new.vhdx")
    vhdx_file.create(p, 64)
    with vhdx_file.Vhdx(p) as v:
        assert v.block == vhdx_file.BLOCK == 1024 * 1024
        assert v.size == 64 * 1024 * 1024
        assert not v.dirty
        assert v.allocated() == 0
    assert not vhdx_file.needs_rebuild(p)
    assert vhdx_file.rebuild(p) is None          # already right


@win
def test_32mb_disk_is_rebuilt_in_place(tmp_path):
    p = str(tmp_path / "old.vhdx")
    vhdx_file._virtdisk_create(p, max_bytes=256 * 1024 * 1024,
                               block=32 * 1024 * 1024)
    assert vhdx_file.block_size(p) == 32 * 1024 * 1024
    assert vhdx_file.needs_rebuild(p)
    r = vhdx_file.rebuild(p, free_bytes=100 * GB)
    assert r is not None
    assert vhdx_file.block_size(p) == 1024 * 1024
    assert not vhdx_file.needs_rebuild(p)
    assert not (tmp_path / "old.vhdx.rebuild.vhdx").exists()


@win
def test_rebuild_needs_room_on_the_drive(tmp_path):
    p = str(tmp_path / "old.vhdx")
    vhdx_file._virtdisk_create(p, max_bytes=64 * 1024 * 1024,
                               block=32 * 1024 * 1024)
    assert vhdx_file.rebuild(p, free_bytes=vhdx_file.MARGIN - 1) is None
    assert vhdx_file.block_size(p) == 32 * 1024 * 1024


@win
def test_same_content_sees_a_changed_block(tmp_path, monkeypatch):
    a, b = str(tmp_path / "a.vhdx"), str(tmp_path / "b.vhdx")
    vhdx_file._virtdisk_create(a, max_bytes=64 * 1024 * 1024,
                               block=32 * 1024 * 1024)
    vhdx_file.create(b, 64)
    assert vhdx_file.same_content(a, b)
    real = vhdx_file.Vhdx.read_block

    def one_odd_byte(self, i):
        if self.path == b and i == 40:
            return b"\0" * (self.block - 1) + b"\1"
        return real(self, i)
    monkeypatch.setattr(vhdx_file.Vhdx, "read_block", one_odd_byte)
    assert not vhdx_file.same_content(a, b)


def test_not_a_vhdx_never_needs_rebuild(tmp_path):
    p = tmp_path / "x.vhdx"
    p.write_bytes(b"nope" * 100)
    assert not vhdx_file.needs_rebuild(str(p))
    assert not vhdx_file.needs_rebuild(str(tmp_path / "missing.vhdx"))


# ---------------------------------------------------------------------------
# core/disk_giveback: trim every app disk, rebuild once, warn when low
# ---------------------------------------------------------------------------

CARDS = {"name": "card store", "kind": "cards", "mount": "/mnt/wsl/cards",
         "vhdx": r"C:\x\pad-cards.vhdx"}
DATA = {"name": "rigs' data disk", "kind": "data", "mount": "/mnt/wsl/paddata",
        "vhdx": r"D:\x\pad-data.vhdx"}
DISTRO = {"name": "PAD-Runtime", "distro": True, "vhdx": r"C:\x\ext4.vhdx"}


def test_trim_script_trims_each_mounted_disk():
    s = disk_giveback.trim_script(["/", "/mnt/wsl/cards"])
    assert "fstrim -v" in s
    assert "'/mnt/wsl/cards'" in s and "'/'" in s
    assert 'mountpoint -q "$m"' in s            # only what is mounted


def test_unmounted_app_disks_are_mounted_and_measured():
    attached, scripts = [], []

    def wsl_script(s):
        scripts.append(s)
        return "/mnt/wsl/paddata 1000\n"
    used = disk_giveback.mount_missing(
        [CARDS, DATA, DISTRO], {"/mnt/wsl/cards": 5}, wsl_script,
        attach_fn=attached.append, say=lambda m: None)
    assert attached == [DATA]                   # the card store was mounted
    assert used["/mnt/wsl/cards"] == 5
    assert len(scripts) == 1 and "/mnt/wsl/paddata" in scripts[0]


def test_rebuild_releases_rebuilds_mounts_and_trims(monkeypatch):
    monkeypatch.setattr(vhdx_file, "needs_rebuild", lambda p: True)
    calls = []
    r = disk_giveback.rebuild_small_blocks(
        CARDS, lambda p: calls.append(("release", p)),
        lambda s: calls.append(("trim", s)) or "trimmed 9 GiB",
        attach_fn=lambda d: calls.append(("attach", d["name"])),
        rebuild=lambda p, progress=None: calls.append(("rebuild", p))
        or (300, 250), say=lambda m: None)
    assert r == (300, 250)
    assert [c[0] for c in calls] == ["release", "rebuild", "attach", "trim"]
    assert "/mnt/wsl/cards" in calls[3][1]


def test_rebuild_skips_distros_and_right_disks(monkeypatch):
    monkeypatch.setattr(vhdx_file, "needs_rebuild", lambda p: True)
    never = lambda *a, **k: pytest.fail("touched")     # noqa: E731
    assert disk_giveback.rebuild_small_blocks(DISTRO, never, never,
                                              rebuild=never) is None
    monkeypatch.setattr(vhdx_file, "needs_rebuild", lambda p: False)
    assert disk_giveback.rebuild_small_blocks(CARDS, never, never,
                                              rebuild=never) is None


def test_rebuild_failure_leaves_the_disk_to_compact(monkeypatch):
    monkeypatch.setattr(vhdx_file, "needs_rebuild", lambda p: True)

    def boom(p, progress=None):
        raise vhdx_file.VhdxError("copy differs")
    said = []
    assert disk_giveback.rebuild_small_blocks(
        CARDS, lambda p: None, lambda s: "", attach_fn=lambda d: None,
        rebuild=boom, say=said.append) is None
    assert any("not rebuilt" in m for m in said)


def test_low_drives_once_per_drive():
    free = {r"C:\x": 3 * GB, r"D:\x": 500 * GB}
    got = disk_giveback.low_drives([CARDS, DISTRO, DATA],
                                   free=lambda p: free[p])
    assert got == [("C:", 3 * GB)]
    assert disk_giveback.low_drives([DATA], free=lambda p: free[p]) == []


# ---------------------------------------------------------------------------
# the disk window: every disk, the low-drive line, badge and one toast
# ---------------------------------------------------------------------------

def _mixin():
    from pinball_decryptor.webui.shellx_disk import DiskMixin

    class F(DiskMixin):
        def __init__(self):
            self.toasts, self.state = [], {}
            self._disk_init()

        def set(self, **kw):
            self.state.update(kw)

        def toast(self, text, level="info"):
            self.toasts.append((text, level))

        def publish_settings_items(self):
            pass
    return F()


def test_reclaim_text_lists_every_disk_and_the_low_drive():
    f = _mixin()
    f._disk = {"wsl_ok": True, "vhdx": {"path": r"C:\x\ext4.vhdx"},
               "low": [("C:", 3 * GB)],
               "disks": [
                   {"kind": "distro", "name": "PAD-Runtime", "drive": "C:",
                    "size": 140 * GB, "used": 120 * GB, "back": 20 * GB},
                   {"kind": "cards", "name": "card store", "drive": "C:",
                    "size": 354 * GB, "used": 246 * GB, "back": 108 * GB},
                   {"kind": "data", "name": "rigs' data disk", "drive": "C:",
                    "size": 94 * GB, "used": None, "back": None}]}
    t = f._reclaim_text()
    lines = t.splitlines()
    assert lines[0].startswith("⚠ C: has only")
    assert any(l.startswith("The app's Linux (PAD-Runtime)") and
               "could come back" in l for l in lines)
    assert any(l.startswith("Spike 2 card store") for l in lines)
    assert any(l.startswith("Emulator work disk") and "in use" not in l
               for l in lines)


def test_low_drive_badge_and_one_toast_a_session():
    f = _mixin()
    f.apply_disk_badge(0, 0, [("C:", 3 * GB)])
    assert f.disk_badge_suffix.startswith("⚠ C:") and "free" in \
        f.disk_badge_suffix
    assert len(f.toasts) == 1 and f.toasts[0][1] == "warning"
    assert not f.toasts[0][0].startswith("⚠")  # the toast has its own icon
    f.apply_disk_badge(0, 0, [("C:", 2 * GB)])
    assert len(f.toasts) == 1
    f.apply_disk_badge(2, 5 * GB, [])
    assert "free" not in f.disk_badge_suffix
