"""PAD-2298: the Scenes preview's before / after wipe (:class:`TextScenesService`'s mixin).

While the page shows the wipe, each picture of the scene is drawn a second time with nothing the
project changed in it: the scene as extracted, the pictures as they were before a replacement was
built over them (``.orig/``), and the letters cut from the font's own atlas picture (an imported
font is written over the letters, never over the atlas).  What the preview itself is set to - the
moment, the looks, the eyes, the backdrop, the machine screen - is the same on both sides, so the
only difference across the line is what the project changes.  With the wipe off none of this runs.
"""

import logging
import os

from .rpc import rpc

log = logging.getLogger(__name__)


def original_pictures(assets_dir):
    """``{picture rel: {"path": its kept original}}`` for every picture a build has written over,
    in the shape :func:`scene_render.pending_pictures` gives a render."""
    from ..core import staged_originals
    return {rel[len("images/"):]: {"path": staged_originals.snapshot_path(assets_dir, rel)}
            for rel in staged_originals.snapshot_rels(assets_dir) if rel.startswith("images/")}


class SceneWipeMixin:
    """Mixed into ``TextScenesService`` in front of :class:`TreeEditMixin`."""

    _wipe = False                    # the page shows the wipe
    _wdone = None                    # (what the last original was drawn from, its file)
    _wfonts = None                   # (the edited side's fonts, the original ones)
    _wcache = None                   # pictures read for the originals, kept while unchanged

    @rpc
    def set_wipe(self, on):
        """The preview shows the wipe (*on*) or not: draw the original beside each picture."""
        on = bool(on)
        if on == self._wipe:
            return True
        self._wipe = on
        if not on:
            self._wdone = self._wfonts = self._wcache = None
            self.set(orig_frames=[])
        if self._alive and self._sel:
            playing = self._tplay is not None
            if on or playing:
                self._render_preview(self._sel)
            if playing:
                self.tree_play(True)
        return True

    # -- what the original is drawn from (UI thread) ------------------------
    def _wipe_on(self, card):
        # (a mode's own screen, laid out here, is not part of the game: it has no original)
        return self._wipe and not self._mlay_on(card)

    def _wipe_tree(self, card, stock):
        """``(manifest, node ids the project hides)`` of the unedited scene *stock*."""
        from ..plugins.stern import scene_edit, score_colours
        try:
            # the score panel is painted by the game program: in the game's own colours here
            ops = score_colours.preview_ops(self.assets_dir, stock, data={}, bake=False)
        except Exception:                            # noqa: BLE001
            log.exception("score panel colors")
            ops = []
        man = scene_edit.apply_manifest(stock, ops)[0] if ops else stock
        return man, self._tree_hidden(card) - self._tree_baked(card)

    def _wipe_still(self, card, stock, frame, view, **looks):
        """The job of the original beside a still picture; *looks* are ``draw_list``'s."""
        from ..plugins.stern import scene_eval
        man, mine = self._wipe_tree(card, stock)
        looks["hidden"] = set(looks.get("hidden") or ()) - mine
        draws = scene_eval.draw_list(man, frame, **looks)
        draws = self._wipe_tries(card, man, draws)
        return {"man": man, "draws": draws, "key": repr((
            self.assets_dir, card, draws, self._bg, man["stage"],
            [(k, p.key()) for k, p in getattr(view, "steps", ())]))}

    def _wipe_play(self, card, stock):
        man, mine = self._wipe_tree(card, stock)
        return {"man": man, "tries": self._tree_tries(card, man, edited=False),
                "hidden": set(self._tree_view_hidden(card)) - mine,
                "frames": max(1, int(man["root"].get("frames") or 1))}

    def _wipe_tries(self, card, man, draws):
        from .text_scenes_tree import _with_tries
        return _with_tries(draws, self._tree_tries(card, man, edited=False))

    # -- drawing it (worker) -----------------------------------------------
    def _wipe_looks(self):
        """``render_tree`` / ``render_layout``'s fonts and pictures for the original."""
        from ..plugins.stern import fontrender as fr
        fonts = self._wfonts
        if fonts is None or fonts[0] is not self._fonts:
            fonts = self._wfonts = (self._fonts, fr.stock_fonts(self.assets_dir))
        return {"fonts": fonts[1], "pictures": original_pictures(self.assets_dir)}

    def _wipe_draw(self, job):
        """The file of the original beside *job*'s picture, or "".  An edit does not change the
        original, so it is drawn again only when what it is drawn from moved."""
        from ..plugins.stern import scene_render
        orig = job["orig"]
        done, fonts = self._wdone, self._fonts
        if done and done[0] == orig["key"] and done[1] is fonts and os.path.isfile(done[2]):
            return done[2]
        if self._wcache is None:
            self._wcache = {}
        try:
            img = scene_render.render_tree(
                job["assets"], orig["man"], job["frame"], draws=orig["draws"],
                background=job["bg"], cache=self._wcache, sizes=job["sizes"], view=job["view"],
                **self._wipe_looks())
            if img is None:
                return ""
            path = os.path.join(job["tmp"], "orig_%d.png" % job["token"])
            img.save(path, compress_level=1)
        except Exception:                            # noqa: BLE001
            log.exception("scene original")
            return ""
        self._wdone = (orig["key"], fonts, path)
        return path

    def _wipe_layout_frames(self, layout, n, group, background, view, token):
        """The original of a scene drawn from its flat layout: *n* frames as pictures."""
        from ..plugins.stern import scene_render
        looks, out = self._wipe_looks(), []
        for i in range(n):
            if token != self._token:
                return []
            img = scene_render.render_layout(self.assets_dir, layout, frame=i, group=group,
                                             background=background, view=view, **looks)
            if img is None:
                return []
            out.append(img)
        return out
