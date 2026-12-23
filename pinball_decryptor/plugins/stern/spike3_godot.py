"""The Godot game's pictures and clips on a Spike 3 card: Extract and Write
(PAD-1621).

Pokemon (LE and Pro) draws its pokedex, its battles and its arena screens
with a Godot 4 game, and every picture and clip of those is in one resource
pack, ``<game>/assets/godot/main.pck`` (:mod:`.godot_pck`), not in the Spike 2
asset tree the rest of the extract reads.  Here:

* **Extract** puts each texture out as a PNG under ``images/godot/``, named
  from its source in the Godot project (``images/godot/scenes/pokedex_cine/
  gfx/001_BULBASAUR.png``), and each clip as itself under ``video/godot/``.
  ``images/godot/manifest.txt`` and ``video/godot/manifest.txt`` give each
  file's pack (card path) and its entry in the pack, so the Spike 2 write
  core, which reads ``images/manifest.txt`` / ``video/manifest.txt``, never
  takes them for files of its own.
* **Write** rebuilds a pack whose files were changed: an edited PNG becomes
  the texture again (its size, its format, every mip level), a clip goes in
  as it is, and the new pack goes onto the card whole
  (:func:`.spike3_write.write_card`'s grown files, its SD-validation record
  refreshed with the rest).
"""

from __future__ import annotations

import itertools
import os
import time
from functools import partial

from ...core.extract_feed import NO_FEED
from ...core.ordered_threads import OrderedThreads
from . import godot_pck as G

IMAGE_DIR = ("images", "godot")
VIDEO_DIR = ("video", "godot")
MANIFEST = "manifest.txt"
#: enough of a file to tell a pack
_HEAD = 0x60


def card_packs(reader):
    """``[(card path, node), ...]`` for every Godot pack on the volume."""
    out = []
    for path, _ino, node in reader.iter_regular_files(min_size=_HEAD,
                                                      max_depth=8):
        if path.lower().endswith(".pck") \
                and G.is_pack(reader.read_range(node, 0, 4)):
            out.append((path, node))
    return out


def node_reader(reader, node):
    return lambda off, n: reader.read_range(node, off, n)


def _picture_name(source):
    """The PNG a texture's source comes out as (its own name for a PNG)."""
    stem, ext = os.path.splitext(source)
    return source if ext.lower() == ".png" else stem + ext.replace(".", "_") + ".png"


def _pack_sub(packs, card_path):
    """The folders a pack's files go below: its own when there are several."""
    return () if len(packs) == 1 else (
        os.path.splitext(os.path.basename(card_path))[0],)


def _clips(pack):
    return [e for e in pack.entries
            if e.path.lower().endswith(G.VIDEO_EXTS) and G.readable(e)]


def clip_rows(packs):
    """The clips :func:`extract_packs` will write, for
    :meth:`core.extract_feed.ExtractFeed.expect`."""
    rows = []
    for card_path, read in packs:
        if not G.is_pack(read(0, 4)):
            continue
        try:
            pack = G.parse(read)
        except G.PckError:
            continue                       # extract_packs says so
        where = "/".join(VIDEO_DIR + _pack_sub(packs, card_path))
        rows += [(where + "/" + e.path, 0.0, e.size) for e in _clips(pack)]
    return rows


def _save_picture(data, out):
    """A texture's bytes as the PNG *out*; its size, or ``None`` when it is
    not a picture PAD can decode.  Runs on a thread."""
    try:
        im = G.decode_texture(data)
    except Exception:                                      # noqa: BLE001
        im = None
    if im is None:
        return None
    os.makedirs(os.path.dirname(out), exist_ok=True)
    im.save(out, "PNG", compress_level=1)
    return im.width, im.height


def extract_packs(packs, output_dir, want_images=True, want_video=True,
                  log=None, progress=None, cancel=None, feed=None):
    """Every picture and clip of the Godot *packs* (``[(card path, read)]``,
    ``read(offset, n)`` reading the pack) into the project, the clips first.
    Returns ``(pictures, clips)``.

    The pack is read here, one entry at a time; the pictures are decoded and
    saved on threads, their manifest rows kept in the pack's order
    (PAD-2325)."""
    feed = feed or NO_FEED
    log = log or (lambda *a, **k: None)
    progress = progress or (lambda *a, **k: None)
    cancel = cancel or (lambda: False)
    n_img = n_vid = 0
    img_rows, vid_rows = [], []
    for card_path, read in packs:
        if not G.is_pack(read(0, 4)):
            continue
        try:
            pack = G.parse(read)
        except G.PckError as e:
            log("Godot pack %s: %s; its pictures and clips are not "
                "extracted." % (card_path, e), "warning")
            continue
        sub = _pack_sub(packs, card_path)
        clips = [("vid", e.path, e.path)
                 for e in (_clips(pack) if want_video else ())]
        jobs = []
        if want_images:
            for entry, source in sorted(G.texture_sources(pack, read).items(),
                                        key=lambda kv: kv[1]):
                jobs.append(("img", entry, source))
        total = len(jobs) + len(clips)
        if not total:
            continue
        log("Godot pack %s: %d picture(s) and clip(s) to extract..."
            % (card_path, total), "info")
        clip_dir = "/".join(VIDEO_DIR + sub) + "/"
        skipped = 0
        taken = set()

        def picture_done(size, rel, entry, n):
            nonlocal skipped, n_img
            if size is None:
                skipped += 1
                return
            img_rows.append((rel, card_path, entry) + size)
            n_img += 1
            progress(n, total, "Godot %d/%d" % (n, total))

        with OrderedThreads() as pool:
            for i, (kind, entry, source) in enumerate(itertools.chain(
                    feed.in_order(clips, lambda job: clip_dir + job[2]), jobs)):
                if cancel():
                    pool.drop()
                    return n_img, n_vid
                e = pack.by_path[entry]
                if kind == "img":
                    rel = "/".join(IMAGE_DIR[1:] + sub) + "/" + _picture_name(source)
                    if rel.lower() in taken:
                        stem, ext = os.path.splitext(rel)
                        rel = "%s_%s%s" % (stem, os.path.basename(entry)[-13:-5], ext)
                    taken.add(rel.lower())
                    try:
                        data = read(e.offset, e.size)
                    except Exception:                      # noqa: BLE001
                        data = b""                         # skipped, below
                    pool.submit(
                        _save_picture, data,
                        os.path.join(output_dir, IMAGE_DIR[0], *rel.split("/")),
                        done=partial(picture_done, rel=rel, entry=entry, n=i + 1))
                    continue
                rel = "/".join(VIDEO_DIR[1:] + sub) + "/" + source
                out = os.path.join(output_dir, VIDEO_DIR[0], *rel.split("/"))
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with open(out + ".part", "wb") as f:
                    off, left = e.offset, e.size
                    while left:
                        b = read(off, min(left, 4 << 20))
                        if not b:
                            break
                        f.write(b)
                        off += len(b)
                        left -= len(b)
                os.replace(out + ".part", out)
                feed.landed(VIDEO_DIR[0] + "/" + rel, final=True)
                vid_rows.append((rel, card_path, entry))
                n_vid += 1
                progress(i + 1, total, "Godot %d/%d" % (i + 1, total))
        if skipped:
            log("Godot pack %s: %d texture(s) are not pictures PAD can "
                "rebuild (GPU-compressed), left out." % (card_path, skipped),
                "info")
    _write_manifest(output_dir, IMAGE_DIR, img_rows,
                    "# images/<file>\tpack on the card\tits entry\twidth\theight")
    _write_manifest(output_dir, VIDEO_DIR, vid_rows,
                    "# video/<file>\tpack on the card\tits entry")
    if n_img or n_vid:
        log("Extracted the Godot game's %d picture(s) and %d clip(s) "
            "(images/godot, video/godot)." % (n_img, n_vid), "success")
    return n_img, n_vid


def _write_manifest(output_dir, where, rows, header):
    path = os.path.join(output_dir, *where, MANIFEST)
    if not rows:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(header + "\n")
        for r in rows:
            f.write("\t".join(str(c) for c in r) + "\n")


def read_manifest(assets_dir, where):
    """The rows of a Godot manifest: ``[(rel under images/ or video/, pack,
    entry), ...]``."""
    path = os.path.join(assets_dir, *where, MANIFEST)
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\r\n")
                if not line or line.startswith("#"):
                    continue
                cols = line.split("\t")
                if len(cols) >= 3:
                    out.append((cols[0], cols[1], cols[2]))
    except OSError:
        pass
    return out


def changed(assets_dir, baseline):
    """``{pack card path: [(kind, entry, file), ...]}`` for the project's
    Godot pictures and clips that differ from the Extract baseline."""
    from .engine import _scan_md5
    out = {}
    for kind, where in (("img", IMAGE_DIR), ("vid", VIDEO_DIR)):
        for rel, pack, entry in read_manifest(assets_dir, where):
            path = os.path.join(assets_dir, where[0], *rel.split("/"))
            if not os.path.isfile(path):
                continue
            base = baseline.get(where[0] + "/" + rel)
            if base is not None and _scan_md5(assets_dir, path) == base:
                continue
            out.setdefault(pack, []).append((kind, entry, path))
    return out


class Plan:
    def __init__(self):
        self.jobs = []          # [(card path relative, staged pack)]
        self.n_image = 0
        self.n_video = 0
        self.n_project = 0      # PAD-2090: Godot project files written


def plan_write(assets_dir, reader, baseline, work_dir, log, cancel=None,
               progress=None, fast=False):
    """The rebuilt packs a Write puts onto the card, or ``None`` when no
    Godot picture, clip or project file changed.  *progress* ``(done, total,
    text)`` while the pictures are encoded; *fast* (PAD-2166, an emulator
    set): the quicker lossless WebP settings."""
    from . import godot_textures as T
    from . import spike3_godot_project as GP
    from .engine import _scan_md5
    from .spike3_extract import _node_at
    cancel = cancel or (lambda: False)
    todo = changed(assets_dir, baseline)
    proj = GP.changed(assets_dir, baseline)
    if not todo and not proj:
        return None
    plan = Plan()
    os.makedirs(work_dir, exist_ok=True)
    cache_dir = os.path.join(assets_dir, T.CACHE_DIR)
    for card_path in sorted(set(todo) | set(proj)):
        items = todo.get(card_path, [])
        node = _node_at(reader, card_path)
        if node is None:
            raise G.PckError("the card has no %s" % card_path)
        read = node_reader(reader, node)
        pack = G.parse(read)
        subs, adds, source = {}, {}, {}
        for kind, entry, path in items:
            if cancel():
                return None
            e = pack.by_path.get(entry)
            if e is None:
                raise G.PckError("%s has no %s" % (card_path, entry))
            if kind == "img":
                # PAD-2166: encoded below, once it is known to go in
                subs[entry] = T.Job(path, entry,
                                    orig=lambda e=e: read(e.offset, e.size),
                                    orig_md5=e.md5)
                plan.n_image += 1
            else:
                with open(path, "rb") as f:
                    subs[entry] = f.read()
                plan.n_video += 1
            source[entry] = path
        what = []
        if card_path in proj:
            # PAD-2090: the Godot project's changed files
            pdir, engine, pitems = proj[card_path]
            b = GP.build(pack, read, pdir, engine, pitems,
                         os.path.join(work_dir, "project_%d" % len(plan.jobs)),
                         log, cancel=cancel, lazy=True,
                         cache_dir=os.path.join(assets_dir, T.CONVERT_DIR))
            if b is None:
                return None
            same = 0
            for entry, data in b.subs.items():
                old = source.get(entry)
                if old is not None:
                    if _scan_md5(assets_dir, old) == _scan_md5(
                            assets_dir, b.source[entry]) is not None:
                        same += 1        # PAD-2166: the same picture both places
                        continue
                    newer = _mtime(b.source[entry]) >= _mtime(old)
                    log("Godot pack %s: %s was changed both in %s and in %s; "
                        "the newer one (%s) goes in." % (
                            card_path, entry, _rel(assets_dir, old),
                            _rel(assets_dir, b.source[entry]),
                            _rel(assets_dir, b.source[entry] if newer else old)),
                        "warning")
                    if not newer:
                        continue
                subs[entry] = data
            if same:
                log("Godot pack %s: %d file(s) are the same in %s and in the "
                    "Godot project; each goes in once." % (
                        card_path, same, "/".join(IMAGE_DIR)),
                    "info")
            adds.update(b.adds)
            n = b.n_script + b.n_scene + b.n_picture + b.n_other
            plan.n_project += n
            what.append("%d project file(s)%s" % (
                n, (" (%d new)" % b.n_new) if b.n_new else ""))
            if not subs and not adds:
                continue
        resized = _encode(subs, adds, card_path, assets_dir, cache_dir, fast,
                          log, progress, cancel)
        if resized is None:
            return None
        if items:
            what.insert(0, "%d changed picture(s) and clip(s)" % len(items))
        staged = os.path.join(work_dir, "godot_%d_%s" % (
            len(plan.jobs), os.path.basename(card_path)))
        with open(staged, "wb") as f:
            G.rewrite(pack, read, f, subs, adds=adds or None)
        log("Godot pack %s rebuilt with %s%s." % (
            card_path, " and ".join(what),
            (" (%d picture(s) scaled to the size of the one they replace)"
             % resized) if resized else ""), "info")
        plan.jobs.append((card_path.lstrip("/"), staged))
    return plan if plan.jobs else None


def _encode(subs, adds, card_path, assets_dir, cache_dir, fast, log, progress,
            cancel):
    """Encode the pictures (:class:`.godot_textures.Job`) among *subs* and
    *adds* in place (PAD-2166): the unchanged ones read back from the cache, the
    rest on a pool of threads.  The number scaled to their texture's size, or
    ``None`` when canceled."""
    from . import godot_textures as T
    from .engine import _scan_md5
    jobs = [v for d in (subs, adds) for v in d.values() if isinstance(v, T.Job)]
    if not jobs:
        return 0
    for j in jobs:
        j.name = card_path + "|" + j.name
        j.src_md5 = _scan_md5(assets_dir, j.path)
    total = len(jobs)
    t0 = time.monotonic()

    def tick(done, _total):
        if progress:
            reused = sum(1 for j in jobs if j.reused)
            progress(done, total, "Encoding the Godot game's pictures: %d of %d%s"
                     % (done, total, (" (%d unchanged, reused)" % reused)
                        if reused else ""))

    tick(0, total)
    if not T.encode(jobs, fast=fast, cache_dir=cache_dir, progress=tick,
                    cancel=cancel):
        return None
    reused = sum(1 for j in jobs if j.reused)
    log("Godot pack %s: %d picture(s) encoded, %d unchanged since the last "
        "build and reused (%.1f s)." % (card_path, total - reused, reused,
                                        time.monotonic() - t0), "info")
    for d in (subs, adds):
        for k, v in d.items():
            if isinstance(v, T.Job):
                d[k] = v.data
    return sum(1 for j in jobs if j.resized and j.orig is not None)


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _rel(assets_dir, path):
    return os.path.relpath(path, assets_dir).replace(os.sep, "/")
