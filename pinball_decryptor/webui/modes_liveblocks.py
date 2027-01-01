"""A changed Blocks mode put into the game that is running (PAD-2704).

Try it builds the blocks modes so that one of them can be changed while the game runs. A save in the block editor then
compiles that one mode by itself (under a second) and hands it to the game, which takes it between two frames, or, when
the mode is running, as soon as its run is over. What the card itself carries for the mode (a clip, a screen, music)
cannot change that way: the page says which part it was, and Try it stops the game and starts it again.

What can go in is :mod:`pinball_decryptor.plugins.stern.live_blocks`; the game's half is ``lswap_tick`` in
``tools/spike2_emu/modes/sdk/pad_mode_runtime.c`` and ``modes/tryit.sh live``, on Spike 3 ``tools/spike3_emu/s3live.py``."""
import hashlib
import os
import shutil
import threading
import time

from ..plugins.stern import block_modes as BM
from ..plugins.stern import code_modes as CM
from ..plugins.stern import live_blocks as LB
from ..plugins.stern import mode_tryit as MT

#: how often a change that waits (for the mode's run to end, or for the game to finish starting) is asked about
ASK_S = 2.0
#: how long a restart waits for the emulator to be down
DOWN_S = 90
#: build_mode.sh's words when the running game lacks something the changed mode needs
LACKS = "were built without:"


def _digest(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ""


class LiveBlocksMixin:
    """Mixed into :class:`.tabs.modes.ModesTab` beside Try it."""

    def _init_liveblocks(self):
        self._lb_lock = threading.Lock()
        self._lb_built = None               # what the last build had, until its run is made (_live_blocks_take)
        self._lb_s3 = None                  # PAD-2746: a Spike 3 run's record (it has no _tryit_live: nothing else reloads there)
        self._lb_why = ""                   # why the next Try it starts the game again, for its first line

    # ---- the build ----------------------------------------------------------------------
    def _live_blocks_begin(self, project):
        """A build begins: what it has of each mode is noted first, so an edit made meanwhile is still a change."""
        snaps, sources = {}, {}
        for slug, path in MT.code_mode_sources(project):
            if BM.is_blocks(project, slug):
                try:
                    snaps[slug] = LB.snapshot(project, slug)
                except (OSError, ValueError):
                    pass
            else:
                sources[slug] = _digest(path)
        self._lb_built = {"object": None, "snaps": snaps, "sources": sources, "built": [*snaps, *sources], "has": {}, "arch": "arm",
                          "serial": 0, "dirty": [], "working": False, "restart": {}, "waiting": {}, "early": set(), "retry": 0.0}

    def _live_blocks_built(self, base_object, modes, arch="arm"):
        """The build, made for changes while the game runs, is in *base_object*, with these programs in it."""
        if self._lb_built is not None:
            self._lb_built.update(object=base_object, arch=arch, has={s: m["program"] for s, m in modes.items()})

    def _live_blocks_take(self, watch):
        """The record of the run being started: the build's, or None when it cannot be changed while it runs. A trial's
        game (PAD-2665) keeps the values it was started with: the saved mode must not go in over them."""
        built, self._lb_built = self._lb_built, None
        return built if watch and built and built["object"] and self._trial is None else None

    # ---- the run ------------------------------------------------------------------------
    def _live_run(self):
        """The record of the run that is up, on either rig; None when nothing runs that could take a change."""
        live = self._lb_s3
        if live is None:                            # parity: dispatch, a Spike 3 run keeps a record of its own
            return self._tryit_live_now()
        return live if self._s3_slot() is not None and self._running_fn() else None

    def _live_cmd(self, act, *args):
        """The command that hands a change to the running game, or asks what became of one."""
        slot = self._s3_slot() if self._lb_s3 is not None else None
        if slot is not None:                        # parity: dispatch, each era has its own helper
            from .emulate_rig import spike3_live_cmd
            return spike3_live_cmd(slot, act, *args)
        root = act == "live" and self._as_root()
        return (self._rig_cmd_root if root else self._rig_cmd)("modes/tryit.sh", act, *args)

    # ---- a saved change -----------------------------------------------------------------
    def _live_blocks_saved(self, project, slug):
        """The block editor saved *slug*: into the running game with it, when Try it's run has this project's modes."""
        live = self._live_run()
        lb = (live or {}).get("blocks")
        if not lb or live.get("project") != project:
            return False
        self._live_blocks_kick(live, slug)
        return True

    def _live_blocks_kick(self, live, *slugs):
        lb = live["blocks"]
        with self._lb_lock:
            for s in slugs:
                if s not in lb["dirty"]:
                    lb["dirty"].append(s)
            if lb["working"] or not lb["dirty"] or self._bot_busy() or self._bot_elsewhere():     # the bot's plays are all of one program
                return
            lb["working"] = True
        threading.Thread(target=self._live_blocks_work, args=(live,), daemon=True, name="modes-liveblocks").start()

    def _live_blocks_work(self, live):
        lb, later = live["blocks"], []
        while True:
            with self._lb_lock:
                if not lb["dirty"] or self._live_run() is not live or self._bot_busy() or self._bot_elsewhere():
                    lb["dirty"] = later + [s for s in lb["dirty"] if s not in later]
                    lb["retry"] = time.monotonic() + ASK_S
                    lb["working"] = False
                    return
                slug = lb["dirty"].pop(0)
            try:
                if self._live_blocks_one(live, lb, slug) == "later":
                    later.append(slug)
            except Exception as e:                          # noqa: BLE001 - said, never raised in a thread
                self._tryit_note("%s: the change could not be put in the running game: %s" % (slug, e))

    def _live_blocks_one(self, live, lb, slug):
        project = live["project"]
        try:
            now = LB.snapshot(project, slug)
        except (OSError, ValueError) as e:
            self._tryit_note("%s: the change could not be read: %s" % (slug, e))
            return None
        name = now["program"].get("name") or slug
        if slug not in lb["waiting"] and now["program"] == lb["has"].get(slug):
            if lb["restart"].pop(slug, None):
                self._tryit_note("%s is as the running game has it again." % name)
            return None
        why = LB.why_restart(lb["snaps"].get(slug), now, lb["built"])
        if why:
            return self._live_blocks_needs_restart(lb, slug, name, why)
        lb["restart"].pop(slug, None)
        if slug in lb["early"]:                             # not built again until the game can take it
            ok, out = self._run(self._live_cmd("liveready"), timeout=30)
            if not ok and "@@busy" in out:
                return "later"
        from ..plugins.stern import block_watch as SBW
        sources, modes = SBW.watched_sources(project, [(slug, CM.source_path(project, slug))], self._tryit_base,
                                             under="live")
        if slug not in modes:
            return self._live_blocks_needs_restart(lb, slug, name, "its blocks could not be read")
        lb["serial"] += 1
        serial = lb["serial"]
        made = os.path.join(self._tryit_push_dir(live), "live_%s_%d.so" % (slug, serial))
        ok, out = self._run(self.compile_cmd(made, sources, arch=lb["arch"], live_base=lb["object"]), timeout=120)
        if not ok:
            if LACKS in out:
                return self._live_blocks_needs_restart(
                    lb, slug, name, "it uses something the running game was built without")
            self._tryit_note("%s: the change did not build, so the running game keeps the old rules: %s"
                             % (name, out[-300:]))
            return None
        ok, out = self._run(self._live_cmd("live", self._linux_path(made), slug, str(serial)), timeout=60)
        try:
            os.remove(made)
        except OSError:
            pass
        if not ok and "@@busy" in out:
            if slug not in lb["early"]:
                lb["early"].add(slug)
                self._tryit_note("%s: the change goes in once the game has started." % name)
            return "later"
        lb["early"].discard(slug)
        if not ok:
            self._tryit_note("%s: the change could not be put in the running game: %s" % (name, out.strip()[-300:]))
            return None
        lb["waiting"][slug] = {"serial": serial, "program": now["program"], "watch": modes[slug], "name": name}
        self._live_blocks_answer(live, slug, out)
        return None

    def _live_blocks_needs_restart(self, lb, slug, name, why):
        lb["restart"][slug] = (name, why)
        lb["waiting"].pop(slug, None)
        self._tryit_note("%s: this change needs the game to start again, because %s. Press Try it to do that."
                         % (name, why))

    def _live_blocks_answer(self, live, slug, out):
        """What the game said of the change it was handed (``@@live ...``)."""
        lb = live["blocks"]
        w = lb["waiting"].get(slug)
        said = out.rsplit("@@live ", 1)[-1].strip() if "@@live " in out else "quiet"
        if w is None:
            return
        if said == "ok":
            lb["waiting"].pop(slug, None)
            lb["has"][slug] = w["program"]
            # another dict: the helper that lights the running blocks starts again with this mode's new ones
            live["watch"] = dict(live.get("watch") or {}, **{slug: w["watch"]})
            if live is self._lb_s3:
                self._watch_s3 = live["watch"]
            self._tryit_note("%s: the new rules are in the running game." % w["name"])
        elif said.startswith("no"):
            lb["waiting"].pop(slug, None)
            self._say("Try it: the running game did not take %s: %s" % (slug, said[3:]))
            self._live_blocks_needs_restart(lb, slug, w["name"], "the running game could not take the new rules")
        elif said != w.get("said"):
            w["said"] = said
            self._tryit_note(("%s: the new rules go in as soon as its run is over." if said == "wait" else
                              "%s: the new rules are on their way into the game.") % w["name"])

    def _live_blocks_tick(self, came_up=False):
        """Each tick of a live run: what waits is asked about, and an edit made while the game was starting goes in."""
        live = self._live_run()
        lb = (live or {}).get("blocks")
        if not lb:
            return
        if came_up:
            self._live_blocks_kick(live, *lb["snaps"])
            return
        if lb["working"] or time.monotonic() < lb["retry"]:
            return
        if lb["dirty"]:
            self._live_blocks_kick(live)
        elif lb["waiting"]:
            with self._lb_lock:
                lb["working"] = True
            threading.Thread(target=self._live_blocks_ask, args=(live,), daemon=True, name="modes-liveblocks").start()

    def _live_blocks_ask(self, live):
        lb = live["blocks"]
        try:
            for slug, w in list(lb["waiting"].items()):
                ok, out = self._run(self._live_cmd("livesaid", slug, str(w["serial"])), timeout=30)
                if ok and self._live_run() is live:
                    self._live_blocks_answer(live, slug, out)
        finally:
            with self._lb_lock:
                lb["retry"] = time.monotonic() + ASK_S
                lb["working"] = False
        if lb["dirty"]:
            self._live_blocks_kick(live)

    # ---- Try it pressed while the game runs ----------------------------------------------
    def _live_blocks_press(self, project):
        """True when a change is on its way in, or the game is being started again for one that cannot go in."""
        live = self._live_run()
        lb = (live or {}).get("blocks")
        if not lb or live.get("project") != project:
            return False
        why = [("%s: %s" % w) for w in lb["restart"].values()]
        now = dict(MT.code_mode_sources(project))
        why += ["%s is new" % s for s in now if s not in lb["built"]]
        why += ["%s is no longer in the project" % s for s in lb["built"] if s not in now]
        why += ["%s is written in C, and its C changed" % s for s, d in lb["sources"].items()
                if s in now and _digest(now[s]) != d]
        if why:
            return self._live_blocks_restart(why[0])
        changed = [s for s in lb["snaps"] if s in now and self._live_blocks_changed(project, lb, s)]
        if changed:
            self._live_blocks_kick(live, *changed)
        return bool(changed or lb["working"] or lb["waiting"])

    @staticmethod
    def _live_blocks_changed(project, lb, slug):
        try:
            return slug not in lb["waiting"] and BM.load(project, slug) != lb["has"].get(slug)
        except (OSError, ValueError):
            return False

    def _live_blocks_restart(self, why):
        emu = self._emu()
        stop = getattr(emu, "stop", None)
        if not callable(stop):
            return False
        self._lb_why = why
        self._tryit_note("Starting the game again. %s." % why)

        def work():
            end = time.monotonic() + DOWN_S
            while time.monotonic() < end:
                time.sleep(0.3)
                state = self._emulate_state() or {}
                if not state.get("up") and not state.get("busy"):
                    self.ctx.loop.post(self.on_try)
                    return
            self._tryit_note("The game did not stop. Stop it on the Emulate tab, then press Try it.")
        stop()
        threading.Thread(target=work, daemon=True, name="modes-restart").start()
        return True


def keep_base(stage, base):
    """The object the game is started with, kept out of the stage (a later build clears that): its path."""
    kept = os.path.join(base, "live_base.so")
    shutil.copyfile(os.path.join(stage, MT.OBJECT_NAME), kept)
    return kept
