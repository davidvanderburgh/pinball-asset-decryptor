"""Baseline checksum generation and reading — shared across plugins.

Each plugin's Extract pipeline calls :func:`generate_checksums` to write
``.checksums.md5`` next to the extracted files.  Write pipelines and
mod-pack export use :func:`read_checksums` to diff against the baseline.
"""

import hashlib
import os
import re

CHECKSUMS_FILE = ".checksums.md5"

# Folders an update delta wrote into after the baseline was taken (Dutch
# Pinball and Pinball Brothers baseline the pristine base, then merge their
# deltas on top): card content the baseline does not list, one ``/``-path a
# line.  Read by :func:`extract_dirs`; a fresh baseline starts it over.
EXTRACT_DIRS_FILE = ".extract_dirs"

# A ``.checksums.md5`` line in md5sum form: "<md5>  <path>" (optionally "*path").
_MD5SUM_LINE = re.compile(r'^([a-f0-9]{32})\s+\*?(.+)$')

# Auto-name output sidecars (callouts.csv / music_titles.csv).  These are
# derived tracking metadata — they have no destination inside the card/ISO
# binary and must never be diffed as a "modified asset".  Excluded both from
# the baseline written here and from the Write "Modified Files Preview".
# The app's own cache sidecars (core.hashcache's ".hashcache.json", core.
# video's ".probecache.json", PAD-797) are named too: dot-files are skipped
# by every walk anyway, but the name says so.
VOICES_FILE = "voices.json"             # core.voice_groups (PAD-2335): who says each callout
VOICE_PRINTS = ".voiceprints.npz"       # what it heard, so another run is quick
TRACKING_SIDECARS = frozenset({"callouts.csv", "music_titles.csv",
                               # core.audio_profile (PAD-2486)
                               "audio_profile.csv",
                               ".hashcache.json", ".probecache.json", ".zipcrc.json",
                               ".picsearch.npz", ".soundsearch.npz",
                               ".film_draft.json",      # core.film_draft (PAD-2468)
                               # core.asset_marks (PAD-2288)
                               ".asset_marks.json",
                               VOICES_FILE, VOICE_PRINTS,
                               # core.translate: it went into the game (PAD-2402)
                               "translation.json"})

# Top-level folders inside a project that hold generated or staged state rather
# than card assets: the build output, the hydrate parking lot, and the copies a
# mod-pack import drops of the files the sender replaced on their card IMAGE
# (``modpack.IMPORTED_CARD_DIR`` — they belong to a .raw, not to this extract).
# Excluded from the baseline below AND pruned by the audio/video/image slot
# scanners, so nothing in them ever lists as a slot the card doesn't have.
# "logs" holds the project's own copy of the log (core.session_log.set_project)
# — written by the app into the project it is working on, so like "build" it is
# ours, not the card's, and must never be baselined, scanned as a slot, or
# packed into a mod pack.
# ".write_cache" holds the Write's encode-result cache (stern engine's
# _AudioBodyCache) — derived from the assets, never an asset itself.
# "Shared pictures" holds the pictures a loaded scene file brings
# (plugins.stern.scene_share.SHARED_DIR): they are the user's picks for the
# card's slots, so listing them as slots of their own flagged them "not on
# this card" (PAD-417).
SHARED_PICTURES_DIR = "Shared pictures"
# "Music mode files" holds the files a mod pack carried for a project's music
# modes (core.modpack, PAD-494): the user's own sounds for the card's slots,
# never slots of their own.
MUSIC_MODE_FILES_DIR = "Music mode files"
# "Random clip files" holds the clips a file of random clips carried
# (plugins.stern.media_share, PAD-553): the user's own clips for the card's
# slots, never slots of their own.
RANDOM_CLIP_FILES_DIR = "Random clip files"
# "Attract files" holds the photos and clips a mod pack carried for a project's
# attract items (core.modpack, PAD-782), never slots of their own.
ATTRACT_FILES_DIR = "Attract files"
# "Team files" holds the files a project took from its team (core.team_sync,
# PAD-1236): the teammates' own picks for the card's slots, never slots of
# their own.
TEAM_FILES_DIR = "Team files"
# ".pad_game" holds what a loaded shared game brought for the app itself (core.
# game_file, PAD-1408): its record and the maker's compiled code modes.
SHARED_GAME_DIR = ".pad_game"
# "Pixel edits" holds the pictures the Images tab's pixel editor saved (webui.
# tabs.pixel_edit, PAD-1547): the user's own pictures for the card's slots,
# never slots of their own.
PIXEL_EDITS_DIR = "Pixel edits"
# "Split songs" holds the vocals and the music "Split vocals and music" made
# (core.stem_split, PAD-2286): the user's own sounds for the card's slots,
# never slots of their own.
SPLIT_SONGS_DIR = "Split songs"
# "Made pictures" holds the pictures made from a description (PAD-2463):
# replacements too, never the game's own.
MADE_PICTURES_DIR = "Made pictures"
# "Made sounds" holds the sounds made from a description (PAD-2710).
MADE_SOUNDS_DIR = "Made sounds"

#: Simon (2026-12-22): the videos, sounds and other files Compare projects brought in from another project
MERGED_FILES_DIR = "Merged files"
# "Voice studio" holds the callouts typed or recorded in the Replace Audio tab
# (core.voice_takes, PAD-2284): the user's own sounds for the card's slots.
VOICE_STUDIO_DIR = "Voice studio"
# "Cut songs" holds the parts of songs "Use part of a song" saved (core.
# song_cut, PAD-2313): the user's own sounds for the card's slots.
CUT_SONGS_DIR = "Cut songs"
# "Mix desk" holds the sounds the mix desk made from several files, and how each was made (core.mix_desk, PAD-2780).
MIX_DESK_DIR = "Mix desk"
# The time machine (core.time_machine, PAD-2343): its copies of the project, and
# the user's own picked files it brought back beside a newer version of them.
TIME_MACHINE_DIR = ".timemachine"
RESTORED_FILES_DIR = "Restored files"
# "Cut clips" holds the parts of clips "Use part of a clip" saved (core.
# clip_cut, PAD-2344): the user's own clips for the card's slots.
CUT_CLIPS_DIR = "Cut clips"
# "Recorded clips" holds what "Record a clip" filmed with a webcam or from the
# screen (core.video_record, PAD-2602); a part of one is in "Cut clips".
RECORDED_CLIPS_DIR = "Recorded clips"
# "Cut outs" holds the pictures and clips "Cut out the subject" saved (core.
# cutout, PAD-2462): the user's own files for the card's slots.
CUTOUTS_DIR = "Cut outs"
# "Moving pictures" holds the clips "Bring a picture to life" made (core.
# still_clip, PAD-2551) and "Make a clip" (core.clip_maker, PAD-2719): the
# user's own clips for the card's slots.
STILL_CLIPS_DIR = "Moving pictures"
# "Cutting room" holds the clips the cutting room joined from parts, and how each was made (core.cutting_room, PAD-2667).
CUTTING_ROOM_DIR = "Cutting room"
# "Clip sounds" holds the sounds taken out of the user's clips (core.clip_track, PAD-2661), put on the
# Audio tab in place of the game's sound for each clip.
CLIP_SOUNDS_DIR = "Clip sounds"
# "Film lines" holds the lines "Draft from a movie" cut for the callouts (core.line_draft, PAD-2654).
FILM_LINES_DIR = "Film lines"
# "Apron cards" holds the two printed cards beside the flippers (core.apron_cards, PAD-2656): never on the game's card.
APRON_DIR = "Apron cards"
# "Translite" holds the backbox art as it goes to the print shop (core.translite, PAD-2713): never on the card either.
TRANSLITE_DIR = "Translite"
# A project kept in source control (core.project_vcs, PAD-2108) holds the
# tool's own folder at its top: never an asset, never baselined or written.
VCS_DIRS = frozenset({".git", ".hg", ".svn"})
#: The project a card or update carried, kept aside until the app has asked about it (core/project_carrier).
FROM_CARD_DIR = ".from_card"

NON_ASSET_DIRS = frozenset({"build", ".hydrate", "card_files", "logs",
                            ".write_cache", SHARED_GAME_DIR, SHARED_PICTURES_DIR, PIXEL_EDITS_DIR,
                            VOICE_STUDIO_DIR,
                            MUSIC_MODE_FILES_DIR, RANDOM_CLIP_FILES_DIR,
                            ATTRACT_FILES_DIR, TEAM_FILES_DIR,
                            SPLIT_SONGS_DIR, MADE_PICTURES_DIR, MADE_SOUNDS_DIR, CUT_SONGS_DIR, MIX_DESK_DIR,
                            CUT_CLIPS_DIR, RECORDED_CLIPS_DIR, CUTOUTS_DIR, STILL_CLIPS_DIR, CUTTING_ROOM_DIR, CLIP_SOUNDS_DIR, FILM_LINES_DIR, APRON_DIR, TRANSLITE_DIR,
                            TIME_MACHINE_DIR,
                            RESTORED_FILES_DIR, MERGED_FILES_DIR, FROM_CARD_DIR}) | VCS_DIRS

def pad_entries_at_root(source_dir, extra=()):
    """Names at the root of *source_dir* that the app put there, not the game:
    :data:`NON_ASSET_DIRS` (and *extra*) always, plus every root dot-entry and
    :data:`TRACKING_SIDECARS` file the Extract baseline doesn't list
    (callouts.csv, voices.json, ``.orig/`` stock snapshots,
    ``.hashcache.json`` ...). A packer that zips the whole project folder
    leaves these out (PAD-2124: an American Pinball build shipped them;
    PAD-2360: callouts.csv shipped inside the game).

    The baseline check keeps a game's own root dotfile in the build.  The
    Text tab's ``text/`` folder (core.text_manifest, PAD-2159) is ours by
    the same test, and also when it holds nothing but the manifest (Extract
    writes it before the baseline, so the baseline lists it)."""
    skips = set(NON_ASSET_DIRS) | set(extra)
    try:
        names = os.listdir(source_dir)
    except OSError:
        return skips
    from .text_manifest import FILENAME as text_manifest_file
    from .text_manifest import RELDIR as text_dir
    ours = [n for n in names if n.startswith(".") or n == text_dir
            or n in TRACKING_SIDECARS]
    if not ours:
        return skips
    shipped = {rel.split("/")[0] for rel in read_baseline_any(source_dir)}
    skips.update(n for n in ours if n not in shipped)
    if text_dir in names:
        try:
            if os.listdir(os.path.join(source_dir, text_dir)) == [
                    text_manifest_file]:
                skips.add(text_dir)
        except OSError:
            pass
    return skips


# What the app keeps in a project folder for itself and no edit lives in, left
# out of the "have the edits moved since the emulator's set was built?" walks
# (the Emulate tab's and the Modes tab's Try it), at the top of the folder:
# the project's log, the build output, the caches (".write_cache", core.
# hashcache's ".hashcache.json", core.video's ".probecache.json") and
# core.history_log's ".history.log".
# PAD-509: the log is written on every line the app logs, so with it in the
# walk no Start ever found its set current, and a Godzilla project with every
# picture color-corrected rebuilt 1,243 files on each one.
FINGERPRINT_SKIP_DIRS = frozenset({"logs", "build", ".write_cache", TIME_MACHINE_DIR})
FINGERPRINT_SKIP_FILES = frozenset({".hashcache.json", ".probecache.json", ".zipcrc.json",
                                    ".history.log",
                                    # core.extract_feed's: an Extract's own notes
                                    ".extracting.json", ".checksums.prev",
                                    # core.team_sync's record of the project's team
                                    ".team_sync.json",
                                    # core.asset_marks: a mark changes nothing a build makes
                                    ".asset_marks.json", ".asset_marks.json.bak",
                                    VOICES_FILE, VOICE_PRINTS, "translation.json"})


def is_other_extract(path):
    """Is the folder *path* an extract of its own (it holds a baseline)?

    Extract Both, pointed at an existing project, drops two whole extracts
    INSIDE it (PAD-211: the 1.27 stock and modded cards under the 1.31
    project).  Their files are another card's: every walk of the outer project
    prunes them, or the Replace tabs list thousands of strays and the Write
    takes each ``idxNNNN.wav`` in there as an edit of the same idx here."""
    return os.path.isfile(os.path.join(path, CHECKSUMS_FILE))


def extract_dirs(folder, baseline=None):
    """The folders of the project *folder* its extract wrote files into:
    every folder that holds a baselined file, and every folder above one
    (``""`` is the project root).  Casefolded ``/``-separated paths.

    ``None`` when the project has no baseline to go by (a folder never
    extracted, or one from before baselines): nothing can be told apart, so
    callers walk everything as before."""
    if baseline is None:
        baseline = read_baseline_any(folder)
    if not baseline:
        return None
    out = {""}
    for rel in list(baseline) + [d + "/-" for d in _noted_dirs(folder)]:
        parts = rel.casefold().split("/")[:-1]
        for i in range(len(parts), 0, -1):
            sub = "/".join(parts[:i])
            if sub in out:
                break
            out.add(sub)
    return out


def _noted_dirs(folder):
    try:
        with open(os.path.join(folder, EXTRACT_DIRS_FILE), "r",
                  encoding="utf-8") as f:
            return [ln.strip().strip("/") for ln in f if ln.strip().strip("/")]
    except OSError:
        return []


def note_extract_files(folder, rels):
    """Record that the extract's own update (a delta merged after the
    baseline) wrote the files *rels* (``/``-paths) into *folder*, so the
    Replace tabs keep listing the folders they are in (:func:`extract_dirs`).
    """
    dirs = {r.replace("\\", "/").strip("/").rsplit("/", 1)[0]
            for r in rels if "/" in r.replace("\\", "/").strip("/")}
    have = set(_noted_dirs(folder))
    new = sorted(dirs - have)
    if not new:
        return
    with open(os.path.join(folder, EXTRACT_DIRS_FILE), "a",
              encoding="utf-8") as f:
        for d in new:
            f.write(d + "\n")


def slot_dir_filter(assets_dir, keep=()):
    """A ``keep(root, name) -> bool`` for the Replace tabs' slot walks
    (core.audio_slots / video_slots / image_slots): which sub-folder *name*
    of the walked folder *root* to descend into.

    Left out: dot-folders (folder state: .orig, .hydrate), the project's own
    generated or staged folders at the top (:data:`NON_ASSET_DIRS`), another
    card's extract inside this one (:func:`is_other_extract`), and (PAD-1193)
    any folder the extract never wrote into: a folder of the user's own
    replacement clips or sounds kept beside the extract listed every file in
    it as a slot "not on this card".  The baseline tells them apart
    (:func:`extract_dirs`); a project without one walks every folder.

    *keep* names top-level folders a plugin's Extract writes but leaves out
    of the baseline on purpose (derived copies the tabs still list), so the
    baseline rule never hides them."""
    base = os.path.normcase(os.path.normpath(assets_dir))
    try:
        ours = extract_dirs(assets_dir)
    except OSError:
        ours = None
    if not isinstance(keep, (list, tuple, set, frozenset)):
        keep = ()                    # a hook that answered nothing usable
    kept_top = {k.casefold() for k in keep if isinstance(k, str)}

    def _keep(root, name):
        if name.startswith("."):
            return False
        at_top = os.path.normcase(os.path.normpath(root)) == base
        if at_top and name in NON_ASSET_DIRS:
            return False
        full = os.path.join(root, name)
        if is_other_extract(full):
            return False
        if ours is None:
            return True
        rel = os.path.relpath(full, assets_dir).replace(os.sep, "/")
        if rel.startswith(".."):
            return True              # a plugin root outside the project
        rel = rel.casefold()
        return rel in ours or rel.split("/", 1)[0] in kept_top

    return _keep


#: how many files the baseline and the change scans hash at once.  MD5 runs
#: outside the GIL, so the threads overlap the reads with the hashing.
#: Measured cold (PAD-1579, 16-core PC under load): 8 threads against 4 took
#: a 4 GB extract of big files on the NVMe from 3.5 s to 2.4 s, 20,000 small
#: files from 7.8 s to 6.4 s and the WSL store (read from Windows) from
#: 3.2 s to 2.9 s, while three 0.5-1.5 GB video folders on a spinning disk
#: read the same within 3% (16 threads started to lose there).  A faster hash
#: (xxh3, BLAKE3) gained no more than these threads do: four threads of MD5
#: already hash 3.5 GB/s, past what the disks deliver, and the scans compare
#: with the MD5s .checksums.md5 holds anyway.
HASH_THREADS = 8

#: one read per MiB: the 64 KiB reads of old cost a Python round trip each
#: (sixteen per MiB) and showed up as the hashing's own overhead on the
#: multi-hundred-MB videos a Stern extract writes
_HASH_BUF = 1 << 20


def md5_file(path):
    h = hashlib.md5()
    buf = bytearray(_HASH_BUF)
    view = memoryview(buf)
    with open(path, "rb", buffering=0) as f:
        while True:
            n = f.readinto(view)
            if not n:
                break
            h.update(view[:n])
    return h.hexdigest()


def _stat_and_md5(abs_path):
    """``(size, mtime_ns, md5)`` of a file: the stat first, so a file that
    changes while it is being hashed is remembered with the OLD stat (and so
    re-hashed next time) rather than with the new one."""
    st = os.stat(abs_path)
    return st.st_size, st.st_mtime_ns, md5_file(abs_path)


def hash_files(abs_paths, cancel=None, threads=None):
    """Yield ``(size, mtime_ns, md5)`` for each of *abs_paths*, IN ORDER, or
    the ``OSError`` that reading it raised, hashing on *threads* threads
    (:data:`HASH_THREADS` when not given; 1 hashes inline, no pool).

    Stops yielding promptly once *cancel()* goes true: the files not started
    yet are dropped, and the ones in flight finish on their own threads.
    """
    cancel = cancel or (lambda: False)
    paths = list(abs_paths)
    if not paths:
        return
    if threads is None:
        threads = HASH_THREADS

    def _one(abs_path):
        if cancel():
            return None
        try:
            return _stat_and_md5(abs_path)
        except OSError as e:
            return e

    if threads <= 1 or len(paths) == 1:
        for abs_path in paths:
            result = _one(abs_path)
            if result is None:
                return
            yield result
        return
    from concurrent.futures import ThreadPoolExecutor
    pool = ThreadPoolExecutor(max_workers=min(threads, len(paths)))
    try:
        for result in pool.map(_one, paths):
            if cancel() or result is None:
                break
            yield result
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def generate_checksums(folder, log_cb=None, progress_cb=None,
                       exclude_dirs=None, cancel=None, known=None):
    """Walk *folder* and write ``.checksums.md5``.  Returns file count.

    Symlinks and unreadable files (broken targets, locked files, OneDrive
    placeholders) are skipped with a warning rather than aborting.

    *exclude_dirs* is an optional iterable of directory names (relative
    to *folder*, with ``/`` separators) to skip entirely.  Used by the
    CGC plugin to keep the derived ``dmd/`` extraction folder out of
    the modding baseline -- those files don't correspond to anything
    inside the eMMC's ext4 partition.

    *cancel* is an optional zero-arg predicate; when it returns True the hashing
    loop stops promptly and returns the partial count, so a cancelled extract
    doesn't grind through hashing a large output before the pipeline notices
    (the caller re-checks cancel afterwards to report the cancellation).  The
    baseline appears whole or not at all: a cancelled one is not written.

    *known* (PAD-2280, :meth:`core.extract_feed.ExtractFeed.known`, taken from
    the folder's running feed when not given) maps a rel path to ``(size,
    mtime_ns, md5, final)`` as the file landed.  One unchanged since is not
    hashed again.  One that did change is hashed as it is now, unless it was
    *final*: then the user edited it while the extract was still running, and
    the md5 it landed with stays its original.
    """
    from . import extract_feed
    if known is None:
        feed = extract_feed.active_feed(folder) or extract_feed.NO_FEED
        feed.all_listed()
        known = feed.known() or {}
    cancel = cancel or (lambda: False)
    # Always exclude the .orig snapshot mirror (core.staged_originals) — it is a
    # backup of edited assets, not part of the card, and must never enter the
    # baseline (else a re-extract would record the snapshots as real files).
    from .staged_originals import ORIG_DIR
    excluded = {d.replace("\\", "/").strip("/")
                for d in (exclude_dirs or ())}
    excluded.add(ORIG_DIR)
    excluded.add(extract_feed.PREV_ORIG_DIR)
    # Batch 19: the project's build output and the hydrate parking lot are
    # generated state living INSIDE the project folder — never assets.  A
    # baselined build image would make every re-extract flag a multi-GB
    # "modified file"; .hydrate/ holds edited files mid-hydrate.  (The walk
    # only skips dot-FILES on its own, so the dot-DIR needs listing too.)
    excluded.update(NON_ASSET_DIRS)
    files = []
    for dirpath, dirnames, filenames in os.walk(folder):
        rel_dir = os.path.relpath(dirpath, folder).replace("\\", "/")
        if rel_dir == ".":
            rel_dir = ""
        # Prune excluded subtrees in-place so os.walk doesn't descend.
        dirnames[:] = [
            d for d in dirnames
            if (f"{rel_dir}/{d}" if rel_dir else d) not in excluded
            and not is_other_extract(os.path.join(dirpath, d))
        ]
        for fn in filenames:
            if fn.startswith("."):
                continue
            if fn in TRACKING_SIDECARS:
                continue
            abs_path = os.path.join(dirpath, fn)
            if os.path.islink(abs_path):
                continue
            rel_path = os.path.relpath(abs_path, folder).replace("\\", "/")
            files.append((rel_path, abs_path))

    # The files are hashed on a few threads and written in walk order, so the
    # baseline reads exactly as the one-at-a-time version wrote it.  Each
    # file's size and mtime go into the hash cache as well (core.hashcache):
    # the first change scan after an extract then costs a stat per file
    # instead of hashing the whole extract a second time.
    from . import hashcache
    out_path = os.path.join(folder, CHECKSUMS_FILE)
    try:
        os.remove(os.path.join(folder, EXTRACT_DIRS_FILE))
    except OSError:
        pass
    skipped = 0
    written = 0
    cache = {}
    edited = []                      # mtimes of files the user changed mid-run
    landed = {}
    for rel_path, abs_path in files:
        ent = known.get(rel_path)
        if ent is None:
            continue
        try:
            st = os.stat(abs_path)
        except OSError:
            continue
        if (st.st_size, st.st_mtime_ns) == tuple(ent[:2]):
            landed[rel_path] = tuple(ent[:3])
        elif ent[3]:
            landed[rel_path] = (None, None, ent[2])
            edited.append(st.st_mtime)
    tmp_path = out_path + ".part"
    with open(tmp_path, "w", encoding="utf-8") as out:
        hashed = hash_files((abs_path for rel, abs_path in files
                             if rel not in landed), cancel)
        results = _in_order(files, landed, hashed, cancel)
        for i, ((rel_path, _abs_path), result) in enumerate(zip(files, results)):
            if isinstance(result, OSError):
                skipped += 1
                if log_cb and skipped <= 5:
                    log_cb(f"  Skipping (cannot read): {rel_path} — {result}",
                           "info")
                elif log_cb and skipped == 6:
                    log_cb("  ... further unreadable files will be skipped silently.",
                           "info")
                continue
            size, mtime_ns, md5 = result
            out.write(f"{rel_path}\t{md5}\n")
            if size is not None:     # else: edited since, so not these bytes
                cache[rel_path] = [size, mtime_ns, md5]
            written += 1
            if progress_cb:
                progress_cb(i + 1, len(files), rel_path)
    if cancel():
        os.remove(tmp_path)
        return written
    os.replace(tmp_path, out_path)
    if edited:
        # all_changed(quick=True) takes a file no newer than the baseline as
        # untouched, so the baseline is dated before the first of these edits
        when = min(edited) - 1
        os.utime(out_path, (when, when))
    if cache:
        hashcache.save(folder, cache)

    if log_cb:
        if skipped:
            log_cb(f"Checksums written for {written} file(s); skipped {skipped} "
                   f"unreadable.", "success")
        else:
            log_cb(f"Checksums written for {written} file(s).", "success")
    return written


def _in_order(files, landed, hashed, cancel):
    """The hashes for *files*, in their order: the *landed* ones as they are,
    the rest from the *hashed* generator."""
    for rel, _abs_path in files:
        if cancel():
            return
        got = landed.get(rel)
        if got is None:
            got = next(hashed, None)
            if got is None:
                return
        yield got


def read_checksums(folder):
    """Read ``.checksums.md5`` from *folder*.  Returns {rel_path: md5}."""
    path = os.path.join(folder, CHECKSUMS_FILE)
    baseline = {}
    if not os.path.isfile(path):
        return baseline
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n").rstrip("\r")
            if "\t" in line:
                rel, md5 = line.rsplit("\t", 1)
                baseline[rel] = md5
    return baseline


def read_baseline_any(folder):
    """Read ``.checksums.md5`` in *either* on-disk flavour → ``{rel: md5}``.

    Two plugins write the baseline differently:
      * JJP / md5sum style — ``"<md5>  <path>"`` (md5 first);
      * BOF / Stern style  — ``"<path>\\t<md5>"``  (path first).
    :func:`read_checksums` only parses the tab form; this robust superset
    detects per-line, so a single helper can diff any plugin's folder.  Paths
    are normalised to forward slashes with any leading ``./`` stripped.

    While an Extract is still writing the folder it is what has landed so far
    (PAD-2280, :mod:`core.extract_feed`).
    """
    path = os.path.join(folder, CHECKSUMS_FILE)
    if not os.path.isfile(path):
        from .extract_feed import active_feed
        feed = active_feed(folder)
        return feed.baseline() if feed is not None else {}
    return parse_baseline(path)


def parse_baseline(path):
    """The baseline file *path*, in either flavour, as ``{rel: md5}``."""
    baseline = {}
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            m = _MD5SUM_LINE.match(line)
            if m:
                md5_val, rel = m.group(1), m.group(2)
            elif "\t" in line:
                rel, md5_val = line.rsplit("\t", 1)
                md5_val = md5_val.strip()
                if not re.fullmatch(r'[a-f0-9]{32}', md5_val):
                    continue
            else:
                continue
            if rel.startswith("./"):
                rel = rel[2:]
            baseline[rel.replace("\\", "/")] = md5_val
    return baseline


def rename_in_baseline(folder, renames):
    """Re-point baseline entries for files that were *moved* (not edited).

    *renames* maps ``old_rel -> new_rel`` (``/``-separated).  A rename preserves
    the bytes, so the md5 carries over unchanged — we just move the key.  Used by
    the Auto-name step (transcribe / music-ID), which renames
    ``audio/idxNNNN.wav`` to ``audio/idxNNNN - Title.wav`` *after* the Extract
    baseline was written (the rename pipeline is chained after the Extract that
    emits ``.checksums.md5``).  Without this re-point the renamed file's new path
    is absent from the baseline, so the Replace-tab change-scan flags every
    auto-named track as "changed on disk" even though nothing was edited.

    Returns the number of entries moved.  No-op (returns 0) when there's no
    baseline file or none of the *old_rel* keys are present.
    """
    if not renames:
        return 0
    path = os.path.join(folder, CHECKSUMS_FILE)
    if not os.path.isfile(path):
        return 0
    baseline = read_baseline_any(folder)
    moved = 0
    for old_rel, new_rel in renames.items():
        old_rel = old_rel.replace("\\", "/")
        new_rel = new_rel.replace("\\", "/")
        if old_rel == new_rel or old_rel not in baseline:
            continue
        baseline[new_rel] = baseline.pop(old_rel)
        moved += 1
    if not moved:
        return 0
    with open(path, "w", encoding="utf-8") as out:
        for rel, md5 in baseline.items():
            out.write(f"{rel}\t{md5}\n")
    return moved


def changed_rels(folder, rels, baseline=None):
    """Return the subset of *rels* whose current bytes differ from the baseline.

    *rels* is an iterable of ``/``-separated paths relative to *folder* (e.g. the
    Replace tab's slot paths).  A rel that's missing from the baseline is treated
    as changed (a brand-new / un-baselined file).  Unreadable files are reported
    as changed rather than silently clean.  *baseline* defaults to
    :func:`read_baseline_any`.
    """
    if baseline is None:
        baseline = read_baseline_any(folder)
    # Shared size+mtime MD5 cache (see core.hashcache): unchanged files skip
    # the re-hash, which is most of a Replace tab's changed-marks pass.
    from . import hashcache
    hcache = hashcache.load(folder)
    out = set()
    for rel in rels:
        abs_path = os.path.join(folder, *rel.split("/"))
        base = baseline.get(rel)
        cur = hashcache.md5_for(abs_path, rel, hcache)
        if cur is None or base is None or cur != base:
            out.add(rel)
    hashcache.save(folder, hcache)
    return out


def all_changed(folder, baseline=None, progress=None, cancel=None, quick=False):
    """Every *baselined* rel under *folder* whose bytes now differ — the set the
    Write build repacks, and so the set "Revert all changes" restores.

    Only files present in the baseline are checked (a brand-new file has no
    original to revert to), and the ``.orig`` snapshot mirror is excluded.
    *progress(current, total)* and *cancel()* (stop early) are optional — the
    walk hashes potentially many files, so callers run it off the UI thread.

    *quick* enables an mtime fast-path for the revert "anything left to restore?"
    scan: :func:`generate_checksums` writes ``.checksums.md5`` LAST, so a pristine
    extracted asset always has ``mtime <= checksums-file mtime``.  Any file at or
    below that mtime is taken as unchanged and skipped without hashing — turning a
    multi-GB re-hash (slow over a network share) into cheap ``stat`` calls.  A
    real post-extract edit always bumps the file's mtime past the baseline, so the
    fast-path can't miss one; only files modified after extract get hashed.  Off by
    default (the Write build keeps the exact byte-for-byte scan).
    """
    if baseline is None:
        baseline = read_baseline_any(folder)
    cancel = cancel or (lambda: False)
    skip_mtime = None
    if quick:
        try:
            skip_mtime = int(os.path.getmtime(os.path.join(folder, CHECKSUMS_FILE)))
        except OSError:
            skip_mtime = None        # no baseline file → fall back to full hash
    # ".orig/" is the snapshot mirror (core.staged_originals); never in a fresh
    # baseline, but filter defensively so a stale entry can't sneak in.
    rels = [r for r in baseline if not r.startswith(".orig/")]
    out = set()
    total = len(rels)
    # 1. a stat per file: the quick mtime fast-path, then the size+mtime hash
    #    cache (core.hashcache, seeded by generate_checksums) answers for
    #    every file untouched since it was last hashed
    from . import hashcache
    hcache = hashcache.load(folder)
    todo = []                        # (index, rel, abs_path) still to hash
    for i, rel in enumerate(rels):
        if cancel():
            break
        abs_path = os.path.join(folder, *rel.split("/"))
        try:
            st = os.stat(abs_path)
        except OSError:
            # Missing/unreadable now but present at extract — treat as changed so
            # the caller can try to restore it.
            out.add(rel)
            continue
        if skip_mtime is not None and int(st.st_mtime) <= skip_mtime:
            continue                 # untouched since extract — pristine, skip hash
        ent = hcache.get(rel)
        if ent and ent[0] == st.st_size and ent[1] == st.st_mtime_ns:
            if ent[2] != baseline[rel]:
                out.add(rel)
            continue
        todo.append((i, rel, abs_path))
    # 2. the rest are hashed on a few threads, in baseline order
    dirty = False
    if todo and not cancel():
        results = hash_files((abs_path for _i, _rel, abs_path in todo), cancel)
        for (i, rel, _abs_path), result in zip(todo, results):
            if progress:
                progress(i, total)
            if isinstance(result, OSError):
                out.add(rel)
                continue
            size, mtime_ns, md5 = result
            hcache[rel] = [size, mtime_ns, md5]
            dirty = True
            if md5 != baseline[rel]:
                out.add(rel)
    if dirty and not os.environ.get("PAD_UI_CAPTURE"):
        hashcache.save(folder, hcache)
    if progress:
        progress(total, total)
    return out


def modified_files(folder, baseline, plan=None, progress=None, cancel=None,
                   unreadable=None):
    """The rels of *baseline* (``{rel: md5}``) whose bytes under *folder* now
    differ, in baseline order: a Write's own change scan (PAD-2647).

    Only the files whose size or modified time moved since they were last
    hashed are read (:mod:`core.hashcache`, which an extract fills); the rest
    cost a stat each.  Unlike :func:`all_changed`, a file that is gone is left
    out, and one that can't be read raises its ``OSError``: a build must not
    go on without knowing.

    *plan(to_read, total)* is told once how many files have to be read, before
    the first is.  *progress(done, to_read, changed)* follows the reading.
    With *cancel()* true the answer is cut short, so the caller checks for it;
    what was hashed until then is remembered.

    *unreadable(path)* is asked for the content of a file that could not be
    read: it tries longer and returns it, or raises its own error.
    """
    from . import hashcache
    cancel = cancel or (lambda: False)
    hcache = hashcache.load(folder)
    now = {}                         # rel -> md5
    todo = []                        # (rel, abs_path) still to read
    for rel in baseline:
        if cancel():
            return []
        abs_path = os.path.join(folder, *rel.split("/"))
        if not os.path.isfile(abs_path):
            continue
        st = os.stat(abs_path)
        ent = hcache.get(rel)
        if ent and ent[0] == st.st_size and ent[1] == st.st_mtime_ns:
            now[rel] = ent[2]
        else:
            todo.append((rel, abs_path))
    if plan:
        plan(len(todo), len(now) + len(todo))
    changed = sum(1 for rel, md5 in now.items() if md5 != baseline[rel])
    try:
        results = hash_files((abs_path for _rel, abs_path in todo), cancel)
        for i, ((rel, abs_path), result) in enumerate(zip(todo, results)):
            if isinstance(result, OSError):
                if not unreadable:
                    raise result
                st = os.stat(abs_path)
                result = (st.st_size, st.st_mtime_ns,
                          hashlib.md5(unreadable(abs_path)).hexdigest())
            hcache[rel] = list(result)
            now[rel] = result[2]
            changed += result[2] != baseline[rel]
            if progress:
                progress(i + 1, len(todo), changed)
    finally:
        if todo and not os.environ.get("PAD_UI_CAPTURE"):
            hashcache.save(folder, hcache)
    return [rel for rel in baseline if rel in now and now[rel] != baseline[rel]]
