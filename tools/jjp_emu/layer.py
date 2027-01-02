#!/usr/bin/env python3
"""PAD-2785: the open project's changed files, kept as a layer over the stock game.

The jail's game is the restored ISO, read only, below an overlay (jail.sh).  A Start that plays the app's open project
puts one more folder in between: ``<base>/edits<slot>/tree``, with the files a Write would put in the ISO and nothing
else.  It stays there, so a later start makes only what changed since; ``index.json`` beside it says what each file was
made from.  The kept game and the ISO are never written.

    layer.py have  --layer L             one line of JSON: {path in the game: key}
    layer.py check --layer L FOLDER      exit 0: the layer is as FOLDER's manifest wants it, 10: it is not
    layer.py apply --layer L --root R FOLDER
    layer.py clear --layer L --up U      drop the run's own copies of the layer's files (they would hide them)

FOLDER is what core/lay_over.py wrote.  Standard library only: this runs in the rig's Linux.
"""

import argparse
import json
import os
import shutil
import stat
import sys

INDEX, TREE, TEMP = "index.json", "tree", "tmp"
TO_DO = 10
FAILED = 16


class Refused(Exception):
    pass


def read_index(layer):
    try:
        with open(os.path.join(layer, INDEX), encoding="utf-8") as f:
            files = json.load(f)["files"]
        return {str(rel): dict(row) for rel, row in files.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def write_index(layer, files):
    tmp = os.path.join(layer, INDEX + ".new")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "files": files}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, os.path.join(layer, INDEX))


def standing(layer, files):
    """The rows of *files* whose file is there whole."""
    good = {}
    for rel, row in files.items():
        try:
            st = os.lstat(os.path.join(layer, TREE, row["at"]))
        except (OSError, KeyError):
            continue
        if stat.S_ISREG(st.st_mode) and st.st_size == row.get("size"):
            good[rel] = row
    return good


def parts_of(rel):
    parts = [p for p in str(rel).split("/") if p not in ("", ".")]
    if not parts or ".." in parts or str(rel).startswith("/"):
        raise Refused("not a path in the game: %r" % rel)
    return parts


def place(root, rel):
    """Where *rel* really is under *root*: a folder that is a link there (/bin) is followed, and never leaves *root*.
    The file's own name is kept as it is.  None when the game has no such folder."""
    todo = parts_of(rel)
    name = todo.pop()
    at, links = [], 0
    while todo:
        p = todo.pop(0)
        if p in ("", "."):
            continue
        if p == "..":
            at = at[:-1]                    # of a link; the top's own parent is the top
            continue
        here = os.path.join(root, *at, p)
        try:
            mode = os.lstat(here).st_mode
        except OSError:
            return None
        if stat.S_ISLNK(mode):
            links += 1
            if links > 40:
                raise Refused("too many links in %r" % rel)
            to = os.readlink(here)
            if to.startswith("/"):
                at = []
            todo = to.split("/") + todo
        elif stat.S_ISDIR(mode):
            at.append(p)
        else:
            return None
    if os.path.isdir(os.path.join(root, *at, name)) and not os.path.islink(os.path.join(root, *at, name)):
        raise Refused("a folder in the game, not a file: %r" % rel)
    return "/".join(at + [name])


def same_folders(root, tree, at):
    """The folders above *at* in the layer, with the mode and owner the game has them with."""
    here, there = root, tree
    for p in [""] + at.split("/")[:-1]:
        here, there = os.path.join(here, p), os.path.join(there, p)
        if not os.path.isdir(there):
            os.mkdir(there)
        st = os.stat(here)
        os.chown(there, st.st_uid, st.st_gid)
        os.chmod(there, stat.S_IMODE(st.st_mode))


def put(root, layer, at, src):
    """*src* as *at* in the layer, all of it or nothing, with the original's mode and owner as a Write keeps them."""
    dest, temp = os.path.join(layer, TREE, at), os.path.join(layer, TEMP, "new")
    same_folders(root, os.path.join(layer, TREE), at)
    try:
        st = os.lstat(os.path.join(root, at))
        mode, uid, gid = stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid
        if stat.S_ISLNK(st.st_mode):
            mode, uid, gid = 0o644, 0, 0
    except OSError:
        mode, uid, gid = 0o644, 0, 0
    with open(src, "rb") as f, open(temp, "wb") as g:
        shutil.copyfileobj(f, g, 1 << 20)
        g.flush()
        os.fsync(g.fileno())
    size = os.path.getsize(temp)
    if size != os.path.getsize(src):
        raise Refused("%s did not arrive whole" % at)
    os.chown(temp, uid, gid)
    os.chmod(temp, mode)
    os.replace(temp, dest)
    return size


def drop(layer, at):
    """*at* out of the layer, and the folders it leaves empty."""
    tree = os.path.join(layer, TREE)
    try:
        os.unlink(os.path.join(tree, at))
    except OSError:
        pass
    folder = os.path.dirname(at)
    while folder:
        try:
            os.rmdir(os.path.join(tree, folder))
        except OSError:
            break
        folder = os.path.dirname(folder)


def read_manifest(folder):
    with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as f:
        m = json.load(f)
    if m.get("version") != 1 or m.get("tree") or m.get("remove"):
        raise Refused("this app's list of changes is not one this emulator reads")
    keys = m.get("keys") or {}
    new = {}
    for rel, src, _mode in m.get("put") or ():
        parts_of(rel)
        if src is None:
            raise Refused("a folder among the changes: %s" % rel)
        new[rel] = (os.path.join(folder, src), str(keys.get(rel) or ""))
    return new, {rel: str(k) for rel, k in (m.get("keep") or {}).items()}


def to_do(layer, new, keep):
    """(what is there and stays, what is there and goes)"""
    have = read_index(layer)
    good = standing(layer, have)
    stays = {rel: good[rel] for rel, key in keep.items() if rel in good and good[rel].get("key") == key}
    lost = [rel for rel in keep if rel not in stays and rel not in new]
    if lost:
        raise Refused("%d of your changes laid over earlier are gone (%s). Press Start again" % (len(lost), lost[0]))
    return stays, {rel: row for rel, row in have.items() if rel not in stays}


def apply(root, layer, folder):
    new, keep = read_manifest(folder)
    stays, goes = to_do(layer, new, keep)
    shutil.rmtree(os.path.join(layer, TEMP), ignore_errors=True)
    os.makedirs(os.path.join(layer, TEMP))
    os.makedirs(os.path.join(layer, TREE), exist_ok=True)
    places = {rel: place(root, rel) for rel in new}
    write_index(layer, stays)               # an entry goes before its file is touched
    for rel, row in goes.items():
        if rel not in new and row.get("at"):
            drop(layer, row["at"])
    done, left = 0, 0
    index = dict(stays)
    for rel, (src, key) in new.items():
        if places[rel] is None:
            print("project: left out, the game has no folder for it: %s" % rel, flush=True)
            left += 1
            continue
        index[rel] = {"key": key, "at": places[rel], "size": put(root, layer, places[rel], src)}
        done += 1
    write_index(layer, index)
    shutil.rmtree(os.path.join(layer, TEMP), ignore_errors=True)
    n = len(index)
    print("project: %d edited file%s over the original game (%d new, %d from before)"
          % (n, "" if n == 1 else "s", done, len(stays)), flush=True)
    return left


def clear(layer, up):
    """The run's own copies of the layer's files, out of the overlay's upper folder: a game that opened one for
    writing left its copy there, and the upper wins."""
    for row in read_index(layer).values():
        p = os.path.join(up, row.get("at") or "")
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if not stat.S_ISDIR(st.st_mode):
            os.unlink(p)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("have", "check", "apply", "clear"))
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--layer", required=True)
    ap.add_argument("--root")
    ap.add_argument("--up")
    a = ap.parse_intermixed_args(argv)
    try:
        if a.what == "have":
            files = standing(a.layer, read_index(a.layer))
            print(json.dumps({rel: row.get("key") or "" for rel, row in files.items()}))
        elif a.what == "clear":
            clear(a.layer, a.up)
        elif a.what == "check":
            new, keep = read_manifest(a.folder)
            _stays, goes = to_do(a.layer, new, keep)
            return TO_DO if new or goes else 0
        else:
            os.umask(0o022)
            os.makedirs(a.layer, exist_ok=True)
            apply(a.root, a.layer, a.folder)
    except (Refused, OSError, ValueError, TypeError) as e:
        print("layer.py: %s" % e, file=sys.stderr, flush=True)
        return FAILED
    return 0


if __name__ == "__main__":
    sys.exit(main())
