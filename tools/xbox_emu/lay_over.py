#!/usr/bin/env python3
"""lay_over.py STOCK PROJECT [SLOT [FOLDER]] - the open project's changes over the unpacked stock game (PAD-2770).  Root.

STOCK is a game a rig keeps unpacked, PROJECT the folder the app made (core/lay_over.py: manifest.json and the small
files).  Makes STOCK~project<SLOT> beside it: every file a hard link to the stock one, the changed ones files of their
own.  Takes a second, and next to no room.  FOLDER: STOCK is only this folder of the update; the rest is left out.

The stock game is never written to.  A link shares its bytes with the stock file, so nothing here opens one for
writing: a changed file is written under another name and renamed over the link.

Prints `project progress N` and `build=<the folder>`.  Exit 0, or 16 with the reason.
"""
import json
import os
import shutil
import sys
import time

MARK = "~project"
#: the rigs' own notes at the top of a kept game.  Files of their own in the copy: a run stamps some of them.
NOTES = ("used", ".used", "source", "src", "src_key", "stamp", "md5", "pkg", "launcher", "machine_dir", ".complete",
         ".pad_source")
#: Windows has no such choice (the DMD games' emulator, tools/pinheck_emu, runs there)
LINK = {"follow_symlinks": False} if os.link in os.supports_follow_symlinks else {}
#: never carried over: a Write would take the copy for the stock game by it (BoF)
NOT_OURS = (".pad_id", ".pad_source", "src_key")
#: what the app calls the project as it was laid over; the next start uses this copy again while it is the same
KEY = ".pad_project"


class Refused(Exception):
    pass


def inside(rel):
    parts = rel.split("/")
    if rel.startswith("/") or ".." in parts or "" in parts:
        raise Refused("not a path in the game: %r" % rel)
    return rel


def write_new(dst, src, mode):
    """*src*'s bytes as *dst*, which may be a link to a stock file: made beside it, then renamed over it."""
    tmp = dst + ".pad-new"
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    shutil.copyfile(src, tmp)
    os.chmod(tmp, mode)
    os.replace(tmp, dst)


def make_way(root, rel):
    """The folders above *rel*; a file in the way of one goes."""
    at = root
    for part in rel.split("/")[:-1]:
        at = os.path.join(at, part)
        if os.path.islink(at) or (os.path.lexists(at) and not os.path.isdir(at)):
            os.unlink(at)
        if not os.path.isdir(at):
            os.mkdir(at, 0o755)


def drop(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.unlink(path)


def link_tree(src, dst):
    """*src* as *dst*, every file a hard link (``cp -al``)."""
    st = os.stat(src)
    os.mkdir(dst, st.st_mode & 0o7777)
    if hasattr(os, "chown"):
        os.chown(dst, st.st_uid, st.st_gid)
    with os.scandir(src) as it:
        for e in it:
            to = os.path.join(dst, e.name)
            if e.is_dir(follow_symlinks=False):
                link_tree(e.path, to)
            else:
                os.link(e.path, to, **LINK)
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))


def take_tree(tree, stock, part):
    """*tree*, a whole game the app made in this Linux, as *part*: with our own notes and drawings of *stock*."""
    os.chmod(tree, 0o755)
    for top, dirs, files in os.walk(tree):
        for n in dirs + files:
            p = os.path.join(top, n)
            if not os.path.islink(p):
                mode = os.stat(p).st_mode & 0o7777
                os.chmod(p, mode | 0o444 | (0o111 if n in dirs else 0))
    for e in os.scandir(stock):
        if e.is_file(follow_symlinks=False) and e.name not in NOT_OURS \
                and not os.path.lexists(os.path.join(tree, e.name)):
            shutil.copy2(e.path, os.path.join(tree, e.name))
    shutil.move(tree, part)             # a rename: both are in /var/tmp


def beneath(man, folder):
    """The manifest's rows inside *folder*, named from there."""
    folder = folder.strip("/") + "/"
    return ([[r[0][len(folder):]] + r[1:] for r in man["put"] if r[0].startswith(folder)],
            [r[len(folder):] for r in man["remove"] if r.startswith(folder)])


def lay_over(stock, project, slot="", say=print, folder=""):
    stock = os.path.realpath(stock)
    with open(os.path.join(project, "manifest.json"), encoding="utf-8") as f:
        man = json.load(f)
    if man.get("version") != 1:
        raise Refused("the app and the emulator are not the same version")
    if folder:
        man["put"], man["remove"] = beneath(man, folder)
    if MARK in os.path.basename(stock):
        raise Refused("%s is a laid-over game already" % stock)
    build = stock + MARK + slot
    part = build + ".partial"
    drop(part)
    try:
        if man.get("tree"):
            take_tree(man["tree"], stock, part)
        else:
            link_tree(stock, part)
        for name in NOT_OURS:
            drop(os.path.join(part, name))
        drop(os.path.join(part, KEY))
        if man.get("key"):
            with open(os.path.join(part, KEY), "w", encoding="ascii") as f:
                f.write(man["key"])
        for name in NOTES:
            p = os.path.join(part, name)
            if os.path.isfile(p) and not os.path.islink(p) and os.stat(p).st_nlink > 1:
                write_new(p, os.path.join(stock, name), os.stat(p).st_mode & 0o7777)
        for rel in man["remove"]:
            drop(os.path.join(part, inside(rel)))
        todo, last = man["put"], -1
        for n, (rel, src, mode) in enumerate(todo):
            dst = os.path.join(part, inside(rel))
            make_way(part, rel)
            if src is None:
                if not os.path.isdir(dst):
                    drop(dst)
                    os.mkdir(dst)
                os.chmod(dst, mode or 0o755)
                continue
            old = None
            if os.path.isdir(dst) and not os.path.islink(dst):
                shutil.rmtree(dst)
            elif os.path.isfile(dst):
                old = os.stat(dst).st_mode & 0o7777
            write_new(dst, os.path.join(project, src), mode or old or 0o644)
            pct = 100 * (n + 1) // len(todo)
            if pct != last:
                last = pct
                say("project progress %d" % pct)
        now = time.time()
        for name in ("used", ".used", ".complete"):      # the stock game was played too: keep it as long as this one
            if os.path.isfile(os.path.join(stock, name)):
                os.utime(os.path.join(stock, name), (now, now))
        drop(build)
        os.rename(part, build)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    return build


def main(argv):
    if not 3 <= len(argv) <= 5:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        build = lay_over(argv[1], argv[2], argv[3] if len(argv) > 3 else "", lambda s: print(s, flush=True),
                         argv[4] if len(argv) > 4 else "")
    except (Refused, OSError, ValueError, KeyError) as e:
        print("lay_over.py: your project's changes could not be laid over the game: %s" % e, file=sys.stderr)
        return 16
    print("build=%s" % build)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
