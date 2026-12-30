"""Replace Text tab: the editable on-screen strings from ``text/strings.tsv``
with an in-place editor.  Edits are saved straight to the manifest so the
Write step patches them into their scene files / the game program.

Ported from the Tk window's Replace Text section (``gui/main_window.py``
``_build_text_tab`` .. ``_refresh_scene_browser_text``, and the
``_TextReplaceDialog``).  The rules (Max, grows, filters, Replace
everywhere's plan) live in :mod:`..text_rules`; the Scenes window this tab
opens ("Show in Scenes…") is :mod:`..text_scenes`.

Page state (``text.*``):

  rows          one compact dict per manifest row, in manifest order:
                {o: original, n: new text, mx: Max cell, sc: Scene cell,
                 nm: scene Name, ed: edited, sf: a scene (.radium) row}
  view          the row indices the filters + sort show, in display order
  scene_options the Scene dropdown's values
  sel           the selected row index (None = nothing selected)
  orig, scene_note, budget_over, can_edit, sel_edited   the editor
  scanning, empty   the list's scanning state / empty-state message
  folder        the project folder the row mirrors
  sort          {col, desc}
Tk variables (exported to the run logic): search, status, new, budget,
apply_all, change_filter, scene_filter.
"""

import os
import re
import subprocess
import sys
import threading
import time

from .. import compat
from .. import game_filled
from .. import text_rules as R
from ..live_extract import LiveExtractMixin
from ..list_pick import ListPickMixin
from ..translate import TranslateTextMixin
from ..undo_steps import NONE, SavedSteps
from .base import TabService, rpc

EMPTY_NO_FOLDER = "Set the project folder on the Extract tab, then click Scan."
EMPTY_SCANNING = "Scanning for on-screen text…"
EMPTY_NONE = ("No editable on-screen text found in this folder.\n"
              "Run Extract first — it writes text/strings.tsv.")
EMPTY_CANCELLED = "Scan canceled — click Scan to try again."

#: Sortable columns: Tk's _text_sort_cfg ids, and whether each starts
#: descending (Max does).
#: Simon (2026-11-21): "another column (Probably audio, video, images and even text) to account for whether the
#: asset is original or custom (custom being an asset that isn't original but has been extracted from the current
#: card)" - Origin ("org"; core/asset_origin.py), as the Images tab's.
SORT_COLS = {"#0": False, "new": False, "max": True, "scene": False,
             "name": False, "in": False, "org": False, "mark": False}


def reveal_in_file_manager(path):
    """Open the native file manager on *path* (Tk ``_reveal_in_file_manager``):
    select a file on Windows / macOS, open its folder on Linux.  Raises on
    failure so the caller can say why."""
    from ...core import desktop
    path = os.path.abspath(path)
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    if sys.platform == "win32":
        if os.path.isfile(path):
            subprocess.Popen('explorer /select,"%s"' % os.path.normpath(path))
        else:
            os.startfile(folder)                    # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path] if os.path.isfile(path)
                         else ["open", folder])
    else:
        ok, err = desktop.open_path(folder)
        if not ok:
            raise RuntimeError(err)


class TextTab(LiveExtractMixin, ListPickMixin, TranslateTextMixin, SavedSteps, TabService):
    _u_label = "Replace Text"         # PAD-2618: Undo / Redo (undo_steps.py)
    ns = "text"
    key = "Replace Text"
    label = "Text"
    group = "Replace"
    icon = "text"
    exports = (
        "text_search_var", "text_status_var", "text_new_var",
        "text_budget_var", "text_apply_all_var", "text_change_filter_var",
        "text_scene_filter_var", "reveal_text_string",
        "_refresh_scene_browser_text", "_scan_text_strings",
        "_open_scene_browser", "open_scene_browser", "open_font_studio",
        "_open_font_studio", "_text_rows", "_text_scan_dir",
    )

    def __init__(self, window):
        super().__init__(window)
        self.text_search_var = self.var("search")
        self.text_status_var = self.var("status")
        self.text_new_var = self.var("new")
        self.text_budget_var = self.var("budget")
        self.text_apply_all_var = self.var("apply_all", "bool", False)
        self.text_change_filter_var = self.var("change_filter", value="All")
        self.text_scene_filter_var = self.var("scene_filter",
                                              value=R.SCENE_ALL)
        self._text_rows = []              # manifest dicts
        self._text_scan_dir = ""          # folder the rows were loaded from
        self._text_scan_id = 0
        self._scan_t0 = None
        self._current = None              # selected row index
        self._sort = ("#0", False)
        self._scene_choices = {}          # display -> path
        self._scene_displays = {}         # path -> display
        self._scene_names = {}            # {"rad::<card path>": name}
        self._assets_var = None           # write_assets_var, traced once
        self._suspend = 0                 # batch filter sets: one refresh
        self.text_search_var.trace_add("write", self._on_filter_var)
        self.text_change_filter_var.trace_add("write", self._on_filter_var)
        self.text_scene_filter_var.trace_add("write", self._on_filter_var)
        self.text_new_var.trace_add("write",
                                    lambda *_a: self._update_budget())
        from ..text_scenes import TextScenesService
        from ..text_fonts import TextFontsService
        self.scenes = TextScenesService(self)
        self.ctx.registry.service(self.scenes.ns, self.scenes)
        self.fonts = TextFontsService(self)
        self.ctx.registry.service(self.fonts.ns, self.fonts)
        self.set(rows=[], view=[], scene_options=[R.SCENE_ALL],
                 sel=None, orig="", scene_note="", budget_over=False,
                 can_edit=False, sel_edited=False, scanning=False,
                 empty=EMPTY_NO_FOLDER, folder="", sort={"col": "#0",
                                                        "desc": False},
                 total=0, edited=0, col_widths=self._saved_widths())
        self._u_dir = ""                  # the project folder the undo steps are of
        self._u_init()

    # ------------------------------------------------------------------
    # the project folder (shared; set on the Extract tab)
    # ------------------------------------------------------------------
    def _assets(self):
        var = self.window.write_assets_var
        if var is not self._assets_var:
            self._assets_var = var
            try:
                var.trace_add("write", lambda *_a: self._mirror_folder())
            except Exception:                        # noqa: BLE001
                pass
        return var

    def _assets_path(self):
        return (self._assets().get() or "").strip()

    def _mirror_folder(self):
        self.set(folder=self._assets_path())

    # ------------------------------------------------------------------
    # hooks
    # ------------------------------------------------------------------
    def on_manufacturer(self, mfr):
        # New mfr: drop any rows loaded for the previous one so a stale
        # manifest can't leak across a manufacturer switch.
        self._text_scan_id += 1
        self._scan_t0 = None
        self.tr_close()
        self._tr_offer(mfr)
        self._text_rows = []
        self._text_scan_dir = ""
        self._u_forget()
        # The Scenes window shows the previous project's scenes: close it
        # (nothing in it is unsaved).  Tk left both tool windows alone on a
        # switch, so a Fonts window holding an import that was fitted but
        # never applied stays open (closing it asks, as Tk's did); an empty
        # one closes with the Scenes window.
        self.scenes.close()
        if not self.fonts.has_pending():
            self.fonts.close(force=True)
        self._clear_edit_panel()
        self._refresh_list()
        # PAD-869: the scene actions only where there is a Scenes tab (not a
        # DMD game's, whose every line is the game program's)
        caps = getattr(mfr, "capabilities", None)
        self._rows_linked = bool(getattr(mfr, "text_rows_linked", False))
        self.set(scanning=False, empty=EMPTY_NO_FOLDER,
                 scenes=bool(getattr(caps, "scenes", False)
                             and not getattr(caps, "dmd_shades", False)))
        self._mirror_folder()

    def on_show(self):
        self._mirror_folder()
        self._maybe_rescan()

    def scenes_pictures_changed(self):
        """PAD-312: a picture's colour switch moved on another tab; the Scenes editor
        draws its scene again (the window registers tab services only, so this is how
        the other tabs reach the editor)."""
        self.scenes.pictures_changed()

    def scenes_lines_changed(self):
        """PAD-471: lines' colour switches moved from the Colors tab (Apply to all lines of
        text, or its Undo); a running game gets the scene on show again."""
        self.scenes.lines_changed()

    def on_close(self):
        self.tr_close()
        self.scenes.close()
        self.fonts.close(force=True)

    def _is_visible(self):
        return bool(getattr(self, "_visible", False))

    def _maybe_rescan(self):
        """Auto-load when the tab becomes visible and the folder has changed
        since the last scan."""
        mfr = self.mfr
        if mfr is None or not getattr(mfr.capabilities, "replace_text",
                                      False):
            return
        path = self._assets_path()
        if path and path != self._text_scan_dir:
            self._scan_text_strings()

    # cross-tab calls the run logic fans out ----------------------------
    def invalidate_asset_scans(self, rescan_visible=True):
        if rescan_visible and self._live_invalidate():      # PAD-2280
            return
        self._text_scan_dir = ""
        if rescan_visible and self.window.current_tab_key() == self.key:
            self._scan_text_strings()

    def reload_assets_tabs(self):
        # the window's invalidate pass already blanked the stamp; re-scan
        # every tab this manufacturer shows, like Tk's _rescan_all_assets_tabs
        self._text_scan_dir = ""
        if self._is_visible():
            self._scan_text_strings()

    def forget_reset(self, assets_dir, kinds):
        """PAD-569 Reset…: the Scenes and Fonts windows show what it resets (their undo
        history could put it back): they close.  Reset text edits leave no edit here."""
        self.scenes.close()
        self.fonts.close(force=True)
        if "text" in kinds:
            for r in self._text_rows:
                r["replacement"] = ""
            self._u_forget()

    def forget_project(self):
        """PAD-2343: the project goes back to an earlier state: nothing held here may be shown or written again."""
        self._u_forget()
        self.scenes.close()
        self.scenes._thist, self.scenes._tbatches = {}, []
        self.fonts.close(force=True)
        self.fonts._undo, self.fonts._pending = [], {}

    def refresh_after_revert(self):
        """The revert wiped the manifest: reload it if it had been scanned."""
        self._u_forget()
        if self._text_scan_dir:
            self._text_scan_dir = ""
            self._scan_text_strings()

    # ------------------------------------------------------------------
    # scanning
    # ------------------------------------------------------------------
    def _scan_text_strings(self):
        """Load ``text/strings.tsv`` from the project folder on a worker
        thread (a manifest on a slow share must not freeze the page)."""
        from ...core import text_manifest
        assets_path = self._assets_path()
        self._mirror_folder()
        self._text_scan_id += 1
        scan_id = self._text_scan_id
        if not assets_path or not os.path.isdir(assets_path):
            self._text_rows = []
            self._text_scan_dir = ""
            self._clear_edit_panel()
            self._refresh_list()
            self._end_scan(log=False)
            self.set(empty=EMPTY_NO_FOLDER)
            return

        mfr = self.mfr

        def _work():
            try:
                if mfr is not None:
                    mfr.ensure_text_manifest(assets_path)
            except Exception:                        # noqa: BLE001
                pass
            try:
                loaded, err = text_manifest.load(assets_path), None
            except Exception as e:                   # noqa: BLE001
                loaded, err = [], e
            # A project extracted before the tool measured which program
            # strings can take longer text carries no flag on any of them,
            # and one read before PAD-470 no modes: re-read them once from
            # the card it came from (best effort; the rows already show the
            # optimistic default). A Spike 3 project from before PAD-2732
            # has scene rows only: its game program's rows are added here.
            if err is None and loaded and getattr(mfr, "text_can_grow", True):
                try:
                    from ...plugins.stern import engine as _stern_engine
                    if (_stern_engine.program_text_needs_refresh(
                            assets_path, loaded)
                            and _stern_engine.refresh_program_text_flags(
                                assets_path)):
                        loaded = text_manifest.load(assets_path)
                except Exception:                    # noqa: BLE001
                    pass
            if self._text_scan_id != scan_id:
                return
            self.ctx.loop.post(self._populate_after_scan, loaded, err,
                               scan_id, assets_path)

        self._begin_scan()
        threading.Thread(target=_work, daemon=True,
                         name="text-scan").start()

    def _begin_scan(self):
        now = time.monotonic()
        if self._scan_t0 is not None:
            self.log("Text scan replaced after %.1f s by a newer scan."
                     % (now - self._scan_t0), "info")
        self._scan_t0 = now
        self.log("Text scan started.", "info")
        self.set(scanning=True, empty=EMPTY_SCANNING, view=[])

    def _end_scan(self, log=True):
        t0, self._scan_t0 = self._scan_t0, None
        if log and t0 is not None:
            self.log("Text scan finished in %.1f s."
                     % (time.monotonic() - t0), "info")
        self.set(scanning=False)

    @rpc
    def cancel_scan(self):
        """Cancel-button handler: drop the running scan's result and reset
        to idle with a blank list."""
        self._text_scan_id += 1
        t0, self._scan_t0 = self._scan_t0, None
        if t0 is not None:
            self.log("Text scan canceled after %.1f s."
                     % (time.monotonic() - t0), "info")
        self.set(scanning=False, view=[], empty=EMPTY_CANCELLED)
        return True

    def _populate_after_scan(self, loaded, err, scan_id, scan_dir):
        if self._text_scan_id != scan_id:
            return
        self._end_scan()
        if err is not None:
            compat.messagebox.showerror(
                "Couldn't read text",
                "Couldn't read the on-screen-text manifest:\n%s" % err)
        rows = []
        for r in loaded:
            rep = r["replacement"]
            if rep == r["original"]:
                rep = ""                    # rep == orig => unchanged
            row = {"path": r["path"], "original": r["original"],
                   "replacement": rep}
            if r.get("budget"):
                row["budget"] = r["budget"]
            for flag in ("grow", "fixed", "unused"):
                if r.get(flag):
                    row[flag] = True
            if r.get("modes"):
                row["modes"] = list(r["modes"])     # PAD-470: Shown in
            rows.append(row)
        self._text_rows = rows
        if not _same_folder(scan_dir, self._text_scan_dir):
            # New folder: its filters and scene names come off its own
            # sidecar (the names are the Images tab's group tags).
            from ...core import staged_changes
            staged = staged_changes.load(scan_dir)
            self._suspend += 1
            try:
                self.text_change_filter_var.set("All")
                val = staged.get("text_change_filter")
                if val in R.CHANGE_FILTER_VALUES:
                    self.text_change_filter_var.set(val)
                elif "text_changed_only" in staged:
                    self.text_change_filter_var.set(
                        "Changed" if staged["text_changed_only"] else "All")
                tags = staged.get("image_group_tags")
                self._scene_names = (
                    {str(k): str(v).strip()[:50] for k, v in tags.items()
                     if str(v).strip()} if isinstance(tags, dict) else {})
                _seed_names_from_library(
                    scan_dir,
                    {R.scene_key(r["path"]) for r in rows
                     if R.row_is_scene(r)},
                    self._scene_names)
                saved = staged.get("text_scene_filter")
                self.text_scene_filter_var.set(
                    saved if isinstance(saved, str) and saved
                    else R.SCENE_ALL)
            finally:
                self._suspend -= 1
        self._text_scan_dir = scan_dir
        if self._u_dir and _same_folder(scan_dir, self._u_dir):
            self._u_saw()
        else:
            self._u_dir = scan_dir
            self._u_reset()
        self._clear_edit_panel()
        self._refresh_list(rebuild_rows=True)
        hint = getattr(self.mfr, "text_empty_hint", "") or ""
        none = ("%s\n%s" % (EMPTY_NONE.split("\n")[0], hint) if hint
                else EMPTY_NONE)
        self.set(empty=none if not rows else "")
        # PAD-513: the scan may have read the card again (the program's node paths), and the
        # Scenes tab marks the boxes the game fills from that reading
        if getattr(self.scenes, "_filled_memo", None) is not None:
            self.scenes.text_edits_changed()
        want, self._reveal_after_scan = self._reveal_after_scan, ""
        if want:
            self._reveal_row(want)

    # ------------------------------------------------------------------
    # the list
    # ------------------------------------------------------------------
    def _scene_name(self, path):
        if not (path or "").lower().endswith(".radium"):
            return ""
        return self._scene_names.get(R.scene_key(path), "")

    def _row_view(self, r):
        out = {"o": r["original"], "n": R.shown_replacement(r["replacement"]),
               "mx": R.row_max_label(r), "sc": R.scene_label(r["path"]),
               "nm": self._scene_name(r["path"]), "ed": R.is_edited(r),
               "sf": R.row_is_scene(r)}
        # PAD-470: the game's own modes that show the line, and a mode's
        # own text for a line several of them show
        shown = R.shown_in(r)
        if shown:
            out["in"] = shown
        if R.row_part(r):
            out["pt"] = True
        elif self._has_parts(r):
            out["pa"] = True
        og = self._origin_word(r)
        if og:
            out["og"] = og
        mk = self._mark_of(self._key_of(r))
        if mk:
            out["mk"] = mk
        return out

    # -- a list opened from the Retheme map, and marks (PAD-2288) --------
    PICK_VARS = (("text_search_var", ""), ("text_change_filter_var", "All"), ("text_scene_filter_var", R.SCENE_ALL))

    def _pick_folder(self):
        return self._text_scan_dir

    def _pick_refresh(self):
        self._refresh_list(rebuild_rows=True)

    def _pick_landed(self):
        view = self.get("view") or []
        if view:
            self.select(view[0])
            self.set(focus_row=view[0])

    def _keys(self):
        """Each row's key for its mark, in the rows' order."""
        rows = self._text_rows
        got = getattr(self, "_keys_of", None)
        if got is None or got[0] is not rows or len(got[1]) != len(rows):
            from ...core import asset_marks
            keys = asset_marks.text_keys(rows)
            got = self._keys_of = (rows, keys, {id(r): k for r, k in zip(rows, keys)})
        return got

    def _key_of(self, r):
        return self._keys()[2].get(id(r), "")

    def _mark_keys(self, ids):
        keys = self._keys()[1]
        return [keys[i] for i in ids if isinstance(i, int) and 0 <= i < len(keys)]

    # Simon (2026-11-21): Origin - the official card's line, or custom
    def _origins(self):
        """The project's Origin record (cached in asset_origin), worked out once per list."""
        try:
            from ...core import asset_origin
            self._origin_info = (asset_origin.origins(self._text_scan_dir)
                                 if self._text_scan_dir else None)
        except Exception:                            # noqa: BLE001 - the rows go out without it
            self._origin_info = None
        return self._origin_info

    def _origin_word(self, r):
        """Original / Custom / None for row *r* (its source and its original words: strings.tsv's first two
        columns)."""
        info = getattr(self, "_origin_info", None)
        if not info:
            return None
        from ...core import asset_origin
        return asset_origin.text_origin_of(info, r["path"] or "", r["original"])

    def _has_parts(self, r):
        """Does the line of program row *r* have a row per mode below it?"""
        if R.row_is_scene(r) or R.row_part(r):
            return False
        rows = self._text_rows
        got = getattr(self, "_parts_of", None)
        if got is None or got[0] is not rows or got[1] != len(rows):
            from ...core.text_manifest import split_part
            lines = {(split_part(x["path"])[0], x["original"])
                     for x in rows if R.row_part(x)}
            got = self._parts_of = (rows, len(rows), lines)
        return (r["path"] or "", r["original"]) in got[2]

    def _rebuild_scene_menu(self):
        values, by_display = R.scene_menu(self._text_rows, self._scene_names)
        self._scene_choices = by_display
        self._scene_displays = {p: d for d, p in by_display.items()}
        self.set(scene_options=values)

    def _scene_selection(self):
        choice = (self.text_scene_filter_var.get() or "").strip()
        if not choice or choice == R.SCENE_ALL:
            return None
        if choice == R.SCENE_PROGRAM:
            return R.SCENE_PROGRAM
        return self._scene_choices.get(choice)

    def _on_filter_var(self, *_a):
        if not self._suspend:
            self._refresh_list()

    def _refresh_list(self, rebuild_rows=False, changed=None):
        """Apply the search box + the Show / Scene filters and the sort.
        *rebuild_rows* re-sends every row (a scan, a rename); *changed* is
        a list of row indices whose cells changed (an edit)."""
        if self._pick_gate():
            return
        self._rebuild_scene_menu()
        choice = (self.text_scene_filter_var.get() or "").strip()
        scene = self._scene_selection()
        if scene is None and choice and choice != R.SCENE_ALL:
            # A saved scene this folder doesn't have: fall back to All
            # rather than an inexplicably empty list.
            self._suspend += 1
            try:
                self.text_scene_filter_var.set(R.SCENE_ALL)
            finally:
                self._suspend -= 1
        rows = self._text_rows
        self._origins()
        if rows and self.get("empty") == EMPTY_CANCELLED:
            self.set(empty="")
        if rebuild_rows:
            self.set(rows=[self._row_view(r) for r in rows])
        elif changed:
            with self.row_batch("rows"):
                for i in changed:
                    if 0 <= i < len(rows):
                        self.set_item("rows", i, self._row_view(rows[i]))
        query = (self.text_search_var.get() or "").strip().lower()
        mode = self.text_change_filter_var.get()
        want_changed = (mode == "Changed") if mode in (
            "Changed", "Unchanged") else None
        total = len(rows)
        edited = sum(1 for r in rows if R.is_edited(r))
        col, desc = self._sort

        def _key(i):
            r = rows[i]
            if col == "new":
                return ((r["replacement"] or "").lower(),
                        r["original"].lower())
            if col == "max":
                return (R.row_budget(r),)
            if col == "scene":
                return (R.scene_label(r["path"]).lower(),
                        r["original"].lower())
            if col == "name":
                name = self._scene_name(r["path"])
                return (not name, name.lower(), r["original"].lower())
            if col == "org":
                return (self._origin_word(r) or "", r["original"].lower())
            if col == "mark":
                return (self._mark_sort(self._key_of(r)), r["original"].lower())
            if col == "in":
                shown = R.shown_in(r)
                return (not shown, shown.lower(), r["original"].lower(),
                        bool(R.row_part(r)))
            # a mode's own row right under its line's main row
            return (r["original"].lower(), bool(R.row_part(r)),
                    R.shown_in(r).lower())

        visible = [i for i, r in enumerate(rows)
                   if R.row_matches(r, query, want_changed, scene) and self._pick_ok(self._key_of(r))]
        visible.sort(key=_key, reverse=desc)
        shown = len(visible)
        if total == 0:
            status = ""
        else:
            extra = "  (%d shown)" % shown if shown != total else ""
            status = "%d string(s), %d edited%s" % (total, edited, extra)
            # A search the Show / Scene filter narrows (a scene picked
            # earlier is kept per folder) can come up empty while the
            # line is right there under All: say so, or the words look
            # missing from the Text tab altogether (PAD-1261).
            if query and (want_changed is not None or scene is not None):
                hidden = sum(1 for r in rows
                             if R.row_matches(r, query, None, None)) - shown
                if hidden > 0:
                    held = [n for n, on in (
                        ("Show: All", want_changed is not None),
                        ("Scene: All scenes", scene is not None)) if on]
                    status += "  %d more match%s with %s" % (
                        hidden, "" if hidden == 1 else "es",
                        " and ".join(held))
        self.text_status_var.set(status)
        self.set(view=visible, total=total, edited=edited,
                 sort={"col": col, "desc": desc})

    @rpc
    def sort_by(self, col):
        """Header click: sort on *col*, or flip the direction."""
        if col not in SORT_COLS:
            return False
        cur, desc = self._sort
        self._sort = (col, not desc) if col == cur else (col, SORT_COLS[col])
        self._refresh_list()
        return True

    @rpc
    def set_show(self, mode):
        """Show: All / Changed / Unchanged (persisted to the sidecar)."""
        if mode not in R.CHANGE_FILTER_VALUES:
            return False
        self.text_change_filter_var.set(mode)
        self._save_filters()
        return True

    @rpc
    def set_scene(self, display):
        """Scene: All / Game program / one scene (persisted)."""
        self.text_scene_filter_var.set(display or R.SCENE_ALL)
        self._save_filters()
        return True

    def _save_filters(self):
        """Tk ``_save_staged_changes``, the Text part: its two view filters
        are folder state like every other tab's."""
        from ...core import staged_changes
        assets_dir = self._assets_path()
        if not assets_dir or not os.path.isdir(assets_dir):
            return
        if not _same_folder(self._text_scan_dir, assets_dir):
            return
        data = staged_changes.load(assets_dir)
        data["text_change_filter"] = self.text_change_filter_var.get()
        data["text_scene_filter"] = self.text_scene_filter_var.get()
        staged_changes.save(assets_dir, data)
        cb = self.window.cb.get("on_folder_state_written")
        if cb is not None:
            cb(assets_dir)

    # ------------------------------------------------------------------
    # the editor
    # ------------------------------------------------------------------
    def _row(self, index):
        try:
            i = int(index)
        except (TypeError, ValueError):
            return None, None
        if 0 <= i < len(self._text_rows):
            return i, self._text_rows[i]
        return None, None

    @rpc
    def select(self, index):
        """A row was selected: fill the editor from it."""
        i, r = self._row(index)
        if r is None:
            return False
        self._current = i
        locked = self._locked(r)
        if locked:
            note = game_filled.locked_note(r["original"], self._text_rows, self._note_dir())
        elif R.row_is_scene(r):
            note = R.scene_note(r, self._scene_name(r["path"]))
        else:
            note = R.program_note(r)
            if self._names_a_box(r):
                note = R.BOX_NAME_NOTE + " " + note
        # Pre-fill with the current effective text so the user edits from
        # what's shown today.
        self.set(sel=i, orig=r["original"], scene_note=note, can_edit=True,
                 sel_edited=R.is_edited(r), locked=locked)
        self.text_new_var.set(r["replacement"] or r["original"])
        self._update_budget()
        return True

    def _clear_edit_panel(self):
        self._current = None
        self.text_new_var.set("")
        self.text_budget_var.set("")
        self.set(sel=None, orig="", scene_note="", can_edit=False,
                 budget_over=False, sel_edited=False, locked=False)

    def _update_budget(self):
        i, r = self._row(self._current)
        if r is None:
            self.text_budget_var.set("")
            self.set(budget_over=False)
            return
        text, over = R.budget_readout(r, self.text_new_var.get())
        self.text_budget_var.set(text)
        self.set(budget_over=over)

    @rpc
    def apply(self, new=None):
        """Apply (or Return in the New text box)."""
        if new is not None:
            self.text_new_var.set(new)
        i, r = self._row(self._current)
        if r is None:
            return False
        orig = r["original"]
        # PAD-1731: an emptied box blanks the line (Revert puts it back)
        new = R.blank_or(self.text_new_var.get(), orig)
        if new != orig and self._locked(r):
            compat.messagebox.showinfo("The game writes this line",
                                       game_filled.locked_note(orig, self._text_rows, self._note_dir()))
            return False
        if R.row_len(r, new) > R.row_budget(r):
            compat.messagebox.showwarning("Replacement too long",
                                          R.too_long_message(r, new))
            return False
        why = R.fill_in_message(r, new)
        if why:
            compat.messagebox.showwarning("Keep the game's fill-ins", why)
            return False
        eff = "" if new == orig else new
        if self._apply_all(r):
            # a scene line the game writes itself keeps its words (PAD-513)
            targets = [rr for rr in self._text_rows
                       if rr["original"] == orig and not R.row_part(rr)
                       and (rr is r or not eff or not self._locked(rr))]
        else:
            targets = [r]
        self._set_replacements([(rr, eff) for rr in targets])
        return True

    # -- Undo / Redo (PAD-2618, undo_steps.py): a step names its lines by their keys, so a new scan does not matter --
    def _u_forget(self):
        self._u_dir = ""
        self._u_reset()

    def _u_blocked(self):
        return bool(self.get("scanning")) or not self._text_scan_dir

    def _u_by_key(self):
        from ...core import asset_marks
        return dict(zip(asset_marks.text_keys(self._text_rows), range(len(self._text_rows))))

    def _u_picks(self):
        rows = self._text_rows
        if not any(r["replacement"] for r in rows):
            return {"text": {}}
        return {"text": {k: rows[i]["replacement"] for k, i in self._u_by_key().items() if rows[i]["replacement"]}}

    def _u_name(self, moved):
        lines = list(dict.fromkeys(k.split("\t")[1] for k in moved["text"]))
        return 'the text of "%s"' % R.ellipsize(lines[0]) if len(lines) == 1 else "the text of %d lines" % len(lines)

    def _u_rows(self, step):
        at = self._u_by_key()
        return {k: at[k] for k in step["slots"]["text"] if k in at}

    def _u_put(self, step, side):
        rows, moved = self._u_rows(step), step["slots"]["text"]
        self._set_replacements([(self._text_rows[i], "" if moved[k][side] is NONE else moved[k][side])
                                for k, i in rows.items()])
        i, r = self._row(self._current)
        if i in rows.values():
            self.text_new_var.set(r["replacement"] or r["original"])
            self._update_budget()

    def _u_keys(self, step):
        rows = sorted(self._u_rows(step).values())
        self.show_changed(rows)
        return rows

    def show_changed(self, keys, deed=None):
        """The rows (by number), in the list: the filters that hide them all cleared (an Undo's, and what an agent changed,
        PAD-2671). *keys* follows a row that has another number since. False: it is not in this project."""
        rows = self.get("rows") or []
        if deed and len(keys) == 1 and deed["label"]:
            from ..agent_watch import words
            if not (keys[0] < len(rows) and words(rows[keys[0]].get("o")) == deed["label"]):
                keys[:] = [i for i, r in enumerate(rows) if words(r.get("o")) == deed["label"]][:1]
        if keys and not set(keys).intersection(self.get("view") or []):
            self._show_all()
        return bool(keys)

    def _note_dir(self):
        """The project folder the rows came from, for :func:`.game_filled.locked_note` (its clip names)."""
        return self._text_scan_dir or self._assets_path()

    def _names_a_box(self, r):
        """Is program row *r* a word the game may also find a text box by (PAD-2336)?"""
        folder = self._note_dir()
        if not folder or not R.row_in_stern_program(r):
            return False
        from ...plugins.stern import scene_render
        return r["original"] in scene_render.box_names(folder)

    def _locked(self, r):
        """PAD-513 (DragonRR): a scene line every box of which the game writes as it plays
        (:mod:`..game_filled`): new words for it would never show, so they are refused."""
        return game_filled.is_locked(self._note_dir(), r)

    def _apply_all(self, r):
        """Does an edit of row *r* go to every row with its original? Never
        for one mode's own text (PAD-470): that row is that mode's alone, and
        the other modes' rows follow the line's main row by being left blank.
        Always for a manufacturer whose same-words rows are one name the
        programs pass each other (``text_rows_linked``, PAD-1734)."""
        return ((bool(self.text_apply_all_var.get()) or getattr(self, "_rows_linked", False))
                and not R.row_part(r))

    def _set_replacements(self, changes, note=""):
        """The one way an edit lands: set each ``(row, effective)``, save the
        manifest once, record history + log, refresh the list.  *note*: the one log line for a batch of
        thousands (PAD-2336), in place of a line each."""
        from ...core import history_log
        groups, order = {}, []
        index_of = {id(rr): n for n, rr in enumerate(self._text_rows)}
        touched = []
        for rr, eff in changes:
            prev = rr.get("replacement") or ""
            rr["replacement"] = eff
            touched.append(index_of.get(id(rr), -1))
            key = (rr["original"], eff)
            if key not in groups:
                groups[key] = {"prev": prev, "n": 0, "changed": False}
                order.append(key)
            groups[key]["n"] += 1
            if eff != prev:
                groups[key]["changed"] = True
        self._save_text_manifest()
        events = []
        for key in order:
            orig, eff = key
            g = groups[key]
            if not g["changed"]:
                continue
            copies = ("  (%d copies)" % g["n"]) if g["n"] > 1 else ""
            was = ('  (was: "%s")' % g["prev"]) if g["prev"] else ""
            events.append(
                ('text  "%s"  changed to: "%s"%s%s' % (orig, eff, was, copies))
                if eff else
                ('text  "%s"  reverted to original%s%s' % (orig, was, copies)))
            if eff and not note and not self._u_busy:        # (an Undo says it in one line of its own)
                self.log('Replace Text: "%s" → "%s"%s'
                         % (R.ellipsize(orig),
                            R.ellipsize(R.shown_replacement(eff)),
                            " (%d copies)" % g["n"] if g["n"] > 1 else ""),
                         "info")
        if note:
            self.log(note, "info")
        if events:
            history_log.record(self._text_scan_dir, events)
        self._refresh_list(changed=touched)
        i, r = self._row(self._current)
        if r is not None:
            self.set(sel_edited=R.is_edited(r))
        self._update_budget()

    @rpc
    def revert(self):
        """Revert the selected string (and same-text siblings when 'apply to
        every scene' is ticked) back to its original."""
        i, r = self._row(self._current)
        if r is None:
            return False
        orig = r["original"]
        prev = r.get("replacement") or ""
        if self._apply_all(r):
            targets = [(n, rr) for n, rr in enumerate(self._text_rows)
                       if rr["original"] == orig and not R.row_part(rr)]
        else:
            targets = [(i, r)]
        for _n, rr in targets:
            rr["replacement"] = ""
        self._save_text_manifest()
        if prev:
            from ...core import history_log
            history_log.record(
                self._text_scan_dir,
                'text  "%s"  reverted to original  (was: "%s")%s'
                % (orig, prev,
                   "  (%d copies)" % len(targets) if len(targets) > 1 else ""))
        self.log('Replace Text: reverted "%s"%s'
                 % (R.ellipsize(orig),
                    " (%d copies)" % len(targets) if len(targets) > 1 else ""),
                 "info")
        self.text_new_var.set(orig)
        self._refresh_list(changed=[n for n, _rr in targets])
        self.set(sel_edited=False)
        self._update_budget()
        return True

    @rpc
    def clear_all(self):
        """Clear all edits (asks first)."""
        n_edited = sum(1 for r in self._text_rows if r["replacement"])
        if not n_edited:
            return False
        if not compat.messagebox.askyesno(
                "Clear all edits",
                "Remove every on-screen-text edit and restore the originals?"):
            return False
        changed = [n for n, r in enumerate(self._text_rows)
                   if r["replacement"]]
        for r in self._text_rows:
            r["replacement"] = ""
        self._save_text_manifest()
        self.log("Replace Text: cleared all %d edit(s)" % n_edited, "info")
        self._refresh_list(changed=changed)
        i, r = self._row(self._current)
        if r is not None:
            self.text_new_var.set(r["original"])
            self.set(sel_edited=False)
        self._update_budget()
        return True

    # ------------------------------------------------------------------
    # Save edits to a file / Load edits from a file (PAD-300)
    # ------------------------------------------------------------------
    @rpc
    def settings_save(self):
        """Every text edit (the new text, not the scene files) in one small
        file.  Returns its path, or None."""
        from ...core import tab_settings as TS
        n = sum(1 for r in self._text_rows if R.is_edited(r))
        if not n:
            compat.messagebox.showinfo("Save text edits",
                                       "There are no text edits to save yet.")
            return None
        stem = re.sub(r'[\\/:*?"<>|]+', "_", "%s text edits" % (
            os.path.basename(os.path.normpath(self._text_scan_dir))
            or "project"))
        path = self.window.ask_save(
            "text_settings_file", "Save text edits to a file",
            initialfile=stem + ".json",
            filetypes=[("PAD text settings", "*.json")],
            defaultextension=".json")
        if not path:
            return None
        try:
            n = TS.export_text(self._text_rows, path)
        except OSError as e:
            compat.messagebox.showerror("Save text edits", str(e))
            return None
        self.log("Replace Text: saved %d edit(s) to %s" % (n, path), "info")
        return path

    @rpc
    def settings_load(self, path=None):
        """Put the edits in a saved file onto the same strings of this card
        (a string the file changes takes the file's text).  Returns the
        count loaded, or None."""
        from ...core import tab_settings as TS
        title = "Load text edits"
        if not self._text_rows:
            compat.messagebox.showinfo(title,
                                       "Scan a project folder on this tab "
                                       "first.")
            return None
        if not path:
            path = self.window.ask_open(
                "text_settings_file", "Load text edits from a file",
                filetypes=[("PAD text settings", "*.json"),
                           ("All files", "*.*")])
        if not path:
            return None
        name = os.path.basename(path)
        try:
            pairs, missing = TS.match_text(TS.read(path, "text"),
                                           self._text_rows)
        except (TS.TabSettingsError, OSError) as e:
            compat.messagebox.showinfo(title, str(e))
            return None
        fits = [(r, new) for r, new in pairs
                if R.row_len(r, new) <= R.row_budget(r)]
        long_ = len(pairs) - len(fits)
        if not fits:
            compat.messagebox.showinfo(
                title, "None of the edits in %s fit a string on this card, "
                "so nothing was loaded." % name)
            return None
        clash = [r for r, new in fits
                 if R.is_edited(r) and r["replacement"] != new]
        if clash and not compat.messagebox.askyesno(
                title, "%d of the strings in this file %s a different edit "
                "here already. Loading puts the file's text in their place. "
                "Go ahead?" % (len(clash),
                               "has" if len(clash) == 1 else "have")):
            return None
        self._set_replacements(
            [(r, "" if new == r["original"] else new) for r, new in fits])
        words = "Loaded %d text edit%s from %s." % (
            len(fits), "" if len(fits) == 1 else "s", name)
        if missing:
            words += (" %d of them %s not on this card and %s left out."
                      % (len(missing), "is" if len(missing) == 1 else "are",
                         "was" if len(missing) == 1 else "were"))
        if long_:
            words += (" %d of them %s too long for this card's string and %s left "
                      "out." % (long_, "is" if long_ == 1 else "are",
                                "was" if long_ == 1 else "were"))
        self.log("Replace Text: " + words, "info")
        compat.messagebox.showinfo(title, words)
        return len(fits)

    def _save_text_manifest(self):
        """Persist the full row set to text/strings.tsv (the manifest is the
        model: Write re-reads it).  Returns the edited-string count."""
        from ...core import text_manifest
        if not self._text_scan_dir:
            return 0
        try:
            text_manifest.save(self._text_scan_dir, self._text_rows)
            self._u_saved()
            cb = self.window.cb.get("on_folder_state_written")
            if cb is not None:
                cb(self._text_scan_dir)
        except Exception as e:                       # noqa: BLE001
            compat.messagebox.showerror(
                "Couldn't save",
                "Couldn't write the on-screen-text manifest:\n%s" % e)
            return 0
        self._refresh_scene_browser_text()
        return sum(1 for r in self._text_rows if R.is_edited(r))

    def _refresh_scene_browser_text(self):
        """Keep an open Scenes window in step with an edit here."""
        try:
            if self.scenes.is_open() and _same_folder(
                    self.scenes.assets_dir, self._text_scan_dir):
                self.scenes.text_edits_changed()
        except Exception:                            # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    # Replace everywhere…
    # ------------------------------------------------------------------
    @rpc
    def replace_open(self, index=None):
        """Open the Find / Replace dialog: returns its pre-fill, or None
        (after saying why) when there is nothing to search."""
        if not self._text_rows:
            compat.messagebox.showinfo(
                "Replace everywhere",
                "Scan the project folder first — there are no strings to "
                "search yet.")
            return None
        find, repl = "", ""
        if index is None:
            index = self._current
        i, r = self._row(index)
        if r is not None:
            typed = (self.text_new_var.get() if i == self._current
                     else (r["replacement"] or ""))
            pair = R.split_edit(r["original"], typed)
            if pair is None and r["replacement"]:
                pair = R.split_edit(r["original"], r["replacement"])
            if pair is not None:
                find, repl = pair
            else:
                find = r["original"]
        return {"find": find, "repl": repl}

    MAX_LISTED = 200

    def _replace_plan(self, find, repl, case):
        """Replace everywhere's plan without the scene lines the game writes itself (PAD-513),
        and how many those were."""
        plan = R.replace_plan(self._text_rows, find or "", repl or "", bool(case))
        keep = [p for p in plan if p["new"] == p["row"]["original"] or not self._locked(p["row"])]
        return keep, len(plan) - len(keep)

    @rpc
    def replace_plan(self, find, repl, case=True):
        """The dialog's live readout: count line, Apply enable, misfits."""
        plan, locked = self._replace_plan(find, repl, case)
        fits = [p for p in plan if p["fits"]]
        n, m = len(fits), len(plan)
        already = sum(1 for p in fits
                      if p["row"].get("replacement")
                      and p["row"]["replacement"] != p["new"])
        if not find:
            text = "Type the word to look for."
        else:
            text = "%d of %d matching rows fit" % (n, m)
            if m and n < m:
                text += " — %d listed below would not, and will be skipped" \
                        % (m - n)
            if already:
                text += " (%d already edited: their edit is replaced)" \
                        % already
            if locked:
                text += "; %d line(s) the game writes itself are left as they are" \
                        % locked
        misfits = [p for p in plan if not p["fits"]]
        rows = [{"o": p["row"]["original"], "n": p["new"],
                 "b": R.row_len(p["row"], p["new"]),
                 "mx": R.row_max_label(p["row"]),
                 "sc": R.scene_label(p["row"]["path"])}
                for p in misfits[:self.MAX_LISTED]]
        return {"text": text, "can_apply": bool(n), "misfits": rows,
                "more": max(0, len(misfits) - self.MAX_LISTED)}

    @rpc
    def replace_apply(self, find, repl, case=True):
        """Apply: land every fitting row through the per-row path, then name
        the skipped rows.  Returns ``{applied, skipped}`` or None."""
        plan, _locked = self._replace_plan(find, repl, case)
        fits = [p for p in plan if p["fits"]]
        if not fits:
            return None
        skipped = [p for p in plan if not p["fits"]]
        self._set_replacements(
            [(p["row"], "" if p["new"] == p["row"]["original"]
              else p["new"]) for p in fits])
        i, r = self._row(self._current)
        if r is not None:
            self.text_new_var.set(r["replacement"] or r["original"])
        if skipped:
            lines = []
            for p in skipped[:12]:
                lines.append("• %s → %s  (%d bytes, Max %d)" % (
                    p["row"]["original"], p["new"],
                    R.row_len(p["row"], p["new"]),
                    R.row_budget(p["row"])))
            if len(skipped) > 12:
                lines.append("… and %d more" % (len(skipped) - 12))
            compat.messagebox.showinfo(
                "Replace everywhere",
                "%d row(s) changed. %d row(s) were skipped because the new "
                "text would not fit their Max — shorten those by hand:\n\n%s"
                % (len(fits), len(skipped), "\n".join(lines)))
        return {"applied": len(fits), "skipped": len(skipped)}

    # ------------------------------------------------------------------
    # scene names
    # ------------------------------------------------------------------
    @rpc
    def rename_prompt(self, index=None):
        """Right-click → Name this scene…: what the name dialog asks, or
        None (after saying why) for a game-program row."""
        i, r = self._row(self._current if index is None else index)
        if r is None:
            return None
        path = r["path"] or ""
        if not path.lower().endswith(".radium"):
            compat.messagebox.showinfo(
                "Name this scene",
                "This is a game-program string — the game code draws it at "
                "runtime, so there's no scene file to name.")
            return None
        return {"index": i,
                "prompt": "A name for the scene %s\n(blank clears it):"
                          % R.scene_label(path),
                "value": self._scene_names.get(R.scene_key(path), "")}

    @rpc
    def set_scene_name(self, index, name):
        """Store (or clear, on a blank name) a scene's friendly name in the
        folder's sidecar, the same store the Images tab's group names use."""
        i, r = self._row(index)
        if r is None or not R.row_is_scene(r):
            return False
        name = " ".join((name or "").split())[:50]
        self._set_scene_name(R.scene_key(r["path"]), name)
        return True

    def _set_scene_name(self, key, name):
        from ...core import staged_changes
        was = self._scene_selection()
        if name:
            self._scene_names[key] = name
        else:
            self._scene_names.pop(key, None)
        scan_dir = self._text_scan_dir
        if scan_dir and os.path.isdir(scan_dir):
            data = staged_changes.load(scan_dir)
            tags = {str(k): str(v) for k, v in
                    (data.get("image_group_tags") or {}).items()
                    if str(v).strip()}
            if name:
                tags[key] = name
            else:
                tags.pop(key, None)
            data["image_group_tags"] = tags
            staged_changes.save(scan_dir, data)
            # Mirror into the per-card library, exactly as the Images tab's
            # rename does, so a fresh extract of the same card keeps it.
            try:
                from ...core import tag_library
                known = {R.scene_key(r["path"]) for r in self._text_rows
                         if R.row_is_scene(r)}
                known |= set(tags)
                tag_library.remember(scan_dir, tags, known)
            except Exception:                        # noqa: BLE001
                pass
            self._images_follow(scan_dir, tags)
        self._rebuild_scene_menu()
        # A rename rewrites the scene's own dropdown entry: follow it, so
        # filtering to a scene and naming it doesn't drop the filter.
        self._suspend += 1
        try:
            if was and was != R.SCENE_PROGRAM:
                display = self._scene_displays.get(was)
                if display and display != self.text_scene_filter_var.get():
                    self.text_scene_filter_var.set(display)
        finally:
            self._suspend -= 1
        self._refresh_list(rebuild_rows=True)

    def _images_follow(self, scan_dir, tags):
        """Tk ``_text_set_scene_name``: when the Images tab is on the same
        folder, its in-memory group names take the new set and its list
        redraws.  Without this its next sidecar save (any pick, any filter
        change) writes its stale names over ``image_group_tags`` and the
        name given here is lost again."""
        images = self.window.service("images")
        if images is None:
            return
        try:
            hook = getattr(images, "scene_names_changed", None)
            if hook is not None:
                hook(scan_dir, dict(tags))
                return
            if not _same_folder(getattr(images, "_scan_dir", ""), scan_dir):
                return
            images._group_tags = dict(tags)
            refresh = getattr(images, "_refresh_image_list", None)
            if refresh is not None:
                refresh()
        except Exception:                            # noqa: BLE001
            import logging
            logging.getLogger(__name__).exception("images scene names")

    # ------------------------------------------------------------------
    # column widths (dragged on the page; kept in settings.json under the
    # Tk tree's key and column ids, so the two versions share them)
    # ------------------------------------------------------------------
    _WIDTHS_KEY = "text"
    #: page column key -> Tk Treeview column id
    _WIDTH_IDS = {"o": "#0", "n": "new", "mx": "max", "sc": "scene",
                  "org": "org", "mk": "mark", "nm": "name"}

    def _all_widths(self):
        s = getattr(self.app, "_settings", None) if self.app else None
        widths = (s or {}).get("column_widths")
        if not isinstance(widths, dict):
            widths = dict(self.window.cb.get("initial_column_widths") or {})
        return widths

    def _saved_widths(self):
        """The saved widths as the page's column keys."""
        try:
            got = self._all_widths().get(self._WIDTHS_KEY) or {}
        except Exception:                            # noqa: BLE001
            got = {}
        out = {}
        for key, tk_id in self._WIDTH_IDS.items():
            v = got.get(tk_id) if isinstance(got, dict) else None
            if isinstance(v, (int, float)) and 20 <= v <= 4000:
                out[key] = int(v)
        return out

    @rpc
    def save_widths(self, widths):
        """The page's Table dragged a column edge: keep every width it
        reports (the last column takes what is left, as Tk's did)."""
        clean = {}
        for key, v in (widths or {}).items():
            tk_id = self._WIDTH_IDS.get(str(key))
            if tk_id and isinstance(v, (int, float)) and 20 <= v <= 4000:
                clean[tk_id] = int(v)
        allw = dict(self._all_widths())
        allw[self._WIDTHS_KEY] = clean
        self.set(col_widths={k: clean[t] for k, t in self._WIDTH_IDS.items()
                             if t in clean})
        cb = self.window.cb.get("on_column_widths_change")
        if cb is not None:
            cb(allw)
        return True

    # ------------------------------------------------------------------
    # the Scenes window
    # ------------------------------------------------------------------
    @rpc
    def show_in_scene(self, index=None):
        """Open the Scenes window on the scene that draws the row, with the
        line picked out."""
        i, r = self._row(self._current if index is None else index)
        if r is None:
            compat.messagebox.showinfo(
                "Scenes",
                "Pick a line of text first — the Scenes tab then opens on "
                "the scene that draws it.")
            return False
        search = None
        if not R.row_is_scene(r):
            # PAD-485: the game fills its line into a text box on one of its
            # screens; that box's own words are a stand-in reading the same
            hits = R.stand_in_rows(self._text_rows, r)
            pick = None if hits else self._mode_screen(r)
            if pick is not None:
                scene_dir, focus, search, node = pick
                return self._open_scene_browser(preselect_dir=scene_dir,
                                                focus_text=focus, search=search,
                                                focus_path=node)
            if not hits:
                why = ("This is a game-program string. The game puts it into "
                       "a text box on one of its screens as it runs, and no "
                       "screen's own text reads the same, so there's no "
                       "screen to show. (It still writes to the card like "
                       "any other text edit.)")
                if (R.row_part(r) or r.get("modes")) and \
                        not self._mode_scenes_known():
                    why = ("This is a game-program string. The game puts it "
                           "into a text box on a screen of %s, and which "
                           "screens those are is read from the card this "
                           "project was extracted from, which isn't where it "
                           "was. Put the card back, or extract it again, and "
                           "press Scan." % R.shown_in(r))
                compat.messagebox.showinfo("Scenes", why)
                return False
            dirs = {h["path"].replace("\\", "/").rsplit("/", 1)[0]
                    for h in hits}
            r = hits[0]
            if len(dirs) > 1:
                # several screens hold it: the search lists them all
                search = R.stand_in_words(r["original"], True)
        scene_dir = (r["path"] or "").replace("\\", "/").rsplit("/", 1)[0]
        if not scene_dir:
            compat.messagebox.showinfo(
                "Scenes", "This string isn't recorded against a scene file.")
            return False
        return self._open_scene_browser(preselect_dir=scene_dir,
                                        focus_text=r["original"],
                                        search=search)

    def _mode_scenes_known(self):
        """Has this project's card been read for the screens each mode names
        (PAD-485)?"""
        try:
            from ...plugins.stern import engine
            return bool(engine.program_mode_scenes(self._assets_path()))
        except Exception:                            # noqa: BLE001
            return False

    def _mode_screen(self, r):
        """PAD-485: for game-program row *r* whose words no screen holds, a screen of a
        mode that shows it (the Shown in column), as ``(scene dir, line to pick or None,
        search, node path or None)``, or None.  The screens each mode names come from the
        card's game program (``engine.program_mode_scenes``), and so do the text boxes it
        names with each (``program_mode_boxes``: the battle vs Gigan's init names its award
        screen with ``Award_Textbox.Title_Instance`` first, then ``Award_Textbox2``'s, and
        the emulator drew GIGAN AWARD in the first, the top one); among those, the one named
        first, else among the screen's boxes the one sharing most of the line's words in
        its own words, its name and its group's (the Heisei card's KAIJU AWARD: AWARD).
        With several screens of that mode, *search* is the mode's name, which the Scenes
        search lists them by."""
        part = R.row_part(r)
        modes = [part] if part else list(r.get("modes") or ())
        assets = self._assets_path()
        if not modes or not assets:
            return None
        try:
            from ...plugins.stern import engine, scene_render
            by_mode = engine.program_mode_scenes(assets)
            boxes = engine.program_mode_boxes(assets)
            layouts = scene_render.load_layouts(assets) or {}
        except Exception:                            # noqa: BLE001
            return None
        card_of = {card.replace("\\", "/").rsplit("/", 1)[0]: card for card in layouts}
        index = R.scene_dir_index(card_of)
        lines = {}                                   # scene dir -> its rows' words
        for s in self._text_rows:
            if R.row_is_scene(s):
                d = s["path"].replace("\\", "/").rsplit("/", 1)[0]
                lines.setdefault(d, {}).setdefault(
                    R.stand_in_words(s["original"]), s["original"])
        best = None
        for cls in modes:
            keys = [k for k in by_mode.get(cls) or () if k in index]
            dirs = [index[k] for k in keys]
            for key, d in zip(keys, dirs):
                lay = layouts.get(card_of[d]) or {}
                groups = lay.get("groups") or []
                named = (boxes.get(cls) or {}).get(key) or []
                for t in lay.get("texts") or ():
                    g = t.get("group")
                    group = groups[g] if isinstance(g, int) and 0 <= g < len(groups) \
                        else ""
                    path = "%s.%s" % (group, t.get("name")) if group else t.get("name")
                    # a box the game names with the screen beats every other, the one it
                    # names first the rest
                    rank = 0
                    for i, p in enumerate(named):
                        if p in (path, t.get("name")):
                            rank = len(named) - i
                            break
                    focus = (lines.get(d) or {}).get(R.stand_in_words(t.get("text")))
                    score = R.box_score(r["original"], t.get("text"), t.get("name"),
                                        group) if focus else 0
                    if best is None or (rank, score) > best[0]:
                        best = ((rank, score), d, focus if score or rank else None,
                                R.mode_label(cls) if len(dirs) > 1 else None,
                                path if rank else None)
        return best[1:] if best else None

    def _open_scene_browser(self, preselect_rel=None, preselect_video=None,
                            preselect_dir=None, focus_text=None, search=None,
                            focus_path=None):
        """Tk ``_open_scene_browser``: the Scenes window, optionally on the
        scene holding an Images row / a Video row / a scene directory, with
        *search* in its search box, and the layer at dotted *focus_path*
        picked."""
        assets = self._assets_path()
        if not assets or not os.path.isdir(assets):
            compat.messagebox.showinfo(
                "Scenes", "Pick your extracted project folder first (Extract "
                          "tab) — the Scenes tab works on an extracted "
                          "Stern Spike 2 card.")
            return False
        return self.scenes.open(assets, preselect_rel=preselect_rel,
                                preselect_video=preselect_video,
                                preselect_dir=preselect_dir,
                                focus_text=focus_text, search=search,
                                focus_path=focus_path)

    def open_scene_browser(self, assets=None, preselect=None, focus_text=None,
                           preselect_rel=None, preselect_video=None,
                           preselect_dir=None):
        """``scene_browser.open_scene_browser`` for the other tabs: the
        Scenes window on *assets* (default: the project folder).  The page
        shows it wherever ``ScenesWindow`` (js/tabs/text_scenes.js) is
        rendered."""
        assets = assets or self._assets_path()
        if not assets or not os.path.isdir(assets):
            return self._open_scene_browser()      # says why
        return self.scenes.open(assets, preselect_rel=preselect_rel,
                                preselect_video=preselect_video,
                                preselect_dir=preselect_dir or preselect,
                                focus_text=focus_text)

    def open_font_studio(self, assets=None, preselect=None,
                         preselect_rel=None):
        """``font_studio.open_font_studio`` for the other tabs and the Scenes
        window: the Fonts window on *assets* (default: the project folder),
        optionally on font *preselect* (a table key) or the font owning the
        glyph slice at Images-tab row *preselect_rel*."""
        assets = assets or self._assets_path()
        if not assets or not os.path.isdir(assets):
            compat.messagebox.showinfo(
                "Fonts", "Pick your extracted project folder first (Extract "
                         "tab) — the Fonts window works on an extracted "
                         "Stern Spike 2 card.")
            return False
        return self.fonts.open(assets, preselect=preselect,
                               preselect_rel=preselect_rel)

    def _open_font_studio(self, preselect_rel=None):
        return self.open_font_studio(preselect_rel=preselect_rel)

    #: the row Find anything (PAD-2546) asked for while the list was still being read
    _reveal_after_scan = ""

    def reveal_text_row(self, key):
        """Find anything: open this tab on one row, by its asset_marks.text_keys key. The filters stay when they show it."""
        self.window.select_tab(self.ns)
        if self._scan_t0 is not None:
            self._reveal_after_scan = key
            return True
        self._reveal_after_scan = ""
        return self._reveal_row(key)

    def _reveal_row(self, key):
        from ...core import asset_marks
        try:
            i = asset_marks.text_keys(self._text_rows).index(key)
        except ValueError:
            return False
        self._pick_reveal(key)
        if i not in (self.get("view") or []):
            self._show_all()
        return bool(self.select(i))

    def _show_all(self):
        """Every row in the list: the search and both filters cleared."""
        self._suspend += 1
        try:
            self.text_change_filter_var.set("All")
            self.text_scene_filter_var.set(R.SCENE_ALL)
            self.text_search_var.set("")
        finally:
            self._suspend -= 1
        self._refresh_list()

    def reveal_text_string(self, text, scene_dir=None, program=False):
        """Scenes window: find one display string on this tab (clearing any
        filter that would hide it) and land on its row; with *scene_dir*, the
        row from that scene when it has one (PAD-384); with *program*, the
        game-program row first (PAD-485: the line the game fills a scene's
        box with).  A scene's line breaks
        are spaces in this tab's rows (text_manifest.escape_cell), and the
        search box would drop them (DragonRR: "JET JAGUARVS.MEGALON").  A
        scene re-read off a card built with this tab's edits draws the NEW
        words, so a row whose replacement is *text* is found too, and the
        search is set to that row's original (DragonRR: a changed line was
        not found at all)."""
        from ...core import text_manifest
        text = text_manifest.escape_cell(text or "")
        self.window.select_tab(self.ns)
        if not self._text_rows and self._text_scan_dir == "":
            self._scan_text_strings()
        rows = self._text_rows

        def flat(s):
            # a typed line break is "\n" in the replacement column
            return text_manifest.escape_cell((s or "").replace("\\n", "\n"))

        by_orig = [i for i, r in enumerate(rows) if r["original"] == text]
        by_rep = [i for i, r in enumerate(rows)
                  if r["replacement"] and flat(r["replacement"]) == text]
        hits = by_orig + [i for i in by_rep if i not in by_orig]
        if program:
            hits = [i for i in hits if not R.row_is_scene(rows[i])
                    and not R.row_part(rows[i])] + hits
        if scene_dir:
            want = scene_dir.replace("\\", "/").rstrip("/")
            hits = [i for i in hits if (rows[i]["path"] or "").replace(
                "\\", "/").rsplit("/", 1)[0] == want] + hits
        self._pick_reveal()
        self._suspend += 1
        try:
            self.text_change_filter_var.set("All")
            self.text_scene_filter_var.set(R.SCENE_ALL)
            self.text_search_var.set(rows[hits[0]]["original"] if hits else text)
        finally:
            self._suspend -= 1
        self._refresh_list()
        if not hits:
            return False
        self.select(hits[0])
        self.set(focus_row=hits[0])
        return True

    def reveal_mode_lines(self, label):
        """Scenes window (PAD-485): list the game-program lines a mode shows,
        by its name in the Shown in column (the search ``in:<name>``), for a
        box the game fills in as that mode plays."""
        self.window.select_tab(self.ns)
        if not self._text_rows and self._text_scan_dir == "":
            self._scan_text_strings()
        self._pick_reveal()
        self._suspend += 1
        try:
            self.text_change_filter_var.set("All")
            self.text_scene_filter_var.set(R.SCENE_PROGRAM)
            self.text_search_var.set(R.SEARCH_IN + (label or ""))
        finally:
            self._suspend -= 1
        self._refresh_list()
        return True

    def set_scene_words(self, assets, card, original, new):
        """The Scenes editor's Words box (DragonRR, PAD-468): *new* words for the line of
        scene *card* whose manifest original is *original* (every row of that scene with
        these words: the preview draws one replacement per line of words).  ``None`` or the
        original puts the game's words back.  The edit lands here, as an Apply on this tab
        would, so the two never hold different copies of the manifest.  Returns True, False
        after saying why (too long), or None when the scene has no such line."""
        if not _same_folder(assets, self._text_scan_dir):
            # this tab has not read the project's text yet (or read another folder's): read
            # it now, as a scan would
            from ...core import text_manifest
            try:
                loaded = text_manifest.load(assets)
            except Exception:                        # noqa: BLE001
                return None
            self._text_scan_id += 1
            self._populate_after_scan(loaded, None, self._text_scan_id, assets)
        rows = [r for r in self._text_rows
                if r["path"] == card and r["original"] == original]
        if not rows:
            return None
        new = original if new is None else new
        if new != original and self._locked(rows[0]):
            compat.messagebox.showinfo("The game writes this line",
                                       game_filled.locked_note(original, self._text_rows, self._note_dir()))
            return False
        if R.row_len(rows[0], new) > R.row_budget(rows[0]):
            compat.messagebox.showwarning("Replacement too long",
                                          R.too_long_message(rows[0], new))
            return False
        eff = "" if new == original else new
        self._set_replacements([(r, eff) for r in rows])
        return True

    @rpc
    def open_folder(self):
        """Click on the project folder: open it in the file manager, or say
        plainly why there's nothing to open."""
        path = self._assets_path()
        if not path:
            compat.messagebox.showinfo(
                "Open folder",
                "No project folder yet — set it on the Extract tab.")
            return False
        if not os.path.exists(path):
            compat.messagebox.showinfo(
                "Open folder", "This folder doesn't exist yet:\n%s" % path)
            return False
        try:
            reveal_in_file_manager(path)
        except Exception as e:                       # noqa: BLE001
            compat.messagebox.showwarning(
                "Couldn't open file manager",
                "Couldn't reveal this file:\n%s\n\n%s" % (path, e))
            return False
        return True

    @rpc
    def scan(self):
        """The Scan button."""
        self._scan_text_strings()
        return True

    # ------------------------------------------------------------------
    # PAD-2280: the list while the Extract still runs (live_extract.py).
    # The text is one file, whole when the tab opens.
    # ------------------------------------------------------------------
    LIVE_KIND = "text"

    def _live_path(self):
        return self._assets_path()

    def _live_dir(self):
        return self._text_scan_dir

    def _live_set_dir(self, value):
        self._text_scan_dir = value

    def _live_scan(self):
        self._scan_text_strings()

    def _live_has(self, rel):
        return True

    def _live_again(self, reload=False):
        """Nothing the rest of the run does changes the text: it stays."""


def _same_folder(a, b):
    """True when two paths name the same folder (case/sep insensitive);
    both empty never matches."""
    if not a or not b:
        return False
    return (os.path.normcase(os.path.normpath(a))
            == os.path.normcase(os.path.normpath(b)))


def _seed_names_from_library(scan_dir, present_keys, tags):
    """Tk ``_seed_names_from_library``: merge the container names a previous
    extract of this same card was given into *tags* (in place) and persist
    anything new into the folder's sidecar.  Best effort."""
    try:
        from ...core import staged_changes, tag_library
        seeded = tag_library.seed_tags(scan_dir, present_keys)
        added = False
        for key, name in seeded.items():
            if key not in tags:
                tags[key] = name
                added = True
        if added:
            data = staged_changes.load(scan_dir)
            merged = dict(data.get("image_group_tags") or {})
            merged.update({k: v for k, v in tags.items() if v})
            data["image_group_tags"] = merged
            staged_changes.save(scan_dir, data)
        return added
    except Exception:                                # noqa: BLE001
        return False


TAB = TextTab
