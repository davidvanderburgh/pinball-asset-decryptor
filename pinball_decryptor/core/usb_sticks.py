"""The USB sticks plugged into this computer, for writing files onto one
(PAD-1943: the Key Server tab's machine setup stick picks the stick itself,
not a folder).

``list_sticks()`` -> ``[Stick]``: each one a mounted volume on a USB or SD
disk, with the folder to write to (``E:\\`` / ``/Volumes/NAME``), its name,
size and format.  Never raises; ``[]`` when it cannot tell.
"""

import os
import sys
from dataclasses import dataclass

FAT = ("FAT32", "FAT", "VFAT", "MSDOS", "FAT16")
STICK_BUSES = ("USB", "SD", "MMC")


@dataclass(frozen=True)
class Stick:
    path: str          # where its files go: "E:\\", "/Volumes/KEYS"
    name: str = ""     # the volume's own label, "" when it has none
    size: int = 0      # bytes, 0 if unknown
    fs: str = ""       # "FAT32", "exFAT", "NTFS", "" if unknown

    @property
    def fat(self):
        return self.fs.upper() in FAT

    @property
    def label(self):
        """One line for a picker: 'E: SANDISK (7.6 GB, FAT32)'."""
        where = self.path.rstrip("\\/") if os.name == "nt" else self.path
        head = where + ("  " + self.name if self.name and os.name == "nt" else "")
        bits = [b for b in ("%.1f GB" % (self.size / 1e9) if self.size else "",
                            self.fs) if b]
        return head + (" (%s)" % ", ".join(bits) if bits else "")


def _windows_volume(root):
    """(name, size, fs) of the volume at *root* ("E:\\")."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    name = ctypes.create_unicode_buffer(261)
    fs = ctypes.create_unicode_buffer(261)
    serial, maxlen, flags = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
    ok = k32.GetVolumeInformationW(
        ctypes.c_wchar_p(root), name, 261, ctypes.byref(serial),
        ctypes.byref(maxlen), ctypes.byref(flags), fs, 261)
    if not ok:
        return None                 # no medium in it, or unreadable
    total = ctypes.c_ulonglong(0)
    k32.GetDiskFreeSpaceExW(ctypes.c_wchar_p(root), None,
                            ctypes.byref(total), None)
    return name.value, int(total.value), fs.value


def _windows_sticks():
    from . import drives
    letters = set()
    for d in drives._native_windows_drives():
        if d.bus_type.upper() in STICK_BUSES:
            letters.update(l.rstrip(":").upper()
                           for l in (d.mount_label or "").split())
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        mask = k32.GetLogicalDrives()
        for i in range(26):
            letter = chr(ord("A") + i)
            # DRIVE_REMOVABLE: a stick whose disk did not answer above
            if mask & (1 << i) and k32.GetDriveTypeW(
                    ctypes.c_wchar_p(letter + ":\\")) == 2:
                letters.add(letter)
    except Exception:                                      # noqa: BLE001
        pass
    out = []
    for letter in sorted(letters):
        root = letter + ":\\"
        try:
            vol = _windows_volume(root)
        except Exception:                                  # noqa: BLE001
            vol = None
        if vol:
            out.append(Stick(root, vol[0], vol[1], vol[2]))
    return out


def _mounts():
    """{mount point: fs type} from /proc/mounts (Linux)."""
    out = {}
    try:
        with open("/proc/mounts", encoding="utf-8", errors="replace") as f:
            for ln in f:
                parts = ln.split()
                if len(parts) >= 3:
                    out[parts[1].replace("\\040", " ")] = parts[2]
    except OSError:
        pass
    return out


def _unix_sticks():
    if sys.platform == "darwin":
        bases = ["/Volumes"]
    else:
        user = os.environ.get("USER") or ""
        bases = ["/media/" + user, "/run/media/" + user, "/media"]
    fstypes = {} if sys.platform == "darwin" else _mounts()
    out, seen = [], set()
    for base in bases:
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for n in names:
            path = os.path.join(base, n)
            try:
                if not os.path.ismount(path) or os.path.realpath(path) == "/":
                    continue
                st = os.statvfs(path)
            except OSError:
                continue
            if path in seen:
                continue
            seen.add(path)
            fs = fstypes.get(path, "")
            out.append(Stick(path, n, st.f_blocks * st.f_frsize,
                             "FAT32" if fs.lower() == "vfat" else fs))
    return out


def list_sticks():
    try:
        return _windows_sticks() if sys.platform == "win32" else _unix_sticks()
    except Exception:                                      # noqa: BLE001
        return []
