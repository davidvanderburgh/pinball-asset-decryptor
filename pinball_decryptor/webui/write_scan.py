"""The Write tab's change list, Tk-free.

What the Tk window did in ``_scan_write_preview`` / ``_add_pending_*_rows`` /
``_current_write_fingerprint`` (gui/main_window.py), without widgets: the MD5
walk of a project folder against its ``.checksums.md5`` baseline, and the
"Pending (...)" rows for everything staged but not yet on disk (Replace
Audio / Video / Images assignments, text, text colour, text layout, the
project's modes and the game's own modes).  Every row is
``(file, type, status, tag)`` exactly as the Tk tree held it.

The plugin and core functions the Tk code called are called here too; only
the widget plumbing is gone.
"""

import os
import re

from ..core.checksums import HASH_THREADS as _CHECKSUM_HASH_THREADS
from ..core.checksums import (NON_ASSET_DIRS, TRACKING_SIDECARS,
                              is_other_extract, md5_file)
from ..core.staged_originals import ORIG_DIR

#: Write-tab status strings for pending on-screen-text edits (main_window.py).
PENDING_TEXT = "Pending (Replace Text)"
PENDING_TEXT_GROWS = "Pending (text, game program grows)"
PENDING_TEXT_GROWS_SCENE = "Pending (text, scene grows)"
PENDING_TEXT_GROW_OFF = "Pending (Replace Text — too long, grow is off)"
TEXT_STATUSES = (PENDING_TEXT, PENDING_TEXT_GROWS, PENDING_TEXT_GROWS_SCENE,
                 PENDING_TEXT_GROW_OFF)
PENDING_MODE = "Pending (Modes)"
PENDING_ATTRACT = "Pending (Attract)"
PENDING_PLAY = "Pending (Play options)"
PENDING_MODE_FOLDER = "Pending (Modes: in a folder for the Multi-boot tab)"
PENDING_MODE_OFF = "Pending (left out: this machine can't take modes yet)"
PENDING_STOCK_MODES = "Pending (game's own modes)"

_MD5SUM_RE = re.compile(r'^([a-f0-9]{32})\s+\*?(.+)$')
_MD5_RE = re.compile(r'[a-f0-9]{32}')


# ----------------------------------------------------------------------
# text rows (MainWindow._text_row_* classmethods)
# ----------------------------------------------------------------------
def _text_byte_len(s):
    return len(s.encode("latin1", "replace"))


def _text_row_len(r, s):
    if r.get("budget"):
        s = s.replace("\\n", "\n")
    return _text_byte_len(s)


def _text_row_is_scene(r):
    return (r.get("path") or "").lower().endswith(".radium")


def _text_row_grows(r):
    if _text_row_is_scene(r):
        return True
    if r.get("fixed"):
        return False
    return True


def _text_row_outgrows(r, s):
    return _text_row_len(r, s) > _text_row_len(r, r["original"])


def pending_text_status(row, grow_on=True):
    """The status a pending text edit shows on the Write tab."""
    rep = row.get("replacement") or ""
    if _text_row_grows(row) and rep and _text_row_outgrows(row, rep):
        if not grow_on:
            return PENDING_TEXT_GROW_OFF
        return (PENDING_TEXT_GROWS_SCENE if _text_row_is_scene(row)
                else PENDING_TEXT_GROWS)
    return PENDING_TEXT


def text_rows(assets_path, grow_on):
    """strings.tsv edits as pending rows."""
    from ..core import text_manifest
    try:
        rows = text_manifest.load(assets_path)
    except Exception:                                   # noqa: BLE001
        rows = []
    out = []
    for row in rows:
        rep = row.get("replacement") or ""
        if not rep or rep == row["original"]:
            continue
        out.append(("%s  →  %s" % (row["original"], rep), "text",
                    pending_text_status(row, grow_on), "pending"))
    return out


# ----------------------------------------------------------------------
# the MD5 walk
# ----------------------------------------------------------------------
def read_baseline(checksums_file):
    """``{rel: md5}`` from a ``.checksums.md5`` (md5sum or BOF flavour).
    Raises OSError when the file cannot be read."""
    saved = {}
    with open(checksums_file, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            m = _MD5SUM_RE.match(line)
            if m:
                md5_val = m.group(1)
                fp = m.group(2)
            elif "\t" in line:
                fp, md5_val = line.rsplit("\t", 1)
                md5_val = md5_val.strip()
                if not _MD5_RE.fullmatch(md5_val):
                    continue
            else:
                continue
            if fp.startswith("./"):
                fp = fp[2:]
            saved[fp.replace("\\", "/")] = md5_val
    return saved


def walk_changes(assets_path, saved, *, hide_imported_cache, current,
                 on_found=None):
    """Files under *assets_path* whose MD5 differs from *saved*:
    ``[(rel, ext)]``, or None when *current()* went False mid-walk (a newer
    scan or a cancel superseded this one).  Uses the size+mtime hash cache;
    the cache is written back only when the walk changed it (a scan of an
    unchanged folder leaves the folder untouched)."""
    import json
    from ..core import hashcache
    hcache = hashcache.load(assets_path)
    try:
        before = json.dumps(hcache, sort_keys=True)
    except (TypeError, ValueError):
        before = None

    def _save():
        try:
            after = json.dumps(hcache, sort_keys=True)
        except (TypeError, ValueError):
            after = None
        # a capture run (PAD_UI_CAPTURE) walks the user's REAL project:
        # it must leave the folder exactly as it found it
        if os.environ.get("PAD_UI_CAPTURE"):
            return
        if after is None or after != before:
            hashcache.save(assets_path, hcache)

    # 1. the walk: every baseline file with its size+mtime, from the folder
    #    listings (on Windows a listing carries the stats, so no stat per
    #    file), in os.walk's order; the ones the cache answers need no read
    todo = []                         # [rel, ext, full, size, mtime_ns, md5]
    for rel_dir, entries in _listings(assets_path):
        for entry in entries:
            if not current():
                return None
            name = entry.name
            if (name.startswith(".")
                    or name == "fl_decrypted.dat"
                    or name.endswith(".img")
                    or name in TRACKING_SIDECARS):
                continue
            rel = rel_dir + name
            if rel not in saved:
                continue
            if hide_imported_cache and rel.startswith("pck/.godot/imported/"):
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            ent = hcache.get(rel)
            known = (ent[2] if ent and ent[0] == st.st_size
                     and ent[1] == st.st_mtime_ns else None)
            todo.append([rel, os.path.splitext(name)[1].lstrip(".") or "?",
                         entry.path, st.st_size, st.st_mtime_ns, known])

    # 2. the files the cache could not answer are hashed on a few threads
    #    (MD5 runs outside the GIL: one core hashed 1.8 GB in 2.6 s, PAD-610)
    def _hash(item):
        if not current():
            return False
        try:
            return md5_file(item[2])
        except OSError:
            return None

    misses = [item for item in todo if item[5] is None]
    results = iter(())
    pool = None
    if misses:
        from concurrent.futures import ThreadPoolExecutor
        pool = ThreadPoolExecutor(max_workers=min(HASH_THREADS, len(misses)))
        results = pool.map(_hash, misses)

    # 3. in walk order: what differs from the baseline
    changed = []
    try:
        for item in todo:
            digest = item[5]
            if digest is None:
                digest = next(results)
                if digest is False:                     # superseded
                    _save()
                    return None
                if digest is None:
                    continue
                hcache[item[0]] = [item[3], item[4], digest]
            if digest == saved[item[0]]:
                continue
            if not current():
                _save()
                return None
            changed.append((item[0], item[1]))
            if on_found is not None:
                on_found(len(changed))
    finally:
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
    _save()
    return changed


#: how many files a change walk hashes at once (the baseline's count)
HASH_THREADS = _CHECKSUM_HASH_THREADS


def _listings(assets_path):
    """``(rel_dir, file_entries)`` for every folder of a project the change
    walk reads, top-down in os.walk's order, with the folders it never reads
    (the staged originals, another extract inside this one, the project's
    own non-asset folders at the top) left out.  ``rel_dir`` is ``""`` or
    ``"a/b/"``."""
    stack = [(assets_path, "")]
    while stack:
        path, rel_dir = stack.pop()
        files, dirs = [], []
        try:
            with os.scandir(path) as it:
                for entry in it:
                    try:
                        is_dir = entry.is_dir()
                    except OSError:
                        is_dir = False
                    (dirs if is_dir else files).append(entry)
        except OSError:
            continue
        yield rel_dir, files
        sub = []
        for entry in dirs:
            name = entry.name
            if (name == ORIG_DIR or (not rel_dir and name in NON_ASSET_DIRS)
                    or entry.is_symlink() or is_other_extract(entry.path)):
                continue
            sub.append((entry.path, rel_dir + name + "/"))
        stack.extend(reversed(sub))


# ----------------------------------------------------------------------
# pending rows (MainWindow._add_pending_preview_rows and friends)
# ----------------------------------------------------------------------
def _window_getter(window, name):
    """A tab's export, or None when no tab provides it (never a stand-in)."""
    exports = getattr(window, "_exports", {}) or {}
    svc = exports.get(name)
    if svc is not None:
        return getattr(svc, name, None)
    # an attribute a tab keeps without exporting it (the Replace tabs'
    # changed-on-disk sets, which only this fingerprint reads)
    for svc in getattr(window, "tabs", ()) or ():
        if hasattr(svc, name):
            return getattr(svc, name, None)
    return None


def picked_source(window):
    """The card or update picked on the Write tab, or ""."""
    var = _window_getter(window, "write_upd_var")
    try:
        return (var.get() or "").strip() if var is not None else ""
    except Exception:                                   # noqa: BLE001
        return ""


def modes_preview_on(mfr):
    if mfr is None or not getattr(mfr.capabilities, "modes", False):
        return False
    from ..core import preview
    return preview.enabled("modes")


def picture_size_notes(assets_path, assignments, keep=()):
    """``{rel: "4000×2860 → 347×248"}`` for each picked scene picture the Write puts on the card at another size
    than the file picked (Simon, 2026-11-21: "Written resolution ... the maximum resolution PAD will write to the
    card"; plugins/stern/picture_sizes.py), "squeezed" where Imported size is off."""
    out = {}
    try:
        from PIL import Image
        from ..core.image import open_picture
        from ..plugins.stern import picture_sizes, scene_render
        stock = scene_render.picture_sizes(assets_path)
        rows = {}
        for rel, path in (assignments or {}).items():
            orig = stock.get(rel[len("images/"):]) if rel.startswith("images/") else None
            if not orig or not (isinstance(path, str) and os.path.isfile(path)):
                continue
            with open_picture(path) as im:
                rows[rel] = (tuple(orig), tuple(im.size))
        cells = picture_sizes.columns(assets_path, rows) if rows else {}
        for rel, cell in cells.items():
            imp = tuple(cell.get("i") or ())
            if rel not in keep:
                if imp and imp != tuple(cell["o"] or ()):
                    out[rel] = "%d×%d → %d×%d (squeezed into the original's pixels)" % (imp + tuple(cell["o"]))
            elif cell.get("w") and tuple(cell["w"]) != imp:
                out[rel] = "%d×%d → %d×%d (the most the screen shows it)" % (imp + tuple(cell["w"]))
    except Exception:                                   # noqa: BLE001 - the rows go out without them
        return out
    return out


_VIDEO_DIMS = {}


def _video_dims(path):
    """``(w, h)`` of the clip *path* (ffprobe, kept per file and change), or None."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (os.path.normcase(os.path.abspath(path)), st.st_size, st.st_mtime_ns)
    if key not in _VIDEO_DIMS:
        from ..core.video import detect_video_info
        try:
            info = detect_video_info(path)
        except Exception:                               # noqa: BLE001
            info = None
        _VIDEO_DIMS[key] = ((int(info.width), int(info.height))
                            if info is not None and info.width and info.height else None)
    return _VIDEO_DIMS[key]


def video_size_notes(assets_path, mfr, slots_by_rel, assignments):
    """``{rel: "3840×2160 → 1794×1012 (...)"}`` for each picked clip the Write puts on the card at another size
    than the file picked (Simon, 2026-11-21: "the image rules need to apply to the video rules" on every machine;
    core/video_sizes.py)."""
    out = {}
    try:
        from ..core import staged_changes, video_sizes
        players = mfr.video_players(assets_path) if mfr is not None else None
        keep = (staged_changes.load(assets_path) if assets_path else {}).get(video_sizes.KEEP_KEY) or {}
        for rel, path in (assignments or {}).items():
            slot = (slots_by_rel or {}).get(rel)
            if slot is None or not (isinstance(path, str) and os.path.isfile(path)):
                continue
            stock = video_sizes.stock_size(assets_path, rel, slot, _video_dims)
            mine = _video_dims(path)
            if not stock or not mine:
                continue
            f = video_sizes.facts(mfr, assets_path, rel, slot, players)
            got, why = video_sizes.verdict(stock, mine, f, video_sizes.keep_of(keep, rel, f.tested))
            if why == "same":
                continue
            say = {"fixed": "the slot's size: " + (f.why or ""),
                   "off": "the slot's size: Keep original size is off",
                   "up": "the slot's size",
                   "shown": "reduced: the most the machine's video player shows it",
                   "limit": "reduced: the most this machine's video decoder plays",
                   "own": "its own size, in the slot's shape",
                   "best": "the best size for this slot"}[why]
            if why in ("fixed", "off", "best") and got[0] < mine[0]:
                say = "reduced: " + say
            if not f.tested and why in ("shown", "limit", "own"):
                say += "; NOT TESTED on this machine"
            out[rel] = "%d×%d → %d×%d (%s)" % (tuple(mine) + tuple(got) + (say,))
    except Exception:                                   # noqa: BLE001 - the rows go out without them
        return out
    return out


def pending_rows(window, mfr, assets_path, *, grow_on, direct):
    """Every staged change the MD5 walk cannot see, as rows."""
    rows = []
    got = {}
    for key, name, label in (
            ("audio", "pending_audio_assignments", "Replace Audio"),
            ("video", "pending_video_assignments", "Replace Video"),
            ("image", "pending_image_assignments", "Replace Images")):
        getter = _window_getter(window, name)
        try:
            pend = getter(assets_path) if getter is not None else None
        except Exception:                               # noqa: BLE001
            pend = None
        got[key] = bool(pend)
        if not pend:
            continue
        assignments = pend[1]
        sizes = (picture_size_notes(assets_path, assignments, pend[2] if len(pend) > 2 else ()) if key == "image"
                 else video_size_notes(assets_path, mfr, pend[0], assignments) if key == "video" else {})
        for rel in sorted(assignments):
            ext = os.path.splitext(rel)[1].lstrip(".") or "?"
            name = "%s  —  %s" % (rel, sizes[rel]) if rel in sizes else rel
            rows.append((name, ext, "Pending (%s)" % label, "pending"))
    if assets_path and not all(got.values()):
        from ..core import staged_changes
        try:
            saved = staged_changes.load(assets_path)
        except Exception:                               # noqa: BLE001
            saved = {}
        for key, cap, label in (
                ("audio", "replace_audio", "Replace Audio"),
                ("video", "replace_video", "Replace Video"),
                ("image", "replace_image", "Replace Images")):
            if got.get(key) or mfr is None or not getattr(
                    mfr.capabilities, cap, False):
                continue
            for rel, repl in sorted((saved.get(key) or {}).items()):
                if not (isinstance(repl, str) and os.path.isfile(repl)
                        and os.path.isfile(os.path.join(
                            assets_path, rel.replace("/", os.sep)))):
                    continue
                ext = os.path.splitext(rel)[1].lstrip(".") or "?"
                rows.append((rel, ext, "Pending (%s)" % label, "pending"))
    if mfr is not None and getattr(mfr.capabilities, "replace_text", False):
        rows.extend(text_rows(assets_path, grow_on))
        try:
            from ..plugins.stern import text_colors
            recolored = text_colors.load(assets_path)
        except Exception:                               # noqa: BLE001
            recolored = {}
        for _path, per_text in recolored.items():
            for text, (src, dst) in per_text.items():
                rows.append(("%s  —  %s → %s" % (text, text_colors.to_hex(src),
                                                  text_colors.to_hex(dst)),
                             "text", "Pending (text color)", "pending"))
        try:
            from ..plugins.stern import text_layout
            relaid = text_layout.load(assets_path)
        except Exception:                               # noqa: BLE001
            relaid = {}
        for _path, per_text in relaid.items():
            for text, edit in per_text.items():
                rows.append(("%s  —  %s" % (text, text_layout.describe(edit)),
                             "text", "Pending (text layout)", "pending"))
        try:
            from ..plugins.stern import scene_edit
            tree_edits = scene_edit.load(assets_path)
        except Exception:                               # noqa: BLE001
            tree_edits = {}
        for path, ops in sorted(tree_edits.items()):
            scene = path.rstrip("/").rsplit("/", 2)[-2][:8] if "/" in path else path
            rows.append(("scene %s  —  %d edit(s) from the Scenes tab" % (scene, len(ops)),
                         "image", "Pending (scene edit)", "pending"))
    rows.extend(left_out_rows(mfr, assets_path))
    rows.extend(mode_rows(mfr, assets_path, direct=direct))
    rows.extend(_ssd_left_off(mfr, direct, title_mode_rows(mfr, assets_path, picked_source(window))))
    rows.extend(_ssd_left_off(mfr, direct, title_extra_rows(mfr, assets_path, picked_source(window))))
    rows.extend(_ssd_left_off(mfr, direct, variant_rows(mfr, assets_path)))
    rows.extend(stock_mode_rows(mfr, assets_path))
    rows.extend(own_clip_rows(mfr, assets_path, direct=direct))
    rows.extend(colour_rows(mfr, assets_path))
    rows.extend(chosen_files_rows(mfr, assets_path))
    rows.extend(full_frame_rows(mfr, assets_path))
    rows.extend(score_colour_rows(mfr, assets_path))
    rows.extend(service_menu_rows(mfr, assets_path))
    rows.extend(_ssd_left_off(mfr, direct, setting_rows(mfr, assets_path, picked_source(window))))
    rows.extend(_ssd_left_off(mfr, direct, lamp_colour_rows(mfr, assets_path)))
    rows.extend(_ssd_left_off(mfr, direct, defaults_rows(mfr, assets_path)))
    rows.extend(theme_rows(mfr, assets_path))
    from ..core import card_extras, ssh_card
    try:
        ssh = card_extras.configuration(assets_path)
        if ssh is not None and ssh.get('share'):
            # PAD-1531: every build for sharing does it (the machine's own data is checked as it builds)
            rows.append(('Build for sharing — no remote access, none of the machine\'s own data', 'system',
                         'Pending (Network tab)', 'pending'))
        elif ssh is not None:
            source_var = _window_getter(window, 'write_upd_var')
            source = ssh_card.inspect_image(source_var.get()) if source_var is not None else {}
            changed = (not source.get('supported')
                       or ssh['enabled'] != source.get('enabled')
                       or (ssh['enabled'] and ssh['public_keys'].strip()
                           != source.get('public_keys', '').strip()))
            if changed:
                rows.append(('SSH server — ' + ('enable' if ssh['enabled'] else 'disable'),
                             'system', 'Pending (Network tab)', 'pending'))
    except card_extras.ExtrasError:
        rows.append(('SSH server — invalid configuration', 'system',
                     'Pending (Network tab: fix the keys)', 'pending'))
    rows.extend(wifi_rows(window, assets_path))
    rows.extend(_ssd_left_off(mfr, direct, buttons_rows(window, assets_path, mfr)))
    rows.extend(bluetooth_rows(window, assets_path))
    return rows


def bluetooth_rows(window, assets_path):
    """PAD-1554: the project's Bluetooth headphones choice as a Write row, when it differs from the source card's
    (the plugin's release on the card is part of that: another version installed is a change to write)."""
    from ..core import bluetooth_card, card_extras
    try:
        rec = card_extras.load_bluetooth(assets_path)
    except card_extras.ExtrasError:
        return [('Bluetooth headphones — invalid configuration', 'system', 'Pending (Plugins tab)', 'pending')]
    if rec is None:
        return []
    source_var = _window_getter(window, 'write_upd_var')
    source = bluetooth_card.inspect_image(source_var.get()) if source_var is not None else {}
    want = bluetooth_card.wanted_release(rec)
    if rec['enabled'] and not want:
        return [('Bluetooth headphones — the plugin is not installed', 'system',
                 'Pending (Plugins tab: install it)', 'pending')]
    if rec['enabled'] == bool(source.get('enabled')) and (not rec['enabled'] or source.get('release') == want):
        return []
    return [('Bluetooth headphones — ' + ('spike-pinball-bluetooth %s' % want if rec['enabled']
                                          else 'off, as shipped'), 'system', 'Pending (Plugins tab)', 'pending')]


def buttons_rows(window, assets_path, mfr=None):
    """PAD-1467: the project's remote-buttons choice as a Write row, when it differs from the source card's."""
    from ..core import card_extras, remote_buttons
    try:
        rec = card_extras.load_buttons(assets_path)
    except card_extras.ExtrasError:
        return [('Remote buttons — invalid configuration', 'system', 'Pending (Network tab)', 'pending')]
    if rec is None:
        return []
    if remote_buttons.platform_of(mfr) == remote_buttons.RUNTIME:           # PAD-2373
        return [('Remote buttons — the service buttons, Start and the flippers from this computer', 'system',
                 'Pending (Network tab)', 'pending')] if rec['enabled'] else []
    source_var = _window_getter(window, 'write_upd_var')
    source = remote_buttons.inspect_image(source_var.get()) if source_var is not None else {}
    if rec['enabled'] == bool(source.get('enabled')):
        return []
    return [('Remote buttons — ' + ('Back, Minus, Plus and Enter from this computer' if rec['enabled']
                                    else 'off, as shipped'), 'system', 'Pending (Network tab)', 'pending')]


def wifi_rows(window, assets_path):
    """PAD-1467: the project's Wi-Fi start-up choice as a Write row, when it differs from what the source card
    has (core/wifi_card.py; set on the Network tab)."""
    from ..core import card_extras, wifi_card
    try:
        wifi = card_extras.load_wifi(assets_path)
    except card_extras.ExtrasError:
        return [('Wi-Fi start-up — invalid configuration', 'system', 'Pending (Network tab)', 'pending')]
    if wifi is None:
        return []
    source_var = _window_getter(window, 'write_upd_var')
    source = wifi_card.inspect_image(source_var.get()) if source_var is not None else {}
    rows = []
    if not source.get('supported'):
        # a card that cannot take it: on is said (the build explains why not), off asks nothing of the build
        changed = wifi['enabled']
    else:
        changed = wifi['enabled'] != source.get('enabled')
    if changed:
        rows.append(('Wi-Fi start-up — ' + ('join at the first attempt' if wifi['enabled'] else 'as shipped'),
                     'system', 'Pending (Network tab)', 'pending'))
    if wifi['band5'] != bool(source.get('band5')) and (wifi['band5'] or source.get('supported')):
        rows.append(('Wi-Fi adapter driver — ' + ('newer driver, 5 GHz' if wifi['band5'] else 'as shipped'),
                     'system', 'Pending (Network tab)', 'pending'))
    return rows


#: PAD-507: Godzilla's score panel colours, words of the game program
PENDING_SCORE_COLOURS = "Pending (score colors)"

#: PAD-1462 themes: a theme's own pictures and color profiles
PENDING_THEMES = "Pending (Themes)"
#: ... and the Write leaves them off the card (engine: neither THEMES nor IMAGE SET is ticked on the Service menu tab)
PENDING_THEMES_OFF = "Pending (Themes — left off: tick Themes on the Service menu tab)"


def _image_set_off(assets_path):
    """``(pictures off, look and music off)``: Simon (2026-12-16) - THEMES carries the whole theme, IMAGE SET the
    pictures only; with neither ticked on the Service menu tab the Write leaves the themes out (PAD-1393), and without
    THEMES their video looks and music."""
    try:
        from ..plugins.stern import service_menu
        off = service_menu.off_keys(assets_path)
        return ("themes" in off and "image_set" in off), ("themes" in off)
    except Exception:                                   # noqa: BLE001
        return False, False


def theme_rows(mfr, assets_path):
    """Themes (PAD-1462): each picture a theme changes - a file chosen for it on the Images tab, or a color profile
    of its own - as a row, so the Write tab lists what the Write will build into the theme's scenes. Simon: the
    Write already wrote them, but its list did not say ("theme changes in the Write tab's change list")."""
    from ..plugins import mode_themes
    # parity: Stern's picture sets are older than themes and are on SAM and Spike 1 too, which have no themes
    if not assets_path or mfr is None or not (getattr(mfr, "key", "") == "stern" or mode_themes.offered(mfr)):
        return []
    try:
        from ..plugins.stern import scene_variants as SV
        sets = SV.load(assets_path)
    except Exception:                                   # noqa: BLE001
        return []
    if not sets:
        return []
    names = sets.get("names") or []
    picks_by = sets.get("images") or {}
    colour_by = sets.get("colour") or {}
    # the Write leaves the themes off a card whose IMAGE SET row is unticked: the rows say so, as a too-long text with
    # grow off does
    pics_off, extras_off = (False, False) if mode_themes.by_page(mfr) else _image_set_off(assets_path)
    status = PENDING_THEMES_OFF if pics_off else PENDING_THEMES
    scenes_by = {}
    for card, per in (sets.get("scenes") or {}).items():
        for n in per:
            scenes_by.setdefault(n, []).append(card)
    out = []
    for n in sorted(set(picks_by) | set(colour_by) | set(scenes_by)):
        who = "theme %d (%s)" % (n, names[n - 1]) if n - 1 < len(names) else "theme %d" % n
        picks = picks_by.get(n) or {}
        colour = colour_by.get(n) or set()
        for rel in sorted(set(picks) | set(colour)):
            what = []
            if rel in picks:
                what.append("← " + os.path.basename(picks[rel]))
            if rel in colour:
                what.append("own color profile")
            out.append(("%s: %s  —  %s" % (who, rel, ", ".join(what)),
                        os.path.splitext(rel)[1].lstrip(".") or "?", status, "pending"))
        for card in sorted(scenes_by.get(n) or ()):
            src = sets["scenes"][card].get(n) or sets["scenes"][card].get(str(n))
            own = "its own scene edits" if SV.has_edits(src) else "a scene file of its own"
            out.append(("%s: scene %s  —  %s" % (who, SV.scene_id(card)[:8], own),
                        "image", status, "pending"))
    # Simon (2026-12-16): a theme's video look and music, from the Themes tab
    music = sets.get("music") or {}
    looks = sets.get("video") or set()
    status = PENDING_THEMES_OFF if extras_off else PENDING_THEMES
    for n, picks in sorted((sets.get("clips") or {}).items()):        # Simon (2026-12-16): a theme's own clips
        who = "theme %d (%s)" % (n, names[n - 1]) if n - 1 < len(names) else "theme %d" % n
        for rel, path in sorted(picks.items()):
            out.append(("%s: %s  —  ← %s" % (who, rel, os.path.basename(path)),
                        os.path.splitext(rel)[1].lstrip(".") or "video", status, "pending"))
    for n in sorted(set(music) | set(looks)):
        who = "theme %d (%s)" % (n, names[n - 1]) if n - 1 < len(names) else "theme %d" % n
        if n in looks:
            prof = SV.video_look(assets_path, n)
            out.append(("%s: video look  —  “%s” over every video" % (who, prof.label() if prof is not None else ""),
                        "video", status, "pending"))
        if n in music:
            modes = SV.music_modes(assets_path)
            m = music[n]
            out.append(("%s: music  —  Music mode %d%s" % (who, m, (" (%s)" % modes[m - 1]) if m - 1 < len(modes)
                                                               else ""), "audio", status, "pending"))
    return out


#: the Service menu tab's rows (PAD-1382)
PENDING_SERVICE_MENU = "Pending (Service menu)"


PENDING_DEFAULTS = "Pending (Defaults)"
PENDING_SSD_OFF = "Pending (left off: Write to SSD only puts replaced files on the drive)"


def _ssd_left_off(mfr, direct, rows):
    """PAD-2359: *rows* as they are, or saying a direct write to the game's own drive leaves them out (JJP, Dutch
    Pinball: that write knows files, not which game version the drive holds)."""
    if not direct or not getattr(getattr(mfr, "capabilities", None), "direct_ssd", False):
        return rows
    # parity: Stern's and Chicago Gaming's card writes carry all of these
    if getattr(mfr, "key", "") in ("stern", "cgc"):
        return rows
    return [(what, kind, PENDING_SSD_OFF, tag) for what, kind, _status, tag in rows]


def defaults_rows(mfr, assets_path):
    """PAD-2112: what the Defaults tab staged for the next Write, a row each. The reporter staged the topper and six
    settings, and the change scan said "0 total change(s)"."""
    if not assets_path or not getattr(getattr(mfr, "capabilities", None), "settings_editor", False):
        return []
    from ..core import staged_changes
    out = []
    for words, n in staged_changes.defaults_staged(assets_path):
        label = "Defaults: " + words
        if words in ("default settings", "setting ranges", "high score names"):
            label += " (%d)" % n
        out.append((label, "program", PENDING_DEFAULTS, "pending"))
    return out


def service_menu_rows(mfr, assets_path):
    """The settings of ours the next Write puts in the game's service menu (:func:`.service_menu.wanted`), a row
    each. Simon: with only Service menu rows ticked the change scan said "0 total change(s)" and the Write "Wrote
    no changes", though the Write did add them."""
    # parity: the service menu rows are written into the Stern game program
    if not assets_path or mfr is None or getattr(mfr, "key", "") != "stern":
        return []
    try:
        from ..plugins.stern import menu_settings, service_menu
        wanted = service_menu.wanted(assets_path)
    except Exception:                                   # noqa: BLE001
        return []
    out = []
    for key, _values, names, _opts in (w + ({},) if len(w) == 3 else w for w in wanted):
        label = menu_settings.caption_of(key)
        if _opts.get("placeholder"):                    # Simon (2026-12-03): a stand-in row, 0 on the machine
            label += "  —  not set up yet (shows 0)"
        out.append(("service menu: " + label, "program", PENDING_SERVICE_MENU, "pending"))
    return out


def setting_rows(mfr, assets_path, source=""):
    """PAD-2684: the settings the next Write puts on the card (the score feed, the room lights, co-op play...), a row
    each. With only the score feed on, the list was empty and Write said nothing was modified."""
    if not assets_path or mfr is None:
        return []
    from ..core import staged_modes
    from . import write_settings
    out = [(words, "program", "Pending (%s)" % tab, "pending")
           for words, tab in write_settings.staged(mfr, assets_path)]
    try:
        kept = staged_modes.pending_settings(mfr, source, assets_path)
        off = {"folder": PENDING_MODE_FOLDER, "nowhere": PENDING_MODE_OFF}.get(
            staged_modes.goes(mfr, source, assets_path) if kept else "")
    except Exception:                                   # noqa: BLE001 - no title folder to read
        kept, off = [], ""
    return out + [(words, "program", off or "Pending (%s)" % tab, "pending") for words, tab in kept]


#: PAD-2609: the project's own lamp colors
PENDING_LAMP_COLOURS = "Pending (lamp colors)"


#: PAD-2685: stock sounds the build takes out of the game
PENDING_SOUNDS_OUT = "Pending (left out of the game)"


def _left_out(mfr, assets_path):
    offered = getattr(mfr, "audio_unused", None)
    try:
        if not assets_path or offered is None or not offered(assets_path):
            return []
        from ..core import staged_changes
        return sorted(str(r) for r in (staged_changes.load(assets_path) or {}).get("audio_unused") or ())
    except Exception:                                   # noqa: BLE001
        return []


def left_out_rows(mfr, assets_path):
    """PAD-2685: the stock sounds left out of the game, as one row."""
    n = len(_left_out(mfr, assets_path))
    return [("%d sound%s left out of the game" % (n, "" if n == 1 else "s"), "audio", PENDING_SOUNDS_OUT,
             "pending")] if n else []


def lamp_colour_rows(mfr, assets_path):
    """PAD-2609: the project's own lamp colors, as one row (they make no service menu row)."""
    # parity: PAD-2609 ships the project's own lamp colours on Spike 2 first
    if not assets_path or mfr is None or getattr(mfr, "key", "") != "stern":
        return []
    try:
        from ..plugins.stern import accessibility, handicap
        n = len(accessibility.load_lamp_colours(assets_path))
        if not n or accessibility.title_refusal(handicap.project_title(assets_path), "colors"):
            return []
    except Exception:                                   # noqa: BLE001
        return []
    return [("lamp colors: %d changed" % n, "program", PENDING_LAMP_COLOURS, "pending")]


#: PAD-2440: clips ticked Full frame, one by one
PENDING_FULL_FRAME = "Pending (full frame)"


def full_frame_rows(mfr, assets_path):
    """PAD-2440: the clips ticked Full frame in the Video tab (the game program shows them unzoomed), as one row."""
    # parity: the zoom is asked for in the Spike 2 game program's code
    if not assets_path or mfr is None or getattr(mfr, "key", "") != "stern":
        return []
    try:
        from ..plugins.stern import clip_full_frame
        ticked = clip_full_frame.load(assets_path)
    except Exception:                                   # noqa: BLE001
        return []
    if ticked is None:
        return []
    n = len(set(ticked.values()))
    return [("in-game clips  —  %s" % ("%d shown at full frame" % n if n else "all with the game's own zoom"),
             "video", PENDING_FULL_FRAME, "pending")]


def score_colour_rows(mfr, assets_path):
    """PAD-507: the score panel colours the project changes (made in the game program's
    code, so a scene's colour never reaches them), as one pending row."""
    # parity: score colours are changed in the Stern game program code
    if not assets_path or mfr is None or getattr(mfr, "key", "") != "stern":
        return []
    try:
        from ..plugins.stern import score_colours
        if not score_colours.pending(assets_path):
            return []
        colours = score_colours.wanted(assets_path)
    except Exception:                                   # noqa: BLE001
        return []
    return [("score panel colors  —  %s" % score_colours.describe(colours),
             "program", PENDING_SCORE_COLOURS, "pending")]


def variant_rows(mfr, assets_path):
    """PAD-446: each Video slot given random clips, as one pending row."""
    from ..core.registry import Manufacturer
    offer = getattr(type(mfr), "video_variants_offer", None)
    if not assets_path or offer in (None, Manufacturer.video_variants_offer):
        return []                                       # a maker without the Video tab's random clips
    try:
        from ..plugins.stern import clip_variants
        variants = clip_variants.load(assets_path)
    except Exception:                                   # noqa: BLE001
        return []
    return [("%s  —  one of %d clips at random" % (rel, 1 + len(files)),
             os.path.splitext(rel)[1].lstrip(".") or "?",
             "Pending (random clips)", "pending")
            for rel, files in sorted(variants.items())]


def colour_rows(mfr, assets_path):
    """PAD-305: the project's color profile, staged on the Color profile tab,
    as one pending row naming the profile and what it corrects."""
    if not assets_path or mfr is None:
        return []
    from ..core import colour_profile
    try:
        prof = colour_profile.for_project(assets_path)
    except Exception:                                   # noqa: BLE001
        prof = None
    if prof is None or prof.is_identity():
        return []
    try:
        wide = bool(mfr.colour_profile_on_display())
    except Exception:                                   # noqa: BLE001
        wide = False
    return [("color profile  —  %s, on %s" % (
        prof.label(), "everything the game draws" if wide
        else "your replaced pictures and videos"),
        "color", "Pending (color profile)", "pending")]


def chosen_files_rows(mfr, assets_path):
    """PAD-312: the chosen-files profile, as one pending row counting the
    replaced pictures, videos and added pictures it is baked into."""
    if not assets_path or mfr is None:
        return []
    from ..core import colour_profile
    try:
        if not mfr.colour_profile_on_display():
            return []
        if not colour_profile.any_asset_active(assets_path):
            return []
        prof = colour_profile.asset_profile(assets_path)
        own = colour_profile.own_profile_names(assets_path)
        n_own = sum(len(v) for v in own.values())
        n = colour_profile.asset_counts(assets_path)
    except Exception:                                   # noqa: BLE001
        return []
    parts = []
    if n["images"]:
        parts.append("%d replaced picture%s" % (n["images"],
                                                "" if n["images"] == 1 else "s"))
    if n["videos"]:
        parts.append("%d replaced video%s" % (n["videos"],
                                              "" if n["videos"] == 1 else "s"))
    if n["added"]:
        parts.append("%d picture%s added in Scenes"
                     % (n["added"], "" if n["added"] == 1 else "s"))
    if n.get("text"):
        # PAD-438: lines of text in Scenes
        parts.append("%d line%s of text" % (n["text"], "" if n["text"] == 1 else "s"))
    if not parts:
        return []
    # PAD-368: files with a profile of their own say so
    name = prof.label() + ("" if not n_own else " (%d file%s with %s own)" % (
        n_own, "" if n_own == 1 else "s", "its" if n_own == 1 else "their"))
    return [("color profile on individual files  —  %s, baked into %s"
             % (name, ", ".join(parts)),
             "color", "Pending (color profile)", "pending")]


def stock_mode_rows(mfr, assets_path):
    if not assets_path or not modes_preview_on(mfr):
        return []
    try:
        from ..plugins.stern import stock_modes
        build = stock_modes.table_for_project(assets_path)
        edits = stock_modes.staged_edits(assets_path, build)
        unread = stock_modes.unread_staged(assets_path)
    except Exception:                                   # noqa: BLE001
        return []
    out = []
    if unread:
        # staged while their table was here; it is not on this computer now, and the Write
        # reads it again from the card's own game program
        out.append((
            "The game's own modes: %d staged change(s), not read yet (the Write reads their "
            "table from the card's game program)" % unread,
            "program", PENDING_STOCK_MODES, "pending"))
    for e in edits:
        num = e["number"]
        label = (build.row_label(num) if build is not None else num.label)
        other = e["staged_for"] not in (None, build.id if build else None)
        out.append((
            "%s %s: %s -> %s%s" % (
                e["mode"], label.lower(), e.get("stock_text") or format(e["stock"], ","),
                e.get("new_text") or format(e["new"], ","),
                "  (staged for %s, not written)" % e["staged_for"]
                if other else ""),
            "setting" if num.is_adjustment else "program",
            PENDING_STOCK_MODES, "pending"))
    return out


#: PAD-444: a mode's own copy of a clip it shares (the Video tab's Played in)
PENDING_OWN_CLIP = "Pending (a mode's own clip)"


def own_clip_rows(mfr, assets_path, *, direct):
    """PAD-444: each mode the Video tab gave a clip of its own, and each one put back on its
    shared clip, as a row; a Direct-SD write says it leaves them out (a mode's own clip is a
    file the card never had)."""
    # parity: a game mode's own clip is written into Spike 2 and Spike 3 cards only
    if not assets_path or mfr is None or getattr(mfr, "key", "") != "stern":
        return []
    try:
        from ..plugins.stern import clip_modes
        recs = clip_modes.records(assets_path)
    except Exception:                                   # noqa: BLE001
        return []
    dest_device = bool(getattr(mfr.capabilities, "direct_ssd", False) and direct)
    out = []
    for r in recs:
        label = clip_modes.mode_label(r["mode"])
        if r.get("state") == "shared":
            line = "%s plays the shared clip %s again (its own clip %s stays on the card, " \
                   "unplayed)" % (label, r["clip"], r["name"])
        else:
            line = "%s gets a clip of its own instead of sharing %s (%s)" % (
                label, r["clip"], r.get("rel") or r["name"])
            if dest_device:
                line += (" — left out of a Direct-SD write: it adds a clip to the card "
                         "(build an image file)")
        out.append((line, "video", PENDING_OWN_CLIP, "pending"))
    return out


def mode_rows(mfr, assets_path, *, direct):
    if not assets_path or not modes_preview_on(mfr):
        return []
    try:
        from ..plugins.stern import mode_write
        modes = mode_write.project_modes(assets_path)
        lines = mode_write.pending_lines(assets_path, modes)
    except Exception as e:                              # noqa: BLE001
        return [("Modes — %s" % e, "mode", PENDING_MODE, "pending")]
    dest_device = bool(getattr(mfr.capabilities, "direct_ssd", False)
                       and direct)
    if modes and not mode_write.enabled():
        lines = ["%s — left out of the build (%s=0)"
                 % (spec.name, mode_write.GATE_ENV) for _s, spec in modes]
    elif modes and dest_device:
        lines = ["%s — left out of a Direct-SD write: it cannot add files to "
                 "the card (build an image file to carry the modes)"
                 % spec.name for _s, spec in modes]
    elif modes and mode_write.host_refusal():
        lines = ["%s — left out of this Write: %s"
                 % (spec.name, mode_write.host_refusal())
                 for _s, spec in modes]
    code = mode_write.code_modes(assets_path)
    if code:
        why = ""
        if not mode_write.enabled():
            why = "the modes gate is off (%s=0)" % mode_write.GATE_ENV
        elif dest_device:
            why = ("a Direct-SD write cannot add files to the card (build an "
                   "image file to carry the modes)")
        elif mode_write.host_refusal():
            why = mode_write.host_refusal()
        if why:
            lines = [ln for ln in lines if "(code mode)" not in ln and "(video mode)" not in ln]
            lines = list(lines) + ["Modes — %s"
                                   % mode_write.code_modes_note(code, why)]
    return [(line, "mode", PENDING_MODE, "pending") for line in lines]


def title_mode_rows(mfr, assets_path, source):
    """PAD-2359: the custom modes of the makers whose modes live in the title's own folder, a row each."""
    if not assets_path:
        return []
    from ..core import staged_modes
    try:
        modes = staged_modes.pending(mfr, source, assets_path)
        status = {"folder": PENDING_MODE_FOLDER, "nowhere": PENDING_MODE_OFF}.get(
            staged_modes.goes(mfr, source, assets_path) if modes else "", PENDING_MODE)
    except Exception as e:                              # noqa: BLE001
        return [("Modes — %s" % e, "mode", PENDING_MODE, "pending")]
    return [("%s  —  %s" % (name, file), "mode", status, "pending") for file, name in modes]


def title_extra_rows(mfr, assets_path, source):
    """PAD-2438: the Attract tab's items (and the accessibility and service menu options kept beside them) of the
    makers whose modes live in the title's own folder, a row a kind."""
    if not assets_path:
        return []
    from ..core import staged_modes
    named = {"attract": ("Attract: ", PENDING_ATTRACT), "access": ("Accessibility: ", PENDING_MODE),
             "play": ("Play options: ", PENDING_PLAY),
             "service": ("Service menu: ", PENDING_SERVICE_MENU)}
    try:
        extras = staged_modes.pending_extras(mfr, source, assets_path)
        off = {"folder": PENDING_MODE_FOLDER, "nowhere": PENDING_MODE_OFF}.get(
            staged_modes.goes(mfr, source, assets_path) if extras else "")
        return [(named[kind][0] + words, "program", off or named[kind][1], "pending") for kind, words in extras]
    except Exception as e:                              # noqa: BLE001
        return [("Attract: %s" % e, "program", PENDING_ATTRACT, "pending")]


# ----------------------------------------------------------------------
# the fingerprint (MainWindow._current_write_fingerprint)
# ----------------------------------------------------------------------
def _modes_fingerprint(assets_path):
    files = []
    try:
        from ..core import mode_groups, mode_notes, my_blocks
        from ..plugins.stern import mode_project, mode_write
        root = mode_project.modes_dir(assets_path) if assets_path else ""
        if root and os.path.isdir(root):
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames.sort()
                for name in sorted(filenames):
                    if mode_notes.is_notes_file(name) or mode_groups.is_groups_file(name) or my_blocks.is_library_file(name):
                        continue                    # PAD-2221, PAD-2264, PAD-2711: none reaches a card
                    p = os.path.join(dirpath, name)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    files.append((os.path.relpath(p, root), st.st_mtime_ns,
                                  st.st_size))
        gates = (mode_write.enabled(), mode_write.sound_enabled(),
                 mode_write.preview_on())
    except Exception:                                   # noqa: BLE001
        return None
    return (tuple(files), gates)


def fingerprint(window, assets_path, epoch, grow_on):
    """Cheap equality summary of everything that can change the list."""
    parts = [assets_path, epoch, grow_on]
    for name in ("pending_audio_assignments", "pending_video_assignments",
                 "pending_image_assignments"):
        getter = _window_getter(window, name)
        try:
            pend = getter(assets_path) if getter is not None else None
            parts.append(tuple(sorted((pend[1] or {}).items()))
                         if pend else ())
        except Exception:                               # noqa: BLE001
            parts.append(None)
    for name in ("_audio_changed_on_disk", "_video_changed_on_disk",
                 "_image_changed_on_disk"):
        val = _window_getter(window, name)
        parts.append(tuple(sorted(val)) if val else ())
    try:
        from ..core import text_manifest
        changed = text_manifest.changed(assets_path)
        parts.append(sorted((p, list(pairs)) for p, pairs in changed.items()))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        from ..plugins.stern import text_colors
        parts.append(sorted((p, sorted(per.items()))
                            for p, per in text_colors.load(assets_path).items()))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        from ..plugins.stern import text_layout
        parts.append(sorted(
            (p, sorted((t, sorted(e.items())) for t, e in per.items()))
            for p, per in text_layout.load(assets_path).items()))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        from ..plugins.stern import scene_edit
        parts.append(sorted((p, [sorted(op.items()) for op in ops])
                            for p, ops in scene_edit.load(assets_path).items()))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    parts.append(_modes_fingerprint(assets_path))
    parts.append(tuple(_left_out(getattr(window, "current_mfr", None), assets_path)))
    try:
        # PAD-2359: the modes in the title's own folder
        from ..core import staged_modes
        parts.append(staged_modes.fingerprint(getattr(window, "current_mfr", None)))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        # the Default Settings tab's rows
        from ..core import staged_changes
        parts.append(staged_changes.defaults_staged(assets_path))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        # PAD-444: the modes' own copies of clips
        from ..plugins.stern import clip_modes
        parts.append([sorted(r.items()) for r in clip_modes.records(assets_path)])
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        # PAD-446: the Video tab's random clips
        from ..plugins.stern import clip_variants
        parts.append(sorted((r, tuple(f)) for r, f
                            in clip_variants.load(assets_path).items()))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        # PAD-305: the project's color profile (the Color profile tab)
        from ..core import colour_profile
        parts.append(colour_profile.signature(assets_path))
        parts.append(colour_profile.asset_signature(assets_path))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        from ..plugins.stern import stock_modes
        parts.append(stock_modes.fingerprint(assets_path))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        # PAD-2440: the clips ticked Full frame
        from ..plugins.stern import clip_full_frame
        parts.append(sorted((clip_full_frame.load(assets_path) or {"": ""}).items()))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        # PAD-507: the score panel colours
        from ..plugins.stern import score_colours
        parts.append(sorted(score_colours.picks(assets_path).items()))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        # the Service menu tab's rows
        from ..plugins.stern import service_menu
        parts.append(service_menu.wanted(assets_path))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        # PAD-2684: the settings a Write puts on the card
        from . import write_settings
        parts.append(write_settings.staged(getattr(window, "current_mfr", None), assets_path))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        # PAD-2609: the project's own lamp colors
        from ..plugins.stern import accessibility
        parts.append(sorted(accessibility.load_lamp_colours(assets_path).items()))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    try:
        # PAD-1462: the themes' own pictures and color profiles (theme_rows)
        from ..plugins.stern import scene_variants
        sets = scene_variants.load(assets_path) or {}
        parts.append((sets.get("names"), repr(sorted((sets.get("scenes") or {}).items())),
                      sorted((n, sorted(p.items())) for n, p in (sets.get("images") or {}).items()),
                      sorted((n, sorted(r)) for n, r in (sets.get("colour") or {}).items()),
                      sorted((sets.get("music") or {}).items()), sorted(sets.get("video") or ()),
                      sorted((n, sorted(p.items())) for n, p in (sets.get("clips") or {}).items()),
                      _image_set_off(assets_path),
                      [(n, sorted(scene_variants.placed_pictures(assets_path, n)),       # PAD-2256
                        sorted(scene_variants.fitted_pictures(assets_path, n)),
                        repr(sorted(scene_variants.scene_looks(assets_path, n).items())))
                       for n in range(2, len(sets.get("names") or ()) + 1)]))
    except Exception:                                   # noqa: BLE001
        parts.append(None)
    from ..core import card_extras
    try:
        source_var = _window_getter(window, 'write_upd_var')
        source = source_var.get() if source_var is not None else ''
        try:
            st = os.stat(source)
            stamp = (st.st_size, st.st_mtime_ns)
        except OSError:
            stamp = None
        parts.append((source, stamp, card_extras.load(assets_path), card_extras.load_wifi(assets_path),
                      card_extras.load_buttons(assets_path)))
    except card_extras.ExtrasError:
        parts.append('invalid Extras configuration')
    return repr(parts)


def find_checksums_ancestor(path, max_levels=3):
    current = path
    for _ in range(max_levels):
        parent = os.path.dirname(current)
        if not parent or parent == current:
            return None
        if os.path.isfile(os.path.join(parent, ".checksums.md5")):
            return parent
        current = parent
    return None
