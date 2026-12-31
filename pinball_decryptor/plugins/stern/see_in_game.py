"""PAD-2289: which of the game's own moments plays a project's sound, clip or picture.

Joins what the app already reads off a card to the modes the emulator can start:

* a sound: its requests (``sound_requests.tsv``) and the modes whose code asks for them
  (``clip_modes.CardClips.sound_reading``)
* a clip: its name in the game's clip banks and the modes that play it (``clip_modes``)
* a picture, or a scene's own clip: the scene it is in and the modes that name the scene
  (``engine.program_mode_scenes``)

A mode is matched to a start by its name (``game_mode_start``): the port's number for a mode is not
the program's. After the mode comes the direct request, for a mode that has not played the asset or
an asset no startable mode plays; there is none for a picture, which only shows with its screen.
"""
import os
import re

from ...core.see_in_game import AUDIO, DIRECT, IMAGE, MODE, VIDEO, Plan, Target
from . import game_mode_start as GMS

WHY_NO_PORT = "This game version has no mode list yet, so the app can't bring it up in the emulator."
WHY_NO_CARD = "The card this project came from is not on this PC, so the emulator can't run it."
WHY_SOUND = "The app doesn't know what makes the game play this sound."
WHY_CLIP = "The app doesn't know when the game plays this clip."
WHY_PICTURE = "The app doesn't know which of the game's modes shows this picture."
WHY_PICTURE_MODE = "This picture shows in %s, which the app can't start in this game version."


def class_names(cls, label=""):
    """The normalised names a mode class may go by: its label, then the class with the game's own
    prefix or tail taken off (``cbattle_mystique``, ``cagony_mode``)."""
    out = []
    bare = re.sub(r"_mode$", "", cls or "", flags=re.I)
    for name in (label, cls, bare, re.sub(r"^(cmode_|c)", "", cls or ""), re.sub(r"^(cmode_|c)", "", bare)):
        k = GMS._norm(name or "")
        if k and k not in out:
            out.append(k)
    return out


def starts_for(classes, starts, label):
    """The startable modes (``game_mode_start.modes`` rows) the mode *classes* are, in the classes' order."""
    by_name = {GMS._norm(m["label"]): m for m in starts}
    out = []
    for cls in classes:
        hit = next((by_name[k] for k in class_names(cls, label(cls)) if k in by_name), None)
        if hit is not None and hit not in out:
            out.append(hit)
    return out


def _mode_targets(classes, starts, label):
    return [Target(MODE, m["label"], (m["route"], str(m["n"]))) for m in starts_for(classes, starts, label)]


def _name(rel):
    return os.path.splitext(os.path.basename(rel))[0]


def plan_sound(project, rel, clips, starts):
    from . import clip_sounds as CS
    plan = Plan(AUDIO, rel, _name(rel))
    m = CS._IDX_RE.search(os.path.basename(rel))
    idx = int(m.group(1)) if m else None
    uses = CS.sound_uses(project)
    if uses is None:
        plan.why = CS.sound_uses_why(project) or WHY_SOUND
        return plan
    asks = uses.get(idx) or []
    if not asks:
        plan.why = WHY_SOUND
        return plan
    # the requests that may start with it before the ones it is only a later part of
    reqs = CS.read_requests(project)
    asks = sorted(asks, key=lambda a: idx not in (reqs.get(a[0]) or {"idx": ()})["idx"])
    plan.name = next((n for _r, n in asks if n), "") or plan.name
    if clips is not None:
        want = {r for r, _n in asks}
        classes = [c for c, calls in (clips.sound_reading.modes or {}).items()
                   if any(int(call[0]) in want for call in calls)]
        plan.targets += _mode_targets(sorted(classes), starts, clips.reading.label)
    key = next((k for k, i in CS.read_keys(project).items() if i == idx), "")
    request = str(asks[0][0])
    plan.targets.append(Target(DIRECT, plan.name, ("sound", request) + ((key,) if key else ())))
    return plan


def run_moved(live_set):
    """The keys the replaced sounds of the run on *live_set* (``{"out": its override set}``) moved
    to; none in a run without edits."""
    from .engine import read_override_manifest
    return read_override_manifest(live_set["out"]).get("sound_keys") or {} if live_set else {}


def moved_args(args, moved):
    """A direct request's *args* for a run whose edits gave sounds a record of their own (PAD-2710):
    *moved* is its set's ``sound_keys`` (:func:`.engine.moved_sound_keys`). The stock key names a
    record whose audio the build took out, so the game is asked for the new one, or, for a sound
    in a sound bank, for its request alone."""
    if len(args) < 3 or args[0] != "sound" or args[2].lower() not in (moved or {}):
        return args
    now = moved[args[2].lower()]
    return args[:2] + ((now,) if now else ())


def _scene_plan(plan, project, dirs, starts, label, why):
    """The modes that name one of the scene directories *dirs*, those of the scene the fewest modes
    name first: a screen of one mode's own says more than one that many of them share."""
    from .engine import program_mode_scenes
    named = {c: set(ks) for c, ks in program_mode_scenes(project).items()}
    found = []
    for d in dirs:
        parts = [p for p in (d or "").replace("\\", "/").split("/") if p]
        keys = {"/".join(parts[-n:]) for n in (1, 2) if len(parts) >= n}
        users = sorted(c for c, ks in named.items() if keys & ks)
        if users:
            found.append((len(users), parts[-1], users))
    found.sort()
    classes = [c for _n, _scene, users in found for c in users]
    for _n, scene, users in found:
        for target in _mode_targets(users, starts, label):
            if target not in plan.targets:
                plan.targets.append(target)
                if not re.fullmatch(r"[0-9a-f]{32,}", scene):    # most cards name a scene by a hash
                    plan.scene = plan.scene or scene
    if not plan.targets and not plan.why:
        plan.why = WHY_PICTURE_MODE % label(classes[0]) if classes and plan.kind == IMAGE else why
    return plan


def plan_clip(project, rel, clips, starts):
    from . import clip_modes as CM
    plan = Plan(VIDEO, rel, _name(rel))
    if clips is None:
        plan.why = WHY_CLIP
        return plan
    copy = next((r for r in CM.records(project) if r.get("rel") == rel), None)
    if copy is not None:                                 # a mode's own copy of a shared clip
        name, classes = copy["name"], [copy["mode"]]
    else:
        name = clips.name_of.get(rel) or clips.twin_of.get(rel) or ""
        classes = clips.modes_of_rel(rel)
    if not name:                                         # a scene's own clip shows with its scene
        scene = clips.scene_of.get(rel)
        return _scene_plan(plan, project, [scene] if scene else [], starts, clips.reading.label, WHY_CLIP)
    plan.name = name
    classes = [c for c in classes if not CM.is_moment(c)]
    plan.targets += _mode_targets(classes, starts, clips.reading.label)
    plan.targets.append(Target(DIRECT, name, ("clip", name)))
    return plan


def picture_scenes(project, rel):
    """The scene directories the picture *rel* is in, off the extract's lists: its own rows of
    ``radium_images.txt`` and ``manifest.txt``."""
    out = []
    tex = os.path.join(project, "images", "scene_textures")
    name = rel[len("images/"):] if rel.startswith("images/") else rel
    for listing in ("radium_images.txt", "manifest.txt"):
        try:
            with open(os.path.join(tex, listing), encoding="utf-8") as f:
                for line in f:
                    cols = line.rstrip("\r\n").split("\t")
                    if len(cols) < 2 or cols[0] != name:
                        continue
                    card = cols[1].replace("\\", "/")
                    d = card.split("/scene.assets/", 1)[0] if "/scene.assets/" in card else card.rsplit("/", 1)[0]
                    if d not in out:
                        out.append(d)
        except OSError:
            continue
    return out


def plan_picture(project, rel, clips, starts):
    from .clip_modes import mode_label
    plan = Plan(IMAGE, rel, _name(rel))
    label = clips.reading.label if clips is not None else mode_label
    return _scene_plan(plan, project, picture_scenes(project, rel), starts, label, WHY_PICTURE)


def card_of(project):
    """The card image *project* was made from, when it is on this PC; else ""."""
    from . import mode_project as MP
    try:
        got = MP.project_card(project) if project else None
    except Exception:                                    # noqa: BLE001 - no card is an answer
        got = None
    card = str(getattr(got, "image", "") or "") if got is not None else ""
    return card if card and os.path.isfile(card) else ""


def resolve(project, kind, rel, cancel=None):
    """``(card, Plan)`` for the project file *rel*. Reads the card's program the first time (kept
    by ``clip_modes`` afterwards): call it off the UI thread."""
    from . import clip_modes as CM
    from . import mode_runtime as MR
    from . import mode_tryit as MT
    rel = (rel or "").replace("\\", "/")
    card = card_of(project)
    if not card:
        return "", Plan(kind, rel, _name(rel), why=WHY_NO_CARD)
    try:
        game_dir, version, _part = MT.card_title(card)
        port = MR.port_file(game_dir, version)
    except Exception:                                    # noqa: BLE001 - said as no port
        port = ""
    if not port:
        return card, Plan(kind, rel, _name(rel), why=WHY_NO_PORT)
    try:
        clips = CM.read_card(card, CM.manifest_rows(project), cancel=cancel)
    except Exception:                                    # noqa: BLE001 - the direct way is left
        clips = None
    make = {AUDIO: plan_sound, VIDEO: plan_clip, IMAGE: plan_picture}[kind]
    return card, make(project, rel, clips, GMS.modes_for_port(port))


_SOUND = re.compile(r"\[pad\] sound (\d+) \d+\s*$")
_KEY = re.compile(r"\[pad\] sound key ([0-9a-fA-F]{16})")
_CLIP = re.compile(r" serving \d+x\d+ \d+ frames (?:\(acked [^)]*\) )?(\S+)")


def heard_reader(project, kind, rel, moved=None):
    """A function that says whether *rel* is in what ``tryit.sh heard`` printed: the game's own
    plays, read from the run's logs. A sound counts from the line that says the mode started, by
    the recording that was played, or by its request in a project extracted before the keys.
    *moved*: the run's ``sound_keys`` (:func:`moved_args`)."""
    if kind == VIDEO:
        from .clip_seen import names_of, project_game
        paths = {g for g, (r, _n) in names_of(project, project_game(project)).items() if r == rel}
        return lambda out: any(m.group(1) in paths
                               for m in _CLIP.finditer(out.partition("@@cliplog ")[2]))
    from .emulator_log import Names
    names = Names(project)
    if moved:
        names.add_moved(moved)

    def sound(out):
        on = False
        for line in out.partition("@@cliplog ")[0].splitlines():
            if "start a mode: " in line and " started (" in line:
                on = True
            elif on and names.has_keys():
                m = _KEY.search(line)
                if m and names.rel_of(names.idx_of_key(m.group(1))) == rel:
                    return True
            elif on:
                m = _SOUND.search(line)
                if m:
                    _name, rels, _idxs, firsts = names.sound(m.group(1))
                    if rel in rels[:firsts]:
                        return True
        return False
    return sound
