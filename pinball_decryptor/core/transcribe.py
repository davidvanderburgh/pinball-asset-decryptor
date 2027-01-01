"""Auto-transcribe extracted audio samples to a callouts.csv.

Asset extraction yields audio as many WAVs named only by index — when
you want to mod "the callout where the witch laughs" you'd otherwise
have to open WAVs blind because nothing maps index -> spoken text.

This module runs Whisper (Metal on Apple Silicon, CUDA on Windows and Linux, or
`faster-whisper`_ on CPU) across every WAV under an assets directory,
with the built-in Silero VAD filter
enabled so non-speech samples (sound effects, music beds, crowd
ambience) skip Whisper entirely and just get logged as ``[no speech]``.

Output: ``callouts.csv`` at the root of the assets dir, with columns:

    folder, file, seconds, classification, text

where ``classification`` is ``speech`` for transcribed WAVs and
``non-speech`` for VAD-skipped ones; ``seconds`` is the WAV's play
length (a plain numeric sort key for Excel).  Shared infrastructure — any
manufacturer plugin whose ``Capabilities.transcribe`` is True wires
this in via ``make_transcribe_pipeline``.

.. _faster-whisper: https://github.com/SYSTRAN/faster-whisper
"""

import csv
import os
import re
import shutil
import sys

from .pipeline_base import BasePipeline, PipelineError
from .transcribe_worker import WhisperWorkerError
from . import name_memory, transcribe_cuda, transcribe_metal


WHISPER_IMPORT_HINT = (
    "Auto-transcribe needs `faster-whisper` (optional dependency).\n\n"
    "Install with:\n"
    "  pip install faster-whisper\n\n"
    "On first run it downloads the tiny.en model (~75 MB) to\n"
    "  %USERPROFILE%\\.cache\\huggingface\\hub\\\n"
    "Subsequent runs reuse the cached model offline."
)

WHISPER_LOAD_HINT = (
    "Auto-name call-outs could not start its speech engine: %s\n\n"
    "faster-whisper is installed but a library it needs did not load. "
    "Reinstalling Pinball Asset Decryptor puts back the runtime files it "
    "ships with."
)

CALLOUTS_CSV = "callouts.csv"
#: PAD-1069: the column of callouts.csv holding the user's own note on a sound
COMMENT = "comment"

# Rough one-time download size per model (the GUI's quality choices), for
# the "Downloading..." log line.  Approximate on purpose.
_MODEL_APPROX_MB = {"tiny.en": 75, "small.en": 500, "medium.en": 1500}

# The files WhisperModel actually needs (mirrors faster-whisper's own
# download list) — everything else in the repo is skipped.
_MODEL_PATTERNS = ["config.json", "preprocessor_config.json", "model.bin",
                   "tokenizer.json", "vocabulary.*"]


def _disable_hf_progress_bars():
    """huggingface_hub's tqdm progress bars write to sys.stderr, which is
    ``None`` in the windowed app — a model download then dies instantly
    with "'NoneType' object has no attribute 'write'" (David's Guardians
    run).  faster-whisper dodges this with a disabled tqdm class; this is
    the supported global equivalent.  Idempotent and cheap."""
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    try:
        from huggingface_hub.utils import disable_progress_bars
        disable_progress_bars()
    except Exception:
        pass


def _local_model_dir(model_size):
    """The local snapshot dir for *model_size*, only if it's COMPLETE
    (``model.bin`` present).  Pure local check — never touches the
    network; None when huggingface_hub is missing or the cache is
    absent/partial."""
    try:
        from huggingface_hub import snapshot_download
    except Exception:
        return None
    try:
        d = snapshot_download("Systran/faster-whisper-%s" % model_size,
                              allow_patterns=_MODEL_PATTERNS,
                              local_files_only=True)
    except Exception:
        return None
    return d if os.path.isfile(os.path.join(d, "model.bin")) else None


def whisper_model_cached(model_size):
    """True if the voice model for *model_size* is fully downloaded (the ⚙
    quality picker logs this so a quality bump doesn't silently imply a
    multi-GB download on the next extract)."""
    if transcribe_metal.available(model_size):
        return transcribe_metal.cached_model_path(model_size) is not None
    return _local_model_dir(model_size) is not None

# Transcribe in parallel (one Whisper model per process) only once there are at
# least this many WAVs — below it the per-worker model load costs more than it
# saves, so the single-process loop wins.
_PARALLEL_MIN_WAVS = 16

# Non-speech WAVs at least this long are tagged ``music`` (renamed
# ``<stem> - music.<ext>``) so the music tracks are isolated from the SFX in
# the same pass — they're exactly the clips a fingerprint match can then title.
# Songs run minutes; SFX/ambience beds are short.  0 disables the tag.
DEFAULT_MUSIC_MIN_SECONDS = 20.0

# Approximate resident RAM per parallel Whisper worker, by model size (GB).
# Each worker loads its OWN model, and the int8 ctranslate2 weights plus the
# encoder activations for a long (multi-minute) clip are what dominate.
# Deliberately generous: under-counting is exactly what let 7 medium.en workers
# exhaust memory partway through a run and spew "mkl_malloc: failed to allocate
# memory", silently demoting long music/speech clips to non-speech (a tester,
# Led Zeppelin extract — the failures bunched at the end because files are
# duration-sorted, so every worker hit a multi-minute clip at once).
_MODEL_WORKER_GB = {
    "tiny.en": 0.6, "tiny": 0.6,
    "base.en": 0.8, "base": 0.8,
    "small.en": 1.2, "small": 1.2,
    "medium.en": 2.2, "medium": 2.2,
    "large-v3": 4.0, "large-v2": 4.0, "large": 4.0,
}
_DEFAULT_WORKER_GB = 2.2
# Leave this much RAM for the OS, the app, and the just-finished extract's
# still-warm page cache before dividing what's left among the workers.
_RAM_HEADROOM_GB = 2.0


def _available_ram_gb():
    """Best-effort AVAILABLE (not total) physical RAM in GB, or None when it
    can't be read cheaply without a new dependency.  None-safe on purpose:
    callers fall back to a conservative model-only cap rather than trust a
    number we couldn't get."""
    try:
        if sys.platform == "win32":
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            ms = _MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                return ms.ullAvailPhys / (1024 ** 3)
        elif sys.platform.startswith("linux"):
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) / (1024 ** 2)  # kB -> GB
    except Exception:
        return None
    return None


def _plan_workers(model_size, ncpu, nwavs, avail_ram_gb=None):
    """How many parallel transcription workers to spawn.

    Bounded by CPUs (``ncpu - 1``, capped at 8 — each worker loads its own
    model, so more workers is more fixed start-up tax for diminishing return)
    and by the work available (``nwavs``), then further by a RAM budget: each
    worker needs ~``_MODEL_WORKER_GB[model_size]`` and they all peak together
    on the long clips.  Without the RAM cap, a 2 GB+ model x (cores-1) workers
    over-subscribes memory and inference starts failing mid-run.

    ``avail_ram_gb`` is injected by tests; production reads it live.  When RAM
    can't be read, fall back to a conservative model-only cap (cheap models get
    the full CPU count; a heavy model gets very few) instead of trusting cores.
    """
    hard = max(1, min(ncpu - 1, nwavs, 8))
    per = _MODEL_WORKER_GB.get(model_size, _DEFAULT_WORKER_GB)
    if avail_ram_gb is None:
        avail_ram_gb = _available_ram_gb()
    if avail_ram_gb is None:
        mem_cap = 8 if per <= 1.0 else (4 if per <= 1.5 else 2)
    else:
        mem_cap = int((avail_ram_gb - _RAM_HEADROOM_GB) / per)
    return max(1, min(hard, mem_cap))


def _new_counts():
    """Fresh per-run tally.  ``error`` counts clips that could not be
    transcribed at all; ``oom`` remembers which of those ran out of memory, so
    :meth:`TranscribePipeline._retry_out_of_memory` knows what to retry once the
    worker pool has released its models."""
    return {"speech": 0, "music": 0, "non": 0, "error": 0, "oom": []}


def _tally(counts, kind):
    """Add one *kind* to a :func:`_new_counts` dict."""
    if kind in ("speech", "music", "error"):
        counts[kind] += 1
    else:
        counts["non"] += 1


def _row_tag(kind, text):
    """The one-line log tag for a finished file."""
    if kind == "error":
        return "[not transcribed]"
    if kind == "music":
        return "[music]"
    display = text if len(text) <= 80 else text[:77] + "..."
    return display if display else "[no speech]"


class TranscribePipeline(BasePipeline):
    """Walk an extracted assets dir, transcribe speech-bearing WAVs.

    Phase 0: Locate WAVs + load model.
    Phase 1: Run Whisper+VAD on each WAV.
    Phase 2: Write callouts.csv.
    Phase 3: (optional) Rename speech WAVs to ``<stem> - <text>.<ext>`` and
             long non-speech WAVs to ``<stem> - music.<ext>``.

    The rename step keeps the original filename as a prefix so the
    extract -> write round trip still works: the Write pipeline's
    ``_diff_assets`` uses prefix-matching to map renamed files back
    to their original inner-ext4 path (see [[option_a_rename_aware_write]]).

    PAD-2360: with *comment_after* no file is renamed.  A maker whose Write
    finds each sound by the game's own file name gets the words in the
    sound's comment instead, as Auto-name music does there (PAD-2126).  That
    mode reads ``.ogg`` too and looks only where the Audio tab does:
    *sound_dirs* and *sound_exts* are the plugin's ``audio_slot_dirs`` and
    ``audio_slot_exts``.
    """

    cpu_threads = 0                 # 0: as many as the model picks by itself

    def __init__(self, assets_dir,
                 log_cb, phase_cb, progress_cb, done_cb,
                 model_size="tiny.en", rename_after=False,
                 music_min_seconds=DEFAULT_MUSIC_MIN_SECONDS,
                 comment_after=False, sound_dirs=None, sound_exts=None, sounds=None):
        """*sounds*: listen to these files (paths below *assets_dir*, any kind the listener opens) instead of every
        unnamed .wav (PAD-2402)."""
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.assets_dir = assets_dir
        self.sounds = None if sounds is None else list(sounds)
        self.model_size = model_size
        self.rename_after = rename_after
        self.comment_after = bool(comment_after) and not rename_after
        self.sound_dirs = sound_dirs
        self.sound_exts = sound_exts
        self.music_min_seconds = float(music_min_seconds)

    def _run(self):
        self._set_phase(0)
        try:
            from faster_whisper import WhisperModel  # noqa: F401 (probe only)
        except ImportError:
            raise PipelineError("Transcribe", WHISPER_IMPORT_HINT)
        except OSError as e:
            # Installed but its engine's DLL will not load - on Windows a
            # missing Visual C++ runtime (PAD-821), which surfaced as an
            # "Unexpected error" traceback after an all-green prerequisite
            # list.
            raise PipelineError("Transcribe", WHISPER_LOAD_HINT % e)

        if not os.path.isdir(self.assets_dir):
            raise PipelineError("Transcribe",
                f"Assets folder not found: {self.assets_dir}")

        # The user's own remembered names go on FIRST (matched by factory
        # content hash), so a manual correction beats Whisper mis-hearing the
        # same clip on every extract — the renamed files are then skipped
        # below as already-named (a tester).
        if self.rename_after:
            from . import name_memory
            name_memory.apply_saved_names(self.assets_dir, self._log)

        if self.comment_after:
            wavs = self._find_uncommented()
            if wavs is None:
                return
        elif self.sounds is not None:
            wavs = [os.path.join(self.assets_dir, *rel.split("/")) for rel in self.sounds]
        else:
            wavs = _find_wavs(self.assets_dir)
        if not wavs and _has_named_wavs(self.assets_dir):
            # Auto-name now over a folder that is named already (PAD-460)
            self._log("  Every sound here already has a name.", "info")
            self._done(True,
                "Every sound in this folder already has a name, so there was "
                "nothing left to transcribe.")
            return
        if not wavs:
            raise PipelineError("Transcribe",
                f"No .wav files under {self.assets_dir}.\n"
                f"Run the Extract tab first.")
        self._log(f"  Found {len(wavs)} "
                  f"{'sound' if self.comment_after else 'WAV'} file(s) to scan.",
                  "info")
        self._check_cancel()

        result = None
        if transcribe_metal.available(self.model_size):
            result = self._transcribe_metal(wavs)
        elif sys.platform == "win32" or sys.platform.startswith("linux"):
            result = self._transcribe_cuda(wavs)

        # Fan out CPU inference when there is enough work to amortise the
        # cost of loading a separate model in each worker.
        pooled = False
        if (result is None and len(wavs) >= _PARALLEL_MIN_WAVS
                and (os.cpu_count() or 1) > 1):
            try:
                result = self._transcribe_parallel(wavs)
                pooled = result is not None
            except PipelineError:
                raise                       # cancel / fatal — don't retry
            except Exception as e:
                self._log(f"  Parallel transcribe unavailable ({e}); using a "
                          f"single process.", "info")
                result = None
        if result is None:
            result = self._transcribe_serial(wavs)
        rows, counts = result
        # Only after a pooled run: what the box could not fit was the workers'
        # models, and those are released by now.  Retrying serially after an
        # already-serial run would just walk into the same wall a second time.
        if pooled:
            rows = self._retry_out_of_memory(rows, counts)
        speech_count = counts["speech"]
        non_speech_count = counts["non"]
        music_count = counts["music"]
        error_count = counts["error"]
        if self.comment_after:
            self._finish_comments(rows, counts)
            return

        # Optional Phase 3: rename speech files using their transcripts
        # so the file explorer view shows the spoken text inline.
        # Mutates ``rows`` in place so the CSV reflects the new names.
        renamed_count = 0
        skipped_renames = 0
        if self.rename_after:
            self._set_phase(2)
            self._log("Renaming speech + music files...", "info")
            new_rows = []
            from .slot_rename import Batch
            # the baseline and everything set on a sound move with it, also when
            # this is cancelled half way (PAD-2260)
            with Batch(self.assets_dir) as batch:
                for rel, kind, text in rows:
                    self._check_cancel()
                    # speech -> spoken text; music -> the literal tag "music".
                    label = text if kind == "speech" else (
                        "music" if kind == "music" else "")
                    if not label:
                        new_rows.append((rel, kind, text))
                        continue
                    new_rel = _renamed_rel_path(rel, label, self.assets_dir)
                    if new_rel == rel:
                        new_rows.append((rel, kind, text))
                        skipped_renames += 1
                        continue
                    dst_abs = os.path.join(self.assets_dir, new_rel)
                    if os.path.exists(dst_abs):
                        self._log(
                            f"  Skipping rename of {rel}: "
                            f"target already exists ({os.path.basename(new_rel)})",
                            "info")
                        new_rows.append((rel, kind, text))
                        skipped_renames += 1
                        continue
                    try:
                        batch.rename(rel, new_rel)
                    except OSError as e:
                        self._log(f"  Rename failed for {rel}: {e}", "error")
                        new_rows.append((rel, kind, text))
                        skipped_renames += 1
                        continue
                    new_rows.append((new_rel, kind, text))
                    renamed_count += 1
            rows = new_rows
            self._log(
                f"  Renamed {renamed_count} file(s); "
                f"{skipped_renames} skipped.",
                "success" if renamed_count else "info")

        self._set_phase(3 if self.rename_after else 2)
        out_path = os.path.join(self.assets_dir, CALLOUTS_CSV)
        self._log(f"Writing {CALLOUTS_CSV}...", "info")
        # A run over a folder named before (Auto-name now, PAD-460) skips the
        # files that already carry a name, so keep what the last run wrote
        # about them; this run's rows win for the files it did transcribe.
        heard = [os.path.join(self.assets_dir, *rel.split("/")) for rel, kind, _t in rows if kind == "speech"]
        rows = _keep_earlier_rows(self.assets_dir, rows)
        # PAD-1069: the comments the user gave sounds in the Audio tab stay
        # with their sounds (a file this run renamed finds its by idx)
        comment_of = earlier_comments(self.assets_dir)
        # folder + file split into their own columns and a numeric seconds
        # column (both plain sort keys in Excel — a tester: the combined
        # path drowned the filename, and the play length was only findable
        # inside the Length-prefix filename).
        with open(out_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["folder", "file", "seconds", "classification",
                        "text"] + ([COMMENT] if comment_of else []))
            for rel, kind, text in rows:
                folder, _, fname = rel.rpartition("/")
                secs = _wav_seconds(
                    os.path.join(self.assets_dir, *rel.split("/")))
                w.writerow([folder, fname,
                            "" if secs is None else "%.3f" % secs,
                            kind, text]
                           + ([comment_of(rel)] if comment_of else []))
        try:                                            # PAD-2337: these words are the recordings' of now
            from . import caption_words
            caption_words.mark(self.assets_dir, heard)
        except Exception as e:                          # noqa: BLE001 - the transcript itself is written
            self._log("  The captions couldn't note which recordings these words are for (%s)." % e, "warning")

        rename_summary = (
            f"\nRenamed {renamed_count} file(s) using transcripts."
            if self.rename_after else "")

        music_summary = (f" Tagged {music_count} long clip(s) as music."
                         if music_count else "")
        # Say it out loud.  These used to be filed as non-speech and vanish into
        # the skipped count, so a run that lost 180 clips to memory pressure
        # read exactly like a run that found 180 more sound effects.
        error_summary = ""
        if error_count:
            error_summary = (
                f"\n\n{error_count} sample(s) could not be transcribed and are "
                f"marked 'error' in the CSV — they keep their original "
                f"names. Almost always this is memory: close other heavy "
                f"programs (a second copy of this app extracting at the same "
                f"time will do it) and press Auto-name now on the Extract "
                f"tab to name the rest. A lower Voice recognition quality "
                f"there also needs less.")
        self._log("Done.", "success")
        self._done(True,
            f"Transcribed {speech_count} speech sample(s); "
            f"skipped {non_speech_count} non-speech sample(s).{music_summary}"
            f"{rename_summary}{error_summary}\n\n"
            f"Output: {out_path}\n\n"
            f"Each row pairs a WAV (folder / file / play seconds) with its "
            f"detected English text (or 'music'). Open in Excel / a CSV "
            f"viewer and search for the callout you want to mod.")

    # ------------------------------------------------------------------
    # PAD-2360: the words as comments, every file keeping its own name
    # ------------------------------------------------------------------
    def _callouts(self):
        """The project's callouts.csv, a new one when there is none."""
        path = os.path.join(self.assets_dir, CALLOUTS_CSV)
        try:
            return (CalloutsFile(path) if os.path.isfile(path)
                    else CalloutsFile.empty(path))
        except (OSError, ValueError, csv.Error) as e:
            raise PipelineError("Transcribe",
                f"Couldn't read {path}: {e}\n"
                f"Fix it or move it out of the project folder, then press "
                f"Auto-name now.")

    def _find_uncommented(self):
        """The sounds callouts.csv has no words for yet, or None when that is
        none of them (the run is over then).  Read before the listening
        starts, so a CSV that can't be read stops the run here and not after
        an hour of it."""
        from .audio_slots import scan_audio_slots
        slots = scan_audio_slots(self.assets_dir, roots=self.sound_dirs,
                                 exts=self.sound_exts, probe=False)
        if not slots:
            raise PipelineError("Transcribe",
                f"No sounds found under {self.assets_dir}.\n"
                f"Run the Extract tab first.")
        callouts = self._callouts()
        have = {_row_rel(callouts, r).lower() for r in callouts.rows
                if callouts.get(r, "text")}
        left = [s.abs_path for s in slots if s.rel_path.lower() not in have]
        if len(left) < len(slots):
            self._log(f"  Skipping {len(slots) - len(left)} sound(s) that "
                      f"already have their words in {CALLOUTS_CSV}.", "info")
        if not left:
            self._done(True,
                "Every sound in this folder already has its words, so there "
                "was nothing left to transcribe.")
            return None
        return left

    def _finish_comments(self, rows, counts):
        """Write what was heard and end the run."""
        self._set_phase(2)
        self._log(f"Writing {CALLOUTS_CSV}...", "info")
        noted, long_ones = self._write_comments(rows)
        extra = ""
        if long_ones:
            extra += (f"\n{long_ones} long clip(s) with words, mostly songs, "
                      f"have them in {CALLOUTS_CSV} only.")
        if counts["error"]:
            extra += (
                f"\n\n{counts['error']} sample(s) could not be transcribed and "
                f"are marked 'error' in the CSV. Almost always this is "
                f"memory: close other heavy programs and press Auto-name now "
                f"on the Extract tab to do the rest. A lower Voice "
                f"recognition quality there also needs less.")
        self._log(f"  Put the words on {noted} sound(s) as their comment.",
                  "success" if noted else "info")
        self._log("Done.", "success")
        music = (f" Tagged {counts['music']} long clip(s) as music."
                 if counts["music"] else "")
        self._done(True,
            f"Transcribed {counts['speech']} speech sample(s); "
            f"skipped {counts['non']} non-speech sample(s).{music}\n"
            f"Put the words on {noted} sound(s) as their comment on the Audio "
            f"tab. No file was renamed.{extra}\n\n"
            f"Output: {os.path.join(self.assets_dir, CALLOUTS_CSV)}")

    def _write_comments(self, rows):
        """Put *rows* in callouts.csv: the words as the sound's text, and as
        its comment unless it has one.  The CSV keeps its other rows, columns
        and format.  Returns ``(comments written, long clips left without)``.

        A clip of music length gets no comment: those words are a song's
        lyrics as often as not, and Auto-name music leaves a sound that has a
        comment alone, so it would never be titled."""
        callouts = self._callouts()         # again: the Audio tab may have
        for name in ("folder", "seconds",   # written to it while this ran
                     "classification", COMMENT):
            if callouts.key(name) is None:
                callouts.fields.append(name)
        key = {k: callouts.key(k) for k in
               ("folder", "file", "seconds", "classification", "text",
                COMMENT)}
        by_rel = {}
        for row in callouts.rows:
            by_rel.setdefault(_row_rel(callouts, row).lower(), row)
        noted = long_ones = 0
        for rel, kind, text in rows:
            row = by_rel.get(rel.lower())
            if row is None:
                folder, _, fname = rel.rpartition("/")
                row = {key["folder"]: folder, key["file"]: fname}
                callouts.rows.append(row)
            secs = _sound_seconds(
                os.path.join(self.assets_dir, *rel.split("/")))
            row[key["seconds"]] = "" if secs is None else "%.3f" % secs
            row[key["classification"]] = kind
            row[key["text"]] = text
            if kind != "speech":
                continue
            if (self.music_min_seconds and secs is not None
                    and secs >= self.music_min_seconds):
                long_ones += 1
            elif not callouts.get(row, COMMENT):
                row[key[COMMENT]] = " ".join(text.split())
                noted += 1
        try:
            callouts.save()
        except OSError as e:
            raise PipelineError("Transcribe",
                f"Couldn't write {callouts.path}: {e}\n"
                f"Close it if it is open in another program, then press "
                f"Auto-name now.")
        return noted, long_ones

    # ------------------------------------------------------------------
    # transcription (serial + parallel share _transcribe_one / _emit_file_row)
    # ------------------------------------------------------------------
    def _resolve_model_dir(self):
        """Download (or reuse) the model snapshot OURSELVES and return the
        local dir to hand to ``WhisperModel`` (serial path and workers alike
        — nothing downstream ever touches the network).

        Why not let faster-whisper download?  Its downloader swallows
        Hugging Face HTTP errors (the anonymous per-IP 429 rate limit,
        dropped connections) and silently falls back to whatever partial
        snapshot is cached, so EVERY failure surfaces as "Unable to open
        file 'model.bin'" — a tester hit that wall repeatedly, with the
        cache self-heal powerless because each "re-download" 429'd the same
        silent way.  Doing the snapshot_download here makes the real error
        visible: 429s wait the server's suggested delay and retry, a dead
        connection says so, and a snapshot missing model.bin is verified
        before anything tries to load it.
        """
        try:
            from huggingface_hub import snapshot_download
        except Exception:
            return self.model_size   # odd env: fall back to faster-whisper
        _disable_hf_progress_bars()
        repo = "Systran/faster-whisper-%s" % self.model_size

        d = _local_model_dir(self.model_size)
        if d:
            return d                  # complete cache: zero network traffic
        approx_mb = _MODEL_APPROX_MB.get(self.model_size)
        self._log(f"  Downloading the {self.model_size} model "
                  f"(~{approx_mb or '?'} MB, one-time)...", "info")
        rate_retries = 0
        while True:
            self._check_cancel()
            err = None
            watcher = self._start_download_watcher(approx_mb)
            try:
                snapshot_download(repo, allow_patterns=_MODEL_PATTERNS)
            except Exception as e:
                err = e
            finally:
                watcher()
            if err is None:
                d = _local_model_dir(self.model_size)
                if d:
                    self._log_line("whisper-dl",
                                   f"  Model downloaded ({self.model_size}).",
                                   "success")
                    return d
                err = RuntimeError("download finished but 'model.bin' is "
                                   "missing from the snapshot")
            if _looks_like_rate_limited(err) and rate_retries < 2:
                rate_retries += 1
                wait = _rate_limit_wait_seconds(err)
                self._log(
                    f"  Hugging Face is rate-limiting model downloads "
                    f"from this IP (HTTP 429). Waiting {wait}s, then "
                    f"retrying ({rate_retries}/2)...", "info")
                self._wait_seconds(wait)
                continue
            if _looks_like_rate_limited(err):
                raise PipelineError("Transcribe",
                    f"Failed to download the Whisper model "
                    f"{self.model_size!r}: Hugging Face is rate-limiting "
                    f"downloads from your IP (HTTP 429 Too Many "
                    f"Requests).\n\n"
                    f"This is temporary — wait a few minutes and run "
                    f"Auto-transcribe again. The model is downloaded once "
                    f"and cached, so this only affects the first run.")
            raise PipelineError("Transcribe",
                f"Failed to download the Whisper model "
                f"{self.model_size!r}: {err}\n\n"
                f"Check your internet connection and try again — the "
                f"model is downloaded once and cached. (Settings ⚙ → "
                f"Clear downloaded voice models resets the cache.)")

    def _load_model(self):
        """Construct the single in-process WhisperModel (serial path) from
        the locally resolved snapshot.

        Self-heals a corrupt cache: if ctranslate2 can't open a snapshot
        that looked complete (truncated blob), the model's cache dir is
        moved aside and re-resolved (= clean re-download) once before
        surfacing a precise fix.  Download errors — including the 429 rate
        limit — surface from :meth:`_resolve_model_dir` with their own
        messages and never reach the corrupt-cache one.
        """
        from faster_whisper import WhisperModel
        healed = False
        while True:
            mdir = self._resolve_model_dir()
            try:
                more = {"cpu_threads": self.cpu_threads} if self.cpu_threads else {}
                return WhisperModel(mdir, device="cpu", compute_type="int8", **more)
            except Exception as e:
                if not healed and _looks_like_corrupt_model(e):
                    healed = True
                    why = _heal_whisper_cache(self.model_size)
                    if why:
                        self._log(
                            f"  Cached {self.model_size} model looked corrupt "
                            f"({why}); re-downloading...", "info")
                        continue
                cache = _whisper_cache_dir(self.model_size)
                where = (cache
                         or "the huggingface cache (~/.cache/huggingface/hub)")
                raise PipelineError("Transcribe",
                    f"Failed to load Whisper model {self.model_size!r}: "
                    f"{e}\n\n"
                    f"The cached model may be incomplete or corrupt. Delete\n"
                    f"  {where}\n"
                    f"(or use Settings ⚙ → Clear downloaded voice "
                    f"models) then try again with "
                    f"internet available — the model is downloaded once "
                    f"and cached.")

    def _start_download_watcher(self, approx_mb, cache_dir=None):
        """Live feedback while ``snapshot_download`` blocks: a daemon thread
        polls the model's growing cache dir and rewrites ONE keyed log line
        ("… 340 / 1500 MB") every couple of seconds, so a multi-GB model
        download doesn't look like a hang (David).  Returns a stop()
        callable; safe no-matter-what — any polling error just ends it."""
        import threading

        stop = threading.Event()

        def _dir_mb():
            d = cache_dir() if cache_dir else _whisper_cache_dir(self.model_size)
            if not d:
                return 0
            total = 0
            for dirpath, _dirs, files in os.walk(d):
                for fn in files:
                    try:
                        total += os.path.getsize(os.path.join(dirpath, fn))
                    except OSError:
                        pass
            return total // 1_000_000

        def _watch():
            try:
                while not stop.wait(2.0):
                    mb = _dir_mb()
                    if mb <= 0:
                        continue
                    of = f" / ~{approx_mb}" if approx_mb else ""
                    self._log_line(
                        "whisper-dl",
                        f"  Downloading the {self.model_size} model... "
                        f"{mb}{of} MB", "info")
            except Exception:
                pass

        t = threading.Thread(target=_watch, daemon=True)
        t.start()

        def _stop():
            stop.set()
            t.join(timeout=0.5)

        return _stop

    def _wait_seconds(self, seconds):
        """Sleep *seconds* in 1s slices so Cancel stays responsive."""
        import time
        for _ in range(int(seconds)):
            self._check_cancel()
            time.sleep(1)

    def _emit_file_row(self, n, total, rel, kind, text, errored, counts):
        """Tally one transcribed file, drive progress, and log its line.
        ``n`` is the 1-based completion count; ``counts`` is a mutable
        :func:`_new_counts` dict.  Returns the ``(rel, kind, text)`` CSV row.
        Shared by the serial + parallel paths so they report alike."""
        if errored:
            if _looks_like_out_of_memory(errored):
                counts["oom"].append(rel)
                self._log(f"  {rel}: ran out of memory while transcribing "
                          f"({errored}).", "info")
            else:
                self._log(f"  {rel}: transcribe error ({errored}); leaving it "
                          f"unnamed.", "info")
        _tally(counts, kind)
        self._progress(n, total,
                       f"{counts['speech']} speech / {counts['music']} music / "
                       f"{counts['non']} skipped")
        self._log(f"  [{n}/{total}] {rel}: {_row_tag(kind, text)}", "info")
        return (rel, kind, text)

    def _retry_out_of_memory(self, rows, counts):
        """Re-transcribe, one file at a time in this process, every clip the
        worker pool could not get memory for.  Returns the patched *rows*.

        Each pool worker holds its own model and they peak together on the long
        clips, so anything else heavy on the box at the same time starves them:
        a tester ran two copies of the app to extract two versions at once and
        180 of his 927 clips came back with allocation errors.  By the time this
        runs the pool is gone, so one model on its own normally fits and the
        clip transcribes as it should have the first time.  A rescue pass only
        -- a clip that fails again keeps its error row and is counted as such.
        """
        rels = list(dict.fromkeys(counts.get("oom") or ()))
        if not rels:
            return rows
        self._log(f"{len(rels)} sample(s) ran out of memory while the workers "
                  f"were running; retrying them one at a time...", "info")
        try:
            model = self._load_model()
        except PipelineError as e:
            self._log(f"  Could not reload the model for the retry ({e}).",
                      "info")
            return rows
        first = {}
        for i, (rel, _kind, _text) in enumerate(rows):
            first.setdefault(rel, i)
        recovered = 0
        for n, rel in enumerate(rels, 1):
            self._check_cancel()
            abs_path = os.path.join(self.assets_dir, *rel.split("/"))
            _rel, kind, text, errored = _transcribe_one(
                model, rel, abs_path, self.music_min_seconds, oom_retries=0)
            i = first.get(rel)
            if i is None:
                continue
            counts["error"] -= 1
            _tally(counts, kind)
            rows[i] = (rel, kind, text)
            if kind == "error":
                self._log(f"  [{n}/{len(rels)}] {rel}: still out of memory "
                          f"({errored}).", "info")
                continue
            recovered += 1
            self._log(f"  [{n}/{len(rels)}] {rel}: {_row_tag(kind, text)}",
                      "info")
        self._log(f"  Recovered {recovered} of {len(rels)} sample(s) on the "
                  f"retry.", "success" if recovered else "info")
        counts["oom"] = []
        return rows

    def _open_metal(self, words=False):
        """The model on an Apple chip, or None when it will not run there.
        *words*: it is to give every word its time."""
        self._log("Loading Whisper model for Apple Silicon (Metal)...", "info")
        try:
            path = transcribe_metal.cached_model_path(self.model_size)
            if path is None:
                approx = _MODEL_APPROX_MB[self.model_size]
                self._log(f"  Downloading the {self.model_size} Metal model "
                          f"(~{approx} MB, one-time)...", "info")
                _disable_hf_progress_bars()
                # The same live "N / ~M MB" line as the CPU download: medium
                # is ~1.5 GB and would otherwise look like a hang.
                watcher = self._start_download_watcher(
                    approx, cache_dir=transcribe_metal.cache_dir)
                try:
                    path = transcribe_metal.model_path(self.model_size)
                finally:
                    watcher()
                self._log_line("whisper-dl",
                               f"  Model downloaded ({self.model_size}).",
                               "success")
            self._check_cancel()
            model = transcribe_metal.MetalModel(path, self.model_size if words else "")
        except PipelineError:
            raise
        except Exception as e:
            self._check_cancel()
            self._log(f"  Metal transcription unavailable ({e}). Using CPU.", "info")
            return None
        self._log(f"  Model loaded ({self.model_size}, Apple Silicon Metal).",
                  "success")
        return model

    def _transcribe_metal(self, wavs):
        model = self._open_metal()
        if model is None:
            return None
        try:
            return self._transcribe_in_order(wavs, model, accelerator="Metal")
        finally:
            model.close()

    def _open_cuda(self):
        """The model on an NVIDIA card, or None when it will not run there."""
        model, loaded = None, False
        try:
            model = transcribe_cuda.open_worker()
            path = self._resolve_model_dir()
            self._check_cancel()
            self._log("Loading Whisper model for NVIDIA CUDA...", "info")
            device = model.request({"model": path})
            loaded = True
        except (OSError, WhisperWorkerError) as e:
            self._check_cancel()
            self._log(f"  NVIDIA CUDA transcription unavailable ({e}). Using CPU.",
                      "info")
            return None
        finally:
            if model is not None and not loaded:
                model.close()
        self._log(f"  Model loaded ({self.model_size}, NVIDIA CUDA device "
                  f"{device['device_index']}, {device['compute_type']}).",
                  "success")
        return model

    def _transcribe_cuda(self, wavs):
        model = self._open_cuda()
        if model is None:
            return None
        try:
            return self._transcribe_in_order(wavs, model, accelerator="NVIDIA CUDA")
        finally:
            model.close()

    def open_for_words(self):
        """A worker on this computer's graphics card that gives every word its
        time (``WhisperWorker.hear``), or None: the processor is used then."""
        if transcribe_metal.available(self.model_size):
            return self._open_metal(words=True)
        if sys.platform == "win32" or sys.platform.startswith("linux"):
            return self._open_cuda()
        return None

    def _load_cpu_model(self):
        self._log("Loading faster-whisper model...", "info")
        model = self._load_model()
        self._log(f"  Model loaded ({self.model_size}, int8 CPU).", "success")
        return model

    def _transcribe_serial(self, wavs):
        return self._transcribe_in_order(wavs, self._load_cpu_model())

    def _transcribe_in_order(self, wavs, model, *, accelerator=None):
        self._set_phase(1)
        self._log(f"Transcribing {len(wavs)} sample(s) "
                  f"(non-speech files skip Whisper via VAD)...", "info")
        counts = _new_counts()
        rows = []
        total = len(wavs)
        for i, abs_path in enumerate(wavs):
            self._check_cancel()
            rel = os.path.relpath(abs_path, self.assets_dir).replace("\\", "/")
            try:
                _rel, kind, text, errored = _transcribe_one(
                    model, rel, abs_path, self.music_min_seconds)
            except WhisperWorkerError as e:
                self._check_cancel()
                model.close()
                self._log(f"  {accelerator} transcription stopped ({e}). "
                          "Continuing on CPU.", "info")
                model = self._load_cpu_model()
                _rel, kind, text, errored = _transcribe_one(
                    model, rel, abs_path, self.music_min_seconds)
            rows.append(self._emit_file_row(i + 1, total, rel, kind, text,
                                            errored, counts))
        return rows, counts

    def _transcribe_parallel(self, wavs):
        """Transcribe across a spawn pool — one WhisperModel per worker, one task
        per WAV — streaming each file's result back as it lands (the log keeps
        animating) and reassembling rows in the original wav order so the CSV is
        identical to the serial path.  Raises if the pool can't start so the
        caller can fall back to one process."""
        import multiprocessing as mp
        # Resolve (download if needed) the model snapshot ONCE before
        # spawning workers and hand them the local PATH: on a cold cache
        # every worker would otherwise download it at once, and ~8
        # simultaneous anonymous downloads is exactly what trips Hugging
        # Face's per-IP rate limit (a tester's 429).  A partial cache dir
        # counts as cold — _resolve_model_dir verifies model.bin exists.
        model_ref = self._resolve_model_dir()
        ncpu = os.cpu_count() or 2
        # Workers are bounded by CPUs (cap 8: each loads its own model, so more
        # is start-up tax for diminishing return) AND by a RAM budget, so a
        # heavy model can't over-subscribe memory and start failing mid-run
        # ("mkl_malloc: failed to allocate memory" — a tester's 7 medium.en
        # workers).  See _plan_workers.
        cpu_cap = max(1, min(ncpu - 1, len(wavs), 8))
        nworkers = _plan_workers(self.model_size, ncpu, len(wavs))
        if nworkers < cpu_cap:
            self._log(f"  Using {nworkers} worker(s) (not {cpu_cap}) so the "
                      f"{self.model_size} model fits in available RAM.", "info")
        # One ctranslate2 thread per worker: nworkers models otherwise each grab
        # every core (N× oversubscription that erases the parallelism win).
        ctx = mp.get_context("spawn")
        self._log(f"  Loading {nworkers} model(s) across {nworkers} "
                  f"process(es)...", "info")
        pool = ctx.Pool(nworkers, initializer=_tw_init,
                        initargs=(model_ref, self.music_min_seconds, 1))
        tasks = []
        for i, abs_path in enumerate(wavs):
            rel = os.path.relpath(abs_path, self.assets_dir).replace("\\", "/")
            tasks.append((i, rel, abs_path))
        rows_by_idx = [None] * len(wavs)
        counts = _new_counts()
        total = len(wavs)
        done = 0
        try:
            # Confirm a worker booted (model loaded) before committing — a
            # generous window because the very first run downloads tiny.en
            # (~75 MB); cached runs load in a second or two.
            pool.apply_async(_tw_probe).get(timeout=600)
            self._log(f"  Model(s) loaded ({self.model_size}, int8 CPU).",
                      "success")
            self._set_phase(1)
            self._log(f"Transcribing {len(wavs)} sample(s) "
                      f"(non-speech files skip Whisper via VAD)...", "info")
            for idx, rel, kind, text, errored in pool.imap_unordered(
                    _tw_worker, tasks):
                self._check_cancel()
                done += 1
                rows_by_idx[idx] = self._emit_file_row(
                    done, total, rel, kind, text, errored, counts)
            pool.close()
        finally:
            pool.terminate()
            pool.join()
        rows = [r for r in rows_by_idx if r is not None]
        return rows, counts


# An inference run that could not get memory.  Whisper reaches three different
# allocators -- ctranslate2/oneDNN for the model, ONNX Runtime for the Silero
# VAD, numpy for the audio buffer -- and each words the same failure its own
# way; none of them raises ``MemoryError``, so the only thing they share is the
# text.  A tester extracting two cards in two copies of the app at once got all
# five of these in one run (163 x mkl_malloc, 12 x "could not create a memory
# object", plus one each from ONNX, numpy and errno 12).
_OOM_MARKERS = (
    "mkl_malloc",
    "failed to allocate",
    "cannot allocate memory",
    "could not create a memory object",
    "bad allocation",
    "bad_alloc",
    "unable to allocate",
    "out of memory",
    "insufficient memory",
    "memoryerror",
)


def _looks_like_out_of_memory(exc):
    """True if *exc* (an exception or an already-stringified one) is an
    allocation failure rather than a real problem with the audio.

    Worth telling apart because the two want opposite handling: a bad WAV will
    fail again forever, an allocation failure is a moment of contention that a
    retry usually clears."""
    msg = str(exc).lower()
    return any(m in msg for m in _OOM_MARKERS)


# Waits between in-worker retries of an allocation failure, jittered so eight
# workers that hit the wall on the same long clip don't march back into it
# together.
_OOM_RETRY_WAITS = (1.5, 4.0)


class _AvWithoutMetadataErrors:
    """Stand-in for the ``av`` module inside ``faster_whisper.audio`` whose
    ``open`` drops ``metadata_errors`` when this PyAV no longer takes it.

    faster-whisper 1.2.1 (the newest) opens every clip with
    ``av.open(..., metadata_errors="ignore")``; PyAV 19 removed that argument,
    so on a fresh install (pip picks the newest av) every clip failed with
    "open() got an unexpected keyword argument 'metadata_errors'" and nothing
    was named (PAD-936).  Everything else is the real module."""

    def __init__(self, av):
        self._av = av

    def __getattr__(self, name):
        return getattr(self._av, name)

    def open(self, *args, **kwargs):
        try:
            return self._av.open(*args, **kwargs)
        except TypeError as e:
            if "metadata_errors" not in kwargs or "metadata_errors" not in str(e):
                raise
            kwargs.pop("metadata_errors")
            return self._av.open(*args, **kwargs)


def _patch_faster_whisper_av():
    """Point faster-whisper's audio decoder at :class:`_AvWithoutMetadataErrors`
    (once per process; the serial loop and every pool worker call this)."""
    try:
        import faster_whisper.audio as fw_audio
    except Exception:
        return
    av = getattr(fw_audio, "av", None)
    if av is not None and not isinstance(av, _AvWithoutMetadataErrors):
        fw_audio.av = _AvWithoutMetadataErrors(av)


def _transcribe_one(model, rel, abs_path, music_min_seconds, oom_retries=2):
    """Transcribe one WAV with VAD and classify it as speech / music /
    non-speech.  Returns ``(rel, kind, text, errored)`` where ``errored`` is
    ``None`` or the error string.  Module-level with the model passed in so the
    serial loop AND the spawned workers run the IDENTICAL logic → identical rows.

    An allocation failure is retried up to *oom_retries* times after a short
    jittered wait: the workers all peak together on the long clips, so the
    squeeze is usually over in seconds.  What it will not do is call the clip
    non-speech -- that wrote a guess into callouts.csv as though it were a
    finding, and left the file unnamed with nothing in the summary to say why.
    A clip that runs out of memory to the end comes back as kind ``"error"``.
    """
    import random
    import time
    _patch_faster_whisper_av()
    last = None
    for attempt in range(oom_retries + 1):
        try:
            segments, info = model.transcribe(
                abs_path,
                language="en",
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 250},
                beam_size=1,
                best_of=1,
                condition_on_previous_text=False,
            )
            segments = list(segments)
            last = None
            break
        except WhisperWorkerError:
            raise
        except Exception as e:
            last = e
            if attempt >= oom_retries or not _looks_like_out_of_memory(e):
                break
            wait = _OOM_RETRY_WAITS[min(attempt, len(_OOM_RETRY_WAITS) - 1)]
            time.sleep(wait * (0.5 + random.random()))
    if last is not None:
        return (rel, "error", "", str(last))

    text = " ".join(s.text.strip() for s in segments).strip()
    if text:
        return (rel, "speech", text, None)
    # No speech.  A long non-speech clip is almost always music (songs run
    # minutes; SFX/ambience beds are short) — tag it so the music corpus is
    # isolated for fingerprint-titling.
    dur = float(getattr(info, "duration", 0.0) or 0.0)
    if music_min_seconds and dur >= music_min_seconds:
        return (rel, "music", "", None)
    return (rel, "non-speech", "", None)


# --------------------------------------------------------------------------
# spawn-pool workers (one WhisperModel per process; top-level so they pickle)
# --------------------------------------------------------------------------
_TW_MODEL = None
_TW_MUSIC_MIN = None


def _tw_init(model_ref, music_min_seconds, cpu_threads):
    """*model_ref* is the LOCAL snapshot dir _resolve_model_dir returned
    (workers must never download — see _transcribe_parallel); a bare model
    size still works for the odd env without huggingface_hub."""
    global _TW_MODEL, _TW_MUSIC_MIN
    from faster_whisper import WhisperModel
    _TW_MODEL = WhisperModel(model_ref, device="cpu", compute_type="int8",
                             cpu_threads=cpu_threads)
    _TW_MUSIC_MIN = music_min_seconds


def _tw_probe():
    """Cheap task confirming a worker's model loaded (init ran)."""
    return _TW_MODEL is not None


def _tw_worker(task):
    """task = (idx, rel, abs_path).  Returns (idx, rel, kind, text, errored)."""
    idx, rel, abs_path = task
    rel, kind, text, errored = _transcribe_one(
        _TW_MODEL, rel, abs_path, _TW_MUSIC_MIN)
    return (idx, rel, kind, text, errored)


def _looks_like_corrupt_model(exc):
    """True if *exc* from loading WhisperModel smells like a bad cache.

    Targets the interrupted-download signature ("Unable to open file
    'model.bin'") so we don't nuke a perfectly good cache over an
    unrelated failure (e.g. out of disk, ctranslate2 mismatch)."""
    msg = str(exc).lower()
    return ("model.bin" in msg
            or "unable to open file" in msg
            or "no such file or directory" in msg)


def _looks_like_rate_limited(exc):
    """True if *exc* from loading WhisperModel smells like Hugging Face's
    per-IP download rate limit (HTTP 429)."""
    msg = str(exc).lower()
    return ("429" in msg or "too many requests" in msg
            or "rate limit" in msg or "rate-limit" in msg)


def _rate_limit_wait_seconds(exc):
    """Extract the server-suggested retry delay from a 429 error message
    ("... Retry after 20 seconds ..."), clamped to [15, 300]s; 60s when the
    message carries no number."""
    import re
    m = re.search(r"retry after (\d+)", str(exc), re.IGNORECASE)
    if not m:
        m = re.search(r"(\d+)\s*seconds", str(exc))
    if m:
        return max(15, min(300, int(m.group(1)) + 5))
    return 60


def _whisper_cache_dir(model_size):
    """Best-effort path to the huggingface cache dir for *model_size*.

    Returns the dir only if it actually exists, else None.  Honours
    HF_HOME / HF_HUB_CACHE via huggingface_hub's own resolved constant
    so we point at the same place faster-whisper downloaded to."""
    repo = f"models--Systran--faster-whisper-{model_size}"
    try:
        from huggingface_hub.constants import HF_HUB_CACHE
        base = HF_HUB_CACHE
    except Exception:
        base = os.path.join(os.path.expanduser("~"), ".cache",
                            "huggingface", "hub")
    d = os.path.join(base, repo)
    return d if os.path.isdir(d) else None


def clear_whisper_cache():
    """Delete every cached PAD voice model — all sizes, plus any
    ``.corrupt`` dirs the self-heal set aside.  Returns ``(n_dirs,
    bytes_freed)``; the next Auto-name call-outs run re-downloads its model.
    Backs the ⚙ menu's "Clear downloaded voice models" (a tester's ask:
    a user-friendly way out of a cache no automatic heal could recover)."""
    try:
        from huggingface_hub.constants import HF_HUB_CACHE
        base = HF_HUB_CACHE
    except Exception:
        base = os.path.join(os.path.expanduser("~"), ".cache",
                            "huggingface", "hub")
    if not os.path.isdir(base):
        return 0, 0
    n = freed = 0
    for fn in os.listdir(base):
        if not (fn.startswith("models--Systran--faster-whisper-")
                or fn == transcribe_metal.CACHE_FOLDER):
            continue
        d = os.path.join(base, fn)
        if not os.path.isdir(d):
            continue
        size = 0
        for dirpath, _dirs, files in os.walk(d):
            for f in files:
                try:
                    size += os.path.getsize(os.path.join(dirpath, f))
                except OSError:
                    pass
        shutil.rmtree(d, ignore_errors=True)
        if not os.path.isdir(d):
            n += 1
            freed += size
    return n, freed


def _heal_whisper_cache(model_size):
    """Move a corrupt cached model dir aside so the next load re-downloads.

    Returns a short human reason if it cleared something, else None.
    Renames to ``<dir>.corrupt`` first (cheap, reversible-ish); falls back
    to a hard delete if the rename is blocked."""
    d = _whisper_cache_dir(model_size)
    if not d:
        return None
    aside = d + ".corrupt"
    try:
        if os.path.exists(aside):
            shutil.rmtree(aside, ignore_errors=True)
        os.rename(d, aside)
        return f"moved {os.path.basename(d)} aside"
    except OSError:
        try:
            shutil.rmtree(d, ignore_errors=True)
            if not os.path.isdir(d):
                return f"cleared {os.path.basename(d)}"
        except OSError:
            pass
    return None


def _keep_earlier_rows(assets_dir, rows):
    """*rows* plus the rows an earlier ``callouts.csv`` in *assets_dir* holds
    for files this run did not transcribe (they already carried a name) and
    that are still there, sorted by path.  *rows* alone when there is no
    earlier CSV or nothing in it to keep."""
    path = os.path.join(assets_dir, CALLOUTS_CSV)
    try:
        with open(path, encoding="utf-8", newline="") as f:
            earlier = list(csv.DictReader(f))
    except (OSError, ValueError, csv.Error):
        return rows
    seen = {rel for rel, _kind, _text in rows}
    kept = []
    for r in earlier:
        fname = (r.get("file") or "").strip()
        if not fname:
            continue
        folder = (r.get("folder") or "").strip()
        rel = f"{folder}/{fname}" if folder else fname
        if rel in seen or not os.path.isfile(
                os.path.join(assets_dir, *rel.split("/"))):
            continue
        seen.add(rel)
        kept.append((rel, r.get("classification") or "",
                     r.get("text") or ""))
    if not kept:
        return rows
    return sorted(list(rows) + kept, key=lambda r: r[0].lower())


def decode_key(rel):
    """``(folder, idx)`` naming the decoded sound *rel* (a ``folder/file``
    path) whatever its name now, both lower case, or None when its file name
    has no idx number: how a row finds its sound again after a rename."""
    from .name_memory import split_decode_name
    folder, _, fname = rel.rpartition("/")
    parts = split_decode_name(fname)
    if not parts:
        return None
    return folder.lower(), parts[0].rpartition(" - ")[2].lower()


def earlier_comments(assets_dir):
    """PAD-1069: a function giving the comment the ``callouts.csv`` in
    *assets_dir* holds for a sound (``folder/file``; by its idx number in the
    same folder when that file is not named there), or None when the CSV
    has no comment column.  A comment is never lost to a re-run."""
    path = os.path.join(assets_dir, CALLOUTS_CSV)
    if not os.path.isfile(path):
        return None
    try:
        cf = CalloutsFile(path)
    except (OSError, ValueError, csv.Error):
        return None
    if cf.key(COMMENT) is None:
        return None
    by_rel, by_idx = {}, {}
    for r in cf.rows:
        note, fname = cf.get(r, COMMENT), cf.get(r, "file")
        if not note or not fname:
            continue
        folder = cf.get(r, "folder").replace("\\", "/").strip("/")
        rel = f"{folder}/{fname}" if folder else fname
        by_rel.setdefault(rel, note)
        key = decode_key(rel)
        if key:
            by_idx.setdefault(key, note)

    def comment_of(rel):
        if rel in by_rel:
            return by_rel[rel]
        return by_idx.get(decode_key(rel), "")
    return comment_of


class CalloutsFile:
    """A ``callouts.csv`` as the user left it, for Rename from callouts.csv
    (PAD-894).  Spreadsheets save it back their own way (a French Excel
    writes ``;`` and Windows-1252, others add a BOM), so the delimiter and
    encoding are read from the file and :meth:`save` writes them back the
    same.  ``rows`` are dicts keyed by the header as written; ``key(name)``
    finds a column whatever its case or padding."""

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            raw = f.read()
        if raw.startswith(b"\xef\xbb\xbf"):
            self.encoding = "utf-8-sig"
        else:
            try:
                raw.decode("utf-8")
                self.encoding = "utf-8"
            except UnicodeDecodeError:
                self.encoding = "cp1252"
        text = raw.decode(self.encoding, errors="replace")
        head = text.split("\n", 1)[0]
        self.delimiter = max(",;\t", key=head.count)
        reader = csv.DictReader(text.splitlines(keepends=True),
                                delimiter=self.delimiter)
        self.fields = list(reader.fieldnames or [])
        self.rows = list(reader)
        for want in ("file", "text"):
            if self.key(want) is None:
                raise ValueError(
                    "%s has no \"%s\" column (its first line names the "
                    "columns: folder, file, seconds, classification, text)."
                    % (CALLOUTS_CSV, want))

    @classmethod
    def empty(cls, path):
        """A new callouts.csv at *path* with no rows yet, in the columns and
        encoding Auto-name writes (PAD-1048: a project named by hand)."""
        self = cls.__new__(cls)
        self.path = path
        self.encoding, self.delimiter = "utf-8", ","
        self.fields = ["folder", "file", "seconds", "classification", "text"]
        self.rows = []
        return self

    #: PAD-1246: other headers a column goes by in a CSV brought back from a
    #: spreadsheet or an LLM ("Comments", "Notes"), tried after the name itself
    ALIASES = {COMMENT: ("comments", "note", "notes")}

    def key(self, name):
        heads = {(f or "").strip().lower(): f for f in reversed(self.fields)}
        for want in (name,) + self.ALIASES.get(name, ()):
            if want in heads:
                return heads[want]
        return None

    def get(self, row, name):
        k = self.key(name)
        return ((row.get(k) if k else "") or "").strip()

    def save(self):
        with open(self.path, "w", encoding=self.encoding, errors="replace",
                  newline="") as f:
            w = csv.DictWriter(f, self.fields, delimiter=self.delimiter,
                               extrasaction="ignore")
            w.writeheader()
            w.writerows(self.rows)


def _row_rel(callouts, row):
    """The ``folder/file`` path a :class:`CalloutsFile` row names, or ""."""
    fname = callouts.get(row, "file")
    folder = callouts.get(row, "folder").replace("\\", "/").strip("/")
    return f"{folder}/{fname}" if folder and fname else fname


def _sound_seconds(path):
    """:func:`_wav_seconds` for an ``.ogg`` or a compressed WAV as well, read
    from the file itself (no ffprobe for each of thousands of sounds)."""
    secs = _wav_seconds(path)
    if secs is None:
        from .audio import detect_audio_info
        info = detect_audio_info(path)
        secs = (info.duration if info else 0) or None
    return secs


def _wav_seconds(path):
    """Play length of *path* in seconds (float), or None if unreadable."""
    import wave
    try:
        w = wave.open(path, "rb")
        try:
            n, r = w.getnframes(), w.getframerate()
        finally:
            w.close()
        return (n / float(r)) if r else None
    except Exception:
        return None


# A decode WAV that already carries a name suffix — either a prior transcript
# or a Sound-Test-menu SFX name the extractor applied (``idx0007 - SE FX ...``).
# Whisper skips these: they're already titled, they're SFX/music beds with no
# speech to transcribe, and re-appending a transcript would double the suffix.
_NAMED_DECODE_RE = re.compile(
    r"^(?:\d+m\d+s\d+ - )?(?:idx\d+|music_cat\d+_\d+) - .+\.wav$", re.IGNORECASE)


def _find_wavs(root):
    """Walk *root* and return sorted absolute paths of every un-named decode
    ``.wav`` (bare ``idx####`` / ``music_catNN_####`` files).  Already-named
    files — prior transcripts and menu-named SFX — are skipped."""
    found = []
    for dirpath, _, filenames in os.walk(root):
        for fn in filenames:
            if (fn.lower().endswith(".wav") and not fn.startswith(".")
                    and not _NAMED_DECODE_RE.match(fn)):
                found.append(os.path.join(dirpath, fn))
    found.sort()
    return found


def _has_named_wavs(root):
    """True if *root* holds a decode ``.wav`` that already carries a name (the
    files :func:`_find_wavs` leaves out)."""
    for _dirpath, _, filenames in os.walk(root):
        for fn in filenames:
            if not fn.startswith(".") and _NAMED_DECODE_RE.match(fn):
                return True
    return False


# Characters not allowed in Windows filenames + the path separators that
# would let a malicious transcript escape the dir.  Replaced with '_'.
_FORBIDDEN_FILENAME_CHARS = r'<>:"|?*/\\'
# Cap the transcript part of a renamed filename at this many chars: the
# same cap a rename in Replace Audio has (PAD-1158: was 80, which cut long
# callouts short).  The path-length side is name_memory.fit_label's job.
_MAX_TEXT_LEN = name_memory.MAX_LABEL


def _renamed_rel_path(rel_path, text, assets_dir=None):
    """Compute the renamed relative path for a transcribed file.

    ``original.wav`` + ``"Joust champion!"`` -> ``original - Joust champion!.wav``.

    Sanitizes the transcript so the new name is safe on Windows + macOS
    + Linux: strips path separators, replaces reserved chars, collapses
    whitespace, truncates over-long transcripts, and trims trailing
    periods (which Windows quietly drops, breaking exact-name lookups).
    """
    parent, base = os.path.split(rel_path)
    stem, ext = os.path.splitext(base)
    if not text:
        return rel_path

    safe = []
    for ch in text:
        if ch in _FORBIDDEN_FILENAME_CHARS:
            safe.append("_")
        elif ch == "\n" or ch == "\r" or ch == "\t":
            safe.append(" ")
        else:
            safe.append(ch)
    cleaned = "".join(safe).strip()
    # Collapse runs of whitespace introduced by char replacements.
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > _MAX_TEXT_LEN:
        cleaned = cleaned[:_MAX_TEXT_LEN].rstrip() + "..."
    cleaned = cleaned.rstrip(". ")
    if cleaned and assets_dir:
        # as much of it as this folder still holds (Windows' 260 limit)
        cleaned = name_memory.fit_label(os.path.join(assets_dir, parent),
                                        stem, cleaned, ext)
    if not cleaned:
        return rel_path

    new_base = f"{stem} - {cleaned}{ext}"
    return os.path.join(parent, new_base).replace("\\", "/")
