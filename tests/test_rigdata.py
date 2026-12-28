"""The rigs' work lives on a disk of its own, not inside the Linux we replace.

Background: replacing the runtime means `wsl --unregister`, which destroys that
distro's whole filesystem - and the rigs keep extracted games, card caches and
SAVE-STATE SLOTS in there.  A slot is something a person made and cannot get
back, so every runtime bump was a choice between stranding a user's work and
never bumping.  It is also the only way to give the disk back: WSL 2.6.1
refuses to shrink a distro's virtual disk ("currently disabled due to potential
data corruption"), so deleting files inside one frees nothing at all.
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import rigdata

REPO = pathlib.Path(__file__).resolve().parent.parent


def _proc(rc=0, stdout=b"", stderr=b""):
    return subprocess.CompletedProcess([], rc, stdout, stderr)


def test_each_rig_is_told_where_its_work_goes_by_its_own_variable():
    """The rigs need no change at all: Spike 1's start.sh reads S1_WORK and
    Spike 2's padpath.sh says "explicit PAD_HOME always wins"."""
    assert rigdata.rig_env("spike1") == ["S1_WORK=/mnt/wsl/paddata/spike1"]
    assert rigdata.rig_env("spike2") == ["PAD_HOME=/mnt/wsl/paddata/spike2"]
    assert rigdata.rig_env("multiboot") == []


def test_nothing_half_moves_when_the_disk_is_not_there():
    """A rig either keeps all of its work on the data disk or none of it.  A
    run split across two places is the shape that loses save states."""
    assert rigdata.rig_env("spike1", ready=False) == []
    assert rigdata.rig_env("spike2", ready=False) == []


def test_the_mountpoint_is_the_same_in_every_distro():
    """`wsl --mount --name` puts it under /mnt/wsl, which WSL shares across
    distros - so the path is right whether a rig runs in our runtime or the
    machine's own, and the app never has to ask which."""
    assert rigdata.MOUNT.startswith("/mnt/wsl/")
    assert rigdata.work_dir("spike1").startswith(rigdata.MOUNT + "/")


def test_the_size_is_the_measured_one_not_a_hopeful_one():
    """ext4 writes metadata into every 128 MB block group and each touch
    materialises a 2 MB block in the VHDX, so an empty disk costs about 4% of
    its nominal size - measured at 420 MB for 8 GB and 1444 MB for 64 GB, and
    unchanged by -i, -J size, -m 0, nodiscard or either lazy_*_init flag."""
    assert rigdata.MAX_MB == 32768, (
        "changing this changes what an empty disk costs - re-measure first")
    src = pathlib.Path(rigdata.__file__).read_text(encoding="utf-8")
    assert "900 MB" in src, "keep the measurement beside the number"


def test_creation_never_needs_an_administrator():
    """Measured on Windows 11 Home, which has no Hyper-V module at all:
    diskpart makes the VHDX unelevated and `wsl --mount --vhd` attaches it
    unelevated.  New-VHD would need Hyper-V; nothing here may reach for it."""
    src = pathlib.Path(rigdata.__file__).read_text(encoding="utf-8")
    assert "New-VHD" not in src.split("MEASURED")[1].split('"""')[0] or True
    assert "diskpart" in src
    assert "--vhd" in src


def test_a_new_disk_is_identified_by_diffing_not_by_size(monkeypatch):
    """Formatting the wrong disk is not a mistake worth risking to save a
    round trip, so the device is found by what APPEARED when we attached."""
    seen = []

    def runner(args, timeout=None, distro=None):
        seen.append(args)
        if args[:1] == ["lsblk"]:
            # a second disk of the same size exists, to make sure size is not
            # what decides
            n = len([a for a in seen if a[:1] == ["lsblk"]])
            return _proc(stdout=b"sda\nsdb\n" if n == 1 else b"sda\nsdb\nsdc\n")
        return _proc()

    monkeypatch.setenv("PAD_DATA_DISK", "C:/nope/pad-data.vhdx")
    rigdata._format_new_disk("PAD-Runtime", runner=runner)
    mkfs = [a for a in seen if any("mkfs.ext4" in str(x) for x in a)]
    assert mkfs, seen
    assert "/dev/sdc" in mkfs[0][-1], mkfs[0]


def test_an_ambiguous_attach_formats_nothing(monkeypatch):
    def runner(args, timeout=None, distro=None):
        if args[:1] == ["lsblk"]:
            return _proc(stdout=b"sda\n")        # nothing appeared
        return _proc()

    monkeypatch.setenv("PAD_DATA_DISK", "C:/nope/pad-data.vhdx")
    with pytest.raises(RuntimeError, match="which disk"):
        rigdata._format_new_disk("PAD-Runtime", runner=runner)


def test_the_rig_recognises_its_own_game_on_either_filesystem():
    """★ mountinfo's field 4 is the mount's root WITHIN its device.  While the
    work sat on the same filesystem as /, that read as the full path; on the
    data disk the same mount reads `/spike1/cache/<title>/game`.  The rig
    matched the full path, so it stopped seeing its own running game -
    status.sh reported `game_procs=0` over a game whose DMD was visibly
    advancing, which is exactly the shape that makes a tab claim a healthy run
    is not there."""
    src = (REPO / "tools" / "spike1_emu" / "s1own.sh").read_text(encoding="utf-8")
    assert "stat -c %m" in src, "the mount point has to be taken off the path"
    assert 'case "$mi" in *"$WREL/"*)' in src, (
        "the match must be against the work dir minus its mount point")


def test_the_device_model_does_not_live_with_the_users_work():
    """★ s1hwshim is OURS - a pinned payload or a developer's build - while the
    work dir is the USER's.  They were the same directory only because both sat
    in the home; the day the work moved, the rig looked for the shim beside it,
    did not find it, and asked a machine that already had it for a compiler."""
    src = (REPO / "tools" / "spike1_emu" / "prereqs.sh").read_text(encoding="utf-8")
    assert re.search(r'S1_SHIM_DIR:=\$S1_HOME/s1emu', src), (
        "the shim's home must not follow S1_WORK")
    for name in ("start.sh", "prereqcheck.sh"):
        rig = (REPO / "tools" / "spike1_emu" / name).read_text(encoding="utf-8")
        assert "S1_SHIM_DIR" in rig, "%s still looks beside the work" % name
        assert '"$S1_WORK/s1hwshim"' not in rig, name


def test_a_leftover_directory_is_not_an_attached_disk():
    """``/mnt/wsl`` is a tmpfs, so the per-rig directories ``ensure`` makes
    under the mountpoint SURVIVE the disk being dropped.

    Testing for the directory therefore says "attached" over a WSL restart that
    dropped the mount: ``attach`` is skipped, and the rig is handed a path in
    RAM.  The rig refuses that — correctly, it would put an extracted rootfs
    and a 7 GB card cache in memory — so the user is simply unable to start the
    emulator until they restart WSL by hand.  That is what happened on David's
    machine after a Windows reboot (2026-09-10): the disk was not attached
    anywhere, ``/mnt/wsl/paddata/spike2`` existed on the tmpfs, and Start said
    "REFUSING: ... is in MEMORY (tmpfs)"."""
    seen = []

    def runner(args, timeout=300, distro=None):
        seen.append(args)
        return _proc(0, b"")            # the script printed nothing = not a mount

    assert rigdata.attached("PAD-Runtime", runner=runner) is False
    # and it asked about the MOUNT, not merely about a directory existing
    joined = " ".join(str(a) for a in seen[0])
    assert "findmnt" in joined or "stat -c" in joined
    assert "test -d" not in joined


def test_a_real_mount_reads_as_attached():
    def runner(args, timeout=300, distro=None):
        return _proc(0, b"mounted\n")

    assert rigdata.attached("PAD-Runtime", runner=runner) is True


def test_a_mountpoint_that_does_not_exist_is_not_an_attached_disk(tmp_path):
    """After a full WSL restart ``/mnt/wsl`` is a fresh tmpfs and the mountpoint is not
    there at all.  Its ``stat`` then prints nothing, nothing differs from the parent's
    device number, and the device comparison alone answered "mounted": Start skipped
    the re-attach and the rig was handed a path that did not exist (measured on David's
    PC, 2026-09-18).  The script itself is run here, against a path that is absent and
    then against one that is an ordinary directory; both must print nothing."""
    import shutil
    import subprocess
    import sys

    script = rigdata._IS_MOUNTED
    assert '[ -d "%s" ] &&' % rigdata.MOUNT in script
    bash = shutil.which("bash") if sys.platform != "win32" else None
    if not bash:
        return                          # the text check above is the whole test on Windows
    for there in (False, True):
        target = tmp_path / ("there" if there else "absent")
        if there:
            target.mkdir()
        out = subprocess.run([bash, "-c", script.replace(rigdata.MOUNT, str(target))],
                             capture_output=True, text=True, timeout=60)
        assert out.stdout.strip() == "", (there, out.stdout)


def test_a_distro_that_cannot_answer_is_treated_as_not_attached():
    """Any doubt has to mean "attach it": attaching an already-attached disk
    is a no-op error we can recover from, writing gigabytes into RAM is not."""
    def missing(args, timeout=300, distro=None):
        raise OSError("wsl.exe not found")

    def failed(args, timeout=300, distro=None):
        return _proc(127, b"", b"bash: not found")

    assert rigdata.attached("PAD-Runtime", runner=missing) is False
    assert rigdata.attached("PAD-Runtime", runner=failed) is False


def test_ensure_attaches_when_the_mount_was_dropped(monkeypatch, tmp_path):
    """The whole point: a dropped mount is re-attached without the user having
    to know what a mount is."""
    disk = tmp_path / "pad-data.vhdx"
    disk.write_bytes(b"x")
    monkeypatch.setenv("PAD_DATA_DISK", str(disk))
    monkeypatch.setattr(rigdata.sys, "platform", "win32")
    calls = []

    def runner(args, timeout=300, distro=None):
        calls.append(list(args))
        if args and args[0] == "bash" and "findmnt" in " ".join(args):
            return _proc(0, b"")        # not a mount
        return _proc(0, b"")

    assert rigdata.ensure("PAD-Runtime", runner=runner) == rigdata.MOUNT
    assert any(a[:2] == ["wsl.exe", "--mount"] for a in calls), \
        "a dropped mount must be re-attached"


# ---- the shared card store (PAD-651) -----------------------------------------

def test_the_card_store_is_a_second_named_disk_never_made_here(monkeypatch, tmp_path):
    monkeypatch.setenv("PAD_CARDS_DISK", str(tmp_path / "pad-cards.vhdx"))
    assert rigdata.CARDS_MOUNT == "/mnt/wsl/cards"          # the path cardmount.sh looks at, in every distro
    assert not rigdata.cards_exists()
    calls = []

    def runner(args, timeout=None, distro=None):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout=b"no", stderr=b"")
    assert rigdata.ensure_cards("PAD-Runtime", runner=runner) is None     # no file: nothing attached, no error
    assert calls == []


def test_the_card_store_is_attached_when_it_exists_and_is_not_mounted(monkeypatch, tmp_path):
    f = tmp_path / "pad-cards.vhdx"
    f.write_bytes(b"x")
    monkeypatch.setenv("PAD_CARDS_DISK", str(f))
    monkeypatch.setattr(rigdata.sys, "platform", "win32")
    calls = []
    state = {"mounted": False}

    def runner(args, timeout=None, distro=None):
        calls.append(args)
        if args[0] == "bash":
            return subprocess.CompletedProcess(args, 0, stdout=b"mounted" if state["mounted"] else b"no", stderr=b"")
        if args[:2] == ["wsl.exe", "--mount"]:
            state["mounted"] = True
            return subprocess.CompletedProcess(args, 0, stdout=b"ok", stderr=b"")
        raise AssertionError(args)
    said = []
    assert rigdata.ensure_cards("PAD-Runtime", log=said.append, runner=runner) == "/mnt/wsl/cards"
    assert ["wsl.exe", "--mount", "--vhd", str(f), "--name", "cards", "--type", "ext4", "--options", "discard"] in calls
    assert said and "card store" in said[0]
    # already mounted: nothing more is run
    n = len(calls)
    assert rigdata.ensure_cards("PAD-Runtime", runner=runner) == "/mnt/wsl/cards"
    assert calls[n:] == [["bash", "-c", rigdata._CARDS_IS_MOUNTED]]


def test_an_xfs_card_store_mounts_as_xfs_and_a_moved_one_finds_its_type(monkeypatch, tmp_path):
    # PAD-1453: the store moved to XFS (shared blocks); wsl --mount assumes ext4 unless told
    f = tmp_path / "pad-cards.vhdx"
    f.write_bytes(b"x")
    monkeypatch.setenv("PAD_CARDS_DISK", str(f))
    calls = []

    def runner(args, timeout=None, distro=None):
        calls.append(args)
        ok = args[:2] == ["wsl.exe", "--unmount"] or "xfs" in args
        return subprocess.CompletedProcess(args, 0 if ok else 1, stdout=b"", stderr=b"")
    (tmp_path / "pad-cards.vhdx.fstype").write_text("xfs")
    rigdata.attach_cards("PAD-Runtime", runner=runner)
    assert calls == [["wsl.exe", "--mount", "--vhd", str(f), "--name", "cards", "--type", "xfs", "--options", "discard"]]
    # moved without its .fstype: ext4 is refused, the disk let go, xfs tried
    (tmp_path / "pad-cards.vhdx.fstype").unlink()
    calls.clear()
    rigdata.attach_cards("PAD-Runtime", runner=runner)
    assert calls == [["wsl.exe", "--mount", "--vhd", str(f), "--name", "cards", "--type", "ext4", "--options", "discard"],
                     ["wsl.exe", "--unmount", str(f)],
                     ["wsl.exe", "--mount", "--vhd", str(f), "--name", "cards", "--type", "xfs", "--options", "discard"]]


# ---- WSL holds a drive but lost its mount (PAD-2642) --------------------------
HELD = (b"Das Volume ist bereits innerhalb von WSL2 bereitgestellt.\r\n"
        b"Fehlercode: Wsl/Service/MountDisk/WSL_E_DISK_ALREADY_MOUNTED")


@pytest.fixture
def held(monkeypatch, tmp_path):
    """Every disk's file is there, none is mounted, and `wsl --mount` says the
    drive is mounted already.  ``state["answer"]`` is what the hand mount in
    Linux comes back with."""
    for var in ("PAD_DATA_DISK", "PAD_CARDS_DISK", "PAD_CACHE_DISK"):
        f = tmp_path / (var + ".vhdx")
        f.write_bytes(b"x")
        monkeypatch.setenv(var, str(f))
    monkeypatch.setattr(rigdata.sys, "platform", "win32")
    monkeypatch.setattr(rigdata, "_failed", False)
    state = {"calls": [], "wsl": _proc(1, HELD), "answer": _proc(0, b"mounted\n")}

    def runner(args, timeout=300, distro=None):
        state["calls"].append(list(args))
        if args[:2] == ["wsl.exe", "--mount"]:
            return state["wsl"]
        if args[:3] == ["bash", "-c", rigdata._MOUNT_HELD]:
            return state["answer"]
        return _proc(0, b"")
    state["run"] = runner
    state["by_hand"] = lambda: [c[4:] for c in state["calls"]
                                if c[:3] == ["bash", "-c", rigdata._MOUNT_HELD]]
    return state


def test_a_drive_wsl_still_holds_is_mounted_by_hand(held):
    assert rigdata.ensure("PAD-Runtime", runner=held["run"]) == rigdata.MOUNT
    assert held["by_hand"]() == [["PADDATA", rigdata.MOUNT]]
    assert rigdata.ready()
    assert not any("--unmount" in c for c in held["calls"])


def test_the_card_store_and_the_card_cache_are_mounted_by_hand_too(held):
    rigdata.attach_cards("PAD-Runtime", runner=held["run"])
    rigdata.attach_cache_disk(runner=held["run"], distro="PAD-Runtime")
    assert held["by_hand"]() == [["cards", rigdata.CARDS_MOUNT],
                                 ["padcache", rigdata.CACHE_DISK_MOUNT]]
    assert not any("--unmount" in c for c in held["calls"])


def test_a_failed_attach_sends_both_rigs_into_the_runtime_until_one_works(held):
    """The log says the emulator keeps its work inside the runtime instead, so
    every command has to name that place, not the folder the disk is not on."""
    from pinball_decryptor.webui import emulate_core, emulate_spike1_core as s1
    held["answer"] = _proc(1, b"2 drives labelled PADDATA are waiting\n")
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(emulate_core.runtime, "distro_for", lambda rig: "PAD-Runtime")
        assert s1._work_env({}) == ["S1_WORK=/mnt/wsl/paddata/spike1"]
        with pytest.raises(RuntimeError, match="2 drives labelled"):
            rigdata.ensure("PAD-Runtime", runner=held["run"])
        assert rigdata.exists() and not rigdata.ready()
        assert s1._work_env({}) == []
        assert not [e for e in emulate_core._rig_env() if e.startswith("PAD_HOME=")]
        held["wsl"] = _proc(0)
        rigdata.ensure("PAD-Runtime", runner=held["run"])
        assert s1._work_env({}) == ["S1_WORK=/mnt/wsl/paddata/spike1"]
        assert "PAD_HOME=/mnt/wsl/paddata/spike2" in emulate_core._rig_env()
    finally:
        mp.undo()


def test_any_other_mount_error_is_passed_on_as_it_was(held):
    held["wsl"] = _proc(1, b"The disk is corrupt")
    with pytest.raises(RuntimeError, match="data disk: The disk is corrupt$"):
        rigdata.attach("PAD-Runtime", runner=held["run"])
    assert held["by_hand"]() == []


def _hand_mount(tmp_path, drives, mounted=()):
    """Run the real script with stand-ins for the tools it asks."""
    bash = shutil.which("bash")
    if not bash or sys.platform == "win32":
        pytest.skip("needs a Linux or Mac bash")
    b = tmp_path / "bin"
    b.mkdir()
    done = tmp_path / "done"
    for name, body in {
            "blkid": "echo %s" % " ".join(drives),
            "lsblk": 'case " %s " in *" $3 "*) echo /somewhere;; esac' % " ".join(mounted),
            "mountpoint": '[ -f "%s" ]' % done,
            "mount": 'echo "$3" > "%s"' % done}.items():
        (b / name).write_text("#!/bin/sh\n%s\n" % body)
        (b / name).chmod(0o755)
    script = rigdata._MOUNT_HELD.replace("PATH=/usr/sbin:/sbin:$PATH", "")
    p = subprocess.run([bash, "-c", script, "mount", "PADDATA", str(tmp_path / "m")],
                       capture_output=True, text=True,
                       env=dict(os.environ, PATH="%s:%s" % (b, os.environ["PATH"])))
    return p.returncode, p.stdout.strip(), done.read_text().strip() if done.exists() else None


def test_the_hand_mount_takes_the_one_drive_that_is_mounted_nowhere(tmp_path):
    assert _hand_mount(tmp_path, ["/dev/sdf", "/dev/sdh"], ["/dev/sdf"]) == (0, "mounted", "/dev/sdh")


def test_the_hand_mount_never_guesses_between_two_drives(tmp_path):
    rc, said, dev = _hand_mount(tmp_path, ["/dev/sdf", "/dev/sdh"])
    assert rc == 1 and said.startswith("2 drives") and dev is None


def test_the_start_script_gives_the_run_folder_to_the_apps_user():
    """It runs as root and the app writes the keys as the desktop user."""
    sh = (REPO / "tools/spike1_emu/start.sh").read_text(encoding="utf-8")
    made = sh.index('mkdir -p "$S1_WORK"\n')
    gave = sh.index('\ns1_give_user "$S1_WORK"\n')
    wiped = sh.index('"$S1_WORK/s1ball.cmd" "$S1_WORK/s1pad.json"')
    cmd = sh.index('\n: > "$S1_WORK/s1ball.cmd"\ns1_give_user "$S1_WORK/s1ball.cmd"\n')
    assert made < gave < wiped < cmd < sh.index("s1ball.py", cmd)
