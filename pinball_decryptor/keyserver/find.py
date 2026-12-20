"""Find the key's game, from the key server's window (PAD-2219).

The same search as the Emulate tab's Find the key's game (PAD-2216,
webui/emulate_jjp_core.search_key): the key server hands ONE key to this
PC's JJP emulator by its USB port, tries it on each JJP image PAD knows
(PAD's saved settings, read only) and names the key when a game opens.
Each try starts the game hidden and muted (watch.sh, JJP_PROBE=1).  Pressed
again: stop after the image being tried.  A key the search handed over is
given back afterwards, so the network can borrow it again.

JJP only: the key server shares JJP Sentinel keys, nothing else.
"""

import os
import subprocess
import threading
import time

from . import core

NO_RIG = "This PC has no JJP emulator, so the key cannot be tried here."
RIG_OFF = "The emulator is switched off in this session."
NO_IMAGES = ("PAD knows no JJP game images yet. Open one in PAD's Emulate or "
             "Extract tab, then try again.")
NOT_SHARED = ("Share the keys with the network first. The search lends the "
              "key to this PC's emulator the same way.")
OTHER_KEY_IN = ("Another key is in this PC's emulator now. Take it back "
                "first, so the search tries this key.")
OTHER_SEARCH = "Another key is being searched. Stop that search first."
GONE = "That key is not plugged in any more."
STOPPING = "Stopping after this image…"
NO_USBIPD = ("usbipd-win is not installed, so the key cannot be lent to the "
             "emulator.")


def _jjp():
    from ..webui import emulate_jjp_core
    return emulate_jjp_core


def _run(cmd, timeout=60):
    """(exit code, what it printed), never a window."""
    out = subprocess.run(cmd, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         timeout=timeout, creationflags=core._CREATE_FLAGS)
    return out.returncode, out.stdout.decode("utf-8", "replace").strip()


def rig_off():
    return os.environ.get("PAD_UI_NO_RIG", "") not in ("", "0")


class KeySearch:
    """One search at a time, for one key.  The window reads ``message``,
    ``instance`` and ``stopping``; ``log`` keeps what happened."""

    WAIT = 30                       # seconds for an attached key to show

    def __init__(self, directory, run=_run, visible=None, settings=None,
                 probe=None):
        self._dir = directory
        self._run = run
        self._visible = visible
        self._settings = settings
        self._probe = probe
        self.instance = None
        self.stopping = False
        self.message = ""
        self.log = []
        self._thread = None
        self._lent = None           # the key this search handed over

    # -- what the window shows
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def searching(self, instance):
        return self.running() and self.instance == instance

    def _note(self, line):
        self.log.append(time.strftime("%H:%M:%S ") + line)
        del self.log[:-300]

    def _say(self, msg, bad=False):
        self.message = msg

    def close(self):
        """The key server is quitting: stop, and give back a key the search
        handed over, so the network can borrow it again."""
        self.stopping = True
        key, self._lent = self._lent, None
        if key is not None:
            self._give_back(key)

    # -- the press
    def press(self, instance):
        """Start the search for *instance*, or stop it when it is running.
        Returns what to show at once."""
        if self.running():
            if self.instance != instance:
                return OTHER_SEARCH
            self.stopping = True
            self.message = STOPPING
            return STOPPING
        why = self.refusal(instance)
        if why:
            self.message = why
            return why
        key = self._key(instance)
        st = self._read_settings()
        todo = self.candidates(key, st)
        if not todo:
            self.message = NO_IMAGES
            return NO_IMAGES
        self.instance, self.stopping = instance, False
        said = self.message = "Handing the key to the emulator…"
        self._note("Finding the game of the key in USB port %s: %d image(s) "
                   "to try: %s." % (key.busid, len(todo),
                                    ", ".join(t[1] for t in todo)))
        self._thread = threading.Thread(
            target=self._work, args=(key, todo, st), daemon=True,
            name="pad-keyserver-find")
        self._thread.start()
        return said

    def _key(self, instance):
        for k in self._dir.keys:
            if k.instance == instance:
                return k
        return None

    def _here(self, key):
        return bool(key.client) and core.is_this_pc(key.client,
                                                    self._dir._local)

    def refusal(self, instance):
        """Why the key cannot be searched now, in words, else ""."""
        jjp = _jjp()
        key = self._key(instance)
        if key is None:
            return GONE
        if rig_off():
            return RIG_OFF
        if not jjp.rig_available():
            return NO_RIG
        if key.client and not self._here(key):
            return ("The key is in use by %s. Take it back first."
                    % self._dir.user(key))
        if not key.shared:
            return NOT_SHARED
        if any(self._here(k) for k in self._dir.keys if k is not key):
            return OTHER_KEY_IN
        return ""

    def _read_settings(self):
        st = self._settings() if self._settings else _jjp().pad_settings()
        return st if isinstance(st, dict) else {}

    def candidates(self, key, settings):
        """The images to try, the game the key is named for first."""
        jjp = _jjp()
        guesses = []
        if key.game:
            guesses.append(jjp.title_of(core.display(key.game))[0])
        return jjp.probe_candidates("", jjp.image_history(settings), guesses)

    # -- the search
    def _work(self, key, todo, st):
        jjp = _jjp()
        attached = False
        try:
            attached = self._hand_over(key)
            if attached is None:
                return
            if attached:
                self._lent = key
            probe = self._probe or (lambda iso, display: jjp.probe_image(
                iso, jjp.stream_run, on_line=self._rig_line))
            res = jjp.search_key(
                todo, probe, self._say, self._note, lambda: self.stopping,
                known=lambda kid: jjp.known_key(st.get("jjp_key_ids"), kid))
            if res["kind"] == "found":
                self._dir.set_game(key.instance, core.game_of(res["display"]))
                self._note("The key in USB port %s opens %s (%s)."
                           % (key.busid, res["display"], res["iso"]))
                self.message = "This key opens %s." % res["display"]
        except Exception as exc:                           # noqa: BLE001
            self._note("The search failed: %s" % exc)
            self.message = "The search stopped: %s" % exc
        finally:
            if attached and self._lent is key:
                self._lent = None
                self._give_back(key)
            try:
                self._dir.refresh()
            except Exception:                              # noqa: BLE001
                pass
            self.stopping = False

    def _rig_line(self, line):
        if line.startswith(("PROBE:", "KEYID:", "== ")):
            self._note("rig: " + line)

    def _hand_over(self, key):
        """Lend *key* to this PC's WSL and wait until it shows there.  True
        when this search attached it, False when it was there already, None
        (with a message) when it could not be handed over."""
        jjp = _jjp()
        try:                        # usbipd needs a running WSL 2
            self._run(jjp.remote_head() + ["--", "true"], 60)
        except Exception:                                  # noqa: BLE001
            pass
        if self._here(key):
            self._note("The key is in this PC's emulator already.")
            return False
        cmd = jjp.attach_busid_cmd(key.busid)
        if not cmd:
            self.message = NO_USBIPD
            return None
        try:
            rc, out = self._run(cmd, 60)
        except Exception as exc:                           # noqa: BLE001
            rc, out = 1, str(exc)
        if rc != 0 and jjp.attach_verdict(out) != "already":
            self._note("usbipd said: " + " ".join(out.split())[:300])
            self.message = ("The key could not be handed to the emulator. %s"
                            % " ".join(out.split())[:200])
            return None
        visible = self._visible or jjp.key_in_wsl
        for _ in range(self.WAIT):
            if visible():
                self._note("The key in USB port %s is in the emulator."
                           % key.busid)
                return True
            time.sleep(1)
        self.message = ("The key did not show up in the emulator. Unplug it, "
                        "plug it in again and try again.")
        self._give_back(key)
        return None

    def _give_back(self, key):
        cmd = _jjp().detach_busid_cmd(key.busid)
        if not cmd:
            return
        try:
            rc, out = self._run(cmd, 60)
        except Exception as exc:                           # noqa: BLE001
            rc, out = 1, str(exc)
        self._note("Gave the key in USB port %s back%s." % (
            key.busid, "" if rc == 0 else ": " + " ".join(out.split())[:200]))
