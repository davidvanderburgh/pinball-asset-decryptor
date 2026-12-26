"""PAD-2440 (DoomWalrus666: "seen full frame as they are intended", then "video by video"): the Video tab's Full
frame - every in-game clip at once (plugins/stern/full_frame, a scene edit), or the ticked ones
(plugins/stern/clip_full_frame, in the game program) - and the list of how far the game zooms each clip."""
from __future__ import annotations

import csv
import os
import threading

from . import compat
from .rpc import rpc
from .video_undo import undoable

ZOOMS_TITLE = "Export zoom list"


class FullFrameMixin:
    def _ff_reset(self):
        self._full = None           # {rel: clip name} ticked, or None: as the card has them
        self._ff_names = frozenset()    # the clips of the player that zooms

    def _ff_load(self, staged):
        from ..plugins.stern import clip_full_frame as CFF
        raw = staged.get(CFF.KEY)
        self._full = CFF.clean(raw) if isinstance(raw, dict) else None

    def _ff_save(self, data):
        from ..plugins.stern import clip_full_frame as CFF
        if self._full is None:
            data.pop(CFF.KEY, None)
        else:
            data[CFF.KEY] = dict(self._full)

    # ---- every clip at once ---------------------------------------------------------------
    def _full_frame_async(self):
        """Publish the tick for all clips (``None`` hides it): worked out on a worker, the scene file is a big read."""
        folder = self._assets_path()
        # parity: the crops are labels of a Stern scene's own video player (Spike 2 and 3), no other maker has them
        if self._mfr_key() != "stern" or not folder:
            self._ff_names = frozenset()
            self.set(full_frame=None)
            return
        self._ff_run = run = getattr(self, "_ff_run", 0) + 1

        def _work():
            from ..plugins.stern import full_frame
            names = frozenset()
            try:
                got = full_frame.state(folder)
                names = frozenset(c for *_x, clips in full_frame.players(folder) for c in clips)
            except Exception:                               # noqa: BLE001 - no tick
                got = None

            def _apply():
                if self._ff_run != run:
                    return
                moved, self._ff_names = names != self._ff_names, names
                self.set(full_frame=got)
                if moved:
                    self._refresh_list()
            self.ctx.loop.post(_apply)

        threading.Thread(target=_work, name="video-full-frame", daemon=True).start()

    @rpc
    def set_full_frame(self, value):
        """Show the clips of the card's in-game player whole, or as the game crops them (plugins/stern/full_frame)."""
        from ..plugins.stern import full_frame
        folder = self._assets_path()
        if self._is_running() or not folder:
            return False
        full_frame.set_on(folder, bool(value))
        self._ff_run = getattr(self, "_ff_run", 0) + 1
        self.set(full_frame=full_frame.state(folder))
        self.log("Replace Video: " + ("the game shows its in-game clips at full frame." if value
                                      else "the game zooms its in-game clips as it always has."), "info")
        self._ff_shown()
        return True

    def _ff_shown(self):
        self._probe_conv_async()
        self._refresh_list()
        if self._current:
            self._update_note(self._current)

    # ---- clip by clip ---------------------------------------------------------------------
    def _ff_slot(self, rel):
        """``(slot, clip name)`` a row's tick is about, None where there is none: a mode's own copy is a clip by
        itself, a row that plays another row's clip acts on that clip."""
        clips = self._m_clips
        if clips is None or clips.full_frame is None:
            return None
        copy = self._m_copy.get(rel)
        if copy:
            return (rel, copy["name"]) if copy["clip"] in self._ff_names else None
        if rel in self._m_follow:
            rel = self._m_of.get(rel) or rel
        name = clips.name_of.get(rel)
        return (rel, name) if name in self._ff_names else None

    def _ff_now(self):
        """The ticked clips ``{rel: name}``: the project's, else the ones the card already has."""
        if self._full is not None:
            return dict(self._full)
        on = set(getattr(self._m_clips, "full_frame", None) or ())
        return {rel: n for rel, n in self._m_clips.name_of.items() if n in on} if on else {}

    def _ff_row(self, rel):
        slot = self._ff_slot(rel)
        if slot is None:
            return {}
        whole = bool((self.get("full_frame") or {}).get("on"))
        return {"ff": whole or slot[0] in self._ff_now(), "ff_all": whole}

    @rpc
    @undoable("Full frame for %s", "Full frame for %d clips")
    def set_full_clips(self, rels, value):
        """Show these clips whole, or with the game's own zoom."""
        slots = dict(s for s in map(self._ff_slot, rels or ()) if s)
        if self._is_running() or not slots or (self.get("full_frame") or {}).get("on"):
            return False
        now = self._ff_now()
        for rel, name in slots.items():
            if value:
                now[rel] = name
            else:
                now.pop(rel, None)
        self._full = now
        what = os.path.basename(next(iter(slots))) if len(slots) == 1 else "%d clips" % len(slots)
        self.log("Replace Video: %s %s." % (what, "shown at full frame" if value else "zoomed as the game does it"),
                 "info")
        self._save_staged()
        self._ff_shown()
        return True

    def _ff_menu(self, rows):
        """The row menu's line for *rows*, None where no row can change."""
        slots = dict(s for s in map(self._ff_slot, rows) if s)
        if not slots or (self.get("full_frame") or {}).get("on"):
            return None
        now = self._ff_now()
        on = not all(rel in now for rel in slots)
        many = "" if len(slots) == 1 else " for %d clips" % len(slots)
        return {"on": on, "label": ("Full frame" if on else "Use the game's zoom") + many}

    def _ff_inherit(self, rel, rec):
        """The mode row *rel* got a clip of its own: it stays full frame when the clip it shared was."""
        now = self._ff_now()
        if rec.get("of") in now:
            now[rel] = rec["name"]
            self._full = now

    # ---- the list ---------------------------------------------------------------------------
    def zoom_rows(self):
        """The zoom list's rows, the header first."""
        from ..plugins.stern import clip_modes as CM, clip_zoom_list as ZL
        folder, clips = self._scan_dir, self._m_clips
        cards = CM.manifest_rows(folder)
        listed = [(name, cards.get(rel, ""), self._assign.get(rel) or "") for rel, name in clips.name_of.items()
                  if rel not in self._m_copy]
        copies = [(rec["name"], cards.get(rel, ""), self._assign.get(rel) or "", rec["clip"],
                   self._m_label(rec["mode"])) for rel, rec in self._m_copy.items()]
        return ZL.rows(folder, clips.game, clips.version, listed + copies, ticked=self._ff_now().values(),
                       whole=bool((self.get("full_frame") or {}).get("on")))

    @rpc
    def export_zooms(self):
        clips = self._m_clips
        if clips is None or not clips.name_of:
            compat.messagebox.showinfo(ZOOMS_TITLE, (clips.note[:1].upper() + clips.note[1:] + ".")
                                       if clips is not None and clips.note
                                       else "The app is still reading the card. Try again in a moment.")
            return False
        path = self.window.ask_save(
            "video_csv", "Save the zoom list as CSV", initialfile="video_zooms.csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")], defaultextension=".csv")
        if not path:
            return False
        rows = self.zoom_rows()
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerows(rows)
        except OSError as e:
            compat.messagebox.showerror(ZOOMS_TITLE, "Couldn't write the CSV:\n%s" % e)
            return False
        self.log("Zoom list exported: %d clip(s), %d row(s) → %s"
                 % (len({r[0] for r in rows[1:]}), len(rows) - 1, os.path.normpath(path)), "success")
        return True
