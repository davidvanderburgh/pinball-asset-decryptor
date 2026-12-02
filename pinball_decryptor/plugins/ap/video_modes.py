"""Video modes on American Pinball's games (PAD-1677, epic PAD-1654).

AP's games are Python 2.7 SkeletonGame (PyProcGameHD) programs, the game and its procgame in the ``.pkg``. PAD's
runtime for them is the same Python file as Dutch Pinball's (``tools/padvm/padvm_proc.py``), run in the game's own
interpreter by ``tools/padvm/padvm_py.so`` (``run_game.sh`` in the emulator): there its procgame side puts a mode of
ours above the game's (its buttons answer SwitchStop while a play runs), turns the flippers off with the game's own
``enable_flippers``, holds the launch coil off so the ball waits in the shooter lane, draws on the HD display's own
renderer just before it is presented, and pays a finished play into the player's score.

:func:`build` writes that folder: the files ``core/video_mode/host_files.py`` writes, the runtime and the engine
library, and these lines, by the games' own switch and coil names. A field of ``a|b|c`` is the first of them the
running game has, so one folder fits every title:

    buttons L R A    the flipper buttons, and Action: the cabinet's ACTION button where it has one, else its launch
                     button, its Magna-Grab or diverter button, else (Houdini: a manual plunger) its Start button
    hold <sw>        the shooter lane: the ball waits there; it leaving ends the play
    ends <sw...>     the tilt and slam tilt: going active ends the play
    block <coil...>  the launch coil: it fires nothing while a play runs
    start <ms>       both flipper buttons held this long with the ball in the lane, in a game, starts a play

Hot Wheels, Galactic Tank Force (and Barry-O's BBQ) draw through ``apiav``, AP's native A/V program, not the game's
own renderer: the play's picture does not reach their screen yet (docs/plans/video_mode_other_makers.md).
"""

from __future__ import annotations

import os
import shutil

MACHINE = "ap"
START_MS = 1000
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RUNTIME = os.path.join(_REPO, "tools", "padvm", "padvm_proc.py")
LIBRARY = os.path.join(_REPO, "pinball_decryptor", "core", "video_mode", "engine", "prebuilt", "libpadvm.so")
#: PAD-1796: the health counts and crash records; padvm_proc.py loads it with ctypes on the machine
HEALTH = os.path.join(_REPO, "tools", "padvm", "padvm_py.so")
#: the games' own names, first found wins (tools/ap_emu/apswitches.py reads the same off each title)
NAMES = {"left": "flipperLwL|leftFlipper|flipperL", "right": "flipperLwR|rightFlipper|flipperR",
         "action": "ActionButton|actionButton|launchButton|magnaGrab|diverter|startButton",
         "hold": "shooter|shooterLane|shooterLaneOpto", "ends": ("tilt", "slamTilt|slam"),
         "block": ("autoFire|autoLaunch|autoPlunger|plunger",)}
#: the titles whose screen is the game's own renderer (the others draw through apiav)
DRAWN = ("houdini", "okto", "lov")


def buttons(title=""):
    return NAMES["left"], NAMES["right"], NAMES["action"], "ACTION"


def cfg_lines(title=""):
    lines = ["hold %s" % NAMES["hold"], "ends %s" % " ".join(NAMES["ends"]), "block %s" % " ".join(NAMES["block"]),
             "start %d" % START_MS]
    if title and title.lower() not in DRAWN:
        # an apiav title: the game's Python keeps the rules, the runtime preloaded into apiav plays and draws
        # (tools/padvm/padvm_pbio.c; the buttons are the shared play's slots 0 1 2)
        lines.append("draw native")
    return lines


def build(folder, doc, out_dir, slug, title="", log=None):
    """Write the video mode ``slug`` for an AP title into ``out_dir``, with the runtime and the engine library: what
    ``$PADVM_DIR`` holds. Returns :func:`host_files.write`'s summary."""
    from ...core.video_mode import host_files as H
    left, right, action, _word = buttons(title)
    r = H.write(folder, doc, out_dir, slug, MACHINE, (left, right, action), extra=cfg_lines(title), log=log)
    for src in (RUNTIME, LIBRARY, HEALTH):
        shutil.copyfile(src, os.path.join(out_dir, os.path.basename(src)))
        r["files"].append(os.path.basename(src))
    r["files"].sort()
    return r


#: the launchers the machine's xinitrc runs (tools/ap_emu/prepare.py's list: Hot Wheels' own one first)
LAUNCHERS = ("houdini.py", "hotWheels/launcher.py", "launcher.py", "oktoberfest/oktoberfest.py")
MARK = "# PAD video mode (PAD-1677)"
MARK_END = "# end of the PAD video mode loader"
_SKIP = ("padvm.log", ".start", ".replay", ".inputs", ".holds", ".go")

#: put at the top of the launcher. The game runs on the machine's own Python (no preload is needed): once the game's
#: own import of procgame.game has finished, padvm_proc.py (in pad/vm beside the launcher) runs once in it and puts
#: the mode on procgame's tick and the HD display's flip. No folder = the game as it shipped.
LOADER = MARK + '''
def _pad_video_mode():
    import os, sys
    d = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pad", "vm"))
    p = os.path.join(d, "padvm_proc.py")
    if not os.path.isfile(p):
        return
    os.environ["PADVM_DIR"] = d
    try:
        import builtins as b
    except ImportError:
        import __builtin__ as b
    imp0, depth = b.__import__, [0]
    def imp(*a, **k):
        depth[0] += 1
        try:
            m = imp0(*a, **k)
        finally:
            depth[0] -= 1
        g = sys.modules.get("procgame.game")
        if depth[0] == 0 and g is not None and hasattr(g, "GameController") and b.__import__ is imp:
            b.__import__ = imp0
            try:
                exec(compile(open(p).read(), p, "exec"), {"__name__": "padvm_proc", "__file__": p})
            except Exception:
                import traceback
                traceback.print_exc()
        return m
    b.__import__ = imp
_pad_video_mode()
''' + MARK_END + "\n"


def add_loader(src, rel="pad/vm"):
    """The launcher's source with the loader at its top (after a shebang, coding line, docstring and any
    ``from __future__`` lines, which must stay first); a loader already there is replaced."""
    lines = src.splitlines(True)
    if MARK + "\n" in lines and MARK_END + "\n" in lines:
        i, j = lines.index(MARK + "\n"), lines.index(MARK_END + "\n")
        lines[i:j + 1] = []
    import ast
    at = 0
    try:
        body = ast.parse("".join(lines)).body
    except SyntaxError:
        body = []
    for k, node in enumerate(body):
        doc = k == 0 and isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant) \
            and isinstance(node.value.value, str)
        if doc or (isinstance(node, ast.ImportFrom) and node.module == "__future__"):
            at = getattr(node, "end_lineno", node.lineno)
        else:
            break
    if at == 0:
        while at < len(lines) and (lines[at].startswith("#!") or "coding" in lines[at][:40] and lines[at].startswith("#")):
            at += 1
    loader = LOADER.replace('"pad", "vm"', ", ".join('"%s"' % x for x in rel.split("/"))) if rel != "pad/vm" else LOADER
    return "".join(lines[:at]) + loader + "".join(lines[at:])


#: an apiav title's A/V program: the package puts this script where it was and keeps it as apiav.pad (it is started
#: from /game before the game, so the runtime goes into it here, not through the launcher)
APIAV_WRAPPER = """#!/bin/sh
# PAD video mode (PAD-1677): starts the title's own apiav (apiav.pad beside it) with the video mode runtime
# preloaded: it plays and draws the mode; the game's Python keeps its rules. The maker's next package puts apiav back.
d=$(cd "$(dirname "$0")" && pwd)
[ -x "$d/apiav.pad" ] || d=/game        # the OS may run a copy of it from /game/hw
exec env LD_PRELOAD="$d/%(pad)s/padvm_pbio.so${LD_PRELOAD:+:$LD_PRELOAD}" PADVM_DIR="$d/%(pad)s/vm" "$d/apiav.pad" "$@"
"""
NATIVE_RUNTIME = os.path.join(_REPO, "tools", "padvm", "padvm_pbio.so")


def find_launcher(names):
    """The launcher the machine runs: an apiav title's own (<title>/launcher.py beside <title>/assets/defs/
    screens.json: the machine starts that one, the top-level one is old - Barry-O's BBQ, Hot Wheels), else one PAD
    knows (:data:`LAUNCHERS`), else a title folder's own launcher.py."""
    have = set(names)
    titled = sorted(n for n in have if n.count("/") == 1 and n.endswith("/launcher.py")
                    and n.split("/")[0] + "/assets/defs/screens.json" in have)
    if titled:
        return titled[0]
    known = next((l for l in LAUNCHERS if l in have), None)
    if known:
        return known
    own = sorted(n for n in have if n.count("/") == 1 and n.endswith("/launcher.py"))
    return own[0] if own else None


def write_pkg(vm_dir, src_pkg, out_pkg, log=None):
    """Write ``out_pkg``: the title's own game-code ``src_pkg`` (AES around a zip of /game/<dir>) with the video mode
    the app built in ``vm_dir`` in ``pad/vm`` beside the launcher and the loader (:data:`LOADER`) at the launcher's
    top, encrypted the same way, for the machine's own game-code update. Returns the launcher's path in the zip."""
    import zipfile
    from ...core import pad_temp
    from .crypto import decrypt_aes_pkg, encrypt_aes_pkg
    names = sorted(n for n in os.listdir(vm_dir) if not n.endswith(_SKIP) and n != "padvm.shared")
    if not any(n.endswith(".vmcfg") for n in names) or "padvm_proc.py" not in names:
        raise ValueError("%s is not a video mode the app built for American Pinball (a .vmcfg and padvm_proc.py)"
                         % vm_dir)
    tmp = pad_temp.mkdtemp(prefix="pad_appkg_")
    try:
        plain, out_zip = os.path.join(tmp, "in.zip"), os.path.join(tmp, "out.zip")
        decrypt_aes_pkg(src_pkg, plain)
        with zipfile.ZipFile(plain) as zin:
            have = set(zin.namelist())
            launcher = find_launcher(have)
            if not launcher:
                raise ValueError("%s has none of %s: not a game-code package PAD knows" % (src_pkg, ", ".join(LAUNCHERS)))
            pad = (os.path.dirname(launcher) + "/" if "/" in launcher else "") + "pad/vm/"
            # Galactic Tank Force has a real launcher at the top and in its title folder: whichever the machine starts
            # loads the mode (each loader points at the one pad/vm)
            launchers = {launcher} | {n for n in have if n == "launcher.py" or
                                      (n.count("/") == 1 and n.endswith("/launcher.py") and
                                       n.split("/")[0] + "/assets/defs/screens.json" in have)}
            native = "apiav" in have or "apiav.pad" in have      # an apiav title: the picture is drawn in apiav
            with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zout:
                for info in zin.infolist():
                    if info.filename.startswith(pad):
                        continue                                   # an older mode of ours
                    if info.filename in launchers:          # each launcher the machine might start: one mode folder
                        src = zin.read(info).decode("utf-8")
                        rel = os.path.relpath(pad[:-1], os.path.dirname(info.filename) or ".").replace(os.sep, "/")
                        zout.writestr(info, add_loader(src, rel).encode("utf-8"))
                        continue
                    if native and info.filename in ("apiav", "apiav.pad", pad[:-3] + "padvm_pbio.so"):
                        if info.filename == "apiav" and "apiav.pad" not in have:   # the real program, kept
                            real = zipfile.ZipInfo("apiav.pad", info.date_time)
                            real.external_attr = 0o100755 << 16
                            real.compress_type = zipfile.ZIP_DEFLATED
                            with zin.open(info) as s, zout.open(real, "w", force_zip64=True) as d:
                                shutil.copyfileobj(s, d, 1 << 20)
                        elif info.filename == "apiav.pad":
                            with zin.open(info) as s, zout.open(info, "w", force_zip64=True) as d:
                                shutil.copyfileobj(s, d, 1 << 20)
                        continue
                    with zin.open(info) as s, zout.open(info, "w", force_zip64=True) as d:
                        shutil.copyfileobj(s, d, 1 << 20)
                for n in names:
                    zout.write(os.path.join(vm_dir, n), pad + n)
                if native:
                    for arc, data in (("apiav", (APIAV_WRAPPER % {"pad": pad[:-4]}).encode("ascii")),
                                      (pad[:-3] + "padvm_pbio.so", open(NATIVE_RUNTIME, "rb").read())):
                        zi = zipfile.ZipInfo(arc, (2026, 1, 1, 0, 0, 0))
                        zi.external_attr = 0o100755 << 16
                        zi.compress_type = zipfile.ZIP_DEFLATED
                        zout.writestr(zi, data)
        encrypt_aes_pkg(out_zip, out_pkg)
        if log:
            log("%s: %s with its loader, %d files in %s" % (os.path.basename(out_pkg), launcher, len(names), pad))
        return launcher
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
