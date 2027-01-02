"""The Write tab's windows, as page dialogs.

* :class:`FlashDialog` - gui/flash_dialog.py's ``FlashImageDialog``: build an
  image and/or write one onto a card (a JJP stick, a JJP disk in a dock).
* :class:`DiagnoseDialog` - gui/diagnose_dialog.py's ``DiagnoseCardDialog``
  (CGC's "Card diagnostics…").
* :class:`ImageInfo` - the Tk window's Image Info window (the ⓘ badge).

Each keeps its state in Python and publishes a plain dict the page renders
(``write.flash`` / ``write.diag`` / ``write.info``); the page's edits come
back through the Write tab's ``@rpc`` methods.  The logic, the wording and
every confirmation are the Tk dialogs'; only the widgets are gone.  No raw
device I/O happens here: drives come from ``core.drives`` (advertised sizes),
and the writes run in the app's pipelines after the dialog has closed.
"""

import dataclasses
import os
import sys
import threading
import time

from . import compat
from ..core.drives import stick_words


def _fmt_size(n):
    """Decimal GB/MB size string for the readout (matches card packaging)."""
    if not n:
        return "unknown"
    if n >= 10 ** 9:
        return "%.2f GB" % (n / 10 ** 9)
    if n >= 10 ** 6:
        return "%.1f MB" % (n / 10 ** 6)
    return "%d bytes" % n


def _size_change(img_size, original_size):
    """' (0.19 GB more than the original's 3.21 GB)' or "" when the two are
    within a megabyte or the original's size is unknown."""
    if not original_size or not img_size:
        return ""
    diff = img_size - original_size
    if abs(diff) < 10 ** 6:
        return " (the same size as the original)"
    return (" (%s %s than the original's %s)"
            % (_fmt_size(abs(diff)), "more" if diff > 0 else "less",
               _fmt_size(original_size)))


def flash_words(mfr):
    """The manufacturer's flash-surface wording (flash_dialog._flash_words)."""
    noun = (getattr(mfr, "flash_medium_noun", None)
            or getattr(mfr, "direct_medium_noun", "SD card"))
    return {
        "noun": noun,
        "title": (getattr(mfr, "flash_dialog_title", None)
                  or "Build / flash %s image" % noun),
        "section": (getattr(mfr, "flash_section_label", None)
                    or "Write an image onto the %s" % noun),
        "action": getattr(mfr, "flash_action_word", None) or "flash",
        "confirm_verb": (getattr(mfr, "flash_confirm_verb", None)
                         or "write the image onto it"),
        "safety": (getattr(mfr, "flash_safety_text", None)
                   or getattr(mfr, "direct_safety_text", None)),
        "target_kind": (getattr(mfr, "flash_target_kind", None)
                        or getattr(mfr, "direct_target_kind", "sd_card")),
        "target_label": (getattr(mfr, "flash_target_label", None)
                         or "Target %s:" % noun),
        # the medium is formatted and the image's FILES copied onto it (a
        # JJP install stick), so any stick of the right printed size will
        # do: the readout names that size (PAD-1314)
        "size_class": bool(getattr(mfr, "flash_size_class", False)),
        "filetypes": [tuple(ft) for ft in
                      getattr(mfr, "flash_image_filetypes", None)
                      or (("SD-card image", "*.img *.raw *.bin"),
                          ("All files", "*.*"))],
    }


def _is_admin():
    try:
        from ..core.admin import is_admin
        return bool(is_admin())
    except Exception:                                   # noqa: BLE001
        return False


def _self_elevates():
    try:
        from ..core.elevated_flash import can_self_elevate
        return bool(can_self_elevate())
    except Exception:                                   # noqa: BLE001
        return False


def _enumerate(prefer):
    """(drives, pick) off the UI loop: the same enumeration Tk used."""
    try:
        from ..core.drives import list_physical_drives, pick_best_game_ssd
        drives = list_physical_drives()
        pick = pick_best_game_ssd(drives, prefer=prefer)
    except Exception:                                   # noqa: BLE001
        drives, pick = [], (None, None, None)
    return drives, pick


def _holds_windows(drive):
    """True when *drive* carries this PC's Windows volume (its drive letters
    include %SystemDrive%): never pre-selected as a write target."""
    if sys.platform != "win32" or drive is None:
        return False
    sysdrive = (os.environ.get("SystemDrive") or "C:").rstrip("\\").upper()
    letters = str(getattr(drive, "mount_label", "") or "").upper().split()
    return sysdrive in (s.rstrip("\\") for s in letters)


class FlashDialog:
    """The Build / flash dialog's state and logic (FlashImageDialog)."""

    #: What the menu-only tick says under itself, per state.
    MENU_NOTE_OK = ("For an SD card that already has this image on it: "
                    "writes the menu partition only, so the games, settings "
                    "and scores stay. It checks the card first, and refuses "
                    "if the card holds anything else.")
    MENU_NOTE_WHOLE = ("The whole image is written, games and all - what an "
                       "SD card needs the first time this image goes onto "
                       "it. The machine's settings and scores are replaced "
                       "too.")
    #: ...and with "Keep the SD card's settings..." ticked, which keeps them.
    MENU_NOTE_WHOLE_KEPT = ("The whole image is written, games and all - "
                            "what an SD card needs the first time this image "
                            "goes onto it.")

    #: "Keep the SD card's settings, audits and high scores" (PAD-736): a
    #: whole-image flash that puts the card's own data partition back.
    KEEP_LABEL = "Keep the SD card's settings, audits and high scores"
    KEEP_NOTE = ("The machine keeps them in the SD card's data partition. It "
                 "is read off the card first and goes back on in place of "
                 "the image's, so the machine starts where it left off. A "
                 "card with none (a new one) is refused before anything is "
                 "written.")
    #: "Keep my network settings" (PAD-1467, core/network_keep.py)
    NET_LABEL = "Keep my network settings on this card"
    NET_NOTE = ("This image is written with %s from this project put on it first: a copy is made, written and "
                "removed, and the image file itself is not changed. A score feed is not carried: it needs a "
                "build of the project.")
    #: PAD-2380: a Spike 3 card gets them after the image, with no copy made
    NET_NOTE_S3 = ("Puts %s from this project on the card once the image is written. The image file itself is not "
                   "changed. The machine forgets its Wi-Fi network: join it again from the machine's own menu.")
    #: PAD-2852: with "Only the boot menu" they go on after the menu, with no copy made
    NET_NOTE_MENU = ("Puts %s from this project on the card once the boot menu is written. The image file itself is "
                     "not changed.")
    #: PAD-1642: what the tick does NOT keep.  The Wi-Fi network a Spike 2 machine joined is one of the game's own
    #: settings (/data/nv/<game>/NVM, core/share_build.py), so a whole card written without the card's settings
    #: comes up with none: remote access on, and nothing to reach it over.  Dustin's Iron Maiden vanished that way.
    NET_WIFI_NOTE = ("Your machine's own Wi-Fi network is not one of them: the machine keeps it with its settings on "
                     "the SD card. Tick Keep the SD card's settings, audits and high scores as well, or the machine "
                     "has to join your Wi-Fi again from its own menu, and be switched off and on, before it "
                     "can be found.")
    MENU_NOTE_BUILD = ("A freshly built image has never been on this card, "
                       "so the whole of it has to be written.")
    MENU_NOTE_FRESH = ("This card was only just built or updated, so no SD "
                       "card holds it yet: the whole image has to be "
                       "written.")
    MENU_NOTE_UNFLASHED = ("This image has not been flashed onto an SD card "
                           "from here yet, so the whole of it is written, "
                           "games and all - what an SD card needs the first "
                           "time. If yours already has this image, tick this "
                           "to write only the menu; it checks the card "
                           "first.")

    #: What "Skip verify" says under itself once ticked (PAD-217): the risk,
    #: shown only to someone who asked for it.
    #: PAD-2457: the slow, whole way, by the plugin's ``flash_full_check``
    FULL_CHECK_LABELS = {
        "card": "Check the whole card \u2014 reads back all of it, not only what "
                "was written",
        "stick": "Write the whole stick again \u2014 not only the files that "
                 "changed",
    }
    SKIP_VERIFY_NOTE = ("\u26a0 Risky: the %s is not read back after "
                        "writing, so a bad %s or card reader can leave one "
                        "that looks fine here but fails on the machine "
                        "(SHELL ERROR, or it won't boot), with nothing to "
                        "say why. Only skip it with a %s and reader you "
                        "trust, and flash again with verify on if the "
                        "machine misbehaves.")

    def __init__(self, host, manufacturer, on_flash, initial_image=None,
                 on_build_flash=None, build_target="", can_build=False,
                 cannot_build_reason="", has_pending_changes=True,
                 initial_choices=None, on_choices=None, handed_in="",
                 fresh_image=False, flashed_fn=None, image_titles=None,
                 publish=None, ask_open=None, ask_save=None,
                 build_size=None, build_size_hint="", build_refusal=None,
                 image_size_hint=None, original_size=None,
                 original_path="", network_project="", opened_file=False,
                 window=None):
        self._host = host                  # the UI loop (post)
        #: the main window, busy and logging while a card is tested (PAD-2605)
        self._window = window
        self.testing = False
        self._test_stop = threading.Event()
        self._test_pct = 0.0
        self._test_step = ""
        self._test_text = self._test_kind = self._test_blank = ""
        self._tested = None         # (device path, verdict, real size if it is a fake) of the drive just tested
        #: (image path, its size, the card's size) -> what else the user can
        #: do when an image already built won't fit the card ("" for
        #: nothing), or None (Stern Spike 2: build it for the smaller 16 GB
        #: card, PAD-465)
        self._image_size_hint = image_size_hint
        # () -> (title, message) refusing the build, or None: asked FIRST
        # when Start builds, before any question here (Stern Spike 2: an SD
        # card size the original or this computer can't build), so a refused
        # build never follows an "Erase the SD card" confirmation
        self._build_refusal = build_refusal
        # The size of the image a build makes, when the Write tab knows it
        # (Stern Spike 2: the SD card size chosen there changes it).  With
        # Build ticked, the fit is checked against THIS rather than whatever
        # an earlier build left at the build path; None keeps that file.
        self._build_size = int(build_size) if build_size else None
        #: what else the user can do when the build won't fit the card: the
        #: words, or (card's size) -> the words, when they depend on it
        self._build_size_hint = build_size_hint or ""
        # the original image's size (the Write tab's original, PAD-1314):
        # what a build starts from, and what a built image is set against
        self._original_size = int(original_size) if original_size else None
        self._original_path = (os.path.normpath(original_path)
                               if original_path else "")
        self._mfr = manufacturer
        self._on_flash = on_flash
        self._on_build_flash = on_build_flash
        # PAD-1514: an image opened from Explorer is handed in like the
        # Multi-boot tab's card (write it as it is, nothing builds), with
        # its own wording
        self._opened_file = bool(opened_file)
        self._handed_in = handed_in or ("file" if self._opened_file else "")
        self._can_build = bool(can_build and on_build_flash is not None
                               and not self._handed_in)
        self._build_possible = on_build_flash is not None
        self._fresh_image = (os.path.normpath(initial_image)
                             if fresh_image and initial_image else "")
        self._flashed_fn = flashed_fn
        self._cannot_build_reason = cannot_build_reason
        self._has_pending_changes = has_pending_changes
        self._on_choices = on_choices
        self._publish = publish or (lambda d: None)
        self._ask_open = ask_open
        self._ask_save = ask_save
        self.words = flash_words(manufacturer)
        self._base_target_label = self.words["target_label"]
        self._image_titles = list(image_titles or [])
        self._targets = tuple(getattr(manufacturer, "flash_targets", ())
                              or ())
        self.target = self._targets[0][0] if self._targets else ""
        self.disk_mode = "full"
        self.from_path = ""
        self.drives = []
        self.selected = None
        self.drive_text = ""
        self._enum_id = 0
        self._menu_seen = None
        self.menu_offered = bool(getattr(manufacturer, "menu_flash_phases",
                                         ()))
        self.menu = False
        self.menu_enabled = False
        self.menu_note = ""
        # "Keep the SD card's settings, audits and high scores" (PAD-736):
        # remembered, like Build and Write - who keeps them once wants to
        # every time
        self.keep_offered = bool(getattr(manufacturer, "flash_keep_data",
                                         False))
        self.keep_data = bool(self.keep_offered
                              and isinstance(initial_choices, dict)
                              and initial_choices.get("keep_data"))
        # "Keep my network settings" (PAD-1467): offered when the project has any (remote access, Wi-Fi, remote
        # buttons), on unless the user turned it off - who set them up wants them on the card they write
        from ..core import network_keep as _nk
        self.net_project = network_project or ""
        self.net_platform = getattr(manufacturer, "flash_network_platform", "stern-spike2")
        self.net_said = (_nk.said(self.net_project, self.net_platform)
                         if getattr(manufacturer, "flash_keep_network", False) else "")
        self.net_offered = bool(self.net_said)
        self.net_keep = bool(self.net_offered and (not isinstance(initial_choices, dict)
                                                   or initial_choices.get("keep_network", True)))
        # "Skip verify" (PAD-217): off every time the dialog opens, never
        # remembered - the read-back is what catches a bad write
        self.verify_offered = bool(getattr(manufacturer, "flash_skip_verify",
                                           False))
        self.skip_verify = False
        # PAD-2457: off every time too - a rewrite reads back what it wrote
        self.full_label = self.FULL_CHECK_LABELS.get(
            getattr(manufacturer, "flash_full_check", "") or "", "")
        self.full_check = False
        self.closed = False
        self.build, self.write = self._opening_ticks(initial_choices)
        self.build_path = build_target or ""
        self.image_path = ""
        if (not self.build and initial_image
                and os.path.isfile(initial_image)):
            self.image_path = initial_image
        self._admin = _is_admin()
        self._elevates = _self_elevates()
        self._sync_sections(publish=False)
        self.refresh_drives()

    # ------------------------------------------------------------------
    def _opening_ticks(self, saved):
        if self._handed_in:
            return False, True
        if not isinstance(saved, dict) or not saved:
            return (self._can_build and self._has_pending_changes), True
        build = self._can_build and bool(
            saved.get("build", self._has_pending_changes))
        write = bool(saved.get("write", True))
        if not (build or write):
            return (self._can_build and self._has_pending_changes), True
        return build, write

    def _remember_choices(self):
        if self._on_choices is None or self._handed_in:
            return
        choices = {"write": bool(self.write)}
        if self._can_build:
            choices["build"] = bool(self.build)
        if self.keep_offered:
            choices["keep_data"] = bool(self.keep_data)
        if self.net_offered:
            choices["keep_network"] = bool(self.net_keep)
        try:
            self._on_choices(choices)
        except Exception:                               # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    @property
    def building(self):
        return bool(self.build and self._can_build)

    def _target(self):
        key = self.target if self._targets else ""
        for t in self._targets:
            if t[0] == key:
                return t
        return None

    def to_disk(self):
        t = self._target()
        return t is not None and t is not self._targets[0]

    def disk_modes(self):
        titles = self._image_titles
        return [("full", "everything: a fresh install (the disk is erased)"),
                ("menu", "only the boot menu (the games, settings and "
                         "scores stay)"),
                ("image0", "only image 0%s, from its own ISO" % (
                    (": " + titles[0]) if len(titles) > 0 and titles[0]
                    else " (root A)")),
                ("image1", "only image 1%s, from its own ISO" % (
                    (": " + titles[1]) if len(titles) > 1 and titles[1]
                    else " (root B)"))]

    def current_disk_mode(self):
        if not self.to_disk():
            return "full"
        keys = [k for k, _l in self.disk_modes()]
        return self.disk_mode if self.disk_mode in keys else "full"

    def start_label(self):
        action = self.words["action"]
        building, writing = self.building, bool(self.write)
        if building and writing:
            return "Build + %s" % action
        if building:
            return "Build image"
        if writing:
            return ("Flash image" if action == "flash"
                    else action[0].upper() + action[1:])
        return "Start"

    # ------------------------------------------------------------------
    # Test this card (PAD-2605, core/card_test.py)
    # ------------------------------------------------------------------
    TEST_TIP = ("Checks that the %s holds as much as it says and how fast it writes. Erases everything on it.")

    def _test_noun(self):
        noun = "disk" if self.to_disk() else self.words["noun"]
        return "card" if " or " in noun else noun       # CGC: "SD card or USB drive"

    def _whole_write(self):
        """The write about to start replaces everything: only then may the test erase it first."""
        return bool(self.write and self.current_disk_mode() == "full" and (self.building or not self.menu))

    def _clear_test(self):
        self._test_text = self._test_kind = self._test_blank = ""
        self._tested = None

    def _card_bytes(self, card):
        """The size of *card*: what the test found when the size it states is false, else what it states."""
        if self._tested and self._tested[0] == card.device_path and self._tested[2]:
            return self._tested[2]
        return card.size_bytes

    def test_state(self):
        noun = self._test_noun()
        return {"label": "Test this %s" % (noun if noun in ("disk", "USB stick") else "card"),
                "tip": self.TEST_TIP % noun,
                "enabled": bool(self.selected is not None and self._whole_write() and not self.testing),
                "running": self.testing, "stopping": self.testing and self._test_stop.is_set(),
                "pct": self._test_pct, "step": self._test_step,
                "text": self._test_text, "kind": self._test_kind, "blank": self._test_blank}

    def _on_it_now(self, card):
        """``(what is on *card*, the warning when it is no pinball card)`` for a question that erases it."""
        if self._tested and self._tested[0] == card.device_path:
            return "nothing: you just tested it", (
                "\n\n\u26a0 THE TEST SAYS NOT TO TRUST IT. Use another one."
                if self._tested[1] in ("fake", "bad") else "")
        # PAD-305: say what is ON the drive, and shout when it is not
        # a pinball card, so a wrong pick is caught at the last step
        from ..core import drives as _drives
        try:
            on_it = _drives.describe_contents(card)
            is_card = _drives.holds_stern_boot(card)
        except Exception:                               # noqa: BLE001
            on_it, is_card = "", True
        return on_it, (
            "" if is_card or self.words["target_kind"] != "sd_card"
            else "\n\n\u26a0 THIS DRIVE DOES NOT LOOK LIKE A "
                 "PINBALL SD CARD: it has no Stern boot partition. "
                 "Check it is not a USB stick or a backup drive "
                 "before you go on.")

    def test_card(self):
        """Ask, then test the picked drive.  True when the test started."""
        card, noun = self.selected, self._test_noun()
        if self.testing or card is None or not self._whole_write():
            return False
        mb = compat.messagebox
        if self._window is not None and self._window._running:
            mb.showinfo("Busy", "Finish or cancel the current operation before testing a card.")
            return False
        if _holds_windows(card):
            mb.showerror("Not this one", "This is the disk Windows runs from. It can't be tested.")
            return False
        on_it, alarm = self._on_it_now(card)
        kept = ("\n\nThe machine's settings, audits and high scores on it are erased too. To keep them, flash "
                "without testing." if self.keeping_data() else "")
        if not mb.askyesno(
                "Erase the %s and test it?" % noun,
                "Testing erases everything on this %s. There is no undo.\n\n  Target: %s\n  On it now: %s%s%s\n\n"
                "Erase it and run the test?" % (noun, card.display, on_it or "(could not tell)", alarm, kept),
                icon="warning"):
            return False
        if self.closed or self.testing or self.selected is not card:
            return False                                # the question was open for a while
        self._clear_test()
        self._test_stop.clear()
        self.testing, self._test_pct, self._test_step = True, 0.0, "Starting"
        if self._window is not None:
            self._window.set_running(True, "write")
            self._window._set_footer(run_label="Testing")
            self._window.set_status("Testing the %s" % noun)
        self.publish()
        threading.Thread(target=self._test_worker, args=(card, noun), daemon=True).start()
        return True

    def _test_worker(self, card, noun):
        from ..core import card_test
        from ..core.elevated_flash import test_card_with_privileges
        from ..core.rawdevice import FlashCancelled, FlashError
        last = [0.0]

        def _progress(done, total, text=""):
            now = time.monotonic()
            if done < total and now - last[0] < 0.1:
                return
            last[0] = now
            self._host.post(self._test_tick, 100.0 * done / total if total else 0.0, text)

        def _log(text, level="info"):
            if self._window is not None:
                self._host.post(self._window.append_log, text, level)

        verdict, blank, real = "", False, None
        try:
            result = test_card_with_privileges(card.device_path, log=_log, progress=_progress,
                                               cancel=self._test_stop.is_set)
            verdict, blank = result["verdict"], bool(result.get("blank"))
            real = result.get("real") if verdict == "fake" else None
            text = card_test.result_text(result, noun)
            kind = {"good": "ok", "slow": "warn"}.get(verdict, "err")
        except FlashCancelled as e:
            text, kind = str(e), "warn"
        except FlashError as e:
            text, kind = str(e), "err"
        except Exception as e:                          # noqa: BLE001
            text, kind = "The test failed: %s" % (str(e) or repr(e)), "err"
        if not verdict:
            _log(text, "warning" if kind == "warn" else "error")
        self._host.post(self._test_done, card, verdict, text, kind,
                        "The %s is now blank." % noun if blank else "", real)

    def _test_tick(self, pct, step):
        if not self.testing:
            return
        self._test_pct, self._test_step = pct, step
        if self._window is not None:
            self._window.set_progress(pct, 100)
        self.publish()

    def _test_done(self, card, verdict, text, kind, blank, real=None):
        self.testing = False
        self._test_text, self._test_kind, self._test_blank = text, kind, blank
        if verdict:
            self._tested = (card.device_path, verdict, real)
            # what the drive list said was on it is gone
            fresh = dataclasses.replace(card, mount_label="")
            self.drives = [fresh if d is card else d for d in self.drives]
            if self.selected is card:
                self.selected = fresh
        if self._window is not None:
            self._window.set_running(False)
            self._window.set_status("Ready")
        self.publish()

    def stop_test(self):
        if self.testing:
            self._test_stop.set()
            self.publish()

    def _sync_sections(self, publish=True):
        if self.building:
            self.image_path = self.build_path
        self._sync_menu_only()
        if publish:
            self.publish()

    def keeping_data(self):
        """True when the write about to start keeps the card's own
        settings, audits and high scores (a whole-image flash only: the
        menu-only write keeps them anyway)."""
        return bool(self.keep_offered and self.keep_data and self.write
                    and not self.menu and not self.to_disk())

    def keeping_network(self):
        """True when the write about to start puts the project's network options on the card (PAD-1467): a flash
        of an image as it is, whole or (PAD-2852) only its boot menu - a build carries them already."""
        return bool(self.net_offered and self.net_keep and self.write and not self.building
                    and not self.to_disk())

    def _net_note(self):
        """What the ticked "Keep my network settings" does, for this platform's card."""
        if self.net_platform == "stern-spike3":  # parity: dispatch, options go on after the image (PAD-2380)
            return self.NET_NOTE_S3 % self.net_said
        if self.menu:
            return self.NET_NOTE_MENU % self.net_said
        return (self.NET_NOTE % self.net_said
                + ("" if self.keeping_data() or not self.keep_offered else " " + self.NET_WIFI_NOTE))

    def skipping_verify(self):
        """True when the write about to start will not be read back."""
        return bool(self.verify_offered and self.skip_verify and self.write
                    and not self.to_disk())

    def checking_all(self):
        """True when the write about to start does the whole card or stick."""
        return bool(self.full_label and self.full_check and self.write
                    and not self.to_disk() and not self.skipping_verify())

    def _was_flashed(self, img):
        if self._flashed_fn is None:
            return False
        try:
            return bool(self._flashed_fn(img))
        except Exception:                               # noqa: BLE001
            return False

    def _sync_menu_only(self):
        from ..core.rawdevice import menu_write_plan
        writing, building = bool(self.write), self.building
        why = ""
        flashed = False
        img = (self.image_path or "").strip().strip('"')
        fresh = bool(self._fresh_image and img
                     and os.path.normpath(img) == self._fresh_image)
        can = bool(writing and not building and not fresh
                   and self.menu_offered)
        if can:
            try:
                menu_write_plan(img)
            except Exception:                           # noqa: BLE001
                can = False
            else:
                flashed = self._was_flashed(img)
        elif writing and building:
            why = self.MENU_NOTE_BUILD
        elif writing and fresh:
            why = self.MENU_NOTE_FRESH
        self.menu_enabled = can
        if not can:
            self.menu = False
        elif self._menu_seen != self.image_path:
            self.menu = flashed
        self._menu_seen = self.image_path
        if can:
            why = (self.MENU_NOTE_OK if self.menu
                   else (self.MENU_NOTE_WHOLE_KEPT if self.keeping_data()
                         else self.MENU_NOTE_WHOLE) if flashed
                   else self.MENU_NOTE_UNFLASHED)
        self.menu_note = why

    def _image_hint(self, path, size, card_size):
        """What else to do with an image already built that won't fit the
        card (the *image_size_hint* callback's words), or ""."""
        if self._image_size_hint is None:
            return ""
        try:
            return self._image_size_hint(path, size, card_size) or ""
        except Exception:                               # noqa: BLE001
            return ""

    def _build_hint(self, card_size):
        """What else to do when the build won't fit a card of *card_size*
        bytes (*build_size_hint*), or ""."""
        hint = self._build_size_hint
        if callable(hint):
            try:
                hint = hint(card_size)
            except Exception:                           # noqa: BLE001
                hint = ""
        return hint or ""

    # ------------------------------------------------------------------
    def _image_bytes(self, img):
        """How big a card the file *img* needs: its size, or what the maker
        makes of it (a pinHeck game's update, PAD-2504)."""
        if not img or not os.path.isfile(img):
            return None
        return max(os.path.getsize(img), self._mfr.flash_needs_bytes(img))

    def readout(self):
        """(text, kind) - kind is "gray" | "err" | "ok"."""
        if not self.write:
            return "", "gray"
        building = self.building
        img = (self.image_path or "").strip()
        img_size = self._image_bytes(img)
        if building and self._build_size:
            img_size = self._build_size
        card = self.selected
        card_size = self._card_bytes(card) if card else None
        if building and img_size is None:
            if self._original_size and self.words["size_class"]:
                if card_size and self._original_size > card_size:
                    return ("⚠ The original alone is %s, larger than the "
                            "%s %s, so the build won't fit. Use %s."
                            % (_fmt_size(self._original_size),
                               self.words["noun"], _fmt_size(card_size),
                               self._need(self._original_size)), "err")
                return ("The build is about the size of the original "
                        "(%s), plus whatever your changes add: %s. It is "
                        "checked against the %s before anything is erased."
                        % (_fmt_size(self._original_size),
                           self._need(self._original_size),
                           self.words["noun"]), "gray")
            return ("The image is built first — its size is checked "
                    "against the card before writing.", "gray")
        if img_size is None:
            return "", "gray"
        # how it sets against the original it was built from (PAD-1314);
        # with Build ticked and no size known up front, the size is the one
        # an earlier build left at the build path, so it says so
        label = ("Last build" if building and not self._build_size
                 else "Image")
        change = ""
        if (not (building and self._build_size) and self._original_size
                and img and os.path.normpath(img) != self._original_path):
            change = _size_change(img_size, self._original_size)
        if self.to_disk():
            mode = self.current_disk_mode()
            if card is None:
                return ("Image: %s  •  pick the game's disk."
                        % _fmt_size(img_size), "gray")
            if mode == "menu":
                return ("Image %s  →  %s: only the boot menu is replaced; "
                        "the disk must already hold this install (it is "
                        "checked first)." % (_fmt_size(img_size),
                                             card.display), "gray")
            if mode.startswith("image"):
                src = (self.from_path or "").strip()
                return ("Image %s  →  %s: only image %s is replaced, from "
                        "%s; the disk must already hold this install (it is "
                        "checked first)."
                        % (_fmt_size(img_size), card.display, mode[-1],
                           os.path.basename(src) if src
                           else "an ISO still to pick"),
                        "gray" if src else "err")
            return ("Image %s  →  %s: the whole disk is erased and the game "
                    "installed onto it, as the machine's installer would."
                    % (_fmt_size(img_size), card.display), "gray")
        noun = self.words["noun"]
        need = (" — needs %s" % self._need(img_size)
                if self.words["size_class"] else "")
        if card is None:
            return ("%s: %s%s%s  •  pick a target %s."
                    % (label, _fmt_size(img_size), change, need, noun),
                    "gray")
        if card_size and img_size > card_size:
            if building and self._build_size:
                return ("⚠ The build will be %s, larger than the %s %s — it "
                        "won't fit. Use a larger %s%s."
                        % (_fmt_size(img_size), noun, _fmt_size(card_size),
                           noun, (", " + self._build_hint(card_size))
                           if self._build_hint(card_size) else ""), "err")
            if self.words["size_class"]:
                return ("⚠ %s %s%s is larger than the %s %s — it won't "
                        "fit. Use %s."
                        % (label, _fmt_size(img_size), change, noun,
                           _fmt_size(card_size), self._need(img_size)),
                        "err")
            hint = self._image_hint(img, img_size, card_size)
            return ("⚠ %s %s%s is larger than the %s %s — it won't fit. "
                    "Use a larger %s%s." % (label, _fmt_size(img_size), change,
                                            noun, _fmt_size(card_size), noun,
                                            (", " + hint) if hint else ""),
                    "err")
        if card_size:
            return ("%s %s%s  →  %s %s   ✓ fits"
                    % (label, _fmt_size(img_size), change, noun,
                       _fmt_size(card_size)), "ok")
        return ("%s %s%s  →  %s size unknown (it will be checked before "
                "writing)%s" % (label, _fmt_size(img_size), change, noun,
                                (". It needs %s." % self._need(img_size))
                                if need else ""), "gray")

    def _need(self, n):
        """'a 4 GB USB stick or larger' for an image of *n* bytes."""
        return stick_words(n, self.words["noun"])

    def state(self):
        building, writing = self.building, bool(self.write)
        noun = self.words["noun"]
        header = (getattr(self._mfr, "flash_header", None)
                  or "Build an image and/or write one onto a %s" % noun)
        intro = ("Tick both to test changes on the machine in one step: "
                 "build a fresh image, then put it straight onto the %s."
                 % noun)
        title = self.words["title"]
        if self._opened_file:
            title = "Flash %s image" % noun
            header = "Write %s onto the %s" % (
                os.path.basename(self.image_path or "") or "this image", noun)
            intro = ("The image you opened, as it is: nothing here builds "
                     "or changes it. Pick the %s below and press %s; "
                     "nothing is written until you confirm." % (
                         noun, self.start_label()))
        elif self._handed_in:
            title = "Flash %s image" % noun
            header = "Write the %s card onto the %s" % (self._handed_in,
                                                          noun)
            intro = ("The card the %s tab made, as it is: nothing here "
                     "builds or changes it. Pick the %s below; nothing is "
                     "written until you confirm." % (self._handed_in, noun))
        text, kind = self.readout()
        to_disk = self.to_disk()
        mode = self.current_disk_mode()
        show_targets = (len(self._targets) > 1
                        and sys.platform in ("win32", "linux"))
        unc = ""
        if sys.platform == "win32" and self._admin:
            unc = ("Running as administrator: Windows hides mapped network "
                   "drive letters (e.g. W:) from elevated apps. If your "
                   "project or build location is on a network share, use "
                   "its full \\\\server\\share path, not a drive letter.")
        admin_note = ""
        if not self._admin:
            admin_note = ("You may be asked to approve administrator access "
                          "when the card write starts." if self._elevates
                          else "Writing the card needs administrator access. "
                               "Re-launch the app as an administrator, then "
                               "reopen this dialog.")
        drives = [{"i": i, "display": d.display}
                  for i, d in enumerate(self.drives)]
        sel = (self.drives.index(self.selected)
               if self.selected is not None and self.selected in self.drives
               else None)
        return {
            "title": title, "header": header, "intro": intro,
            "handed_in": bool(self._handed_in),
            "build_possible": self._build_possible,
            "can_build": self._can_build,
            "cannot_build_reason": (
                "" if self._can_build or not self._build_possible
                else (self._cannot_build_reason
                      or "Set the original image, assets folder and build "
                         "location on the Write tab first.")),
            "build": bool(self.build), "building": building,
            "build_path": self.build_path,
            "write": writing, "section": self.words["section"],
            "image_path": self.image_path,
            "image_enabled": bool(writing and not building),
            "targets": ([{"key": k, "label": t} for k, t, _kind
                         in self._targets] if show_targets else []),
            "target": self.target,
            "show_disk_mode": bool(to_disk),
            "disk_modes": [{"value": k, "label": lbl}
                           for k, lbl in self.disk_modes()],
            "disk_mode": mode,
            "show_from": bool(to_disk and mode.startswith("image")),
            "from_path": self.from_path,
            "menu_offered": self.menu_offered, "menu": bool(self.menu),
            "menu_enabled": bool(self.menu_enabled),
            "menu_note": self.menu_note,
            "keep_offered": bool(self.keep_offered and not self.to_disk()),
            "keep_label": self.KEEP_LABEL,
            "keep_data": bool(self.keep_data and not self.menu),
            "keep_enabled": bool(writing and not self.menu),
            "keep_note": self.KEEP_NOTE if self.keeping_data() else "",
            "net_offered": bool(self.net_offered and not self.to_disk() and not building),
            "net_label": self.NET_LABEL,
            "net_keep": bool(self.net_keep),
            "net_enabled": bool(writing),
            "net_note": self._net_note() if self.keeping_network() else "",
            "verify_offered": bool(self.verify_offered
                                   and not self.to_disk()),
            "skip_verify": bool(self.skip_verify),
            "skip_verify_enabled": writing,
            "skip_verify_note": (
                self.SKIP_VERIFY_NOTE % (noun, noun, noun)
                if self.skipping_verify() else ""),
            "full_offered": bool(self.full_label and not self.to_disk()),
            "full_label": self.full_label,
            "full_check": bool(self.full_check
                               and not self.skipping_verify()),
            "full_enabled": bool(writing and not self.skipping_verify()),
            "target_label": self.words["target_label"],
            "drives": drives, "drive": sel, "drive_text": self.drive_text,
            "drives_enabled": writing and not self.testing,
            "test": self.test_state(),
            "readout": text, "readout_kind": kind,
            "safety": self.words["safety"] or "",
            "unc_note": unc, "admin_note": admin_note,
            "start_label": self.start_label(),
            "start_enabled": bool((building or writing) and not self.testing),
        }

    def publish(self):
        if not self.closed:
            self._publish(self.state())

    # ------------------------------------------------------------------
    # the page's edits
    # ------------------------------------------------------------------
    def set(self, key, value):
        if self.testing and key in ("drive", "target", "write", "disk_mode", "menu"):
            self.publish()          # what the test is running on stays picked
            return
        if key == "skip_verify":
            if self.verify_offered:
                self.skip_verify = bool(value)
                self.publish()
            return
        if key == "full_check":
            if self.full_label and not self.skipping_verify():
                self.full_check = bool(value)
                self.publish()
            return
        if key == "keep_data":
            if self.keep_offered and not self.menu:
                self.keep_data = bool(value)
                self._sync_sections()
            return
        if key == "keep_network":
            if self.net_offered:
                self.net_keep = bool(value)
                self.publish()
            return
        if key in ("build", "write", "menu"):
            if key == "build" and not self._can_build:
                return
            if key == "menu" and not self.menu_enabled:
                return
            setattr(self, key, bool(value))
            if key == "menu":
                # the note follows the tick (flash_dialog: the tick's own
                # command is _sync_sections)
                self._sync_sections()
            else:
                self._sync_sections()
            return
        if key == "build_path":
            self.build_path = str(value or "")
            if self.building:
                self.image_path = self.build_path
                self._sync_menu_only()
        elif key == "image_path":
            if self.building:
                return
            self.image_path = str(value or "")
            self._sync_menu_only()
        elif key == "from_path":
            self.from_path = str(value or "")
        elif key == "target":
            if value in [t[0] for t in self._targets]:
                self.target = value
                self._on_target_changed()
                return
        elif key == "disk_mode":
            self.disk_mode = str(value or "full")
        elif key == "drive":
            try:
                idx = int(value)
            except (TypeError, ValueError):
                idx = -1
            picked = (self.drives[idx]
                      if 0 <= idx < len(self.drives) else None)
            if picked is not self.selected:
                self._clear_test()
            self.selected = picked
        self.publish()

    def _on_target_changed(self):
        t = self._target()
        if t is None:
            return
        self.words["target_kind"] = t[2]
        self.words["target_label"] = ("Target disk:" if self.to_disk()
                                      else self._base_target_label)
        self.selected = None
        self.refresh_drives()

    def browse(self, which):
        if which == "build":
            if not self.building or self._ask_save is None:
                return None
            cur = (self.build_path or "").strip()
            initial_dir = os.path.dirname(cur) if cur else ""
            if initial_dir and not os.path.isdir(initial_dir):
                initial_dir = ""
            path = self._ask_save(
                "write_flash_build", "Build the image to…",
                initialfile=os.path.basename(cur) if cur else "",
                filetypes=self.words["filetypes"], initialdir=initial_dir)
            if path:
                self.set("build_path", os.path.normpath(path))
            return path
        if which == "image":
            if not (self.write and not self.building) or \
                    self._ask_open is None:
                return None
            cur = (self.image_path or "").strip()
            initial = ""
            if cur:
                parent = os.path.dirname(cur)
                if parent and os.path.isdir(parent):
                    initial = parent
            path = self._ask_open(
                "write_flash_image",
                "Select the %s" % self.words["filetypes"][0][0],
                self.words["filetypes"], initialdir=initial)
            if path:
                self.set("image_path", path)
            return path
        if which == "from":
            if self._ask_open is None:
                return None
            path = self._ask_open(
                "write_flash_from", "Select the image's own install ISO",
                self.words["filetypes"])
            if path:
                self.set("from_path", path)
            return path
        return None

    # ------------------------------------------------------------------
    # drives
    # ------------------------------------------------------------------
    def refresh_drives(self):
        if self.testing:
            return
        self._clear_test()
        self._enum_id += 1
        my_id = self._enum_id
        self.drives = []
        self.selected = None
        self.drive_text = "Detecting drives…"
        self.publish()
        prefer = self.words["target_kind"]

        def _worker():
            drives, pick = _enumerate(prefer)
            self._host.post(self._apply_drives, my_id, drives, pick)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_drives(self, my_id, drives, pick):
        if self.closed or my_id != self._enum_id:
            return
        from ..core.drives import visible_drives
        prefer = self.words["target_kind"]
        best = pick[0] if pick else None
        drives = visible_drives(drives, prefer=prefer,
                                keep=[best] if best else ())
        self.drives = list(drives)
        if not drives:
            self.drive_text = "(no drives found — click Refresh)"
            self.selected = None
            self.publish()
            return
        if best is None and prefer == "usb_stick":
            self.drive_text = ("(no USB stick detected — pick one, or "
                               "connect it and click Refresh)")
            self.selected = None
            self.publish()
            return
        conf = pick[1] if pick and len(pick) > 1 else None
        if prefer == "sd_card" and (best is None or (
                len(drives) > 1 and conf != "high")):
            # PAD-305: a guess is not a pick.  "The smallest external" chose
            # a 30.8 GB SanDisk stick over the 31.9 GB card beside it and the
            # flash erased the stick; with more than one drive, only a drive
            # that IS the card (its boot partition says so) is pre-selected.
            self.selected = None
            why = (pick[2] if pick and len(pick) > 2 and pick[2] else
                   "PAD could not tell which drive is the SD card")
            self.drive_text = "(pick the SD card yourself: %s)" % why
            self.publish()
            return
        chosen = best if (best and best in drives) else drives[0]
        if _holds_windows(chosen):
            # PAD-1514: with no card in the reader the only drive listed can
            # be the PC's own disk, and an image opened from Explorer leaves
            # one press before the erase question: never start on Windows'
            # disk, the user picks
            self.selected = None
            self.drive_text = ("(pick the %s yourself: the drive found is "
                               "this PC's Windows disk)"
                               % self.words.get("noun", "drive"))
            self.publish()
            return
        self.selected = chosen
        self.drive_text = ""
        self.publish()

    # ------------------------------------------------------------------
    # Start
    # ------------------------------------------------------------------
    def start(self):
        """Validate, confirm and hand off.  True when the dialog closed."""
        if self.testing:
            return False
        mb = compat.messagebox
        building = self.building
        writing = bool(self.write)
        noun = self.words["noun"]
        if not (building or writing):
            return False
        if building and self._build_refusal is not None:
            try:
                refused = self._build_refusal()
            except Exception:                           # noqa: BLE001
                refused = None      # the build's own checks still run
            if refused:
                mb.showerror(*refused)
                return False
        build_path = (self.build_path or "").strip() if building else None
        if building and not build_path:
            mb.showwarning(
                "No build location",
                "Pick where the built image should be written (Build to:).")
            return False
        if building and not self._has_pending_changes:
            if not mb.askyesno(
                    "Nothing modified",
                    "No modified files were detected, so this will build a "
                    "copy of the original image with no changes.\n\nBuild "
                    "anyway?", icon="warning"):
                return False
        if building and self.to_disk():
            mb.showwarning(
                "Build first",
                "Build the image first, then reopen this dialog to install "
                "the finished image onto the disk - or choose the stick to "
                "build and make a stick in one step.")
            return False
        img = (self.image_path or "").strip()
        card = self.selected
        if writing:
            if not building and (not img or not os.path.isfile(img)):
                what = self.words["filetypes"][0][0]
                mb.showwarning(
                    "No image",
                    ("Pick a %s." % what if self._handed_in else
                     "Pick a %s — or tick \"Build a fresh image\" to build "
                     "one first." % what))
                return False
            if card is None:
                mb.showwarning(
                    "No %s selected" % noun,
                    "Pick a target %s from the dropdown. If it's empty, "
                    "connect the %s and click Refresh." % (noun, noun))
                return False
            if (not building and not self._has_pending_changes
                    and not self._handed_in):
                if not mb.askyesno(
                        "Nothing modified",
                        "Nothing was modified this session.\n\nFlashing "
                        "writes a whole pre-built or backup image onto the "
                        "card, independent of any edits here — expected if "
                        "you're restoring a backup or re-flashing an image "
                        "you built earlier.\n\nFlash anyway?",
                        icon="warning"):
                    return False
            card_size = self._card_bytes(card)
            if (not building and card_size and not self.to_disk()
                    and self._image_bytes(img) > card_size):
                hint = self._image_hint(img, self._image_bytes(img),
                                        card_size)
                mb.showerror(
                    "Image too big",
                    "The image (%s) is larger than the %s (%s). Use a "
                    "larger %s%s." % (_fmt_size(self._image_bytes(img)), noun,
                                      _fmt_size(card_size), noun,
                                      (", " + hint) if hint else ""))
                return False
            # the same check for a build, when its size is known up front:
            # refused now, not after the build when the chained write is
            if (building and self._build_size and card_size
                    and not self.to_disk()
                    and self._build_size > card_size):
                mb.showerror(
                    "Image too big",
                    "The build will be %s, larger than the %s (%s). Use a "
                    "larger %s%s." % (_fmt_size(self._build_size), noun,
                                      _fmt_size(card_size), noun,
                                      (", " + self._build_hint(
                                          card_size))
                                      if self._build_hint(card_size)
                                      else ""))
                return False
            flash_what = (os.path.basename(build_path)
                          if building else os.path.basename(img))
            verb = self.words["confirm_verb"]
            mode = self.current_disk_mode()
            unverified = ("\n\nSkip verify is ticked: the %s will NOT be "
                          "read back afterwards, so a bad write is not "
                          "caught here." % noun
                          if self.skipping_verify() else "")
            kept = ("\n\nThe machine's settings, audits and high scores on "
                    "it are kept: they are read off the %s first and put "
                    "back. A %s with none is refused before anything is "
                    "written." % (noun, noun)
                    if self.keeping_data() else "")
            if self.menu and not building:
                if not mb.askyesno(
                        "Write the boot menu?",
                        "This replaces the BOOT MENU on %s and nothing "
                        "else.\n\n  Target: %s\n  Image:  %s\n\nThe games "
                        "stay as they are, and so do the machine's own "
                        "settings and scores. If the card was not written "
                        "from this image it is refused before anything is "
                        "written.%s Proceed?" % (noun, card.display,
                                                 flash_what, unverified)):
                    return False
            elif self.to_disk() and mode == "menu":
                if not mb.askyesno(
                        "Replace the boot menu?",
                        "This replaces the BOOT MENU on the disk and nothing "
                        "else: the games, settings and scores stay. The disk "
                        "is checked first and refused if it does not hold "
                        "this install.\n\n  Target: %s\n  Image:  %s\n\n"
                        "Proceed?" % (card.display, flash_what)):
                    return False
            elif self.to_disk() and mode.startswith("image"):
                src = (self.from_path or "").strip()
                if not src or not os.path.isfile(src):
                    mb.showwarning(
                        "No ISO for the image",
                        "Pick the image's own install ISO (From ISO:) - the "
                        "game code that goes into that slot.")
                    return False
                if not mb.askyesno(
                        "Replace image %s?" % mode[-1],
                        "This replaces IMAGE %s on the disk with the game in "
                        "%s and nothing else: the other image, the menu, the "
                        "settings and scores stay. The disk is checked "
                        "first, and a different game version is refused "
                        "(both images share one settings partition).\n\n"
                        "  Target: %s\n  Image:  %s\n\nProceed?"
                        % (mode[-1], os.path.basename(src), card.display,
                           flash_what)):
                    return False
            elif self.to_disk():
                if not mb.askyesno(
                        "Erase the disk and install onto it?",
                        "This will ERASE the entire disk and install %s onto "
                        "it exactly as the machine's own installer would: "
                        "every partition is rewritten, so any settings and "
                        "scores on it are gone (as after every JJP install). "
                        "There is no undo.\n\n  Target: %s\n  Image:  %s\n\n"
                        "Make sure this is the game's SSD and not a backup "
                        "drive. Proceed?" % (flash_what, card.display,
                                             flash_what),
                        icon="warning"):
                    return False
            else:
                lead = ("After the build finishes, this will ERASE the "
                        "entire %s and %s." % (noun, verb)
                        if building else
                        "This will ERASE the entire %s and %s." % (noun,
                                                                   verb))
                on_it, alarm = self._on_it_now(card)
                if not mb.askyesno(
                        "Erase the %s and continue?" % noun,
                        "%s There is no undo.\n\n  Target: %s\n  On it now: "
                        "%s\n  Image:  %s%s%s\n\nMake sure you have a backup "
                        "of anything on the %s.%s Proceed?"
                        % (lead, card.display, on_it or "(could not tell)",
                           flash_what, alarm, kept, noun, unverified),
                        icon="warning"):
                    return False

        menu_only = bool(self.menu) and not building
        device_path = card.device_path if (writing and card) else None
        extra = {}
        skip = {"verify": False} if self.skipping_verify() else {}
        if self.keeping_data():
            skip["keep_data"] = True
        if self.checking_all():
            skip["full_check"] = True
        if self.keeping_network():
            skip["keep_network"] = True
        if self.to_disk():
            extra["target"] = self._target()[0]
            mode = self.current_disk_mode()
            if mode == "menu":
                extra["disk_mode"] = "menu"
            elif mode.startswith("image"):
                extra["disk_mode"] = "image"
                extra["image"] = int(mode[-1])
                extra["from_iso"] = (self.from_path or "").strip()
        self._remember_choices()
        self.close()
        if building:
            if self._on_build_flash is not None:
                self._on_build_flash(build_path, device_path, **skip)
        elif writing and self._on_flash is not None:
            self._on_flash(img, device_path, menu_only=menu_only, **extra,
                           **skip)
        return True

    def close(self):
        self._test_stop.set()       # a test still running stops, blanks the card and lets the window go
        self.closed = True
        self._enum_id += 1
        self._publish(None)


class DiagnoseDialog:
    """CGC's Card diagnostics (DiagnoseCardDialog): read-only."""

    def __init__(self, host, manufacturer, publish, ask_open, ask_save):
        self._host = host
        self._mfr = manufacturer
        self._publish = publish
        self._ask_open = ask_open
        self._ask_save = ask_save
        self.noun = getattr(manufacturer, "direct_medium_noun", "SD card")
        self.help = getattr(
            manufacturer, "diagnose_card_help",
            "Reads diagnostic information off the card. Read-only.")
        self.drives = []
        self.selected = None
        self.drive_text = ""
        self.lines = []
        self.report = None
        self.running = False
        self.closed = False
        self._enum_id = 0
        self._admin = _is_admin()
        self.refresh_drives()

    def state(self):
        sel = (self.drives.index(self.selected)
               if self.selected is not None and self.selected in self.drives
               else None)
        return {
            "header": "Read the installer's log from a %s" % self.noun,
            "help": self.help,
            "admin_warn": (
                "" if self._admin else
                "⚠ Reading a physical card needs Administrator (close the "
                "app, right-click the shortcut, choose \"Run as "
                "administrator\", and reopen). Diagnosing an image file with "
                "\"Image file…\" does not need Administrator."),
            "drives": [{"i": i, "display": d.display}
                       for i, d in enumerate(self.drives)],
            "drive": sel, "drive_text": self.drive_text,
            "text": "\n".join(self.lines),
            "running": self.running,
            "can_save": bool(self.report),
        }

    def publish(self):
        if not self.closed:
            self._publish(self.state())

    def refresh_drives(self):
        self._enum_id += 1
        my_id = self._enum_id
        self.drives = []
        self.selected = None
        self.drive_text = "Detecting drives…"
        self.publish()
        prefer = getattr(self._mfr, "direct_target_kind", "sd_card")

        def _worker():
            drives, pick = _enumerate(prefer)
            self._host.post(self._apply_drives, my_id, drives, pick)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_drives(self, my_id, drives, pick):
        if self.closed or my_id != self._enum_id:
            return
        from ..core.drives import visible_drives
        prefer = getattr(self._mfr, "direct_target_kind", "sd_card")
        best = pick[0] if pick else None
        drives = visible_drives(drives, prefer=prefer,
                                keep=[best] if best else ())
        self.drives = list(drives)
        if not drives:
            self.drive_text = "(no drives found — click Refresh)"
            self.selected = None
        else:
            self.selected = best if (best and best in drives) else drives[0]
            self.drive_text = ""
        self.publish()

    def select(self, index):
        try:
            idx = int(index)
        except (TypeError, ValueError):
            idx = -1
        self.selected = (self.drives[idx]
                         if 0 <= idx < len(self.drives) else None)
        self.publish()

    def read_card(self):
        if self.running:
            return False
        mb = compat.messagebox
        if self.selected is None:
            mb.showwarning(
                "No card selected",
                "Pick a card from the dropdown. If it's empty, connect the "
                "card and click Refresh.")
            return False
        if not self._admin:
            mb.showerror(
                "Administrator required",
                "Reading raw disk sectors needs Administrator. Re-launch the "
                "app as administrator and try again.\n\nTo diagnose an image "
                "*file* instead (no Administrator needed), use \"Image "
                "file…\".")
            return False
        self._launch(self.selected.device_path)
        return True

    def read_file(self):
        if self.running:
            return False
        path = self._ask_open(
            "write_diag_file", "Select an installer image to diagnose",
            [("Installer image", "*.img *.raw *.bin"), ("All files", "*.*")])
        if not path:
            return False
        self._launch(path)
        return True

    def _launch(self, target):
        self.running = True
        self.report = None
        self.lines = []
        self.publish()
        mfr = self._mfr

        def _log(m):
            self._host.post(self._append, str(m))

        def _worker():
            try:
                report = mfr.diagnose_card(target, log=_log)
                self._host.post(self._finish, report, None)
            except Exception as e:                      # noqa: BLE001
                self._host.post(self._finish, None, str(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _append(self, msg):
        if self.closed:
            return
        self.lines.append(msg)
        self.publish()

    def _finish(self, report, error):
        if self.closed:
            return
        self.running = False
        if error is not None:
            self.lines += ["", "FAILED: %s" % error]
            self.publish()
            return
        self.report = report
        self.lines += ["", str(report)]
        self.publish()

    def save(self):
        if not self.report:
            return False
        mb = compat.messagebox
        path = self._ask_save(
            "write_diag_save", "Save diagnostics report",
            initialfile="card_diagnostics.txt",
            filetypes=[("Text file", "*.txt"), ("All files", "*.*")],
            defaultextension=".txt")
        if not path:
            return False
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.report + "\n")
        except OSError as e:
            mb.showerror("Save failed", str(e))
            return False
        mb.showinfo("Saved", "Report saved to:\n%s" % path)
        return True

    def close(self):
        self.closed = True
        self._enum_id += 1
        self._publish(None)


class ImageInfo:
    """The Image Info window (main_window._open_image_info & co.)."""

    def __init__(self, host, publish):
        self._host = host
        self._publish = publish
        self.path = ""
        self.sections = []
        self.busy = False
        self.status = ""
        self.open = False
        self._seq = 0
        self._shown_key = None

    def state(self):
        return {"path": self.path, "busy": self.busy, "status": self.status,
                "sections": [{"title": t, "rows": [[str(r[0]), str(r[1])]
                                                   for r in rows]}
                             for t, rows in self.sections]}

    def publish(self):
        self._publish(self.state() if self.open else None)

    def show(self, path, mfr, assets):
        from ..core.rawdevice import is_device_path
        mb = compat.messagebox
        path = (path or "").strip()
        if not path:
            mb.showinfo("No image selected",
                        "Pick an image in the box next to the Info button "
                        "first.")
            return False
        if is_device_path(path):
            self.path = path
        elif not os.path.isfile(path):
            mb.showerror("File not found", "No file at:\n\n%s" % path)
            return False
        else:
            self.path = os.path.normpath(path)
        self.open = True
        self.refresh(mfr, assets)
        return True

    def refresh(self, mfr, assets, force=False):
        if not self.open:
            return
        key = (os.path.normcase(self.path), assets)
        if not force and key == self._shown_key:
            self.publish()
            return
        from ..core import image_info as info_mod
        self._seq += 1
        seq = self._seq
        self._shown_key = None
        self.sections = []
        self.busy = True
        self.status = "Reading image…"
        self.publish()
        path = self.path

        def _early(sections):
            # the report but the video count (PAD-626)
            self._host.post(self._early, seq, sections)

        def _worker():
            try:
                sections = info_mod.collect(mfr, path, assets,
                                            partial=_early)
            except Exception as e:                      # noqa: BLE001
                sections = [("Error", [("Could not read", str(e))])]
            self._host.post(self._done, seq, key, sections)

        threading.Thread(target=_worker, daemon=True).start()

    def _early(self, seq, sections):
        if seq != self._seq or not self.open or not self.busy:
            return
        self.sections = list(sections or [])
        self.status = "Counting the videos…"
        self.publish()

    def _done(self, seq, key, sections):
        if seq != self._seq or not self.open:
            return
        self._shown_key = key
        self.sections = list(sections or [])
        self.busy = False
        self.status = ""
        self.publish()

    def report_text(self):
        from ..core import image_info as info_mod
        if not self.sections or self.busy:     # not while it is half read
            return ""
        self.status = "Report copied to clipboard."
        self.publish()
        return info_mod.as_text(self.sections)

    def close(self):
        self._seq += 1
        self.open = False
        self.sections = []
        self.path = ""
        self._shown_key = None
        self._publish(None)
