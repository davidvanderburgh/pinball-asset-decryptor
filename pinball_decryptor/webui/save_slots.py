"""The Save states card of an Emulate tab: list, save, load, rename, delete.

One set of page calls for every rig that can freeze its game (Spike 1, PAD-2502
Chicago Gaming).  A rig brings three scripts that take the same words::

    <list> list                          slot|<game/slot>|bytes|game|name|epoch
                                         total|bytes      free|bytes
    <list> label <game/slot> <name>      <list> delete <game/slot>
                                         pic|<game/slot>|jpg or png|<base64>
    <save> <slot>                        <load> <game/slot>

and a ``saves_mtime=`` line in its ``status.sh``, so the list is read again only
when something changed.  The page half is ``static/js/core/savestates.js``.
"""

import base64
import binascii
import hashlib
import os
import re
import subprocess
import threading
import time

from . import compat
from . import emulate_spike1_core as s1
from . import rig as _rig
from .emulate_jjp_common import rig_off
from .rpc import rpc
from ..core import wsl_up as _wsl_up

_SLOT_NAME = re.compile(r"[A-Za-z0-9_.-]+")

# ---- the slots' pictures (PAD-2723) ----------------------------------------
#: a picture no list has shown for this long is deleted
PIC_KEEP_S = 30 * 86400
PIC_MAX = 1024 * 1024


def pic_dir():
    """Where the slots' small pictures are kept for the page to show."""
    root = os.environ.get("PAD_SLOT_PICS")
    if root:
        return root
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                        "pinball_decryptor", "slot-pictures")


def keep_pic(kind, words):
    """One ``pic|`` record's picture as a file; its path, or None when it is
    no picture.  Named after what is in it, so a slot saved again gets another
    name and the page never shows the old one."""
    try:
        data = base64.b64decode(words, validate=True)
    except (binascii.Error, ValueError):
        return None
    if len(data) > PIC_MAX or not data.startswith(
            b"\x89PNG\r\n" if kind == "png" else b"\xff\xd8"):
        return None
    folder = pic_dir()
    path = os.path.join(folder, "%s.%s" % (hashlib.sha1(data).hexdigest(),
                                           "png" if kind == "png" else "jpg"))
    try:
        if os.path.isfile(path) and os.path.getsize(path) == len(data):
            os.utime(path)
            return path
        os.makedirs(folder, exist_ok=True)
        part = "%s.%d.part" % (path, threading.get_ident())
        with open(part, "wb") as f:
            f.write(data)
        os.replace(part, path)
    except OSError:
        return None
    return path


def prune_pics(now=None):
    """Delete the pictures no list has shown for a month."""
    now = time.time() if now is None else now
    try:
        for e in list(os.scandir(pic_dir())):
            if e.is_file() and now - e.stat().st_mtime > PIC_KEEP_S:
                os.remove(e.path)
    except OSError:
        pass


#: PAD-2735. One setting for every maker: the Spike 2 tab's own tick (``emulate_rewind`` in settings.json).
REWIND_TIP = ("Lets you take the game back 10 seconds and try again. Press F8 or the {where} Rewind button, "
              "up to six times in a row. On by default. Untick it to save memory on a small PC. Takes effect "
              "the next time the game starts.")


class SaveSlotsMixin:
    #: the word in front of the log's lines
    SLOTS_LOG = "Spike 1"
    SLOTS_LIST = "s1slots.sh"
    SLOTS_SAVE = "s1savestate.sh"
    SLOTS_LOAD = "s1restorestate.sh"
    #: a load needs a running game to take the place of
    SLOTS_LOAD_NEEDS_GAME = True

    #: what the Rewind tick says
    REWIND_TIP = REWIND_TIP.format(where="playfield window's")

    def _rewind_env(self):
        """What a start takes from the Rewind tick."""
        var = getattr(self.window, "emulate_rewind_var", None)
        return ["PAD_REWIND=0"] if var is not None and not var.get() else []

    # what a tab answers ------------------------------------------------
    def _slots_ok(self):
        """Can this PC and this game save at all?"""
        raise NotImplementedError

    def _slots_cmd(self, *args):
        """The command line of one of the rig's scripts, as root."""
        raise NotImplementedError

    def _running(self):
        raise NotImplementedError

    def _slot_game(self, game):
        """What the list calls a game."""
        return game

    # ------------------------------------------------------------------
    def _init_slots(self):
        self._slots_rows = []
        self._slots_mtime = None
        self._slots_busy = False

    def _slots_follow(self, info):
        """After a status poll: read the list again when a save was made or
        deleted, and once on the first poll, so it fills by itself."""
        sm = info.get("saves_mtime")
        # not while WSL is down: listing them would boot it (PAD-1457)
        if sm != self._slots_mtime and not info.get(_wsl_up.ASLEEP_KEY):
            self._slots_mtime = sm
            self.slots_refresh()

    @rpc
    def slots_refresh(self):
        """Re-read the slots as root, off the loop, and repaint."""
        if self._slots_busy or not self._slots_ok() or rig_off():
            return False
        self._slots_busy = True

        def run():
            rows, total, free, pics = [], None, None, {}
            try:
                out = subprocess.run(
                    self._slots_cmd(self.SLOTS_LIST, "list"),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    timeout=30, creationflags=_rig.CREATE_FLAGS)
                for line in out.stdout.decode("utf-8", "replace").splitlines():
                    p = line.strip().split("|", 5)
                    if p[0] == "slot" and len(p) >= 6:
                        rows.append({"ref": p[1], "bytes": p[2], "game": p[3],
                                     "label": p[4].strip(), "epoch": p[5]})
                    elif p[0] == "pic" and len(p) >= 4:
                        pics[p[1]] = keep_pic(p[2], p[3])
                    elif p[0] == "total" and len(p) >= 2:
                        total = p[1]
                    elif p[0] == "free" and len(p) >= 2:
                        free = p[1]
            except Exception:                              # noqa: BLE001
                pass
            for row in rows:
                row["pic"] = pics.get(row["ref"])
            prune_pics()

            def apply():
                self._slots_busy = False
                self._slots_rows = rows
                self._slots_paint(total, free)

            self._post(apply)

        threading.Thread(target=run, daemon=True).start()
        return True

    def _slots_paint(self, total=None, free=None):
        rows = []
        for row in self._slots_rows:
            rows.append({"ref": row["ref"],
                         "slot": row["ref"].split("/", 1)[-1],
                         "name": row["label"],
                         "game": self._slot_game(row["game"]),
                         "size": s1.fmt_size(row["bytes"]),
                         "saved": s1.fmt_when(row["epoch"]),
                         "at": row["epoch"], "pic": row.get("pic")})
        if self._slots_rows:
            n = len(self._slots_rows)
            text = "%d slot%s — %s on disk" % (n, "" if n == 1 else "s",
                                                s1.fmt_size(total))
            if free is not None:
                text += " · %s free (WSL disk)" % s1.fmt_size(free)
        else:
            text = "No save states yet — Save now snapshots the running game."
        self.set(slots=rows, slots_sum=text, slots_read=True)

    def _slot_op(self, cmd_args, doing, then_refresh=True):
        if self._refuse_off():
            return

        def run():
            self._slot_run(cmd_args, doing)
            if then_refresh:
                self._post(self.slots_refresh)

        threading.Thread(target=run, daemon=True).start()

    def _slot_run(self, cmd_args, doing):
        """Run one script and put what it says in the log.  Its exit code;
        None when it could not run."""
        try:
            out = subprocess.run(
                self._slots_cmd(*cmd_args),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=300, creationflags=_rig.CREATE_FLAGS)
            for line in out.stdout.decode("utf-8", "replace").splitlines():
                line = line.strip()
                if line:
                    self._log("%s: %s" % (self.SLOTS_LOG, line))
            return out.returncode
        except Exception as exc:                           # noqa: BLE001
            self._log("%s: %s failed: %s" % (self.SLOTS_LOG, doing, exc))
            return None

    @rpc
    def slot_save(self):
        """Save now: asks for the slot name ("quicksave" filled in), checks
        it, then saves."""
        if not self._running():
            compat.messagebox.showinfo(
                "Save state",
                "No game is running — start the emulator first, then Save "
                "now snapshots it mid-play.")
            return None
        name = compat.simpledialog.askstring(
            "Save state", "Slot name (letters, digits, _ . - only):",
            initialvalue="quicksave")
        if not name:
            return None
        name = name.strip()
        if not _SLOT_NAME.fullmatch(name):
            compat.messagebox.showerror(
                "Save state", "Slot names use letters, digits, _ . - only.")
            return None
        self.log("%s: saving the game to slot '%s'…" % (self.SLOTS_LOG, name))
        self._slot_op((self.SLOTS_SAVE, name), "save")
        return True

    @rpc
    def slot_load(self, ref=None):
        if not ref:
            compat.messagebox.showinfo("Load state", "Pick a slot to load.")
            return None
        if self.SLOTS_LOAD_NEEDS_GAME and not self._running():
            compat.messagebox.showinfo(
                "Load state",
                "The emulator is not running. Start it on the slot's title "
                "first — Load then swaps the running game for the slot.")
            return None
        self.log("%s: loading slot '%s'…" % (self.SLOTS_LOG, ref))
        self._slot_load(ref)
        return True

    def _slot_load(self, ref):
        self._slot_op((self.SLOTS_LOAD, ref), "load")

    @rpc
    def slot_rename(self, ref=None):
        """Rename…: asks for the new name with the current one filled in
        (Cancel changes nothing)."""
        if not ref:
            compat.messagebox.showinfo("Rename", "Pick a slot to rename.")
            return None
        row = next((r for r in self._slots_rows if r["ref"] == ref), None)
        label = compat.simpledialog.askstring(
            "Rename slot", "Name for %s:" % ref,
            initialvalue=(row or {}).get("label", ""))
        if label is None:
            return None
        self._slot_op((self.SLOTS_LIST, "label", ref, label), "rename")
        return True

    @rpc
    def slot_delete(self, ref=None):
        if not ref:
            compat.messagebox.showinfo("Delete", "Pick a slot to delete.")
            return None
        if not compat.messagebox.askyesno(
                "Delete slot", "Delete the save state %s?\n\n"
                "This frees its disk space and cannot be undone." % ref):
            return False
        self._slot_op((self.SLOTS_LIST, "delete", ref), "delete")
        return True
