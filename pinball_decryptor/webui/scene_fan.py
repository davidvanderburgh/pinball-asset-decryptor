"""The Scenes tab's Fan out view (PAD-2354): a scene's layers drawn one by one, off the UI thread,
for the page to spread apart (``static/js/core/fan.js``).

Every maker's editor has one :class:`SceneFan` and tells it how to draw; what the page takes is
``{"rev", "size": [w, h], "layers": [{"id", "name", "src", "box"}]}``, bottom to top, or None.
"""

import logging
import threading

from ..core import scene_layers

log = logging.getLogger(__name__)

ONE_LAYER = "This scene has only one layer."
FAILED = "The layers could not be drawn."


class SceneFan:
    """*post* runs a call on the UI thread, *show(fan, busy)* hands the page its state and
    *say(text)* tells the user why there is nothing to spread."""

    def __init__(self, post, show, say, stem):
        self.post, self.show, self.say, self.stem = post, show, say, stem
        self.fan = None
        self.busy = False
        self.rev = 0

    def start(self, folder, draw):
        """Draw the layers with *draw()* -> ``(backdrop, layers, names)`` (``core.scene_layers``),
        their pictures in *folder*.  What was asked for before is dropped."""
        self.rev += 1
        self.fan, self.busy = None, True
        self.show(None, True)
        threading.Thread(target=self._work, args=(self.rev, folder, draw), daemon=True,
                         name="scene-fan").start()

    def _work(self, rev, folder, draw):
        fan, why = None, ""
        try:
            back, layers, names = draw()
            if len(layers) < 2:
                why = ONE_LAYER
            elif rev == self.rev:
                scene_layers.forget(folder, self.stem)
                stem = "%s%d" % (self.stem, rev)
                fan = {"rev": rev, "size": list(back.size),
                       "layers": scene_layers.save(layers, back, back.size, folder, stem, names)}
        except Exception:                                # noqa: BLE001
            log.exception("scene layers")
            why = FAILED
        self.post(self._done, rev, fan, why)

    def _done(self, rev, fan, why):
        if rev != self.rev:
            return                          # the scene changed, or it was folded, meanwhile
        self.fan, self.busy = fan, False
        self.show(fan, False)
        if why:
            self.say(why)

    def clear(self):
        """Fold it: the scene changed, or the page asked.  True when there was one."""
        if self.fan is None and not self.busy:
            return False
        self.rev += 1
        self.fan, self.busy = None, False
        self.show(None, False)
        return True
