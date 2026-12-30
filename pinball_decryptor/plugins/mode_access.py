"""Spoken scores' words in a title's mode folder (PAD-2138, PAD-2357): Jersey Jack, Spooky,
Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball.

Stern's spoken scores (:mod:`.stern.accessibility`, PAD-1589) on the makers whose games carry PAD's mode runtime. When
the title's title.cfg says ``spoken_scores = on``, the Modes tab's build (and Try it) first makes the 34 number words
with the computer's own voice (:func:`..core.accessibility.make_words`, kept in a cache so a second build makes none)
and puts them in the mode folder, where every writer carries them to the machine (``mkjjpmodes.speak_files``)::

    <mode folder>/speak/speak_NN_<word>.wav    the words, 16-bit PCM WAV
    <mode folder>/.speak_cache/                  the voice's own files, kept between builds

With ``spoken_scores`` off the words are taken out again. With no voice the build goes on without them: the P-ROC
and Godot runtimes then add no Spoken Scores row, and the others keep the row but say nothing.

The callouts' words (``captions = on``, PAD-2489) go the same way: :func:`sync` writes the project's into the folder's
captions.cfg (:mod:`..core.captions`), so every place that packs a title's folder has both."""
import filecmp
import importlib
import os
import re
import shutil

from ..core import accessibility as AC
from ..core import captions as CC

DIR_NAME = "speak"
CACHE_NAME = ".speak_cache"

#: title.cfg keys that do something with no .mode file (tools/dp_emu/mkdpmulti.py keeps the same list)
#: PAD-2745: on The Big Lebowski the practice menu, the difficulty and the paused timers are PAD's own modes' only, and
#: a handicap counts with ball save seconds set
ALONE_KEYS = ("colour_blind", "spoken_scores", "coop", "competition", "handicap", "quiet_hours", "captions", "lamp_colours")


def _title_cfg(mode_dir):
    p = os.path.join(mode_dir, "title.cfg")
    out = {}
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.split(" #", 1)[0].strip()
                if "=" in line and not line.startswith(("#", ";")):
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def settings_on(mode_dir):
    """True when *mode_dir*'s title.cfg turns on a feature that needs no mode, so the folder is worth a card."""
    t = _title_cfg(mode_dir)
    # "off, red ff8800": the lamp colors of an unticked option, and "on" one with none changed
    return any(t.get(k, "").lower().split(",")[0].strip() not in ("", "off", "no", "none", "0")
               and not (k == "lamp_colours" and t[k].lower() in ("on", "yes"))
               and not (k == "handicap" and not re.search("[1-9]", t.get("handicap_ball_save", ""))) for k in ALONE_KEYS)


def wanted(mode_dir):
    """True when *mode_dir*'s title.cfg asks for spoken scores."""
    return bool(mode_dir) and _title_cfg(mode_dir).get("spoken_scores", "").lower() in ("on", "yes")


def clear(mode_dir):
    shutil.rmtree(os.path.join(mode_dir, DIR_NAME), ignore_errors=True)


def project_of(mod, label, project):
    """*project* when it can be one of title *label* (of maker module *mod*), else "": another game's callouts are not
    this one's."""
    from ..core import staged_modes as SM
    return project if project and SM.label_for(mod, "", project) in ("", label) else ""


def said_later(*_a, **_k):
    """A log for a build's look at the words on the interface's own thread: its worker makes them again and says so."""


def _word_times(cfg, title):
    """Whether the build says when each word is said (PAD-2578): always where the machine has a row for it, else as
    title.cfg has it."""
    from . import title_store
    MJ = title_store.checker()
    look = MJ.parse_captions(cfg.get("captions", ""))[1] or {}
    if look.get("words") or not title:
        return True
    return "words" in (MJ.caption_parts(title[0].load_port(title[1])) or ())


def _captions(mode_dir, log, project, title, progress=None, cancel=None):
    """The folder's captions.cfg, made from *project*'s callouts when that is a project of *title* ((module, label));
    with no project, or one of another game, the words the folder has stay."""
    cfg = _title_cfg(mode_dir)
    at = None
    if project and title and CC.on(cfg):
        from ..core import staged_modes as SM
        mod, label = title
        project = project_of(mod, label, project)
        key = next((c.split("_", 1)[0] for c in SM.MODULES if SM.module(c) is mod), "")
        if project and key in ("bof", "ap", "dp"):          # parity: the other makers' projects keep the game's own paths
            at = importlib.import_module(".mode_extras", __package__).game_path(key, label, project)
    CC.sync(project, mode_dir, cfg, log=log, at=at, times=_word_times(cfg, title), progress=progress, cancel=cancel)


def sync(mode_dir, log=None, project="", title=None, progress=None, cancel=None):
    """Make *mode_dir*'s ``speak/`` match its title.cfg: the 34 words when it asks for spoken scores, none when it does
    not, and its captions.cfg the callouts' words of *project*, a project of *title* ((module, label)).  Returns how
    many spoken words the folder carries (0 or 34); a voice that is missing or fails is a warning, never an error (the
    rest of the build goes on)."""
    log = log or (lambda *a, **k: None)
    if not mode_dir or not os.path.isdir(mode_dir):
        return 0
    _captions(mode_dir, log, project, title, progress, cancel)
    if not wanted(mode_dir):
        if os.path.isdir(os.path.join(mode_dir, DIR_NAME)):
            clear(mode_dir)
            log("Spoken scores: off for this game now; its spoken words were taken out of the mode folder.", "info")
        return 0
    try:
        made = AC.make_words(os.path.join(mode_dir, CACHE_NAME), log)
    except Exception as e:  # noqa: BLE001 - no voice, or it failed: the machine gets no Spoken Scores row
        log("Spoken scores: left out of this build: %s" % str(e).rstrip("."), "warning")
        clear(mode_dir)
        return 0
    out = os.path.join(mode_dir, DIR_NAME)
    os.makedirs(out, exist_ok=True)
    names = dict(AC.word_files())
    keep = set()
    for i, src in made:
        dst = os.path.join(out, names[i])
        keep.add(names[i])
        if not (os.path.isfile(dst) and filecmp.cmp(dst, src, shallow=False)):
            shutil.copyfile(src, dst)
    for fn in os.listdir(out):
        if fn not in keep:
            try:
                os.remove(os.path.join(out, fn))
            except OSError:
                pass
    log("Spoken scores: the %d number words go to the machine with this game's modes." % len(keep), "info")
    return len(keep)
