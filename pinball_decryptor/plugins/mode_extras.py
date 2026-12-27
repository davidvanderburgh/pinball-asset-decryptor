"""Music modes, sounds and random clips on Barrels of Fun, American Pinball and Dutch Pinball (PAD-2358).

The Audio and Video tabs' offers and the Write's step for the three makers whose games carry PAD's Godot and P-ROC
runtimes besides Spooky's.  The work is :mod:`.mode_sounds`' and :mod:`.mode_clips`'; here is what the three share:
which title a project is (its sounds' names say), and where the game keeps a project's file, as the runtimes match a
sound or a clip by the end of the path the game opens::

    Barrels of Fun     pck/_EDITABLE ASSETS/magic_dance-1a2b3c.wav    assets/sounds/music/magic_dance.wav
                       pck/assets/videos/attract.ogv                  assets/videos/attract.ogv
    American Pinball   assets/sounds/music/main.wav                   the same
    Dutch Pinball      1.15/assets/music/rug_mode4/rug_mode4.wav      assets/music/rug_mode4/rug_mode4.wav"""
import hashlib
import os

from . import mode_clips as MC
from . import mode_sounds as MS
from . import mode_themes as MT

CLIPS_NO_TITLE = ("The app cannot tell which game and version this project is, so it cannot give its clips random "
                  "ones. Extract the game again with this version of the app.")
CLIPS_NONE = "%s draws its animations from pictures and plays no clips."
#: PAD-2375: apiav, the program American Pinball's newer games show their screen and play their sounds with
APIAV_CLIPS = ("%s plays its clips in a separate video player that opens each file by itself, so the app cannot "
               "pick a different one each time. Replacing a clip still works.")
APIAV_SOUNDS = ("%s plays its sounds in a separate player that opens each file by itself. A sound can change with the "
                "music mode, but not play in turn, at random or on a shot.")
#: PAD-2516: a game whose modes run on the rules engine beside its program (Alice's Adventures in Wonderland)
RULES_CLIPS = "%s opens its clips by itself, so the app can't pick a different one each time. Replacing a clip still works."
RULES_SOUNDS = ("%s plays its music and sounds by itself, so the app can't pick a different one each time. Replacing a "
                "sound still works.")
PICKS = "the MUSIC MODE row on PAD's page of the operator menu"


def module(key):
    """The custom modes module of ``bof`` / ``ap`` / ``dp``."""
    if key == "bof":
        from .bof import custom_modes as CM
        return CM
    from . import proc_modes
    return proc_modes.maker(key)


def _bof_name(rel):
    """``(name, hash6)`` of an editable sound, ``(None, None)`` for any other file."""
    from .bof.inverse_converter import parse_source_name
    stem, hash6, _ext = parse_source_name(os.path.basename(rel))
    return stem, hash6


def guess_label(key, rels):
    """The title whose sounds the project's sound files (*rels*) are, or ``""``."""
    CM = module(key)
    names = []
    for r in rels or ():
        stem = _bof_name(r)[0] if key == "bof" else None
        names.append(stem + ".wav" if stem else r)
    # Houdini names most of its sounds apart from their files: one in five has its file's name
    return MS.guess_label(names, {t["label"]: CM.load_port(t["label"]) for t in CM.titles()}, share=8)


def label_for_project(key, project):
    """The title an extracted project is, from the names of its sounds, or ``""``."""
    rels = []
    for d, dirs, files in os.walk(project or ""):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        rels += [f for f in files if MS.is_sound(f)]
    return guess_label(key, rels)


def game_path(key, label, project=""):
    """rel -> where the game keeps that file (the end of its path on the machine), or ``""`` when it can't be told.
    A Barrels of Fun sound's is read off the extracted *project* (its music is in no list of the title's port), then
    off the port."""
    by_hash, pictures = {}, None
    if key == "bof":
        if project:
            from .bof.manufacturer import BOFManufacturer
            for rel, p in BOFManufacturer().game_paths(project).items():
                by_hash[_bof_name(rel)] = p
        paths = (module(key).load_port(label) or {}).get("sound_paths") or {}
        for p in paths.values():
            by_hash[os.path.splitext(os.path.basename(p))[0],
                    hashlib.md5(("res://" + p).encode("utf-8")).hexdigest()[:6]] = p

    def at(rel):
        nonlocal pictures
        rel = rel.replace("\\", "/")
        if key == "bof" and MS.is_sound(rel):
            return by_hash.get(_bof_name(rel), "")
        if key == "bof" and "/_EDITABLE ASSETS/" in rel:                # PAD-2497: a picture, by its .import
            if pictures is None:
                from .bof.manufacturer import BOFManufacturer
                pictures = BOFManufacturer().picture_paths(project) if project else {}
            return pictures.get(rel, "")
        k = ("/" + rel).rfind("/assets/")
        return rel[k:] if k >= 0 else rel
    return at


def _where_why(at):
    return lambda rel: "" if at(rel) else "This game's custom modes do not know where the game keeps this sound."


def _apiav(port):
    """Whether the title's screen and sounds are AP's own player's."""
    return (port or {}).get("screen") == "apiav"


def sounds_refusal(key, label):
    """Why *label*'s game cannot have music modes and sound options, or ``""``."""
    port = module(key).load_port(label) or {}
    if port.get("engine") == "padrules":
        # parity: Alice's Adventures in Wonderland plays its music from inside its own program, out of the rules' reach
        return RULES_SOUNDS % port["title"]
    return ""


def modes_only(port):
    """Why *port*'s game can change a sound with the music mode and nothing more, or ``""``."""
    # parity: the turns, shots and jukebox are made in procgame's SoundController, and an apiav title does not play
    # through one: its player is given another file for the music mode (PAD-2497)
    return APIAV_SOUNDS % port.get("title", "This game") if _apiav(port) else ""


def sounds_offer(key, project, rels):
    """The Audio tab's ``sound_modes_offer``."""
    label = guess_label(key, rels)
    why = sounds_refusal(key, label) if label else MS.NO_TITLE
    port = module(key).load_port(label) if label else None
    return MS.offer(rels, why, slot_why=_where_why(game_path(key, label, project)) if label else None, port=port,
                    project=project, picks=PICKS, modes_only=modes_only(port))


def clips_refusal(key, label):
    """Why *label*'s game cannot play a clip at random, or ``""``."""
    if not label:
        return CLIPS_NO_TITLE
    CM = module(key)
    port = CM.load_port(label) or {}
    if port.get("engine") == "padrules":
        # parity: its clips are opened by the game program, which the rules engine does not steer
        return RULES_CLIPS % port["title"]
    if key == "ap":
        # parity: Houdini, Oktoberfest and Valhalla draw every animation from png frames, so there is no clip to
        # swap; an apiav title's clips are opened by its player, not by the game's Python
        return (APIAV_CLIPS if _apiav(port) else CLIPS_NONE) % (port.get("title") or CM.display_name(label))
    return ""


def clips_offer(key, project, rels):
    """The Video tab's ``video_variants_offer``."""
    return MC.offer(rels, clips_refusal(key, label_for_project(key, project)))


def sync(key, label, project, log=None, cancel=None):
    """The project's random clips, music modes and sounds into *label*'s mode folder: every Write does it before it
    packs the modes.  A part that fails is said in the log and the rest still goes."""
    log = log or (lambda *a, **k: None)
    from ..core import title_buttons
    from .stern import clip_variants as CV
    CM = module(key)
    title_buttons.sync(key + "_modes", CM, label, project, log=log)    # PAD-2373
    clips, sounds, themes = bool(CV.load(project)), MS.any_wanted(project), MT.any_wanted(project)
    if not label:
        if clips or sounds or themes:
            log("Themes, music modes, sounds and random clips: the app has no custom-mode runtime for this game's "
                "version, so its pictures, sounds and clips stay as they are.", "warning")
        return 0
    folder = CM.title_dir(label, seed=clips or sounds or themes)
    at, n = game_path(key, label, project), 0
    port = CM.load_port(label) or {}
    try:
        why = clips_refusal(key, label)
        n += MC.sync(project, folder, log=log, cancel=cancel, can=lambda rel: why, at=at)
    except Exception as e:                              # noqa: BLE001 - the rest still goes
        log("Random clips skipped: %s" % e, "warning")
    try:
        no = sounds_refusal(key, label)
        n += MS.sync(project, folder, log=log, cancel=cancel, can=(lambda rel: no) if no else _where_why(at), at=at,
                     modes_only=modes_only(port), player="apiav" if _apiav(port) else "")
    except Exception as e:                              # noqa: BLE001 - the rest still goes
        log("Music modes and sounds skipped: %s" % e, "warning")
    try:
        n += MT.sync(key, label, project, folder, log=log, cancel=cancel, at=at)
    except Exception as e:                              # noqa: BLE001 - the rest still goes
        log("Themes skipped: %s" % e, "warning")
    return n
