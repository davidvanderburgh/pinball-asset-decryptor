#!/usr/bin/env python3
"""mks1multi.py - several versions of one Stern Spike 1 game on one card, with a boot menu (PAD-2514).

    mks1multi.py plan  --primary STOCK.iso --extra RETHEME.iso
    mks1multi.py build --primary STOCK.iso --extra RETHEME.iso --out both.img
    mks1multi.py update --primary STOCK.iso --extra RETHEME2.iso --card both.img
    mks1multi.py verify|inspect --card both.img

The card is the first version's own. Its games partition gets /games/pad_boot: the menu host (the title's stock program
with the menu in it, plugins/stern/spike1_boot.py), the list, and the other versions under files/. /games/game, the
link the machine starts, points at the host. The builder is tools/spike2_emu/cardmulti.py; MULTIBOOT.md has the design.
"""
import contextlib
import os
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (os.path.join(REPO_ROOT, "tools", "spike2_emu"), REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from cardmulti import CardMulti, Refused, fsck, lookup, loop, mounted                   # noqa: E402
from pinball_decryptor.plugins.stern import spike1 as S1C, spike1_boot                  # noqa: E402
from pinball_decryptor.plugins.stern.formats import spike1_linux_partitions             # noqa: E402

HEX = ".hex"                                    # a node board's own program, sent to the board at power-up


class S1Multi(CardMulti):
    key, tool, maker, ext = "s1", "mks1multi", "Stern Spike 1", ".iso"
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

    def lay_menu(self, root, pkgs, slugs):
        boot, donor = os.path.join(root, self.boot), self.stock(pkgs)
        where = "../" + pkgs[0].folder if donor is pkgs[0] else "files/" + slugs[pkgs.index(donor) - 1]
        with tempfile.TemporaryDirectory(prefix="pad_s1_host_") as work:
            game, host = os.path.join(work, "game"), os.path.join(work, "host")
            donor.reader.extract_file(donor.files["game"].ref, game)
            title = spike1_boot.known(donor.reader.read_file_bytes(donor.files["game"].ref))[0]
            spike1_boot.build_host(title, game, host)
            with open(host, "rb") as src, open(os.path.join(boot, "game"), "wb") as dst:
                dst.write(src.read())
        os.chmod(os.path.join(boot, "game"), 0o755)
        # the host reads the game's own data files, by their names in its folder
        for name in os.listdir(boot):           # a card being updated has the last donor's names
            if os.path.islink(os.path.join(boot, name)):
                os.unlink(os.path.join(boot, name))
        for name in sorted({r.split("/")[0] for r in list(donor.files) + list(donor.links)} - {"game"}):
            os.symlink("%s/%s" % (where, name), os.path.join(boot, name))
        link = os.path.join(root, "game")
        os.symlink("pad_boot/game", link + ".new")
        os.replace(link + ".new", link)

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
