#!/usr/bin/env python3
"""mkprocmodes.py - custom modes for American Pinball and Dutch Pinball games (PAD-2155).

    mkprocmodes.py check <modes folder> <port label>
    mkprocmodes.py stage <modes folder> <port label> <out pad folder>
    mkprocmodes.py build <modes folder> <port label> <stock update> <out>
    mkprocmodes.py port  <raw PADMODES_PORT report> <port label> <stock update>
    mkprocmodes.py stock <raw PADMODES_PORT report> <port label>    the shipped port's "stock" block alone

Both makers' games are Python on procgame (American Pinball: SkeletonGame, PyProcGameHD;
Dutch Pinball's The Big Lebowski: DP's own copy of it), so they run Spooky's P-ROC mode runtime
(tools/spooky_emu/modes/proc/padmodes_proc.py) unchanged in its mode files, its checks and its
pad/ folder: this script is mkspkmodes.py's proc engine with each maker's way in and update.

WAY IN (the port's ``load``)
  launcher   American Pinball.  The machine's config.yaml (/game/local_config) is not in the
             game-code .pkg, so the runtime is not procgame's board class as on Spooky: a few
             lines at the top of the title's launcher (procloader.py, the loader AP's video modes
             use too) import it once procgame.game has loaded and call attach(), which hooks the
             game's first create_pinproc.  The .pkg is the stock one again, AES with AP's key,
             with pad/ beside the launcher(s); a video mode's pad/vm is kept.
  padvm      Dutch Pinball.  The game is a frozen program: padvm_py.so (LD_PRELOAD, as DP's video
             modes) runs the Python in the Multi-boot update's pad folder (see build_dp).

PORTS
  ports/<label>.json, written by the runtime in the running game on the maker's rig
  (PADMODES_PORT=<file>, a game started for the points scale) and made with ``port``.  Their
  ``maker`` says whose game it is; examples/<label>/ holds the starter modes a new title gets.
"""
import argparse
import collections
import importlib.util
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
REPO = os.path.dirname(TOOLS)
PORTS = os.path.join(HERE, "ports")
EXAMPLES = os.path.join(HERE, "examples")
SPOOKY = os.path.join(TOOLS, "spooky_emu", "modes")
PAD_DIR = "pad"
MAKERS = ("ap", "dp")

_MOD = {}


def _load(name, path):
    if name not in _MOD or getattr(_MOD[name], "__file__", None) != path:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MOD[name] = mod
    return _MOD[name]


def ms():
    """mkspkmodes.py: the mode files' keys, their check and the pad/ folder are Spooky's P-ROC ones."""
    return _load("pad_mkspkmodes", os.path.join(SPOOKY, "mkspkmodes.py"))


def procloader():
    """procloader.py: the loader at the top of an American Pinball launcher."""
    return _load("pad_procloader", os.path.join(HERE, "procloader.py"))


Refused = ms().Refused


def __getattr__(name):
    """Everything else is mkspkmodes': the mode keys, their kinds, the blocks, the media (the Modes tab's module
    calls them on this one, plugins/proc_modes.py)."""
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(ms(), name)


# ============================================================================ ports
def ports(maker=None):
    """{label: port} for every port shipped (of *maker*'s games)."""
    out = {}
    for fn in sorted(os.listdir(PORTS)) if os.path.isdir(PORTS) else ():
        if fn.endswith(".json"):
            with open(os.path.join(PORTS, fn), encoding="utf-8") as f:
                p = json.load(f)
            if maker is None or p.get("maker") == maker:
                out[fn[:-5]] = p
    return out


def load_port(path_or_label):
    p = path_or_label if os.path.isfile(path_or_label) else os.path.join(PORTS, path_or_label + ".json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


# ============================================================================ check
def check(mode_dir, port, blocks=True):
    """-> (modes, problems), as the runtime will read the folder."""
    modes, problems = ms().check_modes(mode_dir, port, blocks)
    return modes, problems


check_modes = check


def stage(mode_dir, pad_dir, port, stock=None, watch=None):
    """The pad/ folder on disk: the rig's Try it overlay (run_game.sh's PADMODES_DIR) -> its path.
    *watch* (core/block_watch.Watched): its Blocks modes are built to be watched as they run (PAD-2427)."""
    _, problems = check(mode_dir, port)
    if problems:
        raise Refused("the modes have problems:\n  " + "\n  ".join(problems))
    return ms().stage(mode_dir, pad_dir, port, **({"watch": watch} if watch else {}))


def pad_files(mode_dir, port):
    _, problems = check(mode_dir, port)
    if problems:
        raise Refused("the modes have problems:\n  " + "\n  ".join(problems))
    return ms().pad_files(mode_dir, port)


# ============================================================================ American Pinball's .pkg
def _ap_crypto():
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.ap import crypto
    return crypto


def find_launchers(names):
    """(the launcher the machine runs, every launcher it might run) in a game-code ZIP's names - AP's video modes'
    rule (plugins/ap/video_modes.find_launcher)."""
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.ap.video_modes import find_launcher
    have = set(names)
    launcher = find_launcher(have)
    if not launcher:
        return None, set()
    more = {n for n in have if n == "launcher.py" or (n.count("/") == 1 and n.endswith("/launcher.py") and
                                                     n.split("/")[0] + "/assets/defs/screens.json" in have)}
    return launcher, {launcher} | more


def plan_modes(plan, files, port, log=print, stock=""):
    """The loader into the launcher(s) of *plan* (core/zip_patch.ZipPlan of a game-code ZIP) and *files*
    (:func:`pad_files`) into pad/ beside the launcher.  -> {member: (its bytes, its mode)} of what changed."""
    PL = procloader()
    said = os.path.basename(stock) or "the update"
    put = {}
    names = set(plan.namelist())
    marker = port.get("marker") or ""
    if marker and marker not in names:
        raise Refused("%s has no %s: not %s's game code" % (said, marker, port.get("title", "this title")))
    launcher, launchers = find_launchers(names)
    if not launcher:
        raise Refused("%s has no launcher PAD knows: not an American Pinball game-code package" % said)
    top = (os.path.dirname(launcher) + "/" if "/" in launcher else "") + PAD_DIR + "/"
    # PAD-2492: a mode's video mode on a title whose screen is apiav's: apiav starts with the runtime preloaded, as
    # plugins/ap/video_modes.py's own package does; one of those that is there already stays, in pad/vm
    new = {top + rel for rel, _src, _mode in files}
    # PAD-2497: themes there start apiav too, through avtheme.sh
    native = bool({top + "padvm_pbio.so", top + "avtheme.sh"} & new)
    if native and not names & {"apiav", "apiav.pad"}:
        raise Refused("%s has no apiav (the game's screen program): video modes and themes need it" % said)
    # an older modes build's pad/ goes; what a video mode of its own put there stays
    for name in names:
        if name.startswith(top) and not name.startswith(top + "vm/") and name != top + "padvm_pbio.so":
            plan.drop(name)
    for name in _ap_video().by_mode_members(plan, top + "vm/"):
        plan.drop(name)
    for name in sorted(launchers):
        rel = os.path.relpath(top[:-1], os.path.dirname(name) or ".").replace(os.sep, "/")
        data = PL.add_loader(plan.read(name).decode("utf-8"), rel).encode("utf-8")
        plan.put(name, data)
        put[name] = (data, plan.mode(name) or 0o644)
        log("%s: the PAD loader at its top (it loads %s)" % (name, top[:-1]))
    if native:
        if "apiav.pad" not in names:            # the real program, kept behind the starting script
            plan.rename("apiav", "apiav.pad", 0o755)
        data = (_ap_video().APIAV_WRAPPER % {"pad": top[:-1]}).encode("ascii")
        plan.put("apiav", data, 0o755)
        put["apiav"] = (data, 0o755)
        log("apiav: starts the game's own (apiav.pad) with PAD's %s" % " and ".join(
            [w for w, n in (("video mode runtime", "padvm_pbio.so"), ("themes", "avtheme.sh")) if top + n in new]))
    for rel, srcf, mode in files:
        if isinstance(srcf, bytes):
            data = srcf
        else:
            with open(srcf, "rb") as f:
                data = f.read()
        plan.put(top + rel, data, mode)
        put[top + rel] = (data, mode)
    log("added %s: the runtime and %d mode file(s)" % (top[:-1], sum(1 for f in files if f[0].endswith(".mode"))))
    return put


def _zip_patch():
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from pinball_decryptor.core import zip_patch
    return zip_patch


def add_modes(src_zip, dst_zip, files, port, log=print, progress=None, cancelled=lambda: False, stock=""):
    """*src_zip* (a game-code ZIP, already decrypted) again as *dst_zip*, with the modes in it (:func:`plan_modes`).
    -> {member: (its bytes, its mode)} of what changed."""
    import zipfile
    ZP = _zip_patch()
    with zipfile.ZipFile(src_zip) as src:
        plan = ZP.ZipPlan(src)
        put = plan_modes(plan, files, port, log, stock or src_zip)
        try:
            with open(dst_zip, "wb") as dst:
                plan.write(dst, (lambda d, t, _n: progress(d, t)) if progress else None, cancelled)
        except ZP.Cancelled:
            raise Refused("cancelled") from None
    return put


def _ap_video():
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.ap import video_modes
    return video_modes


def build_ap(stock, mode_dir, out, port, log=print, progress=None, cancelled=lambda: False):
    """The stock game-code .pkg again: every member as it was but the launcher(s), which get the loader, and pad/
    beside the launcher (the runtime and the modes; a video mode's pad/vm kept), encrypted with AP's key."""
    files = pad_files(mode_dir, port)
    if os.path.abspath(stock) == os.path.abspath(out):
        raise Refused("the new update must not replace the stock one")
    import zipfile
    crypto, ZP = _ap_crypto(), _zip_patch()
    t0 = time.time()
    log("adding the modes to %s..." % os.path.basename(stock))
    try:
        # one pass (PAD-2768): decrypted as it is read, encrypted as it is written
        with crypto.AesPkgWriter(out) as dst, crypto.AesPkgReader(stock) as plain, zipfile.ZipFile(plain) as src:
            plan = ZP.ZipPlan(src)
            plan_modes(plan, files, port, log, stock)
            plan.write(dst, (lambda d, t, _n: progress(d, t)) if progress else None, cancelled,
                       spool_dir=os.path.dirname(os.path.abspath(out)))
    except ZP.Cancelled:
        raise Refused("cancelled") from None
    log("built %s (%.2f GB) in %.0f s" % (out, os.path.getsize(out) / 1e9, time.time() - t0))
    return out


def build(stock, mode_dir, out, port, log=print, progress=None, cancelled=lambda: False):
    """The update carrying the runtime and these modes, for *stock* -> *out*."""
    if port.get("maker") == "ap":
        return build_ap(stock, mode_dir, out, port, log, progress, cancelled)
    if port.get("maker") == "dp":
        return build_dp(stock, mode_dir, out, port, log, progress, cancelled)
    raise Refused("%s is not an American Pinball or Dutch Pinball game" % port.get("title", "this title"))


def build_dp(stock, mode_dir, out, port, log=print, progress=None, cancelled=lambda: False):
    """Dutch Pinball: the modes folder *out* that the Multi-boot tab's Custom modes row carries.  The game is a
    frozen program that only a Multi-boot card's launcher opens up (padvm_py.so), so the modes ride in that card's
    update (mkdpmulti.py --modes puts them and the runtime in its pad/vm) and not in a game update of their own.
    *stock* is the title's stock update, checked to be the one the port report was made on."""
    if stock and port.get("version_match") and os.path.basename(stock) not in port["version_match"]:
        log("note: %s is not the update the report was made on (%s)" % (os.path.basename(stock),
                                                                         ", ".join(port["version_match"])))
    files = [(rel[len("modes/"):], src, mode) for rel, src, mode in pad_files(mode_dir, port)
             if rel.startswith("modes/")]
    if os.path.isdir(out):
        shutil.rmtree(out)
    for i, (rel, src, mode) in enumerate(files):
        if cancelled():
            raise Refused("canceled")
        dst = os.path.join(out, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if isinstance(src, bytes):
            with open(dst, "wb") as f:
                f.write(src)
        else:
            shutil.copyfile(src, dst)
        if progress:
            progress(i + 1, len(files))
    log("made %s: %d file(s). The Multi-boot tab's Custom modes row puts them on the card" % (out, len(files)))
    return out


# ============================================================================ the port report
#: each title's scoring, read from its code (make_port: points_round, points_note)
POINTS = {
    "ap": (0, "the game's score() adds the points as asked, with no playfield multiplier and no rounding (measured: "
              "game.score(1000) scored 1000); the runtime calls it as the game's own awards do"),
    "dp": (0, "the game's score() adds the points as asked, with no playfield multiplier and no rounding (measured on "
              "The Big Lebowski 1.15: game.score(1000) scored 1000); the runtime calls it as the game's own awards do"),
}
#: what each maker's port says about its runtime and update
MAKER_PORT = {
    "ap": {"runtime_script": "padmodes_proc.py", "load": "launcher", "update_ext": ".pkg",
           "update_container": "aes_zip", "made_by": "the runtime itself in the running game on the American "
                                                     "Pinball rig (PADMODES_PORT, tools/ap_emu/run_game.sh)"},
    "dp": {"runtime_script": "padmodes_proc.py", "load": "padvm", "update_ext": ".zip",
           "made_by": "the runtime itself in the running game on the Dutch Pinball rig (PADMODES_PORT, "
                      "tools/dp_emu/run_game.sh)"},
}
#: (title, maker, the file only that game's update has) by game key
TITLES = {
    "houdini": ("Houdini: Master of Mystery", "ap", "houdini.py"),
    "oktoberfest": ("Oktoberfest: Pinball on Tap", "ap", "oktoberfest/oktoberfest.py"),
    "hot_wheels": ("Hot Wheels", "ap", "hotWheels/launcher.py"),
    "legends_of_valhalla": ("Legends of Valhalla", "ap", ""),
    "galactic_tank_force": ("Galactic Tank Force", "ap", ""),
    "bbq": ("Barry-O's BBQ Challenge", "ap", ""),
    "big_lebowski": ("The Big Lebowski", "dp", ""),
}
#: coils a mode may fire: not the ones the game's ball handling and flippers own
_NOT_A_MODE_COIL = re.compile(r"flipper|trough|launch|autofire|plunger|kicker|eject|release|vuk|catapult|scoop|"
                              r"lock|saucer|knocker|^gi$|reserved|tbd|aux|backpanel|start_?button|ballsave|"
                              r"^bar[A-Z]|bartender|Mech$|Sleep$|[a-z]Direction$", re.I)
#: coils built to stay on: a mode may hold them (coil_hold)
_HOLD = re.compile(r"flash|magnet|motor|shaker|post(?!Main)|diverter|spot|lid|gate|Hold$", re.I)


def coils_of(raw):
    """(coils a mode may pulse, coils it may hold) from the report's coil names."""
    coils = [c for c in raw.get("coils") or () if not _NOT_A_MODE_COIL.search(c)]
    return coils, [c for c in coils if _HOLD.search(c)]


#: switches never offered in a .stock file's shots_off, over mkspkmodes.STOCK_NEVER: wired to nothing, or one that
#: tells the game a device holds a ball (a mode that lost it could leave the ball there)
_NOT_A_SHOT = re.compile(r"^unused|vuk|saucer|scoop|eject|popper|(?<!light)lock|catapult|kicker|subway|hole|cannon|eos|opto$|"
                         r"return$|^(car|barrier).*(open|close|up|down)", re.I)
#: modes that score nothing and run the machine, not the rules: never offered for their switches alone
_NOT_A_GAME_MODE = re.compile(r"trough|device|monitor|attract|display|layer|tilt|log|service|diverter|magnet|gates?$|"
                              r"manager|coin|credits|select|stepper|menu|status|globalevents|always|^base|controller|"
                              r"ballsearch|ball_?save|flipper|kickback|motor|profile|highscore|serv(o|ice)", re.I)


def stock_block(raw):
    """The port's "stock" block (PAD-2494), from the runtime's stock_scan: the game's modes a .stock file can change,
    {"modes": {name: {"points": true, "shots_off": [switches]}}}.  A mode that neither scores nor has a shot to turn
    off is left out: a .stock file could do nothing to it."""
    never = ms().STOCK_NEVER
    modes = collections.OrderedDict()
    for name, e in sorted((raw.get("stock_scan") or {}).items()):
        shots = [s for s in e["switches"] if not never.search(s) and not _NOT_A_SHOT.search(s)]
        if not e["scores"] and (not shots or _NOT_A_GAME_MODE.search(name)):
            continue
        modes[name] = collections.OrderedDict(([("points", True)] if e["scores"] else []) +
                                              ([("shots_off", shots)] if shots else []))
    return {"modes": modes}


def make_port(raw, label, stock=None):
    """The runtime's own report (PADMODES_PORT) -> the port the app ships."""
    game, _, ver = label.partition("-")
    if game not in TITLES:
        raise Refused("no title %s (one of %s)" % (game, ", ".join(sorted(TITLES))))
    title, maker, marker = TITLES[game]
    m = raw.get("points_scale_measured") or {}
    if not m.get("scored"):
        raise Refused("the report has no points measurement: run a game with PADMODES_PORT to its first ball")
    if int(m.get("multiplier") or 1) != 1:
        raise Refused("the points were measured under a x%s playfield multiplier" % m["multiplier"])
    rnd, note = POINTS.get(maker, (0, ""))
    out = collections.OrderedDict([("title", title), ("game", game), ("version", ver), ("maker", maker),
                                   ("engine", "proc")])
    out.update(MAKER_PORT[maker])
    if marker:
        out["marker"] = marker
    out["points_round"], out["points_note"] = rnd, note
    if stock:
        out["update_name"] = os.path.basename(stock)
        out["update_size"] = os.path.getsize(stock)
        out["version_match"] = [os.path.basename(stock)]
    coils, holds = coils_of(raw)
    for k, v in raw.items():
        if k not in out and k not in ("points_scale_measured", "coils", "stock_scan"):
            out[k] = v
    out["coils"], out["coil_holds"] = coils, holds
    out["points_scale"] = int(round(float(m["scored"]) / float(m["asked"])))
    if raw.get("stock_scan"):
        out["stock"] = stock_block(raw)
    return out


# ============================================================================ cli
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("modes")
    c.add_argument("label")
    s = sub.add_parser("stage")
    s.add_argument("modes")
    s.add_argument("label")
    s.add_argument("out")
    b = sub.add_parser("build")
    b.add_argument("modes")
    b.add_argument("label")
    b.add_argument("stock")
    b.add_argument("out")
    p = sub.add_parser("port")
    p.add_argument("raw")
    p.add_argument("label")
    p.add_argument("stock", nargs="?")
    k = sub.add_parser("stock")
    k.add_argument("raw")
    k.add_argument("label")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            modes, problems = check(a.modes, load_port(a.label))
            for m in modes:
                print("ok  %s: %s" % (m["file"], m["name"]))
            for pr in problems:
                print("BAD %s" % pr)
            return 1 if problems else 0
        if a.cmd == "stage":
            print(stage(a.modes, a.out, load_port(a.label)))
        elif a.cmd == "build":
            build(a.stock, a.modes, a.out, load_port(a.label))
        elif a.cmd == "stock":
            with open(a.raw, encoding="utf-8") as f:
                raw = json.load(f)
            dst = os.path.join(PORTS, a.label + ".json")
            with open(dst, encoding="utf-8") as f:
                port = json.load(f)
            if not raw.get("stock_scan"):
                raise Refused("the report has no stock_scan: make it again with this runtime")
            if set(raw["switches"]) != set(port["switches"]):
                raise Refused("the report is not of %s: its switches differ" % a.label)
            port["stock"] = stock_block(raw)
            with open(dst, "w", encoding="utf-8", newline="\n") as f:
                json.dump(port, f, indent=1, sort_keys=True)
                f.write("\n")
            m = port["stock"]["modes"]
            print("%s: %d of the game's modes can be changed, %d score" % (
                dst, len(m), len([x for x in m.values() if x.get("points")])))
        elif a.cmd == "port":
            with open(a.raw, encoding="utf-8") as f:
                raw = json.load(f)
            port = make_port(raw, a.label, a.stock)
            os.makedirs(PORTS, exist_ok=True)
            dst = os.path.join(PORTS, a.label + ".json")
            if os.path.isfile(dst):                      # PAD-2369: lampplaces.py's stay
                with open(dst, encoding="utf-8") as f:
                    old = json.load(f)
                port.update({k: old[k] for k in ("lamp_xy", "lamp_gi", "game_shows") if k in old})
            with open(dst, "w", encoding="utf-8", newline="\n") as f:
                json.dump(port, f, indent=1, sort_keys=True)
                f.write("\n")
            print("%s: %d switches, %d lamps, %d sounds, %d coils (%d to hold), points scale %d" % (
                dst, len(port["switches"]), len(port["lamps"]), len(port["sounds"]), len(port["coils"]),
                len(port["coil_holds"]), port["points_scale"]))
    except Refused as e:
        print("refused: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
