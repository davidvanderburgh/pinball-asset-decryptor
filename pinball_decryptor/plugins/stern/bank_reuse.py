"""Keeping a build's sound banks for the next build (PAD-1765).

A Godzilla card with 14 code modes and six music modes carries 31 sound banks
of the modes' own sounds, and encoding them is 22 of a build's 27 minutes.
PAD-1736 kept each finished bank for the next build, under a key of everything
the encode read: the bank's number and the whole staged ``image.bin`` among
it.  One mode more on the card changes ``image.bin``'s end, the banks' numbers,
which stock record 43 other files are copied from and which sounds share 14 of
the banks, so the one change encoded every bank again.

Three things here make one changed mode cost one or two banks:

* :func:`encode_banks` keeps a bank under :func:`bank_own_key`, what the bank
  itself is made of, and derives a bank kept that way again on the build's own
  ``image.bin`` before it is used (the check every encode ends with).
* ``engine._SOUND_PLAN`` gives each file the host record the build before gave
  it (``engine._sound_mode_host``, ``engine._mode_shared_sound``).
* :func:`split_units_kept` keeps the banks' members, and :func:`kept_categories`
  their numbers (PAD-1783), so the sounds' ids stay as they were.

* a sound whose mode was taken out keeps its record in a bank that is otherwise as it was
  (PAD-2459, :class:`LeftWav`): the bank is the last build's, byte for byte, with a record
  nothing plays, instead of one encoded again to be a little smaller.

Nothing here changes what an encode makes."""
import json
import os

from ...core.longpath import ext as _lp
from . import bank_build as BB
from .spike2 import soundbank as SB


# --------------------------------------------------------------------------
# PAD-2459: the sounds of modes no longer in the project
# --------------------------------------------------------------------------
class LeftWav(str):
    """Stands in a bank's ``wavs`` for the file of a sound whose mode is no longer in the
    project: there is no file to encode, only what the last build made the record from (the
    file's checksum, its loop, gain and level reference), which is what the kept bank's key
    needs.  A bank with one is used from the cache or not at all (:class:`LeftBankMiss`)."""

    def __new__(cls, idx, md5, loop, gain, ref):
        self = super().__new__(cls, "a taken out mode's sound, idx %d" % int(idx))
        self.md5, self.loop, self.gain, self.ref = str(md5), bool(loop), gain, ref
        return self


class LeftBankMiss(Exception):
    """A bank kept with a taken out mode's sound in it did not come out of the cache.  Raised
    before anything is encoded: the build is worked out again without those sounds."""


def _made_of(cache, jobs, params, loops, gains, level_refs):
    """``{str(idx): [md5, loop, gain, ref]}``: what each sound of *jobs* was encoded from, for
    a :class:`LeftWav` of a later build.  Only sounds whose gain and reference are plain
    numbers: one matched to another file could not be named without that file."""
    byidx = {p["idx"]: p for p in params}
    out = {}
    for j in jobs:
        refs = BB.own_level_refs(level_refs, j.wavs, byidx)
        for idx, wav in j.wavs.items():
            gain, ref = (gains or {}).get(idx), refs.get(idx)
            if type(gain) not in (int, float, type(None)) or type(ref) not in (int, type(None)):
                continue
            try:
                out[str(int(idx))] = [cache.file_md5(wav), idx in loops, gain, ref]
            except Exception:                           # noqa: BLE001 - not left in later
                pass
    return out


# --------------------------------------------------------------------------
# which sounds share a bank
# --------------------------------------------------------------------------
def unit_ident(unit):
    """What a :class:`.soundbank.BankUnit` is from one build to the next: the
    sound records it holds, in order."""
    return tuple(int(e.idx) for e in unit.edits)


def split_units_kept(units, kept, limit=SB.MAX_BANK_BYTES, stride=SB.DEFAULT_STRIDE,
                     left=None, same=None):
    """:func:`.soundbank.split_units` that keeps the banks of the build before:
    *kept* is that build's banks, each a list of :func:`unit_ident` s.  A unit
    that was in a bank then is in the bank of the same members now, in the same
    order, as long as they still fit *limit* (one that no longer fits is placed
    as a new one).  The units that are new go, biggest first, into a bank this
    build has already changed or made if one has room, else into the kept bank
    with the most room, else into a new bank: so a card with one mode more has
    one or two banks that differ from the last build's, and every other bank is
    byte for byte the file that build encoded.  Packed afresh, one more sound
    moved the biggest-first order along and most banks changed their members.

    PAD-2459: *left* ``{unit_ident: unit}`` are the sounds of modes no longer in the
    project.  One stays where it was only in a bank that is otherwise as it was: every
    other member still there and unchanged (*same* of its sound record's idx), at least one
    of them, and nothing new put in.  A bank that changes anyway drops them."""
    units = list(units)
    by = {}
    for u in units:
        by.setdefault(unit_ident(u), u)
    banks, touched, placed, alone, whole = [], [], set(), [], {}
    for group in kept or ():
        b, was = [], []
        for k in group:
            k = tuple(int(i) for i in k)
            u = by.get(k)
            was.append(u if u is not None else (left or {}).get(k))
            if u is None or k in placed or SB.unit_bytes([u], stride) > limit:
                continue
            if SB.unit_bytes(b + [u], stride) <= limit:
                b.append(u)
                placed.add(k)
        if b:
            if (left and len(was) > len(b) and None not in was
                    and [u for u in was if by.get(unit_ident(u)) is u] == b
                    and SB.unit_bytes(was, stride) <= limit
                    and (same is None or all(same(i) for u in b for i in unit_ident(u)))):
                whole[len(banks)] = was
            banks.append(b)
            touched.append(False)
    rest = [(n, u) for n, u in enumerate(units)
            if unit_ident(u) not in placed or by[unit_ident(u)] is not u]
    for _n, u in sorted(rest, key=lambda nu: (-SB.unit_bytes([nu[1]], stride), nu[0])):
        if SB.unit_bytes([u], stride) > limit:
            alone.append([u])
            continue
        fits = [k for k, b in enumerate(banks) if SB.unit_bytes(b + [u], stride) <= limit]
        if fits:
            # a bank this build changed already, else the kept one with the most room
            k = min(fits, key=lambda k: (not touched[k], SB.unit_bytes(banks[k], stride), k))
            banks[k].append(u)
            touched[k] = True
        else:
            banks.append([u])
            touched.append(True)
    return alone + [b if touched[k] else whole.get(k, b) for k, b in enumerate(banks)]


def split_parts_within(parts, kept, most, split, stride=SB.DEFAULT_STRIDE):
    """PAD-2459: the units of *parts* (packed apart from each other) in at most *most* banks
    with as many of the banks of the build before (*kept*) as that allows, or None when
    there is no such packing with a bank kept.  *split* is ``fn(part, kept)``.

    Kept whole, the banks can come to one more than the card can name, and every bank was
    packed again for it: taking one mode out of a full Heisei card encoded 32 of its 34
    banks.  The smallest are given up instead, their sounds going in with the others."""
    here = {unit_ident(u): SB.unit_bytes([u], stride) for p in parts for u in p}

    def size(group):
        return sum(here.get(tuple(int(i) for i in k), 0) for k in group)
    order = sorted((g for g in kept or () if size(g)), key=size)

    def without(n):
        gone = {id(g) for g in order[:n]}
        some = [g for g in kept if id(g) not in gone]
        return [b for p in parts if p for b in split(p, some)]
    best, lo, hi = None, 1, len(order) - 1
    while lo <= hi:                     # the fewest given up that is few enough banks
        n = (lo + hi) // 2
        got = without(n)
        if len(got) <= most:
            best, hi = got, n - 1
        else:
            lo = n + 1
    return best


def bytes_as_before(banks, kept, stride=SB.DEFAULT_STRIDE):
    """How many bytes of *banks* (lists of units) are banks of the build before as they were."""
    was = {tuple(tuple(int(i) for i in k) for k in g) for g in kept or ()}
    return sum(SB.unit_bytes(b, stride) for b in banks
               if tuple(unit_ident(u) for u in b) in was)


def kept_categories(groups, was, was_cats, free):
    """PAD-1783: the category id (the ``image-scNN.bin`` number) for each bank of
    *groups* (each a list of :func:`unit_ident` s), the one the build before gave
    the bank it shares the most sounds with, or None for a bank to be numbered
    afresh.  *was* / *was_cats* are that build's banks and their ids, side by
    side; *free* says whether an id is still the build's to use.

    A sound's id is its bank's number and its record there, and every mode's
    ``.assets`` and ``sounds.cfg`` name those ids.  Numbered in list order, a
    bank more or less, or a song in a bank of its own changing length (those are
    placed longest first), moved every later bank along one number: a Heisei card
    with one video mode's music changed sent 30 banks of 38 MB and every mode's
    files to the machine again."""
    out = [None] * len(groups)
    if not was or not was_cats or len(was) != len(was_cats):
        return out
    pairs = []
    for gi, g in enumerate(groups):
        mine = {tuple(int(i) for i in u) for u in g}
        for pi, pg in enumerate(was):
            n = len(mine & {tuple(int(i) for i in u) for u in pg})
            if n:
                pairs.append((-n, gi, pi))
    used_g, used_p, used_c = set(), set(), set()
    for _n, gi, pi in sorted(pairs):
        c = int(was_cats[pi])
        if gi in used_g or pi in used_p or c in used_c or not free(c):
            continue
        out[gi] = c
        used_g.add(gi)
        used_p.add(pi)
        used_c.add(c)
    return out


# --------------------------------------------------------------------------
# the kept banks
# --------------------------------------------------------------------------
#: Which of the ``chain`` cache's entries are ``image.bin``'s own sounds.
_IMAGE_SOUNDS = "image.json"


def keep_image_sounds(cache, seen):
    """PAD-2459: keep each of ``image.bin``'s own encodes in *cache* (the build's
    :class:`.engine._ChainBodyCache`; *seen* is what it had used before them) for the next
    build.  A build with nothing changed takes them all as one kept result and asks for none,
    so the prune after it dropped them, and the next build with a bank more or less
    (``image.bin``'s header names the banks) encoded every one again."""
    if cache is None:
        return
    path = _lp(os.path.join(cache.dir, _IMAGE_SOUNDS))
    now = sorted(set(cache.used) - set(seen))
    try:
        if now:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(now, f)
        else:
            with open(path, encoding="utf-8") as f:
                cache.used.update(str(k) for k in json.load(f))
    except (OSError, ValueError, TypeError):
        pass


def bank_own_key(cache, job, params, loops, gains, level_refs):
    """The :class:`.engine._ChainResultCache` key a finished bank is kept under:
    what the bank itself is made of and nothing of the rest of the card.  The
    staged bank's bytes (its records are copies of their hosts' and its bodies
    start as the hosts' own audio), its placements, each sound's file, loop, gain
    and level reference, and the rows of the hosts and of the sounds a level is
    matched to.  Not the bank's category, and not the staged ``image.bin`` beyond
    those rows: :func:`encode_banks` derives a bank kept under this key again on
    the build's own ``image.bin`` before it is used.  None when a file of it
    cannot be read."""
    try:
        from .engine import _ref_key, _wav_ref
        byidx = {p["idx"]: p for p in params}
        sounds, rows = [], set()
        level_refs = BB.own_level_refs(level_refs, job.wavs, byidx)
        for idx in sorted(job.wavs):
            ref = level_refs.get(idx)
            if not _wav_ref(ref) and not isinstance(ref, str) and byidx.get(ref) is not None:
                rows.add(repr(sorted(byidx[ref].items())))
            if byidx.get(idx) is not None:
                rows.add(repr(sorted(byidx[idx].items())))
            ref = _ref_key(ref, cache.file_md5)         # PAD-2063: as-is apart from wav
            sounds.append((idx, cache.file_md5(job.wavs[idx]), idx in loops,
                           (gains or {}).get(idx), ref))
        return cache.key("bank-own", cache.file_md5(job.path), sorted(rows),
                         repr(SB.records(job.places)), sounds)
    except Exception:                                   # noqa: BLE001
        return None


#: Files read side by side: past this the disk is the limit, not the checksum.
_READERS = 6


def _side_by_side(fn, items):
    """``[fn(item), ...]`` in order, on a few threads: reading, writing and
    checksumming a file all run outside the interpreter lock."""
    from ...core import side_by_side
    return side_by_side.each(fn, items, _READERS, "kept-banks")


def _read_ahead(cache, img_path, jobs):
    """Checksum every file the banks' keys are made of side by side (PAD-2276):
    ``image.bin``, the staged banks and their sounds.  Only the time changes:
    :func:`.bank_build.bank_key` asks for the same checksums, by each file's own
    stamp, and one that couldn't be read here is read again there."""
    def one(path):
        try:
            cache.file_md5(path)
        except Exception:                               # noqa: BLE001
            pass                                        # (a LeftWav's is known: no file)
    # the biggest first, so the others go by while it is read
    _side_by_side(one, dict.fromkeys(
        [img_path] + [j.path for j in jobs] + [w for j in jobs for w in j.wavs.values()]))


def _kept_files(cache, own, jobs, which):
    """``{i: result}`` of the jobs *which* whose bank came out of *cache* whole,
    copied to its place side by side (PAD-2276), its checksum checked on the way
    as ever.  Banks kept under one key go one after another: the first may still
    rename that entry from an earlier release's key."""
    groups = {}
    for i in which:
        groups.setdefault(own[i], []).append(i)

    def one(idxs):
        return [(i, cache.get(own[i], file_to=jobs[i].path)) for i in idxs]
    return {i: got for part in _side_by_side(one, groups.values())
            for i, got in part if got is not None}


def encode_banks(gr_path, img_path, jobs, params, np, log, loops=(), gains=None,
                 level_refs=None, progress=None, cancel=None, body_cache=None):
    """``[(rows, revalidate), ...]``: :func:`.bank_build.encode_and_verify` for
    every :class:`.bank_build.BankJob` of *jobs*, in order, each bank an earlier
    build encoded taken as it was and only the rest encoded.

    A bank is kept under :func:`bank_own_key`, and :func:`.bank_build.bank_key`
    (everything, the bank's number and the whole staged ``image.bin`` among it)
    is a small note naming that entry: with the note, the bank is the last
    build's on the very same card and is used as it is (PAD-1736).  With its
    own key alone, the card around it has changed: it is derived again on this
    build's ``image.bin`` under this build's number (:func:`_recheck_banks`)
    and used when every record comes out as it was encoded, else encoded.

    PAD-2459: a bank with a :class:`LeftWav` is one of those or :class:`LeftBankMiss` is
    raised, before any bank is encoded."""
    from . import engine as E
    cache = E._chain_result_cache(body_cache, "banks") if jobs else None
    left = {int(i): w for j in jobs for i, w in j.wavs.items() if isinstance(w, LeftWav)}
    if left:
        if cache is None:
            raise LeftBankMiss("no kept banks here")
        # what they were made from then stands for what this build would make them from
        read = cache.file_md5
        cache.file_md5 = lambda p: p.md5 if isinstance(p, LeftWav) else read(p)
        loops = (set(loops or ()) - set(left)) | {i for i, w in left.items() if w.loop}
        gains, level_refs = dict(gains or {}), dict(level_refs or {})
        for i, w in left.items():
            for d, v in ((gains, w.gain), (level_refs, w.ref)):
                d.pop(i, None)
                if v is not None:
                    d[i] = v
    if cache is None:
        return BB._encode_banks_run(gr_path, img_path, jobs, params, np, log, loops, gains,
                                    level_refs, progress, cancel, body_cache)
    loops = set(loops or ())
    _read_ahead(cache, img_path, jobs)
    keys = [BB.bank_key(cache, gr_path, img_path, j, params, loops, gains, level_refs)
            for j in jobs]
    own = [bank_own_key(cache, j, params, loops, gains, level_refs) for j in jobs]
    out = [None] * len(jobs)
    noted = {}
    for i, k in enumerate(keys):
        note = cache.get(k) if k is not None else None
        # PAD-2063: a note an earlier release kept names the bank's own key as it
        # was then (one of own[i].carried_all); it is written again under today's
        if isinstance(note, dict) and note.get("own") and (
                note.get("own") == own[i] or note.get("own") in
                getattr(own[i], "carried_all", ())):
            noted[i] = note
    for i, got in _kept_files(cache, own, jobs, noted).items():
        out[i] = got
        if noted[i].get("own") != own[i]:
            cache.put(keys[i], {"own": own[i]})
    kept = [i for i, r in enumerate(out) if r is not None]
    if kept:
        log("Sound bank(s) %s: encoded and verified by an earlier build from the same sounds "
            "the same way, and used as they are (%d of %d; no firmware run for them)." % (
                ", ".join(SB.bank_name(jobs[i].cat) for i in kept), len(kept), len(jobs)),
            "info")
    # the banks kept under their own key alone: checked on this image.bin
    cands = {}
    for i, j in enumerate(jobs):
        if out[i] is None and own[i] is not None and keys[i] is not None:
            got = cache.get(own[i], file_to=j.path + ".kept")
            if got is not None:
                cands[i] = got
    if cands:
        rev = (out[kept[0]][1] if kept else None) or BB.known_revalidate(gr_path, img_path)
        good = _recheck_banks(gr_path, img_path, jobs, cands, rev, log, cancel)
        for i in sorted(cands):
            side = jobs[i].path + ".kept"
            if i in good:
                os.replace(_lp(side), _lp(jobs[i].path))
                out[i] = (cands[i][0], cands[i][1] if cands[i][1] is not None else good[i])
                cache.put(keys[i], {"own": own[i]})
            else:
                try:
                    os.remove(_lp(side))
                except OSError:
                    pass
        if good:
            log("Sound bank(s) %s: encoded by an earlier build from the same sounds the same "
                "way. Checked again on this build's image.bin and used as they are (%d of %d)."
                % (", ".join(SB.bank_name(jobs[i].cat) for i in sorted(good)), len(good),
                   len(jobs)), "info")
    todo = [i for i, r in enumerate(out) if r is None]
    miss = [jobs[i].cat for i in todo
            if any(isinstance(w, LeftWav) for w in jobs[i].wavs.values())]
    if miss:
        raise LeftBankMiss(", ".join(SB.bank_name(c) for c in miss))
    if todo:
        # a kept bank's derive settled the firmware's map-revalidation stub: the rest
        # are handed it, so they all go to the workers at once
        done = [i for i, r in enumerate(out) if r is not None]
        rev = out[done[0]][1] if done else None
        got = BB._encode_banks_run(gr_path, img_path, [jobs[i] for i in todo], params, np, log,
                                   loops, gains, level_refs, progress, cancel, body_cache,
                                   revalidate=rev)
        for i, r in zip(todo, got):
            out[i] = r
            if keys[i] is not None and own[i] is not None:
                cache.put(own[i], r, file_from=jobs[i].path)
                cache.put(keys[i], {"own": own[i]})
            elif keys[i] is not None:
                cache.put(keys[i], r, file_from=jobs[i].path)
    cache.prune()
    E._sound_plan_made(cache.base_key, _made_of(cache, jobs, params, loops, gains, level_refs))
    return out


#: The fields of a bank's row that :func:`_recheck_banks` holds a kept bank to: all a
#: derive reads off the finished file.
_ROW_FIELDS = ("idx", "body_off", "length", "scale", "chan", "identity", "key0", "findkey")


def _rows_same(kept, got):
    """Whether a derive's rows *got* are the rows *kept* with a bank, record for
    record: the codec object and key (:func:`.bank_build.verify_bank`'s own check)
    and every other field a derive reads."""
    if len(kept) != len(got):
        return False
    for a, b in zip(kept, got):
        if (a.get("_rawobj") or b"")[:0x20] != (b.get("_rawobj") or b"")[:0x20]:
            return False
        if any(a.get(f) != b.get(f) for f in _ROW_FIELDS):
            return False
    return True


def _recheck_one(task):
    """One bank of :func:`_recheck_banks`: ``(ok, revalidate, why)``."""
    gr_path, img_path, path, cat, rows, rev = task
    from .spike2.category import CatEmu
    try:
        emu = CatEmu(gr_path, img_path)
        try:
            emu.boot()
            got = emu.derive_bank(cat, path, revalidate=rev)
            rev = emu._revalidate
        finally:
            emu.close()
    except Exception as e:                              # noqa: BLE001
        return (False, None, "%s: %s" % (type(e).__name__, e))
    if not _rows_same(rows, got):
        return (False, None, "its records derive differently here")
    return (True, rev, "")


def _recheck_banks(gr_path, img_path, jobs, cands, rev, log, cancel=None):
    """``{i: revalidate}`` for the banks of *cands* (``{job index: (rows,
    revalidate)}``, each kept file at the job's path + ``.kept``) that derive on
    this build's ``image.bin``, under this build's category, the very rows they
    were kept with.  Side by side in workers, one emulator each, as many as
    memory has room for; here one after another when the workers cannot start.
    A bank that does not is left for the encode, with a line saying so."""
    order = sorted(cands)
    tasks = [(gr_path, img_path, jobs[i].path + ".kept", jobs[i].cat, cands[i][0], rev)
             for i in order]
    results = None
    workers = min(len(tasks), max(1, (os.cpu_count() or 2) // 2))
    if workers > 1:
        try:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            from .spike2.parallel import emulator_commit, emulators_that_fit
            per = max(emulator_commit(img_path, t[2]) for t in tasks)
            workers = emulators_that_fit(per, workers)
            if workers > 1:
                with ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn")) as pool:
                    results = list(pool.map(_recheck_one, tasks))
        except Exception:                               # noqa: BLE001
            results = None
    if results is None:
        results = []
        for t in tasks:
            if cancel is not None and cancel():
                raise RuntimeError("cancelled")
            results.append(_recheck_one(t))
    good = {}
    for i, (ok, r, why) in zip(order, results):
        if ok:
            good[i] = r
        else:
            log("Sound bank %s: an earlier build's copy is not used (%s). It is encoded again."
                % (SB.bank_name(jobs[i].cat), why), "info")
    return good
