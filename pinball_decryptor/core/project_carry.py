"""Everything else a project holds, carried onto another extract of the game (PAD-2174).

DoomWalrus666: "How can I move my entire project onto a new code version? I have over a thousand videos, hundreds of
sounds, hundreds of random clips, Co-op and teams modes, practice mode, split flipper all kinds of various settings
and service menu items ... The new project should be identical to the old project in every single way".

:mod:`.mod_transfer` carries what is keyed by a slot or a line of text (the replaced pictures, clips and sounds, their
random clips and music mode files, the text, the Defaults), and :mod:`.game_update` the modes. This module carries
the rest, so an Update to a newer build (or a Transfer of the mods) leaves nothing behind:

- :func:`plan_sections` / :func:`apply_sections`: every other section of the project's settings (co-op and team play,
  practice, split flipper, handicap, the Service menu rows, the editions, the light shows, the themes, the color
  settings, remote access, a feature added later), whole; the per-slot ones (keep size, play as it is, a slot's
  colors, a replacement's name) through the slots the transfer matched. A section the target already has is the
  target's: what the user set on the new extract wins, as it does for every other transferred edit. The game's own
  modes' record is carried as it is and moved onto the new build by mode name when it is read
  (plugins/stern/stock_modes.rebased).
- :func:`plan_files` / :func:`carry_files`: the project folder's own files (the random clip and music mode files the
  app copied in, the co-op pictures, the attract pictures, the Scenes edits, the user's own notes), the ones that
  are not simply the extraction, hard-linked into the new extract when they can be (no second copy on the disk) or
  else copied, and the settings pointed at the new copies (:func:`repoint`), so the new project does not depend on
  the old folder. The modes folder is :mod:`.game_update`'s (it checks each mode's shots against the new build).
"""
import os
import re
import shutil

from .checksums import VOICE_PRINTS, VOICES_FILE

#: sections the transfer itself carries (core/mod_transfer): never taken whole here
TRANSFER_KEYS = frozenset({
    "audio", "video", "image", "audio_loop", "audio_keep", "audio_levels", "audio_eq", "audio_cut_rels",
    "video_variants", "sound_modes", "audio_profiles", "image_group_tags", "attract_items", "transfers",
    "settings", "high_scores", "setting_ranges",
    "audio_trim", "audio_cut", "video_trim", "video_no_conversion", "video_best_quality", "video_own_sound", "menu_expose_through",
    "coin_door", "final_wizard", "topper",
    # PAD-2661: the sounds made from the clips go over with the audio picks; these name the old card's sounds
    "video_sound_links", "video_own_sound_done",
    "own_clips"})                       # PAD-2209: each made again on the new version's clip (mod_transfer)
#: what a Write left behind, about the card it wrote, not a choice: the new extract has not been written
#: (and PAD-2260: what the user was told of the old project's own log)
WRITTEN_KEYS = frozenset({"score_colors_written", "modes_let_go"})
#: sections keyed by a picture's or clip's slot (a rel path): carried for the slots the new extract has
MEDIA_SLOT_KEYS = frozenset({
    "image_keep_size", "image_place_own", "video_own_sound_slots", "video_asis_slots", "video_length_slots", "video_keep_size_slots", "video_full_frame_slots",
    "image_sharpen", "video_sharpen",
    "image_color_slots", "video_color_slots", "image_color_profiles", "video_color_profiles",
    "color_locked_switches", "replacement_names"})
#: sections keyed by a sound's slot: carried through the sounds the transfer matched (an index can hold another sound)
AUDIO_SLOT_KEYS = frozenset({"grow_keep_whole", "jukebox_music", "audio_unused"})
#: the themes (plugins/stern/scene_variants): their pictures keyed by slot, the rest whole
THEMES_KEY = "scene_variants"

#: the project's own files that never go over: the settings and records the new extract has its own of, what the
#: last Write built, and the modes (core/game_update carries those, checked against the new build)
_SKIP_FILES = frozenset({".staged_changes.json", ".pad-lineage.json", "scene_edits_built.json",
                         ".asset_marks.json",          # the marks go over by carry_marks
                         VOICES_FILE, VOICE_PRINTS})   # and the voices by carry_voices
_SKIP_TOP = frozenset({"modes"})
#: PAD-2209: a sound slot's own name, ``audio/idx0165[ - name].wav`` / ``audio/music_cat01_0002...``
_SLOT_SOUND_RE = re.compile(r"^audio/(idx\d+|music_cat\d+_\d+)\b[^/]*\.wav$", re.IGNORECASE)

#: plain names for the log
NAMES = {"coop_play": "co-op and team play", "battle": "split flipper", "practice_save": "practice",
         "practice_idle": "practice", "battle_idle": "split flipper", "handicap": "handicap",
         "service_menu": "the Service menu rows", "stock_modes": "the game's own modes' changes",
         "editions": "the editions", "cab_shows": "the cabinet light shows", "jukebox": "the jukebox",
         "idle_pause": "idle pause", "saved_ask": "asking about saved progress", "scene_variants": "the themes", "extras": "remote access",
         "online_coop": "online co-op", "score_feed": "the score feed", "speaker": "the speaker", "mode_boards": "the mode boards",
         "room_lights": "the room lights", "duel": "the machine's duel name",
         "mode_records": "mode records", "quiet_hours": "quiet hours", "play_times": "play times",
         "insider": "Insider Connected", "boot_show": "the boot show", "boot_timer": "the boot timer",
         "boot_flip": "the boot picture", "picture_settings": "the picture settings",
         "score_colors": "the score colors", "own_clips": "added clips", "spoken_scores": "spoken scores", "captions": "captions", "caption_look": "captions",
         "prolonged_comp": "prolonged competition", "mode_select": "mode select", "colour_blind": "color blind", "lamp_colours": "the lamp colors",
         "difficulty": "difficulty", "wifi_qr": "the Wi-Fi QR code", "project_on_card": "the project on the card"}


def _view_key(key):
    """A tab's filter: what it shows, not what the project is."""
    return key.endswith(("_change_filter", "_source_filter", "_scene_filter", "_hide_unused", "_changed_only")) \
        or key == "image_group_by_scene"


def _empty(v):
    return v in (None, {}, [], "")


def _whole_key(key):
    return isinstance(key, str) and bool(key) and key not in TRANSFER_KEYS and key not in WRITTEN_KEYS \
        and not _view_key(key)


def plan_sections(src_saved, tgt_saved):
    """``{"carried": [section], "kept": [section the target has its own of], "slots": [per-slot section]}``: the
    sections of *src_saved* (a project's settings) :func:`apply_sections` takes onto *tgt_saved*'s. The per-slot
    ones go with the slots the transfer matched, so they are not counted on their own."""
    out = {"carried": [], "kept": [], "slots": []}
    tgt_saved = tgt_saved or {}
    for key, val in (src_saved or {}).items():
        if not _whole_key(key) or _empty(val):
            continue
        if key in MEDIA_SLOT_KEYS or key in AUDIO_SLOT_KEYS:
            out["slots"].append(key)
        else:
            (out["kept"] if not _empty(tgt_saved.get(key)) else out["carried"]).append(key)
    return out


def section_words(keys):
    """ "co-op and team play, split flipper and handicap" """
    names = list(dict.fromkeys(NAMES.get(k, k.replace("_", " ")) for k in keys))
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _slot_of(key):
    """The slot of a map's key: a theme's own key ``"@<n>:<rel>"`` is *rel*'s."""
    if isinstance(key, str) and key.startswith("@") and ":" in key and key[1:key.index(":")].isdigit():
        return key[:key.index(":") + 1], key[key.index(":") + 1:]
    return "", key


#: video_sizes.KEEP_ALL: a setting for every clip, not a clip's
ALL_CLIPS = "*"


def _move_slots(val, to):
    """*val* (a map or list keyed by slot) with each slot moved through *to(rel)* -> [new rel] (``[]``: not on the
    new extract). ``(moved, how many left out)``."""
    lost = 0
    if isinstance(val, dict):
        out = {}
        for k, v in val.items():
            head, rel = _slot_of(k)
            new = [rel] if k == ALL_CLIPS else to(rel)
            lost += not new
            for r in new:
                out.setdefault(head + r, v)
        return out, lost
    if isinstance(val, list):
        out = []
        for rel in val:
            new = to(rel) if isinstance(rel, str) else [rel]
            lost += not new
            out += [r for r in new if r not in out]
        return out, lost
    return val, 0


def apply_sections(src_saved, tgt, target_dir, audio_map, media=None):
    """Take *src_saved*'s other sections into *tgt* (the target's settings, changed in place). *audio_map* is the
    transfer's ``{old sound slot: [new slots]}``; a picture or clip slot goes to the same slot when the new extract
    has it, or where *media* (``rel -> [new rel]``, :meth:`core.version_pairing.Pairing.media`) says. Returns ``{"sections": [taken whole], "slots": [per-slot sections merged], "lost": slots left out}``."""
    audio_map = audio_map or {}

    def _media(rel):
        if rel in audio_map:
            return list(audio_map[rel])
        if rel.startswith("audio/"):
            return []                                   # a sound the transfer did not match: its index is not it
        return [rel] if os.path.isfile(os.path.join(target_dir, *rel.split("/"))) else []

    def _sound(rel):
        return list(audio_map.get(rel) or ())
    media, sound = media or _media, media or _sound

    res = {"sections": [], "slots": [], "lost": 0}
    for key, val in (src_saved or {}).items():
        if not _whole_key(key) or _empty(val):
            continue
        mine = tgt.get(key)
        if key in MEDIA_SLOT_KEYS or key in AUDIO_SLOT_KEYS:
            moved, lost = _move_slots(val, sound if key in AUDIO_SLOT_KEYS else media)
            res["lost"] += lost
            if isinstance(moved, dict) and isinstance(mine, dict):
                moved = dict(moved, **mine)             # what the target set wins
            elif isinstance(moved, list) and isinstance(mine, list):
                moved = list(mine) + [r for r in moved if r not in mine]
            elif not _empty(mine):
                continue
            if not _empty(moved) and moved != mine:
                tgt[key] = moved
                res["slots"].append(key)
            continue
        if not _empty(mine):
            continue                                    # the target's own
        if key == THEMES_KEY and isinstance(val, dict):
            val, lost = _themes_here(val, media)
            res["lost"] += lost
        tgt[key] = _copy(val)
        res["sections"].append(key)
    return res


def carry_marks(source_dir, target_dir, audio_map, media=None):
    """PAD-2288: the marks on the old extract's assets, on the same assets of the new one.  How many."""
    from . import asset_marks
    audio_map = audio_map or {}

    def _media(rel):
        if rel.startswith("audio/"):
            return list(audio_map.get(rel) or ())
        return [rel] if os.path.isfile(os.path.join(target_dir, *rel.split("/"))) else []

    try:
        return asset_marks.carry(source_dir, target_dir, media or _media)
    except OSError:
        return 0


def carry_voices(source_dir, target_dir, audio_map):
    """PAD-2335: who says each callout, on the same sounds of the new extract.  How many lines; 0 when the new one has
    voices of its own already."""
    from . import voice_groups
    try:
        return voice_groups.carry(source_dir, target_dir, audio_map or {})
    except OSError:
        return 0


def _themes_here(val, media):
    """The themes record with each theme's pictures on the slots the new extract has: ``(record, left out)``."""
    out = {k: v for k, v in val.items() if k not in ("images", "keep", "place", "fit", "scene_carried")}
    images, lost = {}, 0
    for n, picks in (val.get("images") or {}).items() if isinstance(val.get("images"), dict) else ():
        mine = {}
        for rel, f in (picks.items() if isinstance(picks, dict) else ()):
            new = media(rel)
            lost += not new
            for r in new:
                mine[r] = f
        if mine:
            images[str(n)] = mine
    if images:
        out["images"] = images
    for part in ("keep", "place", "fit"):               # each theme's Keep size ticks, and how its pictures are placed
        kept = {}
        for n, rels in (val.get(part) or {}).items() if isinstance(val.get(part), dict) else ():
            mine = [r for rel in (rels if isinstance(rels, list) else ()) for r in media(rel)]
            if mine:
                kept[str(n)] = mine
        if kept:
            out[part] = kept
    return out, lost


def _copy(v):
    if isinstance(v, dict):
        return {k: _copy(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_copy(x) for x in v]
    return v


# ---------------------------------------------------------------------------------------------------- the files
def plan_files(source_dir, target_dir, pairing=None):
    """``[(rel, size)]``: the files of the project folder *source_dir* that are its own (not the extraction, which
    the new extract has its own of) and that *target_dir* does not have yet. *pairing*: the two extracts'
    :class:`core.version_pairing.Pairing`, for a maker that has one."""
    from . import checksums, project_bundle as PB
    if not source_dir or not target_dir or not os.path.isdir(source_dir) \
            or os.path.normcase(os.path.abspath(source_dir)) == os.path.normcase(os.path.abspath(target_dir)):
        return []
    try:
        baseline = (pairing.src_base if pairing else checksums.read_checksums(source_dir)) or {}
    except Exception:                                   # noqa: BLE001 - no baseline: nothing is known to be its own
        return []
    if not baseline:
        return []
    inside = os.path.normcase(os.path.abspath(target_dir)) + os.sep
    out = []
    for rel, path in PB._project_files(source_dir):
        if rel in baseline or rel in _SKIP_FILES or rel.split("/", 1)[0] in _SKIP_TOP:
            continue
        if pairing and pairing.layout.made(rel):
            continue
        if _SLOT_SOUND_RE.match(rel):
            # PAD-2209: one of the old version's sound slots under a name its baseline lost (renamed by
            # an older app), not a file of the project's own: in the new folder it is a second file for
            # a slot the new version numbers its own way, and the next Update paired every sound with it
            continue
        if os.path.normcase(os.path.abspath(path)).startswith(inside):
            continue                                    # the new extract kept inside the old project folder
        if os.path.exists(os.path.join(target_dir, *(pairing.to_target(rel) if pairing else rel).split("/"))):
            continue
        try:
            out.append((rel, os.path.getsize(path)))
        except OSError:
            continue
    return out


def carry_files(source_dir, target_dir, files, log=None, to_target=None):
    """Put *files* (:func:`plan_files`) into *target_dir*: hard-linked (the same file, no second copy on the disk),
    or copied where a link can't be made (another drive). A file there is no room for is left where it is, and the
    settings keep naming it there. Returns ``{old full path: new full path}`` of the files carried."""
    say = log or (lambda *a, **k: None)
    moved, linked, copied, left = {}, 0, 0, []
    for rel, size in files:
        src = os.path.join(source_dir, *rel.split("/"))
        dst = os.path.join(target_dir, *(to_target(rel) if to_target else rel).split("/"))
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
        except OSError:
            left.append(rel)
            continue
        try:
            os.link(src, dst)
            linked += 1
        except OSError:
            try:
                if shutil.disk_usage(os.path.dirname(dst)).free < size + (256 << 20):
                    left.append(rel)
                    continue
                shutil.copy2(src, dst)
                copied += 1
            except OSError:
                left.append(rel)
                continue
        moved[os.path.normcase(os.path.abspath(src))] = os.path.abspath(dst)
    if linked or copied:
        say("The project's own files: %d carried into the new project%s." % (
            linked + copied, " (%d copied: they are on another drive)" % copied if copied else ""), "info")
    if left:
        say("%d of the project's own files could not be put in the new project (no room, or no access); its "
            "settings still use them in the old project folder, so keep that folder: %s%s" % (
                len(left), ", ".join(left[:5]), " ..." if len(left) > 5 else ""), "warning")
    return moved


def repoint(obj, moved):
    """*obj* (settings) with every full path of a file :func:`carry_files` carried naming its new copy instead."""
    if not moved:
        return obj
    if isinstance(obj, dict):
        return {k: repoint(v, moved) for k, v in obj.items()}
    if isinstance(obj, list):
        return [repoint(v, moved) for v in obj]
    if isinstance(obj, str) and len(obj) > 3 and (os.path.isabs(obj)):
        return moved.get(os.path.normcase(os.path.abspath(obj)), obj)
    return obj
