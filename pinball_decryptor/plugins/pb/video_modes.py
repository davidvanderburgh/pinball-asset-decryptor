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


def cfg_lines(title, by_mode=False):
    """The runtime's own lines for the title (above). ``by_mode``: a video mode a custom mode starts (PAD-2037): the
    ball is held where the mode started, so no shooter lane and no start of its own."""
    t = _titles_module().TITLES[title]
    left, right, action, _word = buttons(title)
    hide = [n for n in (_switch(t, "UPPER LEFT BUTTON", "LEFT BUTTON 2"), _switch(t, "UPPER RIGHT BUTTON", "RIGHT BUTTON 2"),
                        _switch(t, "LAUNCH BUTTON")) if n is not None and n != action]
    ends = [n for n in (_switch(t, "TILT"), _switch(t, "ESCAPE")) if n is not None]
    lines = ["hide %s" % " ".join(str(x) for x in hide) if hide else "",
             "" if by_mode else "hold %d" % t["shooter"],
             "ends %s" % " ".join(str(x) for x in ends) if ends else "",
             # the flippers launch Queen's ball: holding both there is no way to start a play
             "start %d" % (0 if by_mode or _switch(t, "LAUNCH BUTTON") is None else START_MS)]
    if by_mode:
        lines.append("by mode")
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
    return H.write(folder, doc, out_dir, slug, MACHINE, (left, right, action), extra=extra, log=log,
                   words=_words(_word))


def _words(word):
    """The prompts' fixed words for a cabinet whose third button is START (Queen), else None (ACTION as written)."""
    if word != "START":
        return None
    from ...core.video_mode import compiler as C
    return dict(C.START_BUTTON_WORDS)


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
_SKIP = ("padvm.log", "padvm.shared", "padmodes.shared", ".start", ".replay", ".inputs", ".holds", ".go",
         "pad_input_trace", "pad_input_trace.1", "no_input_trace")


def _vm_names(vm_dir):
    """The files of ``vm_dir`` an update carries, as paths under it: its own files, then one level of sub-folders
    (PAD-2135: ``clips/``, the random clips the Video tab added). Sub-folders come with a trailing ``/``."""
    out = []
    for n in sorted(os.listdir(vm_dir)):
        p = os.path.join(vm_dir, n)
        if os.path.isdir(p):
            out.append(n + "/")
            out += [n + "/" + c for c in sorted(os.listdir(p))
                    if os.path.isfile(os.path.join(p, c)) and not c.endswith(_SKIP)]
        elif not n.endswith(_SKIP):
            out.append(n)
    return out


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
        # PAD-2374: a boot menu on the machine stays; its launcher preloads the game folder's pad/ the same way
        "[ -f /game/padboot/pinprog ] && gamedir=/game/padboot",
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
    names = _vm_names(vm_dir)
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
            if n.endswith("/"):
                add(pad + "vm/" + n, mode=0o777, is_dir=True)
                continue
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


def write_fast_update(vm_dir, src, out, runtime=None, progs=None):
    """Write ``out``: a Pinball Brothers FAST title's update (Predator: the machine's whole ``/opt/game``) carrying the
    video mode built in ``vm_dir``: the game's own programs from ``src`` as ``opt/game/<prog>.pad`` (beside their media,
    which they find beside themselves), the runtime and ``vm/`` in ``opt/game/pad/``, and in the programs' place
    :data:`WRAPPER` scripts that start them with it preloaded. *progs*: {"pinprog": bytes, ...} to put in instead of
    *src*'s own (the project's changed ones). Returns the members."""
    import io
    import tarfile
    import time
    names = _vm_names(vm_dir)
    if not any(n.endswith(".vmcfg") or n == MODES_CFG for n in names):   # PAD-2032: custom modes alone do
        raise ValueError("%s holds no video mode or custom modes the app built" % vm_dir)
    progs = dict(programs_of(src), **(progs or {}))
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
            if n.endswith("/"):
                add("opt/game/pad/vm/" + n, mode=0o777, is_dir=True)
                continue
            with open(os.path.join(vm_dir, n), "rb") as f:
                add("opt/game/pad/vm/" + n, f.read(), 0o666)
    return members


# ================================================================================================ PAD-2037
# Video modes made on the Modes tab: a custom mode (plugins/pb/custom_modes.py) names one (``video_mode = <slug>``)
# and the runtime plays it as the mode starts, the ball held where the mode started (a VUK, a scoop). Spooky's model
# (plugins/spooky/video_modes.py): the document in the title's mode folder, what the machine reads built beside it.
#
#     <title folder>/<slug>/video_mode.json   the document, its art (the Video modes editor)
#     <title folder>/<n>_<slug>.mode          its settings as a mode of the folder's (the Modes tab's form)
#     <title folder>/<slug>.vmcfg|.vmpack|.aN.rgba   built (:func:`build_mode`): ``by mode``, no start of its own
#
# The play pays as the mode's own points (pbmodes.h), so no ``scoreat``; a won play also pays the mode's
# complete_points and ends it complete, a lost one ends it.
DOC_FILE = "video_mode.json"
STAMP_DIR = "pb"                         # under the document's folder: the build's own (fonts baked, the stamp)
BUILD_VERSION = 1
#: the PB main screen (vidprog draws the play over it, fitted)
SCREENS = ((1920, 1080),)


class VideoModeError(ValueError):
    """A video mode that cannot go on the machine, in words for the person."""


def _cm():
    from . import custom_modes as CM
    return CM


def title_of(label):
    """The PB title key (``queen``...) of a custom-modes label (``queen-2.1G``)."""
    return ((_cm().load_port(label) or {}).get("game") or "").lower()


def can_play(label):
    """``(True, "")`` when the title's modes can start a video mode, else ``(False, why)``."""
    CM = _cm()
    p = CM.load_port(label)
    if not p:
        return False, "this game has no mode runtime"
    if title_of(label) not in _titles_module().TITLES:
        return False, "PAD does not know %s's buttons" % CM.display_name(label, p)
    if not CM.mk().ms().video_ok(p):
        return False, "video modes are not on %s yet" % CM.display_name(label, p)
    return True, ""


def button_words(label):
    return _words(buttons(title_of(label))[3]) or {}


def _sw_names(label):
    """The port's switch names by number (the names the mode files use)."""
    return {n: k for k, n in ((_cm().load_port(label) or {}).get("switch_ids") or {}).items()}


def holder_switches(label):
    """The title's ball holders by switch name, a VUK's first, then a scoop's... (the ball rests there while the play
    runs: the runtime turns the game's coils off)."""
    from ..jjp import video_modes as JV
    names = sorted(set(_sw_names(label).values()))

    def rank(s):
        return next(i for i, w in enumerate(JV.HOLDER_WORDS) if w in s.lower()), s
    return sorted((s for s in names if any(w in s.lower() for w in JV.HOLDER_WORDS)), key=rank)


def place(label):
    """What the Video modes editor says about a PB title: its name, its buttons, its screen."""
    from ..jjp import video_modes as JV
    CM = _cm()
    p = CM.load_port(label) or {}
    ok, why = can_play(label)
    left = right = third = ""
    word = "LAUNCH"
    if ok:
        names = _sw_names(label)
        l, r, a, word = buttons(title_of(label))
        left, right, third = names.get(l, str(l)), names.get(r, str(r)), names.get(a, str(a))
    return {"kind": "pb", "maker": "Pinball Brothers", "label": label, "game": CM.display_name(label, p),
            "button": word, "switch": third, "left": left, "right": right,
            "screens": [JV.screen(w, h) for w, h in SCREENS], "holders": holder_switches(label), "can_run": ok,
            "why": why}


def doc_dir(label, slug):
    return os.path.join(_cm().title_dir(label), slug)


def doc_path(label, slug):
    return os.path.join(doc_dir(label, slug), DOC_FILE)


def video_slugs(label):
    root = _cm().title_dir(label)
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [n for n in names if not n.startswith(".") and os.path.isfile(os.path.join(root, n, DOC_FILE))]


def mode_file_of(label, slug):
    CM = _cm()
    for fn in CM.mode_files(label):
        if CM.read_mode(label, fn).get("video_mode", "") == slug:
            return fn
    return ""


def machine_files(label, slug):
    from ...core.video_mode import host_files as H
    return H.names(slug, _cm().title_dir(label))


def _new_slug(label, title):
    import re
    CM = _cm()
    s = re.sub(r"[^a-z0-9]+", "_", (title or "video mode").lower()).strip("_")[:40] or "video_mode"
    if not s[0].isalpha():
        s = "vm_" + s
    base, n = s, 2
    taken = set(video_slugs(label)) | {f[:-5].split("_", 1)[-1] for f in CM.mode_files(label)}
    while s in taken or os.path.exists(doc_dir(label, s)):
        s = "%s_%d" % (base[:40], n)
        n += 1
    return s


def new_video_mode(label, title="My video mode", kind=None, starter=None, look=None):
    """A new video mode on the title: its document (a starter game's copy, a kind's, or a blank one) and the
    ``.mode`` that plays it, started at the title's first ball holder. Returns ``(slug, mode file)``."""
    import collections
    from ...core.video_mode import document as D
    CM = _cm()
    ok, why = can_play(label)
    if not ok:
        raise ValueError("No video modes on this game: " + why)
    if len(CM.mode_files(label)) >= CM.MAX_MODES:
        raise ValueError("a title takes %d modes; delete one first" % CM.MAX_MODES)
    title = (title or "").strip() or "My video mode"
    slug = _new_slug(label, title)
    md = doc_dir(label, slug)
    os.makedirs(md, exist_ok=True)
    doc_id = slug.replace("_", "-")
    if starter:
        from ...core.video_mode import starters as ST
        ST.copy_into(str(starter), md, doc_id, title, look)
    elif kind:
        from ...core.video_mode import kinds as K
        doc, art = K.new_doc(str(kind), doc_id, title)
        K.write_files(md, doc, art)
        D.save(os.path.join(md, DOC_FILE), doc)
    else:
        D.save(os.path.join(md, DOC_FILE), D.new(doc_id, title))
    holders = holder_switches(label)
    v = collections.OrderedDict([
        ("name", title), ("title", title.upper()), ("video_mode", slug), ("start", holders[0] if holders else ""),
        ("points", "0"), ("seconds", "300"), ("complete", "0"), ("panel", "none")])
    fn = CM._next_file(label, title)
    CM.write_mode(label, fn, v)
    return slug, fn


def digest(label, slug):
    import hashlib
    import json
    from ..jjp import video_modes as JV
    h = hashlib.sha256(b"pad pb video mode build %d\0" % BUILD_VERSION)
    h.update(json.dumps([buttons(title_of(label)), cfg_lines(title_of(label), True)], sort_keys=True).encode() + b"\0")
    for rel, p in JV._inputs(doc_dir(label, slug)):
        if rel.split("/")[0] == STAMP_DIR:
            continue
        st = os.stat(p)
        h.update(rel.encode("utf-8") + b"\0")
        if st.st_size > (4 << 20):
            h.update(b"big %d %d\0" % (st.st_size, st.st_mtime_ns))
            continue
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def build_mode(label, slug, force=False, log=None):
    """Build video mode ``slug`` of the title into its mode folder, for its custom mode to start. True when it wrote
    anything; raises :class:`VideoModeError` naming what stops it going on the machine."""
    import json
    from ...core.video_mode import document as D
    from ...core.video_mode import host_files as H
    ok, why = can_play(label)
    if not ok:
        raise VideoModeError("video mode %s cannot go on this game: %s" % (slug, why))
    folder = doc_dir(label, slug)
    root = _cm().title_dir(label)
    stamp_dir = os.path.join(folder, STAMP_DIR)
    stamp = os.path.join(stamp_dir, "build.json")
    key = digest(label, slug)
    if not force:
        try:
            with open(stamp, encoding="utf-8") as f:
                if json.load(f).get("digest") == key and os.path.isfile(os.path.join(root, slug + ".vmpack")):
                    return False
        except (OSError, ValueError):
            pass
    try:
        doc = D.load(os.path.join(folder, DOC_FILE))
    except Exception as e:                                   # noqa: BLE001 - the person's words for any broken file
        raise VideoModeError("video mode %s: its video_mode.json does not load (%s)" % (slug, e)) from None
    title = title_of(label)
    left, right, action, word = buttons(title)
    os.makedirs(stamp_dir, exist_ok=True)
    try:
        r = H.write(folder, doc, root, slug, MACHINE, (left, right, action), extra=cfg_lines(title, by_mode=True),
                    stamp_dir=stamp_dir, log=log, words=_words(word))
    except H.MachineFilesError as e:
        raise VideoModeError(str(e)) from None
    with open(stamp, "w", encoding="utf-8") as f:
        json.dump({"digest": key, "version": BUILD_VERSION, "title": doc.get("title") or slug,
                   "pack_bytes": r.get("pack_bytes"), "pictures": r.get("pictures"), "button": word}, f, indent=1)
    if log:
        log("Video mode %s: built for %s (%d bytes of pack, %d pictures; its third button is %s)."
            % (slug, label, r.get("pack_bytes") or 0, r.get("pictures") or 0, word))
    return True


def refresh(label, log=None):
    """Every video mode of the title built where it changed. Returns the slugs written; raises naming each broken one."""
    out, broken = [], []
    for slug in video_slugs(label):
        try:
            if build_mode(label, slug, log=log):
                out.append(slug)
        except VideoModeError as e:
            broken.append(str(e))
    if broken:
        raise VideoModeError("; ".join(broken))
    return out


def delete(label, slug):
    import shutil
    for n in machine_files(label, slug):
        os.remove(os.path.join(_cm().title_dir(label), n))
    shutil.rmtree(doc_dir(label, slug), ignore_errors=True)
