#!/usr/bin/env python3
"""cardmulti.py - a multi-boot CARD IMAGE for the makers whose card holds one game folder in an ext4 partition
(PAD-2514): Stern Spike 1 (tools/spike1_emu/mks1multi.py) and Chicago Gaming (tools/cgc_emu/mkcgcmulti.py).

It is diffmulti.py's builder with a card for an output. The card is a copy of the first version's own, and its game
partition gets one more folder, `pad_boot`: the menu, its list, and every other version whole. A file two versions
share is kept once (a hard link), so another version costs only what differs in it. The menu is drawn on the
machine's dot display, so it shows words: no pictures, no colours. Its sounds (PAD-2794: a soundtrack, each version's own
music and confirm sound, the move sound) are WAV files in the menu's `media` folder, and the program that draws it plays
them.

`update` (PAD-2524) changes a finished card where it is: the folders of the games that changed are written again, the
others stay. The card says in its build.json that it is being updated until all is in, so one that was cut short is
known, and the next update finishes it. Another first game is another card, so that one is built anew.

`extract` (PAD-2699) writes a game back out as a card of its own: a copy of the multi-boot with the menu and the other
versions taken off, and that game in the first one's place. What a card holds outside the game's folder is the first
card's. The game is compared with what the build recorded of it, before and after.

plan / verify / inspect read the cards with core/ext4_reader.py and need no rights. build, update, inject and extract
mount the card's partition, so they run as root on Linux, in a mount namespace of their own: a run that is killed leaves nothing
mounted.
"""
import collections
import concurrent.futures
import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import diffmulti                                                                        # noqa: E402
import packupdate as pu                                                                 # noqa: E402
from diffmulti import DiffMulti, Entry, Package, PROGRESS, Refused, STOCK, bof, gb, mkc, say   # noqa: E402
from pinball_decryptor.core.ext4_reader import Ext4Error, Ext4Reader                    # noqa: E402

CARD_SIZES = collections.OrderedDict([("4G", 3_800_000_000), ("8G", 7_600_000_000), ("16G", 15_900_000_000),
                                      ("32G", 30_900_000_000)])
MB = 1024 * 1024
# Left free in the game partition: ext4 itself holds back up to 4096 blocks (16 MB) that not even root may fill, and 8 MB
SPARE = 24 * MB
CHUNK = 4 * MB
MENU_WORDS = "the menu draws on the machine's dot display, so it has sounds and no pictures"
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def mb(n):
    return "%d MB" % -(-n // MB) if n < 1000 * MB else gb(n)


class Card(Package):
    """One opened card: its game folder's files, and what a copy of that folder needs besides their bytes"""

    def __init__(self, path, title, name, version, files, reader, dirs, links, folder):
        Package.__init__(self, path, title, name, version, files)
        self.reader = reader                    # the game partition
        self.dirs = dirs                        # rel -> inode
        self.links = links                      # rel -> target
        self.folder = folder                    # the game folder's path in its partition ("GOT_LE")


def lookup(reader, path):
    """The inode number of *path* in *reader*, or None (links are not followed)"""
    ino = 2
    for part in [p for p in path.split("/") if p]:
        node = reader.read_inode(ino)
        if not stat.S_ISDIR(node["mode"]):
            return None
        ino = next((child for name, child, _t in reader._iter_dir(node) if name == part), None)
        if ino is None:
            return None
    return ino


def dress(node):
    """The rights and the owner of a file or a folder"""
    return "%o" % node["mode"], node["uid"], node["gid"]


def same_file(entry):
    """What makes two versions' files one file on the card: a shared one has one set of rights too"""
    return entry[:2] + dress(entry.ref)


def copy_card(path, part):
    """*path* copied to *part*, its runs of zeros left out"""
    size = os.path.getsize(path)
    with open(path, "rb") as src, open(part, "wb") as dst:
        while True:
            data = src.read(CHUNK)
            if not data:
                break
            if data.count(0) == len(data):
                dst.seek(len(data), 1)
            else:
                dst.write(data)
            PROGRESS.add(len(data))
        dst.truncate(size)


def walk(reader, ino):
    """(files {rel: (inode number, inode)}, dirs {rel: inode}, links {rel: target}) of the folder *ino*"""
    files, dirs, links = {}, {}, {}
    stack = [("", ino)]
    while stack:
        rel, here = stack.pop()
        for name, child, _t in reader._iter_dir(reader.read_inode(here)):
            if name in (".", ".."):
                continue
            path, node = rel + name, reader.read_inode(child)
            if stat.S_ISDIR(node["mode"]):
                dirs[path] = node
                stack.append((path + "/", child))
            elif stat.S_ISLNK(node["mode"]):
                target = reader.read_symlink(node)
                links[path] = target.decode("utf-8", "surrogateescape") if isinstance(target, bytes) else target
            elif stat.S_ISREG(node["mode"]):
                files[path] = (child, node)
    return files, dirs, links


def free_bytes(reader):
    """The bytes free in *reader*'s filesystem (its superblock's own count; root may use the reserve too)"""
    sb = reader._read(1024, 1024)
    free = struct.unpack_from("<I", sb, 0x0C)[0]
    if struct.unpack_from("<I", sb, 0x60)[0] & 0x80:            # 64bit
        free |= struct.unpack_from("<I", sb, 0x158)[0] << 32
    return free * reader.block_size


class Digests:
    """What a card's files hash to, kept between runs: `plan` runs on every change of the tab's list, and a card is
    up to a gigabyte of files. One small file per card, named by its path, size and time."""

    def __init__(self, folder=None):
        self.dir = folder or os.path.join(tempfile.gettempdir(), "pad-card-digests-%s"
                                          % (os.getuid() if hasattr(os, "getuid") else "u"))

    @staticmethod
    def read(reader, nodes):
        got, by_ino = {}, {}
        for rel, (ino, node) in sorted(nodes.items(), key=lambda kv: kv[1][0]):
            if ino not in by_ino:
                h = hashlib.sha1()
                for _at, chunk in reader.read_file_chunks(node):
                    h.update(chunk)
                by_ino[ino] = h.hexdigest()
            got[rel] = by_ino[ino]
        return got

    def of(self, path, reader, nodes):
        st = os.stat(path)
        key = hashlib.sha1(("1|%s|%d|%d" % (os.path.abspath(path), st.st_size, st.st_mtime_ns))
                           .encode("utf-8", "surrogateescape")).hexdigest()
        kept = os.path.join(self.dir, key + ".json")
        try:
            with open(kept, encoding="utf-8") as f:
                got = json.load(f)
            if set(got) == set(nodes):
                return got
        except (OSError, ValueError):
            pass
        got = self.read(reader, nodes)
        try:
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            with open(kept + ".part", "w", encoding="utf-8") as f:
                json.dump(got, f)
            os.replace(kept + ".part", kept)
        except OSError:
            pass
        return got


# ---------------------------------------------------------------------------- the new card, mounted
def run(*argv, ok=(0,)):
    r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text = r.stdout.decode("utf-8", "replace").strip()
    if r.returncode not in ok:
        raise Refused("%s: %s" % (" ".join(argv[:2]), text[-600:] or "it ended with %d" % r.returncode))
    return text


@contextlib.contextmanager
def loop(path, offset=0, size=None):
    """*path*'s bytes from *offset* as a block device.  It is let go at once and kept only by being open here, so a run
    that is killed leaves none behind."""
    dev = run("losetup", "-f", "--show", "-o", str(offset), *(["--sizelimit", str(size)] if size else []), path)
    held = os.open(dev, os.O_RDONLY)
    try:
        run("losetup", "-d", dev)
        yield dev
    finally:
        os.close(held)
        for _ in range(100):                    # some kernels take it apart a moment later
            if subprocess.run(["losetup", dev], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
                break
            time.sleep(0.1)


@contextlib.contextmanager
def mounted(dev):
    where = tempfile.mkdtemp(prefix="pad_card_")
    try:
        run("mount", "-t", "ext4", "-o", "rw,noatime", dev, where)
        try:
            yield where
        finally:
            run("sync", "-f", where)
            run("umount", where)
    finally:
        os.rmdir(where)


def fsck(dev, words):
    """*dev*'s filesystem put in order (a card out of a machine that was switched off has a journal to replay)"""
    r = subprocess.run(["e2fsck", "-fy", dev], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode & ~3:
        raise Refused("%s: its filesystem cannot be repaired: %s"
                      % (words, r.stdout.decode("utf-8", "replace").strip()[-400:]))


def own_mounts():
    """Go on in a mount namespace of its own (as root, once)"""
    if os.name == "nt" or not sys.platform.startswith("linux"):
        raise Refused("a card is built on Linux (the app uses WSL or its Docker container)")
    if os.geteuid() != 0:
        raise Refused("building the card mounts its game partition: run this as root")
    if os.environ.get("PAD_CARD_NS") != "1" and shutil.which("unshare"):
        os.environ["PAD_CARD_NS"] = "1"
        sys.stdout.flush()
        os.execvp("unshare", ["unshare", "-m", "--propagation", "private", sys.executable] + sys.argv)


class CardMulti(DiffMulti):
    one_file = False
    boot = "pad_boot"                           # the menu's folder, beside the first version's
    versions = "pad_boot"                       # where the other versions' folders sit

    def __init__(self):
        self.kept = Digests()
        self.opened = {}
        self.target = None                      # the reader of the card an update writes in
        self.staying = set()                    # the versions already on it (their places in the list)
        self.freed = 0                          # what the folders it drops give back
        self.sounds = 0                         # the menu's sound files that go on the card
        self.had_sounds = 0                     # those on the card being changed: they go

    # ---------------------------------------------------------------- what a maker's driver says
    def linkable(self, rel, entry):
        """May versions share *rel* as one file (the game never writes it)?"""
        return True

    def room(self, first):
        """(bytes the other versions can have, words about where)"""
        return free_bytes(self.target or first.reader) - SPARE, "free in the card's game partition"

    @contextlib.contextmanager
    def games(self, path, need):
        """The mounted partition of the card *path* that holds the game folder, with *need* bytes free"""
        raise NotImplementedError
        yield

    def lay_menu(self, root, pkgs, slugs):
        """The maker's own files of the menu, and its hook in the first version's start"""
        raise NotImplementedError

    def beside(self, pkg):
        """The folder of the first version's partition the menu's folder is in ("" or "home/debian")"""
        return os.path.dirname(pkg.folder)

    def read_card(self, path):
        """-> (reader of the game partition, the menu's folder in it, the first version's folder)"""
        raise NotImplementedError

    # ---------------------------------------------------------------- inputs
    def slugs(self, pkgs):
        """A version's folder name comes from its card's file name: two versions of one title often have the same game
        code, and a version keeps its settings when the card is built again."""
        out, used = [], {STOCK}
        for p in pkgs[1:]:
            base = SAFE_NAME.sub("-", os.path.splitext(p.base)[0]).strip(".-_")[:36] or "game"
            s, n = base, 2
            while s.lower() in used:
                s, n = "%s-%d" % (base, n), n + 1
            used.add(s.lower())
            out.append(s)
        return out

    def inputs(self, a):
        if a.cache_dir:
            self.kept = Digests(a.cache_dir)
        paths = [os.path.abspath(p) for p in [a.primary] + list(a.extra)]
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            here = [p for p in paths if os.path.isfile(p)]
            for path, card in zip(here, pool.map(self.open_card, here)):
                self.opened[path] = card
        return DiffMulti.inputs(self, a)

    def open_or_keep(self, path):
        """A game whose own card is not on this computer is read off the multi-boot card"""
        row = self.old.row_of(path) if self.old and not os.path.isfile(path) else None
        if not row:
            return self.open(path)
        reader, boot, first = self.read_card(self.old.path)
        folder = first if row is self.old.rows[0] else "%s/%s" % (self.place(boot), row["folder"])
        if lookup(reader, folder) is None:
            raise Refused("%s is not in this multi-boot any more, and its own card is not on this computer"
                          % os.path.basename(path))
        p = self.on_card(reader, folder, row, self.old.build)
        p.kept = row
        return p

    @staticmethod
    def on_card(reader, folder, row, build):
        """The game in *folder* of a multi-boot, opened like a card of its own; *row* is what build.json has of it"""
        nodes, dirs, links = walk(reader, lookup(reader, folder))
        digests = Digests.read(reader, nodes)
        return Card(row.get("source") or folder, build.get("title"), build.get("title_name"), row.get("game_version"),
                    {r: Entry(n["size"], digests[r], n) for r, (_i, n) in nodes.items()}, reader, dirs, links, folder)

    def place(self, boot):
        """The folder the versions' folders sit in, by the menu's"""
        beside = os.path.dirname(boot)
        return (beside + "/" if beside else "") + self.versions

    def check_kept(self, pkgs):
        """Every game can be read, from its own card or from the multi-boot"""

    def diffs(self, pkgs):
        if self.old and self.old.matched[0] == 0:
            rows = [self.old.rows[m] if m is not None else None for m in self.old.matched]
            return [diffmulti.Diff([""] * (r.get("changed") or 0), [""] * (r.get("removed") or 0),
                                   r.get("changed_size") or 0) if r else diffmulti.diff(pkgs[0], p)
                    for p, r in zip(pkgs[1:], rows[1:])]
        return [diffmulti.diff(pkgs[0], p) for p in pkgs[1:]]

    def piece_key(self, pkg, slug, d):
        return None                                     # nothing on a card is packed

    def content(self, pkg):
        """Its files with their owners and rights, its folders and its links"""
        return pu.content_id([(r, e.size, e.digest) + dress(e.ref) for r, e in pkg.files.items()]
                             + [(r + "/",) + dress(n) for r, n in pkg.dirs.items()]
                             + [(r, "->", t) for r, t in pkg.links.items()])

    def open(self, path):
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            raise Refused("%s is not a file" % path)
        if path not in self.opened:
            self.opened[path] = self.open_card(path)
        return self.opened[path]

    def open_card(self, path):
        raise NotImplementedError

    def card(self, path, title, name, version, reader, folder):
        ino = lookup(reader, folder)
        beside = os.path.dirname(folder)
        if lookup(reader, (beside + "/" if beside else "") + self.boot) is not None:
            raise Refused("%s is a multi-boot card already: add the cards it was made from" % os.path.basename(path))
        nodes, dirs, links = walk(reader, ino)
        try:
            digests = self.kept.of(path, reader, nodes)
        except Ext4Error as e:
            raise Refused("%s cannot be read: %s" % (os.path.basename(path), e)) from None
        files = {r: Entry(n["size"], digests[r], n) for r, (_i, n) in nodes.items()}
        return Card(path, title, name, version, files, reader, dirs, links, folder)

    def default_titles(self, pkgs):
        """A version that would read like one above it goes by its card's file name"""
        out = []
        for p, row in zip(pkgs, DiffMulti.default_titles(self, pkgs)):
            out.append((row[0], os.path.splitext(p.base)[0]) if row in out else row)
        return out

    # ---------------------------------------------------------------- what goes where
    def shares(self, pkgs):
        """For each version after the first: the files that need bytes of their own. A file is kept once however many
        versions have it; one that is on the card already needs nothing."""
        have = {same_file(e) for i, p in enumerate(pkgs) if i == 0 or i in self.staying
                for r, e in p.files.items() if self.linkable(r, e)}
        out = []
        for i, p in enumerate(pkgs[1:], 1):
            fresh = []
            if i in self.staying:
                out.append(fresh)
                continue
            for r, e in sorted(p.files.items()):
                if self.linkable(r, e):
                    if same_file(e) in have:
                        continue
                    have.add(same_file(e))
                fresh.append(r)
            out.append(fresh)
        return out

    def needs(self, pkgs):
        """The bytes each version after the first takes on the card, its folders and the blocks' ends included"""
        out = []
        for i, (p, fresh) in enumerate(zip(pkgs[1:], self.shares(pkgs)), 1):
            if i in self.staying:
                out.append(0)
                continue
            whole = sum(-(-p.files[r].size // 4096) * 4096 for r in fresh)
            out.append(whole + whole // 256 + 4096 * (len(p.dirs) + 4))
        return out

    def fit(self, pkgs):
        """The bytes all other versions and the menu take, or Refused with the two numbers"""
        need = sum(self.needs(pkgs)) + diffmulti.MENU_BYTES + self.sounds - self.freed
        have, where = self.room(pkgs[0])
        if need > have:
            sounds = " and the menu's sounds (%s)" % mb(self.sounds) if self.sounds else ""
            raise Refused("the other versions%s need %s and only %s is %s. Fewer versions, %sor versions that change "
                          "fewer files, take less" % (sounds, mb(need), mb(max(0, have)), where,
                                                      "shorter music, " if sounds else ""))
        return need, have, where

    # ---------------------------------------------------------------- plan
    def plan(self, a):
        pkgs, slugs, diffs = self.inputs(a)
        self.sounds = self.sound_bytes(a.media_dir, len(pkgs))
        need, have, where = self.fit(pkgs)
        total = os.path.getsize(pkgs[0].path)
        sizes = self.needs(pkgs)
        print("== layout: the first game's own card, with the boot menu and the other versions beside its game; a file "
              "two versions share is kept once")
        print("== game code versions")
        for i, (p, s) in enumerate(zip(pkgs, [STOCK] + slugs)):
            print("  %d  %s  %s  %s  (%s)" % (i, s, p.base, p.version, "the first game" if i == 0 else
                  "%d files differ, %d gone" % (len(diffs[i - 1].changed), len(diffs[i - 1].removed))))
        print("== bytes on the card")
        print("image-size 0 %s %d %s, its whole card" % (STOCK, total - need, pkgs[0].base))
        for i, (p, s, n) in enumerate(zip(pkgs[1:], slugs, sizes), 1):
            print("image-size %d %s %d what differs in %s (%s in all)" % (i, s, n, p.base, gb(p.size)))
        print("image-size overhead %d the menu%s" % (diffmulti.MENU_BYTES + self.sounds,
                                                     " and its sounds" if self.sounds else ""))
        print("card-size %d the finished card image" % total)
        print("room: the other versions take %s of the %s %s" % (mb(need), mb(have), where))
        for k, cap in CARD_SIZES.items():
            print("fits SD %s card size %d: %s (spare %d)" % (k, cap, "YES" if total <= cap else "NO", cap - total))
        print("install: %s" % self.install_words(getattr(a, "out", None) or "the card image"))
        return 0

    def install_words(self, out):
        return "write %s to an SD card" % os.path.basename(out)

    # ---------------------------------------------------------------- build
    def check_selector_dir(self, d):
        """The menu's programs come with this tool"""

    def build_lists(self, slugs, diffs, stamp):
        return {}

    @staticmethod
    def sound_bytes(media_dir, count):
        """What the menu's files in *media_dir* take on the card"""
        if not media_dir:
            return 0
        return sum(-(-os.path.getsize(f) // 4096) * 4096 for f in mkc.plan_media(media_dir, count)["files"].values())

    def build(self, a):
        self.sounds = self.sound_bytes(a.media_dir, 1 + len(a.extra))
        return DiffMulti.build(self, a)

    def write(self, part, pkgs, slugs, diffs, menu):
        need, _have, _where = self.fit(pkgs)
        first = pkgs[0].path
        size = os.path.getsize(first)
        left = shutil.disk_usage(os.path.dirname(part)).free
        if left < size:
            raise Refused("%s has %s free, and the card image takes %s" % (os.path.dirname(part), gb(left), gb(size)))
        fresh = sum(p.files[r].size for p, rels in zip(pkgs[1:], self.shares(pkgs)) for r in rels)
        PROGRESS.start(size + fresh, "copying %s" % pkgs[0].base)
        copy_card(first, part)
        with self.games(part, need) as root:
            home = os.path.join(root, self.beside(pkgs[0]))
            boot = os.path.join(home, self.boot)
            os.mkdir(boot, 0o755)
            os.makedirs(os.path.join(home, self.versions), exist_ok=True)
            placed = {}
            for r, e in pkgs[0].files.items():
                if self.linkable(r, e):
                    placed.setdefault(same_file(e), os.path.join(root, pkgs[0].folder, r))
            for p, slug in zip(pkgs[1:], slugs):
                PROGRESS.step("adding %s" % p.base)
                self.lay_version(p, os.path.join(home, self.versions, slug), placed)
            self.lay_words(boot, menu)
            self.lay_menu(root, pkgs, slugs)

    # ---------------------------------------------------------------- update
    def cost(self, path, pkgs, diffs):
        matched = self.old.matched
        whole = matched[0] is None
        if not whole:
            reader, boot, _first = self.read_card(path)
            self.target = reader
            self.staying = {i for i, m in enumerate(matched) if i and m is not None}
            self.freed = self.gives_back(reader, ["%s/%s" % (self.place(boot), s) for s in self.dropped()]
                                         ) + self.had_sounds
        if self.sounds is None:                 # the card's own sounds go on, while its list of games is the same
            self.sounds = self.had_sounds if matched == list(range(len(self.old.rows))) else 0
        self.fit(pkgs)
        size = os.path.getsize(pkgs[0].path) if whole else 0
        return ("whole" if whole else "in-place", [len(pkgs[0].files)] + [len(f) for f in self.shares(pkgs)],
                [size] + self.needs(pkgs), size)

    def dropped(self):
        """The folders an update takes off the card: games that changed or went, and what one cut short left"""
        rows, matched = self.old.rows, self.old.matched
        stay = {rows[m].get("folder") for m in matched if m is not None}
        return sorted(({r.get("folder") for r in rows[1:]} | set(self.old.build.get("updating") or ()))
                      - {None, STOCK} - stay)

    @staticmethod
    def gives_back(reader, folders):
        """The bytes free once *folders* are gone: a file another game has too stays"""
        names, nodes = collections.Counter(), {}
        for folder in folders:
            ino = lookup(reader, folder)
            for i, node in (walk(reader, ino)[0].values() if ino else ()):
                names[i] += 1
                nodes[i] = node
        return sum(-(-n["size"] // 4096) * 4096 for i, n in nodes.items() if names[i] >= n["links"])

    def update(self, a):
        self.sounds = self.sound_bytes(a.media_dir, 1 + len(a.extra)) if a.media_dir else None
        return DiffMulti.update(self, a)

    def make(self, out, a, pkgs, slugs, diffs, conf, media, media_dir):
        if not self.old or self.old.matched[0] is None:
            return DiffMulti.make(self, out, a, pkgs, slugs, diffs, conf, media, media_dir)
        menu = self.menu(a.selector_dir, conf, self.manifest(pkgs, slugs, diffs), media, media_dir,
                         self.menu_files(pkgs, slugs))
        need, _have, _where = self.fit(pkgs)
        gone = self.dropped()
        comes = [(i, p, s) for i, (p, s) in enumerate(zip(pkgs[1:], slugs), 1) if i not in self.staying]
        _reader, boot, first = self.read_card(out)
        mark = collections.OrderedDict(self.old.build, updating=sorted({s for _i, _p, s in comes} | set(gone)))
        mark["images"] = [r if n in self.old.matched else collections.OrderedDict(r, id=pu.LOST, source_id=pu.LOST)
                          for n, r in enumerate(self.old.rows)]
        PROGRESS.start(sum(p.files[r].size for p, rels in zip(pkgs[1:], self.shares(pkgs)) for r in rels) or 1,
                       "updating the card")
        with self.games(out, need) as root:
            top, vers = os.path.join(root, boot), os.path.join(root, self.place(boot))
            self.lay_words(top, {mkc.BUILD_MANIFEST: ((json.dumps(mark, indent=1) + "\n").encode("utf-8"), 0o644)})
            run("sync", "-f", root)
            for s in gone:
                if os.path.lexists(os.path.join(vers, s)):
                    shutil.rmtree(os.path.join(vers, s))
            placed = {}
            for i, p in enumerate(pkgs):
                if i == 0 or i in self.staying:
                    where = os.path.join(root, first) if i == 0 else os.path.join(vers, slugs[i - 1])
                    for r, e in p.files.items():
                        if self.linkable(r, e):
                            placed.setdefault(same_file(e), os.path.join(where, r))
            for _i, p, s in comes:
                PROGRESS.step("adding %s" % p.base)
                self.lay_version(p, os.path.join(vers, s), placed)
            done = menu.pop(mkc.BUILD_MANIFEST)
            self.drop_sounds(top)
            self.lay_words(top, menu)
            self.lay_menu(root, pkgs, slugs)        # after the words, as a build does: it sets what may run
            run("sync", "-f", root)
            self.lay_words(top, {mkc.BUILD_MANIFEST: done})     # last: until now the card says it is not finished
        PROGRESS.finish()
        say("updated %s where it is: %d of %d games written, the others left as they are"
            % (out, len(comes), len(pkgs)))
        say("on the machine: %s" % self.install_words(out))

    @staticmethod
    def drop_sounds(boot):
        """The menu's sounds off the card, before the new ones: there may not be room for both"""
        shutil.rmtree(os.path.join(boot, "media"), ignore_errors=True)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(os.path.join(boot, mkc.MEDIA_MANIFEST))

    def lay_words(self, boot, menu):
        """The menu's files: their bytes, or the path of a sound"""
        for rel, (data, mode) in menu.items():
            out = os.path.join(boot, rel)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            if isinstance(data, str):
                shutil.copyfile(data, out + ".new")
            else:
                with open(out + ".new", "wb") as f:
                    f.write(data)
            # a file of the menu already there may be one that runs: it stays so
            os.chmod(out + ".new", stat.S_IMODE(os.stat(out).st_mode) if os.path.isfile(out) else mode)
            os.replace(out + ".new", out)

    def lay_version(self, pkg, dest, placed):
        def wear(out, node):
            os.chown(out, node["uid"], node["gid"], follow_symlinks=False)
            os.chmod(out, stat.S_IMODE(node["mode"]))

        os.mkdir(dest)
        wear(dest, pkg.reader.read_inode(lookup(pkg.reader, pkg.folder)))
        for rel in sorted(pkg.dirs):
            os.mkdir(os.path.join(dest, rel))
        for rel, e in sorted(pkg.files.items()):
            out, link = os.path.join(dest, rel), self.linkable(rel, e)
            if link and same_file(e) in placed:
                os.link(placed[same_file(e)], out)
                continue
            pkg.reader.extract_file(e.ref, out)
            wear(out, e.ref)
            PROGRESS.add(e.size)
            if link:
                placed[same_file(e)] = out
        for rel, target in sorted(pkg.links.items()):
            os.symlink(target, os.path.join(dest, rel))
        for rel, node in pkg.dirs.items():
            wear(os.path.join(dest, rel), node)

    # ---------------------------------------------------------------- read back
    def read_menu(self, path):
        reader, boot, first = self.read_card(path)
        ino = lookup(reader, boot)
        if ino is None:
            raise Refused("%s has no boot menu: it is one game's card" % os.path.basename(path))
        vers = os.path.relpath(self.versions, self.boot).replace("\\", "/")
        got, builds = {}, {}
        files, dirs, _links = walk(reader, ino)
        text = reader.read_file_bytes(files["images.conf"][1]) if "images.conf" in files else b""
        slugs = [f for f, _t, _s in bof.parse_conf(text.decode("utf-8", "replace"))["images"]][1:] if text else []
        tops = {s: s + "/" if vers == "." else "%s/%s/" % (vers, s) for s in slugs}
        for slug, top in tops.items():
            if top.rstrip("/") in dirs:
                builds[slug] = sum(1 for r in files if r.startswith(top))
        for rel, (_i, node) in files.items():
            if not rel.startswith(tuple(tops.values()) or ("\0",)) and (node["size"] < MB or rel.startswith("media/")):
                got[rel] = reader.read_file_bytes(node)
        self.had_sounds = sum(-(-len(d) // 4096) * 4096 for r, d in got.items() if r.startswith("media/"))
        if "images.conf" not in got:
            raise Refused("%s: its boot menu has no list of games" % os.path.basename(path))
        return {"hook": self.is_hooked(reader, boot, first), "missing": [s for s in slugs if not builds.get(s)],
                "programs": self.lost_programs(reader, boot, first, tops)}, got, builds

    def is_hooked(self, reader, boot, first):
        raise NotImplementedError

    def lost_programs(self, reader, boot, first, tops):
        """The versions whose game program is not where the menu starts it"""
        return []

    def verify(self, a):
        path = os.path.abspath(a.zip)
        facts, got, _builds = self.read_menu(path)
        bad = [] if facts["hook"] else ["the card does not start the menu"]
        bad += ["%s is not on the card" % s for s in facts["missing"]]
        bad += ["%s has no game program" % s for s in facts["programs"] if s not in facts["missing"]]
        if (diffmulti._json(got.get(mkc.BUILD_MANIFEST)) or {}).get("updating") is not None:
            bad.insert(0, pu.UNFINISHED)
        conf = bof.parse_conf(got["images.conf"].decode("utf-8", "replace"))
        images = conf["images"]
        sounds = {conf.get(k) for k in ("soundtrack", "sound_move", "sound_confirm")} | {
            name for _art, _anim, music, confirm in conf["media"] for name in (music, confirm)}
        bad += ["the menu's sound %s is not on the card" % s for s in sorted(sounds - {None, "", "none"})
                if not got.get("media/" + s)]
        if not images or images[0][0] != STOCK:
            bad.append("the first game is not the first in the list")
        for b in bad:
            say("verify: FAIL %s" % b)
        if bad:
            return 1
        say("verify: OK %s - %d games and the menu" % (os.path.basename(path), len(images)))
        return 0

    def inspect(self, path, media_out=None):
        rep = DiffMulti.inspect(self, path, media_out)
        rep["card"] = rep["zip"]
        rep["install_step"] = False
        return rep

    # ---------------------------------------------------------------- the games written out again
    def whole(self, row, builds):
        """A card has each version whole: what build.json counts is only what differs"""
        return bool(builds.get(row.get("folder")))

    def put_back(self, game, row):
        """{file: bytes} of what the menu changed in the first version's own folder"""
        return {}

    def lone_card(self, root, first, folder, row):
        """The maker's own steps: the mounted *root* is *folder*'s card again, that game now in *first*"""

    def write_one(self, path, got, rows, i, part):
        build, row = diffmulti._json(got.get(mkc.BUILD_MANIFEST)) or {}, rows[i]
        reader, boot, first = self.read_card(path)
        folder = "%s/%s" % (self.place(boot), row["folder"]) if i else first
        try:
            game = self.on_card(reader, folder, row, build)
            back = {} if i else self.put_back(game, row)
        except Ext4Error as e:
            raise Refused("game %d can't be recovered, because the card is damaged (%s)" % (i + 1, e)) from None
        for r, data in back.items():
            game.files[r] = Entry(len(data), hashlib.sha1(data).hexdigest(), game.files[r].ref)
        ident = self.content(game)
        if row.get("id") not in (None, ident):
            raise Refused("game %d isn't what it was when this multi-boot was made, so it was not written out" % (i + 1))
        copy_card(path, part)
        with self.games(part, 0) as root:
            home = os.path.join(root, first)
            for r, data in back.items():
                out = os.path.join(home, r)
                was = os.stat(out)
                with open(out + ".new", "wb") as f:
                    f.write(data)
                os.chown(out + ".new", was.st_uid, was.st_gid)
                os.chmod(out + ".new", stat.S_IMODE(was.st_mode))
                os.replace(out + ".new", out)
            if i:
                shutil.rmtree(home)
                os.rename(os.path.join(root, folder), home)
            self.lone_card(root, first, folder, row)
            shutil.rmtree(os.path.join(root, boot))
        with tempfile.TemporaryDirectory(prefix="pad_card_digests_") as work:
            kept, self.kept = self.kept, Digests(work)
            try:
                if self.content(self.open_card(part)) != ident:
                    raise Refused("game %d did not come out the way it went in: nothing was kept" % (i + 1))
            finally:
                self.kept = kept
        if i:
            say("note: game %d is on a copy of the first game's card, with its own game files" % (i + 1))

    # ---------------------------------------------------------------- a new menu on a built card
    def put_menu(self, path, part, menu):
        """In place: the list, the sounds and the build's record change, and a menu program older than this tool's"""
        self.target, boot, _first = self.read_card(path)
        new = sum(-(-os.path.getsize(d) // 4096) * 4096 for d, _mode in menu.values() if isinstance(d, str))
        more = max(0, new - self.had_sounds)
        if more:
            have, where = self.room(None)
            if more > have:
                raise Refused("the menu's sounds need %s more and only %s is %s. Shorter music takes less"
                              % (mb(more), mb(max(0, have)), where))
        with self.games(path, more) as root:
            top = os.path.join(root, boot)
            self.drop_sounds(top)
            self.lay_words(top, collections.OrderedDict(menu, **{n: (d, menu[n][1]) for n, d in self.programs().items()
                                                                 if n in menu}))
            self.renew_menu(top)

    def programs(self):
        """{name in the menu's folder: bytes} of the menu's programs this tool comes with"""
        return {}

    def renew_menu(self, top):
        """The menu program in *top* made again, where it is made on the card"""

    def media(self, a):
        """The sounds alone"""
        if a.art or a.anim or getattr(a, "backdrop", None):
            say("media: %s" % MENU_WORDS)
        a.art, a.anim, a.backdrop = ["none"], [], None
        return DiffMulti.media(self, a)

    def parser(self):
        ap = DiffMulti.parser(self)
        for s in ap._subparsers._group_actions[0].choices.values():
            for act in s._actions:
                if "--zip" in act.option_strings:
                    act.option_strings.append("--card")
                    s._option_string_actions["--card"] = act
        return ap

    def main(self, argv=None):
        a = self.parser().parse_args(list(sys.argv[1:]) if argv is None else list(argv))
        try:
            if a.cmd in ("build", "inject", "extract") or a.cmd == "update" and not a.dry_run:
                own_mounts()
        except Refused as e:
            say("error: %s" % e)
            return 2
        return DiffMulti.main(self, argv)
