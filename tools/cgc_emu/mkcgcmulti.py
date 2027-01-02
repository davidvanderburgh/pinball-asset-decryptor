#!/usr/bin/env python3
"""mkcgcmulti.py - several versions of one Chicago Gaming remake on one card, with a boot menu (PAD-2514).

    mkcgcmulti.py plan  --primary STOCK.img --extra RETHEME.img
    mkcgcmulti.py build --primary STOCK.img --extra RETHEME.img --out both.img
    mkcgcmulti.py update --primary STOCK.img --extra RETHEME2.img --card both.img
    mkcgcmulti.py verify|inspect --card both.img
    mkcgcmulti.py extract --card both.img --out-dir FOLDER [--image N]

The card is the first version's own installer card: its data partition holds emmc.img, what the installer copies into
the machine, and emmc.img's second partition holds the game in /home/debian. That gets /home/debian/pad_boot: the menu
(boot/), its list, and the other versions. The first version's init.sh starts pad_boot/start.sh in place of the game.
The game partition ends 400 MB short of emmc.img's end on all four remakes; it is made larger when the versions need
it. The builder is tools/spike2_emu/cardmulti.py; MULTIBOOT.md has the design.
"""
import contextlib
import hashlib
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (os.path.join(REPO_ROOT, "tools", "spike2_emu"), REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from cardmulti import SPARE, Card, CardMulti, Refused, free_bytes, fsck, lookup, loop, mounted, run   # noqa: E402
from diffmulti import Entry                                                             # noqa: E402
from pinball_decryptor.core.ext4_reader import Ext4Error, Ext4Reader                    # noqa: E402
from pinball_decryptor.plugins.cgc import formats, mapped_edit, video_modes             # noqa: E402

HOME = "home/debian"
MIB = 1024 * 1024
SECTOR = 512
EMMC_MOST = 2940 * MIB                          # the largest emmc.img made here: every remake's board has 4 GB
SHARE_FROM = 100_000                            # a file this size or more is the game's own data, which it only reads
WRITTEN = ("samadj.bin", "host_clock_offset.bin", "pad_settings.cfg")
MENU_NEEDS = {                                  # what boot/pad_boot.so takes over in the program, by engine
    "wpc": (b"sam_dmd_need_override", b"sam_menu_main_process"),
    "z5": (b"game_gameloop", b"game_gameloop_post_flip"),
}
HOOK = "/home/debian/pad_boot/start.sh"


def service(game):
    return "/%s/%s/service.sh" % (HOME, game)


def hooked(text, game):
    """init.sh with the menu in place of the game's own start; None when it does not start the game that way"""
    lines = text.splitlines(True)
    at = [i for i, line in enumerate(lines) if line.strip() == service(game)]
    if len(at) != 1:
        return None
    lines[at[0]] = "if [ -f %s ]; then sh %s; else %s; fi   # PAD: boot menu (PAD-2514)\n" % (HOOK, HOOK, service(game))
    return "".join(lines)


def unhooked(text, game):
    """Every init.sh `hooked` could have made *text* from, the likeliest first ([] when it does not start the menu)"""
    lines = text.splitlines(True)
    at = [i for i, line in enumerate(lines) if HOOK in line.split("#")[0] and service(game) in line]
    if len(at) != 1:
        return []
    return ["".join(lines[:at[0]] + [lead + service(game) + end] + lines[at[0] + 1:])
            for end in ("\n", "\r\n", "") for lead in ("", "\t", "  ", "    ")]


def zeros(f, at, end):
    f.seek(at)
    while at < end:
        at += f.write(bytes(min(end - at, 4 * MIB)))
    f.flush()


class Payload:
    """A card's emmc.img and the game partition in it, read in place"""

    def __init__(self, path):
        base = os.path.basename(path)
        try:
            at = formats.find_card_layout(path)
        except ValueError:
            raise Refused("%s is no Chicago Gaming card image" % base) from None
        if at["kind"] != "installer":
            raise Refused("%s is not the installer card Chicago Gaming ships. A menu can only go on that one" % base)
        self.card, self.emmc = at["part"], at["emmc_path"].strip("/")
        f = open(path, "rb")
        try:
            self.data = Ext4Reader(f, self.card["start_bytes"], self.card["size_bytes"])
            node = self.data.read_inode(lookup(self.data, self.emmc))
            self.size = node["size"]
            whole = mapped_edit.MappedFile(f, self.data.mapped_ranges(node), self.size)
            self.mbr = whole.read_at(0, 512)
            self.part = formats.game_partition_of(self.mbr)
            self.start, self.bytes = self.part["start_bytes"], self.part["size_bytes"]
            self.reader = Ext4Reader(whole.part(self.start, self.bytes), 0, self.bytes)
        except (Ext4Error, mapped_edit.Unsupported, ValueError) as e:
            raise Refused("%s: its game partition cannot be read: %s" % (base, e)) from None

    def most(self):
        """The largest emmc.img this card can hold"""
        return max(self.size, min(EMMC_MOST, self.size + free_bytes(self.data) - 64 * MIB))


class CgcMulti(CardMulti):
    key, tool, maker, ext = "cgc", "mkcgcmulti", "Chicago Gaming", ".img"
    exts = (".img", ".raw")
    doc = __doc__
    conf_header = ["# images.conf - the Chicago Gaming boot menu (tools/cgc_emu/MULTIBOOT.md); by mkcgcmulti.py",
                   "# image=<version>|<title>|<line under it>   index = order (0-based); stock = the first version,",
                   "# any other = its folder beside this file. default = the row lit the first time; timeout = seconds"]

    def __init__(self):
        CardMulti.__init__(self)
        self.payloads = {}

    def open_card(self, path):
        base = os.path.basename(path)
        pay = self.payloads[path] = Payload(path)
        r = pay.reader
        if not lookup(r, HOME):
            # parity: Pulp Fiction's player display is a separate panel its stripped program drives by PRU; CC 1.1.7
            # is an older system with no start script to hook
            raise Refused("%s cannot have a boot menu: Pulp Fiction and the first Cactus Canyon software (1.1.7) run "
                          "on another system. Cactus Canyon 1.13 can" % base)
        for program in ("emumm", "pin"):
            folder = "%s/%s" % (HOME, program)
            ino = lookup(r, folder)
            names = {n: c for n, c, _t in r._iter_dir(r.read_inode(ino))} if ino else {}
            for data in video_modes.DATA_DIRS:
                rom = lookup(r, "%s/%s/rom" % (folder, data)) if data in names else None
                for name, _c, _t in r._iter_dir(r.read_inode(rom)) if rom else ():
                    t = video_modes.TITLES.get(name)
                    if t and t["program"] == program:
                        return self.card(path, name, t["game"], self.version(base), r, folder)
        raise Refused("%s holds no game a boot menu can start: Medieval Madness, Attack From Mars, Monster Bash and "
                      "Cactus Canyon 1.13 can" % base)

    @staticmethod
    def version(base):
        """"3.00" of MedievalMadness300Installer.img and "1.13" of CactusCanyon_cc113_9-2-25_card.img; "" for a card
        named another way, which the menu then calls by its file name"""
        m = re.search(r"[A-Za-z](\d)(\d\d)(?:Installer|_[\d-]+_card)", base)
        return "%s.%s" % m.groups() if m else ""

    def linkable(self, rel, entry):
        return entry.size >= SHARE_FROM and rel.rsplit("/", 1)[-1] not in WRITTEN

    def engine(self, pkg):
        return video_modes.TITLES[pkg.title]["engine"]

    def start_script(self, pkg):
        e = pkg.files.get("init.sh")
        game = os.path.basename(pkg.folder)
        text = hooked(pkg.reader.read_file_bytes(e.ref).decode("utf-8", "surrogateescape"), game) if e else None
        if text is None:
            raise Refused("%s does not start its game the way the machine's own software does, so the menu cannot be "
                          "put in front of it" % pkg.base)
        return text

    def check(self, pkgs):
        for p in pkgs:
            if os.path.basename(pkgs[0].folder) not in p.files or "service.sh" not in p.files:
                raise Refused("%s has no game program" % p.base)
        first = pkgs[0]
        if not first.kept:                      # read off the multi-boot, it starts the menu already
            self.start_script(first)
        code = b"".join(first.reader.read_file_bytes(e.ref) for r, e in first.files.items()
                        if r == os.path.basename(first.folder) or r.endswith("cgc.so"))
        lost = [n.decode() for n in MENU_NEEDS[self.engine(first)] if n not in code]
        if lost:
            raise Refused("%s is a version PAD has no boot menu for (its program has no %s)"
                          % (first.base, ", ".join(lost)))

    # ---------------------------------------------------------------- the room
    def room(self, first):
        pay = next(p for p in self.payloads.values() if p.reader is (self.target or first.reader))
        grow = pay.most() - pay.start - pay.bytes
        return (free_bytes(pay.reader) + grow - grow // 50 - SPARE,
                "free in the machine's copy of the card, its unused end included")

    @staticmethod
    def new_size(pay, need):
        """(the size of emmc.img, the size of its game partition) with *need* bytes free, both as they are when the
        need fits"""
        lack = need + SPARE - free_bytes(pay.reader)
        if lack <= 0:
            return pay.size, pay.bytes
        size = pay.bytes + -(-(lack + lack // 40) // (4 * MIB)) * 4 * MIB
        size = min(size, pay.most() - pay.start) // MIB * MIB
        return max(pay.size, pay.start + size), size

    @contextlib.contextmanager
    def games(self, path, need):
        pay = Payload(path)
        whole, size = self.new_size(pay, need)
        with loop(path, pay.card["start_bytes"], pay.card["size_bytes"]) as dev:
            fsck(dev, "the card's data partition")
            with mounted(dev) as data:
                emmc = os.path.join(data, pay.emmc)
                if whole > os.path.getsize(emmc):
                    self.lengthen(emmc, whole)
                if size != pay.bytes:
                    self.grow_entry(emmc, pay, size)
                with loop(emmc, pay.start, size) as game:
                    fsck(game, "the game partition")
                    if size != pay.bytes or need > 0:       # also when an update was stopped before it
                        run("resize2fs", game)
                    with mounted(game) as root:
                        yield root
                    fsck(game, "the finished game partition")
                self.fill(emmc)
            fsck(dev, "the finished data partition")

    @staticmethod
    def lengthen(emmc, size):
        """Make emmc.img *size* bytes long with zeros really written, so the card is known to have the room"""
        with open(emmc, "r+b") as f:
            zeros(f, f.seek(0, os.SEEK_END), size)
            os.fsync(f.fileno())

    @staticmethod
    def fill(emmc):
        """Write zeros where emmc.img has holes.  Linux clears a new inode table on a loop device by punching one, and
        PAD's own reader takes a hole for a missing part of the partition (so Verify, and any later edit, refused)."""
        with open(emmc, "r+b") as f:
            os.fsync(f.fileno())
            size, at = os.fstat(f.fileno()).st_size, 0
            while at < size:
                hole = os.lseek(f.fileno(), at, os.SEEK_HOLE)
                if hole >= size:
                    break
                try:
                    at = os.lseek(f.fileno(), hole, os.SEEK_DATA)
                except OSError:                     # ENXIO: nothing but hole from here to the end
                    at = size
                zeros(f, hole, at)
            os.fsync(f.fileno())

    @staticmethod
    def grow_entry(emmc, pay, size):
        """The game partition's length in emmc.img's partition table"""
        with open(emmc, "r+b") as f:
            for i in range(4):
                at = 446 + 16 * i
                if struct.unpack_from("<I", pay.mbr, at + 8)[0] * SECTOR == pay.start and pay.mbr[at + 4] == 0x83:
                    f.seek(at + 12)
                    f.write(struct.pack("<I", size // SECTOR))
                    return
        raise Refused("the machine's copy of the card has no partition table PAD knows")

    # ---------------------------------------------------------------- the menu
    def programs(self):
        def ours(name):
            with open(os.path.join(HERE, "boot", name), "rb") as f:
                return f.read()
        return {"start.sh": ours("start.sh").replace(b"\r\n", b"\n"), "pad_boot.so": ours("pad_boot.so")}

    def menu_files(self, pkgs, slugs):
        return dict(self.programs(), game=(os.path.basename(pkgs[0].folder) + "\n").encode(), first=b"stock\n")

    def lay_menu(self, root, pkgs, slugs):
        first = pkgs[0]
        boot = os.path.join(root, HOME, self.boot)
        os.chmod(os.path.join(boot, "start.sh"), 0o755)
        os.makedirs(os.path.join(boot, "nv"), exist_ok=True)
        if first.kept:
            return
        init = os.path.join(root, first.folder, "init.sh")
        was = os.stat(init)
        with open(init + ".new", "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(self.start_script(first))
        os.chown(init + ".new", was.st_uid, was.st_gid)
        os.chmod(init + ".new", was.st_mode & 0o7777)
        os.replace(init + ".new", init)

    # ---------------------------------------------------------------- the games written out again
    def put_back(self, game, row):
        e = game.files.get("init.sh")
        text = game.reader.read_file_bytes(e.ref).decode("utf-8", "surrogateescape") if e else ""
        made = [t.encode("utf-8", "surrogateescape") for t in unhooked(text, os.path.basename(game.folder))]
        if not made:
            raise Refused("the first game's start script isn't the one the menu was put in")
        if row.get("id"):
            for data in made:
                files = dict(game.files, **{"init.sh": Entry(len(data), hashlib.sha1(data).hexdigest(), e.ref)})
                if self.content(Card(game.path, game.title, game.name, game.version, files, game.reader, game.dirs,
                                     game.links, game.folder)) == row["id"]:
                    return {"init.sh": data}
        return {"init.sh": made[0]}

    # ---------------------------------------------------------------- read back
    def read_card(self, path):
        pay = Payload(path)
        self.payloads[path, id(pay)] = pay
        r = pay.reader
        boot = "%s/%s" % (HOME, self.boot)
        ino = lookup(r, boot + "/game")
        game = r.read_file_bytes(r.read_inode(ino)).decode().strip() if ino else "emumm"
        return r, boot, "%s/%s" % (HOME, game)

    def is_hooked(self, reader, boot, first):
        ino = lookup(reader, first + "/init.sh")
        text = reader.read_file_bytes(reader.read_inode(ino)).decode("utf-8", "replace") if ino else ""
        return any(HOOK in line.split("#")[0] for line in text.splitlines()) and all(
            lookup(reader, "%s/%s" % (boot, n)) for n in ("start.sh", "pad_boot.so", "first"))

    def lost_programs(self, reader, boot, first, tops):
        game = os.path.basename(first)
        return ([] if lookup(reader, "%s/%s" % (first, game)) else [first]) + [
            s for s, top in tops.items() if not lookup(reader, "%s/%s%s" % (boot, top, game))]


if __name__ == "__main__":
    sys.exit(CgcMulti().main())
