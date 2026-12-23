"""Custom games (PAD-2287): the page of games people made, and registering one.

Mixed into the ``shellx`` service.  Two shelves: the games this user made or received (an image or a
``.padgame`` they opened, ``core/custom_games.py``) and the public list creators asked to be on (the
``games`` of the Mod library's list).  A listed game links to its creator's own web page; PAD has no
game to download.

State ``games``: ``{open, fresh, rows, shared, reading, note}``.
"""

import logging
import os
import threading

from . import compat
from .rpc import rpc
from .shellx_common import reveal_in_file_manager

log = logging.getLogger(__name__)

#: settings.json: the name a creator registered their last game under
CREATOR_SETTING = "custom_game_creator"

_IMAGE_TYPES = [("Custom games and card images", "*.padgame *.raw *.img *.iso *.bin *.upd *.fun *.pkg"),
                ("All files", "*.*")]


def look(window, path):
    """*path* was picked in the app: see whether it is a custom game.  Nothing in a window without the page."""
    fn = getattr(window, "games_look", None)
    if fn is not None:
        fn(path)


class GamesMixin:
    """The ``shellx.games_*`` calls."""

    def _games_init(self):
        self._games_open = False
        self._games_fresh = 0
        self._games_reading = False
        self._games_note = ""
        self._games_seen = {}
        self._games_publish()

    def _shelf(self):
        from ..core.custom_games import Shelf
        return Shelf()

    # ---- what the page shows -------------------------------------------------------------------
    def _games_mfr(self, key):
        return next((m for m in self.window.manufacturers if m.key == key), None)

    def _games_row(self, g, listed=None):
        listed = listed or {}
        mfr = self._games_mfr(g["maker"])
        image = g.get("image") or ""
        here = bool(image) and os.path.isfile(image)
        caps = getattr(mfr, "capabilities", None)
        return {"id": g["id"], "title": g["title"], "creator": g["creator"], "version": g["version"],
                "about": g["about"] or listed.get("about", ""), "page": g["page"] or listed.get("page", ""),
                "maker": getattr(mfr, "display", g["maker"]), "base": g["base"],
                "mine": bool(g.get("mine")), "image": image, "here": here,
                "flash": here and bool(getattr(caps, "flash_image", False)),
                # parity: gap, the other makers' Emulate tabs pick their game in their own ways
                "emulate": here and g["maker"] == "stern" and g["era"] in ("", "spike2"),
                "dots": g.get("dots")}

    def _games_publish(self):
        from ..core import custom_games as CG, mod_library as ML
        if not self._games_open:
            self.set(games={"open": False, "fresh": self._games_fresh})
            return
        shelf = self._shelf()
        public = {g["id"]: g for g in CG.public()}
        rows = []
        for g in shelf.games():
            listed = public.get(g["id"])
            rows.append(dict(self._games_row(g, listed),
                             picture=shelf.picture_path(g["id"]) or
                             (ML.preview(listed, network=False) if listed else "")))
        have = {r["id"] for r in rows}
        shared = [dict(self._games_row(g), picture=ML.preview(g, network=False))
                  for g in public.values() if g["id"] not in have]
        self.set(games={"open": True, "fresh": 0, "rows": rows, "shared": shared,
                        "reading": self._games_reading, "note": self._games_note})

    # ---- the page ------------------------------------------------------------------------------
    @rpc
    def games_open(self):
        self._games_open = True
        self._games_fresh = 0
        if getattr(self, "_gs_open", False):
            self.getting_started_close()
        if getattr(self, "_mach_open", False):
            self.machines_close()
        self._games_publish()
        self._games_fetch()
        return True

    @rpc
    def games_close(self):
        self._games_open = False
        self._games_publish()
        return True

    @rpc
    def games_refresh(self):
        """Read the public list again."""
        self._games_fetch(force=True)
        return True

    def _games_fetch(self, force=False):
        from ..core import custom_games as CG, mod_library as ML
        if self._games_reading or not ML.allowed():
            return
        self._games_reading = True
        self._games_publish()

        def _work():
            note = ""
            try:
                if force or ML.due():
                    ML.fetch()
            except ML.LibraryError as e:
                note = str(e).replace("the Mod library", "the list of shared games")
            except Exception:                           # noqa: BLE001
                log.exception("custom games list")
                note = "PAD could not read the list of shared games."
            for g in CG.public():
                ML.preview(g)
            self.ctx.loop.post(_done, note)

        def _done(note):
            self._games_reading, self._games_note = False, note
            self._games_publish()

        threading.Thread(target=_work, daemon=True, name="custom-games").start()

    # ---- receiving -----------------------------------------------------------------------------
    def games_look(self, path):
        """An image was picked somewhere in the app: a custom game in it goes on the shelf by itself."""
        path = (path or "").strip().strip('"')
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            return
        key, now = os.path.normcase(os.path.abspath(path)), (st.st_size, st.st_mtime_ns)
        if not os.path.isfile(path) or self._games_seen.get(key) == now:
            return
        self._games_seen[key] = now

        def _work():
            from ..core import custom_games as CG
            try:
                got = CG.look(path)
                what = self._shelf().put(got[0], got[1] or None, image=path, asked=False) if got else ""
            except CG.GameError:
                return
            except Exception:                           # noqa: BLE001 - a courtesy, never in the way
                log.exception("custom game in %s", path)
                return
            if what in ("new", "updated"):
                self.ctx.loop.post(self._games_arrived, got[0], what)

        threading.Thread(target=_work, daemon=True, name="custom-game-look").start()

    def _games_arrived(self, g, what):
        if what == "new":
            self._games_fresh += 1
            self.window.append_log("%s by %s was added to Custom games." % (g["title"], g["creator"]), "info")
        self._games_publish()

    @rpc
    def games_add(self):
        """Add a game: pick a ``.padgame`` or an image that holds one."""
        path = compat.filedialog.askopenfilename(title="Add a custom game", filetypes=_IMAGE_TYPES)
        return self.games_add_file(path) if path else False

    def games_add_file(self, path):
        """Put the game in *path* on the shelf and open the page.  Also what a double-clicked or dropped
        ``.padgame`` does."""
        from ..core import custom_games as CG
        try:
            got = CG.look(path)
        except CG.GameError as e:
            compat.messagebox.showerror("Add a game", str(e))
            return False
        if got is None:
            compat.messagebox.showinfo(
                "Add a game",
                "%s does not say which custom game it is. Its creator has not registered it, or the "
                ".padgame file that came with it is not in the same folder." % os.path.basename(path))
            return False
        image = "" if path.lower().endswith(CG.EXT) else path
        try:
            self._shelf().put(got[0], got[1] or None, image=image)
        except OSError as e:
            compat.messagebox.showerror("Add a game", "PAD could not save the game.\n\n%s" % e)
            return False
        if self._games_open:
            self._games_publish()
        else:
            self.games_open()
        return True

    # ---- a game's buttons ----------------------------------------------------------------------
    def _games_find(self, gid):
        from ..core import custom_games as CG
        return self._shelf().get(gid) or next((g for g in CG.public() if g["id"] == gid), None)

    @rpc
    def games_page(self, gid):
        """The game's web page, in the browser."""
        from ..core import custom_games as CG
        g = self._games_find(gid)
        url = (g or {}).get("page") or next((p["page"] for p in CG.public() if p["id"] == gid), "")
        if not url or CG.page_refusal(url):
            return False
        self.open_link_checked(url, what="the game's page")
        return True

    @rpc
    def games_show(self, gid):
        g = self._games_find(gid)
        if g and g.get("image"):
            reveal_in_file_manager(g["image"])
        return bool(g)

    @rpc
    def games_flash(self, gid):
        """Write to SD card: the Flash dialog, with the game's image in."""
        g = self._games_find(gid)
        if not g or not g.get("image"):
            return False
        ok = self.app.open_image(g["image"])
        if ok:
            self.games_close()
        return bool(ok)

    @rpc
    def games_emulate(self, gid):
        """Emulate: the Emulate tab, with the game's image picked."""
        g = self._games_find(gid)
        if not g or not os.path.isfile(g.get("image") or ""):
            return False
        app, mfr = self.app, self._games_mfr("stern")
        # parity: gap, the other makers' Emulate tabs pick their game in their own ways
        if mfr is None or g["maker"] != "stern":
            return False
        if self.window._running:
            compat.messagebox.showinfo("Busy", "Finish or cancel the current operation first.")
            return False
        if app._current_mfr is not mfr:
            app._on_manufacturer_change(mfr)
        # parity: dispatch, the Emulate button is offered on Spike 2 images only, so their era is picked
        if getattr(mfr, "current_era", "") != "spike2":
            self.window.set_era("spike2")
        self.window.emulate_card_var.set(g["image"])
        self.games_close()
        self.window.select_tab("emulate")
        return True

    @rpc
    def games_find_image(self, gid):
        """Point a game at its image (it came as a ``.padgame``, or the image was moved)."""
        shelf = self._shelf()
        g = shelf.get(gid)
        if g is None:
            return False
        path = compat.filedialog.askopenfilename(title="Pick the image of %s" % g["title"],
                                                 filetypes=_IMAGE_TYPES[1:])
        if not path:
            return False
        shelf.put(g, None, image=path, mine=g["mine"])
        self._games_publish()
        return True

    @rpc
    def games_remove(self, gid):
        g = self._shelf().get(gid)
        if g is None or not compat.messagebox.askyesno(
                "Remove from Custom games",
                "Take %s off this page?\n\nThe image stays where it is." % g["title"]):
            return False
        self._shelf().remove(gid)
        self._games_publish()
        return True

    # ---- registering ---------------------------------------------------------------------------
    def _games_project(self):
        """The open project's folder, or ``""``."""
        var = getattr(self.window, "write_assets_var", None)
        folder = (var.get() or "").strip() if var is not None else ""
        return folder if self.app._current_mfr is not None and os.path.isdir(folder) else ""

    def _games_base(self, path):
        """``{maker, era, base}`` of an original or finished image."""
        from .open_image import detect
        if path and os.path.isfile(path):
            mfr, game = detect(self.window.manufacturers, path)
            if mfr is not None:
                return {"maker": mfr.key, "era": getattr(game, "era", "") or "",
                        "base": getattr(game, "display", "") or ""}
        return {}

    @rpc
    def games_form(self, gid=""):
        """What the Register form starts with: game *gid*, else the open project's, else empty."""
        from ..core import custom_games as CG
        settings = getattr(self.app, "_settings", None) or {}
        folder = self._games_project()
        reg = CG.project_game(folder)
        shelf = self._shelf()
        out = {k: "" for k in CG.FIELDS}
        out.update(id="", creator=str(settings.get(CREATOR_SETTING) or ""), image="", picture="")
        g = shelf.get(gid) if gid else None
        if g is not None:
            out.update({k: g[k] for k in CG.FIELDS}, id=g["id"], image=g["image"],
                       picture=shelf.picture_path(g["id"]))
        elif reg is not None:
            out.update({k: reg[0][k] for k in CG.FIELDS}, id=reg[0]["id"],
                       picture=shelf.picture_path(reg[0]["id"]),
                       image=(shelf.get(reg[0]["id"]) or {}).get("image", ""))
        mine_here = reg is not None and reg[0]["id"] == out["id"]
        if not out["image"] and folder and (not out["id"] or mine_here):
            place = getattr(self.app, "_custom_game_last", None) or ("", "")
            if os.path.normcase(place[0]) == os.path.normcase(folder) and os.path.isfile(place[1]):
                out["image"] = place[1]
        out["project"] = os.path.basename(folder.rstrip("\\/")) if folder else ""
        out["in_project"] = bool(folder) and (not out["id"] or mine_here)
        if out["image"] and not os.path.isfile(out["image"]):
            out["image"] = ""
        if not out["base"]:
            src = getattr(self.window, "write_upd_var", None)
            got = self._games_base(src.get().strip() if folder and src is not None else out["image"])
            out.update(got)
        if folder and not out["maker"]:
            m = self.app._current_mfr
            out.update(maker=m.key, era=getattr(m, "current_era", "") or "")
        return out

    @rpc
    def games_pick_image(self):
        path = compat.filedialog.askopenfilename(title="Pick your finished image", filetypes=_IMAGE_TYPES[1:])
        return dict(self._games_base(path), image=path) if path else None

    @rpc
    def games_pick_picture(self):
        path = compat.filedialog.askopenfilename(
            title="Pick a picture", filetypes=[("Pictures", "*.jpg *.jpeg *.png *.webp"), ("All files", "*.*")])
        return path or None

    @rpc
    def games_save(self, form):
        """Register a game.  ``{ok, id, note}`` or ``{ok: False, error}``."""
        from ..core import custom_games as CG
        try:
            return self._games_save(dict(form or {}), CG)
        except CG.GameError as e:
            return {"ok": False, "error": str(e)}
        except OSError as e:
            return {"ok": False, "error": "PAD could not save the game: %s" % (e.strerror or e)}

    def _games_save(self, form, CG):
        shelf = self._shelf()
        for k in CG.FIELDS:
            form[k] = str(form.get(k) or "").strip()
        if not form["title"] or not form["creator"]:
            raise CG.GameError("Fill in the title and your name.")
        why = CG.page_refusal(form["page"])
        if why:
            raise CG.GameError(why)
        folder = self._games_project() if form.get("in_project") else ""
        image = str(form.get("image") or "").strip().strip('"')
        if image and not os.path.isfile(image):
            raise CG.GameError("The image is not there any more: %s" % image)
        if not image and not folder:
            raise CG.GameError("Pick your finished image, or open the project first.")
        old = shelf.get(form.get("id") or "")
        reg = CG.project_game(folder)
        known = {g["id"] for g in (old if old and old["mine"] else None, reg[0] if reg else None) if g}
        gid = form.get("id") if form.get("id") in known else CG.new_id(form["title"])
        label = CG.read_label(image) if image else None
        if label is not None and label["id"] != gid:
            theirs = shelf.get(label["id"])
            if theirs is None or not theirs["mine"]:
                raise CG.GameError("This image is already registered as %s by %s."
                                   % (label["title"], label["creator"]))
        rec = CG.clean(dict(form, id=gid))
        picture = str(form.get("picture") or "")
        if picture and os.path.normcase(picture) == os.path.normcase(shelf.picture_path(gid) or "?"):
            pic = shelf.picture(gid)
        elif picture:
            try:
                if os.path.getsize(picture) > 50 * 1024 * 1024:
                    raise CG.GameError("That picture is too large. Use a JPG or PNG under 50 MB.")
                with open(picture, "rb") as f:
                    pic = CG.make_picture(f.read())
            except OSError:
                raise CG.GameError("PAD could not read that picture.")
        else:
            pic = b""
        note = []
        if image:
            inside = CG.stamp(image, rec, pic)
            side = CG.write_file(CG.beside(image), rec, pic)
            note.append(("The image now carries the game's name. A copy of the details with the picture is in "
                         "%s beside it.") % os.path.basename(side) if inside else
                        ("This kind of image has no room for the game's name. Send %s, beside it, along with "
                         "the image.") % os.path.basename(side))
        if folder:
            CG.write_file(os.path.join(folder, CG.PROJECT_FILE), rec, pic)
            note.append("Every build of this project gets the game's name from now on.")
        elif form.get("project") and old is not None:
            # the tick was taken off: the open project stops being this game
            here = self._games_project()
            now = CG.project_game(here)
            if now and now[0]["id"] == gid:
                os.remove(os.path.join(here, CG.PROJECT_FILE))
        shelf.put(rec, pic, image=image, mine=True)
        self.app._settings[CREATOR_SETTING] = rec["creator"]
        self.app._save_settings()
        self._games_publish()
        return {"ok": True, "id": gid, "note": " ".join(note)}

    def games_built(self, folder, output):
        """A build finished: put the project's game on it (``App._job_done``)."""
        from ..core import custom_games as CG
        got = CG.label_build(folder, output)
        if got is None:
            return
        rec, pic, inside = got
        self._shelf().put(rec, pic, image=output, mine=True)
        side = os.path.basename(CG.beside(output))
        self.window.append_log(
            "The image is named %s by %s. %s" % (
                rec["title"], rec["creator"],
                "%s beside it has the details and the picture." % side if inside else
                "Send %s, beside it, along with the image." % side), "info")
        self._games_publish()

    # ---- sharing -------------------------------------------------------------------------------
    @rpc
    def games_share(self, gid):
        """The Share dialog: ``{title, text, file}``.  The ``.padgame`` is made again when it is gone."""
        from ..core import custom_games as CG
        shelf = self._shelf()
        g = shelf.get(gid)
        if g is None or not g["mine"]:
            return None
        if g["image"] and os.path.isfile(g["image"]):
            path = CG.beside(g["image"])
        else:
            path = os.path.join(shelf.folder, "share", g["id"] + CG.EXT)
            os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            CG.write_file(path, g, shelf.picture(gid))
        except OSError as e:
            compat.messagebox.showerror("Share", "PAD could not write the file.\n\n%s" % e)
            return None
        mfr = self._games_mfr(g["maker"])
        return {"title": g["title"], "text": CG.post_text(g, getattr(mfr, "display", "")), "file": path}

    @rpc
    def games_copy(self, text):
        self.ctx.bus.publish("clipboard", text=str(text)[:4000])
        return True

    @rpc
    def games_reveal(self, gid):
        """Show the game's ``.padgame`` in its folder."""
        got = self.games_share(gid)
        if got:
            reveal_in_file_manager(got["file"])
        return bool(got)
