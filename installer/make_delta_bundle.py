#!/usr/bin/env python3
"""Build a Mac or Linux release's delta-update assets (PAD-2652).

The Windows ones (make_delta.py, PAD-1519) name whole files.  A Mac or Linux
copy is a PyInstaller bundle with all the Python code inside one executable
of ~35 MB, new in every release, so here files are cut into pieces at places
their own bytes choose (:func:`cut`): two builds of nearly the same file give
nearly the same pieces, wherever they moved.

``<download>.delta.json.gz``  the FILE LIST
    Linux: the pieces of the AppImage, in order.  There is no pack: a copy
    that lacks a piece asks for those bytes of the AppImage itself.
    build_linux.sh packs the AppImage so that unchanged files keep their
    bytes.
    Mac: every file, symlink and folder of the .app, the pieces of each
    file, and which release's pack holds each piece.
``<download>.delta.pack``  the PACK (Mac only: the disk image is one
    compressed stream no part of which can be asked for)
    The pieces no earlier release's pack has, each compressed on its own.
    The first one holds the whole app; later ones about 1 MB.

pinball_decryptor/core/update_delta_bundle.py is what the app does with them,
and ``--check-*`` runs exactly that against the real download: the release
workflow takes the lists off the release if the result is not the same.

Usage:
  make_delta_bundle.py --appimage X.AppImage
  make_delta_bundle.py --app "X.app" --download X.dmg [--previous LIST
                       --repo owner/name]
  make_delta_bundle.py --check-appimage NEW --list L --old OLD.AppImage
                       --old-list OL --repo owner/name
  make_delta_bundle.py --check-app NEW.app --list L [--old OLD.app
                       --old-list OL] --staged DIR --repo owner/name
"""

import argparse
import gzip
import hashlib
import json
import os
import re
import stat
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.dirname(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from make_delta import _reachable, pack_url  # noqa: E402
from pinball_decryptor.core import update_delta_bundle as udb  # noqa: E402
from pinball_decryptor.core.update_delta import (  # noqa: E402
    MANIFEST_SUFFIX, PACK_SUFFIX, DeltaUnavailable)

#: average piece, as a power of two.  An AppImage has 72,000 at 8 KB, a list
#: of 0.7 MB; on a Mac the files that change most releases (the small ones
#: and the app's own executable) get 4 KB and the libraries 32 KB
APPIMAGE_BITS = 13
SMALL_BITS, LARGE_BITS = 12, 15
#: a Mac file up to this size is one of the small ones
SMALL_FILE = 2 * 1024 * 1024
#: ...and one up to this size is not cut at all
WHOLE_FILE = 64 * 1024
_STEP = 1 << 24

#: the cutter's byte table.  NEVER CHANGE IT, or how cut() works: pieces cut
#: another way match none of the earlier releases', and one update of every
#: copy then downloads everything
_GEAR = np.array([int.from_bytes(hashlib.sha256(b"PAD-2652 %d" % i).digest()
                                 [:4], "little") for i in range(256)],
                 dtype=np.uint32)


def cut(data, bits):
    """Where to cut *data*: ``[0, ..., len(data)]``.  A place is chosen by
    the 32 bytes before it (a gear hash whose top *bits* are zero), so an
    insertion moves the cuts after it along with their bytes.  Pieces are a
    quarter to four times the average ``2**bits``."""
    n = len(data)
    if not n:
        return [0]
    a = np.frombuffer(data, np.uint8)
    low, high = 1 << (bits - 2), 1 << (bits + 2)
    found = []
    for s in range(0, n, _STEP):
        start = max(0, s - 31)
        h = _GEAR[a[start:s + _STEP]]
        # sum(G[i-k] << k for k < 32), by doubling the window five times
        for w in (1, 2, 4, 8, 16):
            more = h.copy()
            more[w:] += h[:-w] << np.uint32(w) if len(h) > w else 0
            h = more
        hit = np.nonzero((h >> np.uint32(32 - bits)) == 0)[0] + start
        found.append(hit[hit >= s])
    out = [0]
    for p in np.concatenate(found).tolist():
        p += 1
        while p - out[-1] > high:
            out.append(out[-1] + high)
        if p - out[-1] >= low:
            out.append(p)
    while n - out[-1] > high:
        out.append(out[-1] + high)
    if out[-1] != n:
        out.append(n)
    return out


def _write_list(path, data):
    with open(path, "wb") as raw:
        # mtime=0: the same tree gives the same bytes
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb",
                           mtime=0) as gz:
            gz.write(json.dumps(data, separators=(",", ":")).encode("utf-8"))
    return os.path.getsize(path)


def _version_of(name):
    m = re.search(r"_v(\d+(?:\.\d+)+)_", name)
    if not m:
        raise ValueError("%s is not named after its version" % name)
    return m.group(1)


# ----------------------------------------------------------------------
# Linux
# ----------------------------------------------------------------------

def build_appimage(path, out_dir):
    """Write the file list of the AppImage at *path*."""
    name = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    cuts = cut(data, APPIMAGE_BITS)
    view = memoryview(data)
    ids = [udb.piece_id(view[x:y]) for x, y in zip(cuts, cuts[1:])]
    out = os.path.join(out_dir, os.path.splitext(name)[0] + MANIFEST_SUFFIX)
    size = _write_list(out, {
        "format": udb.FORMAT, "kind": udb.APPIMAGE,
        "version": _version_of(name), "name": name, "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "ids": _b64(ids),
        "lens": udb.pack_numbers(y - x for x, y in zip(cuts, cuts[1:]))})
    return out, {"pieces": len(ids), "list_bytes": size}


def _b64(ids):
    import base64
    return base64.b64encode(b"".join(ids)).decode("ascii")


# ----------------------------------------------------------------------
# macOS
# ----------------------------------------------------------------------

def read_tree(app):
    """``(files {path: mode}, links {path: target}, dirs {path: mode})`` of
    the .app; *dirs* names only the empty ones and those not 0755."""
    files, links, dirs = {}, {}, {}

    def _walk(sub):
        entries = sorted(os.scandir(os.path.join(app, sub)),
                         key=lambda e: e.name)
        for e in entries:
            path = sub + "/" + e.name if sub else e.name
            if e.is_symlink():
                links[path] = os.readlink(e.path)
            elif e.is_dir():
                mode = stat.S_IMODE(e.stat().st_mode)
                if not _walk(path) or mode != 0o755:
                    dirs[path] = mode
            elif e.is_file():
                files[path] = stat.S_IMODE(e.stat().st_mode)
            else:
                raise ValueError("%s is not a file, folder or link" % path)
        return len(entries)
    _walk("")
    return files, links, dirs


def _attribute_names(path):
    if hasattr(os, "listxattr"):
        return os.listxattr(path, follow_symlinks=False)
    import subprocess
    r = subprocess.run(["xattr", "-r", path], capture_output=True, text=True)
    return [line.rsplit(": ", 1)[-1] for line in r.stdout.splitlines()]


def refuse_outside_signatures(app, names=_attribute_names):
    """A signature codesign had to keep in a file's extended attributes is
    one a file list does not carry, so the app made from it would not open."""
    if sys.platform == "darwin":
        bad = [n for n in names(app) if n.startswith("com.apple.cs.")]
        if bad:
            raise ValueError("%d signature(s) are kept in extended "
                             "attributes" % len(bad))


def _pieces(app, path, big):
    """``(size, sha256, [(id, bytes)])`` of one file."""
    with open(os.path.join(app, *path.split("/")), "rb") as f:
        data = f.read()
    if len(data) <= WHOLE_FILE:
        cuts = [0, len(data)] if data else [0]
    else:
        cuts = cut(data, SMALL_BITS if big or len(data) <= SMALL_FILE
                   else LARGE_BITS)
    return (len(data), hashlib.sha256(data).hexdigest(),
            [(udb.piece_id(data[x:y]), x, y) for x, y in zip(cuts, cuts[1:])])


def _pack_piece(raw):
    packed = zlib.compress(raw, 9)
    # the app tells the two apart by the length
    return packed if len(packed) < len(raw) else raw


def main_executable(files):
    """The app's own executable: the one file of Contents/MacOS that is as
    big as the code in it, or None."""
    here = [p for p in files if p.startswith("Contents/MacOS/")
            and p.count("/") == 2]
    return here[0] if len(here) == 1 else None


def build_app(app, version, base, out_dir, previous=None, repo=None,
              reachable=_reachable, log=print):
    """Write the file list and pack of the .app at *app*.  *previous*: an
    earlier release's parsed list, whose packs are used again."""
    refuse_outside_signatures(app)
    files, links, dirs = read_tree(app)
    exe = main_executable(files)
    names = sorted(files)
    own = {"tag": "v" + version, "name": base + PACK_SUFFIX}
    packs, reuse = [own], {}
    if previous is not None:
        with ThreadPoolExecutor(8) as ex:
            alive = list(ex.map(lambda p: bool(reachable(
                pack_url(repo, p["tag"], p["name"]))), previous["packs"]))
        for p, ok in zip(previous["packs"], alive):
            if not ok:
                log("  pack %s of %s is gone - its pieces are packed again"
                    % (p["name"], p["tag"]))
        for pid, length, clen, off, pi in zip(
                previous["ids"], previous["lens"], previous["clens"],
                previous["offs"], previous["pack"]):
            if alive[pi]:
                reuse.setdefault((pid, length),
                                 (previous["packs"][pi], off, clen))
    os.makedirs(out_dir, exist_ok=True)
    pack_path = os.path.join(out_dir, own["name"])
    rows, ids, lens, clens, which, offs = [], [], [], [], [], []
    placed, index = {}, {(own["tag"], own["name"]): 0}
    at = end = 0

    def _read(path):
        size, sha, pieces = _pieces(app, path, path == exe)
        fresh = [(pid, x, y) for pid, x, y in pieces
                 if (pid, y - x) not in reuse]
        blobs = {}
        if fresh:
            with open(os.path.join(app, *path.split("/")), "rb") as f:
                data = f.read()
            for pid, x, y in fresh:
                blobs[pid] = _pack_piece(data[x:y])
        return size, sha, [(pid, y - x) for pid, x, y in pieces], blobs
    # in path order, so what changed together is one range of the pack
    with open(pack_path, "wb") as pack, ThreadPoolExecutor(
            max(2, os.cpu_count() or 4)) as ex:
        for path, (size, sha, pieces, blobs) in zip(names,
                                                    ex.map(_read, names)):
            rows.append([path, size, sha, files[path], len(pieces)])
            for pid, length in pieces:
                spot = reuse.get((pid, length))
                if spot:
                    p, off, clen = spot
                    key = (p["tag"], p["name"])
                    if key not in index:
                        index[key] = len(packs)
                        packs.append({"tag": p["tag"], "name": p["name"]})
                    pi = index[key]
                else:
                    if (pid, length) not in placed:
                        blob = blobs[pid]
                        pack.write(blob)
                        placed[(pid, length)] = (at, len(blob))
                        at += len(blob)
                    pi, (off, clen) = 0, placed[(pid, length)]
                ids.append(pid)
                lens.append(length)
                clens.append(clen)
                which.append(pi)
                offs.append(off - end)
                end = off + clen
    out = os.path.join(out_dir, base + MANIFEST_SUFFIX)
    size = _write_list(out, {
        "format": udb.FORMAT, "kind": udb.APP, "version": version,
        "packs": packs, "files": rows,
        "links": [[p, t] for p, t in sorted(links.items())],
        "dirs": [[p, m] for p, m in sorted(dirs.items())],
        "ids": _b64(ids), "lens": udb.pack_numbers(lens),
        "clens": udb.pack_numbers(clens), "pack": udb.pack_numbers(which),
        "offs": udb.pack_numbers(offs, "i")})
    return out, pack_path, {
        "files": len(rows), "links": len(links), "pieces": len(ids),
        "new_pieces": len(placed), "pack_bytes": at, "packs": len(packs),
        "list_bytes": size}


def compare_app(app, listed):
    """How the .app at *app* differs from the parsed list *listed*."""
    files, links, dirs = read_tree(app)
    want = {r[0]: r for r in listed["files"]}
    out = []

    def _sets(what, have, wanted):
        out.extend("%s not in the list: %s" % (what, p)
                   for p in sorted(set(have) - set(wanted)))
        out.extend("%s missing: %s" % (what, p)
                   for p in sorted(set(wanted) - set(have)))
    _sets("file", files, want)
    for what, have, rows in (("link", links, listed["links"]),
                             ("folder", dirs, listed["dirs"])):
        rows = {p: v for p, v in rows}
        _sets(what, have, rows)
        out.extend("%s differs: %s" % (what, p) for p in sorted(rows)
                   if p in have and have[p] != rows[p])

    def _file(path):
        h, size = hashlib.sha256(), 0
        with open(os.path.join(app, *path.split("/")), "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
                size += len(chunk)
        row = want[path]
        if (size, h.hexdigest()) != (row[1], row[2]):
            return "file differs: " + path
        if files[path] != row[3]:
            return "mode differs: %s (%o, not %o)" % (path, files[path],
                                                      row[3])
        return None
    with ThreadPoolExecutor(8) as ex:
        out.extend(x for x in ex.map(_file, sorted(set(files) & set(want)))
                   if x)
    return out


# ----------------------------------------------------------------------

def _load(path, version, kind):
    with open(path, "rb") as f:
        return udb.parse_list(f.read(), version, kind)


def _load_any(path, kind):
    return _load(path, _version_of(os.path.basename(path)), kind)


def check_appimage(a):
    new = _load_any(a.list, udb.APPIMAGE)
    with open(a.check_appimage, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    old = _load_any(a.old_list, udb.APPIMAGE) if a.old_list else new
    current = a.old if a.old_list else a.check_appimage
    dest = a.check_appimage + ".rebuilt"
    url = "https://github.com/%s/releases/download/v%s/%s" % (
        a.repo, new["version"], new["name"])
    t = time.time()
    try:
        got = udb.build_appimage(new, old, current, url, dest, sha256=sha)
    finally:
        if os.path.exists(dest):
            os.unlink(dest)
    print("the AppImage made from the changed parts is the released one: "
          "%.2f MB in %d requests, %.1f s"
          % (got["fetched_bytes"] / 1e6, got["requests"], time.time() - t))
    return 0


def check_app(a):
    new = _load_any(a.list, udb.APP)
    problems = compare_app(a.check_app, new)
    if not problems:
        old = _load_any(a.old_list, udb.APP) if a.old_list else new
        t = time.time()
        got = udb.build_app(new, old, a.old if a.old_list else a.check_app,
                            a.staged, repo=a.repo)
        print("the app made from the changed parts: %.2f MB in %d requests, "
              "%.1f s" % (got["fetched_bytes"] / 1e6, got["requests"],
                          time.time() - t))
        problems = compare_app(a.staged, new)
    for p in problems[:40]:
        print("  " + p)
    print("%d difference(s) from the disk image's app" % len(problems))
    return 1 if problems else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--appimage")
    ap.add_argument("--app")
    ap.add_argument("--download", help="the disk image: the assets take its "
                    "name")
    ap.add_argument("--previous")
    ap.add_argument("--repo")
    ap.add_argument("--out", default=os.path.join(_HERE, "Output"))
    ap.add_argument("--check-appimage")
    ap.add_argument("--check-app")
    ap.add_argument("--list")
    ap.add_argument("--old")
    ap.add_argument("--old-list")
    ap.add_argument("--staged")
    a = ap.parse_args(argv)
    try:
        if a.check_appimage:
            return check_appimage(a)
        if a.check_app:
            return check_app(a)
    except DeltaUnavailable as e:
        print("could not be made from the changed parts: %s" % e)
        return 1
    if a.appimage:
        path, st = build_appimage(a.appimage, a.out)
        print("%s: %d pieces, %.0f KB" % (path, st["pieces"],
                                          st["list_bytes"] / 1e3))
        return 0
    if not a.app or not a.download:
        ap.error("--appimage, or --app with --download")
    base = os.path.splitext(os.path.basename(a.download))[0]
    previous = None
    if a.previous:
        if not a.repo:
            ap.error("--previous needs --repo")
        try:
            previous = _load_any(a.previous, udb.APP)
        except (OSError, ValueError, DeltaUnavailable) as e:
            print("  previous list unusable (%s) - packing everything" % e)
    path, pack, st = build_app(a.app, _version_of(base + "_"), base, a.out,
                               previous, a.repo)
    print("%s: %d files, %d links, %d pieces (%d new, %.1f MB packed), %d "
          "pack(s), list %.0f KB"
          % (path, st["files"], st["links"], st["pieces"], st["new_pieces"],
             st["pack_bytes"] / 1e6, st["packs"], st["list_bytes"] / 1e3))
    print("  " + pack)
    return 0


if __name__ == "__main__":
    sys.exit(main())
