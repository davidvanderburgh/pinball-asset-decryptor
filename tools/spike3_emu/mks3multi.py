#!/usr/bin/env python3
"""mks3multi.py - a Stern Spike 3 multi-boot card (PAD-1263).

Several Spike 3 card images on ONE card, with a boot menu the machine shows at
power-up: the coin door's NEXT / PREVIOUS move, SELECT boots, the countdown
boots the remembered choice. The menu is the code selector the Spike 2 card,
JJP, Barrels of Fun, Dutch Pinball and Spooky machines carry
(tools/spike2_emu/codeselect), built for this machine as `s3select`
(`make PLATFORM=s3`, ensures3select.sh). MULTIBOOT.md beside this file is the
design; this is its builder.

WHAT A SPIKE 3 MULTI-BOOT CARD IS. A copy of image 0's card in which only
the games partition (p6, LUKS2 over ext4) differs:

    /games/pad/img0/      image 0's games tree, moved here whole
    /games/pad/img1/ ...  every other image's games tree, copied whole
    /games/pad/s3select   the menu, padselect.sh (the hook), font.ttf,
                          images.conf, media/, build.json
    /games/game           -> pad/padselect.sh   (game_monitor runs this)
    /games/conagent, data, spike3, spk  -> pad/img0/...  (what the boot splash
                          and conagent look for before the menu has run)
    /games/pad/hashes.json  the sha256 of every file of every tree and of the
                          system's used blocks (PAD-2408), what `verify` reads
                          the card back against

The signed boot partition and the rootfs are image 0's, byte for byte: every
image runs on image 0's rootfs (all eleven cards measured carry Buildroot
2024.08.1). The hook bind-mounts the chosen tree over /games, so each game
sees exactly the tree it shipped in.

    mks3multi.py plan  --primary A.raw --extra B.raw [--extra ...] [--keyfile K]
    mks3multi.py build --primary A.raw --extra B.raw ... --out OUT.raw
                       --selector-dir DIR [--keyfile K] [--titles ...] [...]
    mks3multi.py verify --card OUT.raw [--primary A.raw --extra ...] [--keyfile K]
    mks3multi.py media  --primary A.raw --extra ... --out DIR [...]
    mks3multi.py inspect --card OUT.raw [--json] [--media-out DIR]       (PAD-2148)
    mks3multi.py update  --card OUT.raw --primary A.raw --extra ... [--dry-run] [...]
    mks3multi.py extract --card OUT.raw --out-dir DIR [--image N ...] [--media-out DIR]

EDITIONS (PAD-1325, --editions): every image is an edition of one game at one
version, in order, each Written with EDITION in its operator menu
(plugins/stern/spike3_menu.py). images.conf then carries
`edition=/data/nv/<title>/NVM|<key>|<n>`: s3select draws nothing and boots the
image the game's EDITION setting names, read off the store the game keeps its
settings in (codeselect nvm.c reads Spike 3's layout too); whatever cannot be
read boots image 0. --no-editions gives the card its menu back.

`build`, `verify`, `update` and `extract` need root (losetup, the dm-crypt
mapping, mount); `plan`, `inspect` and `update --dry-run` read the cards with
PAD's own decryptor and need nothing.

PAD-2148, what a Stern Spike 2 card has, on this one:
  * UPDATE IN PLACE (`update`): only what changed since the card was written
    (and, PAD-2408, image 0's boot and rootfs when they are of another release). An
    image whose .raw is the one recorded (path, size, time) is kept, renamed when
    it moved; one whose file changed, or another image put in its slot, is synced
    file by file against the tree already there; a new one is copied whole; one
    taken off is removed. The menu is written again every time. An update cut
    short is finished by the next one: it plans again from what is on the card.
  * RECOVER (`extract`): each image's games tree as a card of its own, named after
    the .raw it was built from. Its boot and rootfs are the card's (image 0's):
    the card holds no other.
  * OWN SETTINGS (--own-scores, images.conf scores=<N>|<name>): the hook binds
    /data/nv.own/<name>/<title> over /data/nv/<title> for that image.
  * NO VALIDATOR BYPASS: none is needed. A Spike 3 game checks its tree against
    its own /spk/index/<title>-<ver>.sidx, which lists only the game's folder
    (fallout_le 0.82: 2,918 entries, all under fallout_le/; pokemon_le 0.88: 854,
    all under pokemon_le/), and the hook binds each image's own tree over /games,
    so every image passes as it does on its own card.

PAD-2408, SPEED. A build copies only the blocks the cards use, still encrypted
(core/used_copy.py), and hashes what it writes as it goes. On a Windows drive a
build, and an update that writes a lot, work on a Linux-side copy that replaces
the card at the end. PAD-2458: the finished card is read back there, and what is then written to the
Windows drive is on record beside it (<card>.pad-check.json), so `verify` reads those blocks back and not
every file through the encryption. A card changed since, or without that file, is checked file by file.
Whole cards on a Windows drive are read, written and checked by Windows itself (winbytes.py), not through
WSL's share of the drive, which is the slow part; the share is still used where no Windows Python runs.
/data (p3) and /connectivity (p5) are the machine's own: an
update never writes them. A release that lays its partitions out differently
needs a fresh card.

THE KEY. The user's own board key (padkeys.json with `otp_keyfile`), the one
Extract and Emulate use: --keyfile, else $PAD_SPIKE3_KEYFILE, a padkeys.json
beside the card, ~/.pad/spike3_padkeys.json. It unwraps each card's games
volume key in this process; the volume key goes to the kernel's dm-crypt
through an ioctl and is never written to a file.
"""
import argparse
import collections
import concurrent.futures
import contextlib
import datetime
import errno
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (ROOT, HERE, os.path.join(ROOT, "tools", "spike2_emu"), os.path.join(ROOT, "tools", "bof_emu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import mkmulticard as mkc                                           # noqa: E402  the shared pure parts
from mkmulticard import Refused, PROGRESS                           # noqa: E402
import winbytes                                                      # noqa: E402  a file on a Windows drive
import mkbofmulti as bof                                            # noqa: E402  the conf writer

TOOL = "mks3multi"
#: build.json's shape; a reader must accept an older (or missing) one.
VERSION = "1.0"
PAD = "pad"                                    # /games/pad on the card
PAD_DIR = "/games/" + PAD
MEDIA_DIR = PAD_DIR + "/media"
MAX_IMAGES = 9
VOLUME_DEFAULT = 50
HOST_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
#: the files of --selector-dir (ensures3select.sh installs them) -> (mode, required)
SELECTOR_FILES = collections.OrderedDict([
    ("s3select", (0o755, True)),
    ("padselect.sh", (0o755, True)),
    ("font.ttf", (0o644, False)),
    # PAD-1309: preloaded into the game by padselect.sh - BACK held 3 s (Hold BACK, back_hold=) restarts into the menu
    # (not required: a selector dir built before it still makes a card, one without the way back)
    ("padmenu.so", (0o755, False)),
    # PAD-2793: which sources the menu was built from, named in the card's own log
    ("menu.stamp", (0o644, False)),
])
#: the top-level links of a multi-boot games partition: the hook, and what
#: S95game / conagent_monitor look for before the menu has bound a tree
TOP_LINKS = collections.OrderedDict([
    ("game", PAD + "/padselect.sh"),
    ("conagent", PAD + "/img0/conagent"),
    ("data", PAD + "/img0/data"),
    ("spike3", PAD + "/img0/spike3"),
    ("spk", PAD + "/img0/spk"),
])
CONF_HEADER = [
    "# images.conf - the Spike 3 boot menu (s3select + padselect.sh); written by mks3multi.py",
    "# image=<dir>|<title>|<subtitle>[|<art>|<anim>|<music>[|<confirm>]]   index = order (0-based);",
    "# <dir> = the games tree in /games/pad that is bound over /games when it is chosen;",
    "# default = highlight when there is no last choice; timeout = seconds before it boots by itself"]
#: SD card sizes a Spike 3 card is written to (Stern's cards are 64G images; PAD-2509: the Write tab
#: builds them for the bigger two, and the multi-boot card is as big as its first image)
CARD_SIZES = collections.OrderedDict([
    ("64G", 61_924_705_792), ("128G", 124_000_000_000), ("256G", 248_000_000_000)])
SECTOR = 512


def say(msg):
    print("[card] " + msg, flush=True)


def _gb(n):
    return "%.2f GB" % (n / 1e9)


def split_list(s):
    if s is None:
        return []
    return [x.strip() for x in s.split(";")]


# ============================================================================== the cards
def _s3():
    from pinball_decryptor.plugins.stern import spike3 as s3
    return s3


def _card_mod():
    from pinball_decryptor.plugins.stern import spike3_card
    return spike3_card


def _key_source(keyfile, image_path):
    from pinball_decryptor.plugins.stern.spike3_keys import Spike3KeySource
    card = _card_mod()
    iid = card.image_id(image_path)
    path = keyfile or os.environ.get("PAD_SPIKE3_KEYFILE") or ""
    if path:
        if not os.path.isfile(path):
            raise Refused("--keyfile %s does not exist" % path)
        return Spike3KeySource.from_keyfile(path, image_id=iid)
    ks = Spike3KeySource.discover(image_path=image_path, image_id=iid)
    if ks is None or not ks.has_any():
        raise Refused("no Spike 3 key for %s: unlock a card in the Extract tab first (your own "
                      "board's key), or give --keyfile" % os.path.basename(image_path))
    return ks


class Card:
    """One Spike 3 card image: its games volume's place, size, key and fill."""

    def __init__(self, path, keyfile=None):
        self.path = os.path.abspath(path)
        if not os.path.isfile(self.path):
            raise Refused("%s does not exist" % path)
        card = _card_mod()
        try:
            vol = card.open_games(self.path, key_source=_key_source(keyfile, self.path))
        except Refused:
            raise
        except Exception as e:                   # Spike3KeyError, ValueError: say which card
            raise Refused("%s: %s" % (os.path.basename(path), e))
        try:
            self.iid = card.image_id(self.path)
            self.size = os.path.getsize(self.path)
            self.part_offset = vol.part_offset
            self.part_bytes = vol.part["sectors"] * SECTOR
            self.segment_offset = vol.segment_offset
            self.key = bytes(vol.master_key)
            self.cipher = "aes-xts-plain64"
            sb = self._superblock(vol)
        finally:
            vol.close()
        self.block = 1024 << struct.unpack_from("<I", sb, 0x18)[0]
        blocks = struct.unpack_from("<I", sb, 0x04)[0] | (struct.unpack_from("<I", sb, 0x150)[0] << 32)
        free = struct.unpack_from("<I", sb, 0x0C)[0] | (struct.unpack_from("<I", sb, 0x158)[0] << 32)
        if struct.unpack_from("<H", sb, 0x38)[0] != 0xEF53:
            raise Refused("%s: its games partition is not ext4" % os.path.basename(path))
        self.fs_bytes = blocks * self.block
        self.used = (blocks - free) * self.block
        m = re.match(r"^([a-z0-9_]+?)-(\d+(?:_\d+)*)", self.iid)
        self.title = m.group(1) if m else self.iid
        self.version = m.group(2).replace("_", ".") if m else ""

    @staticmethod
    def _superblock(vol):
        vol.seek(1024)
        return vol.read(1024)

    def label(self):
        return "%s %s" % (self.title.replace("_", " ").upper(), self.version)


def _inputs(a):
    paths = [a.primary] + list(a.extra or [])
    if len(paths) < 2:
        raise Refused("a multi-boot card needs at least two images (--primary and an --extra)")
    if len(paths) > MAX_IMAGES:
        raise Refused("at most %d images on one card" % MAX_IMAGES)
    seen = set()
    for p in paths:
        n = os.path.normcase(os.path.abspath(p))
        if n in seen:
            raise Refused("%s is given twice" % p)
        seen.add(n)
    return [Card(p, getattr(a, "keyfile", None)) for p in paths]


# ============================================================================== the plan
def menu_bytes(media):
    return 4_000_000 + (media["total"] + media.get("test_bytes", 0) if media else 0)


def make_plan(a):
    cards = _inputs(a)
    media = plan_menu_media(getattr(a, "media_dir", None), len(cards), getattr(a, "test_entry", False))
    p0 = cards[0]
    # the copies land beside image 0's tree in its own games filesystem; ext4
    # keeps ~5 % for root and the trees' metadata grows, so a tenth is held back
    room = p0.fs_bytes - p0.used
    layout = getattr(a, "layout", None) or "copy"
    layout = layout if layout in LAYOUTS else "copy"
    shared = shared_estimate(cards, getattr(a, "keyfile", None)) if layout == "store" else [0] * len(cards)
    need = sum(c.used - shared[i] for i, c in enumerate(cards) if i) - shared[0] + menu_bytes(media)
    # PAD-2148 store: each tree is copied whole and its shared files are made links after, so
    # the most the partition holds is the trees before it as stored plus the one being copied
    peak, before = need, -shared[0]
    for i, c in enumerate(cards[1:], 1):
        peak = max(peak, before + c.used + menu_bytes(media))
        before += c.used - shared[i]
    return {"cards": cards, "media": media, "room": room, "need": need, "layout": layout,
            "shared": shared, "peak": peak,
            "fits": max(need, peak) * 1.10 + (256 << 20) <= room, "total": p0.size}


def print_plan(plan):
    cards = plan["cards"]
    print("== layout: image 0's card with every image's games tree in its games partition "
          "(/games/pad/imgN); the boot and rootfs partitions are image 0's, untouched")
    if plan.get("layout") == "store":
        print("== layout: store - a file with the same bytes in more than one tree is kept once "
              "(hard links in the games partition)")
    print("== game code versions")
    for i, c in enumerate(cards):
        print("  %d  img%d  %s  %s  %s" % (i, i, os.path.basename(c.path), c.title, c.version))
    titles = {c.title for c in cards}
    if len(titles) > 1:
        print("note: the images are of %d titles (%s): each needs the machine it was made for"
              % (len(titles), ", ".join(sorted(titles))))
    if any(c.version != cards[0].version for c in cards[1:]):
        print("note: every image runs on image 0's rootfs (%s %s)" % (cards[0].title, cards[0].version))
    print("== bytes in the games partition")
    # store: what each image brings on its own (its shared files are the `shared` row)
    own = [c.used - n for c, n in zip(cards, plan.get("shared") or [0] * len(cards))]
    print("image-size 0 img0 %d %s, already on the card" % (own[0], cards[0].iid))
    for i, c in enumerate(cards[1:], 1):
        print("image-size %d img%d %d %s's games tree" % (i, i, own[i], c.iid))
    print("image-size overhead %d the menu and its pictures" % menu_bytes(plan["media"]))
    if plan.get("layout") == "store":
        print("image-size shared %d stored once, shared by content" % sum(plan["shared"]))
        print("image-size free %d left in the games partition" % max(0, plan["room"] - plan["need"]))
    print("games-room %d free in image 0's games partition, %d needed (%s)"
          % (plan["room"], plan["need"], "fits" if plan["fits"] else "TOO BIG"))
    print("card-size %d the card image (image 0's size)" % plan["total"])
    best = None
    for k, cap in CARD_SIZES.items():
        ok = plan["fits"] and plan["total"] <= cap
        print("fits SD %s card size %d: %s (spare %d)" % (k, cap, "YES" if ok else "NO", cap - plan["total"]))
        if ok and best is None:
            best = k
    print("card: %s" % (best or "none: the images do not fit in one games partition"))


# ============================================================================== custom modes (PAD-2508)
def tree_modes(r, rel=""):
    """What custom modes the games tree at *rel* on reader *r* runs, as Spike 2's card tool says
    it (:func:`mkc.mode_summary`), or None when it runs none. A Spike 3 card keeps them in the
    tree itself (``pad/padmode``), and they run when its ``game`` link is their hook. A score
    feed by itself puts the runtime there too, but it has no mode in it."""
    top = rel.strip("/") + "/" if rel.strip("/") else ""
    ino = _ino(r, top + "game")
    node = r.read_inode(ino) if ino is not None else None
    if node is None or (node["mode"] & 0xF000) != 0xA000:
        return None
    if (r.read_symlink(node) or "").strip() not in (MODES_HOOK, "/games/" + MODES_HOOK):
        return None
    names = _listdir(r, top + PAD + "/padmode")
    says = mkc.mode_summary(names)
    return says if mkc.carries_modes(names) and says != mkc.mode_summary([]) else None


def card_modes(cards, keyfile=None):
    """:func:`tree_modes` of each source card. A card that can't be read for it says so and
    counts as one with no modes: this is a notice, never a reason to refuse a build."""
    out = []
    for c in cards:
        try:
            with card_reader(c.path, keyfile) as r:
                out.append(tree_modes(r))
        except Exception as e:
            say("custom modes on %s could not be read (%s: %s)"
                % (os.path.basename(c.path), type(e).__name__, e))
            out.append(None)
    return out


def report_modes(found):
    """The ``== custom modes`` block of plan, build and update: a line per image that has modes
    of its own. The app reads the ``modes image N:`` lines, as it does Spike 2's."""
    if not any(found):
        return
    print("== custom modes")
    for i, says in enumerate(found):
        if says:
            print("modes image %d: %s (in its own games tree, /games/pad/img%d)" % (i, says, i))
    print("every other image boots with no custom modes")


# ============================================================================== editions (PAD-1325)
#: where a Spike 3 game keeps its settings (the slot's /data on the emulator), as a Spike 2 one
EDITION_STORE = "/data/nv/%s/NVM"
#: a card with modes: /games/game is the modes' hook and the stock link is kept beside it
MODES_HOOK = PAD + "/padmode/padmode.sh"
MODES_TARGET = PAD + "/padmode/game.target"


def _program_rel(link, read_target):
    """The game program's path in a games tree from its /games/game link (the modes' hook's
    target when the tree carries modes)."""
    rel = (link or "").strip()
    if rel.startswith("/games/"):
        rel = rel[len("/games/"):]
    if rel == MODES_HOOK:
        rel = (read_target() or "").strip()
        if rel.startswith("/games/"):
            rel = rel[len("/games/"):]
    return rel.lstrip("/")


def card_program(card, keyfile=None):
    """``(rel, program bytes)`` of the game on Spike 3 card *card* (a :class:`Card`), read with
    PAD's own decryptor (no root)."""
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    from pinball_decryptor.plugins.stern import mode_write as MW
    vol = _card_mod().open_games(card.path, key_source=_key_source(keyfile, card.path))
    try:
        r = Ext4Reader(vol, 0, vol.size)
        node = MW.lookup(r, "game")
        if node is None or (node["mode"] & 0xF000) != 0xA000:
            raise Refused("%s: its /games/game is not a link" % os.path.basename(card.path))
        link = r.read_symlink(node)
        if link.strip() in (TOP_LINKS["game"], "/games/" + TOP_LINKS["game"]):
            raise Refused("%s is a multi-boot card itself" % os.path.basename(card.path))

        def target():
            t = MW.lookup(r, MODES_TARGET)
            return bytes(r.read_file_bytes(t)).decode("utf-8", "replace") if t is not None else ""
        rel = _program_rel(link, target)
        pnode = MW.lookup(r, rel) if rel else None
        if pnode is None or (pnode["mode"] & 0xF000) != 0x8000:
            raise Refused("%s: its game program %s is not on the card"
                          % (os.path.basename(card.path), rel or "?"))
        return rel, bytes(r.read_file_bytes(pnode))
    finally:
        vol.close()


def tree_program(tree):
    """``(rel, program bytes)`` of the game in the games tree directory *tree* (a mounted one)."""
    g = os.path.join(tree, "game")
    if not os.path.islink(g):
        raise Refused("%s has no game link" % tree)

    def target():
        with contextlib.suppress(OSError):
            with open(os.path.join(tree, MODES_TARGET), encoding="utf-8") as f:
                return f.read()
        return ""
    rel = _program_rel(os.readlink(g), target)
    p = os.path.realpath(os.path.join(tree, rel)) if rel else ""
    if not p or not p.startswith(os.path.realpath(tree) + os.sep) or not os.path.isfile(p):
        raise Refused("%s: its game program %s is not in the tree" % (tree, rel or "?"))
    with open(p, "rb") as f:
        return rel, f.read()


def cabinet_keys(elf):
    """``{"start_wire": "8.35" | None, "action": "off" | None}`` for images.conf, from the game
    program *elf* (its bytes): where START is when it is not at node 1 bit 11, and whether there is
    an ACTION button (Star Wars calls it LOCKDOWN BUTTON) at node 1 bit 2. The menu reads the
    cabinet's buttons off the node boards itself (PAD-2796). None = the menu's own default, and so
    is a program that cannot be read: its coin door buttons work whatever this says."""
    import s3nodes
    keys = {"start_wire": None, "action": None}
    fd, tmp = tempfile.mkstemp(prefix="pad_s3keys_")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(elf)
        at = {(name, node, bit) for name, node, bit, kind in s3nodes.devices(s3nodes.Elf(tmp))
              if kind == "switch"}
    except Exception as e:                              # noqa: BLE001 - a picture of the table, not the card
        print("[card] the cabinet's buttons could not be read from the game (%s); the menu looks for "
              "START and ACTION in their usual places" % e, flush=True)
        return keys
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
    start = [(node, bit) for name, node, bit in at if name == "START BUTTON" and node in (1, 8) and bit < 64]
    if start and (1, 11) not in start:
        keys["start_wire"] = "%d.%d" % min(start)
    if start and not any(n in ("ACTION BUTTON", "LOCKDOWN BUTTON") and (node, bit) == (1, 2) for n, node, bit in at):
        keys["action"] = "off"
    return keys


def with_cabinet(text, keys):
    """images.conf *text* with the start_wire= and action= of *keys* (:func:`cabinet_keys`)."""
    keep = [ln for ln in text.splitlines() if not re.match(r"^\s*(start_wire|action)\s*=", ln)]
    keep += ["%s=%s" % (k, keys[k]) for k in ("start_wire", "action") if keys[k]]
    return "\n".join(keep) + "\n"


def edition_contract(programs):
    """images.conf's edition= for a card whose images' programs are *programs* (``[(name, rel,
    version, bytes)]``, image order), or Refused with what is wrong: every image the SAME game at
    the same version, each one's program carrying EDITION for exactly as many editions as the card
    has images and naming them alike, every setting captioned alike (one settings store serves
    them all, and a store that meets a different table may be reset by the game). PAD-495's rule,
    read from 64-bit programs."""
    from pinball_decryptor.plugins.stern import editions
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable, menu_label
    n = len(programs)
    if n < 2:
        raise Refused("editions: a card of editions needs two images or more")
    if n > editions.MAX_EDITIONS:
        raise Refused("editions: EDITION offers at most %d editions and the card has %d images"
                      % (editions.MAX_EDITIONS, n))
    first = None
    for k, (name, rel, version, elf) in enumerate(programs):
        ed = editions.in_program(elf)
        if ed is None:
            raise Refused("editions: image %d (%s) has no EDITION in its menu; name the editions "
                          "in its project and Write it again" % (k, name))
        if ed["values"] != n:
            raise Refused("editions: image %d (%s)'s EDITION offers %d editions and the card has "
                          "%d images; every image is one edition, in order" % (k, name, ed["values"], n))
        try:
            t = AdjustmentTable(elf, wide_ok=True)
            captions = [menu_label(t, i) for i in range(t.count)]
        except Exception as e:                          # noqa: BLE001
            raise Refused("editions: image %d (%s)'s settings could not be read (%s)" % (k, name, e))
        mine = {"title": rel.split("/", 1)[0], "version": version, "help": ed["help"],
                "captions": captions, "name": name}
        if first is None:
            first = mine
            continue
        if (mine["title"], mine["version"]) != (first["title"], first["version"]):
            raise Refused("editions: image %d (%s) is %s %s and image 0 (%s) is %s %s; the editions "
                          "of a card are one game at one version"
                          % (k, name, mine["title"], mine["version"] or "?", first["name"],
                             first["title"], first["version"] or "?"))
        if mine["help"] != first["help"]:
            raise Refused("editions: image %d (%s) names the editions \"%s\" and image 0 \"%s\"; "
                          "give every edition's project the same names, in the same order"
                          % (k, name, mine["help"], first["help"]))
        diff = [(a, b) for a, b in zip(mine["captions"], first["captions"]) if a != b]
        if diff or len(mine["captions"]) != len(first["captions"]):
            a, b = diff[0] if diff else ("(%d settings)" % len(mine["captions"]),
                                         "(%d settings)" % len(first["captions"]))
            raise Refused("editions: image %d (%s) captions a setting \"%s\" where image 0 says "
                          "\"%s\"; the editions share one settings store, so every one must "
                          "carry the same settings" % (k, name, a, b))
    return {"store": EDITION_STORE % first["title"], "key": editions.NVM_KEY, "values": n}


_EDITION_RE = re.compile(r"^\s*edition\s*=\s*([^|]+)\|([0-9a-fA-F]{40})\|(\d+)\s*$")


def conf_edition(text):
    """The edition= of images.conf *text* (``{"store", "key", "values"}``), or None."""
    for line in text.splitlines():
        m = _EDITION_RE.match(line)
        if m:
            return {"store": m.group(1).strip(), "key": m.group(2).lower(), "values": int(m.group(3))}
    return None


def with_edition(text, edition):
    """images.conf *text* with its edition= line replaced by *edition*'s (none when None)."""
    lines = [ln for ln in text.splitlines()
             if not re.match(r"^\s*edition\s*=", ln) and not ln.startswith("# PAD-1325: no menu")]
    if edition and parse_conf(text)["test_entry"]:
        raise Refused("the TEST CARD entry is a menu entry, and an editions card has no menu")
    if edition:
        lines.append("# PAD-1325: no menu - the game's EDITION setting picks the image at power-up")
        lines.append("edition=%s|%s|%d" % (edition["store"], edition["key"], edition["values"]))
    return "\n".join(lines).rstrip("\n") + "\n"


def _say_edition(edition):
    say("editions: no menu; the game's EDITION setting (%s) picks one of %d images at power-up"
        % (edition["store"], edition["values"]))


def card_programs(cards, keyfile=None):
    """``[(name, rel, version, bytes)]`` of *cards*, for :func:`edition_contract`."""
    out = []
    for c in cards:
        rel, elf = card_program(c, keyfile)
        out.append((os.path.basename(c.path), rel, c.version, elf))
    return out


def tree_programs(pad, dirs):
    """``[(name, rel, version, bytes)]`` of a multi-boot card's trees (mounted at *pad*), their
    versions from the card's build.json."""
    versions = {}
    with contextlib.suppress(OSError, ValueError, AttributeError):
        with open(os.path.join(pad, "build.json"), encoding="utf-8") as f:
            versions = {im.get("dir"): im.get("version") for im in json.load(f).get("images") or ()}
    out = []
    for d in dirs:
        rel, elf = tree_program(os.path.join(pad, d))
        out.append((d, rel, versions.get(d), elf))
    return out


# ============================================================================== the conf
def render_conf(dirs, titles, subtitles, default, timeout, rows, sound_move, sound_confirm, volume, **kw):
    text = bof.render_conf(dirs, titles, subtitles, default, timeout, rows, sound_move, sound_confirm,
                           volume, collections.OrderedDict(), header=CONF_HEADER, font=False, **kw)
    # bof writes ITS media folder; the menu's pictures live in /games/pad/media here
    return re.sub(r"(?m)^media=.*$", "media=" + MEDIA_DIR, text)


def parse_conf(text):
    """bof's reading of images.conf, with the TEST CARD entry taken out of the images: it is a
    line of the menu and no game (no folder of its own), so nothing that walks the games sees it.
    ``test_entry`` is its (title, subtitle), or None."""
    out = bof.parse_conf(text)
    out["test_entry"] = None
    for i, (dev, title, subtitle) in enumerate(out["images"]):
        if dev == mkc.TEST_ENTRY_DEVICE:
            out["test_entry"] = (title, subtitle)
            del out["images"][i], out["media"][i]
            break
    return out


# ============================================================================== PAD-2380: the TEST CARD entry
#: its test files, under /games/pad beside the menu
TEST_ENTRY_SUBDIR = mkc.TEST_ENTRY_SUBDIR
_TEST_LINE_RE = re.compile(r"^\s*(?:test|test_dir|test_(?:%s))\s*=" % "|".join(mkc.TEST_KINDS))


def plan_menu_media(media_dir, n, test_entry=False):
    """mkmulticard's plan_media for a menu of *n* games. With the TEST CARD entry the test files
    are planned apart (``test_files``), at the Spike 3 screen's size."""
    if not media_dir:
        return None
    was, mkc.PNG_MAX = mkc.PNG_MAX, SCREEN
    try:
        media = mkc.plan_media(media_dir, n, tests_apart=True)
    finally:
        mkc.PNG_MAX = was
    if test_entry:
        if any(not mkc.test_parts(t)[2] for t in media["tests"]):
            raise Refused("a test of the TEST CARD entry needs its kind: --test KIND:PATH|LABEL, KIND one of %s"
                          % ", ".join(mkc.TEST_KINDS))
    else:                                    # a folder made for a menu with the entry: not staged
        media.update(tests=[], test_files=collections.OrderedDict(), test_bytes=0)
    return media


TEST_ENTRY_SUBTITLE = mkc.TEST_ENTRY_SUBTITLE


def with_test_entry(text, on, media=None, old_text=None):
    """images.conf *text* with the TEST CARD entry on or off. It is the last image line, after
    every game, so no game's index moves. Its tests are *media*'s; without media, the ones the
    card's own conf *old_text* lists."""
    lines = [ln for ln in text.splitlines()
             if not ln.startswith("image=%s|" % mkc.TEST_ENTRY_DEVICE) and not _TEST_LINE_RE.match(ln)]
    if on:
        last = max(i for i, ln in enumerate(lines) if ln.startswith("image="))
        lines.insert(last + 1, "image=%s|%s|%s" % (
            mkc.TEST_ENTRY_DEVICE, mkc.TEST_ENTRY_TITLE, TEST_ENTRY_SUBTITLE))
        lines.append("test_dir=%s/%s" % (PAD_DIR, TEST_ENTRY_SUBDIR))
        if media:
            lines.extend(mkc.conf_test_lines(media["tests"]))
        else:
            lines.extend(ln for ln in (old_text or "").splitlines()
                         if _TEST_LINE_RE.match(ln) and not re.match(r"^\s*test_dir\s*=", ln))
    return "\n".join(lines).rstrip("\n") + "\n"


def conf_test_files(text):
    """The file names images.conf *text*'s test lines list."""
    return [ln.split("=", 1)[1].split("|")[0].strip() for ln in text.splitlines()
            if _TEST_LINE_RE.match(ln) and not re.match(r"^\s*test_dir\s*=", ln)]


def check_test_files_room(need, room):
    if need and need * 1.02 + mkc.TEST_ENTRY_HEADROOM > room:
        raise Refused("the TEST CARD entry's files need %s and the card's games partition has %s free"
                      % (_gb(need), _gb(max(room, 0))))


def put_test_files(folder, media):
    """*media*'s test files into *folder* of the mounted card, in place of what is there;
    None empties it."""
    files = (media or {}).get("test_files") or {}
    shutil.rmtree(folder, ignore_errors=True)
    if not files:
        return
    os.makedirs(folder)
    for nm, src in files.items():
        shutil.copyfile(src, os.path.join(folder, nm))
        os.chmod(os.path.join(folder, nm), 0o644)


def _put_test_entry(pad, media, on):
    """The entry's files follow its line: written with new media, kept without, gone when it is off."""
    d = os.path.join(pad, TEST_ENTRY_SUBDIR)
    if not on:
        put_test_files(d, None)
    elif media:
        put_test_files(d, media)
        say("TEST CARD entry: %d test file%s in %s/%s (%s)" % (
            len(media["test_files"]), "" if len(media["test_files"]) == 1 else "s", PAD_DIR,
            TEST_ENTRY_SUBDIR, _gb(media["test_bytes"])))


def default_titles(cards):
    return ["%s|%s" % (c.label(), "Stock" if i == 0 else os.path.basename(c.path).split(".", 1)[0])
            for i, c in enumerate(cards)]


def conf_from_args(a, cards, media, old_text=None):
    """images.conf from the flags; *old_text* is the card's own, for a card being rewritten."""
    dirs = ["img%d" % i for i in range(len(cards))]
    if getattr(a, "conf", None):
        with open(a.conf, encoding="utf-8") as f:
            text = f.read()
        if [p for p, _t, _s in parse_conf(text)["images"]] != dirs:
            raise Refused("--conf %s does not list %r" % (a.conf, dirs))
        return text
    dt = [t.split("|", 1) for t in default_titles(cards)]
    titles = split_list(a.titles) or [t for t, _s in dt]
    subtitles = split_list(a.subtitles) if a.subtitles is not None else [s for _t, s in dt]
    rows, move, confirm, volume = ([], None, None, None)
    if media:
        rows, move, confirm, volume = media["rows"], media["sound_move"], media["sound_confirm"], media["volume"]
    if a.volume is not None:
        volume = a.volume
    # no footer= at all: the menu's own, which names the buttons that answer: the flippers, or the coin door's
    footer = None if a.footer_own else a.footer
    entry = mkc.test_entry_wanted(a, parse_conf(old_text or ""))
    default = a.default or 0
    on_entry = entry and default == len(dirs)        # --default can name the TEST CARD entry
    text = render_conf(dirs, titles, subtitles, 0 if on_entry else default, 15 if a.timeout is None else a.timeout,
                       rows, move, confirm, volume, theme=a.theme, colors=mkc.parse_color_flags(a.color),
                       heading=a.heading, text_size=a.text_size, counter=a.counter,
                       countdown_word=a.countdown_word, footer=footer,
                       back_hold=getattr(a, "back_hold", None), menu_rows=getattr(a, "menu_rows", None),
                       backdrop=(media or {}).get("backdrop"),
                       soundtrack=(media or {}).get("soundtrack"))
    # PAD-2088: which high-score table each image plays into
    text = with_hiscores(text, getattr(a, "hiscores", None), len(dirs))
    # PAD-2148: which images keep a store of their own
    text = with_scores(text, getattr(a, "own_scores", None), len(dirs))
    if on_entry:
        text = re.sub(r"(?m)^default=.*$", "default=%d" % default, text)
    return with_test_entry(text, entry, media, old_text)


#: a high-score group name, as padselect.sh accepts one (PAD-2088; Spike 2's SCORES_NAME_RE)
HISCORES_NAME_RE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,63}$")


def conf_hiscores(text):
    """images.conf *text*'s high-score groups (PAD-2088): ``{index: group}``."""
    out = {}
    for line in (text or "").splitlines():
        m = re.match(r"^\s*hiscores\s*=\s*(\d+)\s*\|\s*(\S*)\s*$", line)
        if m and HISCORES_NAME_RE.match(m.group(2)):
            out[int(m.group(1))] = m.group(2)
    return out


def with_hiscores(text, spec, n):
    """images.conf *text* with its hiscores= lines replaced by *spec*'s (PAD-2088): ';'-separated,
    one group per image in index order, '' = none ('' for every image = a card that splits
    nothing). Each image's group is the high-score table it plays into; settings and audits stay
    one set for the cabinet. None leaves *text* as it is."""
    if spec is None:
        return text
    names = [x.strip() for x in spec.split(";")] if spec.strip() else []
    if len(names) > n:
        raise Refused("--hiscores names %d images, the card has %d" % (len(names), n))
    for x in names:
        if x and not HISCORES_NAME_RE.match(x):
            raise Refused("--hiscores: %r is not a group name (letters, digits, . _ -)" % x)
    keep = [ln for ln in text.splitlines() if not re.match(r"^\s*hiscores\s*=", ln)]
    keep += ["hiscores=%d|%s" % (i, x) for i, x in enumerate(names) if x]
    return "\n".join(keep) + "\n"


def conf_scores(text):
    """images.conf *text*'s own stores (PAD-2148): ``{index: name}``."""
    out = {}
    for line in (text or "").splitlines():
        m = re.match(r"^\s*scores\s*=\s*(\d+)\s*\|\s*(\S*)\s*$", line)
        if m and HISCORES_NAME_RE.match(m.group(2)):
            out[int(m.group(1))] = m.group(2)
    return out


def with_scores(text, spec, n):
    """images.conf *text* with its scores= lines replaced by *spec*'s (PAD-2148): ';'-separated,
    one store name per image in index order, '' = the image shares the title's store. An image
    with a name keeps its own settings, audits and high scores: the hook binds
    /data/nv.own/<name>/<title> over /data/nv/<title> before its game starts (the Stern Spike 2
    card's own machine store). None leaves *text* as it is."""
    if spec is None:
        return text
    names = [x.strip() for x in spec.split(";")] if spec.strip() else []
    if len(names) > n:
        raise Refused("--own-scores names %d images, the card has %d" % (len(names), n))
    for x in names:
        if x and not HISCORES_NAME_RE.match(x):
            raise Refused("--own-scores: %r is not a store name (letters, digits, . _ -)" % x)
    keep = [ln for ln in text.splitlines() if not re.match(r"^\s*scores\s*=", ln)]
    keep += ["scores=%d|%s" % (i, x) for i, x in enumerate(names) if x]
    return "\n".join(keep) + "\n"


def check_selector_dir(d):
    if not d or not os.path.isdir(d):
        raise Refused("--selector-dir %s is not a directory (ensures3select.sh installs one)" % d)
    for name, (_mode, required) in SELECTOR_FILES.items():
        if required and not os.path.isfile(os.path.join(d, name)):
            raise Refused("--selector-dir %s has no %s (ensures3select.sh installs it)" % (d, name))


def _selector_src(selector_dir, name):
    """Where selector file `name` comes from, or None for an optional one the dir lacks
    (padmenu.so from a selector built before PAD-1309)."""
    if name == "font.ttf":
        return _font_src(selector_dir)
    src = os.path.join(selector_dir, name)
    if not SELECTOR_FILES[name][1] and not os.path.isfile(src):
        return None
    return src


def _font_src(selector_dir):
    src = os.path.join(selector_dir, "font.ttf")
    if os.path.isfile(src):
        return src
    if os.path.isfile(HOST_FONT):
        return HOST_FONT
    raise Refused("no font.ttf in %s and no %s on this Linux: the menu would have nothing to draw its "
                  "words with (apt install fonts-dejavu-core)" % (selector_dir, HOST_FONT))


# ============================================================================== root: the volumes
def _run(cmd, **kw):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    if r.returncode:
        raise Refused("%s failed: %s" % (" ".join(cmd[:2]), r.stderr.decode(errors="replace").strip()))
    return r.stdout.decode(errors="replace").strip()


def _need_root():
    if os.geteuid() != 0:
        raise Refused("this step needs root (losetup, dm-crypt, mount): run it as root in WSL")


@contextlib.contextmanager
def interruptible():
    """SIGTERM, SIGINT and SIGHUP raised as KeyboardInterrupt, so a cancelled run unmounts the card on
    its way out (PAD-2408)."""
    def interrupt(signum, _frame):
        raise KeyboardInterrupt("signal %d" % signum)
    old = {}
    for name in ("SIGTERM", "SIGINT", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            with contextlib.suppress(ValueError, OSError):
                old[sig] = signal.signal(sig, interrupt)
    try:
        yield
    finally:
        for sig, was in old.items():
            with contextlib.suppress(ValueError, OSError):
                signal.signal(sig, was)


def _runs_us(pid):
    """Is *pid* a live run of this tool, or of its self test (s3multi_selftest.py, which works from its own process)?"""
    try:
        with open("/proc/%s/cmdline" % pid, "rb") as f:
            return b"s3multi" in f.read()
    except OSError:
        return False


_own_mounts = False


def own_mounts():
    """This run's mounts made its own: a rig that starts beside it (`unshare -m`) copies every mount it can
    see, and held the card open for as long as it ran; and a run that is killed leaves none behind."""
    global _own_mounts
    if _own_mounts:
        return
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    clone_newns, ms_rec, ms_private = 0x20000, 0x4000, 0x40000
    if libc.unshare(clone_newns) == 0:           # else (a container that forbids it): as before
        libc.mount(b"none", b"/", None, ms_rec | ms_private, None)
    _own_mounts = True


def _dm_names(folder="/sys/block"):
    """``[(dm-N, name)]`` of the mappings listed in *folder*, but for one that goes away as it is read."""
    out = []
    with contextlib.suppress(OSError):
        for dm in sorted(os.listdir(folder)):
            with contextlib.suppress(OSError):
                with open(os.path.join("/sys/block", dm, "dm", "name"), encoding="utf-8") as f:
                    out.append((dm, f.read().strip()))
    return out


def _loops_of(image):
    """The loop devices over the file *image*, by the file itself: the path the kernel shows for one a killed
    run left lacks the mount it was under."""
    st = os.stat(image)
    want = [str(st.st_ino), "%d:%d" % (os.major(st.st_dev), os.minor(st.st_dev))]
    rows = subprocess.run(["losetup", "-l", "-n", "-O", "NAME,BACK-INO,BACK-MAJ:MIN"],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode()
    return sorted(os.path.basename(r.split()[0]) for r in rows.splitlines() if r.split()[1:] == want)


def _detach(loop, image):
    """Let go of *loop*, but only while *image* is what it holds. A loop let go of while in use frees itself later
    and another program may have it by then: held open here it can't change hands between the look and the act."""
    import fcntl
    with contextlib.suppress(OSError):
        st = os.stat(image)
        fd = os.open(loop, os.O_RDONLY | os.O_CLOEXEC)
        try:
            info = fcntl.ioctl(fd, 0x4C05, bytes(232))              # LOOP_GET_STATUS64: lo_device, lo_inode, ...
            if struct.unpack_from("=QQ", info) == (st.st_dev, st.st_ino):
                fcntl.ioctl(fd, 0x4C01)                             # LOOP_CLR_FD
        finally:
            os.close(fd)


def release_leftovers(image, others=True):
    """A run killed outright leaves *image* mounted in the kernel; mounting it a second time beside that
    would ruin its filesystem. Whatever of ours still holds it is unmounted and let go; refused when
    something does not let go (another Linux on this PC is working on the card). Not *others*: a card that is
    only read, which other runs may be reading too: theirs is left alone."""
    from pinball_decryptor.core import dmcrypt
    image = os.path.realpath(image)
    for loop in _loops_of(image) if os.path.exists(image) else []:
        live = not others                        # its own run may be about to use it
        for dm, name in _dm_names(os.path.join("/sys/block", loop, "holders")):
            mine = re.match(r"pad1263_r[ow]_(\d+)_", name)
            if not mine:
                live = True
                continue
            if not others and (int(mine.group(1)) == os.getpid() or _runs_us(mine.group(1))):
                live = True
                continue
            if int(mine.group(1)) != os.getpid() and _runs_us(mine.group(1)):
                raise Refused("%s is open in another run: wait for that to end" % image)
            node = "/dev/mapper/" + name
            with open("/proc/self/mounts", encoding="utf-8", errors="replace") as f:
                at = [ln.split()[1] for ln in f if ln.split()[0] in (node, "/dev/" + dm)]
            for m in at:
                subprocess.run(["umount", m], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            dmcrypt.close_crypt(name, wait=30 if others else 0)      # a killed run's last writes are still going out
            if os.path.exists(os.path.join("/sys/block", dm)):
                if not others:
                    continue
                raise Refused("%s is open in another run: wait for that to end" % image)
            say("let go of %s, which a run that was cut short still held" % os.path.basename(image))
            live = False
        if not live or others:
            _detach("/dev/" + loop, image)


def _loop_node():
    """The /dev node of the loop device Linux offers next, made if it is missing. A node can be lost while
    the kernel keeps the device; it is then offered, and refused, for ever (seen in WSL, PAD-2458)."""
    with contextlib.suppress(OSError, Refused, ValueError):
        dev = _run(["losetup", "-f"])
        if re.fullmatch(r"/dev/loop\d+", dev) and not os.path.exists(dev):
            with open("/sys/block/%s/dev" % os.path.basename(dev)) as f:
                major, minor = map(int, f.read().split(":"))
            os.mknod(dev, stat.S_IFBLK | 0o660, os.makedev(major, minor))


def _free_loop(args, image, wait=10.0):
    """``losetup -f`` with *args*: the loop device's name. Asked again for *wait* seconds when the
    device it was offered went to another run, or has no node."""
    end = time.monotonic() + wait
    while True:
        try:
            return _run(["losetup", "-f", "--show"] + args)
        except Refused as e:
            if "failed to set up loop device" not in str(e) or not os.path.exists(image) or time.monotonic() > end:
                raise
        _loop_node()
        time.sleep(0.05)


@contextlib.contextmanager
def games_mounted(card, image, writable, mnt):
    """*image*'s games partition (laid out as *card*'s) mapped through dm-crypt
    and mounted at *mnt*; everything undone on the way out."""
    from pinball_decryptor.core import dmcrypt
    _need_root()
    own_mounts()
    release_leftovers(image, others=writable)
    subprocess.run(["modprobe", "dm_crypt"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not os.path.exists("/dev/mapper/control"):
        raise Refused("this Linux has no device-mapper (/dev/mapper/control): the card cannot be opened")
    name = "pad1263_%s_%d" % ("rw" if writable else "ro", os.getpid()) + "_" + uuid.uuid4().hex[:6]
    loop = dm = None
    mounted = False
    try:
        loop = _free_loop(([] if writable else ["-r"]) +
                          ["-o", str(card.part_offset), "--sizelimit", str(card.part_bytes), image], image)
        length = (card.part_bytes - card.segment_offset) // SECTOR
        dm = dmcrypt.open_crypt(name, loop, card.segment_offset // SECTOR, length, card.key,
                                readonly=not writable)
        os.makedirs(mnt, exist_ok=True)
        _run(["mount", "-t", "ext4", "-o", "rw" if writable else "ro,noload", dm, mnt])
        mounted = True
        yield mnt
    finally:
        if mounted:
            subprocess.run(["sync", "-f", mnt])
            subprocess.run(["umount", mnt])
        if dm:
            dmcrypt.close_crypt(name)
        if loop:
            _detach(loop, image)
        with contextlib.suppress(OSError):
            os.rmdir(mnt)


def _tree_bytes(d):
    n = files = 0
    for root, dirs, fs in os.walk(d):
        for f in fs:
            p = os.path.join(root, f)
            if not os.path.islink(p):
                with contextlib.suppress(OSError):
                    n += os.lstat(p).st_size
                    files += 1
    return n, files


def _tree_manifest(d):
    """{relative path: (kind, size or link target)} of a games tree."""
    out = {}
    for root, dirs, fs in os.walk(d):
        for name in dirs + fs:
            p = os.path.join(root, name)
            rel = os.path.relpath(p, d)
            if os.path.islink(p):
                out[rel] = ("l", os.readlink(p))
            elif os.path.isdir(p):
                out[rel] = ("d", 0)
            else:
                out[rel] = ("f", os.lstat(p).st_size)
    return out


# PAD-1507: a card written onto a Windows drive is made sparse by Windows first;
# the one definition is mkmulticard's (PAD-1533 gave Spike 2 and JJP the same)
_windows_sparse_file = mkc.windows_sparse_file


#: PAD-1586: where a card built for a Windows --out is put together, in turn: the first
#: with room for the card. The card store's disk (cardstore.ps1: one ext4 disk mounted in
#: every distro) is a Linux filesystem too, and usually the one with room when the distro's
#: own is short of a 64 GB card.
WORKDIRS = ("/var/tmp/pad_s3multi", "/mnt/wsl/cards/pad_s3multi")


def _work_dir(asked, need):
    """The Linux folder a card for a Windows --out is built in: *asked* (--workdir) when given,
    else the first of :data:`WORKDIRS` with *need* bytes free; refused in words when none has."""
    cands = [asked] if asked else list(WORKDIRS)
    seen = []
    for d in cands:
        d = os.path.abspath(d)
        parent = os.path.dirname(d)
        if not os.path.isdir(d) and not (asked or os.path.isdir(parent)):
            continue
        try:
            os.makedirs(d, exist_ok=True)
            free = shutil.disk_usage(d).free
        except OSError:
            continue
        if free >= need:
            return d
        seen.append("%s has %s free" % (d, _gb(free)))
    raise Refused("no Linux folder has room for the %s card while it is built (%s; give --workdir "
                  "on a bigger Linux disk)" % (_gb(need), "; ".join(seen) or "none found"))


def _used_copy():
    from pinball_decryptor.core import used_copy
    return used_copy


def used_pieces(path, ks):
    """PAD-2408: what of card file *path* is worth copying, as pieces ``[(offset, length)]`` in disk
    order: all but the blocks its filesystems call free (PAD-2333's map), the whole file when there is
    no such map. The bytes are copied as they lie, encrypted, so no key changes and none is needed to
    write them."""
    size = os.path.getsize(path)
    try:
        ranges = _card_mod().copy_ranges(path, ks)
    except Exception as e:                       # noqa: BLE001 - unreadable: the whole card, as before
        say("no map of the used blocks (%s): copying all of it" % e)
        ranges = None
    return cut_pieces([(0, size)] if ranges is None else ranges)


def cut_pieces(ranges):
    piece = _used_copy().PIECE
    return [(o, min(piece, off + n - o)) for off, n in ranges for o in range(off, off + n, piece)]


def _bytes_of(pieces):
    return sum(n for _o, n in pieces)


#: pieces of a card on their way at once, each read, hashed and written by one thread (PAD-2458)
COPIERS = 8


class Stopped(Exception):
    """A copy ended because the work it was for has."""


@contextlib.contextmanager
def meanwhile(work):
    """``work(stop)`` in a thread of its own beside the with block, which gets its future. When the block
    fails or is cancelled *stop* is set, and nothing goes on before the thread has ended."""
    stop = threading.Event()
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        job = pool.submit(work, stop)
        try:
            yield job
            job.result()
        except BaseException:
            stop.set()
            raise


def _copy_image_file(src, dst, pieces, stage="copying image 0's card", sync=False, stop=None):
    """*pieces* (:func:`used_pieces`) of card file *src* into a new file *dst* of the same size, metered ->
    ``[[offset, length, sha256]]`` of them, the sha256 None for one that is all zeros. Those are not
    written: like what is left out, they are holes where the filesystem allows one. *sync*: *dst* is on
    its disk when this returns. *stage* None: another step has the meter's words. *stop*: an Event that
    ends the copy with :class:`Stopped`."""
    total = os.path.getsize(src)
    if stage:
        PROGRESS.step(stage)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(dst)                           # a new file: one a dead run still holds is let go
    free = shutil.disk_usage(os.path.dirname(os.path.abspath(dst))).free
    if free < _bytes_of(pieces):
        raise Refused("%s has %s free; the card needs %s" % (os.path.dirname(os.path.abspath(dst)), _gb(free),
                                                            _gb(_bytes_of(pieces))))
    sparse = _windows_sparse_file(dst, total)
    with open(src, "rb", buffering=0) as fi, open(dst, "r+b" if sparse else "wb", buffering=0) as fo, \
            contextlib.ExitStack() as over:
        fo.truncate(total)
        read, write, threads = _at_offsets(fi, fo)
        # a card on a Windows drive: read and written by Windows, not through the share of it in WSL
        win_src, win_dst = winbytes.open_file(src), winbytes.open_file(dst, write=True)
        if win_src:
            over.push(win_src)
            read = _through(win_src.read, read)
        if win_dst:
            over.push(win_dst)
            write = _through(win_dst.write, write)

        def one(piece):
            if stop is not None and stop.is_set():
                raise Stopped("copying %s" % os.path.basename(src))
            off, n = piece
            data = _read_piece(read, off, n)
            digest = None
            if data != bytes(n):
                digest = hashlib.sha256(data).hexdigest()
                view = memoryview(data)
                while view:
                    done = write(off + n - len(view), view)
                    view = view[done:]
            _moved(n)
            return [off, n, digest]
        out = _each(one, pieces, threads)
        if sync:
            if win_dst:
                _through(win_dst.sync, lambda: None)()
            os.fsync(fo.fileno())
    return out


def _at_offsets(fi, fo=None):
    """``(read(offset, n), write(offset, data), threads)`` on open files; one thread where the system
    cannot read and write at an offset (the tests' Windows)."""
    if hasattr(os, "pread"):
        return (lambda off, n: os.pread(fi.fileno(), n, off),
                lambda off, data: os.pwrite(fo.fileno(), data, off), COPIERS)

    def read(off, n):
        fi.seek(off)
        return fi.read(n)

    def write(off, data):
        fo.seek(off)
        return fo.write(data)
    return read, write, 1


def _through(ask, instead):
    """*ask* of a :class:`winbytes.WinFile`, a call whose Windows program has died answered by *instead*:
    every call names its offset, so doing one again does no harm."""
    def call(*a):
        try:
            return ask(*a)
        except winbytes.Gone:
            return instead(*a)
    return call


def _read_piece(read, off, n):
    """*n* bytes at *off*, however short the single reads come; the end of the file is an error."""
    parts, got = [], 0
    while got < n:
        b = read(off + got, n - got)
        if not b:
            raise EOFError("the card ends at byte %d, inside what was to be read" % (off + got))
        parts.append(b)
        got += len(b)
    return parts[0] if len(parts) == 1 else b"".join(parts)


#: a test's way in: every path is treated as one on a Windows drive
AS_WINDOWS = False


def _on_windows(path):
    return AS_WINDOWS or bool(re.match(r"^/mnt/[a-z]/", path))


def games_pieces(card, keyfile):
    """The used pieces of *card*'s games partition: all a copy needs for :func:`games_mounted`."""
    at, end = card.part_offset, card.part_offset + card.part_bytes
    got = [(max(o, at), min(o + n, end)) for o, n in used_pieces(card.path, _key_source(keyfile, card.path))]
    return [(o, e - o) for o, e in got if e > o]


def staging(cards, keyfile, wd, need):
    """PAD-2458: ``{path: pieces}`` of the *cards* on a Windows drive to copy into *wd* before their games
    are read: reading file by file through a mount over 9p goes at a third of the speed. Empty when *wd*
    has no room for the largest beside the *need* bytes of the card itself."""
    out = {c.path: games_pieces(c, keyfile) for c in cards if _on_windows(c.path)}
    room = shutil.disk_usage(wd).free - need - (1 << 30)
    return out if out and max(map(_bytes_of, out.values())) <= room else {}


class Fetch:
    """The cards of *staged* (:func:`staging`) copied beside *part* in the background, one at a time in the
    order of *cards* (``[(index, Card)]``): the first at once, each next one while the one before it is being
    read, when *need* bytes and that card still fit. Leaving the with block stops and removes them."""

    def __init__(self, cards, staged, part, need):
        self.todo = [(i, c) for i, c in cards if c.path in staged]
        self.staged, self.part, self.need = staged, part, need
        self.stop, self.jobs = threading.Event(), {}
        self.pool = concurrent.futures.ThreadPoolExecutor(1)

    def __enter__(self):
        for old in glob.glob(glob.escape(self.part) + ".src*"):       # a run that was killed
            release_leftovers(old)
            os.unlink(old)
        self.ahead()
        return self

    def __exit__(self, *_exc):
        self.stop.set()
        self.pool.shutdown(wait=True)
        for i in self.jobs:
            self.drop(i)

    def at(self, i):
        return "%s.src%d" % (self.part, i)

    def ahead(self, must=None):
        """Start on the next card: *must* whatever the room (the copy itself refuses), else if there is room."""
        if not self.todo or (must is not None and self.todo[0][0] != must):
            return
        i, c = self.todo[0]
        pieces = self.staged[c.path]
        if must is None and shutil.disk_usage(os.path.dirname(self.part)).free < _bytes_of(pieces) + self.need:
            return
        self.todo.pop(0)
        self.jobs[i] = self.pool.submit(_copy_image_file, c.path, self.at(i), pieces, None, False, self.stop)

    def path(self, i, c):
        """Where image *i*'s card is read from: its copy, waited for, or *c* itself."""
        self.ahead(must=i)
        job = self.jobs.get(i)
        if job is None:
            return c.path
        PROGRESS.step("reading image %d's card" % i)
        try:
            job.result()
        except Refused:                          # the room went to something else meanwhile
            self.drop(i)
            return c.path
        self.ahead()
        return self.at(i)

    def drop(self, i):
        with contextlib.suppress(OSError):
            os.unlink(self.at(i))


@contextlib.contextmanager
def source_mounted(c, i, fetch, mnt):
    """Image *i*'s games (:class:`Card` *c*) mounted read-only, from the copy *fetch* made of its card when
    there is one; the copy is gone afterwards."""
    try:
        with games_mounted(c, fetch.path(i, c), False, mnt) as m:
            yield m
    finally:
        fetch.drop(i)


# ============================================================================== PAD-2458: the record of a written card
#: beside a card copied to a Windows drive: the sha256 of every piece written, as it was read off the
#: finished card. `verify` reads those pieces back instead of every file through the encryption.
CHECK_SUFFIX = ".pad-check.json"
CHECK_FORMAT = 1


def _check_stamp(path):
    st = os.stat(path)
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}


def drop_check(path):
    """Before card *path* is written: what the record says of it is over."""
    with contextlib.suppress(OSError):
        os.unlink(path + CHECK_SUFFIX)


def write_check(path, build_id, copied, areas):
    """The record of card *path*, in place under its final name. *copied*: :func:`_copy_image_file`'s;
    of the pieces that are all zeros only those of the system *areas* are kept."""
    spans = [(o, o + n) for v in areas.values() for o, n in v]
    pieces = [[o, n, d or hashlib.sha256(bytes(n)).hexdigest()] for o, n, d in copied
              if d or any(o < e and s < o + n for s, e in spans)]
    try:
        doc = dict(_check_stamp(path), format=CHECK_FORMAT, build_id=build_id, pieces=pieces)
        with open(path + CHECK_SUFFIX, "w", encoding="utf-8") as f:
            json.dump(doc, f, separators=(",", ":"))
    except OSError as e:
        drop_check(path)
        say("no record of the written card (%s): its check reads every file" % e)


def good_check(path, build):
    """The pieces on record for card *path*, or None: no record, another build's (*build*: the card's
    build.json), or the card file has changed since."""
    doc = _load_json(path + CHECK_SUFFIX)
    try:
        if doc["format"] == CHECK_FORMAT and doc["build_id"] and doc["build_id"] == build.get("build_id") \
                and all(doc[k] == v for k, v in _check_stamp(path).items()):
            return [(int(o), int(n), str(d)) for o, n, d in doc["pieces"]] or None
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    return None


def pieces_wrong(path, pieces):
    """How many of *pieces* (:func:`good_check`) card *path* does not hold as they were written."""
    with open(path, "rb", buffering=0) as f, contextlib.ExitStack() as over:
        read, _write, threads = _at_offsets(f)

        def digest(off, n):
            return hashlib.sha256(_read_piece(read, off, n)).hexdigest()
        win = winbytes.open_file(path)
        if win:                                  # hashed where it lies: only the digests cross over
            over.push(win)
            digest = _through(win.sha256, digest)

        def one(piece):
            off, n, want = piece
            try:
                got = digest(off, n)
            except (OSError, EOFError):          # it does not read at all
                got = None
            _moved(n)
            return got != want
        return sum(_each(one, pieces, threads))


def reads_back(card, part, tmp, trees, system):
    """What finished card *part* (still on the Linux side) holds otherwise than *trees* and *system* have
    it, through its own filesystem: ``[name]``. After this a digest of its blocks vouches for its files."""
    PROGRESS.step("checking the finished card")
    bad = []
    with games_mounted(card, part, False, os.path.join(tmp, "back")) as m:
        for d, want in trees.items():
            if _tree_wrong(want, hash_tree(os.path.join(m, PAD, d), _moved)):
                bad.append(d)
    got = system_digests(part, {k: [(o, n) for o, n, _d in v] for k, v in system.items()})
    return bad + [k for k in system if got[k] != [list(x) for x in system[k]]]


@contextlib.contextmanager
def copied_out(part, out, pieces):
    """Finished card *part* copied to *out* on its Windows drive while the with block reads it back; what the
    block raises stops the copy and removes it. The block gets the copy's future."""
    drop_cache(part)
    try:
        with meanwhile(lambda stop: _copy_image_file(part, out, pieces, None, True, stop)) as job:
            yield job
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(out)
        raise


def drop_cache(path):
    """*path* read off the disk from here on, not from what was just written to memory."""
    with contextlib.suppress(OSError, AttributeError):
        with open(path, "rb") as f:
            os.fsync(f.fileno())
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)


# ============================================================================== PAD-2408: trees, copied and hashed
#: files read at once off a card
READERS = 4
CHUNK = 8 << 20
#: the sha256 of every file of every tree and of the system areas, beside build.json
HASHES = "hashes.json"
#: a test's way in: told of each step an update has finished
STEP = None


_METER = threading.Lock()


def _moved(n):
    """PROGRESS.add from any of the :data:`READERS` threads."""
    with _METER:
        PROGRESS.add(n)


def _step(name):
    if STEP is not None:
        STEP(name)


def _first_block(path):
    """Where *path*'s first byte lies on its disk (FIEMAP), so files are read in disk order; its inode
    number when the filesystem does not say."""
    try:
        import fcntl
        fd = os.open(path, os.O_RDONLY)
        try:
            buf = bytearray(struct.pack("=QQIIII", 0, (1 << 64) - 1, 0, 0, 1, 0) + bytes(56))
            fcntl.ioctl(fd, 0xC020660B, buf)
            if struct.unpack_from("=I", buf, 20)[0]:
                return struct.unpack_from("=Q", buf, 40)[0]
        finally:
            os.close(fd)
    except (ImportError, OSError):
        pass
    return os.lstat(path).st_ino


def _entries(d):
    """``(directories, files, links, others)`` under *d* as sorted relative paths; lost+found left out."""
    out = ([], [], [], [])
    for root, dirs, fs in os.walk(d):
        if root == d and "lost+found" in dirs:
            dirs.remove("lost+found")
        for name in dirs + fs:
            p = os.path.join(root, name)
            m = os.lstat(p).st_mode
            k = 2 if stat.S_ISLNK(m) else 0 if stat.S_ISDIR(m) else 1 if stat.S_ISREG(m) else 3
            out[k].append(os.path.relpath(p, d))
    for x in out:
        x.sort()
    return out


def _each(work, items, threads=None):
    """*work* over *items* on *threads* (:data:`READERS`) threads; the first error ends the rest."""
    with concurrent.futures.ThreadPoolExecutor(threads or READERS) as pool:
        jobs = [pool.submit(work, x) for x in items]
        try:
            return [j.result() for j in jobs]
        except BaseException:
            for j in jobs:
                j.cancel()
            raise


def _hash_file(p, moved=None):
    h = hashlib.sha256()
    with open(p, "rb", buffering=0) as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                return h.hexdigest()
            h.update(b)
            if moved:
                moved(len(b))


def hash_tree(d, moved=None):
    """``{path: sha256}`` of tree *d* (a link: ``"-> target"``), its files read in disk order."""
    _dirs, files, links, _others = _entries(d)
    files.sort(key=lambda p: _first_block(os.path.join(d, p)))
    out = dict(zip(files, _each(lambda p: _hash_file(os.path.join(d, p), moved), files)))
    out.update((p, "-> " + os.readlink(os.path.join(d, p))) for p in links)
    return out


def _dress(src, dst, st):
    """*dst* given *src*'s owner, attributes, mode and times (in that order: a new owner clears some)."""
    os.chown(dst, st.st_uid, st.st_gid)
    with contextlib.suppress(OSError, AttributeError):   # the tests' Windows has none
        for k in os.listxattr(src):
            os.setxattr(dst, k, os.getxattr(src, k))
    os.chmod(dst, stat.S_IMODE(st.st_mode))
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))


def _copy_file(s_, q, moved=None):
    """File *s_* copied to the new file *q* as `cp -a` does -> the sha256 of what was read."""
    st = os.lstat(s_)
    holes = getattr(st, "st_blocks", 1 << 60) * 512 < st.st_size
    h = hashlib.sha256()
    with open(s_, "rb", buffering=0) as fi, open(q, "xb", buffering=0) as fo:
        while True:
            b = fi.read(CHUNK)
            if not b:
                break
            h.update(b)
            if holes and not b.strip(b"\0"):
                fo.seek(len(b), 1)
            else:
                view = memoryview(b)
                while view:
                    view = view[fo.write(view):]
            if moved:
                moved(len(b))
        fo.truncate(fi.tell())
    _dress(s_, q, st)
    return h.hexdigest()


def _copy_link(s_, q):
    st = os.lstat(s_)
    os.symlink(os.readlink(s_), q)
    os.lchown(q, st.st_uid, st.st_gid)
    with contextlib.suppress(OSError, NotImplementedError):
        os.utime(q, ns=(st.st_atime_ns, st.st_mtime_ns), follow_symlinks=False)


def copy_tree(src, dst, moved=None):
    """Games tree *src* copied into the empty folder *dst* as `cp -a` does, each file read once ->
    :func:`hash_tree`'s record of what was read. `game` is written last: until then the boot menu's
    hook does not take *dst* for an image, so one half copied is never started."""
    dirs, files, links, others = _entries(src)
    for p in dirs:
        os.makedirs(os.path.join(dst, p), exist_ok=True)
    first, again = {}, []
    for p in files:
        st = os.lstat(os.path.join(src, p))
        if st.st_nlink > 1 and first.setdefault((st.st_dev, st.st_ino), p) != p:
            again.append((p, first[(st.st_dev, st.st_ino)]))
    linked = {p for p, _q in again}
    files = [p for p in files if p not in linked]
    files.sort(key=lambda p: _first_block(os.path.join(src, p)))
    out = dict(zip(files, _each(lambda p: _copy_file(os.path.join(src, p), os.path.join(dst, p), moved), files)))
    for p, q in again:
        os.link(os.path.join(dst, q), os.path.join(dst, p))
        out[p] = out[q]
    for p in others:
        _run(["cp", "-a", os.path.join(src, p), os.path.join(dst, p)])
    for p in sorted(links, key=lambda p: p == "game"):
        _copy_link(os.path.join(src, p), os.path.join(dst, p))
        out[p] = "-> " + os.readlink(os.path.join(src, p))
    for p in sorted(dirs, reverse=True) + [""]:   # last: a write into a folder moves its time
        _dress(os.path.join(src, p), os.path.join(dst, p), os.lstat(os.path.join(src, p)))
    return out


def _tree_wrong(want, got):
    """The paths of a tree whose record *got* is not *want*, sorted."""
    return sorted(p for p in set(want) | set(got) if want.get(p) != got.get(p))


# ============================================================================== PAD-2408: the system areas
#: the MBR's code and disk id; the partition table after them is never written
BOOT_CODE = 446


def _table(path):
    with open(path, "rb") as f:
        return [(p["index"], p["ptype"], p["start_lba"], p["sectors"]) for p in _s3().parse_partitions(f)]


def system_pieces(path, pieces):
    """The parts of card *path* that hold the system every image runs on, as ``{name: pieces}``: the
    rootfs (p2, its encryption header with it) and the signed boot partition (p1), out of the used
    *pieces*. The machine's own partitions (p3 `/data`, p5 `/connectivity`) are not among them."""
    parts = {i: (lba * SECTOR, n * SECTOR) for i, _t, lba, n in _table(path)}
    out = collections.OrderedDict()
    for name in ("p2", "p1"):                    # the order they are written in: the kernel last
        at, size = parts[int(name[1])]
        got = [(max(o, at), min(o + n, at + size)) for o, n in pieces]
        out[name] = [(o, e - o) for o, e in got if e > o]
    return out


def system_digests(path, areas):
    """``{name: [[offset, length, sha256]]}`` of *areas* (:func:`system_pieces`) of card *path*."""
    uc = _used_copy()
    with open(path, "rb") as f:
        read = uc.reads(f)
        return {k: [[o, n, d] for (o, n), d in zip(v, uc.run_pass(read, v, moved=PROGRESS.add)[0])]
                for k, v in areas.items()}


def system_id(path):
    """A quick name for the system on card *path*: the boot partition, and the rootfs's encryption
    header and superblock. Two releases never share it."""
    parts = {i: (lba * SECTOR, n * SECTOR) for i, _t, lba, n in _table(path)}
    if 1 not in parts or 2 not in parts:
        raise Refused("%s is not a Spike 3 card" % os.path.basename(path))
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for off, left in ((parts[1][0], parts[1][1]), (parts[2][0], 17 << 20)):
            f.seek(off)
            while left > 0:
                b = f.read(min(CHUNK, left))
                if not b:
                    break
                h.update(b)
                left -= len(b)
    return h.hexdigest()


def carry_system(src, dst, areas):
    """Card *src*'s system (*areas* of it) written onto card *dst* -> its :func:`system_digests`. All of
    it is read once before the first write, and read back off the disk after the last."""
    want = system_digests(src, areas)
    with open(src, "rb") as fi, open(dst, "r+b") as fo:
        for name, pieces in areas.items():
            for o, n in pieces:
                fi.seek(o)
                b = fi.read(n)
                fo.seek(o)
                fo.write(b)
            if name == "p1":
                fi.seek(0)
                fo.seek(0)
                fo.write(fi.read(BOOT_CODE))
            fo.flush()
            os.fsync(fo.fileno())
            _step("system " + name)
    with open(dst, "rb") as f:
        with contextlib.suppress(OSError, AttributeError):
            for pieces in areas.values():
                for o, n in pieces:
                    os.posix_fadvise(f.fileno(), o, n, os.POSIX_FADV_DONTNEED)
    if system_digests(dst, areas) != want:
        raise Refused("the system partitions do not read back as they were written: check the disk the "
                      "card is on, then run Update again")
    return want


def write_hashes(mnt, build_id, trees, system):
    """The card's record, tied to its build.json by *build_id*: an older PAD that rewrites the trees
    gives build.json a new one, and the record is then no longer believed."""
    p = os.path.join(mnt, PAD, HASHES)
    with open(p + ".new", "w", encoding="utf-8") as f:
        json.dump({"build_id": build_id, "trees": trees, "system": system}, f, separators=(",", ":"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(p + ".new", p)


def good_hashes(raw, build):
    """``(trees, system)`` of hashes.json's bytes *raw* when it is *build*'s, else ``({}, {})``."""
    try:
        doc = json.loads(raw) if raw else {}
    except ValueError:
        doc = {}
    if not isinstance(doc, dict) or not doc.get("build_id") or doc["build_id"] != (build or {}).get("build_id"):
        return {}, {}
    return doc.get("trees") or {}, doc.get("system") or {}


def _lay_out(mnt, conf, selector_dir, media, media_dir, build_doc):
    """image 0's tree into pad/img0, the menu into pad/, the top-level links"""
    pad = os.path.join(mnt, PAD)
    if os.path.lexists(pad):
        raise Refused("image 0's games partition already has a /games/pad: is it a multi-boot card already?")
    img0 = os.path.join(pad, "img0")
    os.makedirs(img0)
    for name in sorted(os.listdir(mnt)):
        if name in (PAD, "lost+found"):
            continue
        os.rename(os.path.join(mnt, name), os.path.join(img0, name))
    if not os.path.lexists(os.path.join(img0, "game")):
        raise Refused("image 0's games partition has no `game` link: not a Spike 3 games tree")
    for name, (mode, _req) in SELECTOR_FILES.items():
        src = _selector_src(selector_dir, name)
        if src is None:
            continue
        shutil.copyfile(src, os.path.join(pad, name))
        os.chmod(os.path.join(pad, name), mode)
    with open(os.path.join(pad, "images.conf"), "w", encoding="utf-8", newline="\n") as f:
        f.write(conf)
    if media:
        _put_media(pad, media, media_dir)
    _write_build(mnt, build_doc)


def _put_media(pad, media, media_dir):
    """The menu's pictures and sounds into pad/media, and media.json beside them
    (PAD-2148: what the tab reads back to make them again)."""
    md = os.path.join(pad, "media")
    shutil.rmtree(md, ignore_errors=True)
    os.makedirs(md)
    for fn in media["files"]:
        shutil.copyfile(os.path.join(media_dir, fn), os.path.join(md, fn))
    man = os.path.join(media_dir, mkc.MEDIA_MANIFEST)
    if os.path.isfile(man):
        shutil.copyfile(man, os.path.join(pad, mkc.MEDIA_MANIFEST))


def _write_build(mnt, doc):
    p = os.path.join(mnt, PAD, "build.json")
    with open(p + ".new", "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(p + ".new", p)


def _link_top(mnt):
    for name, target in TOP_LINKS.items():
        p = os.path.join(mnt, name)
        if os.path.islink(p) and os.readlink(p) == target:
            continue
        if os.path.lexists(p):
            os.unlink(p)
        os.symlink(target, p)


# ============================================================================== PAD-2148: compact layout
#: --layout: copy (every tree whole) or store (a file shared by trees kept once)
LAYOUTS = ("copy", "store")


class FileStore:
    """PAD-2148 compact layout (Spike 2's ``--layout store``): a file of a games tree with the
    same bytes, mode and owner as one already on the card is made a hard link to it, so it is
    stored once. Every write to a tree makes a new file (`cp -a`, :func:`apply_diff`), never one
    through a link, so a tree never changes another."""

    def __init__(self):
        self.files = {}          # (size, mode, uid, gid) -> [path]
        self.sums = {}

    @staticmethod
    def _key(st):
        return (st.st_size, stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid)

    def _sum(self, p):
        if p not in self.sums:
            self.sums[p] = _hash_file(p)
        return self.sums[p]

    def know(self, d, record):
        """Tree *d*'s files hashed already (:func:`hash_tree`'s *record*)."""
        self.sums.update((os.path.join(d, p), v) for p, v in record.items() if not v.startswith("-> "))

    @staticmethod
    def _walk(d):
        for root, dirs, fs in os.walk(d):
            if root == d and "lost+found" in dirs:
                dirs.remove("lost+found")
            for f in sorted(fs):
                p = os.path.join(root, f)
                st = os.lstat(p)
                if stat.S_ISREG(st.st_mode) and st.st_size > 0:
                    yield root, p, st

    def add(self, d):
        """Tree *d*'s files as ones later trees may share, left as they are."""
        for _r, p, st in self._walk(d):
            self.files.setdefault(self._key(st), []).append(p)

    def share(self, d):
        """Every file of tree *d* that has the bytes, mode and owner of one in the store made a
        link to it (its folder's time kept); *d*'s other files join the store. ``(files, bytes)``."""
        n = saved = 0
        times = {}
        for root, p, st in list(self._walk(d)):
            key = self._key(st)
            hit = None
            if st.st_nlink == 1:
                for c in self.files.get(key, ()):
                    if os.lstat(c).st_ino != st.st_ino and self._sum(c) == self._sum(p):
                        hit = c
                        break
            if hit is None:
                self.files.setdefault(key, []).append(p)
                continue
            if root not in times:
                rs = os.lstat(root)
                times[root] = (rs.st_atime_ns, rs.st_mtime_ns)
            tmp = p + ".pad_link"
            try:
                os.link(hit, tmp)
            except OSError as e:                 # EMLINK: that file has all the links ext4 allows
                if e.errno != errno.EMLINK:
                    raise
                self.files[key].append(p)
                continue
            os.replace(tmp, p)
            n += 1
            saved += st.st_size
        for root, t in times.items():
            os.utime(root, ns=t)
        return n, saved


def _say_shared(i, got):
    n, b = got
    if n:
        say("image %d: %d files (%s) have the same bytes as files already on the card: kept once"
            % (i, n, _gb(b)))


def card_contents(path, keyfile=None):
    """``[(size, md5 hex)]`` of the files a card's release index lists (its game's folder, the
    bulk of a games tree), read without root; ``[]`` when it has none."""
    from pinball_decryptor.plugins.stern import sidx
    from pinball_decryptor.plugins.stern.info import index_name
    with card_reader(path, keyfile) as r:
        names = [n for n in _listdir(r, "spk/index") if n.lower().endswith(".sidx")]
        first = index_name(names)
        data = None
        for n in [first] + [x for x in names if x != first]:
            data = _read(r, "spk/index/" + n) if n else None
            if data:
                break
    return list(sidx.manifest_files(data).values()) if data else []


def shared_estimate(cards, keyfile=None):
    """Per card, the bytes the compact layout keeps once: its indexed files whose size and MD5
    are already on the card (an earlier image's, or its own again). From the indexes alone."""
    seen, out = set(), []
    for c in cards:
        n = 0
        for s, m in card_contents(c.path, keyfile):
            if s > 0 and (s, m) in seen:
                n += s
            seen.add((s, m))
        out.append(n)
    return out


def _own_bytes(r, rel):
    """What taking tree *rel* off a compact card frees: its files no other tree shares."""
    ino = _ino(r, rel)
    if ino is None:
        return 0
    return sum(node["size"] for _p, kind, _i, node in r.iter_tree(root_ino=ino, skip=("lost+found",))
               if kind == "file" and node.get("links", 1) == 1)


def _untimed(m):
    """A manifest without file times: a shared file of a compact card has its first tree's."""
    return {p: (v[0], v[1], 0, v[3]) for p, v in m.items()}


def build_card(a):
    _need_root()
    plan = make_plan(a)
    cards, media = plan["cards"], plan["media"]
    if not plan["fits"]:
        raise Refused("the images need %s and image 0's games partition has %s free"
                      % (_gb(plan["need"]), _gb(plan["room"])))
    check_selector_dir(a.selector_dir)
    out = os.path.abspath(a.out)
    for c in cards:
        if os.path.normcase(c.path) == os.path.normcase(out):
            raise Refused("--out is one of the images")
    if os.path.exists(out) and not a.force:
        raise Refused("%s exists (--force replaces it)" % out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    ks = _key_source(a.keyfile, cards[0].path)
    pieces = used_pieces(cards[0].path, ks)
    work = sum(c.used for c in cards[1:])
    need = _bytes_of(pieces) + work + menu_bytes(media)
    free = shutil.disk_usage(os.path.dirname(out) or ".").free
    if free < need + (1 << 30):
        raise Refused("%s has %s free; the card needs %s" % (os.path.dirname(out), _gb(free), _gb(need)))
    # PAD-2796: every image runs in one cabinet, so image 0's game says where its buttons are
    conf = with_cabinet(conf_from_args(a, cards, media), cabinet_keys(card_program(cards[0], a.keyfile)[1]))
    if getattr(a, "editions", False):
        edition = edition_contract(card_programs(cards, a.keyfile))
        conf = with_edition(conf, edition)
        _say_edition(edition)
    if media:
        for fn in media["files"]:
            if not os.path.isfile(os.path.join(a.media_dir, fn)):
                raise Refused("--media-dir %s has no %s" % (a.media_dir, fn))
    build_id = uuid.uuid4().hex
    doc = {"tool": TOOL, "version": VERSION, "built": datetime.datetime.now().isoformat(timespec="seconds"),
           "build_id": build_id, "layout": plan["layout"],
           "images": [source_record(c, i) for i, c in enumerate(cards)]}
    print_plan(plan)
    report_modes(card_modes(cards, a.keyfile))
    # THE LOOP DEVICE STAYS ON THE LINUX SIDE: the build maps the card through
    # a loop device, and one over a file on a Windows drive (/mnt/<drive>, 9p)
    # is the one place this tool must never put one (the JJP builder's rule).
    # A Windows --out is built in --workdir and copied there once finished.
    on_windows = _on_windows(out)
    if on_windows:
        wd = _work_dir(a.workdir, need + (1 << 30))
        part = os.path.join(wd, os.path.basename(out) + ".part")
    else:
        wd, part = os.path.dirname(out), out + ".part"
    areas = system_pieces(cards[0].path, pieces)
    staged = staging(cards[1:], a.keyfile, wd, need)
    held = sum(map(_bytes_of, areas.values())) + cards[0].used + work      # read once more to know it is right
    PROGRESS.start(_bytes_of(pieces) + sum(map(_bytes_of, staged.values())) + held
                   + (need + held if on_windows else 0), "building")
    t0 = time.time()
    say("copying %s (%s of %s in use) to %s" % (os.path.basename(cards[0].path), _gb(_bytes_of(pieces)),
                                               _gb(cards[0].size), part))
    release_leftovers(part)
    tmp = tempfile.mkdtemp(prefix="pad_s3multi_", dir="/var/tmp")
    try:
        _copy_image_file(cards[0].path, part, pieces)
        PROGRESS.step("reading image 0's system")
        system = system_digests(cards[0].path, areas)
        trees = collections.OrderedDict()
        doc["system"] = system_record(cards[0])
        with Fetch(list(enumerate(cards))[1:], staged, part, need) as fetch, \
                games_mounted(cards[0], part, True, os.path.join(tmp, "out")) as mo:
            _lay_out(mo, conf, a.selector_dir, media, a.media_dir, doc)
            _put_test_entry(os.path.join(mo, PAD), media, getattr(a, "test_entry", False))
            say("image 0 (%s) moved to /games/pad/img0" % cards[0].iid)
            img0 = os.path.join(mo, PAD, "img0")
            _record_tree(doc["images"][0], img0)
            PROGRESS.step("reading image 0's games")
            trees["img0"] = hash_tree(img0, _moved)
            store = FileStore() if plan["layout"] == "store" else None
            if store:
                store.know(img0, trees["img0"])
                _say_shared(0, store.share(img0))
            for i, c in enumerate(cards[1:], 1):
                dst = os.path.join(mo, PAD, "img%d" % i)
                os.makedirs(dst)
                with source_mounted(c, i, fetch, os.path.join(tmp, "src%d" % i)) as ms:
                    PROGRESS.step("copying image %d's games" % i)
                    say("image %d: copying %s's games tree (%s)" % (i, c.iid, _gb(c.used)))
                    trees["img%d" % i] = copy_tree(ms, dst, _moved)
                    want, got = dir_manifest(ms), dir_manifest(dst)
                if want != got:
                    raise Refused("image %d is not its source after the copy: %r"
                                  % (i, sorted(set(want.items()) ^ set(got.items()))[:3]))
                _record_tree(doc["images"][i], dst)
                say("image %d: %d files, %s, in /games/pad/img%d"
                    % (i, doc["images"][i]["files"], _gb(doc["images"][i]["tree_bytes"]), i))
                if store:
                    store.know(dst, trees["img%d" % i])
                    _say_shared(i, store.share(dst))
            write_hashes(mo, build_id, trees, system)
            _write_build(mo, doc)
            _link_top(mo)
            say("/games/game -> %s: the menu runs first at every power-up" % TOP_LINKS["game"])
        if on_windows:
            say("copying the finished card to %s" % out)
            with copied_out(part, out + ".part", used_pieces(part, ks)) as job:
                wrong = reads_back(cards[0], part, tmp, trees, system)
                if wrong:
                    raise Refused("the finished card does not read back as it was written (%s): check the disk "
                                  "%s is on, then build again" % (", ".join(wrong), wd))
                PROGRESS.step("copying the finished card")
            copied = job.result()
            os.unlink(part)
            part = out + ".part"
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(part)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    drop_check(out)
    os.replace(part, out)
    if on_windows:
        write_check(out, build_id, copied, areas)
    with open(out + ".pad-build.json", "w", encoding="utf-8") as f:
        json.dump({"build_id": build_id, "tool": TOOL, "multiboot": True,
                   "images": [os.path.basename(c.path) for c in cards]}, f, indent=1)
    PROGRESS.finish()
    say("built %s: %d images in %.0f s" % (out, len(cards), time.time() - t0))
    return 0


# ============================================================================== testcard
#: PAD-1586: a Spike 3 TEST CARD's test files, under /games/pad (the menu's own folder)
TESTCARD_SUBDIR = "testcard"
#: the Spike 3 machine's screen (the game's HDMI-A-2, 1920x1080): what its test pictures and
#: clips are fitted to, where a Spike 2 card's are fitted to the 1360x768 LCD
SCREEN = (1920, 1080)


def testcard_conf(media, colour):
    """images.conf of a Spike 3 test card: the one image (img0, never booted: testcard=on keeps
    the menu up until power-off) under the test card's title, the colour profile its pictures
    are shown with, and the test items - the same lines mkmulticard writes for a Spike 2 test
    card, which the menu (one codeselect for both) reads alike."""
    text = render_conf(["img0"], [mkc.TESTCARD_TITLE], [mkc.TESTCARD_SUBTITLE], 0, 0,
                       media["rows"] if media else [], None, None,
                       media["volume"] if media else None)
    lines = text.rstrip("\n").split("\n")
    lines.append(mkc.conf_colour_line(0, colour or dict(mkc.TESTCARD_NO_CHANGE)))
    if media and media.get("test_files"):
        lines.append("test_dir=%s/%s" % (PAD_DIR, TESTCARD_SUBDIR))
    lines.extend(mkc.conf_test_lines(media["tests"] if media else None))
    lines.append("testcard=on")
    return "\n".join(lines) + "\n"


def testcard_card(a):
    """Write the Spike 3 TEST CARD --out from --primary (PAD-1586). Every partition past the
    signed boot one is LUKS2 under the board's own key, so a Spike 3 test card cannot be made
    small the Spike 2 way (fresh partitions around boot and rootfs): it is --primary's card,
    copied, laid out as a multi-boot card with no other image - its games tree in pad/img0 (the
    boot splash and conagent find theirs through the top links), the menu in pad/ with
    testcard=on, and the test files in pad/testcard."""
    _need_root()
    card = Card(a.primary, getattr(a, "keyfile", None))
    # the test pictures and clips are the Spike 3 screen's size (selectmedia prepare --screen)
    mkc.PNG_MAX = SCREEN
    media = mkc.plan_media(a.media_dir, 1, tests_apart=True) if a.media_dir else None
    colour = mkc.parse_testcard_colour(a.color)
    check_selector_dir(a.selector_dir)
    out = os.path.abspath(a.out)
    if os.path.normcase(out) == os.path.normcase(card.path):
        raise Refused("--out is the card it is made from")
    if os.path.exists(out) and not a.force:
        raise Refused("%s exists (--force replaces it)" % out)
    ks = _key_source(getattr(a, "keyfile", None), card.path)
    pieces = used_pieces(card.path, ks)
    need = menu_bytes(media)
    whole = _bytes_of(pieces) + need
    room = card.fs_bytes - card.used
    if need * 1.10 + (256 << 20) > room:
        raise Refused("the test files need %s and %s's games partition has %s free"
                      % (_gb(need), card.iid, _gb(room)))
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    conf = with_cabinet(testcard_conf(media, colour),
                        cabinet_keys(card_program(card, getattr(a, "keyfile", None))[1]))
    build_id = uuid.uuid4().hex
    doc = {"tool": TOOL, "version": VERSION, "built": datetime.datetime.now().isoformat(timespec="seconds"),
           "build_id": build_id, "testcard": True,
           "images": [{"dir": "img0", "card": os.path.basename(card.path), "title": card.title,
                       "version": card.version, "bytes": card.used}]}
    on_windows = _on_windows(out)
    if on_windows:
        wd = _work_dir(a.workdir, whole + (1 << 30))
        part = os.path.join(wd, os.path.basename(out) + ".part")
        PROGRESS.start(2 * whole, "building")
    else:
        if shutil.disk_usage(os.path.dirname(out) or ".").free < whole + (1 << 30):
            raise Refused("%s has too little room for a %s card" % (os.path.dirname(out), _gb(whole)))
        part = out + ".part"
        PROGRESS.start(whole, "building")
    t0 = time.time()
    say("test card: %s's card (%s), its games partition laid out for the TEST CARD menu"
        % (card.iid, _gb(card.size)))
    release_leftovers(part)
    _copy_image_file(card.path, part, pieces)
    tmp = tempfile.mkdtemp(prefix="pad_s3testcard_", dir="/var/tmp")
    try:
        with games_mounted(card, part, True, os.path.join(tmp, "out")) as mo:
            _lay_out(mo, conf, a.selector_dir, media, a.media_dir, doc)
            tests = (media or {}).get("test_files") or {}
            if tests:
                put_test_files(os.path.join(mo, PAD, TESTCARD_SUBDIR), media)
                say("test card: %d test file%s in %s/%s (%s)" % (
                    len(tests), "" if len(tests) == 1 else "s", PAD_DIR, TESTCARD_SUBDIR,
                    _gb(media["test_bytes"])))
            _link_top(mo)
            say("/games/game -> %s: the TEST CARD menu at every power-up; nothing boots" % TOP_LINKS["game"])
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(part)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if on_windows:
        say("copying the finished card to %s" % out)
        _copy_image_file(part, out + ".part", used_pieces(part, ks), "copying the finished card", sync=True)
        os.unlink(part)
        part = out + ".part"
    drop_check(out)
    os.replace(part, out)
    with open(out + ".pad-build.json", "w", encoding="utf-8") as f:
        json.dump({"build_id": build_id, "tool": TOOL, "testcard": True,
                   "images": [os.path.basename(card.path)]}, f, indent=1)
    PROGRESS.finish()
    say("test card: %s (%s; write it like any card image) in %.0f s" % (out, _gb(card.size), time.time() - t0))
    return 0


# ============================================================================== inject
def inject_card(a):
    """The menu alone, rewritten into an existing multi-boot card: s3select,
    padselect.sh, font.ttf, images.conf (from the flags, or the card's own
    titles when none are given) and media/. The games trees are not touched.
    Works on the card where it is (a Windows drive too, as Write's grow step
    does): only a few MB are written."""
    _need_root()
    check_selector_dir(a.selector_dir)
    card = Card(a.card, a.keyfile)
    drop_check(card.path)
    tmp = tempfile.mkdtemp(prefix="pad_s3inject_", dir="/var/tmp")
    try:
        with games_mounted(card, card.path, True, os.path.join(tmp, "card")) as m:
            pad = os.path.join(m, PAD)
            conf_p = os.path.join(pad, "images.conf")
            if not os.path.isfile(conf_p):
                raise Refused("%s has no /games/pad/images.conf: not a Spike 3 multi-boot card" % a.card)
            with open(conf_p, encoding="utf-8") as f:
                old_text = f.read()
            old = parse_conf(old_text)
            dirs = [p for p, _t, _s in old["images"]]
            # PAD-2380: the TEST CARD entry, put on, taken off, or kept as the card has it
            entry = mkc.test_entry_wanted(a, old)
            media = plan_menu_media(a.media_dir, len(dirs), entry)
            if media and entry:
                have = os.path.join(pad, TEST_ENTRY_SUBDIR)
                check_test_files_room(media["test_bytes"], shutil.disk_usage(m).free +
                                      (_tree_bytes(have)[0] if os.path.isdir(have) else 0))
            if a.titles is None:
                a.titles = ";".join(t for _p, t, _s in old["images"])
            if a.subtitles is None:
                a.subtitles = ";".join(s for _p, _t, s in old["images"])
            # PAD-1309: the card's own BACK hold rides through a menu-only inject
            if getattr(a, "back_hold", None) is None:
                a.back_hold = old.get("back_hold")
            # PAD-2141: and so does whether the games' BOOT MENU rows decide
            if getattr(a, "menu_rows", None) is None:
                a.menu_rows = old.get("menu_rows") == "on"
            # PAD-2088: and so do its high-score groups
            if getattr(a, "hiscores", None) is None:
                with open(conf_p, encoding="utf-8") as f:
                    groups = conf_hiscores(f.read())
                a.hiscores = ";".join(groups.get(i, "") for i in range(len(dirs)))
            # PAD-2148: and its images' own stores
            if getattr(a, "own_scores", None) is None:
                with open(conf_p, encoding="utf-8") as f:
                    own = conf_scores(f.read())
                a.own_scores = ";".join(own.get(i, "") for i in range(len(dirs)))
            stand_ins = [type("C", (), {"label": lambda self: "", "path": d})() for d in dirs]
            conf = with_cabinet(conf_from_args(a, stand_ins, media, old_text),
                                cabinet_keys(tree_program(os.path.join(pad, dirs[0]))[1]))
            # PAD-1325: --editions reads every image's EDITION; without either flag the card keeps
            # what it says, and --no-editions gives it its menu back
            with open(conf_p, encoding="utf-8") as f:
                edition = conf_edition(f.read())
            if getattr(a, "editions", False):
                edition = edition_contract(tree_programs(pad, dirs))
                _say_edition(edition)
            elif getattr(a, "no_editions", False):
                edition = None
            conf = with_edition(conf, edition)
            for name, (mode, _req) in SELECTOR_FILES.items():
                src = _selector_src(a.selector_dir, name)
                if src is None:
                    continue
                shutil.copyfile(src, os.path.join(pad, name + ".new"))
                os.chmod(os.path.join(pad, name + ".new"), mode)
                os.replace(os.path.join(pad, name + ".new"), os.path.join(pad, name))
            with open(conf_p + ".new", "w", encoding="utf-8", newline="\n") as f:
                f.write(conf)
            os.replace(conf_p + ".new", conf_p)
            if media:
                _put_media(pad, media, a.media_dir)
            _put_test_entry(pad, media, entry)
            _link_top(m)
            say("the menu rewritten on %s (%d images)" % (a.card, len(dirs)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    rec = card.path + ".pad-build.json"
    doc = {}
    with contextlib.suppress(OSError, ValueError):
        with open(rec, encoding="utf-8") as f:
            doc = json.load(f)
    doc.update({"build_id": uuid.uuid4().hex, "tool": TOOL, "multiboot": True,
                "injected": datetime.datetime.now().isoformat(timespec="seconds")})
    with open(rec, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
    return 0


# ============================================================================== verify
def verify_card(a):
    _need_root()
    card = Card(a.card, a.keyfile)
    sources, hashed = [], b""
    if a.primary:
        sources = [Card(p, a.keyfile) for p in [a.primary] + list(a.extra or [])]
    bad = []
    release_leftovers(card.path)
    drop_cache(card.path)
    tmp = tempfile.mkdtemp(prefix="pad_s3verify_", dir="/var/tmp")
    try:
        with games_mounted(card, card.path, False, os.path.join(tmp, "card")) as m:
            pad = os.path.join(m, PAD)
            conf_p = os.path.join(pad, "images.conf")
            if not os.path.isfile(conf_p):
                raise Refused("%s has no /games/pad/images.conf: not a Spike 3 multi-boot card" % a.card)
            with open(conf_p, encoding="utf-8") as f:
                conf = parse_conf(f.read())
            dirs = [p for p, _t, _s in conf["images"]]
            build = _load_json(os.path.join(pad, "build.json"))
            with contextlib.suppress(OSError):
                with open(os.path.join(pad, HASHES), "rb") as f:
                    hashed = f.read()
            trees, system = good_hashes(hashed, build)
            # PAD-2458: a card as this PC wrote it is held to the digests of what was written. They were
            # taken off a card whose files had just been read back against hashes.json, so they vouch for
            # the files too; one that differs is looked for file by file below.
            quick = good_check(card.path, build)
            if quick:
                PROGRESS.start(_bytes_of((o, n) for o, n, _d in quick), "checking")
                off = pieces_wrong(card.path, quick)
                print("contents: %s read back, %s" % (
                    _gb(_bytes_of((o, n) for o, n, _d in quick)), "all as it was written" if not off
                    else "%d of %d parts DIFFER from what was written" % (off, len(quick))))
                if off:
                    bad.append("contents")
                    quick = None
            if quick:
                system = {}
            elif trees:
                PROGRESS.start(card.used + sum(x[1] for v in system.values() for x in v), "checking")
            print("images: %s" % " ".join(dirs))
            if build.get("updating"):
                print("update: NOT FINISHED (run Update again: it carries on)")
                bad.append("an update that was cut short")
            if conf.get("back_hold") is not None:
                print("back_hold=%d" % conf["back_hold"])
            if conf.get("menu_rows") == "on":
                print("menu_rows=on")
            if conf["test_entry"]:
                with open(conf_p, encoding="utf-8") as f:
                    tests = conf_test_files(f.read())
                gone = [n for n in tests if not os.path.isfile(os.path.join(pad, TEST_ENTRY_SUBDIR, n))]
                print("test entry: %d tests%s" % (len(tests), ", MISSING " + " ".join(gone) if gone else " OK"))
                if gone:
                    bad.append("test entry")
            with open(conf_p, encoding="utf-8") as f:
                for i, g in sorted(conf_hiscores(f.read()).items()):
                    print("hiscores=%d|%s" % (i, g))
            # PAD-1325: a card of editions - every image's program must carry EDITION for them all
            with open(conf_p, encoding="utf-8") as f:
                edition = conf_edition(f.read())
            if edition:
                from pinball_decryptor.plugins.stern import editions as _Ed
                print("edition=%s|%s|%d" % (edition["store"], edition["key"], edition["values"]))
                for d in dirs:
                    try:
                        ed = _Ed.in_program(tree_program(os.path.join(pad, d))[1])
                    except Refused:
                        ed = None
                    ok = ed is not None and ed["values"] == edition["values"]
                    print("edition %s: %s" % (d, ("EDITION 1-%d OK" % ed["values"]) if ok
                                              else "NO EDITION for %d" % edition["values"]))
                    if not ok:
                        bad.append(d + " edition")
            for name, target in TOP_LINKS.items():
                got = os.readlink(os.path.join(m, name)) if os.path.islink(os.path.join(m, name)) else None
                print("link /games/%s -> %s: %s" % (name, got, "OK" if got == target else "WRONG"))
                if got != target:
                    bad.append("link " + name)
            for name, (_mode, required) in SELECTOR_FILES.items():
                if not required and not os.path.isfile(os.path.join(pad, name)) and not (
                        a.selector_dir and os.path.isfile(os.path.join(a.selector_dir, name))):
                    continue                      # an optional file neither side has
                ok = os.path.isfile(os.path.join(pad, name))
                if a.selector_dir and name != "font.ttf" and ok:
                    ok = _sha(os.path.join(pad, name)) == _sha(os.path.join(a.selector_dir, name))
                print("menu %s: %s" % (name, "OK" if ok else "MISSING or DIFFERENT"))
                if not ok:
                    bad.append(name)
            for i, d in enumerate(dirs):
                tree = os.path.join(pad, d)
                g = os.path.join(tree, "game")
                game_ok = os.path.islink(g) and os.path.isfile(os.path.realpath(g)) and \
                    os.path.realpath(g).startswith(os.path.realpath(tree) + os.sep)
                n, files = _tree_bytes(tree) if os.path.isdir(tree) else (0, 0)
                line = "image %d %s: %d files, %s, game %s" % (i, d, files, _gb(n), "OK" if game_ok else "BROKEN")
                if not game_ok:
                    bad.append(d + " game")
                if i < len(sources):
                    with games_mounted(sources[i], sources[i].path, False, os.path.join(tmp, "s%d" % i)) as ms:
                        want = _tree_manifest(ms)
                    want.pop("lost+found", None)
                    got = _tree_manifest(tree)
                    same = want == got
                    line += ", against %s: %s" % (os.path.basename(sources[i].path),
                                                   "IDENTICAL" if same else "DIFFERS")
                    if not same:
                        diff = sorted(set(want.items()) ^ set(got.items()))[:5]
                        line += " %r" % diff
                        bad.append(d + " tree")
                print(line)
                if quick:
                    pass
                elif d in trees and os.path.isdir(tree):
                    PROGRESS.step("checking image %d's games" % i)
                    wrong = _tree_wrong(trees[d], hash_tree(tree, _moved))
                    print("contents %d %s: %s" % (i, d, "%d files read back, all as they were written" % files
                                                  if not wrong else "%d files DIFFER from what was written (%s)"
                                                  % (len(wrong), ", ".join(wrong[:3]))))
                    if wrong:
                        bad.append(d + " contents")
                elif trees:
                    print("contents %d %s: not on record" % (i, d))
            if not trees and not quick and "contents" not in bad:
                print("contents: not checked (this card was written before PAD kept a record of them; "
                      "a card built now has one)")
        for name, was in sorted(system.items()):
            PROGRESS.step("checking the system")
            got = system_digests(card.path, {name: [(o, n) for o, n, _d in was]})[name]
            n = sum(x != list(y) for x, y in zip(got, was))
            print("system %s: %s" % (name, "OK" if not n else "%d of %d parts DIFFER from what was written"
                                     % (n, len(was))))
            if n:
                bad.append("system " + name)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    PROGRESS.finish()
    print("verify: %s" % ("OK" if not bad else "FAILED (%s)" % ", ".join(bad)))
    return 0 if not bad else 1


# ============================================================================== PAD-2148: records
def _ts():
    """treesync (beside mkmulticard): a card file's stamp, as the Stern card records it."""
    return mkc._treesync()


def source_record(c, i):
    """build.json's row for image *i* (:class:`Card` *c*): where it came from and the stamp of that
    file when it was copied - what `update` tells an unchanged image by, and what `inspect` gives
    the tab to put the image's file back on its row."""
    return collections.OrderedDict([
        ("index", i), ("dir", "img%d" % i), ("card", os.path.basename(c.path)), ("source", c.path),
        ("stamp", _ts().source_stamp(c.path)), ("title", c.title), ("version", c.version),
        ("bytes", c.used), ("files", None), ("tree_bytes", None)])


def system_record(c):
    """build.json's `system`: the card whose boot and rootfs partitions this one carries."""
    return collections.OrderedDict([("card", os.path.basename(c.path)), ("title", c.title),
                                    ("version", c.version)])


def _load_json(p):
    try:
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _record_tree(rec, tree):
    n, files = _tree_bytes(tree)
    rec["tree_bytes"], rec["files"] = n, files


# ============================================================================== PAD-2148: reading a card without root
@contextlib.contextmanager
def card_reader(path, keyfile=None):
    """An ``Ext4Reader`` over *path*'s games filesystem, through PAD's own decryptor (no root)."""
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    try:
        vol = _card_mod().open_games(path, key_source=_key_source(keyfile, path))
    except Refused:
        raise
    except Exception as e:                       # Spike3KeyError, ValueError: say which card
        raise Refused("%s: %s" % (os.path.basename(path), e))
    try:
        yield Ext4Reader(vol, 0, vol.size)
    finally:
        vol.close()


def _ino(r, rel):
    """The inode NUMBER of *rel* on reader *r*, or None."""
    ino = 2
    for name in rel.strip("/").split("/"):
        if not name:
            continue
        node = r.read_inode(ino)
        if (node["mode"] & 0xF000) != 0x4000:
            return None
        ino = next((c for n, c, _t in r._iter_dir(node) if n == name), None)
        if ino is None:
            return None
    return ino


def _read(r, rel):
    """The bytes of file *rel* on reader *r*, or None."""
    ino = _ino(r, rel)
    if ino is None:
        return None
    node = r.read_inode(ino)
    if (node["mode"] & 0xF000) != 0x8000:
        return None
    return bytes(r.read_file_bytes(node))


def _listdir(r, rel):
    ino = _ino(r, rel)
    if ino is None:
        return []
    node = r.read_inode(ino)
    if (node["mode"] & 0xF000) != 0x4000:
        return []
    return sorted(n for n, _c, _t in r._iter_dir(node) if n not in (".", ".."))


def reader_manifest(r, rel=""):
    """``{path: (kind, size, mtime, link)}`` of the tree under *rel* on reader *r* - the shape
    :func:`dir_manifest` gives for a mounted one, so the two compare."""
    ino = _ino(r, rel) if rel else 2
    if ino is None:
        raise Refused("the card has no /games/%s" % rel)
    out = {}
    for p, kind, _i, node in r.iter_tree(root_ino=ino, skip=("lost+found",)):
        if kind == "file":
            out[p] = ("f", node["size"], node["mtime"], "")
        elif kind == "symlink":
            out[p] = ("l", 0, 0, r.read_symlink(node))
        elif kind == "dir":
            out[p] = ("d", 0, 0, "")
        else:
            out[p] = ("o", 0, 0, "")
    return out


def dir_manifest(d):
    """``{path: (kind, size, mtime, link)}`` of the mounted tree *d* (lost+found left out)."""
    out = {}
    for root, dirs, fs in os.walk(d):
        if root == d and "lost+found" in dirs:
            dirs.remove("lost+found")
        for name in dirs + fs:
            p = os.path.join(root, name)
            rel = os.path.relpath(p, d)
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                out[rel] = ("l", 0, 0, os.readlink(p))
            elif stat.S_ISDIR(st.st_mode):
                out[rel] = ("d", 0, 0, "")
            elif stat.S_ISREG(st.st_mode):
                out[rel] = ("f", st.st_size, int(st.st_mtime), "")
            else:
                out[rel] = ("o", 0, 0, "")
    return out


def tree_diff(old, new):
    """What turns tree *old* into tree *new*: ``(remove, write, bytes)`` - the paths to take away
    first (gone, or another kind or link now), the paths to write (new or changed: a file by
    size and time, as `cp -a` keeps them) and the bytes those writes carry."""
    remove = [p for p, v in old.items()
              if p not in new or new[p][0] != v[0] or (v[0] in "lo" and new[p] != v)]
    write = [p for p, v in new.items() if p not in old or old[p] != v or p in remove]
    gone = set(remove)
    write = sorted(set(write) | {p for p in new if p in gone})
    return remove, write, sum(new[p][1] for p in write if new[p][0] == "f")


def apply_diff(src, dst, old, new, record=None, moved=None, shared=False):
    """Tree *dst* (manifest *old*) made the copy of *src* (manifest *new*), writing only what
    :func:`tree_diff` names. Owners, modes and times are the source's, as `cp -a` gives them.
    A file of the same size is compared first: the same bytes are not written again.
    *record* is what :func:`hash_tree` gave for *dst* (or as much of it as is known); it is made
    *src*'s. *shared*: a compact card, whose hard links are left as they are (on any other card a file
    that has them gets one of its own). `game` goes first and comes back last, so the boot menu's hook never starts a tree
    that is half way. ``(bytes written, files found the same)``."""
    remove, write, _n = tree_diff(old, new)
    record = {} if record is None else record
    known = dict(record)
    if (remove or write) and old.get("game", ("",))[0] == "l":
        remove, write = sorted(set(remove) | {"game"}), sorted(set(write) | ({"game"} & set(new)))
    gone, done, same, written = set(remove), set(), [], []
    for p in sorted(remove, key=lambda p: (p == "game", p), reverse=True):
        if any(p.startswith(x + "/") for x in done):
            continue
        q = os.path.join(dst, p)
        if os.path.isdir(q) and not os.path.islink(q):
            shutil.rmtree(q)
            done.add(p)
        elif os.path.lexists(q):
            os.unlink(q)
    for p in write:                              # sorted: a directory before what is in it
        if new[p][0] == "d":
            os.makedirs(os.path.join(dst, p), exist_ok=True)

    def one(p):
        s_, q = os.path.join(src, p), os.path.join(dst, p)
        st = os.lstat(s_)
        o = old.get(p)
        qs = os.lstat(q) if o and o[0] == "f" and p not in gone else None
        if qs and qs.st_size == st.st_size and (
                qs.st_nlink == 1 or shared and (qs.st_uid, qs.st_gid, stat.S_IMODE(qs.st_mode))
                == (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode))):
            h = _hash_file(s_, moved)
            if h == (known.get(p) or _hash_file(q)):
                # the same bytes under another time (each release stamps every file anew): only
                # the time, owner and mode are the source's - nothing is written
                record[p] = h
                same.append(p)
                if qs.st_nlink == 1:             # else PAD-2148 compact layout: shared with another
                    _dress(s_, q, st)            # tree, whose time it keeps
                return
        elif moved:
            moved(st.st_size)
        if qs:
            os.unlink(q)                         # never written through: a new inode
        record[p] = _copy_file(s_, q)
        written.append(st.st_size)
    files = [p for p in write if new[p][0] == "f"]
    files.sort(key=lambda p: _first_block(os.path.join(src, p)))
    _each(one, files)
    # a file left alone and not on record: the source's own bytes are what it should be
    alone = [p for p, v in new.items() if v[0] == "f" and p not in record]
    record.update(zip(alone, _each(lambda p: _hash_file(os.path.join(src, p)), alone)))
    for p in write:
        if new[p][0] == "o":
            _run(["cp", "-a", os.path.join(src, p), os.path.join(dst, p)])
    for p in sorted((p for p in write if new[p][0] == "l"), key=lambda p: p == "game"):
        _copy_link(os.path.join(src, p), os.path.join(dst, p))
    for p in [p for p in record if p not in new]:
        del record[p]
    record.update((p, "-> " + v[3]) for p, v in new.items() if v[0] == "l")
    # every directory's owner, mode and time last (a write into one moves its time)
    for p in sorted((p for p, v in new.items() if v[0] == "d"), reverse=True) + [""]:
        _dress(os.path.join(src, p), os.path.join(dst, p), os.lstat(os.path.join(src, p)))
    return sum(written), len(same)


# ============================================================================== PAD-2148: inspect
def _card_menu(r, path):
    """``(conf text, parsed conf, build.json, media.json)`` of the multi-boot card on reader *r*."""
    raw = _read(r, PAD + "/images.conf")
    if raw is None:
        raise Refused("%s carries no boot menu (no /games/pad/images.conf): it is not a Spike 3 "
                      "multi-boot card" % os.path.basename(path))
    text = raw.decode("utf-8", "replace")
    docs = []
    for name in ("build.json", mkc.MEDIA_MANIFEST):
        b = _read(r, PAD + "/" + name)
        try:
            docs.append(json.loads(b.decode("utf-8")) if b else None)
        except ValueError:
            docs.append(None)
    return text, parse_conf(text), docs[0] or {}, docs[1]


def _src_state(b):
    """``(source, exists, stamp now or None, changed: True / False / None)`` of build.json row *b*."""
    src = b.get("source")
    if not src or not os.path.isfile(src):
        return src, False, None, None
    st = _ts().source_stamp(src)
    rec = b.get("stamp")
    return src, True, st, (None if not rec else not _ts().stamps_equal(rec, st))


def inspect_card(a):
    card = Card(a.card, a.keyfile)
    with card_reader(card.path, a.keyfile) as r:
        text, conf, build, media_man = _card_menu(r, card.path)
        media_files = [n for n in _listdir(r, PAD + "/media")]
        if a.media_out:
            os.makedirs(a.media_out, exist_ok=True)
            for n in media_files:
                b = _read(r, PAD + "/media/" + n)
                if b is not None:
                    with open(os.path.join(a.media_out, n), "wb") as f:
                        f.write(b)
            if media_man is not None:
                with open(os.path.join(a.media_out, mkc.MEDIA_MANIFEST), "w", encoding="utf-8") as f:
                    json.dump(media_man, f, indent=1)
        cut_short = build.get("updating") or _ino(r, PAD + "/" + MOVES) is not None
        modes = {}
        for prog, _t, _s in conf["images"]:
            with contextlib.suppress(Exception):
                modes[prog] = tree_modes(r, PAD + "/" + prog)
    recs = {b.get("dir"): b for b in build.get("images") or [] if isinstance(b, dict)}
    groups, own = conf_hiscores(text), conf_scores(text)
    warnings, images, trees = [], [], []
    if cut_short:
        warnings.append("an update of this card was cut short: run Update again and it carries on")
    for i, ((prog, t, s), (art, anim, music, confirm)) in enumerate(zip(conf["images"], conf["media"])):
        b = recs.get(prog, {})
        m = {}
        if isinstance(media_man, dict) and isinstance(media_man.get("images"), list) \
                and i < len(media_man["images"]) and isinstance(media_man["images"][i], dict):
            m = media_man["images"][i]
        src, exists, st, changed = _src_state(b)
        if src and not exists:
            warnings.append("image %d: its source %s is not on this machine" % (i, src))

        def msrc(k):
            return m.get(k) if m.get(k) not in (None, "none") else None
        images.append(collections.OrderedDict([
            ("index", i), ("device", prog), ("title_dir", prog), ("title", t), ("subtitle", s),
            ("art", art or None), ("anim", anim or None), ("music", music or None), ("confirm", confirm or None),
            ("art_source", msrc("art_source")), ("anim_source", msrc("anim_source")),
            ("music_source", msrc("music_source")), ("confirm_source", msrc("confirm_source")),
            ("source", src), ("source_exists", exists), ("card", b.get("card")),
            ("name", b.get("title")), ("version", b.get("version")), ("game_version", b.get("version")),
            ("own_scores", own.get(i, "")), ("hiscores", groups.get(i, "")), ("modes", modes.get(prog)),
            ("size", b.get("tree_bytes") or b.get("bytes"))]))
        trees.append(collections.OrderedDict([
            ("index", i), ("device", prog), ("files", b.get("files")), ("tree_bytes", b.get("tree_bytes")),
            ("source_stamp", b.get("stamp")), ("source_changed", changed)]))
    rep = collections.OrderedDict([
        ("card", card.path), ("size", card.size), ("title", card.title),
        ("tool", build.get("tool")), ("tool_version", build.get("version")), ("written", build.get("built")),
        ("layout", build.get("layout") or "copy"), ("images", images), ("groups", []),
        ("default_card", None), ("timeout", conf["timeout"]), ("back_hold", conf.get("back_hold")),
        ("default", conf["default"]), ("heading", conf.get("heading")),
        ("text_size", conf.get("text_size")), ("counter", conf.get("counter")),
        ("countdown_word", conf.get("countdown_word")), ("footer", conf.get("footer")),
        ("volume", conf["volume"]), ("backdrop", conf.get("backdrop")), ("soundtrack", conf.get("soundtrack")),
        ("sound_move", conf["sound_move"]), ("sound_confirm", conf["sound_confirm"]),
        ("theme", conf.get("theme")), ("colors", conf.get("colors") or {}),
        # no colour correction on this card (the Spike 3 menu has no settings tile)
        ("settings", "off"), ("edition", conf_edition(text)),
        ("test_entry", bool(conf["test_entry"])),
        ("media_files", media_files), ("media", media_man),
        ("trees", collections.OrderedDict([
            ("recorded", bool(recs)), ("written", build.get("updated") or build.get("built")),
            ("free_bytes", card.fs_bytes - card.used), ("layout", build.get("layout") or "copy"),
            ("synced", []), ("dirty", []), ("images", trees)])),
        ("warnings", warnings)])
    if a.media_out:
        rep["media_out"] = os.path.abspath(a.media_out)
    return rep


def print_inspect(rep):
    print("== %s (%s, %s)" % (rep["card"], _gb(rep["size"]), rep["title"]))
    print("written by %s %s at %s; layout %s; %s free in its games partition"
          % (rep["tool"] or "?", rep["tool_version"] or "?", rep["trees"]["written"] or "?", rep["layout"],
             _gb(rep["trees"]["free_bytes"])))
    for im, tr in zip(rep["images"], rep["trees"]["images"]):
        print("image %d %s '%s' '%s' version=%s source=%s%s%s"
              % (im["index"], im["device"], im["title"], im["subtitle"], im["version"], im["source"],
                 {True: " (changed since)", False: "", None: ""}[tr["source_changed"]],
                 " own-store=%s" % im["own_scores"] if im["own_scores"] else ""))
    print("timeout=%s default=%s volume=%s back_hold=%s"
          % (rep["timeout"], rep["default"], rep["volume"], rep["back_hold"]))
    if rep["test_entry"]:
        print("test entry: on")
    for w in rep["warnings"]:
        print("warning: " + w)


# ============================================================================== PAD-2148: update in place
#: what an update leaves as an old tree's name while it is put in its new place
UPD_PREFIX = ".pad_update_"
#: PAD-2408: the names an update is changing, on the card from before the first change to after the last
MOVES = "update.json"


def _img_no(d):
    return int(d[3:]) if re.match(r"img\d+$", d) else 1 << 30


def card_state(names, journal, build, hashes):
    """What the card's trees are once an update that was cut short is settled: ``{"at": {dir: the name
    it has now}, "build", "trees", "system", "settle"}``. *names* is what lies in /games/pad; nothing
    is written, so a dry run plans from it too. *settle*: there is something for :func:`settle` to do."""
    at = {n: n for n in names if re.match(r"img\d+$", n)}
    left = [n for n in names if n.startswith(UPD_PREFIX)]
    build = build or {}
    if journal.get("moves") is not None and journal.get("build"):
        now = {}
        for old, new in journal["moves"]:
            if journal.get("phase") == 1:
                at.pop(old, None)
            if new and (UPD_PREFIX + old in names or (journal.get("phase") == 1 and old in names)):
                now[new] = UPD_PREFIX + old if UPD_PREFIX + old in names else old
        at.update(now)
        h = journal.get("hashes") or {}
        return {"at": at, "build": journal["build"], "trees": h.get("trees") or {},
                "system": h.get("system") or {}, "settle": True}
    trees, system = good_hashes(hashes, build)
    if left:
        # cut short by a PAD from before the journal: nothing says which tree is which any more, so
        # every one is compared with its image's file
        for n in left:
            d = n[len(UPD_PREFIX):]
            if re.match(r"img\d+$", d):
                at.setdefault(d, n)
        build = dict(build, images=[dict(b, stamp=None) for b in build.get("images") or []
                                    if isinstance(b, dict)])
        trees = {}
    return {"at": at, "build": build, "trees": trees, "system": system, "settle": bool(left)}


def _put_json(p, doc):
    with open(p + ".new", "w", encoding="utf-8") as f:
        json.dump(doc, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(p + ".new", p)


def _sync(mnt):
    _run(["sync", "-f", mnt])


def move_trees(pad, journal):
    """The renames of *journal* carried out: every tree that changes its name put aside first, then in
    its new place (one that leaves the card deleted), then the record written. Each step can be cut
    short and done again: the journal is on the card until the last is on the disk."""
    p = os.path.join(pad, MOVES)

    def at(n):
        return os.path.join(pad, n)
    _put_json(p, journal)
    _sync(pad)
    _step("journal")
    if journal["phase"] == 1:
        for old, _new in journal["moves"]:
            if os.path.lexists(at(old)):
                os.rename(at(old), at(UPD_PREFIX + old))
                _step("aside " + old)
        _sync(pad)
        journal["phase"] = 2
        _put_json(p, journal)
        _sync(pad)
        _step("phase 2")
    for old, new in journal["moves"]:
        if os.path.lexists(at(UPD_PREFIX + old)):
            if new:
                os.rename(at(UPD_PREFIX + old), at(new))
            else:
                shutil.rmtree(at(UPD_PREFIX + old))
            _step("placed " + old)
    h = journal["hashes"]
    write_hashes(os.path.dirname(pad), journal["build"]["build_id"], h["trees"], h["system"])
    _write_build(os.path.dirname(pad), journal["build"])
    _sync(pad)
    _step("record")
    os.unlink(p)
    _sync(pad)
    _step("moved")


def settle(pad):
    """The card an update was cut short on, its trees named as :func:`card_state` says."""
    journal = _load_json(os.path.join(pad, MOVES))
    if journal.get("moves") is not None and journal.get("build"):
        move_trees(pad, journal)
        return
    build = _load_json(os.path.join(pad, "build.json"))
    left = [n for n in os.listdir(pad) if n.startswith(UPD_PREFIX)]
    if left:
        build["images"] = [dict(b, stamp=None) for b in build.get("images") or [] if isinstance(b, dict)]
        build["build_id"] = uuid.uuid4().hex     # the record of the old trees is not believed again
        _write_build(os.path.dirname(pad), build)
        _sync(pad)
        for n in left:
            d = n[len(UPD_PREFIX):]
            if re.match(r"img\d+$", d) and not os.path.lexists(os.path.join(pad, d)):
                os.rename(os.path.join(pad, n), os.path.join(pad, d))
            else:
                shutil.rmtree(os.path.join(pad, n))
        _sync(pad)


def needs_replay(path, keyfile):
    """The games filesystem of card *path* was not unmounted: its journal holds what is not in place yet."""
    vol = _card_mod().open_games(path, key_source=_key_source(keyfile, path))
    try:
        vol.seek(1024)
        return bool(struct.unpack_from("<I", vol.read(1024), 0x60)[0] & 4)
    finally:
        vol.close()


def other_system(card, c):
    """Card *card* carries another release's system than image 0's file *c*. Refused when the two are
    not laid out alike: the partition table of a card is never rewritten."""
    if system_id(card.path) == system_id(c.path):
        return False
    was, now = _table(card.path), _table(c.path)
    if [x for x in was if x[0] in (1, 2)] != [x for x in now if x[0] in (1, 2)] \
            or [x[:2] for x in was] != [x[:2] for x in now]:
        raise Refused("%s lays its partitions out differently from this card: build a fresh card" % c.iid)
    return True


def plan_update(a, card, r, cards, old_dirs, recs, at=None):
    """What `update` would do: ``{"acts": [...], "removed": [...], "rows": u}``, read off the card
    (reader *r*) and the sources without root; *at* gives a tree the name it has on the card now. An act is a dict: index, dir, action (keep, rename,
    sync, replace, new), base (the old dir it starts from), how, files, bytes."""
    ts = _ts()
    stamps = [ts.source_stamp(c.path) for c in cards]
    taken, acts = set(), [None] * len(cards)
    # an image whose file is the one recorded: kept as it is, renamed if it moved
    for i, c in enumerate(cards):
        for d in old_dirs:
            b = recs.get(d) or {}
            if d in taken or not b.get("source") or not b.get("stamp"):
                continue
            if os.path.normcase(b["source"]) == os.path.normcase(c.path) and ts.stamps_equal(b["stamp"], stamps[i]):
                taken.add(d)
                acts[i] = {"index": i, "dir": "img%d" % i, "base": d, "how": "unchanged", "files": 0, "bytes": 0,
                           "action": "keep" if d == "img%d" % i else "rename"}
                break
    # any other: synced against the tree in its slot (or one of its title's), else copied whole
    for i, c in enumerate(cards):
        if acts[i] is not None:
            continue
        mine = "img%d" % i
        base = mine if mine in old_dirs and mine not in taken else next(
            (d for d in old_dirs if d not in taken and (recs.get(d) or {}).get("title") == c.title), None)
        act = {"index": i, "dir": mine, "base": base, "how": "read", "files": 0, "bytes": 0}
        with card_reader(c.path, a.keyfile) as rs:
            new = reader_manifest(rs)
        if base is None:
            act.update(action="new", files=sum(1 for v in new.values() if v[0] != "d"),
                       bytes=sum(v[1] for v in new.values() if v[0] == "f"))
        else:
            taken.add(base)
            old = reader_manifest(r, PAD + "/" + (at or {}).get(base, base))
            rem, wr, n = tree_diff(old, new)
            b = recs.get(base) or {}
            same_file = bool(b.get("source")) and os.path.normcase(b["source"]) == os.path.normcase(c.path)
            if rem or wr:
                action = "sync" if same_file else "replace"
            else:
                action = "keep" if base == mine else "rename"
            act.update(action=action, files=len(rem) + len(wr), bytes=n)
        acts[i] = act
    removed = [d for d in old_dirs if d not in taken]
    removed_bytes = sum(int((recs.get(d) or {}).get("tree_bytes") or (recs.get(d) or {}).get("bytes") or 0)
                        for d in removed)
    if getattr(a, "layout", None) == "store":
        # a compact card's tree frees only what it does not share
        removed_bytes = sum(_own_bytes(r, PAD + "/" + (at or {}).get(d, d)) for d in removed)
    size = sum(x["bytes"] for x in acts)
    free = card.fs_bytes - card.used
    room = free + removed_bytes
    # the margin keeps the partition from being filled to its last block (ext4's reserve and
    # the trees' metadata); nothing written needs none
    fits = size == 0 or size * 1.02 + (128 << 20) <= room
    return {"acts": acts, "removed": removed, "size": size, "free": free, "room": room, "fits": fits}


def print_update_rows(card, u, old_dirs, layout="copy"):
    print("update-card %s layout %s" % (card.path, layout))
    for x in u["acts"]:
        print("update-source %d img%d %s %s" % (x["index"], x["index"], x["how"],
                                                os.path.basename(x.get("path") or "-")))
    for x in u["acts"]:
        print("update-files %d img%d %d %d %s %s" % (x["index"], x["index"], x["files"], x["bytes"],
                                                     x["action"], x["base"] or "-"))
    for d in u["removed"]:
        print("update-files %d %s 0 0 remove -" % (old_dirs.index(d), d))
    print("update-inject yes")
    print("update-size %d" % u["size"])
    print("update-peak %d" % u["size"])
    print("update-free %d" % (u["room"] - u["size"]))
    print("update-grow none")
    print("update-fits %s" % ("YES" if u["fits"] else "NO"))
    print("update-system %s" % ("yes" if u.get("system") else "no"))
    if u.get("carries_on"):
        print("update-note the last update of this card was cut short: this one carries on from it")


def _read_state(r, path):
    """``(images.conf's text, card_state)`` of the card on reader *r*."""
    text, _conf, build, _mm = _card_menu(r, path)
    try:
        journal = json.loads(_read(r, PAD + "/" + MOVES) or b"{}")
    except ValueError:
        journal = {}
    return text, card_state(_listdir(r, PAD), journal, build, _read(r, PAD + "/" + HASHES))


def update_card(a):
    """What changed, into the card in place. The card says what is done as it goes (build.json's
    `updating` and each row's stamp), so one cut short is finished by running the update again."""
    if not a.dry_run:
        _need_root()
        release_leftovers(a.card)
        if needs_replay(a.card, a.keyfile):
            say("the card was not put away cleanly: letting its games partition repair itself")
            drop_check(os.path.abspath(a.card))
            tmp = tempfile.mkdtemp(prefix="pad_s3replay_", dir="/var/tmp")
            try:
                with games_mounted(Card(a.card, a.keyfile), a.card, True, os.path.join(tmp, "card")):
                    pass
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    card = Card(a.card, a.keyfile)
    paths = [a.primary] + list(a.extra or [])
    missing = [(i, p) for i, p in enumerate(paths) if not os.path.isfile(p)]
    if missing:
        for i, p in missing:
            print("update-source %d img%d missing %s" % (i, i, os.path.basename(p)))
        raise Refused("image%s %s: the file is not on this machine (%s)" % (
            "s" if len(missing) > 1 else "", ", ".join(str(i) for i, _p in missing),
            ", ".join(p for _i, p in missing)))
    cards = _inputs(a)
    for c in cards:
        if os.path.normcase(c.path) == os.path.normcase(card.path):
            raise Refused("the card is one of its own images")
    with card_reader(card.path, a.keyfile) as r:
        old_text, now = _read_state(r, card.path)
        build = now["build"]
        old_dirs = sorted(now["at"], key=_img_no)
        recs = {b.get("dir"): b for b in build.get("images") or [] if isinstance(b, dict)}
        a.layout = build.get("layout") or "copy"
        u = plan_update(a, card, r, cards, old_dirs, recs, now["at"])
        had_tests = _own_bytes(r, PAD + "/" + TEST_ENTRY_SUBDIR)
    # one cut short after the system was carried but before that was on record: carried once more
    u["system"] = other_system(card, cards[0]) or bool(build.get("updating") and not now["system"])
    u["carries_on"] = now["settle"] or bool(build.get("updating"))
    for x, c in zip(u["acts"], cards):
        x["path"] = c.path
    print_update_rows(card, u, old_dirs, a.layout)
    report_modes(card_modes(cards, a.keyfile))
    if a.expect_bytes is not None and int(a.expect_bytes) != u["size"]:
        raise Refused("a source changed since the size was shown: the update now writes %s, not %s - "
                      "check the size again" % (_gb(u["size"]), _gb(int(a.expect_bytes))))
    if a.dry_run:
        return 0
    if not u["fits"]:
        raise Refused("the update writes %s and the card's games partition has %s free"
                      % (_gb(u["size"]), _gb(u["room"])))
    check_selector_dir(a.selector_dir)
    entry = mkc.test_entry_wanted(a, parse_conf(old_text))
    media = plan_menu_media(a.media_dir, len(cards), entry)
    if media and entry:
        check_test_files_room(media["test_bytes"], u["room"] - u["size"] + had_tests)
    a.default = a.default or 0
    conf = with_cabinet(conf_from_args(a, cards, media, old_text),
                        cabinet_keys(card_program(cards[0], a.keyfile)[1]))
    edition = conf_edition(old_text)
    if getattr(a, "editions", False):
        edition = edition_contract(card_programs(cards, a.keyfile))
        _say_edition(edition)
    elif getattr(a, "no_editions", False):
        edition = None
    conf = with_edition(conf, edition)
    t0 = time.time()
    big = u["size"] > (256 << 20) or u["system"]
    on_windows = _on_windows(card.path)
    # THE LOOP DEVICE STAYS ON THE LINUX SIDE for anything big (build's rule): a card on a
    # Windows drive that takes more than the menu is updated in a Linux copy, copied back. The
    # card on the drive is whole, old or new, at every moment.
    work = card.path
    ks = _key_source(a.keyfile, card.path)
    pieces = used_pieces(card.path, ks) if on_windows and big else []
    areas = system_pieces(cards[0].path, used_pieces(cards[0].path, _key_source(a.keyfile, cards[0].path))) \
        if u["system"] else {}
    staged = {}
    if pieces:
        need = _bytes_of(pieces) + u["size"]
        wd = _work_dir(a.workdir, need + (1 << 30))
        staged = staging([cards[x["index"]] for x in u["acts"] if x["base"] is None], a.keyfile, wd, need)
    else:
        drop_check(card.path)                    # written where it is
    PROGRESS.start(u["size"] + sum(map(_bytes_of, staged.values())) + 2 * sum(map(_bytes_of, areas.values()))
                   + (2 * _bytes_of(pieces) + u["size"] + sum(c.used for c in cards) if pieces else 0), "updating")
    if pieces:
        work = os.path.join(wd, os.path.basename(card.path) + ".update")
        say("the card is on a Windows drive: updating a copy in %s" % wd)
        release_leftovers(work)
        _copy_image_file(card.path, work, pieces, "copying the card")
    tmp = tempfile.mkdtemp(prefix="pad_s3update_", dir="/var/tmp")
    try:
        with Fetch([(x["index"], cards[x["index"]]) for x in u["acts"] if x["base"] is None], staged, work,
                   u["size"]) as fetch, games_mounted(card, work, True, os.path.join(tmp, "card")) as m:
            pad = os.path.join(m, PAD)
            if now["settle"]:
                say("finishing what the last update had begun")
                settle(pad)
            _step("settled")
            rows, trees, todo = [], {}, []
            for x, c in zip(u["acts"], cards):
                rec = source_record(c, x["index"])
                rec["_stamp"] = rec["stamp"]
                was = now["trees"].get(x["base"]) if x["base"] else None
                if x["action"] in ("keep", "rename") and (x["how"] == "unchanged" or was):
                    b = recs.get(x["base"]) or {}
                    rec["tree_bytes"], rec["files"] = b.get("tree_bytes"), b.get("files")
                    if was:
                        trees[x["dir"]] = was
                else:
                    rec["stamp"] = None          # not this image yet
                    todo.append(x)
                rows.append(rec)
            stamps = [rec.pop("_stamp") for rec in rows]
            doc = dict(build)
            doc.update({"tool": TOOL, "version": VERSION, "layout": a.layout, "images": rows, "updating": True,
                        "updated": datetime.datetime.now().isoformat(timespec="seconds"),
                        "build_id": uuid.uuid4().hex})
            system = {} if u["system"] else now["system"]
            for d in u["removed"]:
                say("%s: removed (its image is no longer on the card)" % d)
            for x, c in zip(u["acts"], cards):
                if x not in todo:
                    say("image %d: %s kept%s" % (x["index"], c.iid,
                                                 "" if x["base"] == x["dir"] else " (was %s)" % x["base"]))
            move_trees(pad, {"phase": 1, "build": doc, "hashes": {"trees": trees, "system": system}, "moves":
                             [[d, None] for d in u["removed"]] + [[x["base"], x["dir"]] for x in u["acts"]
                                                                  if x["base"] and x["base"] != x["dir"]]})
            for name, (mode, _req) in SELECTOR_FILES.items():
                src = _selector_src(a.selector_dir, name)
                if src is None:
                    continue
                shutil.copyfile(src, os.path.join(pad, name + ".new"))
                os.chmod(os.path.join(pad, name + ".new"), mode)
                os.replace(os.path.join(pad, name + ".new"), os.path.join(pad, name))
            conf_p = os.path.join(pad, "images.conf")
            with open(conf_p + ".new", "w", encoding="utf-8", newline="\n") as f:
                f.write(conf)
            os.replace(conf_p + ".new", conf_p)
            if media:
                _put_media(pad, media, a.media_dir)
            _put_test_entry(pad, media, entry)
            _link_top(m)
            _step("menu")
            store = FileStore() if a.layout == "store" else None
            for x in u["acts"] if store else []:
                if x not in todo:
                    store.know(os.path.join(pad, x["dir"]), trees.get(x["dir"], {}))
                    store.add(os.path.join(pad, x["dir"]))
            for x in todo:
                i, c, dst = x["index"], cards[x["index"]], os.path.join(pad, x["dir"])
                with source_mounted(c, i, fetch, os.path.join(tmp, "src%d" % i)) as ms:
                    want = dir_manifest(ms)
                    if x["base"] is None:
                        os.makedirs(dst, exist_ok=True)
                        PROGRESS.step("copying image %d's games" % i)
                        say("image %d: copying %s's games tree (%s)" % (i, c.iid, _gb(x["bytes"])))
                        record = copy_tree(ms, dst, _moved)
                    else:
                        PROGRESS.step("syncing image %d's games" % i)
                        record = dict(now["trees"].get(x["base"]) or {})
                        wrote, same = apply_diff(ms, dst, dir_manifest(dst), want, record, _moved,
                                                 shared=bool(store))
                        say("image %d: %s synced from %s: %d entries changed, %s written (%d files had "
                            "the same bytes)" % (i, c.iid, x["base"], x["files"], _gb(wrote), same))
                got = dir_manifest(dst)
                if store:
                    got, want = _untimed(got), _untimed(want)
                if got != want:
                    bad = sorted(set(want.items()) ^ set(got.items()))[:3]
                    raise Refused("image %d is not its source after the update: %r" % (i, bad))
                _step("copied %d" % i)
                if store:
                    store.know(dst, record)
                    _say_shared(i, store.share(dst))
                trees[x["dir"]] = record
                _record_tree(rows[i], dst)
                rows[i]["stamp"] = stamps[i]
                _sync(m)
                write_hashes(m, doc["build_id"], trees, system)
                _write_build(m, doc)
                _step("image %d" % i)
            for x, rec in zip(u["acts"], rows):
                if rec["files"] is None:
                    _record_tree(rec, os.path.join(pad, x["dir"]))
            if u["system"]:
                say("image 0 is another release: its boot and system partitions go onto the card too")
                PROGRESS.step("copying the system")
                system = carry_system(cards[0].path, work, areas)
                doc["system"] = system_record(cards[0])
                write_hashes(m, doc["build_id"], trees, system)
            _sync(m)
            del doc["updating"]
            _write_build(m, doc)
            _step("done")
        if work != card.path:
            say("copying the updated card back to %s" % card.path)
            with copied_out(work, card.path + ".part", used_pieces(work, ks)) as job:
                wrong = reads_back(card, work, tmp, trees, system)
                PROGRESS.step("copying the card back")
            copied = job.result()
            drop_check(card.path)
            os.replace(card.path + ".part", card.path)
            if not wrong:                        # else the check reads every file, and names what is wrong
                write_check(card.path, doc["build_id"], copied, {k: [x[:2] for x in v] for k, v in system.items()})
            os.unlink(work)
    except BaseException:
        if work != card.path:
            for p in (work, card.path + ".part"):
                with contextlib.suppress(OSError):
                    os.unlink(p)
            say("the card is as it was before this update")
        else:
            say("the update stopped part-way: run Update again and it carries on from what is on the card")
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    rec_p = card.path + ".pad-build.json"
    with open(rec_p, "w", encoding="utf-8") as f:
        json.dump({"build_id": doc["build_id"], "tool": TOOL, "multiboot": True, "updated": doc["updated"],
                   "images": [os.path.basename(c.path) for c in cards]}, f, indent=1)
    PROGRESS.finish()
    say("updated %s: %d images, %s written in %.0f s" % (card.path, len(cards), _gb(u["size"]), time.time() - t0))
    return 0


# ============================================================================== PAD-2148: recover the images
def _recovered_name(out_dir, b, i, title):
    name = (b or {}).get("card") or "%s-img%d.raw" % (title or "spike3", i)
    stem, dot, rest = name.partition(".")
    p = os.path.join(out_dir, name)
    n = 1
    while os.path.exists(p):
        # the stem before the first dot is the card's identity (its key's name): kept
        p = os.path.join(out_dir, "%s.recovered%d%s%s" % (stem, n, dot, rest))
        n += 1
    return p


def unshare_tree(root):
    """Every file under *root* that is a hard link (a compact card stores a file the trees
    share once) made a file of its own again, with the same bytes, mode, owner and times,
    so a recovered card is laid out like the stock card.  Returns how many were split."""
    n = 0
    for d, _dirs, files in os.walk(root):
        dst = os.lstat(d)
        split = 0
        for name in files:
            p = os.path.join(d, name)
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink < 2:
                continue
            split += 1
            tmp = p + ".pad-unshare"
            shutil.copy2(p, tmp)
            os.chown(tmp, st.st_uid, st.st_gid)
            os.chmod(tmp, stat.S_IMODE(st.st_mode))
            os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
            os.replace(tmp, p)
        if split:
            os.utime(d, ns=(dst.st_atime_ns, dst.st_mtime_ns))
            n += split
    return n


def extract_card(a):
    """Each image's games tree back out as a card of its own: the card copied, its games partition
    left holding that image's tree alone at the top, as on the card it came from. The boot and
    rootfs partitions are the multi-boot card's (image 0's): the card keeps no other."""
    _need_root()
    card = Card(a.card, a.keyfile)
    with card_reader(card.path, a.keyfile) as r:
        _text, conf, build, media_man = _card_menu(r, card.path)
        media_files = _listdir(r, PAD + "/media")
        if a.media_out:
            os.makedirs(a.media_out, exist_ok=True)
            for n in media_files:
                b = _read(r, PAD + "/media/" + n)
                if b is not None:
                    with open(os.path.join(a.media_out, n), "wb") as f:
                        f.write(b)
            if media_man is not None:
                with open(os.path.join(a.media_out, mkc.MEDIA_MANIFEST), "w", encoding="utf-8") as f:
                    json.dump(media_man, f, indent=1)
    dirs = [p for p, _t, _s in conf["images"]]
    recs = {b.get("dir"): b for b in build.get("images") or [] if isinstance(b, dict)}
    want = sorted(set(a.image)) if a.image else list(range(len(dirs)))
    for i in want:
        if not 0 <= i < len(dirs):
            raise Refused("the card has no image %d (it holds %d)" % (i, len(dirs)))
    out_dir = os.path.abspath(a.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    on_windows = _on_windows(out_dir)
    ks = _key_source(a.keyfile, card.path)
    pieces = used_pieces(card.path, ks)
    whole = _bytes_of(pieces) + (card.used if build.get("layout") == "store" else 0)
    PROGRESS.start(len(want) * _bytes_of(pieces) * (2 if on_windows else 1), "recovering")
    for i in want:
        d = dirs[i]
        out = _recovered_name(out_dir, recs.get(d), i, card.title)
        if on_windows:
            wd = _work_dir(a.workdir, whole + (1 << 30))
            part = os.path.join(wd, os.path.basename(out) + ".part")
        else:
            if shutil.disk_usage(out_dir).free < whole + (1 << 30):
                raise Refused("%s has too little room for a %s card" % (out_dir, _gb(whole)))
            part = out + ".part"
        say("image %d (%s): copying the card to %s" % (i, d, part))
        release_leftovers(part)
        _copy_image_file(card.path, part, pieces, "copying the card")
        tmp = tempfile.mkdtemp(prefix="pad_s3extract_", dir="/var/tmp")
        try:
            with games_mounted(card, part, True, os.path.join(tmp, "card")) as m:
                for name in os.listdir(m):
                    if name in (PAD, "lost+found"):
                        continue
                    p = os.path.join(m, name)
                    if os.path.isdir(p) and not os.path.islink(p):
                        shutil.rmtree(p)
                    else:
                        os.unlink(p)
                src = os.path.join(m, PAD, d)
                for name in os.listdir(src):
                    os.rename(os.path.join(src, name), os.path.join(m, name))
                shutil.rmtree(os.path.join(m, PAD))
                if not os.path.lexists(os.path.join(m, "game")):
                    raise Refused("image %d's tree has no game link" % i)
                unshared = unshare_tree(m)
                if unshared:
                    say("image %d: %d shared files given their own copy again" % (i, unshared))
                n, files = _tree_bytes(m)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(part)
            raise
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if on_windows:
            _copy_image_file(part, out + ".part", used_pieces(part, ks), "copying image %d's card" % i)
            os.unlink(part)
            part = out + ".part"
        os.replace(part, out)
        say("image %d: %d files, %s, in its own card's games partition" % (i, files, _gb(n)))
        print("[extract] image %d: %s" % (i, out), flush=True)
    if a.media_out:
        print("[extract] media: %s" % os.path.abspath(a.media_out), flush=True)
    PROGRESS.finish()
    return 0


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ============================================================================== media
def cmd_media(a):
    """The menu's pictures and sounds through selectmedia.py. A Spike 3 card's
    stills, clips and sounds are inside its encrypted games tree, so 'auto' is
    no picture, and for the move and confirm sounds the built-in click and chime."""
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
            say("art %d: 'auto' - a Spike 3 card's pictures are encrypted on it; no picture" % i)
            spec = "none"
        argv += ["--art", "%d=%s" % (i, spec)]
    for i, spec in enumerate(anims):
        if spec.startswith("auto"):
            say("anim %d: 'auto' - no attract clip the tools can take; none" % i)
            spec = "none"
        argv += ["--anim", "%d=%s" % (i, spec)]
    for m in a.music:
        argv += ["--music", m]
    if a.soundtrack:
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
    if getattr(a, "backdrop", None):
        argv += ["--backdrop", a.backdrop]
    for i in getattr(a, "fill", None) or []:
        argv += ["--fill", str(i)]
    if a.size:
        argv += ["--size", a.size]
    # PAD-2380: the TEST CARD entry's own files, fitted to the screen named
    if a.visual_only:
        argv += ["--visual-only"]
    for spec in a.test:
        argv += ["--test", spec]
    for spec in a.test_overlay:
        argv += ["--test-overlay", spec]
    if a.screen:
        argv += ["--screen", a.screen]
    if a.work:
        argv += ["--work", a.work]
    return selectmedia.main(argv)


# ============================================================================== main
def _add_conf_flags(s):
    s.add_argument("--selector-dir", help="a directory holding s3select, padselect.sh and font.ttf "
                   "(ensures3select.sh installs one)")
    s.add_argument("--media-dir", help="directory holding media.json (mks3multi.py media) and the files it names")
    s.add_argument("--titles", help="';'-separated titles, one per image (index order)")
    s.add_argument("--subtitles", help="';'-separated subtitles, one per image")
    s.add_argument("--timeout", type=int, help="images.conf timeout in seconds (default 15; 0 = wait for ever)")
    s.add_argument("--back-hold", dest="back_hold", type=int, default=None,
                   help="seconds BACK held in a game restarts into the menu (0 = off; card default 3)")
    s.add_argument("--menu-rows", dest="menu_rows", action="store_true", default=None,
                   help="PAD-2141: images.conf menu_rows=on - the games' BOOT MENU and BOOT MENU TIMER rows set the menu")
    s.add_argument("--no-menu-rows", dest="menu_rows", action="store_false",
                   help="no menu_rows= (the menu is always as built)")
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
    s.add_argument("--editions", action="store_true",
                   help="images.conf edition= (PAD-1325): every image is an edition of one game, in order, "
                        "and the game's own EDITION setting (put in its operator menu by each edition's "
                        "Write) picks the one that boots at the next power-up; no menu is shown")
    s.add_argument("--hiscores", metavar="NAMES",
                   help="';'-separated high-score group per image, in index order (images.conf hiscores=; "
                        "PAD-2088): images in one group share a high-score table, settings and audits stay "
                        "one set for the cabinet; '' for every image = one table for all (the default)")
    s.add_argument("--test-entry", dest="test_entry", action="store_true",
                   help="PAD-2380: a TEST CARD entry at the end of the menu: the test screens open from it, "
                        "with no test card to flash. Its files go to /games/pad/%s" % TEST_ENTRY_SUBDIR)
    s.add_argument("--no-test-entry", dest="no_test_entry", action="store_true",
                   help="take the TEST CARD entry and its files off (neither flag keeps what the card has)")
    s.add_argument("--no-editions", action="store_true",
                   help="take edition= off a card of editions: its menu comes back")
    s.add_argument("--own-scores", metavar="NAMES",
                   help="';'-separated own store name per image, in index order (images.conf scores=; "
                        "PAD-2148): an image with a name keeps its own settings, audits and high scores "
                        "in /data/nv.own/<name>; '' = it shares the title's store (the default)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mks3multi.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "build"):
        s = sub.add_parser(name)
        s.add_argument("--primary", required=True, help="image 0: a Spike 3 card image (.raw)")
        s.add_argument("--extra", action="append", default=[], metavar="RAW", help="another Spike 3 card image")
        s.add_argument("--keyfile", help="the padkeys.json holding your board's OTP key")
        s.add_argument("--cache-dir", help="(accepted for the tab; nothing is cached)")
        s.add_argument("--layout", choices=LAYOUTS + ("auto",), default="copy",
                       help="PAD-2148: store keeps a file that more than one tree has once (auto = copy)")
        if name == "plan":
            s.add_argument("--media-dir")
            s.add_argument("--test-entry", dest="test_entry", action="store_true")
        else:
            s.add_argument("--out", required=True, help="the card image to write (.raw)")
            _add_conf_flags(s)
            s.add_argument("--default-card", type=int)
            s.add_argument("--force", action="store_true")
            s.add_argument("--workdir", help="a Linux folder for the card while it is built when --out is on "
                           "a Windows drive (default: the first of /var/tmp/pad_s3multi, /mnt/wsl/cards/pad_s3multi with room)")
    s = sub.add_parser("testcard", help="PAD-1586: a Spike 3 TEST CARD - the menu's test screens, no game")
    s.add_argument("--primary", required=True, help="the Spike 3 card image it is made from")
    s.add_argument("--out", required=True)
    s.add_argument("--selector-dir", required=True)
    s.add_argument("--media-dir")
    s.add_argument("--color", help="gamma r g b|gain r g b|lift r g b|saturation[|name]")
    s.add_argument("--keyfile")
    s.add_argument("--force", action="store_true")
    s.add_argument("--workdir")
    s = sub.add_parser("inject")
    s.add_argument("--card", required=True)
    s.add_argument("--keyfile")
    s.add_argument("--default-card", type=int, help="(accepted for the tab; a Spike 3 card has no random cards)")
    s.add_argument("--primary")
    s.add_argument("--extra", action="append", default=[])
    s.add_argument("--cache-dir")
    _add_conf_flags(s)
    s = sub.add_parser("verify")
    s.add_argument("--card", required=True)
    s.add_argument("--primary")
    s.add_argument("--extra", action="append", default=[])
    s.add_argument("--keyfile")
    s.add_argument("--selector-dir")
    s.add_argument("--media-dir")
    s = sub.add_parser("conf")
    s.add_argument("--primary", required=True)
    s.add_argument("--extra", action="append", default=[])
    s.add_argument("--keyfile")
    _add_conf_flags(s)
    s = sub.add_parser("media")
    s.add_argument("--primary", required=True)
    s.add_argument("--extra", action="append", default=[])
    s.add_argument("--out", required=True)
    s.add_argument("--backdrop", default=None, metavar="PATH|none",
                   help="a picture behind the whole menu, cropped to cover the screen")
    s.add_argument("--soundtrack", default=None, metavar="PATH|none",
                   help="one song under the whole menu, for every card without music of its own")
    s.add_argument("--fill", action="append", type=int, default=[], metavar="N",
                   help="image N's picture covers its whole tile, the name drawn over it")
    s.add_argument("--art", action="append", default=[])
    s.add_argument("--anim", action="append", default=[])
    s.add_argument("--music", action="append", default=[])
    s.add_argument("--sound-move", default="auto", metavar="auto|synth|PATH|none")
    s.add_argument("--keep-sound", action="append", default=[], metavar="SLOT=WAV",
                   help="a sound read back from a loaded card, put on as it is")
    s.add_argument("--sound-confirm", action="append", default=[])
    s.add_argument("--cards", type=int, default=0)
    s.add_argument("--volume", type=int)
    s.add_argument("--size")
    s.add_argument("--visual-only", action="store_true")
    s.add_argument("--test", action="append", default=[], metavar="[KIND:]PATH[|LABEL]",
                   help="PAD-2380: a test item of the TEST CARD entry (selectmedia.py prepare --test)")
    s.add_argument("--test-overlay", action="append", default=[], metavar="K=PATH")
    s.add_argument("--screen", metavar="WxH", help="the screen the test pictures are fitted to")
    s.add_argument("--work")
    s = sub.add_parser("inspect", help="PAD-2148: what a Spike 3 multi-boot card carries (no root)")
    s.add_argument("--card", required=True)
    s.add_argument("--keyfile")
    s.add_argument("--json", action="store_true")
    s.add_argument("--media-out", help="copy the card's menu media (and media.json) here")
    s = sub.add_parser("update", help="PAD-2148: only what changed, into the card in place")
    s.add_argument("--card", required=True)
    s.add_argument("--primary", required=True)
    s.add_argument("--extra", action="append", default=[])
    s.add_argument("--keyfile")
    s.add_argument("--default-card", type=int, help="(accepted for the tab; a Spike 3 card has no random cards)")
    s.add_argument("--cache-dir", help="(accepted for the tab; nothing is cached)")
    s.add_argument("--dry-run", action="store_true", help="say what would be written; write nothing (no root)")
    s.add_argument("--expect-bytes", type=int, help="refuse when the update would write another number")
    s.add_argument("--workdir")
    _add_conf_flags(s)
    s = sub.add_parser("extract", help="PAD-2148: the card's images back out as cards of their own")
    s.add_argument("--card", required=True)
    s.add_argument("--out-dir", required=True)
    s.add_argument("--image", type=int, action="append", default=[])
    s.add_argument("--media-out")
    s.add_argument("--keyfile")
    s.add_argument("--workdir")
    a = ap.parse_args(argv)
    try:
        with interruptible():
            return _run_cmd(a)
    except Refused as e:
        print("[card] REFUSED: %s" % e, flush=True)
        return 2
    except KeyboardInterrupt:
        print("[card] stopped", flush=True)
        return 130


def _run_cmd(a):
    if a.cmd == "plan":
        plan = make_plan(a)
        print_plan(plan)
        report_modes(card_modes(plan["cards"], a.keyfile))
        return 0
    if a.cmd == "conf":
        cards = _inputs(a)
        text = with_cabinet(conf_from_args(a, cards, None), cabinet_keys(card_program(cards[0], a.keyfile)[1]))
        if a.editions:
            text = with_edition(text, edition_contract(card_programs(cards, a.keyfile)))
        sys.stdout.write(text)
        return 0
    if a.cmd == "inspect":
        rep = inspect_card(a)
        if a.json:
            print(json.dumps(rep, indent=1))
        else:
            print_inspect(rep)
        return 0
    return {"build": build_card, "testcard": testcard_card, "inject": inject_card, "verify": verify_card,
            "media": cmd_media, "update": update_card, "extract": extract_card}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
