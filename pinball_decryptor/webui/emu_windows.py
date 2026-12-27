"""Bringing the emulator's own windows in front of the app (PAD-2554): the game's picture and the virtual playfield.

The playfield is a Windows program's window and takes :func:`tabs.emulate_ap.raise_window`'s recipe. The game's window
is a Linux one that WSLg shows, and moving such a window from outside broke dragging it (padglhost.c says so), so it is
only given the focus: Windows allows that while this app has it, as it does just after a press in it."""
import sys

GAME_END = " - Stern Spike 2 emulator"
FIELD_END = " - virtual playfield"


def pick(titles, end):
    """The one of ``titles`` that ends so: a run of the app's own before one that is labelled for somebody else."""
    got = [t for t in titles if t.endswith(end) and not t.endswith("]" + end)]      # "]": a game's second display
    return min(got, key=lambda t: t.startswith("[rig")) if got else None


def visible():
    """{title: handle} of the windows on the desktop."""
    if sys.platform != "win32":     # parity: the other systems have no such call, the windows open in front there
        return {}
    import ctypes
    from ctypes import wintypes
    u, out = ctypes.windll.user32, {}
    buf, cls = ctypes.create_unicode_buffer(512), ctypes.create_unicode_buffer(256)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _lp):
        if u.IsWindowVisible(h):
            u.GetWindowTextW(h, buf, 512)
            u.GetClassNameW(h, cls, 256)
            if buf.value and not cls.value.startswith("Windows.Internal.Shell."):
                out.setdefault(buf.value, h)
        return True
    u.EnumWindows(each, 0)
    return out


def _focus(h):
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    if u.IsIconic(wintypes.HWND(h)):
        u.ShowWindow(wintypes.HWND(h), 9)                   # SW_RESTORE
    u.SetForegroundWindow(wintypes.HWND(h))


def to_front():
    """The game's window and the playfield's in front. Which were there: {"game": bool, "field": bool}, or None where
    this app cannot tell."""
    if sys.platform != "win32":     # parity: as visible()
        return None
    from .tabs.emulate_ap import raise_window
    there = visible()
    game, field = pick(there, GAME_END), pick(there, FIELD_END)
    if game:
        _focus(there[game])
    if field:
        raise_window(field)
    return {"game": bool(game), "field": bool(field)}
