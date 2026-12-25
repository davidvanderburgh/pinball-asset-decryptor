"""Audio-slot scanning + replacement staging for the 'Replace Audio' GUI tab.

A *slot* is an audio file (.wav / .ogg) that already exists in an extracted
assets folder.  The GUI lists every slot with its original name + format,
lets the user assign a replacement file of *any* audio format, and then this
module *stages* those assignments: each replacement is format-matched to the
slot it replaces (codec / channels / sample-rate / bit-depth, optionally
duration) and written over the original file in the assets folder.

Because the staged file lands at the original's exact path + name, the
existing per-manufacturer Write pipeline picks it up as a changed asset and
repacks it — no manual copy-paste-and-rename by the user.  This module is
manufacturer-agnostic; it only relies on every file-based plugin laying its
audio down as loose .wav/.ogg files (JJP, Spooky, American Pinball, Pinball
Brothers, Dutch Pinball, Pedretti's
decoded PinSound packs).
"""

import os
import shutil
import time
from dataclasses import dataclass, replace
from typing import Dict, List, Optional

from .audio import (AudioInfo, detect_audio_info, find_ffmpeg,
                    process_modified_audio, transcode_to)
from .hidden_data import tidy as _tidy
from .checksums import slot_dir_filter

# Audio containers we treat as replaceable slots.
AUDIO_EXTS = (".wav", ".ogg")


def replace_with_retry(src, dst, attempts=6, base_delay=0.1):
    """``os.replace(src, dst)`` hardened against transient Windows sharing
    locks.  Shared by the audio / video / image slot stagers (see
    :mod:`core.video_slots`, :mod:`core.image_slots`).

    On network shares (SMB / NAS — e.g. ``//server/...``) and machines with
    antivirus, the Search indexer, or a media preview holding the destination,
    the atomic rename can fail with ``PermissionError`` ([WinError 5] Access is
    denied, or [WinError 32] the file is in use) even when nothing is durably
    wrong: the lock clears in a fraction of a second.  Retry a few times with a
    short exponential backoff; if it still won't rename, fall back to
    overwriting the destination's *contents* in place (copy + unlink the temp),
    which doesn't have to delete the destination first and so survives a
    lingering reader.  Re-raises the last error only if every path fails."""
    last = None
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except OSError as e:               # WinError 5 / 32 -> PermissionError
            last = e
            time.sleep(base_delay * (2 ** i))
    # Last resort: overwrite contents (no destination unlink, so a held read
    # handle on the original no longer blocks us).
    try:
        shutil.copyfile(src, dst)
        try:
            os.remove(src)
        except OSError:
            pass
        return
    except OSError:
        pass
    raise last

# Replacement inputs the user may drop in (we transcode the rest via ffmpeg).
REPLACEMENT_EXTS = (".wav", ".ogg", ".mp3", ".flac", ".m4a", ".aac",
                    ".opus", ".wma", ".aiff", ".aif")


@dataclass
class AudioSlot:
    """One replaceable audio file found in an extracted assets folder."""
    rel_path: str                  # forward-slash path relative to assets_dir
    abs_path: str
    ext: str                       # ".wav" / ".ogg"
    info: Optional[AudioInfo]      # None if the header couldn't be parsed
    size: int

    @property
    def folder(self) -> str:
        """Parent folder of the slot (\"\" for files at the assets root)."""
        return os.path.dirname(self.rel_path)

    @property
    def duration(self) -> float:
        """Length in seconds (0.0 when the header couldn't be parsed)."""
        return self.info.duration if self.info else 0.0

    def format_summary(self) -> str:
        """One-line, human-readable format string for the slot list."""
        if self.info is None:
            return self.ext.lstrip(".").upper()
        i = self.info
        parts = [self.ext.lstrip(".").upper()]
        if i.sample_rate:
            parts.append(f"{i.sample_rate / 1000:.1f}kHz".replace(".0kHz", "kHz"))
        if i.channels:
            parts.append("mono" if i.channels == 1
                         else "stereo" if i.channels == 2
                         else f"{i.channels}ch")
        if i.bit_depth:
            parts.append(f"{i.bit_depth}-bit")
        return " ".join(parts)

    def duration_str(self) -> str:
        d = self.duration
        if d <= 0:
            return "—"
        # Show milliseconds (m:ss.mmm).  Users who trim tracks to an exact
        # length rely on the ms to line a replacement back up if the title
        # later moves the slot around.
        total_ms = int(round(d * 1000))
        m, rem = divmod(total_ms, 60000)
        s, ms = divmod(rem, 1000)
        return f"{m}:{s:02d}.{ms:03d}"


def scan_audio_slots(assets_dir: str, roots=None, exts=None,
                     probe: bool = True, keep_dirs=()) -> List[AudioSlot]:
    """Walk *assets_dir* and return AudioSlot for every .wav/.ogg file,
    sorted by relative path.  Hidden dot-folders and our own ``*.stage.*``
    temp files are skipped.

    *roots* optionally restricts the walk to specific subdirectories (still
    reporting paths relative to *assets_dir*).  Plugins whose audio lives in
    a known edit surface use this — CGC points it at the decoded ``<bnk>/``
    dirs, BoF at the ``_EDITABLE ASSETS`` folder — so the list shows only the
    files Write can actually repack, not unrelated derivatives.  ``None``
    scans the whole tree (the default for loose-file plugins).

    *exts* optionally narrows which audio extensions count as slots (default
    both ``.wav`` and ``.ogg``).  BoF passes ``(".wav",)`` because its Write
    can't yet repack edited ``.ogg`` from the editable folder.

    *probe=False* skips the per-file header read, leaving ``info`` ``None``.
    The walk then never opens a file, so a folder whose contents are slow to
    read (cloud-offloaded — e.g. iCloud "Optimize Mac Storage" — or on a
    network / external drive) still lists instantly; the GUI fills the
    format/duration in on a background pass, and :func:`stage_replacement`
    re-detects on demand for any slot staged before its probe lands.
    """
    slots: List[AudioSlot] = []
    if not assets_dir or not os.path.isdir(assets_dir):
        return slots

    allowed = tuple(e.lower() for e in exts) if exts else AUDIO_EXTS
    walk_roots = [r for r in (roots or [assets_dir]) if os.path.isdir(r)]
    keep = slot_dir_filter(assets_dir, keep_dirs)
    seen = set()
    for walk_root in walk_roots:
        for root, dirs, files in os.walk(walk_root):
            # checksums.slot_dir_filter: dot-dirs, the project's own
            # generated / staged folders at the top, another card's
            # extract inside this one, and (PAD-1193) any folder the
            # extract never wrote into: the user's own files kept
            # beside it are not this card's slots.
            dirs[:] = [d for d in dirs if keep(root, d)]
            for fn in files:
                ext = os.path.splitext(fn)[1].lower()
                if ext not in allowed or ".stage." in fn:
                    continue
                abs_path = os.path.join(root, fn)
                if abs_path in seen:
                    continue
                seen.add(abs_path)
                rel = os.path.relpath(abs_path, assets_dir).replace(os.sep, "/")
                try:
                    size = os.path.getsize(abs_path)
                except OSError:
                    size = 0
                slots.append(AudioSlot(
                    rel_path=rel, abs_path=abs_path, ext=ext,
                    info=detect_audio_info(abs_path) if probe else None,
                    size=size))

    slots.sort(key=lambda s: s.rel_path.lower())
    return slots


def stage_replacement(slot: AudioSlot, replacement_path: str,
                      trim_to_length: bool = False, eq=None, level=None):
    """Stage a single replacement over *slot*.

    The replacement is converted into the slot's native container/format
    (transcoding from mp3/flac/etc. via ffmpeg when needed), then written
    atomically over ``slot.abs_path``.

    *eq*, when given, is the sound's EQ settings (PAD-1774,
    :mod:`core.audio_eq`): the replacement goes through its filter chain on
    the way in, whatever its container.

    *level*, when given (PAD-2124), is ``{"stock", "clip", "project",
    "how"}``: the replacement is leveled as a Stern build levels it in its
    encoder (:func:`_level`), for the makers whose sounds are loose files the
    game plays as they are.

    Returns ``(ok, detail)`` — on success *detail* is a short string of the
    conversions applied (may be empty); on failure it's an error message.
    """
    from . import audio_eq
    if not os.path.isfile(replacement_path):
        return False, "replacement file not found"

    # A probe=False scan leaves info unfilled until the background pass gets
    # to it; staging needs it as the format-match target, so detect it now
    # (one file, on demand).
    if slot.info is None:
        slot.info = detect_audio_info(slot.abs_path)

    rep_ext = os.path.splitext(replacement_path)[1].lower()
    tmp = slot.abs_path + ".stage" + slot.ext
    actions: List[str] = []

    chain = audio_eq.filter_chain(eq)

    def _render(af, extra):
        """The replacement in the slot's format at *tmp*, through the filters *af*."""
        why = []

        def _failed(what):
            return f"ffmpeg failed {what}" + (f": {why[0]}" if why else "")
        if af:
            if not find_ffmpeg():
                return "need ffmpeg to " + ("apply the EQ" if chain else "set the loudness")
            if not transcode_to(replacement_path, tmp, slot.info, af=af, why=why):
                return _failed("applying the EQ" if chain else "setting the loudness")
            if chain:
                extra.append("EQ: " + audio_eq.describe(eq))
        elif rep_ext == slot.ext:
            # Same container — copy, then let process_modified_audio align
            # channels / sample-rate / bit-depth (and length if asked).
            shutil.copy2(replacement_path, tmp)
        else:
            # Different container — must transcode into the slot's codec.
            if not find_ffmpeg():
                return (f"need ffmpeg to convert {rep_ext or 'this file'} "
                        f"→ {slot.ext}")
            if not transcode_to(replacement_path, tmp, slot.info, why=why):
                return _failed(f"converting to {slot.ext}")
        if not chain and rep_ext != slot.ext:
            extra.append(f"{rep_ext.lstrip('.')}→{slot.ext.lstrip('.')}")
        if slot.info is not None:
            extra.extend(process_modified_audio(
                tmp, slot.info, keep_original_length=not trim_to_length))
        return ""

    try:
        if level:
            err = _level(slot, replacement_path, tmp, chain, level, _render, actions)
        else:
            err = _render(chain, actions)
        if err:
            if os.path.exists(tmp):
                os.remove(tmp)
            return False, err

        _tidy(tmp, os.path.basename(replacement_path))  # Simon (2026-12-04): no hidden personal data on PAD's copy
        replace_with_retry(tmp, slot.abs_path)
        return True, ", ".join(actions)
    except (OSError, ValueError) as e:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False, str(e)


def _level(slot, rep, tmp, chain, level, render, actions):
    """PAD-2124: stage *rep* at *tmp* leveled by the build's rule (:mod:`.audio_balance`): its
    loudness matched to the stock sound ``level["stock"]``, plus the clip's own and the project's
    offset (``"clip"``, ``"project"``, together held to +/-12 dB), or with ``"how"`` OWN the file's
    own level plus the offsets, or FULL normalized to full scale (:func:`_normalize`). The gain goes into the same ffmpeg pass as the EQ, with the Stern
    build's soft limiter when it pushes peaks past the ceiling. What landed in the slot (its
    format, its channels, its length) is measured, and when it is off what it was leveled to (a
    stereo file folded to a mono slot, a cut, peaks the limiter folded) it is made again from the
    replacement with the gain put right: never more than a few times, and never raised more than
    the limiter's make-up past the first gain. Returns an error message, or ``""``."""
    from . import audio_balance as AB
    if level.get("how") == AB.FULL:
        return _normalize(slot, rep, tmp, chain, level, render, actions)
    stock = AB.measure(level.get("stock")) if level.get("how") == AB.MATCH else None
    got = AB.measure(rep, chain)
    gain, target, makeup = AB.level_to(stock, got, level.get("clip") or 0,
                                      level.get("project") or 0, level.get("how") or AB.MATCH)
    if gain is None:
        return render(chain, actions)
    hi = gain + makeup
    for _round in range(5):
        extra = []
        af = ",".join(f for f in (chain, AB.gain_filter(gain, got.get("peak"))) if f)
        err = render(af, extra)
        if err:
            return err
        landed = AB.measure(tmp)
        peak = landed.get("peak") if landed else None
        if peak is not None and peak > 0.0 and _round < 4:
            # a lossy slot's encoder (Ogg Vorbis, MP3) overshot full scale, which clips
            # on the machine: down by the overshoot, and never back up
            gain -= peak - AB.CEILING_DB
            hi = gain
            continue
        short = (target - landed["lufs"]) if landed and landed.get("lufs") is not None else 0.0
        if abs(short) <= AB.TOLERANCE_LU or (short > 0 and gain >= hi - 1e-6):
            break
        gain = min(gain + short, hi) if short > 0 else gain + short
    actions.extend(extra)
    actions.append("loudness %+.1f dB" % gain if abs(gain) >= 0.05 else "loudness as stock")
    if landed and landed.get("lufs") is not None and level.get("how") == AB.MATCH and stock \
            and stock.get("lufs") is not None:
        actions[-1] += " (%.1f LUFS, stock %.1f)" % (landed["lufs"], stock["lufs"])
    return ""


def _normalize(slot, rep, tmp, chain, level, render, actions):
    """PAD-2486: stage *rep* at *tmp* normalized to full scale: what lands in the slot peaks at the
    ceiling a Stern build normalizes to (0.97 of full scale). A negative offset is a plain cut from
    there; a positive one drives the sound into the soft limiter, as a Stern build does. It is the
    landed file's peak that counts: folding stereo to mono, a resample, a cut that drops the
    loudest part and a lossy encoder all move it, so it is measured and made again until it is
    right. A silent file is staged as it is. Returns an error message, or ``""``."""
    from . import audio_balance as AB
    got = AB.measure(rep, chain)
    fmt = AB.format_filter(got, slot.info.channels, slot.info.sample_rate) if got and slot.info else ""
    pre = ",".join(f for f in (chain, fmt) if f)
    if fmt:
        got = AB.measure(rep, pre)
    if not got or got.get("peak") is None:
        return render(chain, actions)
    total = max(-AB.OFFSET_MAX, min(AB.OFFSET_MAX, (level.get("project") or 0) + (level.get("clip") or 0)))
    want = AB.CEILING_DB + min(total, 0)
    boost = max(total, 0)
    gain = want - got["peak"]

    def _make(*filters):
        """One pass through *filters*: ``(error, the actions, the landed peak or None)``."""
        extra = []
        err = render(",".join(f for f in (pre,) + filters if f), extra)
        return err, extra, None if err else (AB.measure(tmp) or {}).get("peak")

    for _round in range(6):
        err, extra, peak = _make(AB.gain_filter(gain, None))
        if err:
            return err
        if peak is None or abs(want - peak) <= AB.TOLERANCE_LU:
            break
        gain += want - peak
    if boost:
        folded, trim = AB.gain_filter(gain + boost, AB.CEILING_DB - gain), 0.0
        for _round in range(5):
            err, extra, peak = _make(folded, AB.gain_filter(trim, None))
            if err:
                return err
            if peak is None or peak <= AB.CEILING_DB + AB.TOLERANCE_LU:
                break
            trim -= peak - AB.CEILING_DB        # a lossy encoder's overshoot
    actions.extend(extra)
    actions.append("normalized to full scale" + (" %+d dB" % total if total else "")
                   + (" (peak %.1f dBFS)" % peak if peak is not None else ""))
    return ""


def _pristine_slot(slot: AudioSlot, orig: Optional[str]) -> AudioSlot:
    """*slot* as the sound it shipped with, for a conversion to match.  After
    one build the file in the slot is the last replacement, and trimming to
    ITS length trimmed nothing (PAD-215); the ``.orig/`` snapshot is the
    stock sound."""
    if not orig or not os.path.isfile(orig):
        return slot
    try:
        info = detect_audio_info(orig)
    except Exception:                                   # noqa: BLE001
        info = None
    if info is None:
        return slot
    return replace(slot, info=info)


#: Where :func:`stage_replacements` remembers what it last staged into each
#: sound slot (the sounds' half of :class:`core.video_slots.StagedCache`).
AUDIO_CACHE = os.path.join(".write_cache", "audio_staged.json")


def audio_cache(assets_dir):
    """The project's sound staging cache (PAD-599): every Write converted
    every assigned sound again, the same way, and rewrote it, so the build
    after it read each one whole again too.  An entry is the recipe
    (:func:`_audio_recipe`) and the slot's file it left."""
    from .video_slots import StagedCache

    class AudioCache(StagedCache):
        FILE = AUDIO_CACHE

    return AudioCache(assets_dir)


_staging_print = []


def _staging_code():
    """What a sound's staging is a function of in this app's own code: the
    files of this module and of :mod:`.audio`, which converts.  It was the
    app's version, so every update converted every replaced sound again
    though those two files changed twice from v1.200.0 to v1.237.0 (PAD-677).
    The version stands in when they cannot be read."""
    if not _staging_print:
        import hashlib
        try:
            from . import audio
            h = hashlib.sha1()
            from . import audio_eq
            from .code_digest import file_code_digest
            # PAD-1939: their code, never a comment or docstring: this module is
            # the Replace Audio tab's too, reworded in most releases
            for path in (__file__, audio.__file__, audio_eq.__file__):
                h.update(file_code_digest(path))
            _staging_print.append("code-" + h.hexdigest()[:16])
        except (OSError, TypeError, AttributeError):
            from .. import __version__
            _staging_print.append(__version__)
    return _staging_print[0]


def _audio_recipe(slot, rep, orig, trim, eq=None, level=None):
    """Everything that decides what staging *rep* into *slot* makes: the
    source's path, size and modification time, the stock sound it is
    matched to (its ``.orig/`` snapshot), the trim, the EQ, and the code that
    converts (:func:`_staging_code`; a release that changes it converts once
    more, in case it converts differently), and PAD-2124 the loudness it is
    leveled to with the code that levels it."""
    import hashlib
    import json
    try:
        st = os.stat(rep)
        ost = os.stat(orig)
    except (OSError, TypeError):
        return None
    from .source_alias import origin   # PAD-2022: an exported copy is the file it was copied from
    blob = json.dumps([_staging_code(), os.path.normcase(origin(rep)),
                       st.st_size, st.st_mtime_ns, ost.st_size,
                       ost.st_mtime_ns, slot.ext, bool(trim)]
                      + ([sorted(eq.items())] if eq else [])
                      + ([_level_code(), level.get("how"), level.get("clip") or 0,
                          level.get("project") or 0] if level else []))
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def _level_code():
    """What leveling (PAD-2124) is a function of in this app's code: :mod:`.audio_balance`'s.
    Only a leveled sound's recipe holds it, so a maker that does not level at staging (Stern's
    encoder does it) is not converted again when that module changes."""
    if not _level_print:
        try:
            from . import audio_balance
            from .code_digest import file_code_digest
            import hashlib
            _level_print.append(hashlib.sha1(file_code_digest(audio_balance.__file__)).hexdigest()[:16])
        except (OSError, TypeError, AttributeError):
            from .. import __version__
            _level_print.append(__version__)
    return _level_print[0]


_level_print = []


def audio_workers(sounds: int) -> int:
    """How many sounds :func:`stage_replacements` converts at once: half the
    computer's cores, at most eight.  ``PAD_STAGE_WORKERS`` overrides it."""
    try:
        n = int(os.environ.get("PAD_STAGE_WORKERS", "") or 0)
    except ValueError:
        n = 0
    if n <= 0:
        n = min(8, max(1, (os.cpu_count() or 1) // 2))
    return max(1, min(n, sounds))


def stage_replacements(slots_by_rel: Dict[str, AudioSlot],
                       assignments: Dict[str, str],
                       trim_to_length: bool = False,
                       log_cb=None, progress_cb=None, assets_dir=None,
                       keep_full_rels=None, eq_by_rel=None,
                       level_by_rel=None, level_rule=None):
    """Stage every assignment in *assignments* (rel_path -> replacement path).

    *slots_by_rel* maps the same rel_path keys to their AudioSlot.  Returns
    ``(staged, failures)`` where *failures* is a list of ``(rel_path, error)``.
    Optional *log_cb(text, level)* and *progress_cb(current, total, desc)*
    drive the GUI log + progress bar.

    *keep_full_rels*, when given, is a set of rel_paths exempted from
    *trim_to_length* — those slots are always staged at their replacement's full
    length (the per-slot "keep full length" override; see the JJP plugin).

    *eq_by_rel*, when given, maps rel_paths to their EQ settings (PAD-1774;
    the project file's ``"audio_eq"``).

    *level_rule*, when given (PAD-2124), is ``{"how", "project"}``: every
    replacement is leveled at staging (:func:`stage_replacement` *level*),
    matched to its stock sound (its ``.orig/`` snapshot) with the clip's own
    offset from *level_by_rel* (rel_path -> dB, the project file's
    ``"audio_levels"``). For the makers whose game plays its loose sound files
    as they are; a Stern build levels in its own encoder and passes neither.

    *assets_dir*, when given, enables the pristine-original snapshot: the first
    time each slot is overwritten its baseline-matching bytes are backed up under
    ``.orig/`` so the edit can be reverted later without a full re-extract (see
    :mod:`core.staged_originals`).
    """
    from .checksums import read_baseline_any
    from . import staged_originals

    items = [(rel, rep) for rel, rep in assignments.items()
             if rep and rel in slots_by_rel]
    total = len(items)
    staged = 0
    failures: List = []
    keep_full = frozenset(keep_full_rels or ())
    from . import audio_eq
    eqs = {rel: audio_eq.compact(v) for rel, v in (eq_by_rel or {}).items()}
    eqs = {rel: v for rel, v in eqs.items() if v}
    baseline = read_baseline_any(assets_dir) if assets_dir else {}
    cache = audio_cache(assets_dir)
    kept = 0
    import threading
    lock = threading.Lock()         # the cache is shared by the workers

    def _one(rel, rep):
        """Stage one sound: ``(ok, kept, detail, lines)``, *lines* its log
        lines (said in order once it is done)."""
        slot = slots_by_rel[rel]
        lines = [(f"Staging {rel}  ←  {os.path.basename(rep)}", "info")]
        if assets_dir:
            staged_originals.snapshot(assets_dir, rel, baseline.get(rel))
        slot_trim = trim_to_length and rel not in keep_full
        orig = (staged_originals.snapshot_path(assets_dir, rel)
                if assets_dir else None)
        eq = eqs.get(rel)
        level = None
        if level_rule:
            level = {"how": level_rule.get("how"), "project": level_rule.get("project") or 0,
                     "clip": int((level_by_rel or {}).get(rel) or 0),
                     "stock": orig if orig and os.path.isfile(orig) else slot.abs_path}
        recipe = (_audio_recipe(slot, rep, orig, slot_trim, eq, level)
                  if orig else None)
        with lock:
            fresh = cache.fresh(slot, recipe)
        if fresh:
            lines.append((f"  ✓ {rel}  (already converted from this file — "
                          f"kept)", "success"))
            return True, True, "", lines
        ok, detail = stage_replacement(_pristine_slot(slot, orig), rep,
                                       trim_to_length=slot_trim, eq=eq, level=level)
        with lock:
            if ok:
                cache.record(slot, recipe)
            else:
                cache.forget(rel)
        if ok:
            lines.append((f"  ✓ {rel}" + (f"  ({detail})" if detail else ""),
                          "success"))
        else:
            lines.append((f"  ✗ {rel}: {detail}", "error"))
        return ok, False, detail, lines

    # Each conversion is mostly one single-threaded ffmpeg, so several run
    # at once (PAD-599); the results come back in order.
    workers = audio_workers(total)
    if workers <= 1 or total <= 1:
        results = map(lambda it: _one(*it), items)
        pool = None
    else:
        from concurrent.futures import ThreadPoolExecutor
        pool = ThreadPoolExecutor(max_workers=workers,
                                  thread_name_prefix="pad-stage-audio")
        results = pool.map(lambda it: _one(*it), items)
    try:
        for i, ((rel, _rep), (ok, was_kept, detail, lines)) in enumerate(
                zip(items, results)):
            if progress_cb:
                progress_cb(i, total, rel)
            if log_cb:
                for text, level in lines:
                    log_cb(text, level)
            if ok:
                staged += 1
                kept += 1 if was_kept else 0
            else:
                failures.append((rel, detail))
    finally:
        if pool is not None:
            pool.shutdown(wait=True)
        cache.save()

    if kept and log_cb:
        log_cb("%d sound(s) were already converted from the same file with "
               "the same settings and were kept as they are." % kept, "info")
    if progress_cb:
        progress_cb(total, total, "")
    return staged, failures
