"""Converting a picked sound, clip or picture before the build asks for it
(PAD-2278).

A Write starts by staging every pick: each is converted to its slot's format
over the slot's file in the project (``stage_replacements`` of
:mod:`.audio_slots`, :mod:`.video_slots` and :mod:`.image_slots`), and what was
converted before is kept, by a recipe of everything that decides the result.
The app is idle between a pick and the build, so:

* :func:`run` makes the same conversions, with the same converters, into a
  store inside the project's ``.write_cache`` folder.  The project's own files
  are not touched, so the change filters, Undo and Revert see nothing.
* :func:`adopt`, just before the staging, moves each one that is ready over
  its slot and records its recipe.  The staging then keeps it, exactly as it
  keeps a clip from an earlier build.

The recipe is the only key: a pick, a setting or a stock file that changed has
another one, and a result nobody asks for is never used.  Whatever is missing
or does not add up is converted by the staging, as before.
"""

import json
import logging
import os
import shutil
from dataclasses import dataclass, replace
from typing import Callable, Optional

from . import background, sharpen, staged_originals

log = logging.getLogger(__name__)

STORE = os.path.join(".write_cache", "ready")
KINDS = ("image", "audio", "video")     # the quick ones first
#: never fill a drive below this
MIN_FREE = 2 << 30


class Store:
    """The conversions of one kind that wait for a build: ``<recipe><ext>``
    and ``<recipe>.json`` (its size and modification time, written after it,
    so a file cut short has none)."""

    def __init__(self, assets_dir, kind):
        self.folder = os.path.join(assets_dir, STORE, kind)

    def _note(self, recipe):
        return os.path.join(self.folder, recipe + ".json")

    def path(self, recipe, ext):
        """The finished conversion of *recipe*, or None."""
        path = os.path.join(self.folder, recipe + ext)
        try:
            with open(self._note(recipe), encoding="utf-8") as f:
                note = json.load(f)
            st = os.stat(path)
            if (note["size"], note["mtime_ns"]) == (st.st_size, st.st_mtime_ns):
                return path
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def work_path(self, recipe, ext):
        os.makedirs(self.folder, exist_ok=True)
        return os.path.join(self.folder, "%s.%d.part%s"
                            % (recipe, os.getpid(), ext))

    def put(self, recipe, ext, made):
        from .audio_slots import replace_with_retry
        path = os.path.join(self.folder, recipe + ext)
        self.drop(recipe)
        # a virus scanner may hold a file this new for a moment
        replace_with_retry(made, path)
        st = os.stat(path)
        tmp = self._note(recipe) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"size": st.st_size, "mtime_ns": st.st_mtime_ns}, f)
        replace_with_retry(tmp, self._note(recipe))

    def drop(self, recipe):
        _remove(self._note(recipe))

    def empty(self):
        try:
            with os.scandir(self.folder) as it:
                return next(it, None) is None
        except OSError:
            return True

    def prune(self, wanted):
        """Remove every file that is not one of the *wanted* recipes',
        unfinished ones included."""
        try:
            names = os.listdir(self.folder)
        except OSError:
            return
        for name in names:
            stem, _dot, rest = name.partition(".")
            if stem not in wanted or ".part" in rest or rest.endswith(".tmp"):
                _remove(os.path.join(self.folder, name))


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


@dataclass
class Item:
    """One pick, as the staging would convert it."""
    kind: str
    rel: str
    slot: object
    recipe: str
    cache: object                   # the project's staging cache for the kind
    convert: Callable               # convert(out, cancel_cb) -> (ok, detail)
    plain_copy: Callable = lambda: False    # the staging would only copy it
    sharpens: bool = False          # it is sharpened first (PAD-2290)


class _Pristine:
    """Where each slot's stock file is: its ``.orig/`` snapshot, or, before
    the first staging takes that, the slot's own file while it is still the
    one the extract wrote.  (The snapshot keeps size and modification time,
    so the recipe is the same from either.)"""

    _seen = {}                      # (path, size, mtime) -> md5

    def __init__(self, assets_dir):
        from .checksums import read_baseline_any
        self.assets_dir = assets_dir
        self.baseline = read_baseline_any(assets_dir)

    def __call__(self, slot):
        snap = staged_originals.snapshot_path(self.assets_dir, slot.rel_path)
        if snap:
            return snap
        want = self.baseline.get(slot.rel_path)
        try:
            if want is not None and self._md5(slot.abs_path) != want:
                return None         # changed by hand: the staging decides
        except OSError:
            return None
        return slot.abs_path if os.path.isfile(slot.abs_path) else None

    @classmethod
    def _md5(cls, path):
        from .checksums import md5_file
        st = os.stat(path)
        key = (path, st.st_size, st.st_mtime_ns)
        if key not in cls._seen:
            if len(cls._seen) > 20000:
                cls._seen.clear()
            cls._seen[key] = md5_file(path)
        return cls._seen[key]


def _audio_items(assets_dir, staging, _colour, pristine):
    from . import audio_eq, audio_slots as A
    keep_full = frozenset(staging.get("keep_full_rels") or ())
    eqs = staging.get("eq_by_rel") or {}
    levels = staging.get("level_by_rel") or {}
    rule = staging.get("level_rule")
    cache = A.audio_cache(assets_dir)

    for rel, rep, slot in _picks(staging):
        orig = pristine(slot)
        if not orig:
            continue
        trim = bool(staging.get("trim_to_length")) and rel not in keep_full
        eq = audio_eq.compact(eqs.get(rel)) or None
        level = None
        if rule:
            level = {"how": rule.get("how"),
                     "project": rule.get("project") or 0,
                     "clip": int(levels.get(rel) or 0), "stock": orig}
        recipe = A._audio_recipe(slot, rep, orig, trim, eq, level)
        if not recipe:
            continue

        def convert(out, _cancel, slot=slot, rep=rep, orig=orig, trim=trim,
                    eq=eq, level=level):
            target = replace(A._pristine_slot(slot, orig), abs_path=out)
            if target.info is None:
                return False, "its format could not be read"
            return A.stage_replacement(target, rep, trim_to_length=trim,
                                       eq=eq, level=level)
        yield Item("audio", rel, slot, recipe, cache, convert)


def _video_items(assets_dir, staging, colour, pristine):
    from . import video_slots as V
    colour, chosen, items = V._staging_items(
        staging["slots_by_rel"], staging["assignments"], assets_dir,
        colour=colour)
    overrides = staging.get("asis_overrides") or {}
    lengths = staging.get("length_overrides") or {}
    best = staging.get("best_quality", False)
    cache = V.StagedCache(assets_dir)
    ticked = staging.get("sharpen") or frozenset()

    for rel, rep in items:
        slot = staging["slots_by_rel"][rel]
        # "as is" is a copy, and the game's own clip is not a pick
        if rep == V.STOCK_SOURCE or bool(
                overrides.get(rel, staging.get("no_conversion", False))):
            continue
        orig = pristine(slot)
        if not orig:
            continue
        clip_colour = colour or chosen.get(rel)
        size = (staging.get("sizes") or {}).get(rel)
        sharpens = V._wants_sharpen(ticked, rel, slot, rep, orig, False, size)
        trim, seconds, budget, rate, recipe = V._conversion(
            cache, slot, rep, orig, False, lengths.get(rel),
            staging.get("trim_to_length", False),
            staging.get("pin_byte_size", False), best, clip_colour, size,
            sharpens)
        if not recipe:
            continue

        def target(slot=slot, orig=orig, seconds=seconds, size=size):
            return V.staging_target(slot, orig, seconds, size)

        def convert(out, cancel, target=target, rep=rep, trim=trim,
                    budget=budget, rate=rate, colour=clip_colour,
                    fill=V.fill_kwargs(lengths.get(rel)), sharpens=sharpens):
            return _with_sharpen(assets_dir, sharpens, lambda more: (
                V.stage_replacement(
                    target(), rep, trim_to_length=trim, cancel_cb=cancel,
                    byte_budget=budget, match_bitrate=rate, best_quality=best,
                    colour=colour, out=out, **fill, **more)))

        def plain_copy(target=target, rep=rep, trim=trim, colour=clip_colour):
            return colour is None and V._already_matches(
                target(), rep, os.path.splitext(rep)[1].lower(),
                match_length=trim)
        yield Item("video", rel, slot, recipe, cache, convert, plain_copy,
                   sharpens)


def _with_sharpen(assets_dir, sharpens, stage):
    """``stage(more)``, *more* asking for the AI sharpening (PAD-2290) when
    *sharpens*.  Done plainly instead is no result to keep for later: the
    build tries again, and says why.  Nothing is downloaded for it here."""
    if not sharpens:
        return stage({})
    from .sharpen import Want
    want = Want(assets_dir, fetch=False)
    ok, detail = stage({"sharpen": want})
    return ok and not want.failed, want.failed or detail


def _image_items(assets_dir, staging, colour, pristine):
    from . import colour_profile, image_slots as I
    from .image import detect_image_info
    picks = list(_picks(staging))
    chosen = ({} if colour is not None else colour_profile.asset_map(
        assets_dir, "images", [rel for rel, _rep, _slot in picks]))
    keep_size = staging.get("keep_size") or frozenset()
    cache = I.PictureCache(assets_dir)
    ticked = staging.get("sharpen") or frozenset()

    for rel, rep, slot in picks:
        orig = pristine(slot)
        if not orig:
            continue
        prof = colour or chosen.get(rel)
        sharpens = rel in ticked and I.wants_sharpen(rep, orig,
                                                     rel in keep_size)
        recipe = cache.recipe(rep, orig, rel in keep_size, prof, sharpens)
        if not recipe:
            continue

        def convert(out, cancel, slot=slot, rep=rep, orig=orig, prof=prof,
                    keep=rel in keep_size, sharpens=sharpens):
            return _with_sharpen(assets_dir, sharpens, lambda more: (
                I.stage_replacement(
                    slot, rep, keep_size=keep, colour=prof, cancel_cb=cancel,
                    original_info=detect_image_info(orig), out=out, **more)))
        yield Item("image", rel, slot, recipe, cache, convert,
                   sharpens=sharpens)


def _picks(staging):
    slots = staging["slots_by_rel"]
    for rel, rep in staging["assignments"].items():
        if rep and rel in slots:
            yield rel, rep, slots[rel]


_ITEMS = {"audio": _audio_items, "video": _video_items, "image": _image_items}


def items(kind, assets_dir, staging, colour):
    """An :class:`Item` for each pick in *staging* (the keyword arguments of
    the kind's ``stage_replacements``) whose result can be told beforehand.
    *colour* is the colour profile that staging corrects every file with, or
    None (:func:`project_colour`)."""
    return _ITEMS[kind](assets_dir, staging, colour, _Pristine(assets_dir))


def project_colour(assets_dir, on_display):
    """What :func:`colour_profile.active` answers during a build of
    *assets_dir*, *on_display* saying the game's display is corrected rather
    than its files.  Asked of the project, never of that function: it follows
    an app-wide switch another thread may be holding."""
    if on_display:
        return None
    from . import colour_profile
    prof = colour_profile.for_project(assets_dir)
    return None if prof is None or prof.is_identity() else prof


def run(assets_dir, stagings, colour, cancel_cb, stop_cb=lambda: False,
        scope_cb=None, failed=None, rest=None):
    """Convert what a build of *assets_dir* would convert, one at a time, and
    drop what no build would use any more.  Returns how many were made.

    *stagings*: ``{kind: staging}``, a staging of None meaning there are no
    picks of that kind; a kind left out is not known now and left alone.
    *cancel_cb* is asked between items only, *stop_cb* during a clip's
    conversion too; *scope_cb(item, scope)* is handed the
    :class:`background.Scope` of the item being converted, to stop it at once
    (both None once it is over).  *failed* is a set the caller keeps:
    recipes that did not convert are not tried again.  *rest(seconds)* is
    called after each item with what it took."""
    import time
    failed = set() if failed is None else failed
    made = 0
    for kind in KINDS:
        if kind not in stagings:
            continue
        store = Store(assets_dir, kind)
        staging = stagings[kind]
        if not staging:
            store.prune(())
            continue
        todo, wanted = [], set()
        for item in items(kind, assets_dir, staging, colour):
            if cancel_cb():
                return made
            if item.cache.fresh(item.slot, item.recipe):
                continue            # an earlier build made it
            wanted.add(item.recipe)
            todo.append(item)
        store.prune(wanted)
        for item in todo:
            if cancel_cb():
                return made
            if item.recipe in failed or store.path(item.recipe, item.slot.ext):
                continue
            if item.sharpens and not sharpen.ready():
                continue            # once the tool is there (PAD-2290)
            t0 = time.monotonic()
            done = _convert(item, store, stop_cb, scope_cb)
            if done:
                made += 1
            elif done is False:
                failed.add(item.recipe)
            if rest is not None:
                rest(time.monotonic() - t0)
    return made


def _convert(item, store, stop_cb, scope_cb):
    """True when it is in the store, False when it does not convert here,
    None when it was stopped."""
    out = None
    scope = background.Scope()
    try:
        if shutil.disk_usage(os.path.dirname(item.slot.abs_path)).free < (
                MIN_FREE + 2 * item.slot.size):
            return False
        with scope:
            if scope_cb is not None:
                scope_cb(item, scope)
            if item.plain_copy():
                return False
            out = store.work_path(item.recipe, item.slot.ext)
            ok, detail = item.convert(out, lambda: scope.cancelled
                                      or stop_cb())
        if scope.cancelled or (not ok and stop_cb()):
            return None
        # A program that failed on the way may have left a lesser result
        # that the converter let pass: the build makes that one itself.
        if not ok or scope.failed:
            log.debug("not converted ahead: %s: %s", item.rel, detail)
            return False
        store.put(item.recipe, item.slot.ext, out)
        return True
    except Exception:                                   # noqa: BLE001
        log.debug("converting %s ahead", item.rel, exc_info=True)
        return None if scope.cancelled else False
    finally:
        if scope_cb is not None:
            scope_cb(None, None)
        if out:
            _remove(out)
            _remove(out + ".stage" + item.slot.ext)


def ready(kind, assets_dir, staging, colour):
    """The picks of *staging* that wait converted, as a set of rels."""
    if not staging or not assets_dir:
        return frozenset()
    store = Store(assets_dir, kind)
    if store.empty():
        return frozenset()
    return frozenset(
        i.rel for i in items(kind, assets_dir, staging, colour)
        if store.path(i.recipe, i.slot.ext)
        and not i.cache.fresh(i.slot, i.recipe))


def adopt(kind, assets_dir, staging, colour, cancel_cb=None):
    """Put the conversions that are ready over their slots and record them,
    so the staging that follows keeps them.  Returns how many."""
    if not staging or not assets_dir:
        return 0
    store = Store(assets_dir, kind)
    if store.empty():
        return 0
    from .image_slots import _same_bytes
    n, cache = 0, None
    try:
        source = _Pristine(assets_dir)
        for item in _ITEMS[kind](assets_dir, staging, colour, source):
            if cancel_cb is not None and cancel_cb():
                break
            made = store.path(item.recipe, item.slot.ext)
            if not made or item.cache.fresh(item.slot, item.recipe):
                continue
            staged_originals.snapshot(assets_dir, item.rel,
                                      source.baseline.get(item.rel))
            if not staged_originals.has_snapshot(assets_dir, item.rel):
                continue
            cache = item.cache
            try:
                _put_over(made, item.slot.abs_path,
                          leave_same=kind == "image" and _same_bytes)
            except OSError:
                cache.forget(item.rel)
                continue
            store.drop(item.recipe)
            cache.record(item.slot, item.recipe)
            n += 1
    except Exception:                                   # noqa: BLE001
        log.exception("using the %s conversions made ahead", kind)
    finally:
        if cache is not None:
            cache.save()
    return n


def _put_over(made, dst, leave_same):
    from .audio_slots import replace_with_retry
    if leave_same and leave_same(made, dst):
        _remove(made)               # PAD-509: the same picture stays put
        return
    # dated now, as a conversion made now would be
    os.utime(made)
    replace_with_retry(made, dst)
