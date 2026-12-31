"""Key Server tab (PAD-1936): the JJP security keys stay in this PC and
machines borrow theirs over the network, or a key stays in its machine and
PAD borrows it from there (PAD-2787).

One place for all of it: start or stop the key server (a program of its
own, pinball_decryptor/keyserver, which outlives the app), have it start
with Windows, see each key with its game and who has it, and set a machine
up: one USB stick (plugins/jjp/keysetup.py) or, for a machine that already
has remote access, over the network.  The stick is picked from the USB
sticks plugged in (core.usb_sticks), and the card shows the steps to run it
on the machine (keysetup.STEPS, the same as the stick's own text file).

The rows come from the running key server (``core.ask_local``): it alone
knows who asked for which key.  JS half: static/js/tabs/key_server.js.
"""

import subprocess
import sys
import threading

from ...core import usb_sticks
from ...keyserver import core as keyserver
from .base import TabService, rpc

INTRO = ("Leave the JJP security keys in this PC and machines borrow them over "
         "the network. Or leave a key in its machine and PAD borrows it from "
         "there. One key serves one user at a time.")
START_TIP = ("Starts the key server on this PC. It runs on its own in the "
             "notification area, so PAD can be closed.")
STOP_TIP = ("Stops the key server. A machine that already has its key keeps "
            "it. A machine that asks for a key by game name finds none.")
WINDOW_TIP = "Opens the key server's own small window."
STICK_TIP = ("Writes a small update to a USB stick. Run on the machine from "
             "its service menu, it turns on remote access and makes the "
             "machine borrow its key from this PC. Nothing is reinstalled: "
             "scores and settings stay. Remote access lets in only this PC, "
             "with its own key.")
UNDO_TIP = ("Writes a stick that takes remote access and key borrowing off "
            "the machine again.")
PICK_TIP = ("The USB stick to write to. Its files stay; the setup goes in a "
            "folder named hotfix.")
NO_STICK = "No USB stick found. Plug one into this PC."
AFTER = ("Plug the machine's key into this PC and pick its game above. The "
         "machine shows SECURITY KEY MISSING until the key arrives, then the "
         "game starts by itself. Keep this PC on with the key server running: "
         "Start with Windows does that. A key plugged into the machine itself "
         "is always used first.")
UNDO_AFTER = ("A take-off stick runs the same way. Afterwards the machine "
              "needs its own security key plugged in again.")
NET_TIP = ("For a machine that already has remote access. Sets up key "
           "borrowing over the network and starts it at once. No stick, no "
           "restart.")
NET_UNDO_TIP = ("Takes key borrowing off the machine over the network. "
                "Remote access stays on.")
LEND_STICK_TIP = (
    "Writes a small update to a USB stick. Run on the machine from its service "
    "menu, it turns on remote access and makes the machine lend its key to PAD. "
    "The key stays in the machine. Nothing is reinstalled: scores and settings "
    "stay. Remote access lets in only this PC, with its own key.")
LEND_UNDO_TIP = ("Writes a stick that takes remote access and key lending off "
                 "the machine again.")
LEND_AFTER = (
    "Leave the key in the machine and the machine switched on. While PAD has "
    "the key, the machine shows SECURITY KEY MISSING. When PAD stops, the key "
    "goes back and the game starts again by itself.")
LEND_UNDO_AFTER = ("A take-off stick runs the same way. Afterwards the machine "
                   "keeps its key to itself.")
LEND_NET_TIP = ("For a machine that already has remote access. Makes it lend "
                "its key, over the network and at once. No stick, no restart.")
LEND_NET_UNDO_TIP = ("Stops the machine lending its key, over the network. "
                     "Remote access stays on.")
KEEPS_TIP = ("In this PC: the machine borrows its key from here. In the "
             "machine: PAD borrows the key from the machine to emulate its "
             "game.")
USE_TIP = ("Sets the Emulate tab to borrow the key from the machine at this "
           "address and opens it. Start takes the key and Stop hands it back.")
USE_TEXT = ("Type the machine's address above. The Network tab finds it once "
            "the machine is set up.")
#: where the key stays -> the role the machine gets (keysetup.ROLES)
KEEPS = {"pc": "borrow", "machine": "lend"}
KEEPS_PREF = "jjp_key_keeps"
ADDRESS_TIP = ("The machine's network address. The Network tab finds "
               "machines with remote access.")
NOT_WINDOWS = ("The key server runs on Windows. On this computer, a machine "
               "can still be set up to borrow a key from a Windows PC, or to "
               "lend its own.")
STOPPED = "The key server is not running. Start it to share the keys."
ON_WINDOWS = sys.platform == "win32"
CREATE_FLAGS = 0x08000000 if ON_WINDOWS else 0      # no console


class KeyServerTab(TabService):
    ns = "key_server"
    key = "Key Server"
    label = "Key Server"
    group = "Play"
    icon = "key"

    def __init__(self, window):
        super().__init__(window)
        self._busy = threading.Lock()
        self._misses = 0
        self._machine_var = self.var("machine", "str", self._last_address())
        self._stick_var = self.var("stick", "str", "")
        kept = self._pref(KEEPS_PREF, str)
        self._keeps_var = self.var("keeps", "str",
                                   kept if kept in KEEPS else "pc")
        #: other PCs' key servers and their keys (PAD-1960)
        self._others = keyserver.Others()
        self._other_var = self.var("other", "str", "")
        self.set(intro=INTRO, ok=ON_WINDOWS, running=False,
                 view=None, msg="", bad=False, working=False,
                 startup=False, not_windows=NOT_WINDOWS, stopped=STOPPED,
                 sticks=[], no_stick=NO_STICK,
                 steps=list(self._steps()), use_text=USE_TEXT, others=[],
                 others_intro=self._tray().OTHERS_INTRO,
                 no_others=self._tray().NO_OTHERS,
                 tips={"start": START_TIP, "stop": STOP_TIP,
                       "window": WINDOW_TIP, "address": ADDRESS_TIP,
                       "keeps": KEEPS_TIP, "use": USE_TIP,
                       "pick": PICK_TIP, "add": self._tray().ADD_TIP,
                       "forget": self._tray().FORGET_TIP,
                       "startup": self._startup_tip()})
        self._set_role_text()
        self._keeps_var.trace_add("write", self._on_keeps)

    @property
    def _role(self):
        return KEEPS.get(self._keeps_var.get(), "borrow")

    def _set_role_text(self):
        """The machine card's words for where the key stays."""
        lend = self._role == "lend"
        self.set(
            after=LEND_AFTER if lend else AFTER,
            undo_after=LEND_UNDO_AFTER if lend else UNDO_AFTER,
            role_tips={"stick": LEND_STICK_TIP if lend else STICK_TIP,
                       "undo": LEND_UNDO_TIP if lend else UNDO_TIP,
                       "net": LEND_NET_TIP if lend else NET_TIP,
                       "net_undo": LEND_NET_UNDO_TIP if lend
                       else NET_UNDO_TIP})

    def _on_keeps(self, *_args):
        self._set_role_text()
        self._remember_pref(KEEPS_PREF, self._keeps_var.get())
        self._say("")                     # the last message was the other way's

    @staticmethod
    def _steps():
        from ...plugins.jjp import keysetup
        return keysetup.STEPS

    @staticmethod
    def _tray():
        from ...keyserver import tray
        return tray

    @staticmethod
    def _startup_tip():
        from ...keyserver import tray
        return tray.STARTUP_TIP

    @staticmethod
    def _last_address():
        try:
            from ...core import pad_ssh_key
            return pad_ssh_key.last_address() or ""
        except Exception:                                  # noqa: BLE001
            return ""

    # -- state -----------------------------------------------------------
    def on_show(self):
        self.refresh()

    def _look_for_sticks(self):
        """The USB sticks plugged in now; one alone is picked for you."""
        found = usb_sticks.list_sticks()
        rows = [{"path": s.path, "label": s.label, "fs": s.fs, "fat": s.fat}
                for s in found]
        if rows != self.get("sticks"):
            self.set(sticks=rows)
        paths = [r["path"] for r in rows]
        picked = self._stick_var.get() or ""
        if picked not in paths:
            self._stick_var.set(paths[0] if len(paths) == 1 else "")
        return rows

    @rpc(loop=False)
    def refresh(self):
        """What the running key server shows, for the page's two-second look."""
        self._look_for_sticks()
        self._others.check_soon()
        rows = self._others.rows()
        if rows != self.get("others"):
            self.set(others=rows)
        if not ON_WINDOWS:
            return False
        reply = keyserver.ask_local("view", timeout=2.0)
        if reply is None:
            # it re-reads the USB state now and then and answers late: one
            # missed answer is not a stopped key server
            self._misses += 1
            if self._misses < 2 and self.get("running"):
                return True
        else:
            self._misses = 0
        view = (reply or {}).get("view")
        try:
            startup = bool(keyserver.starts_with_windows())
        except Exception:                                  # noqa: BLE001
            startup = False
        self.set(running=reply is not None, view=view, startup=startup)
        return reply is not None

    @rpc(loop=False)
    def add_other(self):
        """Show the keys of the key server on another PC, by its address."""
        try:
            host = self._others.add(self._other_var.get())
        except ValueError as exc:
            self._say(str(exc), True)
            return False
        self._other_var.set("")
        self._say("Asking %s for its keys…" % host)
        self._others.check_soon(every=0)
        self.set(others=self._others.rows())
        return True

    @rpc(loop=False)
    def forget_other(self, host):
        self._others.forget(str(host))
        self.set(others=self._others.rows())
        return True

    def _say(self, text, bad=False):
        self.set(msg=text, bad=bad)

    # -- the key server on this PC ----------------------------------------
    def _launch(self, hidden):
        try:
            subprocess.Popen(keyserver.start_command(hidden=hidden),
                             creationflags=CREATE_FLAGS, close_fds=True)
        except OSError as exc:
            self._say("The key server did not start. %s" % exc, True)
            return False
        return True

    @rpc
    def start(self):
        if self._launch(hidden=True):
            self._say("The key server is starting. Its icon is in the "
                      "notification area.")
        return True

    @rpc
    def open_window(self):
        return self._launch(hidden=False)       # a second start shows the first

    @rpc(loop=False)
    def stop(self):
        ok = keyserver.ask_local("quit") is not None
        self._say("The key server is stopped." if ok
                  else "No key server was running.")
        self.set(running=False, view=None)
        return ok

    @rpc
    def start_with_windows(self, on):
        try:
            keyserver.set_start_with_windows(bool(on))
        except OSError as exc:
            self._say("Could not change it. %s" % exc, True)
        self.set(startup=keyserver.starts_with_windows())
        return True

    @rpc(loop=False)
    def name_key(self, instance, game):
        keyserver.ask_local("name", key=str(instance), game=str(game or ""))
        return self.refresh()

    def _background(self, work, name):
        if not self._busy.acquire(blocking=False):
            return False

        def run():
            try:
                ok, text = work()
                self.set(msg=text, bad=not ok)
            except Exception as exc:                       # noqa: BLE001
                self.set(msg="It did not work. %s" % exc, bad=True)
            finally:
                self.set(working=False)
                self._busy.release()
        self.set(working=True)
        threading.Thread(target=run, daemon=True, name=name).start()
        return True

    @rpc
    def take_back(self, busid):
        busid = str(busid)

        def work():
            ok, out = keyserver.take_back(busid)
            return ok, ("The key in USB port %s is free again." % busid if ok
                        else "Could not take it back. %s" % " ".join(str(out).split())[:200])
        self._say("Taking the key in USB port %s back…" % busid)
        return self._background(work, "pad-keyserver-back")

    @rpc
    def share(self):
        need = [k["busid"] for k in ((self.get("view") or {}).get("keys") or [])
                if not k.get("free") and not k.get("used")]

        def work():
            ok, out = keyserver.share(need)
            return ok, ("The keys are shared with the network." if ok else
                        "Windows did not share the keys. %s" % " ".join(str(out).split())[:200])
        self._say("Asking Windows for permission…")
        return self._background(work, "pad-keyserver-share")

    # -- a machine --------------------------------------------------------
    @rpc
    def setup_stick(self, action="install"):
        """Write the machine setup stick (remote access, and borrowing or
        lending the key) onto the USB stick picked in the card."""
        from ...plugins.jjp import keysetup
        if action not in keysetup.ACTIONS:
            raise ValueError("unknown stick action %r" % action)
        rows = self._look_for_sticks()
        path = self._stick_var.get() or ""
        row = next((r for r in rows if r["path"] == path), None)
        if row is None:
            self._say("Pick the USB stick first." if rows else NO_STICK, True)
            return False
        ok, lines = keysetup.write_stick(path, action, role=self._role)
        for ln in lines:
            self.log("Key server: setup stick: " + ln)
        if ok:
            self._say("Written to %s. Take it to the machine and follow the "
                      "steps below." % row["label"])
        else:
            self._say(lines[-1].replace("refused: ", "") if lines
                      else "The stick was not written.", True)
        return ok

    @rpc
    def setup_network(self, action="install"):
        """Make the machine at the address borrow or lend its key (or
        neither)."""
        from ...plugins.jjp import keysetup
        if action not in keysetup.ACTIONS:
            raise ValueError("unknown action %r" % action)
        address = (self._machine_var.get() or "").strip()
        if not address:
            self._say("Type the machine's network address first.", True)
            return False
        role = self._role
        self._say("Connecting to the machine at %s…" % address)
        return self._background(
            lambda: keysetup.over_network(address, action, role=role),
            "pad-keyserver-machine")

    @rpc
    def use_in_emulate(self):
        """Point the Emulate tab at the key in the machine at the address."""
        from ...plugins.jjp import remote_key
        address = (self._machine_var.get() or "").strip()
        if not address:
            self._say("Type the machine's network address first.", True)
            return False
        try:
            remote_key.parse_server(address)
        except ValueError as exc:
            self._say(str(exc), True)
            return False
        emulate = self.window.service("emulate_jjp")
        if emulate is None or not self.window.tab_visible(emulate.key):
            self._say("The Emulate tab is not available on this computer.",
                      True)
            return False
        emulate.use_machine_key(address)
        self.window.select_tab(emulate.ns)
        return True


TAB = KeyServerTab
