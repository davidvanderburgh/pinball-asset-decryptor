#!/usr/bin/env python3
"""diffmulti.py - what the multi-boot builders of the "one game folder" makers share (PAD-2374).

American Pinball (tools/ap_emu/mkapmulti.py) and Pinball Brothers (tools/pbio_emu/mkpbmulti.py) put ONE game in one
folder and update it whole.  A multi-boot is then the first game's own full update with a boot menu in it, and, for
every other version, only the files that differ from the first: the machine makes that version's folder beside the
first one, sharing the files that are the same.  Everything here is about that and the menu; a maker's driver says
how its updates are opened, told apart and written:

    class ApMulti(DiffMulti): open / check / own / menu_files / write / read_menu / rewrite ...
    sys.exit(ApMulti().main())

The commands, their flags and what they print are the ones the Multi-boot tab reads (tools/dp_emu/mkdpmulti.py's):
plan, build, update, verify, inspect, inject, extract, media.
"""
import argparse
import collections
import json
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (HERE, os.path.join(REPO_ROOT, "tools", "bof_emu"), REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import mkmulticard as mkc                                           # noqa: E402  the shared pure parts
from mkmulticard import Refused, say, PROGRESS, check_output_path   # noqa: E402
import mkbofmulti as bof                                            # noqa: E402  the conf writer
import packupdate as pu                                             # noqa: E402  what `update` shares
import recover                                                      # noqa: E402  what `extract` shares

VERSION = "1.0"                                 # build.json's shape; a reader must accept an older (or missing) one
STOCK = "stock"                                 # the first game's card
CARRY = "carry.txt"                             # an updated version -> the versions its settings and scores come from
FAT32_MAX = 4 * 1024 ** 3 - 1
USB_SIZES = collections.OrderedDict([("8G", 7_700_000_000), ("16G", 15_400_000_000),
                                     ("32G", 30_900_000_000), ("64G", 61_800_000_000)])
HOST_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MENU_BYTES = 3_500_000                          # the menu program, its font and launcher
VOLUME_DEFAULT = 50
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

Entry = collections.namedtuple("Entry", "size digest ref")


def gb(n):
    return "%.2f GB" % (n / 1e9) if n is not None else "?"


def safe_rel(name, what):
    """A member name as a ``/``-separated path inside the game folder, or Refused"""
    n = name.replace("\\", "/")
    if n.startswith("/") or ".." in n.split("/") or "\0" in n or "\n" in n:
        raise Refused("%s: unsafe member %r" % (what, name))
    return "/".join(p for p in n.split("/") if p not in ("", "."))


class Package:
    """One opened update: its title, version and the files of its game folder"""

    def __init__(self, path, title, name, version, files):
        self.path = os.path.abspath(path)
        self.title = title                      # the maker's own key ("lov")
        self.name = name                        # "Legends of Valhalla"
        self.version = version
        self.files = files                      # rel -> Entry
        self.kept = None                        # its row in the multi-boot being updated, when its source is gone
        self.size = sum(e.size for e in files.values())

    @property
    def base(self):
        return os.path.basename(self.path)


class KeptPackage(Package):
    """A game of the multi-boot being updated whose own update is not on this computer: what build.json says of it.
    Its files come out of the multi-boot."""

    def __init__(self, row):
        Package.__init__(self, row.get("source") or "", None, None, row.get("game_version") or "", {})
        self.path, self.size, self.kept = row.get("source") or "", row.get("size") or 0, row


class Old:
    """The finished multi-boot an update starts from"""

    def __init__(self, path, got, builds):
        self.path, self.got, self.builds = path, got, builds
        self.build = _json(got.get(mkc.BUILD_MANIFEST)) or collections.OrderedDict()
        self.rows = pu.old_rows(self.build)
        self.conf = bof.parse_conf(got["images.conf"].decode("utf-8", errors="replace"))
        self.carry = _words(got.get(CARRY))
        self.stamps = {k: " ".join(v) for k, v in _words(got.get("builds.txt")).items()}
        self.matched = []                       # each new image's game in here, or None

    def row_of(self, path):
        return next((r for r in self.rows if pu.known(r) and pu.same_path(r.get("source"), path)), None)

    def removed(self, folder):
        return self.got.get("removed/%s.txt" % folder, b"").decode("utf-8").splitlines()

    def was(self, given):
        """What each game was called (--was): as *given*, else as the multi-boot itself has it"""
        out = {}
        taken = {m for m in self.matched if m is not None}
        for i, m in enumerate(self.matched):
            n = m if m is not None else i if i not in taken and i < len(self.rows) else None
            if i and n:
                folder = self.rows[n].get("folder")
                out[i] = [folder] + self.carry.get(folder, [])
        out.update(given)
        return out


Diff = collections.namedtuple("Diff", "changed removed size")


def diff(first, other, own=lambda rel: False, always=()):
    """What *other*'s folder needs over *first*'s: the files that differ (or are only there), the ones to take away.
    Files *own* names belong to neither game (PAD's); *always* are carried even when they are the same."""
    changed = sorted(r for r, e in other.files.items() if not own(r) and
                     (r in always or r not in first.files or first.files[r][:2] != e[:2]))
    removed = sorted(r for r in first.files if not own(r) and r not in other.files)
    return Diff(changed, removed, sum(other.files[r].size for r in changed))


def _slug_base(p):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", p.version or "").strip(".-_")[:40] or "game"


def slugs_of(packages, was=None):
    """A folder name for each version after the first, from its version: the same package gives the same name in every
    build, so a version keeps its settings when the multi-boot is built again.

    *was* ({index: [name, older names ...]}, --was) is what each game was called in the multi-boot this one replaces.
    A game whose version has not moved keeps that very name (of two games of one version the second is "2.0-2", and
    must not become "2.0" when the first one is updated), and no other game may take it."""
    was = was or {}
    out, used, held = [], {STOCK}, {}
    for i, p in enumerate(packages[1:], 1):
        old = (was.get(i) or [""])[0]
        base = _slug_base(p)
        if old and re.match(re.escape(base) + r"(-[0-9]+)?$", old, re.I) and old.lower() not in used:
            held[i] = old
            used.add(old.lower())
    used |= {n.lower() for names in was.values() for n in names}
    for i, p in enumerate(packages[1:], 1):
        if i in held:
            out.append(held[i])
            continue
        s = _slug_base(p)
        base, n = s, 2
        while s.lower() in used:
            s, n = "%s-%d" % (base, n), n + 1
        used.add(s.lower())
        out.append(s)
    return out


def parse_was(values):
    """--was N=NAME[,OLDER ...] -> {N: [names]}: names no launcher would take as a folder are left out"""
    out = {}
    for v in values or ():
        n, _eq, names = v.partition("=")
        if not n.isdigit():
            raise Refused("--was %s: want <image number>=<name>" % v)
        names = [x for x in names.split(",") if x != STOCK and SLUG_RE.match(x)]
        if names:
            out[int(n)] = names
    return out


class DiffMulti:
    key = tool = maker = ext = ""               # "ap", "mkapmulti", "American Pinball", ".pkg"
    max_images = 7
    ensure = ""                                 # the script that installs --selector-dir
    #: name in --selector-dir -> (mode, required); the driver places them with menu_files()
    selector_files = collections.OrderedDict()
    conf_header = []
    doc = ""
    was = {}                                    # --was: what each game was called in the multi-boot this one replaces
    exts = ()                                   # every ending its files may have, when there is more than `ext`
    one_file = True                             # the output is a file on a USB stick (a card image is not)
    stamps = {}                                 # update: when a version that did not change was made
    old = None                                  # update: the finished multi-boot the unchanged games come from

    # ---------------------------------------------------------------- what a maker's driver says
    def open(self, path):
        raise NotImplementedError

    def check(self, pkgs):
        """Refuse a set this maker's machine cannot carry (the titles are the same already)"""

    def own(self, rel):
        return False

    def slugs(self, pkgs):
        return slugs_of(pkgs, self.was)

    def content(self, pkg):
        """What *pkg* is, by every file in it"""
        return pu.content_id((r, e.size, e.digest) for r, e in pkg.files.items())

    def ident(self, pkg):
        return pkg.kept["id"] if pkg.kept else self.content(pkg)

    def always(self, pkgs):
        return ()

    def menu_files(self, pkgs, slugs):
        """{rel under the menu's folder: bytes} the maker's launcher reads besides images.conf"""
        return {}

    def check_name(self, out, first):
        """Refuse an output name the machine's updater would not list"""

    def write(self, out, pkgs, slugs, diffs, menu):
        raise NotImplementedError

    def read_menu(self, path):
        """-> (package-like facts dict, {rel: bytes} the menu's folder, {slug: file count})"""
        raise NotImplementedError

    def rewrite(self, path, part, menu):
        """*path* with its menu's folder replaced by *menu* (the versions' files kept), written to *part*"""
        raise NotImplementedError

    def put_menu(self, path, part, menu):
        """:meth:`rewrite`, then the new file in the old one's place"""
        self.rewrite(path, part, menu)
        os.replace(part, path)

    def verify_files(self, path, bad):
        """Read every file back; add what is wrong to *bad*"""

    def hooked(self, facts):
        return bool(facts.get("hook"))

    def install_words(self, out):
        return "copy %s to a USB stick and run the machine's own update" % os.path.basename(out)

    # ---------------------------------------------------------------- inputs
    def inputs(self, a):
        if not a.extra:
            raise Refused("a multi-boot needs at least two games: --primary and one --extra")
        if 1 + len(a.extra) > self.max_images:
            raise Refused("at most %d games in one %s multi-boot" % (self.max_images, self.maker))
        pkgs = [self.open_or_keep(p) for p in [a.primary] + list(a.extra)]
        title = next((p for p in pkgs if not p.kept), None)
        for i, p in enumerate(pkgs):
            if p.kept:
                p.title, p.name = self.old.build.get("title"), self.old.build.get("title_name")
        for i, p in enumerate(pkgs[1:], 1):
            if title and p.title != pkgs[0].title:
                raise Refused("image %d (%s) is %s, and the first game is %s: every game of one machine must be the "
                              "same title" % (i, p.base, p.name, pkgs[0].name))
        self.check(pkgs)
        self.was = parse_was(getattr(a, "was", None))
        if self.old:
            self.old.matched = pu.match(self.old.rows, [p.path for p in pkgs], [self.ident(p) for p in pkgs])
            self.was = self.old.was(self.was)
            self.check_kept(pkgs)
        slugs = self.slugs(pkgs)
        if self.old:
            slugs = self.keep_slugs(slugs)
        return pkgs, slugs, self.diffs(pkgs)

    def open_or_keep(self, path):
        row = self.old.row_of(path) if self.old and not os.path.isfile(path) else None
        return KeptPackage(row) if row else self.open(path)

    def check_kept(self, pkgs):
        """A version's files are what differs from the first game: another first game changes them all"""
        m = self.old.matched
        if pkgs[0].kept and any(n is None for n in m):
            raise Refused("the first game's own file (%s) is not on this computer. A changed game is worked out against "
                          "it, so put that file back first" % (pkgs[0].path or "unknown"))
        gone = [p for p in pkgs[1:] if p.kept]
        if m[0] is None and gone:
            raise Refused("the first game changed, so every other game is worked out again, and %s is not on this "
                          "computer. Put that file back first" % gone[0].path)

    def keep_slugs(self, slugs):
        """The folder of a game that is the same stays its own; a changed one takes no other game's"""
        kept = {i: self.old.rows[m].get("folder") for i, m in enumerate(self.old.matched) if i and m is not None}
        used, out = {STOCK} | {f.lower() for f in kept.values()}, []
        for i, s in enumerate(slugs, 1):
            if i in kept:
                out.append(kept[i])
                continue
            base, n = s, 2
            while s.lower() in used:
                s, n = "%s-%d" % (base, n), n + 1
            used.add(s.lower())
            out.append(s)
        return out

    def diffs(self, pkgs):
        always, out = self.always(pkgs), []
        for p in pkgs[1:]:
            if p.kept:
                gone = self.old.removed(p.kept["folder"])
                out.append(Diff([""] * (p.kept.get("changed") or 0), gone, p.kept.get("changed_size") or 0))
            elif pkgs[0].kept:                  # nothing changed at all: the menu alone is written
                row = self.old.rows[self.old.matched[pkgs.index(p)]]
                out.append(Diff([""] * (row.get("changed") or 0), self.old.removed(row["folder"]),
                                row.get("changed_size") or 0))
            else:
                out.append(diff(pkgs[0], p, self.own, always))
        return out

    def piece_key(self, pkg, slug, d):
        """What a version's packed files are: the same key, the same bytes in the update"""
        if pkg.kept:
            return pkg.kept.get("piece")
        return "%s:%s" % (slug, pu.content_id((r,) + tuple(pkg.files[r][:2]) for r in d.changed)[:32])

    # ---------------------------------------------------------------- plan
    def plan(self, a):
        pkgs, slugs, diffs = self.inputs(a)
        media = mkc.plan_media(a.media_dir, len(pkgs)) if getattr(a, "media_dir", None) else None
        menu = MENU_BYTES + (media["total"] if media else 0)
        first = os.path.getsize(pkgs[0].path)
        sizes = [self.packed(p, d) for p, d in zip(pkgs[1:], diffs)]
        total = first + sum(sizes) + menu
        print("== layout: one %s update: the first game whole, the boot menu, and of every other game only the files "
              "that differ; the machine makes the other games' folders the first time the menu starts" % self.maker)
        print("== game code versions")
        for i, (p, s) in enumerate(zip(pkgs, [STOCK] + slugs)):
            print("  %d  %s  %s  %s  (%s)" % (i, s, p.base, p.version, "the first game, whole" if i == 0 else
                  "%d files differ, %d gone" % (len(diffs[i - 1].changed), len(diffs[i - 1].removed))))
        print("== bytes in the update")
        print("image-size 0 %s %d %s, whole" % (STOCK, first, p0(pkgs)))
        for i, (p, s, d, n) in enumerate(zip(pkgs[1:], slugs, diffs, sizes), 1):
            print("image-size %d %s %d the %d files of %s that differ (%s unpacked)"
                  % (i, s, n, len(d.changed), p.base, gb(d.size)))
        print("image-size overhead %d the menu, its pictures and the launcher" % menu)
        print("zip-size %d estimated multi-boot update" % total)
        need, why = self.machine_free(pkgs, diffs, total)
        print("machine-free %d about %s free on the machine's drive: %s" % (need, gb(need), why))
        ok32 = total <= FAT32_MAX
        print("fat32: %s (one file on a FAT32 stick holds at most %s)" % ("fits" if ok32 else "TOO BIG", gb(FAT32_MAX)))
        best = None
        for k, cap in USB_SIZES.items():
            ok = total <= cap
            print("fits USB %s stick size %d: %s (spare %d)" % (k, cap, "YES" if ok else "NO", cap - total))
            if ok and best is None:
                best = k
        print("stick: %s" % (best or "none of %s is big enough" % ", ".join(USB_SIZES)))
        print("install: %s" % self.install_words(getattr(a, "out", None) or "the update"))
        return 0

    def machine_free(self, pkgs, diffs, total):
        """(bytes the machine's drive needs free, what for)"""
        return (pkgs[0].size + sum(d.size for d in diffs) + total,
                "it unpacks the update beside itself before it replaces the game")

    def packed(self, pkg, d):
        """About how many bytes *d*'s files take in the update"""
        return d.size

    # ---------------------------------------------------------------- the menu
    def default_titles(self, pkgs):
        out = []
        for i, p in enumerate(pkgs):
            out.append((p.name.upper(), ("Version %s" % p.version) if p.version else
                        os.path.splitext(p.base)[0]))
        return out

    def render_conf(self, a, targets, media, tdef):
        if getattr(a, "conf", None):
            with open(a.conf, encoding="utf-8") as f:
                text = f.read()
            if [p for p, _t, _s in bof.parse_conf(text)["images"]] != list(targets):
                raise Refused("--conf %s does not list %r" % (a.conf, list(targets)))
            return text
        titles = bof.split_list(a.titles) or [t for t, _s in tdef]
        subtitles = bof.split_list(a.subtitles) if a.subtitles is not None else [s for _t, s in tdef]
        rows, move, confirm, volume = [], None, None, None
        if media:
            rows, move, confirm, volume = (media["rows"], media["sound_move"], media["sound_confirm"],
                                           media["volume"])
        if a.volume is not None:
            volume = a.volume
        return bof.render_conf(
            targets, titles, subtitles, a.default or 0, 15 if a.timeout is None else a.timeout, rows, move, confirm,
            volume, collections.OrderedDict(), header=self.conf_header, font=False, theme=a.theme,
            colors=mkc.parse_color_flags(a.color), heading=a.heading, text_size=a.text_size, counter=a.counter,
            countdown_word=a.countdown_word, footer=None if a.footer_own else a.footer,
            learn=bool(getattr(a, "learn", False)), default_card=getattr(a, "default_card", None),
            back_hold=getattr(a, "back_hold", None), backdrop=(media or {}).get("backdrop"),
                       soundtrack=(media or {}).get("soundtrack"))

    def check_selector_dir(self, d):
        if not d or not os.path.isdir(d):
            raise Refused("--selector-dir %s is not a directory (%s installs one)" % (d, self.ensure))
        for name, (_mode, required) in self.selector_files.items():
            if required and not os.path.isfile(os.path.join(d, name)):
                raise Refused("--selector-dir %s has no %s (%s installs it)" % (d, name, self.ensure))

    def menu(self, selector_dir, conf, manifest, media, media_dir, extra):
        """{rel under the menu's folder: (bytes or a source path, mode)}"""
        out = collections.OrderedDict()
        for name, (mode, required) in self.selector_files.items():
            src = os.path.join(selector_dir, name)
            if name == "font.ttf" and not os.path.isfile(src):
                src = HOST_FONT
                if not os.path.isfile(src):
                    raise Refused("no font.ttf in %s and no %s on this Linux: the menu would have nothing to draw its "
                                  "words with (apt install fonts-dejavu-core)" % (selector_dir, HOST_FONT))
            if required or os.path.isfile(src):
                out[name] = (src, mode)
        out["images.conf"] = (conf.encode("utf-8"), 0o644)
        for name, data in extra.items():
            out[name] = (data, 0o644)
        out[mkc.BUILD_MANIFEST] = ((json.dumps(manifest, indent=1) + "\n").encode("utf-8"), 0o644)
        if media:
            for name, src in sorted(media["files"].items()):
                out["media/" + name] = (src, 0o644)
            out[mkc.MEDIA_MANIFEST] = (os.path.join(media_dir, mkc.MEDIA_MANIFEST), 0o644)
        return out

    def build(self, a):
        pkgs, slugs, diffs = self.inputs(a)
        out = os.path.abspath(check_output_path(os.path.abspath(a.out), [p.path for p in pkgs], force=a.force))
        self.check_name(out, pkgs[0])
        self.check_selector_dir(a.selector_dir)
        media = mkc.plan_media(a.media_dir, len(pkgs)) if a.media_dir else None
        targets = [STOCK] + slugs
        conf = self.render_conf(a, targets, media, self.default_titles(pkgs))
        self.make(out, a, pkgs, slugs, diffs, conf, media, a.media_dir)
        return 0

    def manifest(self, pkgs, slugs, diffs):
        images = []
        for i, (p, folder) in enumerate(zip(pkgs, [STOCK] + slugs)):
            if p.kept:
                d = diffs[i - 1] if i else Diff((), (), None)
                images.append(collections.OrderedDict(p.kept, index=i, folder=folder))
                if i:
                    images[-1].update(changed=len(d.changed), removed=len(d.removed), changed_size=d.size)
                continue
            row = collections.OrderedDict([
                ("index", i), ("folder", folder), ("source", p.path), ("game_version", p.version), ("size", p.size),
                ("changed", len(diffs[i - 1].changed) if i else None),
                ("removed", len(diffs[i - 1].removed) if i else None)])
            if i:
                row["changed_size"], key = diffs[i - 1].size, self.piece_key(p, folder, diffs[i - 1])
                if key:
                    row["piece"] = key
            row["id"], row["source_id"] = self.content(p), pu.quick_id(p.path, not self.one_file)
            images.append(row)
        return collections.OrderedDict([
            ("tool", self.tool), ("version", VERSION), ("written", time.strftime("%Y-%m-%dT%H:%M:%S")),
            ("title", pkgs[0].title), ("title_name", pkgs[0].name), ("images", images)])

    def make(self, out, a, pkgs, slugs, diffs, conf, media, media_dir):
        """The finished file: every game and the menu, written beside *out* and put in its place"""
        manifest = self.manifest(pkgs, slugs, diffs)
        menu = self.menu(a.selector_dir, conf, manifest, media, media_dir, self.menu_files(pkgs, slugs))
        for name, data in self.build_lists(slugs, diffs, manifest["written"]).items():
            menu[name] = (data, 0o644)
        for i, (p, s, d) in enumerate(zip(pkgs[1:], slugs, diffs), 1):
            say("image %d: %s -> %s, %d files differ from the first game, %d gone (%s)"
                % (i, p.base, s, len(d.changed), len(d.removed), gb(d.size)))
        part = out + ".part"
        try:
            self.write(part, pkgs, slugs, diffs, menu)
            size = os.path.getsize(part)        # before the rename: a Windows drive can miss the new name for a moment
            os.replace(part, out)
        finally:
            if os.path.exists(part):
                os.unlink(part)
        PROGRESS.finish()
        say("wrote %s (%s)" % (out, gb(size)))
        if self.one_file and size > FAT32_MAX:
            say("warning: %s is bigger than a FAT32 stick holds in one file (%s): format the stick as exFAT"
                % (os.path.basename(out), gb(FAT32_MAX)))
        say("on the machine: %s" % self.install_words(out))

    # ---------------------------------------------------------------- update
    def update(self, a):
        """The games that changed, and the menu, into the finished multi-boot *a.zip*.  What did not change is taken
        out of it as it is, so the result is what a new build of the same list would be."""
        path = os.path.abspath(check_output_path(a.zip, [a.primary] + list(a.extra), must_exist=True))
        _facts, got, builds = self.read_menu(path)
        self.old = Old(path, got, builds)
        pkgs, slugs, diffs = self.inputs(a)
        matched = self.old.matched
        layout, files, sizes, peak = self.cost(path, pkgs, diffs)
        rows = pu.rows_of([p.path for p in pkgs], matched, len(self.old.rows), files, sizes)
        if a.dry_run:
            pu.print_rows(path, "%s-%s" % (self.key, layout), rows, peak, self.update_notes())
            return 0
        pu.check_expected(a.expect_bytes, rows)
        pu.check_room(path, peak)
        if a.selector_dir:
            self.check_selector_dir(a.selector_dir)
        same = matched == list(range(len(self.old.rows))) and not self.old.build.get("updating")
        for i, r in enumerate(rows):
            say("update: game %d (%s) %s" % (i + 1, os.path.basename(r.source), {
                "changed": "changed: %d files go in" % r.files, "added": "is new: %d files go in" % r.files,
                "missing": "stays as it is (its own file is not on this computer)"}.get(r.how, "is the same")))
        if same:
            for r, p in zip(self.old.rows, pkgs):
                if not p.kept:                  # the same game from another place: that is where it is found next
                    r["source"], r["source_id"] = p.path, pu.quick_id(p.path, not self.one_file)
            return self.new_menu(a, path, got, self.old.conf, self.old.build)
        work = tempfile.mkdtemp(prefix="menuinject.", dir=os.path.dirname(path))
        try:
            media, media_dir = self.menu_kept(a, got, self.old.conf, len(pkgs), work, matched)
            a.selector_dir = self.selector_kept(a, got, work)
            tdef = self.default_titles(pkgs)
            titles = [self.old.conf["images"][m][1:] if m is not None else t for m, t in zip(matched, tdef)]
            conf = self.render_conf(a, [STOCK] + slugs, media, titles)
            # a version whose files, and whose first game, are the same is not made again on the machine
            self.stamps = {s: self.old.stamps.get(s) for s, m in zip(slugs, matched[1:])
                           if m is not None and matched[0] == 0 and self.old.stamps.get(s)}
            self.make(path, a, pkgs, slugs, diffs, conf, media, media_dir)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return 0

    def cost(self, path, pkgs, diffs):
        """(how it is written, each game's files that go in, their bytes, the bytes the drive must have free)"""
        matched = self.old.matched
        sizes = [os.path.getsize(pkgs[0].path) if matched[0] is None else 0] + [
            self.packed(p, d) if m is None else 0 for p, d, m in zip(pkgs[1:], diffs, matched[1:])]
        return ("pack", [len(pkgs[0].files)] + [len(d.changed) for d in diffs], sizes,
                os.path.getsize(path) + sum(sizes) + MENU_BYTES)

    def update_notes(self):
        return pu.no_record(self.old.rows)

    def build_lists(self, slugs, diffs, stamp):
        """builds.txt (what the launcher makes) and each version's list of files the first game has and it has not"""
        out = collections.OrderedDict()
        out["builds.txt"] = ("# builds.txt - <version's folder> <when it was built>: its files are files/<folder>/, "
                             "the ones to take away removed/<folder>.txt; written by %s.py\n" % self.tool
                             + "".join("%s %s\n" % (s, self.stamps.get(s, stamp)) for s in slugs)).encode("utf-8")
        for s, d in zip(slugs, diffs):
            out["removed/%s.txt" % s] = "".join(r + "\n" for r in d.removed).encode("utf-8")
        carry = [(s, [n for n in self.was.get(i, ()) if n != s]) for i, s in enumerate(slugs, 1)]
        if any(old for _s, old in carry):
            out[CARRY] = ("# carry.txt - <version's folder> <what it was called before, newest first>: its settings and "
                          "scores start as a copy of that one's; written by %s.py\n" % self.tool
                          + "".join("%s %s\n" % (s, " ".join(old)) for s, old in carry if old)).encode("utf-8")
        return out

    # ---------------------------------------------------------------- read back
    def inspect(self, path, media_out=None):
        path = os.path.abspath(path)
        facts, got, builds = self.read_menu(path)
        conf = bof.parse_conf(got["images.conf"].decode("utf-8", errors="replace"))
        build, media_man = _json(got.get(mkc.BUILD_MANIFEST)) or {}, _json(got.get(mkc.MEDIA_MANIFEST))
        by_index = {b.get("index"): b for b in build.get("images", [])}
        rows = media_man.get("images") if isinstance(media_man, dict) else None
        carry = _words(got.get(CARRY))
        warnings, images = [], []
        whole = {g.index for g in self.recover_games(path, facts, build, builds) if not g.why}
        for i, ((folder, t, s), (art, anim, music, confirm)) in enumerate(zip(conf["images"], conf["media"])):
            b = by_index.get(i, {})
            m = rows[i] if isinstance(rows, list) and i < len(rows) and isinstance(rows[i], dict) else {}
            src = b.get("source")
            there = bool(src) and os.path.isfile(src)
            if src and not there:
                warnings.append("image %d: its source %s is not on this machine" % (i, src))
            images.append(collections.OrderedDict(
                [("index", i), ("device", folder), ("title", t), ("subtitle", s), ("art", art or None),
                 ("anim", anim or None), ("music", music or None), ("confirm", confirm or None)]
                + [(k, m.get(k) if m.get(k) != "none" else None)
                   for k in ("art_source", "anim_source", "music_source", "confirm_source")]
                + [("source", src), ("source_exists", there), ("name", os.path.basename(src) if src else None),
                   ("version", b.get("game_version")), ("game_version", b.get("game_version")),
                   ("size", b.get("size")), ("md5", None), ("delta", None),
                   ("recoverable", i in whole),
                   ("was", [folder] + carry.get(folder, []) if folder != STOCK else [])]))
        if build.get("updating") is not None:
            warnings.append(pu.UNFINISHED)
        media_files = sorted(n.split("/", 1)[1] for n in got if n.startswith("media/"))
        hook = self.hooked(facts)
        rep = collections.OrderedDict([
            ("zip", path), ("fun", path), ("size", os.path.getsize(path)), ("title", build.get("title")),
            ("title_name", build.get("title_name")),
            ("tool", build.get("tool")), ("tool_version", build.get("version")), ("written", build.get("written")),
            ("hook", hook), ("install_step", hook), ("builds", dict(builds)), ("images", images), ("groups", []),
            ("trees", pu.trees(build, self.cut(build), not self.one_file))]
            + [(k, conf.get(k)) for k in ("default_card", "timeout", "back_hold", "default", "heading", "text_size",
                                          "counter", "countdown_word", "footer", "volume", "backdrop", "soundtrack", "sound_move",
                                          "sound_confirm", "theme")]
            + [("colors", conf.get("colors") or {}), ("switches", conf["switches"]), ("media_files", media_files),
               ("media", media_man), ("warnings", warnings)])
        if media_out:
            os.makedirs(media_out, exist_ok=True)
            _carried_media(got, media_out)
            rep["media_out"] = os.path.abspath(media_out)
        return rep

    # ---------------------------------------------------------------- the games written out again
    def file_name(self, title, version):
        """A game's file name when the build kept none: one the maker's machine takes"""
        return "%s-%s" % (title, version)

    def game_bytes(self, path, row):
        """About what the game of build.json's *row* takes as a file of its own"""
        return os.path.getsize(path)

    def whole(self, row, builds):
        """Are the files of build.json's *row* all there? *builds*: {folder: how many files it has}"""
        return row.get("changed") is None or builds.get(row.get("folder"), 0) == row["changed"]

    def recover_games(self, path, facts, build, builds):
        """The recover.Game of each game of the finished multi-boot *path*"""
        cut, out = self.cut(build), []
        for i, r in enumerate(pu.old_rows(build)):
            why = None
            if i in cut or r.get("id") == pu.LOST:
                why = "its last update was cut short. Update the multi-boot again to finish it"
            elif i and not self.whole(r, builds):
                why = "its files are not whole in this multi-boot"
            out.append(recover.Game(i, recover.name_from(r.get("source"), self.exts or self.ext, self.file_name(
                facts.get("title") or build.get("title"), r.get("game_version") or i + 1)), self.game_bytes(path, r), why))
        return out

    def extract(self, a):
        """The games of a finished multi-boot as files of their own again"""
        path = os.path.abspath(a.zip)
        if not os.path.isfile(path):
            raise Refused("%s is not a file" % path)
        facts, got, builds = self.read_menu(path)
        build = _json(got.get(mkc.BUILD_MANIFEST)) or {}
        rows = pu.old_rows(build)
        return recover.run(a, path, self.recover_games(path, facts, build, builds),
                           lambda i, part: self.write_one(path, got, rows, i, part), recover.media_of(got))

    def write_one(self, path, got, rows, i, part):
        """Game *i* of *path* (its build.json has *rows*, its menu's files are *got*) into the new file *part*"""
        raise NotImplementedError

    @staticmethod
    def check_game(row, i, files, evened=0):
        """Refuse *files* ([(name, size, digest)]) when they aren't what the build recorded of game *i*.

        What PAD put into a source is not a part of the game and doesn't travel (`own`), so such a source was bigger.
        *evened*: how much bigger the first game's launcher may be, its line ends made alike when the menu went in"""
        if row.get("id") in (None, pu.content_id(files)):
            return
        more = sum(f[1] for f in files) - (row.get("size") or 0)
        if i and more < 0:
            say("note: PAD's own files in game %d were not kept in the multi-boot; the game itself is whole" % (i + 1))
        elif not 0 < more <= evened:
            raise Refused("game %d isn't what it was when this multi-boot was made: the file is damaged" % (i + 1))

    def cut(self, build):
        """The games an update that was cut short left unfinished"""
        return [i for i, r in enumerate(pu.old_rows(build)) if r.get("id") == pu.LOST]

    def print_inspect(self, rep):
        print("== %s (%s, %s multi-boot)" % (rep["zip"], gb(rep["size"]), rep["title_name"] or self.maker))
        print("written by %s %s at %s; launcher: %s" % (rep["tool"] or "?", rep["tool_version"] or "?",
                                                       rep["written"] or "?", "yes" if rep["hook"] else "NO"))
        for im in rep["images"]:
            print("image %d %s '%s' '%s' art=%s version=%s source=%s" % (
                im["index"], im["device"], im["title"], im["subtitle"], im["art"], im["game_version"], im["source"]))
        print("timeout=%s default=%s theme=%s" % (rep["timeout"], rep["default"], rep["theme"]))
        for w in rep["warnings"]:
            print("warning: " + w)

    def verify(self, a):
        path = os.path.abspath(a.zip)
        facts, got, builds = self.read_menu(path)
        bad = []
        if not self.hooked(facts):
            bad.append("the game's launcher does not start the menu")
        for name, (_mode, required) in self.selector_files.items():
            if required and name not in got:
                bad.append("%s is missing" % name)
        conf = bof.parse_conf(got["images.conf"].decode("utf-8", errors="replace"))
        listed = {ln.split()[0] for ln in got.get("builds.txt", b"").decode("utf-8").splitlines()
                  if ln.strip() and not ln.startswith("#")}
        for i, (folder, _t, _s) in enumerate(conf["images"]):
            if (i == 0) != (folder == STOCK):
                bad.append("image %d is %s: the first game's card must be the first, and only the first" % (i, folder))
            elif i and (folder not in listed or not SLUG_RE.match(folder)):
                bad.append("image %d (%s) is no game in builds.txt" % (i, folder))
            elif i and "removed/%s.txt" % folder not in got:
                bad.append("image %d (%s): removed/%s.txt is missing" % (i, folder, folder))
        if not getattr(a, "quick", False):
            self.verify_files(path, bad)
            PROGRESS.finish()
        for b in bad:
            say("verify: FAIL %s" % b)
        if bad:
            return 1
        say("verify: OK %s - %d cards, the launcher and the menu" % (os.path.basename(path), len(conf["images"])))
        return 0

    def inject(self, a):
        """A new menu over the one *a.zip* has.  A value not given keeps the update's own; the games' files stay."""
        path = os.path.abspath(check_output_path(a.zip, [], must_exist=True))
        _facts, got, _builds = self.read_menu(path)
        old = bof.parse_conf(got["images.conf"].decode("utf-8", errors="replace"))
        build = _json(got.get(mkc.BUILD_MANIFEST)) or collections.OrderedDict()
        if build.get("updating") is not None:
            raise Refused(pu.UNFINISHED)
        return self.new_menu(a, path, got, old, build)

    def menu_kept(self, a, got, old, count, work, matched=None):
        """The menu's settings *a* does not name, from the menu the file has; -> (its media, the folder they are in)"""
        media_dir = a.media_dir
        if media_dir is None and mkc.MEDIA_MANIFEST in got:
            if matched is not None and matched != list(range(len(old["images"]))):
                say("media: the list of games changed, so the pictures and sounds are left out (--media-dir gives new "
                    "ones)")
            else:
                media_dir = os.path.join(work, "media_carried")
                os.makedirs(media_dir)
                _carried_media(got, media_dir)
                say("media: the update's own set is carried through")
        for k in ("timeout", "back_hold", "default", "volume", "heading", "text_size", "counter",
                  "countdown_word", "theme"):
            if getattr(a, k, None) is None and old.get(k) is not None:
                setattr(a, k, old[k])
        if not a.footer_own and a.footer is None and old.get("footer") is not None:
            a.footer = old["footer"]
        if not a.color and old.get("colors"):
            a.color = ["%s=%s" % kv for kv in old["colors"].items()]
        a.default = min(a.default or 0, count - 1)
        return mkc.plan_media(media_dir, count) if media_dir else None, media_dir

    def selector_kept(self, a, got, work):
        """The folder of the menu's programs: --selector-dir, else the ones the file has"""
        if a.selector_dir:
            self.check_selector_dir(a.selector_dir)
            return a.selector_dir
        sel = os.path.join(work, "sel")
        os.makedirs(sel)
        for name in self.selector_files:
            if name in got:
                with open(os.path.join(sel, name), "wb") as f:
                    f.write(got[name])
        return sel

    def new_menu(self, a, path, got, old, man):
        targets = [p for p, _t, _s in old["images"]]
        work = tempfile.mkdtemp(prefix="menuinject.", dir=os.path.dirname(path))
        part = path + ".part"
        try:
            media, media_dir = self.menu_kept(a, got, old, len(targets), work)
            conf = self.render_conf(a, targets, media, [(t, s) for _p, t, s in old["images"]])
            sel = self.selector_kept(a, got, work)
            man["menu_written"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            replaced = set(self.selector_files) | {"images.conf", mkc.BUILD_MANIFEST, mkc.MEDIA_MANIFEST}
            kept = collections.OrderedDict((n, d) for n, d in got.items()
                                           if n not in replaced and not n.startswith("media/"))
            menu = self.menu(sel, conf, man, media, media_dir, kept)
            self.put_menu(path, part, menu)
            PROGRESS.finish()
            say("the menu of %s is rewritten (%s)" % (path, gb(os.path.getsize(path))))
            return 0
        finally:
            if os.path.exists(part):
                os.unlink(part)
            shutil.rmtree(work, ignore_errors=True)

    # ---------------------------------------------------------------- media
    def media(self, a):
        """The menu's pictures and sounds through selectmedia.py.  These updates have no picture the tools can take by
        themselves, so 'auto' is no picture; sounds are the built-in click and chime."""
        import selectmedia
        images = [os.path.abspath(p) for p in [a.primary] + list(a.extra)]
        out = os.path.abspath(a.out)
        os.makedirs(out, exist_ok=True)
        argv = ["prepare", "--primary", images[0]]
        for e in images[1:]:
            argv += ["--extra", e]
        argv += ["--out", out]
        for flag, specs, dflt in (("--art", a.art, "auto"), ("--anim", a.anim, "none")):
            for i, spec in enumerate(selectmedia.parse_index_spec(specs, len(images), dflt)):
                if spec.startswith("auto"):
                    say("%s %d: 'auto' - a %s update has none the tools can take; none" % (flag[2:], i, self.maker))
                    spec = "none"
                argv += [flag, "%d=%s" % (i, spec)]
        for m in a.music:
            argv += ["--music", m]
        if getattr(a, "backdrop", None):
            argv += ["--backdrop", a.backdrop]
        if getattr(a, "soundtrack", None):
            argv += ["--soundtrack", a.soundtrack]
        argv += ["--sound-move", "synth" if a.sound_move == "auto" else a.sound_move]
        for s in (a.sound_confirm or ["synth"]):
            argv += ["--sound-confirm", re.sub(r"(^|=)auto$", r"\1synth", s)]
        for k in a.keep_sound:
            argv += ["--keep-sound", k]
        volume = VOLUME_DEFAULT if a.volume is None else a.volume
        if not 0 <= volume <= 100:
            raise Refused("--volume %d: 0-100" % volume)
        argv += ["--volume", str(volume)]
        for i in a.fill:
            argv += ["--fill", str(i)]
        if a.size:
            argv += ["--size", a.size]
        if a.visual_only:
            argv += ["--visual-only"]
        if a.work:
            argv += ["--work", a.work]
        return selectmedia.main(argv)

    # ---------------------------------------------------------------- the command line
    def _conf_flags(self, s):
        s.add_argument("--selector-dir", help="the menu's programs (%s installs them)" % self.ensure)
        s.add_argument("--media-dir", help="directory holding media.json (%s.py media) and the files it names" % self.tool)
        s.add_argument("--titles", help="';'-separated titles, one per image (index order)")
        s.add_argument("--subtitles", help="';'-separated subtitles, one per image")
        s.add_argument("--timeout", type=int, help="seconds before the menu starts a game by itself (default 15; "
                                                   "0 = wait for ever)")
        s.add_argument("--back-hold", dest="back_hold", type=int, default=None, help="(accepted for the tab; unused)")
        for f in ("--heading", "--footer", "--countdown-word", "--theme", "--conf"):
            s.add_argument(f, metavar="TEXT")
        s.add_argument("--footer-own", action="store_true")
        s.add_argument("--counter", choices=list(mkc.COUNTERS))
        s.add_argument("--text-size", choices=list(mkc.TEXT_SIZES))
        s.add_argument("--default", type=int)
        s.add_argument("--volume", type=int)
        s.add_argument("--color", action="append", metavar="ROLE=RRGGBB")
        s.add_argument("--learn", action="store_true")
        s.add_argument("--default-card", type=int)

    def parser(self):
        ap = argparse.ArgumentParser(description=self.doc, formatter_class=argparse.RawDescriptionHelpFormatter)
        sub = ap.add_subparsers(dest="cmd", required=True)

        def cmd(name, need_primary, *flags):
            s = sub.add_parser(name)
            s.add_argument("--primary", required=need_primary, help="the first game's full update")
            s.add_argument("--extra", action="append", default=[], metavar="UPDATE", help="another version's full update")
            for f in ("--cache-dir", "--workdir") + flags:
                s.add_argument(f)
            s.add_argument("--keep-work", action="store_true")
            return s

        def of_zip(name):
            s = cmd(name, name == "update")
            s.add_argument("--zip", "--fun", "--pkg", "--upd", dest="zip", required=True)
            return s
        cmd("plan", True, "--media-dir", "--out")
        s = cmd("build", True)
        s.add_argument("--was", action="append", metavar="N=NAME[,OLDER]",
                       help="image N's folder in the multi-boot this one replaces: its settings and scores go on")
        s.add_argument("--out", required=True)
        s.add_argument("--force", action="store_true")
        self._conf_flags(s)
        self._conf_flags(of_zip("inject"))
        s = of_zip("update")
        s.add_argument("--was", action="append", metavar="N=NAME[,OLDER]",
                       help="what image N's folder was called before (read from the multi-boot when not given)")
        pu.add_update_flags(s)
        self._conf_flags(s)
        of_zip("verify").add_argument("--quick", action="store_true")
        s = of_zip("inspect")
        s.add_argument("--json", action="store_true", dest="as_json")
        s.add_argument("--media-out")
        recover.add_flags(of_zip("extract"))
        s = cmd("media", True, "--size", "--work")
        s.add_argument("--out", required=True)
        for f in ("--art", "--anim", "--music", "--keep-sound", "--sound-confirm"):
            s.add_argument(f, action="append", default=[])
        s.add_argument("--backdrop", default=None)
        s.add_argument("--soundtrack", default=None)
        s.add_argument("--fill", action="append", type=int, default=[])
        s.add_argument("--sound-move", default="none")
        s.add_argument("--cards", type=int, default=0)
        s.add_argument("--volume", type=int)
        s.add_argument("--visual-only", action="store_true")
        return ap

    def main(self, argv=None):
        a = self.parser().parse_args(list(sys.argv[1:]) if argv is None else list(argv))
        try:
            if a.cmd == "inspect":
                rep = self.inspect(a.zip, a.media_out)
                print(json.dumps(rep, indent=1)) if a.as_json else self.print_inspect(rep)
                return 0
            return getattr(self, a.cmd)(a)
        except Refused as e:
            say("error: %s" % e)
            return 2
        except KeyboardInterrupt:
            say("error: interrupted")
            return 130


def p0(pkgs):
    return pkgs[0].base


def _json(data):
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=collections.OrderedDict) if data else None
    except ValueError:
        return None


def _words(data):
    """{first word: the others} of a list file's lines"""
    return {w[0]: w[1:] for w in (ln.split() for ln in (data or b"").decode("utf-8").splitlines())
            if len(w) > 1 and w[0] != "#"}


def _carried_media(got, folder):
    """The menu's own pictures and sounds, back in a folder as `media` writes one"""
    for n, data in got.items():
        if n.startswith("media/") or n == mkc.MEDIA_MANIFEST:
            with open(os.path.join(folder, os.path.basename(n)), "wb") as f:
                f.write(data)
