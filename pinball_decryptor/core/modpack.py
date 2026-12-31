"""Mod-pack export/import — zip the files that differ from the baseline.

Manufacturer-agnostic: only relies on ``.checksums.md5`` written by the
shared :mod:`core.checksums` module.
"""

import json
import os
import re
import shutil
import zipfile

from . import hashcache
from . import staged_changes
from . import staged_originals
from .checksums import (ATTRACT_FILES_DIR, CHECKSUMS_FILE, MUSIC_MODE_FILES_DIR, RANDOM_CLIP_FILES_DIR,
                        TRACKING_SIDECARS, read_baseline_any)
from . import apron_cards
from . import translite
from . import lineage as lineage_mod
from .extract_source import read_extract_source, version_hint_from_name

# Manifest written into every pack, naming the extract it was built from so
# Import can say what it's applying (and warn on an obvious mismatch).  The
# help text has always promised this; nothing wrote it until batch 16.
MANIFEST_NAME = ".modpack.json"


def packs_modes(mfr):
    """Whether a pack made for *mfr* can carry the project's own modes (PAD-1408), or the modes of its title where
    the maker keeps them outside the project (PAD-2363, :mod:`.title_modes`)."""
    from . import staged_modes
    if staged_modes.capability(mfr):
        return True
    # parity: Stern keeps its modes in the project, and only its Spike 2 and Spike 3 projects have any
    return getattr(mfr, "key", "") == "stern" and (getattr(mfr, "current_era", "") or "spike2") in ("spike2", "spike3")


def _local_project_state(member):
    # Raw project state must never travel as an asset: it now also contains
    # SSH authorization. Account for zip normalization and Windows casing.
    name = str(member).replace('\\', '/').rstrip('/').rsplit('/', 1)[-1]
    return name.rstrip(' .').casefold() == staged_changes.SIDE_CAR.casefold()

# Staged-changes keys a pack carries as VALUES rather than files: the Defaults
# tab's edits and the image/scene names.  They live in the folder's
# ``.staged_changes.json`` sidecar, which is not a baselined file, so the
# file diff could never see them — a tester imported his pack into a fresh
# extract and found every default back at stock and every scene un-named
# (batch 31).  ``settings`` / ``high_scores`` / ``image_group_tags`` are all
# keyed by something card-independent (the firmware's ``AD_`` name, the high
# score slot label, the scene's own container id), so they carry across a
# re-extract of the same card the same way they carry across a version.
# ``replacement_names`` joined them in batch 37: {slot rel -> the name of the
# file it was replaced with}.  A pack carries the changed FILES, not a note of
# where on the exporter's PC each came from, so an imported project could only
# say "changed on disk" — the tester who asked for this had to open his old
# project's change history to find out what he had used.  The name is keyed by
# slot, so it survives a re-extract of the same card the way the other maps do.
_EXTRA_MAPS = ("settings", "high_scores", "image_group_tags",
               "replacement_names",
               # PAD-750: the menu ranges changed on the Defaults tab
               "setting_ranges",
               # Per-clip loudness: an encode instruction attached to the WAVs
               # the pack carries, so a pack built without it would come out
               # at a different balance than the author's own card.
               "audio_levels",
               # PAD-1774: per-clip EQ, the same kind of encode instruction
               "audio_eq",
               # PAD-1908: the audio profiles, each a set of those two
               "audio_profiles")
_EXTRA_SCALARS = ("menu_expose_through",
                  # PAD-755: a Home Edition's coin door ("fitted")
                  "coin_door",
                  # PAD-786: a final wizard that does not end the game ("plays_on")
                  "final_wizard",
                  # PAD-1010: topper-only features unlocked without the topper ("unlocked")
                  "topper")
# The game's own modes (item 145): the Modes tab's record of a stock mode's staged timers and
# awards, ``{"build", "values": {row key: value}, "touched": [row key]}``.  Not a flat map: its
# row keys only mean something for the build they were staged against, so it is merged by
# build (:func:`_merge_stock_modes`), not key by key.  Its timers ride in ``settings`` like any
# default; without the record an imported project would treat them as Defaults-only settings
# and drop every award.
_EXTRA_STOCK_MODES = "stock_modes"

# Reserved zip folder for the BYTES of the Partitions-tab replaces the manifest
# already lists.  They are not assets of this extract, so they are kept out of
# the member list the baseline judges (see :func:`inspect_mod_pack`) — and an
# older PAD, which judges every member, files them as foreign and skips them.
CARD_DIR = ".modpack_card"

# Where Import drops them inside the target project: not applied (that is a
# write into the .raw, through the ext4 driver, with no undo), just placed
# where a right-click → Replace on the Partitions tab can reach them.
IMPORTED_CARD_DIR = "card_files"

# PAD-494: a Stern project's MUSIC MODES (``staged_changes.sound_modes_of``):
# the modes' names, each slot's files for the other modes and their loudness.
# The files are the user's own, anywhere on their PC, so the pack carries
# their BYTES under this reserved zip folder (kept out of the members the
# baseline judges, as CARD_DIR is) and the record names them by member; an
# import puts them in the project's MUSIC_MODE_FILES_DIR (never a slot) and
# points the record there.  "Can music modes be included in modpack transfer
# to other project?" - the tester who asked for them.
MODES_DIR = ".modpack_modes"
_EXTRA_SOUND_MODES = "sound_modes"
# PAD-553: a Stern project's RANDOM CLIPS (``video_variants``, PAD-446: a clip's
# extra clips, ``{rel: [file, ...]}``).  Also the user's own files, anywhere on
# their PC, so they ride the same way: their bytes under this zip folder, and
# an import puts them in RANDOM_CLIP_FILES_DIR and points the record there.
CLIPS_DIR = ".modpack_clips"
_EXTRA_VARIANTS = "video_variants"
# PAD-782: a Stern project's ATTRACT ITEMS (``attract_items``: photos, clips and
# text cards between the game's attract screens).  Their photos and clips are
# the user's own files too: their bytes under this zip folder, and an import
# puts them in ATTRACT_FILES_DIR and points the record there.
ATTRACT_DIR = ".modpack_attract"
_EXTRA_ATTRACT = "attract_items"
# Simon (2026-11-20): "check saving and loading works for the new service menu ... and in other areas where you can
# save the entire project". A Stern project's THEMES (plugins/stern/scene_variants: the theme names, each theme's own
# pictures with their Keep size tick, and each theme's own color switch and profile) ride as the Scenes tab's save
# carries them (scene_share.themes_to_save), the pictures' bytes under this zip folder; an import finds each theme by
# name (or adds it) and puts the pictures in the project's shared pictures folder (scene_share.import_themes).
THEMES_DIR = ".modpack_themes"
_EXTRA_THEMES = "themes"
#: The project's apron cards (core.apron_cards, PAD-2656): what they say, and their backgrounds as members.
_EXTRA_APRON = "apron_cards"
#: ... and its translite (core.translite, PAD-2713), the picture and the logo as members.
_EXTRA_TRANSLITE = "translite"
# ... and the Service menu tab's rows (plugins/stern/service_menu.STAGED_KEY: which rows go on the card, in what
# order): the pack's take the project's place. Without them a pack's themes would be dropped by the Write, which only
# builds them with the IMAGE SET row ticked.
_EXTRA_SERVICE_MENU = "service_menu"


def _is_packable(rel):
    """False for baseline entries that are pipeline scratch, not card assets.

    ``fl_decrypted.dat`` (JJP's decrypted blob) and any ``.img`` are written
    at extract time — so they ARE in the baseline — and get rewritten by later
    steps, which made them read as "modified" and land in the pack.  They are
    hundreds of MB and useless to the recipient, and they are exactly why an
    audio-only mod pack could weigh 350 MB (feedback batch 16).  The Write
    tab's Modified-Files preview already hides them for the same reason.
    """
    name = os.path.basename(rel)
    return not (name.startswith(".")
                or name == "fl_decrypted.dat"
                or name.lower().endswith(".img")
                or name in TRACKING_SIDECARS)


def _human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.0f %s" % (n, unit) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0


# Extension → kind buckets for the import/export summaries.  The extracted
# forms only (what actually sits in a project folder), pulled from the same
# constants the Replace tabs scan with, so the buckets can't drift from what
# the app itself calls audio/video/images.
def _kind_of(name):
    from .audio_slots import AUDIO_EXTS
    from .image import IMAGE_EXTS
    from .video import VIDEO_EXTS
    ext = os.path.splitext(name)[1].lower()
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in IMAGE_EXTS or ext == ".dds":
        return "image"
    return "other"


def kind_summary(names):
    """A human breakdown of *names* by asset kind — "2 audio, 1 video,
    2 images" — so the import log says WHAT a pack changed, not just how
    many files (a tester).  Empty string for an empty list; a bucket with
    no files is left out."""
    counts = {}
    for name in names:
        kind = _kind_of(name)
        counts[kind] = counts.get(kind, 0) + 1
    parts = []
    for kind, label in (("audio", "audio"), ("video", "video"),
                        ("image", "image(s)"), ("other", "other")):
        if counts.get(kind):
            parts.append("%d %s" % (counts[kind], label))
    return ", ".join(parts)


def project_extras(assets_folder):
    """The non-file edits a pack should carry out of *assets_folder*.

    Read straight from the folder's ``.staged_changes.json`` (see
    :data:`_EXTRA_MAPS`), so no GUI state is involved and an export from a
    freshly-opened app carries the same thing as one mid-session.  ``{}`` when
    the folder has none of them.
    """
    from . import staged_changes
    data = staged_changes.load(assets_folder)
    extras = {}
    for key in _EXTRA_MAPS:
        val = data.get(key)
        if isinstance(val, dict) and val:
            extras[key] = {str(k): v for k, v in val.items()}
    for key in _EXTRA_SCALARS:
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            extras[key] = val
    rec = data.get(_EXTRA_STOCK_MODES)
    if isinstance(rec, dict) and rec.get("build") and (rec.get("values") or rec.get("touched")):
        extras[_EXTRA_STOCK_MODES] = {
            "build": str(rec["build"]),
            "values": {str(k): v for k, v in (rec.get("values") or {}).items()},
            "touched": sorted({str(k) for k in (rec.get("touched") or [])})}
    sm = staged_changes.sound_modes_of(data)
    if sm:
        extras[_EXTRA_SOUND_MODES] = sm
    vv = _variant_map(data.get(_EXTRA_VARIANTS))
    if vv:
        extras[_EXTRA_VARIANTS] = vv
    at = data.get(_EXTRA_ATTRACT)
    if isinstance(at, dict) and (at.get("items") or at.get("champions") is False or at.get("hidden")):
        extras[_EXTRA_ATTRACT] = json.loads(json.dumps(at))
    svc = data.get(_EXTRA_SERVICE_MENU)
    if isinstance(svc, dict) and any(svc.get(k) for k in ("order", "on", "coop")):
        extras[_EXTRA_SERVICE_MENU] = json.loads(json.dumps(svc))
    return extras


def pack_themes(assets_folder):
    """The project's themes as a pack carries them: ``(record, [(file, member)])``, each theme's own picture a zip
    member under :data:`THEMES_DIR`; ``(None, [])`` for a project with no theme of its own (or not a Stern one)."""
    try:
        from ..plugins.stern import scene_share
        from . import colour_profile as cp
        data = staged_changes.load(assets_folder)
        themes = scene_share.themes_to_save(assets_folder, data, cp.asset_settings(assets_folder), None, {})
    except Exception:                                   # noqa: BLE001 - no themes to carry
        return None, []
    if not themes:
        return None, []
    files, members, pictures = [], {}, {}
    for rel, p in sorted(themes["pictures"].items()):
        out = {}
        for k, e in sorted(p["themes"].items(), key=lambda kv: int(kv[0])):
            got = {x: e[x] for x in ("keep", "color", "profile")}
            if e.get("src"):
                key = os.path.normcase(os.path.abspath(e["src"]))
                if key not in members:
                    members[key] = "%s/%d/%s" % (THEMES_DIR, len(members),
                                                 re.sub(r"[\\/:*?\"<>|]+", "_", e["name"] or "") or "picture")
                    files.append((e["src"], members[key]))
                got.update(file=members[key], name=e["name"])
            out[k] = got
        pictures[rel] = {"themes": out}
    rec = {"names": themes["names"], "pictures": pictures}
    if themes.get("dates"):                             # PAD-2550
        rec["dates"] = themes["dates"]
    return rec, files


def _themes_words(rec):
    n = sum(len(p["themes"]) for p in (rec.get("pictures") or {}).values())
    return "themes (%d: %d theme picture(s) or color(s))" % (len(rec.get("names") or []) - 1, n)


def _unpack_themes(zip_path, assets_folder, rec, log_cb=None):
    """Put a pack's themes into the project (:func:`scene_share.import_themes`); returns the theme pictures and colors
    loaded."""
    from ..plugins.stern import scene_share
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
    themes = scene_share.read_themes({"themes": rec}, {n for n in names if n.startswith(THEMES_DIR + "/")})
    if not themes:
        return 0
    report = {}
    n = scene_share.import_themes(assets_folder, zip_path, themes, report=report)
    if log_cb:
        if n:
            log_cb("Restored from the pack: %d theme picture(s) or color(s)%s%s." % (
                n, " in the theme(s) " + ", ".join(report["added"]) + " (added)" if report["added"] else "",
                "; themes switched on" if report["switched_on"] else "")
                + (" Theme 1 is now called %s, as in the pack." % report["renamed"] if report.get("renamed") else ""),
                "success")
        if report["full"]:
            log_cb("NOT restored: the theme(s) %s - this project has %d themes already, the most there can be."
                   % (", ".join(report["full"]), _max_themes()), "warning")
        if report["missing"]:
            log_cb("NOT restored: theme pictures for %d picture(s) this project does not have (%s)."
                   % (len(report["missing"]), ", ".join(os.path.basename(r) for r in report["missing"][:4])),
                   "warning")
    return n


def extras_words(extras):
    """What a pack's manifest *extras* bring beside its files, for the import question ("" when nothing): its music
    modes, random clips, attract items, themes and Service menu rows (the Service menu rows and themes take the
    project's place)."""
    if not isinstance(extras, dict):
        return ""
    bits = []
    if isinstance(extras.get(_EXTRA_SOUND_MODES), dict) and extras[_EXTRA_SOUND_MODES].get("slots"):
        bits.append(_sound_modes_words(extras[_EXTRA_SOUND_MODES]))
    if isinstance(extras.get(_EXTRA_VARIANTS), dict) and extras[_EXTRA_VARIANTS]:
        bits.append(_variants_words(extras[_EXTRA_VARIANTS]))
    if _attract_asks(extras.get(_EXTRA_ATTRACT)):
        bits.append(_attract_words(extras[_EXTRA_ATTRACT]))
    if isinstance(extras.get(_EXTRA_THEMES), dict) and extras[_EXTRA_THEMES].get("pictures"):
        names = [str(n) for n in extras[_EXTRA_THEMES].get("names") or ()]
        bits.append("the themes %s" % ", ".join(names) if names else "themes")
    if isinstance(extras.get(_EXTRA_SERVICE_MENU), dict) and extras[_EXTRA_SERVICE_MENU]:
        bits.append("its Service menu rows (in place of this project's)")
    if isinstance(extras.get(_EXTRA_APRON), dict):
        bits.append("its apron cards (in place of this project's)")
    if isinstance(extras.get(_EXTRA_TRANSLITE), dict):
        bits.append("its translite (in place of this project's)")
    if len(bits) <= 1:
        return "".join(bits)
    return ", ".join(bits[:-1]) + " and " + bits[-1]


def _max_themes():
    from ..plugins.stern import scene_variants
    return scene_variants.MAX_SETS


def pack_attract(rec):
    """Split an attract items record into what a pack carries: ``(record,
    [(file, member)], [file] gone)``, every file its items name zip members
    under :data:`ATTRACT_DIR` (one per file however many items use it): the
    round's and (PAD-1843) the flipper code set's photos and clips, their
    sounds, and their looks' fonts, background pictures and pictures. An item
    whose own photo or clip is gone is left out; a sound or a look's file that
    is gone is left off its item."""
    from ..plugins.stern.attract_items import map_files
    members, files, gone = {}, [], []

    def member(path):
        if not path or not os.path.isfile(path):
            return None
        key = os.path.normcase(os.path.abspath(path))
        if key not in members:
            members[key] = "%s/%d/%s" % (ATTRACT_DIR, len(members),
                                         os.path.basename(path) or "item")
            files.append((path, members[key]))
        return members[key]

    def items_of(raw):
        out = []
        for it in raw or ():
            if not isinstance(it, dict):
                continue
            got = map_files(it, member)
            if got is None:
                gone.append(it.get("file") or "")
                continue
            out.append(got)
        return out

    if not isinstance(rec, dict):
        return None, files, gone
    out = dict(rec, items=items_of(rec.get("items")))
    if isinstance(rec.get("code"), dict):
        out["code"] = dict(rec["code"], items=items_of(rec["code"].get("items")))
    from ..plugins.stern.attract_items import asks
    return (out if asks(out) else None), files, gone


def _attract_words(rec):
    n = len(rec.get("items") or [])
    h = len(rec.get("hidden") or [])
    words = "%d attract item(s)" % n if n else "the attract settings"
    return words + (" (%d of the game's attract screens taken off)" % h if h else "")


def _attract_asks(raw):
    """PAD-1407: an attract record that asks something (items, champions off, the game's screens taken off)."""
    from ..plugins.stern.attract_items import asks
    return asks(raw)


def _tidy(path):
    """Simon (2026-12-04): "every single image brought in - needs to be checked if it has personal EXIF data and if it
    does, remove it" - another person's picture, clip or sound from a pack is cleaned in the project."""
    from .hidden_data import tidy
    tidy(path)


def _unpack_attract(zip_path, assets_folder, rec, log_cb=None):
    """Write a pack's attract files (photos, clips, sounds and the looks'
    fonts and pictures) into the project's :data:`checksums.ATTRACT_FILES_DIR`
    and return its record pointing at them (an item whose own member is not
    in the pack is left out, a sound or a look's file not in it left off)."""
    from ..plugins.stern.attract_items import asks, map_files
    written = {}
    base = os.path.join(assets_folder, ATTRACT_FILES_DIR)
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())

        def file_of(member):
            parts = member.split("/")
            if (len(parts) != 3 or parts[0] != ATTRACT_DIR or ":" in member
                    or any(q in ("", ".", "..") for q in parts)
                    or member not in names):
                return None
            if member not in written:
                os.makedirs(base, exist_ok=True)
                stem, ext = os.path.splitext(parts[2])
                dest, k = os.path.join(base, parts[2]), 2
                info = zf.getinfo(member)
                while os.path.isfile(dest):
                    if os.path.getsize(dest) == info.file_size:
                        with open(dest, "rb") as f, zf.open(member) as g:
                            if f.read() == g.read():
                                break
                    dest = os.path.join(base, "%s (%d)%s" % (stem, k, ext))
                    k += 1
                else:
                    with zf.open(member) as g, open(dest, "wb") as f:
                        shutil.copyfileobj(g, f)
                    _tidy(dest)                         # no hidden personal data
                written[member] = dest
            return written[member]

        def items_of(raw):
            return [got for got in (map_files(it, file_of) for it in raw or ()) if got is not None]

        out = dict(rec, items=items_of(rec.get("items")))
        if isinstance(rec.get("code"), dict):
            out["code"] = dict(rec["code"], items=items_of(rec["code"].get("items")))
    if not asks(out):
        return None
    if written and log_cb:
        log_cb("The pack's attract files (%d) are in this project's "
               "\"%s\" folder." % (len(written), ATTRACT_FILES_DIR), "info")
    return out


def _variant_map(raw):
    """A sidecar's ``video_variants`` as ``{rel: [file, ...]}``, empty ones left out."""
    out = {}
    for rel, files in (raw.items() if isinstance(raw, dict) else ()):
        if isinstance(rel, str) and isinstance(files, (list, tuple)):
            keep = [f for f in files if isinstance(f, str) and f.strip()]
            if keep:
                out[rel] = keep
    return out


def pack_variants(rec):
    """Split a random clips record (:func:`project_extras`) into what a pack
    carries: ``(record, [(file, member)], [(rel, file)] gone)``, its files zip
    members under :data:`CLIPS_DIR` (one per file however many clips use it)."""
    members, files, gone, slots = {}, [], [], {}
    for rel, paths in sorted(_variant_map(rec).items()):
        keep = []
        for path in paths:
            if not os.path.isfile(path):
                gone.append((rel, path))
                continue
            key = os.path.normcase(os.path.abspath(path))
            if key not in members:
                members[key] = "%s/%d/%s" % (CLIPS_DIR, len(members),
                                             os.path.basename(path) or "clip")
                files.append((path, members[key]))
            keep.append(members[key])
        if keep:
            slots[rel] = keep
    return (slots or None), files, gone


def _variants_words(rec):
    files = {f for v in rec.values() for f in v}
    return "random clips (%d file(s) on %d clip(s))" % (len(files), len(rec))


def pack_sound_modes(rec):
    """Split a music modes record (:func:`project_extras`) into what a pack
    carries: ``(record, [(file, member)], [(rel, mode, file)] gone)``.  The
    record's files become zip members under :data:`MODES_DIR` (one per file,
    however many modes use it); a file no longer on disk is left out of it and
    listed as gone."""
    if not isinstance(rec, dict):
        return None, [], []
    members, files, gone = {}, [], []
    slots = {}
    for rel, by_mode in sorted((rec.get("slots") or {}).items()):
        keep = {}
        for m, path in sorted(by_mode.items()):
            if not os.path.isfile(path):
                gone.append((rel, m, path))
                continue
            key = os.path.normcase(os.path.abspath(path))
            if key not in members:
                members[key] = "%s/%d/%s" % (MODES_DIR, len(members),
                                             os.path.basename(path) or "sound")
                files.append((path, members[key]))
            keep[m] = members[key]
        if keep:
            slots[rel] = keep
    levels = {rel: {m: db for m, db in v.items() if m in slots.get(rel, {})}
              for rel, v in (rec.get("levels") or {}).items()}
    out = {"names": list(rec.get("names") or []), "slots": slots,
           "levels": {rel: v for rel, v in levels.items() if v}}
    eqs = {rel: {m: dict(eq) for m, eq in v.items() if m in slots.get(rel, {})}   # PAD-1774
           for rel, v in (rec.get("eqs") or {}).items()}
    eqs = {rel: v for rel, v in eqs.items() if v}
    if eqs:
        out["eqs"] = eqs
    rnd = [rel for rel in rec.get("random") or () if rel in slots]
    if rnd:
        out["random"] = rnd                 # PAD-638: slots whose files in turn play at random
    mrnd = {rel: list(ms) for rel, ms in (rec.get("mode_random") or {}).items()
            if rel in slots and ms}
    if mrnd:
        out["mode_random"] = mrnd           # PAD-638: a music mode's own files, at random
    if not slots and not any(out["names"]):
        return None, [], gone
    return out, files, gone


def _sound_modes_words(rec):
    files = {f for v in (rec.get("slots") or {}).values() for f in v.values()}
    return "music modes (%d file(s) on %d sound(s))" % (
        len(files), len(rec.get("slots") or {}))


def _stock_modes_words():
    """How a pack names the game's-own-modes record's changes: plainly with the preview
    switch on, and in neutral words without a code (a copy without one names no preview
    feature; only a tester's project or pack has the record at all)."""
    try:
        from . import preview
        if preview.enabled("modes"):
            return "change(s) to the game's own modes"
    except Exception:                                   # noqa: BLE001
        pass
    return "preview change(s)"


def _merge_stock_modes(data, rec, log_cb=None):
    """Merge a pack's game's-own-modes record *rec* into *data* (a project's staged changes).

    Same build (or none here yet): the pack's values win row by row, the rows ever changed
    are joined.  A record staged here for ANOTHER build that still has values is kept, and
    the pack's is not imported (its row keys would be written against the wrong program);
    the log says so.  Returns how many values were imported."""
    if not isinstance(rec, dict) or not rec.get("build"):
        return 0
    vals = {str(k): v for k, v in (rec.get("values") or {}).items()}
    touched = {str(k) for k in (rec.get("touched") or [])}
    here = data.get(_EXTRA_STOCK_MODES)
    if isinstance(here, dict) and here.get("build") and here.get("build") != rec["build"]:
        if here.get("values"):
            if log_cb:
                log_cb("The pack's %d %s were made for %s, and "
                       "this project already has changes staged for %s; they were not "
                       "imported." % (len(vals), _stock_modes_words(), rec["build"],
                                      here["build"]), "warning")
            return 0
        here = None
    if not isinstance(here, dict):
        here = {}
    merged = dict(here.get("values") or {})
    merged.update(vals)
    out = {"build": str(rec["build"]), "values": merged}
    touched |= {str(k) for k in (here.get("touched") or [])} | set(vals)
    if touched:
        out["touched"] = sorted(touched)
    data[_EXTRA_STOCK_MODES] = out
    return len(vals)


def card_replacements(assets_folder):
    """The Partitions-tab replaces recorded against *assets_folder*'s own card
    image, as ``[{partition, path, source, when}]`` (newest edit per path).

    A pack cannot APPLY these: the Partitions tab writes straight into the card
    image, which is not part of the project folder the pack is a diff of, and
    doing it costs a resize inside the card's ext4 partition (WSL2, no undo)
    against a multi-gigabyte file the import was never pointed at.  It can
    carry them, though — the journal records the file each swap came from — so
    the recipient gets the bytes instead of only the news that a swap is
    missing (a tester lost the same ``SternLogo.png`` three times).  See
    :func:`pack_card_files`; entries whose source file is gone are still listed
    in the manifest so Import can at least name them.
    """
    from . import card_edits
    rec = read_extract_source(assets_folder) or {}
    image = rec.get("input_path") or ""
    if not image:
        return []
    out = []
    for path, e in sorted(card_edits.replaced(image).items()):
        out.append({"partition": e.get("partition"),
                    "path": path,
                    "source": e.get("source") or "",
                    "when": e.get("when") or ""})
    return out


def describe_card_files(card_files, limit=4):
    """A human phrase naming *card_files* (from :func:`card_replacements`)."""
    paths = [c.get("path") for c in (card_files or []) if c.get("path")]
    if not paths:
        return ""
    shown = ", ".join(paths[:limit])
    if len(paths) > limit:
        shown += ", and %d more" % (len(paths) - limit)
    return shown


def pack_card_files(card_files):
    """Split :func:`card_replacements` into the entries a pack can carry the
    bytes of and the ones it can only name — ``(carried, named_only)``.

    Carried entries gain a ``member`` naming their place in the zip.  An entry
    is only carried when the file the swap came from is still readable: the
    journal records a path on the exporter's PC, and a swap made months ago
    from a folder since tidied away leaves nothing to pack.
    """
    carried, named_only = [], []
    for i, e in enumerate(card_files or []):
        source = e.get("source") or ""
        if source and os.path.isfile(source):
            out = dict(e)
            out["member"] = "%s/%d/%s" % (
                CARD_DIR, i, os.path.basename(e.get("path") or "") or "file")
            carried.append(out)
        else:
            named_only.append(e)
    return carried, named_only


def _safe_card_relpath(card_path):
    """``/usr/local/spike/SternLogo.png`` -> ``usr/local/spike/SternLogo.png``.

    ``None`` for anything that would escape the folder it is unpacked into —
    the on-card path arrives inside a zip, so it is untrusted input.
    """
    rel = (card_path or "").replace("\\", "/").lstrip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or ":" in p for p in parts):
        return None
    return "/".join(parts)


def export_mod_pack(assets_folder, zip_path, log_cb=None, progress_cb=None):
    """Zip only files that differ from the baseline checksums.

    The diff is against ``.checksums.md5`` from the LAST extract of this
    folder, so a pack carries every change made since that extract — not just
    this session's.  Re-extracting into a folder re-baselines it, which resets
    what counts as "modified" (see the log line this emits).

    Returns ``(count, zip_path)``.
    """
    # read_baseline_any, not read_checksums: the baseline ships in two
    # flavours (md5sum-style for JJP, path\tmd5 for BOF/Stern) and the
    # tab-only parser silently returns {} for the md5sum form — which
    # here read as "no baseline, extract first" on a valid JJP extract.
    baseline = read_baseline_any(assets_folder)
    if not baseline:
        raise FileNotFoundError(
            f"No {CHECKSUMS_FILE} found in {assets_folder}. Extract first.")

    if log_cb:
        log_cb(f"Comparing {len(baseline)} file(s) against the extract "
               f"baseline...", "info")
    changed = []
    skipped_scratch = 0
    n_base = len(baseline)
    # Size+mtime MD5 cache (shared with the Write change scan): unchanged
    # files skip the re-hash, so an export right after a scan is near-instant.
    hcache = hashcache.load(assets_folder)
    for i, (rel, orig_md5) in enumerate(baseline.items()):
        if progress_cb:
            # The compare pass walks EVERY baseline file (that's how changed
            # ones are found, whatever their type) — say so, or an audio-only
            # modder watching video paths scroll by reads it as wasted work.
            progress_cb(i, n_base,
                        "Comparing %d of %d: %s" % (i + 1, n_base, rel))
        abs_path = os.path.join(assets_folder, rel)
        if not os.path.isfile(abs_path):
            continue
        digest = hashcache.md5_for(abs_path, rel, hcache)
        if digest is not None and digest != orig_md5:
            if _is_packable(rel):
                changed.append(rel)
            else:
                skipped_scratch += 1
    hashcache.save(assets_folder, hcache)

    _staged = staged_changes.load(assets_folder)
    if not changed and not staged_changes.sound_modes_of(_staged) \
            and not _variant_map(_staged.get(_EXTRA_VARIANTS)) \
            and not _attract_asks(_staged.get(_EXTRA_ATTRACT)) \
            and not pack_themes(assets_folder)[0] \
            and not apron_cards.exists(assets_folder) \
            and not translite.exists(assets_folder) \
            and not project_extras(assets_folder).get(_EXTRA_SERVICE_MENU):
        # a project of music modes (PAD-494) or random clips (PAD-553) alone
        # changes no file of the extract, and is still something to pack
        raise ValueError("No modified files found. Modify some files first.")

    total_bytes = 0
    for rel in changed:
        try:
            total_bytes += os.path.getsize(os.path.join(assets_folder, rel))
        except OSError:
            pass

    if log_cb:
        log_cb("Packing %d modified file(s), %s of assets..."
               % (len(changed), _human_size(total_bytes)), "info")
        if skipped_scratch:
            log_cb("Skipped %d rebuilt working file(s) (decrypted blobs / raw "
                   "images) — they aren't card assets and would bloat the pack."
                   % skipped_scratch, "info")
        # The pack is a diff against the LAST extract of this folder, so say
        # what that baseline is: re-extracting resets it, which is what makes
        # a pack look like it only holds "this session's" changes.
        log_cb("These are all the changes in this folder since its last "
               "extract (%d baselined file(s) compared), not just this "
               "session's." % n_base, "info")
        # PAD-427: measured against the OFFICIAL card, the extract itself may
        # already differ (it came off someone's build).  Those files are its
        # baseline, so the pack leaves them out; say so, by count.
        words, baked = lineage_mod.off_stock(assets_folder)
        baked = [r for r in baked if r not in set(changed)]
        if baked:
            log_cb("NOT in the pack: %d file(s) the extract itself holds that "
                   "are not the official card's (%s). They were already on the "
                   "card this folder was extracted from, so they are its "
                   "starting point, not changes; a project extracted from the "
                   "official card won't get them from this pack. Use "
                   "\"Transfer Mods to New Version\" to carry a modified "
                   "card's own content." % (len(baked), words), "warning")

    src = read_extract_source(assets_folder) or {}
    extras = project_extras(assets_folder)
    mode_files = []
    if extras.get(_EXTRA_SOUND_MODES):
        rec, mode_files, gone = pack_sound_modes(extras[_EXTRA_SOUND_MODES])
        if rec:
            extras[_EXTRA_SOUND_MODES] = rec
        else:
            extras.pop(_EXTRA_SOUND_MODES)
        if gone and log_cb:
            log_cb("NOT in the pack: %d file(s) for music modes, no longer at the "
                   "path they were picked from (%s). Pick them again on the "
                   "Audio tab before packing to carry them."
                   % (len(gone), ", ".join(
                       "%s for mode %s of %s" % (os.path.basename(f), m,
                                                  os.path.basename(r))
                       for r, m, f in gone[:4])), "warning")
    clip_files = []
    if extras.get(_EXTRA_VARIANTS):
        rec, clip_files, gone = pack_variants(extras[_EXTRA_VARIANTS])
        if rec:
            extras[_EXTRA_VARIANTS] = rec
        else:
            extras.pop(_EXTRA_VARIANTS)
        if gone and log_cb:
            log_cb("NOT in the pack: %d random clip(s), no longer at the path "
                   "they were picked from (%s). Pick them again on the Video "
                   "tab before packing to carry them."
                   % (len(gone), ", ".join(
                       "%s of %s" % (os.path.basename(f), os.path.basename(r))
                       for r, f in gone[:4])), "warning")
    attract_files = []
    if extras.get(_EXTRA_ATTRACT):                   # PAD-782
        rec, attract_files, gone = pack_attract(extras[_EXTRA_ATTRACT])
        if rec:
            extras[_EXTRA_ATTRACT] = rec
        else:
            extras.pop(_EXTRA_ATTRACT)
        if gone and log_cb:
            log_cb("NOT in the pack: %d attract item(s) whose file is no longer "
                   "at the path it was picked from (%s). Add them again on the "
                   "Attract page before packing to carry them."
                   % (len(gone), ", ".join(os.path.basename(f) for f in gone[:4])),
                   "warning")
    theme_rec, theme_files = pack_themes(assets_folder)
    if theme_rec:
        extras[_EXTRA_THEMES] = theme_rec
    apron_rec, apron_files = apron_cards.pack(assets_folder)
    if apron_rec:
        extras[_EXTRA_APRON] = apron_rec
    translite_rec, translite_files = translite.pack(assets_folder)
    if translite_rec:
        extras[_EXTRA_TRANSLITE] = translite_rec
    carried_card, named_card = pack_card_files(
        card_replacements(assets_folder))
    manifest = {
        "format": 2,
        "source_name": src.get("input_name") or "",
        "version_hint": version_hint_from_name(src.get("input_name")) or "",
        "file_count": len(changed),
        "total_bytes": total_bytes,
        "files": sorted(changed),
        "extras": extras,
        "card_files": carried_card + named_card,
    }
    # The project's revision history travels with its mods (PAD-427): which
    # official card it is of, what it was extracted from, every revision.
    lin = lineage_mod.read_lineage(assets_folder)
    if lin:
        manifest["lineage"] = lin

    if log_cb:
        n_set = len(extras.get("settings") or {})
        n_hs = len(extras.get("high_scores") or {})
        n_tags = len(extras.get("image_group_tags") or {})
        rode = []
        if n_set:
            rode.append("%d default setting(s)" % n_set)
        if n_hs:
            rode.append("%d high-score default(s)" % n_hs)
        if n_tags:
            rode.append("%d image/scene name(s)" % n_tags)
        n_sm = len((extras.get(_EXTRA_STOCK_MODES) or {}).get("values") or {})
        if n_sm:
            rode.append("%d %s" % (n_sm, _stock_modes_words()))
        if extras.get(_EXTRA_SOUND_MODES):
            rode.append(_sound_modes_words(extras[_EXTRA_SOUND_MODES]))
        if extras.get(_EXTRA_VARIANTS):
            rode.append(_variants_words(extras[_EXTRA_VARIANTS]))
        if extras.get(_EXTRA_ATTRACT):
            rode.append(_attract_words(extras[_EXTRA_ATTRACT]))
        if extras.get(_EXTRA_THEMES):
            rode.append(_themes_words(extras[_EXTRA_THEMES]))
        if extras.get(_EXTRA_SERVICE_MENU):
            rode.append("the Service menu rows")
        if extras.get(_EXTRA_APRON):
            rode.append("the apron cards")
        if extras.get(_EXTRA_TRANSLITE):
            rode.append("the translite")
        if rode:
            log_cb("Also packing " + ", ".join(rode)
                   + " — they are project settings, not files.", "info")
        if carried_card:
            # These ride as bytes but can never be APPLIED by an import: say
            # both halves here, at pack time, rather than let the recipient
            # discover a stock logo on a finished build.
            log_cb("Also packing %d file(s) you replaced on the card image "
                   "itself with the Partitions tab (%s). An import cannot "
                   "write those into a card for you, but it will put your "
                   "copies where the Partitions tab can reach them."
                   % (len(carried_card), describe_card_files(carried_card)),
                   "info")
        if named_card:
            # Honest limit: the journal knows the swap happened but the file it
            # came from is no longer where it was picked from.
            log_cb("NOT in the pack: %d file(s) you replaced on the card image "
                   "(%s) — the file each came from is no longer at the path it "
                   "was picked from, so only the name travels. Redo those on "
                   "the Partitions tab of whatever card you import this into."
                   % (len(named_card), describe_card_files(named_card)),
                   "warning")

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2))
        for i, rel in enumerate(changed):
            zf.write(os.path.join(assets_folder, rel), rel)
            if progress_cb:
                progress_cb(i + 1, len(changed),
                            "Archiving %d of %d: %s" % (i + 1, len(changed),
                                                        rel))
        for e in carried_card:
            try:
                zf.write(e["source"], e["member"])
            except OSError as err:     # vanished between the stat and here
                if log_cb:
                    log_cb("Could not pack the card file %s — %s."
                           % (e.get("path"), err), "warning")
        for path, member in mode_files:
            try:
                zf.write(path, member)
            except OSError as err:
                if log_cb:
                    log_cb("Could not pack %s (a file for a music mode) — %s."
                           % (path, err), "warning")
        for path, member in clip_files:
            try:
                # clips are packed already: stored, not squeezed again
                zf.write(path, member, compress_type=zipfile.ZIP_STORED)
            except OSError as err:
                if log_cb:
                    log_cb("Could not pack %s (a random clip) — %s."
                           % (path, err), "warning")
        for path, member in attract_files:
            try:
                zf.write(path, member, compress_type=zipfile.ZIP_STORED)
            except OSError as err:
                if log_cb:
                    log_cb("Could not pack %s (an attract item) — %s."
                           % (path, err), "warning")
        for path, member in theme_files:
            try:
                zf.write(path, member)
            except OSError as err:
                if log_cb:
                    log_cb("Could not pack %s (a theme's picture) — %s."
                           % (path, err), "warning")
        for path, member in apron_files:
            try:
                zf.write(path, member, compress_type=zipfile.ZIP_STORED)
            except OSError as err:
                if log_cb:
                    log_cb("Could not pack %s (an apron card's background) — %s."
                           % (path, err), "warning")
        for path, member in translite_files:
            try:
                zf.write(path, member, compress_type=zipfile.ZIP_STORED)
            except OSError as err:
                if log_cb:
                    log_cb("Could not pack %s (the translite's picture or logo) — %s."
                           % (path, err), "warning")

    return len(changed), zip_path


#: PAD-1050: the manifest and kind of a file of modes the Modes tab's Save to a file...
#: writes (plugins/stern/mode_project's SHARE_MANIFEST / SHARE_KIND). Not a mod pack: none
#: of its files are an extract's, so judged as one it "belongs to another card".
MODES_FILE_MANIFEST = "pad_modes.json"
MODES_FILE_KIND = "pad-modes"


def _modes_about(head, read):
    """``{"names", "made_for"}`` of a :data:`MODES_FILE_MANIFEST` ``head``; ``read(rel)``
    gives a file of it as bytes (raises KeyError / OSError when it has none)."""
    names = []
    for slug in head.get("modes") or ():
        if not isinstance(slug, str):
            continue
        name = ""
        # PAD-1670: a video mode not built yet has only its video_mode.json, whose "title" names it
        for leaf, key in (("mode.json", "name"), ("assets.json", "name"), ("video_mode.json", "title")):
            try:
                name = json.loads(read("modes/%s/%s" % (slug, leaf)).decode("utf-8")).get(key)
            except (KeyError, OSError, ValueError, AttributeError):
                name = ""
            if isinstance(name, str) and name.strip():
                break
        names.append(name.strip() if isinstance(name, str) and name.strip() else slug)
    made_for = head.get("from") if isinstance(head.get("from"), dict) else {}
    return {"names": names, "made_for": str(made_for.get("label") or "")}


def modes_file_about(path):
    """PAD-1050: is ``path`` a file of modes (a zip the Modes tab saved, or the folder one
    was unzipped into) rather than a mod pack or an extract? ``{"names": [each mode's name],
    "made_for": "Godzilla Premium/LE 1.16" or "", "folder": the folder holding its manifest,
    or "" for a zip}`` when it is, else None."""
    if not path:
        return None
    if os.path.isdir(path):
        tops = [path]
        try:                         # unzipped into a folder of its own name, one level down
            subs = [os.path.join(path, n) for n in os.listdir(path)
                    if os.path.isdir(os.path.join(path, n))]
        except OSError:
            subs = []
        if len(subs) == 1:
            tops.append(subs[0])
        for top in tops:
            try:
                with open(os.path.join(top, MODES_FILE_MANIFEST), encoding="utf-8") as f:
                    head = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(head, dict) and head.get("kind") == MODES_FILE_KIND:
                def read(rel, top=top):
                    with open(os.path.join(top, *rel.split("/")), "rb") as f:
                        return f.read()
                return dict(_modes_about(head, read), folder=top)
        return None
    try:
        with zipfile.ZipFile(path) as zf:
            head = json.loads(zf.read(MODES_FILE_MANIFEST).decode("utf-8"))
            if not isinstance(head, dict) or head.get("kind") != MODES_FILE_KIND:
                return None
            return dict(_modes_about(head, zf.read), folder="")
    except (OSError, zipfile.BadZipFile, KeyError, ValueError, UnicodeDecodeError):
        return None


def modes_file_words(about):
    """PAD-1050: one sentence naming what :func:`modes_file_about` found."""
    names = about.get("names") or []
    shown = ", ".join(names[:6]) + (" and %d more" % (len(names) - 6) if len(names) > 6 else "")
    return "It holds %d mode%s%s%s." % (
        len(names), "" if len(names) == 1 else "s", ": %s" % shown if shown else "",
        " (made for %s)" % about["made_for"] if about.get("made_for") else "")


def zip_modes_folder(folder, zip_path):
    """PAD-1050: put a file of modes back in a zip from the folder it was unzipped into
    (``modes_file_about(...)["folder"]``), so the Modes tab can load it."""
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(os.path.join(folder, MODES_FILE_MANIFEST), MODES_FILE_MANIFEST)
        top = os.path.join(folder, "modes")
        for root, _dirs, names in os.walk(top):
            for name in sorted(names):
                p = os.path.join(root, name)
                zf.write(p, os.path.relpath(p, folder).replace(os.sep, "/"))
    return zip_path


def inspect_mod_pack(zip_path, assets_folder, transfer=True):
    """What importing *zip_path* into *assets_folder* would actually do.

    *transfer* says whether this maker has "Transfer Mods to New Version"
    (Stern Spike 2).  Without it (JJP and the rest, PAD-1917) the warnings
    say what the import does instead of sending the user to a panel their
    Mod Pack tab doesn't have.

    Returns a dict:

    ``names``       every asset member of the pack (manifest excluded)
    ``manifest``    the pack's manifest dict, or ``None`` for an old pack
    ``applicable``  members this extract HAS — the ones a build can use
    ``foreign``     members this extract doesn't have at all
    ``leftovers``   foreign members already sitting in the folder, i.e. what a
                    previous import of this pack dropped there
    ``pack_card`` / ``here_card``   the two source card names, when known
    ``judged``      False when the folder has no baseline to judge against
                    (an old or hand-made folder — then everything is
                    "applicable", exactly as before)

    A pack only ever holds files that were in ITS extract's baseline, so a
    member missing from THIS extract's baseline is not a file this card has:
    writing it creates a stray the Replace tabs list as a slot and no build can
    ever use.  A tester imported his LE pack into a Pro extract and got 201
    phantom audio "slots" (750 where the card has 549), each previewing his own
    mod as the card's original, while only 23 of the 232 files landed on
    anything real (batch 31).
    """
    with zipfile.ZipFile(zip_path, "r") as zf:
        # Directory entries (some zip writers add them) are not files and must
        # not land in the skipped count as if they were.  Neither are the
        # card-image files under CARD_DIR: they belong to the .raw, not to any
        # extract, so the baseline has nothing to say about them and judging
        # them would report every one as a file "this card doesn't have".
        names = [n for n in zf.namelist()
                 if n != MANIFEST_NAME and not n.endswith(("/", "\\"))
                 and not _local_project_state(n)
                 and not n.startswith((CARD_DIR + "/", MODES_DIR + "/",
                                       CLIPS_DIR + "/", ATTRACT_DIR + "/",
                                       THEMES_DIR + "/", apron_cards.PACK_DIR + "/",
                                       translite.PACK_DIR + "/"))]
        try:
            manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
        except (KeyError, ValueError, UnicodeDecodeError):
            manifest = None
    if not isinstance(manifest, dict):
        manifest = None

    baseline = read_baseline_any(assets_folder)
    judged = bool(baseline)
    applicable, foreign, leftovers = [], [], []
    for name in names:
        rel = name.replace("\\", "/")
        if not judged or rel in baseline:
            applicable.append(name)
            continue
        foreign.append(name)
        if os.path.isfile(os.path.join(assets_folder, *rel.split("/"))):
            leftovers.append(name)

    pack_card = (manifest or {}).get("source_name") or ""
    here_card = (read_extract_source(assets_folder) or {}).get("input_name") or ""
    pack_lin = (manifest or {}).get("lineage")
    return {
        "pack_lineage": pack_lin if isinstance(pack_lin, dict) else None,
        "here_lineage": lineage_mod.read_lineage(assets_folder),
        "names": names,
        "manifest": manifest,
        "applicable": applicable,
        "foreign": foreign,
        "leftovers": leftovers,
        "pack_card": pack_card,
        "here_card": here_card,
        "judged": judged,
        "transfer": bool(transfer),
    }


def mismatch_lines(plan):
    """``[(level, text)]`` describing what's off between the pack and the
    folder in *plan* — shared by the import log and the confirmation box so
    both say the same thing."""
    out = []
    transfer = plan.get("transfer", True)
    pack_card, here_card = plan.get("pack_card"), plan.get("here_card")
    hint = (plan.get("manifest") or {}).get("version_hint") or ""
    here_hint = version_hint_from_name(here_card)
    made_from = hint or pack_card
    same = _same_card(plan.get("pack_lineage"), plan.get("here_lineage"))
    if same is not None:
        # Both carry their history (PAD-427): the cards are compared by what
        # they hold, not by file names that differ from one computer to the
        # next.
        pl = plan["pack_lineage"]
        last = lineage_mod.latest(pl)
        out.append(("info", "This pack was made from %s%s." % (
            lineage_mod.base_words(pl),
            " (its project's rev %d)" % last["rev"] if last else "")))
        if not same and not transfer:
            out.append(("warning",
                        "This pack was made from %s, and this extract is %s. "
                        "Each file goes back to the same place it had in the "
                        "pack, so any file this version moved or dropped is "
                        "skipped."
                        % (lineage_mod.base_words(pl),
                           lineage_mod.base_words(plan["here_lineage"]))))
        elif not same:
            out.append(("warning",
                        "This pack was made from %s, and this extract is %s. "
                        "Use \"Transfer Mods to New Version\" on the Mod Pack "
                        "tab to carry mods between two different cards."
                        % (lineage_mod.base_words(pl),
                           lineage_mod.base_words(plan["here_lineage"]))))
    elif made_from:
        out.append(("info", "This pack was made from %s." % made_from))
    if (same is None and here_hint and hint and here_hint != hint
            and not transfer):
        out.append(("warning",
                    "This extract is %s, and the pack was made on %s. Each "
                    "file goes back to the same place it had in the pack, so "
                    "any file this version moved or dropped is skipped."
                    % (here_hint, hint)))
    elif same is None and here_hint and hint and here_hint != hint:
        out.append(("warning",
                    "This extract is %s — the pack was built against %s. "
                    "Importing across versions can produce a card that won't "
                    "boot; use \"Transfer Mods to New Version\" instead."
                    % (here_hint, hint)))
    elif (same is None and pack_card and here_card and not transfer
            and pack_card.strip().lower() != here_card.strip().lower()):
        out.append(("warning",
                    "This pack was made from %s, and this extract is %s. Each "
                    "file goes back to the same place it had in the pack, so "
                    "only the files this extract also has are imported."
                    % (pack_card, here_card)))
    elif (same is None and pack_card and here_card
            and pack_card.strip().lower() != here_card.strip().lower()):
        # Same firmware version, different card: an LE pack on a Pro extract.
        # The version check can't see this, and it is the one that silently
        # scatters files (batch 31).
        out.append(("warning",
                    "This pack was built from a different card: %s, and this "
                    "extract is %s. The two cards keep their sounds and art in "
                    "different places, so most of the pack does not fit here — "
                    "use \"Transfer Mods to New Version\" on the Mod Pack tab, "
                    "which matches your mods by what they are instead of by "
                    "where they sat." % (pack_card, here_card)))
    n_foreign = len(plan.get("foreign") or ())
    if n_foreign:
        out.append(("warning",
                    "%d of the pack's %d file(s) are not part of this extract "
                    "and will be skipped — nothing on this card matches them, "
                    "so a build could never use them."
                    % (n_foreign, len(plan.get("names") or ()))))
    if plan.get("leftovers"):
        out.append(("warning",
                    "%d of those are already in this folder from an earlier "
                    "import; they are listed as slots that can never build, so "
                    "they will be removed." % len(plan["leftovers"])))
    if not plan.get("judged"):
        out.append(("info",
                    "This folder has no extract baseline (%s), so every file "
                    "in the pack is being written without that check."
                    % CHECKSUMS_FILE))
    return out


def _note_imported(assets_folder, pack_lin, zip_path):
    """Remember in this project's history which project's revision a pack
    brought in (PAD-427).  This project's own baseline is unchanged: it is
    still its own extract."""
    if not pack_lin:
        return
    lin = lineage_mod.read_lineage(assets_folder)
    if lin is None:
        return
    last = lineage_mod.latest(pack_lin)
    lin.setdefault("imported", []).append({
        "id": pack_lin.get("id") or "",
        "from": lineage_mod.base_words(pack_lin),
        "rev": last["rev"] if last else None,
        "print": last["print"] if last else "",
        "pack": os.path.basename(zip_path),
        "at": __import__("time").strftime("%Y-%m-%d %H:%M")})
    lineage_mod.write_lineage(assets_folder, lin)


def _same_card(pack_lin, here_lin):
    """Were the pack's project and this one extracted from the same card,
    by fingerprint?  ``None`` when either lacks the record to say."""
    ps = (pack_lin or {}).get("source") or {}
    hs = (here_lin or {}).get("source") or {}
    if not ps.get("print") or not hs.get("print"):
        return None
    return ps["print"] == hs["print"]


def skipped_rows(plan):
    """``[(name, why)]`` for every file *plan* will skip — the detail behind
    the "N of the pack's M file(s) are not part of this extract" count.

    A tester was told 8 of 232 files would be skipped and had nothing to go
    on: "I would be interested in know what those files were... I later
    figured it out but had to go hunting for it" (batch 37).  Sorted by name
    so the same pack always reads the same way.

    *why* separates the two cases that need different action: a file an
    earlier import already dropped into the folder is about to be taken back
    out, while the rest are simply left in the zip.
    """
    leftovers = set(plan.get("leftovers") or ())
    rows = []
    for name in sorted(plan.get("foreign") or (), key=str.lower):
        rows.append((name.replace("\\", "/"),
                     "already here from an earlier import — will be removed"
                     if name in leftovers else
                     "no slot on this card has that name"))
    return rows


def apply_extras(assets_folder, extras, log_cb=None):
    """Merge a pack's non-file edits (:func:`project_extras`) into
    *assets_folder*'s staged-changes sidecar.  Returns ``{key: count}``.

    Merged, not replaced: a value the pack carries wins for that one setting /
    slot / scene, and anything already staged in this folder that the pack says
    nothing about is left alone.
    """
    from . import staged_changes
    if not isinstance(extras, dict) or not extras:
        return {}
    data = staged_changes.load(assets_folder)
    applied = {}
    for key in _EXTRA_MAPS:
        vals = extras.get(key)
        if not isinstance(vals, dict) or not vals:
            continue
        merged = dict(data.get(key) or {})
        merged.update(vals)
        data[key] = merged
        applied[key] = len(vals)
    for key in _EXTRA_SCALARS:
        val = extras.get(key)
        if isinstance(val, str) and val.strip():
            data[key] = val
            applied[key] = 1
    if isinstance(extras.get(_EXTRA_STOCK_MODES), dict):
        before = json.dumps(data.get(_EXTRA_STOCK_MODES), sort_keys=True)
        n_sm = _merge_stock_modes(data, extras[_EXTRA_STOCK_MODES], log_cb=log_cb)
        if n_sm or json.dumps(data.get(_EXTRA_STOCK_MODES), sort_keys=True) != before:
            applied[_EXTRA_STOCK_MODES] = n_sm
    if isinstance(extras.get(_EXTRA_SOUND_MODES), dict):
        n = staged_changes.merge_sound_modes(data, extras[_EXTRA_SOUND_MODES])
        if n:
            applied[_EXTRA_SOUND_MODES] = n
    vv = _variant_map(extras.get(_EXTRA_VARIANTS))
    if vv:
        # a clip the pack gives random clips gets the pack's; the others keep theirs
        merged = _variant_map(data.get(_EXTRA_VARIANTS))
        merged.update(vv)
        data[_EXTRA_VARIANTS] = merged
        applied[_EXTRA_VARIANTS] = len(vv)
    at = extras.get(_EXTRA_ATTRACT)
    if _attract_asks(at):          # items, the champions off, or (PAD-1407) the game's screens taken off
        # PAD-782: the pack's attract items take the project's place (one attract mode)
        data[_EXTRA_ATTRACT] = at
        applied[_EXTRA_ATTRACT] = len(at.get("items") or []) or 1
    svc = extras.get(_EXTRA_SERVICE_MENU)
    if isinstance(svc, dict) and any(svc.get(k) for k in ("order", "on", "coop")):
        # Simon (2026-11-20): the pack's Service menu rows take the project's place
        data[_EXTRA_SERVICE_MENU] = svc
        applied[_EXTRA_SERVICE_MENU] = 1
    if not applied:
        return {}
    staged_changes.save(assets_folder, data)
    # Scene / image-group names also go into the per-card library, so the very
    # next re-extract of THIS card still has them — the export, re-extract,
    # import loop is exactly how a tester moves a project onto a new firmware.
    tags = extras.get("image_group_tags")
    if isinstance(tags, dict) and tags:
        try:
            from . import tag_library
            tag_library.remember(assets_folder, tags, tags.keys())
        except Exception:
            pass
    if log_cb:
        words = {"settings": "%d default setting(s)",
                 "setting_ranges": "%d setting range(s)",
                 "high_scores": "%d high-score default(s)",
                 "image_group_tags": "%d image/scene name(s)",
                 "replacement_names": "the name(s) of %d replacement file(s)",
                 "menu_expose_through": "the Adjustments-menu reveal",
                 "coin_door": "the coin door",
                 "final_wizard": "the final wizard choice",
                 "topper": "the topper unlock",
                 _EXTRA_STOCK_MODES: "%d " + _stock_modes_words(),
                 _EXTRA_SOUND_MODES: "music mode files for %d sound(s)",
                 _EXTRA_VARIANTS: "random clips for %d clip(s)",
                 _EXTRA_ATTRACT: "%d attract item(s)",
                 _EXTRA_SERVICE_MENU: "the Service menu rows"}
        parts = []
        for key, n in applied.items():
            if key == _EXTRA_STOCK_MODES and not n:
                continue                  # the record only (nothing staged in it)
            w = words.get(key, "%d " + key)
            parts.append(w % n if "%d" in w else w)
        if parts:
            log_cb("Restored from the pack: " + ", ".join(parts)
                   + " — staged for the next Build.", "success")
    return applied


def import_mod_pack(zip_path, assets_folder, log_cb=None, progress_cb=None,
                    remove_leftovers=True, plan=None):
    """Extract a mod-pack zip into *assets_folder*.

    Only members this extract actually has are written (see
    :func:`inspect_mod_pack`); the rest are skipped, and the ones a previous
    import already dropped in the folder are removed unless *remove_leftovers*
    is False.  The pack's staged settings / scene names are merged in as well.

    Returns ``{"applied": [...], "skipped": [...], "removed": [...],
    "extras": {...}, "card_files": [...], "plan": plan}`` — *applied* is the
    list callers count and summarize by kind.
    """
    plan = plan or inspect_mod_pack(zip_path, assets_folder)
    manifest = plan.get("manifest") or {}
    applicable = [name for name in plan["applicable"] if not _local_project_state(name)]
    modes_only = (not plan["names"]
                  and any(isinstance((manifest.get("extras") or {}).get(k), dict)
                          for k in (_EXTRA_SOUND_MODES, _EXTRA_VARIANTS, _EXTRA_ATTRACT,
                                    _EXTRA_THEMES, _EXTRA_SERVICE_MENU, _EXTRA_APRON, _EXTRA_TRANSLITE)))
    if log_cb:
        for level, text in mismatch_lines(plan):
            log_cb(text, level)
        # Name every skipped file, not just count them — the count alone sent
        # a tester hunting through the folder to work out which ones they
        # were (batch 37: "Also maybe log each skip as well?").
        for name, why in skipped_rows(plan):
            log_cb("  skipped %s — %s" % (name, why), "warning")
        log_cb("Importing %d file(s)..." % len(applicable), "info")
    if not applicable and not modes_only:
        about = modes_file_about(zip_path)
        if about is not None:                                   # PAD-1050
            raise ValueError(
                "This zip is a file of modes, not a mod pack. %s Load it on the "
                "Modes tab with Load from a file..." % modes_file_words(about))
        raise ValueError(
            "None of this pack's %d file(s) belong to this extract, so there "
            "is nothing to import.\n\nThe pack was built from %s and this "
            "folder was extracted from %s. Use \"Transfer Mods to New "
            "Version\" on the Mod Pack tab to carry mods between two different "
            "cards."
            % (len(plan["names"]), plan.get("pack_card") or "another card",
               plan.get("here_card") or "a different card"))

    with zipfile.ZipFile(zip_path, "r") as zf:
        # Snapshot each pristine original into .orig/ before it's overwritten
        # (same backup staging takes), so an imported change previews its true
        # original and "Revert" can undo it without a re-extract.  snapshot()
        # verifies against the baseline md5, so a file that already diverged
        # is left un-snapshotted rather than captured wrong.
        baseline = read_baseline_any(assets_folder)
        for i, name in enumerate(applicable):
            rel = name.replace("\\", "/")
            md5 = baseline.get(rel)
            if md5 is not None:
                staged_originals.snapshot(assets_folder, rel, md5)
            zf.extract(name, assets_folder)
            _tidy(os.path.join(assets_folder, *rel.split("/")))    # no hidden personal data
            if progress_cb:
                progress_cb(i + 1, len(applicable), name)

    removed = []
    if remove_leftovers:
        for name in plan["leftovers"]:
            if _local_project_state(name):
                continue
            rel = name.replace("\\", "/")
            path = os.path.join(assets_folder, *rel.split("/"))
            try:
                os.remove(path)
                removed.append(name)
            except OSError:
                pass
        _prune_empty(assets_folder, removed)
        if removed and log_cb:
            log_cb("Removed %d file(s) an earlier import of this pack left "
                   "here that this card has no slot for." % len(removed),
                   "info")

    extras_in = dict(manifest.get("extras") or {})
    if isinstance(extras_in.get(_EXTRA_SOUND_MODES), dict):
        rec = _unpack_sound_modes(zip_path, assets_folder,
                                  extras_in[_EXTRA_SOUND_MODES], log_cb=log_cb)
        if rec:
            extras_in[_EXTRA_SOUND_MODES] = rec
        else:
            extras_in.pop(_EXTRA_SOUND_MODES)
    if isinstance(extras_in.get(_EXTRA_VARIANTS), dict):
        rec = _unpack_variants(zip_path, assets_folder,
                               extras_in[_EXTRA_VARIANTS], log_cb=log_cb)
        if rec:
            extras_in[_EXTRA_VARIANTS] = rec
        else:
            extras_in.pop(_EXTRA_VARIANTS)
    if isinstance(extras_in.get(_EXTRA_ATTRACT), dict):
        rec = _unpack_attract(zip_path, assets_folder,
                              extras_in[_EXTRA_ATTRACT], log_cb=log_cb)
        if rec:
            extras_in[_EXTRA_ATTRACT] = rec
        else:
            extras_in.pop(_EXTRA_ATTRACT)
    theme_rec = extras_in.pop(_EXTRA_THEMES, None)
    apron_rec = extras_in.pop(_EXTRA_APRON, None)
    translite_rec = extras_in.pop(_EXTRA_TRANSLITE, None)
    extras = apply_extras(assets_folder, extras_in, log_cb=log_cb)
    if isinstance(theme_rec, dict):
        try:
            n_themes = _unpack_themes(zip_path, assets_folder, theme_rec, log_cb=log_cb)
        except Exception as err:                    # noqa: BLE001 - the rest of the pack is in
            n_themes = 0
            if log_cb:
                log_cb("The pack's themes could not be restored — %s." % err, "warning")
        if n_themes:
            extras[_EXTRA_THEMES] = n_themes
    if isinstance(apron_rec, dict):
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                bad = apron_cards.unpack(zf, apron_rec, assets_folder)
            extras[_EXTRA_APRON] = 1
            if log_cb:
                log_cb("Restored from the pack: the apron cards, in place of this project's.", "success")
                if bad:
                    log_cb("NOT restored: the picture behind the apron cards, which could not be read.", "warning")
        except (OSError, ValueError, zipfile.BadZipFile) as err:
            if log_cb:
                log_cb("The pack's apron cards could not be restored — %s." % err, "warning")
    if isinstance(translite_rec, dict):
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                bad = translite.unpack(zf, translite_rec, assets_folder)
            extras[_EXTRA_TRANSLITE] = 1
            if log_cb:
                log_cb("Restored from the pack: the translite, in place of this project's.", "success")
                if bad:
                    log_cb("NOT restored: %d of the translite's pictures, which could not be read." % bad, "warning")
        except (OSError, ValueError, zipfile.BadZipFile) as err:
            if log_cb:
                log_cb("The pack's translite could not be restored — %s." % err, "warning")
    _note_imported(assets_folder, plan.get("pack_lineage"), zip_path)
    card_files = manifest.get("card_files") or []
    card_saved = _unpack_card_files(zip_path, assets_folder, card_files,
                                    log_cb=log_cb)
    named_only = [c for c in card_files
                  if c.get("path") not in {p for p, _ in card_saved}]
    if named_only and log_cb:
        log_cb("This pack's card also had %d file(s) replaced on the card "
               "image itself with the Partitions tab (%s), and the pack does "
               "not hold those — redo them on the Partitions tab against this "
               "card." % (len(named_only), describe_card_files(named_only)),
               "warning")
    return {"applied": applicable, "skipped": plan["foreign"],
            "removed": removed, "extras": extras, "card_files": card_files,
            "card_saved": card_saved, "plan": plan}


def _unpack_card_files(zip_path, assets_folder, card_files, log_cb=None):
    """Write the pack's carried card-image files into
    :data:`IMPORTED_CARD_DIR`.  Returns ``[(on-card path, local path)]``.

    Deliberately not applied — see :func:`card_replacements`.  They land under
    their own on-card path so the folder reads as the card's tree, and the log
    says which Partitions-tab path each belongs at.
    """
    wanted = [c for c in (card_files or [])
              if isinstance(c, dict) and c.get("member")]
    if not wanted:
        return []
    out = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for e in wanted:
            rel = _safe_card_relpath(e.get("path"))
            if not rel:
                continue
            dest = os.path.join(assets_folder, IMPORTED_CARD_DIR,
                                *rel.split("/"))
            try:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with zf.open(e["member"]) as src, open(dest, "wb") as dst:
                    dst.write(src.read())
            except (KeyError, OSError) as err:
                if log_cb:
                    log_cb("Could not unpack the card file %s — %s."
                           % (e.get("path"), err), "warning")
                continue
            out.append((e.get("path"), dest))
    if out and log_cb:
        log_cb("The pack also carries %d file(s) replaced on the card image "
               "itself (%s). An import cannot write those into a card, so "
               "your copies are in this project's %s folder under the same "
               "path — right-click that path on the Partitions tab and "
               "Replace it with the copy sitting there."
               % (len(out), describe_card_files(
                   [{"path": p} for p, _ in out]), IMPORTED_CARD_DIR),
               "warning")
    return out


def _prune_empty(assets_folder, removed):
    """Drop folders left empty by removing *removed* (a foreign card's whole
    ``images/<other_game>/`` tree, say) — never *assets_folder* itself."""
    root = os.path.normpath(assets_folder)
    for name in removed:
        cur = os.path.dirname(
            os.path.join(assets_folder, *name.replace("\\", "/").split("/")))
        while os.path.normpath(cur) != root and os.path.isdir(cur):
            try:
                os.rmdir(cur)          # only succeeds while empty
            except OSError:
                break
            cur = os.path.dirname(cur)


def _unpack_variants(zip_path, assets_folder, rec, log_cb=None):
    """Write a pack's random clips into the project's
    :data:`checksums.RANDOM_CLIP_FILES_DIR` and return its record pointing at
    them (``None`` when nothing could be unpacked).  A file of the same name
    already there with other bytes is kept, and this one gets a free name."""
    slots, written = {}, {}
    base = os.path.join(assets_folder, RANDOM_CLIP_FILES_DIR)
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        for rel, members in rec.items():
            if not isinstance(rel, str) or not isinstance(members, list):
                continue
            keep = []
            for member in members:
                parts = str(member).split("/")
                if (len(parts) != 3 or parts[0] != CLIPS_DIR or ":" in member
                        or any(q in ("", ".", "..") for q in parts)
                        or member not in names):
                    continue
                if member not in written:
                    os.makedirs(base, exist_ok=True)
                    stem, ext = os.path.splitext(parts[2])
                    dest, k = os.path.join(base, parts[2]), 2
                    info = zf.getinfo(member)
                    while os.path.isfile(dest):
                        if os.path.getsize(dest) == info.file_size:
                            with open(dest, "rb") as f, zf.open(member) as g:
                                if f.read() == g.read():
                                    break
                        dest = os.path.join(base, "%s (%d)%s" % (stem, k, ext))
                        k += 1
                    else:
                        with zf.open(member) as g, open(dest, "wb") as f:
                            shutil.copyfileobj(g, f)
                        _tidy(dest)                         # no hidden personal data
                    written[member] = dest
                keep.append(written[member])
            if keep:
                slots[rel] = keep
    if not slots:
        return None
    if log_cb:
        log_cb("The pack's random clips (%d) are in this project's \"%s\" "
               "folder." % (len(written), RANDOM_CLIP_FILES_DIR), "info")
    return slots


def _unpack_sound_modes(zip_path, assets_folder, rec, log_cb=None):
    """Write a pack's music mode files into the project's
    :data:`checksums.MUSIC_MODE_FILES_DIR` and return its record pointing at
    them (``None`` when nothing could be unpacked).  A file of the same name
    already there with other bytes is kept, and this one is given a free
    name."""
    slots, written = {}, {}
    base = os.path.join(assets_folder, MUSIC_MODE_FILES_DIR)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for rel, by_mode in (rec.get("slots") or {}).items():
            if not isinstance(rel, str) or not isinstance(by_mode, dict):
                continue
            keep = {}
            for m, member in by_mode.items():
                if not (isinstance(member, str)
                        and member.startswith(MODES_DIR + "/")):
                    continue
                if member not in written:
                    try:
                        data = zf.read(member)
                    except KeyError:
                        if log_cb:
                            log_cb("The pack names a file for a music mode it does "
                                   "not hold (%s); left out." % member,
                                   "warning")
                        continue
                    name = os.path.basename(member) or "sound.wav"
                    if name in ("", ".", "..") or ":" in name:
                        continue
                    os.makedirs(base, exist_ok=True)
                    stem, ext = os.path.splitext(name)
                    dest, k = os.path.join(base, name), 2
                    while os.path.isfile(dest):
                        with open(dest, "rb") as f:
                            if f.read() == data:
                                break
                        dest = os.path.join(base, "%s (%d)%s" % (stem, k, ext))
                        k += 1
                    else:
                        with open(dest, "wb") as f:
                            f.write(data)
                        _tidy(dest)                         # no hidden personal data
                    written[member] = dest
                keep[str(m)] = written[member]
            if keep:
                slots[rel] = keep
    if not slots:
        return None
    if log_cb:
        log_cb("The pack's music mode files (%d) are in this project's "
               "\"%s\" folder." % (len(written), MUSIC_MODE_FILES_DIR), "info")
    levels = {rel: {str(m): db for m, db in v.items() if str(m) in slots.get(rel, {})}
              for rel, v in (rec.get("levels") or {}).items()}
    out = {"names": list(rec.get("names") or []), "slots": slots,
           "levels": {rel: v for rel, v in levels.items() if v}}
    eqs = {rel: {str(m): dict(eq) for m, eq in v.items()                # PAD-1774
                  if str(m) in slots.get(rel, {}) and isinstance(eq, dict)}
           for rel, v in (rec.get("eqs") or {}).items() if isinstance(v, dict)}
    eqs = {rel: v for rel, v in eqs.items() if v}
    if eqs:
        out["eqs"] = eqs
    rnd = [rel for rel in rec.get("random") or () if isinstance(rel, str) and rel in slots]
    if rnd:
        out["random"] = rnd                 # PAD-638
    mrnd = {rel: [str(m) for m in ms] for rel, ms in (rec.get("mode_random") or {}).items()
            if isinstance(rel, str) and rel in slots and isinstance(ms, list) and ms}
    if mrnd:
        out["mode_random"] = mrnd
    return out
