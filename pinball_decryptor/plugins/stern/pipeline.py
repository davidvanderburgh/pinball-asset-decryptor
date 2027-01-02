"""Stern Spike pipelines: Extract (card image -> per-sound WAV) and Write
(edited WAV -> re-encode -> patch image in place).

(Spike 2 stores its code + assets on an SD card; the framework's generic
``direct_ssd`` capability is surfaced here as "Direct SD".)

The decode/replace engine (``engine.py`` over ``spike2/`` + ``ext4.py``) is the
proven standalone Spike 2 codec, validated bit-exact for all 32 scale-variants
(mono + stereo).  These pipelines locate ``image.bin`` + ``game_real`` in the
card's ext partitions (pure-Python ext4), boot the firmware in an emulator to
derive every sound's keystream, then decode/re-encode.
"""

import os
import shutil
import tempfile
import time
import re

from ...core.checksums import generate_checksums
from ...core.card_map import card_kw
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ...core.staged_originals import discard as discard_snapshots
from .formats import detect_game, display_for_key, linux_partitions
from ...core.elevated_flash import NetworkNotKept, flash_image_with_privileges
from ...core.rawdevice import (SKIP_VERIFY_LOG, FlashCancelled, FlashError,
                              RawDeviceFile, format_size, is_device_path)
from ...core import pad_temp

try:                                   # engine import is optional during bring-up
    from . import engine
except Exception:                      # pragma: no cover - engine deps may be absent
    engine = None


def _require_engine():
    if engine is None or not getattr(engine, "AVAILABLE", False):
        raise PipelineError(
            "Engine",
            "Spike 2 audio engine unavailable. Install its prerequisites "
            "(pip install unicorn capstone numpy) and try again.")


#: a card class code standing as a word of a sentence: never one inside a
#: file name or path ("...Release.16G.sdcard-modified.raw", ".../16G/...",
#: "gz 16G-modified.raw"), which must stay the name of a file that exists.
#: A sentence's own full stop after it ("for 16G.") still ends a word.
_CARD_CLASS = re.compile(r"(?<![\w.\\/-])(8|16|32)G(?![\w\\/-]|\.\w)")


def _not_a_card(path, words):
    """A Detect refusal's words: the plain ones when *path* is a disk tool's
    backup of a card (a Macrium ``.mrimgx``, PAD-659), else *words*."""
    from ...core.backup_image import reason
    return reason(path) or words


def card_class_words(text):
    """*text*, a card_size.py or engine sentence about the SD card size a
    build is for, with each card class code ("16G") in the words the Write
    tab's SD card size control and the card packaging use ("16 GB").  Applied
    where those sentences reach the user (the control's note, the Build
    refusal, the overwrite prompt, a failed build), so a control reading
    "16 GB card" never sits over a "16G SD card".  A code inside a file name
    or path quoted in the sentence is left as it is: a grown build's default
    name carries its class (".16G.sdcard"), and a failure naming that file
    must name the file that is there."""
    return _CARD_CLASS.sub(r"\1 GB", text or "")


def _log_multi_image(path, log):
    """Say which image of a multi-boot card this run covers (PAD-122).

    In the RUN LOG as well as the confirm the App shows first, because the log
    is what a user pastes into a bug report — and "only the first image
    changed" is exactly the report a multi-boot card produces otherwise.
    Silent for an ordinary single-game card, and never fatal: this is a
    courtesy probe in front of the real work.
    """
    try:
        from .multiimage import images_for_path, log_lines
        for line in log_lines(images_for_path(path)):
            log(line, "warning")
    except Exception:
        pass


def _category_flags(cats):
    """Map the GUI's ``{category: bool}`` selection to ``extract_all``'s
    ``do_audio`` / ``do_video`` / ``do_images`` / ``do_text`` kwargs.  Missing or
    ``None`` -> everything on (the default extract)."""
    cats = cats or {}
    return dict(
        do_audio=bool(cats.get("audio", True)),
        do_video=bool(cats.get("video", True)),
        do_images=bool(cats.get("images", True)),
        do_text=bool(cats.get("text", True)),
    )


def _restore_card_modes(card, project, log):
    """Simon (2026-12-05): "Standard - ... Ability to add modes, edit them and so on" - the modes a card PAD wrote
    carries (its own ``pad_modes.zip``, PAD-432) back in the project its settings were restored into, as the Modes
    tab's Load from a card image does. A card with none says nothing. Never stops the extract."""
    import tempfile
    from . import mode_from_card as MFC, mode_project as MP
    with tempfile.TemporaryDirectory(prefix="pad-card-modes-") as tmp:
        try:
            path, _about, notes = MFC.card_modes_file(card, tmp)
        except Exception:                               # noqa: BLE001 - a card with no modes
            return 0
        try:
            # the game the card is, read off the card (the extract's worker thread: the image may be opened here) -
            # found on the first round trip: "the app has not read which game the card ... is"
            MP.project_profile(project, probe=True)
            report = MP.import_modes(path, project)
        except Exception as e:                          # noqa: BLE001
            log("Modes: the card's modes could not be put back (%s)." % e, "warning")
            return 0
        for line in notes or ():
            log("Modes: %s" % line, "info")
        if report is None:
            return 0
        log("Modes: the card's modes are back in the project, ready to edit.", "info")
        return 1


def _read_back(card, output_dir, flags, log, parts=None, open_disk=None):
    """PAD-553: the music modes and random clips a card this app wrote carries, back in the
    project an extract of it made (:func:`.media_share.readback`). Never stops the extract."""
    if not (flags.get("do_audio") or flags.get("do_video")):
        return
    try:
        from . import media_share, mode_from_card
        try:
            padmode = mode_from_card.read_padmode(card, parts=parts, open_disk=open_disk)
        except Exception:                               # noqa: BLE001 - no system partition to read
            padmode = {}
        media_share.readback(card, output_dir, log, padmode=padmode)
    except Exception as e:                              # noqa: BLE001
        log("Music modes and random clips: could not be read back from this card (%s)." % e,
            "warning")


def _extract_summary(n, output_dir, flags, *, source=""):
    """Build the end-of-extract summary line.

    ``extract_all`` only returns the decoded-sound count, but a default run also
    pulls video / images / text -- so a bare "Extracted N sound(s)" misreports a
    full extraction as audio-only.  Name the other categories that were on so the
    summary matches what actually landed on disk.  ``source`` is an optional
    qualifier (e.g. " from the SD card") inserted before the destination."""
    extra = [name for name, on in (("video", flags["do_video"]),
                                   ("images", flags["do_images"]),
                                   ("text", flags["do_text"])) if on]
    if flags["do_audio"]:
        lead = "Extracted %d Spike 2 sound(s)" % n
        if extra:
            if len(extra) == 1:
                lead += " plus %s" % extra[0]
            else:
                lead += " plus " + ", ".join(extra[:-1]) + " and " + extra[-1]
    elif extra:
        lead = "Extracted " + (", ".join(extra[:-1]) + " and " + extra[-1]
                               if len(extra) > 1 else extra[0])
    else:
        lead = "Extraction complete"
    return "%s%s -> %s" % (lead, source, output_dir)


def _write_summary(counts):
    """Name the asset types a Write actually changed, for the completion dialog.

    ``write_image`` / ``write_device`` return the ``(audio, video, image,
    text)`` breakdown -- a Write may touch any mix of those (or just one type),
    so the old bare "N replaced sound(s)" mislabeled an image-only or
    video-only write (flippermeister: two replaced images reported as two
    sounds).  List only the categories with a non-zero count; fall back to "no
    changes" when nothing changed."""
    parts = ["%d %s" % (n, noun) for n, noun in zip(counts, (
        "sound(s)", "video(s)", "image(s)", "display string(s)")) if n]
    # The game's own modes (item 145): the engine's counts carry how many of
    # their timers and awards the Write changed, and whether a Write with
    # nothing staged put this project's build back to the original.
    n_stock = getattr(counts, "stock_modes", 0)
    if n_stock:
        parts.append("%d number(s) of the game's own modes" % n_stock)
    parts += _menu_parts(counts)
    if not parts and getattr(counts, "restored", False):
        return "the original card (nothing is staged any more)"
    if not parts:
        return "no changes"
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _menu_parts(counts):
    """The service menu settings a Write put on the card (``_WriteCounts.menu``), as one summary part (or none).
    Simon: a Write whose only change was the Service menu tab's rows said "Wrote no changes"."""
    menu = list(getattr(counts, "menu", ()) or ())
    if not menu:
        return []
    names = ["%s (placeholder)" % name if placeholder else name for name, placeholder in menu]
    return ["%d service menu setting(s) (%s)" % (len(names), ", ".join(names))]


def _write_summary_with_modes(counts, modes):
    """:func:`_write_summary` plus the modes a card build carried (item 149).

    *modes* is the build record's ``modes`` entry (``engine.read_build_manifest``),
    present only when the mode runtime reached the card.  A mode's own end sound is
    one of the re-encoded sounds in *counts*; it is named with its mode instead of
    being counted as a replaced sound, so a modes-only project never reads "Wrote no
    changes" or "1 sound(s)"."""
    names = list((modes or {}).get("names") or ())
    # PAD-446: the slots that play one of several clips at random ride the same record
    variants = list((modes or {}).get("variants") or ())
    clips = ("%d clip(s) that play one of several at random" % len(variants)
             if variants else "")
    # PAD-1462: the themes with pictures of their own (Simon: a Write of theme changes alone said "no changes")
    themes = list((modes or {}).get("themes") or ())
    if themes:
        # themes may hold a video look or a music mode and no pictures (Simon, 2026-12-16): name them as themes
        clips = (clips + " and " if clips else "") + "%d theme(s) (%s)" % (len(themes), ", ".join(themes))
    if not names:
        base = _write_summary(counts)
        if not clips:
            return base
        return clips if base == "no changes" else base + " and " + clips
    menu = _menu_parts(counts)
    counts = list(counts)
    snd = (modes or {}).get("end_sound") or None
    if snd and counts and counts[0] > 0:
        counts[0] -= 1
    own = list((modes or {}).get("own_sounds") or ())
    if own and counts:
        counts[0] = max(0, counts[0] - len(own))
    parts = ["%d %s" % (n, noun) for n, noun in zip(counts, (
        "sound(s)", "video(s)", "image(s)", "display string(s)")) if n]
    extra = ["%s with its own end sound" % snd.get("name")] if snd else []
    words = {"sound_start": "start sound", "sound_shot": "shot sound", "music": "music"}
    calls = {}                                # a code mode's calls, counted once per mode
    for o in own:
        if str(o.get("key", "")).startswith("call:"):
            calls[o.get("name")] = calls.get(o.get("name"), 0) + 1
            continue
        extra.append("%s with its own %s" % (o.get("name"), words.get(o.get("key"), "sound")))
    for name, n in calls.items():
        extra.append("%s with %d call(s) of its own" % (name, n))
    parts.append("%d mode(s) (%s%s)" % (
        len(names), ", ".join(names), "; " + ", ".join(extra) if extra else ""))
    if clips:
        parts.append(clips)
    parts += menu
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _only_mode_sounds(counts, modes):
    """True when every re-encoded sound of a build is a mode's own (its end sound, start / shot
    sounds, music, a code mode's calls): those are APPENDED records, encoded along the firmware's
    chain with no window restored, so the blip-free note about replaced sounds does not apply."""
    m = modes or {}
    own = len(m.get("own_sounds") or ()) + (1 if m.get("end_sound") else 0)
    return bool(own) and bool(counts) and counts[0] <= own


def _direct_sd_modes_note(assets_dir):
    """Item 149: the completion-dialog sentence for a Direct-SD write of a project that
    HAS modes. A direct-SD write cannot add files to the card, so the engine leaves the
    modes out (and logs why); the dialog says so too, or "Wrote 1 sound(s) directly to
    the SD card." reads as if the modes went with it. ``""`` for a project without modes
    (or one whose modes do not load: the build log already named those)."""
    names = _held_mode_names(assets_dir)
    if not names:
        return ""
    from . import mode_write
    if not mode_write.preview_on():
        return _preview_off_note(assets_dir)
    _ok, why = mode_write.gate(True)
    return ("\n\nModes: the project's %d mode(s) (%s) were left out: %s."
            % (len(names), ", ".join(names), why))


def _preview_off_note(assets_dir):
    """The completion-dialog sentence for a project holding a tester's preview content
    written by a copy with the preview switch OFF, in neutral words (no feature is named
    without a code), or ``""``."""
    try:
        from . import mode_write
        what = mode_write.preview_held(assets_dir)
    except Exception:
        return ""
    if not what:
        return ""
    return "\n\n%s this project's %s: %s." % (mode_write.PREVIEW_LEFT_OUT, what,
                                              mode_write.PREVIEW_REFUSAL)


def _held_mode_names(assets_dir):
    """The names of the project's modes for a completion note: parsed with the preview
    switch on (a mode that does not load gives none: the log named it), and by folder
    name only with it off (the Write never read them)."""
    try:
        from . import mode_write
        if not mode_write.preview_on():
            return mode_write.held_modes(assets_dir)
        return [spec.name for _slug, spec in mode_write.project_modes(assets_dir)]
    except Exception:
        return []


def _image_modes_left_out_note(assets_dir, carried):
    """Item 149: the completion-dialog sentence for an IMAGE Write of a project that HAS
    modes when the build carried none because a gate refused them (a Mac, where the tools
    that put a mode's files on the card do not run; ``PAD_STERN_MODES=0``; no ext4 driver).
    ``""`` when the build carried the modes, the project has none, or no gate refused."""
    if carried:
        return ""
    names = _held_mode_names(assets_dir)
    if not names:
        return ""
    from . import mode_write
    if not mode_write.preview_on():
        return _preview_off_note(assets_dir)
    ok, why = mode_write.gate(False)
    if ok:
        return ""
    return ("\n\nModes: the project's %d mode(s) (%s) were left out: %s."
            % (len(names), ", ".join(names), why))


def _audio_mode_note(mode):
    """Completion-dialog sentence saying HOW the re-encoded sounds were built.

    The engine returns ``None`` (no cat-0 audio in this write), ``("blip-free",
    "")``, or ``("standard", why)``.  A standard build keeps a ~6 ms scrap of
    the ORIGINAL sound at each of the two master-directory windows -- audible
    as a quick double click on quiet replacements -- but used to be reported
    only as a mid-build log warning, so a build that silently fell back (e.g.
    a Windows host without WSL2) looked identical to a blip-free one in the
    dialog.  A tester burned two hardware tests that way (Elvira spinner,
    2026-07-30): the card must say which build it got."""
    if not mode:
        return ""
    kind, why = mode
    if kind == "blip-free":
        return ("\n\nBlip-free callouts: applied — replaced sounds play your "
                "audio for their whole length.")
    return ("\n\nBlip-free callouts: NOT applied — %s. Each replaced sound "
            "keeps a brief scrap of the original at two points in its slot, "
            "which can be heard as a quick double click on quiet "
            "replacements." % (why or "see the build log"))


def _valpatch_note(mode):
    """Completion-dialog sentence for a card Stern's validator will reject.

    The engine returns ``None``, ``("bypassed", "")``, ``("absent", "")`` or
    ``("unlocated", why)`` (see :func:`.valpatch.bypass_status`).  Only the last
    one gets a sentence: the firmware carries the validator but the Write could
    not reach it, so the game still checksums its own assets and the machine
    puts up GAME VALIDATION ERROR / UPDATE SD CARD on a build that otherwise
    looks perfectly successful.  Saying nothing in the ordinary cases keeps the
    dialog quiet when there's nothing to warn about -- the same reasoning as
    :func:`_audio_mode_note`, which a tester's wasted hardware tests earned."""
    if not mode:
        return ""
    kind, why = mode
    if kind != "unlocated":
        return ""
    return ("\n\n⚠ SD-card validation: NOT bypassed — %s. The game binary on "
            "this card still checks its own assets, so the machine is likely "
            "to show GAME VALIDATION ERROR / UPDATE SD CARD and may reboot "
            "instead of starting a game. Please report the title and firmware "
            "version." % why)


class SternExtractPipeline(BasePipeline):
    """Decode every packed sound in a Spike 2 card image to a per-sound WAV."""

    def __init__(self, input_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb,
                 extract_categories=None, duration_names=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.input_path = input_path
        self.output_dir = output_dir
        self.extract_categories = extract_categories
        self.duration_names = duration_names
        #: Simon (2026-12-04): set by the app when the user chose to restore the project the card carries:
        #: {"built": the card, "stock": the original picked | "original_out": where it is made again}
        self.restore_project = None

    #: DragonRR (2026-12-07, PLAN-progress-bar.md PR 2): the Extract's steps, in the order they run, each with its
    #: first guess at a share of the bar - seconds on a 17 GB Heisei card (the music modes' files 280 s, the sounds
    #: 100 s); each run's own times replace these (core/progress_plan.StepTimes).  The step chips (manufacturer.py
    #: extract_phases) stay as they are; the line under the bar names these.
    PLAN_STEPS = (
        ("restore_read", "Reading the card's project", 3),
        ("rebuild", "Making the original card again", 60),
        ("detect", "Detecting the card", 2),
        ("image_bin", "Reading image.bin", 5),
        ("codec", "Starting the sound engine", 3),
        ("derive", "Codec parameters", 2),
        ("names", "Sound names and requests", 10),
        ("text", "Display text", 5),
        ("pictures", "Pictures", 5),
        ("textures", "Scene textures", 15),
        ("radium", "Radium pictures", 20),
        ("spine", "Animation rigs", 1),
        ("video", "Videos", 18),
        ("sounds", "Sounds", 100),
        ("music_modes", "Music mode files", 280),
        ("songs", "Music banks", 5),
        ("checksums", "Checksums", 8),
        ("readback", "Music modes and random clips", 9),
        ("restore", "Putting the project back", 20),
    )
    #: the steps of the sound decode, which a card whose sounds cannot be read passes over
    AUDIO_STEPS = ("codec", "derive", "names", "sounds", "music_modes", "songs")

    @classmethod
    def wanted_steps(cls, flags):
        """:attr:`PLAN_STEPS` for the ticked categories."""
        # PR #75 review: a category not ticked has no steps, so its share of the bar is not jumped over at the end
        off = set()
        if not flags["do_video"]:
            off |= {"video"}
        if not flags["do_images"]:
            off |= {"pictures", "textures", "radium", "spine"}
        if not flags["do_text"]:
            off |= {"text"}
        if not flags["do_audio"]:
            off |= set(cls.AUDIO_STEPS)
        return [st for st in cls.PLAN_STEPS if st[0] not in off]

    def _plan_steps(self):
        """This run's steps: the restore's only when the card's project is put back, and the original card made again
        only for the whole project."""
        r = self.restore_project
        flags = _category_flags(getattr(self, "extract_categories", None))
        keep = []
        for st in self.wanted_steps(flags):
            if st[0] in ("restore_read", "restore") and not r:
                continue
            if st[0] == "rebuild" and (not r or r.get("settings") or r.get("stock")):
                continue
            keep.append(st)
        return keep

    def _run(self):
        plan = self.use_plan("stern-spike2-extract", self._plan_steps())
        bundle = None
        try:
            bundle = self._restore_start()
            summary = self._extract()
            if bundle:
                from ...core import project_bundle as PB
                plan.step("restore")
                if self.restore_project.get("settings"):
                    # Simon (2026-12-05): the "standard" level - the card's own files are the project
                    self._log("Putting the card's settings back...", "info")
                    PB.restore_settings(bundle, self.output_dir, log=self._log)
                    from . import theme_readback
                    theme_readback.restore_themes(self.input_path, self.output_dir, log=self._log)
                    theme_readback.restore_theme_clips(self.output_dir, log=self._log)
                    _restore_card_modes(self.input_path, self.output_dir, self._log)
                    summary += "\nThe card's settings are restored."
                else:
                    self._log("Putting the card's project back...", "info")
                    PB.restore_files(bundle, self.output_dir, log=self._log)
                    summary += "\nThe project the card was built from is restored."
            self._done(True, summary)
        finally:
            if bundle:
                shutil.rmtree(bundle, ignore_errors=True)

    def _restore_start(self):
        """The card's project read into a scratch folder, and the card to extract switched to the original (made
        again from the built card, or the official image picked); None when no restore was asked for."""
        r = self.restore_project
        if not r:
            return None
        from . import project_on_card as POC
        self._set_phase(0)
        self.plan.step("restore_read")
        self._log("This card carries the project it was built from: reading it...", "info")
        from ...core import pad_temp
        bundle = pad_temp.mkdtemp(prefix="pad_restore_")
        POC.read_from_card(r["built"], bundle)
        self._check_cancel()
        if r.get("settings"):
            return bundle                               # the card itself is extracted: its files are the project
        if r.get("stock"):
            self.input_path = r["stock"]
            self._log("Extracting the card it was built from: %s" % os.path.basename(self.input_path), "info")
        else:
            self._log("Making the card it was built from again, as %s..." % os.path.basename(r["original_out"]),
                      "info")
            self.plan.step("rebuild")
            POC.rebuild_original(r["built"], bundle, r["original_out"], log=self._log, progress=self._progress)
            self.input_path = r["original_out"]
        self._check_cancel()
        return bundle

    def _extract(self):
        self._set_phase(0)  # Detect
        self.plan.step("detect")
        self._log("Detecting Stern Spike card...", "info")
        key = detect_game(self.input_path)
        if key is None:
            raise PipelineError("Detect", _not_a_card(
                self.input_path,
                "Not a recognized Stern Spike card image (need a raw .img/.bin "
                "with the Spike partition layout).\n\n"
                "If the file was just copied here, the copy may still have "
                "been in progress — wait for it to finish, then try again."))
        self._log(f"Detected: {display_for_key(key, self.input_path)}", "success")
        self._check_cancel()

        self._set_phase(1)  # Locate partitions
        self._log("Reading partition table...", "info")
        parts = linux_partitions(self.input_path)
        if len(parts) < 1:
            raise PipelineError(
                "Locate partitions",
                "No Linux (ext) partition found on the card image.")
        self._log("Found %d ext partition(s)." % len(parts), "info")
        # ...and, on a multi-boot card, which of its games those belong to:
        # this extract is the first image only (PAD-122).
        _log_multi_image(self.input_path, self._log)
        self._check_cancel()

        _require_engine()
        os.makedirs(self.output_dir, exist_ok=True)
        # extract_all drives phases 2-4 (images / video / audio).
        flags = _category_flags(self.extract_categories)
        n = engine.extract_all(
            self.input_path, parts, self.output_dir,
            log=self._log, progress=self._progress, cancel=lambda: self._cancelled,
            phase=self._set_phase, log_line=self._log_line,
            label=display_for_key(key, self.input_path),
            duration_names=self.duration_names, step=self.plan.step,
            skip=self.plan.skip, feed=self.feed, **flags)
        # extract_all returns promptly on cancel (it checks between every phase
        # and per decoded sound).  Stop here instead of grinding through the
        # checksum pass and reporting success on a run the user aborted.
        self._check_cancel()

        self._set_phase(5)  # Checksums
        # A fresh decode rewrites every asset pristine, so any .orig snapshots
        # from a prior session now describe stale content — drop them.
        discard_snapshots(self.output_dir)
        # Baseline so Write/Mod Pack can tell which assets the user edited (and
        # so the Write tab accepts this folder as an Extract output).
        self._log("Generating checksums...", "info")
        self.plan.step("checksums")
        self._progress(0, 0, "Generating checksums...")
        generate_checksums(self.output_dir, log_cb=self._log,
                           progress_cb=self._progress,
                           cancel=lambda: self._cancelled)
        self._check_cancel()
        # (after the baseline: the user's longer game sounds an earlier Write put in sound banks
        # come back as replacements - engine._PAD_GAME_FILES)
        engine.longer_sounds_from_card(self.output_dir, self._log)
        self.plan.step("readback")
        _read_back(self.input_path, self.output_dir, flags, self._log)
        self.feed.picks_restored()
        return _extract_summary(n, self.output_dir, flags)


def extract_plan_steps(flags, *extra, readback=True):
    """The Spike 2 engine's Extract steps for a run that reads the game off the card itself or out of an update
    package: *extra* first, then :attr:`SternExtractPipeline.PLAN_STEPS` without the ones putting a project back."""
    drop = {"restore_read", "rebuild", "restore"} | (set() if readback else {"readback"})
    keep = SternExtractPipeline.wanted_steps(flags)
    return tuple(extra) + tuple(st for st in keep if st[0] not in drop)


def _note_build_lineage(original_path, assets_dir, output_path, record, log):
    """Add the card just built to the project's revision history (PAD-427):
    its fingerprint, the fingerprint of the card it was built over, and
    which revision that one was.  The build record beside the card gets the
    same so the card names its project and revision.  Best-effort: a card
    that can't be fingerprinted builds as before, unrecorded."""
    from ...core import lineage
    from ... import __version__
    try:
        out = lineage.card_print(output_path, measure=True)
        parent = lineage.card_print(original_path, measure=True)
        entry = lineage.note_build(assets_dir, os.path.basename(output_path),
                                   out, parent, __version__)
    except Exception:                                     # noqa: BLE001
        return None
    if not entry:
        return None
    lin = lineage.read_lineage(assets_dir) or {}
    try:
        record = dict(record)
        record["lineage"] = {"id": lin.get("id") or "", "rev": entry["rev"],
                             "print": entry["print"],
                             "parent": entry.get("parent") or "",
                             "parent_rev": entry.get("parent_rev")}
        engine._write_build_manifest(output_path, record)
    except Exception:                                     # noqa: BLE001
        pass
    log("This card is rev %d of %s." % (entry["rev"],
                                        lineage.base_words(lin)), "info")
    return entry


def _is_multi_image(original_path):
    try:
        from .multiimage import images_for_path
        return len(images_for_path(original_path)) > 1
    except Exception:                                   # noqa: BLE001
        return False


def _without_hidden_data(assets_dir, log):
    """Simon (2026-12-04): "in Pad, every single image brought in - needs to be checked if it has personal EXIF data
    and if it does, remove it" - the Write's last check: every picture, clip and sound the project changed (its
    replacements: PAD's own copies, never the user's files and never the game's own) goes onto the card without
    hidden data, a project staged before this check came in included (core/hidden_data). The game's unchanged files
    are not touched."""
    from ...core import checksums, hidden_data
    try:
        changed = checksums.all_changed(assets_dir, quick=True)
    except Exception:                                   # noqa: BLE001 - no baseline: nothing to check against
        return
    paths = [os.path.join(assets_dir, *rel.split("/")) for rel in changed]
    n = hidden_data.tidy_all(p for p in paths if hidden_data.kind_of(p))
    if n:
        log("Hidden personal data removed from %d replaced file(s) before the Write." % n, "info")


def _defaults_staged(assets_dir):
    """PAD-2112: True when the Defaults tab staged changes for *assets_dir* (settings, the topper, the coin door ...).
    The app bakes them into the card once it is built, so a Write with nothing else to change still builds the card
    (the reporter only wanted the topper treated as installed and got "Nothing to write")."""
    try:
        from ...core import staged_changes
        return bool(staged_changes.defaults_staged(assets_dir))
    except Exception:                                   # noqa: BLE001 - no record, no Defaults
        return False


class SternWritePipeline(BasePipeline):
    """Re-encode edited WAVs back into a copy of the card image (size-neutral)."""

    def __init__(self, original_path, assets_dir, output_path,
                 log_cb, phase_cb, progress_cb, done_cb, update=None,
                 update_from=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_path = original_path
        self.assets_dir = assets_dir
        self.output_path = output_path
        # PAD-2008: a build of this project under ANOTHER name, copied to
        # output_path (a new file) and updated there, so a new name costs
        # what changed rather than a build from the original.  The build at
        # update_from is left as it is.
        self.update_from = update_from
        # Whether to UPDATE the build already at output_path in place (only
        # what changed since it was built is written) rather than build it
        # whole: the user's answer to the Build button's prompt, or None to
        # let the engine decide from the record beside the file
        # (engine.write_image).
        self.update = update
        # The card_size refusal that stopped this build, if one did: the app
        # offers the SD card size that fits (card_size.bigger_card_offer).
        self.card_size_refusal = None

    #: DragonRR (2026-12-07, PLAN-progress-bar.md PR 3): the Write's steps, in the order they run, each with a first
    #: guess at its seconds; each run's own times replace these (core/progress_plan.StepTimes).  The step chips
    #: (manufacturer.py write_phases) stay as they are; the line under the bar names these.  The 4th item of the
    #: engine's steps is the slice of its old 0-100 bar the stage counts in (engine._compute_patches_inner: image.bin
    #: 0-10, the sounds from where they start to 75, the music banks 85-90...).  The first four run in the app before
    #: the pipeline (App._run_pipeline_with_audio: the checks, then the Replace tabs' files converted).
    PLAN_STEPS = (
        ("preflight", "Checking the build can be made", 3),
        ("stage_audio", "Converting your sounds", 20),
        ("stage_video", "Converting your videos", 60),
        ("stage_images", "Converting your pictures", 10),
        ("detect", "Detecting the card", 2),
        ("clean", "Taking hidden data out of your files", 5),
        ("project_prepare", "Bundling the project for the card", 5),
        ("build_copy", "Copying the last build to the new name", 30),
        ("scan", "Checking the project for changes", 15, (0, 1)),
        ("image_bin", "Reading image.bin", 10, (0, 10)),
        ("play_tables", "Reading the play tables", 5, (10, 14)),
        ("mode_room", "Measuring music mode loudness", 5, (12, 14)),
        ("derive", "Growing the sound bank", 30, (12, 30)),
        ("encode", "Encoding your sounds", 120, (None, 75)),
        ("verify", "Checking the sounds play right", 30, (74, 85)),
        ("music", "Music banks", 30, (85, 90)),
        ("menus", "Service menu and display text", 10, (90, 91)),
        ("scenes", "Scenes, pictures and themes", 15, (91, 91)),
        ("features", "Modes, co-op and attract", 10, (91, 94)),
        ("videos", "Fitting videos to the card", 20, (94, 95)),
        ("pictures", "Pictures and scene textures", 15, (95, 96)),
        ("finish", "Sound banks and the validation manifest", 10, (96, 97)),
        ("digests", "Checking the files that go on whole", 10),
        ("card_copy", "Copying the card", 30),
        ("patch", "Writing the changes into the card", 10),
        ("expand", "Growing the card to its size", 20),
        ("copy_in", "Copying files onto the card", 60),
        ("runtime", "Installing PAD's runtime", 5),
        ("shrink", "Making the image as small as it can be", 20),
        ("extras", "Remote access, Wi-Fi and buttons", 3),
        ("project", "Putting the project on the card", 20),
    )

    def begin_plan(self):
        """The Write's progress plan, started once: the app starts it before the pipeline runs, for the checks and
        the Replace tabs' conversions (App._run_pipeline_with_audio)."""
        plan = getattr(self, "plan", None)
        if plan is None or plan.over:
            self.use_plan("stern-spike2-write", self.PLAN_STEPS)
        return self.plan

    def _run(self):
        self.begin_plan()
        # the project bundled before the build (project_on_card.prepare) goes, however the Write ends
        self._prepared = None
        try:
            return self._run_write()
        finally:
            if self._prepared is not None:
                self._prepared.close()
                self._prepared = None

    def _copy_last_build(self):
        """PAD-2008: put the build at ``update_from`` at the output, a new file, with its record, so the engine
        updates it in place.  Only what changed since that build is then written, and that build stays as it is.
        Anything that stops the copy but the user's Cancel builds from the original instead, as an update that
        can't be does."""
        src, dst = self.update_from, self.output_path
        if os.path.exists(dst):
            self._log("%s already exists, so %s is not copied over it." % (dst, os.path.basename(src)), "warning")
            return
        self.plan.step("build_copy")
        self._log("Copying the last build, %s, to %s. Only what changed since it was built is then written, and "
                  "%s is kept as it is." % (src, os.path.basename(dst), os.path.basename(src)), "info")
        try:
            engine.copy_build(src, dst, progress=lambda d, t: self.plan.progress(
                                  d, t, "%d of %d MB" % (d >> 20, t >> 20)),
                              cancel=self._check_cancel)
        except PipelineError:
            raise
        except Exception as e:  # noqa: BLE001 - the build from the original is the fallback
            self._log("The last build could not be copied to the new name (%s); building from the original "
                      "instead." % e, "warning")
            self.update = False
            return
        self.update = True

    def _run_write(self):
        self._set_phase(0)  # Detect
        self.plan.step("detect")
        from ...core import bluetooth_card, offline_insider, remote_buttons, ssh_card, wifi_card
        from ...core.card_extras import ExtrasError
        try:
            ssh_config = ssh_card.validate_request(self.original_path, self.assets_dir)
            recovering_ssh = ssh_card.pending_marker(self.output_path).exists()
        except ExtrasError as e:
            raise PipelineError('Remote access', str(e)) from e
        try:
            # PAD-1467: the project's Wi-Fi start-up choice goes on the system partition the same checked way
            wifi_config = wifi_card.validate_request(self.original_path, self.assets_dir)
        except ExtrasError as e:
            raise PipelineError('Wi-Fi', str(e)) from e
        try:
            # PAD-1467: and its remote-buttons choice (core/remote_buttons.py)
            buttons_config = remote_buttons.validate_request(self.original_path, self.assets_dir)
        except ExtrasError as e:
            raise PipelineError('Remote buttons', str(e)) from e
        try:
            # PAD-1554: and the Bluetooth headphones plugin (core/bluetooth_card.py), refused here, before
            # anything is built, when it is ticked and not installed on this computer
            bluetooth_config = bluetooth_card.validate_request(self.original_path, self.assets_dir)
        except ExtrasError as e:
            raise PipelineError('Bluetooth headphones', str(e)) from e
        try:
            # PAD-2091: and Offline Insider, Insider Connected answered on the machine (core/offline_insider.py)
            insider_config = offline_insider.validate_request(self.original_path, self.assets_dir)
        except ExtrasError as e:
            raise PipelineError('Offline Insider', str(e)) from e
        extras_on = (ssh_config is not None or wifi_config is not None or buttons_config is not None
                     or bluetooth_config is not None or insider_config is not None)
        # PAD-1531: say who the card lets in over the network, before anything is built
        ssh_card.say_who_gets_in(self.original_path, ssh_config, self._log)
        try:
            if extras_on or recovering_ssh:
                ssh_card.validate_output(self.original_path, self.output_path)
            if recovering_ssh:
                self.update = False
        except ExtrasError as e:
            raise PipelineError('Remote access' if ssh_config is not None or not extras_on else 'Wi-Fi',
                                str(e)) from e
        key = detect_game(self.original_path)
        if key is None:
            raise PipelineError("Detect", _not_a_card(
                self.original_path, "Original is not a Spike card image."))
        # A multi-boot original builds a multi-boot card with its FIRST image
        # changed and the rest copied through (PAD-122) — say so in the log
        # the user keeps, not only in the confirm they clicked past.
        _log_multi_image(self.original_path, self._log)
        self._check_cancel()
        self._set_phase(1)  # Stage
        _require_engine()
        self.plan.step("clean")
        _without_hidden_data(self.assets_dir, self._log)
        # Simon (2026-12-07): "Nathan sets 1GB - connected?" - the project the card carries is bundled now, before the
        # build, so a build made as small as it can be keeps room for it (project_on_card.prepare)
        # PAD-1939: only then: any other build bundles it after, where a project too big for the card is not bundled
        prepared = None
        from . import project_on_card
        from .card_size import fit_requested
        if (fit_requested() and not _is_multi_image(self.original_path)
                and project_on_card.wanted(self.assets_dir)):
            self.plan.step("project_prepare")
            prepared = project_on_card.prepare(self.assets_dir, log=self._log, cancel=lambda: self._cancelled)
            self._prepared = prepared
        if self.update_from and self.update is not False:
            self._copy_last_build()
        self._set_phase(2)  # Re-encode audio (+ patch, inside the engine)
        # Item 149: the modes the build already at the output carried, if any.
        try:
            before = engine.read_build_manifest(self.output_path)
            had_modes = (before.get("modes") or {}).get("names") or []
        except Exception:
            had_modes = []
        from .card_size import Cancelled, CardSizeError
        # PLAN-progress-bar.md PR 3: the engine names its stages to the plan (engine._step; a stand-in engine has none)
        hook = getattr(engine, "_STEP", None)
        if hook is not None:
            hook.cb = self.plan.step
        try:
            counts, audio_mode, valpatch_mode = engine.write_image(
                self.original_path, self.assets_dir, self.output_path,
                log=self._log, progress=self._progress,
                cancel=lambda: self._cancelled,
                label=display_for_key(key, self.original_path),
                update=self.update,
                **({'project_room': prepared.room} if prepared is not None else {}),
                **({'allow_empty': True} if extras_on or recovering_ssh
                   else {'allow_empty': 'defaults'} if _defaults_staged(self.assets_dir) else {}))
        except CardSizeError as e:
            # the SD card size option's refusal is an answer, not a crash:
            # its sentence, without the traceback an unexpected error gets.
            # Logged here as well, once: BasePipeline.run hands a
            # PipelineError to the Write Failed dialog alone, and a refusal's
            # numbers (the room, the size that fits, the biggest files,
            # PAD-176) belong in the log a user keeps and pastes.
            msg = card_class_words(str(e))
            if not (isinstance(e, Cancelled) or self._cancelled):
                self._log(msg, "error")
                self.card_size_refusal = e
            raise PipelineError("Re-encode", msg) from e
        except getattr(engine, "SoundRoomError", ()) as e:
            # (PAD-880: so is the longer sounds' refusal, the same way; a stand-in
            # engine without the class matches nothing here)
            self._log(str(e), "error")
            raise PipelineError("Re-encode", str(e)) from e
        finally:
            if hook is not None:
                hook.cb = None
        self._set_phase(3)  # Patch image
        # Item 149: the modes this build put on the card, from its record.
        try:
            after = engine.read_build_manifest(self.output_path)
            modes = after.get("modes")
        except Exception:
            after, modes = {}, None
        if after and not self._cancelled:
            _note_build_lineage(self.original_path, self.assets_dir,
                                self.output_path, after, self._log)
        summary = _write_summary_with_modes(counts, modes)
        if (had_modes and not modes and not any(counts) and not self._cancelled
                and after.get("complete")):
            # every mode taken out: the engine wrote the original card (in neutral
            # words with the preview switch off: no feature is named without a code)
            from . import mode_write as _mw
            summary = (("the original card with the last build's modes taken out (%s)"
                        if _mw.preview_on() else
                        "the original card with the last build's preview content taken "
                        "out (%s)") % ", ".join(had_modes))
        ssh_note = wifi_note = buttons_note = bluetooth_note = insider_note = ''
        if extras_on:
            # PAD-2275: a canceled build left no card here; without this the marker below was
            # written beside it, and the next build there had to be a whole one
            self._check_cancel()
            self.plan.step("extras")
            marker = str(ssh_card.pending_marker(self.output_path))
            step = 'Remote access'
            try:
                with open(marker, 'w', encoding='utf-8') as mark:
                    mark.write('Incomplete SSH preparation; do not flash this image.\n')
                # The marker protects flash-only paths, while this worker
                # is the sole owner allowed to prepare the output.
                if ssh_config is not None:
                    ssh_note = ssh_card.apply_to_build(
                        self.original_path, self.output_path, ssh_config,
                        log=self._log, cancel=lambda: self._cancelled)
                    self._check_cancel()
                if wifi_config is not None:
                    step = 'Wi-Fi'
                    wifi_note = wifi_card.apply_to_build(
                        self.original_path, self.output_path, wifi_config,
                        log=self._log, cancel=lambda: self._cancelled)
                    self._check_cancel()
                if buttons_config is not None:
                    step = 'Remote buttons'
                    buttons_note = remote_buttons.apply_to_build(
                        self.original_path, self.output_path, buttons_config,
                        log=self._log, cancel=lambda: self._cancelled)
                    self._check_cancel()
                if bluetooth_config is not None:
                    step = 'Bluetooth headphones'
                    bluetooth_note = bluetooth_card.apply_to_build(
                        self.original_path, self.output_path, bluetooth_config,
                        log=self._log, cancel=lambda: self._cancelled)
                    self._check_cancel()
                if insider_config is not None:
                    step = 'Offline Insider'
                    insider_note = offline_insider.apply_to_build(
                        self.original_path, self.output_path, insider_config,
                        log=self._log, cancel=lambda: self._cancelled)
                    self._check_cancel()
                ssh_card.note_build(self.output_path, self.assets_dir)
                os.remove(marker)
            except Exception as e:
                # The image may contain a partly written system partition.
                # Never leave it at the successful build/flash destination.
                if os.path.isfile(self.output_path):
                    try:
                        os.replace(self.output_path, self.output_path + '.ssh-incomplete')
                    except OSError:
                        pass  # pending marker continues to refuse flashes
                raise PipelineError(step, str(e)) from e
        guard_note = _guard_updater_on(self) if not self._cancelled else ''
        # Simon (2026-12-04): "how on earth we can lose settings etc.. when the entire build was created by PAD
        # itself" - the card carries the project it was built from (plugins/stern/project_on_card.py), last, so
        # nothing changes the card after it; a project that does not fit is said, never a failed Write
        project_note = ''
        if not self._cancelled and after.get('complete'):
            from . import project_on_card
            try:
                if _is_multi_image(self.original_path):
                    pass                                # a multi-boot card carries each game's project in its image
                elif project_on_card.wanted(self.assets_dir):
                    self.plan.step("project")
                    project_note = project_on_card.put_on_card(self.output_path, self.assets_dir, log=self._log,
                                                               cancel=lambda: self._cancelled, prepared=prepared)
                else:
                    # Simon (2026-12-05): "absolute minimum to make the card work on the machine" - a card built
                    # from one that carried a project carries none
                    from ...core import kept_bundle
                    kept_bundle.drop(self.assets_dir)
                    project_on_card.clear_from_card(self.output_path, log=self._log)
            except Exception as e:                      # noqa: BLE001 - the card itself is written and good
                self._log("The project could not be put on the card (%s). The card is written without it." % e,
                          "warning")
        if summary == 'no changes' and (ssh_note or wifi_note or buttons_note or bluetooth_note
                                         or insider_note):
            named = [name for name, said in (('remote access (SSH)', ssh_note), ('Wi-Fi start-up', wifi_note),
                                             ('remote buttons', buttons_note),
                                             ('Bluetooth headphones', bluetooth_note),
                                             ('Offline Insider', insider_note)) if said]
            summary = named[0] if len(named) == 1 else ', '.join(named[:-1]) + ' and ' + named[-1]
        if summary == 'no changes' and _defaults_staged(self.assets_dir):
            # PAD-2112: a Write for the Defaults tab's changes alone; the app puts them in once this is done
            summary = 'the card as it was'
            guard_note = (guard_note + '\n' if guard_note else '') + 'The settings staged on the Defaults tab go in next.'
        if project_note:
            guard_note = (guard_note + '\n' if guard_note else '') + 'The card carries %s.' % project_note
        for extra in (wifi_note, buttons_note, bluetooth_note, insider_note, guard_note):
            if extra:
                ssh_note = (ssh_note + '\n' + extra) if ssh_note else extra
        if recovering_ssh and not extras_on:
            self._check_cancel()
            if not after.get('complete'):
                raise PipelineError('Remote access', 'The rebuilt image has no complete build record; the previous failure marker was retained.')
            ssh_card.pending_marker(self.output_path).unlink(missing_ok=True)
        self._done(True, "Wrote %s to %s%s%s%s%s"
                   % (summary, self.output_path,
                      _image_modes_left_out_note(self.assets_dir, modes),
                      "" if _only_mode_sounds(counts, modes) else _audio_mode_note(audio_mode),
                      _valpatch_note(valpatch_mode),
                      ('\n' + ssh_note) if ssh_note else ''))


class SternDirectSsdExtractPipeline(BasePipeline):
    """Extract straight from the physical SD card (no .img intermediate).

    Identical decode path to :class:`SternExtractPipeline` — the only
    difference is the disk source: the pure-Python ``Ext4Reader`` is pointed at
    the raw device (``\\\\.\\PHYSICALDRIVEn`` / ``/dev/sdX``) via a
    sector-aligned :class:`~.rawdevice.RawDeviceFile` instead of a file path.
    The GUI gates this on Administrator/root before we're reached."""

    def __init__(self, device_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb,
                 partition_override=None, extract_categories=None,
                 duration_names=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.device_path = device_path
        self.output_dir = output_dir
        self.partition_override = partition_override
        self.extract_categories = extract_categories
        self.duration_names = duration_names

    def _run(self):
        flags = _category_flags(self.extract_categories)
        plan = self.use_plan("stern-spike2-sd-extract", extract_plan_steps(flags))
        plan.step("detect")
        self._set_phase(0)  # Read SD card
        self._log("Reading the SD card...", "info")
        if not is_device_path(self.device_path):
            raise PipelineError(
                "Read SD card",
                "Direct SD needs a physical drive (e.g. \\\\.\\PHYSICALDRIVE2), "
                "not a file path (got %r). Pick the card from the Game SD "
                "dropdown." % self.device_path)
        _require_engine()
        # Confirm the device is a Spike 2 card and resolve its ext partitions
        # (raises a clear error on a non-Spike card or when it can't be read,
        # e.g. without Administrator).
        parts = engine.device_partitions(
            self.device_path, self.partition_override, log=self._log)
        self._log("Spike 2 SD card detected (%d ext partition(s))."
                  % len(parts), "success")
        self._check_cancel()

        self._set_phase(1)  # Locate partitions
        os.makedirs(self.output_dir, exist_ok=True)
        # extract_all drives phases 2-5 (images / video / audio / checksums);
        # open_disk points the reader at the raw card.
        n = engine.extract_all(
            self.device_path, parts, self.output_dir,
            log=self._log, progress=self._progress,
            cancel=lambda: self._cancelled, phase=self._set_phase,
            open_disk=lambda: RawDeviceFile(self.device_path, writable=False),
            log_line=self._log_line,
            duration_names=self.duration_names, step=plan.step,
            skip=plan.skip, feed=self.feed, **flags)
        self._check_cancel()   # don't run checksums on a cancelled extract

        self._set_phase(5)  # Checksums
        # A fresh decode rewrites every asset pristine, so any .orig snapshots
        # from a prior session now describe stale content — drop them.
        discard_snapshots(self.output_dir)
        self._log("Generating checksums...", "info")
        plan.step("checksums")
        self._progress(0, 0, "Generating checksums...")
        generate_checksums(self.output_dir, log_cb=self._log,
                           progress_cb=self._progress,
                           cancel=lambda: self._cancelled)
        self._check_cancel()
        plan.step("readback")
        _read_back(self.device_path, self.output_dir, flags, self._log, parts=parts,
                   open_disk=lambda: RawDeviceFile(self.device_path, writable=False))
        self.feed.picks_restored()
        self._done(True, _extract_summary(n, self.output_dir, flags,
                                          source=" from the SD card"))


def _guard_updater_on(pipe):
    """PAD-1585: Stern's own updater guarded on the image *pipe* built (core/update_guard.py), so a Stern update
    on a USB stick or from Insider Connected never installs over the owner's work. Every Spike 2 image build gets
    it (a Spike 3 card's system partition is encrypted: not this step). The same checked rewrite of the system
    partition as remote access: a failure part way quarantines the image. -> the summary's line, or ''."""
    from ...core import ssh_card, update_guard
    from ...core.card_extras import ExtrasError
    out = pipe.output_path
    if not out or is_device_path(str(out)) or not os.path.isfile(out) or os.path.islink(out):
        return ''
    try:
        before = update_guard.state(out)
    except (ExtrasError, OSError, ValueError) as e:
        pipe._log("Stern's updater could not be read on this image (%s), so it was left as it is." % e, 'warning')
        return ''
    if before == 'guarded':
        # Simon (2026-12-17): the guard also carries the list of game programs whose automatic install a Write
        # turned off (core/update_guard.py PROGRAMS); a card guarded by an earlier Write gets it renewed
        try:
            current = update_guard.programs_on(out) == update_guard.program_lines(out)
        except (ExtrasError, OSError, ValueError):
            current = True
        if current:
            return update_guard._said(pipe._log, update_guard.program_lines(out))
    elif before != 'open':
        return update_guard.apply_to_build(pipe.original_path, out, log=pipe._log)  # says why it is left alone
    marker = str(ssh_card.pending_marker(out))
    try:
        with open(marker, 'w', encoding='utf-8') as mark:
            mark.write('Incomplete system partition preparation; do not flash this image.\n')
        note = update_guard.apply_to_build(pipe.original_path, out, log=pipe._log,
                                           cancel=lambda: pipe._cancelled)
        rec = engine.read_build_manifest(out) if engine is not None else None
        if rec:
            rec['output'] = engine._file_stamp(out)          # the record still vouches for the file
            engine._write_build_manifest(out, rec)
        os.remove(marker)
        return note
    except Exception as e:
        try:
            os.replace(out, out + '.ssh-incomplete')
        except OSError:
            pass                                             # the pending marker goes on refusing flashes
        raise PipelineError('Update guard', str(e)) from e



class SternDirectSsdWritePipeline(BasePipeline):
    """Write edited assets straight back onto the physical SD card (in place).

    The Direct-SD twin of :class:`SternWritePipeline`: same size-neutral patch
    set, applied to the card device instead of an image copy."""

    PLAN_KIND = "stern-spike2-sd-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Finding what you changed", 10),
        ("Encoding your files", 120),
        ("Writing the card", 60),
    )

    def __init__(self, device_path, assets_dir,
                 log_cb, phase_cb, progress_cb, done_cb,
                 partition_override=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.device_path = device_path
        self.assets_dir = assets_dir
        self.partition_override = partition_override

    def _run(self):
        self._set_phase(0)  # Scan
        from ...core.card_extras import configuration
        if configuration(self.assets_dir) is not None:
            raise PipelineError('Remote access', 'Build a complete image to turn remote access (SSH) on or off, then flash it; Direct-SD cannot change the system partition.')
        if not is_device_path(self.device_path):
            raise PipelineError(
                "Scan",
                "Direct SD needs a physical drive (e.g. \\\\.\\PHYSICALDRIVE2), "
                "not a file path (got %r). Pick the card from the Game SD "
                "dropdown." % self.device_path)
        _require_engine()
        counts, audio_mode, valpatch_mode = engine.write_device(
            self.device_path, self.assets_dir,
            log=self._log, progress=self._progress,
            cancel=lambda: self._cancelled, phase=self._set_phase,
            partition_override=self.partition_override)
        self._done(True, "Wrote %s directly to the SD card.%s%s%s"
                   % (_write_summary(counts), _direct_sd_modes_note(self.assets_dir),
                      _audio_mode_note(audio_mode),
                      _valpatch_note(valpatch_mode)))


class SternRevertPipeline(BasePipeline):
    """Re-derive the pristine bytes of specific assets from the source card and
    write them back over the edited copies in the assets folder.

    The fallback for "Revert" when an edit has no ``.orig`` snapshot (changed
    before snapshots existed, or hand-edited).  Audio idx are re-decoded from the
    firmware codec; loose videos/images are re-extracted.  *source* is the
    original image path, or — when ``is_device`` — the physical card device."""

    def __init__(self, source, assets_dir, rels,
                 log_cb, phase_cb, progress_cb, done_cb,
                 is_device=False, partition_override=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.source = source
        self.assets_dir = assets_dir
        self.rels = list(rels)
        self.is_device = is_device
        self.partition_override = partition_override

    def _run(self):
        self._set_phase(0)  # Read source
        _require_engine()
        if not self.rels:
            self._done(True, "Nothing to restore from the source card.")
            return
        if self.is_device:
            parts = engine.device_partitions(
                self.source, self.partition_override, log=self._log)
            reverted, failed = engine.revert_assets(
                self.source, self.assets_dir, self.rels,
                log=self._log, progress=self._progress,
                cancel=lambda: self._cancelled,
                open_disk=lambda: RawDeviceFile(self.source, writable=False),
                partitions=parts)
        else:
            key = detect_game(self.source)
            if key is None:
                raise PipelineError(
                    "Read source",
                    "The Original .img isn't a Spike card image, so the "
                    "pre-snapshot edits can't be restored from it. Re-extract "
                    "to reset those files.")
            reverted, failed = engine.revert_assets(
                self.source, self.assets_dir, self.rels,
                log=self._log, progress=self._progress,
                cancel=lambda: self._cancelled,
                label=display_for_key(key, self.source))
        self._set_phase(1)  # Done
        msg = "Restored %d original file(s) from the card." % len(reverted)
        if failed:
            msg += (" %d could not be restored (re-extract to reset those)."
                    % len(failed))
        self._done(True, msg)


#: PAD-1642: a whole card written without the card's own settings starts as a new machine, and the Wi-Fi network a
#: Spike 2 machine joined is one of those settings (/data/nv/<game>/NVM): remote access is on the card, and the
#: machine is on no network to be reached over until it joins the Wi-Fi again from its own menu.
FORGETS_WIFI = ("The card was written without its own settings, so the machine starts as new: if it is on Wi-Fi, it "
                "has forgotten your Wi-Fi network. Join it again from the machine's own menu, switch the machine "
                "off and on, then Find my machine on the Network tab finds it. A machine on a network cable "
                "needs nothing. (Keep the SD card's settings, audits and high scores, in this dialog, keeps it "
                "next time.)")
#: PAD-2380: the same on a Spike 3 card, whose settings a flash can't keep
FORGETS_WIFI_S3 = ("The card was written without its own settings, so the machine starts as new: if it is on Wi-Fi, "
                   "it has forgotten your Wi-Fi network. Join it again from the machine's own menu, switch the "
                   "machine off and on, then Find my machine on the Network tab finds it. A machine on a network "
                   "cable needs nothing.")


class SternFlashImagePipeline(BasePipeline):
    """Flash a pre-built SD-card image (.img/.raw) onto a physical card.

    A dd-style raw block copy — distinct from the asset-modifying Write paths:
    it writes the *whole* image verbatim, so it needs neither the codec engine
    nor a Spike-card check (the image being flashed may be any image the user
    built or backed up).  Refuses an image larger than the target card and
    streams with progress + cancel.  The GUI gates this on Administrator/root
    and confirms the destructive write before reaching here."""

    def __init__(self, image_path, device_path,
                 log_cb, phase_cb, progress_cb, done_cb, menu_only=False,
                 verify=True, keep_data=False, network_from=None, spike3=False,
                 full_check=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.image_path = image_path
        #: PAD-2380: a Spike 3 image gets the network options after it is on the card (a copy of it is 62 GB)
        self.spike3 = bool(spike3)
        self._network = None
        #: PAD-1467 "Keep my network settings": the project whose remote access, Wi-Fi and remote-buttons
        #: options go onto a COPY of the image, which is what gets written (core/network_keep.py)
        self.network_from = network_from or None
        self._inner = None
        self.device_path = device_path
        #: False = the dialog's "Skip verify" was ticked: no read-back
        self.verify = bool(verify)
        #: "Check the whole card" (PAD-2457): read all of it back, not only what was written
        self.full_check = bool(full_check) and self.verify
        #: Write ONLY the boot menu (p2) onto a card this image was already
        #: flashed from - 350 MB instead of the whole image, and it keeps the
        #: machine's own /data and /dump.  See rawdevice.flash_menu_to_device,
        #: which refuses outright if the card is not that card.
        self.menu_only = bool(menu_only)
        #: Write the whole image but keep the card's own /data - the
        #: machine's settings, audits and high scores (PAD-736).  See
        #: rawdevice.card_data_overlay, which refuses a card with none.
        self.keep_data = bool(keep_data) and not self.menu_only

    def _run(self):
        self._set_phase(0)  # Check card
        if not is_device_path(self.device_path):
            raise PipelineError(
                "Check card",
                "Flashing needs a physical drive (e.g. \\\\.\\PHYSICALDRIVE2), "
                "not a file path (got %r). Pick the card from the dropdown."
                % self.device_path)
        if not self.image_path or not os.path.isfile(self.image_path):
            raise PipelineError(
                "Check card",
                "Image file not found: %r" % self.image_path)
        self._check_cancel()

        staged = None
        if self.network_from:
            # PAD-2852: after a menu-only write too, which replaces the partition they are on
            if self.spike3 or self.menu_only:  # parity: dispatch, options go on after the flash, no 62 GB copy
                self._network = self._network_after()
            else:
                staged = self._with_network()
        try:
            self._flash(staged or self.image_path)
        finally:
            if staged:
                from ...core import network_keep
                network_keep.clean(staged)

    def cancel(self):
        super().cancel()
        inner = self._inner
        if inner is not None:
            inner.cancel()

    @staticmethod
    def _reached_over_network(image_path):
        """PAD-1642: whether the image just written is one PAD reaches over the network (remote access on it)."""
        try:
            from ...core import menu_network
            return menu_network.has_remote_access(image_path)
        except Exception:                                   # noqa: BLE001 - the card is written; a note never fails it
            return False

    def _network_after(self):
        """PAD-2380: the network options for after the flash, tried on the image's system files first: a missing
        key or a card that can't take them is refused here, before the card is touched."""
        from ...core import network_keep
        from ...core.card_extras import ExtrasError
        platform = network_keep.SPIKE3 if self.spike3 else "stern-spike2"  # parity: dispatch, each era's own options
        said = network_keep.said(self.network_from, platform)
        if not said:
            return None
        self._log("Checking that this image can take your network settings (%s)..." % said, "info")
        try:
            job = network_keep.flash_job(self.network_from, self.image_path, cancel=lambda: self._cancelled,
                                         progress=self._progress, platform=platform)
        except ExtrasError as e:
            self._check_cancel()
            raise PipelineError("Check card", "%s\n\nThe card was not changed. To write it without them, untick Keep my "
                                "network settings on this card." % e) from e
        self._log("They go on the card after the %s." % ("boot menu" if self.menu_only else "image") if job else "The image already has them.", "info")
        return job

    def _with_network(self):
        """PAD-1467: a copy of the image with the project's network options on it; its path, or None when the
        project has none.  A build from a project that holds nothing but them, so everything a build checks is
        checked (the card can take them, the files read back) before the card is touched."""
        import shutil
        import tempfile
        from ...core import network_keep
        from ...core.card_extras import ExtrasError
        if not network_keep.options(self.network_from):
            return None
        out = network_keep.staged_path(self.image_path)
        network_keep.clean(out)
        need = os.path.getsize(self.image_path)
        if shutil.disk_usage(os.path.dirname(out)).free < need + (512 << 20):
            raise PipelineError(
                "Check card",
                "Keeping your network settings needs room for a copy of the image (%.1f GB) beside it, and that "
                "drive has not got it. Free some space, or untick Keep my network settings." % (need / 1e9))
        folder = pad_temp.mkdtemp(prefix="pad-network-")
        ok = False
        try:
            try:
                kept = network_keep.stage_project(self.network_from, folder, image=self.image_path)
            except ExtrasError as e:
                raise PipelineError("Check card", str(e)) from e
            self._log("Keeping your network settings (%s): putting them on a copy of the image first..."
                      % network_keep.said(self.network_from), "info")
            inner = SternWritePipeline(self.image_path, folder, out, self._log, lambda *a, **k: None,
                                       self._progress, lambda *a, **k: None)
            inner.plan_progress = False                 # it is part of this flash's bar, not a Write of its own
            self._inner = inner
            # PAD-1626: the flash writes the image it was given as it is: the Write tab's SD card size (and
            # "as small as it can be") is for the project's own build, and a multi-boot card refuses one
            from .card_size import own_size
            with own_size():
                inner._run()
            self._check_cancel()
            ok = True
            self._log("The copy has %s on it; writing it to the card." % ", ".join(kept), "info")
            return out
        finally:
            self._inner = None
            shutil.rmtree(folder, ignore_errors=True)
            if not ok:
                network_keep.clean(out)

    def _flash(self, image_path):
        self._set_phase(1)  # Write image
        if not self.verify:
            self._log(SKIP_VERIFY_LOG, "warning")
        try:
            written = flash_image_with_privileges(
                image_path, self.device_path,
                log=self._log, progress=self._progress,
                cancel=lambda: self._cancelled, verify=self.verify,
                on_verify_start=lambda: self._set_phase(2),  # Verify card
                menu_only=self.menu_only,
                **card_kw(self._card_cb),
                **({"keep_data": True} if self.keep_data else {}),
                **({"full_check": True} if self.full_check else {}),
                **({"network": self._network} if self._network else {}))
        except NetworkNotKept as e:
            raise PipelineError(
                "Network settings",
                "The %s is on the card, but your network settings are not: %s\n\nThe card works as the image "
                "is. To add them, use the Network tab with this card in the reader."
                % ("boot menu" if self.menu_only else "image", e)) from e
        except FlashCancelled:
            # The card is now partially written — surface it as a cancel, but
            # make clear the card is no longer usable until re-flashed.  A
            # menu write leaves the GAMES intact whatever happens: only p2 is
            # half written, and writing the menu again finishes the job.
            self._log(
                "Menu write canceled — the card's menu is half written; "
                "write it again. The games on the card are untouched."
                if self.menu_only else
                "Flash canceled — the card is incomplete and must be "
                "re-flashed before use.", "error")
            self._check_cancel()   # raises PipelineError("Cancelled", ...)
            return
        except FlashError as e:
            raise PipelineError("Write image", str(e))
        self._check_cancel()

        self._set_phase(3)  # Flush
        if not self.menu_only and not self.keep_data and (
                (self._network or {}).get("ssh") or self._reached_over_network(image_path)):
            self._log(FORGETS_WIFI_S3 if self.spike3 else FORGETS_WIFI, "warning")
        self._done(True, ("Wrote the boot menu (%s) onto the SD card (%s) - "
                          "the games and the machine's own settings and "
                          "scores were left alone."
                          if self.menu_only else
                          "Flashed %s onto the SD card (%s), keeping the "
                          "machine's settings, audits and high scores."
                          if self.keep_data else
                          "Flashed %s onto the SD card (%s).")
                   % (format_size(written), self.device_path))


# --------------------------------------------------------------------------
# Spike 1 (2015-2016 DMD generation)
# --------------------------------------------------------------------------
# Spike 1 audio needs no codec emulator (its master directory is plaintext and
# every sound is raw PCM — see spike1.py), so these pipelines depend only on
# numpy (for the Write's resample/level fit).

class Spike1ExtractPipeline(BasePipeline):
    """Decode every sound on a Spike 1 card to a per-sound WAV, and every DMD
    picture, font glyph and animation frame to a PNG.  *input_path* is a card
    image (.iso) or the card in a reader."""

    PLAN_KIND = "stern-spike1-extract"
    PLAN_PHASES = (
        ("Detecting the card", 2),
        ("Finding the game on the card", 2),
        ("Decoding the pictures", 30),
        ("Decoding the sounds", 90),
        ("Taking checksums", 10),
    )

    PHASES = ("Detect", "Locate partitions", "Decode pictures",
              "Decode audio", "Checksums")

    def __init__(self, input_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb,
                 extract_categories=None, duration_names=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.input_path = input_path
        self.output_dir = output_dir
        self.extract_categories = extract_categories
        self.duration_names = duration_names

    def _run(self):
        from . import spike1
        from .formats import (detect_spike1_game, spike1_display_for_key,
                              spike1_linux_partitions)

        self._set_phase(0)  # Detect
        self._log("Detecting Stern Spike 1 card...", "info")
        key = detect_spike1_game(self.input_path)
        if key is None and is_device_path(self.input_path):
            raise PipelineError(
                "Detect",
                "This drive doesn't hold a Stern Spike 1 card. Check that "
                "the right drive is picked.")
        if key is None:
            raise PipelineError("Detect", _not_a_card(
                self.input_path,
                "Not a recognized Stern Spike 1 card image (need a raw "
                ".iso/.img with the Spike 1 partition layout).\n\n"
                "If the file was just copied here, the copy may still have "
                "been in progress — wait for it to finish, then try again."))
        self._log("Detected: %s"
                  % spike1_display_for_key(key, self.input_path), "success")
        self._check_cancel()

        self._set_phase(1)  # Locate partitions
        self._log("Reading partition table (incl. logical partitions)...",
                  "info")
        parts = spike1_linux_partitions(self.input_path)
        if not parts:
            raise PipelineError(
                "Locate partitions",
                "No Linux (ext) partition found on the card image.")
        self._log("Found %d ext partition(s)." % len(parts), "info")
        self._check_cancel()

        os.makedirs(self.output_dir, exist_ok=True)
        flags = _category_flags(self.extract_categories)
        try:
            result = spike1.extract_all(
                self.input_path, parts, self.output_dir,
                log=lambda msg, level="info": self._log(msg, level),
                progress=self._progress,
                cancel=lambda: self._cancelled,
                phase=self._set_phase,
                duration_names=self.duration_names,
                do_text=flags["do_text"],
                do_images=flags["do_images"], feed=self.feed)
        except spike1.Spike1Error as e:
            raise PipelineError("Decode audio", str(e))
        self._check_cancel()

        self._set_phase(4)  # Checksums
        discard_snapshots(self.output_dir)
        self._log("Generating checksums...", "info")
        self._progress(0, 0, "Generating checksums...")
        generate_checksums(self.output_dir, log_cb=self._log,
                           progress_cb=self._progress,
                           cancel=lambda: self._cancelled)
        self._check_cancel()
        pics = result.get("pictures")
        pictures = ""
        if pics:
            pictures = (", %d DMD picture(s), %d font glyph(s) and %d "
                        "animation frame(s) as PNGs"
                        % (pics["pictures"], pics["glyphs"], pics["frames"]))
        self._done(True,
                   "Extracted %d Spike 1 sound(s) (%d WAV(s), %.1f minutes "
                   "of audio)%s -> %s"
                   % (result["sounds"], result["tracks"],
                      result["seconds"] / 60.0, pictures, self.output_dir))


class Spike1WritePipeline(BasePipeline):
    """Patch edited WAVs back into a copy of a Spike 1 card image.

    Each changed sound is fit to its slot's exact frame count, loudness-
    matched to the original, written into the copy as raw PCM through the ext
    file→disk map, and the card's own /spk/index .sidx validation record for
    image.bin is refreshed (same manifest scheme + key as Spike 2).
    PAD-2119: then the project's video mode (the Video Modes tab's, the first
    by name) is grown into the copy's game program
    (:mod:`.spike1_video_modes`)."""

    PLAN_KIND = "stern-spike1-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Detecting the card", 5),
        ("Finding what you changed", 10),
        ("Encoding your sounds", 60),
        ("Writing the image", 120),
        ("Putting the video mode in", 30),
    )

    PHASES = ("Detect", "Stage", "Encode audio", "Patch image", "Video mode")

    def __init__(self, original_path, assets_dir, output_path,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_path = original_path
        self.assets_dir = assets_dir
        self.output_path = output_path

    def _modes_off(self):
        """The modes an earlier build put in the game program, off again when the restored project has none now."""
        from . import spike1_video_modes as S1V
        from ...core.ext4_grow import Ext4GrowError, Ext4GrowUnavailable
        try:
            return S1V.take_modes_off(self.output_path, self.assets_dir, log=self._log)
        except Ext4GrowUnavailable as e:                  # nothing was changed: the card plays as it did
            self._log("The modes already on the card could not be taken off: %s" % e, "warning")
            return False
        except (S1V.Spike1VideoModeError, Ext4GrowError) as e:
            try:
                os.remove(self.output_path)
            except OSError:
                pass
            raise PipelineError("Video mode", "The modes already on the card could not be taken off: %s" % e)

    def _carry_project(self):
        """Put the project for PAD on the card, with which of the maker's programs the card's one comes from."""
        if self.carry is None:
            return
        import hashlib
        from . import spike1_carry, spike1_video_modes as S1V
        try:
            now = hashlib.sha256(S1V.card_program(self.output_path)[0]).hexdigest()
            self.carry.said["program"] = {"stock": S1V.card_program(self.original_path)[2], "now": now}
        except Exception:  # noqa: BLE001 - only a later build's modes ask for it
            pass
        spike1_carry.put(self.output_path, self.carry, self._log)

    def _run(self):
        from . import spike1
        from .formats import detect_spike1_game

        self._set_phase(0)  # Detect
        if detect_spike1_game(self.original_path) is None:
            raise PipelineError("Detect", _not_a_card(
                self.original_path, "Original is not a Spike 1 card image."))
        # PAD-2119: a video mode this game cannot take is said before the
        # copy, not after minutes of it
        from . import spike1_video_modes as S1V
        from ...core.ext4_grow import Ext4GrowError
        S1V.sync_words(self.original_path, self.assets_dir, log=self._log,      # PAD-2489
                       progress=lambda n, of: self._progress(n, of, "Timing the captions' words…"),
                       cancel=lambda: self._cancelled)
        try:
            vmode = S1V.plan(self.original_path, self.assets_dir)
        except S1V.Spike1VideoModeError as e:
            raise PipelineError("Detect", str(e))
        if vmode and vmode["slug"]:
            self._log("Video mode: %s goes into the game program (%s)"
                      % (vmode["slug"], vmode["title"]))
        if vmode and vmode.get("modes"):                  # PAD-2162
            self._log("%s: yours for %s go into the game program" % (vmode["what"], vmode["modes"]))
        if vmode and vmode.get("feed"):                   # PAD-2575
            self._log("Score feed: each game's scores go out of a USB serial adapter")
        self._check_cancel()

        if not vmode:
            self.plan_skip(4)
        self._set_phase(1)  # Stage (diff vs baseline happens inside)
        try:
            result = spike1.write_image(
                self.original_path, self.assets_dir, self.output_path,
                log=lambda msg, level="info": self._log(msg, level),
                progress=self._progress,
                cancel=lambda: self._cancelled,
                phase=self._set_phase, video_mode=bool(vmode))
        except spike1.Spike1Cancelled:
            self._check_cancel()   # raises PipelineError("Cancelled", ...)
            return
        except spike1.Spike1Error as e:
            raise PipelineError("Patch image", str(e))
        vm_slug = None
        if vmode:
            self._set_phase(4)  # Video mode
            self._check_cancel()
            try:
                vm_slug = S1V.write_project_mode(
                    self.output_path, self.assets_dir, title=vmode["title"], source=self.original_path,
                    log=lambda msg, level="info": self._log(msg, level))
            except S1V.Spike1VideoModeError as e:
                # the copy without its video mode must not look like a build
                try:
                    os.remove(self.output_path)
                except OSError:
                    pass
                raise PipelineError("Video mode", str(e))
            except Ext4GrowError as e:                    # PAD-2515
                try:
                    os.remove(self.output_path)
                except OSError:
                    pass
                raise PipelineError("Video mode", "Your modes could not be put on the card: %s" % e)
        self._check_cancel()
        off = False if vmode else self._modes_off()       # PAD-2533
        self._carry_project()
        skipped = ""
        if result["skipped"]:
            skipped = " (%d skipped — see log)" % len(result["skipped"])
        parts = []
        if result["audio"]:
            parts.append("%d replaced sound(s)" % result["audio"])
        if result.get("images"):
            parts.append("%d DMD picture(s)" % result["images"])
        if result.get("text"):
            parts.append("%d line(s) of text" % result["text"])
        if vm_slug and vm_slug not in ("modes", "scorefeed"):
            parts.append("the video mode %s" % vm_slug)
        if vmode and vmode.get("modes"):                  # PAD-2162
            parts.append("your custom modes")
        if vmode and vmode.get("feed"):                   # PAD-2575
            parts.append("the score feed")
        if off:
            parts.append("the game without its earlier modes")
        if parts:
            what = parts[0] if len(parts) == 1 else \
                ", ".join(parts[:-1]) + " and " + parts[-1]
            summary = "Wrote %s%s to %s" % (what, skipped, self.output_path)
        else:
            summary = ("No changed audio found — %s is an unmodified copy "
                       "of the original image%s" % (self.output_path, skipped))
        self._done(True, summary)


class Spike1RevertPipeline(BasePipeline):
    """Re-decode pristine WAVs for specific slots straight from the source
    Spike 1 card — the no-``.orig``-snapshot Revert fallback."""

    def __init__(self, source, assets_dir, rels,
                 log_cb, phase_cb, progress_cb, done_cb,
                 is_device=False, partition_override=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.source = source
        self.assets_dir = assets_dir
        self.rels = list(rels)
        self.is_device = is_device

    def _run(self):
        from . import spike1
        from .formats import detect_spike1_game

        self._set_phase(0)  # Read source
        if not self.rels:
            self._done(True, "Nothing to restore from the source card.")
            return
        if detect_spike1_game(self.source) is None:
            raise PipelineError(
                "Read source",
                ("The card in the reader" if self.is_device
                 else "The Original image") +
                " isn't a Spike 1 card, so the "
                "pre-snapshot edits can't be restored from it. Re-extract "
                "to reset those files.")
        try:
            reverted, failed = spike1.revert_assets(
                self.source, self.assets_dir, self.rels,
                log=lambda msg, level="info": self._log(msg, level),
                progress=self._progress,
                cancel=lambda: self._cancelled)
        except spike1.Spike1Error as e:
            raise PipelineError("Read source", str(e))
        self._set_phase(1)  # Restore
        msg = "Restored %d original file(s) from the card." % len(reverted)
        if failed:
            msg += (" %d could not be restored (re-extract to reset those)."
                    % len(failed))
        self._done(True, msg)


# --------------------------------------------------------------------------
# SAM (2006-2014 DMD generation)
# --------------------------------------------------------------------------
# A SAM game is one .bin code update; its sounds are IMA ADPCM samples the
# game's own script engine plays (sam_audio.py, pinmame_classic/sam_sound.py),
# so Extract and Write need nothing but numpy.

def _sam_game_line(path):
    from ..pinmame_classic import sam
    m = sam.identify(path)
    if m is None:
        return None
    info = sam.SAM_GAME_DB[m.key]
    return "%s (%s)" % (info["display"], m.title if m.exact
                        else "a version PinMAME has no copy of")


def _sam_extracted(result, output_dir):
    """An extract's summary line (whole sentences: the page translates
    each as one)."""
    minutes = result["seconds"] / 60.0
    pics = result.get("pictures")
    if pics:
        line = ("Extracted %d SAM sound(s) (%.1f minutes of audio), %d "
                "picture(s) and %d font glyph(s) in %d font(s) -> %s"
                % (result["samples"], minutes, pics["pictures"],
                   pics["glyphs"], pics["fonts"], output_dir))
    else:
        line = ("Extracted %d SAM sound(s) (%.1f minutes of audio) -> %s"
                % (result["samples"], minutes, output_dir))
    if result.get("frames"):
        line += ("\nAnd %d DMD animation frame(s), in animations/."
                 % result["frames"])
    if result.get("songs"):
        line += ("\nAnd %d whole song(s), stitched from their pieces, in "
                 "music/." % result["songs"])
    return line


class SamExtractPipeline(BasePipeline):
    """Decode every sound in a SAM code update to a per-sound WAV, every
    still picture and font glyph to a PNG (PAD-583), and every DMD
    animation frame to a PNG (PAD-584)."""

    PLAN_KIND = "stern-sam-extract"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Decoding the sounds", 60),
        ("Decoding the pictures", 20),
        ("Decoding the animations", 30),
        ("Taking checksums", 15),
    )

    PHASES = ("Detect", "Decode audio", "Decode pictures",
              "Decode animations", "Checksums")

    def __init__(self, input_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb,
                 extract_categories=None, duration_names=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.input_path = input_path
        self.output_dir = output_dir
        self.duration_names = duration_names

    def _extract(self):
        """Phases 0-3; returns the engines' summary (``pictures`` is None
        when the file's pictures can't be read, ``frames`` 0 when its
        animations can't: the sounds still are)."""
        from . import sam_anim_assets, sam_audio, sam_images

        self._set_phase(0)  # Detect
        game = _sam_game_line(self.input_path)
        if game is None:
            raise PipelineError(
                "Detect",
                "Not a Stern SAM game file (the .bin code update, or a zip "
                "holding one).")
        self._log("Detected: SAM, %s" % game, "success")
        self._check_cancel()

        self._set_phase(1)  # Decode audio
        os.makedirs(self.output_dir, exist_ok=True)
        log = lambda msg, level="info": self._log(msg, level)  # noqa: E731
        try:
            result = sam_audio.extract_all(
                self.input_path, self.output_dir, log=log,
                progress=self._progress,
                cancel=lambda: self._cancelled,
                duration_names=self.duration_names, feed=self.feed)
        except sam_audio.SamAudioCancelled:
            self._cancelled = True
            self._check_cancel()   # raises PipelineError("Cancelled", ...)
            raise
        except sam_audio.SamAudioError as e:
            raise PipelineError("Decode audio", str(e))
        self._check_cancel()

        self._set_phase(2)  # Decode pictures
        data = None
        try:
            data, _match = sam_audio.read_image(self.input_path)
            result["pictures"] = sam_images.extract_all(
                data, self.output_dir, log=log, progress=self._progress,
                cancel=lambda: self._cancelled)
        except sam_images.SamImagesCancelled:
            self._cancelled = True
            self._check_cancel()
            raise
        except (sam_images.SamImagesError, sam_audio.SamAudioError) as e:
            self._log("  ! %s - extracting the sounds only" % e, "warning")
            result["pictures"] = None
        self._check_cancel()

        self._set_phase(3)  # Decode animations
        result["frames"] = 0
        if data is not None:
            try:
                result["frames"] = sam_anim_assets.extract_all(
                    data, self.output_dir, log=log, progress=self._progress,
                    cancel=lambda: self._cancelled)
            except Exception as e:                       # noqa: BLE001
                self._check_cancel()   # a cancel raises PipelineError
                self._log("  ! %s - the animations are left out" % e,
                          "warning")
            try:
                # PAD-2781: which frames make one animation, and its pace
                from . import dot_anims
                n, _paced = dot_anims.write_sam(data, self.output_dir)
                if n:
                    self._log("DMD animations: %d, each one's frames are "
                              "listed together on Replace Images" % n)
            except Exception as e:                       # noqa: BLE001
                self._log("  ! The animations couldn't be told apart (%s); "
                          "their frames are all there" % e, "warning")
        # PAD-2159: the DMD's text lines, for the Text tab
        result["text"] = 0
        if data is not None:
            from . import sam_text
            since = time.time()
            result["text"] = sam_text.extract_text(data, self.output_dir,
                                                   log)
            self.feed.landed_tree("text", final=True, since=since)
            self.feed.kind_done("text")
        return result

    def _run(self):
        result = self._extract()
        self._check_cancel()
        self._set_phase(4)  # Checksums
        discard_snapshots(self.output_dir)
        self._log("Generating checksums...", "info")
        self._progress(0, 0, "Generating checksums...")
        generate_checksums(self.output_dir, log_cb=self._log,
                           progress_cb=self._progress,
                           cancel=lambda: self._cancelled)
        self._check_cancel()
        self._done(True, _sam_extracted(result, self.output_dir))


class SamExtractPlusCapturePipeline(BasePipeline):
    """The sounds, then the PinMAME capture of the DMD animations, into the
    same folder (the Extract tab's Basic + Capture boxes both ticked).  The
    capture's own last step checksums the whole folder, WAVs included."""

    PLAN_KIND = "stern-sam-extract-capture"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Decoding the sounds", 60),
        ("Decoding the pictures", 20),
        ("Decoding the animations", 30),
        ("Starting PinMAME", 5),
        ("Recording the game", 180),
        ("Making the clips", 60),
        ("Taking checksums", 10),
    )

    PHASES = ("Detect", "Decode audio", "Decode pictures",
              "Decode animations", "Probe libpinmame",
              "Capture (attract mode)", "Segment + render", "Cleanup")

    def __init__(self, input_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb, **capture_kwargs):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.input_path = input_path
        self.output_dir = output_dir
        self.capture_kwargs = capture_kwargs
        self._inner = None

    def cancel(self):
        super().cancel()
        if self._inner is not None:
            self._inner.cancel()

    # run(), not _run(): the capture pipeline fires the one done_cb.
    def run(self):
        self.begin_plan()
        try:
            self._do_work()
        except PipelineError as e:
            self._done(False, e.message)
        except Exception as e:
            self._done(False, "Unexpected error: %s" % e)

    def _do_work(self):
        from ..pinmame_classic import capture as _capture

        sounds = SamExtractPipeline(
            self.input_path, self.output_dir, self._log, self._set_phase,
            self._progress, lambda ok, msg: None)
        # the capture draws more pictures and clips after these: their tabs
        # open at its end
        self.feed.hold("images", "video")
        sounds.set_feed(self.feed)
        self._inner = sounds
        result = sounds._extract()
        self._inner = None
        self._check_cancel()
        head = ("Sounds: %d WAV(s), %.1f minutes of audio, in audio/.\n"
                % (result["samples"], result["seconds"] / 60.0))
        if result.get("songs"):
            head += ("Music: %d whole song(s), stitched from their pieces, "
                     "in music/.\n" % result["songs"])
        pics = result.get("pictures")
        if pics:
            head += ("Pictures: %d, and %d font glyph(s) in %d font(s), in "
                     "images/.\n" % (pics["pictures"], pics["glyphs"],
                                     pics["fonts"]))
        if result.get("frames"):
            head += ("Animations: %d frame(s) as PNGs, in animations/.\n"
                     % result["frames"])
        head += "\n"

        def remap(i):
            # the capture's Detect is ours; its later phases follow ours
            if i:
                self._set_phase(i + 3)

        cap = _capture.SamCapturePipeline(
            self.input_path, self.output_dir, self._log, remap,
            self._progress, lambda ok, msg: self._done(ok, head + msg),
            **self.capture_kwargs)
        cap.plan_progress = False           # part of this run's bar
        self._inner = cap
        cap.run()


class SamWritePipeline(BasePipeline):
    """Re-encode edited WAVs into a copy of a SAM code update: each fit to
    its slot's rate and length and loudness-matched to the original -- and
    the edited pictures, each fit to its own (PAD-583) -- and the file's
    checksums moved with it, so it updates a machine by USB."""

    PLAN_KIND = "stern-sam-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Finding what you changed", 10),
        ("Encoding your sounds", 30),
        ("Writing the file", 10),
    )

    PHASES = ("Detect", "Stage", "Encode audio", "Write file")

    def __init__(self, original_path, assets_dir, output_path,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_path = original_path
        self.assets_dir = assets_dir
        self.output_path = output_path

    def _run(self):
        from . import sam_audio

        self._set_phase(0)  # Detect
        game = _sam_game_line(self.original_path)
        if game is None:
            raise PipelineError(
                "Detect", "Original is not a Stern SAM game file.")
        self._log("Original: SAM, %s" % game, "info")
        self._check_cancel()

        self._set_phase(1)  # Stage (diff vs baseline happens inside)
        try:
            result = sam_audio.write_image(
                self.original_path, self.assets_dir, self.output_path,
                log=lambda msg, level="info": self._log(msg, level),
                progress=self._progress,
                cancel=lambda: self._cancelled,
                phase=self._set_phase)
        except sam_audio.SamAudioCancelled:
            self._cancelled = True
            self._check_cancel()   # raises PipelineError("Cancelled", ...)
            return
        except sam_audio.SamAudioError as e:
            raise PipelineError("Write file", str(e))
        skipped = ""
        if result["skipped"]:
            skipped = " (%d skipped - see log)" % len(result["skipped"])
        sounds, pictures = result["audio"], result.get("images", 0)
        frames = result.get("animations", 0)
        usb = ("  Copy it to a USB stick and update the game from its service "
               "menu, the same way as Stern's own file.")
        # whole sentences, each its own in the translations
        if sounds and pictures:
            summary = ("Wrote %d replaced sound(s) and %d replaced picture(s)"
                       "%s to %s." % (sounds, pictures, skipped,
                                      self.output_path))
        elif sounds:
            summary = ("Wrote %d replaced sound(s)%s to %s."
                       % (sounds, skipped, self.output_path))
        elif pictures:
            summary = ("Wrote %d replaced picture(s)%s to %s."
                       % (pictures, skipped, self.output_path))
        elif frames:
            summary = ("Wrote %d animation frame(s)%s to %s."
                       % (frames, skipped, self.output_path))
        elif result.get("text"):
            summary = ("Wrote %d changed line(s) of display text%s to %s."
                       % (result["text"], skipped, self.output_path))
        elif result.get("feed"):
            summary = "Wrote the score feed%s to %s." % (skipped, self.output_path)
        else:
            summary = None
        if summary is None:
            summary = ("No changed audio, pictures or animations found - %s "
                       "is an unmodified copy of the original%s"
                       % (self.output_path, skipped))
        else:
            if frames and (sounds or pictures):
                summary += "  And %d animation frame(s)." % frames
            if result.get("text") and (sounds or pictures or frames):
                summary += "  And %d changed line(s) of display text." % result["text"]
            if result.get("feed") and (sounds or pictures or frames or result.get("text")):
                summary += "  And the score feed."          # PAD-2756
            summary += usb
        self._done(True, summary)


class SamRevertPipeline(BasePipeline):
    """Re-decode pristine WAVs for specific slots from the source file - the
    no-``.orig``-snapshot Revert fallback."""

    def __init__(self, source, assets_dir, rels,
                 log_cb, phase_cb, progress_cb, done_cb,
                 is_device=False, partition_override=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.source = source
        self.assets_dir = assets_dir
        self.rels = list(rels)

    def _run(self):
        from . import sam_audio

        self._set_phase(0)  # Read source
        if not self.rels:
            self._done(True, "Nothing to restore from the source file.")
            return
        try:
            reverted, failed = sam_audio.revert_assets(
                self.source, self.assets_dir, self.rels,
                log=lambda msg, level="info": self._log(msg, level),
                progress=self._progress,
                cancel=lambda: self._cancelled)
        except sam_audio.SamAudioError as e:
            raise PipelineError("Read source", str(e))
        self._set_phase(1)  # Restore
        msg = "Restored %d original file(s) from the game file." \
            % len(reverted)
        if failed:
            msg += (" %d could not be restored (re-extract to reset those)."
                    % len(failed))
        self._done(True, msg)
