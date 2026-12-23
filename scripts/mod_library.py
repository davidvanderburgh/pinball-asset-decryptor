#!/usr/bin/env python3
"""Look after the Mod library's list (``modlibrary/``, PAD-2287).

    python scripts/mod_library.py check
        Every rule a program can check, over every pack listed.  A test runs it too.

    python scripts/mod_library.py add pack.zip --id my-pack --name "My pack" --author "Their name" \\
        --maker stern --era spike2 --match turtles_pro --games "Teenage Mutant Ninja Turtles Pro" \\
        --about "What it changes." --preview shot.png [--version 1] [--note "..."] [--needs attract]
        Copy a pack into the library, without the name of the card it came from or the project's history,
        and write its entry with the size and SHA-256.  An entry with the same id is replaced.  A pack too
        big for the repository (over 5 MB) goes up as a file of the ``mod-library`` release: give its
        address with --url, and the pack is written to --out for the upload.

    python scripts/mod_library.py add-game game.padgame [--added 2026-12-23]
        List a custom game whose creator asked for it: its details, its web page and its picture, from the
        file PAD's "Share on Discord" makes.  Never a download.  An entry with the same id is replaced.

Look at and listen to every pack before adding it: ``modlibrary/README.md`` has the rules.
"""

import argparse
import datetime
import hashlib
import io
import json
import os
import sys
import urllib.parse
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from pinball_decryptor.core import custom_games, mod_library, modpack   # noqa: E402

LIBRARY = os.path.join(os.path.dirname(HERE), "modlibrary")
#: the biggest pack kept in the repository itself
MAX_IN_REPO = 5 * 1024 * 1024
#: what a listed pack does not carry: where the author's project came from
PRIVATE = ("source_name", "lineage", "version_hint")


def read_index(library=LIBRARY):
    with open(os.path.join(library, "index.json"), encoding="utf-8") as f:
        return json.load(f)


def write_index(data, library=LIBRARY):
    with open(os.path.join(library, "index.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def facts(path):
    with open(path, "rb") as f:
        data = f.read()
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def clean_pack(src, dst):
    """Copy a pack without what says where it came from (the same bytes every time)."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for i in sorted(zin.infolist(), key=lambda i: i.filename):
            if i.is_dir():
                continue
            data = zin.read(i)
            if i.filename == modpack.MANIFEST_NAME:
                man = json.loads(data.decode("utf-8"))
                for k in PRIVATE:
                    man.pop(k, None)
                data = json.dumps(man, indent=1, sort_keys=True).encode("utf-8")
            info = zipfile.ZipInfo(i.filename, (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zout.writestr(info, data)


def make_preview(src, dst):
    """A page's picture: at most 640 px wide, with nothing hidden in it."""
    from PIL import Image
    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail((640, 640), Image.LANCZOS)
        buf = io.BytesIO()
        Image.frombytes("RGB", im.size, im.tobytes()).save(buf, "JPEG", quality=86, optimize=True)
    with open(dst, "wb") as f:
        f.write(buf.getvalue())


def check(library=LIBRARY):
    """What is wrong with the library (``[]`` when nothing is)."""
    data = read_index(library)
    entries, bad = mod_library.parse_index(data)
    out = ["%s: %s" % b for b in bad]
    base = mod_library.index_url().rsplit("/", 1)[0] + "/"
    used = set()
    for e in entries:
        for what in ("pack", "preview"):
            f = e[what]
            if not f:
                out.append("%s: it has no picture" % e["id"])
                continue
            if not f["url"].startswith(base):
                continue                            # a release's file: not here to look at
            rel = urllib.parse.unquote(f["url"][len(base):])
            used.add(rel)
            path = os.path.join(library, *rel.split("/"))
            if not os.path.isfile(path):
                out.append("%s: %s is not there" % (e["id"], rel))
                continue
            if facts(path) != {"size": f["size"], "sha256": f["sha256"]}:
                out.append("%s: %s is not the size or SHA-256 the list gives" % (e["id"], rel))
            if what == "pack":
                if f["size"] > MAX_IN_REPO:
                    out.append("%s: over 5 MB, so it goes up as a release file" % e["id"])
                out += ["%s: %s" % (e["id"], b) for b in mod_library.check_pack(path)]
                out += ["%s: %s" % (e["id"], b) for b in private_words(path)]
    games, wrong = custom_games.parse_list(data)
    out += ["%s: %s" % b for b in wrong]
    for g in games:
        f = g["preview"]
        if not f or not f["url"].startswith(base):
            continue
        rel = urllib.parse.unquote(f["url"][len(base):])
        used.add(rel)
        path = os.path.join(library, *rel.split("/"))
        if not os.path.isfile(path) or facts(path) != {"size": f["size"], "sha256": f["sha256"]}:
            out.append("%s: %s is not there, or not the size or SHA-256 the list gives" % (g["id"], rel))
    for sub in ("packs", "previews"):
        folder = os.path.join(library, sub)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
            if "%s/%s" % (sub, name) not in used:
                out.append("%s/%s is in no entry" % (sub, name))
    return out


def private_words(path):
    try:
        with zipfile.ZipFile(path) as zf:
            man = json.loads(zf.read(modpack.MANIFEST_NAME).decode("utf-8"))
    except Exception:                               # noqa: BLE001 - check_pack says so
        return []
    return ["its description still has %s" % k for k in PRIVATE if man.get(k)]


def add(args, library=LIBRARY):
    name = "%s-%s.zip" % (args.id, args.version)
    if args.url and not args.out:
        raise SystemExit("--url needs --out: where to write the pack for the upload")
    dst = args.out if args.url else os.path.join(library, "packs", name)
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    bad = mod_library.check_pack(args.pack)
    if bad:
        raise SystemExit("Not added:\n  " + "\n  ".join(bad))
    clean_pack(args.pack, dst)
    if not args.url and os.path.getsize(dst) > MAX_IN_REPO:
        os.remove(dst)
        raise SystemExit("Not added: over 5 MB. Upload it to the mod-library release, and give --url and --out.")
    shot = os.path.join(library, "previews", "%s.jpg" % args.id)
    os.makedirs(os.path.dirname(shot), exist_ok=True)
    make_preview(args.preview, shot)
    entry = {"id": args.id, "name": args.name, "author": args.author, "maker": args.maker,
             "eras": args.era, "match": args.match, "games": args.games, "about": args.about}
    if args.note:
        entry["note"] = args.note
    if args.needs:
        entry["needs"] = args.needs
    entry.update(version=args.version, added=args.added or datetime.date.today().isoformat(),
                 pack=dict(url=args.url or "packs/" + name, **facts(dst)),
                 preview=dict(url="previews/%s.jpg" % args.id, **facts(shot)))
    mod_library.clean_entry(entry)
    data = read_index(library)
    old = [e for e in data["packs"] if e.get("id") == args.id]
    data["packs"] = [e for e in data["packs"] if e.get("id") != args.id] + [entry]
    write_index(data, library)
    for e in old:                                   # an earlier version's file
        rel = e["pack"]["url"]
        if rel != entry["pack"]["url"] and rel.startswith("packs/"):
            path = os.path.join(library, *rel.split("/"))
            if os.path.isfile(path):
                os.remove(path)
    return entry


def add_game(args, library=LIBRARY):
    """List a creator's custom game from its ``.padgame``; returns the entry."""
    rec, picture = custom_games.read_file(args.file)
    entry = {k: rec[k] for k in ("id",) + tuple(custom_games.FIELDS) if rec.get(k)}
    entry["added"] = args.added or datetime.date.today().isoformat()
    if picture:
        rel = "previews/game-%s.jpg" % rec["id"]
        path = os.path.join(library, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(picture)
        entry["preview"] = dict({"url": rel}, **facts(path))
    wrong = custom_games.parse_list({"games": [entry]})[1]
    if wrong:
        raise SystemExit("%s: %s" % wrong[0])
    data = read_index(library)
    data["games"] = [g for g in data.get("games", []) if g.get("id") != entry["id"]] + [entry]
    write_index(data, library)
    return entry


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    a = sub.add_parser("add")
    a.add_argument("pack")
    for k in ("id", "name", "author", "maker", "games", "about", "preview"):
        a.add_argument("--" + k, required=True)
    a.add_argument("--era", action="append", default=[])
    a.add_argument("--match", action="append", default=[])
    a.add_argument("--needs", action="append", default=[], choices=mod_library.NEEDS)
    a.add_argument("--version", default="1")
    for k in ("note", "added", "url", "out"):
        a.add_argument("--" + k, default="")
    g = sub.add_parser("add-game")
    g.add_argument("file")
    g.add_argument("--added", default="")
    return ap


def main(argv=None):
    args = parser().parse_args(argv)
    if args.cmd == "add":
        print("Added %s." % add(args)["id"])
    if args.cmd == "add-game":
        print("Listed %s." % add_game(args)["id"])
    bad = check()
    print("\n".join(bad) if bad else "The library is in order.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
