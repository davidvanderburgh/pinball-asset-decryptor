"""The Scenes window's scene EDITOR (PAD-251): a scene drawn from its tree, edited on the canvas.

When the project has a scene's tree (``scene_tree.json``, written by Extract and Rebuild
previews) the window draws that scene as the machine does (:mod:`plugins.stern.scene_eval`,
:func:`scene_render.render_tree`) at one MOMENT - a frame of its timeline, and the state the
game's code would seek each labelled sprite to - and lets the user select any picture or line
of text on the canvas and move, resize, tint, hide, re-layer or remove it, or add a picture or
a line of text.  Every edit is an operation in ``scene_edits.json`` (:mod:`scene_edit`), drawn
at once and written to the card by the Write.

The page's half is ``TreeCanvas`` / ``TreeSide`` / ``TreeLayers`` in
``static/js/tabs/text_scenes.js``; this mixin is :class:`TextScenesService`'s.
"""

import json
import logging
import math
import os
import re
import threading

from ..core import project_backups
from . import compat
from . import look_switches
from .rpc import rpc
from .scene_fan import SceneFan

log = logging.getLogger(__name__)

_TREE_DISPLAY = (1360, 768)          # the canvas image is drawn full size: it is edited on
_ORDER = ("up", "down", "front", "back")
_DROP = ("before", "after", "into")
_GROUP_KINDS = ("Sprite", "StreamingFlipbook")
_HIDE_WARNED = "scenes_hide_warned"  # settings.json: the first hide in the game has warned (PAD-535)
_RESIZE_FROM = "scenes_resize_from"  # settings.json: what stays put when a size is set (PAD-557)
#: Resize from: its top-left corner (X, Y) stays where it is, or its middle does
RESIZE_FROM = ("corner", "middle")


#: a sprite state that is on its way in or out (tree_show tries these last)
_PASSING = re.compile(r"fade|intro|reveal|enter|appear|slide|out|exit|leave", re.I)


class TreeEditMixin:
    """Mixed into ``TextScenesService``; uses its ``assets_dir``, ``_sel``, ``set``,
    ``ctx``, ``_tmpdir``, ``_bg``, ``_fonts``, ``_pending_texts``, ``_folder_state_written``."""

    # ------------------------------------------------------------------
    # data
    # ------------------------------------------------------------------
    def _tree_init(self):
        self._trees = None           # {card path: manifest} (lazy)
        self._tframe = {}            # card -> root frame shown
        self._tpins = {}             # card -> {node id: frame}
        self._tsel = None            # selected node id (the last one picked)
        self._tsels = []             # every selected node, in the order picked (PAD-279)
        self._tanchor = None         # where a Shift-click range in Layers starts
        self._tpeek = None           # a selected layer the game is not drawing now, drawn on top
        self._tforce = {}            # {card: node ids turned on in the preview only} (PAD-276)
        self._tview = {}             # (project, card) -> node ids hidden in the preview only
        self._tsolo = {}             # (project, card) -> (node shown alone, eyes, ons) before
        self._tstate_off = set()     # layers off only because of a switchable part's pick
        self._teye_off = set()       # ... and not turned on in the preview by their eye
        self._thead = set()          # ... the looks themselves, not what sits inside them
        self._tpart_off = set()      # layers inside a look that is off (their eye is their own)
        self._tdraws = []            # the draw list of the last render
        self._tworlds = {}
        self._tlit = {}              # what is drawn without a peek (the game's + the eyes')
        self._tparents = {}
        self._tman = None
        self._tbaked = {}             # (assets, card) -> (stock manifest, nodes it never draws)
        self._tonce = []             # notes for the next picture only (tree_show)
        self._ttoken = 0
        self._tdefault = {}          # card -> the stock scene's resting frame (costly to find)
        self._tcache = {}            # pictures read for the renders, kept while unchanged
        self._tsee = {}              # picture rel -> (picture, where a click goes through it)
        self._tlock = threading.Lock()
        self._tjob = None            # the newest render asked for (the worker takes it)
        self._trunning = False       # the render worker is up
        self._trev = 0               # bumped by every edit: the page knows when an image is new
        self._tshown_card = None     # the scene whose picture the canvas shows
        self._tplay = None           # the playback being drawn: {"cancel": bool, ...}
        self._ttry = {}              # PAD-1338: card -> {node: words the preview shows in a box
                                     # the game fills ("Show it with"); never written to the card}
        self._tlive = {}             # card -> (push result, "HH:MM:SS") handed to a running game
        self._tlive_job = None
        self._tlive_lock = threading.Lock()
        self._thist = {}             # (project, card) -> undo / redo lists of (ops, eyes) steps
        self._tbatches = []          # changes made to several scenes at once (PAD-528)
        self._telist = False         # the list of edits is open (PAD-540)
        self._tlast_job = None       # what the picture shown was drawn from (PAD-2354)
        self._tfan = SceneFan(self._tree_fan_post, self._tree_fan_show, self._tree_fan_say, "fan")

    def _tree_reset(self):
        self._trees = None
        self._filled_memo = None
        self._tdefault = {}
        self._tcache = {}
        self._tsee = {}
        self._tshown_card = None

    def _load_trees(self):
        if self._trees is None:
            path = os.path.join(self.assets_dir, "images", "scene_textures",
                                "scene_tree.json")
            try:
                with open(path, "r", encoding="utf-8") as f:
                    self._trees = json.load(f)
            except (OSError, ValueError):
                self._trees = {}
            # PAD-433: the lines the game lays out itself (middle, shrunk to fit), as it does
            from ..plugins.stern import game_text_layout
            for card, man in self._trees.items():
                game_text_layout.mark(man, card)
        return self._trees

    def _tree_card(self, scene_dir=None):
        """``(card path, stock manifest)`` of the scene in *scene_dir* (default: selected)."""
        want = (scene_dir or self._sel or "").replace("\\", "/").rstrip("/")
        if not want:
            return None, None
        for card, man in self._load_trees().items():
            if card.replace("\\", "/").rsplit("/", 1)[0] == want:
                if scene_dir is None and self._tree_hist(card) is None:
                    self._tree_track(card)
                return card, man
        return None, None

    # -- undo / redo (PAD-283) ---------------------------------------------
    # Every change to a scene's op list is one step, whatever made it (a drag, Draw 1:1, Show,
    # As shipped, a new tint), so Undo puts back the list as it was and Redo the one it undid.
    # A step is ``(ops, eyes)``: an eye click in Layers is a step too, though it never changes
    # the card (DragonRR, PAD-472: Undo stayed grey after hiding layers with their eyes).
    _tpics = None                 # the pictures of the draw going on (_tree_pictures), None outside one
    _preview_theme = 1            # the theme the scenes are drawn as (set_preview_theme)

    @property
    def _edits_dir(self):
        """PAD-2256: whose scene edits the editor shows and changes: the project (theme 1), or the project as the
        theme picked sees it (its own where it has its own version of a scene, else theme 1's)."""
        from ..plugins.stern import scene_edit
        return scene_edit.theme_dir(self.assets_dir, getattr(self, "_preview_theme", 1)) if self.assets_dir \
            else self.assets_dir

    def _own_scene(self, card):
        """The theme picked when it has its own version of scene *card*, else 1."""
        from ..plugins.stern import scene_edit
        return self._preview_theme if card and scene_edit.has_own(self._edits_dir, card) else 1

    def _hist_key(self, card):
        return self.assets_dir, card, self._own_scene(card)

    def _tree_hist(self, card):
        return self._thist.get(self._hist_key(card))

    def _tree_eyes(self, card):
        """The preview's eyes on *card* as an undo step keeps them: ``(shut, turned on, solo)``."""
        solo = self._tsolo.get((self.assets_dir, card))
        return (frozenset(self._tree_view_hidden(card)), frozenset(self._tforce.get(card) or ()),
                None if solo is None else (solo[0], frozenset(solo[1]), frozenset(solo[2])))

    def _tree_eyes_put(self, card, eyes):
        shut, ons, solo = eyes
        key = (self.assets_dir, card)
        self._tview[key] = set(shut)
        self._tforce[card] = set(ons)
        if solo is None:
            self._tsolo.pop(key, None)
        else:
            self._tsolo[key] = (solo[0], set(solo[1]), set(solo[2]))

    def _tree_track(self, card):
        """Note *card*'s op list and eyes; a change since they were last noted becomes an undo
        step."""
        ops = self._tree_ops(card)
        eyes = self._tree_eyes(card)
        h = self._tree_hist(card)
        if h is None:
            self._thist[self._hist_key(card)] = {"now": ops, "eyes": eyes,
                                                    "undo": [], "redo": []}
        elif ops != h["now"] or eyes != h["eyes"]:
            h["undo"].append((h["now"], h["eyes"]))
            del h["undo"][:-self._UNDO_STEPS]
            h["redo"] = []
            h["now"], h["eyes"] = ops, eyes
        return self._tree_hist(card)

    def _tree_eyes_moved(self, card):
        """An eye was clicked: one undo step, and the preview drawn again."""
        self._tree_track(card)
        self._render_tree_preview(self._sel)

    #: undo steps kept per scene
    _UNDO_STEPS = 200

    def _tree_ops(self, card):
        from ..plugins.stern import scene_edit
        return scene_edit.ops_for(self._edits_dir, card)

    def _tree_edited(self, card, man):
        from ..plugins.stern import scene_edit, text_colour
        # PAD-403: less the edits the project's scene already shows (its card was built with
        # them), which would otherwise move and size their nodes twice
        ops = self._tree_ops(card)
        edited, notes = scene_edit.apply_manifest(
            man, scene_edit.to_apply(self._edits_dir, card, man, ops))
        # PAD-438: its lines of text with the colour profile on, as the Write sets them
        try:
            lines, _w = text_colour.line_ops(self._edits_dir, card, edited, ops,
                                             bake=self._look_sw()["files"])
        except Exception:                            # noqa: BLE001
            log.exception("scene text colors")
            lines = []
        if lines:
            edited, _n = scene_edit.apply_manifest(edited, lines)
        # PAD-507: the score panel's lines as the machine shows them (their scene colour times
        # the one the game program paints, or the colour the project picks for them)
        try:
            from ..plugins.stern import score_colours
            game = score_colours.preview_ops(self.assets_dir, edited,
                                             bake=self._look_sw()["files"])
        except Exception:                            # noqa: BLE001
            log.exception("score panel colors")
            game = []
        if game:
            edited, _n = scene_edit.apply_manifest(edited, game)
        # PAD-981: a layout made over a kept picture at its own size draws it so
        scene_edit.mark_own_of(edited, self._edits_dir, card)
        return edited, notes

    def _tree_default(self, card):
        """The stock scene's resting frame (:func:`scene_eval.default_frame` draws every frame
        where something changes, so it is found once per scene)."""
        from ..plugins.stern import scene_eval
        if card not in self._tdefault:
            stock = self._load_trees().get(card)
            self._tdefault[card] = scene_eval.default_frame(stock) if stock else 1
        return self._tdefault[card]

    def _tree_frame(self, card, man):
        if card not in self._tframe:
            self._tframe[card] = self._tree_default(card)
        return self._tframe[card]

    # ------------------------------------------------------------------
    # drawing
    # ------------------------------------------------------------------
    def _tree_available(self, scene_dir):
        return self._tree_card(scene_dir)[0] is not None

    def _render_tree_preview(self, scene_dir, quiet=False):
        """Draw the scene (and the selected node's layers) on the render worker.  The picture
        on the canvas stays until the new one is ready - an edit never blanks it; the page
        shows it is updating (``tree_busy``), or, for a scene not drawn yet, that it is being
        drawn (``tree_loading``).  *quiet*: only the selection's layers change."""
        from ..core import staged_changes
        self._tpics = {}                         # PAD-2312: one draw asks for the pictures four times
        try:
            with staged_changes.held():
                self._render_tree_job(scene_dir, quiet)
        finally:
            self._tpics = None

    def _render_tree_job(self, scene_dir, quiet):
        from ..plugins.stern import scene_eval
        card, stock = self._tree_card(scene_dir)
        if not quiet:
            self._play_stop()
            self._tfan.clear()
        self._ttoken += 1
        token = self._ttoken
        man, notes = self._tree_edited(card, stock)
        frame = self._tree_frame(card, stock)
        pins = dict(self._tpins.get(card) or {})
        worlds = {}
        self._tparents = {n["id"]: (par["id"] if par else None)
                          for n, par, _d in _walk_man(man)}
        peek = self._tpeek if self._tpeek is not None and self._tpeek == self._tsel else None
        force = self._tree_force_set(card, peek)
        # the sprites a peek sits in are only its way in: drawing them whole showed every
        # other layer in them (DragonRR, PAD-284)
        through = self._tree_ancestors(peek) - self._tree_force_set(card) if peek else set()
        # the game's eye (red) never changes the preview: a layer hidden in the game is drawn
        # as the game would without it; the preview's own eye (blue) hides it here (DragonRR,
        # PAD-293).  A picked sprite shows every layer in it, those hidden with the preview's
        # eye too, and a picked layer is seen through the sprites it sits in; the eyes are not
        # changed (DragonRR, PAD-286, PAD-289)
        unveil = self._tree_hidden(card)
        view = self._tree_view_hidden(card)
        if peek is not None:
            # a DELETED layer (hidden in the game and here, PAD-391) stays hidden in a picked
            # sprite; only picking it itself shows it (DragonRR: "to avoid confusion")
            deleted = view & unveil
            gone = (view - {peek} - (self._tree_inside(peek, view) - deleted)
                    - self._tree_ancestors(peek))
        else:
            gone = view
        draws = scene_eval.draw_list(man, frame, pins=pins, worlds=worlds, show=peek,
                                     force=force, through=through, unveil=unveil,
                                     hidden=gone)
        self._fit_kept(draws, worlds)
        draws = _with_tries(draws, self._tree_tries(card, man))
        # what the eyes show: a layer the eye turned on is on, even though the plain draw has
        # it off (DragonRR, PAD-280: the eyes stayed crossed); a peek is only while selected
        mine = self._tree_force_set(card) if peek is not None else force
        if peek is None:
            lit = worlds
        else:
            lit = {}
            scene_eval.draw_list(man, frame, pins=pins, worlds=lit, force=mine,
                                 unveil=unveil, hidden=view)
        # only a look itself has the eye that turns it on; what sits inside it keeps its own
        # eye (DragonRR, PAD-285: "as Fusion would")
        self._tstate_off, self._thead = self._state_off(man, lit)
        self._teye_off = (self._tstate_off & self._thead) - set(lit)
        self._tpart_off = self._tstate_off - self._thead - set(lit)
        self._tlit = lit
        self._tdraws, self._tworlds, self._tman = draws, worlds, man
        new_scene = card != self._tshown_card
        state = {"tree": True, "animated": False, "screens": []}
        if new_scene:
            self._tfan.clear()
            state.update(frames=[], orig_frames=[], tree_layers=None, tree_loading=True, tree_busy=False,
                         can_save=False, can_video=False, canvas_msg="")
        elif not quiet:
            state.update(tree_busy=True)
        self.set(**state)
        once, self._tonce = self._tonce, []
        self._tree_publish(card, man, frame, list(notes) + once)
        self.set(pic_note=self._missing_note(draws))
        sels = self._tree_sels()
        sel = sels[0] if len(sels) == 1 else ",".join(str(n) for n in sels) or None
        split = self._tree_split(draws, sels) if sels else set()
        job = {"token": token, "rev": self._trev, "card": card, "man": man, "frame": frame,
               "pins": pins, "draws": draws, "bg": self._bg, "sel": sel if split else None,
               "view": self._machine_view(), "as_made": self._as_made(),
               "split": split, "text_edits": self._pending_texts(card, None),
               "colors": self._pending_colors(card), "tmp": self._tmpdir(),
               "cache": self._tcache, "assets": self.assets_dir,
               "pictures": self._tree_pictures(), "sizes": self._tree_sizes()}
        if self._wipe_on(card):
            job["orig"] = self._wipe_still(card, stock, frame, job["view"], pins=pins,
                                           show=peek, force=force, through=through,
                                           unveil=unveil, hidden=gone)
        self._tlast_job = job
        with self._tlock:
            self._tjob = job
            start = not self._trunning
            self._trunning = True
        if start:
            threading.Thread(target=self._tree_worker, daemon=True, name="scene-tree").start()

    # ------------------------------------------------------------------
    # the scene's layers spread apart (PAD-2354)
    # ------------------------------------------------------------------
    def _tree_fan_post(self, fn, *args):
        if self._alive:
            self.ctx.loop.post(fn, *args)

    def _tree_fan_show(self, fan, busy):
        self.set(tree_fan=fan, tree_fan_busy=busy)

    def _tree_fan_say(self, text):
        self.window.toast(text, "info")

    @rpc
    def tree_fan(self, on=True):
        """Draw every layer of the scene by itself, for the page to spread apart; *on* False
        folds it."""
        job = self._tlast_job
        if not on:
            self._tfan.clear()
            return True
        if job is None or self._tman is None or self._tree_card()[0] != job["card"]:
            return False
        self._play_stop()
        fonts, draws = self._fonts, job["draws"]
        if self._tpeek is not None:
            # the preview draws a picked layer on top of the rest; here each is in its own place
            from ..plugins.stern import scene_eval
            worlds = {}
            draws = scene_eval.draw_list(job["man"], job["frame"], pins=job["pins"], worlds=worlds,
                                         force=self._tree_force_set(job["card"]),
                                         unveil=self._tree_hidden(job["card"]),
                                         hidden=self._tree_view_hidden(job["card"]))
            self._fit_kept(draws, worlds)
            draws = _with_tries(draws, self._tree_tries(job["card"], job["man"]))

        def draw():
            from ..plugins.stern import fontrender, scene_render
            back, layers = scene_render.render_layers(
                job["assets"], job["man"], job["frame"], pins=job["pins"],
                fonts=fontrender.load_fonts(job["assets"]) if fonts is None else fonts,
                background=job["bg"], colors=job["colors"], text_edits=job["text_edits"],
                draws=draws, cache=dict(job["cache"]), pictures=job["pictures"],
                sizes=job["sizes"], view=job["view"], as_made=job["as_made"])
            return back, layers, {d["node"]: d["path"][-1] for d in draws}

        self._tfan.start(job["tmp"], draw)
        return True

    def _tree_ancestors(self, nid):
        """The sprites *nid* sits in, up to the root."""
        out, p, hops = set(), self._tparents.get(nid), 0
        while p is not None and hops < 256:
            out.add(p)
            p, hops = self._tparents.get(p), hops + 1
        return out

    def _tree_hidden(self, card):
        """The nodes hidden in the game (Write leaves them out; their row's red stop sign): a
        hide edit, or a node the card itself has hidden (_tree_baked) that is not put back."""
        off, back = set(), set()
        for op in self._tree_ops(card):
            if op["op"] == "visible":
                (back if op.get("on") else off).add(op.get("node"))
        return off | (self._tree_baked(card) - back)

    def _tree_baked(self, card):
        """The nodes the card's own scene never draws (PAD-535, DragonRR): a hide an earlier
        Write put on the card ("visible" sets its keyframes to never shown) that is part of the
        scene once the project is extracted from that card.  No stock scene has one (0 of
        2,777 nodes on Godzilla LE 1.16), so it is known by that alone."""
        man = (self._load_trees() or {}).get(card)
        if man is None:
            return set()
        key = (self.assets_dir, card)
        got = self._tbaked.get(key)
        if got is None or got[0] is not man:
            got = (man, {n["id"] for n, _p, _d in _walk_man(man)
                         if not n.get("added") and n.get("kf")
                         and all(not v for _f, v in n["kf"])})
            self._tbaked[key] = got
        return got[1]

    def _tree_view_hidden(self, card):
        """The nodes hidden in the preview with their eye (the card is not changed).  As in
        Photoshop or Fusion the eye is the view only; hiding in the game is its own mark (a
        struck-through row, like Fusion's Suppress).  A scene opened for the first time starts
        with its eyes shut on what the game hides; after that the two are apart until the
        scene is reset (DragonRR, PAD-293)."""
        key = (self.assets_dir, card)
        if key not in self._tview:
            self._tview[key] = set(self._tree_hidden(card))
        return self._tview[key]

    def _tree_view_follow(self, card, nodes, on):
        """Hiding a layer in the game shuts its eye too, and putting it back opens it, so the
        preview shows what the card will (DragonRR, PAD-407: a name hidden in the game was
        still drawn over the one replacing it).  The eye can still be opened again to see a
        layer the game leaves out; the card is not changed by it."""
        view = self._tree_view_hidden(card)
        self._tsolo.pop((self.assets_dir, card), None)
        for node in nodes:
            if on:
                view.discard(node)
            else:
                view.add(node)

    def _tree_view_reset(self, card=None):
        """The preview's eyes back to the game's: for *card*, or every scene."""
        for store in (self._tview, self._tsolo):
            for key in [k for k in store
                        if k[0] == self.assets_dir and (card is None or k[1] == card)]:
                del store[key]
        for c in [c for c in self._tforce if card is None or c == card]:
            del self._tforce[c]

    def _tree_inside(self, nid, nodes):
        """Those of *nodes* that sit inside *nid*, however deep."""
        return {n for n in nodes if nid in self._tree_ancestors(n)}

    def _tree_hidden_in(self, man, nid, hidden):
        """The name of the nearest sprite *nid* sits in that is one of *hidden*, or ""."""
        p, hops = self._tparents.get(nid), 0
        while p is not None and hops < 256:
            if p in hidden:
                got = [n for n, _par, _d in _walk_man(man) if n["id"] == p]
                return got[0]["name"] if got else ""
            p, hops = self._tparents.get(p), hops + 1
        return ""

    def _tree_force_set(self, card, peek=None):
        """The layers turned on in the preview, and a selected layer that is off only because
        of a switchable part's pick with the sprites it sits in: a picture inside a sprite that
        is off has to have that sprite on to be seen while it is selected.  A selected layer
        inside a sprite hidden with its eye is seen through it too (DragonRR, PAD-286: "it
        should override and show"; it said the game never draws it).  A layer turned on by its
        eye does not turn on the part it sits in: it shows when that part is on, as in an
        editor's layers (DragonRR, PAD-285: "only if the head of that tree is made
        visible").  What counts as hidden here is the preview's eye (PAD-293)."""
        hidden = self._tree_view_hidden(card)
        out = set(self._tforce.get(card) or ())
        veiled = self._tree_ancestors(peek) & hidden if peek is not None else set()
        if peek is not None and (peek in self._tstate_off or veiled):
            p, hops = peek, 0
            while p is not None and hops < 256:
                out.add(p)
                p, hops = self._tparents.get(p), hops + 1
        return out - (hidden - veiled)

    def _state_off(self, man, worlds):
        """``(off, heads)``: the layers the game is not drawing at this moment only because a
        switchable part (a sprite the game's code picks a look of: the energy meter's Level
        0..6) shows another of its looks - there at every moment, unlike a layer the timeline
        has not reached (DragonRR, PAD-276: "PAD is choosing, not the game") - and of those,
        the looks themselves (the heads); the rest sit inside a look that is off."""
        from ..plugins.stern import scene_eval
        seek = {nid for nid, _p, _l, _f in scene_eval.seekable(man)}
        out, heads = set(), set()
        for n, par, _d in _walk_man(man):
            if n["id"] in worlds or par is None:
                continue
            if par["id"] in worlds:
                if par["id"] in seek and any(v for _f, v in n["kf"]):
                    out.add(n["id"])
                    heads.add(n["id"])
            elif par["id"] in out:
                out.add(n["id"])
        return out, heads

    @rpc
    def tree_force(self, node, on):
        """Turn a layer that is off only because of a switchable part's pick on (or back off)
        in the preview, where it sits in the layers; the card is not changed."""
        card, _man = self._tree_card()
        if card is None:
            return False
        node = int(node)
        self._tsolo.pop((self.assets_dir, card), None)     # an eye click ends a solo
        got = self._tforce.setdefault(card, set())
        if on:
            got.add(node)
        else:
            got.discard(node)
        self._tree_eyes_moved(card)
        return True

    @rpc
    def tree_view(self, node, on):
        """A layer's eye (DragonRR, PAD-293): hide it in the preview, or show it again,
        without changing the card.  A layer off only because of a switchable part's pick is
        turned on (or back off) with :meth:`tree_force`."""
        return self.tree_view_many([node], on)

    @rpc
    def tree_view_solo(self, node):
        """Alt+click on an eye, as in Photoshop: the preview shows that layer alone (with
        the sprites it sits in and what is inside it); Alt+click it again and every eye is
        as it was.  Alt+click on another layer's eye moves the solo there.  The card is not
        changed."""
        card, man = self._tree_card()
        if card is None or self._tman is None:
            return False
        node = int(node)
        key = (self.assets_dir, card)
        got = self._tsolo.get(key)
        if got is not None and got[0] == node:
            del self._tsolo[key]
            self._tview[key] = set(got[1])
            self._tforce[card] = set(got[2])
        else:
            if got is None:
                got = (None, set(self._tree_view_hidden(card)),
                       set(self._tforce.get(card) or ()))
            self._tsolo[key] = (node, got[1], got[2])
            chain = {node} | self._tree_ancestors(node)
            everything = {n["id"] for n, _p, _d in _walk_man(self._tman)}
            keep = chain | self._tree_inside(node, everything)
            self._tview[key] = everything - keep
            self._tforce[card] = set(got[2]) | (chain & self._tstate_off)
        self._tree_eyes_moved(card)
        return True

    @rpc
    def tree_view_many(self, nodes, on):
        card, _man = self._tree_card()
        if card is None:
            return False
        view = self._tree_view_hidden(card)
        self._tsolo.pop((self.assets_dir, card), None)     # an eye click ends a solo
        for node in self._tree_nodes(nodes):
            if on:
                view.discard(node)
            else:
                view.add(node)
        self._tree_eyes_moved(card)
        return True

    @rpc
    def tree_view_reset(self):
        """The preview's eyes back to the game's for this scene (the card is not changed)."""
        card, _man = self._tree_card()
        if card is None:
            return False
        self._tree_view_reset(card)
        self._tree_eyes_moved(card)
        return True

    def _missing_note(self, draws):
        """DragonRR's missing background: pictures the scene draws that this project folder
        does not have (an extract without Images) are left out of the preview - say so."""
        picks = self._tree_pictures()
        missing = set()
        for d in draws:
            rel = d.get("image") if d["kind"] in ("bitmap", "flip") else None
            if not rel or (picks.get(rel) or {}).get("path"):
                continue
            if not os.path.isfile(os.path.join(self.assets_dir, "images", *rel.split("/"))):
                missing.add(rel)
        if not missing:
            return ""
        n = len(missing)
        return ("%d picture%s this scene draws %s not in this project folder, so the preview "
                "leaves %s out (a background can be one of them). Extract the card again with "
                "Images ticked on the Extract tab to see %s." % (
                    n, "" if n == 1 else "s", "is" if n == 1 else "are",
                    "it" if n == 1 else "them", "it" if n == 1 else "them"))

    def _tree_pictures(self):
        """The Images tab's picks (read each time: they change on another tab); with a theme
        shown (Simon: "a drop down in scenes to show the scene as it will appear in theme N"),
        that theme's pictures and colours over them."""
        from ..plugins.stern import scene_render
        kept = self._tpics                       # what this draw has worked out already, only to be read
        if kept is None:
            return scene_render.pending_pictures(self._edits_dir, bake=self._look_sw()["files"])
        if "pics" not in kept:
            kept["pics"] = scene_render.pending_pictures(self._edits_dir, bake=self._look_sw()["files"])
        return kept["pics"]

    def on_image_set(self, n):
        """The themes picker (Images or Scenes, one theme for both: Simon, 2026-11-29) picked theme *n*: the scenes
        are drawn as it shows them."""
        if int(n or 1) != getattr(self, "_preview_theme", 1):
            self.set_preview_theme(n)

    @rpc
    def set_preview_theme(self, n):
        """The Scenes tab's theme drop-down: draw the scenes as theme *n* will show them. The editor changes the
        theme's own version of a scene where it has one (PAD-2256), else theme 1's."""
        try:
            n = max(1, int(n or 1))
        except (TypeError, ValueError):
            n = 1
        self._preview_theme = n
        self.set(preview_theme=n)
        self._restate_list()
        self.pictures_changed()
        return n

    def _look_sw(self):
        """The preview's three switches (PAD-330): the whole screen overlay, the
        individual files correction and the machine screen, each on or off, as they were
        left last time (PAD-348)."""
        sw = getattr(self, "_lsw", None)
        if sw is None:
            sw = self._lsw = look_switches.initial(self.window, "scenes")
        return sw

    def _machine_view(self):
        """How the machine's screen will show the frame (PAD-312), through the preview's
        overlay and screen switches (PAD-330); None with both off."""
        sw = self._look_sw()
        if not (sw["overlay"] or sw["screen"]):
            return None
        try:
            from ..core import colour_profile
            return colour_profile.machine_view(self.assets_dir, overlay_on=sw["overlay"],
                                               screen_on=sw["screen"])
        except Exception:                            # noqa: BLE001
            log.exception("machine view")
            return None

    def _publish_look(self):
        """The switches and what each one names, for the row under the preview."""
        parts = None
        try:
            from ..core import colour_profile
            parts = colour_profile.preview_parts(self.assets_dir)
        except Exception:                            # noqa: BLE001
            log.exception("preview parts")
        sw = dict(self._look_sw())
        self.set(look={"sw": sw, "parts": parts}, machine_look=any(sw.values()))

    def _look_changed(self):
        self._publish_look()
        if self._sel:
            self._trev = getattr(self, "_trev", 0) + 1
            self._render_preview(self._sel)

    @rpc
    def set_look_part(self, part, on):
        """One of the preview's three switches: "overlay", "files" or "screen".  Only the
        preview changes; nothing staged for the card moves."""
        if part not in ("overlay", "files", "screen"):
            return False
        self._look_sw()[part] = bool(on)
        look_switches.save(self.window, "scenes", self._look_sw())
        self._look_changed()
        return True

    def _as_made(self):
        """⚙ Scenes: switched-off files in their own colors (PAD-325).  Off by default
        since PAD-339: the Machine screen reaches the whole frame, an added test card too."""
        var = getattr(self.window, "scenes_own_colours_var", None)
        try:
            return False if var is None else bool(var.get())
        except Exception:                            # noqa: BLE001
            return False

    @rpc
    def set_machine_look(self, on):
        """All three preview switches at once: as on the machine, or the PC's own colours
        (what the single As on the machine tick did before PAD-330)."""
        sw = self._look_sw()
        for k in sw:
            sw[k] = bool(on)
        look_switches.save(self.window, "scenes", sw)
        self._look_changed()
        return True

    def _tree_sizes(self):
        from ..plugins.stern import scene_render
        if getattr(self, "_tsizes", None) is None or self._tsizes[0] != self.assets_dir:
            self._tsizes = (self.assets_dir, scene_render.picture_sizes(self.assets_dir))
        return self._tsizes[1]

    def refresh_view(self):
        """The Scenes tab came forward again: another tab may have replaced a picture or
        imported a font since this scene was drawn, so draw it again (fonts re-read)."""
        if not self._alive or not self._sel:
            return
        self._fonts = None
        self._tsizes = None
        self._tree_unselect()                    # it comes back with nothing selected (PAD-294)
        self._restate_list()                     # a Write since: its scenes are written now
        if self._tree_available(self._sel):
            self._render_tree_preview(self._sel, quiet=True)
        else:
            self._render_preview(self._sel)

    # ------------------------------------------------------------------
    # playing the animation (DragonRR: "play the animation as well as step through it")
    # ------------------------------------------------------------------
    _PLAY_SCALE = 0.5                # frames are drawn at half size: 4x fewer pixels

    def _play_stop(self):
        if self._tplay is not None:
            self._tplay["cancel"] = True
            self._tplay = None
            self.set(tree_play=None)

    @rpc
    def tree_play(self, on=True):
        """Play the scene's timeline on the canvas: every frame drawn once in the background
        (identical frames drawn once, at half size), handed to the page as they are ready; the
        page plays them at the scene's own frame rate.  *on* False stops."""
        from ..plugins.stern import scene_eval
        self._play_stop()
        if not on:
            return True
        self._tfan.clear()
        card, stock = self._tree_card()
        if card is None or self._tman is None:
            return False
        man = self._tman
        frames = int(man["root"].get("frames") or 1)
        if frames < 2:
            return False
        pins = dict(self._tpins.get(card) or {})
        fps = float((man.get("stage") or [0, 0, 30])[2] or 30)
        state = self._tplay = {"cancel": False}
        job = {"man": man, "pins": pins, "frames": frames, "bg": self._bg,
               "tries": self._tree_tries(card, man),
               "unveil": set(self._tree_hidden(card)),
               "hidden": set(self._tree_view_hidden(card)),
               "text_edits": self._pending_texts(card, None), "colors": self._pending_colors(card),
               "pictures": self._tree_pictures(), "sizes": self._tree_sizes(),
               "view": self._machine_view(), "as_made": self._as_made(),
               "tmp": self._tmpdir(), "assets": self.assets_dir, "cache": self._tcache}
        if self._wipe_on(card):
            job["orig"] = self._wipe_play(card, stock)
        self.set(tree_play={"run": "p%d" % id(state), "fps": fps, "frames": frames,
                            "map": [], "srcs": [], "done": False,
                            # PAD-2298: the same frames of the unedited scene, for the wipe
                            "orig": {"map": [], "srcs": []} if job.get("orig") else None})
        threading.Thread(target=self._play_draw, args=(state, job), daemon=True,
                         name="scene-play").start()
        return True

    def _play_draw(self, state, job):
        import time
        from ..plugins.stern import scene_eval, scene_render
        s = self._PLAY_SCALE
        shrink = (s, 0.0, 0.0, s, 0.0, 0.0)

        def track(name, man, **look):
            w, h = man["stage"][0], man["stage"][1]
            return {"name": name, "man": man, "look": look, "srcs": [], "map": [], "prev": None,
                    "small": dict(man, stage=[round(w * s), round(h * s)] + list(man["stage"][2:])),
                    "inks": {}}      # every line of text laid out once for the whole play

        def draw(t, f, unveil, hidden, tries):
            draws = scene_eval.draw_list(t["man"], f, pins=job["pins"], play=True,
                                         unveil=unveil, hidden=hidden)
            draws = _with_tries(draws, tries)
            if t["prev"] is None or not scene_eval._same(draws, t["prev"]):
                t["prev"] = draws
                scaled = [dict(d, m=scene_eval.compose(shrink, d["m"])) for d in draws]
                img = scene_render.render_tree(
                    job["assets"], t["small"], draws=scaled, background=job["bg"],
                    sizes=job["sizes"], inks=t["inks"], view=job.get("view"), **t["look"])
                path = os.path.join(job["tmp"], "%s_%d.png" % (t["name"], len(t["srcs"])))
                if img is not None:
                    img.save(path, compress_level=1)
                t["srcs"].append(path if img is not None else "")
            t["map"].append(len(t["srcs"]) - 1)

        tag = "p%d" % id(state)                     # = tree_play's "run"
        main = {"srcs": [], "map": []}
        o, orig = job.get("orig"), None
        last = 0.0
        try:
            if self._fonts is None:
                from ..plugins.stern import fontrender as fr
                self._fonts = fr.load_fonts(job["assets"])
            main = track(tag, job["man"], fonts=self._fonts, colors=job["colors"],
                         text_edits=job["text_edits"], cache=job["cache"],
                         pictures=job["pictures"], as_made=job.get("as_made", False))
            if o:
                orig = track(tag + "o", o["man"], cache={}, **self._wipe_looks())
            # each frame drawn as soon as it is worked out (a held stretch is drawn once), so
            # the first is on the page at once, not after the whole timeline is (PAD-261:
            # Godzilla's credits waited ~5 s for all 120)
            for f in range(1, job["frames"] + 1):
                if state["cancel"]:
                    return
                draw(main, f, job["unveil"], job["hidden"], job.get("tries"))
                if orig:
                    draw(orig, min(f, o["frames"]), job["unveil"], o["hidden"], o["tries"])
                now = time.time()
                if f == 1 or now - last > 0.4 or f == job["frames"]:
                    last = now
                    self.ctx.loop.post(self._play_publish, state, list(main["map"]),
                                       list(main["srcs"]), f == job["frames"],
                                       orig and {"map": list(orig["map"]),
                                                 "srcs": list(orig["srcs"])})
        except Exception:                            # noqa: BLE001
            if state["cancel"]:
                return                               # stopped (a close drops the folder)
            log.exception("scene play")
            n = len(orig["map"]) if orig else len(main["map"])
            self.ctx.loop.post(self._play_publish, state, list(main["map"])[:n],
                               list(main["srcs"]), True,
                               orig and {"map": list(orig["map"]), "srcs": list(orig["srcs"])})

    def _play_publish(self, state, index, srcs, done, orig=None):
        if state is not self._tplay or state["cancel"]:
            return
        cur = dict(self.store.get(self.ns, "tree_play") or {})
        if not cur:
            return
        cur.update(map=index, srcs=srcs, done=done, orig=orig)
        self.set(tree_play=cur)

    # ------------------------------------------------------------------
    # the scene as a video (PAD-365: "save a scene as a video, and all of them in one click")
    # ------------------------------------------------------------------
    @staticmethod
    def _tree_frame_count(man):
        return max(1, int((man or {}).get("root", {}).get("frames") or 1))

    @staticmethod
    def _tree_fps(man):
        return float(((man or {}).get("stage") or [0, 0, 30])[2] or 30)

    def _tree_video_job(self, card, man):
        """What drawing every frame of *card*'s scene *man* needs, gathered on the UI thread
        so the worker never touches the editor's state: the same picture Play shows, at full
        size (the preview eyes, the seeks, the backdrop, the Machine screen)."""
        return {"man": man, "pins": dict(self._tpins.get(card) or {}),
                "frames": self._tree_frame_count(man), "fps": self._tree_fps(man),
                "bg": self._bg, "unveil": set(self._tree_hidden(card)),
                "hidden": set(self._tree_view_hidden(card)),
                "text_edits": self._pending_texts(card, None),
                "colors": self._pending_colors(card),
                "pictures": self._tree_pictures(), "sizes": self._tree_sizes(),
                "view": self._machine_view(), "as_made": self._as_made(),
                "assets": self.assets_dir, "cache": self._tcache}

    def _tree_frames(self, job, state, progress=None):
        """Every frame of the scene's timeline, full size, one ``PIL.Image`` at a time (a
        held stretch is drawn once and given again).  Worker-side; stops when
        ``state["cancel"]``.  *progress(frame)* is called as each frame is handed over."""
        from ..plugins.stern import scene_eval, scene_render
        if self._fonts is None:
            from ..plugins.stern import fontrender as fr
            self._fonts = fr.load_fonts(job["assets"])
        inks = {}
        img, prev = None, None
        for f in range(1, job["frames"] + 1):
            if state.get("cancel"):
                return
            draws = scene_eval.draw_list(job["man"], f, pins=job["pins"], play=True,
                                         unveil=job["unveil"], hidden=job["hidden"])
            if prev is None or not scene_eval._same(draws, prev):
                prev = draws
                img = scene_render.render_tree(
                    job["assets"], job["man"], draws=draws, fonts=self._fonts,
                    background=job["bg"], colors=job["colors"],
                    text_edits=job["text_edits"], cache=job["cache"],
                    pictures=job["pictures"], sizes=job["sizes"], inks=inks,
                    view=job.get("view"), as_made=job.get("as_made", False))
            if progress is not None:
                progress(f)
            yield img

    def _tree_split(self, draws, nids):
        """The indices of *draws* the nodes *nids* draw (themselves and what is inside them):
        they run together in draw order, or the canvas gets no layers for them."""
        nids = {nids} if isinstance(nids, int) else set(nids)
        got = []
        for i, d in enumerate(draws):
            p, hops = d["node"], 0
            while p is not None and p not in nids and hops < 256:
                p, hops = self._tparents.get(p), hops + 1
            if p in nids:
                got.append(i)
        if not got or got[-1] - got[0] + 1 != len(got):
            return set()
        return set(got)

    def _tree_worker(self):
        """One render at a time, always the newest asked for: a burst of edits draws once
        for the last of them, not once each."""
        while True:
            with self._tlock:
                job, self._tjob = self._tjob, None
                if job is None:
                    self._trunning = False
                    return
            img, paths = self._tree_draw(job)
            see = self._tree_see(job) if img is not None else {}
            with self._tlock:
                newer = self._tjob is not None
            if not newer:
                self.ctx.loop.post(self._tree_show, job, img, paths, see)

    def _tree_draw(self, job):
        from ..plugins.stern import scene_render
        got = None
        try:
            if self._fonts is None:
                from ..plugins.stern import fontrender as fr
                self._fonts = fr.load_fonts(job["assets"])
            got = scene_render.render_tree(
                job["assets"], job["man"], job["frame"], pins=job["pins"], fonts=self._fonts,
                background=job["bg"], colors=job["colors"], text_edits=job["text_edits"],
                draws=job["draws"], cache=job["cache"], split=job["split"] or None,
                pictures=job.get("pictures"), sizes=job.get("sizes"), view=job.get("view"),
                as_made=job.get("as_made", False))
        except Exception:                            # noqa: BLE001
            log.exception("scene tree render")
        if got is None:
            return None, {}
        parts = got if isinstance(got, dict) else {"full": got}
        paths = {}
        for key in ("full", "under", "sel", "over"):
            if key not in parts:
                continue
            path = os.path.join(job["tmp"], "t%d%s.png" % (
                job["token"], "" if key == "full" else "_" + key))
            try:
                parts[key].save(path, compress_level=1)
            except OSError:
                break
            paths[key] = path
        if "full" not in paths:
            return None, {}
        if job.get("orig"):
            paths["orig"] = self._wipe_draw(job)     # PAD-2298
        return parts["full"], paths

    def _tree_see(self, job):
        """PAD-512: ``{picture rel: scene_render.see_through}`` for each picture the render
        drew that can be clicked through somewhere: the page's click test goes on to what is
        under it there.  Read from the pictures the render has just loaded."""
        from ..plugins.stern import scene_render
        out = {}
        for d in job["draws"]:
            rel = d.get("image")
            if d["kind"] not in ("bitmap", "flip") or not rel or rel in out:
                continue
            try:
                img = scene_render._picture(job["assets"], rel, job["cache"],
                                            job.get("pictures"), job.get("sizes"))
                got = self._tsee.get(rel)
                if got is None or got[0] is not img:
                    got = self._tsee[rel] = (img, scene_render.see_through(img))
            except Exception:                        # noqa: BLE001
                log.exception("scene tree see-through")
                continue
            if got[1] is not None:
                out[rel] = got[1]
        return out

    def _tree_show(self, job, img, paths, see=None):
        if job["token"] != self._ttoken or not self._alive:
            return
        full = paths.get("full", "")
        self._preview_full = img
        self._frames_full = [img] if img is not None else []
        self._tshown_card = job["card"]
        layers = None
        if job["sel"] is not None and all(k in paths for k in ("under", "sel", "over")):
            layers = {"node": job["sel"], "under": paths["under"], "sel": paths["sel"],
                      "over": paths["over"]}
        orig = paths.get("orig")
        self.set(frames=[full] if full else [], orig_frames=[orig] if orig else [],
                 tree_layers=layers, tree_busy=False,
                 tree_loading=False, tree_img_rev=job["rev"], can_save=img is not None,
                 tree_see=see or {},
                 # PAD-365: a scene that moves exports as a video
                 can_video=img is not None and self._tree_frame_count(job["man"]) > 1,
                 canvas_msg="" if full else "nothing could be drawn")
        keep = {os.path.basename(p) for p in paths.values()}
        tmp = self._tmpdir()
        for name in os.listdir(tmp):
            if name.startswith(("t", "orig_")) and name not in keep:
                try:
                    os.remove(os.path.join(tmp, name))
                except OSError:
                    pass

    def _tree_publish(self, card, man, frame, notes=()):
        """Everything the page shows about the scene's tree: the moment, the states, the
        outlines to pick from, the layers and the selection."""
        from ..plugins.stern import scene_edit, scene_eval
        w, h = int(man["stage"][0]), int(man["stage"][1])
        hits = []
        filled = self._tree_filled(card, man)
        painted = self._tree_painted(man)
        for d in self._tdraws:
            if d["mul"][3] <= 0.01 or d["kind"] not in ("bitmap", "text", "flip"):
                continue
            hits.append({"id": d["node"], "name": d["path"][-1], "kind": d["kind"],
                         "path": " › ".join(d["path"]),
                         # PAD-512: the picture, for its clear parts (tree_see)
                         "img": d.get("image") if d["kind"] != "text" else None,
                         "filled": d["node"] in filled,
                         # PAD-515: a line the game paints gets an outline of its own
                         "painted": d["node"] in painted,
                         "pts": [[round(x, 1), round(y, 1)] for x, y in
                                 scene_eval.outline(d)]})
        rest = self._tree_default(card)
        moments = [{"value": "f:%d" % rest, "label": "Resting (frame %d)" % rest}]
        for name, f in sorted(man["root"]["labels"], key=lambda x: x[1]):
            moments.append({"value": "f:%d" % f, "label": "%s (frame %d)" % (name, f)})
        pins = self._tpins.get(card) or {}
        states = []
        for nid, path, labels, frames in scene_eval.seekable(man):
            opts = [{"value": "", "label": "As it rests"}]
            opts += [{"value": str(f), "label": "%s (%d)" % (n, f)}
                     for n, f in sorted(labels, key=lambda x: x[1])]
            # PAD-531: a layer's Show this look pins the frame it shows best at, maybe no label's
            if nid in pins and not any(o["value"] == str(pins[nid]) for o in opts):
                at = next((n for n, a, b in scene_eval.sections(labels, frames)
                           if a <= pins[nid] <= b), None)
                opts.append({"value": str(pins[nid]), "label": "%s (%d)" % (at, pins[nid])
                             if at else "Frame %d" % pins[nid]})
            states.append({"node": nid, "name": path[-1], "path": " › ".join(path),
                           "value": str(pins[nid]) if nid in pins else "", "options": opts})
        ops = self._tree_ops(card)
        edited_nodes = {}
        for op in ops:
            key = op.get("node", op.get("id"))
            edited_nodes.setdefault(key, []).append(scene_edit.describe(op))
        drawn = {d["node"] for d in self._tdraws}
        view = self._tree_view_hidden(card)
        game_hidden, baked = self._tree_hidden(card), self._tree_baked(card)
        layers = []
        index = scene_edit._man_index(man)
        looks = scene_eval.looks(man)
        have, memo = {}, {}
        # PAD-312: each picture's colour switch (the chosen-files profile baked into it)
        from ..core import colour_profile as _cp
        settings = _cp.asset_settings(self._edits_dir)
        unlock = self._colour_unlock()
        built = _cp.built_image_rels(self.assets_dir)
        picks = self._tree_pictures()
        added_ops = {int(op["id"]): op for op in ops
                     if op.get("op") == "add_picture" and op.get("id") is not None}
        # PAD-438: a line of text's switch (its own, or its coloured font's picture's)
        from ..core import staged_changes as _sc
        from ..plugins.stern import text_colour as _tc
        sidecar = _sc.load(self.assets_dir) if unlock["offered"] else {}
        fonts = _tc.fonts_by_key(self.assets_dir) if unlock["offered"] else {}
        for n, parent, depth in _walk_man(man):
            kind = _kind_of(man, n)
            pics = []
            for rel in _pics_of(man, n, memo):
                if rel not in have:
                    have[rel] = os.path.isfile(
                        os.path.join(self.assets_dir, "images", *rel.split("/")))
                if have[rel]:
                    pics.append(rel)
            if kind == "Text":
                color = (_text_switch(self._edits_dir, card, man, n, ops, sidecar, fonts,
                                      picks, settings, unlock["on"], built)
                         if unlock["offered"] else None)
            else:
                color = _colour_switch(n, kind, pics, picks, settings, added_ops.get(n["id"]),
                                       unlock["on"], built)
            layers.append({"id": n["id"], "name": n["name"], "depth": depth, "kind": kind,
                           "parent": parent["id"] if parent is not None else None,
                           "group": kind in _GROUP_KINDS,
                           "pics": ["images/" + rel for rel in pics],
                           "text": _text_of(man, n, kind),
                           "color": color,
                           "drawn": n["id"] in drawn or n["id"] in self._tworlds,
                           "state_off": n["id"] in self._teye_off,
                           "part_off": n["id"] in self._tpart_off,
                           "shown": n["id"] in (self._tforce.get(card) or ()),
                           "added": bool(n.get("added")),
                           "filled": filled.get(n["id"]),
                           "painted": n["id"] in painted,
                           "hidden": n["id"] in game_hidden,
                           "baked": n["id"] in baked,
                           "view_off": n["id"] in view,
                           # PAD-531: the look of a switchable part it is drawn in
                           "look": _look_of(looks.get(n["id"])),
                           "edits": "; ".join(edited_nodes.get(n["id"], []))})
        sel = self._tsel if self._tsel in index else None
        self._tsel = sel
        sels = self._tree_sels()
        multi = len(sels) > 1
        self.set(tree_live=self._live_note(card))
        self.set(tree=True, tree_view={
            "card": card, "stage": [w, h], "frame": frame,
            "frames": int(man["root"].get("frames") or 1),
            "moment": "f:%d" % frame, "moments": moments, "states": states,
            "hits": hits, "layers": layers, "sel": sel, "sels": sels,
            "sel_boxes": [[round(b[0]), round(b[1]), round(b[2] - b[0]), round(b[3] - b[1])]
                          for b in map(self._tree_box, sels) if b] if multi else [],
            "props": self._tree_anim_props(card, man, sel, ops,
                                           self._tree_props(card, man, sel, ops))
            if sel is not None else None,
            "edits": len(ops), "notes": list(notes), "rev": self._trev,
            # PAD-290: an eye hide is a card edit; the status line names every one
            "hidden_names": [l["name"] for l in layers if l["hidden"]],
            # PAD-293: the preview's eyes differ from the game's (Reset puts them back)
            "view_apart": view != self._tree_hidden(card) or bool(self._tforce.get(card)),
            "solo": (self._tsolo.get((self.assets_dir, card)) or (None,))[0],
            # PAD-344: the advanced box, the Images tab's unlock; beside Preview colors on
            # every scene since PAD-349 (it hid on a scene with no game picture)
            "color_unlock": unlock if unlock["offered"] else None,
            "can_undo": bool(ops or (self._tree_hist(card) or {}).get("undo")),
            "can_redo": bool((self._tree_hist(card) or {}).get("redo")),
            "all_edits": scene_edit.count(self._edits_dir),
            # PAD-2256: the theme whose own version of the scene this is (1: theme 1's), and how many it has
            "theme": self._preview_theme, "own_theme": self._own_scene(card), "theme_scenes": self._theme_scenes_n(),
            # PAD-539: the Filled-in marks are guesses until the card is read for the boxes
            # the game names; and a project off a written card can't go back to stock
            "fills_proven": self._tree_fills_proven(card, man),
            "base_note": self._tree_base_note(card),
            "built": "theme" if self._own_scene(card) > 1
            else _built_state(scene_edit.built_ops(self.assets_dir, card), ops)})

    def _tree_props(self, card, man, nid, ops):
        from ..plugins.stern import scene_edit
        index = scene_edit._man_index(man)
        n, sibs = index[nid]
        scale = scale_y = 1.0
        rotate = 0.0
        mul = [1.0, 1.0, 1.0, 1.0]
        for op in ops:
            if op.get("node") != nid:
                continue
            if op["op"] == "rotate":
                rotate += op["deg"]
            if op["op"] == "scale":
                scale *= op["s"]
                scale_y *= op.get("sy", op["s"])
            elif op["op"] == "tint":
                mul = [mul[i] * op["mul"][i] for i in range(4)]
        box = self._tree_box(nid)
        return {"id": nid, "name": n["name"], "kind": _kind_of(man, n),
                "added": bool(n.get("added")),
                "x": round(box[0]) if box else None, "y": round(box[1]) if box else None,
                "w": round(box[2] - box[0]) if box else None,
                "h": round(box[3] - box[1]) if box else None,
                # PAD-1211: the box as it is (x, y, w, h), not rounded: what a drag snaps by and
                # what X and Y move from, so a part at 485.7 lands on the line, not 0.3 off it
                "box": [round(box[0], 3), round(box[1], 3), round(box[2] - box[0], 3),
                        round(box[3] - box[1], 3)] if box else None,
                "scale": round(scale * 100), "scale_y": round(scale_y * 100),
                "rotate": round(rotate, 2),
                "game_turn": self._tree_game_turn(nid, rotate),
                "tint": "#%02x%02x%02x" % tuple(int(round(min(1, c) * 255)) for c in mul[:3]),
                "alpha": round(mul[3] * 100),
                "hidden": nid in self._tree_hidden(card),
                "baked": nid in self._tree_baked(card),
                "layer": sibs.index(n) + 1, "layers": len(sibs),
                "drawn": nid in self._tworlds,
                "peek": nid == self._tpeek and nid in self._tworlds and nid not in self._tlit,
                "view_off": nid in self._tree_view_hidden(card),
                "hid_in": self._tree_hidden_in(man, nid, self._tree_hidden(card)),
                "view_in": self._tree_hidden_in(man, nid, self._tree_view_hidden(card)),
                "pic": self._tree_pic_props(nid), **self._tree_text_align_of(man, n),
                # Simon (2026-11-20): Show pixel for pixel is a toggle - on while its edit is in the list
                "one_to_one": any(op.get("node") == nid and op.get("one_to_one") for op in ops),
                "font": self._tree_font_of(man, n, ops),
                "filled": self._tree_filled(card, man).get(nid),
                "try": self._tree_try_of(card, man, n),
                "words": self._tree_words_of(card, man, n, ops),
                "game_colors": self._tree_game_colors(man, nid),
                "look": self._tree_look(card, man, nid)}

    def _tree_look(self, card, man, nid):
        """PAD-531 (DragonRR): the look of a switchable part layer *nid* is drawn in, for the
        Selected panel: which part, which looks, and whether the preview shows one now."""
        from ..plugins.stern import scene_eval
        look = scene_eval.looks(man).get(nid)
        if look is None:
            return None
        return dict(_look_of(look), part=look["part"], frame=look["frame"],
                    pinned=(self._tpins.get(card) or {}).get(look["part"]),
                    shown=nid in self._tlit)

    def _tree_painted(self, man):
        """The lines of scene manifest *man* the game program paints itself as it plays
        (PAD-515, DragonRR: "it is extremely easy to forget this exists"): Godzilla's score
        panel (PAD-507), ``{node id: "up" | "rest"}``."""
        from ..plugins.stern import score_colours as sc
        try:
            return sc.panel_lines(man)
        except Exception:                            # noqa: BLE001
            log.exception("score panel lines")
            return {}

    def _tree_game_colors(self, man, nid):
        """PAD-507 (DragonRR): a line of Godzilla's score panel, which the game program
        paints itself: each colour the machine shows the panel in, the game's own, picked by
        hand, or through the profile of a switched-on line of the panel.  ``None`` for any
        other line."""
        from ..plugins.stern import score_colours as sc
        try:
            group = sc.panel_lines(man).get(nid)
            if group is None:
                return None
            picks = sc.picks(self.assets_dir)
            profiled = sc.profiled(self.assets_dir)
            want = sc.wanted(self.assets_dir)
        except Exception:                            # noqa: BLE001
            log.exception("score panel colors")
            return None
        return {"group": group, "roles": [
            {"role": r, "label": label, "hex": sc._hex(want[r]), "game": sc._hex(sc.SHOWN[r]),
             "picked": r in picks, "profiled": r not in picks and r in profiled,
             "mine": r in sc.GROUPS[group]}
            for r, label, _rgb in sc.ROLES]}

    @rpc
    def tree_game_color(self, role, hex_color=None):
        """PAD-507: pick the colour the machine shows one kind of score panel line in
        (*hex_color* ``None``: the game's own, or the profile's when a line of the panel has
        it switched on).  The Write puts it in the game program, the lines white."""
        from ..plugins.stern import score_colours as sc
        rgb = sc._parse(hex_color) if hex_color else None
        if hex_color and rgb is None:
            return False
        try:
            sc.set_pick(self.assets_dir, role, rgb)
        except (OSError, ValueError) as e:
            log.warning("score color: %s", e)
            return False
        log.info("Scenes: the score panel's %s %s", sc.LABELS[role],
                 "is %s" % sc._hex(rgb) if rgb else "has the game's own color")
        self._tree_refresh()
        return True

    def _tree_filled(self, card, man):
        """The text boxes of scene *card* the game fills in as it plays (PAD-485, DragonRR:
        a new user needs an alert that a box's words get replaced): ``{node id: {"line": the
        game-program line, or None, "modes": [mode label]}}``.  A box is filled when its own
        words are a stand-in for a game-program line (the same words, a closing ! . ? aside:
        the jackpot screen's GIGAN JACKPOT for the game's GIGAN JACKPOT!), or when a mode's
        code names it with this screen (``engine.program_mode_boxes``: the battle vs Gigan's
        Award_Textbox.Title_Instance, filled with its award line; the line itself is not
        known, the mode is).  On a screen whose text boxes a mode's code names, the words only
        count on those boxes, or for a line of a mode that names the screen: Tank Attack's
        code names only the instruction line on its start screen, and its MULTIBALL title
        read as filled with a MULTIBALL the game shows elsewhere (DragonRR, PAD-513).  A box
        whose words are a placeholder (``R.is_placeholder``: a score, a count, LINE 1
        INSTRUCTIONS) is filled too, with no line or mode to name.

        All that is guessing, and kept only for a project whose card has not been read since:
        with ``engine.program_node_paths`` a box is filled exactly when the game program
        points at its path from the screen's root, as the game finds a box to write in it
        (PAD-513, emulator-proven: every box the game wrote, and only boxes it can name).  The
        words still find its line, and the screen's modes name when.  Memoised per scene until
        the text edits change."""
        memo = getattr(self, "_filled_memo", None)
        key = self._filled_key()
        if memo is None or memo[0] != key:
            memo = self._filled_memo = (key, {}, None)
        if card in memo[1]:
            return memo[1][card]
        from . import text_rules as R
        index = memo[2]
        if index is None:
            try:
                from ..plugins.stern import engine
                _tab, rows = self._text_rows_here()
                boxes = {}
                for cls, per in engine.program_mode_boxes(self.assets_dir).items():
                    for key, paths in per.items():
                        for p in paths:
                            boxes.setdefault(key, {}).setdefault(p, [])
                            if R.mode_label(cls) not in boxes[key][p]:
                                boxes[key][p].append(R.mode_label(cls))
                screens = {}
                for cls, keys in engine.program_mode_scenes(self.assets_dir).items():
                    for key in keys:
                        screens.setdefault(key, set()).add(R.mode_label(cls))
                index = ((R.filled_index(rows), R.format_index(rows)), boxes, screens,
                         engine.program_node_paths(self.assets_dir))
            except Exception:                        # noqa: BLE001
                index = (({}, {}), {}, {}, None)
            self._filled_memo = (key, memo[1], index)
        (lines, fills), boxes, screens, known = index
        d = card.replace("\\", "/").rsplit("/", 1)[0]
        named, own = {}, set()
        for key, per in boxes.items():
            if d.endswith("/" + key) or d == key:
                named.update(per)
        for key, labels in screens.items():
            if d.endswith("/" + key) or d == key:
                own |= labels
        parent, names, texts = {}, {}, []
        for n, p, _depth in _walk_man(man):
            parent[n["id"]] = p["id"] if p else None
            names[n["id"]] = n.get("name") or ""
            if _kind_of(man, n) == "Text" and not n.get("added"):
                texts.append(n)
        mode_named, paths = {}, {}
        for n in texts:
            parts, cur = [], n["id"]
            while cur is not None:
                parts.append(names[cur])
                cur = parent.get(cur)
            paths[n["id"]] = ".".join(reversed(parts))
            mode_named[n["id"]] = named.get(paths[n["id"]]) or named.get(names[n["id"]])
        some_named = any(mode_named.values())
        out = {}
        if known is not None:
            for n in texts:
                if paths[n["id"]] not in known:
                    continue
                words = R.stand_in_words(_text_of(man, n, "Text"), True)
                # the box the game is known to fill: its line outright, else one whose words
                # with the fill-ins out are the box's (IMPOSTER BATTLE %d/%d, PAD-1256)
                hits = (lines.get(words) or fills.get(words.upper())) if words else None
                hits = sorted(hits or (), key=lambda h: not own & set(h[1]))
                out[n["id"]] = ({"line": hits[0][0], "modes": list(hits[0][1])} if hits else
                                {"line": None, "modes": list(mode_named[n["id"]] or sorted(own))})
            memo[1][card] = out
            return out
        for n in texts:
            words = R.stand_in_words(_text_of(man, n, "Text"), True)
            hits = lines.get(words) if words else None
            labels = mode_named[n["id"]]
            if hits and some_named and not labels:
                hits = [h for h in hits if own & set(h[1])]
            if hits:
                out[n["id"]] = {"line": hits[0][0], "modes": list(hits[0][1])}
            elif labels:
                out[n["id"]] = {"line": None, "modes": list(labels)}
            elif R.is_placeholder(_text_of(man, n, "Text")):
                out[n["id"]] = {"line": None, "modes": []}
        memo[1][card] = out
        return out

    def _filled_key(self):
        """The Filled-in marks' memo key: the project, and the stamp of the game program's
        reading, so a re-read (here or the Text tab's own) shows at once (PAD-539)."""
        from ..core import text_manifest
        try:
            stamp = os.stat(os.path.join(self.assets_dir or "", text_manifest.RELDIR,
                                         "program_modes.json")).st_mtime_ns
        except OSError:
            stamp = None
        return (self.assets_dir, stamp)

    def _tree_fills_proven(self, card, man):
        """Are the Filled-in marks the proven ones (PAD-539)?  Without the program's node paths
        (a project whose card has not been read for them since) they are the old word guesses:
        a box the game does write can say "Not this one"."""
        self._tree_filled(card, man)
        memo = getattr(self, "_filled_memo", None)
        return bool(memo and memo[2] and memo[2][3] is not None)

    def _tree_base_note(self, card):
        """PAD-539 (DragonRR): the project came off a card a Write (PAD's or another) changed, so
        As shipped and Reset go back to that card, not to stock.  From the project's lineage,
        or, with none, from layers the card has hidden (PAD-535: no stock scene has one)."""
        from ..core import lineage
        try:
            came = lineage.extracted_from(self.assets_dir)
        except Exception:                            # noqa: BLE001
            came = None
        if came is None and self._tree_baked(card):
            came = {"kind": "hidden"}
        return lineage.extracted_from_note(came)

    def _tree_base_line(self, card=None):
        """The As shipped questions' word on a project off a written card (PAD-539), or ""."""
        note = self._tree_base_note(card) if card else None
        if note is None:
            from ..core import lineage
            try:
                note = lineage.extracted_from_note(lineage.extracted_from(self.assets_dir))
            except Exception:                        # noqa: BLE001
                note = None
        return ("\n\n%s %s %s" % (note["lines"][0], note["lines"][1], note["lines"][2])
                if note else "")

    def _tree_words_of(self, card, man, n, ops):
        """A line of text's words for the Words box (DragonRR, PAD-468): ``{"text": the words
        it shows, "game": the card's own, "edited", "limit": the bytes it may take}`` for a line
        of the game's, ``{"text", "added": True}`` for one added here; None for anything else,
        and for a line the project's text list does not hold (nothing to change it in)."""
        if _kind_of(man, n) != "Text":
            return None
        if n.get("added"):
            op = _added_text_op(ops, n["id"])
            return {"text": op.get("text") or "", "added": True} if op else None
        from ..core import text_manifest
        from . import text_rules
        text = _text_of(man, n, "Text")
        orig = text_manifest.escape_cell(text or "")
        d = card.replace("\\", "/").rsplit("/", 1)[0]
        if not orig.strip() or orig not in ((self._scenes.get(d) or {}).get("texts") or ()):
            return None
        rep = dict((self._load_text_changes() or {}).get(card) or ()).get(orig)
        out = {"text": rep or orig, "game": orig, "edited": bool(rep),
               "limit": text_rules.row_budget({"path": card, "original": orig})}
        if self._game_writes(card, man, n):
            out["locked"] = True                # PAD-513: the game writes it, see below
            from . import game_filled           # PAD-1261: what to change instead
            out["note"] = game_filled.locked_note(orig, assets_dir=self.assets_dir,
                                                   short=True)
            # Simon (2026-11-20): the stand-in is not shown "in the 'words'" either - the line the preview draws there
            out["text"] = self._tree_tries(card, man).get(n["id"], out["text"])
        return out

    def _tree_try_of(self, card, man, n):
        """PAD-1338 (DragonRR): for a box the game fills, the Selected panel's "Show it with":
        ``{"words": what the preview draws in it now ("" = its own stand-in), "options": lines
        of the game program it might write there (:func:`.game_filled.ranked_lines`), as the Text
        tab has them now}``; None for anything else."""
        if _kind_of(man, n) != "Text" or n.get("added"):
            return None
        if n["id"] not in self._tree_filled(card, man):
            return None
        stand_in, ranked = self._tree_try_lines(man, n)
        options = list(dict.fromkeys(new for _line, _sure, new in ranked if new.strip()))
        return {"words": self._tree_tries(card, man).get(n["id"], ""), "stand_in": stand_in,
                "options": options}

    def _tree_try_lines(self, man, n):
        """``(stand-in, the game's lines it might show)`` for box *n* the game fills, the lines
        as :func:`.game_filled.ranked_lines` has them: ``[(line, sure, line as edited)]``."""
        from . import game_filled
        names, parent = {}, {}
        for m, p, _d in _walk_man(man):
            names[m["id"]] = m.get("name") or ""
            parent[m["id"]] = p["id"] if p is not None else None
        parts, cur, hops = [], n["id"], 0
        while cur is not None and hops < 256:
            parts.append(names.get(cur, ""))
            cur, hops = parent.get(cur), hops + 1
        stand_in = _text_of(man, n, "Text") or ""
        return stand_in, game_filled.ranked_lines_for(self.assets_dir, stand_in, ".".join(reversed(parts)))

    def _tree_tries(self, card, man, edited=True):
        """The words the preview draws in each box the game fills: the one picked in "Show it with", else the first
        of the game's lines for it (Simon, 2026-11-20: the stand-in "Inactive Player" - "There is no point in this
        being shown at all ... Simply replace this with the first option - so in this case it would be PLAYER 4")
        when that line reads as the stand-in (:func:`.game_filled.sure_line`), else its stand-in: a line that only
        shares a word with it is a guess (PAD-1494: the Match screen's MATCH drew the service menu's MATCH AWARD).
        A line replaced on the Text tab is drawn with its new words, as the built card shows it (PAD-2317: TITANOSAURUS
        renamed DESTROYAH still drew TITANOSAURUS); *edited* False keeps the game's own, for the wipe's original."""
        tries, picked = {}, self._ttry.get(card) or {}
        if man is not None:
            index = scene_edit_index(man)
            for nid in self._tree_filled(card, man):
                n = (index.get(nid) or (None,))[0]
                if n is None or n.get("added") or _kind_of(man, n) != "Text":
                    continue
                ranked = self._tree_try_lines(man, n)[1]
                line = picked.get(nid) or (ranked[0][0] if ranked and ranked[0][1] else None)
                if line:
                    news = {own: new for own, _sure, new in ranked} if edited else {}
                    tries[nid] = news.get(line, line)
        return {**picked, **tries}

    @rpc
    def tree_try_words(self, node, words=None):
        """PAD-1338: draw box *node* (one the game fills) in the preview with *words*, the way
        the machine might show it, or with its own stand-in again for None/"".  The preview
        only: nothing is written, no undo step, and other boxes with the same stand-in keep
        theirs."""
        card, _stock = self._tree_card()
        if card is None or self._tman is None:
            return False
        nid = int(node)
        n = (scene_edit_index(self._tman).get(nid) or (None,))[0]
        if n is None or _kind_of(self._tman, n) != "Text":
            return False
        words = " ".join((words or "").split())
        if words:
            # kept as the game's own line, so a later Text tab edit of it shows too (PAD-2317)
            words = next((own for own, _sure, new in self._tree_try_lines(self._tman, n)[1] if new == words), words)
        mine = self._ttry.setdefault(card, {})
        if words == mine.get(nid, ""):
            return False
        if words:
            mine[nid] = words
        else:
            mine.pop(nid, None)
        self._trev += 1
        if self._sel:
            self._render_tree_preview(self._sel)
        return True

    def _game_writes(self, card, man, n):
        """PAD-513 (DragonRR): does the game write line *n*'s box itself as it plays?  Only by
        the proven rule (the game program names the box's path, :mod:`.game_filled`): then
        new words for it would never show, and the Words box does not take them."""
        from . import game_filled
        if not game_filled.known_paths(self.assets_dir):
            return False
        return n["id"] in self._tree_filled(card, man)

    @rpc
    def tree_words(self, node, words=None):
        """The Words box (DragonRR, PAD-468): new words for a line of text, ``None`` for the
        game's own.  A line of the game's is changed as the Text tab changes it (the same edit,
        listed there too, and kept to the length a line may be); a line added here keeps its
        words in its own edit, so Undo takes a change back."""
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None or self._tman is None:
            return False
        got = scene_edit._man_index(self._tman).get(int(node))
        if got is None or _kind_of(self._tman, got[0]) != "Text":
            return False
        n = got[0]
        if n.get("added"):
            words = (words or "").strip()
            ops = self._tree_ops(card)
            op = _added_text_op(ops, n["id"])
            if op is None or not words or op.get("text") == words:
                return False
            op["text"] = words
            try:
                scene_edit.set_ops(self._edits_dir, card, ops)
            except OSError as e:
                compat.messagebox.showerror("Scene edit", str(e))
                return False
            self._tree_refresh()
            return True
        from ..core import text_manifest
        orig = text_manifest.escape_cell(_text_of(self._tman, n, "Text") or "")
        if words is not None and words != orig and self._game_writes(card, self._tman, n):
            from . import game_filled
            log.info("Scenes: %s keeps its words - %s", n.get("name") or "the line",
                     game_filled.locked_note(orig, assets_dir=self.assets_dir))
            return False
        done = self.tab.set_scene_words(self.assets_dir, card, orig, words)
        if done is None:
            compat.messagebox.showinfo(
                "Words",
                "This line is not in the project's text list (text/strings.tsv), so its words "
                "can't be changed here. Extract the card again with Text ticked to list it.")
            return False
        return bool(done)

    @staticmethod
    def _tree_text_align_of(man, n):
        """A Text node's alignment as ``{"align": name, "valign": name, "game_layout": bool}``
        (PAD-433; ``game_layout``: the game puts this line in the middle of its box itself,
        :mod:`game_text_layout`), else {}."""
        from ..plugins.stern import scene_edit
        for _s, oid in n["comps"]:
            o = man["objects"].get(str(oid)) or {}
            if o.get("kind") == "Text":
                a, v = int(o.get("align", 1) or 0), int(o.get("valign") or 0)
                return {"align": scene_edit.ALIGN_NAMES[a] if 0 <= a <= 2 else "centre",
                        "valign": scene_edit.VALIGN_NAMES[v] if 0 <= v <= 2 else "top",
                        "game_layout": bool(o.get("game_layout"))}
        return {}

    def _tree_picture(self, nid):
        """``(draw, (w, h))``: the one picture node *nid* itself draws now and the picture's
        own pixel size (a pick that keeps its own size, else the card's texture), or None."""
        pics = [d for d in self._tdraws
                if d["node"] == nid and d["kind"] in ("bitmap", "flip") and d.get("image")]
        if len(pics) != 1:
            return None
        d = pics[0]
        size = _kept_size(self._tree_pictures().get(d["image"]) or {}, self.assets_dir,
                          d["image"], self._tree_sizes().get(d["image"]))
        if size is None:
            size = self._tree_sizes().get(d["image"])
        if size is None:
            size = _file_size(os.path.join(self.assets_dir, "images", *d["image"].split("/")))
        if size is None:
            size = (d["w"], d["h"])
        return d, (int(size[0]), int(size[1]))

    def _tree_pic_props(self, nid):
        """DragonRR (PAD-277): a picture's own size and the scale the game draws it at - Stern
        often ships a big picture and lets the game shrink it (Credits_Text: 1044 x 264 drawn
        near 40%), which leaves jagged edges."""
        got = self._tree_picture(nid)
        if got is None:
            return None
        d, (w, h) = got
        a, b, c, dd = d["m"][:4]
        out = {"w": w, "h": h, "sx": round(math.hypot(a, b) * 100, 1),
               "sy": round(math.hypot(c, dd) * 100, 1)}
        # Simon (2026-11-21): the Images tab's Current and Written for this picture - the biggest it is shown in any
        # scene with the layout as it is now, and what the Write puts on the card (plugins/stern/picture_sizes.py)
        try:
            from ..plugins.stern import picture_sizes
            rel = "images/" + d["image"]
            stock = self._tree_sizes().get(d["image"]) or (w, h)
            mine = (w, h) if (w, h) != tuple(stock) else None
            cell = picture_sizes.columns(self.assets_dir, {rel: (tuple(stock), mine)}).get(rel) or {}
            if cell.get("c"):
                out["most"] = cell["c"]
            if cell.get("w"):
                out["written"] = cell["w"]
        except Exception:                                # noqa: BLE001 - the line without them
            pass
        return out

    def _tree_game_turn(self, nid, rotate):
        """PAD-534 (DragonRR): ``{deg, mirrored}`` the game itself turns node *nid*'s picture
        or line by as it draws it (Turn counts only the user's own turn on top), or None when
        it draws it upright.  Planet X's bridge pointer is a south-pointing picture drawn
        turned 48 degrees, and the Images tab shows the picture's file, unturned."""
        from ..plugins.stern import scene_eval
        for d in self._tdraws:
            if d["node"] == nid and d["kind"] in ("bitmap", "flip", "text", "video"):
                deg, mirrored = scene_eval.turn_of(d["m"])
                deg = round((deg + rotate if mirrored else deg - rotate) % 360, 1)
                deg = deg - 360 if deg > 180 else deg
                if abs(deg) < 0.5 and not mirrored:
                    return None
                return {"deg": deg, "mirrored": mirrored}
        return None

    def _fit_kept(self, draws, worlds):
        """A pick that keeps its own size is written at that size (the Write regrows the
        picture's record and every sprite that names it, PAD-154), so its draw is the pick's
        size; one the Write grows shows in the original's place and size, fitted and centred
        (PAD-865, radium_grow.keep_boxes), so its draw is scaled into the stock box: what is
        picked and measured on the glass is the picture where it shows.  Only a Bitmap drawn
        by its own node: a Shape's fill is fitted into the shape's rect as it is drawn.  A
        node laid out over the picture at its own size before that fit keeps it so (PAD-981,
        ``own``)."""
        from ..plugins.stern import radium_grow, scene_eval, scene_render
        picks = self._tree_pictures()
        sizes = self._tree_sizes()
        for d in draws:
            own = (worlds.get(d["node"]) or (None, None))[1]
            if d["kind"] != "bitmap" or not d.get("image") or own is None \
                    or tuple(d["m"]) != tuple(own):
                continue
            size = _kept_size(picks.get(d["image"]) or {}, self.assets_dir, d["image"],
                              sizes.get(d["image"]))
            if size is None:
                continue
            box = scene_render._kept_box(d, size, sizes.get(d["image"]))
            if box:
                d["m"] = scene_eval.compose(d["m"], radium_grow.fit_box(size[0], size[1], *box))
                d.pop("own_box", None)           # fitted here, not again when drawn (PAD-1301)
            d["w"], d["h"] = size

    def _tree_unselect(self):
        """Nothing selected: a scene opens, and the Scenes tab comes forward, with no layer
        picked, since a selected one is drawn on top (DragonRR, PAD-294)."""
        self._tsel = None
        self._tsels = []
        self._tanchor = None
        self._tpeek = None

    def _tree_sels(self):
        """Every selected node, the last one picked (``_tsel``) last.  Whatever selects a
        node on its own (``_tsel`` set elsewhere) leaves just that one selected."""
        index = self._tparents
        if self._tsel is None or self._tsel not in index:
            self._tsels = []
            return []
        sels = [n for n in self._tsels if n in index and n != self._tsel]
        if self._tsel not in self._tsels:
            sels = []
        self._tsels = sels + [self._tsel]
        return list(self._tsels)

    def _tree_top(self, nodes):
        """*nodes* less those inside another of them: moving a sprite moves what is in it."""
        got = set(nodes)
        out = []
        for n in nodes:
            p, hops = self._tparents.get(n), 0
            while p is not None and p not in got and hops < 256:
                p, hops = self._tparents.get(p), hops + 1
            if p is None:
                out.append(n)
        return out

    def _tree_box(self, nid):
        """The glass box ``(x0, y0, x1, y1)`` of everything node *nid* draws now."""
        from ..plugins.stern import scene_eval
        pts = []
        for d in self._tdraws:
            p, hops = d["node"], 0
            while p is not None and p != nid and hops < 256:
                p, hops = self._tparents.get(p), hops + 1
            if p == nid:
                pts += scene_eval.outline(d)
        if not pts:
            return None
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    def _tree_refresh(self):
        card, _man = self._tree_card()
        if card is not None:
            self._tree_track(card)                   # the edit just made is one undo step
        self._trev += 1
        self._folder_state_written()
        self._restate_list()
        if self._sel:
            self._render_tree_preview(self._sel)
            self._live_kick()
        self._find_sync()                            # a line added or taken away (PAD-468)

    # ------------------------------------------------------------------
    # the running emulator ("on the fly", PAD-251)
    # ------------------------------------------------------------------
    def _live_target(self):
        emu = None
        try:
            emu = self.window.service("emulate")
        except Exception:                            # noqa: BLE001
            emu = None
        fn = getattr(emu, "live_scene_target", None)
        if not callable(fn):
            return None, None
        try:
            return emu, fn(self.assets_dir)
        except Exception:                            # noqa: BLE001
            return None, None

    def _live_note(self, card):
        """What an edit to *card* does to the game running in the Emulate tab now, or None
        when no game runs this project's edits."""
        from ..plugins.stern import engine
        _emu, out = self._live_target()
        if out is None or not card:
            return None
        restart = "Stop, then Start, on the Emulate tab"
        if not engine.scene_loads_on_demand(card):
            return {"kind": "boot", "text": "The running game loaded this scene when it started, "
                    "so your edits show after a restart (%s)." % restart}
        if not os.path.isfile(engine._override_path(out, card)):
            return {"kind": "later", "text": "The running game started before this scene had "
                    "edits, so they show after a restart (%s)." % restart}
        got = self._tlive.get(card)
        if got and got[0] == "failed":
            return {"kind": "failed", "text": "The running game could not be reached (the log "
                    "says why); your edits show after a restart (%s)." % restart}
        if got and got[0] == "sent":
            return {"kind": "live", "text": "Live: sent to the running game at %s. It shows "
                    "the next time this scene comes up." % got[1]}
        return {"kind": "live", "text": "Live: edits here reach the running game, which shows "
                "them the next time this scene comes up."}

    def _live_publish(self):
        card = self._tree_card()[0] if self._sel else None
        self.set(tree_live=self._live_note(card))

    def _live_kick(self):
        """After an edit: hand the running game this scene, once the edits pause."""
        if self._tlive_job is not None:
            try:
                self.ctx.loop.after_cancel(self._tlive_job)
            except Exception:                        # noqa: BLE001
                pass
            self._tlive_job = None
        card = self._tree_card()[0] if self._sel else None
        note = self._live_note(card)
        self.set(tree_live=note)
        if not note or note["kind"] not in ("live", "failed"):
            return
        self._tlive_job = self.ctx.loop.after(350, self._live_send, card)

    def _live_send(self, card):
        import time
        from ..plugins.stern import engine
        self._tlive_job = None
        emu, out = self._live_target()
        if out is None:
            self._live_publish()
            return
        assets = self.assets_dir

        def work():
            with self._tlive_lock:
                try:
                    data = engine.scene_live_bytes(out, assets, card)
                    res = "not_in_set" if data is None else emu.push_live_scene(card, data)
                except Exception:                    # noqa: BLE001
                    log.exception("live scene")
                    res = "failed"
            self.ctx.loop.post(self._live_done, card, res, time.strftime("%H:%M:%S"))

        threading.Thread(target=work, daemon=True, name="scene-live").start()

    def _live_done(self, card, res, when):
        self._tlive[card] = (res, when)
        if self._alive:
            self._live_publish()

    # ------------------------------------------------------------------
    # the moment and the states
    # ------------------------------------------------------------------
    @rpc
    def tree_moment(self, value):
        card, man = self._tree_card()
        if card is None:
            return False
        try:
            f = int(str(value).split(":", 1)[-1])
        except ValueError:
            return False
        frames = int(man["root"].get("frames") or 1)
        self._tframe[card] = max(1, min(frames, f))
        self._render_tree_preview(self._sel)
        return True

    @rpc
    def tree_state(self, node, frame):
        card, _man = self._tree_card()
        if card is None:
            return False
        pins = self._tpins.setdefault(card, {})
        if frame in ("", None):
            pins.pop(int(node), None)
        else:
            pins[int(node)] = int(frame)
        self._render_tree_preview(self._sel)
        return True

    @rpc
    def tree_select(self, node=None, how=""):
        """Select a layer.  One the game is not drawing at this moment is drawn on top, where
        it sits, for as long as it stays selected (DragonRR, PAD-276: clicking a greyed layer
        went to another moment of the scene, and greyed the one that was showing); only when
        the sprite it sits in is off now too does the preview go to where the game shows it.

        *how* picks several at once (DragonRR, PAD-279: "a line of words" moved together):
        ``add`` (Ctrl-click) adds the node to the selection or takes it out again, ``range``
        (Shift-click in Layers) selects every layer from the last one clicked to this one."""
        card, _man = self._tree_card()
        if card is None:
            return False
        node = int(node) if node not in (None, "") else None
        if how in ("add", "range") and node is not None and self._tsel is not None:
            return self._tree_select_more(card, node, how)
        peeked, self._tpeek = self._tpeek, None
        self._tsel = node
        self._tsels = [node] if node is not None else []
        self._tanchor = node
        self._find_follow(node)                      # PAD-468: Previous / Next go on from it
        if node is not None and node == peeked:
            self._tpeek = node
            self._render_tree_preview(self._sel, quiet=True)
            return True
        if node is not None:
            # whatever it is - on the screen, hidden with its eye, not drawn now - it is drawn
            # on top while it is picked, and a sprite with every layer in it; no eye changes
            # (DragonRR, PAD-289)
            self._tpeek = node
            self._render_tree_preview(self._sel, quiet=node in self._tlit)
            if node in self._tworlds:
                return True
            self._tpeek = None
            return self.tree_show(node)
        if peeked is not None:
            self._render_tree_preview(self._sel)
        elif self._tsel is not None and self._tsel in self._tworlds:
            # the picture is unchanged; the selection's own layers are drawn for live dragging
            self._render_tree_preview(self._sel, quiet=True)
        else:
            self._tree_publish(card, self._tman, self._tree_frame(card, _man))
        return True

    def _tree_item_nodes(self, iid):
        """PAD-567 (DragonRR): the layers a Contents row (``img::``, ``font::``, ``vid::``)
        stands for, in drawing order.  A picture is the layers that draw it themselves, else
        the groups holding them; a font the lines of text drawn in it; a video the video
        layers that play it (any video layer when none names it)."""
        man = self._tman
        if man is None or not iid or "::" not in iid:
            return []
        what, key = iid.split("::", 1)
        objs = man["objects"]
        walk = [n for n, _p, _d in _walk_man(man)]

        def own(n, kind):
            return [o for o in ((objs.get(str(oid)) or {}) for _s, oid in n["comps"])
                    if o.get("kind") == kind]

        if what == "img":
            rel = key[len("images/"):] if key.startswith("images/") else key

            def draws(n):
                for _s, oid in n["comps"]:
                    o = objs.get(str(oid)) or {}
                    k = o.get("kind")
                    if (k == "Bitmap" and o.get("image") == rel
                            or k == "Shape" and o.get("fill") is not None
                            and (objs.get(str(o["fill"])) or {}).get("image") == rel
                            or k == "StreamingFlipbook"
                            and any(fr and fr.get("image") == rel for fr in o.get("seq") or ())):
                        return True
                return False
            out = [n["id"] for n in walk if draws(n)]
            if not out:
                memo = {}
                out = [n["id"] for n in walk if rel in _pics_of(man, n, memo)]
            return out
        if what == "font":
            return [n["id"] for n in walk if any(o.get("font") == key for o in own(n, "Text"))]
        if what == "vid":
            stem = os.path.splitext(os.path.basename(key))[0].lower()
            vids = [n for n in walk if own(n, "Video")]
            named = [n["id"] for n in vids
                     if any(stem in (c.lower() for c in o.get("clips") or ())
                            for o in own(n, "Video"))]
            return named or [n["id"] for n in vids]
        return []

    def _tree_pick_item(self, iid):
        """PAD-567: a Contents row picked in the scene editor picks its layer; the same row
        again goes on to the next layer that uses it (a picture drawn several times)."""
        nodes = self._tree_item_nodes(iid)
        if not nodes:
            return False
        at = nodes.index(self._tsel) + 1 if self._tsel in nodes else 0
        return self.tree_select(nodes[at % len(nodes)])

    def _tree_select_more(self, card, node, how):
        sels = self._tree_sels()
        if how == "add":
            if node in sels:
                sels.remove(node)
                if not sels:
                    return self.tree_select(None)
            else:
                sels.append(node)
            self._tanchor = node
        else:
            order = [n["id"] for n, _p, _d in _walk_man(self._tman)]
            anchor = self._tanchor if self._tanchor in order else sels[-1]
            if node not in order or anchor not in order:
                return False
            a, b = order.index(anchor), order.index(node)
            step = 1 if b >= a else -1
            sels = order[a:b + step if b + step >= 0 else None:step]
        if len(sels) == 1:
            anchor = self._tanchor
            self.tree_select(sels[0])
            self._tanchor = anchor
            return True
        peeked, self._tpeek = self._tpeek, None
        self._tsels, self._tsel = sels, sels[-1]
        # the picture changes only when a layer shown on top while picked stops being picked
        self._render_tree_preview(self._sel, quiet=peeked is None)
        return True

    # ------------------------------------------------------------------
    # edits
    # ------------------------------------------------------------------
    def _tree_add_group(self, ops):
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None or not ops:
            return False
        try:
            scene_edit.add_group(self._edits_dir, card, ops)
        except OSError as e:
            compat.messagebox.showerror("Scene edit", str(e))
            return False
        self._tree_refresh()
        return True

    def _tree_nodes(self, nodes):
        if isinstance(nodes, (int, str)):
            nodes = [nodes]
        return [int(n) for n in nodes or ()]

    @rpc
    def tree_move_many(self, nodes, dx, dy):
        """Move several nodes by the same (dx, dy) glass pixels: one edit, one undo step.  A
        node inside another that is moving too is left to move with it."""
        from ..plugins.stern import scene_eval
        ops = []
        for node in self._tree_top(self._tree_nodes(nodes)):
            parent = (self._tworlds.get(node) or (scene_eval.IDENTITY,))[0]
            lx, ly = scene_eval.to_parent(parent, float(dx), float(dy))
            if abs(lx) >= 1e-6 or abs(ly) >= 1e-6:
                ops.append({"op": "move", "node": node, "dx": round(lx, 3), "dy": round(ly, 3)})
        return self._tree_add_group(ops)

    @rpc
    def tree_visible_many(self, nodes, on):
        """Hide (or show again) several nodes at once."""
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        nodes = self._tree_nodes(nodes)
        before = set(self._tree_view_hidden(card))
        self._tree_view_follow(card, nodes, on)
        baked = self._tree_baked(card)
        if on:
            for node in nodes:
                scene_edit.drop(self._edits_dir, card, node, "visible")
            # one the card itself has hidden comes back by an edit of its own (PAD-535)
            back = [{"op": "visible", "node": n, "on": True} for n in nodes if n in baked]
            if not (back and self._tree_add_group(back)):
                self._tree_refresh()
            return True
        if any(n in baked for n in nodes):
            for node in nodes:
                if node in baked:
                    scene_edit.drop(self._edits_dir, card, node, "visible")
            if all(n in baked for n in nodes):
                self._tree_refresh()
                return True
        hidden = self._tree_hidden(card)
        if all(n in hidden for n in nodes):
            self._tree_eyes_moved(card)                   # its eye shut; nothing new to add
            return True
        if self._tree_add_group([{"op": "visible", "node": n, "on": False}
                                 for n in nodes if n not in hidden]):
            return True
        self._tree_view_hidden(card).difference_update(set(nodes) - before)
        return False

    @rpc
    def tree_game_mark(self, nodes, on):
        """The mark at a Layers row's end (PAD-535, DragonRR): a green tick in the game, a red
        stop sign hidden in it.  A click puts *nodes* (the row, or every selected row) back in
        the game or hides them there; the first hide warns, until "Don't ask again"."""
        nodes = self._tree_nodes(nodes)
        if not nodes:
            return False
        if not on and not self._tree_hide_warned(nodes):
            return False
        return self.tree_visible_many(nodes, on)

    def _tree_hide_warned(self, nodes):
        """True to go on hiding *nodes* in the game: asked once, or never again."""
        app = getattr(self.ctx, "app", None)
        settings = getattr(app, "_settings", None)
        if isinstance(settings, dict) and settings.get(_HIDE_WARNED):
            return True
        byid = {n["id"]: n for n, _p, _d in _walk_man(self._tman)} if self._tman else {}
        what = ('"%s"' % byid[nodes[0]]["name"] if len(nodes) == 1 and nodes[0] in byid
                else "these %d layers" % len(nodes))
        answer = self.ctx.dialogs.message(
            "warning", "Hide in the game",
            "Hide %s in the game?" % what,
            [{"id": "yes", "label": "Hide in the game", "style": "primary"},
             {"id": "always", "label": "Hide, and don't ask again"},
             {"id": "cancel", "label": "Cancel"}],
            default="yes",
            detail="Write leaves it out of the card, so the machine never draws it, and the "
                   "preview hides it too. Nothing is lost: it stays in the scene (the game's "
                   "code still looks for it), its row gets a red stop sign, and a click on "
                   "that puts it back. Undo (Ctrl+Z) takes it back too.")
        if answer == "always" and isinstance(settings, dict):
            settings[_HIDE_WARNED] = True
            try:
                app._save_settings()
            except Exception:                           # noqa: BLE001
                pass
        return answer in ("yes", "always")

    @rpc
    def tree_delete(self, nodes):
        """The Delete key, in Layers or on the preview (PAD-391, DragonRR): asks first, then
        removes what was added and hides the game's own in the game and the preview (its code
        still looks for them, so they stay in the scene)."""
        if self._tman is None:
            return False
        nodes = self._tree_top(self._tree_nodes(nodes))
        byid = {n["id"]: n for n, _p, _d in _walk_man(self._tman)}
        nodes = [n for n in nodes if n in byid]
        if not nodes:
            return False
        added = [n for n in nodes if byid[n].get("added")]
        own = [n for n in nodes if not byid[n].get("added")]
        what = ('"%s"' % byid[nodes[0]]["name"] if len(nodes) == 1
                else "these %d layers" % len(nodes))
        lines = []
        if added:
            lines.append("Added by you, so taken out of the scene: %s."
                         % ", ".join(byid[n]["name"] for n in added[:6])
                         + (" and %d more" % (len(added) - 6) if len(added) > 6 else ""))
        if own:
            lines.append("The game's own, so hidden in the game and the preview instead (the "
                         "game still looks for them): %s." % ", ".join(
                             byid[n]["name"] for n in own[:6])
                         + (" and %d more" % (len(own) - 6) if len(own) > 6 else "")
                         + " Click the red stop sign at the end of its row to put one back.")
        lines.append("Undo (Ctrl+Z) takes it back.")
        if not compat.messagebox.askyesno("Delete layer" if len(nodes) == 1 else "Delete layers",
                                          "Delete %s?\n\n%s" % (what, "\n\n".join(lines))):
            return False
        return self.tree_remove_many(nodes)

    @rpc
    def tree_remove_many(self, nodes):
        """Delete on a multiple selection: ADDED nodes are removed, the game's own hidden."""
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        nodes = self._tree_top(self._tree_nodes(nodes))
        added = {n["id"] for n, _p, _d in _walk_man(self._tman) if n.get("added")}
        for node in nodes:
            if node in added:
                scene_edit.reset_node(self._edits_dir, card, node)
        own = [n for n in nodes if n not in added]
        if own:
            return self._tree_delete(own)
        self._tree_refresh()
        return True

    def _tree_add(self, op):
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        try:
            scene_edit.add(self._edits_dir, card, op)
        except OSError as e:
            compat.messagebox.showerror("Scene edit", str(e))
            return False
        self._tree_refresh()
        return True

    @rpc
    def tree_move(self, node, dx, dy):
        """A drag of (dx, dy) glass pixels, in the node's own units."""
        from ..plugins.stern import scene_eval
        node = int(node)
        parent = (self._tworlds.get(node) or (scene_eval.IDENTITY,))[0]
        lx, ly = scene_eval.to_parent(parent, float(dx), float(dy))
        if abs(lx) < 1e-6 and abs(ly) < 1e-6:
            return False
        return self._tree_add({"op": "move", "node": node, "dx": round(lx, 3),
                               "dy": round(ly, 3)})

    @rpc
    def tree_scale(self, node, factor, factor_y=None, at=None):
        """Resize by *factor* (and, when given, the height by *factor_y*) about *at*, a point
        on the glass (a corner drag: the corner across from the one dragged), else about what
        Resize from says (DragonRR, PAD-557): the top-left corner of what the node draws, so
        its X and Y stay put, or its middle."""
        from ..plugins.stern import scene_eval
        node = int(node)
        factor = float(factor)
        fy = factor if factor_y in (None, "") else float(factor_y)
        if factor <= 0.01 or fy <= 0.01 or (abs(factor - 1.0) < 1e-4 and abs(fy - 1.0) < 1e-4):
            return False
        box = self._tree_box(node)
        world = (self._tworlds.get(node) or (None, scene_eval.IDENTITY))[1]
        px = py = 0.0
        if at is not None:
            gx, gy = float(at[0]), float(at[1])
        elif box is not None and self._tree_resize_from() == "corner":
            gx, gy = box[0], box[1]
        elif box is not None:
            gx, gy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
        else:
            gx = gy = None
        if gx is not None:
            inv = scene_eval.invert(world)
            if inv is not None:
                px, py = scene_eval.apply(inv, gx, gy)
        op = {"op": "scale", "node": node, "s": round(factor, 6),
              "px": round(px, 3), "py": round(py, 3)}
        if abs(fy - factor) > 1e-6:
            op["sy"] = round(fy, 6)
        return self._tree_add(op)

    def _tree_resize_from(self):
        """Resize from, as last picked (settings.json): "corner" (the default) or "middle"."""
        app = getattr(getattr(self, "ctx", None), "app", None)
        settings = getattr(app, "_settings", None)
        got = settings.get(_RESIZE_FROM) if isinstance(settings, dict) else None
        return got if got in RESIZE_FROM else RESIZE_FROM[0]

    @rpc
    def tree_resize_from(self, where):
        """Resize from (DragonRR, PAD-557: "by default retain xy coord when scaling but
        include a button to toggle to center"): what stays put when Size %, Width %,
        Height %, W px / H px or a corner drag resizes a layer.  Kept for next time."""
        if where not in RESIZE_FROM:
            return False
        app = getattr(self.ctx, "app", None)
        settings = getattr(app, "_settings", None)
        if isinstance(settings, dict) and settings.get(_RESIZE_FROM) != where:
            settings[_RESIZE_FROM] = where
            try:
                app._save_settings()
            except Exception:                           # noqa: BLE001
                pass
        self.set(resize_from=where)
        return True

    def _tree_pivot(self, node):
        """The middle of what *node* draws now, in the node's own units (0, 0 if nothing)."""
        from ..plugins.stern import scene_eval
        box = self._tree_box(node)
        world = (self._tworlds.get(node) or (None, scene_eval.IDENTITY))[1]
        if box is not None:
            inv = scene_eval.invert(world)
            if inv is not None:
                return scene_eval.apply(inv, (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
        return 0.0, 0.0

    @rpc
    def tree_rotate(self, node, deg):
        """Turn it *deg* degrees clockwise about the middle of what it draws (DragonRR:
        "graphics can be rotated"): the scene's own transform, as the game's tilted tiles."""
        node = int(node)
        try:
            deg = float(deg)
        except (TypeError, ValueError):
            return False
        if abs(deg % 360.0) < 1e-4:
            return False
        px, py = self._tree_pivot(node)
        return self._tree_add({"op": "rotate", "node": node, "deg": round(deg, 4),
                               "px": round(px, 3), "py": round(py, 3)})

    @rpc
    def tree_set_rotation(self, node, deg):
        """The Turn box: *deg* is how far from as shipped it should be turned."""
        card, _man = self._tree_card()
        if card is None:
            return False
        try:
            want = float(deg)
        except (TypeError, ValueError):
            return False
        cur = self._tree_props(card, self._tman, int(node), self._tree_ops(card))["rotate"]
        return self.tree_rotate(node, want - cur)

    #: a new drop shadow: this far down and right on the screen, black at this opacity
    _SHADOW_PX = 4.0
    _SHADOW_ALPHA = 0.6

    @rpc
    def tree_shadow(self, node):
        """A drop shadow under a line of text (DragonRR: "can text have drop shadows?"): the
        Text has no shadow setting, so it is drawn the way the game draws its outlines - a
        second copy of the same text just beneath it, here moved a few pixels down and right
        and darkened.  The shadow is selected, to move, tint or remove like any layer."""
        from ..plugins.stern import scene_edit, scene_eval
        card, _man = self._tree_card()
        if card is None or self._tman is None:
            return False
        node = int(node)
        got = scene_edit._man_index(self._tman).get(node)
        if got is None or _kind_of(self._tman, got[0]) != "Text":
            return False
        parent = (self._tworlds.get(node) or (scene_eval.IDENTITY,))[0]
        dx, dy = scene_eval.to_parent(parent, self._SHADOW_PX, self._SHADOW_PX)
        nid = scene_edit.new_id(self._tman, self._tree_ops(card))
        self._tsel = nid
        return self._tree_add({"op": "shadow", "node": node, "id": nid,
                               "dx": round(dx, 3), "dy": round(dy, 3),
                               "mul": [0.0, 0.0, 0.0, self._SHADOW_ALPHA]})

    @rpc
    def tree_fit_text(self, node):
        """Fit a line of text's box to its words (DragonRR, PAD-383: "a single button that
        snaps the bounding box to the actual text"): the Text's own rect, so the selection,
        its handles and W/H px all go round what it shows.  The words do not move."""
        from ..plugins.stern import fontrender as fr, scene_render
        card, _man = self._tree_card()
        if card is None:
            return False
        node = int(node)
        d = next((d for d in self._tdraws if d["node"] == node and d["kind"] == "text"), None)
        if d is None:
            return False
        if self._fonts is None:
            self._fonts = fr.load_fonts(self.assets_dir)
        by_key = {f["key"]: f for f in self._fonts or ()}
        font = fr.font_at_size(by_key.get(d.get("font") or ""), d.get("font_px") or 0)
        rect = scene_render.text_fit_rect(d, font, self._pending_texts(card, None))
        if rect is None or all(abs(a - b) < 0.5 for a, b in zip(rect, d.get("rect") or ())):
            return False
        return self._tree_add({"op": "text_rect", "node": node, "rect": rect})

    def _tree_text_draw(self, node):
        return next((d for d in self._tdraws if d["node"] == node and d["kind"] == "text"), None)

    @rpc
    def tree_set_box(self, node, x, y, w, h):
        """A line of text's box set to (*x*, *y*, *w*, *h*) on the glass, its words left the
        size they are (DragonRR, PAD-383: "Bounding box doesn't change the text size, the
        words shuffle to try to fit within the area. Scaling controls the text size"): the
        Text's own rect, with Multiline and WordWrap turned on so the words re-flow inside it
        on the machine as they do here (PAD-412).  The alignment the line has is kept."""
        from ..plugins.stern import scene_eval
        node = int(node)
        d = self._tree_text_draw(node)
        if d is None:
            return False
        try:
            x, y, w, h = float(x), float(y), float(w), float(h)
        except (TypeError, ValueError):
            return False
        if w < 4 or h < 4:
            return False
        inv = scene_eval.invert(d["m"])
        if inv is None:
            return False
        pts = [scene_eval.apply(inv, px, py)
               for px, py in ((x, y), (x + w, y), (x, y + h), (x + w, y + h))]
        rect = [round(min(p[0] for p in pts), 3), round(min(p[1] for p in pts), 3),
                round(max(p[0] for p in pts), 3), round(max(p[1] for p in pts), 3)]
        if all(abs(a - b) < 0.5 for a, b in zip(rect, d.get("rect") or ())) \
                and list(d.get("flags") or (0, 0))[:2] == [1, 1]:
            return False
        return self._tree_add({"op": "text_rect", "node": node, "rect": rect, "wrap": True})

    @rpc
    def tree_text_align(self, node, align=None, valign=None):
        """Where a line of text's words sit in its box (DragonRR, PAD-433: "left and right,
        top and bottom and centre"): *align* ``left``/``centre``/``right`` across, *valign*
        ``top``/``middle``/``bottom`` up and down, ``None`` keeping that one as it is.  The
        Text's own alignment word and VerticalAlignment, so the machine puts them there too."""
        from ..plugins.stern import scene_edit
        card, man = self._tree_card()
        if card is None or self._tman is None:
            return False
        node = int(node)
        got = scene_edit._man_index(self._tman).get(node)
        cur = self._tree_text_align_of(self._tman, got[0]) if got else {}
        if not cur:
            return False
        want = {"align": cur["align"] if align is None else str(align).lower(),
                "valign": cur["valign"] if valign is None else str(valign).lower()}
        want["align"] = {"center": "centre"}.get(want["align"], want["align"])
        if cur.get("game_layout") and want["valign"] != cur["valign"]:
            return False                # the game puts this line in the middle whatever it says
        want["game_layout"] = cur.get("game_layout")
        if want["align"] not in scene_edit.ALIGN_NAMES \
                or want["valign"] not in scene_edit.VALIGN_NAMES or want == cur:
            return False
        return self._tree_add({"op": "text_align", "node": node,
                               "align": scene_edit.ALIGN_NAMES.index(want["align"]),
                               "valign": scene_edit.VALIGN_NAMES.index(want["valign"])})

    # -- the Font bar (PAD-452) ---------------------------------------------
    # A Spike 2 line of text names one of the font SIZES its scene carries (each a style -
    # GameFont_Primary, a typeface's plain letters - baked at one size) and has no size of its
    # own: the game scales a line as it scales its node.  So the bar's font is a style the scene
    # carries, its size is the baked size nearest to it, scaled the rest of the way with its
    # box kept (scene_edit's text_font), and its spacings are the Text's own two numbers.
    #: the edits the Font bar makes, which "Font as shipped" takes off a line
    _FONT_OPS = ("text_font", "text_spacing", "text_flow", "text_align", "text_slant",
                 "text_stretch")
    #: Italic: the slant it gives, in degrees (Photoshop's faux italic leans about as far)
    _ITALIC_DEG = 12.0

    @staticmethod
    def _font_styles(man):
        """``[(style name, [(size id, declared size), ...] smallest first)]``: the fonts the
        scene carries, by style (its own name, else its typeface's, else its picture's)."""
        from ..plugins.stern import scene_edit
        styles = {}
        for sid, f in scene_edit.font_table(man).items():
            name = f.get("variant") or f.get("face") or _font_label(f.get("font") or "") \
                or "Font %d" % sid
            size = float(f.get("line") or 0) or float(f.get("font_px") or 0)
            if size > 0:
                styles.setdefault(name, []).append((sid, size))
        return sorted((name, sorted(sizes, key=lambda x: x[1]))
                      for name, sizes in styles.items())

    def _tree_text_scale(self, nid):
        """How many glass pixels one of the line's own pixels is, up and down, now: the
        height of its letters' parallelogram (area over width), so a slant or a letter width
        leaves it alone."""
        d = self._tree_text_draw(nid)
        m = d["m"] if d is not None else (self._tworlds.get(nid) or (None, None))[1]
        if not m:
            return 1.0
        w = math.hypot(m[0], m[1])
        k = abs(m[0] * m[3] - m[1] * m[2]) / w if w > 1e-9 else 0.0
        return k if k > 1e-6 else 1.0

    def _tree_text_hscale(self, nid):
        """How many glass pixels one of the line's own pixels is, along its lines, now."""
        d = self._tree_text_draw(nid)
        m = d["m"] if d is not None else (self._tworlds.get(nid) or (None, None))[1]
        w = math.hypot(m[0], m[1]) if m else 0.0
        return w if w > 1e-6 else 1.0

    def _tree_text_obj(self, man, n):
        for _s, oid in n["comps"]:
            o = man["objects"].get(str(oid)) or {}
            if o.get("kind") == "Text":
                return o
        return None

    def _tree_font_of(self, man, n, ops):
        """A Text node's font, size, spacing and wrapping as the Font bar shows them (sizes and
        spacings in glass pixels, as the line is drawn now), else None."""
        o = self._tree_text_obj(man, n)
        if o is None:
            return None
        k = self._tree_text_scale(n["id"])
        # the scale the line had before its own size edits: the sizes its scene's fonts were
        # made at, as they show here (at 1, drawn as made)
        made = k
        for op in ops:
            if op.get("node") == n["id"] and op["op"] == "text_font":
                made /= float(op.get("s") or 1.0)
        styles = self._font_styles(man)
        style, own = "", 0.0
        for name, sizes in styles:
            for sid, size in sizes:
                if sid == o.get("font_id"):
                    style, own = name, size
        own = own or float(o.get("line") or 0) or float(o.get("font_px") or 0)
        sp = list(o.get("spacing") or (0, 0)) + [0, 0]
        flags = list(o.get("flags") or (0, 0)) + [0, 0]
        slant, width = self._tree_text_slant_width(n["id"], ops)
        return {"style": style,
                "styles": [{"value": name, "label": name,
                            "sizes": [round(size * made, 1) for _sid, size in sizes]}
                           for name, sizes in styles],
                "size": round(own * k, 1),
                "letter": round(float(sp[1] or 0) * self._tree_text_hscale(n["id"]), 1),
                "line": round(float(sp[0] or 0) * k, 1),
                "multiline": bool(flags[0]), "wrap": bool(flags[1]),
                "fit": bool(o.get("fit")), "game_layout": bool(o.get("game_layout")),
                # PAD-452 round 2: italic (a slant) and the letters' width, from as shipped
                "slant": round(slant, 1), "italic": abs(slant) >= 0.05,
                "width": round(width * 100, 1),
                # its drop shadow: it has one, or it is one
                "shadow": {"has": any(op["op"] == "shadow" and op.get("node") == n["id"]
                                      for op in ops),
                           "is": any(op["op"] == "shadow" and op.get("id") == n["id"]
                                     for op in ops)},
                "edited": any(op.get("node") == n["id"] and op["op"] in self._FONT_OPS
                              for op in ops),
                # PAD-514: its own colour, if it has one
                "colour": self._tree_colour_of(man, n, o, ops)}

    def _tree_colour_of(self, man, n, o, ops):
        """PAD-514 (DragonRR): a line's colour as the Font bar shows it: ``own`` when it has
        one of its own (``pick`` and ``bright`` as set, ``hex`` drawn), else the colour it is
        drawn in now (its first step's); ``art`` for a font whose letters carry their own
        colours; ``saved``, the colours kept with Save a copy."""
        from ..plugins.stern import text_colour, text_colors
        mine = text_colour.own_colours(ops).get(n["id"])
        try:
            font = text_colour.fonts_by_key(self.assets_dir).get(o.get("font") or "")
            art = bool(font is not None and text_colour.font_pictures(self.assets_dir, font))
        except Exception:                            # noqa: BLE001
            art = False
        if mine:
            pick = text_colors.parse_hex(mine.get("pick")) or text_colors.from_floats(
                mine["rgb"])
            return {"own": True, "pick": text_colors.to_hex(pick),
                    "bright": int(round(float(mine.get("bright", 100)))),
                    "hex": text_colors.to_hex(text_colors.from_floats(mine["rgb"])),
                    "art": art, "saved": self._text_colours_saved()}
        steps = n.get("col") or [[1, [1.0, 1.0, 1.0, 1.0], [0.0, 0.0, 0.0, 0.0]]]
        m = steps[0][1]
        rgba = [1.0, 1.0, 1.0] if o.get("styled") else list(o.get("rgba") or (1, 1, 1))[:3]
        now = text_colors.to_hex(text_colors.from_floats([rgba[i] * m[i] for i in range(3)]))
        return {"own": False, "pick": now, "bright": 100, "hex": now, "art": art,
                "saved": self._text_colours_saved()}

    #: the browse key a text colour's Save a copy and Load share, so its list follows them
    _COLOUR_KEY = "text_colour"

    def _text_colour_folders(self):
        """The saved text colours' folders: the one Save a copy / Load last used, and PAD's
        own Text colors folder (beside the saved color profiles')."""
        from ..core import config
        out = []
        try:
            last = self.window.last_browse_dir(self._COLOUR_KEY)
        except Exception:                            # noqa: BLE001
            last = ""
        for d in (last, os.path.join(os.path.dirname(config.SETTINGS_FILE), "Text colors")):
            if d and d not in out:
                out.append(d)
        return out

    def _text_colours_saved(self):
        from ..plugins.stern import text_colour
        try:
            got = text_colour.saved_colours(self._text_colour_folders())
        except Exception:                            # noqa: BLE001
            log.exception("saved text colors")
            got = []
        return [{"name": name, "path": path, "pick": pick, "bright": bright}
                for name, path, pick, bright in got[:self._COLOURS_SHOWN]]

    #: the most saved colours the Font bar lists
    _COLOURS_SHOWN = 40

    @rpc
    def tree_text_colour(self, node, hex_color=None, bright=100):
        """PAD-514 (DragonRR: "a facility to directly control text colour"): a line of text's
        own colour, *hex_color* at *bright* % (100 as picked, below darker;
        :func:`text_colour.shade`).  It is drawn in exactly that colour, here and on the
        machine, and the colour profile no longer changes it.  *hex_color* ``None``: its own
        colours back, and the profile if it has one switched on."""
        from ..plugins.stern import scene_edit, text_colour, text_colors
        card, _man = self._tree_card()
        if card is None:
            return False
        node = int(node)
        had = text_colour.own_colours(self._tree_ops(card)).get(node)
        if hex_color in (None, ""):
            if had is None:
                return False
            scene_edit.drop(self._edits_dir, card, node, "text_colour")
            self._tree_refresh()
            return True
        pick = text_colors.parse_hex(hex_color)
        try:
            b = int(round(min(100.0, max(0.0, float(bright)))))
        except (TypeError, ValueError):
            return False
        if pick is None:
            return False
        rgb = text_colour.shade([c / 255.0 for c in pick], b)
        op = {"op": "text_colour", "node": node, "rgb": rgb,
              "pick": text_colors.to_hex(pick), "bright": b}
        if had is not None and had.get("pick") == op["pick"] and had.get("bright") == b:
            return False
        scene_edit.drop(self._edits_dir, card, node, "text_colour")
        return self._tree_add(op)

    @rpc
    def tree_text_colour_all(self, node):
        """PAD-528 (DragonRR: "I was relying on being able to apply no change to all images
        and text. Please make sure that this can also be done with font colour changes"):
        line *node*'s own colour, or Default (none), for every line of text that is not
        locked, in every scene: the lines Apply to all lines of text reaches (PAD-471), less
        the score panel lines the game paints (PAD-507).  After an "Are you sure?"; one Undo
        puts every scene back."""
        from ..plugins.stern import scene_edit, score_colours as sc, text_colour
        card, _man = self._tree_card()
        if card is None:
            return False
        node = int(node)
        mine = text_colour.own_colours(self._tree_ops(card)).get(node)
        trees = self._load_trees()
        try:
            lines = text_colour.every_line(self.assets_dir, trees=trees)
        except Exception:                            # noqa: BLE001
            log.exception("every line of text")
            lines = {}
        panels = {}
        targets = {}
        for rel in lines:
            c, _h, n = rel.rpartition("#")
            if c not in panels:
                try:
                    panels[c] = set(sc.panel_lines(trees.get(c) or {}))
                except Exception:                    # noqa: BLE001
                    panels[c] = set()
            if int(n) not in panels[c]:
                targets.setdefault(c, set()).add(int(n))
        n_all = sum(len(v) for v in targets.values())
        if not n_all or set(targets) == {card} and targets[card] == {node}:
            self.window.toast(
                "There are no other lines of text to give it to: the game's own lines are "
                "locked until the Text padlock is opened (under Advanced)."
                if not self._tree_lines_unlocked() else
                "There are no other lines of text to give it to.", "info")
            return False
        edits = scene_edit.load_shown(self._edits_dir)

        def same(had):
            if mine is None:
                return had is None
            return had is not None and (had.get("pick"), had.get("bright")) == (
                mine.get("pick"), mine.get("bright"))
        change = {}
        for c, nodes in targets.items():
            had = text_colour.own_colours(edits.get(c) or [])
            todo = sorted(n for n in nodes if not same(had.get(n)))
            if todo:
                change[c] = todo
        what = ("this line's color, %s%s" % (
            mine.get("pick"), "" if mine.get("bright", 100) == 100
            else " at %d%% brightness" % mine["bright"])) if mine else "Default"
        if not change:
            self.window.toast("All %d lines of text that are not locked already have %s."
                              % (n_all, what), "info")
            return False
        n_change = sum(len(v) for v in change.values())
        msg = ("Are you sure?\n\nEvery line of text that is not locked (each one added in "
               "Scenes, and the game's own lines while they are unlocked), all %d of them, "
               % n_all)
        msg += ("gets %s, in place of the color each has now. A line with a color of its own "
                "is drawn in exactly that color, and the color profile no longer changes it."
                % what) if mine else (
                "goes back to Default: each one's own color is taken off, so the game's color "
                "comes back, and the color profile on the lines that have one.")
        msg += " %d of them change, in %d scene%s." % (
            n_change, len(change), "" if len(change) == 1 else "s")
        msg += ("\n\nThe score panel lines are left as they are: the game paints their "
                "colors as it plays.\n\nUndo in Scenes puts them all back.")
        if self._preview_theme > 1 and any(self._own_scene(c) < 2 for c in change):
            msg += "\n\nThe scenes this theme shares with theme 1 change in theme 1 too."
        if not compat.messagebox.askyesno("Apply to all lines of text", msg):
            return False
        edits = scene_edit.load_shown(self._edits_dir)      # read again after the question
        after = {}
        for c, nodes in change.items():
            ops = [op for op in edits.get(c) or ()
                   if not (op.get("op") == "text_colour" and op.get("node") in nodes)]
            if mine is not None:
                ops += [dict(mine, node=n) for n in nodes]
            after[c] = ops
        return self._tree_batch(after, "Font text color %s applied to all %d lines of text "
                                       "(%d changed)." % (what, n_all, n_change))

    def _tree_lines_unlocked(self):
        from ..core import colour_profile as cp, staged_changes
        try:
            return cp.text_unlocked(staged_changes.peek(self.assets_dir))   # their own box (Simon), else images
        except Exception:                            # noqa: BLE001
            return False

    # -- one Undo step over several scenes (PAD-528) ----------------------------
    # A change made to many scenes at once is a step on each scene's own list, noted
    # together, so Undo (or Redo) on any of them takes every scene that is still as the
    # change left it back (or forward) with it.
    _BATCHES_KEPT = 8

    def _tree_batch(self, after, note=None):
        """Put the op lists *after* (``{card: ops}``) in one save, one step on each scene."""
        from ..plugins.stern import scene_edit
        for c in after:
            self._tree_track(c)
        edits = scene_edit.load_shown(self._edits_dir)
        before = {c: list(edits.get(c) or ()) for c in after}
        try:
            scene_edit.save_shown(self._edits_dir, {c: [dict(op) for op in ops] for c, ops in after.items()})
        except OSError as e:
            compat.messagebox.showerror("Scene edit", str(e))
            return False
        for c in after:
            self._tree_track(c)
        self._tbatches.append({"dir": (self.assets_dir, self._preview_theme),
                               "cards": {c: (before[c], self._tree_ops(c)) for c in after}})
        del self._tbatches[:-self._BATCHES_KEPT]
        if note:
            self.window.append_log(note, "info")
        self._tree_refresh()
        return True

    def _tree_batch_step(self, card, redo):
        """Undo (*redo*: Redo) the change to several scenes whose step *card*'s comes next;
        ``None`` when its next step is its own."""
        from ..plugins.stern import scene_edit
        h = self._tree_hist(card)
        stack = (h or {}).get("redo" if redo else "undo")
        if not stack:
            return None
        for b in reversed(self._tbatches):
            pair = b["cards"].get(card) if b["dir"] == (self.assets_dir, self._preview_theme) else None
            if pair is None:
                continue
            frm, to = (pair[0], pair[1]) if redo else (pair[1], pair[0])
            if h["now"] != frm or stack[-1][0] != to:
                return None
            edits = scene_edit.load_shown(self._edits_dir)
            changed = {}
            for c, (b_ops, a_ops) in b["cards"].items():
                ch = self._tree_hist(c)
                frm, to = (b_ops, a_ops) if redo else (a_ops, b_ops)
                st = (ch or {}).get("redo" if redo else "undo")
                if not st or ch["now"] != frm or st[-1][0] != to:
                    continue                          # changed since: left as it is
                st.pop()
                ch["undo" if redo else "redo"].append((ch["now"], ch["eyes"]))
                edits[c] = changed[c] = [dict(op) for op in to]
                ch["now"] = list(to)
            try:
                scene_edit.save_shown(self._edits_dir, changed)
            except OSError as e:
                compat.messagebox.showerror("Scene edit", str(e))
                return False
            self._tree_refresh()
            return True
        return None

    @rpc
    def tree_text_colour_save(self, hex_color, bright=100):
        """Save a copy (PAD-514, DragonRR: "save and load text colours as you have done in
        profiles"): the colour on show kept as a file of its own, listed under Saved colors
        from then on."""
        from ..plugins.stern import text_colour, text_colors
        pick = text_colors.parse_hex(hex_color)
        if pick is None:
            return False
        folders = self._text_colour_folders()
        start = folders[0] if folders else None
        if start and not os.path.isdir(start):
            try:
                os.makedirs(start, exist_ok=True)
            except OSError:
                start = None
        path = self.window.ask_save(
            self._COLOUR_KEY, "Save a copy of this text color",
            initialfile="Text color %s.txt" % text_colors.to_hex(pick).lstrip("#"),
            defaultextension=".txt", initialdir=start,
            filetypes=[("Text color", "*.txt"), ("All files", "*.*")])
        if not path:
            return False
        try:
            text_colour.save_colour_file(path, text_colors.to_hex(pick), bright)
        except (OSError, ValueError) as e:
            self.window.toast("Could not save the color: %s" % e, "error")
            return False
        self.window.toast("Saved %s" % os.path.basename(path), "success")
        self._tree_refresh()
        return True

    @rpc
    def tree_text_colour_load(self, node):
        """Load (PAD-514): a text colour kept with Save a copy, given to line *node*."""
        folders = self._text_colour_folders()
        path = self.window.ask_open(
            self._COLOUR_KEY, "Load a text color",
            filetypes=[("Text color", "*.txt"), ("All files", "*.*")],
            initialdir=next((d for d in folders if os.path.isdir(d)), None))
        if not path:
            return False
        return self._text_colour_from(node, path)

    @rpc
    def tree_text_colour_use(self, node, path):
        """The Saved colors list (PAD-514): the colour kept in *path* given to line *node*."""
        known = {os.path.normcase(os.path.abspath(c["path"]))
                 for c in self._text_colours_saved()}
        if not path or os.path.normcase(os.path.abspath(path)) not in known:
            return False
        return self._text_colour_from(node, path)

    def _text_colour_from(self, node, path):
        from ..plugins.stern import text_colour
        got = text_colour.read_colour_file(path)
        if got is None:
            self.window.toast("%s holds no text color" % os.path.basename(path), "error")
            return False
        self.tree_text_colour(node, got[0], got[1])
        return True

    @staticmethod
    def _tree_text_slant_width(nid, ops):
        """``(slant in degrees, width factor)`` the Font bar gave line *nid*."""
        t, w = 0.0, 1.0
        for op in ops:
            if op.get("node") != nid:
                continue
            if op["op"] == "text_slant":
                t += float(op.get("t") or 0.0)
            elif op["op"] == "text_stretch":
                w *= float(op.get("sx") or 1.0)
        return math.degrees(math.atan(t)), w

    def _tree_font_target(self, node):
        """``(text object, glass scale, [(style, sizes)], style, own size)`` of a Text node."""
        if self._tman is None:
            return None
        from ..plugins.stern import scene_edit
        got = scene_edit._man_index(self._tman).get(int(node))
        o = self._tree_text_obj(self._tman, got[0]) if got else None
        if o is None:
            return None
        styles = self._font_styles(self._tman)
        for name, sizes in styles:
            for sid, size in sizes:
                if sid == o.get("font_id"):
                    return o, self._tree_text_scale(int(node)), styles, name, size
        return None

    def _tree_font_add(self, node, sizes, sid_now, want, **say):
        """Draw a line *want* of its own pixels tall in one of *sizes* (a style's): the baked
        size nearest to that, the words scaled the rest of the way (a ``text_font``; *say*,
        ``style`` / ``px``, names it in Layers)."""
        sid, size = min(sizes, key=lambda x: abs(math.log(want / x[1])))
        s = want / size
        if sid == sid_now and abs(s - 1.0) < 1e-4:
            return False
        return self._tree_add(dict({"op": "text_font", "node": int(node),
                                    "font": sid if sid != sid_now else None, "s": round(s, 6)},
                                   **say))

    @rpc
    def tree_text_font(self, node, style):
        """Draw a line of text in another of the fonts its scene carries (DragonRR, PAD-452),
        at the size it is now.  Its box stays where it is; the words re-flow in it."""
        got = self._tree_font_target(node)
        if got is None:
            return False
        o, _k, styles, now, own = got
        sizes = dict(styles).get(str(style))
        if not sizes or str(style) == now:
            return False
        return self._tree_font_add(node, sizes, o.get("font_id"), own, style=str(style))

    @rpc
    def tree_text_size(self, node, px):
        """A line of text's size in glass pixels (its font's declared height, as drawn now).
        Its box stays where it is, so bigger words wrap sooner, or shrink to fit, as the box
        says."""
        got = self._tree_font_target(node)
        if got is None:
            return False
        o, k, styles, style, _own = got
        try:
            want = float(px) / k
        except (TypeError, ValueError):
            return False
        if not 2 <= want <= 4000:
            return False
        return self._tree_font_add(node, dict(styles)[style], o.get("font_id"), want,
                                   px=round(float(px), 1))

    @rpc
    def tree_text_spacing(self, node, letter=None, line=None):
        """LetterSpacing / LineSpacing in glass pixels: the Text's own two numbers, set so the
        line shows that much more after each letter / between its lines as drawn now."""
        got = self._tree_font_target(node)
        if got is None:
            return False
        o, k = got[0], got[1]
        sp = list(o.get("spacing") or (0, 0)) + [0, 0]
        op = {"op": "text_spacing", "node": int(node)}
        try:
            if letter not in (None, ""):
                op["letter"] = round(float(letter) / self._tree_text_hscale(int(node)), 3)
                op["letter_px"] = round(float(letter), 1)
            if line not in (None, ""):
                op["line"] = round(float(line) / k, 3)
                op["line_px"] = round(float(line), 1)
        except (TypeError, ValueError):
            return False
        if all(abs(op[f] - float(sp[i] or 0)) < 1e-3 for f, i in (("line", 0), ("letter", 1))
               if f in op):
            return False
        return self._tree_add(op)

    @rpc
    def tree_text_flow(self, node, multiline=None, wrap=None, fit=None):
        """The Text's Multiline and WordWrap bytes and ScaleToBounds (PAD-412): line breaks
        kept, words wrapped at the box's width, words shrunk to fit the box."""
        got = self._tree_font_target(node)
        if got is None:
            return False
        o = got[0]
        flags = list(o.get("flags") or (0, 0)) + [0, 0]
        cur = {"multiline": bool(flags[0]), "wrap": bool(flags[1]), "fit": bool(o.get("fit"))}
        op = {"op": "text_flow", "node": int(node)}
        for f, v in (("multiline", multiline), ("wrap", wrap), ("fit", fit)):
            if v is not None and bool(v) != cur[f]:
                op[f] = bool(v)
        if "fit" in op and o.get("game_layout"):
            del op["fit"]                       # the game shrinks this line to fit (PAD-433)
        if len(op) == 2:
            return False
        return self._tree_add(op)

    @rpc
    def tree_text_slant(self, node, deg):
        """Italic (DragonRR, PAD-452 round 2: "Italics/Underline etc."): Spike 2 fonts have no
        italic of their own, so the line is slanted *deg* degrees from as shipped (tops of the
        letters to the right) by its node's matrix, which the game draws it with, about the
        middle of its box."""
        got = self._tree_font_target(node)
        card, _man = self._tree_card()
        if got is None or card is None:
            return False
        try:
            want = float(deg)
        except (TypeError, ValueError):
            return False
        if abs(want) > 45:
            return False
        cur, _w = self._tree_text_slant_width(int(node), self._tree_ops(card))
        t = math.tan(math.radians(want)) - math.tan(math.radians(cur))
        if abs(t) < 1e-5:
            return False
        L, T, R, B = (list(got[0].get("rect") or (0, 0, 0, 0)) + [0, 0, 0, 0])[:4]
        return self._tree_add({"op": "text_slant", "node": int(node), "t": round(t, 6),
                               "py": round((T + B) / 2.0, 3)})

    @rpc
    def tree_text_italic(self, node, on):
        """The Italic box: a slant of :data:`_ITALIC_DEG`, or none."""
        return self.tree_text_slant(node, self._ITALIC_DEG if on else 0.0)

    @rpc
    def tree_text_width(self, node, pct):
        """The letters' width, % of as shipped (condensed below 100, wide above), the box left
        where it is so the words re-flow in it."""
        got = self._tree_font_target(node)
        card, _man = self._tree_card()
        if got is None or card is None:
            return False
        try:
            want = float(pct) / 100.0
        except (TypeError, ValueError):
            return False
        if not 0.1 <= want <= 10:
            return False
        _s, cur = self._tree_text_slant_width(int(node), self._tree_ops(card))
        sx = want / cur
        if abs(sx - 1.0) < 1e-4:
            return False
        return self._tree_add({"op": "text_stretch", "node": int(node), "sx": round(sx, 6)})

    @rpc
    def tree_shadow_remove(self, node):
        """Remove drop shadow (DragonRR, PAD-452 round 2): a line's drop shadows, or the
        shadow *node* is, with every edit made to them (one undo step).  The line is
        selected after."""
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        node = int(node)
        ops = self._tree_ops(card)
        shadows = [op for op in ops if op["op"] == "shadow"
                   and node in (op.get("node"), op.get("id"))]
        if not shadows:
            return False
        gone = {int(op["id"]) for op in shadows}
        keep = [op for op in ops if op.get("id") not in gone and op.get("node") not in gone]
        scene_edit.set_ops(self._edits_dir, card, keep)
        if self._tsel in gone:
            self._tsel = int(shadows[0]["node"])
        self._tree_refresh()
        return True

    @rpc
    def tree_text_font_reset(self, node):
        """Font as shipped: the line's font, size, spacing, wrapping and alignment edits
        taken off (one undo step)."""
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        node = int(node)
        ops = self._tree_ops(card)
        keep = [op for op in ops if not (op.get("node") == node and op["op"] in self._FONT_OPS)]
        if len(keep) == len(ops):
            return False
        scene_edit.set_ops(self._edits_dir, card, keep)
        self._tree_refresh()
        return True

    def _tree_set_text_pixels(self, node, w, h):
        """W px / H px on a line of text: its box, not its words.  The box keeps the edges
        (or, centred, the middle) its words are aligned to, across and up and down (PAD-412:
        a line the game sets at the bottom of its box keeps its bottom), so they stay put."""
        box = self._tree_box(node)
        d = self._tree_text_draw(node)
        if box is None or d is None:
            return False
        x0, y0, x1, y1 = box
        nw = x1 - x0 if w is None else w
        nh = y1 - y0 if h is None else h
        align = d.get("align", 1)
        nx = x0 if align == 0 else (x1 - nw if align == 2 else (x0 + x1 - nw) / 2.0)
        valign = d.get("valign") or 0
        ny = y0 if valign == 0 else (y1 - nh if valign == 2 else (y0 + y1 - nh) / 2.0)
        return self.tree_set_box(node, nx, ny, nw, nh)

    @rpc
    def tree_set_scale(self, node, pct):
        card, man = self._tree_card()
        if card is None:
            return False
        cur = self._tree_props(card, self._tman, int(node), self._tree_ops(card))["scale"]
        try:
            pct = float(pct)
        except (TypeError, ValueError):
            return False
        if pct <= 1 or cur <= 0:
            return False
        return self.tree_scale(node, pct / float(cur))

    @rpc
    def tree_set_pixels(self, node, w_px=None, h_px=None, keep_shape=True):
        """An exact size in screen pixels (DragonRR: "set the exact size I am after rather
        than %"): the width and/or height of what the element draws now, on the 1360x768
        glass.  With *keep_shape* one of them sets both in proportion."""
        node = int(node)
        box = self._tree_box(node)
        if box is None:
            return False
        cur_w, cur_h = box[2] - box[0], box[3] - box[1]
        try:
            w = float(w_px) if w_px not in (None, "") else None
            h = float(h_px) if h_px not in (None, "") else None
        except (TypeError, ValueError):
            return False
        if (w is not None and w < 1) or (h is not None and h < 1) or (w is None and h is None):
            return False
        if self._tree_text_draw(node) is not None:
            return self._tree_set_text_pixels(node, w, h)
        fw = w / cur_w if w is not None and cur_w > 0 else None
        fh = h / cur_h if h is not None and cur_h > 0 else None
        if keep_shape:
            f = fw if fw is not None else fh
            if f is None:
                return False
            fw = fh = f
        return self.tree_scale(node, fw if fw is not None else 1.0,
                               fh if fh is not None else 1.0)

    @rpc
    def tree_set_size(self, node, w_pct=None, h_pct=None):
        """Width % and height % on their own (a picture stretched), each against the size
        the game ships."""
        card, _man = self._tree_card()
        if card is None:
            return False
        p = self._tree_props(card, self._tman, int(node), self._tree_ops(card))
        try:
            fw = float(w_pct) / p["scale"] if w_pct not in (None, "") else 1.0
            fh = float(h_pct) / p["scale_y"] if h_pct not in (None, "") else 1.0
        except (TypeError, ValueError, ZeroDivisionError):
            return False
        return self.tree_scale(node, fw, fh)

    @rpc
    def tree_one_to_one(self, node):
        """Draw the picture pixel for pixel (DragonRR, PAD-277: the game's own shrinking of a
        big picture leaves jagged edges; a picture made at the size it shows, kept at its own
        size on the Images tab, then needs the scene's scale taken off).  Its top-left corner
        stays where it is."""
        from ..plugins.stern import scene_edit, scene_eval
        node = int(node)
        # Simon (2026-11-20): "Show pixel for pixel has no way back - you can't undo except by using the undo button
        # itself. Make it a toggle": pressed again, its own edit is taken back (one undo step, as the Edits list's
        # Revert is), whatever came after it staying
        card, _man = self._tree_card()
        ops = self._tree_ops(card) if card is not None else []
        mine = [i for i, op in enumerate(ops) if op.get("node") == node and op.get("one_to_one")]
        if mine:
            self._tree_track(card)
            try:
                scene_edit.set_ops(self._edits_dir, card, scene_edit.without(ops, mine[-1]))
            except OSError as e:
                compat.messagebox.showerror("Scene edit", str(e))
                return False
            self._tree_refresh()
            return True
        if getattr(self, "_preview_theme", 1) > 1:
            # Simon (2026-11-20): showing theme N the picture is theme N's, the layout theme 1's - its scale must not be
            # set to theme N's picture
            return False
        got = self._tree_picture(node)
        if got is None:
            return False
        d = got[0]
        a, b, c, dd = d["m"][:4]
        sx, sy = math.hypot(a, b), math.hypot(c, dd)
        if sx < 1e-6 or sy < 1e-6 or (abs(sx - 1.0) < 1e-3 and abs(sy - 1.0) < 1e-3):
            return False
        world = (self._tworlds.get(node) or (None, scene_eval.IDENTITY))[1]
        inv = scene_eval.invert(world)
        if inv is None:
            return False
        px, py = scene_eval.apply(inv, *scene_eval.apply(d["m"], 0.0, 0.0))
        op = {"op": "scale", "node": node, "s": round(1.0 / sx, 6),
              "px": round(px, 3), "py": round(py, 3), "one_to_one": True}
        if abs(sx - sy) > 1e-6:
            op["sy"] = round(1.0 / sy, 6)
        return self._tree_add(op)

    @rpc
    def tree_tint(self, node, hex_color, alpha=100):
        """Tint (the node's colour track) to *hex_color* at *alpha* %, replacing its tint."""
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        node = int(node)
        try:
            hx = str(hex_color).lstrip("#")
            rgb = [int(hx[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
            a = max(0.0, min(1.0, float(alpha) / 100.0))
        except (ValueError, IndexError):
            return False
        scene_edit.drop(self._edits_dir, card, node, "tint")
        if rgb == [1.0, 1.0, 1.0] and a >= 0.999:
            self._tree_refresh()
            return True
        return self._tree_add({"op": "tint", "node": node,
                               "mul": [round(c, 4) for c in rgb] + [round(a, 4)]})

    #: how many moments tree_show tries before it gives up
    _SHOW_TRIES = 400

    @rpc
    def tree_show(self, node):
        """Bring a layer the game is not drawing at this moment into view (DragonRR: the
        greyed eyes, "force them to show"): the nearest moment where the game DOES draw it -
        another state of a sprite it sits in (Gigan's tile: the kaiju picker on Gigan), then
        another frame of the scene.  The preview goes there and selects it; nothing on the
        card changes.  False when the game never draws it (a note says so)."""
        from ..plugins.stern import scene_eval
        card, _stock = self._tree_card()
        man = self._tman
        if card is None or man is None:
            return False
        node = int(node)
        pins = dict(self._tpins.get(card) or {})
        frame = self._tree_frame(card, man)
        frames = int(man["root"].get("frames") or 1)
        # the sprites it sits in (itself first), nearest first, with their states
        chain, p, hops = [], node, 0
        while p is not None and hops < 256:
            chain.append(p)
            p, hops = self._tparents.get(p), hops + 1
        seek = {nid: labels for nid, _path, labels, _f in scene_eval.seekable(man)}
        # a state the game HOLDS first (Gigan_Selected_Start), then its comings and goings
        # (Gigan_FadeIn_Start draws the tile still transparent)
        states = [(nid, f) for nid in chain if nid in seek
                  for _n, f in sorted(seek[nid], key=lambda x: (bool(_PASSING.search(x[0] or "")),
                                                                x[1]))]
        root_frames = [frame] + sorted({f for _n, f in man["root"]["labels"]})
        root_frames += list(range(1, frames + 1, max(1, frames // 60)))
        tried = set()
        # what the user hid with an eye is looked for too: picking it shows it (PAD-289)
        veiled = self._tree_hidden(card)

        def shows(f, pn):
            key = (f, tuple(sorted(pn.items())))
            if key in tried:
                return False
            tried.add(key)
            for d in scene_eval.draw_list(man, f, pins=pn, unveil=veiled):
                if d["mul"][3] <= 0.01:
                    continue
                q, hops = d["node"], 0            # it, or something inside it, shows
                while q is not None and q != node and hops < 256:
                    q, hops = self._tparents.get(q), hops + 1
                if q == node:
                    return True
            return False

        found = None
        for f in dict.fromkeys(root_frames):
            for extra in [None] + states:
                if len(tried) >= self._SHOW_TRIES:
                    break
                pn = dict(pins)
                if extra is not None:
                    pn[extra[0]] = extra[1]
                if shows(f, pn):
                    found = (f, pn)
                    break
            if found or len(tried) >= self._SHOW_TRIES:
                break
        if found is None:
            self._tonce = ["The game does not draw that at any moment of this scene"]
            self._render_tree_preview(self._sel)
            return False
        self._tframe[card] = found[0]
        self._tpins[card] = found[1]
        self._tsel = node
        self._tsels = [node]
        self._tpeek = node
        self._render_tree_preview(self._sel)
        return True

    @rpc
    def tree_visible(self, node, on):
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        node = int(node)
        shut = node in self._tree_view_hidden(card)
        self._tree_view_follow(card, [node], on)
        baked = node in self._tree_baked(card)
        if on or baked:
            scene_edit.drop(self._edits_dir, card, node, "visible")
        if on and baked:                                  # the card hid it (PAD-535)
            return self._tree_add({"op": "visible", "node": node, "on": True}) or True
        if on or baked:
            self._tree_refresh()
            return True
        if self._tree_add({"op": "visible", "node": node, "on": False}):
            return True
        if not shut:                                      # refused: its eye as it was
            self._tree_view_hidden(card).discard(node)
        return False

    def _colour_unlock(self):
        """The advanced "Unlock the game's own pictures" box (PAD-344): the Images tab's
        own (PAD-335), offered only where the individual files profile is (Spike 2)."""
        from ..core import colour_profile as _cp
        mfr = getattr(self.window, "current_mfr", None)
        try:
            offered = bool(mfr is not None and mfr.colour_profile_on_display())
        except Exception:                            # noqa: BLE001
            offered = False
        return {"offered": offered,
                "on": offered and _cp.stock_images_unlocked(self.assets_dir)}

    @rpc
    def tree_color_unlocked(self, on):
        """The Layers list's advanced box (PAD-344, DragonRR): the game's own pictures get
        a colour switch too, here and on the Images tab (one setting, the Images tab's
        PAD-335 unlock).  Off locks them again and puts back any a build corrected."""
        from ..core import colour_profile as _cp, staged_changes
        if not self.assets_dir or not self._colour_unlock()["offered"]:
            return False
        on = bool(on)
        images = self._images_here()
        if images is not None:
            try:
                images.set_color_unlocked(on)
            except Exception:                            # noqa: BLE001
                log.exception("scene color unlock")
        data = staged_changes.load(self.assets_dir)
        if bool(data.get(_cp.STOCK_IMAGES_KEY)) != on:
            # the Images tab has not scanned this folder: its own record is the file.  As
            # there, a game picture's switch counts only while the box is ticked: unticking
            # puts the switches aside with the game's own lines' (PAD-438), and ticking
            # brings back those, never one left from an old pick (PAD-345, PAD-525)
            picks = data.get("image") or {}
            built = _cp.built_image_rels(self.assets_dir, data)
            slots = data.get(_cp.IMAGE_SLOTS_KEY) or {}
            stock = [r for r in slots if not picks.get(r) and r not in built]
            back = {}
            if on:
                data[_cp.STOCK_IMAGES_KEY] = True
                back = _cp.unlock_switches(data)
            else:
                data.pop(_cp.STOCK_IMAGES_KEY, None)
                _cp.lock_switches(data, {r: slots[r] for r in stock})
            # a built picture's switch is the user's own: the box never touches it
            slots = {r: v for r, v in slots.items() if picks.get(r) or r in built}
            for r, v in back.items():
                if (not picks.get(r) and r not in built
                        and os.path.isfile(os.path.join(self.assets_dir, *r.split("/")))):
                    slots.setdefault(r, v)
            if slots:
                data[_cp.IMAGE_SLOTS_KEY] = slots
            else:
                data.pop(_cp.IMAGE_SLOTS_KEY, None)
            staged_changes.save(self.assets_dir, data)
            if not on:
                self._put_back_stock(stock)
        self.pictures_changed()
        self._tree_refresh()
        return True

    def _images_here(self):
        """The Images tab when it has this folder scanned, else None: its switches are
        another project's then, and this folder's own record is its sidecar (PAD-345)."""
        images = self.window.service("images")
        try:
            return images if images is not None and images._live(self.assets_dir) else None
        except Exception:                                # noqa: BLE001
            return None

    def _put_back_built(self, rel):
        """A built picture's switch went off (PAD-345): its uncorrected copy goes back."""
        from ..core import colour_profile as _cp
        try:
            if self.window._is_running():
                return False
        except Exception:                                # noqa: BLE001
            pass
        return _cp.put_back_uncorrected(self.assets_dir, rel)

    def _put_back_stock(self, rels):
        """Game pictures whose switch went off or was locked again with the Images tab not
        on this folder: a build already corrected the project's file, so its pristine copy
        goes back, as the Images tab does (DragonRR, PAD-345: unticking the box left the
        corrected picture in the preview)."""
        from ..core import history_log, staged_originals
        try:
            if self.window._is_running():
                return []
        except Exception:                                # noqa: BLE001
            pass
        done = [r for r in rels if staged_originals.revert(self.assets_dir, r)]
        if done:
            history_log.record(self.assets_dir, [
                "image  %s  put back to the extract's original (its color switch went "
                "off)" % r for r in done])
            log.info("Scenes: %d corrected game picture(s) put back", len(done))
        return done

    @rpc
    def tree_color(self, node, on, palette=False):
        """A layer's colour switch (PAD-312): the chosen-files profile is baked into its
        picture (an added one, or an Images-tab replacement), or the picture goes on the card
        in its own colours.  The game's own pictures have no switch (Stern made them for the
        machine's screen) until the Layers list's advanced box unlocks them (PAD-344).
        *palette*: the click is the Layers list's palette (PAD-471: one on a line its font's
        pictures already correct says so instead)."""
        from ..plugins.stern import scene_edit
        card, man = self._tree_card()
        if card is None:
            return False
        node = int(node)
        ops = self._tree_ops(card)
        if any(op.get("op") == "add_picture" and op.get("id") == node for op in ops):
            new = [dict(op) for op in ops]
            for op in new:
                if op.get("op") == "add_picture" and op.get("id") == node:
                    op["color"] = bool(on)
            scene_edit.set_ops(self._edits_dir, card, new)
            self._tree_refresh()
            return True
        # PAD-438: a line of text (an added one too: the edited scene drawn now has it)
        tman = getattr(self, "_tman", None) or man
        tindex = scene_edit._man_index(tman)
        if node in tindex and _kind_of(tman, tindex[node][0]) == "Text":
            return self._text_color(card, tman, tindex[node][0], ops, bool(on), palette)
        index = scene_edit._man_index(man)
        if node not in index:
            return False
        pics = _pics_of(man, index[node][0], {})
        if len(pics) != 1:
            return False
        return self._picture_color("images/" + pics[0], on)

    def _text_color(self, card, man, n, ops, on, palette=False):
        """A line of text's colour switch (PAD-438): its own (an added line's edit, or a game
        line's behind the unlock), a line in a font with colours of its own too (PAD-451:
        the Write gives it its own copy of the font).

        PAD-471 (DragonRR): a line in such a font whose pictures have the profile on the
        Images tab is corrected with every line in the font, so its palette is green; a click
        on it there (*palette*) says where that comes from rather than give the line a copy
        of the font with the same profile in it."""
        from ..core import colour_profile as _cp, staged_changes
        from ..plugins.stern import scene_edit, text_colour
        if not self._colour_unlock()["offered"]:
            return False
        sw = text_colour.line_switch(self._edits_dir, card, man, n, ops)
        if sw is None or sw.get("locked"):
            return False
        if (palette and on and sw.get("art") and not sw.get("on")
                and text_colour.font_on(sw, staged_changes.peek(self.assets_dir), self._edits_dir)):
            font = sw.get("font") or "its font"
            self.window.toast("This line is corrected with every line in %s: its font's "
                              "pictures have the color profile attached on the Images tab. To "
                              "give this line a profile of its own, select it and pick one in "
                              "the Colors bar." % font, "info")
            return False
        if sw.get("added"):
            new = [dict(op) for op in ops]
            for op in new:
                if op.get("op") == "add_text" and op.get("id") == n["id"]:
                    op["color"] = bool(on)
            scene_edit.set_ops(self._edits_dir, card, new)
            log.info("Scenes: %s %s", n["name"], "has the color profile attached" if on
                     else "has no color profile attached")
            self._tell_colour_tabs()
            self._tree_refresh()
            self._publish_look()
            return True
        own = self._own_scene(card)
        if own > 1:                                 # PAD-2256: the theme's own line
            from ..plugins.stern import scene_variants as SV
            had = SV.scene_looks(self.assets_dir, own).get(sw["rel"]) or {}
            SV.put_scene_looks(self.assets_dir, own, {sw["rel"]: {"on": bool(on), "profile": had.get("profile")}})
        else:
            _cp.set_text_slot(self.assets_dir, sw["rel"], bool(on))
        log.info("Scenes: the game's line %s %s", n["name"], "has the color profile attached"
                 if on else "keeps the game's own colors")
        self._tell_colour_tabs()
        self.pictures_changed()
        self._live_kick()                        # a running game gets the line's new colour
        return True

    def _tell_colour_tabs(self):
        """A line's switch moved here (PAD-438): the Color profile tab's counts and the Write
        tab's pending list follow, as for a picture's."""
        for ns, name in (("color", "asset_switches_changed"),
                         ("write", "_maybe_rescan_write_preview")):
            try:
                fn = getattr(self.window.service(ns), name, None)
            except Exception:                            # noqa: BLE001
                fn = None
            if fn is not None:
                try:
                    fn()
                except Exception:                        # noqa: BLE001
                    log.exception("scene text color %s.%s", ns, name)

    def _picture_color(self, rel, on):
        """One picture's colour switch (*rel* under images/), recorded where the Images tab
        keeps it."""
        images = self.window.service("images")
        here = self._images_here()
        done = False
        if here is not None:
            try:
                done = bool(here.set_color(rel, bool(on)))
            except Exception:                            # noqa: BLE001
                log.exception("scene color switch")
        if not done:
            # the Images tab has not scanned this folder: its own record is the file
            from ..core import colour_profile as _cp
            from ..core import staged_changes
            data = staged_changes.load(self.assets_dir)
            built = rel in _cp.built_image_rels(self.assets_dir, data)
            stock = not built and not (data.get("image") or {}).get(rel)
            if stock and not _cp.stock_images_unlocked(self.assets_dir):
                return False
            # a game picture (or a built one) has no box to follow: off is no switch at all
            _cp.set_asset_slot(self.assets_dir, "images", rel,
                               None if (stock or built) and not on else bool(on))
            if stock and not on:
                self._put_back_stock([rel])
            if built and not on:
                self._put_back_built(rel)
            try:
                images.color_all_changed()
            except Exception:                            # noqa: BLE001
                pass
        # drawn again here, whichever way the switch was recorded (DragonRR: the palette and
        # the picture only changed after a tab switch)
        self.pictures_changed()
        return True

    def lines_changed(self):
        """PAD-471: lines' colour switches moved from the Colors tab (Apply to all lines of
        text, or its Undo).  The tab tells this scene to draw again itself; a running game is
        handed it, as a palette click does."""
        if getattr(self, "_alive", False):
            self._restate_list()                     # PAD-524: a profile is a change too
        if getattr(self, "_alive", False) and self._sel:
            self._live_kick()

    def pictures_changed(self):
        """The Images tab moved a picture's colour switch: this scene is drawn again
        (the preview shows a switched-on file the way the Write bakes it)."""
        if getattr(self, "_alive", False):
            self._publish_look()                     # a profile's name or its count moved
            self._restate_list()                     # PAD-524: a profile is a change too
        if not getattr(self, "_alive", False) or not self._sel:
            return
        self._trev += 1
        if self._tree_available(self._sel):
            self._render_tree_preview(self._sel)

    @rpc
    def tree_order(self, node, where):
        from ..plugins.stern import scene_edit
        if where not in _ORDER:
            return False
        node = int(node)
        got = scene_edit._man_index(self._tman).get(node)
        if got is None:
            return False
        n, sibs = got
        cur = sibs.index(n)
        to = {"up": cur + 1, "down": cur - 1, "front": len(sibs) - 1, "back": 0}[where]
        to = max(0, min(len(sibs) - 1, to))
        if to == cur:
            return False
        return self._tree_add({"op": "order", "node": node, "index": to})

    @rpc
    def tree_drop(self, node, target, where):
        """A row dragged in Layers (PAD-391) and dropped *where* (before, after or into)
        the row *target*.  Inside its own group it is re-ordered; an ADDED layer can go into
        another group too, and stays where it was on the screen.  The game's own layers stay
        in their group: its code finds them by the group they sit in."""
        from ..plugins.stern import scene_edit, scene_eval
        if where not in _DROP or node is None or target is None:
            return False
        node, target = int(node), int(target)
        man = self._tman
        index = scene_edit._man_index(man)
        if node == target or node not in index or target not in index:
            return False
        n, sibs = index[node]
        parents = {m["id"]: p["id"] if p is not None else None for m, p, _d in _walk_man(man)}
        if where == "into":
            if _kind_of(man, index[target][0]) not in _GROUP_KINDS:
                return False
            parent = target
            kids = scene_edit._man_kids_of(man, index, parent)
            to = len(kids)
        else:
            parent = parents.get(target)
            kids = index[target][1]
            to = kids.index(index[target][0]) + (where == "after")
        p = parent
        while p is not None:                         # never into itself or its own kids
            if p == node:
                return False
            p = parents.get(p)
        if kids is sibs:
            cur = sibs.index(n)
            if to > cur:
                to -= 1
            if to == cur:
                return False
            return self._tree_add({"op": "order", "node": node, "index": to})
        if not n.get("added"):
            compat.messagebox.showinfo(
                "Layers", "%s is one of the game's own layers. The game finds it by the "
                "group it sits in, so it stays in that group: drag it up or down inside it to "
                "change what it is drawn over. A picture or a line of text you added can go "
                "into any group." % n["name"])
            return False
        # its tracks are in its group's units: the old group's drawing then the new one's
        # undone keeps it where it is (either group off the screen now: kept as it is)
        old = (self._tworlds.get(node) or (None,))[0]
        new = scene_eval.IDENTITY if parent is None else             (self._tworlds.get(parent) or (None, None))[1]
        inv = scene_eval.invert(new) if new is not None else None
        m = scene_eval.compose(inv, old) if inv is not None and old is not None             else scene_eval.IDENTITY
        return self._tree_add({"op": "parent", "node": node, "parent": parent, "index": to,
                               "m": [round(v, 6) for v in m]})

    @rpc
    def tree_reset(self, node):
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        scene_edit.reset_node(self._edits_dir, card, int(node))
        # its preview eye goes back to the game's too (PAD-293)
        self._tree_view_hidden(card).discard(int(node))
        (self._tforce.get(card) or set()).discard(int(node))
        self._tree_refresh()
        return True

    # -- the list of edits (DragonRR, PAD-540) ------------------------------
    # The "N edits, not written yet" line opens it in place of the scene list: every scene's
    # edits, the selected scene's first.  Clicking one goes to its scene and selects what it
    # changed; Reset takes that one edit back, on its own scene, as one undo step there.
    @rpc
    def edit_list(self, on=True):
        self._telist = bool(on)
        self._edit_list_sync()
        return True

    def _edit_list_sync(self):
        if not self._telist:
            if self.store.get(self.ns, "edit_list") is not None:
                self.set(edit_list=None)
            return
        from ..plugins.stern import scene_edit
        trees = self._load_trees()
        here, _m = self._tree_card()
        dirs = {d.replace("\\", "/").rstrip("/"): d for d in (self._scenes or {})}
        groups = []
        for card, ops in scene_edit.load_shown(self._edits_dir).items():
            names = scene_edit.names_of(trees[card]) if card in trees else {}
            for op in ops:
                if op["op"] in scene_edit._MAKES and op.get("id") is not None:
                    names[op["id"]] = (op.get("name") or ('"%s"' % op["text"] if op.get("text")
                                       else "drop shadow"))
            rows = []
            for i, op in enumerate(ops):
                node = op.get("node", op.get("id"))
                rows.append({"i": i, "node": node, "sig": _op_sig(op),
                             "name": names.get(node) or "layer %s" % node,
                             "what": scene_edit.describe(op), "group": op.get("group")})
            d = dirs.get(scene_edit.scene_dir(card))
            groups.append({"card": card, "d": d, "label": self._scene_label(card),
                           "here": card == here, "edits": rows})
        groups.sort(key=lambda g: (not g["here"], g["label"].lower()))
        self.set(edit_list=groups)

    def _edit_list_go(self, card):
        """Go to *card*'s scene (selected already, or picked in the list); False when this
        project has no such scene."""
        from ..plugins.stern import scene_edit
        d = {k.replace("\\", "/").rstrip("/"): k for k in (self._scenes or {})}.get(
            scene_edit.scene_dir(card))
        if d is None:
            return False
        if d != self._sel and not self.select(d):
            return False
        return self._tree_card()[0] == card

    @rpc
    def edit_list_pick(self, card, index):
        """Go to the scene of the edit at *index* of *card*'s list and select what it changed."""
        from ..plugins.stern import scene_edit
        ops = scene_edit.ops_for(self._edits_dir, card)
        index = int(index)
        if not 0 <= index < len(ops) or not self._edit_list_go(card):
            return False
        node = ops[index].get("node", ops[index].get("id"))
        if node is None or self._tman is None or int(node) not in scene_edit._man_index(self._tman):
            return True                               # (a node the scene no longer has)
        return self.tree_select(int(node))

    @rpc
    def edit_list_reset(self, card, index, sig):
        """Take back the one edit at *index* of *card*'s list (*sig*: the edit the page saw,
        so a list that has changed since never drops another), on its own scene: Undo there
        puts it back."""
        from ..plugins.stern import scene_edit
        ops = scene_edit.ops_for(self._edits_dir, card)
        index = int(index)
        if not 0 <= index < len(ops) or _op_sig(ops[index]) != sig:
            self._edit_list_sync()
            return False
        if not self._edit_list_go(card):
            return False
        self._tree_track(card)
        was = self._tree_hidden(card)
        try:
            scene_edit.set_ops(self._edits_dir, card, scene_edit.without(ops, index))
        except OSError as e:
            compat.messagebox.showerror("Scene edit", str(e))
            return False
        # a hide taken back takes its preview eye with it, as an undone hide does (PAD-407)
        now = self._tree_hidden(card)
        self._tree_view_follow(card, was - now, True)
        self._tree_view_follow(card, now - was, False)
        self._tree_refresh()
        return True

    @rpc
    def tree_remove(self, node):
        """An ADDED node is removed; the game's own is hidden (its code finds it by name)."""
        node = int(node)
        got = [n for n, _p, _d in _walk_man(self._tman) if n["id"] == node]
        if got and got[0].get("added"):
            return self.tree_reset(node)
        return self._tree_delete([node])

    def _tree_delete(self, nodes):
        """Delete on the game's own layers: hidden in the game, and in the preview too, since
        a deleted layer that stayed on the screen would look like Delete did nothing (the
        eyes alone keep the two apart, PAD-293)."""
        card, _man = self._tree_card()
        if card is None:
            return False
        self._tree_view_hidden(card).update(nodes)
        if not self.tree_visible_many(nodes, False):     # hidden in the game already
            self._tree_eyes_moved(card)
        return True

    def _tree_snap(self, card):
        """What an undo can change in *card*: its edits and the layers whose eye is shut (PAD-2618)."""
        return [dict(op) for op in self._tree_ops(card)], set(self._tree_view_hidden(card)) ^ self._tree_hidden(card)

    def _tree_moved(self, before, after):
        """The layers that differ between two :meth:`_tree_snap`."""
        out = [n for op in before[0] + after[0] if (op in before[0]) != (op in after[0])
               for n in (op.get("node"), op.get("id")) if n is not None]
        return out + sorted(before[1] ^ after[1])

    def _tree_show_undone(self, step, redo):
        """Do *step* (an undo or a redo), then have the page show the layers it changed."""
        card, _man = self._tree_card()
        before = self._tree_snap(card) if card is not None else None
        done = step()
        if done and before is not None:
            self._u_seq = getattr(self, "_u_seq", 0) + 1
            self.set(undo_mark={"seq": self._u_seq, "redo": redo,
                                "keys": list(dict.fromkeys(self._tree_moved(before, self._tree_snap(card))))})
        return done

    @rpc
    def tree_undo(self):
        return self._tree_show_undone(self._tree_undo, False)

    @rpc
    def tree_redo(self):
        return self._tree_show_undone(self._tree_redo, True)

    def _tree_undo(self):
        """Back one step.  Edits made before the app was started (no steps noted for them)
        come off the end of the list one at a time."""
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        h = self._tree_hist(card)
        done = self._tree_batch_step(card, False)         # several scenes at once (PAD-528)
        if done is not None:
            return done
        # a step from before the app was started has no eyes noted (they follow its hides)
        was = h["undo"].pop() if h["undo"] else (scene_edit.undone(h["now"]), None)
        if was[0] == h["now"] and was[1] in (None, h["eyes"]):
            return False
        h["redo"].append((h["now"], h["eyes"]))
        return self._tree_put(card, h, was)

    def _tree_redo(self):
        """Forward again over the last undo (Ctrl+Y, Ctrl+Shift+Z); any new edit ends it."""
        card, _man = self._tree_card()
        if card is None:
            return False
        h = self._tree_hist(card)
        if not h["redo"]:
            return False
        done = self._tree_batch_step(card, True)
        if done is not None:
            return done
        h["undo"].append((h["now"], h["eyes"]))
        return self._tree_put(card, h, h["redo"].pop())

    def _tree_put(self, card, h, step):
        """Put *card* back to *step*, ``(ops, eyes)``: its op list, and its eyes as they were
        then (``None``: they follow the game hides the step changes)."""
        from ..plugins.stern import scene_edit
        ops, eyes = step
        was = self._tree_hidden(card)
        try:
            if ops != self._tree_ops(card):              # an eye's step leaves the card be
                scene_edit.set_ops(self._edits_dir, card, ops)
        except OSError as e:
            compat.messagebox.showerror("Scene edit", str(e))
            return False
        h["now"] = self._tree_ops(card)
        if eyes is not None:
            self._tree_eyes_put(card, eyes)
        else:
            now = self._tree_hidden(card)
            # an undone (or redone) game hide takes its eye with it, as the hide did (PAD-407)
            self._tree_view_follow(card, was - now, True)
            self._tree_view_follow(card, now - was, False)
        h["eyes"] = self._tree_eyes(card)
        self._tree_refresh()
        return True

    @rpc
    def tree_revert_built(self):
        """Back to what the last Write put on the card, for this scene."""
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        built = scene_edit.built_ops(self.assets_dir, card)
        if built is None:
            compat.messagebox.showinfo(
                "Scene edits", "No Write has been made from this project folder since the scene "
                "editor arrived, so there is no last Write to go back to. \"As shipped\" puts "
                "the scene back the way the game shipped it.")
            return False
        if built == self._tree_ops(card):
            return False
        if not compat.messagebox.askyesno(
                "Scene edits", "Put this scene back the way the last Write put it on the card? "
                "Every edit made to it since then is dropped."):
            return False
        scene_edit.restore_built(self.assets_dir, card)
        self._tree_view_reset(card)
        self._tsel = None
        self._tree_refresh()
        return True

    @rpc
    def tree_clear_all(self):
        """Every scene back the way the game shipped it."""
        from ..plugins.stern import scene_edit
        t = self._preview_theme
        if t > 1:                                   # PAD-2256: only this theme's own scenes
            from ..plugins.stern import scene_variants as SV
            own = SV.scene_edits(self.assets_dir, t)
            if not own or not compat.messagebox.askyesno(
                    "Scene edits", "Show theme 1's version of every scene in theme %d (%s) again? That drops the %d "
                    "scene%s the theme has of its own. The other themes do not change." % (
                        t, self._theme_name(t), len(own), "" if len(own) == 1 else "s")):
                return False
            SV.drop_scene_edits(self.assets_dir, t, list(own))
            self._theme_scenes_changed()
            return True
        edits = scene_edit.load(self.assets_dir)
        n = sum(len(v) for v in edits.values())
        if not n:
            return False
        if not compat.messagebox.askyesno(
                "Scene edits", "Put EVERY scene back the way the game shipped it? That drops "
                "all %d edit(s) in %d scene(s): moves, resizes, tints, layer changes and added "
                "pictures and text. Color profiles and replaced pictures stay (Reset… in the "
                "project menu puts those back).%s" % (n, len(edits), self._tree_base_line())):
            return False
        scene_edit.clear(self.assets_dir)
        self._tree_view_reset()
        self._tsel = None
        self._tree_refresh()
        return True

    def _theme_name(self, n):
        from ..plugins.stern import scene_variants as SV
        names = SV.set_names(self.assets_dir)
        return names[n - 1] if n <= len(names) else ""

    def _theme_scenes_n(self):
        from ..plugins.stern import scene_variants as SV
        t = self._preview_theme
        return len(SV.scene_edits(self.assets_dir, t)) if t > 1 else 0

    def _theme_scenes_changed(self):
        """The scenes a theme has its own version of changed: the scene on show, the list's marks and the Themes tab
        follow."""
        self._tree_view_reset()
        self._tsel = None
        self._tree_refresh()
        self._restate_list()
        self.pictures_changed()
        sets = self.window.service("imgsets")
        if sets is not None and hasattr(sets, "publish"):
            sets.publish()

    @rpc
    def theme_scene(self, own):
        """The strip's button with a theme picked (PAD-2256): the theme gets its own version of the scene on show
        (*own*), as theme 1 has it now, or goes back to theme 1's."""
        from ..plugins.stern import scene_edit, scene_variants as SV
        card, _man = self._tree_card()
        t = self._preview_theme
        if card is None or t < 2:
            return False
        if own:
            if not scene_edit.own_copy(self._edits_dir, card):
                return False
        else:
            if self._own_scene(card) < 2 or not compat.messagebox.askyesno(
                    "Scene edits", "Show theme 1's version of this scene in theme %d (%s) again? The theme's own "
                    "changes to it are dropped." % (t, self._theme_name(t))):
                return False
            SV.drop_scene_edits(self.assets_dir, t, [card])
            self._thist.pop((self.assets_dir, card, t), None)
        self._theme_scenes_changed()
        return True

    @rpc
    def edits_save(self, which="this", everything=False):
        """Save edits to a file... (PAD-281): this scene's edits (``which`` "this") or every
        edited scene's ("all"), with the pictures they add, in a zip to keep or to share.
        *everything* (PAD-369): the pictures replaced on the Images tab that those scenes
        draw, and the color profiles, come too (plugins/stern/scene_share.py).
        Returns the zip's path, or None."""
        from ..plugins.stern import scene_edit
        if not self.assets_dir:
            return None
        if everything:
            return self._save_everything(which)
        cards = None
        stem = os.path.basename(os.path.normpath(self.assets_dir)) + " scene edits"
        if which == "this":
            card, _man = self._tree_card()
            if card is None or not self._tree_ops(card):
                return None
            cards = [card]
            stem = (self._scenes.get(self._sel, {}).get("label") or "scene") + " edits"
        elif not scene_edit.count(self._edits_dir):
            return None
        stem = re.sub(r'[\\/:*?"<>|·]+', "_", stem).strip() or "scene edits"
        path = self.window.ask_save(
            "scene_edits_file", "Save %s to a file" % (
                "this scene's edits" if which == "this" else "every scene's edits"),
            initialfile=stem + ".zip", filetypes=[("PAD scene edits", "*.zip")],
            defaultextension=".zip")
        if not path:
            return None
        try:
            n = scene_edit.export_edits(self._edits_dir, path, cards)
        except (scene_edit.SceneEditError, OSError) as e:
            compat.messagebox.showerror("Save scene edits", str(e))
            return None
        self._set_caption("Saved the edits of %d scene%s to %s"
                          % (n, "" if n == 1 else "s", os.path.basename(path)))
        return path

    def _flush_images(self):
        """The Images tab keeps its picks in memory and writes them over the sidecar: write
        them first, so what is saved or loaded here is what it shows."""
        svc = self.window.service("images")
        fn = getattr(svc, "_save_staged_changes", None)
        if fn is not None:
            try:
                fn()
            except Exception:                        # noqa: BLE001
                log.exception("images flush")
        return svc

    def _save_everything(self, which):
        """Save this scene, or every scene, with its pictures and color profiles (PAD-369)."""
        from ..plugins.stern import scene_edit, scene_share
        trees = self._load_trees()
        cards = None
        stem = os.path.basename(os.path.normpath(self.assets_dir)) + " scenes"
        if which == "this":
            card, _man = self._tree_card()
            if card is None:
                return None
            cards = [card]
            stem = self._scenes.get(self._sel, {}).get("label") or "scene"
        self._flush_images()
        stem = re.sub(r'[\\/:*?"<>|·]+', "_", stem).strip() or "scenes"
        path = self.window.ask_save(
            "scene_edits_file", "Save %s with pictures, text and color profiles" % (
                "this scene" if which == "this" else "every scene"),
            initialfile=stem + " with pictures.zip", filetypes=[("PAD scene edits", "*.zip")],
            defaultextension=".zip")
        if not path:
            return None
        counts = {}
        try:
            n, pics, texts = scene_share.export_all(self.assets_dir, path, cards, trees,
                                                    counts=counts)
        except (scene_edit.SceneEditError, OSError) as e:
            compat.messagebox.showerror("Save scenes", str(e))
            return None
        colour = _colour_words(counts)
        tn = counts.get("themes") or 0       # Simon (2026-11-20): the themes' own pictures and colors go too
        self._set_caption("Saved the edits of %d scene%s, %d replaced picture%s with their "
                          "color profiles%s%s and %d text edit%s to %s"
                          % (n, "" if n == 1 else "s", pics, "" if pics == 1 else "s",
                             ", " + colour if colour else "",
                             ", %d theme picture%s or color%s" % (tn, "" if tn == 1 else "s", "" if tn == 1 else "s")
                             if tn else "", texts,
                             "" if texts == 1 else "s", os.path.basename(path)))
        return path

    def _text_rows_here(self):
        """``(Text tab, its rows)`` when the Text tab holds this project's rows, so a load goes
        through it (its list, history and Scenes stay in step); else ``(None, the manifest's
        rows)`` (PAD-387)."""
        from ..core import text_manifest
        from .tabs.text import _same_folder
        svc = self.window.service("text")
        rows = getattr(svc, "_text_rows", None)
        if rows and _same_folder(getattr(svc, "_text_scan_dir", ""), self.assets_dir):
            return svc, rows
        return None, text_manifest.load(self.assets_dir)

    def _load_theme(self, path):
        """PAD-2256 (DoomWalrus666: "load scene assets into a specific theme"): the theme a scene edits file goes
        into, asked at every load; None: cancelled. Simon (2026-12-22, an old file "brought in as a THEME rather than
        a replacement scene for ... Theme 1"): a new theme can be made for it here, so a project with no themes yet is
        asked too. The name of a new one is returned, which :meth:`edits_load` makes."""
        from ..plugins.stern import scene_variants as SV
        names = SV.set_names(self.assets_dir)
        words = {1: "Every theme shows these scenes, except where it has its own." if len(names) > 1
                 else "The scenes change as the project has them now."}
        options = [{"value": i, "label": "Theme %d: %s" % (i, name),
                    "note": words.get(i, "Only this theme changes. The other themes keep their scenes and pictures.")}
                   for i, name in enumerate(names, 1)]
        ask = "Which theme do the scenes in %s go into?" % os.path.basename(path)
        if len(names) < SV.MAX_SETS:
            options.append({"value": "new", "label": "New theme...",
                            "note": "Makes a new theme for these scenes. The themes you have do not change."})
        else:
            ask += " This project has %d themes, the most it can have." % SV.MAX_SETS
        n = self.window.ask_pick("Load scene edits", ask, options, min(self._preview_theme, len(names)))
        if n != "new":
            return int(n) if n is not None else None
        name, why = "Theme %d" % (len(names) + 1), ""
        while True:
            name = compat.simpledialog.askstring(
                "New theme", why + "Name the new theme (24 characters at most).", initialvalue=name)
            if name is None:
                return None
            try:
                return SV._clean_name(name, names)
            except SV.SceneVariantError as e:
                why = str(e)[:1].upper() + str(e)[1:] + ". "

    @rpc
    def edits_load(self, path=None, theme=None):
        """Load edits from a file... (PAD-281): each scene in a file Save edits to a file...
        wrote takes the file's edits in place of its own, when this card has that scene.
        *theme* (PAD-2256): the theme it goes into, asked when not given.
        Returns the scene paths loaded, or None."""
        from ..plugins.stern import scene_variants as SV
        if not self.assets_dir:
            return None
        if not path:
            path = self.window.ask_open(
                "scene_edits_file", "Load scene edits from a file",
                filetypes=[("PAD scene edits", "*.zip"), ("All files", "*.*")])
        if not path:
            return None
        theme = int(theme) if theme else self._load_theme(path)
        if theme is None:
            return None
        if not isinstance(theme, str):
            return self._edits_load(path, theme)
        # a new theme made for the file, and taken away again when nothing of the file went in
        project, was_on, got = self.assets_dir, SV.themes_on(self.assets_dir), None
        try:
            SV.set_themes_on(project, True)
            n = SV.add_set(project, theme)
        except SV.SceneVariantError as e:
            compat.messagebox.showerror("Load scene edits", str(e)[:1].upper() + str(e)[1:] + ".")
            return None
        try:
            got = self._edits_load(path, n)
        finally:
            if got is None:
                SV.remove_set(project, n)
                if not was_on:
                    SV.set_themes_on(project, False)
                sets = self.window.service("imgsets")
                if sets is not None and hasattr(sets, "publish"):
                    sets.publish()
        return got

    def _edits_load(self, path, theme):
        """:meth:`edits_load` of the file *path* into the theme numbered *theme*."""
        from ..plugins.stern import scene_edit, scene_share
        from . import text_rules as R
        where = scene_edit.theme_dir(self.assets_dir, theme)     # PAD-2256: whose scenes the file goes into
        images = self._flush_images()
        left_out = []
        pics, gone, more, looked = [], [], False, {}
        tfits, tmissing, tlong, thave = [], [], 0, []
        kept, saved_to, reset_n, shown, elsewhere = 0, None, 0, 0, 0
        colours, moved, shown_k, differs, tpairs, skip_scenes = {}, {}, {}, {}, [], set()
        colours_missing, ontop, replaced_out = [], {}, {}
        stock, stock_lost = [], []
        theme_skip, theme_report, theme_n = set(), {}, 0     # Simon (2026-11-20): the themes come too
        try:
            scenes = scene_edit.read_share(path)
            # PAD-385: a picture named otherwise here (a project of another card) is found by
            # the scene nodes that draw it
            extras = scene_share.localise(self.assets_dir, scene_share.read_extras(path),
                                          self._load_trees(), moved=moved)
            if theme > 1:
                # one theme takes the scenes, their pictures and their colors: what the whole project shares is
                # left as it is, and the words after the load say so
                left_out = [w for k, w in (("overlay", "screen overlay"), ("text", "Text tab edits"),
                                           ("themes", "other themes")) if extras.get(k)]
                extras = dict(extras, overlay=None, text=[], themes={})
            got, missing = scene_edit.match_cards(scenes, self._load_trees().keys())
            mine = scene_edit.load(where)
            base = scene_edit.load_shown(where)      # (a theme shows theme 1's where it has none of its own)
            # PAD-552 (DragonRR, computer B): a file saved from the project of a card built
            # with my edits carries only what was changed since; where my scene with my edits
            # looks as it did there, its edits go after mine instead of replacing them
            states = scene_edit.read_states(path)
            sfind = scene_edit.card_finder(states.keys())
            trees = self._load_trees()
            for c in got:
                if base.get(c) and c in trees and sfind(c) in states:
                    rest = scene_edit.on_top_of(trees[c], base[c], got[c], states[sfind(c)])
                    if rest is not None:
                        ontop[c] = rest
            # PAD-402: a scene of mine the file would leave as it is, is no conflict
            over = {c: (mine[c], got[c]) for c in got
                    if mine.get(c) and mine[c] != got[c] and c not in ontop}
            more = scene_share.has_extras(extras)
            # PAD-387: the Text tab's edits it carries, on this card's lines, when they fit
            text_tab, rows = (self._text_rows_here() if extras["text"] else (None, []))
            # PAD-401: and the ones this card already shows (its own file, its built card)
            tpairs, tmissing = (scene_share.match_text(extras["text"], rows, self._load_trees(),
                                                       already=thave)
                                if extras["text"] else ([], []))
            tfits = [(r, new) for r, new in tpairs if R.row_len(r, new) <= R.row_budget(r)]
            tlong = len(tpairs) - len(tfits)
            tclash = [(r, new) for r, new in tfits
                      if R.is_edited(r) and r["replacement"] != new]
            if not got and not more and not tfits and not thave:
                compat.messagebox.showinfo(
                    "Load scene edits", "None of the %d scene%s in %s %s on this card, so "
                    "nothing was loaded." % (len(scenes), "" if len(scenes) == 1 else "s",
                                             os.path.basename(path),
                                             "is" if len(scenes) == 1 else "are"))
                return None
            # PAD-369 (DragonRR): what of the user's own it changes is asked about first,
            # and nothing on this PC is deleted. PAD-402: each one replaced or kept, all at
            # once or one by one, and the user's own saved to a backup file first
            clash = scene_share.clashes(where, extras)
            items = scene_share.conflict_items(where, over, extras, clash, tclash,
                                               self._scene_label)
            skip_scenes, overlay, files_profile = set(), True, True
            if items:
                n = len(items)
                answer = self.window.ask_conflicts(
                    "Load scene edits", ("%s changes %d thing%s you edited yourself. Tick the "
                    "ones the file's should replace, or answer for all of them. Revert my "
                    "scenes puts every scene back as the game shipped it first; otherwise "
                    "nothing else of yours changes. No file on this PC is deleted or "
                    "overwritten: the "
                    "file's pictures are copied into the project's \"%s\" folder."
                    if theme < 2 else "%s changes %d thing%s you edited in this theme. Tick the ones the file's "
                    "should replace, or answer for all of them. Drop this theme's scenes shows theme 1's version of "
                    "every scene in it first. The other themes do not change. No file on this PC is deleted or "
                    "overwritten: the file's pictures are copied into the project's \"%s\" folder.")
                    % (os.path.basename(path), n, "" if n == 1 else "s",
                       scene_share.SHARED_DIR), items,
                    backup_label="Save my scenes, pictures and text to a backup file before "
                                 "replacing any",
                    buttons=[{"id": "cancel", "label": "Cancel"},
                             {"id": "reset", "label": "Revert my scenes, then load" if theme < 2
                              else "Drop this theme's scenes, then load"},
                             {"id": "skip", "label": "Skip conflicts"},
                             {"id": "replace", "label": "Replace all"},
                             {"id": "pick", "label": "Replace ticked only",
                              "style": "primary"}])
                if answer is None:
                    return None
                choice, take, want_backup = answer
                # PAD-402 (DragonRR, round 2): every scene back as the game shipped it, the
                # ones the file does not touch too, and then the whole file loaded
                reset = choice == "reset"
                if reset:
                    take = {it["id"] for it in items}
                kept = n - len(take)
                if (take or reset) and want_backup:
                    saved_to = scene_share.backup(          # PAD-1602: keep count
                        self.assets_dir, path, self._load_trees(),
                        project_backups.keep_of(getattr(getattr(self.window, "app", None), "_settings", None)))
                if reset:
                    reset_n = len(mine)
                    if theme > 1:
                        from ..plugins.stern import scene_variants as SV
                        SV.drop_scene_edits(self.assets_dir, theme,
                                            list(SV.scene_edits(self.assets_dir, theme)))
                        base = scene_edit.load_shown(where)
                    else:
                        scene_edit.clear(self.assets_dir)
                    ontop = {}
                skip_scenes = {c for c in over if "scene:" + c not in take}
                for c in skip_scenes:
                    got.pop(c, None)
                drop = {rel for rel in clash["pictures"] if "picture:" + rel not in take}
                # the colour switch of a picture a kept scene adds stays mine too
                adds = {rel for c in skip_scenes
                        for rel, _c in scene_edit.picture_rels(over[c][1])}
                extras = dict(extras, pictures={r: p for r, p in extras["pictures"].items()
                                                if r not in drop},
                              added={r: a for r, a in extras["added"].items() if r not in adds})
                overlay = not clash["overlay"] or "overlay" in take
                # PAD-502: the individual files profile, and the game pictures whose other
                # look here (one row for them all) stays mine unless ticked
                files_profile = not clash["files_profile"] or "files_profile" in take
                if "colored" not in take:
                    extras = dict(extras, colored={r: p for r, p in extras["colored"].items()
                                                   if r not in set(clash["colored"])})
                gone_text = {id(r) for i, (r, _new) in enumerate(tclash)
                             if "text:%d" % i not in take}
                tfits = [(r, new) for r, new in tfits if id(r) not in gone_text]
                if "themes" not in take:
                    theme_skip = set(clash.get("themes") or ())
                more = scene_share.has_extras(extras) and (
                    bool(extras["pictures"] or extras["added"] or extras.get("lines")
                         or extras["colored"] or extras.get("themes")) or overlay)
            renamed = {}
            if got:
                if theme > 1:
                    for c in ontop:                 # the theme's own copy of theme 1's scene, the file's after it
                        scene_edit.own_copy(where, c)
                got, missing = scene_edit.import_edits(where, path,
                                                       self._load_trees().keys(),
                                                       renamed=renamed, skip=skip_scenes)
                # PAD-552: the file's edits made on top of mine go after mine (an added
                # picture of the file copied in under another name keeps that name)
                if ontop:
                    edits = scene_edit.load(where)
                    for c, rest in ontop.items():
                        for op in rest:
                            if op.get("op") == "add_picture" and op.get("image") in renamed:
                                op["image"] = renamed[op["image"]]
                            for im in (op.get("images") or ()) if op.get("op") == "anim" \
                                    else ():
                                if isinstance(im, dict) and im.get("image") in renamed:
                                    im["image"] = renamed[im["image"]]
                        edits[c] = list(base[c]) + rest
                    scene_edit.save(where, edits)
                # PAD-403/552/1320: a scene here that already shows the file's edits gets only the ones it does not
                trees = self._load_trees()
                fixed, differs, shown_k = scene_share.settle_edits(where, trees, got, states, ontop)
                shown = sum(1 for c, k in shown_k.items() if k or c in fixed)
                # Simon (2026-12-22): a picture the file's scenes show as the game has it, not as theme 1 does
                stock, stock_lost = scene_share.game_pictures(where, path, extras,
                                                              [c for c in got if c not in ontop], trees)
                more = more or bool(stock)
                # Simon (2026-12-21): "are we loading it all in and placing it correctly?" -
                # each scene made to look as it did where the file was saved (a file of another
                # card's project: every part placed, the parts this card lacks added, the
                # pictures that differ picked)
                looked, lpics, lcols = scene_edit.load_looks(
                    where, path, trees,
                    [c for c in got if c in trees and c not in ontop],
                    replaced=extras["pictures"])
                if lpics or lcols:
                    extras = dict(extras, pictures=dict(extras["pictures"], **lpics),
                                  added=dict(extras["added"], **lcols))
                    more = True
                # PAD-2237: a file that carries a scene's look is not an old one, so a scene
                # it needed nothing for is not reported as "saved by an older PAD" either
                lfind = scene_edit.card_finder(scene_edit.read_looks(path).keys())
                for c in [c for c in differs if c in looked or lfind(c) is not None]:
                    differs.pop(c, None)
                elsewhere = len(differs)
            if more:
                pics, gone = scene_share.import_extras(where, path, extras,
                                                       renamed=renamed, overlay=overlay,
                                                       cards_here=self._load_trees().keys(),
                                                       files_profile=files_profile,
                                                       counts=colours,
                                                       missing_colored=colours_missing,
                                                       replaced_too=bool(ontop),
                                                       replaced_out=replaced_out,
                                                       stock=stock)
                if extras.get("themes"):
                    theme_n = scene_share.import_themes(self.assets_dir, path, extras["themes"],
                                                        skip=theme_skip, report=theme_report,
                                                        trees=self._load_trees())
            if tfits:
                if text_tab is not None:
                    text_tab._set_replacements(
                        [(r, "" if new == r["original"] else new) for r, new in tfits])
                else:
                    scene_share.import_text(self.assets_dir, rows, tfits)
                    self.text_edits_changed()
        except (scene_edit.SceneEditError, OSError) as e:
            compat.messagebox.showerror("Load scene edits", str(e))
            return None
        if more:
            self._shared_loaded(images)
            if theme_report:
                sets = self.window.service("imgsets")
                if sets is not None and hasattr(sets, "publish"):
                    sets.publish()
        if reset_n or theme > 1:
            self._tree_view_reset()
        self._tsel = None
        if theme > 1:                               # the theme it went into is the one shown
            sets = self.window.service("imgsets")
            if sets is not None and hasattr(sets, "pick"):
                sets.publish()
                sets.pick(theme)
            if self._preview_theme != theme:
                self.set_preview_theme(theme)
        self._tree_refresh()
        self._restate_list()
        words = "Loaded the edits of %d scene%s from %s." % (
            len(got), "" if len(got) == 1 else "s", os.path.basename(path))
        if theme > 1:
            words = words[:-1] + " into theme %d (%s)." % (theme, self._theme_name(theme))
        if pics:
            words = words[:-1] + " and %d replaced picture%s with %s color profile%s." % (
                len(pics), "" if len(pics) == 1 else "s",
                "its" if len(pics) == 1 else "their", "" if len(pics) == 1 else "s")
        if _colour_words(colours):
            words = words[:-1] + " and %s." % _colour_words(colours)
        if tfits:
            words = words[:-1] + " and %d text edit%s." % (len(tfits),
                                                           "" if len(tfits) == 1 else "s")
        if shown:
            words += (" %d scene%s on this card already %s some or all of the file's edits "
                      "built in, so those are not applied a second time."
                      % (shown, "" if shown == 1 else "s", "has" if shown == 1 else "have"))
        if thave:
            words += (" %d text edit%s in the file %s already on this card."
                      % (len(thave), "" if len(thave) == 1 else "s",
                         "is" if len(thave) == 1 else "are"))
        if tmissing:
            words += (" %d text edit%s in the file %s for words not on this card and %s "
                      "left out." % (len(tmissing), "" if len(tmissing) == 1 else "s",
                                     "is" if len(tmissing) == 1 else "are",
                                     "was" if len(tmissing) == 1 else "were"))
        if tlong:
            words += (" %d text edit%s %s too long for this card's line and %s left out."
                      % (tlong, "" if tlong == 1 else "s", "is" if tlong == 1 else "are",
                         "was" if tlong == 1 else "were"))
        if stock:
            words += (" %d picture%s theme 1 has replaced %s the game's own here, as in the file."
                      % (len(stock), "" if len(stock) == 1 else "s", "is" if len(stock) == 1 else "are"))
        if stock_lost:
            words += (" %d picture%s still theme 1's: the project does not have the game's own any more."
                      % (len(stock_lost), " is" if len(stock_lost) == 1 else "s are"))
        if left_out:
            words += " Left out, because every theme shares them: %s." % ", ".join(left_out)
        if theme_report.get("scenes"):
            ns = theme_report["scenes"]
            words += " %d scene%s of the other themes loaded." % (ns, "" if ns == 1 else "s")
        if reset_n and theme > 1:
            words = "Dropped the %d scene%s theme %d had of its own first. " % (
                reset_n, "" if reset_n == 1 else "s", theme) + words
        elif reset_n:
            words = "Put %d scene%s back as the game shipped %s first. " % (
                reset_n, "" if reset_n == 1 else "s", "it" if reset_n == 1 else "them") + words
        if kept:
            words += " %d thing%s you edited %s kept as %s." % (
                kept, "" if kept == 1 else "s", "was" if kept == 1 else "were",
                "it was" if kept == 1 else "they were")
        if saved_to:
            words += " Your own from before are saved in %s: load it to put them back." % (
                os.path.join(os.path.basename(os.path.dirname(saved_to)),
                             os.path.basename(saved_to)))
        # Simon (2026-11-20): the themes' own pictures and colors, and what of them could not go in
        if theme_n:
            words += " %d theme picture%s or color%s loaded." % (
                theme_n, "" if theme_n == 1 else "s", "" if theme_n == 1 else "s")
        if theme_report.get("switched_on"):
            words += " Themes were switched on (Images tab, Advanced)."
        if theme_report.get("added"):
            words += " Theme%s added: %s." % ("" if len(theme_report["added"]) == 1 else "s",
                                              ", ".join(theme_report["added"]))
        if theme_report.get("renamed"):
            words += " Theme 1 is now called %s, as in the file." % theme_report["renamed"]
        if theme_report.get("full"):
            words += (" No room for theme%s %s (%d themes at most), left out."
                      % ("" if len(theme_report["full"]) == 1 else "s", ", ".join(theme_report["full"]),
                         SV_MAX_SETS()))
        if theme_report.get("missing"):
            nm = len(theme_report["missing"])
            words += " %d theme picture%s for pictures not in this project %s left out." % (
                nm, "" if nm == 1 else "s", "was" if nm == 1 else "were")
        if gone:
            words += (" %d picture%s in the file %s not in this project and %s left out."
                      % (len(gone), "" if len(gone) == 1 else "s",
                         "is" if len(gone) == 1 else "are",
                         "was" if len(gone) == 1 else "were"))
        lost = colours.get("colored_missing") or 0
        if lost:
            words += (" The color profile%s of %d game picture%s not in this project %s left "
                      "out." % ("" if lost == 1 else "s", lost, "" if lost == 1 else "s",
                                "was" if lost == 1 else "were"))
        if ontop:
            words += (" %d scene%s here %s your own edits the file's were made on top of (the "
                      "card it was saved from was built with them), so its edits were added "
                      "after your own edits instead of replacing them."
                      % (len(ontop), "" if len(ontop) == 1 else "s",
                         "has" if len(ontop) == 1 else "have"))
        if looked:
            words += (" %d scene%s here %s made to look as %s did where the file was saved: "
                      "parts were placed as saved, parts and pictures this card lacked were "
                      "added, and parts the saved scene does not have were hidden."
                      % (len(looked), "" if len(looked) == 1 else "s",
                         "was" if len(looked) == 1 else "were",
                         "it" if len(looked) == 1 else "they"))
        if elsewhere:
            words += (" %d scene%s here %s not start out the way %s did in the project the "
                      "file was saved from, so %s edits can land in other places: that "
                      "project is of another card, or of a card built with other changes. "
                      "The file was saved by an older PAD, so it does not carry the whole "
                      "scene. Save it again from the project it was made in, then load that "
                      "file here: it will look the same."
                      % (elsewhere, "" if elsewhere == 1 else "s",
                         "does" if elsewhere == 1 else "do", "it" if elsewhere == 1 else "they",
                         "its" if elsewhere == 1 else "their"))
        if missing:
            words += (" %d scene%s in the file %s not on this card and %s left out."
                      % (len(missing), "" if len(missing) == 1 else "s",
                         "is" if len(missing) == 1 else "are",
                         "was" if len(missing) == 1 else "were"))
        # PAD-552: every scene, picture and text edit the load could not put in place as it was,
        # by name, in a report beside the project's logs
        find_here = scene_edit.card_finder(self._load_trees().keys())
        srows = []
        for card, ops in sorted(scenes.items()):
            here = find_here(card)
            status = ("not on this card, left out" if here is None
                      else "kept your own" if here in skip_scenes
                      else ("added after your own %d edit%s: your scene with them looks as it "
                            "did where the file was saved" % (
                                len(base.get(here) or ()),
                                "" if len(base.get(here) or ()) == 1 else "s"))
                      if here in ontop
                      else "starts out otherwise here" if here in differs
                      else "loaded, made to look as it did where the file was saved"
                      if here in looked else "loaded")
            srows.append({"label": self._scene_label(card), "card": card, "ops": len(ops),
                         "status": status, "shown": shown_k.get(here) or 0,
                         "differs": differs.get(here) or [], "look": looked.get(here)})
        report = scene_share.write_load_report(self.assets_dir, path, {
            "scenes": srows, "pictures_missing": gone,
            "colored_missing": colours_missing, "moved": moved,
            "replaced_given": replaced_out.get("given") or [],
            "replaced_kept": replaced_out.get("kept") or [],
            "text_missing": tmissing, "text_have": thave,
            "text_long": [(r, new) for r, new in tpairs
                          if R.row_len(r, new) > R.row_budget(r)]})
        if report and (missing or gone or tmissing or tlong or lost or elsewhere or looked):
            words += " What was left out or lands elsewhere, by name: %s" % report
        self._set_caption(words)
        if missing or gone or tmissing or tlong or lost or elsewhere:
            compat.messagebox.showinfo("Load scene edits", words)
        return sorted(got)

    def _scene_label(self, card):
        """The Scenes list's name of the scene of *card* (a card path)."""
        want = card.replace("\\", "/").rsplit("/", 1)[0]
        for d, sc in (self._scenes or {}).items():
            if d.replace("\\", "/").rstrip("/") == want:
                return sc.get("label") or d
        return want.rsplit("/", 1)[-1][:8]

    def _shared_loaded(self, images):
        """A file loaded with pictures and color profiles (PAD-369) wrote picks into the
        sidecar: the Images tab reads them back, and the Color profiles bar, the Video players
        and this preview follow the profiles."""
        cb = (getattr(self.window, "cb", None) or {}).get("on_folder_state_written")
        if cb is not None:
            cb(self.assets_dir)
        fn = getattr(images, "reload_assets_tabs", None)
        if fn is not None:
            fn()
        for ns, name in (("color", "panel_open"), ("video", "publish_look")):
            fn = getattr(self.window.service(ns), name, None)
            if fn is not None:
                try:
                    fn()
                except Exception:                    # noqa: BLE001
                    log.exception("%s.%s", ns, name)
        self._publish_look()

    @rpc
    def tree_clear(self):
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None or not self._tree_ops(card):
            return False
        shared = ("\n\nTheme %d shares this scene with theme 1, so it changes in theme 1 too." % self._preview_theme
                  if self._preview_theme > 1 and self._own_scene(card) < 2 else "")
        if not compat.messagebox.askyesno(
                "Scene edits", "Put this scene back the way the game shipped it? Every move, "
                "resize, tint, layer change and added picture or text in it is dropped. Its color "
                "profiles and replaced pictures stay (Reset… in the project menu puts those "
                "back).%s%s" % (self._tree_base_line(card), shared)):
            return False
        scene_edit.clear(self._edits_dir, card)
        self._tree_view_reset(card)
        self._tsel = None
        self._tree_refresh()
        return True

    def _tree_parent_for_add(self):
        """``(parent node id or None, the parent's glass affine)`` for something added now:
        inside the selected group, or beside the selected element, or on the root."""
        from ..plugins.stern import scene_eval
        man = self._tman
        sel = self._tsel
        if sel is not None:
            n = next((n for n, _p, _d in _walk_man(man) if n["id"] == sel), None)
            if n is not None and _kind_of(man, n) in ("Sprite", "StreamingFlipbook"):
                return sel, (self._tworlds.get(sel) or (None, scene_eval.IDENTITY))[1]
            for m, parent, _d in _walk_man(man):
                if m["id"] == sel and parent is not None:
                    return parent["id"], (self._tworlds.get(sel) or (scene_eval.IDENTITY,))[0]
        return None, scene_eval.IDENTITY

    def _new_node_place(self, w, h):
        """Local (x, y) that puts a w x h thing in the middle of the glass."""
        from ..plugins.stern import scene_eval
        parent, pw = self._tree_parent_for_add()
        sw, sh = self._tman["stage"][:2]
        inv = scene_eval.invert(pw) or scene_eval.IDENTITY
        x, y = scene_eval.apply(inv, (sw - w) / 2.0, (sh - h) / 2.0)
        return parent, round(x, 2), round(y, 2)

    @rpc
    def tree_add_picture(self):
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        if card is None:
            return False
        src = self.window.ask_open("scene_add_picture", "Add a picture to this scene",
                                   filetypes=[("Pictures", "*.png *.jpg *.jpeg *.webp"),
                                              ("All files", "*.*")])
        if not src:
            return False
        try:
            from PIL import Image
            img = Image.open(src).convert("RGBA")
        except Exception as e:                       # noqa: BLE001
            compat.messagebox.showerror("Add picture", "That file isn't a picture PAD can "
                                        "read (%s)." % e)
            return False
        stem, name = self._save_added_png(src, img)
        ops = self._tree_ops(card)
        nid = scene_edit.new_id(self._tman, ops)
        w, h = img.size
        parent, x, y = self._new_node_place(w, h)
        self._tsel = nid
        return self._tree_add({
            "op": "add_picture", "parent": parent, "index": 1 << 20, "id": nid,
            "name": "PAD_%s" % stem, "image": "scene_textures/added/" + name,
            "w": w, "h": h, "x": x, "y": y})

    def _save_added_png(self, src, img):
        """Keep picture *img* (opened from *src*) in the project's added pictures:
        ``(stem, file name)`` under ``images/scene_textures/added``."""
        if img.size[0] > 2048 or img.size[1] > 2048:
            img.thumbnail((2048, 2048))
        stem = "".join(c if c.isalnum() or c in "-_" else "_"
                       for c in os.path.splitext(os.path.basename(src))[0])[:40] or "picture"
        out_dir = os.path.join(self.assets_dir, "images", "scene_textures", "added")
        os.makedirs(out_dir, exist_ok=True)
        i = 1
        while os.path.exists(os.path.join(out_dir, "%s_%d.png" % (stem, i))):
            i += 1
        name = "%s_%d.png" % (stem, i)
        img.save(os.path.join(out_dir, name))
        return stem, name

    # -- an added picture animated (DragonRR, PAD-1278) ------------------------------------
    #: what the Animation box sets; the rest of an ``anim`` op is made here
    ANIM_KEYS = ("follow", "start", "end", "fade_in", "fade_out", "pulse", "period", "every")

    def _tree_anim_of(self, ops, node):
        """The ``anim`` op in force for added picture *node* ({} for none)."""
        for op in reversed(ops or ()):
            if op.get("op") == "anim" and op.get("node") == node:
                return op
        return {}

    def _tree_anim_props(self, card, man, nid, ops, props):
        """*props* of the selected layer, with ``anim`` for an added picture: its animation
        now and the game's layers it can show and fade like (``follow_choices``)."""
        if not props or not props.get("added") or props.get("kind") != "Bitmap":
            return props
        stock = self._tree_card()[1] or man
        choices = []

        def walk(kids, path):
            for n in kids:
                kinds = [(stock["objects"].get(str(oid)) or {}).get("kind")
                         for _s, oid in n["comps"]]
                here = path + [n["name"]]
                if "Text" in kinds or "Bitmap" in kinds:
                    words = ""
                    for _s, oid in n["comps"]:
                        o = stock["objects"].get(str(oid)) or {}
                        if o.get("kind") == "Text":
                            words = str(o.get("text") or "")[:30]
                    choices.append({"id": n["id"], "name": " / ".join(here[-2:]),
                                    "words": words})
                for _s, oid in n["comps"]:
                    o = stock["objects"].get(str(oid)) or {}
                    if o.get("kids"):
                        walk(o["kids"], here)

        walk(stock["root"]["kids"], [])
        op = self._tree_anim_of(ops, nid)
        anim = {k: op.get(k) for k in self.ANIM_KEYS if op.get(k) is not None}
        anim["images"] = [im.get("image") for im in op.get("images") or ()]
        anim["fps"] = float((man.get("stage") or [0, 0, 30])[2] or 30)
        return dict(props, anim=anim, follow_choices=choices[:400])

    @rpc
    def tree_anim(self, node, spec=None):
        """Set added picture *node*'s animation: *spec* holds :attr:`ANIM_KEYS` (a missing or
        empty one is off); its loop pictures are kept.  ``{}`` takes the animation off."""
        from ..plugins.stern import scene_edit
        card, stock = self._tree_card()
        if card is None:
            return False
        node = int(node)
        ops = self._tree_ops(card)
        if not any(o.get("op") == "add_picture" and o.get("id") == node for o in ops):
            return False
        spec = dict(spec or {})
        op = {"op": "anim", "node": node}
        for k in self.ANIM_KEYS:
            v = spec.get(k)
            if v in (None, "", False):
                continue
            try:
                op[k] = float(v) if k == "pulse" else int(float(v))
            except (TypeError, ValueError):
                continue
        if "pulse" in op:
            op["pulse"] = max(0.0, min(1.0, op["pulse"]))
        imgs = spec.get("images", self._tree_anim_of(ops, node).get("images"))
        if imgs:
            op["images"] = [im for im in imgs if isinstance(im, dict) and im.get("image")]
            if not op.get("every"):
                op["every"] = 6
        if op.get("follow") is not None:
            tr = scene_edit.follow_track(stock, op["follow"])
            if tr is None:
                compat.messagebox.showinfo(
                    "Animation", "That layer never shows in this scene as it plays, so there "
                    "is nothing to follow.")
                return False
            op["track"] = tr
        return self._tree_add(op)

    @rpc
    def tree_anim_picture(self, node, drop=None):
        """Add a picture to added picture *node*'s loop (shown in turn after its own), or
        with *drop* (an index) take one out."""
        card, _man = self._tree_card()
        if card is None:
            return False
        node = int(node)
        cur = self._tree_anim_of(self._tree_ops(card), node)
        spec = {k: cur.get(k) for k in self.ANIM_KEYS}
        imgs = [dict(im) for im in cur.get("images") or ()]
        if drop not in (None, ""):
            i = int(drop)
            if not 0 <= i < len(imgs):
                return False
            del imgs[i]
        else:
            src = self.window.ask_open("scene_add_picture",
                                       "Add a picture shown in turn",
                                       filetypes=[("Pictures", "*.png *.jpg *.jpeg *.webp"),
                                                  ("All files", "*.*")])
            if not src:
                return False
            try:
                from PIL import Image
                img = Image.open(src).convert("RGBA")
            except Exception as e:                       # noqa: BLE001
                compat.messagebox.showerror("Add picture", "That file isn't a picture PAD "
                                            "can read (%s)." % e)
                return False
            _stem, name = self._save_added_png(src, img)
            imgs.append({"image": "scene_textures/added/" + name,
                         "w": img.size[0], "h": img.size[1]})
        spec["images"] = imgs
        return self.tree_anim(node, spec)

    @rpc
    def tree_add_text(self, text, like=None):
        from ..plugins.stern import scene_edit
        card, _man = self._tree_card()
        text = (text or "").strip()
        if card is None or not text:
            return False
        texts = [d for d in self._tdraws if d["kind"] == "text"]
        like_id = None
        if like not in (None, ""):
            like_id = int(like)
        elif self._tsel is not None and any(d["node"] == self._tsel for d in texts):
            like_id = self._tsel
        elif texts:
            like_id = texts[0]["node"]
        if like_id is None:
            compat.messagebox.showinfo(
                "Add text", "This scene draws no text of its own at this moment, so there is "
                "no font in it to write with. Pick a moment where some text shows.")
            return False
        src = next(d for d in texts if d["node"] == like_id) if any(
            d["node"] == like_id for d in texts) else None
        rect = (src or {}).get("rect") or (0, 0, 400, 60)
        ops = self._tree_ops(card)
        nid = scene_edit.new_id(self._tman, ops)
        parent, x, y = self._new_node_place(rect[2] - rect[0], rect[3] - rect[1])
        self._tsel = nid
        return self._tree_add({
            "op": "add_text", "parent": parent, "index": 1 << 20, "id": nid,
            "name": "PAD_Text", "text": text, "x": x - rect[0], "y": y - rect[1],
            "like": like_id})


def _built_state(built, ops):
    """What "Back to the last Write" can do for a scene: ``none`` (no Write recorded),
    ``same`` (nothing changed since it) or ``changed``."""
    if built is None:
        return "none"
    return "same" if built == ops else "changed"


def _colour_words(counts):
    """``the color profiles of 3 game pictures and 2 lines of text`` (PAD-502), or ``""``
    when *counts* (``{"colored", "lines"}``) has neither."""
    parts = []
    n = counts.get("colored") or 0
    if n:
        parts.append("%d game picture%s" % (n, "" if n == 1 else "s"))
    n = counts.get("lines") or 0
    if n:
        parts.append("%d line%s of text" % (n, "" if n == 1 else "s"))
    return "the color profiles of " + " and ".join(parts) if parts else ""


def _file_size(path):
    """A picture file's pixel size (its header only), or None."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:                                # noqa: BLE001
        return None


def _colour_switch(n, kind, pics, picks, settings, added_op, unlocked=False, built=()):
    """A layer's colour switch for the Layers list (PAD-312): ``{"on", "own"}`` for a
    picture the chosen-files profile can reach (an added one, or one with an Images-tab
    replacement), ``{"locked": True}`` for the game's own picture, ``None`` for a layer that
    draws no single picture.  With the advanced box ticked (*unlocked*, PAD-344) the game's
    own picture has a switch too, ``"stock": True``: only its own, never the tab's box.
    The user's own picture an earlier build put in the folder (*built*, pick gone, PAD-345)
    is never locked: ``"built": True``, its own switch only, as on the Images tab."""
    from ..core import colour_profile as _cp
    if added_op is not None:
        own = added_op.get("color")
        return {"on": _cp.asset_applies(settings, "images", added_op.get("image") or "",
                                        own=own),
                "own": own is not None, "added": True, "rel": added_op.get("image") or ""}
    if len(pics) != 1:
        return None
    rel = pics[0]
    pick = picks.get(rel) or {}
    if "images/" + rel in built:
        full = "images/" + rel
        return {"on": bool(settings["images"].get(full)), "own": True, "rel": full,
                "built": True}
    if pick.get("path") and not pick.get("stock"):
        full = "images/" + rel
        return {"on": _cp.asset_applies(settings, "images", full),
                "own": settings["images"].get(full) is not None, "rel": full}
    if kind in ("Bitmap", "Shape", "StreamingFlipbook"):
        if unlocked:
            full = "images/" + rel
            return {"on": bool(settings["images"].get(full)), "own": True, "rel": full,
                    "stock": True}
        return {"locked": True}
    return None


def _text_switch(assets_dir, card, man, n, ops, data, fonts, picks, settings, unlocked,
                 built):
    """A line of text's colour switch for the Layers list (PAD-438, DragonRR: "exactly like
    images"): a line added here has its own (``"added"``), a game line is a blue lock until
    the advanced box unlocks it (``"stock"``), each ``"kind": "text"`` with its
    :func:`colour_profile.text_rel`.  ``None`` for a drop shadow (it takes its line's colour).

    A line in a font whose letters carry their own colours (Godzilla's orange
    GameFont_Secondary) has one of its own too (PAD-451, DragonRR: "make it so that we can
    change each text layer individually"): the Write gives it its own copy of the font.
    ``"art"`` marks it, with the font's name, its pictures (``"font_pictures"``, rels under
    images/, which every other line in it shares), ``"scenes"`` drawing from them and
    ``"font_on"`` when the Images tab has the profile on all of them (every line in the font
    corrected, this one too)."""
    from ..plugins.stern import text_colour, text_colors
    sw = text_colour.line_switch(assets_dir, card, man, n, ops, data, fonts)
    if sw is None:
        return None
    mine = text_colour.own_colours(ops).get(n["id"])
    if mine:
        # PAD-514: a colour of its own (the Font bar's), which the profile does not change
        sw = dict(sw, own_colour=text_colors.to_hex(text_colors.from_floats(mine["rgb"])))
    if sw.get("art"):
        rels = sw.get("font_pictures") or []
        sw = dict(sw, font_pictures=["images/" + r for r in rels],
                  scenes=text_colour.font_scenes(assets_dir, rels),
                  font_on=text_colour.font_on(sw, data, assets_dir))
    return dict(sw, kind="text")

def _kept_size(pick, assets_dir, rel, stock=None):
    """The size a picture is written at when it keeps its own size, else None.  A pick that
    keeps its own size is written at its file's size.  With no pick file the project's own
    file is drawn (scene_render._picture), which a Write has already made that size: the box
    is that file's size when the pick still says keep (DragonRR, PAD-332: the box stayed the
    stock size, up and left of the picture), or when the file is not the card's *stock*
    texture size, since a Write keeps such a file's size with no pick at all (DragonRR,
    PAD-337: picking one picture dropped the others' keep marks, and their boxes and
    pictures went back to the stock size)."""
    from ..plugins.stern import scene_render
    if pick.get("path"):
        return _file_size(pick["path"]) if pick.get("keep") else None
    size = _file_size(os.path.join(assets_dir, "images", *rel.split("/")))
    if pick.get("keep") or scene_render.own_size(size, stock):
        return size
    return None


def _op_sig(op):
    """An edit as the list of edits shows it, to know it again (PAD-540)."""
    return json.dumps(op, sort_keys=True)


def _walk_man(man):
    """``(node, parent node or None, depth)`` over a manifest's staged nodes, draw order."""
    out = []
    seen = set()

    def run(kids, parent, depth):
        for n in kids:
            out.append((n, parent, depth))
            for _s, oid in n["comps"]:
                o = man["objects"].get(str(oid)) or {}
                if o.get("kids") is not None and oid not in seen:
                    seen.add(oid)
                    run(o["kids"], n, depth + 1)

    run(man["root"]["kids"], None, 0)
    return out


def _pics_of(man, n, memo):
    """The pictures (rels under images/) node *n* draws, itself or through what it holds, in
    drawing order, each once: the Layers list's button to them on the Images tab (PAD-287).
    *memo* keeps each object's list for the next node that shows it."""
    objects = man["objects"]
    out = []
    for _s, oid in n["comps"]:
        if oid not in memo:
            memo[oid] = []                          # a group that holds itself stops here
            o = objects.get(str(oid)) or {}
            k = o.get("kind")
            if k == "Bitmap":
                rels = [o.get("image")]
            elif k == "Shape" and o.get("fill") is not None:
                rels = [(objects.get(str(o["fill"])) or {}).get("image")]
            elif k == "StreamingFlipbook":
                rels = [fr.get("image") for fr in o.get("seq") or () if fr]
            else:
                rels = []
            for kid in o.get("kids") or ():
                rels += _pics_of(man, kid, memo)
            memo[oid] = rels
        out += memo[oid]
    return list(dict.fromkeys(rel for rel in out if rel))


def _text_of(man, n, kind):
    """The words a Text layer draws as the card has them: the Layers list's button to them
    on the Replace Text tab (DragonRR, PAD-384).  None for anything else, and for a text
    added here, which that tab does not list."""
    if kind != "Text" or n.get("added"):
        return None
    for _s, oid in n["comps"]:
        o = man["objects"].get(str(oid)) or {}
        if o.get("kind") == "Text" and o.get("text"):
            return o["text"]
    return None


def _added_text_op(ops, node):
    """The ``add_text`` edit that made added line *node*, or None."""
    return next((op for op in ops or () if op.get("op") == "add_text"
                 and op.get("id") is not None and int(op["id"]) == int(node)), None)


def _look_of(look):
    """The Layers row's word for :func:`scene_eval.looks`'s *look*: ``{"part_name", "looks",
    "short"}``, or None for a layer drawn in every look (or in no switchable part)."""
    if look is None:
        return None
    return {"part_name": look["part_name"], "looks": list(look["looks"]),
            "short": " / ".join(look["short"])}


def _kind_of(man, n):
    kinds = [(man["objects"].get(str(oid)) or {}).get("kind") for _s, oid in n["comps"]]
    kinds = [k for k in kinds if k]
    return kinds[0] if kinds else "Group"


def _font_label(key):
    """A font's name from its picture's (``radimg_STERN_HelveticaNeueBlack_MONO_512x512_c2..``
    -> ``STERN_HelveticaNeueBlack_MONO``), "" when the picture has none of its own."""
    name = re.sub(r"^radimg_", "", str(key or ""))
    name = re.sub(r"_?\d+x\d+(_[0-9a-f]{6,})?$", "", name)
    return name




def scene_edit_index(man):
    from ..plugins.stern import scene_edit
    return scene_edit._man_index(man)


def _with_tries(draws, tries):
    """*draws* with the words of each box in *tries* (``{node: words}``, PAD-1338's "Show it
    with") put in as ``shown``, the words the renderer draws in place of the card's own."""
    if not tries:
        return draws
    # (a game line's \n, as the game program writes it, is a line break: GODZILLA\nPOWERUP\nLEVEL 1)
    return [dict(d, shown=tries[d["node"]].replace("\\n", "\n")) if d.get("kind") == "text" and d.get("node") in tries
            else d for d in draws]


def SV_MAX_SETS():
    """The most themes a project can have (:data:`.scene_variants.MAX_SETS`)."""
    from ..plugins.stern import scene_variants
    return scene_variants.MAX_SETS
