"""Emulate JJP tab: run a Jersey Jack game on this PC (web port of the old
Tk ``JJPEmulatePanel``).

Like the Tk panel it is THIN: every step of the launch (mount, jail, dongle,
audio, boards, display, game) lives in ``tools/jjp_emu/watch.sh``.  This
service starts it, stops it, hands the purple Sentinel key to WSL, polls
``status.sh`` and says truthfully what the rig is doing.  The rig facts
(``rig_cmd``, ``state_text``, ``key_failure``, usbipd, the ghost-window
sweep) are ``webui/emulate_jjp_core.py``'s functions, called, not copied.

Exports ``jjp_emulate_iso_var`` (the run logic persists it per project) and
answers ``emulate_shutdown`` (the app-quit fan-out).  ``launch_iso(path)`` is
the Multi-boot tab's "Run in emulator" for a JJP multi-boot ISO, and the Modes
tab's Try it (PAD-1605) with ``modes=(runtime, folder)``: the stock ISO run
with the person's custom modes preloaded, for that start only.
"""

import json
import os
import subprocess
import sys
import threading
import time

from pinball_decryptor.webui import rig as _rig
from ...core import rigslot, timesync
from ...core import wsl_up as _wsl_up
from ...plugins.jjp import remote_key
from ...plugins.jjp.boot_steps import JjpBoot
from .. import emulate_jjp_core as jjp
from .. import compat, wslg_windows
from ..emulate_jjp_common import RigTabMixin, rig_off
from ..emulate_jjp_replay import JJPReplayMixin
from ..emulate_project import PlayProjectMixin
from .base import TabService, rpc

INTRO = ("Run a Jersey Jack game on this PC. The game is a native x86-64 "
         "Linux program, so it runs directly — no CPU emulation.\n"
         "The purple JJP USB security key must be plugged in, here or in "
         "another PC that shares it (Security key below): the game's code "
         "is encrypted with it, so this is not a check that can be "
         "skipped.")

ISO_TIP = ("A JJP release ISO (Clonezilla image). It is mounted READ ONLY and "
           "run in place — nothing is written to it.")

#: PAD-1985: which model the game comes up as (the key decides it otherwise)
MODEL_TIP = ("Brings the game up as this model. A Collector's Edition lights "
             "its cabinet and topper LEDs; a Limited Edition does not. "
             "From the key is the default: the game runs as the model your "
             "security key is for.")

#: picker value -> JJP_MODEL for the rig ("" = from the key)
MODELS = ("se", "le", "ce")

FIX_TIP = ("Force-restart WSL to clear a wedged emulator — a frozen window "
           "with no border, a game that will not stop, or orphaned board "
           "devices. Closes ALL WSL sessions and takes ~15s; your ISO and "
           "settings are untouched.")

KEY_TIP = ("Where the purple key is. In this PC: usbipd-win hands it to WSL. "
           "On another PC: that PC shares it over the network (USB/IP: "
           "usbipd-win's 'usbipd bind', or Linux usbipd) and Start attaches "
           "it here; Stop hands it back so the other PC can use it. A JJP "
           "machine can lend its own key the same way once a key sharing "
           "stick has been run on it. The Extract tab's dongle decrypt uses "
           "the same key.")

SERVER_TIP = ("The PC or JJP machine the key is plugged into: its name or IP "
              "address, and :port only if usbipd there does not use 3240.")

BUSID_TIP = ("Leave it empty when there is one key there (a JJP machine always "
             "has one): the key it offers is used. With several keys on a hub, "
             "type this game's bus ID as that PC lists it ('usbipd list' on "
             "Windows, 'usbip list -l' on Linux), like 1-4: every JJP key has "
             "the same hardware ID.")

STICK_TIP = ("Writes a USB stick that makes a JJP machine lend its security key "
             "to PAD on the same network, so it can stay in the machine. Run "
             "it with the game's hot fix (the stick's PADKEYSHARE_README.txt "
             "says how; no reinstall, scores and settings are kept). While PAD "
             "uses the key the machine shows SECURITY KEY MISSING; when PAD "
             "stops, the game starts again by itself. Only one of them can use "
             "the key at a time. The stick from the Key Server tab does the "
             "same and turns on remote access too.")

KEYSERVER_TIP = ("Opens the key server. It lends the security keys plugged "
                 "into this PC to JJP machines and other PCs on your network, "
                 "and shows who is using each key. It keeps running in the "
                 "notification area after PAD closes.")

# PAD-2216: Find the key's game
FIND_LABEL = "Find the key's game"
FIND_STOP_LABEL = "Stop searching"
FIND_TIP = ("Tries the key on each JJP game image this app knows and picks "
            "the one it opens. Each try starts that game for a few seconds, "
            "with no window and no sound. The app remembers each key's game, "
            "so next time it tries that game first.")
#: settings key of the last game the key opened (a first guess next time)
KEY_TITLE_SETTING = "jjp_key_title"
#: key ID -> the game it opens, wherever it is plugged in (PAD-2216)
KEY_IDS_SETTING = "jjp_key_ids"

RESTART_TIP = ("Starts the game again, as switching the machine off and on "
               "does. The game window and the switch matrix stay open, and "
               "the game keeps the settings and scores it has saved this run.")

VOLUME_TIP = ("This PC's volume for the emulated game and its boot menu - not "
              "the machine's own volume setting. It changes a running game at "
              "once, and it is the same level as the other Emulate tabs.")

#: The status grid, in the Tk panel's order (label, status.sh key).
CELLS = (
    ("Security key", "dongle_present"),
    ("License daemon", "hasp_port_1947"),
    ("Image mounted", "image_mounted"),
    ("Game", "game"),
    ("Processes", "game_procs"),
    ("Memory", "game_rss_kb"),
    ("Uptime", "game_uptime_s"),
    ("Display", "nested_display"),
    ("Boards", "board_nodes"),
    ("Frames in / out", "frames_in"),
    ("LED writes", "led_writes"),
)

#: Headlines that mean "something is in the way" (drawn as a warning).
_WARN_STATES = {"WSL not answering", "Key not passed through yet",
                "No security key", "Key not accepted",
                "Wrong key for this game", "Key server not answering",
                "Key not offered by the server", "No USB/IP client",
                "Key server: no answer", "Key in use by another PC"}

#: The verdict for a game that exits on its key, until a rig line names a
#: sharper one (cleared back to this at every Start).
WRONG_KEY = ("Wrong key for this game",
             "The plugged-in key runs a different JJP title.")

#: remote_key's attach faults -> the panel's headline
_REMOTE_FAULTS = {"unreachable": "Key server not answering",
                  "busy": "Key in use by another PC",
                  "notexported": "Key not offered by the server",
                  "nokey": "Key not offered by the server",
                  "several": "Several keys: type the bus ID",
                  "noclient": "No USB/IP client"}

#: The footer ladder (Tk's MainWindow.EMULATE_PHASES_JJP, item 118).
PHASES = ("Restore image", "Boot", "Game", "Ready")


class EmulateJJPTab(PlayProjectMixin, JJPReplayMixin, RigTabMixin, TabService):
    ns = "emulate_jjp"
    key = "Emulate JJP"
    label = "Emulate"
    group = "Play"
    icon = "emulate"
    exports = ("jjp_emulate_iso_var",)

    LOG_PREFIX = "JJP: "
    PHASES = PHASES
    POLL_MS = jjp.POLL_MS
    #: seconds between status polls' questions to the key server
    REMOTE_EVERY = 10.0
    POLL_IDLE_MS = jjp.POLL_IDLE_MS
    POLL_FIRST_MS = jjp.POLL_FIRST_MS
    _FOOTER_STEPS = jjp.FOOTER_STEPS
    _RESTORE_PCT = jjp.RESTORE_PCT
    _box_core = jjp                         # PAD-2785: whose rig plays the project
    _cancelling = False                     # a start here has no Cancel
    PLAYLOG = "jjp"                         # PAD-2754: the Sound and video log

    def __init__(self, window):
        super().__init__(window)
        # The ISO path is a WINDOW variable so the run logic can persist it
        # into the project anchor and restore it on load.  Deliberately NOT
        # the Stern tab's card variable (a .raw and an .iso in one key is a
        # bug waiting for the first manufacturer switch).
        self.jjp_emulate_iso_var = self.var("iso")
        self._model_var = self.var("model", "str", "")     # PAD-1985
        self._init_rig_state()
        #: sticky key verdict (see _mark_key_failure)
        self._wrong_key = False
        self._auto_attached = False
        self._key_verdict = WRONG_KEY
        #: the key IDs the licence daemon listed in the run going now
        self._seen_key_ids = []
        #: the key server this tab holds a lease on (PAD-529), else None
        self._remote_lease = None
        #: when the network key was last asked about (see _read_status)
        self._probe_at = 0.0
        #: was that answer asked from Windows, WSL asleep (PAD-1965)?
        self._probe_asleep = None
        self._info_key = {}
        #: PAD-2216: the game Find the key's game found for the key, or ""
        self._found_title = ""
        self._finding = False
        self._find_stop = False
        self._init_key_setting()
        self._init_project(self.jjp_emulate_iso_var)     # PAD-2785
        self._mr_init()                 # PAD-1805: Replay a machine game
        ok = jjp.rig_available()
        self.set(intro=INTRO, iso_tip=ISO_TIP, model_tip=MODEL_TIP, fix_tip=FIX_TIP,
                 restart_tip=RESTART_TIP, volume_tip=VOLUME_TIP, platform=sys.platform, rig_ok=ok,
                 go_label="Start", go_enabled=jjp.can_run(), busy=False, go_busy=False,
                 fix_label="Fix stuck state", fix_enabled=jjp.platform_ok(),
                 fix_busy=False,
                 state_label="Checking…" if jjp.platform_ok() else jjp.NOT_HERE_STATE,
                 state_hint="" if jjp.platform_ok() else jjp.NOT_HERE, tone="",
                 cells=[{"label": lbl, "key": k, "value": "—"}
                        for lbl, k in CELLS],
                 note=("The JJP emulator rig is missing from tools/jjp_emu — "
                       "this checkout looks incomplete.") if not ok else "",
                 up=False, game="")
        # the Tk panel polled from build(), for every manufacturer
        self._start_polling()

    # ------------------------------------------------------------------
    # hooks
    # ------------------------------------------------------------------
    def _rig_ready(self):
        return jjp.can_run()

    def on_manufacturer(self, mfr):
        self._pad_sync()
        self._project_show()
        if getattr(self, "_visible", False):
            self._schedule_poll()
        else:
            self._restore_default_phases()

    # ------------------------------------------------------------------
    # where the key is (PAD-529)
    # ------------------------------------------------------------------
    def _init_key_setting(self):
        entry = None
        app = getattr(self.window, "app", None)
        try:
            entry = app._settings.get(remote_key.SETTINGS_KEY)
        except Exception:                                  # noqa: BLE001
            entry = None
        if entry is None:
            try:
                import json
                from ...core.config import SETTINGS_FILE
                with open(SETTINGS_FILE, encoding="utf-8") as f:
                    entry = json.load(f).get(remote_key.SETTINGS_KEY)
            except (OSError, ValueError, AttributeError):
                entry = None
        entry = entry if isinstance(entry, dict) else {}
        self._key_where_var = self.var(
            "key_where", "str",
            "usbip" if entry.get("where") == "usbip" else "local")
        self._key_server_var = self.var("key_server", "str",
                                        str(entry.get("server") or ""))
        self._key_busid_var = self.var("key_busid", "str",
                                       str(entry.get("busid") or ""))
        self.set(key_tip=KEY_TIP, server_tip=SERVER_TIP, busid_tip=BUSID_TIP,
                 stick_tip=STICK_TIP, keyserver_tip=KEYSERVER_TIP,
                 key_server_ok=sys.platform == "win32",
                 find_tip=FIND_TIP, find_busy=False,
                 find_label=FIND_LABEL)
        self._key_check(entry)
        for v in (self._key_where_var, self._key_server_var,
                  self._key_busid_var):
            v.trace_add("write", self._on_key_setting)

    def use_machine_key(self, address):
        """Borrow the key from the JJP machine at *address* (PAD-2787, the
        Key Server tab's button): it lends the one key it has."""
        self._key_busid_var.set("")
        self._key_server_var.set(address)
        self._key_where_var.set("usbip")

    def _key_entry(self):
        return {"where": self._key_where_var.get(),
                "server": self._key_server_var.get().strip(),
                "busid": self._key_busid_var.get().strip()}

    def _key_check(self, entry):
        """Hand the setting to remote_key (the extract reads it there) and
        say on the page what it means, or what is wrong with it."""
        remote = remote_key.configure(entry)
        msg, bad = "", False
        if entry.get("where") == "usbip":
            try:
                remote_key.parse_server(entry.get("server"))
                remote_key.parse_busid(entry.get("busid"), True)
                msg = ("Start attaches the key (%s) over the network; Stop "
                       "hands it back." % remote_key.describe(remote))
            except ValueError as exc:
                msg, bad = str(exc), True
        self.set(key_msg=msg, key_bad=bad)
        return remote

    def _on_key_setting(self, *_args):
        entry = self._key_entry()
        self._key_check(entry)
        # PAD-1960: the headline and the key picture follow the setting at
        # once, not at the next Start
        self._info_key = {}
        self._probe_at = 0.0
        self._found_title = ""            # another key: not found yet
        if self._wrong_key and not self._busy:
            self._wrong_key = False
            self._key_verdict = WRONG_KEY
        problem = remote_key.problem_of(entry)
        if problem:
            self._wrong_key = True
            self._key_verdict = ("Key server not filled in", problem)
        self._repaint_key()
        app = getattr(self.window, "app", None)
        if app is not None and hasattr(app, "_settings"):
            app._settings[remote_key.SETTINGS_KEY] = entry
            try:
                app._save_settings()
            except Exception:                              # noqa: BLE001
                pass

    def _remote(self):
        return remote_key.current()

    @rpc
    def test_key(self):
        """Ask the key server about the key, without taking it."""
        remote = self._remote()
        if remote is None:
            self.set(key_msg="Type the key server first.", key_bad=True)
            return False

        def work():
            kind, game = self._ask_remote(remote)
            label, hint = jjp.remote_state(kind, remote_key.describe(remote))
            if game:
                hint += " It is the key for %s." % game
            user = self._info_key.get("key_remote_user")
            if kind == "inuse" and user:
                hint += " %s has it." % user
            ok = kind in ("offered", "attached")
            self._log("JJP: key server check: %s. %s" % (label, hint))

            def show():
                # PAD-1960: the test is the newest word on the key, so the
                # headline and the key picture show it too
                if not self._busy:
                    self._wrong_key = not ok
                    self._key_verdict = WRONG_KEY if ok else (label, hint)
                self.set(key_msg="%s. %s" % (label, hint), key_bad=not ok)
                self._repaint_key()
            self._post(show)

        self.set(key_msg="Asking %s…" % remote.host, key_bad=False)
        threading.Thread(target=work, daemon=True,
                         name="pad-jjp-keytest").start()
        return True

    def _ask_remote(self, remote, asleep=None):
        """Ask about the network key now: (probe kind, its game or "").
        The answer is kept for the status poll.

        With WSL asleep (``asleep``, else asked of WSL itself) the usbip
        probe would wake it, so only the key server's own list is asked,
        from Windows (PAD-1965): the question its Key Server window asks."""
        from ...keyserver import core as keyserver
        if asleep is None:
            asleep = jjp.remote_run_would_boot()
        user = ""
        if asleep:
            reply = keyserver.ask_list(remote.host)
            kind, game, user = jjp.directory_kind(
                reply, remote.busid,
                reply is None and keyserver.usbip_answers(remote.host,
                                                          port=remote.port))
        else:
            kind = remote_key.probe(jjp.remote_run, remote)
            game = ""
            if kind != "unreachable":
                key = keyserver.key_on(keyserver.ask_list(remote.host),
                                       remote.busid)
                if key and key.get("game"):
                    game = keyserver.display(key["game"])
                if key and kind == "notexported" and key.get("state") == "used":
                    # not offered because another PC has it: say who
                    kind, user = "inuse", key.get("user") or ""
        self._info_key = {"key_remote": kind,
                          "key_remote_where": remote_key.describe(remote),
                          "key_remote_game": game,
                          "key_remote_user": user}
        self._probe_at = time.time()
        self._probe_asleep = bool(asleep)
        return kind, game

    def _repaint_key(self):
        """The headline and the key picture from what is known now, without
        waiting for the next poll."""
        info = dict(getattr(self, "_info", None) or {})
        if self._remote() is not None:
            info.update(self._info_key)
        else:
            for k in ("key_remote", "key_remote_where", "key_remote_game",
                      "key_remote_user"):
                info.pop(k, None)
        self._with_found_title(info)
        verdict = self._key_verdict \
            if self._wrong_key and not self._last_up else None
        key_tone, key_text = jjp.key_badge(info, verdict)
        kw = dict(key_tone=key_tone, key_text=key_text)
        if not self._last_up and not self._busy and info:
            label, hint = verdict or jjp.state_text(info)
            kw.update(state_label=label, state_hint=hint,
                      tone="warn" if verdict or label in _WARN_STATES else "")
        self.set(**kw)

    @rpc
    def keyshare_stick(self, action="install"):
        """Write a key sharing stick (PAD-1416): *action* "install" makes a
        JJP machine lend its key to PAD, "remove" takes that out again."""
        from ...plugins.jjp import keyshare
        if action not in keyshare.ACTIONS:
            raise ValueError("unknown stick action %r" % action)
        path = self.window.ask_folder(
            "jjp_keyshare_stick",
            "Pick the USB stick (or a folder to copy to one)")
        if not path:
            return False
        ok, lines = keyshare.write_stick(path, action)
        for ln in lines:
            self._log("JJP: key sharing stick: " + ln)
        if ok:
            msg = ("Stick written in %s: run it on the machine with the game's "
                   "hot fix (PADKEYSHARE_README.txt on the stick says how)%s."
                   % (path, ", then type the machine's IP address here"
                      if action == "install" else ""))
        else:
            msg = lines[-1].replace("refused: ", "") if lines else \
                "The stick was not written."
        self.set(key_msg=msg, key_bad=not ok)
        return ok

    @rpc
    def key_server(self):
        """Open the key server's window (PAD-1936), starting the key server
        when it is not running.  It is a program of its own and outlives the
        app."""
        from ...keyserver import core as keyserver
        try:
            subprocess.Popen(keyserver.start_command(hidden=False),
                             creationflags=_rig.CREATE_FLAGS, close_fds=True)
        except OSError as exc:
            self.set(key_msg="The key server did not start. %s" % exc,
                     key_bad=True)
            return False
        self.set(key_msg="The key server is open. Its icon is in the "
                         "notification area.", key_bad=False)
        return True

    def _attach_remote(self, remote):
        """Attach the network key under this tab's lease and wait until WSL
        sees it.  True when it is there."""
        try:
            subprocess.run(jjp.remote_head() + ["--", "true"], timeout=60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=_rig.CREATE_FLAGS)
        except Exception:                                  # noqa: BLE001
            pass
        where = remote_key.describe(remote)
        self._hand_back_local_key(remote)
        self._log("JJP: attaching the security key from the key server "
                  "(%s)…" % where)
        try:
            how, port = remote_key.attach(jjp.remote_run, remote, "emulate")
        except remote_key.RemoteKeyError as exc:
            self._log("JJP: " + str(exc))
            self._mark_key_failure(
                _REMOTE_FAULTS.get(exc.kind, "Key server: no answer"),
                str(exc))
            return False
        except Exception as exc:                           # noqa: BLE001
            self._log("JJP: could not reach WSL to attach the key: %s" % exc)
            return False
        self._remote_lease = remote
        if self._wait_for_key():
            self._log("JJP: security key %s over the network (USB/IP port "
                      "%s) and visible in WSL." % (
                          "attached" if how == "attached"
                          else "already attached here, shared", port))
            return True
        self._log("JJP: the key server took the attach but the key did not "
                  "appear in WSL.")
        self._release_remote()
        return False

    def _hand_back_local_key(self, remote):
        """PAD-1960: a key plugged into this PC and left in WSL could be the
        one the game opens instead of the network key: it goes back to
        Windows first.  Not when the key server is this PC: its keys ARE
        the network keys."""
        from ...keyserver import core as keyserver
        cmd = jjp.detach_dongle_cmd()
        if not cmd or keyserver.host_is_this_pc(remote.host):
            return
        try:
            out = subprocess.run(cmd, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=20,
                                 creationflags=_rig.CREATE_FLAGS)
            said = out.stdout.decode("utf-8", "replace").lower()
        except Exception:                                  # noqa: BLE001
            return
        if out.returncode == 0 and "not attached" not in said \
                and "no device" not in said:
            self._log("JJP: the key plugged into this PC went back to "
                      "Windows, so the game opens the key from the key "
                      "server.")

    def _release_remote(self):
        """Give back this tab's lease on the network key (blocking): it is
        detached only when nothing else - an extract, a key attached by hand
        - still holds it."""
        remote, self._remote_lease = self._remote_lease, None
        if remote is None:
            return
        state, detail = remote_key.release(jjp.remote_run, remote, "emulate")
        self._log("JJP: " + remote_key.release_text(state, detail, remote))

    def _release_remote_async(self):
        if self._remote_lease is None:
            return
        threading.Thread(target=self._release_remote, daemon=True,
                         name="pad-jjp-keyback").start()

    def on_show(self):
        self._show_own_phases()
        self._project_show()
        self._reload_volume()
        # entry shows the rig's last known state at once; the next poll
        # repaints within a couple of seconds
        if self._polled_once and not self._busy:
            self._footer_from_info()
        elif not self._busy:
            self._footer_now("idle")
        self._poll_on_show()

    def _pad_cmd(self):
        return jjp.rig_cmd_root("jjpjoy.sh")            # its boards and its window are root's

    def _plog_cmd(self):
        return jjp.rig_cmd_root("../ap_emu/playtail.sh", "jjp")     # reads the running game's own folders

    def on_close(self):
        self._stopped = True
        self._pad_stop()
        self._cancel_poll()

    def iso_path(self):
        return (self.jjp_emulate_iso_var.get() or "").strip()

    # ------------------------------------------------------------------
    # the page's calls
    # ------------------------------------------------------------------
    @rpc
    def browse(self):
        path = self.window.ask_open(
            "jjp_emulate_iso", "Select a JJP game ISO",
            [("JJP game image", "*.iso"), ("All files", "*.*")],
            initialdir=self.window._initialdir_for(self.iso_path()))
        if path:
            self.jjp_emulate_iso_var.set(os.path.normpath(path))
        return path or ""

    @rpc
    def toggle(self):
        if self._busy:
            return False
        if self._last_up:
            self._stop_async()
        elif not jjp.platform_ok():
            self.log("JJP: " + jjp.NOT_HERE)
            return False
        else:
            self._start_async()
        return True

    @rpc
    def fix_state(self):
        return self._fix_state()

    @rpc
    def restart(self):
        """PAD-1959, the Restart game button (here, and the playfield
        window's): only the game boots again, as switching the machine off
        and on does (restartgame.sh asks the run's own loop), so the display,
        boards, sound and key stay up.  A run that cannot take it (the boot
        menu showing, a run started by an older rig) is stopped and started
        again instead."""
        if self._busy or not self._last_up or self._refuse_off():
            return False
        self._busy = True
        self._go_busy = True
        self._set_go("Restarting…", False)
        self._boot_begin(lambda serial: JjpBoot(serial, restart=True))
        self._log("JJP: restarting the game: it boots again; the game window "
                  "and the switch matrix stay open.")

        def work():
            again = False
            try:
                out = subprocess.run(
                    jjp.rig_cmd_root("restartgame.sh"),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=120, creationflags=_rig.CREATE_FLAGS)
                for line in out.stdout.decode("utf-8", "replace").splitlines():
                    if line.strip():
                        self._log("JJP: " + line.strip())
                if out.returncode == 3:
                    self._log("JJP: the run did not take the restart; stopping "
                              "it and starting it again.")
                    out = subprocess.run(
                        jjp.rig_cmd_root("stop.sh"),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        timeout=180, creationflags=_rig.CREATE_FLAGS)
                    self._log("JJP: " + out.stdout.decode("utf-8", "replace").strip())
                    again = True
                elif out.returncode != 0:
                    self._log("JJP: restart failed (exit %d)." % out.returncode)
                    self._post(self._boot_clear)    # the old game may still be up
            except Exception as exc:                       # noqa: BLE001
                self._log("JJP: restart failed: %s" % exc)
                self._post(self._boot_clear)
            finally:
                self._release()
                if again:
                    # after _release's own post, so the start finds the tab free
                    self._post(self._start_async)

        threading.Thread(target=work, daemon=True, name="pad-jjp-restart").start()
        return True

    #: PAD-1605: (runtime .so, mode folder) for the start being handed over
    #: by the Modes tab's Try it; read by _start_async, then cleared
    _try_modes = None
    _try_room = ""

    def launch_iso(self, path, modes=None, room=""):
        """Start the rig on *path* - the Multi-boot tab's 'Run in emulator'
        (item 118), handed a multi-boot install ISO it just built.  Exactly
        the Start button's launch: the rig itself shows the boot menu when the
        image carries one.  Refused, in a log line, while a start or stop is
        already in flight.

        *modes* (PAD-1605, the Modes tab's Try it) is ``(runtime, folder)``:
        the JJP mode SDK runtime built for this ISO and the title's mode
        folder, preloaded into the game the way an ISO PAD built carries them
        (run_game.sh's JJP_MODS_SO / JJP_MODS_DIR).  For this start only: the
        Start button afterwards runs the stock game.  A game already running is
        stopped first, so a changed mode is tried at once.  *room* (PAD-2616)
        is a file of lines added to this run's copy of scorefeed.cfg, for the
        Room lights page's drawn room."""
        path = (path or "").strip()
        if not path:
            return False
        if not jjp.platform_ok():
            self._log("JJP: %s" % jjp.NOT_HERE)
            return False
        if self._busy:
            self._log("JJP: a start or stop is already running - wait for it, "
                      "then start %s." % os.path.basename(path))
            return False
        self.jjp_emulate_iso_var.set(path)
        self._try_modes, self._try_room = tuple(modes) if modes else None, room
        try:
            self._start_async()             # reads it before any worker starts
        finally:
            self._try_modes, self._try_room = None, ""      # a refused start leaves nothing for the next one
        return True

    @staticmethod
    def _modes_env(modes):
        """The rig's environment for *modes* ``(runtime, folder)``, and the folder of the watched builds when there
        are any (PAD-2392): Linux paths."""
        if not modes:
            return []
        so, folder, *watch = modes
        return (["JJP_MODS_SO=" + _rig.wsl_path(so), "JJP_MODS_DIR=" + _rig.wsl_path(folder)]
                + ["JJP_MODS_WATCH=" + _rig.wsl_path(d) for d in watch])

    def _model_env(self):
        """PAD-1985: ``JJP_MODEL`` for the rig when a model is picked."""
        m = (self._model_var.get() or "").strip().lower()
        return ["JJP_MODEL=" + m] if m in MODELS else []

    # ------------------------------------------------------------------
    # start / stop
    # ------------------------------------------------------------------
    def _set_go(self, label=None, enabled=None):
        kw = {}
        if label is not None:
            kw["go_label"] = label
        if enabled is not None:
            kw["go_enabled"] = bool(enabled)
        kw["busy"] = self._busy
        kw["go_busy"] = self._go_busy
        self.set(**kw)

    # -- the open project, with no Write (PAD-2785) --------------------------
    def _project_have(self, job):
        """Restore the kept copy of the game if this is its first start, and fill ``job.lay.have`` with what the rig
        has of the project's changes from before.  The script's exit code, from the start's worker."""
        out = os.path.join(job.folder, "have.json")
        rc, _key = self._run_launch(jjp.rig_cmd_root(
            "project.sh", job.original, _rig.wsl_path(out), env=rigslot.board_env() + rigslot.quiet_env()))
        if rc == 0:
            with open(out, encoding="utf-8") as f:
                job.lay.have = json.load(f)
        return rc

    def _project_modes_env(self, lay, rig_path):
        if not lay.modes_dir or not lay.modes_so:
            return []
        return ["JJP_MODS_SO=%s" % rig_path(lay.modes_so), "JJP_MODS_DIR=%s" % rig_path(lay.modes_dir)]

    def _start_async(self):
        # a Modes tab Try it is the stock game with those modes, never the project
        job = None if self._try_modes else self._project_job()
        if job is False:
            return
        iso = job.original if job else self.iso_path()
        if not iso and self._info.get("image_mounted") != "1":
            # PAD-2673: a card already on the Extract tab is not asked for again
            from ..emulate_tabs import extract_card
            iso = extract_card(self.window)
            if iso:
                self.jjp_emulate_iso_var.set(iso)
        if not iso and self._info.get("image_mounted") != "1":
            compat.messagebox.showinfo(
                "Emulate",
                "Pick a JJP game ISO first.\n\nIt is mounted read only and run "
                "in place — nothing is written to it.")
            return
        if self._refuse_off():
            self._project_end(job)
            return
        if self._info.get("dongle_present") != "1":
            # Not fatal here: the attach below may be exactly what is missing.
            self._log("JJP: security key not visible in WSL yet — attaching.")

        modes = self._try_modes
        room = ["JJP_MODS_ROOM=" + _rig.wsl_path(self._try_room)] if self._try_room else []
        stop_first = bool(modes) and self._last_up
        self._busy = True
        self._see_rig_starting()         # PAD-2289: whose run this is
        self._go_busy = True
        self._started_here = True
        self._wrong_key = False       # a new attempt clears the last verdict
        self._key_verdict = WRONG_KEY
        self._set_go("Starting…", False)
        self._boot_begin(JjpBoot)

        def work():
            up = False
            try:
                if stop_first:
                    # PAD-1605: Try it again with a game up - the modes are read at its start
                    self._log("JJP: stopping the running game to start it with your modes.")
                    out = subprocess.run(
                        jjp.rig_cmd_root("stop.sh"),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        timeout=180, creationflags=_rig.CREATE_FLAGS)
                    self._log("JJP: " + out.stdout.decode("utf-8", "replace").strip())
                if modes:
                    self._log("JJP: with your custom modes (Modes tab, Try it): %s" % modes[1])
                if not self._attach_dongle():
                    # The key never became visible: stop here with the
                    # guidance instead of a redundant minute of restore + wait.
                    self._post(self._boot_fail, "The security key could not be "
                               "reached. The log says why.")
                    return
                if job:
                    rc = self._project_have(job)
                    if rc:
                        self._start_over(rc, jjp.EXIT_TEXT.get(rc, ""))
                        return
                project = self._project_env(job)
                if project is None:
                    self._project_stopped()
                    return
                if job:
                    self._log("JJP: playing the original ISO%s. Nothing is written to it."
                              % (" plus your project's changes" if project else ""))
                self._log("JJP: starting the rig (this takes a minute on a "
                          "first run — the image has to be restored). Each step "
                          "is shown below as it runs.")
                args = [iso] if iso else []
                timesync.quiet_clocks_async(self._log)   # PAD-1307: the clock
                rc, saw_wrong_key = self._run_launch(
                    jjp.rig_cmd_root(
                        "watch.sh", *args,
                        # PAD_AUDIO=1: a rig is silent unless asked (PAD-253)
                        env=["PAD_AUDIO=1",
                             "PAD_AUDIO_CTL=" + self._audio_ctl_file()]
                        + self._modes_env(modes) + room + project + self._model_env() + self._plog_env()
                        + rigslot.board_env() + rigslot.quiet_env()),
                    timeout=1800)
                up = rc == 0 and not saw_wrong_key
                if up:
                    played = iso or self.iso_path()
                    self._learn_key(jjp.title_of(played)[1], played)
                if saw_wrong_key or rc == 7:
                    self._mark_wrong_key()
                elif not self._start_over(rc, jjp.EXIT_TEXT.get(rc, "")):
                    pass                    # said, and marked on its step
                elif self._window_shown(jjp._RIG_WINDOW_RE) is False:
                    self._log("JJP: %s Press “Fix stuck state” to restart WSL, "
                              "then press Start again." % wslg_windows.NOT_SHOWN)
            except Exception as exc:                       # noqa: BLE001
                self._start_broke(exc)
            finally:
                self._project_end(job)
                if not up:
                    self._release_remote()
                self._release()

        threading.Thread(target=work, daemon=True, name="pad-jjp-start").start()

    @staticmethod
    def _audio_ctl_file():
        from ..emulate_jjp_common import audio_ctl_file
        return audio_ctl_file()

    def _run_launch(self, cmd, timeout=1800):
        """The launch, streamed: each line logged as printed, the footer
        ladder moved by watch.sh's step headers, and a key verdict pulled
        into the headline the moment the game step prints it.
        Returns ``(returncode, saw_key_failure)``."""
        saw = {"v": False}
        self._seen_key_ids = []

        def on_line(line):
            self._footer_line(line)
            self._note_key_id(line)
            verdict = jjp.key_failure(line)
            if verdict and not saw["v"]:
                saw["v"] = True
                if line.startswith("KEY NOT ACCEPTED:"):
                    verdict = self._known_key_verdict(verdict)
                self._mark_key_failure(*verdict)

        rc = self._run_streaming(cmd, timeout=timeout, on_line=on_line)
        return rc, saw["v"]

    def _footer_line(self, line):
        """One streamed launch line -> the ladder."""
        for head, kind, pct, text in self._FOOTER_STEPS:
            if line.startswith(head):
                self._footer(kind, pct, text)
                return
        m = self._RESTORE_PCT.match(line)
        if m:
            self._footer("copy", int(m.group(2)),
                         "Restoring the image… %s %s%%" % (m.group(1),
                                                           m.group(2)))

    def _mark_wrong_key(self):
        self._mark_key_failure(*self._key_verdict)

    def _mark_key_failure(self, label, hint):
        """Flip the headline to the key verdict, from any thread.  Sticky so
        the next status poll does not paint "Stopped" over the real reason;
        cleared when the next start begins."""
        self._wrong_key = True
        self._key_verdict = (label, hint)
        self._post(lambda: self.set(state_label=label, state_hint=hint,
                                    tone="warn"))
        self._post(self._boot_fail, "%s. %s" % (label, hint) if hint else label)

    def _stop_async(self):
        if self._refuse_off():
            return
        self._busy = True
        self._go_busy = True
        self._started_here = False
        self._boot_clear()
        self._set_go("Stopping…", False)

        def work():
            try:
                out = subprocess.run(
                    jjp.rig_cmd_root("stop.sh"),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=180, creationflags=_rig.CREATE_FLAGS)
                text = out.stdout.decode("utf-8", "replace").strip()
                self._log("JJP: " + text)
                # A clean stop can still leave frames on the desktop; only
                # when the rig said the display and the matrix are gone.
                if jjp.stop_left_nothing(text):
                    time.sleep(1.0)
                    n = jjp.hide_rig_ghosts()
                    if n:
                        self._log("JJP: hid %d window(s) the stopped rig left "
                                  "on the desktop - WSLg kept their frames "
                                  "after the programs had exited." % n)
            except Exception as exc:                       # noqa: BLE001
                self._log("JJP: stop failed: %s" % exc)
            finally:
                self._release_remote()
                self._release()

        threading.Thread(target=work, daemon=True, name="pad-jjp-stop").start()

    def _release(self):
        def done():
            self._busy = False
            self._go_busy = False
            self._set_go(enabled=jjp.can_run())
            self._poll_now()
        self._post(done)

    # ------------------------------------------------------------------
    # which game is this key for? (PAD-2216)
    # ------------------------------------------------------------------
    def _with_found_title(self, info):
        """*info* with the found game in it for the key picture."""
        if self._found_title:
            info["key_title"] = self._found_title
            if info.get("key_remote") and not info.get("key_remote_game"):
                info["key_remote_game"] = self._found_title
        return info

    def _settings_dict(self):
        app = getattr(self.window, "app", None)
        st = getattr(app, "_settings", None)
        return st if isinstance(st, dict) else {}

    def _key_candidates(self):
        """The images to try, best guess first (see probe_candidates)."""
        st = self._settings_dict()
        history = jjp.image_history(st)
        guesses = []
        game = self._info_key.get("key_remote_game") \
            if self._remote() is not None else ""
        if game:
            guesses.append(jjp.title_of(game)[0])
        last = st.get(KEY_TITLE_SETTING)
        if isinstance(last, dict) and self._same_key(last):
            guesses.append(jjp.title_of(last.get("title") or "")[0])
        return jjp.probe_candidates(self.iso_path(), history, guesses)

    def _same_key(self, entry):
        """Was *entry* (a remembered find) made with the key set now?"""
        now = self._key_entry()
        if entry.get("where") != now["where"]:
            return False
        if now["where"] != "usbip":
            return True
        return (entry.get("server") == now["server"]
                and entry.get("busid") == now["busid"])

    @rpc
    def find_key_game(self):
        """Try the key on each JJP image this app knows; pick the one it
        opens.  Pressed again while searching: stop after this image."""
        if self._finding:
            self._find_stop = True
            self.set(key_msg="Stopping after this image…", key_bad=False,
                     find_label="Stopping…")
            return False
        if self._busy or self._last_up:
            self.set(key_msg="Stop the game first. The search starts the "
                             "games one by one.", key_bad=True)
            return False
        if self._refuse_off():
            return False
        todo = self._key_candidates()
        if not todo:
            self.set(key_msg="Pick a JJP game image first. The search tries "
                             "the key on it and on the other JJP images in "
                             "its folder.", key_bad=True)
            return False
        self._finding = True
        self._find_stop = False
        self._busy = True
        self._go_busy = False
        self._wrong_key = False
        self._key_verdict = WRONG_KEY
        self._set_go(enabled=False)
        self.set(find_busy=True, find_label=FIND_STOP_LABEL, key_bad=False,
                 key_msg="Handing the key to the game…")
        self._log("JJP: finding the key's game: %d image(s) to try: %s." % (
            len(todo), ", ".join(t[1] for t in todo)))

        def work():
            try:
                self._find_work(todo)
            except Exception as exc:                       # noqa: BLE001
                self._log("JJP: finding the key's game failed: %s" % exc)
                msg = "The search stopped: %s" % exc
                self._post(lambda: self.set(key_msg=msg, key_bad=True))
            finally:
                self._finding = False
                self._release_remote()
                self._post(lambda: self.set(find_busy=False,
                                            find_label=FIND_LABEL))
                self._release()

        threading.Thread(target=work, daemon=True,
                         name="pad-jjp-findkey").start()
        return True

    def _find_work(self, todo):
        def say(msg, bad=False):
            self._post(lambda: self.set(key_msg=msg, key_bad=bad))

        if not self._attach_dongle():
            say("The key could not be handed to the game, so no image was "
                "tried.", True)
            return
        res = jjp.search_key(
            todo, lambda iso, display: self._probe_image(iso, display)
            + (list(self._seen_key_ids),),
            say, self._log, lambda: self._find_stop,
            known=lambda kid: jjp.known_key(
                self._settings_dict().get(KEY_IDS_SETTING), kid))
        if res["kind"] == "found":
            self._found(res["display"], res["iso"])
        elif res["kind"] == "nokey":
            self._mark_key_failure(*jjp.key_failure("NO KEY:"))

    def _found(self, display, iso):
        """The key opens *display*: pick its image and remember it."""
        self._found_title = display
        self._log("JJP: the key opens %s (%s)." % (display, iso))
        self._learn_key(display, iso)
        self._name_in_key_server(display)
        entry = dict(self._key_entry(), title=display, iso=iso,
                     when=int(time.time()))
        st = self._settings_dict()
        app = getattr(self.window, "app", None)
        if st is not None and app is not None:
            st[KEY_TITLE_SETTING] = entry
            try:
                app._save_settings()
            except Exception:                              # noqa: BLE001
                pass

        def show():
            self.jjp_emulate_iso_var.set(iso)
            self.set(key_msg="This key opens %s. Its image is picked: press "
                             "Start to play." % display, key_bad=False)
            self._repaint_key()
        self._post(show)

    # -- which key this is (PAD-2216) -----------------------------------
    def _note_key_id(self, line):
        kid = jjp.parse_key_id(line)
        if kid and kid not in self._seen_key_ids:
            self._seen_key_ids.append(kid)

    def _key_id(self):
        """The key used in the run just made, when the licence daemon saw
        exactly one key; else None (with several, which one opened the game
        cannot be told)."""
        ids = self._seen_key_ids
        return ids[0] if len(ids) == 1 else None

    def _learn_key(self, title, iso):
        """The key in this run opened *title*: remember it by its ID."""
        kid = self._key_id()
        app = getattr(self.window, "app", None)
        st = self._settings_dict()
        if not kid or not title or app is None or st is None:
            return
        old = jjp.known_key(st.get(KEY_IDS_SETTING), kid)
        st[KEY_IDS_SETTING] = jjp.remember_key(st.get(KEY_IDS_SETTING),
                                               kid, title, iso)
        if old[0] != title:
            self._log("JJP: remembered that key %s opens %s." % (kid, title))
        try:
            app._save_settings()
        except Exception:                                  # noqa: BLE001
            pass

    def _known_key_verdict(self, verdict):
        """Key not accepted: say which game this key opens, if known."""
        title, _ = jjp.known_key(
            self._settings_dict().get(KEY_IDS_SETTING), self._key_id())
        if not title or title == jjp.title_of(self.iso_path())[1]:
            return verdict
        self._log("JJP: this key opened %s before." % title)
        return verdict[0], jjp.known_key_hint(title)

    def _name_in_key_server(self, display):
        """Name the key in the key server it came from, so every PC that
        borrows it sees its game.  A key in this PC is named in this PC's
        key server, when one runs."""
        from ...keyserver import core as keyserver
        game = keyserver.game_of(display)
        remote = self._remote()
        try:
            if remote is not None:
                ok = keyserver.ask_name(remote.host, remote.busid, game)
                where = remote.host
            else:
                if keyserver.ask_local("view") is None:
                    return
                keys = [k for k in keyserver.read_keys() or [] if k.client]
                if len(keys) != 1:
                    return
                reply = keyserver.ask_local("name", key=keys[0].instance,
                                            game=game)
                ok = None if reply is None else bool(reply.get("ok"))
                where = "this PC"
        except Exception as exc:                           # noqa: BLE001
            self._log("JJP: could not name the key in the key server: %s"
                      % exc)
            return
        if ok:
            self._log("JJP: the key server on %s now names this key %s."
                      % (where, display))
        elif ok is False:
            self._log("JJP: the key server on %s would not name this key."
                      % where)
        else:
            self._log("JJP: the key server on %s did not answer, or is too "
                      "old to name keys. Name the key there by hand."
                      % where)

    def _probe_image(self, iso, title):
        """Start *iso*'s game just long enough to see if the key opens it.
        Returns (kind, why): kind is "accepted", "refused", "nokey" or
        "failed" (the game could not be tried; *why* says why)."""
        kind, why, ids = jjp.probe_image(
            iso, lambda cmd, timeout, on_line: self._run_streaming(
                cmd, timeout=timeout, on_line=on_line),
            on_line=self._footer_line)
        self._seen_key_ids = ids
        return kind, why

    # ------------------------------------------------------------------
    # the security key
    # ------------------------------------------------------------------
    def _auto_attach(self):
        """Hand the key to WSL without being asked - ONE SHOT per drop (it
        re-arms in _apply the moment the key is visible again)."""
        if self._auto_attached or self._busy or rig_off():
            return
        if remote_key.problem():
            # PAD-1960: the key was said to be on another PC; this PC's key
            # is someone else's (often another title's).  Start says why.
            return
        self._auto_attached = True
        self._log("JJP: the security key is in this PC but not passed through "
                  "to WSL — attaching it.")

        def work():
            try:
                if self._attach_dongle(elevate=False):
                    self._log("JJP: security key attached.")
                else:
                    self._log("JJP: could not attach the security key "
                              "automatically. Press Start to try again.")
            except Exception as exc:                       # noqa: BLE001
                self._log("JJP: auto-attach failed: %s" % exc)
            finally:
                self._post(self._poll_now)

        threading.Thread(target=work, daemon=True,
                         name="pad-jjp-attach").start()

    def _attach_dongle(self, elevate=True):
        """Hand the key to WSL and WAIT until it is actually there (usbipd
        needs a running distro, and its attach is asynchronous).  True if
        the key ends up visible in WSL.  *elevate* False (the attach nobody
        asked for) never raises a Windows permission prompt: it says to press
        Start instead."""
        problem = remote_key.problem()
        if problem:
            # PAD-1960: never fall back to the key plugged into this PC
            self._log("JJP: " + problem + " Or set the key to this PC.")
            self._mark_key_failure("Key server not filled in", problem)
            return False
        remote = self._remote()
        if remote is not None:
            return self._attach_remote(remote)
        cmd = jjp.attach_dongle_cmd()
        if not cmd:
            self._log("JJP: usbipd-win not found — cannot pass the security "
                      "key through to WSL. Install it from "
                      "https://github.com/dorssel/usbipd-win")
            return False
        try:
            subprocess.run(jjp.remote_head() + ["--", "true"], timeout=60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=_rig.CREATE_FLAGS)
        except Exception:                                  # noqa: BLE001
            pass
        if self._key_visible_in_wsl():
            self._log("JJP: security key already present in WSL.")
            return True
        bound = False
        last = ""
        for _attempt in (1, 2):
            got = self._usbipd_attach(cmd)
            if got is None:
                return False
            rc, msg = got
            kind = jjp.attach_verdict(msg)
            if kind == "nokey":
                self._log("JJP: the purple JJP key is not plugged into this "
                          "PC.")
                return False
            if kind == "notshared" and not bound:
                # PAD-1573: a binding belongs to the USB PORT.  The key in a
                # socket it was never shared from needs one administrator
                # bind; a plain bind is refused, silently, every time.
                if not elevate:
                    self._log("JJP: the key is in a USB port usbipd has not "
                              "been allowed to share yet. Press Start and "
                              "say Yes when Windows asks for permission.")
                    return False
                self._log("JJP: the key is in a USB port usbipd has not "
                          "shared yet — sharing it. Windows asks for "
                          "permission once for each USB port the key is "
                          "plugged into: say Yes.")
                if not self._bind_dongle():
                    return False
                bound = True
                got = self._usbipd_attach(cmd)
                if got is None:
                    return False
                rc, msg = got
                kind = jjp.attach_verdict(msg)
            if rc != 0 and kind != "already" and msg:
                # usbipd's own words: firewall, a WSL kernel without USB/IP,
                # no WSL 2 running - each has its own fix, and a log that
                # only says "not visible" names none of them.
                self._log("JJP: usbipd said: " + " ".join(msg.split())[:400])
                last = msg
            if self._wait_for_key():
                self._log("JJP: security key attached and visible in WSL.")
                return True
            self._log("JJP: key attached but not visible yet — retrying.")
        if jjp.attach_verdict(last) in ("notshared", "admin"):
            self._log("JJP: usbipd was not allowed to share the key's USB "
                      "port. Press Start again and say Yes when Windows "
                      "asks for permission.")
        else:
            self._log("JJP: the security key did not appear in WSL. If it "
                      "is plugged in, unplug and replug it, then press "
                      "Start again.")
        return False

    def _usbipd_attach(self, cmd):
        """(exit code, what usbipd printed), or None when it could not run."""
        try:
            out = subprocess.run(cmd, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=60,
                                 creationflags=_rig.CREATE_FLAGS)
        except Exception as exc:                           # noqa: BLE001
            self._log("JJP: usbipd failed: %s" % exc)
            return None
        return out.returncode, out.stdout.decode("utf-8", "replace").strip()

    def _bind_dongle(self):
        """Share the key's USB port, as administrator (PAD-1573).  True when
        usbipd bound it; otherwise says why and returns False."""
        cmd = jjp.bind_dongle_elevated_cmd()
        if not cmd:
            return False
        try:
            out = subprocess.run(cmd, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=120,
                                 creationflags=_rig.CREATE_FLAGS)
        except Exception as exc:                           # noqa: BLE001
            self._log("JJP: could not share the key's USB port: %s" % exc)
            return False
        if out.returncode == 0:
            self._log("JJP: the key's USB port is shared now.")
            return True
        msg = out.stdout.decode("utf-8", "replace").strip()
        low = msg.lower()
        if "cancel" in low:
            self._log("JJP: Windows' permission prompt was declined, so the "
                      "key cannot be passed to WSL. Press Start again and "
                      "say Yes.")
        else:
            self._log("JJP: sharing the key's USB port failed (usbipd exit "
                      "%d). %s" % (out.returncode,
                                   " ".join(msg.split())[:300]))
        return False

    def _key_visible_in_wsl(self):
        return jjp.key_in_wsl()

    def _wait_for_key(self, tries=12):
        for _ in range(tries):
            if self._key_visible_in_wsl():
                return True
            time.sleep(1)
        return False

    # ------------------------------------------------------------------
    # Fix stuck state (wsl --shutdown)
    # ------------------------------------------------------------------
    def _fix_state(self):
        if self._busy:
            return False
        if not jjp.platform_ok():
            compat.messagebox.showinfo(
                "Fix stuck state",
                "This recovery restarts WSL and only applies on Windows.")
            return False
        if not compat.messagebox.askyesno(
                "Fix stuck state",
                "Force-restart WSL to clear a wedged emulator?\n\n"
                "Use this when Stop did not work — a frozen window with no "
                "border, a game that will not stop, or the boards left "
                "orphaned.\n\n"
                "It closes EVERYTHING running in WSL (any other WSL terminals "
                "or sessions too) and takes about 15 seconds to come back. Your "
                "ISO, the restored image and your settings are untouched."):
            return False
        if self._refuse_off():
            return False
        self._busy = True
        # Start is only greyed while WSL restarts (Tk): the spinner belongs to
        # the button doing the work
        self._set_go(enabled=False)
        self.set(fix_label="Resetting…", fix_enabled=False, fix_busy=True)

        def work():
            wslg_windows.shutdown_wsl(
                self._log, "JJP: ", "shutting WSL down to clear stuck state…",
                "WSL was shut down — frozen windows, stuck processes and orphaned devices are cleared. "
                "Press Start to run again.")
            self._post(self._reset_done)

        threading.Thread(target=work, daemon=True, name="pad-jjp-fix").start()
        return True

    def _reset_done(self):
        self._busy = False
        self._set_go(enabled=jjp.can_run())
        self.set(fix_label="Fix stuck state", fix_enabled=True, fix_busy=False)
        # the first status call boots WSL back up and confirms the clean
        # state, which is the feedback that the reset worked
        self._poll_now()

    # ------------------------------------------------------------------
    # polling
    # ------------------------------------------------------------------
    def _read_status(self):
        remote = self._remote()
        asleep = False
        try:
            info = self._run_status(jjp.rig_cmd("status.sh"))
        except _wsl_up.Asleep:
            # PAD-1965: WSL is asleep and stays so.  The key is still asked
            # about, from Windows: the key server's list for a network key,
            # usbipd for one in this PC.
            info, asleep = _wsl_up.asleep_info(), True
        # A key the rig cannot see may still be sitting in the PC.  Asked
        # ONLY when it matters, so the ordinary poll stays one WSL call.
        if info and remote is not None:
            # PAD-1960: asked even when WSL sees a key, which may be one
            # plugged into this PC rather than the network one.  At most every
            # REMOTE_EVERY seconds, and at once when WSL fell asleep or woke
            # (the question asked changes); Test asks at once.
            if (not self._info_key or self._probe_asleep != asleep
                    or time.time() - self._probe_at >= self.REMOTE_EVERY):
                self._ask_remote(remote, asleep=asleep)
            info.update(self._info_key)
            return info
        if info and info.get("dongle_present") != "1":
            on_pc = jjp.key_on_pc()
            if on_pc is not None:
                info["key_on_pc"] = "1" if on_pc else "0"
        return info

    def _footer_from_info(self):
        info = self._info
        if self._last_up:
            self._footer_now("run", None, "Game running")
        elif int(info.get("selector_procs") or 0) > 0:
            self._footer_now("techalerts", None, "Boot menu showing…")
        else:
            self._footer_now("idle")

    def _apply(self, info):
        self._info = info
        was_up = self._last_up
        self._last_up = int(info.get("game_procs") or 0) > 0
        # PAD-1956: Stop emulator on the playfield window asks for this
        if (info.get("stop_req") == "1" and self._last_up
                and not self._busy):
            self._log("JJP: Stop emulator was pressed on the playfield "
                      "window - stopping the game.")
            self._stop_async()
        # PAD-1959: and its Restart game for a restart
        elif (info.get("restart_req") == "1" and self._last_up
                and not self._busy):
            self._log("JJP: Restart game was pressed on the playfield window.")
            self.restart()
        # not while Stop / Restart game is running: a Restart's game is down
        # for a moment and is still ours (PAD-1959), and Stop does both itself
        if was_up and not self._last_up and not self._busy:
            self._started_here = False      # our run ended; the next is not
            # the game ended by itself: the network key goes back too
            self._release_remote_async()
        label, hint = jjp.state_text(info)
        if self._wrong_key and not self._last_up:
            label, hint = self._key_verdict
        elif self._boot_under_way():        # the game is up long before its picture
            label = self._boot.words
        tone = "ok" if self._last_up and not self._boot_under_way() else (
            "warn" if label in _WARN_STATES else "")
        values = {}

        def yn(k):
            # "—" for what was not asked (WSL asleep), not a "no"
            if k not in info:
                return "—"
            return "yes" if info.get(k) == "1" else "no"

        if info.get("dongle_present") == "1":
            self._auto_attached = False      # re-arm for the next drop
        elif (info.get("dongle_present") == "0" and not self._busy
              and self._remote() is None):
            self._found_title = ""           # the key came out: unknown again
        values["dongle_present"] = yn("dongle_present")
        values["hasp_port_1947"] = yn("hasp_port_1947")
        values["image_mounted"] = yn("image_mounted")
        values["game"] = info.get("game") or "—"
        values["game_procs"] = info.get("game_procs") or "0"
        rss = int(info.get("game_rss_kb") or 0)
        values["game_rss_kb"] = ("%.1f GB" % (rss / 1024.0 / 1024.0)) \
            if rss else "—"
        up = int(info.get("game_uptime_s") or 0)
        values["game_uptime_s"] = ("%d:%02d" % (up // 60, up % 60)) \
            if up else "—"
        values["nested_display"] = (
            "windowed" if info.get("nested_display", "0") != "0"
            else ("desktop" if self._last_up else "—"))
        nodes = info.get("board_nodes", "0")
        values["board_nodes"] = ("%s device%s" % (
            nodes, "" if nodes == "1" else "s")) if nodes != "0" else "none"
        values["frames_in"] = "%s / %s" % (info.get("frames_in", "0"),
                                           info.get("frames_out", "0"))
        values["led_writes"] = info.get("led_writes", "0")

        # The one note worth interrupting for: a running game with no
        # boards has no switches and no LEDs, and looks like a bug.
        note = ""
        attach = False
        if not jjp.rig_available():
            note = ("The JJP emulator rig is missing from tools/jjp_emu — "
                    "this checkout looks incomplete.")
        elif self._last_up and info.get("board_nodes", "0") == "0":
            note = ("The game is running but the playfield boards are not "
                    "present, so it can see no switches and drive no "
                    "LEDs. Stop and start again to bring them up.")
        elif (not self._last_up and info.get("key_on_pc") == "1"
              and info.get("dongle_present") != "1"
              and not info.get(_wsl_up.ASLEEP_KEY)):
            # (not while WSL is asleep: handing the key over would wake it,
            # and Start does it anyway)
            note = ("The security key is in this PC but WSL cannot see it "
                    "yet. Handing it over — no need to do anything.")
            attach = True
        elif (not self._last_up and info.get("dongle_present") == "0"
              and not info.get("key_remote")):
            note = ("No security key detected. The game's code is "
                    "encrypted with the purple JJP USB key — plug it in "
                    "before starting.")

        key_tone, key_text = jjp.key_badge(
            self._with_found_title(dict(info)), self._key_verdict
            if self._wrong_key and not self._last_up else None)
        kw = dict(state_label=label, state_hint=hint, tone=tone,
                  key_tone=key_tone, key_text=key_text,
                  cells=[{"label": lbl, "key": k, "value": values.get(k, "—")}
                         for lbl, k in CELLS],
                  note=note, up=self._last_up,
                  game=(info.get("game") or "") if self._last_up else "")
        if not self._busy:
            kw["go_label"] = "Stop" if self._last_up else "Start"
            kw["go_enabled"] = jjp.can_run()
            self._footer_from_info()
        kw["busy"] = self._busy
        kw["go_busy"] = self._go_busy
        self.set(**kw)
        if attach:
            self._auto_attach()

    # ------------------------------------------------------------------
    # app quit
    # ------------------------------------------------------------------
    def emulate_shutdown(self):
        """App-quit hook: take the emulator down with the app (blocking,
        bounded) - a quit must not leave a game, five CUSE daemons and a
        nested X server orphaned behind a control surface that is gone."""
        self._stopped = True
        self._cancel_poll()
        if rig_off() or not jjp.can_run():
            return
        # only the run this app started (PAD-253): quitting must not end a
        # session's run it merely saw on the rig
        if not self._started_here:
            self._release_remote()
            return
        if not (self._last_up or self._busy
                or self._info.get("cuse_daemons", "0") != "0"):
            return
        try:
            subprocess.run(jjp.rig_cmd_root("stop.sh"), timeout=120,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=_rig.CREATE_FLAGS)
        except Exception:                                  # noqa: BLE001
            pass
        self._release_remote()

    shutdown_sync = emulate_shutdown


TAB = EmulateJJPTab
