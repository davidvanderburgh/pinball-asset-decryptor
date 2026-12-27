"""Project > Compare projects: the window's half on the ``shellx`` service (a mixin of it).

Simon (2026-12-22): "The compare function could be inserted into the project menu - perhaps be
called compare projects?"  The comparing is :mod:`..core.project_compare`, which writes nothing
into either project; Merge (:mod:`..core.project_merge`) writes into the open one only; a pack of ticked
rows (:mod:`..core.project_pack`) can stand in for project (B); the window is ``CompareDialog`` in ``static/js/shellx_compare.js``.
"""

import logging
import os
import shutil
import threading

from . import compat
from .rpc import rpc
from .shellx_common import off_loop, open_in_default_app_or_warn

log = logging.getLogger(__name__)

TITLE = "Compare projects"
#: the folders last compared with, kept in the app's settings
SETTING = "compare_projects"
#: why Scenes and Themes cannot be ticked
NO_SCENES = "This project has no scenes that can be compared."
STERN_SCENES = "PAD can only compare the scenes of Stern Spike 2 and Spike 3 projects."
#: and modes
SHARED_MODES = "PAD keeps one set of modes for this game. Every project of the game has the same ones."

#: the window's fields -> what the folder picker is called
FIELDS = {"there": "Project To Compare (B)",
          "stock_here": "Reference For (A)",
          "stock_there": "Reference For (B)"}


def _labels(folder):
    """``{card path of a scene: the Scenes tab's name for it}``."""
    from .text_scenes import _collect_scenes
    try:
        return {d.rstrip("/"): sc.get("label") or d for d, sc in _collect_scenes(folder).items()}
    except Exception:                                   # noqa: BLE001 - only the names are lost
        log.exception("scene names of %s", folder)
        return {}


def _n(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _fits(row, new):
    """Whether *new* fits the Text tab's *row*."""
    from .text_rules import row_budget, row_len
    return row_len(row, new) <= row_budget(row)


def _name_rows(res, parts):
    """Gives each listed row a name of its own, ``"k"``: its id is only its place in the list, which another row has once a
    merge has taken some out."""
    from ..core import project_parts as pp
    seen = {}
    for part in parts.values():
        for shown in part["rows"]:
            r = res.row(shown["id"])
            bits = pp.key_of(r) if "key" in r else (r["id"][0], r.get("kind") or "", r.get("n") or 0, r.get("a") or "",
                                                    r.get("b") or "", r["name"])
            k = "|".join(str(b) for b in bits)
            seen[k] = seen.get(k, 0) + 1
            shown["k"] = k if seen[k] == 1 else "%s|%d" % (k, seen[k])


def _keys(result):
    return {r["k"] for part in ((result or {}).get("parts") or {}).values() for r in part["rows"]}


#: a row of these parts, counted in a sentence
WORDS = {"text": "line of text", "video": "video", "audio": "sound", "service": "service menu or option row", "modes": "mode row"}


def _count_words(rows):
    """``["2 videos", "1 mode row"]`` of the ticked rows that are not pictures, scenes or themes."""
    from ..core import project_parts as pp
    out = []
    for part in pp.KEYS:
        mine = [r for r in rows if pp.part_of(r["id"]) == part]
        n = sum(r["kind"] == "sound" for r in mine) if part == "audio" else len(mine)
        if n:
            out.append(_n(n, "line") + " of text" if part == "text" else _n(n, WORDS[part]))
        if part == "audio" and len(mine) > n:
            out.append(_n(len(mine) - n, "music mode row"))
    return out


def _source(res):
    """What the user picked as project (B): a folder, or a pack."""
    return getattr(res, "source", None) or res.b.folder


def _size(n):
    return "%.1f GB" % (n / 1e9) if n >= 1e9 else "%.1f MB" % (n / 1e6) if n >= 1e6 else "%d KB" % max(1, n // 1000)


class CompareMixin:
    """Mixed into the ``shellx`` service beside ProjectsMixin (its ``_start_job``)."""

    _cmp = None
    _cmp_open = False
    _cmp_maker = ""                                     # whose game the open project is of
    _cmp_undo = None                                    # the last merge, while its project stays open
    _cmp_tmp = None                                     # (pack file, its stamp, temporary folder, its opened folder)

    def _cmp_init(self):
        self._cmp_lock = threading.Lock()
        self.set(compare=None)

    def _cmp_folders(self):
        """The other projects of the open one's maker."""
        from ..core import project_layout, project_registry
        out, mine = [], self._cmp_maker
        for e in project_registry.entries(self._settings()):
            project_layout.remember(e["folder"], e.get("manufacturer"))
            if project_layout.Layout(e["folder"]).maker == mine and os.path.isdir(e["folder"]):
                out.append(e["folder"])
        return out

    @rpc
    def compare_open(self):
        """The window's first look; None (and a box saying why) without a project."""
        from ..core import project_compare as pc, project_layout, project_pack
        from ..plugins.stern import scene_edit
        here = os.path.normpath(self._active_folder() or "")
        if here != ".":
            project_layout.remember(here, getattr(getattr(self.app, "_current_mfr", None), "key", ""))
        layout = project_layout.Layout(here)
        if here == "." or not off_loop(self.ctx, layout.comparable):
            compat.messagebox.showinfo(TITLE, "This project has nothing extracted that can be compared.")
            return None
        self._cmp_maker = layout.maker
        last = self._settings().get(SETTING)
        last = last if isinstance(last, dict) else {}
        folders = off_loop(self.ctx, self._cmp_folders)
        there = last.get("there") or ""
        if not (os.path.isdir(there) or project_pack.is_pack(there)) or os.path.normcase(there) == os.path.normcase(here):
            there = ""
        self._cmp, self._cmp_open = None, True
        # Pictures, text, videos, sounds and options compare on every maker's project.
        no = {}
        if not off_loop(self.ctx, lambda: scene_edit.trees_of(here)):
            # parity: only a Stern extract writes the scene list these read; Godot and Unity scenes are another format
            no["scenes"] = no["themes"] = NO_SCENES if layout.maker == project_layout.STERN else STERN_SCENES
        # parity: the other makers' modes are kept per game in the app, so every project of a game has the same ones
        if not layout.listed:
            no["modes"] = SHARED_MODES
        self.set(compare={
            "here": here, "there": there, "stock_here": "", "stock_there": "",
            "recent": [f for f in folders if os.path.normcase(f) != os.path.normcase(here)][:12],
            "kinds": [{"key": k, "label": label, "ready": ready and k not in no, "why": no.get(k, "")}
                      for k, label, ready in pc.KINDS],
            "result": None, "pack": None, "undo": self._cmp_undo_name(here)})
        self._cmp_stock(("here", "there"))
        return self.get("compare")

    def _cmp_undo_name(self, here):
        u = self._cmp_undo
        return u["name"] if u and os.path.normcase(u["undo"].folder) == os.path.normcase(here) else ""

    def _cmp_put(self, **kw):
        st = self.get("compare")
        if st is not None:
            self.set(compare=dict(st, **kw))

    def _cmp_stock(self, sides=()):
        """The versions and warnings beside the folders, and what a pack picked as (B) holds.  The references of *sides* are filled in
        first: what was picked for that version before, else a project the app knows that came off
        the maker's own card.  (B)'s stays empty where (A)'s does for both."""
        from ..core import project_compare as pc, project_pack
        st = self.get("compare")
        kept = (self._settings().get(SETTING) or {}).get("stock")
        kept = kept if isinstance(kept, dict) else {}

        def find():
            folders = self._cmp_folders()
            out = {"pack": None}
            pack = project_pack.is_pack(st["there"])
            if pack:
                try:
                    out["pack"] = project_pack.about(st["there"])
                except pc.CompareError as e:
                    out["pack"] = {"error": str(e), "game_version": "", "rows": {}}
            one = bool(st["there"]) and (pc.same_game(st["here"], st["there"]) if not pack else
                                         bool(out["pack"]["game_version"]) and out["pack"]["game_version"] == pc.version_of(st["here"]))
            for side in ("here", "there"):
                f = st[side]
                ver = (out["pack"]["game_version"] if pack and side == "there" else pc.version_of(f)) if f else ""
                out["version_" + side] = ver
                if side not in sides:
                    continue
                if side == "there" and one:
                    out["stock_there"] = ""
                    continue
                old = kept.get("%s %s" % (pc._title(f), ver)) if ver else ""
                out["stock_" + side] = (old if old and os.path.isdir(old)
                                        else pc.find_stock(f, [c for c in folders if c != f])
                                        if f and not (pack and side == "there") else "")
            for side, name in (("here", "A"), ("there", "B")):
                ref = out.get("stock_" + side, st["stock_" + side])
                out["version_stock_" + side] = pc.version_of(ref) if ref else ""
                out["note_" + side] = pc.reference_note(ref, st["here"], "" if pack else st["there"], name)
            return dict(out, one=one)
        self._cmp_put(**off_loop(self.ctx, find))

    @rpc
    def compare_browse(self, field):
        if field not in FIELDS or self.get("compare") is None:
            return False
        p = compat.filedialog.askdirectory(title=FIELDS[field])
        return self.compare_set(field, p) if p else False

    @rpc
    def compare_open_pack(self):
        """Pick a pack to stand in for project (B)."""
        from ..core import project_pack
        if self.get("compare") is None:
            return False
        p = compat.filedialog.askopenfilename(title="Open a pack", filetypes=[("Pack of differences", "*" + project_pack.EXT)])
        return self.compare_set("there", p) if p else False

    @rpc
    def compare_save_pack(self, ids):
        """The ticked rows (*ids*) of project (B) in one file, to merge later or on another PC."""
        from ..core import project_compare as pc, project_pack
        res = self._cmp
        if res is None or self.get("job"):
            return False
        rows = project_pack.rows_of(res, [str(i) for i in ids or ()])
        if not rows:
            return False
        path = compat.filedialog.asksaveasfilename(
            title="Save the ticked rows as a pack", defaultextension=project_pack.EXT,
            initialdir=os.path.dirname(res.a.folder), initialfile="Differences" + project_pack.EXT,
            filetypes=[("Pack of differences", "*" + project_pack.EXT)])
        if not path:
            return False
        if self._cmp_tmp and os.path.normcase(os.path.normpath(path)) == self._cmp_tmp[0]:
            compat.messagebox.showwarning(TITLE, "This pack is open now as Project B. Save under another name.")
            return False
        ids = [r["id"] for r in rows]

        def work(progress, cancel):
            try:
                return project_pack.write(res, ids, path, progress, cancel)
            except pc.Cancelled:
                return None

        def done(out, error):
            if error is not None:
                compat.messagebox.showerror(TITLE, str(error) if isinstance(error, pc.CompareError)
                                            else "The pack could not be saved:\n%s" % error)
                return
            if out is None:
                return
            line = "Saved a pack of %s: %s" % (_n(len(rows), "difference"), path)
            self.window.append_log(line, "success")
            compat.messagebox.showinfo(TITLE, "%s\n\nSize: %s\n\nTo use it, open a project of the same game, open Compare "
                                       "projects and press Open pack." % (line, _size(os.path.getsize(path))))

        self._start_job(TITLE, "Saving the pack...", work, done)
        return True

    def _cmp_unpack(self, there, progress, cancel):
        """The folder to compare with for *there*: itself, or a pack's, opened once."""
        from ..core import pad_temp, project_pack
        if not project_pack.is_pack(there):
            return there
        key = os.path.normcase(os.path.normpath(there))
        st = os.stat(there)
        stamp = (st.st_mtime_ns, st.st_size)
        had = self._cmp_tmp
        if had and had[:2] == (key, stamp) and os.path.isdir(had[3]):
            return had[3]
        self._cmp_drop_pack()
        tmp = pad_temp.mkdtemp(prefix="pad_diffpack_")
        try:
            home = project_pack.unpack(there, tmp, progress, cancel)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        self._cmp_tmp = (key, stamp, tmp, home)
        return home

    def _cmp_drop_pack(self):
        had, self._cmp_tmp = self._cmp_tmp, None
        if had:
            shutil.rmtree(had[2], ignore_errors=True)

    @rpc
    def compare_set(self, field, folder):
        """A folder typed or picked: what was compared before no longer stands."""
        st = self.get("compare")
        if field not in FIELDS or st is None:
            return False
        folder = os.path.normpath(folder.strip().strip('"')) if (folder or "").strip() else ""
        if folder == st.get(field):
            return True
        self._cmp = None
        self._cmp_put(**{field: folder, "result": None})
        self._cmp_stock(("there",) if field == "there" else ())
        return True

    def _cmp_keep(self, st):
        from ..core import project_compare as pc
        settings = self._settings()
        was = settings.get(SETTING)
        was = dict(was) if isinstance(was, dict) else {}
        stock = dict(was.get("stock") or {})
        for side in ("here", "there"):
            # a reference picked for a special use is not offered again as that version's own
            if (st["stock_" + side] and st.get("version_" + side) and not st.get("note_" + side)
                    and not (side == "there" and st.get("one"))):
                stock["%s %s" % (pc._title(st[side]), st["version_" + side])] = st["stock_" + side]
        settings[SETTING] = {"there": st["there"], "stock": stock}
        save = getattr(self.app, "_save_settings", None)
        if save is not None:
            save()

    @rpc
    def compare_run(self, kinds):
        from ..core import project_compare as pc
        st = self.get("compare")
        if st is None or self.get("job"):
            return False
        if self._running():
            compat.messagebox.showwarning(TITLE, "Wait for the running job to finish first.")
            return False
        self._flush_tabs()                              # what the tabs hold and have not saved yet
        self._cmp = None
        self._cmp_put(result=None)
        kinds = [str(k) for k in kinds or ()]

        def work(progress, cancel):
            try:
                there = self._cmp_unpack(st["there"], progress, cancel)
            except pc.Cancelled:
                return None
            pc.check(st["here"], there)
            names = _labels(st["here"])
            theirs = _labels(there)

            def label(card):
                d = card.rsplit("/", 1)[0]
                return names.get(d) or theirs.get(d) or pc._short(card)
            try:
                return pc.Comparison(st["here"], there, st["stock_here"], st["stock_there"], kinds,
                                     label, progress, cancel, _fits)
            except pc.Cancelled:
                return None

        def done(res, error):
            if error is not None:
                compat.messagebox.showerror(TITLE, str(error) if isinstance(error, pc.CompareError)
                                            else "The projects could not be compared:\n%s" % error)
                return
            now = self.get("compare")
            if res is None or not self._cmp_open or now is None or now["there"] != st["there"]:
                return
            res.source = st["there"]                    # the folder or the pack the user picked
            self._cmp = res
            self._cmp_keep(st)
            self._cmp_put(result=self._cmp_result(res))

        self._start_job(TITLE, "Comparing the two projects...", work, done)
        return True

    def _cmp_reload(self, folder, lines):
        """The tabs show what a merge, or its Undo, put into the project, and its history says so."""
        from ..core import history_log
        history_log.record(folder, lines)
        for line in lines:
            self.window.append_log(line, "success")
        self._scenes_reload(folder)
        self.window.reload_assets_tabs()
        self.window.reread_project(folder)
        sets = self.window.service("imgsets")
        if sets is not None and hasattr(sets, "publish"):
            sets.publish()

    def _cmp_ask_themes(self, folder, found):
        """Simon (2026-12-23): "it should ask if we want to do the theme for that scene here too".
        *found* (``project_merge.themes_of``, theme 1 left out); a theme with a ticked row of its own comes in, and
        only where to is asked.  Returns ``{theme of B: theme of A, 0 a new one}``, or
        None when cancelled."""
        from ..plugins.stern import scene_variants as SV
        names, into, made = SV.set_names(folder), {}, 0
        for e in found:
            n, own = len(e["cards"]), e.get("ticked")
            free = [i for i in range(2, len(names) + 1) if i not in into.values()]
            options = [] if own else [{"value": "no", "label": "Do not bring this theme", "note": "Only the scenes themselves come in."}]
            options += [{"value": i, "label": "Theme %d: %s" % (i, names[i - 1]),
                         "note": "What you ticked goes into this theme of Project A. The rest of it stays as it is." if own else
                         "This theme of Project A shows %s as Project B's theme does. Its other scenes stay as "
                         "they are." % ("the scene" if n == 1 else "these scenes")} for i in free]
            if len(names) + made < SV.MAX_SETS:
                options.append({"value": "new", "label": "New theme: %s" % e["name"],
                                "note": "Makes a new theme in Project A. The themes it has do not change."})
            if not options:
                compat.messagebox.showwarning(TITLE, "Project A has no room for the theme %s: it can have %d themes. "
                                              "Untick that theme, or remove one of Project A's." % (e["name"], SV.MAX_SETS))
                return None
            twin = e.get("into") if e.get("into") in free else next(
                (i for i in free if names[i - 1].lower() == e["name"].lower()), None)
            got = self.window.ask_pick(
                TITLE, "You ticked %s of theme %d of Project B (%s).\n\nWhich theme of Project A does it go into?" % (
                    _n(own, "row"), e["n"], e["name"]) if own else
                "Theme %d of Project B (%s) shows %s of the ticked scenes in its own way.\n\n"
                "Bring that into Project A too?" % (e["n"], e["name"], n), options,
                twin or (options[-1]["value"] if options[-1]["value"] == "new" else options[0]["value"]), ok="Continue")
            if got is None:
                return None
            if got == "new":
                into[e["n"]], made = 0, made + 1
            elif got != "no":
                into[e["n"]] = int(got)
        return into

    @rpc
    def compare_merge(self, ids):
        """Simon (2026-12-22): "Most important: We want to be able to selectively merge one file into
        another."  The ticked rows (*ids*), out of (B) into the open project (A)."""
        from ..core import project_backups, project_compare as pc, project_merge as pm, project_parts as pp
        res = self._cmp
        if res is None or self.get("job"):
            return False
        if self._running():
            compat.messagebox.showwarning(TITLE, "Wait for the running job to finish first.")
            return False
        folder = res.a.folder
        if os.path.normcase(folder) != os.path.normcase(os.path.normpath(self._active_folder() or "")):
            compat.messagebox.showwarning(TITLE, "Another project is open now. Close this window and compare again.")
            return False
        rows = [r for r in (res.row(str(i)) for i in ids or ()) if r is not None and not pm.why_not(r)]
        if not rows:
            return False
        ids = [r["id"] for r in rows]
        names = {r["a"]: r["name"] for r in rows}

        def count():
            return pm.shared_with(res, ids), pm.fonts_left(res, ids), pm.themes_of(res, ids)
        shared, fonts, found = off_loop(self.ctx, count)
        asked = [e for e in found if e["n"] > 1]
        themes = self._cmp_ask_themes(folder, asked) if asked else {}
        if themes is None:
            return False
        n_s = sum(r["id"].startswith("s") for r in rows)
        n_p = sum(r["id"].startswith("p") for r in rows)
        parts = [_n(n, w) for n, w in ((n_p, "picture"), (n_s, "scene")) if n]
        n_t = sum(r["id"].startswith("t") for r in rows)
        if n_t:
            parts.append("%s of %s" % (_n(n_t, "row"), "theme %s" % found[0]["name"] if len(
                {r["n"] for r in rows if r["id"].startswith("t")}) == 1 and len(found) == 1 else "the themes"))
        parts += _count_words(rows)
        what = ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
        text = ["Bring %s from Project B into Project A?" % what,
                "Project A: %s\nProject B: %s" % (folder, _source(res))]
        if n_s:
            text.append("A scene brings the pictures and animation frames it draws. It replaces the changes you made to "
                        "that scene.")
        coming = [e["name"] for e in found if e["n"] in themes and not e["ticked"]]
        if coming:
            text.append("Also brings the %s from Project B: %s." % ("theme" if len(coming) == 1 else "themes", ", ".join(coming)))
        if any(e["ticked"] and e["cards"] for e in found):
            text.append("A theme's scene replaces the changes you made to that scene in the theme it goes into. Theme 1 "
                        "of Project A stays as it is.")
        if any(r["id"][0] in "va" for r in rows):
            text.append("Videos and sounds are copied into Project A and picked on its tabs, in place of the ones picked there now (%s)." % _size(pp.size_of(rows)))
        if any(r["id"][0] in "mc" for r in rows):
            text.append("An option, a layout or a mode takes the place of the one Project A has. The two are not mixed.")
        if shared:
            text.append("%s not ticked will change too, because they draw the same pictures." % _n(shared, "scene"))
        if fonts:
            text.append("These scenes use %s in Project B:\n%s\n"
                        "Tick them under %s to bring their letters too."
                        % ("a font that differs and is not ticked" if len(fonts) == 1
                           else "fonts that differ and are not ticked",
                           "\n".join(fonts[:6] + (["and %d more" % (len(fonts) - 6)] if len(fonts) > 6 else [])),
                           " and ".join(w for w, on in (("Pictures", any(" in theme " not in f for f in fonts)),
                                                        ("Themes", any(" in theme " in f for f in fonts))) if on)))
        text.append("Undo merge takes it all back until you close PAD. If Project A has changed pictures, scenes or text "
                    "already, PAD makes a backup of them first. Project B is not changed.")
        if not compat.messagebox.askyesno(TITLE, "\n\n".join(text)):
            return False
        self._flush_tabs()                              # what the tabs hold and have not saved yet
        if not self._tm_keep(folder):
            return False

        def work(progress, cancel):
            from ..plugins.stern import scene_share
            progress(0, 1, "Making a backup")
            kept = scene_share.backup(folder, "Before merging %s.zip" % res.b.name, res.a.trees,
                                      project_backups.keep_of(self._settings()))
            try:
                return dict(pm.merge(res, ids, _fits, progress, cancel, themes), backup=kept)
            except pc.Cancelled:
                return None

        def done(out, error):
            if error is not None:
                compat.messagebox.showerror(TITLE, "%s\n\nProject A is as it was before." % (
                    error if isinstance(error, pc.CompareError) else "The merge failed:\n%s" % error))
                return
            if out is None:
                return
            line = "Merged %s from %s." % (what, _source(res))
            self._cmp_undo = {"undo": out["undo"], "name": what, "before": res, "moved": []}
            self._cmp_reload(folder, [line] + (["Backup from before the merge: %s" % out["backup"]] if out["backup"] else []))
            if self._cmp is res and self.get("compare") is not None:
                now = self._cmp_result(out["cmp"])
                moved = sorted(_keys(self.get("compare")["result"]) - _keys(now))
                self._cmp, self._cmp_undo["moved"] = out["cmp"], moved
                # the page keeps the old lists until the message below is closed, then shows the rows go
                self._cmp_put(result=now, undo=what, moved=self._cmp_moved("in", moved), telling=True)
            said = [line]
            if out["with_scenes"]:
                said.append("%s came in with the scenes." % _n(out["with_scenes"], "picture"))
            for t in out["themes"]:
                got = [_n(t[k], w) for k, w in (("scenes", "scene"), ("fonts", "font"), ("clips", "video")) if t[k]]
                got += [w for k, w in (("look", "the video look"), ("music", "the music mode"),
                                        ("dates", "the dates")) if t[k]]
                said.append("Theme %d (%s) now has this from theme %s of Project B: %s.%s" % (
                    t["n"], t["name"], t["from"], ", ".join(got) or "a new theme, like theme 1",
                    " %s could not be made exactly the same:\n%s" % (_n(len(t["left"]), "part"), "\n".join(
                        "%s: %s" % (names.get(card, card), why[0] if len(why) == 1 else "%d differences left" % len(why))
                        if card in names else why[0] for card, why in list(t["left"].items())[:4]) + (
                            "\nand %d more" % (len(t["left"]) - 4) if len(t["left"]) > 4 else "")) if t["left"] else ""))
            if out["left"]:
                said.append("%s could not be made exactly the same and stayed in the list:\n%s" % (
                    _n(len(out["left"]), "row"), "\n".join(
                        "%s: %s" % (res.row(i)["name"], why[0] if len(why) == 1 else "%d differences left" % len(why))
                        for i, why in list(out["left"].items())[:8])))
                if len(out["left"]) > 8:
                    said[-1] += "\nand %d more" % (len(out["left"]) - 8)
            said.append("The next Write puts it in the game.")
            try:
                compat.messagebox.showinfo(TITLE, "\n\n".join(said))
            finally:
                self._cmp_put(telling=False)

        self._start_job(TITLE, "Merging into Project A...", work, done)
        return True

    @rpc
    def compare_undo_merge(self):
        """The project as it was before the last merge."""
        st, u = self.get("compare"), self._cmp_undo
        if st is None or u is None or self.get("job") or not self._cmp_undo_name(st["here"]):
            return False
        if self._running():
            compat.messagebox.showwarning(TITLE, "Wait for the running job to finish first.")
            return False
        undo = u["undo"]
        # the tabs show the open project: another one's files must not change under them
        if os.path.normcase(undo.folder) != os.path.normcase(os.path.normpath(self._active_folder() or "")):
            compat.messagebox.showwarning(TITLE, "Another project is open now. To take the merge back, open this project "
                                                 "again:\n%s" % undo.folder)
            return False
        self._flush_tabs()
        text = "Take back the merge of %s?" % u["name"]
        if undo.changed_since():
            text += "\n\nYou have changed some of what was merged since. Those changes are lost too."
        if not compat.messagebox.askyesno(TITLE, text):
            return False
        try:
            off_loop(self.ctx, undo.put_back)
        except OSError as e:
            compat.messagebox.showerror(TITLE, "The merge could not be taken back:\n%s" % e)
            return False
        self._cmp_undo = None
        self._cmp_reload(undo.folder, ["Took back the merge of %s." % u["name"]])
        same = (os.path.normcase(st["there"]) == os.path.normcase(_source(u["before"]))
                and os.path.isdir(u["before"].b.folder))        # a pack was closed with the window
        self._cmp = u["before"] if same else None
        self._cmp_put(undo="", result=self._cmp_result(self._cmp) if same else None, telling=False,
                      moved=self._cmp_moved("back", u["moved"]))
        return True

    def _cmp_moved(self, way, keys):
        """Which rows a merge took into (A) (*way* "in") or its Undo brought "back", for the page to show them go."""
        was = (self.get("compare") or {}).get("moved") or {}
        return {"seq": was.get("seq", 0) + 1, "way": way, "keys": keys}

    @staticmethod
    def _cmp_result(res):
        """What the page lists of a comparison."""
        from ..core import project_compare as pc, project_merge as pm
        parts = {}
        if res.pictures:
            parts["pictures"] = {"same": res.pictures["same"], "unread": res.pictures["unread"], "rows": [
                {"id": r["id"], "name": r["name"], "what": pc.what_words(r), "kind": r["what"], "who": r["who"],
                 "scenes": r["scenes"], "size_a": r["size_a"], "size_b": r["size_b"], "no": pm.why_not(r)}
                for r in res.pictures["rows"]]}
        if res.scenes:
            parts["scenes"] = {"same": res.scenes["same"], "rows": [
                {"id": r["id"], "name": r["name"], "who": r["who"],
                 "what": "%d difference%s" % (len(r["details"]), "" if len(r["details"]) == 1 else "s"),
                 "details": r["details"], "sides": [bool(r["a"]), bool(r["b"])], "no": pm.why_not(r)}
                for r in res.scenes["rows"]]}
        if res.themes:
            parts["themes"] = {"same": res.themes["same"], "rows": [
                {"id": r["id"], "name": r["name"], "who": "", "kind": r["kind"], "theme": r["theme"], "say": r["say"],
                 "what": r["details"][0]["text"] if len(r["details"]) == 1 else "%d differences" % len(r["details"]),
                 "details": r["details"], "no": pm.why_not(r),
                 "versus": "" if not r["n"] else "theme 1 of Project A, which has no theme of this name" if not r["m"]
                 else "theme %d of Project A" % r["m"]}
                for r in res.themes["rows"]]}
        for key, part in res.more.items():
            parts[key] = {"same": part["same"], "lone": part.get("lone") or 0, "rows": [
                {"id": r["id"], "name": r["name"], "who": r["who"], "kind": r["kind"], "say": r["say"], "what": r["what"],
                 "where": r.get("where", ""), "details": r["details"][:200], "no": pm.why_not(r),
                 "sides": [bool(f) for f in r.get("files") or ()]}
                for r in part["rows"]]}
        _name_rows(res, parts)
        return {"parts": parts, "names": [res.a.name, res.b.name], "versions": list(res.versions),
                "who": pc.WHO, "stock": bool(any(res.stock))}

    @rpc(loop=False)
    def compare_media(self, rid):
        """What plays both sides of a video or sound row: ``[{"path", "poster"} or None, the same for (B)]``."""
        from . import video_helpers as vh
        res = self._cmp
        row = res.row(rid) if res is not None else None
        if row is None or not row.get("files"):
            return None
        out = []
        for path in row["files"]:
            if not path or not os.path.isfile(path):
                out.append(None)
                continue
            if rid.startswith("a"):
                out.append({"path": path, "poster": ""})
                continue
            info, facts = vh.media_facts(path)
            poster, note = vh.representative_poster(path, info, facts["dur"])
            out.append({"path": path, "poster": poster or "", "note": note,
                        "plays": facts["codec"] in ("h264", "vp8", "vp9", "av1") and facts["pix_fmt"] in ("yuv420p", "yuvj420p")
                        and facts["ext"] in ("mp4", "m4v", "mov", "webm")})
        return out

    @rpc(loop=False)
    def compare_levels(self, rid):
        """The waveforms of both sides of a sound row, None where one cannot be read."""
        from .audio_media import sound_levels
        row = self._cmp.row(rid) if self._cmp is not None else None
        if row is None or not str(rid).startswith("a") or not row.get("files"):
            return None
        return [sound_levels(p) if p else None for p in row["files"]]

    @rpc(loop=False)
    def compare_pair(self, rid, w=700, h=520):
        """Both sides of one row as pictures (data: URLs, "" where a side has none)."""
        from ..core import project_compare as pc
        res = self._cmp
        if res is None:
            return None
        out = []
        with self._cmp_lock:                            # a quick walk down the list draws one row at a time
            for side in ("a", "b"):
                try:
                    img = res.draw(rid, side, max(64, min(1400, int(w))), max(64, min(1000, int(h))))
                except Exception:                       # noqa: BLE001
                    log.exception("compare picture %s", rid)
                    img = None
                out.append(pc.data_url(img, "PNG") if img is not None else "")
        return out

    @rpc
    def compare_report(self, ids=None):
        """Save report: the whole comparison, or the rows the window shows (*ids*), as one web page."""
        from ..core import project_compare as pc
        res = self._cmp
        if res is None or self.get("job"):
            return False
        path = compat.filedialog.asksaveasfilename(
            title="Save the comparison report", defaultextension=".html",
            initialdir=os.path.dirname(res.a.folder), initialfile="Project comparison.html",
            filetypes=[("Web page", "*.html")])
        if not path:
            return False

        def work(progress, cancel):
            try:
                return pc.write_report(res, path, set(ids) if ids is not None else None, progress, cancel)
            except pc.Cancelled:
                return None

        def done(n, error):
            if error is not None:
                compat.messagebox.showerror(TITLE, "The report could not be saved:\n%s" % error)
                return
            if n is None:
                return
            self.window.append_log("Saved the project comparison report: %s" % path, "success")
            if compat.messagebox.askyesno(TITLE, "The report is saved:\n%s\n\nOpen it now?" % path):
                open_in_default_app_or_warn(path)

        self._start_job(TITLE, "Writing the report...", work, done)
        return True

    @rpc(loop=False)
    def compare_close(self):
        self._cmp, self._cmp_open = None, False
        if not self.get("job"):                         # a running job still reads it; the next pack replaces it
            self._cmp_drop_pack()
        self.ctx.loop.post(lambda: self.set(compare=None))
        return True
