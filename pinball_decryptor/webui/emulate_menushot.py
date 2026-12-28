"""The Emulate tab's half of the Service menu tab's "Show the real menu" (PAD-1382), as a mixin.

``menu_shot`` reads one page of the game's own service menu off a hidden, muted run. The run is started just as Start
starts one, so it begins from the boot Start saved (or saves one Start can use), and it is kept waiting for the next
page (:mod:`.menu_run`, PAD-2596). The waiting run is nobody's game: the status poll does not show it, and Start, a
closed app, another project or another maker end it.
"""
import os
import subprocess
import threading
import time

from . import emulate_rig as rig
from .menu_run import FIRST_S, IDLE_S, NEXT_S, MenuRun


class MenuShotMixin:
    _menushot = False           # a page is being read now
    _menu_run = None            # the MenuRun, reading or waiting
    _menu_drop = False          # told to end while a page was being read

    def _menu_up(self):
        return self._menushot or self._menu_run is not None and self._menu_run.alive()

    def menu_shot(self, card, assets, steps, png, game=""):
        """The menu page that *steps* lead to from attract (switch numbers, ``w<s>`` waits; ``menuwalk.py``), of *card*
        with the project's edits, written to *png*. Runs on the caller's worker thread; ``""`` when the picture is
        written, else why not. Refused while this tab has a run up: the rig and the override set are the run's."""
        if self._proc is not None or self._last_up or self._starting or self._preparing is not None or self._menushot:
            return "The emulator is busy: stop it on the Emulate tab, then read the real menu again."
        if self._no_rig() or not rig.rig_available():
            return "This computer has no emulator set up yet (Emulate tab)."
        self._menushot, self._menu_drop = True, False
        try:
            return self._menu_read(card, assets, [str(s) for s in steps], png, game or "game")
        finally:
            self._menushot = False
            if self._menu_drop or self._stopped:
                self._menu_end()

    def _menu_read(self, card, assets, steps, png, game):
        self._last_refusal = ""
        began = time.monotonic()
        if self._stage_fn() is not None and not self._stage_pending(assets):
            return self._last_refusal or "The project's edits could not be prepared for the emulator (see the log)."
        env = self._menu_env(card)
        run = self._menu_run
        if run is not None and run.can_take(self._menu_key(card, assets, env)) and run.ask(rig.wsl_path(png), steps):
            asked = time.monotonic()
            how, why = run.answer(NEXT_S)
            self._menu_said(run)
            if how == "ok":
                self.log("[emulate] Service menu: read a page off the waiting game in %.1f s (%.1f s of it to check the "
                         "project's edits)" % (time.monotonic() - began, asked - began))
                return self._menu_got(png)
            self.log("[emulate] Service menu: the waiting game could not show it (%s): starting it again" % why)
        # the rig is this run's before anything of it is prepared: the modes' runtime is put into it
        self._menu_end()
        from ..core import rigslot
        if rigslot.claim_for_run() is None:
            return "Every emulator rig is in use right now. Try again when one is free."
        self.log("[emulate] Service menu: starting the game to read its real menu (hidden and muted)")
        if not self._rig_layer_up():         # as a Start: the rig's own layer before an install
            return self._last_refusal or "This rig could not be set up for the run."
        extra = self._prepare_overrides(card, assets)
        if extra is None:
            return self._last_refusal or "The project's edits could not be prepared for the emulator (see the log)."
        key = self._menu_key(card, assets, env)
        env = env + list(extra)
        env += self._elog_stage_env(env, card)
        # last, so they win: never a window, a sound or a playfield, and never the boot selector's page
        env += ["PAD_HIDDEN=1", "PAD_VISIBLE=0", "PAD_AUDIO=0", "PAD_PLAYFIELD=0", "PAD_MENUSHOT_GAME=%s" % game,
                "PAD_MENUSHOT_WAIT=%d" % IDLE_S]
        try:
            proc = self._popen(rig.menushot_cmd([rig.wsl_path(card), rig.wsl_path(png)] + steps, env),
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            return "The emulator could not be run: %s" % exc
        run = self._menu_run = MenuRun(proc, key)
        how, why = run.answer(FIRST_S)
        self._menu_said(run)
        if how == "ok":
            return self._menu_got(png)
        self._menu_end()
        return "The emulator could not show the menu: %s" % (why or "no answer")

    def _menu_said(self, run):
        """What the run said about the read, for the log."""
        for line in run.said():
            if "[menuwalk]" in line or "saved boot" in line:
                self.log("[emulate] " + line)

    @staticmethod
    def _menu_got(png):
        if os.path.isfile(png) and os.path.getsize(png):
            return ""
        return "The emulator could not show the menu: its picture did not arrive"

    def _menu_env(self, card):
        """How Start would start *card*: the saved boot fits only a run started the same way."""
        return [e for e in self._launch_env(self._card_env(card))
                if not e.startswith(("PAD_SELECT=1", "PAD_WARM=", "PAD_SPEED="))]

    def _menu_key(self, card, assets, env):
        """What the waiting game is: the card, how it was started, and the project's edits as they are now."""
        from ..core import colour_profile
        from ..plugins.stern import engine as stern_engine
        st = os.stat(card)
        try:
            stock = bool(self.emulate_colour_stock_var.get()) and colour_profile.for_project(assets) is not None
        except Exception:                                # noqa: BLE001
            stock = False
        manifest = stern_engine.read_override_manifest(rig.overrides_dir())
        return (os.path.normcase(os.path.abspath(card)), st.st_size, st.st_mtime, tuple(env),
                os.path.normcase(os.path.abspath(assets)), rig.assets_fingerprint(assets), self._scene_edits_on(),
                tuple(self._leave_out()), stock, rig.preview_modes_reason(manifest, assets))

    def _menu_end(self, wait=None):
        """Stop the waiting run and wait for the rig. Blocking: never on the UI's loop."""
        run, self._menu_run = self._menu_run, None
        if run is None:
            return
        if run.alive() and not (run.end() if wait is None else run.end(wait)):
            try:
                self._run(self._kill_cmd(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
            except (OSError, subprocess.SubprocessError):
                pass

    def menu_run_end(self):
        """The real menu is not wanted any more (unticked, another project or maker): the waiting game goes."""
        if self._menushot:
            self._menu_drop = True
        elif self._menu_run is not None:
            threading.Thread(target=self._menu_end, daemon=True, name="menu-run-end").start()
