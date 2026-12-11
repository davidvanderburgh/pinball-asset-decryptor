"""Video modes on a Pinball Brothers game with PB's own I/O boards: Alien, ABBA, Queen (PAD-1677, epic PAD-1654).

A PB title has no mode runtime of its own, so PAD brings one: ``tools/padvm/padvm_pbio.so``, preloaded into both of the
machine's programs (pinprog, the rules; vidprog, the screens) - its header says how it reads and holds the buttons,
turns the coils off, holds the ball in the shooter lane and draws over the main screen. It reads the files
:func:`build` writes (``core/video_mode/host_files.py``) from ``$PADVM_DIR``, plus these lines of its own:

    hide <sw...>     the other flipper buttons and the launch button: the rules never see them pressed in a play
    hold <sw>        the shooter lane: the ball waits there; it leaving ends the play
    ends <sw...>     the tilt and the coin door's ESCAPE: going active ends the play
    start <ms>       both flipper buttons held this long with the ball in the shooter lane starts a play (0: only
                     when asked for, from the app)

The buttons are each title's own, by the names its program gives its switches (``tools/pbio_emu/pbiotitles.py``, read
off the games): the LEFT and RIGHT BUTTONs, and Action - the LAUNCH BUTTON where it has one (Alien, ABBA). Queen has
none (its flippers launch the ball, both at once), so its Action is the START BUTTON, and as both flippers held would
launch the held ball, a play there starts only when asked for.
"""

from __future__ import annotations

import importlib.util
import os

MACHINE = "pb"
RUNTIME = "padvm_pbio.so"
START_MS = 1000
_TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                      "tools")


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_TOOLS, *rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _titles_module():
    """Every PB title in one table: the I/O-board ones (tools/pbio_emu/pbiotitles.py) as they are, and the FAST ones
    (Predator, tools/pb_emu/pbtitles.py) in the same shape: switch numbers as ints, ``shooter``, ``fast`` with the
    drivers that launch the ball, and ``dir`` "" (its game is the update's whole /opt/game, not /game/<dir>)."""
    import types
    merged = dict(_load("pad_pbiotitles", ("pbio_emu", "pbiotitles.py")).TITLES)
    for key, t in _load("pad_pbtitles", ("pb_emu", "pbtitles.py")).TITLES.items():
        merged[key] = {"name": t["title"], "switches": {int(k): v for k, v in t["switches"].items()},
                       "shooter": t["shooter_switch"], "dir": "", "fast": list(t.get("launch_drivers", []))}
    return types.SimpleNamespace(TITLES=merged)


def titles():
    """Every PB title: the I/O-board ones (``abba``, ``alien``, ``queen``) and the FAST one (``predator``)."""
    return sorted(_titles_module().TITLES)


def io_titles():
    """The titles on PB's own I/O boards, whose update the machine installs under /game/<dir> (:func:`write_update`)."""
    return sorted(k for k, t in _titles_module().TITLES.items() if t.get("dir"))


def _switch(t, *names):
    by_name = {s: n for n, s in t["switches"].items()}
    for name in names:
        if name in by_name:
            return by_name[name]
    return None


def buttons(title):
    """``(left, right, action, word)``: the title's switch numbers for the play's three buttons, and what Action is."""
    t = _titles_module().TITLES[title]
    left, right = _switch(t, "LEFT BUTTON"), _switch(t, "RIGHT BUTTON")
    launch = _switch(t, "LAUNCH BUTTON")
    if launch is not None:
        return left, right, launch, "LAUNCH"
    return left, right, _switch(t, "START BUTTON"), "START"


def cfg_lines(title):
    """The runtime's own lines for the title (above)."""
    t = _titles_module().TITLES[title]
    left, right, action, _word = buttons(title)
    hide = [n for n in (_switch(t, "UPPER LEFT BUTTON", "LEFT BUTTON 2"), _switch(t, "UPPER RIGHT BUTTON", "RIGHT BUTTON 2"),
                        _switch(t, "LAUNCH BUTTON")) if n is not None and n != action]
    ends = [n for n in (_switch(t, "TILT"), _switch(t, "ESCAPE")) if n is not None]
    lines = ["hide %s" % " ".join(str(x) for x in hide) if hide else "",
             "hold %d" % t["shooter"],
             "ends %s" % " ".join(str(x) for x in ends) if ends else "",
             # the flippers launch Queen's ball: holding both there is no way to start a play
             "start %d" % (0 if _switch(t, "LAUNCH BUTTON") is None else START_MS)]
    if "fast" in t:                                   # a FAST Neuron: its lines, and the auto-launcher held off
        lines += ["proto fast"] + (["block %s" % " ".join(str(d) for d in t["fast"])] if t["fast"] else [])
    return [x for x in lines if x]


def build(folder, doc, out_dir, slug, title, log=None, pinprog=None):
    """Write the video mode ``slug`` (its folder and loaded document) for ``title`` into ``out_dir``: what
    ``$PADVM_DIR`` holds on the machine and in the emulator. ``pinprog`` (its bytes or path), the game program the
    mode is for: a stripped one gets the ``scoreat`` line (:mod:`.score_sigs`), so a finished play still pays into
    its score. Returns :func:`host_files.write`'s summary."""
    from ...core.video_mode import host_files as H
    left, right, action, _word = buttons(title)
    extra = cfg_lines(title)
    if pinprog is not None:
        from . import score_sigs
        blob = _blob(pinprog)
        line = score_sigs.cfg_line(blob)
        if line and not _has_symbols(blob):
            extra.append(line)
        elif not line and log:
            log("this game program's score is not found: a finished play does not pay into it")
    return H.write(folder, doc, out_dir, slug, MACHINE, (left, right, action), extra=extra, log=log)


def _blob(pinprog):
    if isinstance(pinprog, (bytes, bytearray)):
        return bytes(pinprog)
    with open(pinprog, "rb") as f:
        return f.read()


def _has_symbols(blob):
    """The door finds a program's score by its own symbol table when it has one."""
    from . import score_sigs
    try:
        return ".symtab" in score_sigs._sections(blob)
    except (ValueError, KeyError):
        return False


#: the first line of the /etc/pinball.conf a PAD update writes (the machine's own holds only ``gamedir=``)
CONF_MARK = "# PAD video mode (PAD-1677)"
#: custom rule modes (PAD-2032, tools/pb_modes/mkpbmodes.py): the same runtime reads them from the same folder
MODES_CFG = "padmodes.cfg"
_SKIP = ("padvm.log", "padvm.shared", "padmodes.shared", ".start", ".replay", ".inputs", ".holds", ".go")


def conf_text(title):
    """/etc/pinball.conf for the machine: its own ``gamedir=`` line, then the preload. Both init scripts (S02pinprog,
    S11vidprog) source it just before ``cd $gamedir; ./pinprog`` / ``./vidprog``; the preload is exported only while
    ``$gamedir/pad`` holds the runtime, a video mode and the md5 of the pinprog the mode was built for (Alien 4.0
    and 4.1.2 are the same size), so any other
    pinprog (a later update of the maker's) plays as it shipped."""
    d = _titles_module().TITLES[title]["dir"]
    return "\n".join([
        CONF_MARK,
        "gamedir=/game/%s" % d,
        'if [ -f $gamedir/pad/%s ] && [ -d $gamedir/pad/vm ] && [ -f $gamedir/pinprog ] && '
        '[ "$(md5sum < $gamedir/pinprog | cut -d" " -f1)" = "$(cat $gamedir/pad/pinprog.md5 2>/dev/null)" ]; then'
        % RUNTIME,
        "    export PADVM_DIR=$gamedir/pad/vm LD_PRELOAD=$gamedir/pad/%s" % RUNTIME,
        "fi",
        ""])


def write_update(vm_dir, title, pinprog, out, runtime=None):
    """Write ``out`` (a ``pb*.upd``: the machine's own update, a gzipped tar its S12zupdate.sh unpacks over ``/`` from
    the USB stick) carrying the video mode the app built in ``vm_dir`` for ``title``: ``etc/pinball.conf``
    (:func:`conf_text`) and ``game/<dir>/pad/`` (the runtime, ``pinprog.md5``, ``vm/``). ``pinprog`` is the game
    program the mode is for, its path or bytes (its md5 is the gate). Returns the member names."""
    import io
    import tarfile
    import time
    name = os.path.basename(out)
    if not (name.startswith("pb") and name.endswith(".upd")):
        raise ValueError("%s: the machine only installs pb*.upd" % name)
    names = sorted(n for n in os.listdir(vm_dir) if not n.endswith(_SKIP))
    if not any(n.endswith(".vmcfg") or n == MODES_CFG for n in names):   # PAD-2032: custom modes alone do
        raise ValueError("%s holds no video mode or custom modes the app built" % vm_dir)
    runtime = runtime or os.path.join(_TOOLS, "padvm", RUNTIME)
    pad = "game/%s/pad/" % _titles_module().TITLES[title]["dir"]
    now = int(time.time())
    members = []
    with tarfile.open(out, "w:gz", format=tarfile.GNU_FORMAT) as tf:
        def add(arc, data=None, mode=0o644, is_dir=False):
            ti = tarfile.TarInfo(arc.rstrip("/"))
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = now
            ti.mode = mode
            if is_dir:
                ti.type = tarfile.DIRTYPE
                tf.addfile(ti)
            else:
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            members.append(ti.name)
        add("etc/pinball.conf", conf_text(title).encode("ascii"))
        add(pad, mode=0o755, is_dir=True)
        with open(runtime, "rb") as f:
            add(pad + RUNTIME, f.read(), 0o755)
        import hashlib
        add(pad + "pinprog.md5", hashlib.md5(_blob(pinprog)).hexdigest().encode("ascii") + b"\n")
        add(pad + "vm/", mode=0o777, is_dir=True)
        for n in names:
            with open(os.path.join(vm_dir, n), "rb") as f:
                add(pad + "vm/" + n, f.read(), 0o666)
    return members


#: the wrapper a FAST title's update puts where the game program was (its first lines say whose it is)
WRAPPER = """#!/bin/sh
# PAD video mode (PAD-1677): starts the game's own %(prog)s (%(prog)s.pad beside it, from the update it came in: it finds
# its media beside itself) with the video mode runtime preloaded. The maker's next update puts the real %(prog)s back.
d=$(cd "$(dirname "$0")" && pwd)
exec env LD_PRELOAD="$d/pad/%(rt)s${LD_PRELOAD:+:$LD_PRELOAD}" PADVM_DIR="$d/pad/vm" "$d/%(prog)s.pad" "$@"
"""


def fast_update_name(src):
    """Ours is the next delta after the update brought: ``<game>_game_<version>_1.upd`` (the machine's own naming)."""
    base = os.path.basename(src)
    if not base.lower().endswith(".upd") or "_game_" not in base:
        raise ValueError("%s: not a Pinball Brothers game update (<game>_game_<version>.upd)" % base)
    return base[:-4] + "_1.upd"


def programs_of(src):
    """{"pinprog": bytes, "vidprog": bytes} from a FAST title's update (``opt/game/...``)."""
    import tarfile
    got = {}
    try:
        with tarfile.open(src, "r:gz") as tf:
            for m in tf:
                n = m.name.lstrip("./")
                if n in ("opt/game/pinprog", "opt/game/vidprog") and m.isfile():
                    got[n.rsplit("/", 1)[1]] = tf.extractfile(m).read()
                    if len(got) == 2:
                        break
    except (tarfile.TarError, OSError, EOFError) as e:
        raise ValueError("%s does not read as a Pinball Brothers update (%s)" % (os.path.basename(src), e))
    if len(got) != 2:
        raise ValueError("%s carries no opt/game/pinprog and vidprog: bring the update with this machine's programs"
                         % os.path.basename(src))
    return got


def write_fast_update(vm_dir, src, out, runtime=None):
    """Write ``out``: a Pinball Brothers FAST title's update (Predator: the machine's whole ``/opt/game``) carrying the
    video mode built in ``vm_dir``: the game's own programs from ``src`` as ``opt/game/<prog>.pad`` (beside their media,
    which they find beside themselves), the runtime and ``vm/`` in ``opt/game/pad/``, and in the programs' place
    :data:`WRAPPER` scripts that start them with it preloaded. Returns the members."""
    import io
    import tarfile
    import time
    names = sorted(n for n in os.listdir(vm_dir) if not n.endswith(_SKIP))
    if not any(n.endswith(".vmcfg") or n == MODES_CFG for n in names):   # PAD-2032: custom modes alone do
        raise ValueError("%s holds no video mode or custom modes the app built" % vm_dir)
    progs = programs_of(src)
    runtime = runtime or os.path.join(_TOOLS, "padvm", RUNTIME)
    now = int(time.time())
    members = []
    with tarfile.open(out, "w:gz", format=tarfile.GNU_FORMAT) as tf:
        def add(arc, data=None, mode=0o644, is_dir=False):
            ti = tarfile.TarInfo(arc.rstrip("/"))
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = now
            ti.mode = mode
            if is_dir:
                ti.type = tarfile.DIRTYPE
                tf.addfile(ti)
            else:
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            members.append(ti.name)
        add("opt/game/pad/", mode=0o755, is_dir=True)
        with open(runtime, "rb") as f:
            add("opt/game/pad/" + RUNTIME, f.read(), 0o755)
        for prog in ("pinprog", "vidprog"):
            add("opt/game/%s.pad" % prog, progs[prog], 0o775)
            add("opt/game/" + prog, (WRAPPER % {"prog": prog, "rt": RUNTIME}).encode("ascii"), 0o775)
        add("opt/game/pad/vm/", mode=0o777, is_dir=True)
        for n in names:
            with open(os.path.join(vm_dir, n), "rb") as f:
                add("opt/game/pad/vm/" + n, f.read(), 0o666)
    return members
