"""A changed Blocks mode put into the game that is running, on the makers whose emulator is watched through
tools/blkwatch_core.py: Jersey Jack, Pinball Brothers, Spooky, Barrels of Fun, American Pinball, Dutch Pinball (PAD-2746).

After a save in the block editor the Try it folder is made once more beside the first (:mod:`core.live_blocks` compares
them) and each changed mode's blocks go to the game through the helper that watches it. The game takes them when the
mode is not running. What cannot change that way waits for Try it, which starts the game again; the page says why.

Spike 2 has its own half: :mod:`.modes_liveblocks`."""
import base64
import json
import shutil
import threading
import zlib

from ..core import block_watch as BW
from ..core import live_blocks as LC
from ..core import pad_temp
from ..plugins.mode_lights import room_into

#: how often a change that cannot go in yet (the game starts, the bot plays) is tried again, ms
AGAIN_MS = 1000


class LiveChangeMixin:
    """Mixed into the Modes tab beside BlockWatchMixin: :meth:`_change_begin` as a run is handed over,
    :meth:`_change_saved` after a save, :meth:`_change_press` when Try it is pressed."""

    def _init_livechange(self):
        self._change = None
        self.set(live_change=None)

    def _change_begin(self, page, label, pad, make, build=None):
        """That run's game is given the folder *pad*. ``make(base, watched)`` makes the same folder from the modes as
        they are now -> its path, or a :class:`core.live_blocks.Staged`. ``build(key, text)``: what the game is handed
        for a mode's changed blocks, when it is not their text. Called after ``_watch_begin``."""
        self._change = None
        run = self._watch_other
        if run is None or self._trial is not None:          # a Balance trial's game keeps the trial's modes
            self._change_note(None)
            return
        ch = self._change = {"page": page, "label": label, "make": make, "build": build, "run": run, "base": None,
                             "in": {}, "why": "", "name": "", "waiting": {}, "dirty": False, "working": True, "serial": 0, "timer": False,
                             "folder": self._watch_scratch(page)}
        self._change_note(None)
        threading.Thread(target=self._change_first, args=(ch, pad), daemon=True, name="modes-change").start()

    def _change_maker(self, module, maker, label, *more):
        """The ``make`` of a maker whose ``custom_modes`` *module* stages a folder of text. *more*: its ``stage_try``'s
        own."""
        def make(base, watched):
            _modes, problems = module.check(label)
            if problems:
                raise ValueError(str(problems[0]))
            pad = module.stage_try(label, base, *more, watch=watched)
            room_into(maker, label, pad)
            return pad
        return make

    @staticmethod
    def _change_prg(module, label, stock):
        """``(make, build)`` of a pinHeck game: its modes are inside its program, so the game gets the whole program."""
        last = {}

        def make(_base, watched):
            _modes, problems = module.check(label)
            if problems:
                raise ValueError(str(problems[0]))
            prg, blocks, rest = module.prg_change(label, stock, watched)
            last["data"] = zlib.compress(json.dumps({
                "prg": base64.b64encode(prg).decode("ascii"), "slots": {k: i for i, k in watched.slots.items()},
                "blocks": {k: len(watched.modes[k]["paths"]) for k in watched.slots.values()}}).encode("ascii"))
            return LC.Staged(blocks, rest)
        return make, lambda _key, _text: last["data"]

    def _watch_stop(self):
        super()._watch_stop()
        self._change_drop()                                     # its game is over, or another one begins

    @staticmethod
    def _watch_scratch(page):
        return pad_temp.mkdtemp(prefix="pad-change-%s-" % page)

    def _change_now(self, page=None, label=None):
        """The run a change can go into, None when its game is over or another maker's or title's."""
        ch = self._change
        if ch is not None and self._watch_other is not ch["run"]:
            self._change_drop()
            ch = None
        if ch is None or (page is not None and (ch["page"], ch["label"]) != (page, label)):
            return None
        return ch

    def _change_drop(self):
        ch, self._change = self._change, None
        if ch is not None:
            self._change_note(None)
            if not ch["working"]:
                shutil.rmtree(ch["folder"], ignore_errors=True)

    def _change_note(self, text, warn=False):
        ch = self._change
        self.set(live_change={"page": ch["page"], "label": ch["label"], "text": text, "warn": warn}
                 if ch is not None and text else None)

    # ---- worker threads ------------------------------------------------------------------
    def _change_first(self, ch, pad):
        """What the game was started with."""
        try:
            base = pad if isinstance(pad, LC.Staged) else LC.read(pad)
        except Exception as e:                                  # noqa: BLE001
            base = None
            self._say("Try it: a changed mode cannot go into the running game: %s" % e)
        self.ctx.loop.post(self._change_based, ch, base)

    def _change_make(self, ch, known):
        """The folder as the modes are now, compared, and the changed blocks ready to send."""
        out = {"error": "", "why": "", "send": []}
        try:
            watched = BW.Watched()
            now = ch["make"](ch["folder"], watched)
            now = now if isinstance(now, LC.Staged) else LC.read(now)
            out["why"] = LC.why(ch["base"], now)
            if not out["why"]:
                for key, text in sorted(now.blocks.items()):
                    if text != known.get(key):
                        out["send"].append((key, text, watched.modes.get(key), self._change_data(ch, key, text)))
        except Exception as e:                                  # noqa: BLE001: the page says it; the game plays on
            out["error"] = str(e) or type(e).__name__
        self.ctx.loop.post(self._change_made, ch, out)

    @staticmethod
    def _change_data(ch, key, text):
        """What the game is handed for a mode's blocks: the text itself, or what its maker's build makes of it."""
        return ch["build"](key, text) if ch["build"] else text

    # ---- the page's thread ---------------------------------------------------------------
    def _change_based(self, ch, base):
        ch["working"] = False
        if ch is not self._change or base is None:
            if ch is self._change:
                self._change = None
            shutil.rmtree(ch["folder"], ignore_errors=True)
            return
        ch["base"], ch["in"] = base, dict(base.blocks)
        self._change_kick()

    def _change_saved(self, page, label, name):
        """A Blocks mode was saved: it goes in, when a run of this title is up."""
        ch = self._change_now(page, label)
        if ch is not None:
            ch["dirty"], ch["name"] = True, name
            self._change_kick()

    def _change_later(self, ch):
        if not ch["timer"]:
            ch["timer"] = True

            def again():
                ch["timer"] = False
                if ch is self._change:
                    self._change_kick()
            self.ctx.loop.after(AGAIN_MS, again)

    def _change_kick(self):
        ch = self._change_now()
        if ch is None or ch["working"] or not ch["dirty"]:
            return
        if not self._watch_live:
            self._change_note("%s: the change goes in once the game has started." % ch["name"])
            return self._change_later(ch)
        if self._bot_busy() or self._bot_elsewhere():           # the bot plays the modes it was started with
            self._change_note("%s: the change goes in once the bot is done." % ch["name"])
            return self._change_later(ch)
        ch["dirty"], ch["working"] = False, True
        known = dict(ch["in"], **{k: w["text"] for k, w in ch["waiting"].items()})
        threading.Thread(target=self._change_make, args=(ch, known), daemon=True, name="modes-change").start()

    def _change_made(self, ch, out):
        ch["working"] = False
        if ch is not self._change_now():
            shutil.rmtree(ch["folder"], ignore_errors=True)
            return
        if ch["dirty"]:                                         # saved again meanwhile: that one goes in
            return self._change_kick()
        name = ch["name"]
        ch["why"] = out["why"]
        if out["error"]:
            return self._change_note("%s: the change is not in the running game: %s" % (name, out["error"]), True)
        if out["why"]:
            return self._change_restart(ch)
        for key, text, entry, data in out["send"]:
            ch["serial"] += 1
            if not self._watch_ask("live %s %d %s" % (key, ch["serial"], base64.b64encode(data).decode("ascii"))):
                ch["dirty"] = True                              # no helper just now
                return self._change_later(ch)
            ch["waiting"][key] = {"serial": ch["serial"], "text": text, "entry": entry, "name": name}
        if not ch["waiting"]:                                   # back to what the game has
            self._change_note(None)
        elif out["send"]:
            self._change_note("%s: the new rules are on their way into the game." % name)

    def _change_restart(self, ch):
        self._change_note("%s: this change needs the game to start again, because %s. Press Try it to do that."
                          % (ch["name"], ch["why"]), True)

    def _change_took(self, report):
        """The helper's word on a change it was handed: ``{"took": key, "serial": n, "said": ...}``."""
        ch = self._change_now()
        key = report.get("took")
        w = ch["waiting"].get(key) if ch is not None else None
        if w is None or w["serial"] != report.get("serial"):
            return
        said = str(report.get("said") or "")
        if said == "wait":
            return self._change_note("%s: the new rules go in as soon as its run is over." % w["name"])
        del ch["waiting"][key]
        if said == "ok":
            ch["in"][key] = w["text"]
            if w["entry"] is not None and self._watch is not None:
                self._watch.modes[key] = w["entry"]             # its blocks light up by the new program
                self._watch.live.pop(key, None)
                ch["run"]["watched"].modes[key] = w["entry"]
            self._change_note("%s: the new rules are in the running game." % w["name"])
            self._watch_show()
            return
        self._say("Try it: the running game did not take %s: %s" % (key, said))
        if said.startswith("no "):
            ch["why"] = said[3:]
            return self._change_restart(ch)
        self._change_note("%s: the change could not be put in the running game: %s" % (w["name"], said[5:] or said), True)

    def _change_press(self, page, label):
        """Try it was pressed. True: the game is up and a change is on its way in, so it is not started again."""
        ch = self._change_now(page, label)
        if ch is None or self._trial is not None or self._bot_busy() or ch["why"]:
            return False
        return bool(ch["dirty"] or ch["waiting"] or (ch["working"] and ch["base"] is not None))
