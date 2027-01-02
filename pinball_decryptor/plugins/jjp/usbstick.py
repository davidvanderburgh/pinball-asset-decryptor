"""Prepare a JJP USB install stick — format FAT32/MBR + copy the ISO's files.

A JJP machine BOOTS the install stick: the ISO is Clonezilla live, with
syslinux for legacy BIOS and EFI/boot for UEFI, and its boot config runs JJP's
installer.  A raw-imaged (Etcher/dd) stick is not what JJP ships for - the
machine shows "Failed to mount USB stick" and boots the old game (a tester's
Sonic report, 2026-07-29).  JJP's own procedure is Rufus in ISO Image mode on
Windows (a FAT32 copy of the ISO's files plus syslinux boot code), or "format
MS-DOS(FAT) + copy the ISO's files" on macOS.  A copy WITHOUT the boot code
starts only on a UEFI boot: the GNR multi-boot stick stopped on "Reboot and
Select proper Boot device" on a machine that boots USB in legacy mode (item 119,
2026-09-13).  This pipeline is that procedure in-app:

  1. Check    — sanity: real device (or test dir), ISO present, rough fit.
  2. Format   — one FAT32 primary partition in an MBR table, label JJPUSB
                (the label JJP's own Mac instructions use).  On Windows the
                boot code goes on in the same administrator step, before
                anything is copied: it used to be a second prompt after the
                copy, which nobody was there to answer, and Windows closes
                an unanswered prompt after two minutes (PAD-2694).
  3. Copy     — copy every file of the ISO (mounted read-only) to the stick,
                the boot files first so the firmware's reads (loader,
                kernel, initrd) sit at the start of the volume, not behind
                13 GB of image pieces (item 121).
  4. Verify   — re-walk the stick: every source file present, same size.
  5. Eject    — flush + OS-eject so it's safe to pull immediately.

A stick this app prepared before (PAD-2457) is not formatted again: a list on
it (:data:`MANIFEST`) says what each file was copied from, and only the files
that changed are copied (``UsbStickPreparePipeline._kept_files``).

Per-OS mechanics:
  * Windows — PowerShell storage cmdlets (Clear-Disk/New-Partition/
    Format-Volume) for the format; ``Mount-DiskImage`` for the ISO.  The
    cmdlets see a stale view of the disk right after Clear-Disk — New-
    Partition then fails with "Not enough available capacity" even though
    the disk is empty (a tester's Sonic stick, 2026-07-29) — so the script
    re-syncs with Update-Disk and retries the partition/format steps.
    That stale view can also wedge outright — the provider keeps serving
    it no matter how often Update-Disk asks (the same stick, later that
    day: all six retries failed identically) — so when the cmdlet script
    fails the format is redone through diskpart, which talks to the disk
    via the Virtual Disk Service and does not share the Storage-WMI
    provider's cache.
    Windows refuses to *create* FAT32 volumes above 32 GiB, so the
    partition is capped there (plenty: the stick only ever holds this one
    installer) and an ISO whose contents won't fit is refused with a
    pointer at Rufus' large-FAT32 mode.  Formatting needs Administrator;
    the app starts unelevated (PAD-1563), so formatting gets a one-shot
    UAC prompt (``Start-Process -Verb RunAs``).
  * macOS   — ``diskutil eraseDisk MS-DOS JJPUSB MBR`` (no root needed for
    external media) and ``hdiutil attach`` for the ISO.  eraseDisk only asks
    for the unmount, and macOS's own loginwindow can refuse it on a stick
    just plugged in (PAD-2840), so a refusal is followed by a forced unmount
    and another try.
  * Linux   — ``pkexec`` runs parted + mkfs.vfat (root needed for block
    devices); ``udisksctl`` provides the unprivileged loop-mount of the ISO
    and the stick mount/power-off.

Testability: a *directory* ``device_path`` is treated as an already-mounted
stick (Format and Eject become no-ops) and a *directory* ``iso_path`` as
already-mounted ISO contents — the whole Check/Copy/Verify core then runs on
plain folders with no privileges, devices or images involved.
"""

import contextlib
import errno
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

from ...core.admin import PS_UTF8, UAC_DECLINED_MARK, is_admin, ps_runas
from ...core.card_map import CardMap
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.rawdevice import (_card_error_detail, is_device_path,
                               macos_force_unmount, system_disk_refusal)

# FAT volume label — matches the name JJP's own Mac instructions pick.
STICK_LABEL = "JJPUSB"

# Windows cannot CREATE FAT32 volumes above 32 GiB (reading them is fine).
_WIN_FAT32_MAX = 32 * 1024 ** 3
# Leave headroom for FAT tables / cluster slack when checking the cap.
_WIN_FAT32_USABLE = int(_WIN_FAT32_MAX * 0.98)

_COPY_CHUNK = 4 * 1024 * 1024


def _stick_words(n):
    from ...core.drives import stick_words
    return stick_words(n)

PHASES = ("Check stick", "Format stick", "Copy installer files",
           "Verify", "Eject")


def _creationflags():
    # Hide transient console windows for subprocess calls on Windows.
    return subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _run_cmd(args, timeout=120, encoding=None):
    """Run *args*, return (returncode, combined output)."""
    proc = subprocess.run(
        args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding=encoding, errors="replace", timeout=timeout,
        creationflags=_creationflags())
    return proc.returncode, (proc.stdout or "").strip()


def _ps(script, timeout=180):
    """Run a PowerShell script in-process (no elevation)."""
    return _run_cmd(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         PS_UTF8 + script],
        timeout=timeout, encoding="utf-8")


def _ps_quote(text):
    """*text* for inside a single-quoted PowerShell string (Guns N' Roses)."""
    return text.replace("'", "''")


def _ps_elevated(script, timeout=300):
    """Run a PowerShell script through a one-shot UAC prompt.

    The elevated child appends its output to a temp file (stdout of an
    elevated process is invisible to us); we poll for the file.  Returns
    (returncode, output) like :func:`_ps` — returncode 1 with the last
    output when the child never produced a result (a crash), or
    ``_UAC_DECLINED`` when the prompt was not approved.
    """
    # THE CHILD'S RESULT MUST BE READABLE BY THIS (unelevated) PROCESS.  A
    # plain mkdtemp is owner-only, and a file the ELEVATED child creates in
    # it is owned by Administrators - so an unelevated source run formatted
    # the stick and then died on PermissionError reading result.txt (item
    # 119, 2026-09-13).  The Stern flash helper paid for this first; its
    # _ipc_dir grants the user an inheritable ACE before the child exists.
    from ...core.elevated_flash import _ipc_dir
    ipc = _ipc_dir("pad_jjp_usb_")
    result_path = os.path.join(ipc, "result.txt")
    script_path = os.path.join(ipc, "job.ps1")
    # The elevated child's stdout is invisible to us, so the wrapper pipes
    # the script's own output lines into the result file alongside the
    # RC=0/RC=1 marker the parent looks for.
    to_result = ("Out-File -Append -Encoding utf8 '%s'\n"
                 % _ps_quote(result_path))
    wrapped = (
        "$ErrorActionPreference = 'Stop'\n"
        "try {\n"
        "  & {\n" + script + "\n"
        "  } | " + to_result
        + "  'RC=0' | " + to_result
        + "} catch {\n"
        "  $_ | Out-String | " + to_result
        + "  'RC=1' | " + to_result
        + "}\n")
    # with a BOM: PowerShell 5.1 reads a script without one in the ANSI code
    # page, and a user folder with an umlaut in it would come out wrong
    with open(script_path, "w", encoding="utf-8-sig") as f:
        f.write(wrapped)
    try:
        rc, out = _ps(ps_runas(
            "Start-Process -FilePath powershell -Verb RunAs -Wait "
            "-WindowStyle Hidden -ArgumentList "
            "'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',"
            "'-File','%s'" % _ps_quote(script_path)), timeout=timeout)
        if rc != 0:
            return 1, (_UAC_DECLINED if UAC_DECLINED_MARK in (out or "")
                       else out or _UAC_DECLINED)
        deadline = time.time() + 10
        while not os.path.isfile(result_path) and time.time() < deadline:
            time.sleep(0.2)
        if not os.path.isfile(result_path):
            return 1, "The elevated helper produced no result."
        try:
            with open(result_path, "r", encoding="utf-8-sig",
                      errors="replace") as f:
                body = f.read()
        except OSError as exc:
            # The step may well have run: say that, rather than crash the
            # pipeline with a traceback the person cannot act on.
            return 1, ("The elevated helper finished, but its result could "
                       "not be read (%s), so whether this step worked is "
                       "unknown." % exc)
        rc = 0 if re.search(r"^RC=0\s*$", body, re.M) else 1
        body = re.sub(r"^RC=[01]\s*$", "", body, flags=re.M).strip()
        return rc, body
    finally:
        shutil.rmtree(ipc, ignore_errors=True)


def _ps_admin(script, timeout=300, log=None, why="Formatting the stick"):
    """Run a PowerShell script with admin rights — in-process when the app
    is already elevated, else via one UAC prompt."""
    if is_admin():
        return _ps(script, timeout=timeout)
    if log is not None:
        log("%s needs administrator access — approve the "
            "prompt to continue (the app itself keeps running normally)."
            % why, "info")
    return _ps_elevated(script, timeout=timeout)


def _disk_number(device_path):
    m = re.search(r"PHYSICALDRIVE(\d+)$", device_path or "", re.IGNORECASE)
    if not m:
        raise PipelineError(
            PHASES[0],
            "Expected a Windows physical drive path like "
            r"\\.\PHYSICALDRIVE3, got %r." % device_path)
    return int(m.group(1))


def _linux_partition_node(device):
    # /dev/sdb -> /dev/sdb1; /dev/nvme0n1 or /dev/mmcblk0 -> ...p1
    return device + ("p1" if device[-1].isdigit() else "1")


def _iter_files(root):
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            yield os.path.join(dirpath, name)


# ---------------------------------------------------------------------------
# A stick prepared before (PAD-2457)
# ---------------------------------------------------------------------------

#: The list this app leaves on a stick it prepared: what each file was copied
#: from.  Removed before anything on the stick is touched and written last of
#: all, so a stick left half done has none and is prepared from the start.
MANIFEST = "pad-stick.json"
_MANIFEST_KIND = "pad-jjp-stick-1"


def _rel_key(rel):
    return rel.replace(os.sep, "/")


def _stamp(path):
    """``[size, time]`` of a file on the stick.  FAT keeps times to 2 s."""
    st = os.stat(path)
    return [st.st_size, int(st.st_mtime) // 2]


def _read_manifest(mount_root):
    """``{file: [size, time, sha256 of what it was copied from]}``, or None for
    a stick this app did not finish."""
    try:
        with open(os.path.join(mount_root, MANIFEST), encoding="utf-8") as f:
            said = json.load(f)
        if said["kind"] != _MANIFEST_KIND:
            return None
        files = {str(k): [int(v[0]), int(v[1]), str(v[2])]
                 for k, v in said["files"].items()}
        # files are removed by these names: none may lead off the stick
        if any(part in ("", ".", "..") or "\\" in part or ":" in part
               for key in files for part in key.split("/")):
            return None
        return files
    except (OSError, ValueError, KeyError, TypeError, IndexError,
            AttributeError):
        return None


#: How long a stick that failed a write is given to drop off the computer,
#: before the fault is put down to the stick itself.
_GONE_WAIT_S = 3.0


def _stick_gone(mount_root, was_mount):
    """Whether the stick is no longer there.  The system takes a moment to
    drop a stick that was pulled out or lost its connection, so this looks
    for a few seconds.  *was_mount*: it was a mount point of its own (a
    folder in the tests is not)."""
    end = time.monotonic() + _GONE_WAIT_S
    while True:
        try:
            os.listdir(mount_root)
            if was_mount and not os.path.ismount(mount_root):
                return True
        except OSError:
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.25)


def _stick_fault_text(err, gone, done, total):
    """What to tell the user when the stick failed a write (PAD-2837: a Mac
    said only "[Errno 5] Input/output error" 4 minutes into the copy)."""
    far = "%.1f of %.1f GB" % (done / 1e9, total / 1e9)
    why = _card_error_detail(err)
    if gone:
        what = ("The USB stick disconnected partway through the copy, at %s "
                "(%s).\n\nPlug it straight into the computer, not through a "
                "hub, and make the stick again. If it disconnects again, use "
                "another stick." % (far, why))
    elif err.errno == errno.ENOSPC:
        what = ("The USB stick ran out of room partway through the copy, at "
                "%s. It holds less than it says it does.\n\nUse another "
                "stick." % far)
    else:
        what = ("The USB stick failed partway through the copy, at %s (%s)."
                "\n\nThe stick is probably worn out or faulty, or has a bad "
                "connection. Try another USB port, plugged straight into the "
                "computer and not through a hub. If it fails again, use "
                "another stick." % (far, why))
    return what + ("\n\nThe ISO is fine, so you don't need to build it "
                   "again. This stick is incomplete: don't use it in the "
                   "machine.")


def _flush_files(mount_root, hashes):
    """Put every copied file on the stick itself.  Raises the ``OSError`` of
    a stick that fails now: the system takes the copy into memory first, so
    a write can fail after the copy looked done.  The boot code's own files
    are not opened: its tool may mark them read-only."""
    if hasattr(os, "sync"):
        os.sync()               # tells of no errors, so each file is asked
    for key in hashes:
        if key.lower() in _BOOT_OWN:
            continue
        try:
            with open(os.path.join(mount_root, *key.split("/")), "rb+") as f:
                os.fsync(f.fileno())
        except PermissionError:
            pass                # held by a virus scanner, not a stick fault


def _write_manifest(mount_root, hashes):
    """*hashes* ``{file: sha256 hex}`` of every file copied.  Call
    :func:`_flush_files` first: the files are on the stick itself before the
    list that vouches for them is."""
    files = {}
    for key, digest in hashes.items():
        path = os.path.join(mount_root, *key.split("/"))
        files[key] = _stamp(path) + [digest]
    with open(os.path.join(mount_root, MANIFEST), "w", encoding="utf-8") as f:
        json.dump({"kind": _MANIFEST_KIND, "files": files}, f)
        f.flush()
        os.fsync(f.fileno())


def _untouched(mount_root, listed):
    """The files of *listed* (:func:`_read_manifest`) that are on the stick as
    they were left: same size, same time."""
    out = {}
    for key, (size, when, digest) in listed.items():
        try:
            if _stamp(os.path.join(mount_root, *key.split("/"))) == [size, when]:
                out[key] = (size, digest)
        except OSError:
            continue
    return out


def find_stick_windows(device_path):
    """Where the stick's own volume (:data:`STICK_LABEL`) is mounted, or None
    when the drive holds anything else."""
    rc, out = _ps(
        "$ErrorActionPreference='Stop'; "
        "$p=@(Get-Partition -DiskNumber %d); "
        "if ($p.Count -eq 1 -and $p[0].DriveLetter) { "
        "$v=Get-Volume -Partition $p[0]; "
        "if ($v.FileSystem -eq 'FAT32' -and $v.FileSystemLabel -eq '%s') "
        "{ 'STICK=' + $p[0].DriveLetter } }"
        % (_disk_number(device_path), STICK_LABEL), timeout=60)
    m = re.search(r"STICK=([A-Za-z])\s*$", out) if rc == 0 else None
    return m.group(1) + ":\\" if m else None


def find_stick_macos(device_path):
    rc, info = _run_cmd(["diskutil", "info", "-plist", device_path + "s1"],
                        timeout=30)
    if rc != 0:
        return None
    said = plistlib.loads(info.encode())
    if said.get("VolumeName") != STICK_LABEL:
        return None
    return said.get("MountPoint") or None


def find_stick_linux(device_path):
    part = _linux_partition_node(device_path)
    rc, out = _run_cmd(["lsblk", "-J", "-o", "PATH,LABEL,FSTYPE,MOUNTPOINT",
                        part], timeout=30)
    if rc != 0:
        return None
    vol = json.loads(out)["blockdevices"][0]
    if vol.get("label") != STICK_LABEL or vol.get("fstype") != "vfat":
        return None
    if vol.get("mountpoint"):
        return vol["mountpoint"]
    rc, out = _run_cmd(["udisksctl", "mount", "-b", part], timeout=60)
    m = re.search(r" at (.+?)\.?$", out.strip()) if rc == 0 else None
    return m.group(1) if m else None


def _copy_rank(rel):
    """Where a file goes in the copy: the BOOT FILES FIRST.

    The machine's firmware reads the loader, its modules, the kernel and the
    initrd through the BIOS before Linux is up, and a fresh FAT32 volume
    hands out clusters in copy order - so a plain sorted() copy put every one
    of those files behind 13 GB of ``home/partimag`` image pieces on the GNR
    multi-boot stick, and the machine sat on syslinux's "Automatic boot in 1
    second..." (the moment it reads the kernel) instead of booting (item 121,
    2026-09-14).  A stock JJP stick never has that shape: its images are
    small.  Clonezilla sorts its own ISO the same way (syslinux/iso_sort.txt).
    0: syslinux/ (loader, modules, menu background, config); 1: the kernel
    and initrd; 2: the rest of the boot trees (UEFI, grub, the squashfs);
    3: everything else."""
    rel = rel.replace("\\", "/").lower()
    top = rel.split("/", 1)[0]
    if top in ("syslinux", "isolinux"):
        return 0
    if rel in ("live/vmlinuz", "live/initrd.img"):
        return 1
    if top in ("efi", "boot", "live"):
        return 2
    return 3


def _copy_order(src_root, paths):
    """*paths* (under *src_root*) in the order they go onto the stick: boot
    files first (see _copy_rank), alphabetical within a rank."""
    return sorted(paths, key=lambda p: (_copy_rank(os.path.relpath(p, src_root)), p))


def iso_has_joliet(path):
    """True / False: does the ISO carry a Joliet directory tree, the long-name
    tree Windows' Mount-DiskImage reads?  None when *path* is not an ISO 9660
    image this can read.

    WITHOUT ONE WINDOWS SHOWS THE PLAIN ISO 9660 NAMES: upper case, one dot, the
    rest underscores - ``sda3.ext4-ptcl-img.gz.aa`` reads as
    ``SDA3_EXT4_PTCL_IMG_GZ.AA`` - and a stick copied from that view carries
    names JJP's installer never finds.  The GNR multi-boot ISO was one (xorriso
    rewrote the stock ISO without ``-joliet on``), and so is a custom ISO made
    the same way (item 119, 2026-09-13).  Read off the volume descriptor set:
    sector 16 on, 2048 bytes each; a Supplementary descriptor (type 2) whose
    escape sequence at offset 88 is ``%/@``, ``%/C`` or ``%/E`` is Joliet."""
    sector = 2048
    try:
        with open(path, "rb") as f:
            for i in range(16, 64):
                f.seek(i * sector)
                vd = f.read(sector)
                if len(vd) < 91 or vd[1:6] != b"CD001":
                    return None if i == 16 else False
                if vd[0] == 255:
                    return False
                if vd[0] == 2 and vd[88:91] in (b"%/@", b"%/C", b"%/E"):
                    return True
    except OSError:
        return None
    return False


#: The refusal for an ISO Windows would copy under shortened names.
#
# It used to send the user to Rufus first.  That advice sent a tester in a
# circle (Pirates, 2026-09-17): the app's own Build ISO step was writing the
# Joliet-less ISOs (it did not pass xorriso '-joliet on' - see
# pipeline._phase_build_iso), so "rebuild with this version" could not help,
# and the Rufus stick he fell back to stopped in GRUB on
# "file '/live/vmlinuz' not found".  Building the ISO again IS the fix now, so
# that is what this says.
NO_JOLIET_TEXT = (
    "This ISO has no Joliet directory, so Windows shows its files under "
    "shortened names (sda3.ext4-ptcl-img.gz.aa reads as "
    "SDA3_EXT4_PTCL_IMG_GZ.AA) and a stick copied from it cannot install: the "
    "machine's installer looks for the real names. ISOs built by older "
    "versions of this app have no Joliet directory — build yours again with "
    "this version, which writes one, then make the stick from the new ISO.")


CUT_SHORT_TEXT = ("The last update of this multi-boot ISO was cut short, so a game is missing from it. Update "
                  "it again on the Multi-boot tab, then prepare the stick. Nothing was written to the stick.")


def iso_update_cut_short(path):
    """Whether *path* is a multi-boot ISO an update left unfinished (PAD-2454: its build.json says so)."""
    from ...core import iso9660
    try:
        with open(path, "rb") as f:
            hit = next((x for x in iso9660.list_files(f) if x.path.strip("/") == "jjp/padselect/build.json"), None)
            if hit is None:
                return False
            raw = iso9660.SegmentReader(f, hit.segments).read()
        return bool(json.loads(raw.decode("utf-8")).get("updating"))
    except (OSError, ValueError, AttributeError, LookupError, iso9660.IsoError):
        return False


def _tree_size(root):
    total = 0
    for path in _iter_files(root):
        try:
            total += os.path.getsize(path)
        except OSError:
            pass
    return total


# ---------------------------------------------------------------------------
# Per-OS: format the stick, mount the ISO, eject.  Each returns/consumes
# plain paths so the pipeline core stays OS-agnostic and unit-testable.
# ---------------------------------------------------------------------------

def _win_format_script(n, tool=None):
    """The PowerShell that cleans disk *n* and leaves one FAT32 volume.

    The storage cmdlets serve a cached view of the disk, and right after
    Clear-Disk that view still shows the old partitions — New-Partition
    then fails with "Not enough available capacity" on an empty stick
    (a tester's Sonic stick, 2026-07-29).  Update-Disk re-reads the hardware,
    and the partition and format steps retry across the window where the
    cache catches up.  $ErrorActionPreference Stop makes the first real
    failure THE error instead of the head of a null-parameter cascade.

    The retries can still lose: the provider sometimes keeps serving the
    stale view no matter how often Update-Disk asks, and every retry then
    fails the same way (the same stick, later that day).
    ``format_stick_windows`` treats any failure of this script as a cue to
    redo the job with :func:`_win_diskpart_script`.

    Clear-Disk refuses a disk with no partition table (a new stick, or one the card test left blank, PAD-2605), and
    there is nothing on it to clear.

    With *tool* (the ISO's syslinux64.exe) the boot code goes on in the same
    run, so the one administrator prompt covers both.
    """
    return (
        "$ErrorActionPreference = 'Stop'\n"
        "$disk = Get-Disk -Number %(n)d\n"
        "if ($disk.IsBoot -or $disk.IsSystem) "
        "{ throw 'Refusing to format the boot/system disk.' }\n"
        "if ($disk.PartitionStyle -ne 'RAW') "
        "{ Clear-Disk -Number %(n)d -RemoveData -RemoveOEM -Confirm:$false }\n"
        "$part = $null\n"
        "for ($try = 1; $try -le 6; $try++) {\n"
        "  try {\n"
        "    Update-Disk -Number %(n)d\n"
        "    $disk = Get-Disk -Number %(n)d\n"
        "    if ($disk.PartitionStyle -eq 'RAW') "
        "{ Initialize-Disk -Number %(n)d -PartitionStyle MBR }\n"
        "    $disk = Get-Disk -Number %(n)d\n"
        "    if ($disk.Size -gt %(cap)d) {\n"
        "      $part = New-Partition -DiskNumber %(n)d -Size %(cap)d "
        "-AssignDriveLetter\n"
        "    } else {\n"
        "      $part = New-Partition -DiskNumber %(n)d -UseMaximumSize "
        "-AssignDriveLetter\n"
        "    }\n"
        "    break\n"
        "  } catch {\n"
        "    if ($try -ge 6) { throw }\n"
        "    Start-Sleep -Seconds 2\n"
        "  }\n"
        "}\n"
        "for ($try = 1; $try -le 3; $try++) {\n"
        "  try {\n"
        "    $null = Format-Volume -Partition $part -FileSystem FAT32 "
        "-NewFileSystemLabel %(label)s -Confirm:$false\n"
        "    break\n"
        "  } catch {\n"
        "    if ($try -ge 3) { throw }\n"
        "    Start-Sleep -Seconds 2\n"
        "  }\n"
        "}\n"
        "$part = Get-Partition -DiskNumber %(n)d "
        "-PartitionNumber $part.PartitionNumber\n"
        "if (-not $part.DriveLetter) {\n"
        "  $part | Add-PartitionAccessPath -AssignDriveLetter\n"
        "  $part = Get-Partition -DiskNumber %(n)d "
        "-PartitionNumber $part.PartitionNumber\n"
        "}\n"
        "$letter = [string]$part.DriveLetter\n"
        "'LETTER=' + $letter\n"
        % {"n": n, "cap": _WIN_FAT32_MAX, "label": STICK_LABEL}
        + (_win_boot_script(tool) if tool else ""))


# Two failures of the cmdlet script that diskpart can never fix — the
# safety refusal must stay fatal, and a declined UAC prompt would only
# prompt again.
_BOOT_DISK_REFUSAL = "Refusing to format the boot/system disk."
_UAC_DECLINED = "Administrator access was not granted."
#: Why, said after it: a prompt that closed by itself looks like nothing
#: happened to someone who had walked away.
_UAC_WHY = ("Windows' administrator prompt was answered No, or it closed by "
            "itself, which it does after about 2 minutes without an answer.")

# diskpart sizes are in MiB; stay comfortably under format.com's 32 GiB
# FAT32 ceiling while clearing the _WIN_FAT32_USABLE fit-check (~31.4 GiB).
_DISKPART_CAP_MIB = 32700


def _win_diskpart_script(n, tool=None):
    """Fallback: the same clean/MBR/FAT32 job through diskpart.

    The Storage-WMI provider behind the cmdlets can keep serving a stale
    view of the just-cleared disk no matter how often Update-Disk asks —
    all six retries in :func:`_win_format_script` failed with "Not enough
    available capacity" on a tester's Sonic stick (2026-07-29).
    diskpart reaches the disk through the Virtual Disk Service instead and
    does not share that cache, so this script leans on it for everything
    the provider could lie about: the disk size comes from the old
    Win32_DiskDrive provider and the free drive letter from
    ``DriveInfo.GetDrives`` (plain filesystem view).  The letter is
    assigned explicitly so the LETTER= handshake needs no post-format
    query.  The boot/system-disk guard is re-checked here — a fallback
    must never bypass the safety net.  *tool* as in
    :func:`_win_format_script`.
    """
    return (
        "$ErrorActionPreference = 'Stop'\n"
        "$disk = Get-Disk -Number %(n)d\n"
        "if ($disk.IsBoot -or $disk.IsSystem) "
        "{ throw '%(refusal)s' }\n"
        "$size = [int64](Get-CimInstance Win32_DiskDrive "
        "-Filter 'Index=%(n)d').Size\n"
        "$used = [System.IO.DriveInfo]::GetDrives() | "
        "ForEach-Object { $_.Name.Substring(0,1) }\n"
        "$letter = $null\n"
        "foreach ($c in 90..68) {\n"
        "  if ($used -notcontains [string][char]$c) "
        "{ $letter = [string][char]$c; break }\n"
        "}\n"
        "if (-not $letter) { throw 'No free drive letter available.' }\n"
        "$create = 'create partition primary'\n"
        "if ($size -gt %(cap)d) "
        "{ $create = 'create partition primary size=%(capmb)d' }\n"
        "$dp = \"select disk %(n)d`nclean`nconvert mbr noerr`n\" + "
        "$create + \"`n\" + "
        "\"format fs=fat32 quick label=%(label)s`n\" + "
        "\"assign letter=$letter`n\"\n"
        "$dpfile = Join-Path $env:TEMP 'pad_jjp_diskpart.txt'\n"
        "Set-Content -Path $dpfile -Value $dp -Encoding ascii\n"
        "$out = diskpart.exe /s $dpfile | Out-String\n"
        "Remove-Item $dpfile -ErrorAction SilentlyContinue\n"
        "if ($LASTEXITCODE -ne 0) "
        "{ throw ('diskpart failed:' + \"`n\" + $out) }\n"
        "'LETTER=' + $letter\n"
        % {"n": n, "cap": _WIN_FAT32_MAX, "capmb": _DISKPART_CAP_MIB,
           "label": STICK_LABEL, "refusal": _BOOT_DISK_REFUSAL}
        + (_win_boot_script(tool) if tool else ""))


def _first_line(text):
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return "(no output)"


def format_stick_windows(device_path, log, tool=None):
    """Clean + MBR + one FAT32 partition; returns the mount root ('E:\\\\').
    With *tool* (the ISO's syslinux64.exe) the stick's boot code is on it too,
    and checked, before a single file is copied."""
    n = _disk_number(device_path)
    why = ("Formatting the stick and installing its boot code" if tool
           else "Formatting the stick")
    rc, out = _ps_admin(_win_format_script(n, tool), timeout=420, log=log,
                        why=why)
    if rc != 0 and _UAC_DECLINED in (out or ""):
        raise PipelineError(
            PHASES[1],
            "%s %s Nothing on the stick was changed. Start again and answer "
            "Yes." % (_UAC_DECLINED, _UAC_WHY))
    m = re.search(r"^LETTER=([A-Za-z])\s*$", out, re.M)
    if (rc != 0 or not m) and _BOOT_DISK_REFUSAL not in (out or ""):
        log("Windows' storage service refused the format (%s) — redoing it "
            "with diskpart, which reaches the disk through a different "
            "service..." % _first_line(out), "info")
        rc, out = _ps_admin(_win_diskpart_script(n, tool), timeout=420,
                            log=log, why=why)
        if rc != 0 and _UAC_DECLINED in (out or ""):
            raise PipelineError(
                PHASES[1],
                "%s %s The stick is not ready. Start again and answer Yes."
                % (_UAC_DECLINED, _UAC_WHY))
        m = re.search(r"^LETTER=([A-Za-z])\s*$", out, re.M)
    if rc != 0 or not m:
        raise PipelineError(
            PHASES[1],
            "Formatting the USB stick failed:\n%s" % (out or "(no output)"))
    root = "%s:\\" % m.group(1).upper()
    deadline = time.time() + 15
    while not os.path.isdir(root) and time.time() < deadline:
        time.sleep(0.3)
    if not os.path.isdir(root):
        raise PipelineError(
            PHASES[1],
            "The stick was formatted but its drive letter (%s) never "
            "appeared." % root)
    if tool:
        _check_boot_code(root, rc, out, log,
                         "The installer's files are not on it yet.")
        if not is_admin():
            log("There are no more prompts: the rest runs by itself.", "info")
    return root


#: diskutil could not get the stick to itself: the unmount was refused
#: (-69888), or the disk was taken again before it was opened (-69877).
_MAC_HELD_RE = re.compile(
    r"-69888|-69877|in use by process|couldn.t unmount|resource busy", re.I)
_MAC_HOLDER_RE = re.compile(r"in use by process \d+ \(([^)\n]+)\)")
#: How often the erase is tried in all when the stick is held.
_MAC_ERASE_TRIES = 4


def _mac_held_text(holders):
    """What to tell the user when macOS never let go of the stick."""
    return ("The Mac would not let go of the USB stick, so it could not be "
            "formatted%s.\n\nUnplug the stick, wait a few seconds, plug it "
            "back in and make the stick again. If it happens again, close "
            "any program or Finder window that is using the stick, or "
            "restart the Mac.\n\nThe ISO is fine, so you don't need to build "
            "it again. This stick is not ready: don't use it in the machine."
            % (" (in use by %s)" % ", ".join(holders) if holders else ""))


def format_stick_macos(device_path, log):
    refused = system_disk_refusal(device_path)
    if refused:
        raise PipelineError(
            PHASES[0],
            "%s is this Mac's own disk, not a USB stick. Nothing was written "
            "to it. Plug the stick in, click Refresh and pick it."
            % device_path)
    erase = ["diskutil", "eraseDisk", "MS-DOS", STICK_LABEL, "MBR",
             device_path]
    holders = []
    for left in reversed(range(_MAC_ERASE_TRIES)):
        rc, out = _run_cmd(erase, timeout=300)
        if rc == 0 or not _MAC_HELD_RE.search(out):
            break
        log("The stick is in use: %s" % out, "info")
        holders += [h for h in _MAC_HOLDER_RE.findall(out)
                    if h not in holders]
        if not left:
            raise PipelineError(PHASES[1], _mac_held_text(holders))
        log("Unmounting the stick by force and trying again...", "info")
        ok, said = macos_force_unmount(device_path)
        if not ok:
            log("The forced unmount failed: %s" % said, "info")
    if rc != 0:
        raise PipelineError(
            PHASES[1], "diskutil eraseDisk failed:\n%s" % out)
    part = device_path + "s1"
    deadline = time.time() + 20
    while time.time() < deadline:
        rc, info = _run_cmd(["diskutil", "info", "-plist", part], timeout=30)
        if rc == 0:
            try:
                mount = plistlib.loads(info.encode()).get("MountPoint")
            except Exception:
                mount = None
            if mount:
                return mount
        time.sleep(0.5)
    raise PipelineError(
        PHASES[1],
        "The stick was formatted but its volume never mounted (%s)." % part)


def format_stick_linux(device_path, log):
    part = _linux_partition_node(device_path)
    if shutil.which("pkexec") is None:
        raise PipelineError(
            PHASES[1],
            "Formatting a USB stick needs root. Install pkexec (polkit) or "
            "re-run the app as root.")
    shell = (
        "set -e; "
        "wipefs -a %(dev)s; "
        "parted -s %(dev)s mklabel msdos mkpart primary fat32 1MiB 100%%; "
        "udevadm settle || true; "
        "mkfs.vfat -F 32 -n %(label)s %(part)s"
        % {"dev": device_path, "part": part, "label": STICK_LABEL})
    rc, out = _run_cmd(["pkexec", "bash", "-c", shell], timeout=300)
    if rc != 0:
        raise PipelineError(
            PHASES[1], "Formatting the USB stick failed:\n%s" % out)
    rc, out = _run_cmd(["udisksctl", "mount", "-b", part], timeout=60)
    if rc != 0:
        raise PipelineError(
            PHASES[1], "Mounting the fresh FAT volume failed:\n%s" % out)
    m = re.search(r" at (.+?)\.?$", out.strip())
    if not m:
        raise PipelineError(
            PHASES[1], "Could not parse the mount point from:\n%s" % out)
    return m.group(1)


def mount_iso_windows(iso_path, log):
    """Mount the ISO read-only; returns (source_root, unmount_callable)."""
    script = (
        "$null = Mount-DiskImage -ImagePath '%(iso)s' -Access ReadOnly\n"
        "$vol = Get-DiskImage -ImagePath '%(iso)s' | Get-Volume\n"
        "'LETTER=' + $vol.DriveLetter\n" % {"iso": _ps_quote(iso_path)})
    rc, out = _ps(script, timeout=120)
    m = re.search(r"^LETTER=([A-Za-z])\s*$", out, re.M)
    if rc != 0 or not m:
        raise PipelineError(
            PHASES[0],
            "Windows could not mount the ISO to read its files:\n%s"
            % (out or "(no output)"))
    root = "%s:\\" % m.group(1).upper()

    def _unmount():
        _ps("Dismount-DiskImage -ImagePath '%s'" % _ps_quote(iso_path),
            timeout=60)

    return root, _unmount


def mount_iso_macos(iso_path, log):
    rc, out = _run_cmd(
        ["hdiutil", "attach", "-readonly", "-nobrowse", "-plist", iso_path],
        timeout=120)
    if rc != 0:
        raise PipelineError(PHASES[0], "hdiutil attach failed:\n%s" % out)
    mount = None
    try:
        for ent in plistlib.loads(out.encode()).get("system-entities", []):
            if ent.get("mount-point"):
                mount = ent["mount-point"]
                break
    except Exception:
        pass
    if not mount:
        raise PipelineError(
            PHASES[0], "hdiutil attach returned no mount point:\n%s" % out)

    def _unmount():
        _run_cmd(["hdiutil", "detach", mount, "-force"], timeout=60)

    return mount, _unmount


def mount_iso_linux(iso_path, log):
    rc, out = _run_cmd(
        ["udisksctl", "loop-setup", "-r", "-f", iso_path], timeout=60)
    m = re.search(r"as (/dev/loop\d+)\.?$", out.strip())
    if rc != 0 or not m:
        raise PipelineError(
            PHASES[0], "udisksctl loop-setup failed:\n%s" % out)
    loop = m.group(1)
    rc, out = _run_cmd(["udisksctl", "mount", "-b", loop], timeout=60)
    mp = re.search(r" at (.+?)\.?$", out.strip())
    if rc != 0 or not mp:
        _run_cmd(["udisksctl", "loop-delete", "-b", loop], timeout=30)
        raise PipelineError(
            PHASES[0], "Mounting the ISO loop device failed:\n%s" % out)
    mount = mp.group(1)

    def _unmount():
        _run_cmd(["udisksctl", "unmount", "-b", loop], timeout=60)
        _run_cmd(["udisksctl", "loop-delete", "-b", loop], timeout=30)

    return mount, _unmount


# ---------------------------------------------------------------------------
# Boot code: the stick has to START on the machine, in either firmware mode.
# ---------------------------------------------------------------------------

#: What the stick can do without its boot code, said when it cannot be added.
UEFI_ONLY_NOTE = (
    "This stick starts on machines that boot USB in UEFI mode. A machine that "
    "boots it in legacy BIOS mode also needs the stick's boot code, and stops on "
    "\"Reboot and Select proper Boot device\" without it. The app installs that "
    "code on Windows; on this computer run the ISO's utils/linux/makeboot.sh on "
    "the stick (Linux), or make the stick with Rufus in ISO Image mode.")


def _stick_path(root, *parts):
    """A path on the stick matched case-insensitively, or None.  A copy of a
    Clonezilla ISO can carry its names upper case (UTILS\\WIN64\\SYSLINUX64.EXE)."""
    cur = root
    for part in parts:
        try:
            names = os.listdir(cur)
        except OSError:
            return None
        hit = next((n for n in names if n.lower() == part.lower()), None)
        if hit is None:
            return None
        cur = os.path.join(cur, hit)
    return cur


#: The files the boot code's own tool writes on the stick (lower case).  The
#: loader finds itself by the sectors it was written to and goes with the
#: ldlinux.c32 of its own build, so an ISO's file of the same name never
#: replaces them.
_BOOT_OWN = ("syslinux/ldlinux.sys", "syslinux/ldlinux.c32")


def boot_tool(src_root):
    """The boot-code installer the ISO carries for Windows, or None."""
    return _stick_path(src_root, "utils", "win64", "syslinux64.exe")


def _win_boot_script(tool, letter=None):
    """Clonezilla's own boot-code install - the one command its
    utils\\win64\\makeboot64.bat runs: ``syslinux64.exe -d syslinux -mafi X:``
    (loader into \\syslinux, MBR boot code, partition active, force), judged by
    the exit code it prints.

    *letter* None: the drive is ``$letter``, set by the format script this
    follows.  The loader's folder is made first: the stick is empty then.
    Tried up to three times, since Windows is often still looking at a volume
    it has just been given.  Started without the shell, which can stop on a
    "do you want to run this file" question nobody sees when the ISO was
    downloaded.  A failure here is printed, not thrown: it must not look like
    a failed format, which is done again."""
    return (
        ("$letter = '%s'\n" % letter if letter else "")
        + "try {\n"
        "  $root = $letter + ':\\'\n"
        "  for ($i = 0; $i -lt 60 -and -not [IO.Directory]::Exists($root); "
        "$i++) { Start-Sleep -Milliseconds 500 }\n"
        "  $null = [IO.Directory]::CreateDirectory($root + 'syslinux')\n"
        "  for ($try = 1; $try -le 3; $try++) {\n"
        "    $si = New-Object Diagnostics.ProcessStartInfo '%s'\n"
        "    $si.Arguments = '-d syslinux -mafi ' + $letter + ':'\n"
        "    $si.UseShellExecute = $false\n"
        "    $si.CreateNoWindow = $true\n"
        "    $p = [Diagnostics.Process]::Start($si)\n"
        "    $p.WaitForExit()\n"
        "    if ($p.ExitCode -eq 0) { break }\n"
        "    Start-Sleep -Seconds 2\n"
        "  }\n"
        "  'SYSLINUX_RC=' + $p.ExitCode\n"
        "} catch { 'BOOTCODE_ERROR=' + $_.Exception.Message }\n"
        % _ps_quote(tool))


def _boot_active(mount_root):
    """Whether the stick's partition is the one a legacy BIOS starts."""
    _rc, out = _ps("(Get-Partition -DriveLetter %s).IsActive"
                   % mount_root.rstrip(":\\/"), timeout=60)
    return (out or "").strip().lower() == "true"


def _check_boot_code(mount_root, rc, out, log, files):
    """Raise unless the boot code is on the stick.  *files* says where the
    installer's files stand."""
    m = re.search(r"^SYSLINUX_RC=(-?\d+)\s*$", out or "", re.M)
    code = int(m.group(1)) if m else None
    loader = _stick_path(mount_root, "syslinux", "ldlinux.sys")
    active = _boot_active(mount_root)
    if rc != 0 or code != 0 or loader is None or not active:
        m = re.search(r"^BOOTCODE_ERROR=(.*)$", out or "", re.M)
        why = (m.group(1).strip() if m
               else _first_line(out) if rc != 0 else "")
        raise PipelineError(
            PHASES[1],
            "The stick's boot code did not install (syslinux64 exit %s, "
            "syslinux\\ldlinux.sys %s, partition %s). %s Without it a machine "
            "that boots USB in legacy BIOS mode stops on \"Reboot and Select "
            "proper Boot device\". Prepare the stick again, or use Rufus in "
            "ISO Image mode.%s"
            % (code if code is not None else "unknown",
               "present" if loader else "missing",
               "active" if active else "not active", files,
               "\n\n" + why if why else ""))
    log("Boot code installed: the stick starts in legacy BIOS mode as well as "
        "UEFI.", "success")


def make_bootable_windows(mount_root, tool, log):
    """Install the legacy-BIOS boot code on a stick that is kept as it is.  A
    stick that is formatted gets it from the format's own script.

    A JJP machine BOOTS the install stick (Clonezilla live).  The ISO carries
    both ways in: syslinux for legacy BIOS and EFI/boot for UEFI.  A FAT copy
    of its files is enough for UEFI, but a legacy boot needs boot code in the
    MBR, an active partition and syslinux's loader - which a copy never
    writes.  So the GNR multi-boot stick stopped on "Reboot and Select proper
    Boot device" on David's machine (item 119, 2026-09-13), where JJP's own
    Windows procedure, Rufus in ISO Image mode, installs that code.  The
    Clonezilla ISO ships the installer for it, matched to its own syslinux
    version: utils/win64/syslinux64.exe (*tool*).
    """
    log("Installing the stick's boot code with the ISO's own syslinux, so a "
        "machine that boots USB in legacy BIOS mode can start it too...", "info")
    rc, out = _ps_admin(_win_boot_script(tool, mount_root.rstrip(":\\/")),
                        timeout=240, log=log,
                        why="Installing the stick's boot code")
    if rc != 0 and _UAC_DECLINED in (out or ""):
        raise PipelineError(
            PHASES[1],
            "%s %s Nothing on the stick was changed. Start again and answer "
            "Yes." % (_UAC_DECLINED, _UAC_WHY))
    # the list vouches for a finished stick, and this one is being changed
    with contextlib.suppress(OSError):
        os.remove(os.path.join(mount_root, MANIFEST))
    _check_boot_code(mount_root, rc, out, log,
                     "The files that changed are not on it yet.")


def _win_eject_script(letter):
    """Flush, ask Explorer to eject, and WAIT for the drive letter to go.

    Shell.Application's InvokeVerb('Eject') is asynchronous: it hands the
    request to the shell and returns, and a PowerShell that exits at once
    takes the request with it.  The GNR multi-boot stick came back still
    mounted as F: after the pipeline had logged that it was ejecting (item
    119, 2026-09-13).  So the script stays until the volume is gone, or 15 s
    pass, and says which."""
    return (
        "Write-VolumeCache -DriveLetter %(l)s\n"
        "(New-Object -ComObject Shell.Application).Namespace(17)"
        ".ParseName('%(l)s:').InvokeVerb('Eject')\n"
        "for ($i = 0; $i -lt 30; $i++) {\n"
        "  if (-not (Test-Path '%(l)s:\\')) { 'EJECTED=1'; exit 0 }\n"
        "  Start-Sleep -Milliseconds 500\n"
        "}\n"
        "'EJECTED=0'\n" % {"l": letter})


def eject_stick_windows(mount_root, device_path, log):
    letter = mount_root.rstrip(":\\/")
    rc, out = _ps(_win_eject_script(letter), timeout=120)
    if rc != 0 or "EJECTED=1" not in (out or ""):
        log("The stick did not eject by itself (%s) — its files are written "
            "and flushed, but use 'Safely Remove Hardware' before pulling it."
            % ("still mounted as %s:" % letter if rc == 0
               else _first_line(out)),
            "info")


def eject_stick_macos(mount_root, device_path, log):
    rc, out = _run_cmd(["diskutil", "eject", device_path], timeout=120)
    if rc != 0:
        log("Could not auto-eject the stick (%s) — eject it in Finder "
            "before pulling it." % out, "info")


def eject_stick_linux(mount_root, device_path, log):
    part = _linux_partition_node(device_path)
    _run_cmd(["udisksctl", "unmount", "-b", part], timeout=120)
    rc, out = _run_cmd(
        ["udisksctl", "power-off", "-b", device_path], timeout=60)
    if rc != 0:
        log("Could not power the stick off (%s) — unmount it before "
            "pulling it." % out, "info")


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

class UsbStickPreparePipeline(BasePipeline):
    """Format a USB stick FAT32/MBR and copy a JJP install ISO's files on.

    Constructed by ``JJPManufacturer.make_flash_pipeline`` with the dialog's
    (image, device) pair — the same call shape as the dd-style flash
    pipelines, but the operation is JJP's actual install-stick procedure.
    """

    def __init__(self, iso_path, device_path,
                 log_cb, phase_cb, progress_cb, done_cb, write_all=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.iso_path = iso_path
        self.device_path = device_path
        #: "Write the whole stick again" (PAD-2457): format it and copy every
        #: file, whatever is on it
        self.write_all = bool(write_all)

    # -- small indirections so tests can monkeypatch the OS layer ----------
    def _stick_size(self):
        """The stick's advertised size in bytes, or None when unknown."""
        try:
            from ...core.drives import list_physical_drives
            for d in list_physical_drives():
                if d.device_path == self.device_path:
                    return d.size_bytes or None
        except Exception:                               # noqa: BLE001
            pass
        return None

    def _find_stick(self):
        """Where a stick this app prepared is mounted, or None."""
        fn = {"win32": find_stick_windows,
              "darwin": find_stick_macos}.get(sys.platform, find_stick_linux)
        try:
            return fn(self.device_path)
        except Exception:                               # noqa: BLE001
            return None                 # any doubt: format it, as always

    def _format_stick(self, tool=None):
        if sys.platform == "win32":
            return format_stick_windows(self.device_path, self._log, tool)
        fn = {"darwin": format_stick_macos}.get(sys.platform,
                                                format_stick_linux)
        return fn(self.device_path, self._log)

    def _mount_iso(self):
        fn = {"win32": mount_iso_windows,
              "darwin": mount_iso_macos}.get(sys.platform, mount_iso_linux)
        return fn(self.iso_path, self._log)

    def _boot_tool(self, src_root):
        """The ISO's boot-code installer when this computer can run it."""
        return boot_tool(src_root) if sys.platform == "win32" else None

    def _make_bootable(self, mount_root, tool):
        make_bootable_windows(mount_root, tool, self._log)

    @staticmethod
    def _has_boot_code(mount_root, own):
        """Whether the stick already starts in legacy BIOS mode: the loader,
        the ISO's *own* boot files as its tool wrote them, the active flag."""
        return (all(_stick_path(mount_root, *key.split("/")) is not None
                    for key in {"syslinux/ldlinux.sys"} | set(own))
                and _boot_active(mount_root))

    def _eject_stick(self, mount_root):
        fn = {"win32": eject_stick_windows,
              "darwin": eject_stick_macos}.get(sys.platform,
                                               eject_stick_linux)
        fn(mount_root, self.device_path, self._log)

    @staticmethod
    def _rel(src, src_root):
        return _rel_key(os.path.relpath(src, src_root))

    def _fresh_stick(self, premounted, iso_size, tool=None):
        """Format the stick; returns where it is mounted."""
        self._set_phase(1)  # Format stick
        if premounted:
            self._log("Target is a folder — skipping the format (test "
                      "mode).", "info")
            mount_root = self.device_path
            with contextlib.suppress(OSError):
                os.remove(os.path.join(mount_root, MANIFEST))
        else:
            self._log("Formatting the stick (FAT32, MBR, label %s)..."
                      % STICK_LABEL, "info")
            self._set_band(0, 10)
            self._bp(1, 2, "Formatting…")
            mount_root = self._format_stick(tool)
            self._log("Stick formatted, mounted at %s" % mount_root,
                      "success")
        self._check_cancel()

        free = shutil.disk_usage(mount_root).free
        if free < iso_size:
            raise PipelineError(
                PHASES[1],
                "The stick is too small: the installer needs %.1f GB but "
                "the stick has %.1f GB free. Use a larger stick."
                % (iso_size / 1e9, free / 1e9))
        return mount_root

    def _kept_files(self, mount_root, before, files, src_root, hashes,
                    own=()):
        """The files the stick already holds as the ISO has them, each one's
        hash put in *hashes*.  Empty when the stick has to be prepared from
        the start: nothing on it can be kept, there is no room for the rest,
        or NOTHING changed - someone who writes the same ISO again wants the
        stick written, most likely because it did not work.  The files in
        *own* are the boot code's, and count neither way."""
        files = [p for p in files if self._rel(p, src_root) not in own]
        before = {k: v for k, v in before.items() if k not in own}
        there = _untouched(mount_root, before)
        same = [(p, self._rel(p, src_root)) for p in files]
        same = [(p, k) for p, k in same
                if k in there and there[k][0] == os.path.getsize(p)]
        size = sum(os.path.getsize(p) for p, _k in same)
        self._set_band(0, 10)
        read = 0
        kept = set()
        for path, key in same:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                while True:
                    self._check_cancel()
                    chunk = f.read(_COPY_CHUNK)
                    if not chunk:
                        break
                    h.update(chunk)
                    read += len(chunk)
                    self._bp(read, size, "Comparing with the stick")
            if h.hexdigest() == there[key][1]:
                kept.add(key)
                hashes[key] = there[key][1]
        if len(kept) == len(files) and set(before) == kept:
            self._log("The stick holds this ISO already, so all of it is "
                      "written again.", "info")
            return set()
        need = sum(os.path.getsize(p) for p in files
                   if self._rel(p, src_root) not in kept)
        going = 0
        for key in set(before) - kept:
            try:
                going += os.path.getsize(
                    os.path.join(mount_root, *key.split("/")))
            except OSError:
                pass
        if not kept or need > shutil.disk_usage(mount_root).free + going:
            self._log("Not enough of the stick can be kept, so all of it is "
                      "written again.", "info")
            return set()
        return kept

    def _clear_changed(self, mount_root, before, kept):
        """Take the list off the stick, then the files that changed or that
        the new ISO no longer has.  Files this app did not put there stay
        (the boot code's own among them)."""
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(mount_root, MANIFEST))
        for key in sorted(set(before) - kept):
            path = os.path.join(mount_root, *key.split("/"))
            if os.path.lexists(path):
                os.remove(path)

    @contextlib.contextmanager
    def _on_stick(self, phase, mount_root, was_mount, total, key=""):
        """An ``OSError`` in here is the stick's: say so in plain words."""
        try:
            yield
        except OSError as e:
            self._log("The stick failed%s: %s"
                      % (" at %s" % key if key else "", e), "error")
            raise PipelineError(PHASES[phase], _stick_fault_text(
                e, _stick_gone(mount_root, was_mount), self._on_it,
                total)) from e

    def _read_iso(self, fin, key):
        try:
            return fin.read(_COPY_CHUNK)
        except OSError as e:
            self._log("The ISO failed at %s: %s" % (key, e), "error")
            raise PipelineError(
                PHASES[2],
                "The ISO could not be read partway through the copy (%s). "
                "This is the drive the ISO is on, not the USB stick.\n\n"
                "If the ISO is on an external or network drive, copy it to "
                "this computer first, then make the stick again. This stick "
                "is incomplete: don't use it in the machine."
                % _card_error_detail(e)) from e

    # ----------------------------------------------------------------------
    def _run(self):
        # A directory device_path is a pre-mounted target (unit tests);
        # everything privileged is skipped and the Check/Copy/Verify core
        # runs on plain folders.
        premounted = os.path.isdir(self.device_path)

        self._set_phase(0)  # Check stick
        if not premounted and not is_device_path(self.device_path):
            raise PipelineError(
                PHASES[0],
                "Preparing a stick needs a physical drive (e.g. "
                r"\\.\PHYSICALDRIVE2), not a file path (got %r). Pick the "
                "stick from the dropdown." % self.device_path)
        iso_is_dir = os.path.isdir(self.iso_path)
        if not iso_is_dir and not os.path.isfile(self.iso_path):
            raise PipelineError(
                PHASES[0], "ISO not found: %r" % self.iso_path)
        iso_size = (_tree_size(self.iso_path) if iso_is_dir
                    else os.path.getsize(self.iso_path))
        if not iso_is_dir and iso_update_cut_short(self.iso_path):
            raise PipelineError(PHASES[0], CUT_SHORT_TEXT)
        # Windows mounts the ISO to copy it, and without a Joliet tree it
        # shows names the installer cannot use (see iso_has_joliet).
        if (sys.platform == "win32" and not iso_is_dir
                and iso_has_joliet(self.iso_path) is False):
            raise PipelineError(PHASES[0], NO_JOLIET_TEXT)
        if sys.platform == "win32" and iso_size > _WIN_FAT32_USABLE:
            raise PipelineError(
                PHASES[0],
                "This ISO holds %.1f GB but Windows can only create FAT32 "
                "volumes up to 32 GB, so the app can't prepare this stick "
                "here. Write it with Rufus instead (default settings, 'ISO "
                "Image mode'): Rufus formats large FAT32 itself."
                % (iso_size / 1e9))
        # PAD-1314: a stick smaller than the ISO is refused BEFORE the format
        # erases it (the free-space check below only runs once it has been)
        stick = None if premounted else self._stick_size()
        if stick and iso_size > stick:
            raise PipelineError(
                PHASES[0],
                "The stick is too small: the installer needs %.1f GB but "
                "the stick is %.1f GB. Use %s. Nothing was written to it."
                % (iso_size / 1e9, stick / 1e9, _stick_words(iso_size)))
        self._log("Preparing a JJP install stick: the stick is formatted "
                  "FAT32, the ISO's files are copied onto it and its boot "
                  "code is installed, the way Rufus prepares one (never a "
                  "raw image).", "info")
        self._check_cancel()

        # Mounted before the stick is touched: the ISO's boot-code installer
        # runs in the same administrator step as the format.
        if iso_is_dir:
            src_root, unmount = self.iso_path, lambda: None
        else:
            self._log("Mounting the ISO to read its files...", "info")
            src_root, unmount = self._mount_iso()
        try:
            files = _copy_order(src_root, _iter_files(src_root))
            total = sum(os.path.getsize(p) for p in files)
            tool = None if premounted else self._boot_tool(src_root)
            # the ISO's copies of the files the boot code brings itself
            own = ({k for k in (self._rel(p, src_root) for p in files)
                    if k.lower() in _BOOT_OWN} if tool else set())

            # A stick prepared before keeps the files that have not changed
            # (PAD-2457): it is not formatted, only updated.
            before = None
            hashes = {}
            kept = set()
            if not self.write_all:
                found = self.device_path if premounted else self._find_stick()
                before = _read_manifest(found) if found else None
            if before is not None:
                self._log("This stick was prepared by this app before: "
                          "looking for the files that changed.", "info")
                kept = self._kept_files(found, before, files, src_root,
                                        hashes, own)
            if kept:
                mount_root = found
                if tool:
                    if (self._rel(tool, src_root) not in kept
                            or not self._has_boot_code(mount_root, own)):
                        self._set_phase(1)
                        self._make_bootable(mount_root, tool)
                    before = {k: v for k, v in before.items()
                              if k.lower() not in _BOOT_OWN}
            else:
                hashes = {}
                mount_root = self._fresh_stick(premounted, iso_size, tool)
            self._set_phase(2)  # Copy installer files
            was_mount = os.path.ismount(mount_root)
            self._on_it = 0     # bytes of the ISO on the stick so far
            fresh = not kept
            # one the tool did not write comes from the ISO like the rest
            own = {k for k in own
                   if _stick_path(mount_root, *k.split("/")) is not None}
            kept = kept | own
            to_copy = total - sum(os.path.getsize(p) for p in files
                                  if self._rel(p, src_root) in kept)
            if not fresh:
                self._log("Copying %d of %d files (%.1f of %.1f GB): the rest "
                          "are on the stick already."
                          % (len(files) - len(kept), len(files),
                             to_copy / 1e9, total / 1e9), "info")
                with self._on_stick(2, mount_root, was_mount, total):
                    self._clear_changed(mount_root, before, kept)
            else:
                self._log("Copying %d files (%.1f GB) onto the stick, the "
                          "boot files first..." % (len(files), total / 1e9),
                          "info")
            self._set_band(10, 90)
            # PAD-2347: files, not places on the stick, so the picture
            # follows how much of the copy is done
            card = CardMap(total, emit=self._card_cb)
            card.show()
            done = copied = 0
            for src in files:
                self._check_cancel()
                key = self._rel(src, src_root)
                if key in kept:
                    if key in own:
                        with open(src, "rb") as fin:
                            hashes[key] = hashlib.sha256(
                                fin.read()).hexdigest()
                    done += os.path.getsize(src)
                    self._on_it = done
                    card.fill_to(done, total, held=True)
                    continue
                dst = os.path.join(mount_root, *key.split("/"))
                h = hashlib.sha256()
                with open(src, "rb") as fin, self._on_stick(
                        2, mount_root, was_mount, total, key):
                    os.makedirs(os.path.dirname(dst) or mount_root,
                                exist_ok=True)
                    with open(dst, "wb") as fout:
                        while True:
                            chunk = self._read_iso(fin, key)
                            if not chunk:
                                break
                            fout.write(chunk)
                            h.update(chunk)
                            done += len(chunk)
                            self._on_it = done
                            copied += len(chunk)
                            card.fill_to(done, total)
                            self._bp(copied, to_copy, "Copying %s" % key)
                            self._check_cancel()
                    # an even second: what FAT can store, so it reads back the same
                    when = int(time.time()) // 2 * 2
                    os.utime(dst, (when, when))
                hashes[key] = h.hexdigest()

            self._set_phase(3)  # Verify
            self._set_band(90, 98)
            self._log("Verifying the copy...", "info")
            card.start_check()
            bad = []
            for i, src in enumerate(files):
                self._check_cancel()
                rel = os.path.relpath(src, src_root)
                dst = os.path.join(mount_root, rel)
                if not os.path.isfile(dst):
                    bad.append("%s (missing)" % rel)
                elif (self._rel(src, src_root) not in own
                      and os.path.getsize(dst) != os.path.getsize(src)):
                    bad.append("%s (size mismatch)" % rel)
                if not bad:
                    card.check_to(i + 1, len(files))
                self._bp(i + 1, len(files), "Verifying")
            if bad:
                raise PipelineError(
                    PHASES[3],
                    "The copy did not verify — the stick is incomplete and "
                    "must be re-prepared:\n  %s"
                    % "\n  ".join(bad[:10]))
        finally:
            unmount()

        # On Windows the boot code is on already.  Elsewhere the files alone
        # start only in UEFI mode (see make_bootable_windows).
        if premounted:
            self._log("Target is a folder — skipping the boot code (test "
                      "mode).", "info")
        elif tool is None:
            self._log(UEFI_ONLY_NOTE + (
                " (This ISO carries no utils/win64/syslinux64.exe.)"
                if sys.platform == "win32" else ""), "info")
        self._check_cancel()
        with self._on_stick(3, mount_root, was_mount, total):
            _flush_files(mount_root, hashes)
        try:
            _write_manifest(mount_root, hashes)
        except OSError:
            pass                # no list: the next write does all of it

        self._set_phase(4)  # Eject
        self._set_band(98, 100)
        if premounted:
            self._log("Target is a folder — skipping the eject (test "
                      "mode).", "info")
        else:
            self._log("Flushing and ejecting the stick...", "info")
            self._eject_stick(mount_root)
        self._bp(1, 1, "Done")

        self._done(True,
                   "USB install stick ready (%d files, %.1f GB).\n\n"
                   "Put it in a USB port on the computer in the backbox, leave the purple "
                   "security key plugged in, then turn the machine on — the "
                   "installer starts by itself and offers an optional "
                   "factory reset.\n\n"
                   "The cabinet's front USB slot works too, but on some machines it "
                   "runs at a fraction of the speed: the Restore menu then sits for a "
                   "minute and the install takes hours.\n\n"
                   "Without the security key the installer stops on "
                   "\"Security key not found\"." % (len(files), total / 1e9))
