"""The Emulate tab's half of the Service menu tab's "Show the real menu" (PAD-1382), as a mixin.

``menu_shot`` reads one page of the game's own service menu off a hidden, muted run. The run is started just as Start
starts one, so it begins from the boot Start saved (or saves one Start can use), and it is kept waiting for the next
page (:mod:`.menu_run`, PAD-2596). The waiting run is nobody's game: the status poll does not show it, and Start, a
closed app, another project or another maker end it.
"""
import json
import os
import subprocess
import sys
import threading
import time

from . import emulate_rig as rig
from .menu_run import FIRST_S, IDLE_S, NEXT_S, MenuRun


def _s3_manifest():
    """What the prepared Spike 3 edits were built from (``_s3_prepare_overrides``), or None."""
    from ..plugins.stern import spike3_write
    try:
        with open(os.path.join(rig.spike3_overrides_dir(), spike3_write.SET_MANIFEST), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


class MenuShotMixin:
    _menushot = False           # a page is being read now
    _menu_run = None            # the MenuRun, reading or waiting
    _menu_drop = False          # told to end while a page was being read
    _menu_s3 = None             # the rig slot it is on, when it is a Spike 3 run

    def _menu_up(self):
        return self._menushot or self._menu_run is not None and self._menu_run.alive()

    def menu_shot(self, card, assets, steps, png, game="", spike3=False):
        """The menu page that *steps* lead to from attract (switch numbers, ``w<s>`` waits; ``menuwalk.py``), of *card*
        with the project's edits, written to *png*. Runs on the caller's worker thread; ``""`` when the picture is
        written, else why not. Refused while this tab has a run up: the rig and the override set are the run's.
        *spike3*: a Spike 3 card, whose *steps* are the page's name and the row's (``s3menuwalk.py``, PAD-2627)."""
        if self._proc is not None or self._last_up or self._starting or self._preparing is not None or self._menushot:
            return "The emulator is busy: stop it on the Emulate tab, then read the real menu again."
        # parity: dispatch, each era has its own rig
        if self._no_rig() or not (rig.spike3_rig_present() if spike3 else rig.rig_available()):
            return "This computer has no emulator set up yet (Emulate tab)."
        self._menushot, self._menu_drop = True, False
        try:
            # parity: dispatch, each era has its own rig
            read = self._menu_read3 if spike3 else self._menu_read
            return read(card, assets, [str(s) for s in steps], png, game or "game")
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
        got = self._menu_again(self._menu_key(card, assets, env), png, steps, began)
        if got is not None:
            return got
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

    def _menu_again(self, key, png, steps, began):
        """The page off the waiting game, as menu_shot answers; None when that game cannot give it."""
        run = self._menu_run
        if run is None or not run.can_take(key) or not run.ask(rig.wsl_path(png), steps):
            return None
        asked = time.monotonic()
        how, why = run.answer(NEXT_S)
        self._menu_said(run)
        if how == "ok":
            self.log("[emulate] Service menu: read a page off the waiting game in %.1f s (%.1f s of it to check the "
                     "project's edits)" % (time.monotonic() - began, asked - began))
            return self._menu_got(png)
        if how == "none":
            return why
        self.log("[emulate] Service menu: the waiting game could not show it (%s): starting it again" % why)
        return None

    def _menu_read3(self, card, assets, steps, png, _game):
        """:meth:`_menu_read` on the Spike 3 rig, prepared as ``_start_spike3`` prepares a Start (PAD-2627)."""
        self._last_refusal = ""
        began = time.monotonic()
        if self._stage_fn() is not None and not self._stage_pending(assets):
            return self._last_refusal or "The project's edits could not be prepared for the emulator (see the log)."
        got = self._menu_again(self._menu_key(card, assets, (), spike3=True), png, steps, began)
        if got is not None:
            return got
        self._menu_end()
        why = self._menu_rig3()
        if why:
            return why
        from ..core import rigslot
        slot = rigslot.claim_for_run()
        if slot is None:
            return "Every emulator rig is in use right now. Try again when one is free."
        slot = slot or 1                    # 0 = no ticket: the first slot, as Start
        self.log("[emulate] Service menu: starting the game to read its real menu (hidden and muted)")
        extra = self._s3_prepare_overrides(card, assets)
        if extra is None:
            rigslot.release_claimed()
            return self._last_refusal or "The project's edits could not be prepared for the emulator (see the log)."
        cmd = rig.spike3_menushot_cmd(card, slot, png, steps[0], steps[1], wait=IDLE_S, audio=not rigslot.muted(),
                                      keyfile=rig.spike3_keyfile(card, project=assets), mode_so=extra[0],
                                      mode_files=extra[1], soundlog=self._elog_stage3(card))
        key = self._menu_key(card, assets, (), spike3=True)
        try:
            proc = self._popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            rigslot.release_claimed()
            return "The emulator could not be run: %s" % exc
        self._menu_s3 = slot
        run = self._menu_run = MenuRun(proc, key)
        how, why = run.answer(FIRST_S)
        self._menu_said(run)
        if how == "ok":
            return self._menu_got(png)
        if how == "none":
            return why
        self._menu_end()
        return "The emulator could not show the menu: %s" % (why or "no answer")

    def _menu_rig3(self):
        """"" when this PC can run a Spike 3 card, else why not. Start sets the rig up; this only looks."""
        cmd = rig.spike3_check_cmd()
        if cmd is None:
            return "This computer has no Spike 3 emulator set up yet (Emulate tab)."
        if sys.platform == "win32":         # a WSL restart detaches the store of cards already decrypted
            from ..core import runtime
            self._reattach_card_store(runtime.wsl_distro())
        try:
            out = self._run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            return "The Spike 3 emulator could not be checked: %s" % exc
        ok, what = rig.parse_s3check(out.stdout.decode("utf-8", "replace"))
        if ok is True:
            return ""
        return ("The Spike 3 emulator is not set up on this computer yet%s. Press Start on the Emulate tab once with "
                "this card: that sets it up." % (" (%s)" % what if what else ""))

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

    def _menu_key(self, card, assets, env, spike3=False):
        """What the waiting game is: the card, how it was started, and the project's edits as they are now."""
        from ..core import colour_profile
        from ..plugins.stern import engine as stern_engine
        st = os.stat(card)
        try:
            stock = bool(self.emulate_colour_stock_var.get()) and colour_profile.for_project(assets) is not None
        except Exception:                                # noqa: BLE001
            stock = False
        # parity: dispatch, each era keeps its prepared edits in its own folder
        manifest = (_s3_manifest() if spike3
                    else stern_engine.read_override_manifest(rig.overrides_dir()))
        return (os.path.normcase(os.path.abspath(card)), st.st_size, st.st_mtime, tuple(env),
                os.path.normcase(os.path.abspath(assets)), rig.assets_fingerprint(assets), self._scene_edits_on(),
                tuple(self._leave_out()), stock, rig.preview_modes_reason(manifest, assets))

    def _menu_end(self, wait=None):
        """Stop the waiting run and wait for the rig. Blocking: never on the UI's loop."""
        run, self._menu_run = self._menu_run, None
        s3, self._menu_s3 = self._menu_s3, None
        if run is None:
            return
        if run.alive() and not (run.end() if wait is None else run.end(wait)):
            try:
                self._run(self._kill_cmd() if s3 is None    # parity: dispatch, each era has its own stop command
                          else rig.spike3_stop_cmd(s3), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
            except (OSError, subprocess.SubprocessError):
                pass

    def menu_run_end(self):
        """The real menu is not wanted any more (unticked, another project or maker): the waiting game goes."""
        if self._menushot:
            self._menu_drop = True
        elif self._menu_run is not None:
            threading.Thread(target=self._menu_end, daemon=True, name="menu-run-end").start()
