"""IMAGE SETS: one of the game's scenes, one of several, by the operator's IMAGE SET.

An owner retheming Godzilla drew the Kaiju Battle Select screen dark and asked for "a dark or light or perhaps even
multiple versions" of it, picked in the service menu and kept over a power cycle, with the versions made in the Scenes
tab from the scene as it is. So a scene can have VARIANTS: set 1 is the scene as the project has it (its Scenes tab
edits, its pictures), set 2..n a copy of it with edits and pictures of its own. One setting, IMAGE SET, picks the set
for every scene that has variants (a scene without one shows its own whatever the set).

HOW THE MACHINE SHOWS ONE. A Write puts each variant on the card as a whole scene file beside the mode runtime
(``scn_<scene id>_<set>.radium`` in ``/usr/local/padmode``; ``/dump`` in the rig) and lists it in ``scenes.cfg``. The
runtime (pad_mode_runtime.c "IMAGE SETS") re-points the game program's ``fopen64`` import - the call every
``scene.radium`` is opened with - and opens a listed scene's path as the variant's file while the set says so. The
scene's id, its library and the resource manager never change, so nothing of the game's code that finds a node by
name can tell. Scenes in ``auto_loaded/`` (the Battle Select screen is one) are read at boot, before the game has read
its settings, so a start shows the set the game LAST ran with: the runtime keeps it in ``/dump/pad_imageset.state``
(the picture settings' way, PAD-575) and a change in the menu shows from the next start.

THE PROJECT'S SIDECAR (``.staged_changes.json`` :data:`STAGED_KEY`)::

    {"names": ["Dark", "Light", ...],                      set 1's name first
     "scenes": {"<scene card path>": {"2": {...}, ...}},   a variant per set, see :func:`variant_source`
     "dates": {"2": {"from": "12-01", "to": "12-31"}},     the days a theme is worn by itself (core/theme_dates.py)
     "force": 2}                                            optional: a rig run's own set (never written to a card)
"""
from __future__ import annotations

import hashlib
import os
import re
import struct
import types

#: the project sidecar's key
STAGED_KEY = "scene_variants"
#: the runtime's table, beside mode.so on p2 (pad_mode_runtime.c SCNV_FILES)
CFG_NAME = "scenes.cfg"
#: the most sets IMAGE SET offers: a service-menu setting of ours names at most menu_settings.MAX_VALUES values (PAD-1390;
#: the runtime's own table, pad_mode_runtime.c SCNV_SETS, holds 16)
MAX_SETS = 8
#: how many scene copies, over every theme, the mode runtime reads from scenes.cfg (pad_mode_runtime.c SCNV_LINES;
#: PAD-2256: 128 before, which one file of scene edits loaded into a theme or two could pass)
MAX_VARIANTS = 768
#: the import slots the runtime re-points (pad_mode_runtime.c SCNV_SYMS)
SYMBOLS = ("fopen64", "eglSwapBuffers")
#: the first set's name when the project names none
DEFAULT_NAMES = ("Standard",)

_R_ARM_JUMP_SLOT = 22
#: a variant's file, as :func:`file_name` names it
FILE_NAME_RE = re.compile(r"^scn_[0-9a-f]{12}_\d+\.radium$")
_SCENE_RE = re.compile(r"/([0-9a-f]{40})/scene\.radium$")


class SceneVariantError(ValueError):
    """The image sets cannot go on this card; the message says why."""


def load(project):
    """The project's image sets, normalised: ``{"names": [...], "scenes": {card: {set: source}}, "force": int}``,
    or ``None`` when it has none (or the sidecar cannot be read)."""
    if not project:
        return None
    from ...core import staged_changes
    try:
        side = staged_changes.load(project)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return None
    return normalise(side.get(STAGED_KEY), theme_colour_rels(side), video_themes(project, side))


def normalise(raw, colour=None, videos=None):
    """*raw* (the sidecar's value) as :func:`load` returns it, ``None`` when it holds no variant. *colour*:
    :func:`theme_colour_rels` - a theme whose only change is a colour profile is a variant too. *videos*: the themes
    with a video look switched on (:func:`video_themes`); a theme's music mode is in *raw* (:func:`theme_music`)."""
    if not isinstance(raw, dict):
        return None
    colour = {n: set(r) for n, r in (colour or {}).items() if 2 <= n <= MAX_SETS and r}
    scenes = {}
    top = 1
    for card, sets in (raw.get("scenes") or {}).items():
        if not isinstance(card, str) or not _SCENE_RE.search(card) or not isinstance(sets, dict):
            continue
        keep = {}
        for k, src in sets.items():
            try:
                n = int(k)
            except (TypeError, ValueError):
                continue
            if 2 <= n <= MAX_SETS and isinstance(src, dict):
                keep[n] = src
                top = max(top, n)
        if keep:
            scenes[card] = keep
    images = {}                                         # Simon: a set's own pictures, chosen on the Images tab
    for k, picks in (raw.get("images") or {}).items():
        try:
            n = int(k)
        except (TypeError, ValueError):
            continue
        keep = ({r: p for r, p in picks.items() if isinstance(r, str) and isinstance(p, str) and p}
                if isinstance(picks, dict) and 2 <= n <= MAX_SETS else {})
        if keep:
            images[n] = keep
            top = max(top, n)
    clips = _theme_clips(raw)                           # Simon (2026-12-16): "a Theme with changed video"
    if clips:
        top = max(top, max(clips))
    if colour:
        top = max(top, max(colour))
    # Simon (2026-12-16): a theme may hold only a video look and / or a music mode - "we will need to have a theme
    # without graphics, just video"
    music = theme_music(raw)
    videos = {n for n in (videos or ()) if 1 <= n <= MAX_SETS}
    if music:
        top = max(top, max(music))
    if videos:
        top = max(top, max(videos))
    if not scenes and not images and not colour and not music and not videos and not clips:
        return None
    names = [str(x) for x in (raw.get("names") or ()) if str(x).strip()][:MAX_SETS]
    while len(names) < top:
        names.append(DEFAULT_NAMES[0] if not names else "Set %d" % (len(names) + 1))
    try:
        force = int(raw.get("force") or 0)
    except (TypeError, ValueError):
        force = 0
    out = {"names": names, "scenes": scenes, "force": force if 1 <= force <= len(names) else 0}
    if images:
        out["images"] = images
    if colour:
        out["colour"] = colour
    if music:
        out["music"] = music
    if videos:
        out["video"] = videos
    if clips:
        out["clips"] = clips
    dates = {n: d for n, d in theme_dates(raw).items() if n <= len(names)}     # PAD-2550: alone, no reason to build
    if dates:
        out["dates"] = dates
    return out


# ---- a theme's own colour profiles (Simon: "every single image can be colour profiled", per theme) -----------------
# A picture's colour switch and its own profile live where theme 1's do (core/colour_profile: image_color_slots,
# image_color_profiles), under a THEME KEY "@<n>:<picture rel>" - so the Colours bar, its undo and Apply to all work on
# a theme's picture unchanged, and nothing of theme 1's is ever touched. A theme key is never a file, so theme 1's build
# never sees one. A theme with nothing of its own for a picture is theme 1's: its switch, then its profile.

_THEME_KEY_RE = re.compile(r"^@(\d+):(.+)$")


def theme_key(n, rel):
    """Theme *n*'s key for picture *rel* (theme 1's is the picture's own rel)."""
    return rel if int(n) <= 1 else "@%d:%s" % (int(n), rel)


def split_theme_key(key):
    """``(n, rel)`` of a theme key, ``(1, key)`` of a plain picture rel."""
    m = _THEME_KEY_RE.match(str(key or ""))
    return (int(m.group(1)), m.group(2)) if m else (1, key)


def theme_colour_rels(side):
    """``{n: {picture rel}}``: the pictures each theme has a colour switch or profile of its own for, read from the
    sidecar dict *side* (``staged_changes.load``)."""
    from ...core import colour_profile as cp
    out = {}
    for key in (cp.IMAGE_SLOTS_KEY, cp.FILE_PROFILES_KEY["images"]):
        m = side.get(key) if isinstance(side, dict) else None
        for k in (m or {}) if isinstance(m, dict) else ():
            n, rel = split_theme_key(k)
            if n >= 2:
                out.setdefault(n, set()).add(rel)
    return out


def _theme1_switch(project, side, settings, rel):
    """Theme 1's colour switch for picture *rel*, as the Images tab has it: its own, else - a replaced picture, or
    one an earlier build put in - the tab-wide box; a game picture has no box (off)."""
    own = settings["images"].get(rel)
    if own is not None:
        return bool(own)
    from ...core import colour_profile as cp
    if not settings.get("all_images"):
        return False
    if isinstance(side, dict) and (side.get("image") or {}).get(rel):
        return True
    try:
        return rel in cp.built_image_rels(project, side)
    except Exception:                                   # noqa: BLE001
        return False


def theme_falls_back(project, n, rel, picks=None):
    """Does theme *n*'s picture *rel* follow theme 1's colour where it has none of its own? Only a picture the theme
    has NOT changed: on the card it is theme 1's own file, theme 1's profile baked in (anything else would cost a raw
    copy of every scene holding it). Simon (2026-11-19): a picture picked for the theme is a new picture, and "any NEW
    image brought into PAD is completely raw": off, and the shared files profile when switched on, never theme 1's
    (that was tuned for another picture). *picks*: :func:`set_pictures` read once by a caller with many."""
    if int(n) < 2:
        return False
    return not _has_pick(project, n, rel) if picks is None else rel not in picks


def theme_colour(project, n, rel, side=None, settings=None, picks=None):
    """``(on, profile or None)``: theme *n*'s colour switch for picture *rel* and the profile baked in with it on -
    the theme's own, else for a picture the theme has not changed theme 1's (its own, else the project's individual
    files profile); a picture the theme picked starts off, with the individual files profile (theme_falls_back)."""
    from ...core import colour_profile as cp, staged_changes
    side = staged_changes.peek(project) if side is None else side
    settings = cp.asset_settings(project) if settings is None else settings
    key = theme_key(n, rel)
    follows = int(n) < 2 or theme_falls_back(project, n, rel, picks)
    own_on = settings["images"].get(key)
    on = (bool(own_on) if own_on is not None
          else _theme1_switch(project, side, settings, rel) if follows else False)
    prof = cp.own_profile(project, "images", key) if int(n) >= 2 else None
    if prof is None:
        prof = cp.file_profile(project, "images", rel) if follows else cp.asset_profile(project)
    return on, prof


def theme_pictures(project, n, bake=True):
    """Theme *n*'s pictures as the Scenes preview draws them (:func:`.scene_render.pending_pictures`' shape, keyed by
    the picture's name under images/): each picture the theme changes - its own file, else theme 1's before theme 1's
    colours - with the theme's colour profile where its switch is on (Simon: "a drop down in scenes to show the scene
    as it will appear in theme N"). Only the pictures the theme changes; the rest are theme 1's."""
    from ...core import colour_profile as cp, staged_changes
    if not project or int(n) < 2:
        return {}
    side = staged_changes.peek(project) or {}
    settings = cp.asset_settings(project)
    picks = set_pictures(project, n)
    rels = set(picks) | set(theme_colour_rels(side).get(int(n)) or ())
    out = {}
    for rel in rels:
        if not rel.startswith("images/"):
            continue
        path = picks.get(rel) or theme1_source(project, rel)
        on, prof = theme_colour(project, n, rel, side, settings, picks)
        colour = prof if (bake and on and prof is not None and not prof.is_identity()) else None
        # Simon (2026-11-20): Keep size per theme - drawn at its own size where the theme keeps it
        out[rel[len("images/"):]] = {"path": path if os.path.isfile(path) else None,
                                     "keep": keeps_size(project, n, rel, picks),
                                     "colour": colour, "skip": not on}
    return out


def theme1_source(project, rel):
    """Theme 1's picture *rel* as a file, before any colour profile of theme 1's was baked into it: the replacement
    the Images tab chose, else the uncorrected copy a build kept, else the game's own (its snapshot, where a build
    corrected the project's copy), else the project's file."""
    from ...core import colour_profile as cp, staged_changes, staged_originals as SO
    rep = (staged_changes.peek(project).get("image") or {}).get(rel)
    if isinstance(rep, str) and os.path.isfile(rep):
        return rep
    kept = cp.uncorrected_path(project, rel)
    if kept:
        return kept
    try:
        if SO.has_snapshot(project, rel):
            return SO.snapshot_path(project, rel)
    except Exception:                                   # noqa: BLE001
        pass
    return os.path.join(project, *rel.split("/"))


# ---- a theme's video look and music (Simon, 2026-12-16) ------------------------------------------------------------
# "a graphic theme can also have a video theme attached to it ... we will need to have a theme without graphics, just
# video. I also want audio also brought in optionally"; "it should pick from an existing music mode"; "The video look
# should leverage the colour profile setup - no independent controls".
#
# VIDEO LOOK: a colour profile over every clip the game plays while the theme is on, kept where a clip's own profile is
# (core/colour_profile: video_color_slots / video_color_profiles) under the theme's key for :data:`THEME_VIDEO_REL` -
# so the Colors bar switches and edits it as it does a clip's. On the card it is GLSL (shader_profile's maths) that the
# runtime adds to the game's video shaders for a start on that theme (pad_mode_runtime.c THEME VIDEO): the clip files
# are never re-encoded, nothing is stored twice. MUSIC: ``scene_variants.music = {"<n>": m}``, one of the project's
# music modes; picking the theme sets MUSIC MODE to it, a later change of the row wins (none: the row as it was).

#: the video look's "file" name in the colour profile maps (never a file: a theme key "@<n>:theme video")
THEME_VIDEO_REL = "theme video"


def video_key(n):
    """Theme *n*'s key for its video look (theme 1's too: theme 1 may have one)."""
    return "@%d:%s" % (int(n), THEME_VIDEO_REL)


def video_themes(project, side=None):
    """The themes whose video look is switched on and changes something."""
    out = set()
    for n in range(1, MAX_SETS + 1):
        if video_look(project, n, side) is not None:
            out.add(n)
    return out


def video_switched(project, n, side=None):
    """Is theme *n*'s video look switched on? Kept in the themes' own record (``video_on``: the theme numbers), not
    with the clips' switches: the Video tab rebuilds video_color_slots from its own clips at every save."""
    from ...core import staged_changes
    if not project:
        return False
    side = staged_changes.peek(project) if side is None else side
    raw = side.get(STAGED_KEY) if isinstance(side, dict) else None
    return int(n) in _video_on(raw)


def _video_on(raw):
    out = set()
    for k in ((raw or {}).get("video_on") or ()) if isinstance(raw, dict) else ():
        try:
            n = int(k)
        except (TypeError, ValueError):
            continue
        if 1 <= n <= MAX_SETS:
            out.add(n)
    return out


def set_video_on(project, n, on):
    """Switch theme *n*'s video look on or off."""
    n = int(n)
    if not 1 <= n <= len(set_names(project)):
        raise SceneVariantError("there is no theme %s" % n)
    side, raw = _raw(project)
    now = _video_on(raw)
    now = (now | {n}) if on else (now - {n})
    if now:
        raw["video_on"] = sorted(now)
    else:
        raw.pop("video_on", None)
    _put(project, side, raw)


def video_look(project, n, side=None):
    """Theme *n*'s video look - its own profile, else the project's individual files profile, as a clip's - or
    ``None`` when it is switched off or changes nothing."""
    from ...core import colour_profile as cp
    if not project or not video_switched(project, n, side):
        return None
    try:
        prof = cp.file_profile(project, "videos", video_key(n))
    except Exception:                                   # noqa: BLE001
        return None
    return None if prof is None or prof.is_identity() else prof


def looks_for_card(project, out):
    """Simon (2026-12-21): a Standard card's settings (core/project_bundle.settings_only) carry each switched-on theme
    video look as the profile it is drawn with, put in *out* under the theme's own key - also a look that follows the
    project's shared files profile, which the card does not carry."""
    from ...core import colour_profile as cp
    side = out.get(STAGED_KEY)
    if not project or not isinstance(side, dict):
        return
    for n in sorted(_video_on(side)):
        prof = video_look(project, n)
        if prof is None:
            continue
        key = video_key(n)
        out.setdefault("video_color_profiles", {})[key] = cp._profile_dict(prof)
        out.setdefault("video_color_slots", {})[key] = True


def theme_music(raw):
    """``{n: music mode}`` of the sidecar value *raw*."""
    out = {}
    for k, m in ((raw or {}).get("music") or {}).items() if isinstance(raw, dict) else ():
        try:
            n, m = int(k), int(m)
        except (TypeError, ValueError):
            continue
        if 1 <= n <= MAX_SETS and m >= 1:
            out[n] = m
    return out


def music_modes(project):
    """The project's music modes by name, mode 1 first (``[]`` with fewer than two: nothing to pick)."""
    from . import sound_modes
    try:
        return sound_modes.load(project).menu_names()
    except Exception:                                   # noqa: BLE001 - unreadable: none
        return []


def music_of(project, n):
    """The music mode theme *n* plays, 0 for none (the MUSIC MODE row as it is)."""
    raw = _peek_raw(project)
    return theme_music(raw).get(int(n), 0)


def set_music(project, n, m):
    """Theme *n* plays music mode *m* (0: none). *m* must be one of the project's music modes."""
    n, m = int(n), int(m or 0)
    if not 1 <= n <= len(set_names(project)):
        raise SceneVariantError("there is no theme %s" % n)
    if m:
        count = len(music_modes(project))
        if not 1 <= m <= count:
            raise SceneVariantError("the project has no Music mode %d" % m)
    side, raw = _raw(project)
    music = {str(k): v for k, v in theme_music(raw).items()}
    if m:
        music[str(n)] = m
    else:
        music.pop(str(n), None)
    if music:
        raw["music"] = music
    else:
        raw.pop("music", None)
    _put(project, side, raw)


def video_look_glsl(prof):
    """Theme video look *prof* as the runtime adds it to a video shader: ``vec4 padv_cp(vec4)`` (and its helpers), on
    one line. The game's video shaders' colours are premultiplied (their alpha is 1), so it is the premultiplied form;
    every name of PAD-305's own (``pad_``) becomes ``padv_``, so it never meets a shader an earlier Write corrected."""
    from . import shader_profile
    text = shader_profile.correction_glsl(prof, True)
    text = re.sub(r"\bpad_", "padv_", text)
    return " ".join(text.split("\n"))


def video_marks(elf):
    """Pieces of the game program's VIDEO shaders, by which the runtime knows them: ``[text]``. Each is the shader's
    main() up to its last colour write - what PAD-305's correction (which rewrites that write) leaves as it was. The
    YUV shader (it reads ``textureYSampler``) and the video player's own (reached only pc-relative: shader_profile's
    pcrel_census, ``SpiVideoPlayer`` on every Spike 2 title on hand). PAD-2377: a Spike 3 (64-bit) program draws its
    clips through external textures, so there the line declaring one is the piece: nothing else in the game has it, and
    main() itself is too short in the sprites' shader to tell apart."""
    from . import shader_profile
    raw = bytes(elf)
    shaders = shader_profile.fragment_shaders(raw)
    try:
        pcrel = shader_profile.pcrel_census(raw, shaders)
    except Exception:                                   # noqa: BLE001
        pcrel = {}
    out = []
    for off, text in shaders:
        if "textureYSampler" not in text and not pcrel.get(off):
            continue
        main = text.find("void main")
        last = text.rfind("gl_FragColor")
        piece = text[main:last] if 0 <= main < last else ""
        if len(piece) >= 24 and piece not in out:
            out.append(piece)
    # parity: only Spike 3 programs draw their clips through external textures
    if shader_profile.is_a64(raw):
        for _off, text in shaders:
            for piece in _EXTERNAL_RE.findall(text):
                if piece not in out:
                    out.append(piece)
    return out


#: PAD-2377: how a Spike 3 shader declares the clip it draws
_EXTERNAL_RE = re.compile(r"uniform\s+samplerExternalOES\s+\w+\s*;")


# ---- the sets themselves: names, made and removed on the app's set picker -----------------------------------------
# Simon (2026-11-18): "add a drop down ... which would let the user switch between video (etc.) sets. The first option
# would be the main set, then SET 2 and so on". The sets are the project's, named here; set 1 is the project as it is.

# PAD-2550: a theme worn by itself on its dates, every year (core/theme_dates.py says which one a day shows)
def theme_dates(raw):
    """``{n: {"from", "to"}}`` of the sidecar value *raw*, themes 2 and up: theme 1 is the usual look."""
    from ...core import theme_dates as TD
    out = {}
    got = raw.get("dates") if isinstance(raw, dict) else None
    for k, v in got.items() if isinstance(got, dict) else ():
        d = TD.clean(v)
        if d and str(k).isdecimal() and 2 <= int(k) <= MAX_SETS:
            out[int(k)] = d
    return out


def dates_of(project, n):
    """The dates theme *n* is worn on, ``None`` for none."""
    return theme_dates(_peek_raw(project)).get(int(n))


def set_dates(project, n, dates):
    """Theme *n* is worn by itself on *dates* ``{"from": "MM-DD", "to": "MM-DD"}`` every year (None: never)."""
    from ...core import theme_dates as TD
    n = int(n)
    if not 2 <= n <= len(set_names(project)):
        raise SceneVariantError("theme 1 is the usual look, so it has no dates" if n == 1 else "there is no theme %s" % n)
    good = TD.clean(dates) if dates else None
    if dates and not good:
        raise SceneVariantError("those are not days of the year")
    side, raw = _raw(project)
    have = {str(k): v for k, v in theme_dates(raw).items() if k != n}
    if good:
        have[str(n)] = good
    if have:
        raw["dates"] = have
    else:
        raw.pop("dates", None)
    _put(project, side, raw)


def _raw(project):
    from ...core import staged_changes
    try:
        side = staged_changes.load(project)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        side = {}
    raw = side.get(STAGED_KEY)
    return side, (dict(raw) if isinstance(raw, dict) else {})


def _peek_raw(project):
    """The themes' record, shared and only to be read: no copy of the sidecar is made (PAD-2312: a look-up for each of
    a theme's pictures copied the whole of it each time, and one click with theme 2 shown took minutes)."""
    from ...core import staged_changes
    try:
        raw = (staged_changes.peek(project) or {}).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        raw = None
    return raw if isinstance(raw, dict) else {}


def _has_pick(project, n, rel):
    """Is *rel* in :func:`set_pictures`? One look-up, for a caller asking about one picture."""
    path = ((_peek_raw(project).get("images") or {}).get(str(int(n))) or {}).get(rel) if project else None
    return bool(path) and isinstance(path, str) and isinstance(rel, str)


def _put(project, side, raw):
    from ...core import staged_changes
    names = raw.get("names") or []
    if len(names) <= 1 and names in ([], list(DEFAULT_NAMES)) and not raw.get("scenes") and not raw.get("images") \
            and not raw.get("force") and not raw.get("on") and not raw.get("keep") and not raw.get("music") \
            and not raw.get("video_on") and not raw.get("clips") and not raw.get("place") \
            and not raw.get("fit") and not raw.get("looks") and not raw.get("dates"):
        side.pop(STAGED_KEY, None)                      # one set of the default name and nothing in it: none
    else:
        side[STAGED_KEY] = raw
    staged_changes.save(project, side)


# Simon (2026-11-18): "hide ... image alternates behind an advanced curtain because to a new user it will be very hard to
# understand all the possibilities" - the project's themes are switched on (Images tab, Advanced) before any of it shows

def themes_on(project):
    """True when the project shows its themes: switched on, or it has more than one already."""
    if not project:
        return False
    raw = _peek_raw(project)
    return bool(raw.get("on")) or len(set_names(project)) > 1


def set_themes_on(project, on):
    """Switch the project's themes on or off; off only while it has theme 1 alone (nothing would be hidden)."""
    if not on and len(set_names(project)) > 1:
        raise SceneVariantError("remove the other themes first (Manage themes), then switch themes off")
    side, raw = _raw(project)
    if on:
        raw["on"] = True
    else:
        raw.pop("on", None)
    _put(project, side, raw)


def set_names(project):
    """The project's sets by name, set 1 first; ``["Standard"]`` when it has made none."""
    if not project:
        return list(DEFAULT_NAMES)
    raw = _peek_raw(project)
    names = [str(x).strip() for x in (raw.get("names") or ()) if str(x).strip()][:MAX_SETS]
    top = max([int(k) for sets in (raw.get("scenes") or {}).values() if isinstance(sets, dict)
               for k in sets if str(k).isdigit()]
              + [int(k) for k, v in (raw.get("images") or {}).items() if str(k).isdigit() and v]
              + list(theme_music(raw)) + list(_theme_clips(raw)) or [1])
    while len(names) < max(1, min(top, MAX_SETS)):
        names.append(DEFAULT_NAMES[0] if not names else "Set %d" % (len(names) + 1))
    return names


def _clean_name(name, names, skip=None):
    name = " ".join(str(name or "").split())[:24]
    if not name:
        raise SceneVariantError("a theme needs a name")
    if any(i != skip and n.lower() == name.lower() for i, n in enumerate(names)):
        raise SceneVariantError("there is already a theme called %s" % name)
    return name


def add_set(project, name=""):
    """A new set at the end; returns its number. :data:`MAX_SETS` at most."""
    side, raw = _raw(project)
    names = set_names(project)
    if len(names) >= MAX_SETS:
        raise SceneVariantError("%d themes is the most the service menu can offer" % MAX_SETS)
    n = len(names) + 1
    names.append(_clean_name(name or "Set %d" % n, names))
    raw["names"] = names
    _put(project, side, raw)
    return n


def rename_set(project, n, name):
    side, raw = _raw(project)
    names = set_names(project)
    if not 1 <= int(n) <= len(names):
        raise SceneVariantError("there is no theme %s" % n)
    names[int(n) - 1] = _clean_name(name, names, skip=int(n) - 1)
    raw["names"] = names
    _put(project, side, raw)


def _renumber_colour(side, order):
    """The themes' colour switches and profiles (theme keys in the sidecar *side*) by *order* (``order[new - 1] =
    old``; a theme missing is dropped)."""
    from ...core import colour_profile as cp
    new_of = {old: new for new, old in enumerate(order, 1)}
    for key in (cp.IMAGE_SLOTS_KEY, cp.FILE_PROFILES_KEY["images"],
                cp.FILE_PROFILES_KEY["videos"]):                         # + the themes' video looks (2026-12-16)
        m = side.get(key)
        if not isinstance(m, dict):
            continue
        out = {}
        for k, v in m.items():
            n, rel = split_theme_key(k)
            if n < 2:
                out[k] = v
            elif new_of.get(n, 0) >= 2:
                out[theme_key(new_of[n], rel)] = v
        if out:
            side[key] = out
        else:
            side.pop(key, None)


def _renumber(raw, order):
    """Every set-keyed part of *raw* by *order* (``order[new - 1] = old``; an old set missing is dropped)."""
    new_of = {old: new for new, old in enumerate(order, 1)}
    scenes = {}
    for card, sets in (raw.get("scenes") or {}).items():
        if not isinstance(sets, dict):
            continue
        keep = {str(new_of[int(k)]): v for k, v in sets.items()
                if str(k).isdigit() and int(k) in new_of and new_of[int(k)] >= 2}
        if keep:
            scenes[card] = keep
    raw["scenes"] = scenes
    images = {str(new_of[int(k)]): v for k, v in (raw.get("images") or {}).items()
              if str(k).isdigit() and int(k) in new_of and new_of[int(k)] >= 2 and v}
    if images:
        raw["images"] = images
    else:
        raw.pop("images", None)
    keep = {str(new_of[int(k)]): v for k, v in (raw.get("keep") or {}).items()
            if str(k).isdigit() and int(k) in new_of and new_of[int(k)] >= 2 and v}
    if keep:
        raw["keep"] = keep
    else:
        raw.pop("keep", None)
    video_on = sorted(new_of[n] for n in _video_on(raw) if n in new_of)                 # Simon (2026-12-16)
    if video_on:
        raw["video_on"] = video_on
    else:
        raw.pop("video_on", None)
    music = {str(new_of[n]): m for n, m in theme_music(raw).items() if n in new_of}
    if music:
        raw["music"] = music
    else:
        raw.pop("music", None)
    clips = {str(new_of[n]): v for n, v in _theme_clips(raw).items() if n in new_of and new_of[n] >= 2}
    if clips:
        raw["clips"] = clips
    else:
        raw.pop("clips", None)
    for key in ("scene_carried", "place", "fit", "looks", "dates"):       # PAD-2256, PAD-2550
        got = {str(new_of[int(k)]): v for k, v in (raw.get(key) or {}).items()
               if str(k).isdigit() and new_of.get(int(k), 0) >= 2 and v}
        if got:
            raw[key] = got
        else:
            raw.pop(key, None)
    force = raw.get("force")
    raw["force"] = new_of.get(force, 0) if isinstance(force, int) else 0
    if not raw["force"]:
        raw.pop("force")


def remove_set(project, n):
    """Set *n* (2 and up: set 1 is the project itself) and everything made for it; the sets after it move up."""
    side, raw = _raw(project)
    names = set_names(project)
    n = int(n)
    if n == 1:
        raise SceneVariantError("theme 1 is the project itself and cannot be removed")
    if not 2 <= n <= len(names):
        raise SceneVariantError("there is no theme %d" % n)
    order = [k for k in range(1, len(names) + 1) if k != n]
    raw["names"] = [names[k - 1] for k in order]
    _renumber(raw, order)
    _renumber_colour(side, order)
    _put(project, side, raw)


def move_set(project, n, to):
    """Set *n* to place *to* (both 2 and up: set 1 stays the project itself)."""
    side, raw = _raw(project)
    names = set_names(project)
    n, to = int(n), int(to)
    if not (2 <= n <= len(names) and 2 <= to <= len(names)):
        raise SceneVariantError("theme 1 stays first")
    order = [k for k in range(1, len(names) + 1) if k != n]
    order.insert(to - 1, n)
    raw["names"] = [names[k - 1] for k in order]
    _renumber(raw, order)
    _renumber_colour(side, order)
    _put(project, side, raw)


# ---- a set's own pictures (the Images tab with that set picked) ------------------------------------------------------
# Simon: "When the user selects set 2 - there will be an empty list of chosen images. The user can then choose the
# variants". A set keeps {picture rel: file}; a picture it does not name is set 1's. A scene picture is inside its
# scene file, so the Write makes a variant of every scene that holds one of the set's pictures (picture_variants).

def set_pictures(project, n):
    """``{picture rel: file}`` set *n* gives a picture of its own (empty for set 1 and a set with none)."""
    if not project or int(n) < 2:
        return {}
    raw = _peek_raw(project)
    picks = (raw.get("images") or {}).get(str(int(n))) or {}
    return {r: p for r, p in picks.items() if isinstance(r, str) and isinstance(p, str) and p}


def set_picture(project, n, rel, path):
    """Set *n*'s own picture for *rel* (*path* empty or None: back to set 1's)."""
    n = int(n)
    if n < 2:
        raise SceneVariantError("theme 1 is the project itself: its pictures are the Images tab's own")
    names = set_names(project)
    if n > len(names):
        raise SceneVariantError("there is no theme %d" % n)
    side, raw = _raw(project)
    raw["names"] = names
    images = dict(raw.get("images") or {})
    picks = dict(images.get(str(n)) or {})
    if path:
        picks[rel] = path
    else:
        picks.pop(rel, None)
    if picks:
        images[str(n)] = picks
    else:
        images.pop(str(n), None)
    if images:
        raw["images"] = images
    else:
        raw.pop("images", None)
    if not path:                                        # back to theme 1's: its Keep size tick goes with it
        _set_keep(raw, n, rel, False)
    _set_place(raw, n, (rel,), None)                    # PAD-2256: the placing was the picture's before
    _put(project, side, raw)


# ---- a theme's own video clips (Simon, 2026-12-16: "we have to have the facility to have a Theme with changed video",
# then "Go with the tied version": one list of themes, the Video tab picking a theme's clips as the Images tab picks its
# pictures). A theme keeps {"clips": {"2": {clip rel: file}}}; a clip it does not name is theme 1's. The Write adds each
# to the game's video bank (clip_variants: a clip the game asks for by name plays the theme's while the game started on
# that theme, pad_mode_runtime.c "clip variants" tclip lines).

def _theme_clips(raw):
    """``{theme: {clip rel: file}}`` in *raw* (themes 2 and up)."""
    out = {}
    for k, picks in ((raw or {}).get("clips") or {}).items():
        try:
            n = int(k)
        except (TypeError, ValueError):
            continue
        keep = ({r: p for r, p in picks.items() if isinstance(r, str) and isinstance(p, str) and p}
                if isinstance(picks, dict) and 2 <= n <= MAX_SETS else {})
        if keep:
            out[n] = keep
    return out


def set_clips(project, n):
    """``{clip rel: file}`` theme *n* plays in place of theme 1's clips (empty for theme 1 and a theme with none)."""
    if not project or int(n) < 2:
        return {}
    raw = _peek_raw(project)
    return dict(_theme_clips(raw).get(int(n)) or {})


def theme_clips(project):
    """``{clip rel: {theme: file}}``: every clip a theme gives a file of its own."""
    if not project:
        return {}
    raw = _peek_raw(project)
    out = {}
    for n, picks in _theme_clips(raw).items():
        for rel, path in picks.items():
            out.setdefault(rel, {})[n] = path
    return out


def set_clip(project, n, rel, path):
    """Theme *n*'s own clip for *rel* (*path* empty or None: back to theme 1's)."""
    n = int(n)
    if n < 2:
        raise SceneVariantError("theme 1 is the project itself: its clips are the Video tab's own")
    names = set_names(project)
    if n > len(names):
        raise SceneVariantError("there is no theme %d" % n)
    side, raw = _raw(project)
    raw["names"] = names
    clips = {str(k): dict(v) for k, v in _theme_clips(raw).items()}
    picks = dict(clips.get(str(n)) or {})
    if path:
        picks[rel] = path
    else:
        picks.pop(rel, None)
    if picks:
        clips[str(n)] = picks
    else:
        clips.pop(str(n), None)
    if clips:
        raw["clips"] = clips
    else:
        raw.pop("clips", None)
    _put(project, side, raw)


# ---- a theme's own Keep size (Simon, 2026-11-20: per-theme "Keep size") -------------------------------------------
# Theme 1's tick is the Images tab's own (the sidecar's image_keep_size). A theme keeps its own for the pictures it
# PICKED ({"keep": {"2": [rel, ...]}}): a new pick starts unticked, as a new picture on theme 1 does. A picture the
# theme only colour profiles is theme 1's picture, so it follows theme 1's tick.

# ---- a theme's own scene edits (PAD-2256, DoomWalrus666: "load scene assets into a specific theme ... without
# destroying the scene assets in another theme"). scenes[card][n] = {"edits": [op], "own": [node], "own_box": {node:
# [w, h]}}: the scene's edits in that theme, in place of theme 1's (scene_edit's ops, and what scene_edits.json keeps
# as _own and _own_box). {"edits": []}: the theme shows the game's own scene. A scene not named is theme 1's.
# scene_edit.ThemeDir reads and writes them for the Scenes tab, the file load and the build. scene_carried: what
# scene_edits_carried.json is for theme 1, {"2": {"carried", "states", "trees", "rev"}}.

def has_edits(src):
    """Is the scene source *src* a theme's own scene edits?"""
    return isinstance(src, dict) and isinstance(src.get("edits"), list)


def scene_files(sets):
    """Has *sets* (:func:`load`) a scene file of a theme's own? The IMAGE SET row is for those: a theme's own edits
    go with THEMES, as its pictures do."""
    return any(not has_edits(src) for per in ((sets or {}).get("scenes") or {}).values() for src in per.values())


def scene_edits(project, n):
    """``{card: {"edits": [op], ...}}``: the scenes theme *n* has edits of its own for. Only to be read."""
    if not project or int(n) < 2:
        return {}
    from ...core import staged_changes
    raw = (staged_changes.peek(project) or {}).get(STAGED_KEY)
    scenes = raw.get("scenes") if isinstance(raw, dict) else None
    out = {}
    for card, sets in (scenes.items() if isinstance(scenes, dict) else ()):
        src = sets.get(str(int(n))) if isinstance(sets, dict) else None
        if has_edits(src):
            out[card] = src
    return out


def put_scene_edits(project, n, scenes):
    """Theme *n*'s own scene edits become *scenes* (:func:`scene_edits`' shape); the scenes it leaves out are theme
    1's again. Its scene files from the card (``file`` / ``card``) stay, but for a scene *scenes* names."""
    n = int(n)
    names = set_names(project)
    if not 2 <= n <= len(names):
        raise SceneVariantError("there is no theme %d" % n)
    side, raw = _raw(project)
    raw["names"] = names
    key, out = str(n), {}
    for card, sets in (raw.get("scenes") or {}).items():
        keep = dict(sets) if isinstance(sets, dict) else {}
        if has_edits(keep.get(key)):
            keep.pop(key)
        if keep:
            out[card] = keep
    for card, src in scenes.items():
        out.setdefault(card, {})[key] = src
    raw["scenes"] = out
    _put(project, side, raw)


def drop_scene_edits(project, n, cards):
    """Theme *n* shows theme 1's version of *cards* again; returns how many it had its own of."""
    have = scene_edits(project, n)
    gone = [c for c in cards if c in have]
    if gone:
        put_scene_edits(project, n, {c: s for c, s in have.items() if c not in gone})
    return len(gone)


def scene_carried(project, n):
    """What theme *n*'s edits were found to show already in the project's scenes (``scene_edits_carried.json``'s
    shape); the caller's own copy."""
    _side, raw = _raw(project)
    got = (raw.get("scene_carried") or {}).get(str(int(n)))
    return got if isinstance(got, dict) else {}


def put_scene_carried(project, n, data):
    """Keep *data* (:func:`scene_carried`) for the scenes theme *n* has its own edits of."""
    side, raw = _raw(project)
    if STAGED_KEY not in side:
        return
    mine = scene_edits(project, n)
    data = dict(data)
    for k in ("carried", "states"):
        data[k] = {c: v for c, v in (data.get(k) or {}).items() if c in mine}
    all_ = {k: v for k, v in (raw.get("scene_carried") or {}).items() if k != str(int(n))}
    if mine:
        all_[str(int(n))] = data
    if all_:
        raw["scene_carried"] = all_
    else:
        raw.pop("scene_carried", None)
    _put(project, side, raw)


def _set_place(raw, n, rels, on):
    """*raw*'s record of how theme *n*'s pictures *rels* are placed: pixel for pixel (*on*, ``place``), fitted into
    the original's box (False, ``fit``), or as theme 1's picture there is (None: no record; ``image_place_own`` is
    theme 1's). Simon (2026-12-22): a file loaded into a theme says which, and without ``fit`` its pictures took theme
    1's mark and drew far too big."""
    for key, add in (("place", on is True), ("fit", on is False)):
        every = dict(raw.get(key) or {})
        mine = set(every.get(str(n)) or ())
        mine = mine | set(rels) if add else mine - set(rels)
        if mine:
            every[str(n)] = sorted(mine)
        else:
            every.pop(str(n), None)
        if every:
            raw[key] = every
        else:
            raw.pop(key, None)


def load_pictures(project, n, pictures, colours=None):
    """Many of theme *n*'s pictures at once, as a file brings them: *pictures* ``{rel: (file, keep its size, placed
    pixel for pixel: True, False, or None as theme 1's is)}``, *colours* ``{rel: {"color": bool or None, "profile": dict or None}}`` (its switch and the
    profile of its own; None: no switch of its own any more)."""
    n = int(n)
    names = set_names(project)
    if not 2 <= n <= len(names):
        raise SceneVariantError("there is no theme %d" % n)
    side, raw = _raw(project)
    raw["names"] = names
    if pictures:
        images = dict(raw.get("images") or {})
        images[str(n)] = dict(images.get(str(n)) or {}, **{rel: p[0] for rel, p in pictures.items()})
        raw["images"] = images
        for rel, (_path, keep, placed) in pictures.items():
            _set_keep(raw, n, rel, keep)
            _set_place(raw, n, (rel,), placed)
    put_colours(side, {theme_key(n, rel): e for rel, e in (colours or {}).items()})
    _put(project, side, raw)


def put_colours(side, colours):
    """Put *colours* (``{theme key: {"color", "profile"}}``) into the sidecar dict *side*: each picture's switch and
    the profile of its own (None: it has none)."""
    from ...core import colour_profile as cp
    slots = dict(side.get(cp.IMAGE_SLOTS_KEY) or {})
    owns = dict(cp._own_dicts(side, "images"))
    for key, e in colours.items():
        if e["color"] is None:
            slots.pop(key, None)
        else:
            slots[key] = bool(e["color"])
        if e["profile"] is not None:
            owns[key] = dict(e["profile"])
        else:
            owns.pop(key, None)
    for k, val in ((cp.IMAGE_SLOTS_KEY, slots), (cp.FILE_PROFILES_KEY["images"], owns)):
        if val:
            side[k] = val
        else:
            side.pop(k, None)


def scene_looks(project, n):
    """``{rel: {"on": bool, "profile": dict or None}}``: theme *n*'s own color switch and profile for the pictures
    added (``scene_textures/added/...``, as their edits name them) and the lines of text (``colour_profile.text_rel``) in its own scenes.
    Theme 1's, under the same names, are the project's switches."""
    from ...core import staged_changes
    raw = (staged_changes.peek(project) or {}).get(STAGED_KEY)
    looks = raw.get("looks") if isinstance(raw, dict) else None
    got = looks.get(str(int(n))) if isinstance(looks, dict) else None
    return {rel: {"on": bool(e.get("on")), "profile": e.get("profile") if isinstance(e.get("profile"), dict) else None}
            for rel, e in (got.items() if isinstance(got, dict) else ()) if isinstance(rel, str) and isinstance(e, dict)}


def put_scene_looks(project, n, looks):
    """Add *looks* (:func:`scene_looks`' shape; None for a rel: none of its own any more) to theme *n*'s."""
    side, raw = _raw(project)
    raw["names"] = set_names(project)
    all_ = dict(raw.get("looks") or {})
    mine = dict(scene_looks(project, n))
    for rel, e in looks.items():
        if e is None:
            mine.pop(rel, None)
        else:
            mine[rel] = {"on": bool(e.get("on")), "profile": e.get("profile")}
    if mine:
        all_[str(int(n))] = mine
    else:
        all_.pop(str(int(n)), None)
    if all_:
        raw["looks"] = all_
    else:
        raw.pop("looks", None)
    _put(project, side, raw)


def set_placed(project, n, rels, on):
    """Theme *n*'s own pictures *rels* are placed pixel for pixel from the original's origin (*on*) or fitted."""
    side, raw = _raw(project)
    raw["names"] = set_names(project)
    _set_place(raw, n, rels, on)
    _put(project, side, raw)


def fitted_pictures(project, n):
    """Theme *n*'s own pictures fitted into the original's box, however theme 1's picture there is placed."""
    return placed_pictures(project, n, "fit")


def placed_pictures(project, n, key="place"):
    """Theme *n*'s own pictures placed pixel for pixel from the original's origin."""
    from ...core import staged_changes
    raw = (staged_changes.peek(project) or {}).get(STAGED_KEY)
    place = raw.get(key) if isinstance(raw, dict) else None
    got = place.get(str(int(n))) if isinstance(place, dict) else None
    return frozenset(r for r in got if isinstance(r, str)) if isinstance(got, list) else frozenset()


def _set_keep(raw, n, rel, on):
    keep = dict(raw.get("keep") or {})
    rels = set(keep.get(str(int(n))) or ())
    (rels.add if on else rels.discard)(rel)
    if rels:
        keep[str(int(n))] = sorted(rels)
    else:
        keep.pop(str(int(n)), None)
    if keep:
        raw["keep"] = keep
    else:
        raw.pop("keep", None)


def theme1_keeps(project, rel):
    """Theme 1's Keep size tick for picture *rel* (the Images tab's own)."""
    from ...core import staged_changes
    try:
        return rel in (staged_changes.peek(project).get("image_keep_size") or ())
    except Exception:                                   # noqa: BLE001
        return False


def keeps_size(project, n, rel, picks=None):
    """Does theme *n*'s picture *rel* keep its own size? Its own tick for a picture it picked, else theme 1's."""
    if int(n) < 2:
        return theme1_keeps(project, rel)
    if not (_has_pick(project, n, rel) if picks is None else rel in picks):
        return theme1_keeps(project, rel)
    raw = _peek_raw(project)
    return rel in ((raw.get("keep") or {}).get(str(int(n))) or ())


def set_keep_size(project, n, rel, on):
    """Tick or untick Keep size for theme *n*'s own picture *rel* (one it picked)."""
    n = int(n)
    if n < 2:
        raise SceneVariantError("theme 1's Keep size is the Images tab's own")
    if rel not in set_pictures(project, n):
        raise SceneVariantError("theme %d has no picture of its own for %s: it shows theme 1's, at theme 1's size"
                                % (n, rel))
    side, raw = _raw(project)
    _set_keep(raw, n, rel, bool(on))
    _put(project, side, raw)


#: the Extract's table of every scene picture's place (engine._RADIUM_IMAGE_MANIFEST)
PICTURE_ROWS = ("images", "scene_textures", "radium_images.txt")


def picture_rows(project):
    """``{picture rel: [(scene card path, data offset, length, pad w, pad h, format)]}`` from the Extract's table:
    where each scene picture is, in every scene that holds it. A picture rel is the Images tab's
    (``scene_textures/...``)."""
    out = {}
    try:
        with open(os.path.join(project, *PICTURE_ROWS), "r", encoding="utf-8") as f:
            for line in f:
                cols = line.rstrip("\r\n").split("\t")
                if len(cols) < 6 or cols[0].startswith("#"):
                    continue
                try:
                    row = (cols[1], int(cols[2]), int(cols[3]), int(cols[4]), int(cols[5]),
                           int(cols[6]) if len(cols) > 6 else 5)
                except ValueError:
                    continue
                out.setdefault(cols[0], []).append(row)
                # the Images tab names the same picture from the project folder ("images/scene_textures/..."); Simon
                # found every scene picture refused as "not inside a scene" while only the table's name was here
                out.setdefault("images/" + cols[0], out[cols[0]])
    except OSError:
        pass
    return out


def encode_pictures(data, places, log=None):
    """``(bytes, n)``: *data* (a scene file) with each of *places* ``[(picture file, rel, data offset, length, pad w,
    pad h, format)]`` encoded in, fitted to its place (a picture of another size is scaled to it, as the Images tab
    does with Keep size off); *n* how many went in. A place the scene does not hold as the table says keeps its
    picture, said in the log."""
    log = log or (lambda *a, **k: None)
    from PIL import Image
    import numpy as np
    from . import dds as _dds
    from . import engine as E
    buf = bytearray(data)
    found = {im["data_off"]: im for im in E.parse_radium_images(bytes(data))}
    done = 0
    for src, rel, off, length, pad_w, pad_h, fmt in places:
        im0 = found.get(off)
        if im0 is None or im0["length"] != length or im0["fmt"] != fmt:
            log("Themes: %s is not where the Extract found it in its scene; that place keeps theme 1's picture."
                % rel, "warning")
            continue
        try:
            im = Image.open(src).convert("RGBA")
        except Exception as e:                          # noqa: BLE001
            log("Themes: %s cannot be read (%s); that place keeps theme 1's picture." % (src, e), "warning")
            continue
        w, h = im.size
        if (w, h) != (pad_w, pad_h) and (E._padded4(w), E._padded4(h)) == (pad_w, pad_h):
            grid = Image.new("RGBA", (pad_w, pad_h), (0, 0, 0, 0))
            grid.paste(im, (0, 0))
            im = grid
        elif (w, h) != (pad_w, pad_h):
            im = im.resize((pad_w, pad_h), Image.LANCZOS)
        arr = np.asarray(im, dtype=np.uint8)
        raw = bytes(buf[off:off + length])
        decode = _dds.decode_bc1 if fmt == E._DXT1_FORMAT else _dds.decode_bc3
        arr, _changed = E._premultiply_like_stock(arr, lambda: decode(raw, pad_w, pad_h))
        enc = _dds.encode_bc1(arr) if fmt == E._DXT1_FORMAT else _dds.encode_bc3(arr)
        if len(enc) != length:
            log("Themes: %s did not encode to its place's size; that place keeps theme 1's picture." % rel,
                "warning")
            continue
        buf[off:off + length] = enc
        done += 1
    return bytes(buf), done


def theme_name(sets, n):
    """Theme *n*'s name in *sets* (:func:`load`), for the log."""
    names = (sets or {}).get("names") or []
    return names[n - 1] if n - 1 < len(names) else "theme %d" % n


def theme_sources(project, sets, work, log=None):
    """``{n: {picture rel: (file, keep size)}}``: every picture each theme of *sets* changes - its own file, or theme
    1's before theme 1's colours (:func:`theme1_source`) - with the theme's colour profile baked in where its switch
    is on (Simon: "every single image can be colour profiled", per theme), written under *work*; *keep size*
    :func:`keeps_size`. A theme that changes nothing is not in it."""
    log = log or (lambda *a, **k: None)
    picks_by_set = (sets or {}).get("images") or {}
    colour_by_set = (sets or {}).get("colour") or {}
    if not picks_by_set and not colour_by_set:
        return {}
    rows = picture_rows(project)
    os.makedirs(work, exist_ok=True)
    from ...core import colour_profile as cp, sharpen, staged_changes
    side = staged_changes.peek(project)
    ticked = set((side or {}).get("image_sharpen") or ())
    settings = cp.asset_settings(project)
    out = {}
    for n in sorted(set(picks_by_set) | set(colour_by_set)):
        own = dict(picks_by_set.get(n) or {})
        name = theme_name(sets, n)
        got = {}
        for rel in sorted(set(own) | set(colour_by_set.get(n) or ())):
            src = own.get(rel) or theme1_source(project, rel)
            keep = keeps_size(project, n, rel, own)
            if own.get(rel) and rel in ticked and not keep and rows.get(rel) and os.path.isfile(src):
                w, h = rows[rel][0][3:5]                # PAD-2290: sharpened before its colours
                want = sharpen.Want(project, log=lambda line: log(*line))
                src = want.picture(src, types.SimpleNamespace(width=w, height=h))
                if want.failed:
                    log("Themes: theme %d (%s)'s picture for %s was made bigger without the AI sharpening: %s"
                        % (n, name, rel, want.failed), "warning")
            if rows.get(rel) and os.path.isfile(src):
                try:
                    on, prof = theme_colour(project, n, rel, side, settings)
                    if on and prof is not None and not prof.is_identity():
                        from PIL import Image
                        coloured = os.path.join(work, "colour%d_%s.png" % (n, re.sub(r"[^\w.-]", "_", rel)))
                        prof.apply_image(Image.open(src)).save(coloured)
                        src = coloured
                except Exception as e:                  # noqa: BLE001
                    log("Themes: theme %d (%s)'s color profile could not be baked into %s (%s); it goes in "
                        "without it." % (n, name, rel, e), "warning")
            got[rel] = (src, keep)
        if got:
            out[n] = got
    return out


def theme_places(project, n, name, picks, log=None):
    """``{scene card path: [(file, rel, data offset, length, pad w, pad h, format)]}``: where theme *n*'s pictures
    *picks* ``{rel: file}`` go, from the Extract's table; a missing file or a picture in no scene is left out (said)."""
    log = log or (lambda *a, **k: None)
    rows = picture_rows(project)
    by_card, outside = {}, []
    for rel, src in sorted(picks.items()):
        if not os.path.isfile(src):
            log("Themes: theme %d (%s)'s picture for %s is missing (%s); left out." % (n, name, rel, src),
                "warning")
            continue
        places = rows.get(rel)
        if not places:
            if "/glyphs/" not in rel:       # a font's letter goes with the font's own picture
                outside.append(rel)
            continue
        for card, off, length, pw, ph, fmt in places:
            by_card.setdefault(card, []).append((src, rel, off, length, pw, ph, fmt))
    if outside:
        # Simon (2026-12-22): one line, not one for each picture (an older scene file loaded as a theme said 4,400)
        log("Themes: theme %d (%s) cannot change %d picture(s) that are not inside a scene file, such as animation "
            "frames. They stay as theme 1 has them: %s%s." % (
                n, name, len(outside), ", ".join(outside[:3]), " and more" if len(outside) > 3 else ""), "warning")
    return by_card


def picture_variants(project, sets, base_scene, work, log=None):
    """*sets* (:func:`load`) with a variant made for every scene that holds a picture a set gives its own: the scene
    as *base_scene* ``(card path) -> bytes or None`` has it (set 1's), the set's pictures encoded in, written under
    *work* as a ``{"file": ...}`` source. A scene the set already has a variant file of keeps that one."""
    log = log or (lambda *a, **k: None)
    sources = theme_sources(project, sets, work, log)
    if not sources:
        return sets
    out = dict(sets)
    scenes = {c: dict(v) for c, v in (sets.get("scenes") or {}).items()}
    for n, got in sorted(sources.items()):
        picks = {rel: src for rel, (src, _keep) in got.items()}
        name = theme_name(sets, n)
        by_card = theme_places(project, n, name, picks, log)
        made = 0
        for card, places in sorted(by_card.items()):
            if n in scenes.get(card, {}):
                log("Themes: theme %d (%s) has a scene file of its own for %s; its pictures are not added to it."
                    % (n, name, card), "info")
                continue
            base = base_scene(card)
            if not base:
                log("Themes: the card has no %s; theme %d (%s)'s pictures in it are left out." % (card, n, name),
                    "warning")
                continue
            data, done = encode_pictures(base, places, log)
            if not done:
                continue
            path = os.path.join(work, "set%d_%s.radium" % (n, scene_key(card)))
            with open(path, "wb") as f:
                f.write(data)
            scenes.setdefault(card, {})[n] = {"file": path}
            made += 1
        if made:
            log("Themes: theme %d (%s): %d picture(s) of its own (chosen or color profiled), in %d scene(s)."
                % (n, name, len(picks), made), "info")
    out["scenes"] = scenes
    return out


def scene_id(card_path):
    """The 40-hex id of a scene's card path (``.../<id>/scene.radium``)."""
    m = _SCENE_RE.search(card_path)
    if not m:
        raise SceneVariantError("%s is not a scene's file" % card_path)
    return m.group(1)


def scene_key(card_path):
    """12 hex digits that are this scene's alone: the first 12 of its id, or for a scene inside another scene's folder
    a digest of both ids. Found 2026-12-22 on Godzilla 1.17: two scenes are on the card twice, once in a folder of
    their own and once inside another scene's, as different files with one id - and a theme wrote both into one file,
    so one of the two screens opened the other's scene."""
    sid = scene_id(card_path)
    outer = card_path.rsplit("/", 3)[-3] if card_path.count("/") > 2 else ""
    if re.match(r"^[0-9a-f]{40}$", outer):
        return hashlib.sha1(("%s/%s" % (outer, sid)).encode("ascii")).hexdigest()[:12]
    return sid[:12]


def file_name(card_path, n):
    """The variant's file: ``scn_<scene_key>_<set>.radium``."""
    return "scn_%s_%d.radium" % (scene_key(card_path), n)


#: Simon (2026-12-22): what stands before a variant's name in scenes.cfg when its file is in the game's own folder on
#: the games partition, beside image.bin, instead of beside the runtime (scnv_beside_game in the runtime)
GAME_FOLDER = "@"


def tail(card_path):
    """What the runtime matches the game's path against: from the folder the scene's is in on
    (``demand_loaded/<id>/scene.radium``), so a title folder of another name (a Premium card's ``godzilla_le``) still
    matches, and a scene with a second copy inside another scene's folder is not taken for it (:func:`scene_key`)."""
    scene_id(card_path)                                 # refuses what is no scene
    return "/".join(card_path.strip("/").split("/")[-3:])


def variant_source(project, src):
    """Where a variant's bytes come from, as ``(kind, value)``: ``("file", path)`` a whole scene file the project
    holds (``{"file": "<path, absolute or under the project>"}``), or ``("card", None)`` the card's own copy of the
    scene, as the card has it, before any of the project's edits (``{"card": true}``)."""
    if src.get("card"):
        return "card", None
    f = src.get("file")
    if isinstance(f, str) and f:
        return "file", f if os.path.isabs(f) else os.path.join(project, *f.replace("\\", "/").split("/"))
    raise SceneVariantError("a variant names no source")


def import_slots(elf):
    """``{symbol: address}`` of the game program's import slots of :data:`SYMBOLS` (the picture settings' reader,
    for these two)."""
    from . import picture_settings as PS
    saved = PS.SYMBOLS
    try:
        PS.SYMBOLS = SYMBOLS
        return PS.import_slots(elf)
    except PS.PictureError as e:
        raise SceneVariantError(str(e)) from None
    finally:
        PS.SYMBOLS = saved


def cfg_text(slots, live, sets, lines, only=False, force=0, music=None, marks=(), looks=None, theme=0, clips=False,
             dates=None, helps=()):
    """``scenes.cfg``: *slots* from :func:`import_slots`, *live* IMAGE SET's value in the game's memory (0: none,
    the last start's set stays), *theme* THEMES' (0: no THEMES row), *sets* how many, *lines* ``[(card path, set, file name)]``, *only* when the card
    carries no modes, *force* a rig run's own set. Simon (2026-12-16): *music* ``{set: music mode}``, *marks* the
    game's video shaders' pieces (:func:`video_marks`), *looks* ``{set: GLSL}`` (:func:`video_look_glsl`); a look needs
    *slots* to name glShaderSource. PAD-2144: *slots* None on Spike 3 - no ``got`` lines (the
    64-bit runtime finds the game's drmModePageFlip and glShaderSource slots itself, and the program is position-independent)."""
    out = ["# image sets: which scene file a screen reads, by the operator's IMAGE SET"]
    if only:
        out.append("only")
    for sym in (SYMBOLS if slots is not None else ()):
        out.append("got\t%s\t0x%08x" % (sym, slots[sym]))
    if looks and marks and slots is not None:
        out.append("got\tglShaderSource\t0x%08x" % slots["glShaderSource"])
    out.append("setting\t0x%08x\t%d" % (live or 0, sets))
    if theme:       # Simon (2026-12-16): "We need a new service item in there for THEMES"
        out.append("theme\t0x%08x\t%d" % (theme, sets))
        if clips:   # Simon (2026-12-16): the themes' own clips (clips.cfg's tclip lines) need the theme known
            out.append("clips\t1")
    for card, n, name in lines:
        out.append("scene\t%s\t%d\t%s" % (tail(card), n, name))
    for n, m in sorted((music or {}).items()):
        out.append("music\t%d\t%d" % (n, m))
    if looks and marks:
        for piece in marks:
            out.append("vmark\t%s" % piece.encode("ascii").hex())
        for n, glsl in sorted(looks.items()):
            out.append("vlook\t%d\t%s" % (n, glsl.encode("ascii").hex()))
    if dates:       # PAD-2550: the theme each day shows; the first line that fits is worn
        from ...core import theme_dates as TD
        for n, d in TD.order(dates):
            out.append("dates\t%d\t%d\t%d" % (n, TD.day(d["from"]), TD.day(d["to"])))
    # PAD-2846: the help line of each value of THEMES and IMAGE SET, for the runtime to show as the row changes
    for row, key in (("image", "image_set"), ("theme", "themes")):
        st = next((s for s in helps if s is not None and s.key == key), None)
        if st is None or not st.live_help:
            continue
        va, size = (0, 0) if st.shared else st.help_at
        out.append("helpat\t%s\t0x%08x\t%d" % (row, va, size))
        for n, line in enumerate(st.live_help[:sets], 1):
            out.append("help\t%s\t%d\t%s" % (row, n, line.replace("\t", " ")))
    if force:
        out.append("force\t%d" % force)
    return "\n".join(out) + "\n"


def scene_room(project, sets, size_of):
    """About how many bytes the scene files of *sets*' themes take, before any is built: each scene a theme's pictures
    or its own scene edits are in, at *size_of* ``(card path)`` its size on the card, with what its pictures kept at
    their own size add. For the check of the games partition's room (engine._space_check)."""
    if not sets:
        return 0
    rows, total = None, 0
    for n in range(2, len(sets.get("names") or ()) + 1):
        picks = dict((sets.get("images") or {}).get(n) or {})
        rels = set(picks) | set((sets.get("colour") or {}).get(n) or ())
        cards = set(scene_edits(project, n)) | {c for c, per in (sets.get("scenes") or {}).items() if n in per}
        if rels and rows is None:
            rows = picture_rows(project)
        for rel in rels:
            places = rows.get(rel) or ()
            cards.update(p[0] for p in places)
            if places and rel in picks and keeps_size(project, n, rel, picks):
                try:
                    from PIL import Image
                    with Image.open(picks[rel]) as im:
                        w, h = im.size
                    total += sum(max(0, w * h - int(p[2])) for p in places)
                except Exception:                       # noqa: BLE001 - counted at its place's size
                    pass
        total += sum(int(size_of(c) or 0) for c in cards)
    return total


def stage(project, sets, game_elf, read_card, work, live=0, only=False, log=None, theme=0, arch="arm", room=None, helps=()):
    """Write each variant's file and ``scenes.cfg`` under *work*; returns ``(cfg path, [variant paths])``, or
    ``("", [])`` when none could go (each reason logged). *read_card* ``(card path) -> bytes or None`` reads a scene
    off the card being written. *live* IMAGE SET's value, *theme* THEMES' (0: that row is not on the card). Simon
    (2026-12-16): "Image set ... only should apply if we are ONLY changing images" - a theme's video look and music
    need THEMES; IMAGE SET alone carries the pictures.
    PAD-2144: *arch* ``"a64"`` for a Spike 3 card (no import slots read).
    Simon (2026-12-22): *room*, the bytes the system partition has for them: variants that need more are named in
    ``scenes.cfg`` as files of the game's own folder (:data:`GAME_FOLDER`), where the caller has to put them
    (:func:`in_game_folder`). None: they go beside the runtime.
    PAD-2846: *helps*, the :class:`.menu_settings.MenuSetting` of THEMES and IMAGE SET, for their help lines."""
    log = log or (lambda *a, **k: None)
    slots = None
    # parity: Spike 3 cards have no import slots to read
    if arch != "a64":
        try:
            slots = import_slots(game_elf)
        except SceneVariantError as e:
            log("Image sets: left out - %s." % e, "warning")
            return "", []
    os.makedirs(work, exist_ok=True)
    lines, files, over = [], [], 0
    for card, by_set in sorted(sets["scenes"].items()):
        for n, src in sorted(by_set.items()):
            if len(lines) >= MAX_VARIANTS:
                over += 1
                continue
            try:
                kind, value = variant_source(project, src)
                if kind == "card":
                    data = read_card(card)
                    if not data:
                        raise SceneVariantError("the card has no %s" % card)
                else:
                    with open(value, "rb") as f:
                        data = f.read()
                if len(data) < 16:
                    raise SceneVariantError("its file is empty")
            except (SceneVariantError, OSError) as e:
                log("Image sets: %s's set %d (%s) is left out - %s." % (card, n, sets["names"][n - 1], e), "warning")
                continue
            name = file_name(card, n)
            path = os.path.join(work, name)
            with open(path, "wb") as f:
                f.write(data)
            lines.append((card, n, name))
            files.append(path)
    if over:
        log("Themes: a card holds %d changed scenes over all its themes, and this project has %d. The last %d are left "
            "out and show theme 1's." % (MAX_VARIANTS, len(lines) + over, over), "warning")
    # Simon (2026-12-16): each theme's music mode and video look (a theme may have nothing else)
    music = {n: m for n, m in (sets.get("music") or {}).items() if n <= len(sets["names"])}
    looks, marks = {}, []
    if not theme and (music or sets.get("video")):
        log("Themes: the themes' video looks and music are left out - they need the THEMES row in the service menu "
            "(IMAGE SET picks the pictures only).", "warning")
        music = {}
    for n in sorted(sets.get("video") or () if theme else ()):
        if n > len(sets["names"]):
            continue
        prof = video_look(project, n)
        if prof is not None:
            looks[n] = video_look_glsl(prof)
    if looks:
        try:
            if slots is not None:                       # PAD-2377: a Spike 3 card's runtime finds the slot itself
                slots.update(_shader_slot(game_elf))
            marks = video_marks(game_elf)
        except SceneVariantError as e:
            log("Themes: the video looks are left out - %s." % e, "warning")
            looks = {}
        if looks and not marks:
            log("Themes: the video looks are left out - the game program's video shaders were not found.", "warning")
            looks = {}
    clips = bool(theme and sets.get("clips"))
    if not lines and not music and not looks and not clips:
        return "", []
    big = sum(os.path.getsize(p) for p in files)
    if room is not None and big > room:
        lines = [(card, n, GAME_FOLDER + name) for card, n, name in lines]
        log("Themes: their %d changed scenes take %d MB, more than the card's system partition can spare, so they go "
            "in the game's own folder on the games partition." % (len(files), -(-big >> 20)), "info")
    cfg = os.path.join(work, CFG_NAME)
    with open(cfg, "w", encoding="ascii", newline="\n") as f:
        f.write(cfg_text(slots, live, len(sets["names"]), lines, only=only, force=sets.get("force") or 0,
                         music=music, marks=marks, looks=looks, theme=theme, clips=clips,
                         dates=sets.get("dates"), helps=helps))
    if lines:
        log("Image sets: %d variant(s) of %d scene(s) (%s)%s." % (
            len(lines), len({c for c, _n, _f in lines}), ", ".join(sets["names"]),
            (" - set %d FORCED for this run" % sets["force"]) if sets.get("force") else ""), "info")
    for n in sorted(set(music) | set(looks)):
        what = []
        if n in looks:
            what.append("a video look")
        if n in music:
            what.append("music mode %d" % music[n])
        log("Themes: %s has %s." % (theme_name(sets, n), " and ".join(what)), "info")
    if sets.get("dates"):
        from ...core import theme_dates as TD
        for n, d in sorted(sets["dates"].items()):
            log("Themes: %s shows by itself every year on %s." % (theme_name(sets, n), TD.text(d)), "info")
    return cfg, files


def in_game_folder(cfg):
    """Does the ``scenes.cfg`` at *cfg* (:func:`stage`; "" none) name its files in the game's own folder?"""
    if not cfg:
        return False
    with open(cfg, encoding="ascii") as f:
        return any(ln.startswith("scene\t") and ln.split("\t")[3].startswith(GAME_FOLDER) for ln in f)


def _shader_slot(elf):
    """``{"glShaderSource": address}``: the game program's import slot the video looks re-point."""
    from . import picture_settings as PS
    saved = PS.SYMBOLS
    try:
        PS.SYMBOLS = ("glShaderSource",)
        return PS.import_slots(elf)
    except PS.PictureError as e:
        raise SceneVariantError(str(e)) from None
    finally:
        PS.SYMBOLS = saved
