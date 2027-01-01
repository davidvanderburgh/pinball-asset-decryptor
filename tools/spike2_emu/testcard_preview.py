#!/usr/bin/env python3
"""The files and settings of a TEST CARD's menu, for the live preview on the app's Test card tab
(PAD-2726).  Run by testcard_preview.sh, which then runs the menu over them.

The same code a card build uses makes them: selectmedia's ``_prepare_test`` for each item, and
mkmulticard's / mks3multi's images.conf.  ONE DIFFERENCE: a video goes as frames (``.padv``) on
both machines.  A Spike 2 card hands its clips to the machine's video chip, which a PC has not
got; the menu draws frames itself, pixel for pixel, with the same caption and overlay.

An item is converted once: what was made from it is kept in --kept, by its content, until it has
been off the list for KEEP_DAYS.
"""
import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "spike3_emu")]

import mkmulticard as mkc  # noqa: E402
import selectmedia as sm  # noqa: E402

SCREENS = {"s2": (1360, 768), "s3": (1920, 1080)}
KEEP_DAYS = 2
#: raised when what an item is made into changes
VERSION = 1


def say(text):
    print("[tcpreview] " + text, flush=True)


def item_key(path, kind, look, overlay=None):
    """What an item's files are made from: its content, its kind and the screen it is fitted to."""
    h = hashlib.sha1(("%d|%s|%s|%s" % (VERSION, kind, look, os.path.splitext(path)[1].lower())).encode())
    for p in filter(None, (path, overlay)):
        with open(p, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        h.update(b"|")
    return h.hexdigest()[:24]


def make_item(path, kind, home, overlay=None):
    """The item's files in *home* (made in a folder beside it and renamed, so a stopped run leaves
    nothing half made); they are all called test0.*"""
    if os.path.isdir(home):
        os.utime(home)
        return
    part = tempfile.mkdtemp(prefix="part-", dir=os.path.dirname(home))
    work = tempfile.mkdtemp(prefix="work-", dir=os.path.dirname(home))
    try:
        sm._prepare_test(0, path, part, work, log=lambda _m: None, want="video" if kind == "clip" else kind)
        if overlay:
            shutil.copyfile(overlay, os.path.join(part, "test0.pado"))
        try:
            os.rename(part, home)
        except OSError:
            if not os.path.isdir(home):         # another preview made it meanwhile: that one is used
                raise
    finally:
        shutil.rmtree(part, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)


def link(src, dst):
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def place_item(k, home, out, sounds):
    """Item *k*'s files as the menu reads them -> (its file, its sound or None)."""
    name = sound = None
    for f in sorted(os.listdir(home)):
        stem, ext = os.path.splitext(f)
        if stem != "test0" or ext not in (".png", ".gif", ".padv", ".wav", ".pado"):
            continue
        link(os.path.join(home, f), os.path.join(out, "test%d%s" % (k, ext)))
        if ext == ".wav":
            sound = "test%d.wav" % k
            shutil.copyfile(os.path.join(home, f), os.path.join(sounds, sound))
        elif ext != ".pado":
            name = "test%d%s" % (k, ext)
    return (name, sound) if name else (sound, None)


def prune(kept, used, now=None):
    now = time.time() if now is None else now
    for n in os.listdir(kept):
        p = os.path.join(kept, n)
        if n not in used and now - os.path.getmtime(p) > KEEP_DAYS * 86400:
            shutil.rmtree(p, ignore_errors=True)


def conf_text(look, tests):
    """images.conf as the card of that machine has it, its files beside it (no test_dir)."""
    if look == "s3":
        import mks3multi
        return mks3multi.testcard_conf({"rows": [], "volume": None, "tests": tests}, None)
    return mkc.render_images_conf([mkc.TESTCARD_DEVICE], [mkc.TESTCARD_TITLE], [mkc.TESTCARD_SUBTITLE], 0, 0,
                                  mkc.SELECT_DIR + "/font.ttf", colours={0: dict(mkc.TESTCARD_NO_CHANGE)},
                                  tests=tests, testcard=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--look", choices=sorted(SCREENS), required=True)
    for name in ("--out", "--kept", "--sounds"):
        ap.add_argument(name, required=True)
    ap.add_argument("--test", action="append", default=[])
    ap.add_argument("--test-overlay", action="append", default=[])
    a = ap.parse_args(argv)
    sm.TEST_PNG_MAX = SCREENS[a.look]
    for d in (a.out, a.kept, a.sounds):
        os.makedirs(d, exist_ok=True)
    overlays = {int(k): p for k, _, p in (s.partition("=") for s in a.test_overlay)}
    items = [sm.parse_test_spec(t) for t in a.test]
    keys = [item_key(path, kind, a.look, overlays.get(k)) for k, (path, _l, kind) in enumerate(items)]
    todo = {}
    for k, key in enumerate(keys):
        todo.setdefault(key, k)
    new = sum(1 for key in todo if not os.path.isdir(os.path.join(a.kept, key)))
    if new:
        say("step Converting %d item%s" % (new, "" if new == 1 else "s"))
    bad = {}

    def one(pair):
        key, k = pair
        path, _label, kind = items[k]
        try:
            make_item(path, kind, os.path.join(a.kept, key), overlays.get(k))
        except Exception as exc:                    # the rest of the list still shows
            bad[key] = str(exc)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(one, todo.items()))
    tests = []
    for k, (path, label, kind) in enumerate(items):
        if keys[k] in bad:
            say("left out %s: %s" % (label, bad[keys[k]]))
            continue
        name, sound = place_item(k, os.path.join(a.kept, keys[k]), a.out, a.sounds)
        shown = "layered" if k in overlays else "video" if kind == "clip" else kind
        tests.append((name, label, shown, sound))
    with open(os.path.join(a.out, "images.conf"), "w", encoding="utf-8", newline="\n") as f:
        f.write(conf_text(a.look, tests))
    prune(a.kept, set(keys))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except sm.Refused as e:
        print("[tcpreview] error: %s" % e)
        sys.exit(1)
