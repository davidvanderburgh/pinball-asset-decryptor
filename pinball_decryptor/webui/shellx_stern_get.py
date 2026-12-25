"""My machines: get Stern's newer build of a machine's game (PAD-2443).

Mixed into the ``shellx`` service beside :class:`.shellx_machines.MachinesMixin`.  The page's **Get 1.17** downloads
Stern's own card image (or its USB update) straight from Stern into a folder the owner picks, once they press it and
never by itself, then offers what can be done with it: Update to (a project's changes carried onto it), Send to
machine, Build / flash SD card.  The download itself is :mod:`..plugins.stern.stern_downloads`.

State ``stern_get`` (its own key: a download's progress must not publish every row again), None when there is none::

    {"target": row id or address, "label": "Godzilla LE 1.17", "kind": "card" | "stick",
     "step": "look" | "download" | "unpack" | "copy" | "done" | "failed" | "stopped",
     "pct", "words", "path", "folder", "address", "can": ["update", "send", "flash"], "newer": "1.17"}
"""

import logging
import os
import threading
import time

from . import compat
from .rpc import rpc
from .shellx_common import human_size, reveal_in_file_manager

log = logging.getLogger(__name__)

#: settings: the folder card images were last downloaded into
DIR_KEY = "stern_download_dir"
#: seconds between two looks at the progress on the page
SAY_EVERY = 0.5

BUSY = ("look", "download", "unpack", "copy")


def time_words(seconds):
    """About how long is left: ``"about 12 min left"``."""
    if seconds < 60:
        return "under a minute left"
    minutes = int(round(seconds / 60.0))
    if minutes < 90:
        return "about %d min left" % minutes
    return "about %d h %02d min left" % divmod(minutes, 60)


class Pace:
    """The words beside the bar: how much of how much, how fast (over the last ten seconds) and how long still."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._seen = []
        self._step = None

    def words(self, step, done, total):
        now = self._clock()
        if step != self._step:
            self._step, self._seen = step, []
        self._seen = [s for s in self._seen if now - s[0] <= 10] + [(now, done)]
        said = "%s of %s" % (human_size(done), human_size(total)) if total else human_size(done)
        t0, d0 = self._seen[0]
        if now - t0 >= 2 and done > d0:
            rate = (done - d0) / (now - t0)
            said += " · %s/s" % human_size(int(rate))
            if total > done:
                said += " · %s" % time_words((total - done) / rate)
        return said


def refusal(offer, kind, have, title):
    """Why *offer* (:func:`stern_downloads.look`) has nothing to get for a machine on build *have*, or ``""``."""
    from ..core import machine_kinds
    from ..plugins.stern.machine_info import short_version
    card, spk = offer.get("card"), offer.get("spk")
    got = offer.get("card" if kind == "card" else "spk")
    if got and (not have or machine_kinds.newer(got["version"], have)):
        return ""
    if kind == "card" and spk and (not have or machine_kinds.newer(spk["version"], have)):
        out = short_version(spk["version"])
        if card:
            return ("Stern's newest card image of %s is still %s. %s is out only as a USB update for now."
                    % (title, short_version(card["version"]), out))
        return "Stern has no card image of %s. %s is out only as a USB update." % (title, out)
    if kind == "stick" and card and (not have or machine_kinds.newer(card["version"], have)):
        return "Stern has %s %s only as a card image, not as a USB update." % (title, short_version(card["version"]))
    if got:
        return "Stern's newest build of %s is %s, and the machine already has it." % (title,
                                                                                       short_version(got["version"]))
    return "Stern's pages list nothing for %s right now." % title


class SternGetMixin:
    """Needs MachinesMixin's rows and ``_enter``, ``self.app``, ``self.window``, ``self.ctx``, ``self.set``."""

    def _stern_get_init(self):
        self._sg = None
        self._sg_cancel = threading.Event()
        self._sg_run = 0
        self.set(stern_get=None)

    def _sg_set(self, **changes):
        self._sg = dict(self._sg or {}, **changes)
        self.set(stern_get=dict(self._sg))

    def _sg_busy(self):
        return bool(self._sg) and self._sg.get("step") in BUSY

    def _sg_target(self, target):
        """What the page's *target* (a row's id, or a machine's address) is: its watch key, the build it has, its
        words, its address and whether it has a project.  None when it is no Stern machine PAD knows the game of."""
        from ..plugins.stern.machine_info import watch_key
        from .shellx_machines import update_why
        rows, _on, network = self._mach_last
        r = next((r for r in rows if r["id"] == target), None)
        if r is not None:
            # parity: PAD-2443 - Stern is the only maker with card images to download on a public page
            if r.get("mfr") != "stern" or not r.get("game"):
                return None
            return {"key": watch_key(r["game"], r.get("spike3")), "have": tuple(r.get("version") or ()),
                    "title": " ".join(x for x in (r.get("title"), r.get("edition")) if x) or r.get("name"),
                    "address": r.get("address") or "", "row": r["id"],
                    # what the row's own Update to needs: a project, and nothing in the way of carrying it
                    "project": bool(r.get("transfer") and not update_why(r))}
        n = next((n for n in network if n["address"] == target), None)
        if n is None or not n.get("key"):
            return None
        return {"key": n["key"], "have": tuple(n.get("version") or ()), "title": n.get("title") or n["address"],
                "address": n["address"], "row": "", "project": False}

    # -- the download ------------------------------------------------------------------------------------------
    @rpc
    def machines_get(self, target, kind="card", then=""):
        """Download Stern's newer build for the machine *target*: its card image (*kind* "card") into a folder, or
        its update onto a USB stick ("stick").  *then* "update": Update to goes on with it once it is here."""
        from ..core import code_watch
        if self._sg_busy():
            compat.messagebox.showinfo(
                "Download from Stern", "%s is still downloading. Let it finish, or cancel it first."
                % self._sg["label"])
            return False
        t = self._sg_target(target)
        if t is None or not code_watch.allowed():
            return False
        settings = self._mach_settings()
        settings = {} if settings is None else settings
        if kind == "stick":
            folder = compat.filedialog.askdirectory(title="Pick the USB stick to put the update on")
        else:
            last = settings.get(DIR_KEY) or ""
            folder = compat.filedialog.askdirectory(
                title="Pick a folder for the card image (it needs the room of a whole SD card)",
                initialdir=last if os.path.isdir(last) else None)
        if not folder:
            return False
        folder = os.path.normpath(folder)
        if not os.path.isdir(folder):
            compat.messagebox.showerror("Download from Stern", "That folder isn't there:\n    %s" % folder)
            return False
        if kind != "stick" and settings.get(DIR_KEY) != folder:
            settings[DIR_KEY] = folder
            self._mach_save()
        self._sg_cancel = cancel = threading.Event()
        self._sg_run += 1
        run = self._sg_run
        self._sg = None
        self._sg_set(target=target, label=t["title"], kind=kind, step="look", pct=0, path="", folder=folder,
                     words="Asking Stern what is out…", address=t["address"], can=[], newer="")
        threading.Thread(target=self._sg_work, args=(run, t, kind, folder, then, cancel),
                         name="pad-stern-get", daemon=True).start()
        return True

    def _sg_work(self, run, t, kind, folder, then, cancel):
        from ..core import big_download, config
        from ..plugins.stern import stern_downloads
        from ..plugins.stern.machine_info import short_version
        post = self.ctx.loop.post
        pace, said = Pace(), [0.0, ""]

        def progress(step, done, total):
            now = time.monotonic()
            words = pace.words(step, done, total) if now - said[0] >= SAY_EVERY or step != said[1] else None
            if words is None:
                return
            said[:] = [now, step]
            post(self._sg_step, run, dict(step=step, words=words, pct=int(done * 100 / total) if total else 0))

        try:
            offer = stern_downloads.look(t["key"])
            no = refusal(offer, kind, t["have"], t["title"])
            if no:
                post(self._sg_step, run, dict(step="failed", words=no))
                return
            got = offer["card" if kind == "card" else "spk"]
            newer = short_version(got["version"])
            post(self._sg_step, run, dict(label="%s %s" % (t["title"], newer), newer=newer))
            if kind == "stick":
                names = stern_downloads.get_stick(
                    got, folder, os.path.join(os.path.dirname(config.SETTINGS_FILE), "stern_updates"),
                    progress=progress, cancel=cancel.is_set)
                path = os.path.join(folder, names[0]) if names else folder
            else:
                path = stern_downloads.get_card(got, folder, progress=progress, cancel=cancel.is_set)
            post(self._sg_done, run, t, path, then)
        except big_download.Cancelled:
            post(self._sg_step, run, dict(step="stopped", words=(
                "Stopped. What came down is kept: the same folder goes on from there." if kind == "card"
                else "Stopped. Nothing was left on the stick.")))
        except Exception as e:                          # noqa: BLE001 - said on the page, never raised
            log.exception("download from Stern")
            post(self._sg_step, run, dict(step="failed", words="Couldn't get it: %s" % (
                str(e) or e.__class__.__name__)))

    def _sg_step(self, run, changes):
        if run == self._sg_run and self._sg:
            self._sg_set(**changes)

    def _sg_done(self, run, t, path, then):
        if run != self._sg_run or not self._sg:
            return
        stick = self._sg["kind"] == "stick"
        can = [] if stick else (["update"] if t["project"] else []) + (["send"] if t["address"] else []) + ["flash"]
        words = ("On the stick. Put it in the machine's USB port and start the update from its service menu."
                 if stick else path)
        self._sg_set(step="done", pct=100, path=path, words=words, can=can)
        text = "%s is %s" % (self._sg["label"], "on the USB stick" if stick else "downloaded: %s" % path)
        self.window.append_log(text, "success")
        if then == "update" and "update" in can and getattr(self, "_mach_open", False) \
                and not self.window._is_running():
            self.machines_get_update()
        else:
            self.window.toast(text if stick else "%s is downloaded. My machines (top bar) puts it on the machine."
                              % self._sg["label"], "success")

    @rpc
    def machines_get_cancel(self):
        self._sg_cancel.set()
        return True

    @rpc
    def machines_get_close(self):
        """Put the finished download's line away (the file stays)."""
        if self._sg_busy():
            return False
        self._sg = None
        self.set(stern_get=None)
        return True

    # -- what is done with it ----------------------------------------------------------------------------------
    def _sg_card(self):
        """The downloaded card image, or "" (said) when it is gone."""
        path = (self._sg or {}).get("path") or ""
        if (self._sg or {}).get("step") != "done" or self._sg.get("kind") != "card":
            return ""
        if not os.path.isfile(path):
            compat.messagebox.showerror("Download from Stern", "The card image isn't there any more:\n    %s" % path)
            return ""
        return path

    @rpc
    def machines_get_show(self):
        path = (self._sg or {}).get("path") or ""
        if not os.path.exists(path):
            return False
        reveal_in_file_manager(path)
        return True

    @rpc
    def machines_get_update(self):
        """Update to: the row's project carried onto the downloaded image."""
        path = self._sg_card()
        return bool(path) and bool(self.machines_update(self._sg["target"], path))

    @rpc
    def machines_get_send(self):
        """Send the downloaded image to the machine over the network, as the Network tab's Send an image does."""
        path = self._sg_card()
        address = (self._sg or {}).get("address")
        if not path or not address:
            return False
        from ..core import pad_ssh_key
        pad_ssh_key.select_machine(address)
        if not self._enter("stern", path):
            return False
        svc = self.window.service("network")
        if svc is None:
            return False
        svc.open_sub("remote")
        self.ctx.loop.after(300, lambda: svc.send_card(path, address))
        return True

    @rpc
    def machines_get_flash(self):
        """The Build / flash window with the downloaded image picked."""
        path = self._sg_card()
        if not path or not self._enter("stern", path):
            return False
        opener = getattr(self.window, "_open_flash_dialog", None)
        return bool(opener and opener(initial_image=path, opened_file=True))
