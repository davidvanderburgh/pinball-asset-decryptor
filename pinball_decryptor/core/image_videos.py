"""The Video tab's "Check card…" and "Best quality…" source search for the
makers whose clips are loose files in their game image (PAD-2127).

Stern reads a clip's ``moov`` straight off the ext4 games partition of a card
(:mod:`plugins.stern.source_find`).  JJP, Spooky, Pinball Brothers, Barrels of
Fun, Dutch Pinball and American Pinball ship their clips as plain files inside
an encrypted package, a tarball, a PCK or a Clonezilla image -- each one
different, and none with a random-access reader.  What every one of them does
have is an Extract that lays the clips out under exactly the paths the Video
tab names its slots by.  So the plugin's :meth:`Manufacturer.extract_videos`
pulls just the clips out of an image into a scratch folder (its own Extract,
told to skip everything that isn't a video), and everything here works on
those files:

* :func:`quality_report` measures each clip the way the Write-time "it will
  look very blocky" warning would (:mod:`core.video_quality`; a WebM, Ogg or
  other non-MP4 clip is measured with ffprobe instead of the ``moov``);
* :func:`find_video_sources` extracts the built image and the stock image,
  keeps the clips whose bytes differ, and hands them to
  :mod:`core.source_match` with the files under the user's folders.  A clip's
  slot is its path in the scratch extract, which is its path in the project.
"""

import hashlib
import os
import shutil

from . import pad_temp, source_match, video_quality
from .video import backend_for, detect_video_info, probe_ahead
from .video_slots import scan_video_slots


def _noop(*_a, **_k):
    return None


def _slots(mfr, folder):
    """``{rel: abs path}`` of the video slots the Video tab would list for
    the extract in *folder* (the plugin's own slot folders and types)."""
    try:
        roots = mfr.video_slot_dirs(folder)
    except Exception:                                   # noqa: BLE001
        roots = None
    try:
        exts = mfr.video_slot_exts(folder)
    except Exception:                                   # noqa: BLE001
        exts = None
    return {s.rel_path: s.abs_path
            for s in scan_video_slots(folder, roots=roots, exts=exts,
                                      probe=False)}


def run_extract(make, log=None, progress=None, cancel=None):
    """Run an Extract pipeline to the end on this thread, for
    :meth:`Manufacturer.extract_videos`.  *make(log_cb, phase_cb,
    progress_cb, done_cb)* builds it; *cancel()* is polled and stops it.
    Raises when the pipeline reports a failure (not for a cancel)."""
    import threading
    log = log or _noop
    cancel = cancel or (lambda: False)
    result = {}

    def done(ok, summary=""):
        result["ok"], result["summary"] = ok, summary

    def prog(d=0, t=0, desc="", *_a):
        if progress:
            progress(d, t, desc or "Extracting")

    pipe = make(lambda m, l="info": log(m, l), _noop, prog, done)
    stop = threading.Event()

    def watch():
        while not stop.wait(0.5):
            if cancel():
                pipe.cancel()
                return

    threading.Thread(target=watch, daemon=True,
                     name="extract-videos-cancel").start()
    pipe.plan_progress = False                  # it counts on the caller's bar, and is no whole Extract to learn from
    try:
        pipe.run()
    finally:
        stop.set()
    if cancel():
        raise source_match.Cancelled()
    if not result.get("ok"):
        raise RuntimeError(result.get("summary") or "the extract failed")


def is_video_name(name, exts=None):
    """Whether the archive member *name* is a clip the Video tab lists (any
    :data:`core.video.VIDEO_EXTS` type, or one of *exts*; the plugin's slot
    scan narrows it)."""
    from .video import VIDEO_EXTS
    return os.path.splitext(name)[1].lower() in (exts or VIDEO_EXTS)


def extract_zip_videos(zf, out_dir, prefix="", log=None, progress=None,
                       cancel=None, exts=None, beside=()):
    """Copy every video member of the open ``zipfile.ZipFile`` *zf* into
    *out_dir* (under *prefix*), at its own path -> how many.  ``extract``
    sanitises member paths as the plugins' own unzip does.  *exts*: the clip
    types, when they aren't the usual ones.  *beside*: the types of file
    that come along when they sit next to a clip under its name, for a format
    that keeps a clip's length in them."""
    cancel = cancel or (lambda: False)
    members = [i for i in zf.infolist()
               if not i.is_dir() and is_video_name(i.filename, exts)]
    count = len(members)
    if beside:
        stems = {os.path.splitext(i.filename)[0].lower() for i in members}
        members += [
            i for i in zf.infolist() if not i.is_dir()
            and os.path.splitext(i.filename)[1].lower() in beside
            and os.path.splitext(i.filename)[0].lower() in stems]
    dest = os.path.join(out_dir, prefix) if prefix else out_dir
    for n, info in enumerate(members):
        if cancel():
            raise source_match.Cancelled()
        if progress:
            progress(n, len(members), "Reading %s" % os.path.basename(
                info.filename))
        zf.extract(info, dest)
    if log:
        log("%d video clip(s) read." % count, "info")
    return count


def extract_tar_videos(tf, out_dir, prefix="", log=None, progress=None,
                       cancel=None):
    """:func:`extract_zip_videos` for an open ``tarfile`` (read as a stream:
    a gzip tar can't seek).  Member paths that would leave *out_dir* are
    skipped."""
    cancel = cancel or (lambda: False)
    dest = os.path.abspath(os.path.join(out_dir, prefix) if prefix
                           else out_dir)
    n = 0
    for info in tf:
        if cancel():
            raise source_match.Cancelled()
        if not info.isfile() or not is_video_name(info.name):
            continue
        target = os.path.abspath(os.path.join(dest, info.name.lstrip("/")))
        if not target.startswith(dest + os.sep):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        src = tf.extractfile(info)
        if src is None:
            continue
        with src, open(target, "wb") as f:
            shutil.copyfileobj(src, f, 1 << 20)
        n += 1
        if progress:
            progress(n, 0, "Reading %s" % os.path.basename(info.name))
    if log:
        log("%d video clip(s) read." % n, "info")
    return n


def extract_backup_videos(image, subtrees, out_dir, log=None, progress=None,
                          cancel=None, exts=None):
    """:func:`extract_zip_videos` for a game image that is, or holds, a
    Clonezilla backup (PAD-2453) -> how many.  *subtrees* is ``[(folder on the
    game's partition, folder under out_dir, or ".")]``.  Read in place by
    :class:`core.clonezilla_image.BackupImage`, so it needs no WSL and copies
    nothing but the clips."""
    from .clonezilla_image import BackupCancelled, BackupImage
    cancel = cancel or (lambda: False)
    progress = progress or _noop
    last = [-1]

    def unpacking(done, total):
        pct = min(100, done * 100 // total) if total else 0
        if pct != last[0]:
            last[0] = pct
            progress(pct, 100, "Unpacking the game's partition")

    def poll(*_a):
        if cancel():
            raise source_match.Cancelled()

    def wanted(name):
        poll()
        return is_video_name(name, exts)

    n = 0
    with BackupImage(image) as img:
        # The game sits on the fullest partition, which is most of the time
        # the only one that has to be unpacked.
        parts = sorted((p for p in img.partitions() if p.browsable),
                       key=lambda p: -img.unpack_size(p.index))
        for part in parts:
            poll()
            last[0] = -1
            try:
                img.prepare(part.index, unpacking, cancel)
            except BackupCancelled:
                raise source_match.Cancelled() from None
            for folder, dest in subtrees:
                def copied(count, _size, rel, before=n):
                    progress(before + count, 0,
                             "Reading %s" % os.path.basename(rel))
                try:
                    n += img.extract_tree(
                        part.index, folder, out_dir, progress=copied,
                        chunk_progress=poll, top_name=dest, wanted=wanted)[0]
                except FileNotFoundError:
                    continue
            if n:
                break
    if log:
        log("%d video clip(s) read." % n, "info")
    return n


def clips_or_extract(read, extract, out_dir, log=None):
    """Get an image's clips with *read()*, which copies them alone into
    *out_dir* and says how many.  An image it can't read, or finds none in,
    goes through *extract()*, the maker's whole Extract, instead: slower, but
    the one the Video tab's slots come from.  A cancel stops both."""
    try:
        if read():
            return None
        why = "no clips found that way"
    except source_match.Cancelled:
        raise
    except Exception as e:                              # noqa: BLE001
        why = str(e) or type(e).__name__
    if log:
        log("Couldn't read the videos alone (%s). Reading the whole game "
            "instead, which takes longer." % why, "warning")
    for name in os.listdir(out_dir) if os.path.isdir(out_dir) else ():
        path = os.path.join(out_dir, name)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            os.unlink(path)
    return extract()


def extract_clips(mfr, image, out_dir, log=None, progress=None, cancel=None,
                  stock_for=None):
    """Pull the clips out of *image* into *out_dir* -> ``{rel: abs path}``.
    *stock_for*: the built image *image* is the stock of, in a search."""
    cancel = cancel or (lambda: False)
    kw = dict(log=log or _noop, progress=progress or _noop, cancel=cancel)
    read_stock = getattr(mfr, "extract_stock_videos", None)
    if stock_for and read_stock:
        read_stock(image, out_dir, built=stock_for, **kw)
    else:
        mfr.extract_videos(image, out_dir, **kw)
    if cancel():
        raise source_match.Cancelled()
    return _slots(mfr, out_dir)


def matroska_trailing_void(path):
    """Bytes of the ``Void`` padding at the end of the Matroska / WebM clip
    *path* -- what JJP's Write adds to fit a clip to its slot
    (:func:`core.video.pad_matroska_to_size`) -- or 0.  Walks the Segment's
    element headers only, never the frames."""
    from .video import _EBML_MAGIC, _EBML_SEGMENT_ID, _read_ebml_size
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            def at(off, n):
                f.seek(off)
                return f.read(n)
            head = at(0, 64)
            if not head.startswith(_EBML_MAGIC):
                return 0
            hsize, hlen = _read_ebml_size(head, 4)
            if hsize is None:
                return 0
            seg = 4 + hlen + hsize
            sh = at(seg, 12)
            if sh[:4] != _EBML_SEGMENT_ID:
                return 0
            bsize, blen = _read_ebml_size(sh, 4)
            if bsize is None:
                return 0
            off, end = seg + 4 + blen, min(size, seg + 4 + blen + bsize)
            last_void = 0
            while off < end:
                h = at(off, 12)
                if not h or not h[0]:
                    return 0
                idlen = 1
                while idlen <= 4 and not h[0] & (0x80 >> (idlen - 1)):
                    idlen += 1
                if idlen > 4:
                    return 0
                esize, elen = _read_ebml_size(h, idlen)
                if esize is None:
                    return 0           # unknown-size element: can't walk on
                total = idlen + elen + esize
                last_void = total if h[:idlen] == b"\xec" else 0
                off += total
            return last_void if off == end else 0
    except OSError:
        return 0


def clip_quality(path, rel, measured=None):
    """:class:`core.video_quality.ClipQuality` for the clip file *path*,
    named *rel*.

    An MP4 / QuickTime clip is measured from its ``moov`` (padding taken off,
    as on a Stern card).  Anything else -- WebM, Ogg Theora, AVI, a Dutch
    Pinball ``.cdmd`` -- has no ``moov``: ffprobe gives its size on screen,
    frame rate and length, and the whole file is its payload less any
    ``Void`` a JJP Write padded a WebM clip out with.  *measured* is
    :func:`core.video_quality.quality_of_file`'s answer, when it is known."""
    q = measured or video_quality.quality_of_file(path)
    q.name = rel
    q.card_path = rel
    if not q.error:
        return q
    info = detect_video_info(path)
    if info is None or not getattr(info, "duration", 0):
        return q
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    void = matroska_trailing_void(path)
    return video_quality.ClipQuality(
        name=rel, card_path=rel, size=size, payload=size - void,
        padded=void > 0,
        width=int(info.width or 0), height=int(info.height or 0),
        fps=float(info.fps or 0.0), duration=float(info.duration or 0.0))


#: how many clips :func:`_qualities` measures between two looks at *cancel*
_BATCH = 32


def _qualities(clips, rels, cancel):
    """Yield :func:`clip_quality` of each of *rels*, in order.  The clips that
    need ffprobe are probed side by side, a batch at a time (PAD-2453: 950
    WebM clips one after another took 28 s)."""
    for at in range(0, len(rels), _BATCH):
        if cancel():
            return
        batch = [(rel, video_quality.quality_of_file(clips[rel]))
                 for rel in rels[at:at + _BATCH]]
        # a maker's own format (.cdmd) isn't ffprobe's, and isn't remembered
        probe_ahead([clips[rel] for rel, q in batch
                     if q.error and backend_for(clips[rel]) is None])
        for rel, q in batch:
            yield clip_quality(clips[rel], rel, q)


def quality_report(mfr, image, log=None, progress=None, cancel=None):
    """Measure every clip in the game image *image* ->
    ``[core.video_quality.ClipQuality]`` (the plugin's ``video_quality``)."""
    log = log or _noop
    cancel = cancel or (lambda: False)
    tmp = pad_temp.mkdtemp(prefix="pad_vidq_")
    try:
        log("Reading the videos out of %s..." % os.path.basename(image),
            "info")
        try:
            clips = extract_clips(mfr, image, tmp, log, progress, cancel)
        except source_match.Cancelled:
            return []
        if not clips:
            log("No video clips found in this image.", "info")
            return []
        log("Measuring %d clip(s)..." % len(clips), "info")
        out = []
        for q in _qualities(clips, sorted(clips), cancel):
            if cancel():
                break
            out.append(q)
            if progress:
                progress(len(out), len(clips),
                         "Checking clip %d/%d" % (len(out), len(clips)))
        total, blocky, _sq, _both, bad = video_quality.summarize(out)
        log("Checked %d clip(s): %d below the quality bar%s."
            % (total, blocky, (", %d unreadable" % bad) if bad else ""),
            "warning" if blocky else "success")
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _digest(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.digest()


def _same_file(a, b):
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        return _digest(a) == _digest(b)
    except OSError:
        return False


def find_video_sources(mfr, card, stock, assets_dir, roots, cache_dir=None,
                       log=None, progress=None, cancel=None):
    """Match every clip the built image *card* replaced (against the stock
    image *stock*) to a file under *roots*: the same dict as
    :func:`plugins.stern.source_find.find_video_sources`.

    ``matches`` ``{slot rel: Match}``, ``clips`` ``{slot rel: Clip}``,
    ``unnamed`` (replaced clips this project has no slot for: another title
    or version than its extract) and ``sources`` (how many candidate files).
    """
    log = log or _noop
    cancel = cancel or (lambda: False)
    progress = progress or _noop
    own = _slots(mfr, assets_dir)
    if not own:
        raise ValueError(
            "This project has no extracted videos to name the clips by. "
            "Extract the game's videos into the project first.")
    tmp = pad_temp.mkdtemp(prefix="pad_srcfind_")
    try:
        log("Reading the videos out of the stock image %s..."
            % os.path.basename(stock), "info")
        sclips = extract_clips(mfr, stock, os.path.join(tmp, "stock"), log,
                               progress, cancel, stock_for=card)
        log("Reading the videos out of %s..." % os.path.basename(card),
            "info")
        cclips = extract_clips(mfr, card, os.path.join(tmp, "card"), log,
                               progress, cancel)
        log("Comparing %s with the stock image..." % os.path.basename(card),
            "info")
        clips, paths, unnamed = [], {}, []
        for rel in sorted(cclips):
            if cancel():
                raise source_match.Cancelled()
            cpath = cclips[rel]
            spath = sclips.get(rel)
            if spath is not None and _same_file(cpath, spath):
                continue
            if rel not in own:
                unnamed.append(rel)
                continue
            q = clip_quality(cpath, rel)
            clips.append(source_match.Clip(
                key=rel, path=cpath, duration=q.duration, width=q.width,
                height=q.height, fps=q.fps, bitrate=q.bitrate))
            paths[rel] = cpath
        log("%d clip(s) in that image are replacements%s."
            % (len(clips), (" (%d more this project has no slot for)"
                            % len(unnamed)) if unnamed else ""), "info")
        if not clips:
            return {"matches": {}, "clips": {}, "unnamed": unnamed,
                    "sources": 0}

        log("Looking for video files under %s..." % "; ".join(roots), "info")
        found = []
        for root in roots:
            found += source_match.list_video_files(root, cancel)
        # Never offer the project's own slot files (the stock clips, or the
        # conversions a Write left there) nor this search's scratch copies.
        skip = {os.path.normcase(os.path.abspath(p)) for p in own.values()}
        scratch = os.path.normcase(os.path.abspath(tmp)) + os.sep
        found = [p for p in found
                 if os.path.normcase(os.path.abspath(p)) not in skip
                 and not os.path.normcase(os.path.abspath(p)).startswith(
                     scratch)]
        progress(0, 0, "Checking %d file(s)..." % len(found))
        sources = source_match.probe_sources(found, progress, cancel)
        log("%d video file(s) to compare against." % len(sources), "info")

        def clip_fp(clip, sample_fps):
            return source_match.fingerprint(paths[clip.key], clip.width,
                                            clip.height, cancel=cancel,
                                            sample_fps=sample_fps,
                                            shape=source_match.slot_shape(
                                                clip.width, clip.height))

        matches = source_match.find_sources(
            clips, sources, clip_fp,
            cache=source_match.FingerprintCache(cache_dir),
            progress=progress, cancel=cancel)
        hit = sum(1 for m in matches.values() if m.best is not None)
        sure = sum(1 for m in matches.values() if m.sure)
        log("Found the source of %d of %d clip(s) (%d certain, %d worth a "
            "look)." % (hit, len(clips), sure, hit - sure),
            "success" if hit else "warning")
        return {"matches": matches, "clips": {c.key: c for c in clips},
                "unnamed": unnamed, "sources": len(sources)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
