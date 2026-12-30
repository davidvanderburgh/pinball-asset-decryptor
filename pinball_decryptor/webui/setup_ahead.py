"""PAD-2706: a rig's one-time download begins when a game is picked, not at Start.

American Pinball's games need a Python, and Predator needs sound and video libraries, that are
downloaded once (``tools/ap_emu/setup.sh``, ``tools/pb_emu/setup.sh``).  Picking the game's file on
the Emulate tab starts that download, so it is under way or done by the time Start is pressed.

The scripts hold one lock (``tools/ap_emu/condaenv.sh``): a Start pressed meanwhile waits for the
same download, it never begins a second one.  Canceling that Start leaves the download going.

A tab mixes this in, sets ``AHEAD_WHAT``, answers ``_ahead_allowed`` and ``_ahead_cmd``, calls
``_ahead_pick()`` when a file is picked and passes its setup notice through ``_ahead_notice``.
"""

import re
import threading

#: what condaenv.sh's cenv_say prints
_MOVED = re.compile(r"downloaded (\d+) of (\d+) MB")


class SetupAheadMixin:
    AHEAD_WHAT = ""             # "the Python the games run on"

    _ahead_wanted = False       # a file was picked; not begun yet
    _ahead_on = False
    _ahead_at = ""

    def _ahead_allowed(self):
        """Is this a PC where the rig's set-up can run now?"""
        raise NotImplementedError

    def _ahead_cmd(self):
        raise NotImplementedError

    def _ahead_pick(self):
        """A game's file was picked."""
        self._ahead_wanted = True
        self._ahead_maybe(self._info)

    def _ahead_maybe(self, info):
        """Begin when a pick asked for it and the rig says it is not set up.  Called with every
        status: a pick made before the first one waits for it."""
        info = info or {}
        if not self._ahead_wanted or self._ahead_on or info.get("wsl") != "1":
            return False
        if info.get("ready") != "0":
            if info.get("ready") == "1":
                self._ahead_wanted = False
            return False
        # not into the PC's own Linux when the app's is still to come: Set up does both
        if info.get("_rt") != "ready" or self._busy or self._setting_up or not self._ahead_allowed():
            return False
        self._ahead_wanted = False
        self._ahead_on = True
        self._ahead_at = ""
        threading.Thread(target=self._ahead_work, daemon=True, name="pad-setup-ahead").start()
        return True

    def _ahead_env(self):
        """For Start's command: it waits for the download without repeating its lines."""
        return ["CENV_QUIET=1"] if self._ahead_on else []

    def _ahead_line(self, line):
        m = _MOVED.search(line)
        if m:
            self._ahead_at = " (%s of %s MB)" % m.groups()
            self._post(self._ahead_show)

    def _ahead_show(self):
        msg, btn = self._ahead_notice("", False)
        if msg and self._ahead_on:
            self.set(setup_msg=msg, setup_btn=btn)

    def _ahead_work(self):
        rc = 1
        try:
            self._log("%sgetting ready for the first Start: downloading %s (once)…"
                      % (self.LOG_PREFIX, self.AHEAD_WHAT))
            rc = self._run_streaming(self._ahead_cmd(), timeout=3600, on_line=self._ahead_line)
        except Exception as exc:                           # noqa: BLE001
            self._log("%sthe download stopped: %s" % (self.LOG_PREFIX, exc))
        ok = rc == 0
        self._log(self.LOG_PREFIX + (
            "the emulator is set up." if ok else
            "the download did not finish. Start goes on with it."))

        def done():
            self._ahead_on = False
            self._poll_now()
        self._post(done)

    def _ahead_notice(self, msg, btn):
        """The tab's setup notice, or what the download is doing while it runs."""
        if not self._ahead_on:
            return msg, btn
        return ("Getting the emulator ready: downloading %s%s. You can press Start "
                "now: the game starts when the download is done."
                % (self.AHEAD_WHAT, self._ahead_at), False)
