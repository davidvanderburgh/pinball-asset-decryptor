"""Video-slot scanning + replacement staging for the 'Replace Video' GUI tab.

A *slot* is a video file (.mp4 / .mov / .webm / .ogv / …) that already exists
in an extracted assets folder.  The GUI lists every slot with its original
name, length, resolution + format, lets the user assign a replacement clip of
*any* video format, and then this module *stages* those assignments: each
replacement is format-matched to the slot it replaces (container / codec,
resolution, frame rate, alpha, optionally duration) and written over the
original file in the assets folder.

Because the staged file lands at the original's exact path + name, the
existing per-manufacturer Write pipeline picks it up as a changed asset and
repacks it — no manual copy-paste-and-rename by the user.  This module is
manufacturer-agnostic; it relies on the plugin laying its video down as loose
files the Write step repacks (JJP loose containers, Dutch Pinball AAIW
.mp4/.mov, Spooky's loose .webm, BoF standalone .ogv in the PCK tree).  Plugins
whose video can't round-trip don't enable the ``replace_video`` capability,
so their dead-end files never surface here.

This mirrors :mod:`core.audio_slots`.  A replacement that already matches the
slot's container / codec / resolution / frame rate / alpha / pixel format /
profile is copied through verbatim (no conversion); one that matches in
everything but the container it's wrapped in is repackaged (a stream copy —
still no quality lost); anything else is a re-encode.  The last two need
ffmpeg.
"""

import copy
import os
import shutil
from dataclasses import dataclass, replace
from typing import Dict, List, Optional

from . import build_encoder
from .audio_slots import replace_with_retry
from .hidden_data import tidy as _tidy
from .checksums import slot_dir_filter
from .video import (MKV_KIND, VIDEO_EXTS, WEBM_KIND, VideoInfo, backend_for,
                    container_kind, detect_video_info, encode_replacement,
                    find_ffmpeg, isobmff_brand, keyint_conflict, named_kind,
                    profile_rank, remux_video_to,
                    same_pix_fmt, short_keyint, transcode_video_to)


@dataclass
class VideoSlot:
    """One replaceable video file found in an extracted assets folder."""
    rel_path: str                  # forward-slash path relative to assets_dir
    abs_path: str
    ext: str                       # ".mp4" / ".mov" / ".webm" / ".ogv" / …
    info: Optional[VideoInfo]      # None if not yet probed / ffprobe failed
    size: int
    probed: bool = False           # True once ffprobe has been attempted
    stock_path: str = ""           # the clip it shipped with, when kept apart

    @property
    def folder(self) -> str:
        """Parent folder of the slot (\"\" for files at the assets root)."""
        return os.path.dirname(self.rel_path)

    @property
    def duration(self) -> float:
        """Length in seconds (0.0 when ffprobe couldn't read it)."""
        return self.info.duration if self.info else 0.0

    def resolution_str(self) -> str:
        if self.info and self.info.width and self.info.height:
            return f"{self.info.width}×{self.info.height}"
        return "—"

    def format_summary(self) -> str:
        """One-line, human-readable format string for the slot list."""
        base = self.ext.lstrip(".").upper()
        if self.info is None:
            return base
        parts = [base]
        # Skip the codec when it just restates the container (e.g. CDMD/cdmd).
        if self.info.vcodec and self.info.vcodec.lower() != base.lower():
            parts.append(self.info.vcodec)
        if self.info.fps:
            parts.append(f"{self.info.fps:.0f}fps")
        if self.info.has_alpha:
            parts.append("alpha")
        return " ".join(parts)

    def duration_str(self) -> str:
        d = self.duration
        if d <= 0:
            return "—"
        if d < 1:
            # Sub-second clips are ordinary on a Spike 2 card -- a sixth of
            # Batman's 6331 slots are, right down to one-frame stills -- and
            # m:ss rendered every one of them "0:00", which reads as an empty
            # slot or a failed probe rather than a short clip (a field
            # report).  Show the milliseconds instead, the same m:ss.mmm the
            # audio tab's Length column uses.
            return "0:00.%03d" % int(d * 1000)
        # Floor, don't round: the preview player's readout floors, and the
        # two disagreeing on the same clip (25.5 s showing 0:26 in the list
        # but 0:25 in the player) read as a bug (feedback batch 14).
        m, s = divmod(int(d), 60)
        return f"{m}:{s:02d}"


def scan_video_slots(assets_dir: str, roots=None, exts=None,
                     probe: bool = True, keep_dirs=()) -> List[VideoSlot]:
    """Walk *assets_dir* and return a VideoSlot for every video file, sorted
    by relative path.  Hidden dot-folders and our own ``*.stage.*`` temp files
    are skipped.

    *roots* optionally restricts the walk to specific subdirectories (still
    reporting paths relative to *assets_dir*) — used by plugins whose editable
    video lives in a known surface.  ``None`` scans the whole tree.

    *exts* optionally narrows which video extensions count as slots (default
    :data:`core.video.VIDEO_EXTS`).  BoF passes ``(".ogv",)`` because Ogg
    Theora is the one video form it ships.

    *probe* controls whether ffprobe metadata (duration / resolution / codec)
    is read during the walk.  Probing spawns one ffprobe process per file,
    which is far too slow for a folder of hundreds of clips, so the GUI passes
    ``probe=False`` to list slots instantly and fills metadata in afterwards on
    a background thread (each unprobed slot has ``probed=False`` until then).
    Custom-backend files
    (``.cdmd``) are *always* probed — their info is pure-Python (a 16-byte
    header read) and also tells us whether the file is a real clip vs. a font
    glyph / single-frame still that should be dropped.
    """
    slots: List[VideoSlot] = []
    if not assets_dir or not os.path.isdir(assets_dir):
        return slots

    allowed = tuple(e.lower() for e in exts) if exts else VIDEO_EXTS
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
                is_backend = backend_for(abs_path) is not None
                if is_backend:
                    # Cheap pure-Python info; also filters non-video .cdmd
                    # (font glyphs, single-frame stills) — drop those.
                    info = detect_video_info(abs_path)
                    if info is None:
                        continue
                elif probe:
                    info = detect_video_info(abs_path)
                else:
                    info = None
                rel = os.path.relpath(abs_path, assets_dir).replace(os.sep, "/")
                try:
                    size = os.path.getsize(abs_path)
                except OSError:
                    size = 0
                slots.append(VideoSlot(
                    rel_path=rel, abs_path=abs_path, ext=ext,
                    info=info, size=size, probed=is_backend or probe))

    slots.sort(key=lambda s: s.rel_path.lower())
    return slots


def _clip_bitrate(path: str) -> Optional[float]:
    """Bits per second of the clip at *path* (trailing padding discounted), or
    ``None`` when it isn't an MP4/QuickTime clip that can be measured.  Read
    from the ``moov`` box alone, so it costs no ffprobe."""
    if not path or not os.path.isfile(path):
        return None
    from .video_quality import quality_of_file
    q = quality_of_file(path)
    if q.error or q.bitrate <= 0:
        return None
    return q.bitrate


def _slot_keyint(path: Optional[str]) -> int:
    """The short key-frame spacing the clip at *path* holds a replacement
    to (:func:`core.video.short_keyint`), else 0.  A moov read, no
    ffprobe, so the staging cache can afford it for every clip."""
    if not path or not os.path.isfile(path):
        return 0
    from .video_quality import keyframe_interval
    return short_keyint(VideoInfo(path, keyint=keyframe_interval(path)))


def _remove(path: str) -> None:
    """Delete *path* if it's there, ignoring an OS that says otherwise."""
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _stream_mismatch(slot: VideoSlot, ri: Optional[VideoInfo],
                     match_length: bool = False,
                     fps_tol: float = 0.05) -> Optional[str]:
    """The ONE property that stops the probed replacement *ri* from being the
    same VIDEO as the slot's own clip — codec, resolution, frame rate, alpha,
    pixel format and (H.264) profile, ignoring the container it is wrapped in.
    ``None`` when it is a match.

    The string is written to be read in the log by whoever assigned the clip:
    "it's 640x480 and this slot's clip is 720x540".  Without it a re-encode is
    invisible — a tester watching 228 clips go through one asked outright why
    the app was converting files it had itself just extracted, and the log had
    no answer beyond the resolution it converted them TO.

    Deliberately strict: any unknown/ambiguous field counts as a mismatch so we
    fall back to a (lossy but correct) re-encode rather than staging a file that
    might not drop cleanly into the slot.  Pixel format and profile are part of
    the test because the machine's decoder is an embedded VPU, not a desktop
    player: hand it 10-bit, 4:2:2, or a profile above the one the slot's clip
    proves it accepts, and the demuxer still finds the sound (which plays)
    while the picture stays **black**.  A profile BELOW the slot's is fine —
    the ceiling is what matters.  Key frames further apart than a short-GOP
    slot's are a ceiling the same way (:func:`core.video.keyint_conflict`).
    """
    si = slot.info
    if si is None or not si.width or not si.height:
        # Can't prove a match → re-encode.
        return "the app couldn't read this slot's own video settings"
    if ri is None:
        return "the app couldn't read your file's video settings"
    if (ri.width, ri.height) != (si.width, si.height):
        return ("it's %dx%d and it goes on at %dx%d"
                % (ri.width, ri.height, si.width, si.height))
    if (ri.vcodec or "").lower() != (si.vcodec or "").lower():
        return ("it's %s and this slot's clip is %s"
                % ((ri.vcodec or "an unknown codec").upper(),
                   (si.vcodec or "an unknown codec").upper()))
    if si.fps > 0 and abs(ri.fps - si.fps) > fps_tol:
        return ("it runs at %.4g fps and this slot's clip is %.4g fps"
                % (ri.fps, si.fps))
    if bool(ri.has_alpha) != bool(si.has_alpha):
        return ("it has transparency and this slot's clip has none"
                if ri.has_alpha else
                "it has no transparency and this slot's clip has it")
    if not same_pix_fmt(ri.pix_fmt, si.pix_fmt):
        return ("it's %s and this slot's clip is %s"
                % (ri.pix_fmt or "an unknown pixel format",
                   si.pix_fmt or "an unknown pixel format"))
    rank, slot_rank = profile_rank(ri), profile_rank(si)
    if rank is not None and slot_rank is not None and rank > slot_rank:
        return ("it's H.264 %s profile and this slot's clip is %s"
                % (ri.profile, si.profile))
    # Key-frame spacing, where the slot needs a short one (song videos): a
    # stream copy keeps the spacing, so this blocks a remux as well.
    why = keyint_conflict(ri, si)
    if why:
        return why
    if match_length and si.duration > 0 and abs(ri.duration - si.duration) > 0.05:
        return ("it runs %.3g s and this slot's clip is %.3g s (lengths are "
                "being matched)" % (ri.duration, si.duration))
    return None


def _stream_matches(slot: VideoSlot, ri: Optional[VideoInfo],
                    match_length: bool = False, fps_tol: float = 0.05) -> bool:
    """Whether the probed replacement *ri* is the same VIDEO as the slot's own
    clip — see :func:`_stream_mismatch`, which is this test plus the reason."""
    if _stream_mismatch(slot, ri, match_length=match_length,
                        fps_tol=fps_tol) is not None:
        return False
    return True


def _same_container(a: str, b: str) -> bool:
    """Whether two files are wrapped in the same kind of container.

    The extension isn't the answer: ``.mov`` and ``.mp4`` are both ISO-BMFF and
    a ``.mov`` some encoder wrote with an MP4 brand is a different wrapper than
    the QuickTime one the card uses.  Files that aren't ISO-BMFF at all (.webm,
    .ogv) have no brand to read, so their extension is all there is.
    """
    ba, bb = isobmff_brand(a), isobmff_brand(b)
    if ba is None and bb is None:
        return True
    if ba is None or bb is None:
        return False
    return (ba == b"qt  ") == (bb == b"qt  ")


def container_conflict(slot: VideoSlot, path: str) -> Optional[str]:
    """Why the KIND of file *path* is can't go into *slot* untouched, or
    ``None``.  Read off the file's first bytes, not its name: an .mp4 suits a
    .mov slot (one family of container), and an MKV somebody named .mov does
    not.  A file whose bytes say nothing is taken at its name.  No ffmpeg."""
    name = os.path.basename(path)
    ext = os.path.splitext(path)[1].lower()
    want, got = named_kind("x" + slot.ext), container_kind(path)
    if got is None:
        if ext == slot.ext:
            return None
        return ("this slot takes %s, and the app can't tell what kind of "
                "video %s is" % (_slot_takes(slot, want), name))
    if got == want or got == container_kind(
            slot.stock_path or slot.abs_path):
        return None
    if ext == slot.ext and (want is None or {got, want} == {WEBM_KIND,
                                                            MKV_KIND}):
        return None         # WebM is Matroska with a shorter list of codecs
    return ("this slot takes %s, and %s is really %s"
            % (_slot_takes(slot, want), name, _a_file(got)))


def _a_file(kind: str) -> str:
    an = kind[0] in "AO" or kind.startswith("MP")       # an Ogg, an MPEG
    return "%s %s file" % ("an" if an else "a", kind)


def _slot_takes(slot: VideoSlot, kind: Optional[str]) -> str:
    return _a_file(kind) if kind else "a %s file" % slot.ext


def asis_conflict(slot: VideoSlot, path: str) -> Optional[str]:
    """Why "use my files as-is" can't put *path* into *slot*, or ``None``.

    The kind of file decides (:func:`container_conflict`).  One named like
    the slot is then the user's word that it plays, as ever.  One with
    another name must also hold the slot's kind of video: a ProRes .mp4 is
    no H.264 .mov, whatever the two containers share."""
    if backend_for(slot.abs_path) is not None:
        return "%s is a custom format that always has to be converted" % slot.ext
    why = container_conflict(slot, path)
    if why or os.path.splitext(path)[1].lower() == slot.ext:
        return why
    name = os.path.basename(path)
    info = detect_video_info(path)
    if info is None:
        # without ffmpeg nothing can be asked, and the container suits
        return ("the app can't find any video in %s" % name
                if find_ffmpeg() else None)
    si = slot.info or detect_video_info(slot.stock_path or slot.abs_path)
    want = ((si.vcodec if si else "") or "").lower()
    got = (info.vcodec or "").lower()
    if want and got != want:
        return ("this slot's clip is %s video, and %s is %s"
                % (want.upper(), name, got.upper() or "an unknown codec"))
    return None


def asis_conflicts(pairs) -> List[Optional[str]]:
    """:func:`asis_conflict` for each ``(slot, path)``, side by side: each may
    ask ffprobe about two files."""
    from concurrent.futures import ThreadPoolExecutor
    pairs = list(pairs)
    if not pairs:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(pairs))) as pool:
        return list(pool.map(lambda p: asis_conflict(*p), pairs))


def _already_matches(slot: VideoSlot, replacement_path: str, rep_ext: str,
                     match_length: bool = False, fps_tol: float = 0.05) -> bool:
    """True when *replacement_path* is already in the slot's exact container,
    codec, resolution, frame rate, alpha, pixel format and profile (and, when
    *match_length*, also its duration) — so it can be copied through verbatim
    rather than re-encoded.  See :func:`_stream_matches` for the video half."""
    if rep_ext != slot.ext:
        return False
    if not _stream_matches(slot, detect_video_info(replacement_path),
                           match_length=match_length, fps_tol=fps_tol):
        return False
    return _same_container(replacement_path, slot.abs_path)


def _remuxable(slot: VideoSlot, replacement_path: str,
               match_length: bool = False, fps_tol: float = 0.05) -> bool:
    """True when *replacement_path* is the slot's clip in the wrong wrapper —
    identical video stream, different container — so repackaging it is enough
    and a re-encode would only cost a generation of quality.

    Only reached once :func:`_already_matches` has said no, so a True here
    means the container (extension or ISO-BMFF brand) is the *only* difference.
    """
    return _remux_verdict(slot, replacement_path, match_length=match_length,
                          fps_tol=fps_tol)[0]


def _remux_verdict(slot: VideoSlot, replacement_path: str,
                   match_length: bool = False, fps_tol: float = 0.05):
    """:func:`_remuxable`, plus the reason when it says no — ``(ok, why)``,
    *why* being None when *ok*.  Staging logs it so a re-encode never happens
    for a reason the user can't see."""
    if backend_for(slot.abs_path) is not None:
        # .cdmd and friends must be encoded.
        return False, "%s is a format that has to be re-encoded" % slot.ext
    why = _stream_mismatch(slot, detect_video_info(replacement_path),
                           match_length=match_length, fps_tol=fps_tol)
    return (why is None), why


def _sharpened(want, slot, path, trim, stretch, cancel_cb):
    if want is None:
        return path
    return want.clip(path, slot.info, trim=trim, stretch=stretch,
                     cancel=cancel_cb)


def stage_replacement(slot: VideoSlot, replacement_path: str,
                      trim_to_length: bool = False, no_conversion: bool = False,
                      cancel_cb=None, byte_budget: Optional[int] = None,
                      match_bitrate: Optional[float] = None,
                      best_quality: bool = False, colour=None,
                      loop: bool = False, stretch: bool = False,
                      out: Optional[str] = None, sharpen=None):
    """Stage a single replacement over *slot*.

    With *no_conversion* set, the replacement is copied through verbatim and
    must already be the slot's kind of file (no re-encode at all — the user
    vouches it's playable).  Its content decides that, not its name (see
    :func:`asis_conflict`); another kind is rejected, and a custom backend
    format (``.cdmd``) can't be copied as-is so it's rejected too.

    Otherwise: when the replacement is *already* in the slot's exact container /
    codec / resolution / frame rate / alpha (see :func:`_already_matches`) it's
    copied through verbatim — no re-encode, no generation loss.  When only the
    container differs (see :func:`_remuxable`) it's repackaged with a stream
    copy, which is lossless too.  Failing both it's
    re-encoded into the slot's container / codec, scaled to the slot's
    resolution (preserving alpha for formats that carry it), and written
    atomically over ``slot.abs_path``.  Slots in a custom-backend format
    (``.cdmd``) are routed to that backend's encoder instead.  When ffmpeg is
    unavailable a replacement of the slot's kind is copied as-is (best effort, no
    conversion); any other case fails with a clear message.

    *byte_budget*, when given, is the size the re-encode should land under
    because the slot's byte length is pinned.  Only the re-encode branch can
    honour it; a copy-through or a remux is lossless and is left alone, and
    the build's own fit still backstops all three.

    *match_bitrate*, when given, is the bitrate of the clip the slot shipped
    with, and a re-encode with no budget is held to it (see
    :func:`core.video.transcode_video_to`).  Copies and remuxes ignore it.

    *best_quality* makes a re-encode with no budget a constant-quality one
    instead (the Video tab's "Best quality"), held up to *match_bitrate* when
    the picture is simple enough to come in under it.

    *loop*, with *trim_to_length*, fills a slot longer than the replacement
    by playing the replacement over and over (PAD-1226) rather than holding
    its last frame.  *stretch* instead slows a shorter replacement down (or
    speeds a longer one up) to the slot's length (PAD-1232).  Only a
    re-encode can do either; a custom-backend format pads as before.

    *out*, when given, is the file the conversion goes to instead of the
    slot's own, which is then only read (:mod:`core.convert_ahead`).

    *sharpen*, a :class:`core.sharpen.Want`, has a clip smaller than the slot
    made bigger by the AI sharpening before a re-encode (PAD-2290).

    Returns ``(ok, detail)`` — on success *detail* summarises the conversions
    applied (may be empty, or note a copy-through); on failure it's an error
    message.
    """
    if not os.path.isfile(replacement_path):
        return False, "replacement file not found"

    rep_ext = os.path.splitext(replacement_path)[1].lower()
    out = out or slot.abs_path
    tmp = out + ".stage" + slot.ext
    has_backend = backend_for(slot.abs_path) is not None
    # *colour*, the project's colour profile (PAD-305), changes every frame,
    # so a clip that would otherwise be copied through or repackaged is
    # re-encoded instead.  A clip the user forced "as-is" stays as-is, and a
    # custom-backend format is not ffmpeg's to filter.
    if not find_ffmpeg():
        colour = None

    try:
        if no_conversion:
            # User forced 'use my file as-is'.  Only a verbatim copy is allowed,
            # so the kind of file must match and custom formats (which *require* an
            # encode) are refused with a clear reason.
            if has_backend:
                return False, (
                    f"'no conversion' can't be used for {slot.ext} (a custom "
                    f"format that must be re-encoded) — uncheck it for this clip")
            why = asis_conflict(slot, replacement_path)
            if why:
                return False, (
                    f"'no conversion' can't be used: {why} — uncheck it for "
                    f"this clip to have it converted")
            shutil.copy2(replacement_path, tmp)
            detail = "copied as-is (no conversion)"
        elif has_backend:
            ok, detail = encode_replacement(
                _sharpened(sharpen, slot, replacement_path, trim_to_length,
                           stretch, cancel_cb),
                tmp, slot.info, slot.abs_path, match_length=trim_to_length)
            if not ok:
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                return False, detail
        elif colour is None and _already_matches(
                slot, replacement_path, rep_ext, match_length=trim_to_length):
            # No conversion needed — the clip already matches the slot's
            # container/codec/resolution/fps/alpha, so copy it through verbatim
            # (no quality loss, and far faster than a re-encode).  Tried before
            # the re-encode branch; the probe it relies on needs ffprobe, so
            # without ffmpeg this is False and the same-ext copy below applies.
            shutil.copy2(replacement_path, tmp)
            detail = "copied through (already matches — no re-encode)"
        elif find_ffmpeg():
            # The clip may be the slot's own video in the wrong wrapper (a tester's
            # .mp4 for a QuickTime slot).  Repackaging keeps every coded frame
            # bit-for-bit; only a real mismatch is worth a re-encode.
            repacked = False
            if colour is not None:
                can_remux, why = False, None
            else:
                can_remux, why = _remux_verdict(slot, replacement_path,
                                                match_length=trim_to_length)
            if can_remux:
                ok, detail = remux_video_to(replacement_path, tmp, slot.info,
                                            cancel_cb=cancel_cb)
                repacked = ok
                if not ok:
                    _remove(tmp)
                    if detail == "cancelled":
                        return False, detail
                    # Anything else (an ffmpeg that won't take the stream) is
                    # not fatal — fall through to the re-encode.
                    why = "ffmpeg wouldn't repackage it as-is"
            if not repacked:
                source = _sharpened(sharpen, slot, replacement_path,
                                    trim_to_length, stretch, cancel_cb)
                if cancel_cb is not None and cancel_cb():
                    return False, "cancelled"
                ok, detail = transcode_video_to(
                    source, tmp, slot.info,
                    match_length=trim_to_length, cancel_cb=cancel_cb,
                    max_bytes=byte_budget,
                    match_bitrate=match_bitrate,
                    best_quality=best_quality, colour=colour,
                    **({"loop": True} if loop else {}),
                    **({"stretch": True} if stretch else {}))
                if not ok:
                    _remove(tmp)
                    return False, detail
                if sharpen is not None and sharpen.note:
                    detail = ", ".join(d for d in (sharpen.note, detail) if d)
                # Say WHY the clip had to be re-encoded rather than copied or
                # repackaged.  Every other outcome names itself in *detail*;
                # this one used to report only what it converted the clip TO.
                if why:
                    detail = ("re-encoded because %s%s"
                              % (why, "; " + detail if detail else ""))
        elif asis_conflict(slot, replacement_path) is None:
            # No ffmpeg, but the user supplied the same kind of file — copy it
            # through unchanged (it won't be resolution/codec-matched).
            shutil.copy2(replacement_path, tmp)
            detail = "copied (no ffmpeg — not re-encoded)"
        else:
            return False, (
                f"need ffmpeg to convert {rep_ext or 'this file'} "
                f"→ {slot.ext}")

        _tidy(tmp, os.path.basename(replacement_path))  # Simon (2026-12-04): no hidden personal data on PAD's copy
        replace_with_retry(tmp, out)
        return True, detail
    except (OSError, ValueError) as e:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False, str(e)


#: Where :func:`stage_replacements` remembers what it last staged into each
#: slot (see :class:`StagedCache`).
STAGED_CACHE = os.path.join(".write_cache", "video_staged.json")

#: Part of every staging recipe: bump it whenever what a conversion produces
#: changes (encoder flags, rate control, scaling), so a project's cached
#: conversions from an older version are made again rather than kept.
CONVERSION_REV = 2


class StagedCache:
    """What each slot of a project folder was last staged from, so a Write
    that changes nothing about a clip does not convert it again.

    Every Write, mod-pack export and Emulate apply used to re-encode every
    assigned clip from scratch -- tolerable while a conversion was held to
    the stock clip's bitrate, not once "Best quality" makes each one a
    constant-quality encode and a retheme has 500 of them.  An entry is the
    recipe (the source file's path, size and modification time, the slot's
    shape and every option that reaches the encoder) and the file it made
    (size and modification time of the slot's file afterwards).  Both have
    to still hold for the slot to be left alone: a new source, a changed
    option, a revert that put the stock clip back, or anything else that
    touched the file, and it is staged again.
    """

    VERSION = 1
    #: the cache's file in the project folder (the pictures keep their own:
    #: :class:`core.image_slots.PictureCache`)
    FILE = STAGED_CACHE

    def __init__(self, assets_dir: Optional[str]):
        self.path = (os.path.join(assets_dir, self.FILE)
                     if assets_dir else None)
        self.entries: Dict[str, dict] = {}
        if self.path:
            try:
                import json
                with open(self.path, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and data.get("v") == self.VERSION:
                    self.entries = dict(data.get("slots") or {})
            except (OSError, ValueError):
                pass

    @staticmethod
    def recipe(slot: VideoSlot, rep: str, orig: Optional[str] = None,
               **options) -> Optional[str]:
        """The hash of everything that decides what staging *rep* into
        *slot* produces.  The slot is identified by its pristine snapshot
        *orig* when there is one: the clip in the slot is the last
        conversion by then, and a probe of it can differ in some detail
        (a level, a profile) from the stock clip every conversion targets."""
        import hashlib
        import json
        try:
            st = os.stat(rep)
        except OSError:
            return None
        shape = None
        if orig:
            try:
                ost = os.stat(orig)
                shape = ["orig", ost.st_size, ost.st_mtime_ns]
            except OSError:
                shape = None
        if shape is None and slot.info:
            info = slot.info
            shape = [info.vcodec, info.width, info.height,
                     round(info.fps, 3), info.profile, info.level,
                     info.has_audio, info.has_alpha, info.pix_fmt]
        from .source_alias import origin   # PAD-2022: an exported copy is the file it was copied from
        blob = json.dumps([CONVERSION_REV, os.path.normcase(origin(rep)),
                           st.st_size, st.st_mtime_ns, slot.ext, shape,
                           sorted(options.items())], default=str)
        return hashlib.sha1(blob.encode("utf-8")).hexdigest()

    def fresh(self, slot: VideoSlot, recipe: Optional[str]) -> bool:
        e = self.entries.get(slot.rel_path)
        if not recipe or not isinstance(e, dict) or e.get("recipe") != recipe:
            return False
        if not build_encoder.usable_entry(e):
            return False
        try:
            st = os.stat(slot.abs_path)
        except OSError:
            return False
        return (st.st_size == e.get("size")
                and st.st_mtime_ns == e.get("mtime_ns"))

    def record(self, slot: VideoSlot, recipe: Optional[str]) -> None:
        if not recipe:
            self.entries.pop(slot.rel_path, None)
            return
        try:
            st = os.stat(slot.abs_path)
        except OSError:
            return
        enc = build_encoder.made_by_file(slot.abs_path)
        self.entries[slot.rel_path] = {"recipe": recipe, "size": st.st_size,
                                       "mtime_ns": st.st_mtime_ns,
                                       **({"enc": enc} if enc else {})}

    def forget(self, rel: str) -> None:
        self.entries.pop(rel, None)

    def save(self) -> None:
        if not self.path:
            return
        import json
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"v": self.VERSION, "slots": self.entries}, f,
                          indent=0, sort_keys=True)
            os.replace(tmp, self.path)
        except OSError:
            pass


def staging_workers(clips: int) -> int:
    """How many clips :func:`stage_replacements` converts at once: half the
    computer's cores, at most six, never more than there are clips.  Each
    ffmpeg spreads over several cores itself, but on a retheme's 298 short
    clips (16 cores) two at once took 122 s, four 103 s and eight 91 s
    against 215-280 s one at a time.  ``PAD_STAGE_WORKERS`` overrides it
    (1 = one at a time, as before PAD-599)."""
    try:
        n = int(os.environ.get("PAD_STAGE_WORKERS", "") or 0)
    except ValueError:
        n = 0
    if n <= 0:
        n = min(6, max(1, (os.cpu_count() or 1) // 2))
    return max(1, min(n, clips))


#: Per-clip length choices (see :func:`stage_replacements`); a number of
#: seconds is the third.
LENGTH_STOCK = "stock"
LENGTH_FULL = "full"
#: the stock clip's length, a shorter replacement played over and over to
#: fill it instead of holding its last frame (PAD-1226)
LENGTH_LOOP = "loop"
#: the stock clip's length, the replacement slowed down or sped up to run
#: exactly that long instead of holding its last frame or being cut (PAD-1232)
LENGTH_STRETCH = "stretch"
#: the choices that run the stock clip's length
LENGTH_TO_STOCK = (LENGTH_STOCK, LENGTH_LOOP, LENGTH_STRETCH)


def fill_kwargs(choice) -> dict:
    """How a length choice fills the stock clip's length, as the keyword
    :func:`stage_replacement` (and the staging recipe) takes: ``{"loop":
    True}``, ``{"stretch": True}`` or nothing, so a recipe without either is
    exactly what it was."""
    if choice == LENGTH_LOOP:
        return {"loop": True}
    if choice == LENGTH_STRETCH:
        return {"stretch": True}
    return {}


def length_seconds(choice) -> float:
    """The seconds a per-clip length choice asks for, 0.0 when it isn't a
    typed length (stock, full, nothing, or garbage out of a sidecar)."""
    if isinstance(choice, bool) or not isinstance(choice, (int, float)):
        return 0.0
    return float(choice) if choice > 0 else 0.0


def _with_length(slot: VideoSlot, seconds: float) -> VideoSlot:
    """*slot* as a clip of *seconds*, so a Trim / pad conversion cuts or
    pads the replacement to that length instead of the stock clip's."""
    info = slot.info if slot.info is not None else (
        detect_video_info(slot.abs_path))
    if info is None:
        return slot
    info = copy.copy(info)
    info.duration = float(seconds)
    return replace(slot, info=info, probed=True)


def _with_size(slot: VideoSlot, size) -> VideoSlot:
    """*slot* as a clip of *size* ``(w, h)``, so a conversion scales the
    replacement to that instead of the stock clip's size: a bigger clip goes
    on at the most the game shows its slot (Simon, 2026-11-21, "Same as
    pictures"; plugins/stern/video_sizes.py)."""
    info = slot.info if slot.info is not None else (
        detect_video_info(slot.abs_path))
    if info is None or not size:
        return slot
    info = copy.copy(info)
    info.width, info.height = int(size[0]), int(size[1])
    return replace(slot, info=info, probed=True)


#: The "replacement" of a game's own clip whose Color switch is on (PAD-336):
#: staging re-encodes the slot from its ``.orig/`` snapshot with the
#: individual files profile baked in.
STOCK_SOURCE = "<stock clip>"


def pristine_slot(slot: VideoSlot, orig: Optional[str]) -> VideoSlot:
    """*slot* as the clip it shipped with, for a conversion to match.

    Once a build has staged a replacement, the file in the slot IS that
    replacement, and a scan probes it like any other clip.  Matching the next
    conversion to it matched the user's clip to itself: "Trim / pad" cut a
    14 s replacement for a 6 s slot to... 14 s, on every build after the
    first (PAD-215).  The ``.orig/`` snapshot is the stock clip, so its probe
    is the target whenever there is one."""
    if not orig or not os.path.isfile(orig):
        return slot
    try:
        info = detect_video_info(orig)
    except Exception:                                   # noqa: BLE001
        info = None
    if info is None:
        return replace(slot, stock_path=orig)
    return replace(slot, info=info, probed=True, stock_path=orig)


#: :func:`_staging_items`' "ask the project" (None is an answer: no profile)
_ASK = object()


def staging_target(slot: VideoSlot, orig, seconds, size) -> VideoSlot:
    """*slot* as the clip a conversion has to match: the pristine one, at the
    length and size asked for."""
    target = pristine_slot(slot, orig)
    if seconds:
        target = _with_length(target, seconds)
    if size:
        target = _with_size(target, size)
    return target


def sharpen_job(assets_dir, slot, rep, choice=None, trim_to_length=False,
                size=None):
    """The :class:`core.sharpen.Job` staging *rep* into *slot* asks for (the
    arguments are :func:`stage_replacements`'), or None when *rep* is not
    small enough for it.  For the preview: what it makes, the build finds."""
    from . import sharpen, staged_originals
    orig = staged_originals.snapshot_path(assets_dir, slot.rel_path)
    seconds = length_seconds(choice)
    trim = (False if choice == LENGTH_FULL else
            True if choice in LENGTH_TO_STOCK or seconds
            else bool(trim_to_length))
    info = staging_target(slot, orig, seconds, size).info
    return sharpen.clip_job(assets_dir, rep, info, trim,
                            bool(fill_kwargs(choice).get("stretch")))


def _staging_items(slots_by_rel, assignments, assets_dir, colour=_ASK):
    """``(colour, chosen, items)`` of a staging pass: the project's colour
    profile (PAD-305), the files profiles ``{rel: Profile}``, and the
    ``[(rel, replacement), ...]`` it stages, in that order."""
    from . import colour_profile, staged_originals
    # the project's colour profile (PAD-305), read once for the whole pass
    if colour is _ASK:
        colour = colour_profile.active(assets_dir) if assets_dir else None
    items = [(rel, rep) for rel, rep in assignments.items()
             if rep and rel in slots_by_rel]
    # The chosen-files profile (PAD-312), baked into the clips switched on;
    # the display-wide one wins where it corrects the files itself.
    chosen = ({} if colour is not None
              else colour_profile.asset_map(assets_dir, "videos",
                                            [rel for rel, _r in items]))
    # A game's own clip unlocked on the Video tab (PAD-336) is its own
    # replacement: re-encoded from its original only to bake the colors in,
    # so with no profile to bake (or no original to keep) it is left alone;
    # unless an earlier build re-encoded it (it has its .orig/ snapshot):
    # then No change puts the game's own clip back (PAD-528)
    items = [(rel, rep) for rel, rep in items
             if rep != STOCK_SOURCE or (assets_dir and (
                 rel in chosen or (colour is None and staged_originals
                                   .has_snapshot(assets_dir, rel))))]
    return colour, chosen, items


def _stock_put_back(rep, clip_colour):
    """A game's own clip switched on with No change (PAD-528): staging puts
    its snapshot back, as switching it off does; no conversion."""
    return rep == STOCK_SOURCE and clip_colour is None


def _wants_sharpen(rels, rel, slot, rep, orig, slot_noconv, size=None):
    """Is *rel* ticked to be sharpened (*rels*), and is its clip *rep* small
    enough for that to change anything?"""
    if rel not in (rels or ()) or slot_noconv or not rep:
        return False
    from . import sharpen
    return sharpen.clip_worth_it(rep, staging_target(slot, orig, 0, size).info)


def _conversion(cache, slot, rep, orig, slot_noconv, choice, trim_to_length,
                pin_byte_size, best_quality, clip_colour, size=None,
                sharpen=False):
    """What staging *rep* into *slot* is asked for: ``(slot_trim, seconds,
    budget, rate, recipe)``, *choice* being the clip's length choice (see
    :func:`stage_replacements`).  Worked out once, for the staging and for
    :func:`conversions_due`'s count of it alike."""
    seconds = length_seconds(choice)
    if choice == LENGTH_FULL:
        slot_trim = False
    elif choice in LENGTH_TO_STOCK or seconds:
        slot_trim = True
    else:
        slot_trim = bool(trim_to_length)
    budget = None
    if pin_byte_size and slot_trim and not seconds:
        if orig:
            budget = os.path.getsize(orig)
        elif slot.size > 0:
            budget = slot.size
    # A slot that is NOT held to its byte length gets a conversion at the
    # bitrate of the clip it shipped with -- the pristine one, for the same
    # ratchet reason as the budget.  A pinned slot keeps the old encode:
    # without the length matched its bytes are no guide, and a clip the
    # build then has to fit would pay a second generation for it.
    rate = None
    if not pin_byte_size:
        rate = _clip_bitrate(orig or slot.abs_path)
    # A clip going on bigger than its slot (*size*) gets the stock clip's
    # bits per pixel, not its bitrate, and no byte budget: the stock clip's
    # bytes were sized for the stock clip's pixels (Simon, 2026-11-21).  A
    # card that holds each clip to its byte length (JJP's Sonic-era images)
    # keeps the budget: a bigger clip there must still fit the stock bytes.
    if size:
        if not pin_byte_size:
            budget = None
        base = detect_video_info(orig) if orig else slot.info
        if rate and base is not None and base.width and base.height:
            rate = rate * (size[0] * size[1]) / float(base.width * base.height)
    # A short-GOP slot's recipe names its spacing, so a conversion made
    # before conversions kept it (PAD-298) is made again; every other
    # slot's recipe is exactly what it was.
    gop = {}
    k = _slot_keyint(orig or slot.abs_path)
    if k:
        gop = {"keyint": k}
    # A clip converted under one colour profile is made again under
    # another (PAD-305); with none the recipe is exactly what it was.
    if clip_colour is not None:
        gop["colour"] = clip_colour.key()
    # A looped (PAD-1226) or retimed (PAD-1232) clip is a different
    # conversion from a held last frame; every other recipe is exactly what
    # it was.
    gop.update(fill_kwargs(choice))
    # A clip going on bigger than its slot is a different conversion; every
    # other recipe is exactly what it was.
    if size:
        gop["size"] = "%dx%d" % tuple(size)
    if sharpen:                         # PAD-2290
        from .sharpen import REV
        gop["sharpen"] = REV
    # A VP8 clip with no size limit used to come out at the encoder's default
    # bitrate, far too low (PAD-2771): it is made again.
    if budget is None and slot.info is not None and slot.info.vcodec == "vp8":
        gop["vp8"] = 2
    recipe = cache.recipe(slot, rep, orig, trim=slot_trim,
                          length=seconds or 0,
                          noconv=slot_noconv, budget=budget,
                          rate=round(rate or 0), best=bool(best_quality),
                          **gop)
    return slot_trim, seconds, budget, rate, recipe


def conversions_due(slots_by_rel: Dict[str, VideoSlot],
                    assignments: Dict[str, str],
                    trim_to_length: bool = False,
                    no_conversion: bool = False,
                    assets_dir=None, pin_byte_size: bool = False,
                    asis_overrides: Optional[Dict[str, bool]] = None,
                    best_quality: bool = False,
                    length_overrides: Optional[Dict[str, object]] = None,
                    sizes: Optional[Dict[str, tuple]] = None,
                    sharpen=frozenset()):
    """The clips :func:`stage_replacements` would convert if it ran now with
    the same arguments, so a caller can say how long that takes before it
    starts (PAD-489): ``({rel: pixels}, coloured)``, *pixels* being frames x
    width x height of the clip (0 when it can't be read) and *coloured* the
    rels that get a colour profile baked in.

    A clip the staging cache would keep is not due, nor one going on "as
    is" (a copy, not a conversion).  Stats and ``moov`` reads only, nothing
    written: a clip with no ``.orig/`` snapshot yet was never staged, so it
    is due."""
    from . import staged_originals
    from .video_quality import quality_of_file

    colour, chosen, items = _staging_items(slots_by_rel, assignments,
                                           assets_dir)
    overrides = dict(asis_overrides or {})
    lengths = dict(length_overrides or {})
    cache = StagedCache(assets_dir)
    due, coloured = {}, set()
    for rel, rep in items:
        slot = slots_by_rel[rel]
        stock = rep == STOCK_SOURCE
        if not stock and bool(overrides.get(rel, no_conversion)):
            continue
        if _stock_put_back(rep, colour or chosen.get(rel)):
            continue
        orig = (staged_originals.snapshot_path(assets_dir, rel)
                if assets_dir else None)
        clip_colour = colour or chosen.get(rel)
        if stock:
            rep = orig or slot.abs_path
        if orig:
            recipe = _conversion(cache, slot, rep, orig, False,
                                 lengths.get(rel), trim_to_length,
                                 pin_byte_size, best_quality, clip_colour,
                                 (sizes or {}).get(rel),
                                 not stock and _wants_sharpen(
                                     sharpen, rel, slot, rep, orig, False,
                                     (sizes or {}).get(rel)))[4]
            if cache.fresh(slot, recipe):
                continue
        pixels = 0
        for path in (rep, orig or slot.abs_path):
            q = quality_of_file(path)
            if not q.error and q.width > 0 and q.duration > 0:
                pixels = int(q.width * q.height * (q.fps or 30.0)
                             * q.duration)
                break
        due[rel] = pixels
        if clip_colour is not None:
            coloured.add(rel)
    return due, frozenset(coloured)


def stage_replacements(slots_by_rel: Dict[str, VideoSlot],
                       assignments: Dict[str, str],
                       trim_to_length: bool = False,
                       no_conversion: bool = False,
                       log_cb=None, progress_cb=None, assets_dir=None,
                       cancel_cb=None, pin_byte_size: bool = False,
                       asis_overrides: Optional[Dict[str, bool]] = None,
                       best_quality: bool = False,
                       length_overrides: Optional[Dict[str, object]] = None,
                       sizes: Optional[Dict[str, tuple]] = None,
                       sharpen=frozenset()):
    """Stage every assignment in *assignments* (rel_path -> replacement path).

    *sizes*, when given, is ``{rel_path: (w, h)}``: the clips that go on
    bigger than their slot, at that size (Simon, 2026-11-21, "Same as
    pictures": the most the game shows the slot, plugins/stern/
    video_sizes.py); every other clip is converted to its slot's size.

    *slots_by_rel* maps the same rel_path keys to their VideoSlot.  Returns
    ``(staged, failures)`` where *failures* is a list of ``(rel_path, error)``.
    Optional *log_cb(text, level)* and *progress_cb(current, total, desc)*
    drive the GUI log + progress bar.

    *asis_overrides*, when given, is ``{rel_path: bool}`` and wins over
    *no_conversion* for those slots — the per-clip answer to "use my files
    as-is".  A tester asked for it outright: "I unchecked it and noticed it is
    an all or nothing option. You can't mix and match. Any reason why?"  It
    goes both ways, so one hand-encoded clip can go on untouched in a build
    that converts everything else, and one clip can be converted in a build
    that otherwise copies files through.

    *assets_dir*, when given, snapshots each slot's pristine bytes under
    ``.orig/`` before the first overwrite so the edit can be reverted without a
    full re-extract (see :mod:`core.staged_originals`).

    *cancel_cb* (returns truthy to abort) stops before the next item and is
    also polled inside each re-encode, so a user Cancel takes effect within
    seconds even mid-encode of a long clip.

    *pin_byte_size* says this plugin's Write may hold a slot to its original
    byte length, so the re-encode is given that length as a budget and the
    build has nothing left to re-encode.  It is honoured only together with
    *trim_to_length*, and that pairing is the whole safety argument: a
    replacement held to the slot's duration AND its byte count is simply being
    given the slot's own bitrate, which is what the game ships at that
    resolution.  Budget a clip that may run to its own length and a 30-second
    replacement for a 3-second slot would be crushed into the 3-second clip's
    bytes.  The budget is a target, not a gate — a clip that misses it is
    still staged and the build's fit re-encodes it as before.

    *length_overrides*, when given, is ``{rel_path: choice}`` and wins over
    *trim_to_length* for those slots -- the per-clip answer to "how long
    should this come out": :data:`LENGTH_STOCK` (the stock clip's length),
    :data:`LENGTH_FULL` (the replacement's own length),
    :data:`LENGTH_LOOP` (the stock clip's length, a shorter replacement
    looped to fill it; PAD-1226), :data:`LENGTH_STRETCH` (the stock clip's
    length, the replacement slowed down or sped up to it; PAD-1232) or a
    number of seconds.  A tester's 14 s export for a 6 s slot had to be cut to 6 s,
    and one tab-wide box couldn't say that for one clip and not the next
    (PAD-215).  A typed length gets no byte budget: the stock clip's bytes
    were sized for the stock clip's length.

    *best_quality* re-encodes at constant quality, never below the stock
    clip's bitrate (see :func:`core.video.transcode_video_to`); a pinned
    budget still wins where there is one.

    *sharpen* is the rels ticked for the AI sharpening (PAD-2290); one whose
    clip is not smaller than its slot is converted as ever.

    With *assets_dir*, a slot whose file is still exactly what the same
    source and options produced last time is left as it is
    (:class:`StagedCache`).
    """
    from .checksums import read_baseline_any
    from . import staged_originals

    colour, chosen, items = _staging_items(slots_by_rel, assignments,
                                           assets_dir)
    total = len(items)
    staged = 0
    failures: List = []
    overrides = dict(asis_overrides or {})
    lengths = dict(length_overrides or {})
    baseline = read_baseline_any(assets_dir) if assets_dir else {}
    cache = StagedCache(assets_dir)
    kept = 0

    import threading
    lock = threading.Lock()
    results = {}        # i -> (ok, kept, failure or None)

    def _one(i, rel, rep):
        """Stage one clip; ``(ok, kept, failure, lines)``, *lines* being its
        log lines, said together once it is done so the clips converting at
        the same time do not interleave theirs."""
        lines = []
        say = lines.append if log_cb else (lambda _l: None)
        slot = slots_by_rel[rel]
        stock = rep == STOCK_SOURCE
        slot_noconv = False if stock else bool(overrides.get(rel, no_conversion))
        if _stock_put_back(rep, colour or chosen.get(rel)):
            if staged_originals.revert(assets_dir, rel):
                with lock:
                    cache.forget(rel)
                say((f"  ✓ {rel}  ←  the game's own clip, its own "
                     f"colors (No change)", "success"))
                return True, False, None, lines
            say((f"  ✗ {rel}: its original could not be put back", "error"))
            return (False, False, (rel, "its original could not be put back"),
                    lines)
        note = ""
        if rel in overrides and bool(overrides[rel]) != bool(no_conversion):
            note = ("  (this clip is set to go on as-is)" if slot_noconv
                    else "  (this clip is converted, not used as-is)")
        if stock:
            say((f"Staging {rel}  ←  the game's own clip, with the "
                 f"individual files color profile", "info"))
        else:
            say((f"Staging {rel}  ←  {os.path.basename(rep)}{note}", "info"))
        if assets_dir:
            staged_originals.snapshot(assets_dir, rel, baseline.get(rel))
        # The budget is the PRISTINE original's length.  slot.size is only
        # that while the slot is untouched; re-staging over an earlier
        # replacement would otherwise budget against that one and ratchet the
        # quality down on every pass.  The snapshot above guarantees the
        # ``.orig/`` copy exists by now whenever assets_dir is known.
        orig = (staged_originals.snapshot_path(assets_dir, rel)
                if assets_dir else None)
        if stock:
            if not orig:
                why = ("its original could not be kept, so it was left as "
                       "it is")
                say((f"  ✗ {rel}: {why}", "error"))
                return False, False, (rel, why), lines
            rep = orig
        clip_colour = colour or chosen.get(rel)
        size = (sizes or {}).get(rel)
        want = None
        if not stock and assets_dir and _wants_sharpen(
                sharpen, rel, slot, rep, orig, slot_noconv, size):
            from .sharpen import Want
            want = Want(assets_dir, log=say)
        slot_trim, seconds, budget, rate, recipe = _conversion(
            cache, slot, rep, orig, slot_noconv, lengths.get(rel),
            trim_to_length, pin_byte_size, best_quality, clip_colour, size,
            want is not None)
        with lock:
            fresh = cache.fresh(slot, recipe)
        if fresh:
            say((f"  ✓ {rel}  (already converted from this file — kept)",
                 "success"))
            return True, True, None, lines
        target = staging_target(slot, orig, seconds, size)
        if size:
            say((f"  {rel}: your clip goes on at {size[0]}x{size[1]}, the "
                 f"most the game shows this slot (its zoom included)",
                 "info"))
        ok, detail = stage_replacement(target, rep,
                                       trim_to_length=slot_trim,
                                       no_conversion=slot_noconv,
                                       cancel_cb=cancel_cb,
                                       byte_budget=budget,
                                       match_bitrate=rate,
                                       best_quality=best_quality,
                                       **fill_kwargs(lengths.get(rel)),
                                       **({"colour": clip_colour}
                                          if clip_colour is not None else {}),
                                       **({"sharpen": want} if want else {}))
        with lock:
            if ok and not (want and want.failed):
                cache.record(slot, recipe)
            else:
                cache.forget(rel)
        if ok:
            say((f"  ✓ {rel}" + (f"  ({detail})" if detail else ""),
                 "success"))
            return True, False, None, lines
        if detail == "cancelled":
            say((f"  – {rel}: canceled, left as it was", "warning"))
        else:
            say((f"  ✗ {rel}: {detail}", "error"))
        return False, False, (rel, detail), lines

    def _done(i, rel, res):
        ok, was_kept, failure, lines = res
        results[i] = (ok, was_kept, failure)
        for text, level in lines:
            log_cb(text, level)
        if progress_cb:
            progress_cb(len(results), total, rel)
        if not was_kept:
            with lock:
                cache.save()

    # Several clips convert at once (PAD-599).  Each is its own ffmpeg, and
    # one x264 encode of a short 1360x768 clip leaves most of a many-core PC
    # idle: its start-up, the probes, the reads and writes between encodes
    # all ran one clip after another, so a retheme's 300 clips waited on
    # each other for nothing.
    workers = staging_workers(total)
    cancelled = False
    if workers <= 1:
        for i, (rel, rep) in enumerate(items):
            if cancel_cb is not None and cancel_cb():
                cancelled = True
                break
            if progress_cb:
                progress_cb(i, total, rel)
            _done(i, rel, _one(i, rel, rep))
    else:
        from concurrent.futures import ThreadPoolExecutor, wait, \
            FIRST_COMPLETED
        if progress_cb:
            progress_cb(0, total, items[0][0] if items else "")
        todo = iter(enumerate(items))
        running = {}
        with ThreadPoolExecutor(max_workers=workers,
                                thread_name_prefix="pad-stage") as pool:
            while True:
                while len(running) < workers and not cancelled:
                    nxt = next(todo, None)
                    if nxt is None:
                        break
                    if cancel_cb is not None and cancel_cb():
                        cancelled = True
                        break
                    i, (rel, rep) = nxt
                    running[pool.submit(_one, i, rel, rep)] = (i, rel)
                if not running:
                    break
                finished, _rest = wait(list(running),
                                       return_when=FIRST_COMPLETED)
                for fut in finished:
                    i, rel = running.pop(fut)
                    try:
                        res = fut.result()
                    except Exception as e:              # noqa: BLE001
                        res = (False, False, (rel, str(e)),
                               [(f"  ✗ {rel}: {e}", "error")])
                    _done(i, rel, res)
    if cancelled and log_cb:
        log_cb("Canceled — skipping the remaining video "
               "replacement(s).", "error")
    for i in sorted(results):
        ok, was_kept, failure = results[i]
        if ok:
            staged += 1
            kept += 1 if was_kept else 0
        elif failure is not None:
            failures.append(failure)

    if kept and log_cb:
        log_cb("%d clip(s) were already converted from the same file with "
               "the same settings and were kept as they are." % kept, "info")
    if progress_cb:
        progress_cb(total, total, "")
    return staged, failures
