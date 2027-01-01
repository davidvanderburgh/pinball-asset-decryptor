#!/usr/bin/env python3
"""boxview.py - the desktop window of a boxed game (PAD-2523).

    boxview.py --rig ap --box /var/tmp/pad_ap/box0 --slot 0 --title "Houdini"

A boxed game (box.sh) draws on a hidden display inside its container, so that
nothing it holds reaches the desktop: that is what lets it be frozen, saved and
loaded.  Its display keeps its picture in a file (Xvfb -fbdir, an XWD file);
this shows that file in a window, sends the window's keys to the game's
switches through the rig's own ctl.sh, and stops the game when it is closed.
It ends with the box.
"""
import argparse
import ctypes as C
import json
import os
import re
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(TOOLS, "ap_emu"), os.path.join(TOOLS, "cgc_emu")]
import gamekeys                                          # noqa: E402

#: a window no wider than this to start with; it can be resized
WIDE = 1280


class Fb:
    """The hidden display's picture: an XWD file the X server maps."""

    def __init__(self, path):
        self.path = path
        self.f = None

    def head(self):
        if self.f is None:
            self.f = open(self.path, "rb", buffering=0)
        self.f.seek(0)
        raw = self.f.read(100)
        if len(raw) < 100:
            return None
        h = struct.unpack(">25I", raw)
        w, ht, pitch, off = h[4], h[5], h[12], h[0] + h[19] * 12
        if h[1] != 7 or h[11] != 32 or not w:
            return None
        return w, ht, pitch, off

    def read(self, size=None):
        """(width, height, pitch, the 32-bit pixels) of the game's part."""
        h = self.head()
        if h is None:
            return None
        w, ht, pitch, off = h
        if size:
            w, ht = min(w, size[0]), min(ht, size[1])
        self.f.seek(off)
        raw = self.f.read(pitch * ht)
        return (w, ht, pitch, raw) if len(raw) == pitch * ht else None


def find(rigs):
    """The picture file in whichever of the rig's run folders has one."""
    for r in rigs:
        p = os.path.join(r, "fbx", "Xvfb_screen0")
        if os.path.exists(p):
            return r, p
    return None


def game_size(rig):
    """What part of the hidden display the game draws on: (width, height) from
    the rig's own note, or from the windows its log says the game opened."""
    for name in ("window", "screen"):
        try:
            with open(os.path.join(rig, name), encoding="ascii") as f:
                w, _, h = f.read().strip().partition("x")
            return int(w), int(h)
        except (OSError, ValueError):
            continue
    try:
        with open(os.path.join(rig, "rig.log"), encoding="utf-8", errors="replace") as f:
            log = f.read()
    except OSError:
        return None
    w = h = 0
    for m in re.finditer(r"(?: window: |^video: )(\d+)x(\d+)[+@](\d+)[+,](\d+)", log, re.M):
        a, b, x, y = (int(v) for v in m.groups())
        if x < 2560:                        # one parked off-screen is not seen
            w, h = max(w, x + a), max(h, y + b)
    return (w, h) if w else None


def drawn(pic, least=(1920, 1080)):
    """How far the picture reaches: for a rig that notes no size."""
    w, h, pitch, raw = pic
    right, low = least
    for y in range(0, h, 4):
        row = raw[y * pitch:y * pitch + w * 4].rstrip(b"\0")
        if row:
            low, right = max(low, y + 4), max(right, (len(row) + 3) // 4)
    return min(w, (right + 15) // 16 * 16), min(h, (low + 7) // 8 * 8)


class Board:
    """The rig's ctl.sh --stream, opened again when a save has cut it."""

    def __init__(self, cmd):
        self.cmd = cmd
        self.p = None

    def ask(self, line):
        for _attempt in (1, 2):
            try:
                if self.p is None or self.p.poll() is not None:
                    self.p = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                              stderr=subprocess.DEVNULL, text=True, bufsize=1)
                self.p.stdin.write(line + "\n")
                self.p.stdin.flush()
                reply = self.p.stdout.readline()
                if reply:
                    return reply.strip()
            except OSError:
                pass
            self.p = None
        return ""


def keymap_from_dp(table):
    """Dutch Pinball's table names each switch's own key; one key may hold two
    switches (a flipper and its upper flipper)."""
    sys.path.insert(0, os.path.join(TOOLS, "dp_emu"))
    from dppf import key_codes
    with open(table, encoding="utf-8") as f:
        rows = json.load(f)["switches"]
    ns = {}
    for s in rows:
        if s.get("key"):
            ns.setdefault(s["key"], []).append(s["n"])
    return [{"codes": key_codes(k), "ns": n, "action": None} for k, n in ns.items() if key_codes(k)]


def keymap(rig_name, rig):
    try:
        if rig_name == "bof":
            with open(os.path.join(rig, "title"), encoding="utf-8") as f:
                return gamekeys.keymap_from_bof(f.read().strip())
        table = os.path.join(rig, "switches.json")
        if rig_name == "dp":
            return keymap_from_dp(table)
        return gamekeys.keymap_from_table(table)
    except (OSError, ValueError, KeyError, ImportError) as e:
        print("boxview: no keys: %s" % e, flush=True)
        return []


def box_alive(box):
    try:
        with open(os.path.join(box, "game.pid"), encoding="ascii") as f:
            pid = int(f.read())
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return b"boxinit.sh" in f.read()
    except (OSError, ValueError):
        return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rig", required=True)
    ap.add_argument("--box", required=True)
    ap.add_argument("--slot", default=os.environ.get("PAD_SLOT") or "0")
    ap.add_argument("--title", default="Pinball")
    a = ap.parse_args(argv)
    import cgcview                                       # SDL by ctypes, the key names
    with open(os.path.join(a.box, "boxed"), encoding="utf-8") as f:
        rigs = f.read().split("\n")[1:]
    env = dict(os.environ, PAD_SLOT=str(a.slot))
    here = os.path.join(TOOLS, a.rig + "_emu")
    pic = None
    while pic is None:
        if not box_alive(a.box):
            return 0
        got = find(rigs)
        if got:
            rig, path = got
            fb, size = Fb(path), game_size(rig)
            pic = fb.read(size)
            if pic and not size:
                size = drawn(pic)
                pic = fb.read(size)
        if pic is None:
            time.sleep(0.1)
    w, h, pitch, raw = pic
    os.environ.setdefault("SDL_VIDEODRIVER", "x11")
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    lib = cgcview.sdl()
    if lib.SDL_Init(0x20):
        print("boxview: no window: %s" % lib.SDL_GetError().decode(), flush=True)
        return 1
    lib.SDL_SetHint(b"SDL_RENDER_DRIVER", b"software")
    lib.SDL_SetHint(b"SDL_RENDER_SCALE_QUALITY", b"1")
    centre, ww = 0x2FFF0000, min(w, WIDE)
    win = lib.SDL_CreateWindow(a.title.encode(), centre, centre, ww, h * ww // w, 0x4 | 0x20)
    ren = win and lib.SDL_CreateRenderer(win, -1, 0x1)
    tex = ren and lib.SDL_CreateTexture(ren, 0x16161804, 1, w, h)       # RGB888 (32 bit), streaming
    if not tex:
        print("boxview: no window: %s" % lib.SDL_GetError().decode(), flush=True)
        return 1
    lib.SDL_RenderSetLogicalSize(ren, w, h)
    board = Board(["bash", os.path.join(here, "ctl.sh"), "--stream"])
    os.environ["PAD_SLOT"] = str(a.slot)
    keys = gamekeys.Keys(keymap(a.rig, rig), board, say=lambda t: print("boxview: " + t, flush=True))
    print("boxview: window %dx%d, %d keys" % (w, h, len(keys.keymap)), flush=True)
    keys.rewinds(os.path.join(a.box, "rewind"))
    ev = C.create_string_buffer(64)
    check, closed, shown, draw = 0.0, False, None, True
    while not closed:
        while lib.SDL_PollEvent(ev):
            kind = struct.unpack_from("<I", ev.raw, 0)[0]
            if kind == 0x100:                                   # SDL_QUIT
                closed = True
            elif kind == 0x200:                                 # a window event
                draw = True
                if ev.raw[12] == 14:                            # close
                    closed = True
                elif ev.raw[12] == 13:                          # focus lost
                    keys.release_all()
            elif kind in (0x300, 0x301) and not ev.raw[13]:     # a key, not its repeat
                keys.key(cgcview.SCANCODES.get(struct.unpack_from("<i", ev.raw, 16)[0], ""), kind == 0x300)
        keys.look()
        now = time.monotonic()
        if now >= check:
            check = now + 0.5
            if not box_alive(a.box):
                break
            if not keys.keymap:                 # some rigs write their table after the start
                keys.keymap = keymap(a.rig, rig)
        try:
            pic = fb.read(size)
        except OSError:
            pic = fb.f = None
        if pic and pic[:3] == (w, h, pitch) and pic[3] != shown:
            shown, draw = pic[3], True
            lib.SDL_UpdateTexture(tex, None, shown, pitch)
        if draw:
            draw = False
            lib.SDL_RenderClear(ren)
            lib.SDL_RenderCopy(ren, tex, None, None)
            lib.SDL_RenderPresent(ren)
        time.sleep(0.015)
    keys.release_all()
    lib.SDL_DestroyWindow(win)
    lib.SDL_Quit()
    if closed and box_alive(a.box):
        subprocess.Popen(["bash", os.path.join(here, "killgame.sh")], env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
