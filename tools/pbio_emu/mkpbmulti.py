#!/usr/bin/env python3
"""mkpbmulti.py - several versions of one Pinball Brothers game in one update (PAD-2374).

A Pinball Brothers update, pb<something>.upd, is a gzipped tar the machine's S12zupdate.sh unpacks over / from a USB
stick (`zcat | tar xf - -U -C /`).  zcat reads gzip members one after another, so a multi-boot update is

    etc/pinball.conf, game/padboot/          the menu (one gzip member; `inject` replaces only this one)
    game/padboot/files/<v>/                  the files of version <v> that differ from the first game's (one member
                                             each, which says what is in it: `update` takes over the ones that stay)
    the first game's own update              byte for byte as the maker made it

with no end-of-archive mark before the last part.  /etc/pinball.conf sends the machine's two start scripts to
/game/padboot, whose pinprog and vidprog are the launcher (codeselect/padselect_pb.sh): it shows the menu, makes
/game/<title>-<v>/ for each other version and becomes the picked one.  MULTIBOOT.md has the whole of it.

The maker sends whole updates (gigabytes) and part-only ones (the programs and a few pictures):
  * a part-only update is laid over the first whole one in the list, so it is that game with the update on it;
  * a list of part-only updates only is laid over the game on the machine: that game with the first update on it, or
    with another one on it.  The first may then hold no game file another lacks.

    mkpbmulti.py plan    --primary pbap141.upd --extra pbap145.upd
    mkpbmulti.py build   --primary A.upd --extra B.upd --selector-dir DIR --out pbap_multi.upd
    mkpbmulti.py update  --primary A.upd --extra B2.upd --upd pbap_multi.upd
    mkpbmulti.py verify | inspect | inject  --upd pbap_multi.upd
"""
import collections
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (os.path.join(REPO_ROOT, "tools", "spike2_emu"), REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import diffmulti                                                    # noqa: E402
import packupdate as pu                                             # noqa: E402
from diffmulti import DiffMulti, Entry, Package, PROGRESS, Refused, safe_rel, say   # noqa: E402

BOOT = "game/padboot"
CONF = "etc/pinball.conf"
CHUNK = 1 << 20
#: the machine's own media: shared between versions as hard links, never copied (padselect_pb.sh has the same list)
SHARED = (".png", ".jpg", ".mp4", ".ogg", ".wav", ".mp3", ".ttf")

#: the game's folder -> its name, and the switches the menu reads (tools/pbio_emu/pbiotitles.py)
Title = collections.namedtuple("Title", "name L R S")
TITLES = {
    "alien": Title("Alien", 77, 78, 75),
    "abba": Title("ABBA", 16, 18, 5),
    "queen": Title("Queen", 77, 78, 75),
}


def conf_text(title):
    """/etc/pinball.conf with a boot menu.  The first gamedir= stays the game's own folder: it is what PAD's remote
    tools read, and what plays when /game/padboot is gone."""
    return ("# PAD boot menu (PAD-2374)\ngamedir=/game/%s\n[ -f /%s/pinprog ] && gamedir=/%s\n" % (title, BOOT, BOOT))


def version_of(base):
    """pbap412.upd -> 4.1.2, pbq0210G.upd -> 2.10G, else ''"""
    m = re.match(r"pbap(\d+)(?=[-_. ])", base, re.I)
    if m:
        return ".".join(m.group(1))
    m = re.match(r"pbq0*(\d+?)(\d\d)([a-z]?)(?=[-_. ])", base, re.I)
    return "%s.%s%s" % (m.group(1), m.group(2), m.group(3).upper()) if m else ""


def tar_rel(name, what):
    return safe_rel(re.sub(r"^(\./|/)+", "", name), what)


class TarOut:
    """gzip members, each a piece of one tar with no end mark"""

    def __init__(self, path):
        self.f = open(path, "wb")
        self.z = pu.GzOut(self.f)

    def member(self, key, level):
        self.z.begin(key, level)

    def end(self):
        self.z.end()

    def close(self):
        self.z.close()
        self.f.close()

    def head(self, name, size, mode):
        ti = tarfile.TarInfo(name)
        ti.size, ti.mode, ti.uname, ti.gname = size, mode, "root", "root"
        ti.mtime = int(diffmulti.time.time())
        self.z.write(ti.tobuf(tarfile.GNU_FORMAT, "utf-8", "surrogateescape"))

    def add(self, name, data, mode=0o644):
        """*data*: bytes, or the path of a file"""
        if isinstance(data, bytes):
            self.head(name, len(data), mode)
            self.z.write(data)
            return self.pad(len(data))
        size = os.path.getsize(data)
        with open(data, "rb") as f:
            self.stream(name, f, size, mode)

    def stream(self, name, src, size, mode):
        self.head(name, size, mode)
        left = size
        while left:
            data = src.read(min(CHUNK, left))
            if not data:
                raise Refused("%s ended early" % name)
            self.z.write(data)
            left -= len(data)
        self.pad(size)

    def pad(self, size):
        if size % 512:
            self.z.write(b"\0" * (512 - size % 512))

    def member_of(self, tf, m, name):
        """The member *m* of the open tar *tf* under *name*, with its rights and its time"""
        ti = tarfile.TarInfo(name)
        for k in ("size", "mode", "mtime", "type", "linkname", "uid", "gid", "uname", "gname", "devmajor", "devminor"):
            setattr(ti, k, getattr(m, k))
        self.z.write(ti.tobuf(tarfile.GNU_FORMAT, "utf-8", "surrogateescape"))
        if m.isreg():
            f = tf.extractfile(m)
            for data in iter(lambda: f.read(CHUNK), b""):
                self.z.write(data)
            self.pad(m.size)

    def raw(self, src, at, size):
        """*size* bytes of the open file *src* from *at* as they are"""
        self.z.copy(src, at, size, PROGRESS)


class Counted:
    """an open file that tells PROGRESS what is read of it"""

    def __init__(self, path):
        self.f = open(path, "rb")

    def read(self, n=-1):
        data = self.f.read(n)
        PROGRESS.add(len(data))
        return data


def walk(path):
    """(tarfile, member) for each member of the update *path*, every gzip member of it"""
    base = os.path.basename(path)
    try:
        with gzip.GzipFile(fileobj=Counted(path)) as g, tarfile.open(fileobj=g, mode="r|") as tf:
            for m in tf:
                yield tf, m
    except (tarfile.TarError, zlib.error, EOFError, gzip.BadGzipFile) as e:
        raise Refused("%s is not a Pinball Brothers update, or is damaged (%s)" % (base, e))


def first_member(path):
    """(the menu's gzip member unpacked, its length in the file); None when the update does not start with one"""
    z, out, n = zlib.decompressobj(31), [], 0
    with open(path, "rb") as f:
        while not z.eof:
            data = f.read(CHUNK)
            if not data:
                return None
            n += len(data)
            try:
                out.append(z.decompress(data))
            except zlib.error:
                return None
            if len(out) == 1 and tar_name(out[0]) != CONF:      # a maker's own update: do not unpack the lot
                return None
    return b"".join(out), n - len(z.unused_data)


def tar_name(block):
    return re.sub(rb"^(\./)+", b"", block[:100].split(b"\0")[0]).decode("latin-1")


class PbPackage(Package):
    full = True
    over = None                                 # the whole update this part-only one is laid over
    own_files = ()                              # what this update itself holds
    others = ()                                 # what it holds beside the game's folder: (name, size, digest)


class PbMulti(DiffMulti):
    key, tool, maker, ext = "pb", "mkpbmulti", "Pinball Brothers", ".upd"
    ensure = "tools/pbio_emu/ensurepbselect.sh"
    selector_files = collections.OrderedDict([("dpselect", (0o755, True)), ("pbiosw", (0o755, True)),
                                              ("pinprog", (0o755, True)), ("vidprog", (0o755, True)),
                                              ("font.ttf", (0o644, True))])
    conf_header = ["# images.conf - the boot menu's cards; written by mkpbmulti.py (PAD-2374)",
                   "# image=stock is the first game (/game/<title>), any other name a folder of builds.txt"]
    doc = __doc__
    cache_dir = None

    def inputs(self, a):
        self.cache_dir = getattr(a, "cache_dir", None)
        return super().inputs(a)

    # ------------------------------------------------------------ inputs
    def index(self, path):
        """{name: [size, sha1]} of every file in an update, kept in --cache-dir: reading 2 GB takes a while"""
        st = os.stat(path)
        key = "%s|%d|%d" % (os.path.abspath(path), st.st_size, st.st_mtime_ns)
        memo = os.path.join(self.cache_dir, "pbindex", hashlib.sha1(key.encode("utf-8", "replace")).hexdigest()
                            + ".json") if self.cache_dir else None
        try:
            with open(memo, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, TypeError, ValueError):
            pass
        PROGRESS.start(st.st_size, "reading %s" % os.path.basename(path))
        out = collections.OrderedDict()
        for tf, m in walk(path):
            if m.isdir():
                continue
            rel = tar_rel(m.name, os.path.basename(path))
            if not m.isreg():
                out[rel] = [0, "link"]
                continue
            h, f = hashlib.sha1(), tf.extractfile(m)
            for data in iter(lambda: f.read(CHUNK), b""):
                h.update(data)
            out[rel] = [m.size, h.hexdigest()]
        PROGRESS.finish()
        if memo:
            try:
                os.makedirs(os.path.dirname(memo), exist_ok=True)
                with open(memo + ".new", "w", encoding="utf-8") as f:
                    json.dump(out, f)
                os.replace(memo + ".new", memo)
            except OSError:
                pass
        return out

    def open(self, path):
        base = os.path.basename(path)
        if not os.path.isfile(path):
            raise Refused("%s is not a file" % path)
        if first_member(path):
            raise Refused("%s is a multi-boot already: pick the single updates it was made of" % base)
        names = self.index(path)
        if any(n.startswith("opt/game/") for n in names):
            raise Refused("%s is a Predator update: that machine starts its game another way, with nothing a boot menu "
                          "can stand in front of" % base)
        title = next((t for t in TITLES if any(n.startswith("game/%s/" % t) for n in names)), None)
        if title is None:
            raise Refused("%s holds no game (%s)" % (base, ", ".join(t.name for t in TITLES.values())))
        if CONF in names:
            raise Refused("%s carries PAD's own start settings (a video mode or custom modes): pick the game's update, "
                          "and install that one after the multi-boot" % base)
        root = "game/%s/" % title
        files = collections.OrderedDict((n[len(root):], Entry(e[0], e[1], (path, n))) for n, e in names.items()
                                        if n.startswith(root))
        links = [r for r, e in files.items() if e.digest == "link"]
        if links:
            raise Refused("%s holds a link where a game file should be (%s)" % (base, links[0]))
        p = PbPackage(path, title, TITLES[title].name, version_of(base), files)
        p.own_files = files
        p.others = [(n, e[0], e[1]) for n, e in names.items() if not n.startswith(root)]
        # a part-only one has the programs and what changed; a whole one all the films and sounds the game plays
        p.full = sum(r.endswith((".mp4", ".ogg", ".wav")) for r in files) >= 20 and p.size > FULL_MIN
        return p

    def content(self, pkg):
        """The first game's update goes in whole, with what it holds beside the game's folder"""
        return pu.content_id([(r, e.size, e.digest) for r, e in (pkg.own_files or pkg.files).items()]
                             + [("/" + n, size, digest) for n, size, digest in pkg.others])

    def check(self, pkgs):
        if pkgs[0].kept:                        # an update that changes no game: they were checked when it was built
            return
        for i, p in enumerate(pkgs):
            if p.kept:
                continue
            lost = [n for n in ("pinprog", "vidprog") if n not in p.files]
            if lost and (p.full or i == 0):
                raise Refused("image %d (%s) has no %s in it" % (i, p.base, " and no ".join(lost)))
        whole = next((p for p in pkgs if p.full), None)
        if whole and not pkgs[0].full:
            raise Refused("%s is a part-only update and %s a whole one: put the whole one first (any card can be the "
                          "one the menu starts on)" % (pkgs[0].base, whole.base))
        for i, p in enumerate(pkgs[1:], 1):
            if p.kept:
                continue
            if whole and not p.full:
                p.files = collections.OrderedDict(whole.files)
                p.files.update(p.own_files)
                p.size, p.over = sum(e.size for e in p.files.values()), whole
                say("note: image %d (%s) is a part-only update: it is laid over %s" % (i, p.base, whole.base))
            elif not whole:
                lost = [r for r in pkgs[0].files if r not in p.files and not self.own(r)]
                if lost:
                    raise Refused("image %d (%s) lacks %d of the files %s changes (%s): laid over the same game the two "
                                  "would mix. Add the whole update they belong to as the first game"
                                  % (i, p.base, len(lost), pkgs[0].base, lost[0]))
        if not whole:
            say("note: these are all part-only updates: the first game is the one on the machine with %s on it"
                % pkgs[0].base)

    def own(self, rel):
        return rel.startswith("pad/")

    def packed(self, pkg, d):
        """media does not shrink; programs come out at about a third"""
        return 0 if pkg.kept else sum(pkg.files[r].size // (1 if r.endswith(SHARED) else 3) for r in d.changed)

    def machine_free(self, pkgs, diffs, total):
        need = sum(d.size + sum(e.size for r, e in p.files.items() if not r.endswith(SHARED))
                   for p, d in zip(pkgs[1:], diffs))
        return need, "the other versions' own files; what they share with the first game takes no room"

    # ------------------------------------------------------------ the menu
    def menu_files(self, pkgs, slugs):
        t = TITLES[pkgs[0].title]
        return {"launch.conf": ("# launch.conf - the game's folder and the menu's switches; by mkpbmulti.py\n"
                                "title=%s\nL=%d\nR=%d\nS=%d\n" % (pkgs[0].title, t.L, t.R, t.S)).encode("ascii")}

    def build_lists(self, slugs, diffs, stamp):
        out = super().build_lists(slugs, diffs, stamp)
        out["files.txt"] = "".join("%s %d\n" % (s, len(d.changed)) for s, d in zip(slugs, diffs)).encode("utf-8")
        return out

    def check_name(self, out, first):
        if not re.match(r"pb[A-Za-z0-9._-]*\.upd$", os.path.basename(out)):
            raise Refused("name the update pb<something>.upd, with no spaces: the machine only looks for that name "
                          "(this one is %s)" % os.path.basename(out))

    def install_words(self, out):
        return ("put %s on a USB stick as the only pb*.upd there, plug it in and switch the machine on"
                % os.path.basename(out))

    # ------------------------------------------------------------ writing
    @staticmethod
    def add_menu(t, title, menu):
        t.member("menu", 6)
        t.add(CONF, conf_text(title).encode("ascii"))
        for rel, (data, mode) in menu.items():
            t.add("%s/%s" % (BOOT, rel), data, mode)
        t.end()

    def write(self, out, pkgs, slugs, diffs, menu):
        have = {p.key: p for p in pu.pieces(self.old.path)} if self.old else {}
        todo = []                                       # (package, slug, its Diff, its key, its piece in the old file)
        for p, s, d in zip(pkgs[1:], slugs, diffs):
            key = self.piece_key(p, s, d)
            if p.kept and key not in have:
                raise Refused("the files of %s are not whole in this multi-boot, and its own update is not on this "
                              "computer: put it back first" % p.base)
            todo.append((p, s, d, key, have.get(key)))
        PROGRESS.start(sum(got.size if got else os.path.getsize(p.path) for p, _s, _d, _k, got in todo)
                       + os.path.getsize(pkgs[0].path), "copying the files that differ")
        t = TarOut(out)
        try:
            self.add_menu(t, pkgs[0].title, menu)
            for p, s, d, key, got in todo:
                PROGRESS.step("copying the files of %s that differ" % p.base)
                if got:
                    with open(self.old.path, "rb") as f:
                        t.raw(f, got.at, got.size)
                else:
                    self.add_version(t, p, s, d, key)
            PROGRESS.step("copying %s" % pkgs[0].base)
            with open(pkgs[0].path, "rb") as f:
                t.raw(f, 0, os.path.getsize(pkgs[0].path))
        finally:
            t.close()

    @staticmethod
    def add_version(t, p, slug, d, key):
        """The files of *p* that differ from the first game's, as one piece.  All are in its own update: what a
        part-only one takes from the whole one it is laid over is the first game's."""
        names = {p.files[rel].ref[1]: "%s/files/%s/%s" % (BOOT, slug, rel) for rel in d.changed}
        t.member(key, 1)
        for tf, m in walk(p.path):
            to = names.pop(tar_rel(m.name, p.path), None) if m.isreg() else None
            if to:
                t.stream(to, tf.extractfile(m), m.size, m.mode & 0o777 or 0o644)
        if names:
            raise Refused("%s changed while it was read" % p.base)
        t.end()

    # ------------------------------------------------------------ read back
    def _menu(self, path):
        got = first_member(path)
        if got is None:
            raise Refused("%s is not a multi-boot update (it does not start with a boot menu)" % os.path.basename(path))
        files, data = collections.OrderedDict(), got[0]
        with tarfile.open(fileobj=io.BytesIO(data + b"\0" * 1024), mode="r:") as tf:
            for m in tf:
                files[tar_rel(m.name, path)] = tf.extractfile(m).read()
        menu = {n[len(BOOT) + 1:]: d for n, d in files.items() if n.startswith(BOOT + "/")}
        if "images.conf" not in menu or "launch.conf" not in menu:
            raise Refused("%s is not a multi-boot update (no %s/images.conf in it)" % (os.path.basename(path), BOOT))
        title = re.search(rb"^title=([a-z]+)$", menu["launch.conf"], re.M).group(1).decode()
        return title, files.get(CONF, b""), menu, got[1]

    def read_menu(self, path):
        title, conf, menu, _n = self._menu(path)
        builds = collections.OrderedDict((ln.split()[0], int(ln.split()[1]))
                                         for ln in menu.get("files.txt", b"").decode("utf-8").splitlines() if ln)
        return {"title": title, "hook": conf == conf_text(title).encode("ascii")}, menu, builds

    def rewrite(self, path, part, menu):
        title, _conf, _old, n = self._menu(path)
        size = os.path.getsize(path) - n
        PROGRESS.start(size, "copying the games")
        t = TarOut(part)
        try:
            self.add_menu(t, title, menu)
            with open(path, "rb") as f:
                t.raw(f, n, size)
        finally:
            t.close()

    # ------------------------------------------------------------ the games written out again
    def file_name(self, title, version):
        n = re.sub(r"[^0-9A-Za-z]", "", str(version))
        return "pbq" + n if title == "queen" else "pbap" + n

    def _primary_at(self, path, n_versions):
        """Where the first game's own update starts: after the menu and one gzip member a version"""
        keyed = pu.pieces(path)
        if len(keyed) > n_versions:
            return keyed[n_versions].at + keyed[n_versions].size
        at = 0
        with open(path, "rb") as f:
            for _n in range(1 + n_versions):
                z = zlib.decompressobj(31)
                f.seek(at)
                while not z.eof:
                    data = f.read(CHUNK)
                    if not data:
                        raise Refused("%s is cut short" % os.path.basename(path))
                    at += len(data)
                    try:
                        z.decompress(data)
                    except zlib.error:
                        raise Refused("%s is damaged" % os.path.basename(path))
                at -= len(z.unused_data)
        return at

    def write_one(self, path, got, rows, i, part):
        if not i:                               # the first game's update is in here byte for byte
            at = self._primary_at(path, len(rows) - 1)
            with open(path, "rb") as f, open(part, "wb") as w:
                pu.copy_range(f, at, os.path.getsize(path) - at, w, PROGRESS)
            if rows[0].get("source_id") not in (None, pu.quick_id(part)):
                raise Refused("game 1 isn't what it was when this multi-boot was made: the file is damaged")
            for _tf, m in walk(part):           # the whole of it reads (gzip checks every byte)
                if tar_rel(m.name, path).startswith(BOOT + "/"):
                    raise Refused("game 1 could not be told apart from the boot menu in this file")
            return
        title, _conf, menu, _n = self._menu(path)
        root, slug = "game/%s/" % title, rows[i].get("folder")
        top = "%s/files/%s/" % (BOOT, slug)
        gone = {root + r for r in menu.get("removed/%s.txt" % slug, b"").decode("utf-8").splitlines()}
        t, n, size, put = TarOut(part), 0, 0, set()
        try:
            t.member("game", 6)
            for tf, m in walk(path):            # its own files come before the first game's
                rel = tar_rel(m.name, path)
                if rel.startswith(top) and m.isreg():
                    rel, n, size = root + rel[len(top):], n + 1, size + m.size
                elif rel == CONF or rel == BOOT or rel.startswith(BOOT + "/") or rel in gone or rel in put \
                        or rel.startswith(root) and self.own(rel[len(root):]):
                    continue
                put.add(rel)
                t.member_of(tf, m, rel)
            t.z.write(b"\0" * 1024)             # the tar's end
            t.end()
        finally:
            t.close()
        if (n, size) != (rows[i].get("changed", n), rows[i].get("changed_size", size)):
            raise Refused("game %d's files are not whole in this multi-boot: the file is damaged" % (i + 1))

    def verify_files(self, path, bad):
        title, _conf, menu, _n = self._menu(path)
        want = self.read_menu(path)[2]
        got, game = collections.Counter(), set()
        PROGRESS.start(os.path.getsize(path), "reading every file back")
        try:
            for tf, m in walk(path):
                rel = tar_rel(m.name, path)
                if m.isreg():
                    f = tf.extractfile(m)
                    while f.read(CHUNK):
                        pass
                    if rel.startswith(BOOT + "/files/"):
                        got[rel.split("/")[3]] += 1
                    elif rel.startswith("game/%s/" % title):
                        game.add(rel.split("/", 2)[2])
        except (Refused, EOFError) as e:
            bad.append(str(e) or "the file is cut short")
        for s, n in want.items():
            if got[s] != n:
                bad.append("version %s has %d files in it, not %d" % (s, got[s], n))
        for n in ("pinprog", "vidprog"):
            if n not in game:
                bad.append("the first game's %s is missing" % n)


#: under this much in the game's folder an update is part-only whatever it holds (ABBA's 1.4.1 is 2.3 GB, 1.4.5 15 MB)
FULL_MIN = 200 << 20


def main(argv=None):
    return PbMulti().main(argv)


if __name__ == "__main__":
    sys.exit(main())
