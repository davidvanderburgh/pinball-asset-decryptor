"""Keeping a tray icon on the taskbar when its program's path changes (PAD-1961).

The key server and the pages icon both use it. It loads nothing but the standard library and the settings folder, so
the pages icon stays small."""
import json
import os
import re
import sys
import time

from . import config

NOTIFY_KEY = r"Control Panel\NotifyIconSettings"


def _icon_records(winreg):
    """Windows 11's record of each tray icon it has seen: (subkey name,
    ExecutablePath, InitialTooltip, IsPromoted or None)."""
    out = []
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, NOTIFY_KEY)
    except OSError:
        return out
    with root:
        i = 0
        while True:
            try:
                name = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(root, name) as k:
                    vals = {}
                    for v in ("ExecutablePath", "InitialTooltip",
                              "IsPromoted"):
                        try:
                            vals[v] = winreg.QueryValueEx(k, v)[0]
                        except OSError:
                            vals[v] = None
            except OSError:
                continue
            out.append((name, str(vals["ExecutablePath"] or ""),
                        str(vals["InitialTooltip"] or ""), vals["IsPromoted"]))
    return out


def _same_exe(record_path, exe):
    """Windows writes the path with a known folder's id in front of it
    ({6D809377-...}\\Pinball Asset Decryptor\\...): compare what follows."""
    tail = re.sub(r"^\{[0-9A-Fa-f-]+\}", "", record_path)
    return bool(tail) and os.path.normcase(exe).endswith(os.path.normcase(tail))


#: the key server's tray icon as the user last left it: shown or not, and the
#: executable it was for (PAD-1961)
ICON_FILE = os.path.join(os.path.dirname(config.SETTINGS_FILE),
                         "key_server_icon.json")


def load_icon_choice(path=None):
    try:
        with open(path or ICON_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) and data.get("exe") else None
    except (OSError, ValueError):
        return None


def save_icon_choice(exe, shown, path=None):
    path = path or ICON_FILE
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"exe": exe, "shown": bool(shown)}, f)
        os.replace(tmp, path)
    except OSError:
        pass


def icon_to_promote(records, exe, tooltip, choice=None):
    """The record of *exe*'s icon to mark shown, or None.

    Windows keeps "shown" per executable path, so a new path is a new icon,
    hidden.  *choice* is the user's last one (:func:`load_icon_choice`): it
    was "shown" for another path, so show it at this one too.  Without one
    (a key server from before PAD-1961 kept none) the key server's icons at
    other paths say: shown at some (an older exe name, a .old folder) and
    hidden at none.  The same path is Windows' own business either way: it
    kept the user's choice for it."""
    ours = [r for r in records if r[2] == tooltip]
    mine = [r for r in ours if _same_exe(r[1], exe)]
    if len(mine) != 1 or mine[0][3] == 1:
        return None
    if choice is not None:
        if os.path.normcase(str(choice.get("exe"))) == os.path.normcase(exe):
            return None
        return mine[0][0] if choice.get("shown") else None
    others = [r[3] for r in ours if not _same_exe(r[1], exe)]
    if 1 in others and 0 not in others:
        return mine[0][0]
    return None


def keep_icon_shown(tooltip, exe=None, wait=60.0, winreg=None, path=None,
                    stop=None, every=30.0):
    """PAD-1961: David showed the key server's icon on the taskbar, and it
    went back into the hidden icons whenever its executable path changed
    (the .old folder an update renames, PAD-1949's new exe name), because
    Windows keeps that choice per path.  Carry "shown" over to this path,
    then keep noting what the user picks for it (every *every* seconds
    until *stop* is set; once without *stop*).  Explorer makes the record
    when the icon first appears, so wait for it.  True when it marked it.

    It cannot be read off the record alone: Explorer writes IsPromoted=0 for
    a live icon by itself, so a 0 is not always the user's choice."""
    if sys.platform != "win32" and winreg is None:
        return False
    if winreg is None:
        import winreg
    exe = os.path.abspath(exe or sys.executable)
    end = time.time() + wait

    def mine(records):
        got = [r for r in records if r[2] == tooltip and _same_exe(r[1], exe)]
        return got[0] if len(got) == 1 else None

    while True:
        records = _icon_records(winreg)
        if mine(records):
            break
        if time.time() >= end:
            return False
        time.sleep(2.0)
    marked = False
    name = icon_to_promote(records, exe, tooltip, load_icon_choice(path))
    if name:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                NOTIFY_KEY + "\\" + name, 0,
                                winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "IsPromoted", 0, winreg.REG_DWORD, 1)
            marked = True
        except OSError:
            pass
    while True:
        rec = mine(_icon_records(winreg))
        if rec:
            save_icon_choice(exe, rec[3] == 1, path)
        if stop is None or stop.wait(every):
            return marked
