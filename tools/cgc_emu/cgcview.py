#!/usr/bin/env python3
"""cgcview.py --rig cgc|cgcpf|pedretti --slot N [--title T] - the game's picture in a
window, for both Chicago Gaming rigs and Pedretti's.

The game draws into a file (cgcshim.so's $CGC_RIG/fb, pfshim.so's io/fb.bin);
this shows that file, and gives the window the switch window's keys
(switches.json's keymap): on the machine every input is a switch, so the game
itself knows no keys.  Pulp Fiction's picture is the machine's service
monitor, painted a slice at a time over its three buffers: they are laid over
each other, as shot.py does.

It ends when the game does; closing it stops the game (killgame.sh), as
closing any other game's window does.  SDL2 through ctypes, drawn by the CPU.
"""
import argparse
import ctypes as C
import json
import os
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(TOOLS, "ap_emu"))
import cgcboard  # noqa: E402
import gamekeys  # noqa: E402

KILL = {"cgc": os.path.join(HERE, "killgame.sh"),
        "cgcpf": os.path.join(TOOLS, "cgcpf_emu", "killgame.sh"),
        "pedretti": os.path.join(TOOLS, "pedretti_emu", "killgame.sh")}
#: SDL scancode -> the browser's KeyboardEvent.code (the keymap's names)
SCANCODES = {40: "Enter", 41: "Escape", 42: "Backspace", 43: "Tab", 44: "Space", 45: "Minus",
             46: "Equal", 72: "Pause", 79: "ArrowRight", 80: "ArrowLeft", 81: "ArrowDown",
             82: "ArrowUp", 86: "NumpadSubtract", 87: "NumpadAdd", 88: "NumpadEnter",
             39: "Digit0", 98: "Numpad0", 224: "ControlLeft", 225: "ShiftLeft", 226: "AltLeft",
             228: "ControlRight", 229: "ShiftRight", 230: "AltRight"}
SCANCODES.update({4 + i: "Key" + chr(65 + i) for i in range(26)})
SCANCODES.update({30 + i: "Digit%d" % (i + 1) for i in range(9)})
SCANCODES.update({58 + i: "F%d" % (i + 1) for i in range(12)})
SCANCODES.update({89 + i: "Numpad%d" % (i + 1) for i in range(9)})


class Fb:
    """The frame-buffer file: .tick() changes with every frame, .read() is
    (w, h, pitch, RGB565 bytes)."""

    def __init__(self, rig, folder):
        self.pf = rig == "cgcpf"
        self.path = os.path.join(folder, "io", "fb.bin") if self.pf else os.path.join(folder, "fb")
        self.f = None

    def head(self):
        if self.f is None:
            self.f = open(self.path, "rb", buffering=0)
        self.f.seek(0)
        h = self.f.read(128)
        if self.pf:
            if h[:4] != b"PFFB":
                return None
            w, ht, pitch, bpp, front, count, nbuf = struct.unpack_from("<7I", h, 4)
            offs = list(struct.unpack_from("<8I", h, 32)[:min(nbuf, 8)])
            return (w, ht, pitch, bpp, front, count, offs) if front and w and bpp == 16 else None
        if h[:4] != b"CGCF":
            return None
        w, ht, pitch, bpp, front, count, nbuf, _size = struct.unpack_from("<8I", h, 4)
        offs = struct.unpack_from("<%dI" % max(1, min(nbuf, 8)), h, 36)
        if not w or bpp != 16 or front >= len(offs):
            return None
        return w, ht, pitch, bpp, offs[front], count, []

    def tick(self):
        try:
            h = self.head()
        except OSError:
            self.f = None
            return None
        return h and h[5]

    def buf(self, off, n):
        self.f.seek(off)
        return self.f.read(n)

    def read(self):
        h = self.head()
        if not h:
            return None
        w, ht, pitch, _b, front, _c, offs = h
        raw = self.buf(front, pitch * ht)
        if len(raw) < pitch * ht:
            return None
        if offs:
            import numpy as np
            pix = np.frombuffer(raw, "<u2").copy()
            for off in offs:
                if off != front:
                    o = np.frombuffer(self.buf(off, pitch * ht), "<u2")
                    if len(o) == len(pix):
                        pix = np.where(pix, pix, o)
            raw = pix.tobytes()
        return w, ht, pitch, raw


def sdl():
    lib = C.CDLL("libSDL2-2.0.so.0")
    for name in ("SDL_CreateWindow", "SDL_CreateRenderer", "SDL_CreateTexture"):
        getattr(lib, name).restype = C.c_void_p
    lib.SDL_GetError.restype = C.c_char_p
    lib.SDL_CreateRenderer.argtypes = [C.c_void_p, C.c_int, C.c_uint32]
    lib.SDL_CreateTexture.argtypes = [C.c_void_p, C.c_uint32, C.c_int, C.c_int, C.c_int]
    lib.SDL_UpdateTexture.argtypes = [C.c_void_p, C.c_void_p, C.c_char_p, C.c_int]
    lib.SDL_RenderCopy.argtypes = [C.c_void_p] * 4
    lib.SDL_RenderSetLogicalSize.argtypes = [C.c_void_p, C.c_int, C.c_int]
    for name in ("SDL_RenderClear", "SDL_RenderPresent", "SDL_DestroyWindow"):
        getattr(lib, name).argtypes = [C.c_void_p]
    return lib


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rig", choices=sorted(KILL), required=True)
    ap.add_argument("--slot", default=os.environ.get("PAD_SLOT") or "0")
    ap.add_argument("--title", default="Chicago Gaming")
    a = ap.parse_args(argv)
    folder = cgcboard.rig_dir(a.rig, a.slot)
    board = cgcboard.board(a.rig, a.slot)
    fb = Fb(a.rig, folder)
    # the window opens once the game has a picture, and never outlives it
    t0, pic = time.monotonic(), None
    while pic is None:
        if time.monotonic() - t0 > 60 and not board.pid():
            return 0
        try:
            pic = fb.read()
        except OSError:
            fb.f = None
        if pic is None:
            time.sleep(0.1)
    w, h, pitch, raw = pic
    os.environ.setdefault("SDL_VIDEODRIVER", "x11")
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    lib = sdl()
    if lib.SDL_Init(0x20):
        print("cgcview: no window: %s" % lib.SDL_GetError().decode(), flush=True)
        return 1
    lib.SDL_SetHint(b"SDL_RENDER_DRIVER", b"software")
    lib.SDL_SetHint(b"SDL_RENDER_SCALE_QUALITY", b"1")
    CENTRE = 0x2FFF0000
    ww = min(w, 1024)
    win = lib.SDL_CreateWindow(a.title.encode(), CENTRE, CENTRE, ww, h * ww // w, 0x4 | 0x20)
    ren = win and lib.SDL_CreateRenderer(win, -1, 0x1)
    tex = ren and lib.SDL_CreateTexture(ren, 0x15151002, 1, w, h)       # RGB565, streaming
    if not tex:
        print("cgcview: no window: %s" % lib.SDL_GetError().decode(), flush=True)
        return 1
    lib.SDL_RenderSetLogicalSize(ren, w, h)
    with open(os.path.join(folder, "window"), "w") as f:
        f.write("%dx%d\n" % (w, h))
    try:
        keys = gamekeys.Keys(gamekeys.keymap_from_table(os.path.join(folder, "switches.json")),
                             board, say=lambda t: print("cgcview: " + t, flush=True))
    except (OSError, ValueError):
        keys = gamekeys.Keys([], board)
    print("cgcview: window %dx%d" % (w, h), flush=True)
    keys.rewinds(os.path.join(folder, "rewind"))
    ev = C.create_string_buffer(64)
    shown, check, closed, draw = None, 0.0, False, True
    while not closed:
        while lib.SDL_PollEvent(ev):
            kind = struct.unpack_from("<I", ev.raw, 0)[0]
            if kind == 0x100:                                   # SDL_QUIT
                closed = True
            elif kind == 0x200:                                 # a window event
                what = ev.raw[12]
                draw = True
                if what == 14:                                  # close
                    closed = True
                elif what == 13:                                # focus lost
                    keys.release_all()
            elif kind in (0x300, 0x301):
                if ev.raw[13]:                                  # auto-repeat
                    continue
                keys.key(SCANCODES.get(struct.unpack_from("<i", ev.raw, 16)[0], ""), kind == 0x300)
        keys.look()
        now = time.monotonic()
        if now >= check:
            check = now + 0.5
            if not board.pid():
                break
            keys.paused = board.paused()        # the switch window can pause too
        t = fb.tick()
        if t is not None and t != shown:
            pic = fb.read()
            if pic and pic[:3] == (w, h, pitch):
                shown, raw, draw = t, pic[3], True
                lib.SDL_UpdateTexture(tex, None, raw, pitch)
        if draw:
            draw = False
            lib.SDL_RenderClear(ren)
            lib.SDL_RenderCopy(ren, tex, None, None)
            lib.SDL_RenderPresent(ren)
        time.sleep(0.008)
    keys.release_all()
    lib.SDL_DestroyWindow(win)
    lib.SDL_Quit()
    if closed and board.pid():
        subprocess.Popen(["bash", KILL[a.rig]], env=dict(os.environ, PAD_SLOT=str(a.slot)),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
