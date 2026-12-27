"""Spoken scores' words in a title's mode folder (PAD-2138, PAD-2357): Jersey Jack, Spooky,
Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball.

Stern's spoken scores (:mod:`.stern.accessibility`, PAD-1589) on the makers whose games carry PAD's mode runtime. When
the title's title.cfg says ``spoken_scores = on``, the Modes tab's build (and Try it) first makes the 34 number words
with the computer's own voice (:func:`..core.accessibility.make_words`, kept in a cache so a second build makes none)
and puts them in the mode folder, where every writer carries them to the machine (``mkjjpmodes.speak_files``)::

    <mode folder>/speak/speak_NN_<word>.wav    the words, 16-bit PCM WAV
    <mode folder>/.speak_cache/                  the voice's own files, kept between builds

With ``spoken_scores`` off the words are taken out again. With no voice the build goes on without them: the P-ROC
and Godot runtimes then add no Spoken Scores row, and the others keep the row but say nothing."""
import filecmp
import os
import shutil

from ..core import accessibility as AC

DIR_NAME = "speak"
CACHE_NAME = ".speak_cache"

#: title.cfg keys that do something with no .mode file (tools/dp_emu/mkdpmulti.py keeps the same list)
ALONE_KEYS = ("practice", "colour_blind", "spoken_scores", "coop", "competition", "handicap", "difficulty", "idle_pause",
              "quiet_hours")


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
    return any(t.get(k, "").lower() not in ("", "off", "no", "none", "0") for k in ALONE_KEYS)


def wanted(mode_dir):
    """True when *mode_dir*'s title.cfg asks for spoken scores."""
    return bool(mode_dir) and _title_cfg(mode_dir).get("spoken_scores", "").lower() in ("on", "yes")


def clear(mode_dir):
    shutil.rmtree(os.path.join(mode_dir, DIR_NAME), ignore_errors=True)


def sync(mode_dir, log=None):
    """Make *mode_dir*'s ``speak/`` match its title.cfg: the 34 words when it asks for spoken scores, none when it does
    not.  Returns how many words the folder carries (0 or 34); a voice that is missing or fails is a warning, never an
    error (the rest of the build goes on)."""
    log = log or (lambda *a, **k: None)
    if not mode_dir or not os.path.isdir(mode_dir):
        return 0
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
