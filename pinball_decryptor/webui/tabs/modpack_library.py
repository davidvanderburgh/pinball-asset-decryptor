"""The Mod library card on the Mod Pack tab (PAD-2287): the shared packs for the open maker, with
Install.  :mod:`...core.mod_library` reads the list and checks the packs; an install then runs the same
import, with the same questions, as a zip picked by hand (``app._import_pack_file``).

State (ns ``modpack``): ``library`` = ``{on, loading, error, read, packs}``, ``library_job`` =
``{id, pct, checking}`` while a pack is on its way.
"""

import datetime
import os
import threading
import time

from .. import compat
from ...core import mod_library
from ..getting_started import docs_url
from .base import rpc

RULES_PAGE = "mod-library.md"


def _size(n):
    return "%d KB" % max(1, round(n / 1024)) if n < 1024 * 1024 else "%.1f MB" % (n / (1024 * 1024))


class LibraryMixin:
    """The tab's half of the library.  :meth:`_library_start` belongs in ``__init__``."""

    def _library_start(self):
        self._lib_entries = []
        self._lib_shown = []            # the maker's own, as listed
        self._lib_cancel = None
        self._lib_reading = False
        self._lib_closed = False
        self.set(library={"on": mod_library.allowed(), "loading": False, "error": "", "read": "",
                          "packs": []}, library_job=None)

    # -- the list ------------------------------------------------------------
    def _library_state(self, **kw):
        self.set(library=dict(self.get("library") or {}, **kw))

    def _library_show(self, **kw):
        """Fill the card from the list in hand, for the open maker and project."""
        mfr = self.mfr
        maker = getattr(mfr, "key", "") or ""
        era = getattr(mfr, "current_era", "") or ""
        project = self._write_assets().strip()
        game = mod_library.project_game(project) if project else ""
        rows = []
        for e in self._lib_entries:
            if e["maker"] != maker:
                continue
            why = mod_library.fits(e, maker, era, game)
            rows.append({"id": e["id"], "name": e["name"], "author": e["author"], "about": e["about"],
                         "note": e["note"], "games": e["games"], "version": e["version"],
                         "size": _size(e["pack"]["size"]), "why": why,
                         "preview": mod_library.preview(e, network=False)})
        rows.sort(key=lambda r: bool(r["why"]))         # the open game's first, else as listed
        self._library_state(packs=rows, **kw)

    def _library_visit(self, force=False):
        """The page came up (or Refresh): what was kept at once, then the list again when it is due."""
        if not mod_library.allowed():
            self._library_state(on=False)
            return
        if not self._lib_entries:
            self._lib_entries, read = mod_library.cached()
            self._library_show(on=True, read=self._library_day(read))
        if self._lib_reading or not (force or mod_library.due()):
            return
        self._lib_reading = True
        self._library_state(loading=True, error="")

        def _work():
            error = ""
            try:
                entries = mod_library.fetch()
            except mod_library.LibraryError as e:
                entries, error = None, str(e)
            except Exception:                            # noqa: BLE001
                entries, error = None, "PAD could not read the Mod library."
            self.ctx.loop.post(lambda: self._library_landed(entries, error))
            got = False
            for e in entries if entries is not None else mod_library.cached()[0]:
                if self._lib_closed:
                    return
                had = mod_library.preview(e, network=False)
                got = bool(not had and mod_library.preview(e)) or got
            if got:
                self.ctx.loop.post(self._library_show)
        threading.Thread(target=_work, name="pad-modlib-list", daemon=True).start()

    @staticmethod
    def _library_day(read):
        if not read:
            return ""
        d = datetime.datetime.fromtimestamp(read)
        return "%s %d, %d" % (d.strftime("%B"), d.day, d.year)

    def _library_landed(self, entries, error):
        self._lib_reading = False
        if entries is not None:
            self._lib_entries = entries
            self._library_show(loading=False, error="", read=self._library_day(time.time()))
        else:
            self._library_show(loading=False, error=error)

    @rpc
    def library_refresh(self):
        """Refresh: read the list now."""
        self._library_visit(force=True)
        return True

    @rpc
    def library_rules(self):
        """Share yours: the page with the rules and where to send a pack."""
        return self.window.open_link(docs_url(RULES_PAGE))

    # -- installing ----------------------------------------------------------
    @rpc
    def library_cancel(self):
        if self._lib_cancel is not None:
            self._lib_cancel.set()
        return True

    @rpc
    def library_install(self, pack_id):
        """Install: bring the pack here, check it, and hand it to the import."""
        entry = next((e for e in self._lib_entries if e["id"] == pack_id), None)
        if entry is None or self.get("library_job") or self.get("running"):
            return False
        project = self._write_assets().strip()
        if not project or not os.path.isdir(project):
            compat.messagebox.showinfo(
                "Mod library", "Open or extract a project first. The pack is installed into it.")
            return False
        mfr = self.mfr
        why = mod_library.fits(entry, getattr(mfr, "key", "") or "",
                               getattr(mfr, "current_era", "") or "", mod_library.project_game(project))
        if why:
            compat.messagebox.showinfo("Mod library", "%s: %s" % (entry["name"], why))
            return False
        cancel = self._lib_cancel = threading.Event()
        self.set(library_job={"id": pack_id, "pct": 0, "checking": True})
        last = [0.0]

        def _progress(done, total):
            now = time.monotonic()
            if now - last[0] < 0.15 and done < total:
                return
            last[0] = now
            pct = int(done * 100 / total) if total else 0
            self.ctx.loop.post(lambda: self.get("library_job") and self.set(
                library_job={"id": pack_id, "pct": pct, "checking": False}))

        def _work():
            path, error = "", ""
            try:
                error = mod_library.project_refusal(entry, project)
                if not error and not cancel.is_set():
                    path = mod_library.download(entry, _progress, cancel.is_set)
            except InterruptedError:
                pass
            except mod_library.LibraryError as e:
                error = str(e)
            except Exception as e:                       # noqa: BLE001
                error = "The pack could not be installed: %s" % e
            self.ctx.loop.post(lambda: _land(path, error))

        def _land(path, error):
            self._lib_cancel = None
            self.set(library_job=None)
            if self._lib_closed or cancel.is_set():
                return
            if error:
                compat.messagebox.showwarning("Mod library", "%s was not installed.\n\n%s"
                                              % (entry["name"], error))
                return
            if os.path.normcase(self._write_assets().strip()) != os.path.normcase(project):
                compat.messagebox.showinfo(
                    "Mod library", "%s was not installed: another project was opened while it "
                    "downloaded." % entry["name"])
                return
            self.window.append_log("Mod library: installing %s by %s (version %s)."
                                   % (entry["name"], entry["author"], entry["version"]), "info")
            fn = self.window.cb.get("on_import_file")
            if fn is not None:
                fn(path)
        threading.Thread(target=_work, name="pad-modlib-pack", daemon=True).start()
        return True
