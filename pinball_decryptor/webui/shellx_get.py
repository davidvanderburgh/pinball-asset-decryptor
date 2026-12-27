"""My machines: get the maker's newer build of a machine's game (PAD-2443, PAD-2446).

Mixed into the ``shellx`` service beside :class:`.shellx_machines.MachinesMixin`.  The page's **Get 1.17** downloads
the maker's own file straight from the maker into a folder the owner picks, once they press it and never by itself,
then offers what can be done with it: Update to (a project's changes carried onto it), Send to machine, Build / flash
SD card, Copy to USB stick.  The download itself is :mod:`..plugins.stern.stern_downloads` for Stern (a card image, or
a USB update put on a stick) and :mod:`..core.maker_downloads` for every other maker (the one file its machines take).

State ``maker_get`` (its own key: a download's progress must not publish every row again), None when there is none::

    {"target": row id or address, "label": "Godzilla LE 1.17", "kind": "card" | "stick",
     "step": "look" | "download" | "unpack" | "copy" | "done" | "failed" | "stopped",
     "pct", "words", "path", "folder", "address", "can": ["update", "send", "flash", "usb"], "newer": "1.17",
     "maker": "Stern", "flash_words": what the flash button says}
"""

import logging
import os
import threading
import time

from . import compat
from .rpc import rpc
from .shellx_common import human_size, reveal_in_file_manager

log = logging.getLogger(__name__)

#: settings: the folder a maker's files were last downloaded into (its name is from when Stern was the only one)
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
    """Stern: why *offer* (:func:`stern_downloads.look`) has nothing to get for a machine on build *have*, or ``""``."""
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


def maker_refusal(offer, have, title, mfr):
    """The other makers: why *offer* (:func:`maker_downloads.look`) has nothing to get, or ``""``."""
    from ..core import machine_kinds, machines
    maker = machines.maker(mfr)
    if not offer:
        return "%s's page has no file of %s to download right now." % (maker, title)
    if offer.get("why"):
        return offer["why"]
    if have and not machine_kinds.newer(offer["version"], have):
        return "%s's newest build of %s is %s, and the machine already has it." % (
            maker, title, machines.version_words(mfr, offer["version"]))
    return ""


def notes(offer, plugin, path, project):
    """What to know about a downloaded file before it goes anywhere: the maker's own conditions, and for one that
    holds only what changed, how it gets onto the row's *project*."""
    said = [offer.get("note") or ""]
    if project and plugin is not None and plugin.patch_only(path):
        said.append("This update holds only the files that changed. To put it on your project, open the project and "
                    "use Apply Delta on the Write tab.")
    return " ".join(s for s in said if s)


def can_get(mfr, key):
    """True when PAD can download the maker's newer build of the game *key*."""
    from ..core import maker_downloads
    return bool(key) and maker_downloads.offered(mfr) and not maker_downloads.why_not(mfr, key)


def puts_on(mfr, path):
    """How the maker's own file at *path* gets onto the machine, *mfr* being the maker's plugin: ``(what to offer,
    why there is nothing to offer)``."""
    from ..core import usb_update
    if mfr.key in ("cgc", "jjp"):   # parity: dispatch, these machines take a card or an install stick PAD writes
        return ["flash"], ""
    if not usb_update.offered(mfr):
        return [], ""
    # the same file as both: the maker's own, not a build of PAD's
    plan = mfr.usb_update(path, path)
    if plan is None:
        return [], ""
    return ([], plan.why) if plan.why else (["usb"], "")


class GetMixin:
    """Needs MachinesMixin's rows and ``_enter``, ``self.app``, ``self.window``, ``self.ctx``, ``self.set``."""

    def _maker_get_init(self):
        self._sg = None
        self._sg_cancel = threading.Event()
        self._sg_run = 0
        self._sg_ended = None
        self.set(maker_get=None)

    def _sg_set(self, **changes):
        self._sg = dict(self._sg or {}, **changes)
        self.set(maker_get=dict(self._sg))

    def _sg_busy(self):
        return bool(self._sg) and self._sg.get("step") in BUSY

    def _sg_target(self, target):
        """What the page's *target* (a row's id, or a machine's address) is: its watch key, the build it has, its
        words, its address and whether it has a project.  None when PAD can't download its game."""
        from ..plugins.stern.machine_info import watch_key
        from .shellx_machines import update_why
        rows, _on, network = self._mach_last
        r = next((r for r in rows if r["id"] == target), None)
        if r is not None:
            mfr = r.get("mfr") or ""
            if not can_get(mfr, r.get("game")):
                return None
            # parity: dispatch, Stern lists one title on two boards
            key = watch_key(r["game"], r.get("spike3")) if mfr == "stern" else r["game"]
            return {"mfr": mfr, "key": key, "have": tuple(r.get("version") or ()),
                    "title": " ".join(x for x in (r.get("title"), r.get("edition")) if x) or r.get("name"),
                    "address": r.get("address") or "", "row": r["id"], "spike1": bool(r.get("spike1")),
                    # what the row's own Update to needs: a project, and nothing in the way of carrying it
                    "project": bool(r.get("transfer") and not update_why(r)),
                    # PAD-2500: a multi-boot of a maker other than Stern takes a changes-only file as it is
                    "multi": bool(r.get("multi") and r.get("shared_move"))}
        n = next((n for n in network if n["address"] == target), None)
        if n is None or not n.get("key"):
            return None
        # parity: only Stern machines answer PAD on the network
        return {"mfr": "stern", "spike1": False, "key": n["key"], "have": tuple(n.get("version") or ()), "title": n.get("title") or n["address"],
                "address": n["address"], "row": "", "project": False}

    # -- the download ------------------------------------------------------------------------------------------
    @rpc
    def machines_get(self, target, kind="card", then=""):
        """Download the maker's newer build for the machine *target*: its file (*kind* "card") into a folder, or
        Stern's update onto a USB stick ("stick").  *then* "update": Update to goes on with it once it is here."""
        from ..core import code_watch, machines
        if self._sg_busy():
            compat.messagebox.showinfo(
                "Download from %s" % self._sg["maker"],
                "%s is still downloading. Let it finish, or cancel it first." % self._sg["label"])
            return False
        t = self._sg_target(target)
        if t is None or not code_watch.allowed():
            return False
        maker = machines.maker(t["mfr"])
        # parity: dispatch, Stern gives a card image and a USB update, the others one file for both
        stern = t["mfr"] == "stern"
        if not stern:
            kind = "card"
        settings = self._mach_settings()
        settings = {} if settings is None else settings
        if kind == "stick":
            folder = compat.filedialog.askdirectory(title="Pick the USB stick to put the update on")
        else:
            last = settings.get(DIR_KEY) or ""
            folder = compat.filedialog.askdirectory(
                title="Pick a folder for the card image (it needs the room of a whole SD card)" if stern
                else "Pick a folder for the download",
                initialdir=last if os.path.isdir(last) else None)
        if not folder:
            return False
        folder = os.path.normpath(folder)
        if not os.path.isdir(folder):
            compat.messagebox.showerror("Download from %s" % maker, "That folder isn't there:\n    %s" % folder)
            return False
        if kind != "stick" and settings.get(DIR_KEY) != folder:
            settings[DIR_KEY] = folder
            self._mach_save()
        self._sg_start(target, t, kind, folder, then)
        return True

    def _sg_start(self, target, t, kind, folder, then, ended=None):
        """Start the download of :meth:`_sg_target`'s *t* into *folder*.  PAD-2553: with *ended* (an overnight update)
        that hears how it went, ``ended(step, words, path, refused)``, and nothing else is offered; *refused* when
        the maker has no file to give."""
        from ..core import machines
        maker = machines.maker(t["mfr"])
        self._sg_cancel = cancel = threading.Event()
        self._sg_run += 1
        self._sg_ended = ended
        run = self._sg_run
        self._sg = None
        self._sg_set(target=target, label=t["title"], kind=kind, step="look", pct=0, path="", folder=folder,
                     words="Asking %s what is out…" % maker, address=t["address"], can=[], newer="",
                     maker=maker, flash_words="Build / flash SD card")
        threading.Thread(target=self._sg_work, args=(run, t, kind, folder, then, cancel),
                         name="pad-maker-get", daemon=True).start()

    def _sg_work(self, run, t, kind, folder, then, cancel):
        from ..core import big_download, config, machines, maker_downloads
        from ..plugins.stern import stern_downloads
        mfr = t["mfr"]
        stern = mfr == "stern"      # parity: dispatch, each side has its own downloader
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
            if stern:
                offer = stern_downloads.look(t["key"])
                no = refusal(offer, kind, t["have"], t["title"])
            else:
                offer = maker_downloads.look(mfr, t["key"], have=t["have"])
                no = maker_refusal(offer, t["have"], t["title"], mfr)
            if no:
                post(self._sg_step, run, dict(step="failed", words=no), True)
                return
            got = offer if not stern else offer["card" if kind == "card" else "spk"]
            newer = machines.version_words(mfr, got["version"])
            post(self._sg_step, run, dict(label="%s %s" % (t["title"], newer), newer=newer))
            if not stern:
                path = maker_downloads.get(got, t["title"], newer, folder, progress=progress, cancel=cancel.is_set)
            elif kind == "stick":
                names = stern_downloads.get_stick(
                    got, folder, os.path.join(os.path.dirname(config.SETTINGS_FILE), "stern_updates"),
                    progress=progress, cancel=cancel.is_set)
                path = os.path.join(folder, names[0]) if names else folder
            else:
                path = stern_downloads.get_card(got, folder, progress=progress, cancel=cancel.is_set)
            on, note, whole = [], "", True
            if kind != "stick":
                # parity: Spike 1 machines have no network updater, and a card is all Stern's image goes on
                on = ((["send"] if t["address"] and not t["spike1"] else []) + ["flash"]) if stern else None
                if on is None:
                    plugin = next((m for m in self.window.manufacturers if m.key == mfr), None)
                    on, note = puts_on(plugin, path) if plugin is not None else ([], "")
                    whole = plugin is None or not plugin.patch_only(path)
                    note = " ".join(n for n in (note, notes(got, plugin, path, bool(t["project"]) and not t.get("multi"))) if n)
            if not whole and not t.get("multi"):    # nothing to move a project's changes onto
                t = dict(t, project=False)
            post(self._sg_done, run, t, path, then, on, note)
        except big_download.Cancelled:
            post(self._sg_step, run, dict(step="stopped", words=(
                "Stopped. What came down is kept: the same folder goes on from there." if kind == "card"
                else "Stopped. Nothing was left on the stick.")))
        except Exception as e:                          # noqa: BLE001 - said on the page, never raised
            log.exception("download from the maker")
            post(self._sg_step, run, dict(step="failed", words="Couldn't get it: %s" % (
                str(e) or e.__class__.__name__)))

    def _sg_step(self, run, changes, refused=False):
        if run == self._sg_run and self._sg:
            self._sg_set(**changes)
            if self._sg_ended is not None and changes.get("step") in ("failed", "stopped"):
                ended, self._sg_ended = self._sg_ended, None
                ended(changes["step"], changes["words"], "", refused)

    def _sg_done(self, run, t, path, then, on, note=""):
        if run != self._sg_run or not self._sg:
            return
        stick = self._sg["kind"] == "stick"
        can = [] if stick else (["update"] if t["project"] else []) + on
        words = ("On the stick. Put it in the machine's USB port and start the update from its service menu."
                 if stick else "%s\n%s" % (path, note) if note else path)
        # parity: dispatch, a Jersey Jack machine installs from a USB stick, not an SD card
        flash = "Make USB install stick" if t["mfr"] == "jjp" else "Build / flash SD card"
        self._sg_set(step="done", pct=100, path=path, words=words, can=can, flash_words=flash, mfr=t["mfr"])
        text = "%s is %s" % (self._sg["label"], "on the USB stick" if stick else "downloaded: %s" % path)
        self.window.append_log(text, "success")
        if self._sg_ended is not None:
            ended, self._sg_ended = self._sg_ended, None
            ended("done", words, path, False)
            return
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
        self.set(maker_get=None)
        return True

    # -- what is done with it ----------------------------------------------------------------------------------
    def _sg_card(self):
        """The downloaded file, or "" (said) when it is gone."""
        path = (self._sg or {}).get("path") or ""
        if (self._sg or {}).get("step") != "done" or self._sg.get("kind") != "card":
            return ""
        if not os.path.isfile(path):
            compat.messagebox.showerror("Download from %s" % self._sg["maker"], "The file isn't there any more:\n    %s" % path)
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
        """Update to: the row's project carried onto the downloaded file."""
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
        if not self._enter(self._sg["mfr"], path):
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
        if not path or not self._enter(self._sg["mfr"], path):
            return False
        opener = getattr(self.window, "_open_flash_dialog", None)
        return bool(opener and opener(initial_image=path, opened_file=True))

    @rpc
    def machines_get_usb(self):
        """The Copy to USB stick window with the downloaded file in it."""
        path = self._sg_card()
        if not path or not self._enter(self._sg["mfr"], path):
            return False
        svc = self.window.service("write")
        if svc is None:
            return False
        self.window.select_tab("write")
        self.ctx.loop.after(300, lambda: svc.usb_open(path))
        return True
