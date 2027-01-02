"""Emulate SAM tab (PAD-2512): play a Stern SAM game (2006 to 2014) on this computer, or a
Whitestar one (1999 to 2006, PAD-2809), a Sega one or a Data East one (PAD-2812).

The game runs in PinMAME in a process of its own (``webui/emulate_sam_core.Player``).  The
display is on the tab itself: it is a small dot matrix, and the play keys then go to the
page that has the focus.

Exports ``sam_emulate_file_var`` (the run logic saves it per project) and answers
``emulate_shutdown`` (the app-quit fan-out).
"""

import json
import os
import threading

from .. import compat
from .. import emulate_sam_core as sam
from ..emulate_jjp_common import RigTabMixin, rig_off
from ..emulate_playlog import Keep
from ..gamepad_inapp import SAM_COILS, WHITESTAR_COILS, InApp, SamGame
from .base import TabService, rpc

def _rom_zip(maker, volume, which=""):
    """What the tab says for a maker whose game is a zip of its ROMs."""
    return {
        "log": maker.replace("Stern ", "") + ": ",
        "intro": ("Play a %s game%s on this computer, from its ROM zip.\n"
                  "The display is below, and the keyboard is the machine's buttons." % (maker, which)),
        "file_label": "ROM zip",
        "file_hint": "the game's ROM zip",
        "file_tip": ("A zip with all of the game's ROM files in it. The original or one you built here. "
                     "The file is only read."),
        "sound_tip": "Changes the game's sound while it plays." + volume,
        "pick": "Pick the game's ROM zip first.",
        "browse": ("Select a %s game" % maker, [("%s game" % maker, "*.zip"), ("All files", "*.*")]),
    }


#: what the tab says, by Stern's era or the maker it is shown for
TEXTS = {
    "sam": {
        "log": "SAM: ",
        "intro": ("Play a Stern SAM game on this computer, from its code file.\n"
                  "The display is below, and the keyboard is the machine's buttons."),
        "file_label": "Code file",
        "file_hint": "the game's code file (.bin)",
        "file_tip": ("The game's code file (.bin), or a zip with it inside. One from Stern or one you built "
                     "here. The file is only read."),
        "sound_tip": ("Changes the game's sound while it plays. The game's own volume is in its "
                      "service menu."),
        "pick": "Pick the game's code file first (.bin).",
        "browse": ("Select a Stern SAM game", [("Stern SAM game", "*.bin *.ebi *.zip"), ("All files", "*.*")]),
    },
    "whitestar": _rom_zip("Stern Whitestar", " The Red and Green buttons set the game's own volume."),
    "sega": _rom_zip("Sega", ""),
    "data_east": _rom_zip("Data East", "", " with a dot matrix display"),
}
STARTING = "Starting the game…"
WAITING = ("Waiting for the game to start. Some games check their mechanisms for about 40 seconds first. "
           "Add a coin if it has no credits.")

#: the page's key names -> what they press: a button PinMAME reads, or a switch number
KEYS = {
    "1": ("key", "start"), "5": ("key", "coin"), "t": ("key", "tilt"), "c": ("key", "door"),
    "Return": ("key", "select"), "KP_Enter": ("key", "select"), "BackSpace": ("key", "back"),
    "minus": ("key", "minus"), "equal": ("key", "plus"),
    "Left": ("switch", 84), "Right": ("switch", 82), "Up": ("both", 0),
}
#: the switches PinMAME reads as buttons on a SAM board, by the name in the game's own switch table
BUTTON_ROWS = {"START BUTTON": "start", "TOURNAMENT START": "tournament"}


class EmulateSAMTab(RigTabMixin, TabService):
    ns = "emulate_sam"
    key = "Emulate SAM"
    label = "Emulate"
    group = "Play"
    icon = "emulate"
    exports = ("sam_emulate_file_var",)

    @property
    def LOG_PREFIX(self):
        return TEXTS[self._era]["log"]

    PHASES = sam.PHASES
    PLAYLOG = "stern:play_names_sam"                # PAD-2754: the Sound and video log
    PLAYLOG_CLIPS = False                           # its animations are drawn from the game file: no clips to list

    def __init__(self, window):
        super().__init__(window)
        self.sam_emulate_file_var = self.var("file")
        self._init_rig_state()
        self._player = None
        self._door = False              # C opens the coin door and C again shuts it
        self._down = set()              # what the page holds down now
        self._texts("sam")
        self.set(board="sam", go_label="Start game",
                 go_enabled=True, go_busy=False, up=False, starting=False, game="", hint="",
                 state_label="Not running", tone="", note="", switches=[], trough=[], lane=0, door=False)
        self._pad_init()

    # -- hooks -------------------------------------------------------------
    def _rig_ready(self):
        return sam.platform_ok()

    def _poll_wanted(self):
        return False                    # the player tells us, nothing to ask

    def _check_pinmame(self):
        self.set(note="" if sam.has_pinmame() else sam.missing_text())

    def _texts(self, era):
        self._era = era if era in TEXTS else "sam"
        text = TEXTS[self._era]
        self.set(**{k: text[k] for k in ("intro", "file_label", "file_hint", "file_tip", "sound_tip")})

    def on_manufacturer(self, mfr):
        self._texts(getattr(mfr, "current_era", "") or getattr(mfr, "key", ""))
        self._pad_sync()
        if not getattr(self, "_visible", False):
            self._restore_default_phases()

    def on_show(self):
        self._pad_sync()
        self._show_own_phases()
        self._reload_volume()
        self._check_pinmame()
        self._footer_from_info()

    def on_hide(self):
        self._let_go()
        self._pad_sync()

    def on_close(self):
        self._stopped = True
        self._pad_stop()

    def _footer_from_info(self):
        if self._last_up:
            self._footer_now("run", None, "Game running")
        elif not self._busy:
            self._footer_now("idle")

    # -- the file ----------------------------------------------------------
    def _picked(self):
        """The file on the Extract tab, when it is one this tab plays."""
        card = getattr(self.window, "extract_input_var", None)
        try:
            path = (card.get() or "").strip() if card is not None else ""
        except Exception:                                  # noqa: BLE001
            return ""
        return path if sam.is_sam_name(path) else ""

    def file_path(self):
        return (self.sam_emulate_file_var.get() or "").strip() or self._picked()

    def use_game(self, path):
        self.sam_emulate_file_var.set(path)

    @rpc
    def browse(self):
        title, kinds = TEXTS[self._era]["browse"]
        path = self.window.ask_open(
            "sam_emulate_file", title, kinds,
            initialdir=self.window._initialdir_for(self.file_path()))
        if path:
            self.sam_emulate_file_var.set(os.path.normpath(path))
        return path or ""

    # -- start / stop ------------------------------------------------------
    @rpc
    def toggle(self):
        if self._go_busy:
            return False
        if self._player is not None:
            self._stop_async()
        else:
            self._start_async()
        return True

    def _start_async(self):
        path = self.file_path()
        if not path:
            compat.messagebox.showinfo("Emulate", TEXTS[self._era]["pick"])
            return
        if not os.path.isfile(path):
            compat.messagebox.showinfo("Emulate", "There is no file at\n%s" % path)
            return
        if self._refuse_off():
            return
        self._busy = self._started_here = True
        self._door = False
        self._down.clear()
        self.set(up=False, starting=True, go_label="Stop game", state_label="Starting", tone="",
                 hint=STARTING, game="", switches=[], door=False)
        self._footer_now("boot", None, "Starting the game")
        self._log(self.LOG_PREFIX + "starting %s" % os.path.basename(path))
        self._plog_new_run()
        self._heard = Keep(None, self._plog_file())
        try:
            self._player = sam.Player(path, lambda who, kind, d: self._post(self._on_event, who, kind, d),
                                      play_log=bool(self.PLAYLOG))
        except OSError as e:
            self._player = None
            self._ended("The game couldn't start: %s" % e)

    def _stop_async(self):
        player = self._player
        self._go_busy = True
        self.set(go_busy=True, go_label="Stopping…", hint="")
        threading.Thread(target=player.stop, daemon=True, name="pad-sam-stop").start()

    def _on_event(self, who, kind, d):
        """Something the player said, on the app's loop."""
        if who is not self._player:
            return
        if kind == "ready":
            self._ready(d)
        elif kind == "waiting":
            self.set(hint=WAITING if d["waiting"] else "")
        elif kind == "play":
            self._heard.line(json.dumps(d["ev"]).encode("ascii"))
        elif kind == "say":
            self._log(self.LOG_PREFIX + d.get("text", ""))
        elif kind == "ended":
            asked = self._go_busy
            self._ended("" if asked else who.error or "The game stopped by itself.")

    def _plog_sync(self):
        """Nothing to follow beside the game: the player says what it plays itself (``play``)."""

    def _ready(self, d):
        self._busy, self._last_up = False, True
        fixed = set(d["trough"]) | {d["lane"]}
        rows = []
        for n, name in sorted((int(n), name) for n, name in d["names"].items()):
            if name.strip().upper() in ("", "NOT USED"):
                continue
            rows.append({"n": n, "name": name, "ball": n in fixed})
        self.set(up=True, starting=False, game=d["title"], state_label="Running", tone="ok", hint="",
                 switches=rows, trough=d["trough"], lane=d["lane"], board=d.get("board", "sam"))
        self._log(self.LOG_PREFIX + "playing %s" % d["title"])
        self._footer_from_info()
        self._pad_sync()

    def _ended(self, why=""):
        self._player = None
        self._busy = self._go_busy = self._last_up = self._started_here = False
        self._down.clear()
        self.set(up=False, starting=False, go_busy=False, go_label="Start game", game="", switches=[],
                 state_label="Not running", tone="warn" if why else "", hint=why, door=False)
        self._log(self.LOG_PREFIX + (why or "stopped."))
        self._footer_from_info()
        self._pad_sync()

    def _pad_open(self):
        """The player is a child of this app, and only the app has its pipe."""
        player = self._player
        if player is None:
            raise OSError("the game is not running")
        # parity: dispatch, each board has its own coils
        board = player.info.get("board")
        coils = (WHITESTAR_COILS if board == "whitestar" else
                 dict.fromkeys(player.info["kicks"], "kick") if board == "de" else SAM_COILS)
        return InApp(SamGame(player, SamGame.of(player.info)), coils)

    # -- the page's display and buttons -------------------------------------
    @rpc(loop=False)
    def view_frame(self, since=0):
        player = self._player
        return player.view(since) if player is not None else None

    def _press(self, kind, what, down):
        """Hold or let go one thing.  True when a game took it."""
        player = self._player
        if player is None or not self._last_up:
            return False
        held = (kind, what)
        if down:
            self._down.add(held)
        else:
            self._down.discard(held)
        if kind == "both":
            return all([player.send(do="switch", n=n, down=bool(down)) for n in (84, 82)])
        if kind == "key":
            return player.send(do="key", key=what, down=bool(down))
        return player.send(do="switch", n=int(what), down=bool(down))

    def _toggle_door(self):
        # parity: only a SAM board has a switch for the door
        if self._player is None or not self._last_up or self.get("board") != "sam":
            return False
        self._door = not self._door
        self._player.send(do="key", key="door", down=self._door)
        self.set(door=self._door)
        return True

    @rpc
    def key_down(self, keysym):
        if keysym == "f":
            return self.launch()
        if keysym == "b":
            return self.drain()
        if keysym == "c":
            return self._toggle_door()
        if keysym not in KEYS:
            return False
        return self._press(*KEYS[keysym], True)

    @rpc
    def key_up(self, keysym):
        if keysym not in KEYS or keysym == "c":
            return False
        return self._press(*KEYS[keysym], False)

    @rpc
    def switch(self, n, down):
        """A row of the switch list: held (*down*) or let go."""
        n = int(n)
        row = next((r for r in self.get("switches") or [] if r["n"] == n), None)
        if row is None or row["ball"]:
            return False
        if self.get("board") == "sam":      # parity: dispatch, each board has its own buttons
            button = BUTTON_ROWS.get(row["name"].strip().upper())
        else:
            button = (self._player.info if self._player else {}).get("buttons", {}).get(str(n))
        return self._press("key", button, down) if button else self._press("switch", n, down)

    def _let_go(self):
        for kind, what in list(self._down):
            self._press(kind, what, False)

    @rpc
    def keys_release(self):
        self._let_go()
        return True

    @rpc
    def launch(self):
        return bool(self._last_up and self._player and self._player.send(do="launch"))

    @rpc
    def drain(self):
        return bool(self._last_up and self._player and self._player.send(do="drain"))

    # -- app quit ----------------------------------------------------------
    def emulate_shutdown(self):
        """The app is closing: stop the game."""
        self._stopped = True
        player, self._player = self._player, None
        if player is None or rig_off():
            return
        player.stop()

    shutdown_sync = emulate_shutdown


TAB = EmulateSAMTab
