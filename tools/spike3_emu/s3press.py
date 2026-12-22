#!/usr/bin/env python3
"""s3press.py - press the Spike 3 game's cabinet buttons (PAD-1090).

The CPU board's SPI chain (s3spid, /dev/spidev4.0) carries the cabinet
inputs: 8 bytes, every bit ACTIVE LOW (0xff = all released; at 0x00 every
button reads held and the game boots into its service path). s3spid answers
each transfer from the slot's spi.in, so writing that file presses a button.

    s3press.py press SLOT BIT [MS]     hold bit BIT (0..63) for MS (200) ms
    s3press.py hold SLOT BIT           hold it until `release`
    s3press.py release SLOT [BIT]      release one bit, or all
    s3press.py scan SLOT [FIRST LAST]  press each bit in turn and score how
                                       much the screen changed (needs frame
                                       dumps: PAD_GL_FRAME_EVERY small)
    s3press.py guided SLOT             walk a fresh machine's Guided Setup to
                                       Save & Exit (needs frame dumps)
    s3press.py node SLOT NODE BIT [MS] close a node board's switch input (its
                                       ff reply word; start/flippers are node 1)
    s3press.py set SLOT NODE BIT 0|1   leave a node switch closed (1) or open
    s3press.py drain SLOT              a ball in play drains to the trough,
                                       rolling over its open positions
    s3press.py plunge|take|serve|reset SLOT
                                       the window's other ball moves (the
                                       bridge's s3balls.py makes them all)
    s3press.py sw SLOT NAME [MS]       press a switch by the title's own name
                                       ("START BUTTON", "ACTION BUTTON",
                                       "LEFT FLIPPER BUTTON", "LEFT SLINGSHOT")
    s3press.py coin SLOT [N]           N coins, 1 s apart
    s3press.py gamesetup SLOT          leave the first-boot GAME SETUP screen (a held
                                       Start) if it is up (PAD-1804)

A GAME (pokemon_le, measured): `coin 4` -> CREDITS 1, `sw START BUTTON`
-> BALL 1 (s3balls answers the trough eject: the ball reaches the shooter
lane), `sw ACTION BUTTON` launches (the auto plunger fires), switches
score, `drain` ends the ball: bonus, then BALL 2.
    s3press.py autoguide SLOT [SECS] [--boot]   walk it every time it comes up (--boot: once, at boot) (s3run.sh
                                       --bus --bridge runs this)

The coin door: SPI bit 15 is COIN DOOR POWER INTERLOCK (device group 5
index 23; the service buttons are indices 8..11 = bits 0..3). Open, 48 V
is off and no coil fires (Spike 2 behaves the same). s3bridge.py shuts it
as the run starts (PAD-1142: left open, a slot with saved settings waited
~56 s for its first node board); `release SLOT 15` opens it, `hold SLOT 15`
shuts it again, and PAD_S3_DOOR=open starts a run with it open.

Bit b is byte b // 8, mask 1 << (b % 8). Measured on pokemon_le 0.82.0 in
Guided Setup (scan): the coin-door service buttons are byte 0 -
    bit 0 SELECT   bit 1 NEXT (down)   bit 2 PREVIOUS (up)   bit 3 BACK
"""
SELECT, NEXT, PREV, BACK = 0, 1, 2, 3
import glob
import os
import sys
import time

BASE = "/var/tmp/pad-s3/slot%s"


def path(slot):
    return os.path.join(BASE % slot, "spi.in")


def setbit(slot, bit, down):
    p = path(slot)
    b = bytearray(open(p, "rb").read())
    if down:
        b[bit // 8] &= ~(1 << (bit % 8)) & 0xFF
    else:
        b[bit // 8] |= 1 << (bit % 8)
    with open(p, "r+b") as f:     # in place: s3spid maps this very file
        f.write(bytes(b))


def press(slot, bit, ms=200):
    setbit(slot, bit, True)
    time.sleep(ms / 1000.0)
    setbit(slot, bit, False)


def frames(slot):
    """The slot's frame dumps, OLDEST FIRST. The names are frame_<n>.png,
    not zero-padded, so a plain sort put frame_999 after frame_1000: past
    the thousandth frame "the newest" was a stale one, and autoguide read -
    and pressed BACK/SELECT on - a Guided Setup long gone, mid-game."""
    def num(f):
        try:
            return int(os.path.basename(f)[6:-4])
        except ValueError:
            return -1
    return sorted(glob.glob(os.path.join(BASE % slot, "frames", "frame_*.png")), key=num)


def newest_frame(slot):
    """The newest FINISHED frame: the newest file may still be being written."""
    fs = frames(slot)
    return fs[-2] if len(fs) > 1 else None


def _frame_no(f):
    try:
        return int(os.path.basename(f)[6:-4])
    except (TypeError, ValueError):
        return -1


def frame_after(slot, before, timeout=30.0, gap=2):
    """The newest finished frame at least GAP dumps past BEFORE (a path),
    waiting up to TIMEOUT s for the renderer to get there; the newest
    there is when it does not."""
    n0 = _frame_no(before)
    end = time.time() + timeout
    while True:
        f = newest_frame(slot)
        if f and _frame_no(f) >= n0 + gap:
            return f
        if time.time() >= end:
            return f
        time.sleep(0.5)


def thumb(f):
    from PIL import Image
    im = Image.open(f).convert("RGB")
    reg = os.environ.get("S3_SCAN_REGION")      # x0,y0,x1,y1: score only that
    if reg:
        box = tuple(int(v) for v in reg.split(","))
        r = im.crop(box)
        return r, r.resize((max(1, r.width // 8), max(1, r.height // 8)))
    # the Guided Setup rows below the animated first label, and every value
    return im.crop((0, 330, 1920, 980)).resize((240, 82)), im.crop((820, 240, 1920, 330)).resize((138, 12))


def diff(a, b):
    import numpy as np
    return float(np.abs(np.asarray(a, np.int16) - np.asarray(b, np.int16)).mean())


def scan(slot, first=0, last=63, hold_ms=250, settle=1.8):
    out = os.path.join(BASE % slot, "scan")
    os.makedirs(out, exist_ok=True)
    log = open(os.path.join(out, "scan.log"), "a", buffering=1)
    for bit in range(first, last + 1):
        f0 = newest_frame(slot)
        if not f0:
            print("no frames in", BASE % slot, "- run with PAD_GL_FRAME_EVERY small")
            return
        r0, v0 = thumb(f0)
        t = time.time()
        press(slot, bit, hold_ms)
        time.sleep(settle)
        f1 = newest_frame(slot)
        r1, v1 = thumb(f1)
        d = diff(r0, r1) + diff(v0, v1)
        r1.save(os.path.join(out, "bit%02d.png" % bit))
        line = "%.3f bit %2d (byte %d mask 0x%02x): screen change %.2f  %s -> %s" % (
            t, bit, bit // 8, 1 << (bit % 8), d, os.path.basename(f0), os.path.basename(f1))
        print(line, flush=True)
        log.write(line + "\n")
        # keep the disk: drop every frame but the newest two (newest_frame
        # reads the second newest - the newest may still be being written)
        for f in frames(slot)[:-2]:
            try:
                os.remove(f)
            except OSError:
                pass


def highlighted_row(f):
    """Which Guided Setup row (0 = the first) is drawn in the highlight
    colour, measured off the left column: cyan text, (~0, 220+, 220+)."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(f).convert("RGB")).astype(np.int16)
    col = a[240:960, 20:600]
    cyan = (col[:, :, 0] < 90) & (col[:, :, 1] > 170) & (col[:, :, 2] > 170)
    rows = cyan.sum(axis=1)
    if rows.max() < 20:
        return None
    y = int(np.argmax(rows)) + 240
    return (y - 240) // 85                 # rows are ~85 px apart from y=240


def guided(slot, max_steps=12):
    """Back to the top of Guided Setup, NEXT until Save & Exit (the last
    row) is highlighted, then SELECT."""
    press(slot, BACK)
    time.sleep(1.5)
    last = None
    for i in range(max_steps):
        f = newest_frame(slot)
        r = highlighted_row(f) if f else None
        print("guided: step %d highlighted row %s" % (i, r), flush=True)
        if r is not None and r >= 7:
            press(slot, SELECT)
            print("guided: SELECT on Save & Exit", flush=True)
            return True
        if r is not None and r == last and i > 2:
            pass
        last = r
        press(slot, NEXT)
        time.sleep(1.2)
    print("guided: never reached Save & Exit", flush=True)
    return False


#: PAD-1360: the "Guided Setup" title's fingerprint - how much of each of 48 equal slices of the
#: title's width is white, in hundredths, measured off 1920x1080 frames. It is pixel-identical on
#: every Spike 3 title's Guided Setup, red or blue, in every language (the rows change language,
#: the title does not): 20 frames from eight rig slots, distance 0.0. The settings pages that
#: shared the old test's white values measure 0.135 (Coil Settings, Quick Adjustments) and
#: 0.177 (LCD/Lamp) away.
GUIDED_TITLE = (46, 26, 23, 37, 0, 41, 13, 28, 25, 9, 52, 0, 36, 22, 35, 36, 8, 39, 18, 31, 1, 39, 19, 43,
                28, 0, 0, 11, 37, 27, 38, 4, 33, 26, 27, 13, 15, 51, 10, 11, 43, 6, 42, 8, 34, 43, 19, 39)
GUIDED_TITLE_X = (678, 1241)     # where that title's white starts and ends (centred, 564 px)
GUIDED_TITLE_SLACK = 6           # px either way, and the fingerprint's mean distance below 0.04


def title_fingerprint(a, n=len(GUIDED_TITLE)):
    """The white page title across the top centre of frame array A (1920x1080 RGB): ``(x0, x1,
    fingerprint)`` - its white's first and last column and the white share of each of N equal
    slices between them - or None when there is no white title there."""
    import numpy as np
    t = a[40:200, 300:1620]
    w = (t[:, :, 0] > 220) & (t[:, :, 1] > 220) & (t[:, :, 2] > 220)
    xs = np.where(w.any(axis=0))[0]
    if len(xs) < n:
        return None
    occ = w[:, xs[0]:xs[-1] + 1].mean(axis=0)
    k = len(occ)
    return (int(xs[0]) + 300, int(xs[-1]) + 300,
            [float(occ[i * k // n:(i + 1) * k // n].mean()) for i in range(n)])


def is_guided_title(a):
    """Whether frame array A's page title is "Guided Setup" (:data:`GUIDED_TITLE`)."""
    t = title_fingerprint(a)
    if t is None:
        return False
    x0, x1, fp = t
    if abs(x0 - GUIDED_TITLE_X[0]) > GUIDED_TITLE_SLACK or abs(x1 - GUIDED_TITLE_X[1]) > GUIDED_TITLE_SLACK:
        return False
    return sum(abs(v - g / 100.0) for v, g in zip(fp, GUIDED_TITLE)) / len(fp) < 0.04


def is_guided_setup(f):
    """Guided Setup, full screen: its own title, "Guided Setup", across the top
    centre (:func:`is_guided_title`) and a highlighted (cyan) row in the left
    column. Tech Alerts (an 800x480 panel at the top left) has its title
    elsewhere, attract has no cyan.

    The service menu's pages look the same - white title, cyan row - and its
    SETTINGS pages even show each row's value in white beside it, as Guided
    Setup does. Until PAD-1360 this told them apart by those white values, so
    autoguide took every settings page (Quick Adjustments, Coil Settings,
    LCD/Lamp...) for Guided Setup and pressed BACK about two seconds after
    SELECT opened it: on the rig no setting page ever stayed open. Pressing
    BACK there threw an operator out of the menu, so only the title counts."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(f).convert("RGB")).astype(np.int16)
    return is_guided_title(a) and (highlighted_row(f) is not None or is_grey(a))


def is_grey(a):
    """PAD-2149: whether frame array A has no colour at all - a Spike 3 card
    built with a black-and-white color profile, which the game program now
    draws its whole screen through. Its Guided Setup highlight is then grey,
    not cyan, so :func:`highlighted_row` finds none; BACK still puts it on
    Save & Exit, so autoguide walks it blind."""
    return int((a.max(axis=2) - a.min(axis=2)).max()) <= 2


BOOT_S = 240    # --boot: Guided Setup is the boot's, if it comes at all

#: PAD-1804: the "GAME SETUP" title of the first-boot screen a newer title (star_wars_elg 1.10) shows - "Step 1: set
#: volume, Step 2: connect your game", no menu rows - fingerprinted as GUIDED_TITLE is. A held Start leaves it (play.sh's
#: START_HOLD_MS); it comes at a fresh slot's boot even with a machine's settings in /data. Measured off two replay
#: boots' frames, distance 0.0; Guided Setup's title is 0.21 away.
#:
#: PAD-1810: every Spike 3 title's newest build booted on an empty slot (its first boot): only star_wars_elg 1.10 shows
#: GAME SETUP; fallout_le 0.82, pokemon_le 0.82, pokemon_pro 0.87, star_wars_2025_le 0.96 / pro 0.84,
#: transformers_mtmte_le 0.96 and walking_dead_remastered_le 0.92 show Guided Setup (autoguide's). The title's text is
#: the game's English only (no translation of it in the program), but a later title may still letter it in its own
#: font, so the screen is also known by its LAYOUT (:func:`game_setup_layout`), which no text changes.
GAME_SETUP_TITLE = (53, 34, 16, 42, 10, 8, 48, 34, 41, 2, 23, 54, 38, 21, 38, 48, 35, 0, 55, 36, 19, 3, 0, 0,
                    16, 38, 31, 39, 8, 23, 57, 20, 12, 8, 26, 62, 10, 4, 39, 39, 0, 51, 31, 0, 62, 32, 34, 40)
GAME_SETUP_TITLE_X = (580, 1343)
GAME_SETUP_HOLD_MS = 6000
#: the layout: a thin white line down the middle between its two steps (ELG: columns 959-960, rows 281-1053, all 773
#: of the rows looked at) and a QR code in the right half (ELG: 367 columns). Across 285 frames of all eight titles'
#: first boots - boot splash, Guided Setup, settings pages, attract - no other screen had over 175 such line rows.
GAME_SETUP_LINE_ROWS = 600
GAME_SETUP_QR_COLS = 150


def _game_setup_line(a):
    """Rows (of 250..1059) where a 1-4 px column near the centre of frame array A is white and the 6 px either side
    of it are not: the line between GAME SETUP's two steps. A white block there (a settings value) is no line."""
    w = a[250:1060, 930:990].min(axis=2) > 200
    best = 0
    for x in range(8, 52):
        line = w[:, x - 1:x + 3].any(axis=1)
        side = w[:, x - 8:x - 2].any(axis=1) | w[:, x + 4:x + 10].any(axis=1)
        best = max(best, int((line & ~side).sum()))
    return best


def _qr_cols(a):
    """Columns of frame array A's right half (x 1000..1899, y 400..1059) that cross a QR code: pure white and pure
    black over 15% of the rows each, flipping between them at least 10 times."""
    import numpy as np
    r = a[400:1060, 1000:1900]
    w = r.min(axis=2) > 200
    k = r.max(axis=2) < 70
    flips = np.abs(np.diff(w.astype(np.int8), axis=0)).sum(axis=0)
    return int(((w.mean(axis=0) > 0.15) & (k.mean(axis=0) > 0.15) & (flips >= 10)).sum())


def game_setup_layout(a):
    """Whether frame array A is laid out as GAME SETUP: the line down the middle and a QR code right of it."""
    return _game_setup_line(a) >= GAME_SETUP_LINE_ROWS and _qr_cols(a) >= GAME_SETUP_QR_COLS


def is_game_setup(f):
    """Whether frame file F is the first-boot GAME SETUP screen: its title (:data:`GAME_SETUP_TITLE`) or, lettered
    any other way, its layout (:func:`game_setup_layout`)."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(f).convert("RGB")).astype(np.int16)
    t = title_fingerprint(a)
    if t is not None:
        x0, x1, fp = t
        if abs(x0 - GAME_SETUP_TITLE_X[0]) <= GUIDED_TITLE_SLACK and abs(x1 - GAME_SETUP_TITLE_X[1]) <= GUIDED_TITLE_SLACK \
                and sum(abs(v - g / 100.0) for v, g in zip(fp, GAME_SETUP_TITLE)) / len(fp) < 0.04:
            return True
    return game_setup_layout(a)


def gamesetup(slot, tries=3):
    """Leave the first-boot GAME SETUP screen if the newest frame shows it: Start held GAME_SETUP_HOLD_MS, up to
    TRIES times. True when it is not (or no longer) on the screen."""
    for k in range(tries + 1):
        f = newest_frame(slot)
        try:
            up = bool(f) and is_game_setup(f)
        except (OSError, ValueError):
            up = False
        if not up:
            if k:
                print("[gamesetup] GAME SETUP left by a held Start (%d)" % k, flush=True)
            return True
        if k == tries:
            break
        sw_by_name(slot, "START BUTTON", GAME_SETUP_HOLD_MS)
        time.sleep(2.0)
        frame_after(slot, f, gap=3)
    print("[gamesetup] GAME SETUP still on the screen after %d held Starts" % tries, flush=True)
    return False


def sw_by_name(slot, name, ms=300):
    """Press the switch the title's own device tables call NAME (s3bridge writes SLOT/switches.json) for MS ms;
    False when the title has no such switch."""
    import json
    table = json.load(open(os.path.join(BASE % slot, "switches.json")))
    if name not in table:
        return False
    node, idx = table[name]
    if node == 0:
        press(slot, idx - 8, ms)          # CPU board: the SPI chain
    else:
        main_node_press(slot, node, idx, ms)
    return True


def watchguide(slot, keep=60):
    """A WINDOW RUN's helper (David, PAD-1090: "we should do b" - no
    automatic Guided Setup): NEVER presses a button. It prunes the frame
    dumps (unbounded in a window run) and says in SLOT/guided.state whether
    Guided Setup is on the screen ("showing") or not ("clear"), so the
    footer and the virtual playfield window can tell the user to press Save &
    Exit (it comes back at every boot: this machine's identity is invalid)."""
    state_path = os.path.join(BASE % slot, "guided.state")
    last = None
    clear_run = 0       # consecutive clear readings: the highlight's pulse
    while True:         # misses a frame now and then, so "clear" needs 3
        time.sleep(2.0)
        fs = frames(slot)
        for f in fs[:-keep]:
            try:
                os.remove(f)
            except OSError:
                pass
        f = newest_frame(slot)
        try:
            s = "showing" if f and is_guided_setup(f) else "clear"
        except (OSError, ValueError):
            continue
        clear_run = clear_run + 1 if s == "clear" else 0
        if s == "clear" and last == "showing" and clear_run < 3:
            continue
        if s != last:
            with open(state_path, "w") as fh:
                fh.write(s)
            print("[watchguide] Guided Setup %s" % ("on the screen" if s == "showing" else "not shown"),
                  flush=True)
            last = s


def autoguide(slot, secs=0, keep=60, boot=False):
    """Walk Guided Setup every time it comes up, for SECS (0 = for ever).
    BOOT (a window run, the user's - PAD-1090): walk it at most ONCE and only
    in the first BOOT_S seconds; after that never press a button again, and
    only go on pruning the frame dumps (unbounded in a window run).
    The game shows it at every boot of a fresh rig slot (and again on later
    boots - this emulator's machine reports no valid identity), and it holds
    the machine there until an operator presses Save & Exit: BACK puts the
    highlight on Save & Exit, SELECT leaves. Old frame dumps are pruned to
    the newest KEEP, so dumping can run for the whole session."""
    t0 = time.time()
    walked = 0
    # BOOT: the walk is part of the boot, said in SLOT/guided.state for the
    # footer (s3prog.py) and the keyboard (s3keys.py holds the user's keys
    # while it walks): watching -> walking -> done, or none (never shown)
    state_path = os.path.join(BASE % slot, "guided.state")

    def state(s):
        if boot:
            with open(state_path, "w") as f:
                f.write(s)
    state("watching")
    while not secs or time.time() - t0 < secs:
        time.sleep(2.0)
        fs = frames(slot)
        for f in fs[:-keep]:
            try:
                os.remove(f)
            except OSError:
                pass
        if boot and (walked or time.time() - t0 > BOOT_S):
            if not walked and time.time() - t0 > BOOT_S:
                state("none")
                walked = -1              # said once
            continue                     # the user's machine now: prune only
        f = newest_frame(slot)
        try:
            if not f or not is_guided_setup(f):
                continue
        except (OSError, ValueError):
            continue
        state("walking")
        press(slot, BACK)
        time.sleep(1.5)
        # a frame drawn AFTER the press: star_wars_2025_pro draws ~0.5 fps
        # under emulation, and the newest frame 1.5 s on still showed the
        # highlight on Language - autoguide pressed BACK for ever
        g = frame_after(slot, f)
        try:
            r = highlighted_row(g) if g else None
        except (OSError, ValueError):
            r = None
        if r is None and g:
            try:
                from PIL import Image
                import numpy as np
                if is_grey(np.asarray(Image.open(g).convert("RGB")).astype(np.int16)):
                    r = 7                # no colour to find it by: BACK put it on Save & Exit
            except (OSError, ValueError):
                pass
        if r is not None and r >= 7:
            press(slot, SELECT)
            walked += 1
            print("[autoguide] Guided Setup: Save & Exit (%d)" % walked, flush=True)
            time.sleep(6.0)
            frame_after(slot, g, gap=3)     # past the screen it just left
            state("done")


def main_node_press(slot, node, bit, ms):
    """Close a node switch for MS ms (nodesw is logical: 1 = closed)."""
    p = os.path.join(BASE % slot, "nodesw")
    off = 8 * node + bit // 8
    with open(p, "r+b", buffering=0) as f:
        node_bit(f, off, bit, True)
        time.sleep(ms / 1000.0)
        node_bit(f, off, bit, False)


def node_bit(f, off, bit, down):
    """Set or clear one switch in nodesw, leaving its neighbours as they are NOW: two presses held at once (both
    flippers) share a byte, and writing back the byte read at the press left the other one stuck down."""
    import fcntl
    fcntl.flock(f, fcntl.LOCK_EX)
    try:
        f.seek(off)
        v = f.read(1)[0]
        m = 1 << (bit % 8)
        f.seek(off)
        f.write(bytes([v | m if down else v & ~m & 0xFF]))
    finally:
        fcntl.flock(f, fcntl.LOCK_UN)


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return 2
    cmd, slot = a[0], a[1]
    if cmd == "press":
        press(slot, int(a[2]), int(a[3]) if len(a) > 3 else 200)
    elif cmd == "hold":
        setbit(slot, int(a[2]), True)
    elif cmd == "release":
        if len(a) > 2:
            setbit(slot, int(a[2]), False)
        else:
            p = path(slot)
            n = len(open(p, "rb").read())
            with open(p, "r+b") as f:
                f.write(b"\xff" * n)
    elif cmd == "node":
        # a node board's switch input (s3bridge.py's nodesw: 8 bytes a node,
        # 1 = closed): node NODE bit BIT (0..63) held for MS ms
        node, bit = int(a[2]), int(a[3])
        ms = int(a[4]) if len(a) > 4 else 200
        p = os.path.join(BASE % slot, "nodesw")
        off = 8 * node + bit // 8
        with open(p, "r+b") as f:
            f.seek(off); v = f.read(1)[0]
            f.seek(off); f.write(bytes([v | (1 << (bit % 8))])); f.flush()
            time.sleep(ms / 1000.0)
            f.seek(off); f.write(bytes([v & ~(1 << (bit % 8)) & 0xFF])); f.flush()
    elif cmd == "set":
        # a node board switch left closed (1) or open (0): balls resting in
        # the trough, say. set SLOT NODE BIT 0|1
        node, bit, v = int(a[2]), int(a[3]), int(a[4])
        p = os.path.join(BASE % slot, "nodesw")
        off = 8 * node + bit // 8
        with open(p, "r+b") as f:
            f.seek(off); b = f.read(1)[0]
            b = (b | (1 << (bit % 8))) if v else (b & ~(1 << (bit % 8)) & 0xFF)
            f.seek(off); f.write(bytes([b])); f.flush()
    elif cmd in ("sw", "coin"):
        # by NAME from the title's own device tables (s3bridge writes
        # DIR/switches.json): `sw SLOT "START BUTTON" [MS]`, `coin SLOT [N]`
        import json
        table = json.load(open(os.path.join(BASE % slot, "switches.json")))
        if cmd == "coin":
            name, count, ms = "LEFT COIN", int(a[2]) if len(a) > 2 else 1, 150
        else:
            name, count, ms = a[2].strip().upper(), 1, int(a[3]) if len(a) > 3 else 300
        if name not in table:
            print("no switch named %r (%d known)" % (name, len(table)))
            return 1
        node, idx = table[name]
        for k in range(count):
            if k:
                # PAD-1139: the coins "lost when closer than 3 s" were the
                # first ones after boot (s3bridge BASELINE_SCANS); 8 coins 1 s
                # apart now credit all 8 (pokemon_le)
                time.sleep(1.0)
            if node == 0:
                press(slot, idx - 8, ms)          # CPU board: the SPI chain
            else:
                main_node_press(slot, node, idx, ms)
        return 0
    elif cmd in ("drain", "plunge", "take", "serve", "reset"):
        # a ball move, made by the bridge's ball model (s3balls.py, PAD-1181):
        # a drain rolls over the trough's open positions from the far end and
        # settles on the lowest open one; the others are the window's verbs
        import s3balls
        sd = BASE % slot
        d = os.path.join(sd, "dump")
        d = d if os.path.isdir(d) else sd
        tag = "%d.%d" % (os.getpid(), int(time.time() * 1000))
        req, ans = os.path.join(d, s3balls.REQ_PREFIX + tag), os.path.join(d, s3balls.ANS_PREFIX + tag)
        with open(req + ".tmp", "w") as f:
            f.write(cmd + "\n")
        os.replace(req + ".tmp", req)
        for _ in range(100):
            if os.path.exists(ans):
                text = open(ans).read().strip()
                os.remove(ans)
                print("%s: %s" % (cmd, text))
                return 1 if text.startswith(("nothing", "the trough is", "the ball is still",
                                             "not ", "a ball is already")) else 0
            time.sleep(0.05)
        os.remove(req)
        print("%s: the bridge's ball model did not answer (is the run up?)" % cmd)
        return 1
    elif cmd == "guided":
        return 0 if guided(slot) else 1
    elif cmd == "gamesetup":
        return 0 if gamesetup(slot) else 1
    elif cmd == "watchguide":
        watchguide(slot)
    elif cmd == "autoguide":
        rest = [x for x in a[2:] if x != "--boot"]
        autoguide(slot, int(rest[0]) if rest else 0, boot="--boot" in a[2:])
    elif cmd == "scan":
        scan(slot, int(a[2]) if len(a) > 2 else 0, int(a[3]) if len(a) > 3 else 63)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
