"""Cross-platform physical-drive enumeration for the Direct-SSD picker.

Returns a list of drives suitable for the GUI dropdown: each drive
carries an OS-native device path (which the Direct-SSD pipeline
accepts verbatim) plus a friendly display string the user can
recognise (model + size + bus type).

Per platform:
  * Windows  — PowerShell ``Get-Disk`` (FriendlyName, Size, BusType,
    Number) joined to ``\\\\.\\PHYSICALDRIVE<Number>``, plus the disks
    asked directly for whatever Get-Disk did not name (PAD-1556).
  * macOS    — ``diskutil list -plist`` + ``diskutil info``.
  * Linux    — ``lsblk -dbno NAME,MODEL,SIZE,TRAN`` (``-b`` for
    bytes; ``-d`` to skip partitions).

The display string mirrors the standalone JJP decryptor's drive
picker exactly so users transitioning across see the same format:
``JMicron Tech SCSI Disk Device (111.8 GB, External) — \\\\.\\PHYSICALDRIVE3``.
"""

import os
import re
import struct
import subprocess
import sys
from dataclasses import dataclass

# CREATE_NO_WINDOW on Windows = 0x08000000.  Without this flag,
# subprocess.run on a console exe (powershell.exe, diskutil) flashes
# a black console window for the duration of the call — which the
# user sees as "the app freezes and a window flickers" the first
# time they tick "From SSD".  Defined as 0 on non-Windows so the
# subprocess kwargs always work.
_NO_WINDOW = (subprocess.CREATE_NO_WINDOW
              if sys.platform == "win32"
              else 0)


@dataclass(frozen=True)
class PhysicalDrive:
    """One physical disk discovered on the host."""

    device_path: str   # exact OS-native path the pipeline accepts
    model: str         # human-readable model (e.g. "Samsung SSD 970")
    size_bytes: int    # 0 if unknown
    bus_type: str = "" # "USB" / "SATA" / "NVMe" / "SD" / "" if unknown
    # Human-recognisable mount hint for the picker — Windows drive
    # letters ("E:" / "E: F:") for whatever partitions of this disk are
    # mounted.  Empty when none are lettered (e.g. an all-ext4 Spike card
    # whose data partitions Windows can't read) or on platforms where
    # letters don't apply.  Surfaced in display so users who think in
    # drive letters can still spot their card.
    mount_label: str = ""

    @property
    def location(self):
        """One-word location hint suitable for the display string.

        USB drives become "External"; everything else stays as the
        bus type (SATA, NVMe, etc.).  Empty bus type → "Internal" as
        a sane default.
        """
        bt = self.bus_type.upper()
        if not bt:
            return "Internal"
        if bt in ("USB",):
            return "External"
        return self.bus_type

    @property
    def display(self):
        """Single-line label shown in the drive-picker dropdown."""
        size = (f"{self.size_bytes / 1e9:.1f} GB"
                if self.size_bytes else "size ?")
        letters = f" [{self.mount_label}]" if self.mount_label else ""
        return (f"{self.model} ({size}, {self.location}){letters} "
                f"— {self.device_path}")


# ----------------------------------------------------------------------
# Parsers — module-level so they unit-test against canned tool output
# without spinning up a subprocess.
# ----------------------------------------------------------------------

def _parse_windows_get_disk(raw_output):
    """Parse ``num|model|size|bustype[|letters]`` lines into drives.

    PowerShell BusType values are integers wrapped in the
    Microsoft.Management.Infrastructure name table; calling .ToString()
    gives them as ``USB``, ``SATA``, ``NVMe``, etc.  The optional fifth
    field is a comma-joined list of mounted drive letters for the disk
    (e.g. ``E,F``) — older callers emit only four fields, so it's
    treated as optional.  Junk lines and blanks are skipped silently —
    a broken Get-Disk shouldn't take down the picker.
    """
    out = []
    if not raw_output:
        return out
    for line in raw_output.splitlines():
        line = line.strip()
        if not line or "|" not in line:
            continue
        fields = line.split("|", 4)
        if len(fields) < 4:
            continue
        try:
            num = int(fields[0].strip())
            size = int(fields[2].strip())
        except ValueError:
            continue
        model = fields[1].strip() or "(unknown model)"
        bus = fields[3].strip()
        letters_raw = fields[4].strip() if len(fields) >= 5 else ""
        # "E,F" → "E: F:"; tolerate stray whitespace/empties.
        mount = " ".join(f"{c.strip()}:" for c in letters_raw.split(",")
                         if c.strip())
        out.append(PhysicalDrive(
            device_path=f"\\\\.\\PHYSICALDRIVE{num}",
            model=model, size_bytes=size, bus_type=bus,
            mount_label=mount))
    return out


def _parse_macos_diskutil_list(raw_output):
    """Parse ``diskutil list`` summary rows into drives.

    diskutil prints one block per whole disk; we want only the
    ``/dev/disk0 (external, physical):`` style header lines.  This
    parser pulls the disk number and the "external/internal,
    physical/virtual" hint; sizes come from a follow-up
    ``diskutil info`` so we can stay self-contained here.
    """
    out = []
    if not raw_output:
        return out
    # Header rows look like:
    #   /dev/disk2 (external, physical):
    #   /dev/disk0 (internal, physical):
    # Virtual disks (APFS containers, RAID, disk images) are ignored.
    for line in raw_output.splitlines():
        m = re.match(
            r'^/dev/disk(\d+)\s+\((internal|external),\s+physical\)',
            line.strip())
        if not m:
            continue
        num = m.group(1)
        kind = m.group(2)  # internal / external
        out.append(PhysicalDrive(
            device_path=f"/dev/disk{num}",
            model="(diskutil info needed)",  # filled by caller
            size_bytes=0,
            bus_type="USB" if kind == "external" else "SATA"))
    return out


def _parse_macos_diskutil_info(raw_output):
    """Pull ``Device / Media Name`` and ``Disk Size`` from diskutil info.

    Returns ``(model, size_bytes)``.  Either may be None if missing.
    """
    if not raw_output:
        return None, None
    model = None
    size = None
    for line in raw_output.splitlines():
        m = re.match(r'\s*Device / Media Name:\s+(.+?)\s*$', line)
        if m:
            model = m.group(1).strip()
            continue
        # "Disk Size: 128.0 GB (128034708480 Bytes) (exactly ...)"
        m = re.match(r'\s*Disk Size:.*?\((\d+)\s+Bytes\)', line)
        if m:
            try:
                size = int(m.group(1))
            except ValueError:
                pass
    return model, size


def _parse_macos_sd_media(raw_output):
    """True when ``diskutil info`` describes an SD card (PAD-1887).

    A Mac's built-in SDXC slot lists as ``(internal, physical)``, so the
    summary alone would make the card look like a fixed internal disk and
    the picker would pass it over.  ``Protocol: Secure Digital`` (or a
    removable medium whose name says it is a card reader) is what tells it
    apart from the Mac's own SSD."""
    if not raw_output:
        return False
    proto = removable = ""
    model = ""
    for line in raw_output.splitlines():
        m = re.match(r'\s*Protocol:\s+(.+?)\s*$', line)
        if m:
            proto = m.group(1)
            continue
        m = re.match(r'\s*Removable Media:\s+(.+?)\s*$', line)
        if m:
            removable = m.group(1)
            continue
        m = re.match(r'\s*Device / Media Name:\s+(.+?)\s*$', line)
        if m:
            model = m.group(1)
    if re.search(r'secure\s*digital|\bSD\b|\bMMC\b', proto, re.IGNORECASE):
        return True
    return (removable.lower().startswith("removable")
            and bool(_CARD_READER_RE.search(model)))


def _parse_linux_lsblk(raw_output):
    """Parse ``lsblk -dbno NAME,MODEL,SIZE,TRAN`` into drives.

    ``-d`` keeps only whole devices (no partitions), ``-b`` makes
    SIZE an int (bytes), ``-n`` skips the header, ``-o`` selects
    exactly the columns we need.
    """
    out = []
    if not raw_output:
        return out
    for line in raw_output.strip().splitlines():
        # lsblk separates by whitespace, but MODEL can contain spaces.
        # The fixed-position scheme: NAME (1 col) MODEL (variable, may
        # be empty) SIZE (numeric) TRAN.  Easiest: split on whitespace
        # and pull NAME + SIZE + TRAN from known positions; MODEL is
        # everything between.
        fields = line.split()
        if len(fields) < 2:
            continue
        name = fields[0]
        # TRAN is always the last token, SIZE is the second-to-last
        # numeric token.  Walk back from the end to find SIZE.
        tran = ""
        size_idx = None
        for i in range(len(fields) - 1, 0, -1):
            tok = fields[i]
            if tok.isdigit():
                size_idx = i
                tran = (" ".join(fields[i + 1:])
                        if i + 1 < len(fields) else "")
                break
        if size_idx is None:
            continue
        try:
            size = int(fields[size_idx])
        except ValueError:
            continue
        model = " ".join(fields[1:size_idx]) or "(unknown model)"
        out.append(PhysicalDrive(
            device_path=f"/dev/{name}",
            model=model, size_bytes=size, bus_type=tran.upper()))
    return out


# ----------------------------------------------------------------------
# Per-platform enumerators
# ----------------------------------------------------------------------

def _powershell_exe():
    """Windows PowerShell by its full path: a PATH that has lost the
    WindowsPowerShell folder must not empty the drive picker (PAD-1556)."""
    root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or ""
    exe = os.path.join(root, "System32", "WindowsPowerShell", "v1.0",
                       "powershell.exe")
    return exe if root and os.path.isfile(exe) else "powershell"


def _powershell_get_disk():
    """The drives PowerShell's ``Get-Disk`` names; ``[]`` when it cannot
    be run, fails, times out or says nothing."""
    try:
        result = subprocess.run(
            [_powershell_exe(), "-NoProfile", "-Command",
             "Get-Disk | ForEach-Object { "
             "$n = $_.Number; $dl = ''; "
             "try { $dl = ((Get-Partition -DiskNumber $n "
             "-ErrorAction SilentlyContinue | "
             "Where-Object { $_.DriveLetter -match '[A-Za-z]' } | "
             "Select-Object -ExpandProperty DriveLetter) -join ',') } "
             "catch { }; "
             "'{0}|{1}|{2}|{3}|{4}' -f $n, $_.FriendlyName, "
             "$_.Size, $_.BusType, $dl }"],
            capture_output=True, text=True, timeout=15,
            creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return _parse_windows_get_disk(result.stdout)


# ---- WINDOWS, ASKED DIRECTLY (PAD-1556) -------------------------------
#
# ``Get-Disk`` is PowerShell's Storage module talking to Windows' storage
# management service.  On a PC where that answers nothing (the service
# disabled by a "debloat" tool, a damaged WMI store, PowerShell blocked by
# policy or off the PATH, a slow start past the timeout) the picker said
# "no drives found" with the SD card sitting in Explorer, and the card
# could only be written with another tool.  The disks themselves answer
# without any of that: open the PhysicalDriveN device with no access
# rights and ask it what it is, the way imaging tools do.

#: STORAGE_BUS_TYPE, spelled the way ``Get-Disk`` prints BusType.
_WIN_BUS_NAMES = {
    1: "SCSI", 2: "ATAPI", 3: "ATA", 4: "1394", 5: "SSA",
    6: "Fibre Channel", 7: "USB", 8: "RAID", 9: "iSCSI", 10: "SAS",
    11: "SATA", 12: "SD", 13: "MMC", 14: "Virtual",
    15: "File Backed Virtual", 16: "Spaces", 17: "NVMe", 18: "SCM",
    19: "UFS",
}

#: How many PhysicalDriveN numbers are tried.  Numbers have gaps (a
#: reader's empty slots, a disk unplugged since boot), so the walk does
#: not stop at the first one that is missing.
_WIN_MAX_DISKS = 64


def _descriptor_text(buf, offset):
    """The NUL-ended ASCII string at *offset* of a storage descriptor
    (0 = the device gave none), blanks collapsed."""
    if not offset or offset >= len(buf):
        return ""
    end = buf.find(b"\x00", offset)
    raw = buf[offset:end if end >= 0 else len(buf)]
    return " ".join(raw.decode("ascii", "replace").split())


def _parse_storage_descriptor(buf):
    """``(model, bus_type)`` out of a STORAGE_DEVICE_DESCRIPTOR: vendor
    and product joined the way Get-Disk's FriendlyName reads."""
    if len(buf) < 32:
        return "", ""
    vendor_off, product_off = struct.unpack_from("<II", buf, 12)
    (bus,) = struct.unpack_from("<I", buf, 28)
    vendor = _descriptor_text(buf, vendor_off)
    product = _descriptor_text(buf, product_off)
    model = " ".join(t for t in (vendor, product) if t)
    return model, _WIN_BUS_NAMES.get(bus, "")


def _merge_windows_drives(listed, native):
    """*listed* (PowerShell's, kept as they are) plus every drive of
    *native* it did not name, in disk-number order."""
    seen = {d.device_path.upper() for d in listed}
    extra = [d for d in native if d.device_path.upper() not in seen]
    if not extra:
        return list(listed)

    def number(d):
        m = re.search(r"(\d+)$", d.device_path)
        return int(m.group(1)) if m else 1 << 30
    return sorted(list(listed) + extra, key=number)


def _native_windows_drives():
    """Every physical disk Windows has, asked of the disks themselves -
    no PowerShell, no WMI, no Administrator.  A reader with no card in it
    is left out, as Get-Disk leaves it out.  ``[]`` on any failure."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create = k32.CreateFileW
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                           ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                           wintypes.HANDLE]
        create.restype = wintypes.HANDLE
        ioctl = k32.DeviceIoControl
        ioctl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p,
                          wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                          ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        ioctl.restype = wintypes.BOOL
        close = k32.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        drive_type = k32.GetDriveTypeW
        drive_type.argtypes = [wintypes.LPCWSTR]
        drive_type.restype = wintypes.UINT
        invalid = ctypes.c_void_p(-1).value
        share_rw, open_existing = 0x3, 3
        dev = "\\\\.\\"

        def opened(path):
            h = create(path, 0, share_rw, None, open_existing, 0, None)
            return None if (h is None or h == invalid) else h

        def ask(h, code, inbuf, outsize):
            out = ctypes.create_string_buffer(outsize)
            got = wintypes.DWORD(0)
            ok = ioctl(h, code, inbuf, len(inbuf) if inbuf else 0,
                       out, outsize, ctypes.byref(got), None)
            return out.raw[:got.value] if ok else None

        # Which letters sit on which disk (IOCTL_STORAGE_GET_DEVICE_NUMBER).
        letters = {}
        mask = k32.GetLogicalDrives()
        for i in range(26):
            if not mask & (1 << i):
                continue
            letter = chr(ord("A") + i)
            if drive_type(letter + ":\\") in (4, 5):
                continue                    # a network share, a CD drive
            h = opened(dev + letter + ":")
            if h is None:
                continue
            try:
                raw = ask(h, 0x002D1080, None, 12)
            finally:
                close(h)
            if raw and len(raw) >= 12:
                devtype, num, _part = struct.unpack("<III", raw[:12])
                if devtype == 7:            # FILE_DEVICE_DISK
                    letters.setdefault(num, []).append(letter)

        out = []
        for num in range(_WIN_MAX_DISKS):
            path = dev + "PHYSICALDRIVE%d" % num
            h = opened(path)
            if h is None:
                continue
            try:
                # IOCTL_DISK_GET_DRIVE_GEOMETRY_EX: DISK_GEOMETRY (24
                # bytes), then the disk's size.  Fails on an empty reader.
                geo = ask(h, 0x000700A0, None, 256)
                if not geo or len(geo) < 32:
                    continue
                (size,) = struct.unpack_from("<q", geo, 24)
                # IOCTL_STORAGE_QUERY_PROPERTY, StorageDeviceProperty.
                desc = ask(h, 0x002D1400, bytes(12), 1024) or b""
            finally:
                close(h)
            model, bus = _parse_storage_descriptor(desc)
            out.append(PhysicalDrive(
                device_path=path, model=model or "(unknown model)",
                size_bytes=max(size, 0), bus_type=bus,
                mount_label=" ".join(c + ":"
                                     for c in sorted(letters.get(num, [])))))
        return out
    except Exception:                                   # noqa: BLE001
        return []


def _list_physical_drives_windows():
    """PowerShell's list, with whatever it did not name (everything, when
    it answered nothing) filled in from the disks themselves."""
    return _merge_windows_drives(_powershell_get_disk(),
                                 _native_windows_drives())


def _list_physical_drives_macos():
    try:
        result = subprocess.run(
            ["diskutil", "list"],
            capture_output=True, text=True, timeout=15,
            creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    drives = _parse_macos_diskutil_list(result.stdout)
    # Backfill model + size via per-device diskutil info.  Slow-ish
    # (one subprocess per disk), but only a handful of disks on any
    # realistic system.
    out = []
    for d in drives:
        try:
            info = subprocess.run(
                ["diskutil", "info", d.device_path],
                capture_output=True, text=True, timeout=10,
                creationflags=_NO_WINDOW)
            model, size = _parse_macos_diskutil_info(info.stdout)
            sd = _parse_macos_sd_media(info.stdout)
        except (OSError, subprocess.SubprocessError):
            model, size, sd = None, None, False
        out.append(PhysicalDrive(
            device_path=d.device_path,
            model=model or d.model,
            size_bytes=size or 0,
            bus_type="SD" if sd else d.bus_type))
    return out


def _list_physical_drives_linux():
    try:
        result = subprocess.run(
            ["lsblk", "-dbno", "NAME,MODEL,SIZE,TRAN"],
            capture_output=True, text=True, timeout=10,
            creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return _parse_linux_lsblk(result.stdout)


#: How much of a USB stick's printed size a FAT32 install stick can count
#: on: sticks sold as "8 GB" hold a little under 8 x 10^9 bytes, and the
#: format takes its FAT tables and cluster slack out of that (PAD-1314).
_STICK_USABLE = 0.95


def stick_class(n):
    """The smallest stick size (GB, as printed on the packaging: 1, 2, 4,
    8 ...) whose files room holds *n* bytes, or None for no size."""
    if not n:
        return None
    gb = 1
    while n > gb * 10 ** 9 * _STICK_USABLE:
        gb *= 2
    return gb


def stick_words(n, noun="stick"):
    """'a 4 GB stick or larger' / 'an 8 GB ...' for *n* bytes (PAD-1314)."""
    gb = stick_class(n)
    return "%s %d GB %s or larger" % ("an" if str(gb)[0] == "8" else "a",
                                       gb, noun)


def list_physical_drives():
    """Enumerate physical drives on the current platform.

    Returns a list of :class:`PhysicalDrive`, possibly empty.  Errors
    from the per-platform helpers are swallowed so a broken
    enumerator never crashes the GUI — at worst the dropdown shows
    "No drives found".
    """
    if sys.platform == "win32":
        return _list_physical_drives_windows()
    if sys.platform == "darwin":
        return _list_physical_drives_macos()
    return _list_physical_drives_linux()


# Above this size an external drive is almost certainly a backup
# SSD/HDD, not a game SD card — Spike 2 cards top out well under this.
# Used by the SD-card picker so a multi-TB Sabrent never gets auto-
# selected as the write target just because it's the biggest external.
_SD_CARD_MAX_BYTES = 128 * 1024 ** 3  # 128 GB

# Model-string hints that a drive is a memory-card reader.  ``CRW`` =
# "card reader/writer" (e.g. "Generic- USB3.0 CRW -SD"); the trailing
# "-SD" matches the bare ``sd`` token.  ``\bsd\b`` will NOT match inside
# "SSD" (no word boundary), so backup SSDs don't trip this.
_CARD_READER_RE = re.compile(
    r'\b(micro\s*sd|sdhc|sdxc|sdcard|sd|mmc|crw|card\s*reader|'
    r'card\s*writer|cardreader)\b',
    re.IGNORECASE)


def _looks_like_card_reader(d):
    """True if *d* is plausibly a memory-card reader / SD card."""
    if d.bus_type.upper() in ("SD", "MMC"):
        return True
    return bool(_CARD_READER_RE.search(d.model or ""))


# Model-string hints that a drive is a real disk (solid-state or spinning),
# not a thumb stick.  On the JJP install-stick workflow the drives sitting
# next to the stick are exactly the game SSD and backup disks, so anything
# advertising itself as one must never be the auto-selected format target.
_DISK_MODEL_RE = re.compile(
    r'(\bSSD\b|\bNVME\b|SOLID[\s-]?STATE|\bHDD\b|HARD\s*DIS[KC])',
    re.IGNORECASE)


def _looks_like_disk(d):
    """True if *d* is obviously an SSD/HDD rather than a stick/card."""
    if d.bus_type.upper() == "NVME":
        return True
    return bool(_DISK_MODEL_RE.search(d.model or ""))


def _pick_usb_stick(drives, externals):
    """Auto-pick heuristic for a USB *install stick* (JJP's stick maker).

    Strictest of the kinds, because the pick is a FORMAT target: only a
    stick-sized external that does not look like an SSD/HDD is ever
    auto-selected.  When nothing qualifies this returns ``(None, ...)``
    even though drives exist — the dropdown still lists them for a manual
    pick, but nothing is pre-selected (David: the stick maker must not
    default to an obvious SSD).
    """
    sticks = [d for d in externals
              if not _looks_like_disk(d)
              and d.size_bytes and d.size_bytes <= _SD_CARD_MAX_BYTES]
    if sticks:
        best = min(sticks, key=lambda d: d.size_bytes)
        if len(sticks) == 1:
            return (best, "high",
                    f"found one USB-stick-sized drive — using "
                    f"{best.device_path}")
        others = [d.device_path for d in sticks if d is not best]
        return (best, "low",
                f"several stick-sized drives connected — picked the "
                f"smallest ({best.device_path}); also seen: "
                f"{', '.join(others)}")
    return (None, "low",
            "no USB stick found — every connected drive is large or looks "
            "like an SSD/HDD, so nothing was auto-selected. Connect the "
            "stick and click Refresh, or pick manually.")


# ---- WHAT IS ON A DRIVE (PAD-305) -------------------------------------
#
# A flash that picked a drive by its SIZE wrote a Godzilla image over a
# 30.8 GB SanDisk USB stick sitting beside the 31.9 GB SD card it was meant
# for: the card reader's model ("NORELSYS 1081CS1") names no reader, so the
# "smallest external" fallback chose the stick.  A Stern Spike 2 card says
# what it is without Administrator: its FAT boot partition is mounted (H:)
# and holds the kernel (``zImage``) and a ``stern-*.dtb``.

#: Volume entries that say nothing about what a drive is for.
_VOLUME_NOISE = {"system volume information", "$recycle.bin", ".spotlight-v100",
                 ".fseventsd", ".trashes"}


def mounted_root(d):
    """The folder *d*'s mounted volume is reachable at (the drive letter's
    root on Windows, the mount point elsewhere), or ``None`` when it has
    none."""
    lab = (getattr(d, "mount_label", "") or "").strip()
    if not lab:
        return None
    if len(lab) > 3 and os.path.isdir(lab):
        return lab                      # a mount point (macOS / Linux)
    if sys.platform == "win32":
        root = lab.split(",")[0].strip().rstrip("\\").rstrip(":") + ":\\"
    else:
        root = lab
    return root if os.path.isdir(root) else None


def volume_entries(d):
    """The names at the top of *d*'s mounted volume (noise left out),
    sorted; ``None`` when there is no readable volume."""
    root = mounted_root(d)
    if root is None:
        return None
    try:
        names = os.listdir(root)
    except OSError:
        return None
    return sorted((n for n in names if n.lower() not in _VOLUME_NOISE),
                  key=str.lower)


def holds_stern_boot(d):
    """True when *d* is a Stern Spike 2 SD card: its mounted boot
    partition holds ``zImage`` and a ``stern-*.dtb``."""
    names = volume_entries(d)
    if not names:
        return False
    low = [n.lower() for n in names]
    return "zimage" in low and any(n.startswith("stern-") and n.endswith(".dtb")
                                   for n in low)


def describe_contents(d, limit=5):
    """One phrase saying what is on *d* now, for the erase question."""
    if holds_stern_boot(d):
        return "a Stern pinball SD card (its boot partition is %s)" % (
            (d.mount_label or "").split(",")[0].strip())
    names = volume_entries(d)
    if names is None:
        return "no volume Windows can read (unformatted, or a card PAD wrote)"
    if not names:
        return "an empty volume (%s)" % (d.mount_label or "").strip()
    more = len(names) - limit
    return "files: %s%s" % (", ".join(names[:limit]),
                            " and %d more" % more if more > 0 else "")


def _pick_sd_card(drives, externals):
    """Auto-pick heuristic for plugins whose medium is a small SD card.

    Spike 2 (Stern) ships on an SD card — small removable media, often
    in a USB card reader sitting alongside large backup SSDs.  Picking
    the *largest* external (the JJP heuristic) is actively dangerous
    here: it'll default the write target to a 4 TB backup drive.  So:

      * exactly one card-reader-looking drive → high confidence
      * the smallest SD-card-sized external   → low confidence
      * nothing card-sized                     → low confidence, and a
        loud "connect the card and Refresh" so we never auto-trust a
        big drive as the write target.
    """
    # A drive that IS a Stern card (its boot partition says so) beats any
    # guess from model names or sizes.
    cards = [d for d in externals if holds_stern_boot(d)]
    if len(cards) == 1:
        d = cards[0]
        return (d, "high",
                f"found the Stern SD card (its boot partition is "
                f"{(d.mount_label or '').split(',')[0].strip()}) - using "
                f"{d.device_path}")
    if len(cards) > 1:
        return (None, "low",
                "more than one Stern SD card is connected - pick the one "
                "to write")
    readers = [d for d in externals if _looks_like_card_reader(d)]
    if len(readers) == 1:
        d = readers[0]
        return (d, "high",
                f"detected an SD-card reader — using {d.device_path}")
    if len(readers) > 1:
        best = min(readers, key=lambda d: d.size_bytes or 1 << 62)
        others = [d.device_path for d in readers if d is not best]
        return (best, "low",
                f"multiple card readers connected — picked the smallest "
                f"({best.device_path}); also seen: {', '.join(others)}")

    # No obvious reader.  An SD card is small, so prefer the smallest
    # external under the card-size ceiling — never the biggest.
    small = [d for d in externals
             if d.size_bytes and d.size_bytes <= _SD_CARD_MAX_BYTES]
    if small:
        best = min(small, key=lambda d: d.size_bytes)
        only_one = len(small) == 1 and len(externals) == 1
        if only_one:
            return (best, "high",
                    f"only one SD-card-sized drive is connected — "
                    f"using {best.device_path}")
        return (best, "low",
                f"picked the smallest external ({best.device_path}, "
                f"{best.size_bytes / 1e9:.1f} GB) as the likely SD card — "
                f"confirm it's the card before writing")

    # No external at all: what is left is the computer's own disks, never
    # the card (PAD-1887: a Mac's own SSD was pre-selected and flashed).
    if not externals:
        return (None, "low",
                "no SD card found - put the card in (or connect its reader) "
                "and click Refresh")
    # Every external is large (or sizeless): almost certainly NOT the
    # card.  Tentatively select the smallest, but be loud about it so
    # the user plugs the card in rather than writing to a backup drive.
    best = min(externals, key=lambda d: d.size_bytes or 1 << 62)
    return (best, "low",
            f"no SD-card-sized drive found — connect the SD card (or its "
            f"reader) and click Refresh. Tentatively selected the smallest "
            f"drive ({best.device_path}); verify before writing.")


def visible_drives(drives, prefer="ssd", keep=()):
    """Drives to show in the picker dropdown for a given medium.

    For small-SD-card media (Stern Spike 2) the user's multi-TB backup
    SSDs are never the write target, so hiding everything well above an
    SD card's size keeps the dropdown short and the right card easy to
    spot.  For large-SSD media (JJP) every drive stays — the game disk
    *is* a big removable SSD.

    *keep* is an iterable of drives that must remain visible regardless
    of size (typically the auto-picked best, so the selection always
    exists in the dropdown).  If filtering would hide every drive — e.g.
    only large disks are connected — the full list is returned so the
    user can still pick manually.
    """
    keep_set = set(keep)
    if prefer == "usb_stick":
        # Install-stick targets: additionally hide obvious SSDs/HDDs (the
        # game SSD / backup disks) — they're format targets here, not
        # read targets.  Same "never leave the list empty" fallback.
        sticks = [d for d in drives
                  if d in keep_set
                  or (not _looks_like_disk(d)
                      and (not d.size_bytes
                           or d.size_bytes <= _SD_CARD_MAX_BYTES))]
        return sticks or list(drives)
    if prefer != "sd_card":
        return list(drives)
    small = [d for d in drives
             if d in keep_set
             or not d.size_bytes
             or d.size_bytes <= _SD_CARD_MAX_BYTES]
    return small or list(drives)


def pick_best_game_ssd(drives, prefer="ssd"):
    """Return the drive most likely to be the game medium, or None.

    Game media are removable — users pull the SSD/SD out of the machine
    and plug it into their PC.  The heuristic depends on *prefer*:

      * ``"ssd"`` (default, JJP) — a large removable SSD; prefer USB
        external and, among several, the largest.
      * ``"sd_card"`` (Stern Spike 2) — a small SD card in a reader;
        prefer a card reader / the smallest external, and never high-
        confidence-select a multi-TB drive.  See :func:`_pick_sd_card`.

    Returns ``(drive, confidence, reason)`` where ``confidence`` is
    "high" / "low" and ``reason`` is one short sentence suitable
    for the console log.  Returns ``(None, None, None)`` if no
    drives were found at all.
    """
    if not drives:
        return None, None, None

    # Card readers can present as bus type SD/MMC, not just USB.
    externals = [d for d in drives
                 if d.bus_type.upper() in ("USB", "SD", "MMC")]
    if prefer == "usb_stick":
        return _pick_usb_stick(drives, externals)
    if prefer == "sd_card":
        return _pick_sd_card(drives, externals)

    if len(externals) == 1:
        d = externals[0]
        return (d, "high",
                f"only one external (USB) drive is connected — "
                f"using {d.device_path}")
    if len(externals) > 1:
        # Multiple externals — pick the largest, flag ambiguity.
        best = max(externals, key=lambda d: d.size_bytes)
        others = [d.device_path for d in externals if d is not best]
        return (best, "low",
                f"multiple external drives connected — picked the "
                f"largest ({best.device_path}); also seen: "
                f"{', '.join(others)}")

    # No externals — fall back to the largest internal so the user
    # at least has a sensible default to override.  Confidence is
    # explicitly low because this is almost certainly the system
    # disk and the user needs to confirm.
    best = max(drives, key=lambda d: d.size_bytes)
    return (best, "low",
            f"no external/USB drives connected — guessed at the "
            f"largest internal ({best.device_path}). Connect the "
            f"game SSD via USB and click Refresh.")
