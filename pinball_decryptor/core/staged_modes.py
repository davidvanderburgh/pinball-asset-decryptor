"""PAD-2359: the custom modes the next Write carries, for every maker whose modes live in a title's own folder.

A Stern project keeps its modes in the project (``plugins/stern/mode_project.py``). Everyone else's are kept per
title in the app's settings folder (``jjp_modes/Wonka-v03.03`` and friends), and each maker's ``custom_modes`` module
knows where. This reads those folders for the Write tab's list and for the Write pipelines, and never makes one:
``title_dir(label)`` alone would create the folder and fill it with the title's examples.
"""

import importlib
import os
import re
import shutil

from . import title_buttons

#: a Modes capability (core/registry.py) -> (the module, its ``maker()`` key or None)
MODULES = {
    "jjp_modes": ("..plugins.jjp.custom_modes", None),
    "spooky_modes": ("..plugins.spooky.custom_modes", None),
    "pb_modes": ("..plugins.pb.custom_modes", None),
    "bof_modes": ("..plugins.bof.custom_modes", None),
    "ap_modes": ("..plugins.proc_modes", "ap"),
    "dp_modes": ("..plugins.proc_modes", "dp"),
    "cgc_modes": ("..plugins.padrules_modes", "cgm"),
    "spike1_modes": ("..plugins.padrules_modes", "s1m"),
    "pedretti_modes": ("..plugins.padrules_modes", "pgm"),
}
#: the makers whose Write packs the title's folder as it is, untouched examples too
PACKS_EXAMPLES = ("spooky_modes", "cgc_modes", "pedretti_modes")
#: the makers with a game whose update cannot hold a mode: Write puts that game's in a folder the Multi-boot tab puts
#: on a card. A module with a ``route(label)`` says it per title (Barrels of Fun: Labyrinth only).
CARD_ONLY = ("bof_modes", "dp_modes")
#: files of a title's folder besides its modes that the runtime plays
EXTRAS = ("clips.cfg", "themes.cfg", "sounds.cfg", "scorefeed.cfg", "buttons.cfg", "speaker.cfg", "lights.show",
          "pad_defaults.seed")
_MODE_EXTS = (".mode", ".stock")
#: the files of a title's folder the Write tab's list reads besides its modes
_LISTED = ("title.cfg", "scorefeed.cfg", "speaker.cfg", "lights.show", "sounds.cfg")
#: the makers whose title.cfg holds something that plays with no mode at all: the Attract tab's items (PAD-2136,
#: PAD-2358), the colour-blind and spoken-score options (PAD-2138, PAD-2357), and a JJP game's changed service menu
#: rows (PAD-2019)
# parity: the other makers' runtimes draw no attract items (plugins/jjp/maker_attract.py maker())
TITLE_CFG = ("jjp_modes", "spooky_modes", "pb_modes", "bof_modes", "ap_modes", "dp_modes", "spike1_modes")
#: PAD-2489: Spike 1 grows the game for the captions with no mode; its other options go on with a mode only.
# parity: the runtime there is linked in with the modes (tools/padvm/padrules.h), the captions are its one other user
_ONLY_CAPTIONS = ("spike1_modes",)
_TITLE_KEYS = (b"practice", b"idle_pause", b"coop", b"competition", b"handicap",             # PAD-2745
               b"attract_item", b"colour_blind", b"lamp_colours", b"spoken_scores", b"quiet_hours", b"captions", b"stock_setting")


def capability(mfr):
    """The Modes capability *mfr* has, or ""."""
    caps = getattr(mfr, "capabilities", None)
    return next((c for c in MODULES if getattr(caps, c, False)), "")


def module(cap):
    """The ``custom_modes`` module of a Modes capability, or None."""
    if cap not in MODULES:
        return None
    path, key = MODULES[cap]
    mod = importlib.import_module(path, __package__)
    return mod.maker(key) if key else mod


def label_for(mod, source, project):
    """The title a Write of *project* onto *source* is for: the card or update picked, else the project itself."""
    label = mod.label_for_card(source) if source else ""
    if not label and project and os.path.isdir(project) and hasattr(mod, "label_for_extract"):
        label = mod.label_for_extract(project)
    if not label and not source and project and os.path.isdir(project) and hasattr(mod, "label_for_project"):
        label = mod.label_for_project(project)
    return label or ""


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read().replace(b"\r\n", b"\n")
    except OSError:
        return None


def _is_example(mod, label, folder, name):
    mine = _read(os.path.join(folder, name))
    return mine is not None and mine == _read(os.path.join(mod.examples_dir(), label, name))


def staged(mod, label, examples=False):
    """``[(file, name)]`` of the modes in *label*'s folder, in the order the game loads them. The folder goes to the
    machine whole, so one mode of the person's own lists them all; a folder of nothing but the examples the Modes tab
    starts it with is nothing staged, unless *examples* (the maker's Write packs those too)."""
    folder = mod.title_dir(label, seed=False) if label else ""
    if not folder or not os.path.isdir(folder):
        return []
    names = sorted(n for n in os.listdir(folder) if n.endswith(_MODE_EXTS))
    if not examples and all(_is_example(mod, label, folder, n) for n in names):
        return []
    read_cfg = getattr(mod, "read_cfg", None)
    if read_cfg is None:                                # Pinball Brothers and Barrels of Fun read theirs with it too
        read_cfg = importlib.import_module("..plugins.spooky.custom_modes", __package__).read_cfg
    out = []
    for n in names:
        try:
            said = read_cfg(os.path.join(folder, n)).get("name")
        except Exception:                               # noqa: BLE001 - a broken file is still going to be packed
            said = ""
        out.append((n, said or os.path.splitext(n)[0]))
    return out


def title_extras(mod, label):
    """PAD-2438: what *label*'s title.cfg puts on the machine with no mode, in words: ``[(kind, words)]``, kind
    "attract", "access", "play" (PAD-2745) or "service". A Write of four attract clips and nothing else left them off without a word."""
    folder = mod.title_dir(label, seed=False) if label else ""
    raw = _read(os.path.join(folder, "title.cfg")) if folder else None
    if not raw or not any(k in raw for k in _TITLE_KEYS) or not any(mod is module(c) for c in TITLE_CFG):
        return []
    from ..plugins.jjp import maker_attract
    checker = maker_attract.grammar(mod)
    lines = [(k, v) for _n, k, v in checker.parse_cfg(raw.decode("utf-8", "replace"))]
    captions_only = any(mod is module(c) for c in _ONLY_CAPTIONS) or getattr(mod, "only_captions", lambda _l: False)(label)
    if captions_only:
        # PAD-2745: and practice, on a Spike 1 game with modes of its own (play_alone below asks its port)
        lines = [(k, v) for k, v in lines if k == "captions" or k == "practice" and mod is module("spike1_modes")]
    last = dict(lines)
    out = []
    items = [v for k, v in lines if k == "attract_item"]
    if items and not maker_attract.why_not(mod, label):
        exts = maker_attract.exts(mod, label)
        counts = {"clip": 0, "picture": 0, "text": 0, "": 0}
        for v in items:
            _problem, item = checker.parse_attract_item(v, exts)
            counts[item["kind"] if item else ""] += 1       # a line the check will refuse still counts
        out.append(("attract", ", ".join("%d %s%s" % (counts[k], said, "" if counts[k] == 1 else "s") for k, said in (
            ("clip", "clip"), ("picture", "picture"), ("text", "text card"), ("", "item")) if counts[k])))
    access = [said for on, said in (
        (checker.parse_colour_blind(last.get("colour_blind", ""))[1], "color blind colors"),
        (checker.lamp_colours_on(last), "lamp colors"),
        (checker.parse_spoken(last.get("spoken_scores", ""))[1], "spoken scores"),
        (checker.quiet_on(last), "quiet hours"),
        (checker.captions_on(last), "captions")) if on]
    if access and (captions_only or getattr(mod, "has_access", lambda _l: True)(label)):
        out.append(("access", ", ".join(access[:-1]) + " and " * (len(access) > 1) + access[-1]))
    if not captions_only or "practice" in last:
        play = [dict(checker.PLAY_WORDS)[k] for k in checker.play_alone(last, mod.load_port(label))]
        if play:
            out.append(("play", _joined(play)))
    rows = {v.split("|")[0].strip() for k, v in lines if k == "stock_setting"}
    if rows and maker_attract.is_jjp(mod):               # parity: only the JJP runtime adds rows for the stock game
        out.append(("service", "%d changed setting%s" % (len(rows), "" if len(rows) == 1 else "s")))
    return out


def anything(mod, label):
    """Whether *label*'s folder holds something the machine does not have: a mode of the person's, a random clip, a
    sound, the score feed, a light show, default settings, or a title.cfg line that plays with no mode."""
    folder = mod.title_dir(label, seed=False) if label else ""
    if not folder or not os.path.isdir(folder):
        return False
    return bool(staged(mod, label)) or any(
        os.path.getsize(p) > 0 for p in (os.path.join(folder, x) for x in EXTRAS) if os.path.isfile(p)) \
        or bool(title_extras(mod, label))


def beside_feed(folder):
    """PAD-2755: whether *folder* has an option besides the score feed: the one thing Alice's takes with no mode."""
    raw = _read(os.path.join(folder, "title.cfg")) or b""
    return any(re.match(rb"\s*(?:%s)\s*=" % b"|".join(_TITLE_KEYS), ln) for ln in raw.splitlines()) or any(
        os.path.isfile(p) and os.path.getsize(p) for p in (os.path.join(folder, x) for x in EXTRAS if x != "scorefeed.cfg"))


def word_timing(pipe):
    """What a build's word timing (PAD-2578) tells and asks its pipeline *pipe*: how far it is, whether to stop."""
    return {"progress": lambda n, of: pipe._progress(n, of, "Timing the captions' words…"),
            "cancel": lambda: getattr(pipe, "_cancelled", False)}


def pack_folder(mod, label, scratch, log=None, project="", progress=None, cancel=None):
    """The folder a Write packs for *label*. The title's own, or - when it holds no mode of the person's, only a
    random clip or a sound - a copy of it in *scratch* without the untouched example modes, so staging one clip does
    not put the examples on the machine. PAD-2370: the spoken scores' words are made here too, as the Modes tab's own
    build does: without them the machine's page has no Spoken Scores row, or one that says nothing. PAD-2489: and the
    captions' words, from *project*."""
    from ..plugins import mode_access
    folder = mod.title_dir(label, seed=False)
    mode_access.sync(folder, log=log, project=project, title=(mod, label), progress=progress, cancel=cancel)
    if staged(mod, label):
        return folder
    names = [n for n in os.listdir(folder) if n.endswith(_MODE_EXTS)]
    stems = {os.path.splitext(n)[0] for n in names}
    drop = {n for n in os.listdir(folder)
            if os.path.splitext(n)[0] in stems and _is_example(mod, label, folder, n)}
    out = os.path.join(scratch, label)
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(folder, out, ignore=lambda d, _n: drop if os.path.samefile(d, folder) else ())
    return out


def _feed_said(path):
    """What a ``scorefeed.cfg`` is there for: the score feed, the room lights (PAD-2529), or both."""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    lights = any(ln.startswith("light ") for ln in lines)
    # a feed switched off keeps its address, with "off" on a line of its own; the online boards go on without it
    feed = any(ln.startswith("feed ") for ln in lines) and "off" not in lines \
        or any(ln.startswith("board ") for ln in lines)
    return (["the score feed"] if feed else []) + (["room lights"] if lights else [])


def carries(mod, label):
    """What *label*'s folder puts on the machine, in words for the finish message, or ""."""
    folder = mod.title_dir(label, seed=False)
    n = len(staged(mod, label))
    words = ["%d custom mode%s" % (n, "" if n == 1 else "s")] if n else []
    for name, said in (("clips.cfg", "random clips"), ("themes.cfg", "themes"), ("sounds.cfg", "music and sound options"),
                       ("scorefeed.cfg", "the score feed"), ("buttons.cfg", "remote buttons"), ("speaker.cfg", "the speaker"),
                       ("lights.show", "light shows"),
                       ("pad_defaults.seed", "default settings")):
        p = os.path.join(folder, name)
        if os.path.isfile(p) and os.path.getsize(p):
            if name == "buttons.cfg" and not title_buttons.is_on(p):
                continue                                # PAD-2373: it says off, for a machine that had them on
            if name == "speaker.cfg" and not _speaker_on(p):
                continue
            words.extend(_feed_said(p) if name == "scorefeed.cfg" else [said])
    return _joined(words + _said(title_extras(mod, label)))


def _speaker_on(path):
    """PAD-2799: whether the ``speaker.cfg`` at *path* makes the machine a speaker, or says off."""
    return any(ln.startswith(b"fifo ") for ln in (_read(path) or b"").splitlines())


def _joined(words):
    return ", ".join(words[:-1]) + " and " + words[-1] if len(words) > 1 else "".join(words)


def _said(extras):
    return ["attract mode items (%s)" % words if kind == "attract" else
            "service menu changes" if kind == "service" else words for kind, words in extras]


def extras_words(extras):
    """:func:`title_extras` as one phrase for a log line."""
    return _joined(_said(extras))


def pending(mfr, source, project):
    """``[(file, name)]`` of the modes a Write of *project* carries on *mfr*'s game. Reads the picked file on some
    makers (Pinball Brothers), so off the window's thread."""
    cap = capability(mfr)
    if not cap:
        return []
    mod = module(cap)
    return staged(mod, label_for(mod, source, project), examples=cap in PACKS_EXAMPLES)


def pending_extras(mfr, source, project):
    """:func:`title_extras` of the title a Write of *project* is for."""
    cap = capability(mfr)
    if cap not in TITLE_CFG:
        return []
    mod = module(cap)
    return title_extras(mod, label_for(mod, source, project))


def pending_settings(mfr, source, project):
    """PAD-2684: ``[(words, tab)]`` of the settings kept in the title's folder that a Write of *project* puts on the
    machine: the score feed and the room lights, the light shows, the music and sound options."""
    cap = capability(mfr)
    if not cap:
        return []
    mod = module(cap)
    label = label_for(mod, source, project)
    folder = mod.title_dir(label, seed=False) if label else ""
    if not folder or not os.path.isdir(folder):
        return []
    held = [n for n in ("scorefeed.cfg", "lights.show", "sounds.cfg")
            if os.path.isfile(os.path.join(folder, n)) and os.path.getsize(os.path.join(folder, n))]
    out = []
    if "scorefeed.cfg" in held:
        out += [(w.replace("the ", "").capitalize(), "Network")
                for w in _feed_said(os.path.join(folder, "scorefeed.cfg"))]
    if _speaker_on(os.path.join(folder, "speaker.cfg")):
        out.append(("Speaker: phones can play music through the machine", "Network"))
    if "lights.show" in held:
        from ..plugins import maker_lights
        out.append(("Light shows", maker_lights.page_name(mfr.key)))
    if "sounds.cfg" in held:
        out.append(("Music and sound options", "Audio"))
    return out


def goes(mfr, source, project):
    """Where a Write puts those modes: "update" (in what it builds), "folder" (beside it, for the Multi-boot tab) or
    "nowhere" (this game's machine can't take them yet)."""
    cap = capability(mfr)
    if cap not in CARD_ONLY:
        return "update"
    mod = module(cap)
    label = label_for(mod, source, project)
    if hasattr(mod, "route"):
        return mod.route(label) or "nowhere"
    why = getattr(mod, "build_why", None)
    return "nowhere" if why and why(label) else "folder"


def fingerprint(mfr):
    """What :func:`pending`, :func:`pending_extras` and :func:`pending_settings` can depend on besides the project and
    the picked file: every title folder's files with their sizes and times. Cheap, reads no file, makes no folder."""
    cap = capability(mfr)
    if not cap:
        return ()
    root = module(cap).modes_root()
    out = []
    try:
        titles = sorted(os.listdir(root))
    except OSError:
        return ()
    for t in titles:
        try:
            with os.scandir(os.path.join(root, t)) as it:
                for e in it:
                    if e.name.endswith(_MODE_EXTS) or e.name in _LISTED:
                        st = e.stat()
                        out.append((t, e.name, st.st_mtime_ns, st.st_size))
        except OSError:
            continue
    return tuple(sorted(out))
