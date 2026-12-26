"""Video modes on a Barrels of Fun game (PAD-1677, epic PAD-1654).

A BoF title has no mode runtime of its own, so PAD brings one: ``tools/padvm/padvm_fast.so``, preloaded into the game
(the multi-boot launcher on the machine, ``run_game.sh`` in the emulator; see its header for how it reads and holds the
buttons, turns the flippers off, holds the ball in the shooter lane and draws over the game). It reads the files
:func:`build` writes (``core/video_mode/host_files.py``) from ``$PADVM_DIR``, plus these lines of its own:

    hide <sw...>     other flipper buttons the play owns (the game never sees them pressed while it runs)
    screen x y w h W H   the main display inside the game's one window (the play is drawn there)
    hold <sw>        the shooter lane: the ball waits there; it leaving ends the play
    ends <sw...>     a tilt, the coin door's EXIT: going active ends the play
    block <drv...>   the launch driver: anything the game sends it is turned off while the play runs
    start <ms>       both flipper buttons held this long with the ball in the shooter lane starts a play; with
                     two or more video modes on the card it opens MODE SELECT instead (PAD-2107): the flippers
                     move, Action picks, and after 10 s the highlighted one starts

The buttons are each title's own (its profile in ``tools/bof_emu/profiles``, read off the game): the two flipper
buttons, and Action - the cabinet's ACTION button where it has one (Dune, Winchester), else the launch button
(Labyrinth). The launch button is always the play's, so nothing launches the held ball.
"""

from __future__ import annotations

import json
import os

MACHINE = "bof"
RUNTIME = "padvm_fast.so"
START_MS = 1000
#: where the play goes in the game's one window: its main display, (x, y, w, h) of the window's (W, H). A BoF game
#: draws every display it has into one window (tools/spike2_emu/vpx/padsplit.py LAYOUTS, read off live runs, PAD-1308)
SCREENS = {"labyrinth": ((0, 0, 1280, 720), (1280, 1110)), "dune": ((0, 0, 1280, 720), (1280, 1110)),
           "winchester": ((0, 0, 1366, 768), (3286, 768))}
_TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                      "tools")


def profiles_dir():
    """The titles' profiles: the app's own (beside the rig it ships), whichever rig a run points at."""
    return os.path.join(_TOOLS, "bof_emu", "profiles")


def runtime_path():
    return os.path.join(_TOOLS, "padvm", RUNTIME)


def titles():
    """Every title a video mode plays on (``labyrinth``, ``dune``, ``winchester``). Not Bon Jovi (PAD-2516): the
    runtime reads the buttons and holds the coils on FAST's serial boards, and Bon Jovi's boards are on a network."""
    try:
        return sorted(n for n in (f[:-5] for f in os.listdir(profiles_dir()) if f.endswith(".json"))
                      if profile(n).get("boards") != "network")
    except OSError:
        return []


def profile(title):
    with open(os.path.join(profiles_dir(), title + ".json"), encoding="utf-8") as f:
        return json.load(f)


def buttons(title):
    """``(left, right, action, word)``: the title's switch numbers for the play's three buttons, and what Action is."""
    k = profile(title).get("keys") or {}
    if "action" in k:
        return k["flipper_left"], k["flipper_right"], k["action"], "ACTION"
    return k["flipper_left"], k["flipper_right"], k["launch"], "LAUNCH"


def cfg_lines(title):
    """The runtime's own lines for the title (above)."""
    p = profile(title)
    k = p.get("keys") or {}
    left, right, action, _word = buttons(title)
    hide = [k[n] for n in ("flipper_upper_left", "flipper_upper_right", "launch") if n in k and k[n] != action]
    ends = [k[n] for n in ("tilt", "exit") if n in k]
    lines = ["hide %s" % " ".join(str(x) for x in hide) if hide else "",
             "hold %d" % p["shooter_switch"] if p.get("shooter_switch") is not None else "",
             "ends %s" % " ".join(str(x) for x in ends) if ends else "",
             "block %d" % p["launch_driver"] if p.get("launch_driver") is not None else "",
             "start %d" % START_MS]
    if title in SCREENS:
        (x, y, w, h), (ww, wh) = SCREENS[title]
        lines.append("screen %d %d %d %d %d %d" % (x, y, w, h, ww, wh))
    return [x for x in lines if x]


def build(folder, doc, out_dir, slug, title, log=None):
    """Write the video mode ``slug`` (its folder and loaded document) for ``title`` into ``out_dir``: what
    ``$PADVM_DIR`` holds on the machine and in the emulator. Returns :func:`host_files.write`'s summary."""
    from ...core.video_mode import host_files as H
    left, right, action, _word = buttons(title)
    out = H.write(folder, doc, out_dir, slug, MACHINE, (left, right, action), extra=cfg_lines(title), log=log)
    write_select_panel(out_dir)
    return out


SELECT_PANEL = "_select_panel.rgba"


def write_select_panel(out_dir):
    """PAD-2107: the MODE SELECT list's frame picture (tools/padvm/select_panel.png, made with the image generator by
    make_select_look.py) as the runtime reads it: "PSP1", w h and the inner box as int32, then premultiplied RGBA.
    Returns the path, or None when the picture is not there (the list then has a plain panel)."""
    import json
    import struct
    from PIL import Image
    src = os.path.join(_TOOLS, "padvm", "select_panel.png")
    meta = os.path.join(_TOOLS, "padvm", "select_panel.json")
    if not (os.path.isfile(src) and os.path.isfile(meta)):
        return None
    with open(meta, encoding="utf-8") as f:
        inner = json.load(f)["inner"]
    im = Image.open(src).convert("RGBA")
    w, h = im.size
    px = bytearray(im.tobytes())
    for i in range(0, len(px), 4):                       # premultiplied, as the runtime blends
        a = px[i + 3]
        if a < 255:
            px[i] = px[i] * a // 255
            px[i + 1] = px[i + 1] * a // 255
            px[i + 2] = px[i + 2] * a // 255
    path = os.path.join(out_dir, SELECT_PANEL)
    with open(path, "wb") as f:
        f.write(b"PSP1" + struct.pack("<6i", w, h, *inner) + bytes(px))
    return path
