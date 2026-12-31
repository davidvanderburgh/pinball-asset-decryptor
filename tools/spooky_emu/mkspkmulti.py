#!/usr/bin/env python3
"""mkspkmulti.py - a multi-boot for a Spooky Pinball game (PAD-980): several builds of one
title on one machine and a boot menu it shows at power-up - the flippers choose, START boots,
the countdown boots the last one picked - drawn by the same menu program a Stern card, a JJP,
a Barrels of Fun and a Big Lebowski machine show.  tools/spooky_emu/MULTIBOOT.md has the story.

    mkspkmulti.py plan    --primary STOCK --extra MOD ...                 what it costs
    mkspkmulti.py build   --primary STOCK --extra MOD --out OUT --selector-dir DIR ...
    mkspkmulti.py verify  --zip OUT                                       read it back, check it
    mkspkmulti.py inspect --zip OUT [--json] [--media-out DIR]            the menu it carries
    mkspkmulti.py inject  --zip OUT ...                                   a new menu, written over it
    mkspkmulti.py update  --zip OUT --primary STOCK --extra MOD ...       the builds that changed, and the menu
    mkspkmulti.py media   --primary STOCK --extra MOD --out DIR           the menu's pictures

WHAT IT MAKES: ONE update file of the title's own kind, under the primary's own name (the
machines' update menus list by extension, Texas Chainsaw's by tcm-N_NN.pkg), packed the way
the primary came: a .scooby / .ed / tcm .pkg as tar.gz, a .looney as tar, a .beetlejuice
signed (it installs in the game's developer mode, as every non-Spooky Beetlejuice update
does), a Halloween / Ultraman code_*.pkg GPG-encrypted with the title's passphrase.  The
machine's own install puts it in /game/code/uptest:

    uptest/main.x86_64     the launcher (codeselect/padselect_spk.sh): the machine's desktop
                           runs it at every power-up; it makes the builds, shows the menu,
                           starts one (and first moves pad/ to /game/pad)
    uptest/pad/            spkselect, spksw, font.ttf, spk.conf, images.conf, builds.txt,
                           build.json, media/
    uptest/pad/b0/         the primary build WHOLE, laid out as on the machine: uptest/...,
                           and assets/, config/ for the titles that keep them in /game/code
    uptest/pad/d<k>/       build k's files that differ from b0's; d<k>.removed the ones it lacks

(A flat title - Beetlejuice, Scooby-Doo, Looney Tunes - has no uptest/ in its archive: the
archive's root IS uptest.)  Every image must be the same title, or one of its family (Halloween
and Ultraman: one code base on one cabinet, PAD-997); the primary is the stock build everything
falls back to.

The tar.gz is made of pieces (packupdate.py): the menu, b0, each d<k> and the tar's end mark are
gzip members of their own, each saying what is in it.  Every title unpacks with `tar -zxf`, which
reads them one after another.  So an update takes the pieces of the builds that did not change out
of the old file as they are, and is what a new build of the same list would be.

Pure Python (tarfile) plus the Spooky plugin's GPG helpers; runs anywhere the tab does.
"""
import argparse
import collections
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import time
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
SPIKE2_EMU = os.path.join(REPO_ROOT, "tools", "spike2_emu")
BOF_EMU = os.path.join(REPO_ROOT, "tools", "bof_emu")
for _p in (SPIKE2_EMU, BOF_EMU, REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import mkmulticard as mkc                                           # noqa: E402  the shared pure parts
from mkmulticard import Refused, say, PROGRESS, check_output_path   # noqa: E402
import mkbofmulti as bof                                            # noqa: E402  the conf writer
import packupdate as pu                                             # noqa: E402  updating a finished file
import recover                                                      # noqa: E402  the games back out of one
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import mkspkproc as sp                                              # noqa: E402  the P-ROC titles

TOOL = "mkspkmulti"
#: build.json's shape; a reader must accept an older (or missing) one.
VERSION = "1.1"
PAD = "pad"
MAX_IMAGES = 9
FAT32_MAX = 4 * 1024 ** 3 - 1
FAT32_MARGIN = 64 << 20
USB_SIZES = collections.OrderedDict([("8G", 7_700_000_000), ("16G", 15_400_000_000),
                                     ("32G", 30_900_000_000), ("64G", 61_800_000_000)])
SELECTOR_FILES = collections.OrderedDict([      # name in --selector-dir -> (mode, required)
    ("spkselect", (0o755, True)),
    ("spksw", (0o755, True)),
    ("padselect.sh", (0o755, True)),
    ("font.ttf", (0o644, False)),
    # PAD-1309: padselect.sh preloads it into the game - BACK held 3 s (Hold BACK, back_hold=) restarts into the menu.
    # Not required: a selector dir built before it still makes an update without it.
    ("padmenu.so", (0o755, False)),
])
#: PAD-1309: the coin door's BACK per board (spktitles.py: Warden "back" 94, Pinotaur 63)
BACK_SWITCH = {"warden": 94, "pinotaur": 63}
VOLUME_DEFAULT = 50
HOST_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SWITCHES = collections.OrderedDict()
CONF_HEADER = [
    "# images.conf - Spooky Pinball boot menu (spkselect + the launcher uptest/main.x86_64); written by mkspkmulti.py",
    "# image=b<k>|<title>|<subtitle>[|<art>|<anim>|<music>[|<confirm>]]   index = order (0-based);",
    "# b<k> = the build the card starts (b0 is the primary, carried whole; the launcher makes the rest);",
    "# default = highlight when there is no last choice; timeout = seconds before it boots by itself"]

#: Every title this builds for, keyed by the Spooky plugin's game key (formats.detect_game).
#:   flat     the archive's root is uptest/ (else it holds uptest/, assets/, config/)
#:   board    warden | pinotaur, and its L / R / START switches (spktitles.py's cabinet rows)
#:   roots    per-build folders outside uptest: name -> where the game reads them
#:   free     what /game has free on the factory restore image (MULTIBOOT.md), for the plan
#:   family   titles one machine can run side by side (default: the title alone)
#:   own      /game's files that are one game's own (spk.conf own=): when the builds are more
#:            than one game, the launcher keeps each game's apart (PAD-997)
#:   seed     <file in /game> <file in a build>: what a game started without that file
#:            first gets from its build (spk.conf seed=)
TITLES = {
    "beetlejuice": dict(name="BEETLEJUICE", flat=True, board="warden", sw=(86, 80, 87), roots=(),
                        free=219_600_000_000),
    "scooby_doo": dict(name="SCOOBY-DOO", flat=True, board="warden", sw=(86, 80, 87), roots=(),
                       free=None),
    "legends_of_tera": dict(name="LOONEY TUNES", flat=True, board="warden", sw=(86, 80, 87), roots=(),
                            free=12_500_000_000),
    "evil_dead": dict(name="EVIL DEAD", flat=False, board="warden", sw=(86, 80, 87),
                      roots=(("assets", "/game/code/assets"),), free=230_400_000_000),
    "texas_chainsaw": dict(name="TEXAS CHAINSAW MASSACRE", flat=False, board="warden", sw=(86, 80, 87),
                           roots=(("assets", "/game/code/assets"), ("config", "/game/code/config")),
                           free=5_800_000_000),
    # Ultraman is Halloween's code base ("H78UM") on the same Pinotaur board, wired the same
    # (spktitles.py), so one machine runs either.  Both keep their settings, audits and scores
    # in /game under the same names (highscores.config, _game_features.json ...) but each its
    # own text in them (Ultraman's BUMP BALTANS is Halloween's BUMP MIKES); Halloween started
    # without highscores.config writes one it then dies on (run_game.sh), hence the seed.
    "halloween_78": dict(name="HALLOWEEN", flat=False, board="pinotaur", sw=(81, 80, 87),
                         roots=(("assets", "/game/code/assets"), ("config", "/game/code/config")),
                         free=14_800_000_000, family="h78um", own=("*.config", "*.json"),
                         seed=(("highscores.config", "config/default_highscores.config"),)),
    "ultraman": dict(name="ULTRAMAN", flat=False, board="pinotaur", sw=(81, 80, 87),
                     roots=(("assets", "/game/code/assets"), ("config", "/game/code/config")),
                     free=14_600_000_000, family="h78um", own=("*.config", "*.json"),
                     seed=(("highscores.config", "config/default_highscores.config"),)),
    # The P-ROC titles (mkspkproc.py): the package's root IS the game's folder, the stock
    # build stays there, and the menu, the launcher and the other builds travel in
    # PAD_MULTIBOOT/.  Free for the folder (its old build is deleted first): Rick and Morty's
    # /home is 7.4 GB (its stock build 3.5 GB), Alice Cooper's /game 16 GB - the builds share
    # b0's files by hard links.
    "rick_and_morty": dict(sp.PROC["rick_and_morty"], name="RICK AND MORTY", flat=False, proc=True,
                           roots=(), free=7_000_000_000),
    "alice_cooper": dict(sp.PROC["alice_cooper"], name="ALICE COOPER'S NIGHTMARE CASTLE", flat=False,
                         proc=True, roots=(), free=14_000_000_000),
}
for _k, _t in TITLES.items():
    _t.setdefault("program", "uptest/main.x86_64")
    _t.setdefault("proc", False)
    _t.setdefault("family", _k)
    _t.setdefault("own", ())
    _t.setdefault("seed", ())
#: the multi-boot's own folder in a build's paths: inside uptest on the Linux titles, beside
#: the game on the P-ROC ones
def pad_of(title):
    return (sp.PAD_DIR if title["proc"] else "uptest/" + PAD) + "/"


AES_FMTS = ("rm_pkg", "ac_pkg")
#: the launcher and the menu are ours; a build's own file by these names would be shadowed
RESERVED = ("uptest/main.x86_64",)
#: where an update's member list is kept when no --cache-dir is given (SpkUpdate.index):
#: a few hundred KB per update, never the update itself.  /var/tmp, not /tmp: WSL empties
#: /tmp whenever the distro restarts, and the tab's next plan read every update again
#: (the preview's picture waits behind the plan: they share one worker)
INDEX_CACHE = os.environ.get("SPK_MULTI_INDEX") or (
    "/var/tmp/pad_spkmulti" if os.path.isdir("/var/tmp")
    else os.path.join(tempfile.gettempdir(), "pad_spkmulti"))


#: PAD-1598: a cache entry (an update's unpacked layer, its member list) nobody has used for this
#: long goes; a use touches it.  An update has ONE of each: keyed by its name, size and a quick
#: hash of its content, so a re-downloaded or re-copied update finds the copy it left before
#: (the key once held the file's modified time: every copy unpacked the 2 GB again, and kept it).
#: Never "the newest per name": a title's mod builds are named as its stock update is (code_UM.pkg),
#: and one multi-boot reads both.
CACHE_DAYS = 30
#: what a half-written entry left by a run that died is, after this long
CACHE_PART_SECS = 24 * 3600
#: the layer and list names: <name>.<size>.<quick hash>.<kind>, and before PAD-1598
#: <name>.<size>.<mtime>.<layer kind> / <name>.<path hash>.<size>.<mtime>.index.json
_ENTRY = re.compile(r"^(?P<stem>.+?)\.(?P<size>\d+)\.(?P<qh>[0-9a-f]{12})\.(?P<kind>tar\.gz|zip|index\.json)$")
_OLD_LAYER = re.compile(r"^(?P<stem>.+?)\.(?P<size>\d+)\.(?P<mtime>\d+)\.(?P<kind>tar\.gz|zip)$")
_OLD_INDEX = re.compile(r"^(?P<stem>.+?)\.[0-9a-f]{10}\.(?P<size>\d+)\.(?P<mtime>\d+)\.(?P<kind>index\.json)$")
_PART = re.compile(r"\.(?:tar\.gz|zip|index\.json)(?:\.part|\.tmp\d+)$")
#: entries this process has in hand: never tidied away under it
_IN_USE = set()


def _cache_entry(name):
    """(stem, size, kind, new form?) of a Spooky cache entry's file name, or None (the folder is
    shared: Stern's card lists live beside these and are never ours to touch)"""
    m = _ENTRY.match(name)
    if m:
        return m.group("stem"), int(m.group("size")), m.group("kind"), True
    m = _OLD_LAYER.match(name) or _OLD_INDEX.match(name)
    if m:
        return m.group("stem"), int(m.group("size")), m.group("kind"), False
    return None


def quick_hash(path, size=None, span=1 << 20):
    """12 hex digits from a file's size, first and last MiB: what tells one update from another of
    the same name in a blink (a re-copy keeps it, a changed file does not)"""
    size = os.path.getsize(path) if size is None else size
    h = hashlib.sha1(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(span))
        if size > span:
            f.seek(max(span, size - span))
            h.update(f.read(span))
    return h.hexdigest()[:12]


def _touch(path):
    try:
        os.utime(path, None)
    except OSError:
        pass


def tidy_cache(cdir, now=None, days=CACHE_DAYS):
    """PAD-1598: the cache folder down to what earns its room - nothing unused for *days*, no
    half-written file of a run that died, and nothing named the way it was before PAD-1598 (by
    the update's modified time: nothing reads those any more, and a re-copied update had left one
    each time).  Only names :func:`_cache_entry` knows are looked at; an entry this process holds
    is never taken.  -> bytes freed."""
    now = time.time() if now is None else now
    try:
        names = os.listdir(cdir)
    except OSError:
        return 0
    gone = []
    for name in names:
        p = os.path.join(cdir, name)
        try:
            st = os.stat(p)
        except OSError:
            continue
        if _PART.search(name):
            if now - st.st_mtime >= CACHE_PART_SECS:
                gone.append((p, st.st_size))
            continue
        e = _cache_entry(name)
        if e is None:
            continue
        if not e[3] or now - st.st_mtime >= days * 86400:
            gone.append((p, st.st_size))
    freed = 0
    for p, sz in gone:
        if p in _IN_USE:
            continue
        try:
            os.remove(p)
            freed += sz
        except OSError:
            pass
    return freed


def _gb(n):
    return "%.2f GB" % (n / 1e9) if n is not None else "?"


def split_list(s):
    return bof.split_list(s)


def _spooky():
    """the Spooky plugin's format and GPG helpers (imported late: plan --help needs none)"""
    from pinball_decryptor.plugins.spooky import formats, gpg, games
    return formats, gpg, games


# ============================================================================== the images
def tar_stream(f):
    """The open file or pipe *f*, a tar or a tar.gz, as a tarfile read once.  tarfile's own "r|gz" stops
    at the end of the first gzip piece, and a multi-boot has several"""
    f = f if hasattr(f, "peek") else io.BufferedReader(f)
    if f.peek(2)[:2] == b"\x1f\x8b":
        f = gzip.GzipFile(fileobj=f)
    return tarfile.open(fileobj=f, mode="r|", bufsize=1 << 18)


class SpkUpdate:
    """One Spooky update file: its title, how it is packed, and - read once and cached - every
    member as a build path (uptest/..., assets/...) with its size and sha1."""

    def __init__(self, path, cache_dir=None):
        self.path = os.path.abspath(path)
        if not os.path.isfile(self.path):
            raise Refused("%s does not exist" % self.path)
        formats, _gpg, _games = _spooky()
        gf = formats.detect_game(self.path)
        if gf is None or gf.game_key not in TITLES:
            what = gf.game_name if gf is not None and gf.game_key else "not a Spooky update the menu takes"
            raise Refused("%s: %s (a multi-boot takes Beetlejuice, Scooby-Doo, Texas Chainsaw, Evil Dead, "
                          "Looney Tunes, Halloween, Ultraman, Rick and Morty and Alice Cooper updates)"
                          % (os.path.basename(self.path), what))
        self.key = gf.game_key
        self.game = gf.game_name
        self.fmt = gf.format_type
        self.title = TITLES[self.key]
        self.cache_dir = cache_dir
        self.kept = None
        self.plain = self.fmt == "plain_tar"
        self._tar = None
        self.size = os.path.getsize(self.path)
        self._index = None
        self._key = None

    # -- the cache (PAD-1598)
    def stem(self):
        return re.sub(r"[^\w.-]", "_", os.path.basename(self.path))

    def cache_key(self):
        """<name>.<size>.<quick hash>: the same for a re-copy of this update, not for another file.
        A plain tar has no checksum at its end, so its time counts too: two builds of Looney Tunes
        can differ in the middle alone"""
        if self._key is None:
            qh = quick_hash(self.path, self.size)
            if self.plain:
                qh = hashlib.sha1(("%s %d" % (qh, os.stat(self.path).st_mtime_ns)).encode()).hexdigest()[:12]
            self._key = "%s.%d.%s" % (self.stem(), self.size, qh)
        return self._key

    def _cached(self, cdir, kind):
        """this update's *kind* entry in *cdir*, touched (a use) and held, or None.  One from
        before PAD-1598 is never taken for it: the same name and size can be another file (two
        plain-tar Looney Tunes builds pad to the same size), and its list would build the wrong one"""
        out = os.path.join(cdir, "%s.%s" % (self.cache_key(), kind))
        if not os.path.isfile(out):
            return None
        _touch(out)
        _IN_USE.add(out)
        return out

    def _kept(self, cdir, path):
        """*path* is this update's entry in *cdir* now: hold it, and tidy the rest"""
        _IN_USE.add(path)
        tidy_cache(cdir)

    # -- the plain tar under the packing
    def tar_path(self, work):
        """the update as a tar(.gz) tarfile can read: itself, or its GPG layer taken off into
        the cache - one per update, found again by a re-copy of it (PAD-1598) - or, with no
        --cache-dir, into this run's *work* folder"""
        if self.fmt in ("tar_gz", "plain_tar"):
            return self.path
        if self._tar and os.path.isfile(self._tar):
            return self._tar
        _f, gpg, games = _spooky()
        base = self.cache_dir or work
        os.makedirs(base, exist_ok=True)
        kind = "zip" if self.fmt in AES_FMTS else "tar.gz"
        out = (self._cached(base, kind) if self.cache_dir else None) \
            or os.path.join(base, "%s.%s" % (self.cache_key(), kind))
        part = out + ".tmp%d" % os.getpid()
        if not os.path.isfile(out) and self.fmt in AES_FMTS:
            say("unpacking %s's encryption layer" % os.path.basename(self.path))
            try:
                sp.aes_decrypt(self.path, part, self.fmt)
            except sp.Refused as e:
                raise Refused(str(e))
            os.replace(part, out)
        if not os.path.isfile(out):
            say("unpacking %s's %s layer" % (os.path.basename(self.path),
                                             "signature" if self.fmt == "gpg_tar_gz" else "encryption"))
            if self.fmt == "gpg_tar_gz":
                gpg.strip_gpg_signature(self.path, part)
            elif self.fmt in games.GPG_PASSPHRASES:
                gpg.decrypt_gpg_symmetric(self.path, part, games.GPG_PASSPHRASES[self.fmt])
            else:
                raise Refused("%s: packed as %s, which a multi-boot cannot take" % (
                    os.path.basename(self.path), self.fmt))
            os.replace(part, out)
        if self.cache_dir:
            self._kept(base, out)
        self._tar = out
        return out

    def build_path(self, name):
        """an archive member's name -> where it sits in a build (uptest/... on a flat title)"""
        name = name.replace("\\", "/")
        while name.startswith("./"):
            name = name[2:]
        name = name.strip("/")
        if not name or name.startswith("/") or ".." in name.split("/"):
            return None
        return ("uptest/" + name) if self.title["flat"] else name

    def members(self, work):
        """(TarInfo, build path) for every member, in archive order, as a stream.  A GPG-
        packed update is read straight off `gpg --decrypt` when there is a gpg (and its
        layer is not unpacked already): writing a 2 GB Beetlejuice tar out first and reading
        it back doubled the first plan of the tab, which the preview waits behind."""
        if self.fmt in AES_FMTS:
            for r, ti, name in sp.zip_members(self.tar_path(work)):
                bp = self.build_path(name)
                if bp is not None:
                    yield r, ti, bp
            return
        proc, src = self._gpg_stream(), None
        try:
            src = proc.stdout if proc else open(self.tar_path(work), "rb")
            with tar_stream(src) as tf:
                for ti in tf:
                    bp = self.build_path(ti.name)
                    if bp is None:
                        continue
                    yield tf, ti, bp
        finally:
            if src:
                src.close()
            if proc:
                proc.kill()
                proc.wait()
                shutil.rmtree(proc.pad_home, ignore_errors=True)

    def _gpg_stream(self):
        """`gpg --decrypt` of this update on a pipe, or None (not GPG-packed, already
        unpacked into the cache, or no gpg here)"""
        if self.fmt in ("tar_gz", "plain_tar") + AES_FMTS or (self._tar and os.path.isfile(self._tar)):
            return None
        if self.cache_dir:                  # unpacked by an earlier run: read that, decrypt nothing
            kept = self._cached(self.cache_dir, "tar.gz")
            if kept:
                self._tar = kept
                return None
        _f, gpg, games = _spooky()
        exe = gpg._find_gpg()
        if not exe or (self.fmt != "gpg_tar_gz" and self.fmt not in games.GPG_PASSPHRASES):
            return None
        import subprocess
        home = tempfile.mkdtemp(prefix="spkgpg.")
        cmd = [exe, "--homedir", home, "--batch", "--yes", "--no-default-keyring"]
        if self.fmt != "gpg_tar_gz":
            cmd += ["--passphrase", games.GPG_PASSPHRASES[self.fmt]]
        cmd += ["--decrypt", self.path]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        proc.pad_home = home
        return proc

    def index(self, work):
        """{build path: (kind, size, sha1 or link target, mode)} - every member, hashed once and
        kept: in --cache-dir, else in INDEX_CACHE.  The tab plans again on every change of the
        list, and reading a 2 GB signed update through gpg takes a minute or two; its list,
        kept by name, size and a quick hash, makes every plan after the first instant."""
        if self._index is not None:
            return self._index
        cache = None
        cdir = self.cache_dir or INDEX_CACHE
        try:
            os.makedirs(cdir, exist_ok=True)
        except OSError:
            cdir = None
        if cdir:
            # keyed by name, size and quick hash (PAD-1598): a re-copied update is not read again
            cache = self._cached(cdir, "index.json") or os.path.join(cdir, self.cache_key() + ".index.json")
            if os.path.isfile(cache):
                try:
                    with open(cache, encoding="utf-8") as f:
                        self._index = {k: tuple(v) for k, v in json.load(f).items()}
                    self._kept(cdir, cache)
                    return self._index
                except (OSError, ValueError):
                    pass
        idx = collections.OrderedDict()
        say("reading %s" % os.path.basename(self.path))
        for tf, ti, bp in self.members(work):
            if ti.isdir():
                idx[bp] = ("d", 0, "", ti.mode)
            elif ti.issym() or ti.islnk():
                idx[bp] = ("l", 0, ti.linkname, ti.mode)
            elif ti.isfile():
                h = hashlib.sha1()
                f = tf.extractfile(ti)
                while True:
                    b = f.read(1 << 20)
                    if not b:
                        break
                    h.update(b)
                    PROGRESS.add(len(b))
                idx[bp] = ("f", ti.size, h.hexdigest(), ti.mode)
        if cache:
            part = cache + ".tmp%d" % os.getpid()
            try:
                with open(part, "w", encoding="utf-8") as f:
                    json.dump(idx, f)
                os.replace(part, cache)
                self._kept(cdir, cache)
            except OSError:
                pass
        self._index = idx
        return idx

    def unpacked(self, work):
        return sum(v[1] for v in self.index(work).values())

    def ident(self, work):
        """One id for everything in the update"""
        return pu.content_id((p,) + tuple(v) for p, v in self.index(work).items())


class KeptUpdate:
    """A build of the old multi-boot whose own file is not on this computer: it stays as it is"""

    def __init__(self, row, build):
        self.kept = row
        self.path = row.get("source") or ""
        self.key = row.get("title") or build.get("title")
        self.title, self.game = TITLES[self.key], row.get("game")
        self.fmt, self.size = build.get("format"), row.get("size") or 0
        self.plain = self.fmt == "plain_tar"

    def ident(self, work):
        return None


class Old:
    """The finished multi-boot an update starts from"""

    def __init__(self, u, got):
        self.u, self.got = u, got
        self.build = _json(got.get(mkc.BUILD_MANIFEST))
        self.rows = pu.old_rows(self.build)
        self.conf = parse_conf(got["images.conf"].decode("utf-8", errors="replace"))
        self.folders = _folders(got)
        self.matched = []                   # each new build's build in here, or None

    def row_of(self, path):
        return next((r for r in self.rows if pu.known(r) and pu.same_path(r.get("source"), path)), None)

    def removed(self, m):
        return got_removed(self.got).get(self.folders.get(m), [])


def _json(data):
    try:
        out = json.loads((data or b"{}").decode("utf-8") or "{}", object_pairs_hook=collections.OrderedDict)
    except ValueError:
        out = None
    return out if isinstance(out, dict) else collections.OrderedDict()


def _folders(got):
    """{k: the number of the d<n> folder build k's files are in}, from builds.txt"""
    return {int(m.group(1)): int(m.group(2)) for m in re.finditer(
        r"^b(\d+)[ \t]+d(\d+)[ \t]*\r?$", got.get("builds.txt", b"").decode("utf-8", "replace"), re.M)}


def got_removed(got):
    """{n: the files d<n>.removed lists}"""
    out = {}
    for name, data in got.items():
        m = re.match(r"^d(\d+)\.removed$", name)
        if m:
            out[int(m.group(1))] = [p for p in data.decode("utf-8").splitlines() if p]
    return out


def _inputs(a, work, old=None):
    if not a.extra:
        raise Refused("a multi-boot needs at least two images: --primary (the stock build) and one --extra")
    if 1 + len(a.extra) > MAX_IMAGES:
        raise Refused("at most %d images in one Spooky multi-boot" % MAX_IMAGES)
    cache = getattr(a, "cache_dir", None)
    us = []
    for p in [a.primary] + list(a.extra):
        row = old.row_of(p) if old and not os.path.isfile(p) else None
        us.append(KeptUpdate(row, old.build) if row else SpkUpdate(p, cache))
    for i, u in enumerate(us[1:], 1):
        if u.title["family"] != us[0].title["family"]:
            raise Refused("image %d (%s) is %s, the primary is %s: every build on one machine must be the "
                          "same game (Halloween and Ultraman are the one pair that share a machine)"
                          % (i, os.path.basename(u.path), u.game, us[0].game))
    for u in us:
        if u.kept:
            continue
        idx = u.index(work)
        prog = u.title["program"]
        if prog not in idx or idx[prog][0] != "f":
            raise Refused("%s has no game program (%s): the machine's install would refuse it"
                          % (os.path.basename(u.path), "main.x86_64" if u.title["flat"] else prog))
        if pad_of(u.title) + "images.conf" in idx or sp.MARK in idx:
            raise Refused("%s is a multi-boot already: add the builds it was made from instead"
                          % os.path.basename(u.path))
    return us


def diff(base, other):
    """build paths of *other* that differ from *base* (new or changed), and those it lacks"""
    changed = [p for p, v in other.items() if base.get(p) != v and not (v[0] == "d" and p in base)]
    removed = [p for p in base if p not in other]
    # a folder the build lacks takes everything under it: list the folder only
    top = [p for p in removed if not any(p.startswith(q + "/") for q in removed if base[q][0] == "d")]
    return changed, top


Diff = collections.namedtuple("Diff", "changed removed size count")


def diffs_of(us, work, old=None):
    """{k: Diff} of every build after the first.  One whose file is not here is as the old multi-boot has it"""
    out, base = {}, None if us[0].kept else us[0].index(work)
    for k, u in enumerate(us[1:], 1):
        if u.kept or us[0].kept:
            row = old.rows[old.matched[k]]
            out[k] = Diff(None, old.removed(old.matched[k]), row.get("changed_size") or 0, row.get("files") or 0)
            continue
        idx = u.index(work)
        ch, rm = diff(base, idx)
        out[k] = Diff(set(ch), rm, sum(idx[p][1] for p in ch), len(ch))
    return out


def folders_of(us, old=None):
    """The number of each build's d<n> folder: a build that is the same keeps its own"""
    kept = {k: old.folders.get(m, m) for k, m in enumerate(old.matched) if k and m is not None} if old else {}
    free = (n for n in range(1, 2 * MAX_IMAGES) if n not in kept.values())
    return {k: kept[k] if k in kept else next(free) for k in range(1, len(us))}


def piece_of(k, u, work, diffs, folders, old=None):
    """What build k's packed files are: the same key, the same files in the update"""
    if old and old.matched[0] == 0 and old.matched[k] is not None:
        return old.rows[old.matched[k]].get("piece")
    if k == 0:
        return "b0:" + u.ident(work)[:32]
    idx = u.index(work)
    return "d%d:%s" % (folders[k], pu.content_id((p,) + tuple(idx[p]) for p in diffs[k].changed)[:32])


def targets_of(us):
    return ["b%d" % k for k in range(len(us))]


# ============================================================================== plan
def make_plan(a, work):
    us = _inputs(a, work)
    base = us[0].index(work)
    builds = []
    for u in us[1:]:
        ch, rm = diff(base, u.index(work))
        idx = u.index(work)
        builds.append({"changed": ch, "removed": rm, "bytes": sum(idx[p][1] for p in ch)})
    media = mkc.plan_media(a.media_dir, len(us)) if getattr(a, "media_dir", None) else None
    menu = 3_500_000 + (media["total"] if media else 0)
    b0 = us[0].unpacked(work)
    # compressed: b0 as the primary file is; the builds' files at the primary's own ratio
    ratio = us[0].size / max(b0, 1)
    total = us[0].size + int(sum(b["bytes"] for b in builds) * ratio) + menu
    unpacked = b0 + sum(b["bytes"] for b in builds) + menu
    return {"us": us, "builds": builds, "media": media, "menu": menu, "total": total, "unpacked": unpacked}


def print_plan(plan):
    us = plan["us"]
    t = us[0].title
    print("== layout: one %s update under the primary's name (%s); the machine's own install puts it in "
          "/game/code/uptest, its desktop starts the launcher; image 0 = the primary, carried whole; every "
          "other image = its own files over it, made on the machine the first time the menu starts"
          % (us[0].game, os.path.basename(us[0].path)))
    games = list(collections.OrderedDict.fromkeys(u.game for u in us))
    if len(games) > 1:
        print("== games: %s on one machine (one cabinet, board and wiring); each keeps its own settings "
              "and scores" % " + ".join(games))
    print("== game code versions")
    for i, u in enumerate(us):
        kind = "whole (the stock build)" if i == 0 else "%d changed, %d removed" % (
            len(plan["builds"][i - 1]["changed"]), len(plan["builds"][i - 1]["removed"]))
        print("  %d  b%d  %s  (%s)" % (i, i, os.path.basename(u.path), kind))
    print("== bytes in the update")
    print("image-size 0 b0 %d %s, whole" % (us[0].size, os.path.basename(us[0].path)))
    for i, b in enumerate(plan["builds"], 1):
        print("image-size %d b%d %d %s's own files (%s unpacked)"
              % (i, i, int(b["bytes"] * us[0].size / max(us[0].unpacked(None), 1)),
                 os.path.basename(us[i].path), _gb(b["bytes"])))
    print("image-size overhead %d the menu, its pictures and the launcher" % plan["menu"])
    print("upd-size %d estimated multi-boot update" % plan["total"])
    # on the machine: the file in /game/tmp, it unpacked, the old build backed up, the new copy
    if t["proc"]:
        # codeupdate empties the game's folder first and unpacks it there (the package itself
        # is decrypted on a partition of its own): the folder needs what the package holds,
        # and every build beyond b0 only its own files (hard links to b0's)
        need = plan["unpacked"]
        print("machine-free %d for the game's folder (the stock build, the other builds' own files, the menu)"
              % need)
    else:
        need = plan["total"] + 2 * plan["unpacked"] + us[0].unpacked(None)
        print("machine-free %d while it installs (the file, it unpacked and copied in, the old build backed up)"
              % need)
    if t["free"]:
        print("machine: a factory %s has %s free for it: %s" % (
            us[0].game, _gb(t["free"]), "fits" if need < t["free"] else "TOO BIG - fewer builds"))
    ok32 = plan["total"] + FAT32_MARGIN <= FAT32_MAX
    print("fat32: %s (one file on a FAT32 stick holds at most %s; an exFAT or NTFS stick has no limit)"
          % ("fits" if ok32 else "TOO BIG", _gb(FAT32_MAX)))
    best = None
    for k, cap in USB_SIZES.items():
        ok = plan["total"] <= cap
        print("fits USB %s stick size %d: %s (spare %d)" % (k, cap, "YES" if ok else "NO", cap - plan["total"]))
        if ok and best is None:
            best = k
    print("stick: %s" % (best or "none of %s is big enough" % ", ".join(USB_SIZES)))


# ============================================================================== the conf
def render_conf(targets, titles, subtitles, default, timeout, rows, sound_move, sound_confirm, volume, **kw):
    return bof.render_conf(targets, titles, subtitles, default, timeout, rows, sound_move, sound_confirm,
                           volume, SWITCHES, header=CONF_HEADER, font=False, **kw)


def parse_conf(text):
    return bof.parse_conf(text)


def default_titles(us):
    out = [(us[0].title["name"], "Stock %s" % _stem(us[0].path))]
    for u in us[1:]:
        out.append((u.title["name"], _stem(u.path)))
    return out


def _stem(path):
    b = os.path.basename(path)
    return re.sub(r"\.(beetlejuice|scooby|looney|ed|pkg)$", "", b, flags=re.I)


def conf_from_args(a, targets, media, titles_default, subtitles_default):
    if getattr(a, "conf", None):
        with open(a.conf, encoding="utf-8") as f:
            text = f.read()
        if [p for p, _t, _s in parse_conf(text)["images"]] != list(targets):
            raise Refused("--conf %s does not list %r" % (a.conf, list(targets)))
        return text
    titles = split_list(a.titles) or list(titles_default)
    subtitles = split_list(a.subtitles) if a.subtitles is not None else list(subtitles_default)
    rows, move, confirm, volume = ([], None, None, None)
    if media:
        rows, move, confirm, volume = media["rows"], media["sound_move"], media["sound_confirm"], media["volume"]
    if a.volume is not None:
        volume = a.volume
    footer = None if a.footer_own else a.footer
    return render_conf(targets, titles, subtitles, a.default or 0, 15 if a.timeout is None else a.timeout,
                       rows, move, confirm, volume, theme=a.theme, colors=mkc.parse_color_flags(a.color),
                       heading=a.heading, text_size=a.text_size, counter=a.counter,
                       countdown_word=a.countdown_word, footer=footer, learn=bool(getattr(a, "learn", False)),
                       default_card=getattr(a, "default_card", None),
                       back_hold=getattr(a, "back_hold", None),
                       backdrop=(media or {}).get("backdrop"),
                       soundtrack=(media or {}).get("soundtrack"))


def spk_conf(title, keys=None):
    """*keys*: each build's title (b0 first).  A multi-boot of more than one game names them
    (title=b<k> <key>), with the files in /game each game keeps its own (own=, seed=)."""
    l, r, s = title["sw"]
    lines = ["# spk.conf - the machine, for the launcher; written by mkspkmulti.py",
             "board=%s" % title["board"], "L=%d" % l, "R=%d" % r, "S=%d" % s,
             "B=%d" % BACK_SWITCH[title["board"]]]
    lines += ["root=%s %s" % kv for kv in title["roots"]]
    if keys and len(set(keys)) > 1:
        lines += ["title=b%d %s" % kv for kv in enumerate(keys)]
        if title["own"]:
            lines.append("own=%s" % " ".join(title["own"]))
        lines += ["seed=%s %s" % kv for kv in title["seed"]]
    return "\n".join(lines) + "\n"


def keys_of_conf(text):
    """the build titles an spk.conf names (title=b<k> <key>), b0 first; [] when it names none"""
    got = {}
    for ln in text.splitlines():
        m = re.match(r"^title=b(\d+)\s+(\S+)", ln.strip())
        if m:
            got[int(m.group(1))] = m.group(2)
    return [got[k] for k in sorted(got)] if sorted(got) == list(range(len(got))) else []


def builds_text(folders):
    """*folders*: {k: the number of the d<n> folder build k's files are in}"""
    out = ["# builds.txt - b<k> <its files under pad/> (laid over b0; <files>.removed = what it lacks); "
           "written by mkspkmulti.py"]
    out += ["b%d d%d" % kv for kv in sorted(folders.items())]
    return "\n".join(out) + "\n"


# ============================================================================== the archive
def check_selector_dir(d, title=None):
    if not d or not os.path.isdir(d):
        raise Refused("--selector-dir %s is not a directory (ensurespkselect.sh installs one)" % d)
    need = [n for n, (_m, req) in SELECTOR_FILES.items() if req]
    if title is not None and title["proc"]:
        need = [n for n, _m in sp.SELECTOR_FILES if n != "font.ttf"]
    for name in need:
        if not os.path.isfile(os.path.join(d, name)):
            raise Refused("--selector-dir %s has no %s (ensurespkselect.sh installs it)" % (d, name))


def _font_src(selector_dir):
    src = os.path.join(selector_dir, "font.ttf") if selector_dir else ""
    if src and os.path.isfile(src):
        return src
    if os.path.isfile(HOST_FONT):
        return HOST_FONT
    raise Refused("no font.ttf in %s and no %s on this Linux: the menu would have nothing to draw its "
                  "words with (apt install fonts-dejavu-core)" % (selector_dir, HOST_FONT))


class _Out:
    """the output tar: names relative to the archive root, the prefix a nested title needs"""

    def __init__(self, tf, flat):
        self.tf = tf
        self.pre = "" if flat else "uptest/"
        self.when = time.time()
        self.dirs = set()

    def _dir(self, name):
        parts = name.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            d = "/".join(parts[:i])
            if d not in self.dirs:
                self.dirs.add(d)
                ti = tarfile.TarInfo(d)
                ti.type, ti.mode, ti.mtime = tarfile.DIRTYPE, 0o755, self.when
                self.tf.addfile(ti)

    def data(self, rel, data, mode=0o644):
        name = self.pre + rel
        self._dir(name)
        ti = tarfile.TarInfo(name)
        ti.size, ti.mode, ti.mtime = len(data), mode, self.when
        self.tf.addfile(ti, io.BytesIO(data))

    def file(self, rel, src, mode=0o644):
        name = self.pre + rel
        self._dir(name)
        ti = self.tf.gettarinfo(src, arcname=name)
        ti.mode, ti.uid, ti.gid, ti.uname, ti.gname = mode, 0, 0, "", ""
        with open(src, "rb") as f:
            self.tf.addfile(ti, f)

    def member(self, rel, ti, f=None, linkname=None):
        """an input member under a new name, its kind, mode and time kept (a hard link's
        target given as its new archive name)"""
        name = self.pre + rel
        self._dir(name)
        n = tarfile.TarInfo(name)
        n.type, n.mode, n.mtime = ti.type, ti.mode, ti.mtime
        n.linkname = linkname if linkname is not None else ti.linkname
        n.size = ti.size if ti.isfile() else 0
        if ti.isdir():
            self.dirs.add(name)
        self.tf.addfile(n, f)


def _write_menu(out, a, conf, title, folders, manifest, media, media_dir, removed, keys=None):
    out.data("main.x86_64", open(os.path.join(a.selector_dir, "padselect.sh"), "rb").read(), 0o755)
    pad = PAD + "/"
    for name, (mode, _req) in SELECTOR_FILES.items():
        if name == "padselect.sh":
            continue
        src = _font_src(a.selector_dir) if name == "font.ttf" else os.path.join(a.selector_dir, name)
        if name != "font.ttf" and not SELECTOR_FILES[name][1] and not os.path.isfile(src):
            continue                      # an optional file this selector dir lacks
        out.file(pad + name, src, mode)
    out.data(pad + "images.conf", conf.encode("utf-8"))
    out.data(pad + "builds.txt", builds_text(folders).encode("utf-8"))
    out.data(pad + "spk.conf", spk_conf(title, keys).encode("utf-8"))
    out.data(pad + mkc.BUILD_MANIFEST, (json.dumps(manifest, indent=1) + "\n").encode("utf-8"))
    for k, rm in removed.items():
        out.data(pad + "d%d.removed" % k, ("".join(p + "\n" for p in rm)).encode("utf-8"))
    if media:
        for name, src in sorted(media["files"].items()):
            out.file(pad + "media/" + name, src)
        out.file(pad + mkc.MEDIA_MANIFEST, os.path.join(media_dir, mkc.MEDIA_MANIFEST))


class _Into:
    """What tarfile writes into: a gzip piece, or the plain tar itself"""

    def __init__(self, w):
        self.w, self.at = w, 0

    def write(self, data):
        self.w.write(data)
        self.at += len(data)
        return len(data)

    def tell(self):
        return self.at


class _Tar:
    """The update's tar(.gz), written a piece at a time"""

    def __init__(self, path, gz, flat):
        self.f, self.flat = open(path, "wb"), flat
        self.gz = pu.GzOut(self.f) if gz else None

    def piece(self, key):
        """Where the next piece's members go.  Never close()d: the tar's end mark comes once"""
        if self.gz:
            self.gz.begin(key)
        return _Out(tarfile.open(fileobj=_Into(self.gz or self.f), mode="w"), self.flat)

    def copy(self, piece):
        with open(piece.path, "rb") as src:
            if self.gz:
                self.gz.copy(src, piece.at, piece.size, PROGRESS)
            else:
                pu.copy_range(src, piece.at, piece.size, self.f, PROGRESS)

    def finish(self):
        end = b"\0" * tarfile.RECORDSIZE
        if self.gz:
            self.gz.begin("end")
            self.gz.write(end)
            self.gz.end()
        else:
            self.f.write(end[:tarfile.RECORDSIZE - self.f.tell() % tarfile.RECORDSIZE].ljust(1024, b"\0"))

    def close(self):
        if self.gz:
            self.gz.close()
        self.f.close()


Part = collections.namedtuple("Part", "path at size")


def _plain_parts(path, flat):
    """{"b0" or "d<k>": Part} of a finished plain tar, found by its headers alone"""
    out, start, last = {}, None, None
    pre = ("" if flat else "uptest/") + PAD + "/"
    with tarfile.open(path, "r:") as tf:
        for ti in tf:
            m = re.match(r"^%s([bd]\d+)(/|$)" % re.escape(pre), ti.name)
            end = ti.offset_data + (((ti.size + 511) // 512) * 512 if ti.isfile() else 0)
            if m and m.group(1) != last:
                last = m.group(1)
                out[last] = Part(path, ti.offset if start is None else start, 0)
            if m:
                out[last] = Part(path, out[last].at, end - out[last].at)
            # a piece starts with the folders above it
            start = None if m or not ti.isdir() else ti.offset if start is None else start
    return out


def _parts(old, work):
    """{piece key: Part}: what of the old multi-boot can be taken over as it is"""
    tar = old.u.tar_path(work)
    if not old.u.plain:
        return {p.key: Part(tar, p.at, p.size) for p in pu.pieces(tar)}
    by = _plain_parts(tar, old.u.title["flat"])
    return {r["piece"]: by[r["folder"]] for r in old.rows if r.get("piece") and r.get("folder") in by}


def _pack(us0, tar_tmp, out_path):
    """the plain tar(.gz) written -> the update, packed as the primary was"""
    _f, gpg, games = _spooky()
    if us0.fmt in ("tar_gz", "plain_tar"):
        shutil.move(tar_tmp, out_path)      # the work folder can sit on another drive (PAD-2483)
    elif us0.fmt == "gpg_tar_gz":
        say("signing it as a Beetlejuice update (the machine installs it in developer mode)")
        gpg.sign_beetlejuice(tar_tmp, out_path)
    elif us0.fmt in games.GPG_PASSPHRASES:
        say("encrypting it with %s's passphrase" % us0.game)
        gpg.encrypt_gpg_symmetric(tar_tmp, out_path, games.GPG_PASSPHRASES[us0.fmt])
    else:
        raise Refused("cannot pack a %s update" % us0.fmt)


def _place(path, write):
    """write(<path>.part), then in its place"""
    part = path + ".part"
    try:
        write(part)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.unlink(part)


def _manifest(us, work, diffs, folders, old=None):
    rows = []
    for k, u in enumerate(us):
        d = diffs.get(k)
        row = collections.OrderedDict(u.kept) if u.kept else collections.OrderedDict([
            ("index", k), ("build", "b%d" % k), ("source", u.path), ("name", os.path.basename(u.path)),
            ("game", u.game), ("title", u.key), ("size", u.size)])
        row.update(index=k, build="b%d" % k, files=d.count if d else None,
                   removed=len(d.removed) if d else None, changed_size=d.size if d else None,
                   folder="d%d" % folders[k] if k else "b0", piece=piece_of(k, u, work, diffs, folders, old))
        if not u.kept:
            row["id"], row["source_id"] = u.ident(work), pu.quick_id(u.path, u.plain)
        rows.append(row)
    return collections.OrderedDict([
        ("tool", TOOL), ("version", VERSION), ("written", time.strftime("%Y-%m-%dT%H:%M:%S")),
        ("title", us[0].key), ("game", us[0].game), ("format", us[0].fmt), ("images", rows)])


def build_update(a):
    work = tempfile.mkdtemp(prefix="spkmulti.", dir=a.workdir or None)
    try:
        us = _inputs(a, work)
        out = os.path.abspath(a.out)
        want = os.path.basename(us[0].path)
        if os.path.isdir(out):
            out = os.path.join(out, want)
        _check_name(out, want)
        out = os.path.abspath(check_output_path(out, [u.path for u in us], force=a.force))
        check_selector_dir(a.selector_dir, us[0].title)
        media = mkc.plan_media(a.media_dir, len(us)) if a.media_dir else None
        tdef = default_titles(us)
        conf = conf_from_args(a, targets_of(us), media, [t for t, _s in tdef], [s for _t, s in tdef])
        _make(a, us, work, out, conf, media, a.media_dir, diffs_of(us, work), folders_of(us))
        return 0
    finally:
        if not getattr(a, "keep_work", False):
            shutil.rmtree(work, ignore_errors=True)


def _check_name(out, want):
    if os.path.basename(out) != want:
        raise Refused("--out %s: the machine's update menu lists the title's own names, so the "
                      "multi-boot keeps the primary's (%s) - in another folder" % (os.path.basename(out), want))


def _make(a, us, work, out, conf, media, media_dir, diffs, folders, old=None):
    """The whole update into *out*.  *old*: the multi-boot whose unchanged builds are taken over"""
    manifest = _manifest(us, work, diffs, folders, old)
    removed = {folders[k]: d.removed for k, d in diffs.items()}
    if us[0].title["proc"]:
        _build_proc(a, us, work, out, conf, manifest, media, media_dir, diffs, folders, removed, old)
    else:
        _build_tar(a, us, work, out, conf, manifest, media, media_dir, diffs, folders, removed, old)
    say("wrote %s (%s)" % (out, _gb(os.path.getsize(out))))
    if os.path.getsize(out) > FAT32_MAX:
        say("warning: %s is bigger than a FAT32 stick holds in one file (%s): use an exFAT or NTFS "
            "stick" % (out, _gb(FAT32_MAX)))
    say("on the machine: install it the way every %s update is installed; the menu shows from the "
        "next power-up" % us[0].game)


def _bytes_of(k, u, work, diffs):
    return diffs[k].size if k else u.unpacked(work)


def _build_tar(a, us, work, out, conf, manifest, media, media_dir, diffs, folders, removed, old):
    gz = us[0].fmt != "plain_tar"
    tar_tmp = os.path.join(work, "multi.tar" + (".gz" if gz else ""))
    keys = [r["piece"] for r in manifest["images"]]
    have = _parts(old, work) if old else {}
    for k, u in enumerate(us):
        if u.kept and keys[k] not in have:
            raise Refused("the files of %s are not in the multi-boot, and its own file is not on this computer. Put "
                          "that file back first" % (u.path or "a build"))
    PROGRESS.start(max(sum(have[key].size if key in have else _bytes_of(k, us[k], work, diffs)
                           for k, key in enumerate(keys)), 1), "update")
    w = _Tar(tar_tmp, gz, us[0].title["flat"])
    try:
        # the menu first: inspect reads it without the rest
        _write_menu(w.piece("menu"), a, conf, us[0].title, folders, manifest, media, media_dir, removed,
                    [u.key for u in us])
        for k, u in enumerate(us):
            PROGRESS.step("build %d (%s)" % (k, os.path.basename(u.path)), 0)
            if keys[k] in have:
                w.copy(have[keys[k]])
            else:
                _put_build(w.piece(keys[k]), k, u, work, diffs, folders)
        w.finish()
    finally:
        w.close()
    PROGRESS.finish()
    if old:
        pu.report_reuse(sum(key in have for key in keys), sum(key not in have for key in keys))
        _drop_layer(old.u, work)
    _place(out, lambda part: _pack(us[0], tar_tmp, part))


def _drop_layer(u, work):
    """The old update's unpacked copy is read: gone before the new one is signed, which needs its room"""
    if u._tar and os.path.dirname(os.path.abspath(u._tar)) == os.path.abspath(work):
        os.unlink(u._tar)
        u._tar = None


def _put_build(o, k, u, work, diffs, folders):
    """Build k's own files (the first build's: all of them)"""
    n, tree = 0, "%s/%s/" % (PAD, "d%d" % folders[k] if k else "b0")
    changed = diffs[k].changed if k else None
    for tf_in, ti, bp in u.members(work):
        if k and bp not in changed:
            continue
        if ti.islnk():
            # a hard link names another member of the same input: as it now sits
            # (a build's link whose target did not change is a whole copy instead)
            tgt = u.build_path(ti.linkname)
            if k and tgt not in changed:
                raise Refused("%s: %s is a hard link to an unchanged file; this builder "
                              "cannot carry it" % (os.path.basename(u.path), bp))
            o.member(tree + bp, ti, linkname=o.pre + tree + tgt)
        else:
            o.member(tree + bp, ti, _Meter(tf_in.extractfile(ti)) if ti.isfile() else None)
        n += 1
    say("image %d: %s, %d %s -> b%d" % (
        k, os.path.basename(u.path), n, "members (whole)" if k == 0 else "changed members", k))


def _build_proc(a, us, work, out, conf, manifest, media, media_dir, diffs, folders, removed, old=None):
    """The P-ROC package (mkspkproc.py): the stock build at the root as it came, the menu,
    the launcher and the other builds' files in PAD_MULTIBOOT/, the marker and the hook;
    zipped and encrypted with the title's key.  Every file goes over still compressed."""
    t = us[0].title
    manifest.setdefault("stamp", time.strftime("%Y%m%d%H%M%S"))
    same = [bool(old) and old.matched[0] == 0 and m is not None for m in (old.matched if old else us)]
    stock = _stock_proc(old.u, old.got, work) if same[0] else sp.read_all(us[0], work, {"run-on-update.sh", "xinitrc"})
    zip_tmp = os.path.join(work, "multi.zip")
    PROGRESS.start(max(sum(r["changed_size"] or 0 for r in manifest["images"])
                       + (us[0].size if us[0].kept else us[0].unpacked(work)), 1), "update")
    with zipfile.ZipFile(zip_tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True, compresslevel=6) as zf:
        o = sp.ZipOut(zf)
        _proc_menu(o, a.selector_dir, conf, t, folders, manifest, media, media_dir, removed, stock)
        if any(same):
            # the builds that are the same, under the names they have already
            want = {"d%d" % folders[k] for k, yes in enumerate(same) if yes and k}
            for r, ti, bp in old.u.members(work):
                folder = _proc_folder(t, bp)
                if folder in want or (folder == "b0" and same[0]):
                    o.raw(bp, r, ti)
                    PROGRESS.add(ti.size)
        for k, u in enumerate(us):
            if same[k]:
                continue
            PROGRESS.step("build %d (%s)" % (k, os.path.basename(u.path)), 0)
            n = 0
            for r, ti, bp in u.members(work):
                if k == 0:
                    dest = sp.rename_b0(t, bp)
                    if dest is None:
                        continue
                elif bp not in diffs[k].changed:
                    continue
                else:
                    dest = "%s/d%d/%s" % (sp.PAD_DIR, folders[k], bp)
                o.raw(dest, r, ti)
                PROGRESS.add(ti.size)
                n += 1
            say("image %d: %s, %d %s -> b%d" % (
                k, os.path.basename(u.path), n, "members (whole, in the game's folder)" if k == 0
                else "changed members", k))
    PROGRESS.finish()
    if old:
        pu.report_reuse(sum(same), len(same) - sum(same))
        _drop_layer(old.u, work)
    say("encrypting it with %s's key" % us[0].game)
    _place(out, lambda part: sp.aes_encrypt(zip_tmp, part, us[0].fmt))


def _proc_folder(t, bp):
    """Whose a member of a finished P-ROC package is: "b0", "d<k>", or None for the menu's"""
    if bp == sp.PAD_DIR or bp.startswith(sp.PAD_DIR + "/"):
        m = re.match(r"^d\d+(?=/|$)", bp[len(sp.PAD_DIR) + 1:])
        return m.group(0) if m else None
    # the files the hook takes the place of; Alice Cooper's run-on-update.sh stays the game's own (PAD-2699)
    if bp == sp.MARK or bp == {"rm": "run-on-update.sh", "ac": "uptest/main.x86_64"}[t["hook"]]:
        return None
    return "b0"


def _stock_proc(u, got, work):
    """The first build's own install files, read off the multi-boot"""
    return {"run-on-update.sh": got.get("run-on-update.stock.sh"),
            "xinitrc": sp.read_all(u, work, {"xinitrc"}).get("xinitrc")}


def _proc_menu(o, sel, conf, title, folders, man, media, media_dir, removed, stock):
    try:
        sp.write_menu(o, sel, _font_src(sel), conf, title, builds_text(folders), man, media, media_dir, removed,
                      mkc.BUILD_MANIFEST, mkc.MEDIA_MANIFEST, stock.get("run-on-update.sh"), stock.get("xinitrc"))
    except sp.Refused as e:
        raise Refused(str(e))


class _Meter:
    """a member's stream that moves the progress bar as it is read"""

    def __init__(self, f):
        self.f = f

    def read(self, n=-1):
        b = self.f.read(n)
        if b:
            PROGRESS.add(len(b))
        return b


# ============================================================================== the games back out (PAD-2699)
#: a title's own packing, when it isn't the first game's (Ultraman beside Halloween)
_FMT_OF = {"ultraman": ("um_pkg", "code_UM.pkg"), "halloween_78": ("h78_pkg", "code_H78.pkg")}
#: what rights a script the builder set 755 can have had
_HOOK_MODES = (0o755, 0o775, 0o777, 0o644, 0o664, 0o666)


def _placed(u, ti, bp):
    """(folder, build path) of a member of a finished multi-boot, or None for the menu's own: folder is "b0" or
    "d<n>", and the path is the one the game's own update has"""
    t = u.title
    if not t["proc"]:
        m = re.match(r"^%s([bd]\d+)(?:/(.*))?$" % re.escape(pad_of(t)), bp, re.S)
        return (m.group(1), m.group(2) or "") if m else None
    folder = _proc_folder(t, bp)
    if folder is None:
        return ("b0", "run-on-update.sh") if bp == sp.PAD_DIR + "/run-on-update.stock.sh" else None
    if folder != "b0":
        return folder, bp[len(sp.PAD_DIR) + 1 + len(folder):].strip("/")
    return folder, "uptest/main.x86_64" if t["hook"] == "ac" and bp == "uptest/main.x86_64.real" else bp.strip("/")


def _link_of(u, ti, folder):
    """The build path a hard link of *folder* names"""
    at = u.build_path(ti.linkname) or ""
    pre = "%s%s/" % (pad_of(u.title), folder)
    return at[len(pre):] if at.startswith(pre) else at


def _plain_name(title, bp):
    return bp[len("uptest/"):] if title["flat"] and bp.startswith("uptest/") else bp


class _Held:
    """What a finished multi-boot holds, read once: every folder's members, as SpkUpdate.index has them"""

    def __init__(self, u, got, work):
        self.u, self.got, self.work = u, got, work
        self.rows = {r.get("index"): r for r in pu.old_rows(_json(got.get(mkc.BUILD_MANIFEST)))}
        self.folders, self.gone = dict(_folders(got)), got_removed(got)
        self.trees, self.made, self.when = {}, {}, {}
        u.tar_path(work)                    # unpacked once: every game reads it again
        for r, ti, bp in u.members(work):
            at = _placed(u, ti, bp)
            if u.title["proc"] and ti.isdir() and bp.strip("/") == sp.PAD_DIR:
                self.when["b0"] = ti.mtime
            if at is None:
                continue
            folder, name = at
            tree = self.trees.setdefault(folder, {})
            if not name:
                self.when[folder] = ti.mtime
            elif ti.isdir():
                # a folder the builder had to make, not one of the game's: made with the tree's own top
                if ti.mode == 0o755 and ti.mtime == self.when.get(folder, self.when.get("b0")):
                    self.made.setdefault(folder, set()).add(name)
                else:
                    tree[name] = ("d", 0, "", ti.mode)
                    self.made.get(folder, set()).discard(name)
            elif ti.issym():
                tree[name] = ("l", 0, ti.linkname, ti.mode)
            elif ti.islnk():
                tree[name] = ("l", 0, _plain_name(u.title, _link_of(u, ti, folder)), ti.mode)
            elif ti.isfile():
                h, f = hashlib.sha1(), r.extractfile(ti)
                for b in iter(lambda: f.read(1 << 20), b""):
                    h.update(b)
                    PROGRESS.add(len(b))
                tree[name] = ("f", ti.size, h.hexdigest(), ti.mode)
        if "b0" not in self.trees:
            raise Refused("%s holds no first game: the file is damaged" % os.path.basename(u.path))
        self._first()

    def _first(self):
        """The first game against its record: what the builder can't have kept is put right first"""
        self.sure, want = True, (self.rows.get(0) or {}).get("id")
        if not want:
            return
        base = self.trees["b0"]
        hook = base.get("run-on-update.sh") if self.u.title.get("hook") == "rm" else None
        for tree in (base, {p: v for p, v in base.items() if v[0] != "d"}):
            for mode in (_HOOK_MODES if hook else (None,)):
                if hook:
                    tree["run-on-update.sh"] = hook[:3] + (mode,)
                if pu.content_id((p,) + tuple(v) for p, v in tree.items()) == want:
                    self.trees["b0"] = tree
                    return
        self.sure = False

    def game(self, i):
        """({build path: entry} of game *i*, the paths that come from its own folder)"""
        base = self.trees["b0"]
        if not i:
            return base, None
        n = self.folders[i]
        own = self.trees.get("d%d" % n, {})
        gone = set(self.gone.get(n, ()))
        out = {p: v for p, v in base.items()
               if p not in own and not any(q in gone for q in _above(p))}
        out.update(own)
        return out, own

    def check(self, i):
        """Refuse game *i* when it isn't what the build recorded"""
        row, (tree, own) = self.rows.get(i) or {}, self.game(i)
        if not row.get("id") or row["id"] == pu.content_id((p,) + tuple(v) for p, v in tree.items()):
            return tree, own
        if i and self.sure and row.get("files") == len(own) \
                and row.get("changed_size") == sum(v[1] for v in own.values()):
            # the builder keeps no folder's rights when they are all that differs
            say("note: some folders of game %d have the rights of game 1's; the files are all its own" % (i + 1))
            return tree, own
        raise Refused("game %d isn't what it was when this multi-boot was made: the file is damaged" % (i + 1))


def _above(path):
    """*path* and every folder over it"""
    yield path
    while "/" in path:
        path = path.rsplit("/", 1)[0]
        yield path


def _write_game(held, i, part):
    """Game *i* into the new file *part*, packed the way its own title's updates are"""
    u, work, (tree, own) = held.u, held.work, held.check(i)
    key = (held.rows.get(i) or {}).get("title") or u.key
    t = TITLES[key]
    fmt = u.fmt if key == u.key else _FMT_OF[key][0]
    folder = "d%d" % held.folders[i] if i else "b0"

    def members():
        for r, ti, bp in u.members(work):
            at = _placed(u, ti, bp)
            if at is None or at[1] not in tree or at[0] != (folder if own and at[1] in own else "b0"):
                continue
            if ti.isdir() and (at[1] in held.made.get(at[0], ()) or tree[at[1]][0] != "d"):
                continue
            ti.mode = tree[at[1]][3]
            yield r, ti, at[1], at[0]

    tmp = part if fmt in ("tar_gz", "plain_tar") else os.path.join(work, "game%d.%s" % (i, "zip" if t["proc"] else "tar"))
    try:
        if t["proc"]:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True, compresslevel=6) as zf:
                o = sp.ZipOut(zf)
                o._dir = lambda _name: None         # only the folders the game's own package has
                for r, ti, bp, _folder in members():
                    o.raw(bp, r, ti)
                    PROGRESS.add(ti.size)
            say("encrypting it with %s's key" % t["name"].title())
            sp.aes_encrypt(tmp, part, fmt)
            return
        w = _Tar(tmp, fmt != "plain_tar", t["flat"])
        try:
            o, links = w.piece("game"), []
            o.pre, o._dir = "", lambda _name: None
            for r, ti, bp, at in members():
                if ti.islnk():
                    links.append((_plain_name(t, bp), ti, _plain_name(t, _link_of(u, ti, at))))
                else:
                    o.member(_plain_name(t, bp), ti, _Meter(r.extractfile(ti)) if ti.isfile() else None)
            for name, ti, to in links:              # last: the file a link names can be the game's own
                o.member(name, ti, linkname=to)
            w.finish()
        finally:
            w.close()
        if tmp != part:
            _pack(collections.namedtuple("Pack", "fmt game")(fmt, t["name"].title()), tmp, part)
    finally:
        if tmp != part and os.path.exists(tmp):
            os.unlink(tmp)


def _game_name(u, i, row):
    """The name game *i*'s own update file had: the machine goes by it"""
    key = row.get("title") or u.key
    like = os.path.basename(u.path) if key == u.key else _FMT_OF[key][1]
    return recover.name_from(row.get("source") or row.get("name"), os.path.splitext(like)[1].lower(),
                             os.path.splitext(like)[0])


def recoverable(u, got, i):
    row = next((r for r in pu.old_rows(_json(got.get(mkc.BUILD_MANIFEST))) if r.get("index") == i), {})
    key = row.get("title") or u.key
    return key in TITLES and (key == u.key or key in _FMT_OF) and (not i or i in _folders(got))


def extract_games(a):
    """`extract`: the games of a multi-boot as update files of their own"""
    with recover.interruptible():
        work = tempfile.mkdtemp(prefix="spkmulti.", dir=a.workdir or None)
        try:
            u, got, _start, _n = _menu_first(a.zip, work)
            rows = {r.get("index"): r for r in pu.old_rows(_json(got.get(mkc.BUILD_MANIFEST)))}
            games = []
            for i in range(len(parse_conf(got["images.conf"].decode("utf-8", "replace"))["images"])):
                row, ok = rows.get(i) or {}, recoverable(u, got, i)
                games.append(recover.Game(i, _game_name(u, i, row) if ok else "", row.get("size") or u.size,
                                          None if ok else "its files are not in this multi-boot"))
            recover.wanted(a, games)
            PROGRESS.start(u.size, "read the multi-boot")
            held = _Held(u, got, work)
            PROGRESS.finish()
            return recover.run(a, a.zip, games, lambda i, part: _write_game(held, i, part), recover.media_of(got))
        except recover.BROKEN as e:
            raise Refused("%s can't be read: the file is damaged (%s)" % (os.path.basename(a.zip), e))
        finally:
            shutil.rmtree(work, ignore_errors=True)


# ============================================================================== read back
def _open_out(path, work):
    """(SpkUpdate, tar path) of a multi-boot update"""
    u = SpkUpdate(path)
    return u, u.tar_path(work)


def _menu_of(path, work):
    """the menu files (pad/ minus the builds), the launcher, the builds' member counts"""
    u, tp = _open_out(path, work)
    if u.title["proc"]:
        return _menu_of_proc(u, path, work)
    pre = ("" if u.title["flat"] else "uptest/") + PAD + "/"
    got, builds, start = {}, collections.Counter(), b""
    launcher = ("" if u.title["flat"] else "uptest/") + "main.x86_64"
    with open(tp, "rb") as raw, tar_stream(raw) as tf:
        for ti in tf:
            name = ti.name.lstrip("./") if ti.name.startswith("./") else ti.name
            if name == launcher and ti.isfile():
                start = tf.extractfile(ti).read()
                continue
            if not name.startswith(pre):
                continue
            rel = name[len(pre):]
            m = re.match(r"^([bd]\d+)/", rel)
            if m:
                if not ti.isdir():
                    builds[m.group(1)] += 1
                continue
            if ti.isfile():
                got[rel] = tf.extractfile(ti).read()
    if "images.conf" not in got:
        raise Refused("%s carries no boot menu (no %simages.conf): it is not a multi-boot"
                      % (os.path.basename(path), pre))
    return u, got, start, builds


def _menu_first(path, work):
    """PAD-2483: :func:`_menu_of` for a look at the file: every writer here puts the menu before the
    builds, so the read stops at the first build file (or, on an ordinary update, at its first game
    file) instead of unpacking gigabytes to the end.  The builds are not counted (None)."""
    u = SpkUpdate(path)
    if u.title["proc"]:
        first = sp.first_name(path, u.fmt) if u.fmt in AES_FMTS else ""
        if first and not first.startswith(sp.PAD_DIR + "/"):
            raise Refused("%s carries no boot menu (no %s/images.conf): it is not a multi-boot"
                          % (os.path.basename(path), sp.PAD_DIR))
        return _menu_of(path, work)
    pre, launcher = "uptest/" + PAD + "/", "uptest/main.x86_64"
    got, start = {}, b""
    members = u.members(work)
    try:
        for r, ti, bp in members:
            if ti.isdir():
                continue
            if bp == launcher and ti.isfile():
                if ti.size > 1 << 20:
                    break                       # the game itself (Looney Tunes: 1.7 GB), not our script
                start = r.extractfile(ti).read()
                continue
            if not bp.startswith(pre) or re.match(r"^[bd]\d+/", bp[len(pre):]):
                break
            if ti.isfile():
                got[bp[len(pre):]] = r.extractfile(ti).read()
    finally:
        members.close()
    if "images.conf" not in got:
        if b"multi-boot launcher" in start:
            return _menu_of(path, work)         # ours, in an order no writer here makes: read it all
        raise Refused("%s carries no boot menu (no %simages.conf): it is not a multi-boot"
                      % (os.path.basename(path), PAD + "/" if u.title["flat"] else pre))
    return u, got, start, None


def _menu_of_proc(u, path, work):
    pre = sp.PAD_DIR + "/"
    got, builds, start = {}, collections.Counter(), b""
    for r, ti, bp in u.members(work):
        if not bp.startswith(pre):
            continue
        rel = bp[len(pre):]
        m = re.match(r"^(d\d+)/", rel)
        if m:
            if not ti.isdir():
                builds[m.group(1)] += 1
            continue
        if ti.isfile():
            got[rel] = r.extractfile(ti).read()
    start = got.get("padselect.sh", b"")
    if "images.conf" not in got:
        raise Refused("%s carries no boot menu (no %simages.conf): it is not a multi-boot"
                      % (os.path.basename(path), pre))
    return u, got, start, builds


def inspect_update(path, media_out=None, count=True):
    """what the update carries.  *count* False: the menu only, without reading on to count the
    builds' files (``builds`` is None)"""
    work = tempfile.mkdtemp(prefix="spkinspect.")
    try:
        u, got, start, builds = (_menu_of if count else _menu_first)(path, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    conf = parse_conf(got["images.conf"].decode("utf-8", errors="replace"))
    try:
        build = json.loads(got.get(mkc.BUILD_MANIFEST, b"{}").decode("utf-8"))
    except ValueError:
        build = {}
    try:
        media_man = json.loads(got[mkc.MEDIA_MANIFEST].decode("utf-8")) if mkc.MEDIA_MANIFEST in got else None
    except ValueError:
        media_man = None
    bimgs = {b.get("index"): b for b in build.get("images", [])}
    warnings, images = [], []
    for i, ((dev, t, s), (art, anim, music, confirm)) in enumerate(zip(conf["images"], conf["media"])):
        b = bimgs.get(i, {})
        m = {}
        if isinstance(media_man, dict) and isinstance(media_man.get("images"), list) \
                and i < len(media_man["images"]) and isinstance(media_man["images"][i], dict):
            m = media_man["images"][i]
        src = b.get("source")
        if src and not os.path.isfile(src):
            warnings.append("image %d: its source %s is not on this machine" % (i, src))

        def _src(k):
            return m.get(k) if m.get(k) not in (None, "none") else None
        images.append(collections.OrderedDict([
            ("index", i), ("device", dev), ("title", t), ("subtitle", s),
            ("art", art or None), ("anim", anim or None), ("music", music or None), ("confirm", confirm or None),
            ("art_source", _src("art_source")), ("anim_source", _src("anim_source")),
            ("music_source", _src("music_source")), ("confirm_source", _src("confirm_source")),
            ("source", src), ("source_exists", bool(src) and os.path.isfile(src)),
            ("name", os.path.basename(src) if src else None), ("version", None), ("game_version", None),
            ("size", b.get("size")), ("md5", None), ("delta", None), ("recoverable", recoverable(u, got, i))]))
    media_files = sorted(n.split("/", 1)[1] for n in got if n.startswith("media/"))
    rep = collections.OrderedDict([
        ("zip", os.path.abspath(path)), ("fun", os.path.abspath(path)), ("size", os.path.getsize(path)),
        ("title", u.key), ("game", u.game),
        ("tool", build.get("tool")), ("tool_version", build.get("version")), ("written", build.get("written")),
        ("hook", b"multi-boot launcher" in start), ("install_step", b"multi-boot launcher" in start),
        ("builds", None if builds is None else dict(builds)), ("images", images), ("groups", []), ("default_card", conf.get("default_card")),
        ("timeout", conf["timeout"]), ("back_hold", conf.get("back_hold")),
        ("default", conf["default"]), ("heading", conf.get("heading")),
        ("text_size", conf.get("text_size")), ("counter", conf.get("counter")),
        ("countdown_word", conf.get("countdown_word")), ("footer", conf.get("footer")),
        ("volume", conf["volume"]), ("backdrop", conf.get("backdrop")), ("soundtrack", conf.get("soundtrack")),
        ("sound_move", conf["sound_move"]), ("sound_confirm", conf["sound_confirm"]),
        ("theme", conf.get("theme")), ("colors", conf.get("colors") or {}), ("switches", conf["switches"]),
        ("media_files", media_files), ("media", media_man), ("trees", pu.trees(build, mtime=u.plain)),
        ("warnings", warnings)])
    if media_out:
        os.makedirs(media_out, exist_ok=True)
        for n in media_files:
            with open(os.path.join(media_out, n), "wb") as f:
                f.write(got["media/" + n])
        if media_man is not None:
            with open(os.path.join(media_out, mkc.MEDIA_MANIFEST), "wb") as f:
                f.write(got[mkc.MEDIA_MANIFEST])
        rep["media_out"] = os.path.abspath(media_out)
    return rep


def print_inspect(rep):
    print("== %s (%s, %s multi-boot)" % (rep["zip"], _gb(rep["size"]), rep["game"]))
    print("written by %s %s at %s; launcher: %s" % (rep["tool"] or "?", rep["tool_version"] or "?",
                                                   rep["written"] or "?", "yes" if rep["hook"] else "NO"))
    for im in rep["images"]:
        print("image %d %s '%s' '%s' art=%s source=%s"
              % (im["index"], im["device"], im["title"], im["subtitle"], im["art"], im["source"]))
    print("timeout=%s default=%s theme=%s%s" % (rep["timeout"], rep["default"], rep["theme"],
                                              "" if rep.get("back_hold") is None
                                              else " back_hold=%s" % rep["back_hold"]))
    for w in rep["warnings"]:
        print("warning: " + w)


class _Done(Exception):
    pass


def _verify_proc(u, got, start, work):
    """a P-ROC package's own checks (verify_update does the cards)"""
    bad = []
    t = u.title
    if not start.startswith(b"#!") or b"multi-boot launcher" not in start:
        bad.append("PAD_MULTIBOOT/padselect.sh is not the launcher")
    for name in ("spkselect", "dpprocsw", "proc.conf"):
        if name not in got:
            bad.append("PAD_MULTIBOOT/%s is missing" % name)
    idx = u.index(work)
    if t["program"] not in idx:
        bad.append("no %s: the stock build is not in the package" % t["program"])
    if sp.MARK not in idx:
        bad.append("no %s: the launcher would take the folder for a normal update" % sp.MARK)
    hooks = sp.read_all(u, work, {"run-on-update.sh", "uptest/main.x86_64"})
    if t["hook"] == "rm" and b"PAD multi-boot" not in hooks.get("run-on-update.sh", b""):
        bad.append("run-on-update.sh is not the multi-boot's install step")
    if t["hook"] == "ac":
        if b"PAD multi-boot" not in hooks.get("uptest/main.x86_64", b""):
            bad.append("uptest/main.x86_64 is not the multi-boot's install step")
        if "uptest/main.x86_64.real" not in idx:
            bad.append("the real Unity player (uptest/main.x86_64.real) is missing")
        x = got.get("xinitrc", b"")
        if b"padselect.sh" not in x or b"uptest" not in x or b"delete" not in x:
            bad.append("PAD_MULTIBOOT/xinitrc does not start the menu, or lost the words the game checks for")
    return bad


def verify_update(a):
    """The update read back (every member, so a damaged gzip shows): the launcher, the menu
    programs, b0's game program, and every card naming b0 or a build the update carries."""
    path = os.path.abspath(a.zip)
    work = tempfile.mkdtemp(prefix="spkverify.", dir=getattr(a, "workdir", None) or None)
    bad = []
    try:
        u, got, start, builds = _menu_of(path, work)
        if u.title["proc"]:
            bad += _verify_proc(u, got, start, work)
            conf = parse_conf(got["images.conf"].decode("utf-8", errors="replace"))
            raise _Done()
        if not start.startswith(b"#!") or b"multi-boot launcher" not in start:
            bad.append("main.x86_64 is not the launcher")
        for name, (_mode, required) in SELECTOR_FILES.items():
            if required and name != "padselect.sh" and name not in got:
                bad.append("pad/%s is missing" % name)
        if "spk.conf" not in got:
            bad.append("pad/spk.conf is missing")
        idx = u.index(work)
        if "uptest/main.x86_64" not in idx:
            bad.append("no %s: the machine's install refuses it" % ("main.x86_64" if u.title["flat"]
                                                                    else "uptest/main.x86_64"))
        if "uptest/pad/b0/uptest/main.x86_64" not in idx:
            bad.append("b0 has no game program")
        conf = parse_conf(got["images.conf"].decode("utf-8", errors="replace"))
        lines = [ln.split() for ln in got.get("builds.txt", b"").decode("utf-8").splitlines()
                 if ln.strip() and not ln.startswith("#")]
        made = {ln[0]: ln[1] for ln in lines if len(ln) >= 2}
        for i, (dev, _t, _s) in enumerate(conf["images"]):
            if dev == "b0":
                continue
            if dev not in made:
                bad.append("image %d (%s) is no build in builds.txt" % (i, dev))
            elif not builds.get(made[dev]) and ("%s.removed" % made[dev]) not in got:
                bad.append("image %d (%s): pad/%s/ carries nothing" % (i, dev, made[dev]))
    except _Done:
        pass
    except Refused as e:
        bad.append(str(e))
    except (tarfile.TarError, zipfile.BadZipFile, zlib.error, OSError, EOFError) as e:
        bad.append("the update does not read back: %s" % e)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for b in bad:
        say("verify: FAIL %s" % b)
    if bad:
        return 1
    say("verify: OK %s - %d cards, b0 + %d builds, the launcher and the menu" % (
        os.path.basename(path), len(conf["images"]), len([b for b in builds if b.startswith("d")])))
    return 0


def inject_update(a):
    """A new menu for an existing multi-boot update, written over it: every build taken over as it
    is, the menu files rewritten from the flags (falling back to its own values)."""
    path = os.path.abspath(check_output_path(a.zip, [], must_exist=True))
    work = tempfile.mkdtemp(prefix="spkinject.", dir=os.path.dirname(path))
    try:
        u, got, start, _builds = _menu_first(path, work)
        return _new_menu(a, Old(u, got), start, path, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _menu_kept(a, old, count, work):
    """The menu's settings *a* does not name, from the menu the file has; -> (its media, their folder)"""
    media_dir, got = a.media_dir, old.got
    if media_dir is None and mkc.MEDIA_MANIFEST in got:
        if old.matched and old.matched != list(range(count)):
            say("media: the list of games changed, so the pictures and sounds are left out (--media-dir gives new ones)")
        else:
            media_dir = os.path.join(work, "media_carried")
            os.makedirs(media_dir)
            for n, data in got.items():
                if n.startswith("media/") or n == mkc.MEDIA_MANIFEST:
                    with open(os.path.join(media_dir, n.split("/", 1)[-1]), "wb") as f:
                        f.write(data)
    for k in ("timeout", "back_hold", "default", "volume", "heading", "text_size", "counter", "countdown_word",
              "theme"):
        if getattr(a, k, None) is None and old.conf.get(k) is not None:
            setattr(a, k, old.conf[k])
    if not a.footer_own and a.footer is None and old.conf.get("footer") is not None:
        a.footer = old.conf["footer"]
    if not a.color and old.conf.get("colors"):
        a.color = ["%s=%s" % kv for kv in old.conf["colors"].items()]
    a.default = min(a.default or 0, count - 1)
    return mkc.plan_media(media_dir, count) if media_dir else None, media_dir


def _selector_kept(a, old, start, work):
    """The folder of the menu's programs: --selector-dir, else the ones the file has"""
    if a.selector_dir:
        check_selector_dir(a.selector_dir, old.u.title)
        return a.selector_dir
    sel = os.path.join(work, "sel")
    os.makedirs(sel)
    names = {n: n for n in list(SELECTOR_FILES) + [n for n, _m in sp.SELECTOR_FILES]}
    names.update({dest: n for n, dest, _m in sp.OPTIONAL_FILES})
    for name, to in names.items():
        if name in old.got:
            with open(os.path.join(sel, to), "wb") as f:
                f.write(old.got[name])
    with open(os.path.join(sel, "padselect_proc.sh" if old.u.title["proc"] else "padselect.sh"), "wb") as f:
        f.write(start)
    return sel


def _new_menu(a, old, start, path, work):
    u, got, images = old.u, old.got, old.conf["images"]
    media, media_dir = _menu_kept(a, old, len(images), work)
    if a.subtitles is None:
        a.subtitles = ";".join(s for _p, _t, s in images)
    conf = conf_from_args(a, [p for p, _t, _s in images], media, [t for _p, t, _s in images],
                          [s for _p, _t, s in images])
    sel = _selector_kept(a, old, start, work)
    man, removed = old.build, got_removed(got)
    man["menu_written"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    folders = old.folders or {k: k for k in range(1, len(images))}
    PROGRESS.start(max(os.path.getsize(path), 1), "inject")
    if u.title["proc"]:
        zip_tmp = os.path.join(work, "multi.zip")
        with zipfile.ZipFile(zip_tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True, compresslevel=6) as zf:
            o = sp.ZipOut(zf)
            # the same stamp: the builds on the machine stay
            _proc_menu(o, sel, conf, u.title, folders, man, media, media_dir, removed, _stock_proc(u, got, work))
            for r, ti, bp in u.members(work):
                if _proc_folder(u.title, bp):
                    o.raw(bp, r, ti)
                    PROGRESS.add(ti.size)
        _drop_layer(u, work)
        PROGRESS.finish()
        _place(path, lambda part: sp.aes_encrypt(zip_tmp, part, u.fmt))
    else:
        tar_tmp = os.path.join(work, "multi.tar" + ("" if u.plain else ".gz"))
        w = _Tar(tar_tmp, not u.plain, u.title["flat"])
        try:
            # the builds' games as the update named them: a new menu keeps each game's files apart
            _write_menu(w.piece("menu"), argparse.Namespace(selector_dir=sel), conf, u.title, folders, man, media,
                        media_dir, removed, keys_of_conf(got.get("spk.conf", b"").decode("utf-8", errors="replace")))
            _rest(w, u, work)
        finally:
            w.close()
        _drop_layer(u, work)
        PROGRESS.finish()
        _place(path, lambda part: _pack(u, tar_tmp, part))
    say("the menu of %s is rewritten (%s)" % (path, _gb(os.path.getsize(path))))
    return 0


def _rest(w, u, work):
    """Everything after the menu, as it is"""
    tar = u.tar_path(work)
    if u.plain:
        at = min((p.at for p in _plain_parts(tar, u.title["flat"]).values()), default=None)
    else:
        ps = pu.pieces(tar)
        at = ps[1].at if len(ps) > 1 and ps[0].key == "menu" else None
    if at is not None:
        if w.gz:
            w.gz.end()
        w.copy(Part(tar, at, os.path.getsize(tar) - at))
        return
    # one gzip stream (made before PAD-2524): packed again, so that the next menu is quick
    o = w.piece("rest")
    pre = ("" if u.title["flat"] else "uptest/") + PAD + "/"
    with open(tar, "rb") as raw, tar_stream(raw) as tin:
        for ti in tin:
            if re.match(r"^%s[bd]\d+/" % re.escape(pre), ti.name):
                o.tf.addfile(ti, _Meter(tin.extractfile(ti)) if ti.isfile() else None)
    w.finish()


# ============================================================================== a changed game
def update_games(a):
    """The builds that changed, and the menu, into the finished multi-boot *a.zip*.  What did not change
    is taken out of it as it is, so the result is what a new build of the same list would be."""
    sources = [a.primary] + list(a.extra)
    path = os.path.abspath(check_output_path(a.zip, sources, must_exist=True))
    out = os.path.abspath(a.out or path)
    work = tempfile.mkdtemp(prefix="spkupdate.", dir=a.workdir or (None if a.dry_run else os.path.dirname(path)))
    try:
        u, got, start, _builds = _menu_first(path, work)
        old = Old(u, got)
        us = _inputs(a, work, old)
        if us[0].key != old.build.get("title"):
            raise Refused("the first game is now %s and this file is a %s update: build a new one"
                          % (us[0].game, old.build.get("game")))
        old.matched = pu.match(old.rows, [x.path for x in us], [x.ident(work) for x in us])
        if any(m is None for m in old.matched) and us[0].kept:
            raise Refused("the first game's own file (%s) is not on this computer. A changed game is worked out "
                          "against it, so put that file back first" % us[0].path)
        gone = [x for x in us[1:] if x.kept]
        if old.matched[0] is None and gone:
            raise Refused("the first game changed, so every other game is worked out again, and %s is not on this "
                          "computer. Put that file back first" % gone[0].path)
        if not pu.same_path(out, path):
            _check_name(out, os.path.basename(us[0].path))
            check_output_path(out, sources, force=a.force)
        diffs = diffs_of(us, work, old)
        sizes = [us[0].size if old.matched[0] is None else 0] + [
            int(diffs[k].size * x.size / max(x.unpacked(work), 1)) if old.matched[k] is None else 0
            for k, x in enumerate(us) if k]
        files = [0 if us[0].kept else len(us[0].index(work))] + [diffs[k].count for k in sorted(diffs)]
        rows = pu.rows_of([x.path for x in us], old.matched, len(old.rows), files, sizes)
        peak = (os.path.getsize(path) + sum(sizes) + 3_500_000) * (1 if u.fmt in ("tar_gz", "plain_tar") else 2)
        if a.dry_run:
            pu.print_rows(path, "spooky-pack", rows, peak, pu.no_record(old.rows))
            return 0
        pu.check_expected(a.expect_bytes, rows)
        pu.check_room(path, peak)
        if a.selector_dir:
            check_selector_dir(a.selector_dir, us[0].title)
        for i, r in enumerate(rows):
            say("update: game %d (%s) %s" % (i + 1, os.path.basename(r.source), {
                "changed": "changed: %d files go in" % r.files, "added": "is new: %d files go in" % r.files,
                "missing": "stays as it is (its own file is not on this computer)"}.get(r.how, "is the same")))
        if old.matched == list(range(len(old.rows))):
            for r, x in zip(old.rows, us):
                if not x.kept:                  # the same game from another place: that is where it is found next
                    r.update(source=x.path, name=os.path.basename(x.path), source_id=pu.quick_id(x.path, x.plain))
            _new_menu(a, old, start, path, work)
            if not pu.same_path(out, path):
                os.replace(path, out)
            return 0
        media, media_dir = _menu_kept(a, old, len(us), work)
        a.selector_dir = _selector_kept(a, old, start, work)
        words = [old.conf["images"][m][1:] if m is not None else t for m, t in zip(old.matched, default_titles(us))]
        conf = conf_from_args(a, targets_of(us), media, [t for t, _s in words], [s for _t, s in words])
        _make(a, us, work, out, conf, media, media_dir, diffs, folders_of(us, old), old)
        if not pu.same_path(out, path):
            os.unlink(path)
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ============================================================================== media
def cmd_media(a):
    """The menu's pictures and sounds through selectmedia.py, as the DP builder does.  'auto'
    art is no picture for now; sounds are the built-in click / chime."""
    import selectmedia
    images = [os.path.abspath(a.primary)] + [os.path.abspath(e) for e in a.extra]
    n = len(images)
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    arts = selectmedia.parse_index_spec(a.art, n, "auto")
    anims = selectmedia.parse_index_spec(a.anim, n, "none")
    argv = ["prepare", "--primary", images[0]]
    for e in images[1:]:
        argv += ["--extra", e]
    argv += ["--out", out]
    for i, spec in enumerate(arts):
        if spec == "auto":
            spec = "none"
        argv += ["--art", "%d=%s" % (i, spec)]
    for i, spec in enumerate(anims):
        if spec.startswith("auto"):
            spec = "none"
        argv += ["--anim", "%d=%s" % (i, spec)]
    for m in a.music:
        argv += ["--music", m]
    if getattr(a, "backdrop", None):
        argv += ["--backdrop", a.backdrop]
    if getattr(a, "soundtrack", None):
        argv += ["--soundtrack", a.soundtrack]
    argv += ["--sound-move", "synth" if a.sound_move == "auto" else a.sound_move]
    for s in (a.sound_confirm or ["synth"]):
        argv += ["--sound-confirm", re.sub(r"(^|=)auto$", r"\1synth", s)]
    for k in getattr(a, "keep_sound", None) or []:
        argv += ["--keep-sound", k]
    volume = VOLUME_DEFAULT if a.volume is None else a.volume
    if not 0 <= volume <= 100:
        raise Refused("--volume %d: 0-100" % volume)
    argv += ["--volume", str(volume)]
    for i in getattr(a, "fill", None) or []:
        argv += ["--fill", str(i)]
    if a.size:
        argv += ["--size", a.size]
    if a.visual_only:
        argv += ["--visual-only"]
    if a.work:
        argv += ["--work", a.work]
    return selectmedia.main(argv)


# ============================================================================== main
def _add_conf_flags(s):
    s.add_argument("--selector-dir", help="a directory holding spkselect, spksw, padselect.sh and "
                                          "optionally font.ttf (ensurespkselect.sh installs one)")
    s.add_argument("--media-dir", help="directory holding media.json (mkspkmulti.py media) and the files it names")
    s.add_argument("--titles", help="';'-separated titles, one per image (index order)")
    s.add_argument("--subtitles", help="';'-separated subtitles, one per image")
    s.add_argument("--timeout", type=int, help="images.conf timeout in seconds (default 15; 0 = wait for ever)")
    s.add_argument("--back-hold", dest="back_hold", type=int, default=None,
                   help="seconds BACK held in a game restarts into the menu (0 = off; card default 3)")
    s.add_argument("--heading", metavar="TEXT")
    s.add_argument("--footer", metavar="TEXT")
    s.add_argument("--footer-own", action="store_true")
    s.add_argument("--counter", choices=list(mkc.COUNTERS))
    s.add_argument("--countdown-word", metavar="TEXT")
    s.add_argument("--text-size", choices=list(mkc.TEXT_SIZES))
    s.add_argument("--default", type=int)
    s.add_argument("--volume", type=int)
    s.add_argument("--theme")
    s.add_argument("--color", action="append", metavar="ROLE=RRGGBB")
    s.add_argument("--conf")
    s.add_argument("--learn", action="store_true")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "build"):
        s = sub.add_parser(name)
        s.add_argument("--primary", required=True, help="the stock build's update file")
        s.add_argument("--extra", action="append", default=[], metavar="FILE", help="a build: an update file")
        s.add_argument("--cache-dir", help="where the unpacked GPG layers and the member lists are kept")
        s.add_argument("--workdir")
        if name == "plan":
            s.add_argument("--media-dir")
            s.add_argument("--out")
        else:
            s.add_argument("--out", required=True, help="where to write it: a folder, or a file named as the primary")
            _add_conf_flags(s)
            s.add_argument("--default-card", type=int)
            s.add_argument("--force", action="store_true")
            s.add_argument("--keep-work", action="store_true")
    s = sub.add_parser("inject")
    s.add_argument("--zip", "--fun", "--update", dest="zip", required=True)
    _add_conf_flags(s)
    s.add_argument("--default-card", type=int)
    s.add_argument("--primary")
    s.add_argument("--extra", action="append", default=[])
    s.add_argument("--workdir")
    s.add_argument("--cache-dir")
    s.add_argument("--keep-work", action="store_true")
    s = sub.add_parser("update")
    s.add_argument("--zip", "--fun", "--update", dest="zip", required=True)
    s.add_argument("--primary", required=True)
    s.add_argument("--extra", action="append", default=[], metavar="FILE")
    s.add_argument("--out", help="the first game's own file name, when that changed: the old file is taken away")
    s.add_argument("--force", action="store_true")
    s.add_argument("--default-card", type=int)
    s.add_argument("--workdir")
    s.add_argument("--cache-dir")
    pu.add_update_flags(s)
    _add_conf_flags(s)
    s = sub.add_parser("verify")
    s.add_argument("--zip", "--fun", "--update", dest="zip", required=True)
    s.add_argument("--primary")
    s.add_argument("--extra", action="append", default=[])
    s.add_argument("--quick", action="store_true")
    s.add_argument("--workdir")
    s = sub.add_parser("extract", help="write the games of a multi-boot back out as update files")
    s.add_argument("--zip", "--fun", "--update", dest="zip", required=True)
    s.add_argument("--workdir")
    recover.add_flags(s)
    s = sub.add_parser("inspect")
    s.add_argument("--zip", "--fun", "--update", dest="zip", required=True)
    s.add_argument("--json", action="store_true", dest="as_json")
    s.add_argument("--media-out")
    s = sub.add_parser("media")
    s.add_argument("--primary", required=True)
    s.add_argument("--extra", action="append", default=[])
    s.add_argument("--out", required=True)
    s.add_argument("--backdrop", default=None, metavar="PATH|none",
                   help="a picture behind the whole menu, cropped to cover the screen")
    s.add_argument("--soundtrack", default=None, metavar="PATH|none",
                   help="one song looped under the whole menu")
    s.add_argument("--fill", action="append", type=int, default=[], metavar="N",
                   help="image N's picture covers its whole tile, the name drawn over it")
    s.add_argument("--art", action="append", default=[])
    s.add_argument("--anim", action="append", default=[])
    s.add_argument("--music", action="append", default=[])
    s.add_argument("--sound-move", default="none")
    s.add_argument("--keep-sound", action="append", default=[], metavar="SLOT=WAV",
                   help="the loaded card's own finished sound for SLOT (move, confirm, music:N, confirm:N), taken as it is")
    s.add_argument("--sound-confirm", action="append", default=[])
    s.add_argument("--cards", type=int, default=0)
    s.add_argument("--volume", type=int)
    s.add_argument("--size")
    s.add_argument("--visual-only", action="store_true")
    s.add_argument("--work")
    s.add_argument("--cache-dir")
    a = ap.parse_args(list(sys.argv[1:]) if argv is None else list(argv))
    try:
        if a.cmd == "plan":
            work = tempfile.mkdtemp(prefix="spkplan.", dir=a.workdir or None)
            try:
                print_plan(make_plan(a, work))
            finally:
                shutil.rmtree(work, ignore_errors=True)
            return 0
        if a.cmd == "build":
            return build_update(a)
        if a.cmd == "inject":
            return inject_update(a)
        if a.cmd == "update":
            return update_games(a)
        if a.cmd == "extract":
            return extract_games(a)
        if a.cmd == "verify":
            return verify_update(a)
        if a.cmd == "inspect":
            rep = inspect_update(a.zip, a.media_out, count=False)
            if a.as_json:
                print(json.dumps(rep, indent=1))
            else:
                print_inspect(rep)
            return 0
        if a.cmd == "media":
            return cmd_media(a)
    except Refused as e:
        say("error: %s" % e)
        return 2
    except KeyboardInterrupt:
        say("error: interrupted")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
