"""Keep the Stern card library current (PAD-2204).

The library is D:\\Pinball\\images\\Stern (or --library):

  spike1\\   .iso builds         spike2\\   8G .raw cards
  spike3\\   64G secure cards    <each>\\older versions\\   replaced builds

Stern's SD-card page lists only the current build of every game, and
older builds vanish from its servers, so the library keeps every build
it ever had: the newest in the platform folder, the rest in that
folder's ``older versions``. Everything is stored compacted: holes are
made sparse (``sparse_card``) and on Windows the file is NTFS-compressed
too (``compact /c``), which halves a Spike 2 card again.

  check    what Stern lists that the library does not have
  fetch    download those builds (resumable) into an incoming folder
  ingest   unpack downloaded zips into the library, compacted, then archive
  archive  move every replaced Release build into ``older versions``
  compact  compact every card in the library that is not yet

Only ``.Release.`` builds are compared and archived. Custom cards
(upscales, Heisei editions, variants) are never moved.
"""

import argparse
import datetime
import os
import re
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor.core import sparse_card  # noqa: E402

SD_PAGE = "https://sternpinball.com/support/sd-cards/"
DEFAULT_LIBRARY = r"D:\Pinball\images\Stern"
ARCHIVE = "older versions"
PLATFORMS = ("spike1", "spike2", "spike3")
_MODEL = re.compile(r"_(le|pro|prem|premium|home|ce)$")

_NAME = re.compile(
    r"^(?P<game>[A-Za-z0-9_]+?)-(?P<ver>\d+(?:[_.]\d+)*)"
    r"(?:_(?P<plat>spike[23]))?(?P<rest>\..*)$")


@dataclass(frozen=True)
class Build:
    name: str           # file name in the library (no .zip)
    game: str           # game and model, lower case: "fallout_le"
    version: tuple      # (0, 83, 0)
    platform: str       # spike1 / spike2 / spike3
    release: bool       # a stock Stern Release build

    @property
    def title(self):
        """The game without its model: "fallout_le" -> "fallout"."""
        return _MODEL.sub("", self.game)

    @property
    def version_text(self):
        v = list(self.version)
        while len(v) > 2 and v[-1] == 0:
            v.pop()
        return ".".join(str(n) if i == 0 else "%02d" % n
                        for i, n in enumerate(v))


def card_name(name):
    """The library name of a download: the zip wrapper dropped."""
    base = os.path.basename(name)
    return base[:-4] if base.lower().endswith(".zip") else base


def parse(name):
    """Build for a Stern card file name, or None if it is not one."""
    base = card_name(name)
    m = _NAME.match(base)
    if not m:
        return None
    rest = m.group("rest").lower()
    if rest.endswith(".iso"):
        platform = "spike1"
    elif m.group("plat") == "spike3" or "sdcard-secure" in rest:
        platform = "spike3"
    elif rest.endswith(".raw"):
        platform = "spike2"
    else:
        return None
    version = tuple(int(p) for p in re.split(r"[_.]", m.group("ver")))
    release = (rest == ".iso" if platform == "spike1"
               else rest.startswith(".release."))
    return Build(base, m.group("game").lower(), version, platform, release)


def page_urls(html):
    """Every card download the SD-card page links, in page order."""
    seen, out = set(), []
    for url in re.findall(r'data-url="([^"]+)"', html):
        url = url.replace("&amp;", "&")
        if parse(url.rsplit("/", 1)[-1]) and url not in seen:
            seen.add(url)
            out.append(url)
    return out


def fetch_page(url=SD_PAGE):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def library_builds(library):
    """{platform: [(folder, Build)]} for every card in the library."""
    out = {p: [] for p in PLATFORMS}
    for plat in PLATFORMS:
        for sub in ("", ARCHIVE):
            folder = os.path.join(library, plat, sub) if sub else \
                os.path.join(library, plat)
            if not os.path.isdir(folder):
                continue
            for n in sorted(os.listdir(folder)):
                b = parse(n)
                if b and os.path.isfile(os.path.join(folder, n)):
                    out[plat].append((folder, b))
    return out


def newest_held(library):
    """{(platform, game): newest Release version held anywhere}."""
    best = {}
    for plat, items in library_builds(library).items():
        for _folder, b in items:
            if b.release:
                key = (plat, b.game)
                if b.version > best.get(key, ()):
                    best[key] = b.version
    return best


def compare(urls, library):
    """[(status, url, Build, held version or None)] for every page build.

    NEW_GAME     the library has no build of this game in any model
    OTHER_MODEL  the library holds the game, but not this model
    UPDATE       the page build is newer than every build held
    HAVE         the library already holds it (or something newer)
    """
    held = newest_held(library)
    titles = {(plat, _MODEL.sub("", g)) for plat, g in held}
    out = []
    for url in urls:
        b = parse(url.rsplit("/", 1)[-1])
        have = held.get((b.platform, b.game))
        if have is None:
            status = ("OTHER_MODEL" if (b.platform, b.title) in titles
                      else "NEW_GAME")
        elif b.version > have:
            status = "UPDATE"
        else:
            status = "HAVE"
        out.append((status, url, b, have))
    return out


def superseded(library, platform):
    """[(path, Build, newest Build)] Release cards in the platform folder
    that a newer Release build of the same game replaces."""
    items = library_builds(library)[platform]
    newest = {}
    for _f, b in items:
        if b.release and b.version > newest.get(b.game, Build(
                "", "", (), "", True)).version:
            newest[b.game] = b
    top = os.path.join(library, platform)
    out = []
    for folder, b in items:
        if folder != top or not b.release:
            continue
        n = newest[b.game]
        if n.version > b.version:
            out.append((os.path.join(folder, b.name), b, n))
    return out


def ntfs_compress(path):
    """NTFS-compress *path* (Windows only). True if it is compressed now."""
    if sys.platform != "win32":
        return False
    folder, name = os.path.split(os.path.abspath(path))
    r = subprocess.run(["compact", "/c", "/q", "/i", name], cwd=folder,
                       capture_output=True, text=True)
    return r.returncode == 0


def ntfs_compressed(path):
    if sys.platform != "win32":
        return False
    import ctypes
    attrs = ctypes.windll.kernel32.GetFileAttributesW(os.path.abspath(path))
    return attrs != 0xFFFFFFFF and bool(attrs & 0x800)


def compact_card(path, log=print):
    """Make *path* sparse, then NTFS-compressed. Returns bytes saved."""
    before = sparse_card.on_disk_size(path)
    if not sparse_card.is_compact(path):
        sparse_card.compact_file(path)
    if sys.platform == "win32" and not ntfs_compressed(path):
        ntfs_compress(path)
    after = sparse_card.on_disk_size(path)
    log("  compact %s: %.1f -> %.1f GB on disk" % (
        os.path.basename(path), before / 1e9, after / 1e9))
    return before - after


def archive(library, platform, log=print, dry_run=False, now=None):
    """Move replaced Release builds into ``older versions``, compacted."""
    moved = []
    dest = os.path.join(library, platform, ARCHIVE)
    stamp = (now or datetime.datetime.now()).strftime("%Y-%m-%d %H:%M")
    for path, b, n in superseded(library, platform):
        log("archive %s (newest is %s)" % (b.name, n.name))
        if dry_run:
            moved.append(path)
            continue
        os.makedirs(dest, exist_ok=True)
        target = os.path.join(dest, b.name)
        if os.path.exists(target):
            log("  already in %s, left in place" % ARCHIVE)
            continue
        os.replace(path, target)
        with open(os.path.join(dest, "moved.log"), "a",
                  encoding="utf-8", newline="\n") as f:
            f.write("%s  %s -> %s  (newest is %s)\n"
                    % (stamp, b.name, ARCHIVE, n.name))
        compact_card(target, log=log)
        moved.append(target)
    return moved


def ingest(library, paths, log=print, keep=False):
    """Unpack downloaded cards into their platform folder, compacted."""
    done = []
    for src in paths:
        b = parse(src)
        if not b:
            log("skip %s: not a Stern card name" % src)
            continue
        dest_dir = os.path.join(library, b.platform)
        target = os.path.join(dest_dir, b.name)
        if os.path.exists(target):
            log("have %s" % b.name)
        elif b.platform == "spike1" and src.lower().endswith(".zip"):
            import zipfile
            with zipfile.ZipFile(src) as z:
                isos = [i for i in z.infolist()
                        if i.filename.lower().endswith(".iso")]
                if len(isos) != 1:
                    log("skip %s: %d .iso inside" % (src, len(isos)))
                    continue
                with z.open(isos[0]) as r, open(target + ".part", "wb") as w:
                    while True:
                        chunk = r.read(1 << 22)
                        if not chunk:
                            break
                        w.write(chunk)
            os.replace(target + ".part", target)
        else:
            log("unpack %s -> %s" % (os.path.basename(src), dest_dir))
            got = sparse_card.import_card(src, dest_dir, log=log)
            got_path = getattr(got, "path", got)
            if isinstance(got_path, str) and os.path.abspath(
                    got_path) != os.path.abspath(target) and os.path.exists(
                    got_path):
                os.replace(got_path, target)
        compact_card(target, log=log)
        done.append(target)
        if not keep and src.lower().endswith(".zip") and os.path.exists(target):
            os.remove(src)
            log("  removed download %s" % os.path.basename(src))
    for plat in sorted({parse(p).platform for p in done}):
        archive(library, plat, log=log)
    return done


def compact_all(library, log=print):
    saved = 0
    for plat, items in library_builds(library).items():
        for folder, b in items:
            path = os.path.join(folder, b.name)
            if plat == "spike1":
                if sys.platform == "win32" and not ntfs_compressed(path):
                    saved += compact_card(path, log=log)
                continue
            if not sparse_card.is_compact(path) or (
                    sys.platform == "win32" and not ntfs_compressed(path)):
                saved += compact_card(path, log=log)
    log("saved %.1f GB" % (saved / 1e9))
    return saved


def download(url, dest_dir, log=print, tries=5):
    """Resumable download of *url* into *dest_dir*. Returns the path."""
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, url.rsplit("/", 1)[-1])
    for attempt in range(tries):
        have = os.path.getsize(path) if os.path.exists(path) else 0
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0", "Range": "bytes=%d-" % have})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                if r.status == 200 and have:
                    have = 0                      # server ignored the range
                with open(path, "ab" if have else "wb") as f:
                    while True:
                        chunk = r.read(1 << 22)
                        if not chunk:
                            break
                        f.write(chunk)
            log("done %s (%.2f GB)" % (os.path.basename(path),
                                       os.path.getsize(path) / 1e9))
            return path
        except urllib.error.HTTPError as e:
            if e.code == 416:                     # already complete
                return path
            log("retry %s: %s" % (os.path.basename(path), e))
        except OSError as e:
            log("retry %s: %s" % (os.path.basename(path), e))
        time.sleep(10 * (attempt + 1))
    raise OSError("download failed: %s" % url)


def _wanted(rows, other_models=False):
    keep = ("NEW_GAME", "UPDATE") + (("OTHER_MODEL",) if other_models
                                     else ())
    return [r for r in rows if r[0] in keep]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--library", default=DEFAULT_LIBRARY)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--page", help="a saved copy of the SD-card page")
    c.add_argument("--all", action="store_true", help="list HAVE rows too")
    f = sub.add_parser("fetch")
    f.add_argument("--page")
    f.add_argument("--into", required=True)
    f.add_argument("--other-models", action="store_true",
                   help="also other models (Pro, LE, Home) of games held")
    i = sub.add_parser("ingest")
    i.add_argument("paths", nargs="+")
    i.add_argument("--keep", action="store_true", help="keep the zips")
    a = sub.add_parser("archive")
    a.add_argument("--dry-run", action="store_true")
    sub.add_parser("compact")
    args = ap.parse_args(argv)
    lib = args.library

    if args.cmd in ("check", "fetch"):
        html = (open(args.page, encoding="utf-8").read() if args.page
                else fetch_page())
        rows = compare(page_urls(html), lib)
        if args.cmd == "check":
            for status, _url, b, have in rows:
                if status == "HAVE" and not args.all:
                    continue
                held = ".".join(map(str, have)) if have else "-"
                print("%-11s %-7s %-34s %-8s held %s" % (
                    status, b.platform, b.game, b.version_text, held))
            counts = {}
            for r in rows:
                counts[r[0]] = counts.get(r[0], 0) + 1
            print(" ".join("%s %d" % kv for kv in sorted(counts.items())))
            return 0
        for _s, url, _b, _h in _wanted(rows, args.other_models):
            download(url, args.into)
        return 0
    if args.cmd == "ingest":
        ingest(lib, args.paths, keep=args.keep)
    elif args.cmd == "archive":
        for plat in PLATFORMS:
            archive(lib, plat, dry_run=args.dry_run)
    elif args.cmd == "compact":
        compact_all(lib)
    return 0


if __name__ == "__main__":
    sys.exit(main())
