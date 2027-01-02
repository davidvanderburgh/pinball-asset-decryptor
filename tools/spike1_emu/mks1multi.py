#!/usr/bin/env python3
"""mks1multi.py - several versions of one Stern Spike 1 game on one card, with a boot menu (PAD-2514).

    mks1multi.py plan  --primary STOCK.iso --extra RETHEME.iso
    mks1multi.py build --primary STOCK.iso --extra RETHEME.iso --out both.img
    mks1multi.py update --primary STOCK.iso --extra RETHEME2.iso --card both.img
    mks1multi.py verify|inspect --card both.img
    mks1multi.py extract --card both.img --out-dir FOLDER [--image N]

The card is the first version's own. Its games partition gets /games/pad_boot: the menu host (the title's stock program
with the menu in it, plugins/stern/spike1_boot.py), the list, and the other versions under files/. /games/game, the
link the machine starts, points at the host. The builder is tools/spike2_emu/cardmulti.py; MULTIBOOT.md has the design.
"""
import contextlib
import filecmp
import os
import re
import shutil
import stat
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (os.path.join(REPO_ROOT, "tools", "spike2_emu"), REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from cardmulti import CardMulti, Refused, fsck, lookup, loop, mounted                   # noqa: E402
from pinball_decryptor.plugins.stern import sidx, sidx_append, spike1 as S1C, spike1_boot   # noqa: E402
from pinball_decryptor.plugins.stern.formats import spike1_linux_partitions             # noqa: E402

HEX = ".hex"                                    # a node board's own program, sent to the board at power-up


def index_for(data, title, version, folder):
    """The card's index (*data*, a .sidx) made to say what *folder* holds now, as *title* at *version* ("1.37")

    A file that didn't change keeps its record; one that did gets its size and sums; the ones that came and went get
    and lose theirs."""
    recs, _crc, fmt = sidx.parse_records(data)
    if not recs:
        raise Refused("the card's own index can't be read")
    here = {}
    for top, _dirs, names in os.walk(folder):
        for n in names:
            full = os.path.join(top, n)
            if not os.path.islink(full):
                here[title + "/" + os.path.relpath(full, folder).replace(os.sep, "/")] = full
    span, keep, total = sidx_append._PAYLOAD_LEN[fmt], [], 0
    for name, at in recs.items():
        if not name.startswith(title + "/"):
            row = data[at:at + span]                        # a file that is not the game's: left as it is
        elif name in here:
            hmac, md5 = sidx.digests_file(here[name])
            row = sidx_append.build_record(span, os.path.getsize(here[name]), hmac, md5, fmt, data[at:at + span])
        else:
            continue
        keep.append((name, row))
        total += sidx_append._record_size(row, fmt)
    names = b"".join(n.encode("latin1") + b"\0" for n, _r in keep)
    at = data.find(b"STRS")
    out = bytearray(data[:at] + b"STRS" + struct.pack("<I", len(names)) + names
                    + b"".join(fmt.encode() + struct.pack("<I", span) + r for _n, r in keep) + sidx_append.FEND)
    struct.pack_into("<I", out, 0x30, len(keep))
    struct.pack_into("<I", out, 4, len(out) - 8)
    big = out.find(b"SZ64", 0, at)
    struct.pack_into("<Q" if big >= 0 else "<I", out, big + 8 if big >= 0 else 0x34, total)
    number = re.match(r"(\d+)\.(\d+)", version or "")
    if number:
        out[0x28:0x2a] = bytes(int(n) for n in number.groups())
    out = bytes(out)
    for name in sorted(set(here) - {n for n, _r in keep}):
        out = sidx_append.append_file_record(out, name, here[name])
    bad = sidx_append.verify(out, sorted(here))
    if bad:
        raise Refused("the card's own index can't be made to fit the game: %s" % bad[0])
    return out


class S1Multi(CardMulti):
    key, tool, maker, ext = "s1", "mks1multi", "Stern Spike 1", ".iso"
    exts = (".iso", ".img", ".raw")
    versions = "pad_boot/files"
    doc = __doc__
    conf_header = ["# images.conf - the Spike 1 boot menu (tools/spike1_emu/MULTIBOOT.md); written by mks1multi.py",
                   "# image=<version>|<title>|<line under it>   index = order (0-based); stock = the first version,",
                   "# any other = its folder under files/. default = the row lit the first time; timeout = seconds"]

    def _games(self, path):
        parts = spike1_linux_partitions(path)
        if not parts:
            raise Refused("%s is no Spike 1 card image" % os.path.basename(path))
        try:
            return S1C.locate_assets(open(path, "rb"), parts)[:2]
        except S1C.Spike1Error:
            raise Refused("%s has no Spike 1 game a menu can start: the first Spike 1 games (Transformers Pin) keep "
                          "theirs in another place" % os.path.basename(path)) from None

    def open_card(self, path):
        reader, folder = self._games(path)
        name, _, version = S1C.card_name(path).rpartition(" ")
        return self.card(path, folder, (name or folder).replace(" (Spike 1)", ""), version, reader, folder)

    def stock(self, pkgs):
        """The version whose program is the title's stock one: the menu is made of that"""
        for p in pkgs:
            e = p.files.get("game")
            if e is None:
                raise Refused("%s has no game program" % p.base)
            if spike1_boot.known(p.reader.read_file_bytes(e.ref)):
                return p
        raise Refused("the menu is made of the title's stock game program, and none of these cards has one PAD knows. "
                      "Add the unchanged card of one of: %s" % ", ".join(
                          sorted({"%s %s" % (t, v) for _g, v, t in spike1_boot.titles().values()})))

    def check(self, pkgs):
        def boards(p):
            return {r: e[:2] for r, e in p.files.items() if r.lower().endswith(HEX)}
        for p in pkgs[1:]:
            if boards(p) != boards(pkgs[0]):
                raise Refused("%s and %s have different programs for the machine's node boards. The boards would be "
                              "written again at every change of game, so they cannot share a card"
                              % (pkgs[0].base, p.base))
        self.stock(pkgs)

    @contextlib.contextmanager
    def games(self, path, need):
        reader, _folder = self._games(path)
        with loop(path, reader.base, reader.size) as dev:
            fsck(dev, "the games partition")
            with mounted(dev) as root:
                yield root
            fsck(dev, "the finished games partition")

    def menu_files(self, pkgs, slugs):
        return {"first": (pkgs[0].folder + "\n").encode()}

    @staticmethod
    def lay_host(boot, program):
        """The menu host in *boot*, made of the title's stock *program*; what is there stays when it is the same"""
        out = os.path.join(boot, "game")
        with tempfile.TemporaryDirectory(prefix="pad_s1_host_") as work:
            game, host = os.path.join(work, "game"), os.path.join(work, "host")
            with open(game, "wb") as f:
                f.write(program)
            spike1_boot.build_host(spike1_boot.known(program)[0], game, host)
            if os.path.isfile(out) and filecmp.cmp(host, out, shallow=False):
                return
            shutil.copyfile(host, out + ".new")
        os.chmod(out + ".new", 0o755)
        os.replace(out + ".new", out)

    def renew_menu(self, top):
        """The host's other files are links into the folder of the version its program came from"""
        for name in os.listdir(top):
            link = os.path.join(top, name)
            if os.path.islink(link):
                with contextlib.suppress(OSError):
                    with open(os.path.join(top, os.path.dirname(os.readlink(link)), "game"), "rb") as f:
                        program = f.read()
                    if spike1_boot.known(program):
                        self.lay_host(top, program)
                return

    def lay_menu(self, root, pkgs, slugs):
        boot, donor = os.path.join(root, self.boot), self.stock(pkgs)
        where = "../" + pkgs[0].folder if donor is pkgs[0] else "files/" + slugs[pkgs.index(donor) - 1]
        self.lay_host(boot, donor.reader.read_file_bytes(donor.files["game"].ref))
        # the host reads the game's own data files, by their names in its folder
        for name in os.listdir(boot):           # a card being updated has the last donor's names
            if os.path.islink(os.path.join(boot, name)):
                os.unlink(os.path.join(boot, name))
        for name in sorted({r.split("/")[0] for r in list(donor.files) + list(donor.links)} - {"game", "media"}):
            os.symlink("%s/%s" % (where, name), os.path.join(boot, name))
        link = os.path.join(root, "game")
        os.symlink("pad_boot/game", link + ".new")
        os.replace(link + ".new", link)

    # ---------------------------------------------------------------- the games written out again
    def lone_card(self, root, first, folder, row):
        link = os.path.join(root, "game")
        os.symlink(first + "/game", link + ".new")
        os.replace(link + ".new", link)
        where = os.path.join(root, "spk", "index")
        short = os.path.join(where, first + ".sidx")
        if folder == first or not os.path.isfile(short):
            return
        # the card's index names the version and has every file of the game with its sums
        old, version = os.path.realpath(short), row.get("game_version")
        new = os.path.join(where, "%s-%s.sidx" % (first, version.replace(".", "_"))) if version else old
        was = os.stat(old)
        with open(old, "rb") as f:
            data = index_for(f.read(), first, version, os.path.join(root, first))
        with open(new + ".new", "wb") as f:
            f.write(data)
        os.chown(new + ".new", was.st_uid, was.st_gid)
        os.chmod(new + ".new", stat.S_IMODE(was.st_mode))
        os.replace(new + ".new", new)
        if new != old:
            os.unlink(old)
            if os.path.islink(short):
                os.unlink(short)
                os.symlink(os.path.basename(new), short)

    # ---------------------------------------------------------------- read back
    def read_card(self, path):
        reader, folder = self._games(path)
        ino = lookup(reader, "pad_boot/first")
        first = reader.read_file_bytes(reader.read_inode(ino)).decode().strip() if ino else folder
        return reader, self.boot, first

    def is_hooked(self, reader, boot, first):
        ino = lookup(reader, "game")
        node = reader.read_inode(ino) if ino else None
        if node is None or not stat.S_ISLNK(node["mode"]):
            return False
        target = reader.read_symlink(node)
        target = target.decode() if isinstance(target, bytes) else target
        return target == "pad_boot/game" and lookup(reader, target) is not None

    def lost_programs(self, reader, boot, first, tops):
        return ([] if lookup(reader, first + "/game") else [first]) + [
            s for s, top in tops.items() if not lookup(reader, "%s/%sgame" % (boot, top))]


if __name__ == "__main__":
    sys.exit(S1Multi().main())
