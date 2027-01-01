"""The Emulate tab's "Sharper picture" row (PAD-2526).

Off, 1080p or 4K: the size the emulator draws the game's screen at.  A Spike 3 game's own screen is
1080p already, so there it is Off or 4K (PAD-2532).  The setting is kept on the rig's board
(``~/.pad-rig/hdvideo.conf``), so a VPX table that runs through the emulator follows it too, and a
game takes it at its next Start.  Spike 2 and Spike 3 share it.

The button makes a bigger copy of every video of the picked card with the upscaler "Sharpen with
AI" ships (``core/hd_videos.py``).  The copies stay on this computer for the emulator: a machine
plays a video only at its own size, so no card ever gets one.

With "Apply my replaced assets on top" ticked the videos are the ones the last Start laid over this
card (``rig.overrides_dir()``, ``rig.spike3_overrides_dir()``): the emulator plays exactly those files.

State: the ``hdv`` key of the tab's namespace, one dict (None: nothing to show).
"""
import json
import logging
import os
import threading
import time

from ..core import hd_videos, sharpen, sharpen_peek
from ..core.keep_awake import KeepAwake
from . import compat
from . import emulate_core as rig
from .tabs.base import rpc

log = logging.getLogger(__name__)

TITLE = "Sharper picture"
TEXT_OFF = "The game's screen is drawn at its own size."
TEXT_READING = "Reading the card's videos…"
TEXT_NO_CARD = "Pick a card to make its videos sharper too."
TEXT_NONE = "This card has no videos that can be made sharper."
TEXT_LOCKED = ("Unlock this card on the Extract tab to make its videos sharper "
               "too.")
TEXT_UNREAD = "This card's videos could not be read (see the log)."
TEXT_STOPPING = "Stopping…"
TEXT_NEXT = "Takes effect the next time you Start the game."
TEXT_REPLACED = ("Start the game once with your replaced videos, then their "
                 "sharper copies can be made too.")


def left_words(seconds):
    """How long is left, in words: rough, as the number is."""
    m = seconds / 60.0
    if m < 1.5:
        return "about a minute left"
    if m < 90:
        return "about %d minutes left" % round(m)
    if m < 48 * 60:
        return "about %d hours left" % round(m / 60)
    return "about %d days left" % round(m / 1440)


def size_words(size):
    return "4K" if size == 2160 else "%dp" % size


class HdVideosMixin:
    """Mixed into the Emulate tab service (tabs/emulate.py)."""

    def _hdv_init(self):
        self._hdv_token = 0
        self._hdv_found = None          # the card's clips, None: not read
        self._hdv_reading = False
        self._hdv_why = ""              # why the clips could not be listed
        self._hdv_need_start = False    # replaced videos no Start has prepared
        self._hdv_job = None            # {"size", "stop", "text", "pct"} while copies are made
        self._hdv_said = ""             # how the last run ended
        self._hdv_shown = 0.0
        self.set(hdv=None)

    def _hdv_mod(self):
        try:
            return hd_videos.rules(rig.rig_dir())
        except Exception:                                # noqa: BLE001
            log.exception("hdvideo")
            return None

    def _hdv_conf(self, mod):
        return os.path.join(os.path.expanduser("~"), ".pad-rig", mod.CONF_NAME)

    def _hdv_fb(self):
        """The size the picked card's game draws its screen at."""
        # parity: dispatch, each era's own screen size
        spike3 = self._spike3 or self._spike3_era()
        return hd_videos.FB_SPIKE3 if spike3 else hd_videos.FB

    def _hdv_sizes(self, mod):
        """The sizes that are bigger than the game's own."""
        return [n for n, wide in sorted(mod.SIZES.items()) if wide > self._hdv_fb()[0]]

    def _hdv_size(self, mod):
        """The size set, 0 for off: also a size this game's screen has already."""
        size = mod.load(self._hdv_conf(mod))["size"]
        return size if size in self._hdv_sizes(mod) else 0

    # -- the card's videos ---------------------------------------------
    def _hdv_replaced(self, card):
        """``(folder, missing)``: the files Start laid over *card*, "" for
        none, and whether edits are to be applied that no Start prepared."""
        assets = self._assets()
        if not assets or not self.emulate_overrides_var.get():
            return "", False
        from ..plugins.stern import engine, spike3_write
        # parity: dispatch, each era's Start stages its files its own way
        if self._spike3 or self._spike3_era():
            top = rig.spike3_overrides_dir()
            out = os.path.join(top, "files", "games.patch")
            try:
                with open(os.path.join(top, spike3_write.SET_MANIFEST), encoding="utf-8") as f:
                    got = json.load(f)
            except (OSError, ValueError):
                got = {}
        else:
            out = rig.overrides_dir()
            got = engine.read_override_manifest(out) or {}
        try:
            mine = rig._is_card(got.get("run_card") or got.get("card") or {},
                                os.stat(card), card)
        except OSError:
            mine = False
        same = os.path.normcase(str(got.get("assets") or "")) == \
            os.path.normcase(os.path.abspath(assets))
        return (out, False) if mine and same else ("", True)

    def _hdv_kick(self):
        """The card, its edits or the setting changed: list the videos again,
        off the loop.  Not while the setting is off: a card's first reading
        takes most of a minute, and nobody asked for it."""
        self._hdv_token += 1
        token = self._hdv_token
        mod = self._hdv_mod()
        card = self._card()
        self._hdv_found = None
        self._hdv_reading = False
        self._hdv_why = ""
        if (mod is None or not card
                or not os.path.isfile(card) or not self._hdv_size(mod)):
            self._hdv_paint()
            return
        self._hdv_reading = True
        self._hdv_paint()

        def run():
            need, why = False, ""
            try:
                over, need = self._hdv_replaced(card)
                found = hd_videos.clips(
                    mod, card, over,
                    lambda: token != self._hdv_token or self._stopped)
            except hd_videos.Locked:
                found, why = [], TEXT_LOCKED
            except Exception as exc:                     # noqa: BLE001
                log.exception("listing the card's videos")
                self._log("[emulate] sharper videos: the card's videos could "
                          "not be read: %s" % exc)
                found, why = [], TEXT_UNREAD
            self._post(self._hdv_apply, token, found, need, why)

        self._thread(run)

    def _hdv_apply(self, token, found, need, why=""):
        if token != self._hdv_token or found is None:
            return
        self._hdv_why = why
        self._hdv_found, self._hdv_need_start = found, need
        self._hdv_reading = False
        self._hdv_paint()

    def _hdv_on_show(self):
        """The tab came up: the card may have been unlocked, or copies cleared
        in Manage disk space, since."""
        if self._hdv_why:
            self._hdv_kick()
        else:
            self._hdv_paint()

    # -- the row --------------------------------------------------------
    def _hdv_paint(self):
        mod = self._hdv_mod()
        if mod is None:
            self.set(hdv=None)
            return
        size, job = self._hdv_size(mod), self._hdv_job
        ready = total = 0
        text, can = "", False
        if job:
            text = job["text"]
        elif not size:
            text = TEXT_OFF
        elif self._hdv_reading:
            text = TEXT_READING
        elif self._hdv_found is None:
            text = TEXT_NO_CARD
        elif self._hdv_why:
            text = self._hdv_why
        else:
            fb = self._hdv_fb()
            want = hd_videos.wanted(mod, self._hdv_found, size, fb)
            lack = hd_videos.missing(mod, self._hdv_found, size, fb)
            total, ready = len(want), len(want) - len(lack)
            can = bool(lack) and sharpen.supported()
            if not total:
                text = TEXT_NONE
            elif not lack:
                text = "Ready in %s: all %d of this card's videos." % (
                    size_words(size), total)
            else:
                text = ("Ready in %s: %d of this card's %d videos. The others "
                        "play at their own size." % (
                            size_words(size), ready, total))
            if self._hdv_said:
                text = self._hdv_said + " " + text
            if self._hdv_need_start:
                text += " " + TEXT_REPLACED
        self.set(hdv={
            "size": str(size), "text": text,
            "sizes": ["0"] + [str(n) for n in self._hdv_sizes(mod)], "can": can, "busy": bool(job),
            "stopping": bool(job and job["stop"]),
            "pct": job["pct"] if job else None,
            "ready": ready, "total": total, "film": self._hdv_film(job),
            "next": TEXT_NEXT if getattr(self, "_last_up", False) and size !=
            getattr(self, "_hdv_run_size", size) else ""})

    @staticmethod
    def _hdv_film(job):
        """The clip being made and the ones done (PAD-2766), or None."""
        film = job.get("film") if job else None
        if film is None or not film.name:
            return None
        now = film.now
        was, sharp = now.pair if now is not None else ("", "")
        return {"name": film.name, "before": was, "after": sharp,
                "n": job["n"], "of": job["of"], "part": round(job["part"], 3),
                "done": film.done[-sharpen_peek.KEEP:]}

    def _hdv_running_changed(self):
        """The run went up or down: what it was started with, and the files
        Start just prepared."""
        mod = self._hdv_mod()
        if mod is None:
            return
        if self._last_up:
            self._hdv_run_size = self._hdv_size(mod)
        self._hdv_kick()

    # -- the clicks -----------------------------------------------------
    @rpc
    def hdv_size(self, value):
        """Off (``"0"``), 1080p or 4K (``"2160"``)."""
        mod = self._hdv_mod()
        if mod is None or self._hdv_job:
            return False
        try:
            size = int(value)
            if size and size not in self._hdv_sizes(mod):
                return False
            mod.save(self._hdv_conf(mod), size, hd_videos.store())
        except (OSError, ValueError) as exc:
            self._log("[emulate] the sharper picture was not saved: %s" % exc)
            self._hdv_paint()
            return False
        self._hdv_said = ""
        self._log("[emulate] sharper picture: %s"
                  % (size_words(size) if size else "off"))
        self._hdv_kick()
        return True

    @rpc
    def hdv_make(self):
        """"Make sharper videos": every copy this card lacks."""
        mod = self._hdv_mod()
        if mod is None or self._hdv_job or not self._hdv_found:
            return False
        card, size, found = self._card(), self._hdv_size(mod), self._hdv_found
        fb = self._hdv_fb()
        lack = hd_videos.missing(mod, found, size, fb) if size else []
        if not lack:
            return False
        first = ("" if sharpen.installed() else
                 "PAD first downloads the sharpening tool (Real-ESRGAN, free "
                 "and open source), about %d MB.\n\n"
                 % (sharpen.download_size() // 1_000_000))
        minutes = max(1, round(hd_videos.seconds(lack) / 60))
        if not compat.messagebox.askyesno(
                TITLE,
                "Make %d video%s of this card in %s?\n\n"
                "That is %d minute%s of video and takes about %.1f GB on this "
                "computer. It runs on the graphics card: hours on a fast one, "
                "days on a slow one. The time left is shown once it is under "
                "way.\n\n%s"
                "You can stop at any time. The finished videos stay, and the "
                "next run goes on from there. Your card is not changed and "
                "nothing is sent anywhere."
                % (len(lack), "" if len(lack) == 1 else "s", size_words(size),
                   minutes, "" if minutes == 1 else "s",
                   max(0.1, hd_videos.space(lack, size, fb) / 1e9), first)):
            return False
        if self._hdv_job:
            return False
        job = self._hdv_job = {"size": size, "stop": False, "pct": None,
                               "text": "Getting ready…", "film": None,
                               "n": 0, "of": 0, "part": 0.0}
        self._hdv_said = ""
        self._hdv_paint()
        threading.Thread(target=self._hdv_work, args=(mod, card, found, size, fb, job),
                         name="hd-videos", daemon=True).start()
        return True

    @rpc
    def hdv_cancel(self):
        job = self._hdv_job
        if not job:
            return False
        job["stop"] = True
        job["text"] = TEXT_STOPPING
        self._hdv_paint()
        return True

    # -- the work (its own thread) ----------------------------------------
    def _hdv_show(self, job, text, pct, at_once=False):
        """At most four times a second."""
        now = time.monotonic()
        if job["stop"] or (now - self._hdv_shown < 0.25 and not at_once):
            return
        self._hdv_shown = now
        job["text"], job["pct"] = text, pct
        self._post(self._hdv_paint)

    def _hdv_work(self, mod, card, found, size, fb, job):
        def stop():
            return job["stop"] or self._stopped

        def fetched(done, total):
            self._hdv_show(job, "Downloading the sharpening tool…",
                           100.0 * done / total if total else None)

        def step(done, total, part, left):
            words = "Making video %d of %d in %s" % (
                min(done + 1, total), total, size_words(size))
            n = min(done + 1, total)
            another = n != job["n"]
            job.update(n=n, of=total, part=part)
            self._hdv_show(job, words + (", %s." % left_words(left)
                                         if left else "…"),
                           100.0 * (done + part) / max(1, total), another)
        say = lambda m, *_a: self._log("[emulate] sharper videos: %s" % m)  # noqa: E731
        try:
            with KeepAwake("Pinball Asset Decryptor is making sharper videos"):
                ok, why = sharpen.prepare(say, fetched, stop)
                if not ok:
                    raise hd_videos.Stopped(why)
                try:
                    job["film"] = sharpen_peek.Film(lambda: self._post(self._hdv_paint))
                except OSError:
                    log.warning("sharper videos: no pictures", exc_info=True)
                done, failed = hd_videos.make(
                    mod, card, found, size, fb, log=say, progress=step, cancel=stop,
                    film=job["film"])
            said = ("%d could not be made (see the log)." % failed
                    if failed else "")
            say("%d made%s" % (done, ", %d left as they are" % failed
                               if failed else ""))
        except sharpen.Cancelled:
            said = "Stopped."
            say("stopped; the finished ones are kept")
        except Exception as exc:                         # noqa: BLE001
            if not isinstance(exc, (hd_videos.Stopped, sharpen.Failed, OSError)):
                log.exception("making sharper videos")
            said = "Stopped: %s." % str(exc).rstrip(".")
            say("stopped: %s" % exc)
        if job["film"] is not None:
            job["film"].close()
        self._post(self._hdv_done, job, said)

    def _hdv_done(self, job, said):
        if self._hdv_job is job:
            self._hdv_job = None
        self._hdv_said = said
        self._hdv_paint()
