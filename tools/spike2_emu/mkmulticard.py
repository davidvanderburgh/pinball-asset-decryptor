#!/usr/bin/env python3
"""mkmulticard.py - build a multi-image Stern Spike 2 SD card for the boot-time code selector (item 90).

One card, several complete game images.  p1 (FAT boot) and p2 (ext4 rootfs) are the
PRIMARY image's, p3 is the primary's games partition verbatim, p4 is the extended
partition grown to the end of the card, p5 (/data) and p6 (/dump) are the primary's,
and p7, p8, ... are each EXTRA image's games partition verbatim.  The selector
(/usr/local/codeselect/) and its one guarded hook line in /etc/init.d/game are
injected into p2 with `debugfs -w`; nothing else on the card is touched.

TWO LAYOUTS (--layout auto|parts|multi).  The card's own kernel (i.MX6, 3.14,
CONFIG_MMC_BLOCK_MINORS=8) gives mmcblk0 eight minors: the whole device and p1..p7, so p7 is
the last partition the machine can open.
  parts  ONE extra image, its games partition copied verbatim as p7 (today's layout; a second
         extra would land on p8, which the machine cannot open - refused unless
         --allow-unreachable, for emulator experiments).
  multi  ANY number of extras: p7 is ONE ext4 partition (label 'multi') holding img1/, img2/,
         ... imgK/, each the COMPLETE file tree of that extra's games partition (spk/, the
         title dir, the game/conagent/data symlinks), populated with `debugfs rdump` from the
         read-only source into a scratch tree and `mke2fs -d`, sized to the sum of the extras'
         used bytes + 10% + 256 MiB (rounded to a MiB); ownership put back with debugfs.  The
         selector's devices are '/dev/mmcblk0p7:img1', '/dev/mmcblk0p7:img2', ...; select.sh
         mounts p7 at /mnt/multi and binds the subdirectory over /games.  Never p8.
  auto   parts for one extra, multi for two or more.

THE VALIDATOR BYPASS (--bypass-validation, and the standalone `bypass --card`).  Every games
tree on the OUTPUT card (p3's title dir, p7's title dir, or each p7/imgN/<title>) gets Stern's
game self/asset validator neutered exactly as the app's Write does (plugins/stern/valpatch.py:
find the routine by signature, `bx lr` at its entry, refresh that tree's .sidx record of the
game file); 'validator: bypassed' / 'validator: none on this build' is printed per tree, the
partition's md5 sidecar is rewritten, and verify reports the bypass state per tree.  The patch
happens BEFORE the record is written and its sha256s go into trees.json beside the source's
(record_bypass_digests): those two files are the only ones on the card the tool itself changes
after the copy, and verify re-hashes them.

MEDIA (--media-dir DIR, item 90 v2).  DIR/media.json (written by selectmedia.py) names per image
an art PNG, an animated GIF, a music WAV and a confirm WAV of its own (any of them null) plus the
move/confirm sounds and the volume; only the referenced files are staged into
/usr/local/codeselect/media on p2 (flat, names ^[A-Za-z0-9._-]+$, PNG <= 1360x768, GIF <= 10 MB /
512x288 / 150 frames, WAV pcm_s16le 44100 Hz 1-2 ch, the whole set <= 96 MB), and images.conf gets
the image lines (image=<device>|<title>|<subtitle>|<art>|<anim>|<music>|<confirm>) and the
sound_move= / sound_confirm= / volume= / mixer_volume= / media= / heading= / text_size= / counter= /
countdown_word= / footer= keys.  The line is written only as
wide as it needs to be - 3 fields with no media at all, 6 when no image names a confirm of its own -
and every narrower form stays valid.  An image's own confirm is the sound that plays when THAT image
is chosen; an empty field falls back to the menu-wide sound_confirm=.

THE CARD LOG IS A DEVELOPMENT SWITCH.  `build`/`inject --debug-log` writes `log=/dump/log/codeselect.log`
(CARD_LOG) into images.conf and select.sh then passes the selector `--log` (a fresh file each boot, the
previous boot's kept as .1, 1 MiB at most).  Without the flag - the app never passes it - no log= line is
written, the menu writes nothing to /dump boot after boot, and an inject turns an old debug card's log
off; `inspect` prints `log=off` or the path.

THE TWO JSON SIDECARS (item 90, "load a finished card back into the editor").  Beside
images.conf - never inside media/, never in the media budget, never opened by the selector
(it reads images.conf and the files that names) - `build` and `inject` also stage
  build.json  {"tool", "version", "written", "layout",
               "images": [{"device", "source", "title", "subtitle", "art", "anim", "music",
                           "confirm"}],
               "timeout", "default", "volume", "mixer_volume", "sound_move", "sound_confirm",
               "heading", "text_size", "theme", "colors"}
              'source' is the .raw each image came from - the one thing images.conf cannot
              hold and a rebuild needs.  An `inject` given no --primary/--extra reads the
              card's build.json first and carries the old sources through: an inject must
              never lose provenance.
  media.json  the manifest selectmedia.py wrote for the staged set, VERBATIM (absent when the
              card carries no media); an `inject` without --media-dir carries the card's own
              through byte for byte.
`inspect` reads both back; a card written by an older version (no sidecars) degrades to nulls
and a warning rather than an error.

GAME CODE VERSIONS (item 90, the same-version gate).  plan / build / verify / inspect all print
a VERSION table - one line per image: index, device, title directory, game code version, where
that answer came from and the node board firmware set.  `build` REFUSES a card whose images are
not the same game code unless --allow-version-mismatch is given; the refusal itself is the loud
warning, and it says what the difference costs (VERSION_COST below).  The version is read off
each image, never guessed from a file name, from up to three places that are cross-checked:
  sidx  /spk/index/<pkg>-<M_mm_p>.sidx - Stern's own package name ('turtles_pro-1_59_0.sidx'),
        all three components, and what the code updater speaks.  The AUTHORITY.  (A bare
        '<pkg>.sidx' symlink sits beside it on some cards; it names no version and is skipped.)
  ELF   the game's per-build identity record: a run of pointers to the game code, the model
        name(s), the RELEASE DATE and (on most builds) the title directory, followed by the
        version as a uint16 - high byte major, low byte minor.  MAJOR.MINOR only: turtles_le
        1.58.1 and turtles_pro 1.58.0 both hold 0x013a.  The CROSS-CHECK: located on 46 of the
        46 cards in David's library, agreeing with the .sidx name on 45 (dungeons_and_dragons_le
        1.00.0's record says 0.01, as king_kong_le 1.00.0's does - Stern's placeholder on a first
        release, reported, and the package name used: an ELF only wins when it is NEWER).
  hex   the title directory's node board firmware ('*-1_33_0.hex' on TMNT 1.59, '*-1_19_0.hex'
        on 1.58).  A DIFFERENT number from the game code version, so it is reported on its own
        line and never used as one - but it is the one difference that needs a service call:
        the machine records the running build's node firmware version at every boot, so images
        with different sets can reflash the node boards on every swap.
  NVM   /data's nv/<title>/NVM would carry the machine's own record - but /data is empty on
        every one of the 49 cards checked (it is written on the machine, not by the factory),
        so nothing here depends on it.

Run under WSL/Linux (needs debugfs, e2fsck, mke2fs from e2fsprogs; sfdisk and fdisk - Ubuntu's
`fdisk` package - are verify's optional cross-checks, said when absent, and the selftest's
requirement); the pure-python parts (layout, MBR/EBR bytes, hook, images.conf, media checks,
the version record decoder) are tested on Windows.

  mkmulticard.py plan        --primary P --extra E [--extra E2 ...] [--layout L] [--allow-unreachable]
        print the layout, byte totals and whether it fits Stern's 16G / 32G sizes; writes nothing
  mkmulticard.py check-stock IMG
        regenerate IMG's own MBR entries + EBR chain with this writer and byte-compare them
  mkmulticard.py build       --primary P --extra E [...] --out OUT --selector-dir DIR
                             [--group "TITLE|SUBTITLE" --member M --member M2 ...]
                             [--members-list FILE]
                             [--layout auto|parts|multi|store] [--media-dir DIR] [--bypass-validation]
                             [--allow-version-mismatch]
                             [--titles "T0;T1;..."] [--subtitles "S0;S1;..."] [--timeout N]
                             [--default N] [--volume V] [--machine-volume] [--mixer-volume M] [--conf FILE]
                             [--theme NAME] [--color ROLE=RRGGBB ...]
                             [--no-inject] [--dd] [--force] [--workdir DIR] [--allow-unreachable]
        A --group shows its --member images as ONE card, which boots a different member on
        every power-up and never the one it booted last (item 106); the flags are ordered
        against --extra, and a group forces --layout store because its members would each
        otherwise cost a full copy.
        write the sparse OUT (partition ranges copied, MBR entries + EBR chain regenerated; for
        the multi layout the p7 image is built first), then inject DIR/{codeselect,select.sh
        [,font.ttf]} + the media + a generated images.conf + the hooked /etc/init.d/game into
        p2, record md5 sidecars (OUT.p2.md5, and OUT.pN.md5 for every partition the bypass or
        the multi build wrote), and apply the bypass when asked
  mkmulticard.py inject      --card OUT --selector-dir DIR [--media-dir DIR] [--conf FILE]
                             [--primary P] [--extra E ...] [...]
        redo only the p2 injection on an existing multi card (idempotent: re-extract, rm+write,
        verify); without --media-dir the card's media directory, its media.json and the conf's
        media fields are carried through; --primary/--extra are RECORDED in build.json and
        nothing is read from them (without them the card's own provenance is carried through);
        the p2 sidecar is rewritten
  mkmulticard.py inspect     --card X [--json] [--media-out DIR]
        read a finished card back with no mounts and no writes: the table, the menu (images.conf),
        the provenance (build.json), the media (media.json + the files on p2) and every games
        tree's validator state.  A human table by default; --json prints ONE object on stdout
        (the GUI's 'Load card' fills its fields from it) and --media-out DIR extracts the card's
        media directory + media.json into DIR (the flat layout --media-dir reads back), so the
        menu can be previewed and re-injected without a rebuild.  Exit 0 with the report, 2 when
        the file is not a Spike 2 card or carries no selector
  mkmulticard.py bypass      --card OUT
        apply the validator bypass to every games tree on an existing card (this is what fixes
        a card that shows GAME VALIDATION ERROR without a rebuild); sidecars rewritten
  mkmulticard.py verify      --card OUT --primary P --extra E [...] [--selector-dir DIR] [--media-dir DIR]
        table parse-back (own parser + sfdisk -d), md5 of every copied range vs its source (or
        vs its OUT.pN.md5 sidecar when the tool wrote into it - p2 always, and reported as
        'patched' with the /etc/init.d/game diff, the selector file list and the media list),
        e2fsck -fn of every ext4 partition, root listing + validator state of every games tree,
        PASS/FAIL
  mkmulticard.py selftest DIR
        synthetic 10 MiB cards -> 3-image parts card with injection + media -> every check above;
        a 3-image multi card with synthetic games trees (symlinks, ownership, debugfs ls of
        p7/img1) and the bypass on it; in DIR

Every OUTPUT path is explicit.  The tool refuses to overwrite an existing output without
--force, refuses any output under /mnt/d/Pinball/images (David's card library - after
resolving symlinks and junctions, since the repo's own images/ is a link into it) and refuses
an output equal to one of its inputs - a flag whose value turned out to be an output has
destroyed a card image in this project before.

LAYOUT WRITTEN (512-byte sectors; every number was read off the stock cards, see
tools/spike2_emu/codeselect/DESIGN.md):
  sectors 0..8191   copied verbatim from the primary (MBR bootstrap + disk id; u-boot.imx at
                    sectors 2..655), then the four MBR entries are rewritten with the same
                    CHS convention (H=4, S=32, capped at cylinder 1023 = 03 e0 ff)
  p1 p2 p3          verbatim from the primary at the primary's LBAs (8192 / 24576 / 712704)
  p4 (0x0f)         extended container: same start as the primary's, count grown to the last logical
  EBR1 p5, EBR2 p6  the primary's logicals (data, dump) at their exact LBAs; EBR2 gets the link to p7
  EBRk p(6+k)       one games partition per --extra: EBR at prev_end+1, partition at the next 1 MiB
                    boundary (exactly how the stock EBR2/p6 sit after p5), size = the extra's p3
                    sector count verbatim (13402110 for an 8G source)
  image size        last logical end + 1 + 2 tail sectors (every stock card ends 2 sectors after p6)
  Two 8G images = 28755968 sectors = 14,723,055,616 B (fits a 16G card); three would need a 32G
  card AND put the third on p8, which the machine cannot open (see above).
"""
import argparse
import collections
import difflib
import hashlib
import copy
import json
import os
import re
import shutil
import stat as statmod
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types

#: The repo root (tools/spike2_emu/../..): the validator bypass and the ext4 reader are the
#: app's own plugins/stern modules, imported lazily so the pure parts need no package.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: This rig's own directory - only ever used to NAME a sibling script in a refusal, so the
#: sentence a person reads is a path they can run rather than a bare file name.
HERE = os.path.dirname(os.path.abspath(__file__))

#: This tool's own version, stamped into build.json so a card says what wrote it.  Bump it when
#: the sidecar's SHAPE changes; a reader must accept an older (or missing) one.
#: 1.1 added each image's "title_dir" / "version" / "node_fw_version" (item 90's version gate).
#: 1.2 added trees.json beside it (item 93: what is on every tree, so `update` writes only what changed).
VERSION = "1.2"

SECTOR = 512
HEADS, SPT = 4, 32          # geometry the stock CHS bytes decode with (p1: 64/0/1 .. 191/3/32)
ALIGN = 2048                # every stock partition start is 1 MiB aligned
EXT_TYPES = (0x05, 0x0f)
TAIL = 2                    # stock: image ends 2 sectors after the extended partition
PRE_P1 = 8192               # stock: p1 starts at 8192; u-boot occupies sectors 2..655
CHUNK = 8 << 20
STERN_SIZES = collections.OrderedDict([("8G", 7861174272), ("16G", 15494807552), ("32G", 30359420928)])
STOCK_P1 = (0x0C, 8192, 16384)
STOCK_P2 = (0x83, 24576, 688128)
# The card's kernel (i.MX6, 3.14, CONFIG_MMC_BLOCK_MINORS=8): mmcblk0 + p1..p7 are the only
# minors it allocates, so /dev/mmcblk0p8 never exists on the machine however valid the table.
MMC_BLOCK_MINORS = 8
LAST_REACHABLE_PART = MMC_BLOCK_MINORS - 1          # p7

# ---- what goes on the card -----------------------------------------------------------------
SELECT_DIR = "/usr/local/codeselect"
GAME_SCRIPT = "/etc/init.d/game"
#: Where a --debug-log card's selector writes its diagnostics (images.conf log=).  Without the
#: flag no log= line is written and the menu writes NOTHING to /dump, boot after boot: the card
#: log is for development sessions, never a card the app builds.  With it the selector starts
#: the file afresh each boot (the previous boot's is kept as .1) and writes at most 1 MiB.
CARD_LOG = "/dump/log/codeselect.log"
DEVICE_FMT = "/dev/mmcblk0p%d"
HOST_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
PKILL_LINE = "pkill boot_display "            # the trailing space is Stern's; the anchor is exact
IF_LINE = "if [ -f $GAMES_PATH/game ]; then"
HOOK_LINES = [
    "",
    "# codeselect: boot-time code selector (item 90) - runs the menu and remounts /games",
    "if [ -x /usr/local/codeselect/select.sh ]; then",
    "\t/usr/local/codeselect/select.sh",
    "fi",
]
# staged name -> (card name, mode, required)
SELECTOR_FILES = collections.OrderedDict([
    ("codeselect", ("codeselect", 0o755, True)),
    ("select.sh", ("select.sh", 0o755, True)),
    ("font.ttf", ("font.ttf", 0o644, False)),
    # item 107: rebuilds a store card's delta files at boot (select.sh runs it with the
    # card's python2.7); not required, because a card without a delta never calls it -
    # a build that MAKES a delta refuses a selector dir without it (need_materializer)
    ("materialize.py", ("materialize.py", 0o755, False)),
    # PAD-1309: preloaded into the game by the multi-boot game_monitor hook (ensure_menu_hook):
    # BACK held 3 s (Hold BACK, back_hold=) on the coin door restarts the machine into the menu.  Not required, so a
    # selector dir built before it still makes a card (one without the way back).
    ("padmenu.so", ("padmenu.so", 0o755, False)),
])
MENU_SO = SELECT_DIR + "/padmenu.so"
FORBIDDEN_OUTPUT_PREFIXES = ("/mnt/d/Pinball/images", "D:/Pinball/images", "D:\\Pinball\\images",
                             "/mnt/wsl/cards/library")       # the library on the card store (PAD-966)

# ---- media (item 90 v2) --------------------------------------------------------------------
MEDIA_DIR = SELECT_DIR + "/media"
#: EACH IMAGE'S OWN CUSTOM MODES (PAD-226).  A card's modes live on its ROOTFS
#: (/usr/local/padmode, preloaded by the hooked /etc/init.d/game_monitor), and a multi-boot
#: card carries only the primary's rootfs - so an extra image's modes used to be dropped and
#: the primary's ran under every image.  The build now copies each extra image's set to
#: MODES_DIR/img<N>/ (and an empty MODES_DIR/none), and select.sh binds the booted image's set
#: - or none - over PADMODE_DIR.  Image 0's own set stays where its card put it.
MODES_DIR = SELECT_DIR + "/modes"
PADMODE_DIR = "/usr/local/padmode"
GAME_MONITOR = "/etc/init.d/game_monitor"
MEDIA_MANIFEST = "media.json"                 # selectmedia.py writes it; --media-dir reads it
#: The two JSON files staged BESIDE images.conf (item 90, loading a card back).  They are not
#: media: they never go into MEDIA_DIR (where the selector scans), never count against
#: MEDIA_BUDGET and are never subject to the "only what media.json names is staged" rule.
BUILD_MANIFEST = "build.json"
#: trees.json (item 93): what is on every games tree - every file's sha256/size/mode/owner,
#: the source's stamp, which partitions were written in place, a DIRTY flag while an update
#: runs.  Beside build.json; carried through every inject byte for byte like media.json.
TREES_MANIFEST = "trees.json"
SIDECAR_MANIFESTS = (BUILD_MANIFEST, MEDIA_MANIFEST, TREES_MANIFEST)
#: 'codeselect 2.1 - Spike 2 boot-time code selector' lives in the binary's .rodata
SELECTOR_VERSION_RE = re.compile(rb"codeselect (\d+(?:\.\d+)+)")
#: the first selector that understands a `group=` line (item 106).  An older one IGNORES
#: the key and then refuses the file for having more than 16 image lines, so it exits 2
#: and the machine boots its primary - degraded, not bricked.  Degraded is still not what
#: anybody asked for, so a group is never written onto a card whose menu cannot read it.
SELECTOR_GROUP_VERSION = (3, 0)
SELECTOR_VERSION_MAX = 8 << 20                # do not read a huge file just to sniff a version
MEDIA_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
#: PAD-432: the modes' project copy a Write leaves in PADMODE_DIR (mode_install.BUNDLE_FILE); the
#: runtime never reads it, so a multi-boot card does not carry it into its other images' sets
PADMODE_BUNDLE = "pad_modes.zip"
#: The whole set on p2 (194 MB free on a stock rootfs; inject_p2 refuses against
#: the REAL free space).  These four agree with selectmedia.py's contract - a
#: test pins them together.  5 s at 30 fps is 150 frames, ~7.7 MB for a busy
#: clip at 512x288 (David, 2026-09-03: original fps, 5 s clips).
MEDIA_BUDGET = 96 << 20
PNG_MAX = (1360, 768)                         # the panel; the tools pre-scale
#: the picture behind the whole menu (PAD-2788): a 1080-line screen's own size
BACKDROP_MAX = (1920, 1080)
GIF_MAX = (512, 288)
GIF_MAX_FRAMES = 150
GIF_MAX_BYTES = 10 << 20                      # 10 MiB
WAV_RATE = 44100
#: THE TEST PICTURES (PAD-1279): the card's own files for the menu's Settings > Test
#: pictures, one test= line each (selectmedia.py's contract: a PNG up to the screen, a GIF
#: under the menu's own GIF caps, a WAV).  No card owns them, so they count with the
#: menu-wide sounds; at most TEST_MAX (codeselect conf.h CONF_MAX_TESTS).
TEST_MAX = 64
TEST_LABEL_MAX = 199
#: THE TEST CARD's lists (PAD-1279): a test item with a kind is a test_<kind>= line
#: "layered" (Simon, 2026-11-26): test_layered= - the TEST CARD menu's LAYERED SCENE TESTS list
TEST_KINDS = ("image", "video", "scene", "sound", "layered")
#: where a TEST CARD's own files go: its p3, mounted at /games before the menu runs
TESTCARD_TEST_SUBDIR = "testcard"
#: THE TEST CARD ENTRY on a game card (Simon, 2026-11-23: "a 1.16 vanilla plus the test card"):
#: one more menu entry, `image=testcard|<title>|<subtitle>`, that opens the test card screens
#: (codeselect conf.h).  Its files go in a folder of the primary's games partition - the
#: kernel opens only 7 partitions, so they cannot have one of their own - which the games
#: never look in.
TEST_ENTRY_DEVICE = "testcard"
TEST_ENTRY_TITLE = "TEST CARD"
TEST_ENTRY_SUBTITLE = "test pictures, videos, scenes and sounds"
TEST_ENTRY_SUBDIR = "padtest"
#: what the entry's files leave free on the games partition
TEST_ENTRY_HEADROOM = 16 << 20
PADV_MAGIC = b"PADVJPG1"
P2_FREE_MARGIN = 8 << 20                      # never fill p2 to the last block
#: images.conf v2: a device is '/dev/mmcblk0pN' (parts layout),
#: '/dev/mmcblk0pN:<subdir>' (multi layout) or the emulator's 'pN' / 'pN:<subdir>' tokens.
#:
#: IMAGES AND CARDS ARE DIFFERENT NUMBERS since item 106.  An image line is a games
#: TREE on the card; a card is what the menu draws and the player scrolls through, and
#: a `group=` line turns several images into one of them.  A jukebox of forty song-set
#: variants is forty images and one card.  These three must match conf.h's
#: CONF_MAX_IMAGES / CONF_MAX_CARDS / CONF_MAX_GROUPS, and the tab's copies.
MAX_IMAGES = 64
MAX_CARDS = 16
MAX_GROUPS = 8
#: The line the selector draws across the top when no card sets `heading=` - codeselect.c's
#: DEF_HEADING, and only ever shown (in `inspect`, in the CLI's help and as the app's field
#: placeholder), never written into a conf: a card that never asked for a heading must not
#: grow a key that pins this spelling.
DEF_HEADING = "SELECT GAME CODE"
#: The first word of the countdown line ("starting <title> in 9 s") when no card sets
#: `countdown_word=` - codeselect.c's DEF_COUNTDOWN_WORD, on DEF_HEADING's rule: only
#: ever shown, never written into a conf that did not ask for it.
DEF_COUNTDOWN_WORD = "starting"
#: conf.c reads a line into `line[1024]`, so a line longer than this is refused HERE
#: rather than silently truncated on the machine.
CONF_LINE_MAX = 1000
#: ...and conf.c copies a key's value into a CONF_STR field, so the heading is capped
#: here for the same reason (the selector shrinks and then cuts it to the glass anyway,
#: so this is about the file, not about how much fits on the LCD).
CONF_STR_MAX = 199
#: PAD-1309: images.conf back_hold= - the longest hold (seconds) the builders write
BACK_HOLD_MAX = 60
#: images.conf boot_menu= (Simon, 2026-11-22): how the menu is reached - at power-up ('menu', the selector's own
#: default), also by the right flipper held in attract with no game on ('flipper', padmenu.so), or only that way
#: ('hidden': a short screen at power-up, the right flipper held opens the menu); flip_guard= how long the
#: flippers must have been off (no game on) before the hold counts
BOOT_MENUS = ("menu", "flipper", "hidden")
FLIP_GUARD_MAX = 600
DEVICE_RE = re.compile(r"^(/dev/mmcblk0p|p)(\d+)(?::([A-Za-z0-9._-]+))?$")
#: images.conf menu_rows=on (Simon, 2026-11-27: "No boot menu with facility to enable/disable via service menu. Boot
#: menu with ditto. Bootmenu - no service menu option (always boots to menu)"): the games' BOOT MENU / BOOT MENU TIMER
#: rows may change the menu (padmenu.so's /data/padmenu.boot, read by the selector at power-up); absent: they never do
CONF_KEYS = ("default", "timeout", "back_hold", "boot_menu", "flip_guard", "menu_rows", "heading", "text_size", "counter", "countdown_word", "footer", "font",
             "backdrop", "soundtrack", "sound_move", "sound_confirm", "volume",
             "mixer_volume", "media", "theme", "machine_volume", "start_wire", "action")

#: THE CABINET'S START AND ACTION BUTTONS (PAD-2217).  The selector reads START at node 1 bit 11 and
#: the Action button at node 1 bit 2, which is right on every full-size Spike 2.  The two Home
#: Editions have no node 1 board at all: their START BUTTON is on node 8, measured off the titles'
#: own switch tables (jurassic_park_the_pin `72 66 8 39 START BUTTON`, star_wars_elg
#: `61 56 8 35 START BUTTON`).  BernieJ's JP Home card ignored START until this.
HOME_START_WIRE = {"jurassic_park_the_pin": (8, 39), "star_wars_elg": (8, 35)}
#: the titles whose cabinets have no Action button: a copy of
#: pinball_decryptor/plugins/stern/cabinet_buttons.NO_ACTION (this tool also runs on its own on a
#: machine without the app; tests/test_pad2217_home_start.py keeps the two the same)
NO_ACTION_TITLES = frozenset({"beatles", "jurassic_park_the_pin", "star_wars_elg", "iron_maiden_le",
                              "iron_maiden_pro"})


def cabinet_keys(title_dir):
    """(start_wire, action) for images.conf from the primary image's game folder: start_wire is
    "<node>.<bit>" or None (node 1 bit 11), action is "off" or None (the button is read).  Every
    image on a card runs in one cabinet, so the primary's title is the answer for all of them."""
    wire = HOME_START_WIRE.get(title_dir or "")
    return ("%d.%d" % wire if wire else None,
            "off" if (title_dir or "") in NO_ACTION_TITLES else None)

#: AN IMAGE WITH ITS OWN HIGH SCORES (PAD-226; images.conf `scores=<N>|<name>`).  The game keeps
#: its settings, audits and high-score table under /data/nv/<title>, and /data is one partition
#: every image shares, so two images of one title share one table - wrong when one of them runs
#: custom modes that change the scoring.  select.sh binds /data/nv.own/<name>/<title> over the
#: shared store for an image with a name (seeded once from a copy of the shared one); images
#: given the SAME name share that store with each other.  The name is a directory, so it is
#: the characters select.sh accepts and never starts with a dot.
SCORES_NAME_RE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,63}$")


def check_scores_name(name, where="scores"):
    """A `scores=` name, or Refused - the same rule select.sh applies on the machine."""
    name = (name or "").strip()
    if not SCORES_NAME_RE.match(name):
        raise Refused("%s: %r is not a store name (letters, digits, '.', '_' and '-', at most 64, "
                      "not starting with '.')" % (where, name))
    return name


def own_store_lines(scores, hiscores, n):
    """The scores= and hiscores= lines of a conf holding *n* images: {index: name} each, in index
    order; none at all when every image shares (PAD-226, PAD-1194)."""
    out = []
    for key, names in (("scores", scores), ("hiscores", hiscores)):
        for i, name in sorted((names or {}).items()):
            if not 0 <= int(i) < n:
                raise Refused("%s: image %d is not on the card (%d images)" % (key, int(i), n))
            if name:
                out.append("%s=%d|%s" % (key, int(i), check_scores_name(name, key)))
    return out


def read_own_store_line(conf, key, val):
    """One scores= / hiscores= line into *conf*[key] = {index: name}; a line the launcher would
    refuse is dropped, as the launcher drops it (that image shares)."""
    idx, _sep, name = val.partition("|")
    try:
        conf[key][int(idx.strip())] = check_scores_name(name, key)
    except (ValueError, Refused):
        pass


def own_stores_from_args(args, existing=None, same_n=True):
    """(scores, hiscores) from --own-scores / --hiscores.  A flag that is given is the whole answer
    ('' for an image = it shares); without it an existing conf of the same shape keeps its own."""
    got = []
    for attr, flag, key in (("own_scores", "--own-scores", "scores"), ("hiscores", "--hiscores", "hiscores")):
        v = getattr(args, attr, None)
        if v is not None:
            got.append({i: check_scores_name(x, flag) for i, x in enumerate(v.split(";")) if x.strip()})
        else:
            got.append(dict((existing or {}).get(key) or {}) if same_n else {})
    return tuple(got)


def add_own_store_flags(s):
    """--own-scores and --hiscores for a builder whose machines share one settings folder (PAD-2500)."""
    s.add_argument("--own-scores", metavar="NAMES",
                   help="';'-separated, one per image: a store name gives that image settings, audits and high "
                        "scores of its own on the machine, '' leaves it sharing. Images given the same name "
                        "share that store. Prices, credits, volume and coil strengths stay the machine's. "
                        "Kept from an existing build when absent; --own-scores '' makes every image share")
    s.add_argument("--hiscores", metavar="NAMES",
                   help="';'-separated, one per image: the high-score table it plays into, apart from where its "
                        "settings are. Images given the same name share one table. Kept from an existing build "
                        "when absent; --hiscores '' clears them all")


def scores_name_for(title):
    """A store name made from an image's menu title ('TMNT 1987' -> 'tmnt-1987')."""
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:48]
    return slug or "own"

#: HOW BIG A CARD'S TITLE AND SUBTITLE ARE DRAWN (images.conf text_size=; PAD-183).
#: `uniform` measures the two sizes over EVERY card and draws them all at the smallest
#: any of them needs, so a long name does not come up smaller than a short one;
#: `per-card` lets each card fit its own, which is what the menu did before there was a
#: choice. The selector's own default is `uniform`, and a card that never says gets it.
TEXT_SIZES = ("uniform", "per-card")
TEXT_SIZE_DEFAULT = "uniform"

#: WHETHER THE "<  N / M  >" LINE UNDER THE CARDS IS DRAWN (images.conf counter=;
#: BEN, PAD-190).  Only a carousel - five cards or more - has one at all, and `off`
#: takes it off the glass for somebody whose cards are their own artwork.  The
#: selector's own default is `on`, and a card that never says gets it.
COUNTERS = ("on", "off")
COUNTER_DEFAULT = "on"

#: THE MACHINE'S OWN VOLUME (images.conf volume=machine + machine_volume=<store>|<key>|<default>):
#: the selector plays at the MASTER VOLUME SETTING the owner set on the coin door, read off the
#: card's /data/nv/<title>/NVM mirror of the machine's settings (a ring of generation files of
#: 44-byte records keyed by SHA1 of the menu caption - the same key on every version of a title,
#: checked on TMNT and Godzilla).  The default is the title's built-in level (factory_volume) for
#: a machine that has no store yet.  David, 2026-09-03: "it should follow the set volume of the
#: actual machine".
MACHINE_VOLUME_CAPTION = "MASTER VOLUME SETTING"
MACHINE_VOLUME_KEY = hashlib.sha1(MACHINE_VOLUME_CAPTION.encode("ascii")).hexdigest()
MACHINE_VOLUME_STORE = "/data/nv/%s/NVM"

#: THE MENU'S COLOUR THEMES: codeselect/themes.json is the one definition - the selector compiles
#: it in (gen_themes.py -> theme_table.h at build time) and this tool and the app read it as is.
#: images.conf picks one with theme=<name> and may put single colours on top with
#: color_<role>=RRGGBB; theme=custom is the default theme plus those overrides, which is what
#: "make your own theme" in the app writes (every role spelled out).
THEMES_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "codeselect", "themes.json")
CUSTOM_THEME = "custom"
COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
_THEMES = None


def boot_themes():
    """themes.json, parsed once -> {'roles': [...], 'labels': {role: text}, 'default': name,
    'themes': [{'name', 'title', 'about', 'colors': {role: rrggbb}}]}.  Refused when the file
    is missing or not a themes file: the selector would not build from it either."""
    global _THEMES
    if _THEMES is None:
        try:
            with open(THEMES_JSON, "r", encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError) as exc:
            raise Refused("cannot read the menu themes (%s): %s" % (THEMES_JSON, exc))
        roles = list(doc.get("roles") or [])
        themes = list(doc.get("themes") or [])
        names = [t.get("name") for t in themes]
        if not roles or not themes or doc.get("default") not in names:
            raise Refused("%s: no roles, no themes, or a default that is not one of them" % THEMES_JSON)
        for t in themes:
            colors = t.get("colors") or {}
            if sorted(colors) != sorted(roles) or not all(COLOR_RE.match(str(v)) for v in colors.values()):
                raise Refused("%s: theme %r does not name every role as RRGGBB" % (THEMES_JSON, t.get("name")))
            t["colors"] = {r: COLOR_RE.match(str(colors[r])).group(1).lower() for r in roles}
        _THEMES = {"roles": roles, "labels": dict(doc.get("labels") or {}), "default": doc["default"],
                   "themes": themes}
    return _THEMES


def theme_names():
    """The built-in themes' names, in the file's order (the default first)."""
    return [t["name"] for t in boot_themes()["themes"]]


def theme_colors(name):
    """A built-in theme's {role: rrggbb}, or None for a name that is not one ('custom' included)."""
    for t in boot_themes()["themes"]:
        if t["name"] == name:
            return dict(t["colors"])
    return None


def check_theme(theme):
    """A theme= value for images.conf: a built-in's name or 'custom', lower case; '' / None -> None
    (no key written, the selector's default).  Anything else is refused - a typo on the command
    line should be heard here, not read off the machine's log."""
    t = (theme or "").strip().lower()
    if not t:
        return None
    if t != CUSTOM_THEME and t not in theme_names():
        raise Refused("theme %r is not one of %s, or %s" % (theme, ", ".join(theme_names()), CUSTOM_THEME))
    return t


def check_text_size(text_size):
    """A ``text_size=`` value for images.conf: 'uniform' or 'per-card', lower case;
    '' / None -> None (no key written, and the selector's own uniform).  Anything else
    is refused here rather than warned about on the machine."""
    t = (text_size or "").strip().lower()
    if not t:
        return None
    if t not in TEXT_SIZES:
        raise Refused("text_size %r is not one of %s" % (text_size, ", ".join(TEXT_SIZES)))
    return t


def check_counter(counter):
    """A ``counter=`` value for images.conf: 'on' or 'off', lower case; '' / None ->
    None (no key written, and the selector's own drawn line).  Anything else is refused
    here rather than warned about on the machine."""
    t = (counter or "").strip().lower()
    if not t:
        return None
    if t not in COUNTERS:
        raise Refused("counter %r is not one of %s" % (counter, ", ".join(COUNTERS)))
    return t


def check_colors(colors):
    """{role: RRGGBB} for images.conf: every role one of themes.json's, every value six hex digits
    (a leading '#' dropped), lower case; None / {} -> {}."""
    out = {}
    roles = boot_themes()["roles"]
    for role, val in (colors or {}).items():
        if role not in roles:
            raise Refused("color_%s: not a colour role (%s)" % (role, ", ".join(roles)))
        m = COLOR_RE.match(str(val).strip())
        if not m:
            raise Refused("color_%s=%r: not RRGGBB" % (role, val))
        out[role] = m.group(1).lower()
    return out


def parse_color_flags(values):
    """``--color ROLE=RRGGBB`` values (a list, or None) -> {role: value}, unchecked."""
    out = {}
    for v in values or []:
        role, sep, val = str(v).partition("=")
        if not sep:
            raise Refused("--color %r: expected ROLE=RRGGBB" % (v,))
        out[role.strip()] = val.strip()
    return out


#: An image's own media, in the order the images.conf line carries it after the device, the title
#: and the subtitle.  `confirm` is that image's own confirm sound; an empty one falls back to the
#: menu-wide sound_confirm=.  Everything that builds or reads a media row measures itself against
#: these two, so widening the line again is one edit here plus the staging.
MEDIA_FIELDS = ("art", "anim", "music", "confirm")
MEDIA_ROW = ("",) * len(MEDIA_FIELDS)

# ---- the multi layout ----------------------------------------------------------------------
MULTI_LABEL = "multi"
MULTI_SUBDIR_RE = re.compile(r"^img(\d+)$")
#: The stock games partition's feature set (dumpe2fs of turtles_pro 1.59's p3), so the card's
#: 3.14 kernel mounts p7 exactly as it mounts p3.
#:
#: `none,` FIRST, AND THEN ONLY POSITIVES.  This was written as the positives plus
#: `^metadata_csum,^metadata_csum_seed,^64bit,^orphan_file` - the e2fsprogs 1.47 defaults that
#: kernel does not know - and naming a feature to switch OFF is a promise that every mke2fs
#: this ever runs on has heard of it.  `orphan_file` arrived in e2fsprogs 1.47; on Ubuntu
#: 22.04 (1.46.5) the name means nothing, and mke2fs does not skip what it cannot parse - it
#: rejects the WHOLE option set:
#:
#:     Invalid filesystem option set: ...,^orphan_file
#:
#: so the card could not be built on 22.04 at all, while 24.04 built it perfectly.  `none`
#: clears every feature first (supported since long before either release), which makes the
#: negations unnecessary: what is not on this list is off, including whatever a future
#: e2fsprogs decides to switch on by default.  The list is then only names that have existed
#: for a decade, which is what makes it portable in both directions.
WORK_LABEL = "padwork"      # the deltas' work partition's ext4 label (item 107)
MULTI_FEATURES = ("none,has_journal,ext_attr,resize_inode,dir_index,filetype,extent,flex_bg,"
                  "sparse_super,large_file,huge_file,uninit_bg,dir_nlink,extra_isize")
MULTI_SLACK = 0.10                            # size = used * (1 + slack) + headroom, MiB-rounded
MULTI_HEADROOM = 256 << 20
LAYOUTS = ("auto", "parts", "multi", "store")

# ---- game code versions (item 90: the same-version gate) -----------------------------------
#: A games tree's package manifest, '/spk/index/<pkg>-<M_mm_p>.sidx' - Stern's own name for the
#: build ('turtles_pro-1_59_0.sidx').  A card may carry a bare '<pkg>.sidx' SYMLINK beside it;
#: only the regular file names a version, so the symlink is skipped.
SIDX_NAME_RE = re.compile(r"^(?P<pkg>[A-Za-z0-9_.+-]+?)-(?P<ver>\d+_\d+_\d+)\.sidx$")
#: A node board firmware image in the title directory: 'coil4node-LPC1313-1_33_0.hex'.  Every
#: hex in one tree carries the same <M_mm_p>; that number is what the machine records per boot.
NODE_FW_RE = re.compile(r"^(?P<base>.+)-(?P<ver>\d+_\d+_\d+)\.hex$", re.I)
#: The per-build identity record in the game ELF's data segment: a run of consecutive pointers
#: to short printable strings (the game code, the model name(s), the RELEASE DATE and, on most
#: builds, the title directory) followed by the version as a uint16 - high byte major, low byte
#: minor, exactly what the firmware's own '%c%d.%02d.%d' banner prints.  There is no third
#: (patch) component in this record: turtles_le 1.58.1 and turtles_pro 1.58.0 both hold 0x013a.
#: Verified against all 46 cards in David's library (see the module docstring's VERSIONS note).
IDENT_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
IDENT_DATE_RE = re.compile((r"^" + IDENT_MONTH + r"[a-z]*\.?\s{1,2}\d{1,2},?\s\d{4}$").encode(), re.I)
IDENT_MAX_STR = 80                            # a longer "string" is not one of this record's
IDENT_MAX_VER = 0x6400                        # major <= 99...
IDENT_MAX_MINOR = 99                          # ...and minor <= 99, so 0x4cf0 (a pointer) is out
IDENT_MIN_RUN = 2                             # a lone pointer is a table entry, not this record
#: The record sat in the LAST PT_LOAD on all 46 cards measured.  A build that put it elsewhere
#: falls back to scanning the whole file - but only for a game ELF small enough that the scan
#: costs seconds; the biggest in the library is rush_le's 190 MB, and a tool must not hang.
IDENT_FULL_SCAN_MAX = 32 << 20


class Refused(Exception):
    """A path or an input the tool will not act on."""


def say(msg):
    print("[card] " + msg, flush=True)


# ============================================================================= the work meter
#: One line no more often than this while a long step runs.  The GUI reads them to move its
#: bar and never puts them in the log, so they are cheap - but a line per chunk of an 8 MiB
#: copy is thousands of them, and a pipe that is being read a line at a time is a real cost.
PROGRESS_EVERY = 1.0

#: How often a metered child's own write counter is sampled (one small /proc read).
PROGRESS_SAMPLE = 0.5


class Progress:
    """THE BUILD'S ONE WORK METER - bytes moved out of bytes to move, printed as a line the
    GUI parses and a person can read.

    A build is minutes to an hour and until now said nothing about how far along it was: the
    copy printed its own MB/s per partition, the debugfs extraction printed one line per image
    when it FINISHED, and neither knew about the other, so there was no number for the whole
    run (David: "I have no idea what's going on or when it's supposed to be done").

    The budget is in BYTES, taken from the plan before anything is written - the extraction
    out of every extra's games partition, the mke2fs that writes them back into p7, and every
    partition range of the image copy.  Bytes are the only unit all three share.  They do NOT
    move at the same speed (debugfs onto a Windows drive is slower per byte than a raw copy),
    so the bar is not linear in TIME; it is honest about work, and the estimate that follows
    it comes from the rate actually observed, which is what makes it converge.

    `done` is the bytes of finished sub-steps; `live` is the one now running, capped at its
    own budget so a child that writes more than its size (metadata) cannot run the total past
    100%.  Nothing ever goes backwards."""

    def __init__(self):
        self.total = 0
        self.done = 0
        self.live = 0
        self.budget = 0
        self.stage = ""
        self._last = 0.0
        self._shown = -1

    def start(self, total, stage=""):
        self.total, self.done, self.live, self.budget = max(0, int(total)), 0, 0, 0
        self.stage = stage
        self._last, self._shown = 0.0, -1
        if self.total:
            self.emit(force=True)

    @property
    def on(self):
        return self.total > 0

    @property
    def at(self):
        return min(self.total, self.done + min(self.live, self.budget or self.live))

    def step(self, stage, budget=0):
        """A new sub-step: whatever the last one was still holding is banked first, so a step
        that ends early or writes less than its budget cannot leave the meter short."""
        self.done = min(self.total, self.done + self.budget)
        self.live, self.budget, self.stage = 0, max(0, int(budget)), stage
        self.emit(force=True)

    def finish(self):
        """The writing is over: whatever the byte estimates missed, the meter reads 100%.  A
        bar that stops at 96% and then the run ends is a bar nobody trusts again."""
        if self.on:
            self.done, self.live, self.budget = self.total, 0, 0
            self.stage = "done"
            self.emit(force=True)

    def add(self, n):
        """Bytes finished outright (a copy loop counts its own)."""
        self.done = min(self.total, self.done + max(0, int(n)))
        self.emit()

    def sample(self, n):
        """The running sub-step has written `n` bytes in total so far."""
        if n is not None and n > self.live:
            self.live = int(n)
            self.emit()

    def emit(self, force=False):
        if not self.on:
            return
        now = time.monotonic()
        if not force and now - self._last < PROGRESS_EVERY:
            return
        at = self.at
        pct = 100.0 * at / self.total
        if not force and int(pct * 10) == self._shown:
            return
        self._last, self._shown = now, int(pct * 10)
        print("[card] progress %d/%d %.1f%% %s" % (at, self.total, pct, self.stage), flush=True)


#: The build's meter.  Idle (``total`` 0) unless a build started it, so every other subcommand
#: and every direct caller of the copy helpers prints exactly what it printed before.
PROGRESS = Progress()


def build_work_bytes(plan):
    """The bytes a build of `plan` will move: the multi layout's extraction out of the sources
    and the mke2fs that writes them back, then every range of the image copy."""
    if plan.layout == "store":
        total = PRE_P1 * SECTOR + sum(copy_bytes(plan, p) for p in plan.prims + plan.logs)
        if plan.store_unique:
            total += sum(plan.store_unique[1:])
        # a delta (item 107) costs the store its ranges but the build READS the whole source
        # file to cut them out, and the meter counts the read
        for i, d in enumerate(plan.store_deltas or []):
            if i and plan.manifests and i < len(plan.manifests):
                tree = plan.manifests[i].tree
                total += sum(tree.files[rel].size - int(v.get("bytes", 0)) for rel, v in d.items() if rel in tree.files)
        return total
    total = PRE_P1 * SECTOR + sum(copy_bytes(plan, p) for p in plan.prims + plan.logs)
    if plan.layout == "multi" and plan.multi_used:
        total += 2 * plan.multi_used
    return total


def proc_written(pid):
    """Bytes the process has written so far, or None.

    ``wchar`` and not ``write_bytes``: the first counts what the process handed to write(2),
    the second what reached a block device - and the tree these children write is usually on
    a Windows drive through DrvFs, where the block counter stays at zero for ever."""
    try:
        with open("/proc/%d/io" % pid, "rb") as f:
            for line in f:
                if line.startswith(b"wchar:"):
                    return int(line.split(b":")[1])
    except (OSError, ValueError):
        return None
    return None


def run_metered(argv, meter=None, tick=PROGRESS_SAMPLE):
    """``subprocess.run(argv, capture)`` with the meter following the child's own write
    counter -> (rc, stdout bytes, stderr bytes).

    The pipes are drained by threads rather than at the end: debugfs prints a line per entry
    it cannot chown, which on a games tree is tens of thousands of them, and a child whose
    pipe fills while the parent is sleeping in a poll loop deadlocks."""
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = {}

    def drain(key, pipe):
        try:
            out[key] = pipe.read()
        except Exception:                               # noqa: BLE001  - pipe closed under us
            out[key] = out.get(key, b"")
    threads = [threading.Thread(target=drain, args=(k, p), daemon=True)
               for k, p in (("out", proc.stdout), ("err", proc.stderr))]
    for t in threads:
        t.start()
    while proc.poll() is None:
        if meter is not None and meter.on:
            meter.sample(proc_written(proc.pid))
        time.sleep(tick)
    for t in threads:
        t.join()
    return proc.returncode, out.get("out", b""), out.get("err", b"")


# ============================================================================= table bytes
def chs(lba):
    c, r = divmod(lba, HEADS * SPT)
    h, s = divmod(r, SPT)
    s += 1
    if c > 1023:
        c, h, s = 1023, HEADS - 1, SPT
    return bytes((h, (s & 0x3f) | ((c >> 2) & 0xc0), c & 0xff))


def entry(ptype, start, count, chs_base=0):
    """16-byte table entry. `start` goes in the LBA field as given (relative inside an EBR);
    CHS bytes are derived from the absolute LBA chs_base+start (all capped past cylinder 1023)."""
    if not ptype:
        return bytes(16)
    a = chs_base + start
    return bytes((0,)) + chs(a) + bytes((ptype,)) + chs(a + count - 1) + struct.pack("<II", start, count)


def align_up(x, a=ALIGN):
    return (x + a - 1) // a * a


class Geometry:
    """One card's partition table: the MBR primaries and the EBR chain.

    prim     [(num, type, start, count)]                  kernel numbers 1..4
    ext      (start, count) of the 0x05/0x0f container or None
    logical  [(ebr_lba, type, start_abs, count)]          kernel numbers 5, 6, ...
    mbr      the 512-byte MBR (bootstrap + disk id are reused as the template)
    ebr_raw  {ebr_lba: 512 bytes} as read (check-stock compares against these)
    """

    def __init__(self, size, mbr, prim, ext, logical, ebr_raw=None, path=None):
        self.size, self.mbr, self.prim, self.ext, self.logical = size, mbr, list(prim), ext, list(logical)
        self.ebr_raw = ebr_raw or {}
        self.path = path

    @property
    def sectors(self):
        return self.size // SECTOR

    @classmethod
    def from_file(cls, path):
        path = source_file(path)                 # a base card + edits folder: the base's table
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            def read_sector(lba):
                f.seek(lba * SECTOR)
                return f.read(SECTOR)
            return cls.from_reader(size, read_sector, path)

    @classmethod
    def from_reader(cls, size, read_sector, path=None):
        mbr = read_sector(0)
        if len(mbr) != SECTOR or mbr[510:512] != b"\x55\xaa":
            raise Refused("%s: no MBR signature" % (path or "image"))
        prim, ext, logical, ebr_raw = [], None, [], {}
        for i in range(4):
            e = mbr[0x1BE + 16 * i:0x1BE + 16 * i + 16]
            t = e[4]
            st, cnt = struct.unpack_from("<II", e, 8)
            if t and cnt:
                prim.append((i + 1, t, st, cnt))
                if t in EXT_TYPES and ext is None:
                    ext = (st, cnt)
        if ext:
            base = ext[0]
            cur, seen = base, set()
            while cur not in seen and cur * SECTOR < size:
                seen.add(cur)
                eb = read_sector(cur)
                if len(eb) != SECTOR or eb[510:512] != b"\x55\xaa":
                    break
                ebr_raw[cur] = eb
                e1, e2 = eb[0x1BE:0x1CE], eb[0x1CE:0x1DE]
                t = e1[4]
                rel, cnt = struct.unpack_from("<II", e1, 8)
                lt = e2[4]
                lrel, _lcnt = struct.unpack_from("<II", e2, 8)
                if t and cnt:
                    logical.append((cur, t, cur + rel, cnt))
                if not (lt in EXT_TYPES and lrel):
                    break
                cur = base + lrel
        return cls(size, mbr, prim, ext, logical, ebr_raw, path)

    def part(self, n):
        """(type, start, count) by kernel number: 1-4 primaries, 5.. logicals in chain order."""
        if n <= 4:
            for i, t, st, cnt in self.prim:
                if i == n:
                    return (t, st, cnt)
            raise Refused("%s: no primary partition %d" % (self.path or "image", n))
        if n - 5 >= len(self.logical):
            raise Refused("%s: no logical partition %d" % (self.path or "image", n))
        _e, t, st, cnt = self.logical[n - 5]
        return (t, st, cnt)

    def numbers(self):
        return [n for (n, _t, _s, _c) in self.prim] + [5 + i for i in range(len(self.logical))]

    def shape_issues(self):
        """Why this is not a stock-shaped Spike 2 card (empty list = it is)."""
        out = []
        nums = [n for (n, _t, _s, _c) in self.prim]
        if nums != [1, 2, 3, 4]:
            out.append("primaries are %r, expected [1, 2, 3, 4]" % (nums,))
            return out
        if self.part(1) != STOCK_P1:
            out.append("p1 is %r, stock is %r" % (self.part(1), STOCK_P1))
        if self.part(2) != STOCK_P2:
            out.append("p2 is %r, stock is %r" % (self.part(2), STOCK_P2))
        if self.ext is None:
            out.append("p4 is not an extended partition")
        if len(self.logical) < 2:
            out.append("only %d logical partition(s); stock has p5 (data) and p6 (dump)" % len(self.logical))
        return out


# ============================================================================= the plan
Part = collections.namedtuple("Part", "num ptype start count src src_start ebr")


class Plan:
    """Where every byte of the output comes from.

    prims  [Part] p1, p2, p3 (ebr None)      logs [Part] p5, p6, p7, ... (ebr = their EBR's LBA)
    images [Part] the partitions holding games trees, in order: p3, p7, p8, ... (parts layout)
           or p3, p7 (multi layout)
    trees  [(Part, subdir|None)] every games tree in selector index order - the unit the
           conf, the bypass and verify's root listing work on; subdir is 'img1', 'img2', ...
           for the multi layout's p7 and None for a whole-partition tree
    layout 'parts' (each extra's games partition verbatim as p7, p8, ...), 'multi' (one
           ext4 p7 holding img1/, img2/, ... - see the module docstring) or 'store' (item 95:
           the primary's own p3 grown to hold the extras as img1/, img2/, ... beside its tree
           and one .blobs/ store every file of every tree is a hardlink into; p5/p6 re-laid
           after it, no p7)
    """

    def __init__(self, primary_geom, extra_geoms, primary=None, extras=None, layout="parts",
                 multi_sectors=None, multi_subdirs=None, multi_src=None, store_sectors=None, work_sectors=None):
        P = primary_geom
        if P.ext is None or len(P.logical) < 1:
            raise Refused("%s: no extended partition / logical chain" % (primary or "primary"))
        for n in (1, 2, 3):
            P.part(n)
        if layout not in ("parts", "multi", "store"):
            raise Refused("layout %r is not 'parts', 'multi' or 'store'" % (layout,))
        self.layout = layout
        self.primary, self.extras = primary, list(extras or [None] * len(extra_geoms))
        self.primary_geom, self.extra_geoms = P, list(extra_geoms)
        self.ext_base = P.ext[0]
        self.prims = [Part(n, P.part(n)[0], P.part(n)[1], P.part(n)[2], primary, P.part(n)[1], None)
                      for n in (1, 2, 3)]
        self.logs = []
        num = 5
        for ebr, t, st, cnt in P.logical:
            self.logs.append(Part(num, t, st, cnt, primary, st, ebr))
            num += 1
        prev_end = self.logs[-1].start + self.logs[-1].count - 1
        self.images = [self.prims[2]]
        self.trees = [(self.prims[2], None)]
        self.multi_part = None
        self.multi_subdirs = []
        self.multi_used = None
        self.multi_each = None          # the used bytes of each extra inside p7, in order
        self.store_subdirs = []         # the store layout's extras, 'img1', 'img2', ... inside p3
        self.store_src_count = None     # ...and the primary's own p3 size in sectors (what build copies)
        self.store_unique = None        # per image, the bytes only it brings to the store (plan/build)
        self.store_shared = None        # the bytes the images share by content, stored once
        self.store_meta = None          # the primary's own filesystem overhead inside p3
        self.store_deltas = None        # per image, {rel: {base, ranges, bytes}} stored as deltas (item 107)
        self.work_part = None           # the store layout's p7: where the machine rebuilds the deltas (item 107)
        self.manifests = None           # the sources' manifests when the plan hashed them
        if layout == "parts":
            for x, xp in zip(self.extra_geoms, self.extras):
                t, xs, xc = x.part(3)
                ebr = prev_end + 1
                st = align_up(ebr + 1)
                p = Part(num, t, st, xc, xp, xs, ebr)
                self.logs.append(p)
                self.images.append(p)
                self.trees.append((p, None))
                num += 1
                prev_end = st + xc - 1
        elif layout == "multi":
            subs = list(multi_subdirs) if multi_subdirs else ["img%d" % (i + 1) for i in range(len(self.extra_geoms))]
            if multi_sectors is None:
                self.multi_each = multi_used_each(self.extras, self.extra_geoms)
                self.multi_used = sum(self.multi_each)
                multi_sectors = multi_size_sectors(self.multi_used)
            if subs:
                ebr = prev_end + 1
                st = align_up(ebr + 1)
                p = Part(num, 0x83, st, int(multi_sectors), multi_src, 0, ebr)
                self.logs.append(p)
                self.images.append(p)
                self.multi_part = p
                self.multi_subdirs = subs
                for s in subs:
                    self.trees.append((p, s))
                num += 1
                prev_end = st + p.count - 1
        else:
            # THE STORE (item 95): the primary's p3 - Stern's own filesystem, copied verbatim -
            # grown to `store_sectors`; the extras live INSIDE it as img1/, img2/, ...; p5 and
            # p6 follow it at the first aligned sectors after (device names, not LBAs, are what
            # fstab and the game use); there is no p7.
            subs = list(multi_subdirs) if multi_subdirs else ["img%d" % (i + 1) for i in range(len(self.extra_geoms))]
            t3, s3, c3 = P.part(3)
            cnt = int(store_sectors) if store_sectors else c3
            if cnt < c3:
                raise Refused("the store cannot be smaller than the primary's games partition (%d < %d sectors)"
                              % (cnt, c3))
            p3 = Part(3, t3, s3, cnt, primary, s3, None)
            self.prims[2] = p3
            self.store_src_count = c3
            self.store_subdirs = subs
            self.images = [p3]
            self.trees = [(p3, None)] + [(p3, s) for s in subs]
            self.ext_base = align_up(s3 + cnt)
            self.logs = []
            num = 5
            prev_end = self.ext_base - 1
            for _ebr0, t, st0, lcnt in P.logical:
                ebr = prev_end + 1
                st = align_up(ebr + 1)
                self.logs.append(Part(num, t, st, lcnt, primary, st0, ebr))
                num += 1
                prev_end = st + lcnt - 1
            if work_sectors:
                # THE WORK PARTITION (item 107): p7, ext4, empty at build - the machine rebuilds
                # each delta'd file into it at boot (materialize.py, run by select.sh) and binds
                # the result over the tree's file.  Nothing else on the machine has the room:
                # p5 is 72 MiB, p6 532 MiB, /var/volatile half the RAM.  No source: made by
                # mke2fs after the store, never copied, held by verify to e2fsck.
                ebr = prev_end + 1
                st = align_up(ebr + 1)
                wp = Part(num, 0x83, st, int(work_sectors), None, 0, ebr)
                self.logs.append(wp)
                self.work_part = wp
                num += 1
                prev_end = st + wp.count - 1
        self.ext_count = prev_end + 1 - self.ext_base
        self.total = prev_end + 1 + TAIL

    @property
    def total_bytes(self):
        return self.total * SECTOR

    def table(self):
        """[(num, type, start, count)] as a parser should read the output back."""
        return ([(p.num, p.ptype, p.start, p.count) for p in self.prims]
                + [(4, 0x0F, self.ext_base, self.ext_count)]
                + [(p.num, p.ptype, p.start, p.count) for p in self.logs])

    def devices(self):
        return [device_name(p.num, sub) for (p, sub) in self.trees]

    def with_multi_src(self, path):
        """The same plan with the multi layout's p7 sourced from `path` (the built p7 image)."""
        p = Plan(self.primary_geom, self.extra_geoms, self.primary, self.extras, self.layout,
                 self.multi_part.count if self.multi_part else None, self.multi_subdirs or None, path)
        p.multi_used = self.multi_used
        p.multi_each = self.multi_each
        return p

    def fits(self):
        return collections.OrderedDict((k, v - self.total_bytes) for k, v in STERN_SIZES.items())

    def unreachable(self):
        """The image partitions past p7 - present in the table, absent from the machine's /dev."""
        return [p for p in self.images if p.num > LAST_REACHABLE_PART]

    def unreachable_note(self):
        """'' or 'p8/p9 unreachable on the machine' for the plan printout."""
        bad = self.unreachable()
        return "" if not bad else "%s unreachable on the machine" % "/".join("p%d" % p.num for p in bad)


def device_name(num, subdir=None):
    return DEVICE_FMT % num + ((":" + subdir) if subdir else "")


def parse_device(dev):
    """'/dev/mmcblk0p7:img2' / 'p7:img2' -> (7, 'img2'); (n, None) for a whole partition;
    Refused for anything else (a second ':' or an empty/odd subdirectory included)."""
    m = DEVICE_RE.match(dev or "")
    if not m:
        raise Refused("images.conf: device %r is not /dev/mmcblk0pN[:subdir] or pN[:subdir]" % (dev,))
    return int(m.group(2)), m.group(3)


# ---- the multi layout's size --------------------------------------------------------------
def ext_used_bytes(path, offset):
    """(used bytes, total bytes) of the ext2/3/4 filesystem at `offset` in `path`, from its
    superblock alone (64-bit counts honoured).  Refused when there is no superblock there."""
    path = source_file(path)
    with open(path, "rb") as f:
        f.seek(offset + 1024)
        sb = f.read(1024)
    if len(sb) < 1024 or struct.unpack_from("<H", sb, 0x38)[0] != 0xEF53:
        raise Refused("%s@%d: no ext4 superblock (not a games partition?)" % (path, offset))
    bs = 1024 << struct.unpack_from("<I", sb, 0x18)[0]
    blocks = struct.unpack_from("<I", sb, 0x4)[0]
    free = struct.unpack_from("<I", sb, 0xC)[0]
    if struct.unpack_from("<I", sb, 0x60)[0] & 0x80:            # INCOMPAT_64BIT: the hi words count
        blocks |= struct.unpack_from("<I", sb, 0x150)[0] << 32
        free |= struct.unpack_from("<I", sb, 0x158)[0] << 32
    return (blocks - free) * bs, blocks * bs


def multi_used_each(extras, extra_geoms):
    """The used bytes of EVERY extra's games partition, in order - what each game costs inside
    p7.  Per image and not just summed, because "which one do I drop" is the question a card
    that does not fit asks."""
    out = []
    for x, g in zip(extras, extra_geoms):
        _t, st, _cnt = g.part(3)
        if x is None:
            raise Refused("the multi layout needs the extra images' paths to size p7")
        out.append(ext_used_bytes(x, st * SECTOR)[0])
    return out


def multi_used_bytes(extras, extra_geoms):
    """Sum of the used bytes of every extra's games partition (what the multi p7 must hold)."""
    return sum(multi_used_each(extras, extra_geoms))


def multi_size_sectors(used_bytes):
    """used + 10% + 256 MiB, rounded up to a MiB, in sectors."""
    size = int(used_bytes * (1 + MULTI_SLACK)) + MULTI_HEADROOM
    size = (size + (1 << 20) - 1) // (1 << 20) * (1 << 20)
    return size // SECTOR


def resolve_layout(layout, n_extra, groups=None, edits=0):
    """'auto' -> parts for one extra (or none), multi for two or more, store when a
    group exists.

    A GROUP FORCES THE COMPACT LAYOUT, and `parts`/`multi` with one is refused rather
    than quietly built (David, 2026-09-09).  The members of a jukebox card are the same
    title with a few songs changed, so on `parts` or `multi` each one costs a full copy:
    forty Beatles variants are about 18 GB of duplicate content that the store layout
    holds once.  Someone who asked for a group and got a card that will not fit has been
    failed silently, so the refusal says what it would have cost."""
    if layout not in LAYOUTS:
        raise Refused("--layout %r: choose one of %s" % (layout, "/".join(LAYOUTS)))
    n_members = sum(len(g["members"]) for g in (groups or []))
    # A BASE CARD + EDITS FOLDER (PAD-241) has no games partition of its own to copy: its tree
    # exists only as the base's with the edited files in place, which the store writes file
    # by file and parts/multi (a partition copied verbatim, or rdump'd off one) cannot
    if edits and layout in ("parts", "multi"):
        raise Refused("--layout %s copies each image's games partition whole, and %d of these images are a "
                      "base card + edits folder, which has none: build them with --layout store"
                      % (layout, edits))
    if groups and layout in ("parts", "multi"):
        raise Refused("--layout %s cannot hold a group: its %d member(s) would each cost a full copy "
                      "of the image. The compact build (--layout store) stores what they share once."
                      % (layout, n_members))
    if layout == "auto":
        if groups or edits:
            return "store"
        return "multi" if n_extra >= 2 else "parts"
    return layout


STORE_META_SLACK = 0.02                    # what the store's own metadata may add to its content
STORE_HEADROOM = 64 << 20                  # ...and the room a content-sized store keeps
STORE_SIZES = ("content",) + tuple(STERN_SIZES)


def store_sectors_for_class(P, extra_geoms, primary, extras, subs, cls, work_sectors=None):
    """The biggest p3 (in sectors) that keeps a store card inside the Stern `cls` image size
    with p5 and p6 (and the deltas' work partition, when there is one) re-laid after it -
    found by building the plan, since the alignment of the EBR chain is the plan's own
    arithmetic."""
    total = STERN_SIZES[cls] // SECTOR
    _t3, s3, c3 = P.part(3)
    cnt = total - TAIL - s3 - sum(lc for (_e, _t, _s, lc) in P.logical) - ALIGN * (len(P.logical) + 2) - int(work_sectors or 0)
    cnt = max(c3, cnt - cnt % ALIGN)               # never below the primary's own p3 (an 8G class = the stock p3)

    def total_of(n):
        return Plan(P, extra_geoms, primary, extras, "store", multi_subdirs=subs, store_sectors=n,
                    work_sectors=work_sectors).total
    if total_of(c3) > total:
        # THE FLOOR IS THE PRIMARY'S OWN p3, so this class is out of the question
        # whatever the images share: `build` copies that filesystem verbatim and
        # grows it, and it cannot be shrunk.  A stock 8G card's p3 fills the 8G
        # class to the last sector, so anything else the layout needs - and the
        # deltas' work partition is the one thing that does (item 107) - puts the
        # card over.  The sentence has to name that, or it reads as a complaint
        # about the games partition's size and there is nothing to do about that
        # (C FB, PAD-135: the size strip said only "the size check failed").
        over = _gb((total_of(c3) - total) * SECTOR)
        raise Refused("--size %s: the primary's games partition alone (%s) does not leave room for the store"
                      % (cls, _gb(c3 * SECTOR))
                      + (" and the %s the deltas' work partition needs after it - over by %s, so this "
                         "content wants a bigger card" % (_gb(int(work_sectors) * SECTOR), over)
                         if work_sectors else " - over by %s" % over))
    while total_of(cnt) > total and cnt - ALIGN >= c3:
        cnt -= ALIGN
    while total_of(cnt + ALIGN) <= total:
        cnt += ALIGN
    return cnt


def store_class_for(P, extra_geoms, primary, extras, subs, need, work_sectors=None):
    """``(class, p3 sectors)`` of the smallest Stern image size a store card of these
    sources fits, `need` bytes of content and all - asked of the PLANNER, one class at
    a time, rather than estimated.

    IT USED TO BE AN ESTIMATE, and the estimate did not know the floor the planner
    enforces: p3 can never be smaller than the primary's own games partition, because
    `build` copies that filesystem verbatim and grows it.  A stock 8G card's p3 fills
    the 8G class to the last sector, so six 8G images that share almost everything -
    a unique-content total well under 8G - were sized to the 8G class by the estimate
    and then REFUSED by :func:`store_sectors_for_class`, which had just been handed a
    class its own arithmetic cannot lay out.  The app's size strip then said "the size
    check failed" and named no card size at all (C FB, PAD-135: six Beatles images).
    Walking the classes through the planner cannot disagree with the planner.
    """
    room = None                    # the biggest class that laid out, and the p3 it left
    refusal = None                 # ...or why even that one could not be laid out
    for cls in STERN_SIZES:
        try:
            cnt = store_sectors_for_class(P, extra_geoms, primary, extras, subs, cls, work_sectors)
        except Refused as exc:
            refusal = exc          # too small for the fixed partitions; a bigger one may not be
            continue
        if cnt * SECTOR >= need:
            return cls, cnt
        room = cnt
    if room is None:
        raise refusal
    raise Refused("the images' unique content needs %s of p3 and the biggest Stern image size (%s) "
                  "leaves %s" % (_gb(need), list(STERN_SIZES)[-1], _gb(room * SECTOR)))


def measure_sources(paths, cache_dir=None, progress=None):
    """The manifests of these sources' games trees, hashed (or taken from the cache) one after
    another.  A `progress` with a `step` (the tool's own meter) is told which image is being
    read before each one: the app's size strip shows the name and the percentage while the
    compact plan works - 20-30 s of silence for two images otherwise (David: "show the loading
    state in the size bar")."""
    mans = []
    for path in paths:
        if progress is not None and hasattr(progress, "step"):
            progress.step("measuring %s" % os.path.basename(path))
        mans.append(source_tree(path, cache_dir, progress)[0])
    return mans


def measure_total(paths):
    """The meter's budget for :func:`measure_sources`: the used bytes of every source's games
    partition - what hashing reads, near enough (the meter's finish makes up the difference,
    and a cached source adds nothing).  A source without a readable table or superblock counts
    nothing; the plan itself says what is wrong with it."""
    total = 0
    for path in paths:
        try:
            _t3, s3, _c3 = Geometry.from_file(path).part(3)
        except Exception:                                # noqa: BLE001 - not a card: nothing to budget
            continue
        total += _used_bytes_or_none(path, s3 * SECTOR) or 0
    return total


WORK_SLACK = 0.10                          # the work partition over its largest delta'd file...
WORK_HEADROOM = 32 << 20                   # ...plus ext4's own journal and metadata on a small filesystem


def work_sectors_for(mans, deltas):
    """The deltas' work partition, in sectors (item 107): the largest delta'd file plus a
    tenth plus the filesystem's own overhead, aligned; 0 when nothing is a delta.  One file
    at a time is rebuilt there (the booted tree's), so the largest is the whole need."""
    largest = 0
    for i, d in enumerate(deltas or []):
        tree = mans[i].tree if i < len(mans) else None
        for rel in d:
            if tree is not None and rel in tree.files:
                largest = max(largest, tree.files[rel].size)
    if not largest:
        return 0
    need = int(largest * (1 + WORK_SLACK)) + WORK_HEADROOM
    return align_up((need + SECTOR - 1) // SECTOR)


def make_store_plan(primary, extras, size_class=None, store_sectors=None, subdirs=None, cache_dir=None,
                    progress=None, work_sectors=None):
    """The Plan of a store card (item 95).  With `store_sectors` (a card that exists, or verify)
    nothing is read but the tables; otherwise every source's games tree is hashed (or taken
    from the cache) so the store can be sized by the UNION of the images' unique content: to
    the smallest Stern image size that holds it (the default), to `size_class`, or - 'content'
    - to just what it needs plus a small headroom.  The plan carries the manifests and the
    per-image unique bytes for the size rows.  Files that can be stored as deltas of an
    earlier image's (item 107) are found here too, and the plan then carries a p7 work
    partition sized for the largest of them."""
    P = Geometry.from_file(primary)
    XG = [Geometry.from_file(x) for x in extras]
    subs = list(subdirs) if subdirs else ["img%d" % (i + 1) for i in range(len(extras))]
    if store_sectors is not None:
        return Plan(P, XG, primary, list(extras), "store", multi_subdirs=subs, store_sectors=int(store_sectors),
                    work_sectors=work_sectors)
    ts = _treesync()
    mans = measure_sources([primary] + list(extras), cache_dir, progress)
    deltas = find_source_deltas([primary] + list(extras), mans, cache_dir, progress)
    work_sectors = work_sectors_for(mans, deltas) or None
    unique, shared = ts.dedup_costs(mans, deltas)
    _t3, s3, c3 = P.part(3)
    used3 = _used_bytes_or_none(primary, s3 * SECTOR)
    meta = max(0, used3 - mans[0].tree.bytes()) if used3 is not None else 0
    need = int((meta + sum(unique)) * (1 + STORE_META_SLACK)) + STORE_HEADROOM
    if size_class == "content":
        grow = int(sum(unique[1:]) * (1 + STORE_META_SLACK)) + STORE_HEADROOM
        cnt = c3 + align_up((grow + SECTOR - 1) // SECTOR)
    else:
        if size_class is not None and size_class not in STERN_SIZES:
            raise Refused("--size %r: one of %s" % (size_class, "/".join(STORE_SIZES)))

        def fit(need_, work_):
            if size_class is None:
                return store_class_for(P, XG, primary, list(extras), subs, need_, work_)
            cnt_ = store_sectors_for_class(P, XG, primary, list(extras), subs, size_class, work_)
            if cnt_ * SECTOR < need_:
                raise Refused("--size %s: the images' unique content needs %s of p3 and the class leaves %s"
                              % (size_class, _gb(need_), _gb(cnt_ * SECTOR)))
            return size_class, cnt_
        try:
            cls, cnt = fit(need, work_sectors)
            refused = None
        except Refused as exc:
            cls, cnt, refused = None, None, exc
        # PAD-1055: THE DELTAS' WORK PARTITION CAN COST A CARD SIZE.  The store can never be
        # smaller than the primary's own p3, and a stock 16G image's p3 fills the 16G class
        # to the last sector - so the p7 the deltas need puts the card over, though the same
        # files stored whole fit in that p3's free space with gigabytes to spare (an X-Men
        # stock card + a custom variant: 32G with deltas, 16G without).  Plan it both ways
        # and keep the deltas only when they do not make the card bigger (or refused).
        if work_sectors:
            whole = [{} for _m in mans]
            w_unique, w_shared = ts.dedup_costs(mans, whole)
            w_need = int((meta + sum(w_unique)) * (1 + STORE_META_SLACK)) + STORE_HEADROOM
            try:
                w_cls, w_cnt = fit(w_need, None)
            except Refused:
                w_cls = None
            order = list(STERN_SIZES)
            if w_cls is not None and (cls is None or order.index(w_cls) < order.index(cls)):
                saved = sum(w_unique) - sum(unique)
                say("deltas: skipped - the %s work partition they need %s; every file "
                    "stored whole (%s more in p3) fits %s"
                    % (_gb(work_sectors * SECTOR),
                       ("puts the card over %s" % size_class) if size_class else
                       ("needs a %s card" % cls) if cls else "puts the card past the biggest size",
                       _gb(saved), w_cls))
                deltas, work_sectors, unique, shared, need = whole, None, w_unique, w_shared, w_need
                cls, cnt, refused = w_cls, w_cnt, None
        if refused is not None:
            raise refused
    plan = Plan(P, XG, primary, list(extras), "store", multi_subdirs=subs, store_sectors=cnt, work_sectors=work_sectors)
    plan.manifests = mans
    plan.store_unique = unique
    plan.store_shared = shared
    plan.store_meta = meta
    plan.store_deltas = deltas
    return plan


class SourceChunks:
    """`chunks_of(i, rel)` over a list of source cards for treesync.find_deltas: each source's
    reader is opened once, on first use, and its inode map filled from the manifest (a cached
    manifest carries none).  Close it when the plan is done."""

    def __init__(self, paths, mans):
        self.paths, self.mans = list(paths), list(mans)
        self._open = {}

    def _reader(self, i):
        if i not in self._open:
            f, r = open_source(self.paths[i])
            tree = self.mans[i].tree
            if not tree.inodes:
                for rel, kind, ino, _node in r.iter_tree(2):
                    if kind == "file":
                        tree.inodes[rel] = ino
            self._open[i] = (f, r)
        return self._open[i][1]

    def __call__(self, i, rel):
        r = self._reader(i)
        node = r.read_inode(self.mans[i].tree.inodes[rel])
        for _off, data in r.read_file_chunks(node):
            yield data

    def close(self):
        for f, _r in self._open.values():
            f.close()
        self._open = {}


def find_source_deltas(paths, mans, cache_dir=None, progress=None):
    """Which files of each source can be stored as a delta of an earlier source's (item 107):
    treesync.find_deltas over the sources' own bytes.  Every compare is cached by the pair of
    digests, so a plan of sources seen before reads nothing.  -> one {rel: ...} per source."""
    ts = _treesync()
    # MKMULTICARD_NO_DELTAS=1 is the off switch: every file stored whole, as before item 107,
    # no work partition - the compact layout is still experimental, and a card built without
    # deltas is one an older tool can read
    if os.environ.get("MKMULTICARD_NO_DELTAS", "").strip() not in ("", "0"):
        say("deltas: off (MKMULTICARD_NO_DELTAS); every file is stored whole")
        return [{} for _m in mans]
    src = SourceChunks(paths, mans)
    # MKMULTICARD_DELTA_MIN=<bytes> lowers the size a file must have to be a delta (1 MiB):
    # the selftest's synthetic cards have a 1 MiB games partition, so nothing on them could
    # ever be one at the real minimum
    try:
        min_size = int(os.environ.get("MKMULTICARD_DELTA_MIN") or ts.DELTA_MIN_SIZE)
    except ValueError:
        min_size = ts.DELTA_MIN_SIZE

    def note(text):
        if progress is not None and hasattr(progress, "step"):
            progress.step(text)
        say(text)
    try:
        return ts.find_deltas(mans, src, cache_dir, progress, min_size=min_size, note=note)
    finally:
        src.close()


def make_plan(primary, extras, layout="auto", multi_sectors=None, multi_src=None, multi_subdirs=None,
              size_class=None, store_sectors=None, cache_dir=None, progress=None, groups=None, work_sectors=None):
    """The Plan for these images.  `size_class` ('8G'/'16G'/'32G', item 93's --size) fills the
    multi layout's p7 to the END of that Stern image size instead of its content-sized default,
    so later updates and added images have room without a re-layout; refused when the content
    does not fit the class.  The store layout (item 95) is sized by :func:`make_store_plan`."""
    if edits_set(primary) is not None:
        raise Refused("the primary (image 0) is copied onto the card partition by partition, so it must be a "
                      "whole card image; %s is a base card + edits folder - put it after the primary"
                      % _editsource().describe(primary))
    for x in extras:
        refuse_broken_pair(x)
    lay = resolve_layout(layout, len(extras), groups, edits=count_edits(extras))
    if lay == "store":
        return make_store_plan(primary, extras, size_class, store_sectors, multi_subdirs, cache_dir, progress,
                               work_sectors=work_sectors)
    if size_class == "content":
        size_class = None
    plan = Plan(Geometry.from_file(primary), [Geometry.from_file(x) for x in extras], primary, list(extras),
                lay, multi_sectors=multi_sectors, multi_subdirs=multi_subdirs, multi_src=multi_src)
    if size_class and lay == "multi" and multi_sectors is None:
        if size_class not in STERN_SIZES:
            raise Refused("--size %r: one of %s" % (size_class, "/".join(STERN_SIZES)))
        want = STERN_SIZES[size_class] // SECTOR - TAIL - plan.multi_part.start
        if want < plan.multi_part.count:
            raise Refused("--size %s: the images need %s of p7 and the class leaves %s"
                          % (size_class, _gb(plan.multi_part.count * SECTOR), _gb(max(0, want) * SECTOR)))
        plan = Plan(plan.primary_geom, plan.extra_geoms, primary, list(extras), lay, multi_sectors=want,
                    multi_subdirs=multi_subdirs or plan.multi_subdirs, multi_src=multi_src)
        plan.multi_each = multi_used_each(list(extras), plan.extra_geoms)
        plan.multi_used = sum(plan.multi_each)
    return plan


def check_reachable(plan, allow=False):
    """Refuse a layout the machine cannot boot from: more than one extra puts an image on p8,
    and the card's kernel exposes minors for p1..p7 only (CONFIG_MMC_BLOCK_MINORS=8).  With
    allow=True (--allow-unreachable) the layout is built anyway - the emulator mounts partitions
    by table offset and does not care - but the refusal is the default so a card is never burnt
    for a machine that will boot the primary and nothing else from it."""
    bad = plan.unreachable()
    if not bad or allow:
        return plan
    raise Refused(
        "%d extra images put %s on %s, and p%d is the last partition the card's kernel can open\n"
        "  (i.MX6 3.14, CONFIG_MMC_BLOCK_MINORS=8: mmcblk0 + p1..p7). The machine could never mount\n"
        "  %s; only ONE --extra fits this layout. A 3-image card needs a different layout - two\n"
        "  images inside one partition - which is a design follow-up. --allow-unreachable builds\n"
        "  it anyway (the emulator can run it; the machine cannot)."
        % (len(plan.images) - 1,
           ", ".join("image %d" % i for i, p in enumerate(plan.images) if p in bad),
           "/".join(DEVICE_FMT % p.num for p in bad), LAST_REACHABLE_PART,
           "/".join(DEVICE_FMT % p.num for p in bad)))


def mbr_entries(plan):
    """The 64 bytes at 0x1be: p1 p2 p3 verbatim, p4 = the grown extended container."""
    ents = [entry(p.ptype, p.start, p.count) for p in plan.prims] + [entry(0x0F, plan.ext_base, plan.ext_count)]
    return b"".join(ents)


def mbr_sector(plan, template=None):
    m = bytearray(template if template is not None else plan.primary_geom.mbr)
    m[0x1BE:0x1FE] = mbr_entries(plan)
    m[510:512] = b"\x55\xaa"
    return bytes(m)


def ebr_sector(plan, i):
    """The EBR sector of logical i (0 = p5): its own entry relative to the EBR, and the 0x05 link
    to the next EBR relative to the extended base (LBA = next EBR, count = through the next end)."""
    p = plan.logs[i]
    eb = bytearray(SECTOR)
    eb[0x1BE:0x1CE] = entry(p.ptype, p.start - p.ebr, p.count, chs_base=p.ebr)
    if i + 1 < len(plan.logs):
        nx = plan.logs[i + 1]
        nend = nx.start + nx.count - 1
        eb[0x1CE:0x1DE] = entry(0x05, nx.ebr - plan.ext_base, nend + 1 - nx.ebr, chs_base=plan.ext_base)
    eb[510:512] = b"\x55\xaa"
    return bytes(eb)


def _gb(n):
    return "%.2f GB" % (n / 1e9)


def _mb(n):
    """Media is megabytes, not gigabytes: _gb would print every file as 0.00 GB."""
    if n >= 1 << 20:
        return "%.2f MB" % (n / float(1 << 20))
    if n >= 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%d B" % n


def _used_bytes_or_none(path, offset):
    """The used bytes of the ext4 at `offset` in `path`, or None when there is no superblock
    there (a synthetic test card, an unreadable source)."""
    try:
        return ext_used_bytes(path, offset)[0]
    except Exception:                                    # noqa: BLE001 - any unreadable superblock
        return None


def image_costs(plan):
    """What each game costs on the finished card -> ([(index, device, bytes or None, source)],
    overhead bytes).  See :func:`plan_room` for the third number the strip needs.

    The unit is the USED bytes of each games tree whatever the layout (item 93: a partition's
    free space is ROOM FOR UPDATES, reported apart, not a cost of the game in it); a source
    whose superblock cannot be read (a synthetic card) falls back to its whole partition.  The
    overhead is everything the games and the room do not account for - boot, rootfs, /data,
    /dump and the filesystems' own metadata - so rows + room + overhead add up to the image
    size exactly."""
    devs = plan.devices()
    srcs = [plan.primary] + list(plan.extras)
    rows = []
    if plan.layout == "store":
        # every image costs the bytes only IT brings to the store (item 95); what the images
        # share is stored once and reported apart as `image-size shared`
        uniq = plan.store_unique
        for i, dev in enumerate(devs):
            rows.append((i, dev, uniq[i] if uniq is not None and i < len(uniq) else None,
                         srcs[i] if i < len(srcs) else None))
        room = plan_room(plan)
        return rows, plan.total_bytes - sum(n for _i, _d, n, _s in rows if n) - room
    if plan.multi_part is not None:
        p3 = plan.prims[2]
        used = _used_bytes_or_none(p3.src, p3.src_start * SECTOR) if p3.src else None
        rows.append((0, devs[0], p3.count * SECTOR if used is None else used, srcs[0]))
        each = plan.multi_each
        for i, sub in enumerate(plan.multi_subdirs):
            rows.append((i + 1, devs[i + 1] if i + 1 < len(devs) else sub,
                         each[i] if each is not None and i < len(each) else None,
                         srcs[i + 1] if i + 1 < len(srcs) else None))
    else:
        for i, part in enumerate(plan.images):
            used = _used_bytes_or_none(part.src, part.src_start * SECTOR) if part.src else None
            rows.append((i, devs[i] if i < len(devs) else device_name(part.num),
                         part.count * SECTOR if used is None else used, srcs[i] if i < len(srcs) else None))
    room = plan_room(plan)
    return rows, plan.total_bytes - sum(n for _i, _d, n, _s in rows if n) - room


def plan_room(plan):
    """The bytes free for in-place updates inside the games partitions the plan writes: each
    image partition's size minus its used bytes (0 for one whose superblock cannot be read),
    and the multi p7's slack over its trees."""
    room = 0
    if plan.layout == "store":
        p3 = plan.prims[2]
        if plan.store_unique is not None:
            return max(0, p3.count * SECTOR - sum(plan.store_unique) - (plan.store_meta or 0))
        used = _used_bytes_or_none(p3.src, p3.src_start * SECTOR) if p3.src else None
        return max(0, p3.count * SECTOR - used) if used is not None else 0
    if plan.multi_part is not None:
        p3 = plan.prims[2]
        used = _used_bytes_or_none(p3.src, p3.src_start * SECTOR) if p3.src else None
        room += max(0, p3.count * SECTOR - used) if used is not None else 0
        if plan.multi_used is not None:
            room += max(0, plan.multi_part.count * SECTOR - plan.multi_used)
        return room
    for part in plan.images:
        used = _used_bytes_or_none(part.src, part.src_start * SECTOR) if part.src else None
        room += max(0, part.count * SECTOR - used) if used is not None else 0
    return room


def print_plan(plan, media=None, groups=None):
    print("primary %s (%d bytes)" % (plan.primary, plan.primary_geom.size))
    for x, g in zip(plan.extras, plan.extra_geoms):
        print("extra   %s (%d bytes)" % (x, g.size))
    for w in plan.primary_geom.shape_issues():
        print("WARNING primary: " + w)
    for x, g in zip(plan.extras, plan.extra_geoms):
        for w in g.shape_issues():
            print("WARNING %s: %s" % (os.path.basename(x or "extra"), w))
    print("layout: %s" % plan.layout)
    print("%-4s %-4s %-12s %-12s %-12s %-16s %s" % ("part", "type", "start", "count", "end", "bytes", "source"))
    rows = [(p.num, p.ptype, p.start, p.count, "%s@%d" % (os.path.basename(p.src or "primary"), p.src_start))
            for p in plan.prims]
    rows.append((4, 0x0F, plan.ext_base, plan.ext_count, "(extended container)"))
    for p in plan.logs:
        if plan.multi_part is not None and p.num == plan.multi_part.num:
            src = "multi ext4: " + ", ".join("%s=%s" % (s, os.path.basename(x or "extra"))
                                            for s, x in zip(plan.multi_subdirs, plan.extras))
        else:
            src = "%s@%d" % (os.path.basename(p.src or "image"), p.src_start)
            if plan.work_part is not None and p.num == plan.work_part.num:
                src = "work partition: empty ext4 made at build, the deltas' rebuilt files at boot"
        rows.append((p.num, p.ptype, p.start, p.count, src))
    for n, t, st, cnt, src in rows:
        print("p%-3d 0x%02x %-12d %-12d %-12d %-16d %s" % (n, t, st, cnt, st + cnt - 1, cnt * SECTOR, src))
    for p in plan.logs:
        print("  EBR for p%d at LBA %d" % (p.num, p.ebr))
    if plan.multi_part is not None:
        mp = plan.multi_part
        used = ("sum of used bytes %s + %d%% + %d MiB" % (_gb(plan.multi_used), int(MULTI_SLACK * 100), MULTI_HEADROOM >> 20)
                if plan.multi_used is not None else "size read from the card")
        print("p%d (multi layout): %d trees %s, %d MiB (%s)" % (mp.num, len(plan.multi_subdirs), "/".join(plan.multi_subdirs),
                                                             mp.count * SECTOR >> 20, used))
    if plan.layout == "store":
        p3 = plan.prims[2]
        print("p3 (store layout): %d trees %s inside the primary's games partition, grown from %d to %d MiB%s"
              % (len(plan.trees), ", ".join(["/"] + plan.store_subdirs), (plan.store_src_count or 0) * SECTOR >> 20,
                 p3.count * SECTOR >> 20,
                 (", %s shared by content and stored once" % _gb(plan.store_shared))
                 if plan.store_shared is not None else ""))
        n_deltas = sum(len(d) for d in (plan.store_deltas or []))
        if n_deltas:
            saved = 0
            for i, d in enumerate(plan.store_deltas):
                tree = plan.manifests[i].tree if plan.manifests and i < len(plan.manifests) else None
                for rel, v in d.items():
                    if tree is not None and rel in tree.files:
                        saved += tree.files[rel].size - int(v.get("bytes", 0))
            print("p3 (store layout): %d file(s) stored as byte-range DELTAS of an earlier image's, %s saved"
                  % (n_deltas, _gb(saved)))
    note = plan.unreachable_note()
    print("images: " + ", ".join("%d=%s" % (i, d) for i, d in enumerate(plan.devices()))
          + ("  (%s)" % note if note else ""))
    # WHAT EACH GAME COSTS, in a line of its own.  The GUI draws its size preview off these
    # (a bar with a band per image, so a card that does not fit says which game to drop) and
    # they read the same way in a terminal.  The 'image-size' word is there so the parse
    # cannot pick up a row of the version table, which also starts with an index.
    costs, overhead = image_costs(plan)
    for i, dev, n, src in costs:
        print("image-size %d %s %s %s" % (i, dev, "?" if n is None else n,
                                          os.path.basename(src or "") or "(no source)"))
    # room for updates (item 93): what an in-place `update` can write before the card needs a
    # rebuild - the games partitions' free space.  A word where the index goes, so an older
    # reader of these rows cannot mistake it for an image.
    print("image-size free %d room for updates in the games partitions" % plan_room(plan))
    if plan.layout == "store":
        # what the images have in common and the store holds once (item 95) - NOT on the card,
        # which is the point; a word where the index goes, like the free row
        print("image-size shared %d stored once, shared by content" % (plan.store_shared or 0))
    print("image-size overhead %d boot + rootfs + data + dump + metadata" % max(0, overhead))
    # WHICH IMAGES ARE ONE CARD (item 106).  A word where the index goes, on the same rule
    # as the free and shared rows, so a reader of the image-size rows cannot mistake one of
    # these for an image.  The members already have their own per-tree size rows above;
    # this says which of them the player will only ever see as a single card.
    for gi, g in enumerate(groups or []):
        print("image-group %d %d %d %s" % (gi, g["members"][0], g["members"][-1], g["title"]))
    # WHAT THE MENU COSTS, per card (item 105).  The games' bytes are the whole
    # story on a 4-image card; from 5 up the menu's own art and clips are the
    # thing that runs out first, and they come out of a flat 96 MB in p2 that
    # nothing else on this page mentions.  Same 'media-size' word-where-the-
    # index-goes convention as the rows above, so a reader of either cannot
    # mistake one for the other.
    if media is not None:
        rows, shared = media["costs"], media["shared"]
        for i, b, big, bb in sorted(rows):
            print("media-size %d %d %s" % (i, b, ("%s %d" % (big, bb)) if big else "(no media)"))
        print("media-size shared %d menu-wide move + confirm sounds" % shared)
        print("media-size share %d what one image may spend (%d images, %d byte budget)"
              % (media_share(len(rows), shared), len(rows), MEDIA_BUDGET))
        print("media-size total %d of the %d byte budget" % (media["total"], MEDIA_BUDGET))
    print("image: %d sectors = %d bytes (%s)" % (plan.total, plan.total_bytes, _gb(plan.total_bytes)))
    for k, spare in plan.fits().items():
        print("  fits Stern %-3s image size %d: %s (spare %d)%s" % (k, STERN_SIZES[k], "YES" if spare >= 0 else "NO", spare,
                                                                 (" - " + note) if note else ""))
    if note:
        print("WARNING: %s - the card's kernel exposes p1..p7 only (CONFIG_MMC_BLOCK_MINORS=8); "
              "the machine boots the primary from such a card and nothing else" % note)


# ============================================================================= the hook
def hook_game_script(text):
    """Insert HOOK_LINES into Stern's /etc/init.d/game right after 'pkill boot_display ' and
    before 'if [ -f $GAMES_PATH/game ]; then'.  Idempotent: an already hooked script comes out
    the same.  Anything unexpected about the anchors raises Refused - never a guess."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    text = strip_hook(text)
    lines = text.split("\n")
    pk = [k for k, l in enumerate(lines) if l == PKILL_LINE]
    if len(pk) != 1:
        raise Refused("game script: expected exactly one %r line, found %d" % (PKILL_LINE, len(pk)))
    iff = [k for k, l in enumerate(lines) if l == IF_LINE]
    if len(iff) != 1:
        raise Refused("game script: expected exactly one %r line, found %d" % (IF_LINE, len(iff)))
    i, j = pk[0], iff[0]
    if not (i < j <= i + 2) or any(l.strip() for l in lines[i + 1:j]):
        raise Refused("game script: %r (line %d) is not directly before %r (line %d)" % (PKILL_LINE, i + 1, IF_LINE, j + 1))
    lines[i + 1:i + 1] = HOOK_LINES
    return "\n".join(lines)


def strip_hook(text):
    """Remove one HOOK_LINES block if present (the inverse of hook_game_script)."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    lines = text.split("\n")
    n = len(HOOK_LINES)
    for k in range(len(lines) - n + 1):
        if lines[k:k + n] == HOOK_LINES:
            del lines[k:k + n]
            return "\n".join(lines)
    return text


def has_hook(text):
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    return strip_hook(text) != text


# ============================================================================= images.conf
def test_parts(t):
    """A test item as the code passes it - a name, or (file, label[, kind[, sound]]) -
    -> (file, label, kind or None, sound or None)."""
    if isinstance(t, str):
        return t, "", None, None
    t = tuple(t) + (None,) * 4
    return t[0], t[1] or "", t[2] or None, t[3] or None


def conf_test_lines(tests):
    """[(file, label[, kind[, sound]])] -> the `test=<file>|<label>` lines (PAD-1279), or
    `test_<kind>=` for a TEST CARD's own lists, refusing what the selector would drop: more
    than TEST_MAX, a name that is not a flat media name, a label with a '|' or a line break
    or longer than the selector keeps, a kind it has no list for."""
    tests = list(tests or [])
    if len(tests) > TEST_MAX:
        raise Refused("images.conf: %d test pictures; the menu takes at most %d" % (len(tests), TEST_MAX))
    out = []
    for k, t in enumerate(tests):
        name, label, kind, _sound = test_parts(t)
        if kind is not None and kind not in TEST_KINDS:
            raise Refused("images.conf: test item %d's kind %r is not one of %s" % (k, kind, ", ".join(TEST_KINDS)))
        name = _media_name_ok(name, "test picture %d" % k)
        if not name:
            raise Refused("images.conf: test picture %d names no file" % k)
        label = (label or "").strip()
        if "|" in label or "\n" in label or "\r" in label or len(label.encode("utf-8")) > TEST_LABEL_MAX:
            raise Refused("images.conf: test picture %d's label %r: one line, at most %d bytes, no '|'"
                          % (k, label[:40], TEST_LABEL_MAX))
        key = "test_%s" % kind if kind else "test"
        out.append("%s=%s|%s" % (key, name, label) if label else "%s=%s" % (key, name))
    return out


def check_test_entry(entry):
    """None, or the TEST CARD entry's (title, subtitle) - each one line, no '|'."""
    if not entry:
        return None
    title, sub = (tuple(entry) + ("", ""))[:2]
    title = (title or "").strip() or TEST_ENTRY_TITLE
    sub = (sub or "").strip()
    for s in (title, sub):
        if "|" in s or "\n" in s or "\r" in s:
            raise Refused("images.conf: the TEST CARD entry's title/subtitle %r may not contain '|' or a "
                          "newline" % s)
    return (title, sub)


def test_entry_wanted(a, existing):
    """Is the TEST CARD entry on the card once this run is done?  --test-entry puts it on,
    --no-test-entry takes it off, neither keeps what the card's images.conf (`existing`, parsed)
    has - the rule conf_for_plan applies to the menu line, so the files follow the line."""
    if getattr(a, "test_entry", False):
        return True
    if getattr(a, "no_test_entry", False):
        return False
    return bool((existing or {}).get("test_entry"))


def _test_entry_dir(card):
    """(debugfs ref of the card's p3, its free bytes, {name: bytes} already in /games/<TEST_ENTRY_SUBDIR>
    or None when there is no such folder)."""
    geom = Geometry.from_file(card)
    t3, s3, c3 = geom.part(3)
    if t3 != 0x83:
        raise Refused("%s: p3 is type 0x%02x, not the games partition" % (card, t3))
    ref = fs_ref(card, s3 * SECTOR)
    used, total = ext_used_bytes(card, s3 * SECTOR)
    d = "/" + TEST_ENTRY_SUBDIR
    have = None
    if debugfs_exists(ref, d):
        have = {ent[4]: ent[5] for ent in debugfs_ls(ref, d) if ent[4] not in (".", "..")}
    return ref, total - used, have


def check_test_entry_room(card, test_files):
    """Refuse when the TEST CARD entry's files do not fit p3 - what is in /games/<TEST_ENTRY_SUBDIR>
    now is given back first.  `update` asks before it writes anything, so a card is never left
    half updated for want of room."""
    need_tools("debugfs")
    _ref, free, have = _test_entry_dir(card)
    want = sum(os.path.getsize(p) for p in test_files.values())
    room = free + sum((have or {}).values())
    if test_files and want + TEST_ENTRY_HEADROOM > room:
        raise Refused("the TEST CARD entry's files are %s; the games partition has %s free"
                      % (_gb(want), _gb(room)))
    return want


def put_test_entry_files(card, test_files):
    """THE TEST CARD ENTRY's files into /games/<TEST_ENTRY_SUBDIR> on the card's p3 (the primary's
    games partition): the folder is emptied first, so an inject leaves exactly these.  Refused
    when p3 has no room - a whole card of video is the user's to size, not this writer's.
    An empty `test_files` (the entry taken off) empties the folder and makes none."""
    need_tools("debugfs", "e2fsck")
    want = check_test_entry_room(card, test_files)
    ref, _free, have = _test_entry_dir(card)
    if have is None and not test_files:
        return
    d = "/" + TEST_ENTRY_SUBDIR
    cmds = ["rm %s" % dq(d + "/" + nm) for nm in sorted(have or {})]
    if have is None:
        cmds.append("mkdir %s" % dq(d))
        cmds += ["sif %s %s" % (dq(d), f) for f in ("mode 040755", "uid 0", "gid 0")]
    for nm, src in sorted(test_files.items()):
        cmds.append("write %s %s" % (dq(src), dq(d + "/" + nm)))
        cmds += ["sif %s %s" % (dq(d + "/" + nm), f) for f in ("mode 0100644", "uid 0", "gid 0")]
    if not cmds:
        return
    debugfs_write_script(ref, cmds)
    rc, txt = e2fsck(ref)
    if rc not in (0, 1):
        raise Refused("p3 after the TEST CARD files: e2fsck says\n%s" % txt.strip())
    if test_files:
        say("TEST CARD entry: %d file%s in /games/%s (%s)" % (len(test_files), "" if len(test_files) == 1 else "s",
                                                             TEST_ENTRY_SUBDIR, _gb(want)))
    else:
        say("TEST CARD entry off: /games/%s emptied (%d file%s)" % (TEST_ENTRY_SUBDIR, len(have or {}),
                                                                   "" if len(have or {}) == 1 else "s"))


def _media_name_ok(name, what):
    """A media file name as it goes into a conf field: flat, ^[A-Za-z0-9._-]+$ (so never a '|',
    a ':' or a '/'), or empty."""
    if name and not MEDIA_NAME_RE.match(name):
        raise Refused("images.conf: %s %r is not a plain media file name (^[A-Za-z0-9._-]+$; no '|', ':' or '/')"
                      % (what, name))
    return name or ""


def _conf_text(key, text):
    """One of the conf's FREE-TEXT values (``heading=``, ``countdown_word=``), validated:
    text on ONE line, at most CONF_STR_MAX bytes of it.  '' is allowed and is a choice -
    no heading at all, or a countdown with no word in front of the title.

    A '|' is fine here - these keys are not pipe-separated lines - but a newline would end
    the key and turn the rest of somebody's words into an unknown key, which is exactly
    the kind of thing this file is refused for rather than half-written."""
    s = "" if text is None else str(text)
    if "\n" in s or "\r" in s:
        raise Refused("images.conf: %s=%r may not contain a newline" % (key, s))
    if len(s.encode("utf-8")) > CONF_STR_MAX:
        raise Refused("images.conf: %s= is %d bytes; the selector reads at most %d"
                      % (key, len(s.encode("utf-8")), CONF_STR_MAX))
    return s


def conf_heading(text):
    """A ``heading=`` value for images.conf - the line across the top of the menu, or ''
    for no heading at all.  See :func:`_conf_text`."""
    return _conf_text("heading", text)


def conf_footer(text):
    """A ``footer=`` value for images.conf - the INSTRUCTIONS line under the cards,
    the one naming the buttons, or '' for no such line at all (PAD-190 round 2).
    Same rules as the heading: see :func:`_conf_text`.

    NOTE the three answers this key has, which is why the caller passes None as well
    as text: no key at all = the selector's own wording, which is the ONLY form that
    follows the buttons a machine actually has (a lockdown-bar Action button is named
    only where one is wired); text = that text on every machine; '' = no line."""
    return _conf_text("footer", text)


def conf_countdown_word(text):
    """A ``countdown_word=`` value for images.conf - the first word of the countdown line
    ("starting <title> in 9 s"), or '' for no word in front of the title (PAD-190).  Same
    rules as the heading: see :func:`_conf_text`."""
    return _conf_text("countdown_word", text)


def _int_range(val, key, lo, hi):
    try:
        v = int(val)
    except (TypeError, ValueError):
        raise Refused("images.conf: bad %s=%r" % (key, val))
    if not (lo <= v <= hi):
        raise Refused("images.conf: %s=%d is outside %d..%d" % (key, v, lo, hi))
    return v


#: EDITIONS, NO MENU (PAD-495; images.conf edition=<store>|<key>|<n>): every image is an edition
#: of one game, in order, and the game's own EDITION setting (values 1..n, which each edition's
#: Write put in its operator menu - plugins/stern/editions.py) picks the one that boots at the
#: next power-up, read off the same /data/nv/<title>/NVM mirror as the machine's volume.  The
#: menu never shows.  The first selector that reads the key:
SELECTOR_EDITION_VERSION = (3, 2)
#: Simon (2026-12-03): EDITION as a shared setting of PAD's (images.conf edition=pad|edition|<n>|<default>) - the boot
#: program reads the pick from /dump/pad_settings.state (the runtime's settings file) instead of the game's NVM mirror,
#: so it takes no spare row of its own. The first selector that reads it:
SELECTOR_EDITION_PAD_VERSION = (3, 3)
#: the store word of that kind
EDITION_PAD_STORE = "pad"


def check_edition(ed, nimages=None):
    """The edition contract for images.conf, validated: None, or {"store": str, "key": 40 hex,
    "values": n} with n == the image count when that is given."""
    if ed is None:
        return None
    if not isinstance(ed, dict):
        raise Refused("edition must be a dict with store/key/values, not %r" % (ed,))
    if str(ed.get("store") or "").strip() == EDITION_PAD_STORE:
        # Simon (2026-12-03): the runtime's settings file, the setting's key, the editions, the one booted when the
        # file has no value for it yet
        key = str(ed.get("key") or "").strip()
        if not re.match(r"^[a-z_]{1,40}$", key):
            raise Refused("edition: the setting's key must be a short word, not %r" % key)
        values = _int_range(ed.get("values"), "edition values", 2, MAX_IMAGES)
        if nimages is not None and values != nimages:
            raise Refused("edition: the game's EDITION offers %d editions and the card has %d images; "
                          "every image is one edition, in order" % (values, nimages))
        default = _int_range(ed.get("default") or 1, "edition default", 1, values)
        return dict(store=EDITION_PAD_STORE, key=key, values=values, default=default)
    store = str(ed.get("store") or "").strip()
    if not store or "|" in store or "\n" in store:
        raise Refused("edition: the store %r is empty or holds '|' or a newline" % store)
    key = str(ed.get("key") or "").strip().lower()
    if not re.match(r"^[0-9a-f]{40}$", key):
        raise Refused("edition: the key must be 40 hex digits (SHA1 of the caption), not %r" % key)
    values = _int_range(ed.get("values"), "edition values", 2, MAX_IMAGES)
    if nimages is not None and values != nimages:
        raise Refused("edition: the game's EDITION offers %d editions and the card has %d images; "
                      "every image is one edition, in order" % (values, nimages))
    return dict(store=store, key=key, values=values)


def check_machine_volume(mv):
    """The machine_volume contract for images.conf, validated: None, or {"store": str|None,
    "key": 40 hex, "default": 0-63|None} (extra keys - title, notes - are kept as given)."""
    if not mv:
        return None
    if not isinstance(mv, dict):
        raise Refused("machine_volume must be a dict with store/key/default, not %r" % (mv,))
    out = dict(mv)
    store = out.get("store") or None
    if store and ("|" in store or "\n" in store):
        raise Refused("machine_volume: the store %r may not contain '|' or a newline" % store)
    key = str(out.get("key") or MACHINE_VOLUME_KEY).lower()
    if not re.fullmatch(r"[0-9a-f]{40}", key):
        raise Refused("machine_volume: the key must be 40 hex digits (SHA1 of the caption), not %r" % key)
    default = out.get("default")
    out.update(store=store, key=key,
               default=None if default in (None, "") else _int_range(default, "machine_volume default", 0, 63))
    return out


#: HOW A RANDOM CARD PICKS (item 106), written into the member spec as a word
#: and a colon: `group=+shuffle:1-2|...`.  `not-last` is what every card built
#: before there was a choice does, so it is the default a conf with no word
#: reads as - the tab writes the word out either way, so the menu says what it
#: does.
ROLL_MODES = ("not-last", "any", "shuffle")
ROLL_DEFAULT = "not-last"


def check_roll(word):
    """One of ROLL_MODES, or the default for '' / None."""
    w = (word or "").strip().lower() or ROLL_DEFAULT
    if w not in ROLL_MODES:
        raise Refused("images.conf: a random card picks %s, not %r"
                      % (" / ".join(ROLL_MODES), word))
    return w


def split_roll_spec(spec):
    """`shuffle:1-2` -> ('shuffle', '1-2'); `1-2` -> (ROLL_DEFAULT, '1-2')."""
    word, sep, rest = (spec or "").partition(":")
    if not sep:
        return ROLL_DEFAULT, spec or ""
    return check_roll(word), rest


def parse_member_spec(spec):
    """'3-5' or '3,5,7-9' -> [3, 4, 5] / [3, 5, 7, 8, 9].  Range ends are inclusive.

    STRICTER THAN THE SELECTOR ON PURPOSE.  conf.c drops a member it cannot read and
    logs it, because a mistyped conf must never stop a pinball machine booting; a
    BUILDER has no such excuse - it is being asked to write the file, and refusing is
    the only way the person writing it finds out."""
    out = []
    for tok in spec.split(","):
        tok = tok.strip()
        if not tok:
            continue
        lo_s, dash, hi_s = tok.partition("-")
        try:
            lo = int(lo_s)
            hi = int(hi_s) if dash else lo
        except ValueError:
            raise Refused("images.conf: group members %r: %r is not a number or a range" % (spec, tok))
        if hi < lo:
            raise Refused("images.conf: group range %r runs backwards" % tok)
        out.extend(range(lo, hi + 1))
    return out


def check_groups(groups, nimages):
    """Normalise and check the group rows of an images.conf, sorted by where they sit.

    A group is ``{'title', 'subtitle', 'media': (art, anim, music, confirm), 'members': [int],
    'keep': bool, 'pos': int}``.  The members must be a CONTIGUOUS run of two or more images -
    the selector accepts a scattered list, but a builder lays the trees out itself and a run is
    what it produces, so anything else here means the caller has miscounted rather than meant it.

    ``keep`` means the members ALSO keep their own cards, which is what lets one card offer
    "surprise me" beside the very builds it rolls between.  ``pos`` is the image index the
    group's line sits before, and therefore where its card sits in the menu: it defaults to the
    first member (a consuming group's card stands in their place) and is free for a keeping one,
    whose card is a card of its own and can go anywhere - including before image 0."""
    out = []
    if len(groups or []) > MAX_GROUPS:
        raise Refused("images.conf: %d groups; at most %d" % (len(groups), MAX_GROUPS))
    owner = {}
    for g in (groups or []):
        members = list(g.get("members") or [])
        keep = bool(g.get("keep"))
        title = g.get("title") or ""
        subtitle = g.get("subtitle") or ""
        media = tuple(g.get("media") or MEDIA_ROW)
        if len(media) < len(MEDIA_ROW):
            media = media + ("",) * (len(MEDIA_ROW) - len(media))
        if len(media) != len(MEDIA_ROW):
            raise Refused("images.conf: a group media row is (art, anim, music, confirm), got %r" % (media,))
        media = tuple(_media_name_ok(x or "", what) for x, what in zip(media, MEDIA_FIELDS))
        roll = check_roll(g.get("roll"))
        for t in (title, subtitle):
            if "|" in t or "\n" in t or "\r" in t:
                raise Refused("images.conf: group title/subtitle %r may not contain '|' or a newline" % t)
        if len(members) < 2:
            raise Refused("images.conf: group %r has %d member(s); a group needs at least 2 "
                          "(one image is a plain card)" % (title, len(members)))
        for m in members:
            if not (0 <= m < nimages):
                raise Refused("images.conf: group %r names image %d, which is not one of the %d "
                              "image lines" % (title, m, nimages))
            if m == 0 and not keep:
                # a CONSUMING group would take the primary's own card away, and the
                # primary is what the machine boots when the menu is not honoured
                raise Refused("images.conf: group %r names image 0 and hides its members; the "
                              "primary must keep a card of its own (a keeping group may "
                              "include it)" % title)
            if m in owner:
                raise Refused("images.conf: image %d is in group %r and group %r; an image belongs "
                              "to one card" % (m, owner[m], title))
            owner[m] = title
        run = list(range(min(members), max(members) + 1))
        if sorted(members) != run:
            raise Refused("images.conf: group %r names images %s, which is not one run; a group's "
                          "members must be consecutive" % (title, ",".join(str(m) for m in members)))
        pos = g.get("pos")
        pos = run[0] if pos is None else int(pos)
        if not (0 <= pos <= nimages):
            raise Refused("images.conf: group %r sits before image %d, which is not a place in a "
                          "menu of %d image(s)" % (title, pos, nimages))
        if not keep and pos != run[0]:
            # its card stands IN THEIR PLACE, so it cannot stand anywhere else
            raise Refused("images.conf: group %r hides its members, so its card belongs where "
                          "they were (image %d), not before image %d" % (title, run[0], pos))
        out.append({"title": title, "subtitle": subtitle, "media": media, "members": run,
                    "keep": keep, "pos": pos, "roll": roll})
    out.sort(key=lambda g: (g["pos"], g["members"][0]))
    # NOT UNDER `if groups`: a card with no group at all still has a card cap, and
    # this is the only place that counts them. An early return here let 17 plain
    # images through, which the selector would then refuse on the machine.
    # a KEEPING group's members still have cards of their own, so only a consuming
    # one takes any away
    hidden = sum(len(g["members"]) for g in out if not g["keep"])
    ncards = nimages - hidden + len(out)
    if ncards > MAX_CARDS:
        raise Refused("images.conf: %d cards (%d images in %d group(s)); the menu takes at most %d"
                      % (ncards, nimages, len(out), MAX_CARDS))
    return out


def render_images_conf(devices, titles=None, subtitles=None, default=0, timeout=15, font=None,
                       media=None, sound_move=None, sound_confirm=None, volume=None, mixer_volume=None,
                       media_dir=None, theme=None, colors=None, machine_volume=None, debug_log=False,
                       groups=None, default_card=None, heading=None, text_size=None,
                       counter=None, countdown_word=None, footer=None, scores=None,
                       colours=None, settings=None, edition=None, hiscores=None, tests=None,
                       testcard=False, back_hold=None, test_dir=None, boot_menu=None, flip_guard=None,
                       test_entry=None, menu_rows=None, start_wire=None, action=None, backdrop=None, soundtrack=None):
    """images.conf text.  v2 (item 90 media): `media` is one (art, anim, music, confirm) per image
    (names relative to the media dir, '' = none; a 3-tuple without the confirm is accepted).  The
    line is written only as wide as it needs to be: 7 fields when any image names a confirm of its
    own, 6 when some other media is set, else the 3-field form every older selector reads.  The
    global keys follow.  `theme` (a built-in's name or 'custom') and `colors` ({role: RRGGBB}) are
    the menu's colours (see THEMES_JSON); neither is written when not given.  `heading` is the line
    across the top of the menu (None = the selector's own SELECT GAME CODE, '' = no line at all).
    `text_size` is 'uniform' or 'per-card' (None = no key, which the selector reads as uniform).
    `counter` is 'on' or 'off' - whether the "<  N / M  >" line under a carousel's cards is drawn
    (None = no key, which the selector reads as on) - and `countdown_word` is the first word of the
    countdown line (None = the selector's own 'starting', '' = no word in front of the title).
    `footer` is the INSTRUCTIONS line under the cards, the one naming the buttons (None = the
    selector's own wording, which follows the buttons the machine has; '' = no such line at all).
    `debug_log` writes `log=CARD_LOG` (the selector's diagnostics on the card - a development build
    only).  `colours` is {image index: {"name", "gamma", "gain", "lift", "saturation"}}, the colour
    profile each image's game was BUILT with in the shape the menu can adjust (PAD-307,
    :func:`tree_colour`): one `color_profile=` line each, which is what puts the SETTINGS tile in
    the menu; `settings` ('on' / 'off', None = no key) is the tile's own switch.  `edition`
    (PAD-495, :func:`check_edition`) makes the card one of EDITIONS: no menu, the game's EDITION
    setting picks the image; it takes no group and no image with high scores of its own.
    `tests` (PAD-1279, :func:`conf_test_lines`) is [(media file, label)]: the card's own test
    pictures, one `test=` line each, which also puts the SETTINGS tile in the menu.
    `start_wire` ("<node>.<bit>") and `action` ("off") are the cabinet's START and Action buttons
    (PAD-2217, :func:`cabinet_keys`); None writes no key, which is node 1 bit 11 and an Action
    button."""
    devices = list(devices)
    if not devices:
        raise Refused("images.conf: no images")
    if len(devices) > MAX_IMAGES:
        raise Refused("images.conf: %d images; the selector takes at most %d" % (len(devices), MAX_IMAGES))
    for d in devices:
        parse_device(d)
    titles = list(titles or [])
    subtitles = list(subtitles or [])
    media = [tuple(m) if m else MEDIA_ROW for m in (media or [])]
    # a caller from before the per-image confirm passes 3-tuples; widen them rather than refuse
    media = [m + ("",) * (len(MEDIA_ROW) - len(m)) if len(m) < len(MEDIA_ROW) else m
             for m in media]
    if len(titles) > len(devices) or len(subtitles) > len(devices) or len(media) > len(devices):
        raise Refused("images.conf: %d titles / %d subtitles / %d media rows for %d images"
                      % (len(titles), len(subtitles), len(media), len(devices)))
    titles += ["image %d" % i for i in range(len(titles), len(devices))]
    subtitles += [""] * (len(devices) - len(subtitles))
    media += [MEDIA_ROW] * (len(devices) - len(media))
    for s in titles + subtitles:
        if "|" in s or "\n" in s or "\r" in s:
            raise Refused("images.conf: title/subtitle %r may not contain '|' or a newline" % s)
    rows = []
    for m in media:
        if len(m) != len(MEDIA_ROW):
            raise Refused("images.conf: a media row is (art, anim, music, confirm), got %r" % (m,))
        rows.append(tuple(_media_name_ok(x or "", what) for x, what in zip(m, MEDIA_FIELDS)))
    backdrop = _media_name_ok(backdrop or "", "backdrop")
    soundtrack = _media_name_ok(soundtrack or "", "soundtrack")
    sound_move = _media_name_ok(sound_move or "", "sound_move")
    sound_confirm = _media_name_ok(sound_confirm or "", "sound_confirm")
    # THE TEST CARD ENTRY (`test_entry` = (title, subtitle)) is the last image line, so
    # default= may name it: "default to the test card on first boot" (Simon, 2026-11-23)
    test_entry = check_test_entry(test_entry)
    nlines = len(devices) + (1 if test_entry else 0)
    if nlines > MAX_IMAGES:
        raise Refused("images.conf: %d images and the TEST CARD entry; the selector takes at most %d lines"
                      % (len(devices), MAX_IMAGES))
    if not (0 <= int(default) < nlines):
        raise Refused("images.conf: default=%s is not an image index (0..%d)" % (default, nlines - 1))
    if int(timeout) < 0:
        raise Refused("images.conf: timeout must be >= 0")
    # PAD-1309: seconds BACK held in a game restarts into the menu (0 = off); None = no key,
    # which the selector reads as its own 3 s, so a card that never asked is what it was
    if back_hold is not None:
        back_hold = _int_range(back_hold, "back_hold", 0, BACK_HOLD_MAX)
    # boot_menu= / flip_guard= (Simon, 2026-11-22): None = no key, the selector's own 'menu' and padmenu's 60 s
    if boot_menu is not None and boot_menu not in BOOT_MENUS:
        raise Refused("images.conf: boot_menu must be one of %s, not %r" % (", ".join(BOOT_MENUS), boot_menu))
    if flip_guard is not None:
        flip_guard = _int_range(flip_guard, "flip_guard", 0, FLIP_GUARD_MAX)
    if volume is not None:
        volume = _int_range(volume, "volume", 0, 100)
    machine_volume = check_machine_volume(machine_volume)
    if mixer_volume is not None:
        mixer_volume = _int_range(mixer_volume, "mixer_volume", 0, 63)
    if media_dir and ("|" in media_dir or "\n" in media_dir):
        raise Refused("images.conf: media=%r may not contain '|' or a newline" % media_dir)
    theme = check_theme(theme)
    colors = check_colors(colors)
    groups = check_groups(groups, len(devices))
    if default_card is not None:
        ncards = len(devices) - sum(len(g["members"]) for g in groups if not g["keep"]) + len(groups)
        if not (0 <= int(default_card) < ncards):
            raise Refused("images.conf: default_card=%s is not a card index (0..%d)"
                          % (default_card, ncards - 1))
    any_media = any(any(r) for r in rows) or any(any(g["media"]) for g in groups)
    # the seventh field is written only when some image has a confirm sound of its own, so a menu
    # where every image uses the menu-wide sound reads exactly as it did before this existed
    width = 4 if (any(r[3] for r in rows) or any(g["media"][3] for g in groups)) \
        else (3 if any_media else 0)
    out = ["# images.conf - codeselect, the boot-time code selector (item 90); written by mkmulticard.py",
           "# image=<device>|<title>|<subtitle>[|<art>|<anim>|<music>[|<confirm>]]   index = order (0-based);",
           "# media names are relative to media= (default /usr/local/codeselect/media); <confirm> is that",
           "# image's own confirm sound and an empty one falls back to sound_confirm=; default = highlight",
           "# when no last choice; timeout = seconds before the highlighted image boots by itself (0 = for ever)"]
    if groups:
        out.append("# group=<first>-<last>|<title>|<subtitle>[|<art>|<anim>|<music>[|<confirm>]]   several")
        out.append("# images shown as ONE card, which boots one of them at every power-up.  The card sits")
        out.append("# in the menu where the line sits.  Members stay ordinary image= lines; a leading '+'")
        out.append("# keeps THEIR cards too, so one card can offer \"surprise me\" beside the very builds")
        out.append("# it rolls between.  How it picks is a word before the range: not-last (never the one")
        out.append("# it booted last - the default), any (the dice, repeats and all), shuffle (every member")
        out.append("# once before any of them comes round again).")
    # A GROUP LINE GOES BEFORE ITS FIRST MEMBER, which is what puts its card where the
    # builder meant it: conf.c lays the cards out in line order, so a line written after
    # every image would put the card at the END of the menu instead.
    def group_line(g):
        # HOW IT PICKS goes in the spec, after the '+' and before the range, so
        # one card is still one line.  The default is left out, which keeps a
        # card that does not care byte for byte what it always was.
        roll = "" if g.get("roll", ROLL_DEFAULT) == ROLL_DEFAULT else g["roll"] + ":"
        return ("group=%s%s%d-%d|%s|%s"
                % ("+" if g["keep"] else "", roll,
                   g["members"][0], g["members"][-1], g["title"], g["subtitle"])
                + "".join("|" + x for x in g["media"][:width]))

    at = {}
    for g in groups:
        at.setdefault(g["pos"], []).append(g)
    for i, (d, t, s, r) in enumerate(zip(devices, titles, subtitles, rows)):
        for g in at.get(i, ()):
            out.append(group_line(g))
        out.append("image=%s|%s|%s" % (d, t, s) + "".join("|" + x for x in r[:width]))
    # a group whose place is past the last image: its card is the last one
    for g in at.get(len(devices), ()):
        out.append(group_line(g))
    if test_entry:
        out.append("image=%s|%s|%s" % (TEST_ENTRY_DEVICE, test_entry[0], test_entry[1]))
    out.append("default=%d" % int(default))
    if default_card is not None:
        # THE ONLY WAY TO NAME A KEEPING GROUP'S CARD: once its members keep cards of
        # their own, no image index resolves to the group
        out.append("default_card=%d" % int(default_card))
    out.append("timeout=%d" % int(timeout))
    if back_hold is not None:
        out.append("back_hold=%d" % back_hold)
    if boot_menu is not None:
        out.append("boot_menu=%s" % boot_menu)
    if flip_guard is not None:
        out.append("flip_guard=%d" % flip_guard)
    if menu_rows:                                       # Simon: the service menus may change the boot menu
        out.append("menu_rows=on")
    # THE CABINET'S BUTTONS (PAD-2217): only for a title whose START is not at node 1 bit 11 or
    # that has no Action button, so every other card is byte for byte what it was
    if start_wire is not None:
        node, _dot, bit = str(start_wire).partition(".")
        if node not in ("1", "8") or not bit.isdigit() or not 0 <= int(bit) <= 63:
            raise Refused("images.conf: start_wire=%r is not <1|8>.<0-63>" % (start_wire,))
        out.append("start_wire=%s.%d" % (node, int(bit)))
    if action is not None:
        if action not in ("on", "off"):
            raise Refused("images.conf: action=%r is not 'on' or 'off'" % (action,))
        out.append("action=%s" % action)
    # THE HEADING.  None leaves the key out, so a card that never asked for one
    # is byte for byte what it always was and an older selector reads it; '' is
    # a CHOICE and writes 'heading=', which the selector reads as no line at all.
    if heading is not None:
        out.append("heading=%s" % conf_heading(heading))
    # THE TEXT SIZE: left out when nobody asked, so a card built before this existed is
    # byte for byte what it was (and reads as 'uniform' on a selector that knows the key)
    if text_size is not None:
        out.append("text_size=%s" % check_text_size(text_size))
    # THE COUNTER LINE and THE COUNTDOWN'S FIRST WORD, on the same two rules (PAD-190):
    # no key when nobody asked, and 'countdown_word=' is a CHOICE - the countdown then
    # names the game and the seconds and nothing else.
    if counter is not None:
        out.append("counter=%s" % check_counter(counter))
    if countdown_word is not None:
        out.append("countdown_word=%s" % conf_countdown_word(countdown_word))
    if footer is not None:
        out.append("footer=%s" % conf_footer(footer))
    # IMAGES WITH THEIR OWN HIGH SCORES (PAD-226): {index: name}, one line each, in index
    # order; none at all on a card whose images all share (byte for byte what it was)
    # ...and WHOSE HIGH-SCORE TABLE EACH IMAGE PLAYS INTO (PAD-1194): {index: group}, apart from
    # where its settings are; none at all where every image's scores go with its settings
    out += own_store_lines(scores, hiscores, len(devices))
    # PAD-307: what each adjustable image's game was built with, in index order; none at all on a
    # card with no such image (byte for byte what it was)
    for i, col in sorted((colours or {}).items()):
        if not 0 <= int(i) < len(devices):
            raise Refused("color profile: image %d is not on the card (%d images)" % (int(i), len(devices)))
        out.append(conf_colour_line(int(i), col))
    if settings is not None:
        out.append("settings=%s" % check_settings(settings))
    if test_dir:
        if "\n" in test_dir or not test_dir.startswith("/"):
            raise Refused("images.conf: test_dir %r is not an absolute path" % test_dir)
        out.append("test_dir=%s" % test_dir)
    out.extend(conf_test_lines(tests))
    if testcard:
        out.append("testcard=on")
    # PAD-495: an editions card - one line, none at all on any other card
    edition = check_edition(edition, len(devices))
    if edition:
        if groups:
            raise Refused("edition: an editions card has no menu, so it has no random card either")
        if any(name for name in (scores or {}).values()):
            raise Refused("edition: every edition shares the game's settings store, or the "
                          "EDITION an operator sets under one is not the one the next power-up "
                          "reads; take the images' own settings off (a high-score table of its own is fine)")
        if edition["store"] == EDITION_PAD_STORE:
            out.append("edition=%s|%s|%d|%d" % (EDITION_PAD_STORE, edition["key"], edition["values"],
                                                 edition["default"]))
        else:
            out.append("edition=%s|%s|%d" % (edition["store"], edition["key"], edition["values"]))
    if font:
        out.append("font=%s" % font)
    if backdrop:
        out.append("backdrop=%s" % backdrop)
    if soundtrack:
        out.append("soundtrack=%s" % soundtrack)
    if sound_move:
        out.append("sound_move=%s" % sound_move)
    if sound_confirm:
        out.append("sound_confirm=%s" % sound_confirm)
    if machine_volume:
        out.append("volume=machine")
        out.append("machine_volume=%s|%s|%s" % (machine_volume["store"] or "", machine_volume["key"],
                                              "" if machine_volume["default"] is None else machine_volume["default"]))
    elif volume is not None:
        out.append("volume=%d" % volume)
    if mixer_volume is not None:
        out.append("mixer_volume=%d" % mixer_volume)
    if media_dir:
        out.append("media=%s" % media_dir)
    elif any_media or backdrop or soundtrack or sound_move or sound_confirm or tests:
        out.append("media=%s" % MEDIA_DIR)
    if theme:
        out.append("theme=%s" % theme)
    # in the roles' order, so two confs with the same colours are the same bytes
    for role in boot_themes()["roles"]:
        if role in colors:
            out.append("color_%s=%s" % (role, colors[role]))
    if debug_log:
        out.append("# log: the selector's diagnostics ON THE CARD (a fresh file each boot, the previous")
        out.append("# boot's kept as .1, 1 MiB at most) - a development card; the app writes no log= line")
        out.append("log=%s" % CARD_LOG)
    for line in out:
        if len(line) > CONF_LINE_MAX:
            raise Refused("images.conf: a line is %d characters; the selector reads at most %d: %r"
                          % (len(line), CONF_LINE_MAX, line[:80] + "..."))
    return "\n".join(out) + "\n"


def parse_images_conf(text):
    """-> {'images': [(device, title, subtitle)], 'groups': [{title, subtitle, media, members}],
    'media': [(art, anim, music, confirm)] (aligned,
    '' = none), 'default': int, 'timeout': int, 'font': str|None, 'sound_move': str|None,
    'sound_confirm': str|None, 'volume': int|None, 'mixer_volume': int|None, 'media_dir': str|None,
    'heading': str|None (None = the key was absent, '' = the card asked for no heading),
    'text_size': str|None (None = the key was absent, which the selector reads as 'uniform'),
    'counter': str|None ('on' / 'off'; None = the key was absent, which the selector draws as on),
    'countdown_word': str|None (None = the key was absent and the selector's own 'starting' is
    drawn, '' = the card asked for no word in front of the title),
    'footer': str|None (None = the key was absent and the selector's own instructions line is drawn,
    '' = the card asked for no instructions line at all),
    'theme': str|None, 'colors': {role: rrggbb}, 'debug_log': str|None (the log= path),
    'scores': {image index: store name} (PAD-226; the images with high scores of their own),
    'colours': {image index: built colour profile} (PAD-307; the images the menu's Settings can
    adjust), 'settings': 'on' / 'off' / None (the SETTINGS tile's switch; None = no key)}.
    3-field and 6-field image lines are valid; more than 7 fields, a bad device, a media name with
    '|' ':' or '/', more than MAX_IMAGES images, more than MAX_CARDS cards or more than MAX_GROUPS
    groups is refused.  A `group=` line names several images as ONE card (item 106); its members
    must be a contiguous run of two or more, never image 0, and never in two groups.  Unknown keys are ignored (the file may
    grow).  The theme name is kept as the card spells it (an unknown one is what `inspect` should
    show, and the selector falls back on its own); a color_ key with an unknown role or a value
    that is not RRGGBB is dropped, exactly as the selector drops it."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    conf = {"images": [], "media": [], "groups": [], "default": 0, "default_card": None,
            "timeout": 15, "back_hold": None, "boot_menu": None, "flip_guard": None, "menu_rows": None,
            "start_wire": None, "action": None,
            "heading": None, "text_size": None,
            "counter": None, "countdown_word": None, "footer": None, "font": None,
            "backdrop": None, "soundtrack": None, "sound_move": None, "sound_confirm": None, "volume": None, "mixer_volume": None,
            "media_dir": None,
            "theme": None, "colors": {}, "machine_volume": None, "debug_log": None, "scores": {}, "hiscores": {},
            "colours": {}, "settings": None, "edition": None, "tests": [], "testcard": False,
            "test_entry": None}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _sep, val = line.partition("=")
        key = key.strip()
        if key == "image":
            f = [x.strip() for x in val.split("|")]
            if len(f) > 3 + len(MEDIA_ROW):
                raise Refused("images.conf: image line has %d fields (at most %d): %r"
                              % (len(f), 3 + len(MEDIA_ROW), raw))
            f += [""] * (3 + len(MEDIA_ROW) - len(f))
            if f[0] == TEST_ENTRY_DEVICE:
                # THE TEST CARD ENTRY is not an image of the card's: kept apart, so every
                # count, record and source list stays the games'
                conf["test_entry"] = (f[1], f[2])
                continue
            parse_device(f[0])
            conf["images"].append((f[0], f[1], f[2]))
            conf["media"].append(tuple(_media_name_ok(x, what)
                                       for x, what in zip(f[3:3 + len(MEDIA_ROW)], MEDIA_FIELDS)))
            if len(conf["images"]) > MAX_IMAGES:
                raise Refused("images.conf: more than %d images" % MAX_IMAGES)
        elif key == "group":
            f = [x.strip() for x in val.split("|")]
            if len(f) > 3 + len(MEDIA_ROW):
                raise Refused("images.conf: group line has %d fields (at most %d): %r"
                              % (len(f), 3 + len(MEDIA_ROW), raw))
            f += [""] * (3 + len(MEDIA_ROW) - len(f))
            spec = f[0]
            keep = spec.startswith("+")
            if keep:
                spec = spec[1:]
            roll, spec = split_roll_spec(spec)
            conf["groups"].append({"members": parse_member_spec(spec), "keep": keep,
                                   "roll": roll,
                                   "pos": len(conf["images"]), "title": f[1], "subtitle": f[2],
                                   "media": tuple(_media_name_ok(x, what) for x, what
                                                  in zip(f[3:3 + len(MEDIA_ROW)], MEDIA_FIELDS))})
        elif key == "default_card":
            try:
                conf["default_card"] = int(val.strip())
            except ValueError:
                raise Refused("images.conf: bad default_card=%r" % val)
        elif key in ("default", "timeout", "back_hold", "flip_guard"):
            try:
                conf[key] = int(val.strip())
            except ValueError:
                raise Refused("images.conf: bad %s=%r" % (key, val))
        elif key == "menu_rows":
            conf["menu_rows"] = val.strip() == "on"     # the selector reads anything but 'on' as off
        elif key == "start_wire":
            # the selector drops a value it cannot read (and says so): so does this
            node, _dot, bit = val.strip().partition(".")
            ok = node in ("1", "8") and bit.isdigit() and 0 <= int(bit) <= 63
            conf["start_wire"] = "%s.%d" % (node, int(bit)) if ok else None
        elif key == "action":
            conf["action"] = "off" if val.strip() == "off" else "on"
        elif key == "boot_menu":
            # the selector reads a word it does not know as 'menu' (and says so): so does this
            conf["boot_menu"] = val.strip() if val.strip() in BOOT_MENUS else "menu"
        elif key == "heading":
            # NOT `or None`: 'heading=' is a card that asked for no line across
            # the top, which is a different answer from a card that never said
            # (None, the selector's own default).
            conf["heading"] = val.strip()
        elif key == "text_size":
            # a word the selector does not know is a card that will draw at one size
            # anyway: read back as None so the card is not told it says something else
            conf["text_size"] = val.strip().lower() or None
            if conf["text_size"] not in TEXT_SIZES:
                conf["text_size"] = None
        elif key == "counter":
            # ...and the same for a counter= word the selector does not know: it draws
            # the line, so the card is not read back as saying anything else
            conf["counter"] = val.strip().lower() or None
            if conf["counter"] not in COUNTERS:
                conf["counter"] = None
        elif key == "countdown_word":
            # NOT `or None`: 'countdown_word=' is a card that asked for no word in front
            # of the title, which is a different answer from a card that never said
            conf["countdown_word"] = val.strip()
        elif key == "footer":
            # ...and the same for the instructions line: '' is "no line", absent is
            # "the selector's own wording", and only the absent one can follow the
            # buttons the machine has
            conf["footer"] = val.strip()
        elif key in ("scores", "hiscores"):
            # PAD-226, PAD-1194: dropped (the image shares) when select.sh would refuse it too
            read_own_store_line(conf, key, val)
        elif key == "color_profile":
            # PAD-307: BEFORE the color_<role> theme keys below.  A line the selector would drop
            # is dropped here too (that image is then not adjustable)
            try:
                idx, col = parse_colour_line(val)
                conf["colours"][idx] = col
            except (ValueError, Refused):
                pass
        elif key == "edition":
            # PAD-495: a line the selector would not read is dropped here too (the menu shows)
            store, _sep, rest = val.strip().partition("|")
            hexkey, _sep, n = rest.partition("|")
            n, _sep, default = n.partition("|")         # Simon (2026-12-03): the settings-file kind names a default
            try:
                conf["edition"] = check_edition({"store": store, "key": hexkey, "values": n,
                                                 "default": default or None})
            except (ValueError, Refused):
                pass
        elif key == "testcard":
            conf["testcard"] = val.strip().lower() == "on"
        elif key == "test" or key[5:] in TEST_KINDS and key.startswith("test_"):
            name, _sep, label = val.partition("|")
            if name.strip() and MEDIA_NAME_RE.match(name.strip()):
                kind = key[5:] if key != "test" else None
                conf["tests"].append((name.strip(), label.strip(), kind) if kind
                                     else (name.strip(), label.strip()))
        elif key == "test_dir":
            conf["test_dir"] = val.strip() or None
        elif key == "settings":
            conf["settings"] = val.strip().lower() or None
            if conf["settings"] not in SETTINGS_WORDS:
                conf["settings"] = None
        elif key == "font":
            conf["font"] = val.strip() or None
        elif key in ("backdrop", "soundtrack", "sound_move", "sound_confirm"):
            conf[key] = _media_name_ok(val.strip(), key) or None
        elif key == "volume":
            conf["volume"] = "machine" if val.strip().lower() == "machine" else _int_range(val.strip(), key, 0, 100)
        elif key == "machine_volume":
            store, _sep, rest = val.strip().partition("|")
            hexkey, _sep, default = rest.partition("|")
            conf["machine_volume"] = check_machine_volume({"store": store.strip() or None,
                                                           "key": hexkey.strip() or MACHINE_VOLUME_KEY,
                                                           "default": default.strip() or None})
        elif key == "mixer_volume":
            conf["mixer_volume"] = _int_range(val.strip(), key, 0, 63)
        elif key == "media":
            conf["media_dir"] = val.strip() or None
        elif key == "theme":
            conf["theme"] = val.strip().lower() or None
        elif key == "log":
            conf["debug_log"] = val.strip() or None
        elif key.startswith("color_"):
            m = COLOR_RE.match(val.strip())
            if key[6:] in boot_themes()["roles"] and m:
                conf["colors"][key[6:]] = m.group(1).lower()
    # the members can only be bound once every image line has been read
    conf["groups"] = check_groups(conf["groups"], len(conf["images"]))
    return conf


def conf_media_names(conf):
    """Every media file name a parsed conf refers to (per-image fields, the background and the two sounds)."""
    names = []
    for row in conf.get("media", []):
        names += [x for x in row if x]
    # a group card has its own art, animation, music and confirm sound - one card's
    # worth however many members it has, which is why a jukebox costs no more media
    # than a plain image does
    for g in conf.get("groups", []):
        names += [x for x in g["media"] if x]
    names += [conf.get(k) for k in ("backdrop", "soundtrack", "sound_move", "sound_confirm") if conf.get(k)]
    return sorted(set(names))


# ============================================================================= media
def png_info(data):
    """(w, h) from a PNG's IHDR, or None when `data` is not a PNG."""
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR" or len(data) < 24:
        return None
    return struct.unpack_from(">II", data, 16)


def gif_info(data):
    """(w, h, frames) of a GIF, or None when `data` is not one.  Walks the block stream
    (extensions and image descriptors, local colour tables, LZW sub-blocks) to count frames."""
    if data[:6] not in (b"GIF87a", b"GIF89a") or len(data) < 13:
        return None
    w, h = struct.unpack_from("<HH", data, 6)
    flags = data[10]
    pos = 13 + (3 << ((flags & 7) + 1) if flags & 0x80 else 0)
    frames = 0

    def skip_sub_blocks(p):
        while p < len(data) and data[p] != 0:
            p += data[p] + 1
        return p + 1

    while pos < len(data):
        b = data[pos]
        if b == 0x3B:                                  # trailer
            break
        if b == 0x21:                                  # extension: label + sub-blocks
            pos = skip_sub_blocks(pos + 2)
        elif b == 0x2C:                                # image descriptor
            frames += 1
            if pos + 10 > len(data):
                break
            lflags = data[pos + 9]
            pos += 10 + (3 << ((lflags & 7) + 1) if lflags & 0x80 else 0)
            pos = skip_sub_blocks(pos + 1)             # LZW minimum code size, then the data
        else:
            raise Refused("GIF: unexpected block 0x%02x at %d" % (b, pos))
    return w, h, frames


def wav_info(data):
    """(format tag, channels, rate, bits) from a RIFF/WAVE 'fmt ' chunk, or None when `data`
    is not a WAV.  Chunks are walked (Logic exports put JUNK/LGWV/bext before fmt)."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    pos = 12
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        if cid == b"fmt " and pos + 8 + 16 <= len(data):
            tag, ch, rate = struct.unpack_from("<HHI", data, pos + 8)
            bits = struct.unpack_from("<H", data, pos + 8 + 14)[0]
            return tag, ch, rate, bits
        pos += 8 + size + (size & 1)
    return None


def padv_check(path, name):
    """A TEST CARD video (codeselect video.h) by its header and index -> 'padv WxH N frames'."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        hd = f.read(32)
        if len(hd) != 32 or hd[:8] != PADV_MAGIC:
            raise Refused("media %s: not a test video (.padv)" % name)
        w, h, fps1000, n, _a, _b = struct.unpack("<6I", hd[8:])
        if not (0 < w <= PNG_MAX[0] and 0 < h <= PNG_MAX[1]) or not 0 < n <= 216000 or not 1000 <= fps1000 <= 120000:
            raise Refused("media %s: %dx%d, %d frames at %.3f fps: not one the menu plays"
                          % (name, w, h, n, fps1000 / 1000.0))
        idx = f.read(4 * (n + 1))
    if len(idx) != 4 * (n + 1):
        raise Refused("media %s: the frame index is cut short" % name)
    off = struct.unpack("<%dI" % (n + 1), idx)
    if off[0] < 32 + 4 * (n + 1) or off[-1] > size or any(b <= a for a, b in zip(off, off[1:])):
        raise Refused("media %s: the frame index is broken" % name)
    return "padv %dx%d %d frames" % (w, h, n)


def check_media_file(path, kind):
    """Refuse a media file the selector could not use; -> (kind word, size).  `kind` is
    'art' (PNG <= 1360x768), 'anim' (GIF <= 10 MB, 512x288 or as many pixels, 150 frames) or 'wav' (RIFF
    pcm_s16le 44100 Hz 1-2 ch: music, sound_move, sound_confirm)."""
    name = os.path.basename(path)
    if not MEDIA_NAME_RE.match(name):
        raise Refused("media %r: names must match ^[A-Za-z0-9._-]+$" % name)
    if not os.path.isfile(path):
        raise Refused("media %s: %s does not exist" % (name, path))
    size = os.path.getsize(path)
    if kind == "test" and name.lower().endswith(".padv"):
        return padv_check(path, name), size        # never read whole: hundreds of MB
    if kind == "test" and name.lower().rsplit(".", 1)[-1] in ("mp4", "mov", "m4v"):
        # a test clip as it is, for the machine's own decoder (Simon, 2026-11-22;
        # codeselect/gstclip.c): its container's first box, never read whole
        with open(path, "rb") as f:
            head = f.read(12)
        if len(head) < 8 or head[4:8] not in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"):
            raise Refused("media %s: not an MP4 / QuickTime file" % name)
        return "clip %s" % name.rsplit(".", 1)[-1].lower(), size
    if kind == "pado":
        # a layered test's scene overlay (Simon, 2026-11-23; codeselect/overlay.h)
        with open(path, "rb") as f:
            if f.read(8) != b"PADOVL01":
                raise Refused("media %s: not a scene overlay (.pado)" % name)
        return "scene overlay", size
    with open(path, "rb") as f:
        data = f.read()
    if kind in ("art", "backdrop"):
        d = png_info(data)
        cap = BACKDROP_MAX if kind == "backdrop" else PNG_MAX
        if d is None:
            raise Refused("media %s: %s must be a PNG" % (name, "the background" if kind == "backdrop" else "art"))
        if d[0] > cap[0] or d[1] > cap[1]:
            raise Refused("media %s: PNG is %dx%d, larger than the %dx%d %s (pre-scale it)"
                          % ((name,) + d + tuple(cap) + ("screen" if kind == "backdrop" else "panel",)))
        return "png %dx%d" % d, size
    if kind == "anim":
        g = gif_info(data)
        if g is None:
            raise Refused("media %s: anim must be an animated GIF" % name)
        if size > GIF_MAX_BYTES:
            raise Refused("media %s: GIF is %d bytes, over the %d byte cap" % (name, size, GIF_MAX_BYTES))
        # a picture that fills its tile (PAD-2788: named -full) is the tile's shape,
        # with no more pixels than any other clip
        if (g[0] * g[1] > GIF_MAX[0] * GIF_MAX[1] if os.path.splitext(name)[0].endswith("-full")
                else g[0] > GIF_MAX[0] or g[1] > GIF_MAX[1]):
            raise Refused("media %s: GIF is %dx%d, over %dx%d" % (name, g[0], g[1], GIF_MAX[0], GIF_MAX[1]))
        if g[2] > GIF_MAX_FRAMES:
            raise Refused("media %s: GIF has %d frames, over %d" % (name, g[2], GIF_MAX_FRAMES))
        if g[2] < 1:
            raise Refused("media %s: GIF has no frames" % name)
        return "gif %dx%d %d frames" % g, size
    if kind == "wav":
        w = wav_info(data)
        if w is None:
            raise Refused("media %s: must be a RIFF WAV" % name)
        tag, ch, rate, bits = w
        if tag != 1 or bits != 16 or rate != WAV_RATE or ch not in (1, 2):
            raise Refused("media %s: WAV is fmt %d / %d ch / %d Hz / %d-bit; the selector plays pcm_s16le %d Hz 1-2 ch only"
                          % (name, tag, ch, rate, bits, WAV_RATE))
        return "wav %d Hz %d ch" % (rate, ch), size
    if kind == "test":
        ext = name.lower().rsplit(".", 1)[-1]
        if ext in ("png", "gif", "wav"):
            return check_media_file(path, {"png": "art", "gif": "anim", "wav": "wav"}[ext])
        raise Refused("media %s: a test picture is a .png, .gif, .padv, .mp4/.mov/.m4v or .wav" % name)
    raise Refused("media %s: unknown kind %r" % (name, kind))


def read_media_manifest(media_dir):
    """DIR/media.json -> dict; the shape selectmedia.py writes:
    {"images": [{"art": "art0.png", "anim": "anim0.gif"|null, "music": "music0.wav"|null,
                 "confirm": "confirm0.wav"|null}, ...],
     "sound_move": "move.wav"|null, "sound_confirm": "confirm.wav"|null, "volume": 50}
    ("mixer_volume" optional; "confirm" is that image's OWN confirm sound, null = the menu-wide
    one, and the "*_source" keys selectmedia also writes are provenance this tool ignores)."""
    path = os.path.join(media_dir, MEDIA_MANIFEST)
    if not os.path.isdir(media_dir):
        raise Refused("--media-dir %s is not a directory" % media_dir)
    if not os.path.isfile(path):
        raise Refused("%s has no %s (selectmedia.py prepare writes it)" % (media_dir, MEDIA_MANIFEST))
    with open(path, "r", encoding="utf-8") as f:
        try:
            man = json.load(f)
        except ValueError as e:
            raise Refused("%s: not JSON (%s)" % (path, e))
    if not isinstance(man, dict) or not isinstance(man.get("images"), list):
        raise Refused("%s: expected {\"images\": [...], ...}" % path)
    return man


def plan_media(media_dir, n_images, tests_apart=False):
    """Validate DIR/media.json against a card with `n_images` images and check every referenced
    file -> {'rows': [(art, anim, music, confirm)], 'group_rows': [(art, anim)],
    'sound_move', 'sound_confirm', 'volume', 'mixer_volume',
    'files': OrderedDict name -> source path, 'total': bytes, 'kinds': {name: kind word}}.
    Only referenced files are staged; a missing, misnamed, malformed or over-budget one refuses.
    tests_apart (a TEST CARD, PAD-1279): the test items with a kind and their sounds are not
    staged with the media nor counted in its budget - they are 'test_files' {name: path},
    'test_bytes', for the card's own p3."""
    man = read_media_manifest(media_dir)
    imgs = man["images"]
    if len(imgs) != n_images:
        raise Refused("%s/%s lists %d images; the card holds %d" % (media_dir, MEDIA_MANIFEST, len(imgs), n_images))
    files = collections.OrderedDict()
    kinds = {}
    sizes = {}
    total = 0

    def take(name, kind, what):
        nonlocal total
        if name is None or name == "":
            return ""
        if not isinstance(name, str):
            raise Refused("%s: %s must be a file name or null, got %r" % (MEDIA_MANIFEST, what, name))
        name = _media_name_ok(name, what)
        if name not in files:
            src = os.path.join(media_dir, name)
            word, size = check_media_file(src, kind)
            files[name] = src
            kinds[name] = word
            sizes[name] = size
            total += size
        return name

    rows = []
    for i, e in enumerate(imgs):
        if not isinstance(e, dict):
            raise Refused("%s: images[%d] must be an object" % (MEDIA_MANIFEST, i))
        rows.append((take(e.get("art"), "art", "images[%d].art" % i),
                     take(e.get("anim"), "anim", "images[%d].anim" % i),
                     take(e.get("music"), "wav", "images[%d].music" % i),
                     take(e.get("confirm"), "wav", "images[%d].confirm" % i)))
    # A RANDOM CARD'S OWN PICTURE (item 106).  It belongs to the CARD, so it is
    # not in the image rows and nothing else references it - which is exactly
    # why it has to be staged from here, or the card's menu would look for a
    # file the build never copied.  An older manifest has no 'groups' key and
    # the card's groups fall back to borrowing their first member's row.
    gsrc = man.get("groups")
    if gsrc is not None and not isinstance(gsrc, list):
        raise Refused("%s: 'groups' must be a list" % MEDIA_MANIFEST)
    group_rows = []
    for gi, e in enumerate(gsrc or []):
        if not isinstance(e, dict):
            raise Refused("%s: groups[%d] must be an object" % (MEDIA_MANIFEST, gi))
        group_rows.append((take(e.get("art"), "art", "groups[%d].art" % gi),
                           take(e.get("anim"), "anim", "groups[%d].anim" % gi),
                           take(e.get("music"), "wav", "groups[%d].music" % gi),
                           take(e.get("confirm"), "wav", "groups[%d].confirm" % gi)))
    # THE TEST PICTURES (PAD-1279): [{"file", "label"}], in the menu's order
    tsrc = man.get("tests")
    if tsrc is not None and not isinstance(tsrc, list):
        raise Refused("%s: 'tests' must be a list" % MEDIA_MANIFEST)
    tests = []
    test_files = collections.OrderedDict()
    test_bytes = 0
    for k, e in enumerate(tsrc or []):
        if not isinstance(e, dict):
            raise Refused("%s: tests[%d] must be an object" % (MEDIA_MANIFEST, k))
        kind = e.get("kind") or None
        if kind is not None and kind not in TEST_KINDS:
            raise Refused("%s: tests[%d].kind %r is not one of %s" % (MEDIA_MANIFEST, k, kind, ", ".join(TEST_KINDS)))
        if tests_apart and kind:
            names = []
            # ...and a video's scene overlay, which the menu finds by the video's name
            # (the layered test, Simon 2026-11-23): on p3 with it, never in the conf
            if e.get("overlay"):
                onm = _media_name_ok(e["overlay"], "tests[%d].overlay" % k)
                if onm not in test_files:
                    _word, size = check_media_file(os.path.join(media_dir, onm), "pado")
                    test_files[onm] = os.path.join(media_dir, onm)
                    test_bytes += size
            for key, ck in (("file", "test"), ("sound", "wav")):
                nm = e.get(key)
                if not nm:
                    names.append(None)
                    continue
                nm = _media_name_ok(nm, "tests[%d].%s" % (k, key))
                src = os.path.join(media_dir, nm)
                if nm not in test_files:
                    _word, size = check_media_file(src, ck)
                    test_files[nm] = src
                    test_bytes += size
                names.append(nm)
            name, sound = names
        else:
            name = take(e.get("file"), "test", "tests[%d].file" % k)
            sound = take(e.get("sound"), "wav", "tests[%d].sound" % k) or None
        if not name:
            raise Refused("%s: tests[%d] names no file" % (MEDIA_MANIFEST, k))
        tests.append((name, str(e.get("label") or ""), kind, sound))
    out = {"rows": rows, "group_rows": group_rows, "tests": tests,
           "test_files": test_files, "test_bytes": test_bytes,
           "backdrop": take(man.get("backdrop"), "backdrop", "backdrop") or None,
           "soundtrack": take(man.get("soundtrack"), "wav", "soundtrack") or None,
           "sound_move": take(man.get("sound_move"), "wav", "sound_move") or None,
           "sound_confirm": take(man.get("sound_confirm"), "wav", "sound_confirm") or None,
           "volume": None, "mixer_volume": None, "files": files, "total": total, "kinds": kinds,
           "sizes": sizes}
    out["costs"], out["shared"] = media_costs(out)
    if man.get("volume") is not None:
        out["volume"] = _int_range(man.get("volume"), "volume", 0, 100)
    if man.get("mixer_volume") is not None:
        out["mixer_volume"] = _int_range(man.get("mixer_volume"), "mixer_volume", 0, 63)
    if total > MEDIA_BUDGET:
        raise Refused(media_budget_refusal(out))
    return out


def media_costs(media):
    """What each CARD asks the media budget for -> ([(index, bytes, heaviest, its bytes)], shared).

    Biggest card first.  A file two cards name is counted for BOTH: the
    question these rows answer is "which card is expensive", not "what does
    the directory store".  `shared` is the two menu-wide sounds and the background, which no card
    owns.  selectmedia.py's media_costs derives the same rows for the staging
    tool's own refusal - the two agree the way the rest of that contract does.
    """
    sizes = media["sizes"]
    rows = []
    for i, row in enumerate(media["rows"]):
        names = [n for n in row if n and n in sizes]
        big = max(names, key=lambda n: sizes[n]) if names else None
        rows.append((i, sum(sizes[n] for n in names), big, sizes[big] if big else 0))
    # the menu-wide sounds, the background and (PAD-1279) the test pictures: no card owns them
    shared_names = [media.get("sound_move"), media.get("sound_confirm"), media.get("backdrop"), media.get("soundtrack")] + \
        [n for t in (media.get("tests") or []) for n in (test_parts(t)[0], test_parts(t)[3])
         if n not in (media.get("test_files") or {})]
    shared = sum(sizes[n] for n in set(shared_names) if n and n in sizes)
    rows.sort(key=lambda r: -r[1])
    return rows, shared


def media_share(nimages, shared):
    """What ONE card may spend: the budget less the menu-wide sounds, split evenly."""
    return max(0, MEDIA_BUDGET - shared) // max(1, nimages)


def media_budget_refusal(media):
    """Say WHERE the budget went, not just that it is gone (item 105).

    "media set is 118 MB, over the 96 MB budget" leaves the owner of a
    five-image card to guess which animation to re-encode; one busy 5 s GIF is
    7.65 MB, so at five images the answer is rarely the one they would guess.
    """
    rows, shared = media["costs"], media["shared"]
    why = ["media set is %s, over the %s budget (%d files)"
           % (_mb(media["total"]), _mb(MEDIA_BUDGET), len(media["files"]))]
    if rows:
        share = media_share(len(rows), shared)
        why.append("  the menu-wide sounds and background cost %s, leaving %s for %d images: %s each"
                   % (_mb(shared), _mb(max(0, MEDIA_BUDGET - shared)), len(rows), _mb(share)))
        why.append("  heaviest: " + ", ".join(
            "image %d asks %s%s" % (i, _mb(b), " (%s %s)" % (big, _mb(bb)) if big else "")
            for i, b, big, bb in rows[:3] if b))
        over = [i for i, b, _n, _bb in rows if b > share]
        if over:
            why.append("  over the share: %s" % ", ".join("image %d" % i for i in over))
        why.append("  a file two images share is counted for both")
    gnames = [n for row in media.get("group_rows") or [] for n in row if n]
    gbytes = sum(media["sizes"].get(n, 0) for n in set(gnames))
    if gbytes:
        why.append("  ...plus %s of random-card pictures, which those rows do not show "
                   "(a random card is not an image)" % _mb(gbytes))
    return "\n".join(why)


def default_title(path):
    """'turtles_pro-1_59_0.Release.8G.sdcard.raw' -> 'turtles_pro-1_59_0.Release'.  A base card +
    edits folder (PAD-241) is named after the folder: the edits are what tell it apart."""
    sp = _editsource().split(path) if path else None
    if sp:
        return os.path.basename(os.path.normpath(sp[1]))
    b = os.path.basename(path or "image")
    b = re.sub(r"\.(raw|img|bin|iso)$", "", b, flags=re.I)
    b = re.sub(r"\.\d+G\.sdcard$", "", b, flags=re.I)
    return b


def split_list(s):
    return [x.strip() for x in s.split(";")] if s else []


# ============================================================================= output safety
def _norm(p):
    """Absolute, LINK-RESOLVED, forward slashes, lower case.  Symlinks and junctions are followed
    (os.path.realpath) because the repo's own images/ is a junction into D:\\Pinball\\images -
    the card library the refusal below exists for - and a prefix test on the spelled path
    would let `images/x.raw` straight through.  An output that does not exist yet has its
    PARENT resolved and the basename re-joined."""
    a = os.path.abspath(p)
    if os.path.exists(a):
        r = os.path.realpath(a)
    else:
        r = os.path.join(os.path.realpath(os.path.dirname(a)), os.path.basename(a))
    return os.path.normpath(r).replace("\\", "/").lower()


def check_library_path(path):
    """Refuse ANY output - a file or a directory - inside David's card library."""
    if not path:
        raise Refused("no output path")
    n = _norm(path)
    for pre in FORBIDDEN_OUTPUT_PREFIXES:
        pn = _norm(pre)
        if n == pn or n.startswith(pn + "/"):
            raise Refused("refusing to write under %s (David's card library): %s" % (pre, path))
    return path


def check_output_path(path, inputs, force=False, must_exist=False):
    """Refuse an output the tool must never write.  Raises Refused with the reason."""
    n = _norm(check_library_path(path))
    halves = []
    for inp in inputs:
        sp = _editsource().split(inp) if inp else None
        halves += list(sp) if sp else [inp]
    for inp in halves:
        if not inp:
            continue
        same = _norm(inp) == n
        if not same and os.path.exists(path) and os.path.exists(inp):
            try:
                same = os.path.samefile(path, inp)
            except OSError:
                same = False
        if same:
            raise Refused("output %s is also an input" % path)
    if os.path.isdir(path):
        raise Refused("output %s is a directory" % path)
    if must_exist:
        if not os.path.isfile(path):
            raise Refused("%s does not exist" % path)
    elif os.path.exists(path) and not force:
        raise Refused("%s exists; pass --force to overwrite it" % path)
    return path


def card_write_blocker(card):
    """A sentence when the card exists but cannot be opened for writing, else None (PAD-776).
    Asked before an in-place write does any work: otherwise the first open for writing comes
    minutes in, as a bare PermissionError.  On a Windows drive under WSL both causes are
    EACCES, and the mode bits tell them apart: the Windows Read-only attribute clears every
    write bit; a file another Windows program holds open without sharing writes keeps them."""
    try:
        with open(card, "r+b"):
            return None
    except FileNotFoundError:
        return None                     # check_output_path names that
    except OSError as e:
        name = os.path.basename(card)
        try:
            no_write = not (os.stat(card).st_mode & 0o222)
        except OSError:
            no_write = False
        if no_write:
            return ("%s is marked read-only, so it cannot be written in place; untick Read-only "
                    "in the file's Properties and try again" % name)
        if isinstance(e, PermissionError):
            return ("%s is open in another program (an SD card writer, a disk image tool, "
                    "an emulator?), which stops it being written; close that program and try "
                    "again" % name)
        return "%s cannot be opened for writing (%s)" % (name, e.strerror or e)


def check_card_writable(card):
    """Refused with :func:`card_write_blocker`'s sentence when the card cannot be written."""
    why = card_write_blocker(card)
    if why:
        raise Refused(why)
    return card


# ============================================================================= sparse outputs
#: a Windows drive as WSL mounts it (drvfs): /mnt/c/..., /mnt/d/...  (/mnt/wsl is not one)
_DRVFS = re.compile(r"^/mnt/([a-zA-Z])(/.*)?$")
_FSUTIL = "/mnt/c/Windows/System32/fsutil.exe"


def windows_drive_path(path):
    """`path` as Windows names it when it is on a Windows drive (/mnt/x/...), else None."""
    m = _DRVFS.match(os.path.abspath(path))
    if not m:
        return None
    return m.group(1).upper() + ":" + (m.group(2) or "/").replace("/", "\\")


def _fsutil_sparse(win, *args):
    """`fsutil sparse <verb> <win> ...` run by Windows: True when it said yes."""
    exe = shutil.which("fsutil.exe") or (_FSUTIL if os.path.exists(_FSUTIL) else None)
    cmd = [exe] if exe else ["cmd.exe", "/c", "fsutil"]
    try:
        return subprocess.run(cmd + ["sparse", args[0], win] + list(args[1:]),
                              cwd="/mnt/" + win[0].lower(), stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def windows_sparse_file(dst, size):
    """PAD-1507 (Spike 3), PAD-1533 (Spike 2, JJP): a file written onto a Windows drive from
    WSL comes out FULL SIZE - the file is not sparse on NTFS, so Windows fills every gap a seek
    leaves with zeros, itself, before the write that lands past it (a 16G Spike 2 card of 5 GB
    data took all 15.49 GB, and the fills stalled the copy).  Made sparse by Windows first
    (fsutil, no elevation needed for the user's own file) and sized, the file keeps the holes:
    writes through drvfs allocate only what they land on.  True when *dst* is ready that way
    (open it r+b); False when it is not on a Windows drive or Windows said no - then the copy
    is the plain one."""
    win = windows_drive_path(dst)
    if win is None:
        return False
    try:
        open(dst, "wb").close()
        if not _fsutil_sparse(win, "setflag"):
            return False
        with open(dst, "r+b") as f:
            f.truncate(size)
        if _fsutil_sparse(win, "setrange", "0", str(size)):
            return True
        open(dst, "wb").close()
    except OSError:
        pass
    return False


def set_windows_sparse(path):
    """The sparse flag on an existing file on a Windows drive, so growing it leaves a hole rather
    than zeros Windows writes out.  True when set; False off a Windows drive or when refused."""
    win = windows_drive_path(path)
    return bool(win) and _fsutil_sparse(win, "setflag")


def fresh_sparse_file(path, size):
    """`path` made anew as `size` bytes of holes: on a Windows drive through
    :func:`windows_sparse_file`, elsewhere a truncate (every Linux filesystem leaves a hole).
    -> True when it really is sparse; False when Windows would not mark it so - the file is
    still the right size, but every zero a seek skips is written out."""
    if windows_drive_path(path) is not None and windows_sparse_file(path, size):
        return True
    with open(path, "wb") as f:
        f.truncate(size)
    return windows_drive_path(path) is None


def sparse_word(alloc, size):
    """'sparse' when a file takes less of the disk than its size, else 'not sparse'."""
    return "sparse" if alloc < size * 0.97 else "not sparse"


def allocation_note(path):
    """', 5.30 GB allocated (sparse)' - what the file really takes on the disk, and whether that
    is less than its size; '' when the filesystem does not say."""
    alloc = allocated_bytes(path)
    if alloc is None:
        return ""
    return ", %s allocated (%s)" % (_gb(alloc), sparse_word(alloc, os.path.getsize(path)))


# ============================================================================= copying
ZERO = bytes(CHUNK)


def slow_read_note(src, nbytes, read_s, span_s):
    """PAD-1533: the sentence for an interval whose time went to READING the source at under
    20 MB/s, else ''.  David's 16G build crawled at 4 MB/s for four minutes: the source's disk
    (a spinning D:) was busy with another program's writes, which on one disk head starve a
    sequential read to a few MB/s.  Nothing here can stop that; the log can say it."""
    if span_s <= 0 or read_s < 0.8 * span_s or nbytes / 1e6 / max(read_s, 1e-9) >= 20:
        return ""
    win = windows_drive_path(src)
    return ("reading the source has slowed to %.0f MB/s: its drive%s is busy with something else "
            "(another program reading or writing it) or is slow; the copy goes on"
            % (nbytes / 1e6 / max(read_s, 1e-9), (" " + win[:2]) if win else ""))


def copy_range(src, soff, out, doff, length, label="", sparse=True, progress=say, meter=None):
    """Copy length bytes src@soff -> out@doff in 8 MiB chunks; sparse=True skips all-zero chunks
    (the output must be a fresh hole there); progress lines every ~2 s.

    `meter` is the build's :class:`Progress`, counted per chunk - including the all-zero ones,
    which are work this loop still has to READ."""
    t0 = last = time.monotonic()
    done = skipped = 0
    rd = wr = 0.0                                  # PAD-1533: where each interval's time went
    got, slow_said = 0, False
    with open(src, "rb") as s, open(out, "r+b") as o:
        s.seek(soff)
        left, pos = length, doff
        while left:
            ta = time.monotonic()
            b = s.read(min(CHUNK, left))
            tb = time.monotonic()
            rd += tb - ta
            got += len(b)
            if not b:
                raise EOFError("%s: short read at byte %d" % (src, soff + length - left))
            if sparse and b == ZERO[:len(b)]:
                skipped += len(b)
            else:
                o.seek(pos)
                o.write(b)
                wr += time.monotonic() - tb
            pos += len(b)
            left -= len(b)
            done += len(b)
            if meter is not None:
                meter.add(len(b))
            now = time.monotonic()
            if progress and label and now - last >= 2.0:
                progress("  %s %s / %s  %.0f MB/s (last %.1f s: reading %.1f s, writing %.1f s)"
                         % (label, _gb(done), _gb(length), done / 1e6 / max(now - t0, 1e-9), now - last, rd, wr))
                if not slow_said and slow_read_note(src, got, rd, now - last):
                    progress("  %s: %s" % (label, slow_read_note(src, got, rd, now - last)))
                    slow_said = True
                last, rd, wr, got = now, 0.0, 0.0, 0
        o.flush()
    dt = time.monotonic() - t0
    if progress and label:
        progress("  %s done: %s in %.1f s (%.0f MB/s), %s all-zero skipped" %
                 (label, _gb(length), dt, length / 1e6 / max(dt, 1e-9), _gb(skipped)))
    return dt


# ---- the used-blocks copy (PAD-2329) ----------------------------------------------------------
# A games partition is 14.5 GB of which its filesystem uses under 5.  core/used_copy.py reads
# only what is in use, and takes a digest per piece and every file's sha256 in the same pass,
# so the record and the verify need no pass of their own over the source.
def _used_copy():
    uc = _treesync()._used_copy()
    if uc is None:
        raise Refused("the card tools need the app's pinball_decryptor package (looked beside %s)" % REPO_ROOT)
    return uc


def _reads(f, base):
    """read(offset, length) of the partition at `base` of the open file `f`."""
    return _used_copy().reads(f, base)


def src_length(plan, p):
    """The bytes partition `p` of a build takes from its source (0: made after the copy)."""
    if p.src is None:
        return 0
    if plan.layout == "store" and p.num == 3 and plan.store_src_count:
        return plan.store_src_count * SECTOR               # the primary's own p3; the growth comes after
    return p.count * SECTOR


def used_ranges(path, start, length):
    """What of the partition at sector `start` its filesystem uses, or None: copy it whole."""
    if not os.path.isfile(path):
        return None                                        # the multi layout's p7, before it is made
    with open(path, "rb") as f:
        return _used_copy().copy_ranges(_reads(f, start * SECTOR), length)


def copy_bytes(plan, p):
    """The bytes build_image reads for partition `p`."""
    if p.src is None:
        return p.count * SECTOR                            # made after the plan: its whole size
    length = src_length(plan, p)
    ranges = used_ranges(p.src, p.src_start, length)
    return length if ranges is None else sum(n for _o, n in ranges)


#: What a used-blocks copy of a games partition learned: the pieces it read, a digest of each,
#: {inode number: sha256} of its files, and the source's stamp from before the first read.
Copied = collections.namedtuple("Copied", "pieces digests hashes stamp")


def copy_used(src, start, out, doff, length, ranges, label="", games=False, meter=None):
    """Copy what `ranges` names of the partition at sector `start` of `src` to `out` at `doff`,
    a fresh hole.  `games`: take the digests and file hashes too.  -> Copied"""
    uc = _used_copy()
    t0 = last = time.monotonic()
    total, done = sum(n for _o, n in ranges), 0
    stamp = _treesync().source_stamp(src)

    def moved(n):
        nonlocal done, last
        done += n
        if meter is not None:
            meter.add(n)
        now = time.monotonic()
        if label and now - last >= 2.0:
            say("  %s %s / %s  %.0f MB/s" % (label, _gb(done), _gb(total), done / 1e6 / max(now - t0, 1e-9)))
            last = now
    with open(src, "rb") as s, open(out, "r+b") as o:
        files = []
        if games:
            _v, _s, ext4, _a = _stern_plugins()
            files = uc.file_maps(ext4.Ext4Reader(s, start * SECTOR, length))
        pieces = uc.schedule(ranges, files)

        def write(off, data):
            o.seek(doff + off)
            o.write(data)
        digests, hashes = uc.run_pass(_reads(s, start * SECTOR), pieces, files, write=write, moved=moved,
                                      digests=games)
        o.flush()
    dt = time.monotonic() - t0
    if label:
        say("  %s done: %s in use of %s in %.1f s (%.0f MB/s)"
            % (label, _gb(total), _gb(length), dt, total / 1e6 / max(dt, 1e-9)))
    return Copied(pieces, digests, hashes, stamp)


def dd_range(src, soff, out, doff, length, label="", meter=None):
    t0 = time.monotonic()
    cmd = ["dd", "if=" + src, "of=" + out, "bs=16M", "iflag=skip_bytes,count_bytes", "oflag=seek_bytes",
           "skip=%d" % soff, "seek=%d" % doff, "count=%d" % length, "conv=sparse,notrunc", "status=none"]
    subprocess.run(cmd, check=True)
    dt = time.monotonic() - t0
    if meter is not None:            # dd says nothing as it goes: the range banks in one piece
        meter.add(length)
    if label:
        say("  %s done (dd): %s in %.1f s (%.0f MB/s)" % (label, _gb(length), dt, length / 1e6 / max(dt, 1e-9)))
    return dt


#: PAD-2327: how :func:`read_range` reads: a card on a Windows drive answers several reads at once in
#: a quarter of the time it takes over them one by one (336 MB: 0.8 s, not 2 to 7)
RANGE_READ = 1 << 20
RANGE_READERS = 4


def read_range(path, off, length):
    """Yield the bytes of [off, off+length) of *path* in order, RANGE_READ at a time, read a few pieces ahead.
    A file that ends early ends the pieces early (the last may be short)."""
    from concurrent.futures import ThreadPoolExecutor
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))

    def piece(at):
        want, got = min(RANGE_READ, off + length - at), []
        while want:
            b = os.pread(fd, want, at)
            if not b:
                break
            got.append(b)
            at += len(b)
            want -= len(b)
        return got[0] if len(got) == 1 else b"".join(got)

    try:
        if not hasattr(os, "pread"):                       # Windows' own Python: one read after another
            os.lseek(fd, off, os.SEEK_SET)
            left = length
            while left:
                b = os.read(fd, min(RANGE_READ, left))
                if not b:
                    return
                yield b
                left -= len(b)
            return
        with ThreadPoolExecutor(RANGE_READERS) as pool:
            ahead, at, end = [], off, off + length
            while at < end or ahead:
                while at < end and len(ahead) < 2 * RANGE_READERS:
                    ahead.append((min(RANGE_READ, end - at), pool.submit(piece, at)))
                    at += RANGE_READ
                want, job = ahead.pop(0)
                b = job.result()
                if b:
                    yield b
                if len(b) < want:
                    return
    finally:
        os.close(fd)


def md5_range(path, off, length):
    h = hashlib.md5()
    for b in read_range(path, off, length):
        h.update(b)
    return h.hexdigest()


def md5_file(path):
    return md5_range(path, 0, os.path.getsize(path))


# ---- the md5 sidecars -----------------------------------------------------------------------
# verify cannot compare p2 to its source (it is patched), so without this a p2 corrupted
# anywhere OUTSIDE the injected files passed.  Every write-back of p2 records md5 of the whole
# range beside the card, and verify compares the card's p2 to it.  The same file shape covers
# every other partition this tool WRITES INTO after the copy: the validator bypass patches the
# game ELF + .sidx inside p3 / p7, and the multi layout's p7 has no source image at all - so
# those get <card>.pN.md5 too, and verify holds them to it instead of to a source.
def sidecar_path(card, n):
    return card + ".p%d.md5" % n


def p2_sidecar_path(card):
    return sidecar_path(card, 2)


def part_range(card, n):
    """(offset, length) of partition n in bytes; must be a Linux partition."""
    t, st, cnt = Geometry.from_file(card).part(n)
    if t != 0x83:
        raise Refused("%s: p%d is type 0x%02x, not Linux" % (card, n, t))
    return st * SECTOR, cnt * SECTOR


def p2_range(card):
    """(offset, length) of p2 in bytes."""
    return part_range(card, 2)


def write_part_sidecar(card, n):
    """md5 of the card's whole pN range -> <card>.pN.md5 (one line: '<md5>  pN @<offset>+<length>').
    Returns the digest."""
    off, length = part_range(card, n)
    h = md5_range(card, off, length)
    with open(sidecar_path(card, n), "w", newline="\n") as f:
        f.write("%s  p%d @%d+%d\n" % (h, n, off, length))
    return h


def read_part_sidecar(card, n):
    """The digest recorded beside the card for pN, or None when there is no sidecar."""
    side = sidecar_path(card, n)
    if not os.path.isfile(side):
        return None
    with open(side, "r") as f:
        tok = f.read().split()
    if not tok or not re.fullmatch(r"[0-9a-f]{32}", tok[0]):
        raise Refused("%s: not a p%d sidecar (expected '<md5>  p%d @off+len')" % (side, n, n))
    return tok[0]


def check_part_sidecar(card, n):
    """-> (recorded, actual): recorded is None without a sidecar; actual is md5 of pN now."""
    want = read_part_sidecar(card, n)
    off, length = part_range(card, n)
    return want, md5_range(card, off, length)


# A games partition copied by its used blocks has <card>.pN.used.json in place of an md5: the
# pieces the copy read, each with its digest.  Verify reads those pieces back.  Only one of the
# two kinds is ever left beside a card; an older app that writes into the partition leaves its
# .md5 beside ours, so where both exist the .md5 is the later word.
USED_FORMAT = 1


def used_sidecar_path(card, n):
    return card + ".p%d.used.json" % n


def write_used_sidecar(card, n, pieces, digests):
    off, length = part_range(card, n)
    doc = {"format": USED_FORMAT, "partition": n, "offset": off, "length": length,
           "pieces": [[o, m, d] for (o, m), d in zip(pieces, digests)]}
    with open(used_sidecar_path(card, n), "w", newline="\n") as f:
        json.dump(doc, f, separators=(",", ":"))
    if os.path.isfile(sidecar_path(card, n)):
        os.unlink(sidecar_path(card, n))


def read_used_sidecar(card, n):
    """-> (pieces, digests), or None when the partition has no such sidecar (or a later .md5)."""
    side = used_sidecar_path(card, n)
    if not os.path.isfile(side) or os.path.isfile(sidecar_path(card, n)):
        return None
    try:
        with open(side, "r") as f:
            doc = json.load(f)
        rows = [(int(o), int(m), str(d)) for o, m, d in doc["pieces"]]
        at = (doc["format"], doc["offset"], doc["length"])
    except (ValueError, KeyError, TypeError) as e:
        raise Refused("%s: not a p%d sidecar (%s)" % (side, n, e))
    if at != (USED_FORMAT,) + part_range(card, n):
        raise Refused("%s describes another partition than this card's p%d" % (side, n))
    return [(o, m) for o, m, _d in rows], [d for _o, _m, d in rows]


def refresh_sidecar(card, n, writes):
    """The partition's sidecar after `writes` [(offset in the card, bytes written)] -> its path."""
    used = read_used_sidecar(card, n)
    if used is None:
        write_part_sidecar(card, n)
        return sidecar_path(card, n)
    base = part_range(card, n)[0]
    with open(card, "rb") as f:
        digests = _used_copy().refresh(_reads(f, base), used[0], used[1], [(o - base, m) for o, m in writes])
    write_used_sidecar(card, n, used[0], digests)
    return used_sidecar_path(card, n)


def drop_sidecars(card, n):
    for side in (sidecar_path(card, n), used_sidecar_path(card, n)):
        if os.path.isfile(side):
            os.unlink(side)


def write_p2_sidecar(card):
    return write_part_sidecar(card, 2)


def read_p2_sidecar(card):
    return read_part_sidecar(card, 2)


def check_p2_sidecar(card):
    return check_part_sidecar(card, 2)


def drop_stale_sidecars(card, keep=(2,)):
    """Remove the sidecars of partitions a fresh build did not write into."""
    d = os.path.dirname(os.path.abspath(card)) or "."
    base = os.path.basename(card)
    for name in os.listdir(d):
        m = re.fullmatch(re.escape(base) + r"\.p(\d+)\.(?:md5|used\.json)", name)
        if m and int(m.group(1)) not in keep:
            os.unlink(os.path.join(d, name))


def write_tables(plan, out):
    """MBR (bootstrap + disk id from the primary, entries regenerated) and the EBR chain."""
    with open(out, "r+b") as o:
        o.seek(0)
        o.write(mbr_sector(plan))
        for i in range(len(plan.logs)):
            o.seek(plan.logs[i].ebr * SECTOR)
            o.write(ebr_sector(plan, i))
        o.flush()


def build_image(plan, out, use_dd=False):
    """The sparse output: pre-p1 region verbatim, every partition's used blocks (the whole of a
    partition whose filesystem cannot say), then the tables.  -> {partition number: Copied} of
    the games partitions copied by their used blocks."""
    copied = {}
    games = {part.num for part, _sub in plan.trees} if plan.layout != "store" else set()
    sparse = fresh_sparse_file(out, plan.total_bytes)
    say("output %s: %d bytes apparent (%s), %d partition ranges to copy"
        % (out, plan.total_bytes, "sparse" if sparse else
           "NOT sparse: Windows would not mark it sparse, so its zeros are written out and take the disk space",
           3 + len(plan.logs)))
    meter = PROGRESS if PROGRESS.on else None
    if meter is not None:
        meter.step("writing the card image")
    copy_range(plan.primary, 0, out, 0, PRE_P1 * SECTOR, "pre-p1 (bootstrap + u-boot)", meter=meter)
    for p in plan.prims + plan.logs:
        if p.src is None:
            say("p%d: %s at LBA %d has no source - made after the copy (the deltas' work partition)"
                % (p.num, _gb(p.count * SECTOR), p.start))
            continue
        label = "p%d %s" % (p.num, default_title(p.src))
        say("copying %s: %s from %s@LBA %d -> LBA %d" % ("p%d" % p.num, _gb(p.count * SECTOR), os.path.basename(p.src), p.src_start, p.start))
        if meter is not None:
            # The multi layout's p7 is sourced from a temp file called p7.img,
            # whose "title" is the word p7 - so it is named for what it holds.
            what = ("the games partition" if plan.multi_part is not None and p.num == plan.multi_part.num
                    else default_title(p.src))
            meter.step("copying p%d (%s) into the card image" % (p.num, what))
        length = src_length(plan, p)
        ranges = None if use_dd else used_ranges(p.src, p.src_start, length)
        if ranges is not None:
            got = copy_used(p.src, p.src_start, out, p.start * SECTOR, length, ranges, label,
                            games=p.num in games, meter=meter)
            if p.num in games:
                copied[p.num] = got
        elif use_dd:
            dd_range(p.src, p.src_start * SECTOR, out, p.start * SECTOR, length, label, meter=meter)
        else:
            copy_range(p.src, p.src_start * SECTOR, out, p.start * SECTOR, length, label, meter=meter)
    write_tables(plan, out)
    say("tables written: MBR entries + %d EBR sector(s)" % len(plan.logs))
    return copied


def allocated_bytes(path):
    st = os.stat(path)
    blocks = getattr(st, "st_blocks", None)
    return None if blocks is None else blocks * 512


# ============================================================================= ext4 tooling
def e2tool(name):
    """What starts the e2fsprogs tool `name`: the app's own copy when it names its folder
    (PAD_E2FSPROGS_DIR, a Mac: PAD-2817), whatever else is on PATH; else the name."""
    own = os.path.join(os.environ.get("PAD_E2FSPROGS_DIR") or "", name)
    return own if os.environ.get("PAD_E2FSPROGS_DIR") and os.path.isfile(own) else name


def need_tools(*names):
    missing = [n for n in names if shutil.which(e2tool(n)) is None]
    if missing:
        raise Refused("missing tool(s): %s (run this under WSL/Linux with e2fsprogs + util-linux)" % ", ".join(missing))


def fs_ref(image, offset):
    """The 'file?offset=N' form debugfs and e2fsck accept for a partition inside a whole-card image."""
    return image if not offset else "%s?offset=%d" % (image, offset)


def debugfs_read(ref, request):
    """Run one read-only debugfs request; return stdout bytes (the banner goes to stderr)."""
    r = subprocess.run([e2tool("debugfs"), "-R", request, ref], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    err = r.stderr.decode("utf-8", "replace")
    bad = [l for l in err.splitlines() if l and not l.startswith("debugfs ")]
    if r.returncode != 0 or bad:
        raise Refused("debugfs %r on %s failed: %s" % (request, ref, " | ".join(bad) or "rc=%d" % r.returncode))
    return r.stdout


def debugfs_cat(ref, path):
    return debugfs_read(ref, "cat " + path)


def debugfs_ls(ref, path):
    """-> [(inode, mode, uid, gid, name, size)] from 'ls -p' (the parseable form)."""
    out = []
    for line in debugfs_read(ref, "ls -p " + path).decode("utf-8", "replace").splitlines():
        f = line.split("/")
        if len(f) >= 7 and f[1].isdigit():
            out.append((int(f[1]), int(f[2], 8), int(f[3]), int(f[4]), f[5], int(f[6] or 0)))
    return out


def debugfs_exists(ref, path):
    r = subprocess.run([e2tool("debugfs"), "-R", "stat " + path, ref], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode == 0 and b"Inode:" in r.stdout


def debugfs_stat(ref, path):
    """-> {'mode': int, 'uid': int, 'gid': int, 'atime': int, 'ctime': int, 'mtime': int, 'link': str|None}"""
    txt = debugfs_read(ref, "stat " + path).decode("utf-8", "replace")
    info = {"link": None}
    m = re.search(r"Mode:\s+(0[0-7]+)", txt)
    if m:
        info["mode"] = int(m.group(1), 8)
    m = re.search(r"User:\s+(\d+)\s+Group:\s+(\d+)", txt)
    if m:
        info["uid"], info["gid"] = int(m.group(1)), int(m.group(2))
    for k in ("atime", "ctime", "mtime"):
        m = re.search(r"^\s*%s:\s+0x([0-9a-fA-F]+)" % k, txt, re.M)
        if m:
            info[k] = int(m.group(1), 16)
    m = re.search(r'Fast link dest: "([^"]*)"', txt)
    if m:
        info["link"] = m.group(1)
    m = re.search(r"Type:\s+(\w+)", txt)
    if m:
        info["type"] = m.group(1)
    return info


# ---- links on p2 (PAD-742) ---------------------------------------------------------------------
# Stern's own images carry /etc/init.d/game and game_monitor as plain files, but a card that has
# been on a machine can carry either as a LINK to the real script.  debugfs's cat and stat do not
# follow the last link of a path: cat reads the link's target text as block numbers and fails
# with "short read", and rm + write would replace the link with a file.  So every read and write
# of those scripts goes to the file the link leads to, and the link stays as the card had it.
#: How many links one path may pass through before it is called a loop (the kernel's own cap).
LINK_HOPS = 40


def resolve_link_path(path, readlink):
    """`path` (absolute) with every link along it followed, the way the machine's kernel would.
    `readlink(p)` -> the link's target, or None when p is not a link (or not there).  Pure.
    Refused when the links go round more than LINK_HOPS times."""
    parts = [c for c in path.split("/") if c]
    done, hops = [], 0
    while parts:
        c = parts.pop(0)
        if c == ".":
            continue
        if c == "..":
            if done:
                done.pop()
            continue
        target = readlink("/" + "/".join(done + [c]))
        if target is None:
            done.append(c)
            continue
        hops += 1
        if hops > LINK_HOPS:
            raise Refused("%s: more than %d links on the way (a loop)" % (path, LINK_HOPS))
        if target.startswith("/"):
            done = []
        parts = [x for x in target.split("/") if x] + parts
    return "/" + "/".join(done)


def _debugfs_stat_text(ref, path):
    """debugfs's stat of `path`, or "" when it is not there (no exception: a missing path is an
    answer here, not an error)."""
    r = subprocess.run([e2tool("debugfs"), "-R", "stat " + dq(path), ref], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    txt = r.stdout.decode("utf-8", "replace")
    return txt if r.returncode == 0 and "Inode:" in txt else ""


def debugfs_readlink(ref, path):
    """The target of the link at `path`, or None when `path` is no link (or is not there).  A
    fast link's target is in its inode; a longer one's is its data, which cat reads."""
    txt = _debugfs_stat_text(ref, path)
    if not re.search(r"Type:\s+symlink", txt):
        return None
    m = re.search(r'Fast link dest: "([^"]*)"', txt)
    if m:
        return m.group(1)
    return debugfs_cat(ref, path).decode("utf-8", "replace")


def p2_file(ref, path):
    """The regular file on the rootfs that `path` IS: `path` itself on a stock card, or the file
    its link leads to (PAD-742) - the one to read and rewrite.  Refused, naming the link, when
    it leads to no file on p2 (into another partition's mount point, or nowhere)."""
    real = resolve_link_path(path, lambda p: debugfs_readlink(ref, p))
    if re.search(r"Type:\s+regular", _debugfs_stat_text(ref, real)):
        return real
    if real == path:
        raise Refused("%s is missing from the rootfs (p2), or is not a file" % path)
    raise Refused("%s on this card is a link to %s, which is not a file on the rootfs (p2) - the "
                  "boot menu can only change a script that is on p2" % (path, real))


def dq(path):
    """A path as one debugfs argument.  debugfs parses its requests with libss, which honours
    double quotes - without them `write /tmp/my stage/x /usr/local/x` is three words, and a
    card or output under a directory with a space in its name ('D:\\Pinball\\TMNT 1987\\multi')
    put the staging directory exactly there."""
    if '"' in path:
        raise Refused("path %r: debugfs cannot take a double quote inside an argument" % path)
    return '"%s"' % path


def _debugfs_session(image, commands, way, write):
    """`commands` in one debugfs session, from a command file or (`way` "stdin") its standard
    input; "each": a session a command, up to the first that fails.  -> (exit code, output)"""
    argv = [e2tool("debugfs")] + (["-w"] if write else [])
    text = ("\n".join(commands) + "\n").encode("utf-8")
    if way == "each":
        rc, out = 0, ""
        for c in commands:
            r = subprocess.run(argv + ["-R", c, image], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            said = r.stdout.decode("utf-8", "replace")
            rc, out = r.returncode, out + said
            if rc != 0 or _debugfs_complaints(said):
                break
        return rc, out
    if way == "stdin":
        r = subprocess.run(argv + ["-f", "-", image], input=text, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return r.returncode, r.stdout.decode("utf-8", "replace")
    with tempfile.NamedTemporaryFile("wb", suffix=".debugfs", delete=False) as f:
        f.write(text)
        script = f.name
    try:
        r = subprocess.run(argv + ["-f", script, image], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    finally:
        os.unlink(script)
    return r.returncode, r.stdout.decode("utf-8", "replace")


def _debugfs_way(image):
    """How debugfs takes a run of commands here.  A Mac's Write has ended at a debugfs that would
    not start on its command file (PAD-2817), so there a reading session settles it first: a
    writing one is never tried twice.  PAD_PINNED_DIRECT=1/0 says so for any system."""
    v = os.environ.get("PAD_PINNED_DIRECT", "")
    if v == "0" or (v != "1" and sys.platform != "darwin"):
        return "file"
    for way in ("file", "stdin"):
        rc, out = _debugfs_session(image, ["stats -h"], way, False)
        if rc == 0:
            return way
        sys.stderr.write("debugfs would not read its commands from %s (exit %d): %s\n"
                         % ("a file" if way == "file" else "standard input", rc, out.strip()[-500:]))
    return "each"


def debugfs_write_script(image, commands):
    """Run a debugfs -w script.  debugfs exits 0 whatever happened, so every output line that is not
    the banner or an 'Allocated inode' note is treated as an error."""
    rc, out = _debugfs_session(image, commands, _debugfs_way(image), True)
    bad = _debugfs_complaints(out)
    if rc != 0 or bad:
        raise Refused("debugfs -w reported: %s" % (" | ".join(bad) or "rc=%d" % rc))
    return out


def _debugfs_complaints(out):
    """The lines of a writing session's output that are not ones it prints when all went well."""
    bad = []
    for l in out.splitlines():
        s = l.strip()
        if not s or s.startswith("debugfs ") or s.startswith("Allocated inode:") or s.startswith("debugfs:"):
            continue
        bad.append(s)
    return bad


def e2fsck(ref):
    """-> (rc, output); rc 0 is clean."""
    r = subprocess.run([e2tool("e2fsck"), "-fn", ref], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    txt = r.stdout.decode("utf-8", "replace")
    if "The physical size of the device is" in txt:
        # -n answers "Abort? no" and can go on to call the filesystem clean (rc 0); every block
        # past the partition's end then fails to read later as a bare "short read" (PAD-742)
        return max(r.returncode, 4), "the filesystem is bigger than its partition:\n" + txt
    return r.returncode, txt


def e2fsck_blocks(txt):
    """(used, total) blocks from e2fsck's summary line ('...: 4493/86016 files (...), 145489/344064 blocks')."""
    m = re.search(r"(\d+)/(\d+) blocks", txt)
    if not m:
        raise Refused("e2fsck printed no 'used/total blocks' line:\n%s" % txt.strip())
    return int(m.group(1)), int(m.group(2))


def ext_block_size(path, offset=0):
    with open(path, "rb") as f:
        f.seek(offset + 1024 + 0x18)
        return 1024 << struct.unpack("<I", f.read(4))[0]


def debugfs_rdump(ref, src, dest, meter=None):
    """`rdump <src> <dest>` out of a read-only filesystem (symlinks come out as symlinks -
    measured).  As an ordinary user debugfs cannot chown what it extracts and says so on stderr
    for every entry; those lines are the expected noise, anything else is an error.

    `meter` follows the extraction WHILE IT RUNS - debugfs says nothing about its own progress
    and a games tree is gigabytes, so without this the longest step of a build is a silent
    one (see :func:`run_metered`)."""
    rc, out, err_b = run_metered([e2tool("debugfs"), "-R", "rdump %s %s" % (dq(src), dq(dest)), ref], meter)
    err = err_b.decode("utf-8", "replace") + out.decode("utf-8", "replace")
    bad = [l for l in err.splitlines()
           if l.strip() and not l.startswith("debugfs ") and "while changing ownership" not in l]
    if rc != 0 or bad:
        raise Refused("debugfs rdump %s -> %s failed: %s" % (src, dest, " | ".join(bad) or "rc=%d" % rc))


def debugfs_walk(ref, sub="/"):
    """Every entry under `sub`, recursively: [(relative path, inode, mode, uid, gid, size)].
    Symlinks are listed and not followed; directories are descended."""
    out = []
    for ino, mode, uid, gid, name, size in debugfs_ls(ref, sub):
        if name in (".", ".."):
            continue
        rel = (sub.rstrip("/") + "/" + name).lstrip("/")
        out.append((rel, ino, mode, uid, gid, size))
        if statmod.S_ISDIR(mode):
            out += debugfs_walk(ref, "/" + rel)
    return out


# ============================================================================= injection
def selector_file_version(path):
    """(major, minor, ...) from a codeselect binary's own version string, or None when the
    file does not carry one.  The binary says what it is; a card's build.json is a record
    of what someone meant to put there."""
    try:
        with open(path, "rb") as f:
            blob = f.read(SELECTOR_VERSION_MAX)
    except OSError:
        return None
    m = SELECTOR_VERSION_RE.search(blob)
    if not m:
        return None
    try:
        return tuple(int(x) for x in m.group(1).decode("ascii").split("."))
    except ValueError:
        return None


def check_selector_reads_conf(binary, conf_text):
    """Refuse to write a conf the menu that will read it cannot understand.

    Only `group=` needs this so far: every other key this tool writes is either older than
    the selector or ignored by one that does not know it, which is what "unknown keys are
    ignored so the file can grow" buys.  A group is different because dropping it does not
    degrade the menu, it changes which images the card offers at all."""
    if "\nedition=%s|" % EDITION_PAD_STORE in "\n" + conf_text:
        # Simon (2026-12-03): an older menu cannot read the pick from the runtime's settings file and shows itself
        ver = selector_file_version(binary)
        if ver is None or ver < SELECTOR_EDITION_PAD_VERSION:
            raise Refused("this card needs codeselect %s or later to boot by EDITION kept in PAD's settings file, "
                          "and %s is %s; rebuild the selector with %s"
                          % (".".join(str(x) for x in SELECTOR_EDITION_PAD_VERSION), binary,
                             "unversioned" if ver is None else ".".join(str(x) for x in ver),
                             os.path.join(HERE, "buildselect.sh")))
    if "\nedition=" in "\n" + conf_text:
        # PAD-495: an older menu ignores the key and shows itself, so the card would not be the
        # editions card that was asked for
        ver = selector_file_version(binary)
        if ver is None or ver < SELECTOR_EDITION_VERSION:
            raise Refused("this card needs codeselect %s or later to boot by the game's EDITION "
                          "setting, and %s is %s; rebuild the selector with %s"
                          % (".".join(str(x) for x in SELECTOR_EDITION_VERSION), binary,
                             "unversioned" if ver is None else ".".join(str(x) for x in ver),
                             os.path.join(HERE, "buildselect.sh")))
    if "\ngroup=" not in "\n" + conf_text:
        return
    ver = selector_file_version(binary)
    if ver is None:
        raise Refused("%s carries no version string, so it cannot be shown to read a group= line; "
                      "rebuild the selector with %s" % (binary, os.path.join(HERE, "buildselect.sh")))
    if ver < SELECTOR_GROUP_VERSION:
        raise Refused("this menu needs codeselect %s or later to read a group= line, and %s is %s; "
                      "rebuild the selector with %s"
                      % (".".join(str(x) for x in SELECTOR_GROUP_VERSION), binary,
                         ".".join(str(x) for x in ver), os.path.join(HERE, "buildselect.sh")))


def stage_selector(selector_dir, stage, conf_text, hooked_game, media_files=None, manifests=None,
                   game_path=GAME_SCRIPT):
    """Copy the selector files into `stage` with their FINAL modes (debugfs write copies the source
    mode).  `media_files` ({name: source path}, from plan_media) go to stage/media/<name> and
    MEDIA_DIR/<name> on the card, 0644.  `manifests` ({name: text or bytes}, from
    selector_manifests) are the JSON sidecars and land BESIDE images.conf - in SELECT_DIR, never
    in MEDIA_DIR, so the selector's media scan never sees them.  -> [(staged path, card path, mode)]."""
    if not os.path.isdir(selector_dir):
        # THE ONE REFUSAL A PERSON WHO HAS NEVER BUILT THE SELECTOR MEETS, so it names the
        # script that makes one rather than only the directory that is missing (PAD-105: a
        # user pressed Build, got this after the plan, and had nothing to act on).
        raise Refused("selector dir %s is not a directory - the boot menu program is built and "
                      "installed there by %s (or ensureselect.sh, which does it only when it is "
                      "missing)" % (selector_dir, os.path.join(HERE, "buildselect.sh")))
    items = []
    for name, (card, mode, required) in SELECTOR_FILES.items():
        src = os.path.join(selector_dir, name)
        if not os.path.isfile(src):
            if name == "font.ttf" and os.path.isfile(HOST_FONT):
                say("selector dir has no font.ttf; using the host's %s" % HOST_FONT)
                src = HOST_FONT
            elif required:
                raise Refused("selector dir %s lacks %s - rebuild it with %s"
                              % (selector_dir, name, os.path.join(HERE, "buildselect.sh")))
            else:
                continue
        dst = os.path.join(stage, name)
        shutil.copyfile(src, dst)
        os.chmod(dst, mode)
        items.append((dst, SELECT_DIR + "/" + card, mode))
    # THE CONF AND THE PROGRAM THAT READS IT GO ON THE CARD TOGETHER, so this is the one
    # place that can hold them to each other.
    check_selector_reads_conf(os.path.join(stage, "codeselect"), conf_text)
    conf = os.path.join(stage, "images.conf")
    with open(conf, "w", newline="\n") as f:
        f.write(conf_text)
    os.chmod(conf, 0o644)
    items.append((conf, SELECT_DIR + "/images.conf", 0o644))
    for name, text in (manifests or {}).items():
        if name not in SIDECAR_MANIFESTS:
            raise Refused("%r is not one of the selector's JSON sidecars %r" % (name, list(SIDECAR_MANIFESTS)))
        dst = os.path.join(stage, name)
        with open(dst, "wb") as f:                       # bytes: a carried-through media.json is verbatim
            f.write(text if isinstance(text, bytes) else text.encode("utf-8"))
        os.chmod(dst, 0o644)
        items.append((dst, SELECT_DIR + "/" + name, 0o644))
    if media_files:
        mdir = os.path.join(stage, "media")
        os.makedirs(mdir, exist_ok=True)
        for name, src in media_files.items():
            if not MEDIA_NAME_RE.match(name):
                raise Refused("media %r: names must match ^[A-Za-z0-9._-]+$" % name)
            dst = os.path.join(mdir, name)
            shutil.copyfile(src, dst)
            os.chmod(dst, 0o644)
            items.append((dst, MEDIA_DIR + "/" + name, 0o644))
    game = os.path.join(stage, "game")
    with open(game, "wb") as f:
        f.write(hooked_game.encode("utf-8"))
    os.chmod(game, 0o755)
    items.append((game, game_path, 0o755))           # the script itself, past any link (PAD-742)
    return items


def inject_commands(items, existing, times, existing_media=None, game_path=GAME_SCRIPT):
    """The debugfs -w script for one injection (pure, so it is testable without debugfs).

    items           [(staged native path, card path, mode)] from stage_selector
    existing        FILE names already in SELECT_DIR (removed first), or None when the directory
                    is missing; 'media' (a directory) is never in this list
    times           the game script's {atime, ctime, mtime} to put back
    existing_media  the names inside MEDIA_DIR when that directory is to be REPLACED (each is
                    rm'd, then the directory rmdir'd - debugfs's rm cannot take a directory);
                    None leaves an existing media directory alone
    game_path       where the game script really is (p2_file: past a link, PAD-742)
    MEDIA_DIR is mkdir'd (+ 040755 root:root) exactly when an item lands in it.
    Every path is double-quoted (dq): the staged path is a NATIVE path and may hold a space."""
    cmds = []
    if existing is None:
        cmds.append("mkdir " + dq(SELECT_DIR))
    else:
        for name in existing:
            cmds.append("rm " + dq(SELECT_DIR + "/" + name))
    if existing_media is not None:
        for name in existing_media:
            cmds.append("rm " + dq(MEDIA_DIR + "/" + name))
        cmds.append("rmdir " + dq(MEDIA_DIR))
    cmds.append("rm " + dq(game_path))
    media_items = [it for it in items if it[1].startswith(MEDIA_DIR + "/")]
    if media_items:
        cmds.append("mkdir " + dq(MEDIA_DIR))
    for staged, card, _mode in items:
        cmds.append("write %s %s" % (dq(staged), dq(card)))
    cmds.append("set_inode_field %s mode 040755" % dq(SELECT_DIR))
    cmds.append("set_inode_field %s uid 0" % dq(SELECT_DIR))
    cmds.append("set_inode_field %s gid 0" % dq(SELECT_DIR))
    if media_items:
        cmds.append("set_inode_field %s mode 040755" % dq(MEDIA_DIR))
        cmds.append("set_inode_field %s uid 0" % dq(MEDIA_DIR))
        cmds.append("set_inode_field %s gid 0" % dq(MEDIA_DIR))
    for _staged, card, mode in items:
        cmds.append("set_inode_field %s mode 0%o" % (dq(card), statmod.S_IFREG | mode))
        cmds.append("set_inode_field %s uid 0" % dq(card))
        cmds.append("set_inode_field %s gid 0" % dq(card))
    for k in ("atime", "ctime", "mtime"):
        if k in times:
            cmds.append("set_inode_field %s %s @%d" % (dq(game_path), k, times[k]))
    return cmds


def read_mode_set(path):
    """{name: (bytes, mode)} - the custom modes on a source card's rootfs (PADMODE_DIR), {} when
    it carries none.  Plain files only, by the names the selector's own media accepts."""
    # like the version read, it never breaks a plan: a card (or a host without debugfs) that
    # cannot be read is a card with no modes to carry
    try:
        ref = select_ref(path)
        if not debugfs_exists(ref, PADMODE_DIR):
            return {}
        out = {}
        for e in debugfs_ls(ref, PADMODE_DIR):
            name = e[4]
            if name in (".", "..") or statmod.S_ISDIR(e[1]) or not MEDIA_NAME_RE.match(name):
                continue
            if name == PADMODE_BUNDLE:
                continue                    # PAD-432: the project's copy, never read on the machine
            out[name] = (debugfs_cat(ref, PADMODE_DIR + "/" + name), 0o755 if name.endswith(".so") else 0o644)
        return out
    except Exception as e:
        say("custom modes on %s could not be read (%s: %s): none are carried" % (path, type(e).__name__, e))
        return {}


def mode_summary(names):
    """'2 mode files, 1 code mode' for a set's file names - what the report and inspect say."""
    names = list(names or [])
    cfgs = len([n for n in names if n.endswith(".cfg") and n != "stock.cfg"])
    codes = len([n for n in names if n.endswith(".assets")])
    return "%d mode file%s, %d code mode%s" % (cfgs, "" if cfgs == 1 else "s", codes, "" if codes == 1 else "s")


def card_mode_summary(ref, index):
    """What custom modes image `index` of a BUILT card runs (its set under MODES_DIR, image 0's
    on the rootfs itself) as :func:`mode_summary` says it, or None when it runs none."""
    d = PADMODE_DIR if index == 0 else "%s/img%d" % (MODES_DIR, index)
    try:
        if not debugfs_exists(ref, d + "/mode.so"):
            return None
        return mode_summary(e[4] for e in debugfs_ls(ref, d) if e[4] not in (".", ".."))
    except Exception:
        return None


def carries_modes(mode_set):
    """A set counts as modes when it has the object the hook preloads."""
    return "mode.so" in (mode_set or {})


def plan_mode_sets(sources):
    """[{name: (bytes, mode)}] per image, read off each SOURCE card's rootfs.  Image 0's is
    read too (to report it), though its set is already where its card put it."""
    return [read_mode_set(source_file(p)) if p and os.path.isfile(source_file(p)) else {} for p in sources]


def stage_mode_sets(mode_sets, stage):
    """Stage images 1..N's mode sets -> [(staged path, card path, mode)] under MODES_DIR/img<N>/."""
    items = []
    for i, ms in enumerate(mode_sets or []):
        if i == 0 or not carries_modes(ms):
            continue
        d = os.path.join(stage, "modes", "img%d" % i)
        os.makedirs(d, exist_ok=True)
        for name in sorted(ms):
            data, mode = ms[name]
            dst = os.path.join(d, name)
            with open(dst, "wb") as f:
                f.write(data)
            items.append((dst, "%s/img%d/%s" % (MODES_DIR, i, name), mode))
    return items


def mode_set_commands(items, existing, need_padmode_dir, monitor=None):
    """The debugfs -w script for MODES_DIR (pure).  `existing` = {subdir: [file names]} already
    under MODES_DIR, or None when there is none; every one is removed first, so the card holds
    exactly the sets asked for.  MODES_DIR/none is always made (the empty set an image with no
    modes of its own is given).  `need_padmode_dir` mkdirs PADMODE_DIR (the mountpoint the bind
    needs on a card whose primary carries no modes); `monitor` = (staged path, times[, path])
    rewrites GAME_MONITOR - or `path`, the file it links to (PAD-742) - with the preload hook,
    its clocks put back."""
    cmds = []
    for sub, names in sorted((existing or {}).items()):
        for n in names:
            cmds.append("rm " + dq("%s/%s/%s" % (MODES_DIR, sub, n)))
        cmds.append("rmdir " + dq("%s/%s" % (MODES_DIR, sub)))
    if existing is None:
        cmds.append("mkdir " + dq(MODES_DIR))
    subs = ["none"] + sorted({c.split("/")[-2] for (_s, c, _m) in items})
    dirs = [MODES_DIR] + ["%s/%s" % (MODES_DIR, x) for x in subs]
    cmds += ["mkdir " + dq(d) for d in dirs[1:]]
    if need_padmode_dir:
        cmds.append("mkdir " + dq(PADMODE_DIR))
        dirs.append(PADMODE_DIR)
    for staged, card, _mode in items:
        cmds.append("write %s %s" % (dq(staged), dq(card)))
    for d in dirs:
        cmds += ["set_inode_field %s mode 040755" % dq(d), "set_inode_field %s uid 0" % dq(d),
                 "set_inode_field %s gid 0" % dq(d)]
    for _staged, card, mode in items:
        cmds += ["set_inode_field %s mode 0%o" % (dq(card), statmod.S_IFREG | mode),
                 "set_inode_field %s uid 0" % dq(card), "set_inode_field %s gid 0" % dq(card)]
    if monitor is not None:
        staged, times = monitor[:2]
        mon = dq(monitor[2] if len(monitor) > 2 else GAME_MONITOR)
        cmds += ["rm " + mon, "write %s %s" % (dq(staged), mon),
                 "set_inode_field %s mode 0100755" % mon,
                 "set_inode_field %s uid 0" % mon, "set_inode_field %s gid 0" % mon]
        for k in ("atime", "ctime", "mtime"):
            if k in times:
                cmds.append("set_inode_field %s %s @%d" % (mon, k, times[k]))
    return cmds


def mode_set_removal(existing):
    """The debugfs -w script that takes MODES_DIR off p2 altogether (pure) - a card rebuilt with
    no custom modes on any image carries none of this, byte for byte a card from before it."""
    cmds = []
    for sub, names in sorted((existing or {}).items()):
        for n in names:
            cmds.append("rm " + dq("%s/%s/%s" % (MODES_DIR, sub, n)))
        cmds.append("rmdir " + dq("%s/%s" % (MODES_DIR, sub)))
    cmds.append("rmdir " + dq(MODES_DIR))
    return cmds


def _existing_mode_sets(p2_image):
    """{subdir: [file names]} under MODES_DIR on this p2, or None when it has none."""
    if not debugfs_exists(p2_image, MODES_DIR):
        return None
    out = {}
    for e in debugfs_ls(p2_image, MODES_DIR):
        if e[4] in (".", "..") or not statmod.S_ISDIR(e[1]):
            continue
        out[e[4]] = [f[4] for f in debugfs_ls(p2_image, MODES_DIR + "/" + e[4])
                     if f[4] not in (".", "..")]
    return out


def mode_sets_moved(card, mode_sets):
    """The images (1..N) whose custom modes on the card are not the ones their source carries
    now (PAD-1386) - an image swapped for another build, or a source whose modes were edited,
    keeps the OLD image's modes until the menu is injected again, and an update decides that
    inject from the image list and the menu text alone.  Compared by name and bytes against
    MODES_DIR/img<N> on the card's p2; an unreadable card counts every image as moved (an
    inject too many costs seconds, a missed one runs the wrong modes)."""
    if not mode_sets:
        return []
    try:
        ref = select_ref(card)
    except Exception:                                    # noqa: BLE001 - see above
        return [i for i in range(1, len(mode_sets))]
    return mode_sets_moved_on(ref, mode_sets)


def mode_sets_moved_on(ref, mode_sets):
    """:func:`mode_sets_moved` on a p2 already found (a debugfs reference)."""
    try:
        have = _existing_mode_sets(ref) or {}
    except Exception:                                    # noqa: BLE001
        return [i for i in range(1, len(mode_sets or []))]
    moved = []
    for i, ms in enumerate(mode_sets):
        if i == 0:
            continue
        want = {n: v[0] for n, v in (ms or {}).items()} if carries_modes(ms) else {}
        sub = "img%d" % i
        names = sorted(have.get(sub) or [])
        if names != sorted(want):
            moved.append(i)
            continue
        try:
            if any(debugfs_cat(ref, "%s/%s/%s" % (MODES_DIR, sub, n)) != want[n] for n in names):
                moved.append(i)
        except Exception:                                # noqa: BLE001
            moved.append(i)
    return moved


def inject_mode_sets(p2_image, mode_sets, stage_dir):
    """Write images 1..N's own mode sets into p2 (MODES_DIR), and - when any extra image carries
    modes - make sure the rootfs can preload them: PADMODE_DIR exists (the bind's mountpoint)
    and GAME_MONITOR carries the preload hook.  -> [(staged, card path, mode)] written."""
    import modehook
    existing = _existing_mode_sets(p2_image)
    if not any(carries_modes(ms) for ms in mode_sets or []):
        if existing is not None:
            debugfs_write_script(p2_image, mode_set_removal(existing))
            say("no image carries custom modes: %s taken off the card" % MODES_DIR)
        return []
    items = stage_mode_sets(mode_sets, stage_dir)
    need_dir = bool(items) and not debugfs_exists(p2_image, PADMODE_DIR)
    monitor = None
    if items:
        try:
            mpath = p2_file(p2_image, GAME_MONITOR)        # past a link (PAD-742)
        except Refused:
            mpath = None
        mon = debugfs_cat(p2_image, mpath) if mpath else b""
        if not mon:
            raise Refused("an extra image carries custom modes but p2 has no %s to preload them from"
                          % GAME_MONITOR)
        if not modehook.has_hook(mon):
            try:
                hooked = modehook.hook_game_monitor(mon.decode("utf-8", "replace"))
            except modehook.Refused as e:
                raise Refused(str(e))
            p = os.path.join(stage_dir, "game_monitor")
            with open(p, "wb") as f:
                f.write(hooked.encode("utf-8"))
            monitor = (p, debugfs_stat(p2_image, mpath), mpath)
    debugfs_write_script(p2_image, mode_set_commands(items, existing, need_dir, monitor))
    for staged, card, _mode in items:
        with open(staged, "rb") as f:
            if debugfs_cat(p2_image, card) != f.read():
                raise Refused("%s read back differs from %s" % (card, staged))
    for i, ms in enumerate(mode_sets or []):
        if carries_modes(ms):
            say("image %d carries custom modes (%d file%s)%s" % (
                i, len(ms), "" if len(ms) == 1 else "s",
                ": its card's own, already in place" if i == 0 else
                ": copied to %s/img%d, bound over %s when it boots" % (MODES_DIR, i, PADMODE_DIR)))
    if monitor is not None:
        say("%s hooked to preload the booted image's modes" % GAME_MONITOR)
    return items


def ensure_menu_hook(p2_image, stage_dir):
    """PAD-1309: give GAME_MONITOR the multi-boot preload block (modehook.MENU_HOOK_LINES), so
    MENU_SO - and an image's own mode.so, when it has one - is preloaded into the game, its
    clocks put back.  Already there: nothing written.  A card whose game_monitor is not the
    stock loop keeps it, and the build says that card has no way back to the menu without a
    power cycle - never a refusal: the menu itself still works.  -> True when hooked."""
    import modehook
    try:
        mpath = p2_file(p2_image, GAME_MONITOR)            # past a link (PAD-742)
    except Refused:
        mpath = None
    mon = debugfs_cat(p2_image, mpath) if mpath else b""
    if not mon:
        say("no %s on p2: holding BACK cannot restart this card into the menu" % GAME_MONITOR)
        return False
    if modehook.has_menu_hook(mon):
        return True
    try:
        hooked = modehook.hook_game_monitor(mon.decode("utf-8", "replace"), menu=True)
    except modehook.Refused as e:
        say("%s - holding BACK cannot restart this card into the menu" % e)
        return False
    p = os.path.join(stage_dir, "game_monitor.menu")
    with open(p, "wb") as f:
        f.write(hooked.encode("utf-8"))
    times = debugfs_stat(p2_image, mpath)
    mon_q = dq(mpath)
    cmds = ["rm " + mon_q, "write %s %s" % (dq(p), mon_q),
            "set_inode_field %s mode 0100755" % mon_q,
            "set_inode_field %s uid 0" % mon_q, "set_inode_field %s gid 0" % mon_q]
    cmds += ["set_inode_field %s %s @%d" % (mon_q, k, times[k])
             for k in ("atime", "ctime", "mtime") if k in times]
    debugfs_write_script(p2_image, cmds)
    if debugfs_cat(p2_image, mpath) != hooked.encode("utf-8"):
        raise Refused("%s read back differs from the hooked copy" % mpath)
    say("%s hooked: holding BACK on the coin door (Hold BACK, back_hold=) restarts the machine into the menu"
        % GAME_MONITOR)
    return True


UPDATE_SCRIPT = "/etc/init.d/update"
#: core/update_guard.PROGRAMS: the game programs whose automatic install is off, one "path size offset word" a
#: line; with one of them on /games the guard lets INSTALL pressed twice through
GUARD_PROGRAMS = "/etc/pad-update-guard.programs"


def _updateguard():
    """The update guard's block (updateguard.py beside this file), imported when first needed."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import updateguard
    return updateguard


def guard_programs(card, plan=None):
    """The update guard's programs list for *card*: a line for every games tree whose program has Stern's
    automatic update install off (:func:`auto_update_overlay`), as the tree reads at run time - the menu mounts
    the chosen game on /games before the updater starts (/etc/init.d/game).  The same program twice is one line.
    Never raises: '' when nothing could be read."""
    _v, _s, ext4, _adj = _stern_plugins()
    try:
        from pinball_decryptor.plugins.stern import auto_update
    except Exception:                                    # noqa: BLE001
        return ""
    lines = []
    try:
        trees = card_trees(card, plan)
    except Exception:                                    # noqa: BLE001 - a card this cannot read lists nothing
        return ""
    for _i, part, sub in trees:
        try:
            f, r = open_source(card, part)
            with f:
                _title, gpath, _gino, gnode = tree_game(r, tree_root_inode(r, sub))
                elf = r.read_file_bytes(gnode)
            site = auto_update.site(elf)
        except Exception:                                # noqa: BLE001 - one odd tree is left out
            continue
        if site and site.get("state") == "off":
            line = "/games/%s %d %d %s" % (gpath, len(elf), site["off"], elf[site["off"]:site["off"] + 4].hex())
            if line not in lines:
                lines.append(line)
    return "".join(x + "\n" for x in lines)


def write_guard_programs(p2_image, stage_dir, text):
    """Put the programs list *text* on the rootfs image *p2_image* (root's, 0644), or take it away when empty."""
    try:
        old = debugfs_cat(p2_image, GUARD_PROGRAMS) if debugfs_exists(p2_image, GUARD_PROGRAMS) else None
    except Refused:
        old = None
    data = text.encode("utf-8")
    if (old or b"") == data and (old is not None or not data):
        return
    q = dq(GUARD_PROGRAMS)
    cmds = ["rm " + q] if old is not None else []
    if data:
        p = os.path.join(stage_dir, "pad-update-guard.programs")
        with open(p, "wb") as f:
            f.write(data)
        cmds += ["write %s %s" % (dq(p), q), "set_inode_field %s mode 0%o" % (q, statmod.S_IFREG | 0o644),
                 "set_inode_field %s uid 0" % q, "set_inode_field %s gid 0" % q]
    debugfs_write_script(p2_image, cmds)
    if data and debugfs_cat(p2_image, GUARD_PROGRAMS) != data:
        raise Refused("%s read back differs from the list written" % GUARD_PROGRAMS)
    if data:
        say("%s: %d game program(s) with Stern's automatic update install off - INSTALL pressed twice in the "
            "service menu installs a Stern update" % (GUARD_PROGRAMS, len(text.splitlines())))


def ensure_update_guard(p2_image, stage_dir):
    """PAD-1585: guard Stern's /etc/init.d/update on the rootfs image *p2_image* (updateguard.py), so a Stern
    update on a USB stick or from Insider Connected is never installed over this card - on a multi-boot card it
    would land in whichever game booted, and on a compact card in every game through the shared files.  Already
    guarded: nothing written.  An updater that is not Stern's is left alone and said.  -> True when guarded."""
    ug = _updateguard()
    try:
        upath = p2_file(p2_image, UPDATE_SCRIPT)
    except Refused:
        say("no %s on p2: nothing to guard" % UPDATE_SCRIPT)
        return False
    old = debugfs_cat(p2_image, upath)
    if ug.has_guard(old):
        return True
    try:
        guarded = ug.guard_script(old)
    except ug.NotStern as e:
        say("%s - a Stern update on this card would install over it" % e)
        return False
    p = os.path.join(stage_dir, "update.guarded")
    with open(p, "wb") as f:
        f.write(guarded.encode("utf-8"))
    st = debugfs_stat(p2_image, upath)
    q = dq(upath)
    mode = (st.get("mode") or 0o755) & 0o7777
    cmds = ["rm " + q, "write %s %s" % (dq(p), q),
            "set_inode_field %s mode 0%o" % (q, statmod.S_IFREG | mode),
            "set_inode_field %s uid %d" % (q, st.get("uid", 0)), "set_inode_field %s gid %d" % (q, st.get("gid", 0))]
    cmds += ["set_inode_field %s %s @%d" % (q, k, st[k]) for k in ("atime", "ctime", "mtime") if k in st]
    debugfs_write_script(p2_image, cmds)
    if debugfs_cat(p2_image, upath) != guarded.encode("utf-8"):
        raise Refused("%s read back differs from the guarded copy" % upath)
    say("%s guarded: a Stern update on a USB stick or from Insider Connected is not installed over this card"
        % UPDATE_SCRIPT)
    return True


def _unguarded_rec(path, offset, size, rec):
    """The manifest record of the card's /etc/init.d/update as Stern's own script (the guard taken out), so
    p2_digest reads a guarded card as its unguarded source.  *rec* back unchanged when it is not guarded."""
    ug = _updateguard()
    _v, _s, ext4, _a = _stern_plugins()
    try:
        with open(path, "rb") as f:
            r = ext4.Ext4Reader(f, offset, size)
            node = r.read_inode(2)
            for name in UPDATE_SCRIPT.strip("/").split("/"):
                ino = next((i for nm, i, _t in r._iter_dir(node) if nm == name), None)
                if ino is None:
                    return rec
                node = r.read_inode(ino)
            if not statmod.S_ISREG(node["mode"]) or node["size"] > 256 * 1024:
                return rec
            text = r.read_file_bytes(node)
    except Exception:
        return rec
    if not ug.has_guard(text):
        return rec
    plain = ug.strip_guard(text).encode("utf-8")
    return rec._replace(sha256=hashlib.sha256(plain).hexdigest(), size=len(plain))


def inject_into_p2(p2_image, selector_dir, conf_text, stage_dir, media_files=None, replace_media=False,
                   manifests=None, mode_sets=None, programs=None):
    """Modify an extracted rootfs image in place: /usr/local/codeselect/* (+ media/, + the JSON
    sidecars `manifests` names) and the hooked game script.  Idempotent (existing files are
    removed first; an existing media directory is
    replaced when media is staged or `replace_media` asks, else left alone).  Refuses to fill p2
    past its free space.  Verifies by e2fsck -fn and full read-back."""
    need_tools("debugfs", "e2fsck")
    rc, txt = e2fsck(p2_image)
    if rc != 0:
        raise Refused("p2 is not clean before injection (e2fsck rc=%d):\n%s" % (rc, txt))
    used, total = e2fsck_blocks(txt)
    bs = ext_block_size(p2_image)
    free = (total - used) * bs
    margin = min(P2_FREE_MARGIN, total * bs // 20)          # 8 MiB, or 5% of a small (synthetic) p2
    game = p2_file(p2_image, GAME_SCRIPT)
    orig = debugfs_cat(p2_image, game)
    if not orig:
        raise Refused("%s is empty or missing in p2" % game)
    times = debugfs_stat(p2_image, game)
    hooked = hook_game_script(orig)
    items = stage_selector(selector_dir, stage_dir, conf_text, hooked, media_files, manifests, game_path=game)
    existing = existing_media = None
    reclaim = len(orig)                                    # the game script is rm'd and rewritten
    if debugfs_exists(p2_image, SELECT_DIR):
        ents = [e for e in debugfs_ls(p2_image, SELECT_DIR) if e[4] not in (".", "..")]
        existing = [e[4] for e in ents if not statmod.S_ISDIR(e[1])]
        reclaim += sum(e[5] for e in ents if not statmod.S_ISDIR(e[1]))
        has_media = any(e[4] == "media" and statmod.S_ISDIR(e[1]) for e in ents)
        if has_media and (media_files or replace_media):
            ments = [e for e in debugfs_ls(p2_image, MEDIA_DIR) if e[4] not in (".", "..")]
            existing_media = [e[4] for e in ments]
            reclaim += sum(e[5] for e in ments)
    if mode_sets is not None:
        # PAD-1715: a list replaces every mode set p2 carries (mode_set_commands removes each file first), so the old
        # sets' room is free again: counting only the menu's files refused re-injecting the same 120 MB of modes into
        # a p2 that held them with 70 MB to spare
        for sub, names in sorted((_existing_mode_sets(p2_image) or {}).items()):
            d = "%s/%s" % (MODES_DIR, sub)
            reclaim += sum(e[5] for e in debugfs_ls(p2_image, d)
                           if e[4] in names and not statmod.S_ISDIR(e[1]))
    staged_bytes = sum(os.path.getsize(s) for (s, _c, _m) in items)
    # PAD-226: the extra images' own mode sets land on this p2 too
    staged_bytes += sum(len(data) for ms in (mode_sets or [])[1:] if carries_modes(ms)
                        for (data, _mode) in ms.values())
    if staged_bytes > free + reclaim - margin:
        raise Refused("p2 has %d KB free (+ %d KB the re-injection frees) and the injection needs %d KB (+ %d KB margin)"
                      % (free >> 10, reclaim >> 10, staged_bytes >> 10, margin >> 10))
    debugfs_write_script(p2_image, inject_commands(items, existing, times, existing_media, game_path=game))
    if mode_sets is not None:
        # PAD-226: None leaves what the card holds (a menu-only inject); a list is the whole answer
        mdir = os.path.join(stage_dir, "modesets")
        os.makedirs(mdir, exist_ok=True)
        inject_mode_sets(p2_image, mode_sets, mdir)
    if any(c == MENU_SO for (_s, c, _m) in items):
        ensure_menu_hook(p2_image, stage_dir)
    if ensure_update_guard(p2_image, stage_dir) and programs is not None:   # PAD-1585
        write_guard_programs(p2_image, stage_dir, programs)
    rc, txt = e2fsck(p2_image)
    if rc != 0:
        raise Refused("p2 is not clean after injection (e2fsck rc=%d):\n%s" % (rc, txt))
    for staged, card, mode in items:
        back = debugfs_cat(p2_image, card)
        if hashlib.md5(back).hexdigest() != md5_file(staged):
            raise Refused("%s read back differs from %s" % (card, staged))
        st = debugfs_stat(p2_image, card)
        if st.get("mode") != mode or st.get("uid") != 0 or st.get("gid") != 0:
            raise Refused("%s has mode %o uid %s gid %s after injection" % (card, st.get("mode", 0), st.get("uid"), st.get("gid")))
    after = debugfs_stat(p2_image, game)
    nmedia = len([1 for (_s, c, _m) in items if c.startswith(MEDIA_DIR + "/")])
    say("injected %d files (%d media, %d KB); %s hook %s; game script times %s; p2 had %d KB free" %
        (len(items), nmedia, staged_bytes >> 10, game, "present" if has_hook(hooked) else "MISSING",
         "kept" if all(after.get(k) == times.get(k) for k in ("atime", "ctime", "mtime") if k in times) else "changed",
         free >> 10))
    return [card for (_s, card, _m) in items]


# ============================================================================= the test card
#: A TEST CARD (PAD-1279): the boot menu's Settings screens and nothing else, on a card small
#: enough to write in a minute.  p1 (boot) and p2 (the rootfs, with the selector injected) are
#: copied from ANY Spike 2 card - the kernel and rootfs are the platform's, not the title's - and
#: p3 (/games), p5 (/data) and p6 (/dump) are fresh, small and empty: fstab mounts all three by
#: device, nothing at boot formats or needs them, and the only scripts that read /games (the
#: game launcher and the updater, /etc/init.d/game's last section) run after the menu, which on a
#: test card never hands over.  One pseudo-image, TEST CARD, carries the colour profile its
#: Color correction starts from, so a profile can be tuned on the machine itself.
TESTCARD_P3_MIB = 64
TESTCARD_DATA_MIB = 128
TESTCARD_DUMP_MIB = 128
TESTCARD_TITLE = "TEST CARD"
TESTCARD_SUBTITLE = "color profile and test pictures"
TESTCARD_DEVICE = "/dev/mmcblk0p3"
#: what Color correction starts from when no profile is given: the screen's own colours
TESTCARD_NO_CHANGE = {"name": "No change", "gamma": [1.0, 1.0, 1.0], "gain": [1.0, 1.0, 1.0],
                      "lift": [0.0, 0.0, 0.0], "saturation": 1.0}


def parse_testcard_colour(spec):
    """'GAMMA r g b|GAIN r g b|LIFT r g b|SATURATION[|NAME]' (the conf's own field order) ->
    the colours dict conf_colour_line takes; '' / None = No change."""
    if not spec:
        return dict(TESTCARD_NO_CHANGE)
    f = [x.strip() for x in str(spec).split("|")]
    if len(f) < 4:
        raise Refused("--color %r: expected 'gamma r g b|gain r g b|lift r g b|saturation[|name]'" % spec)
    try:
        trio = [[float(v) for v in f[k].split()] for k in range(3)]
        sat = float(f[3])
    except ValueError:
        raise Refused("--color %r: the numbers do not read" % spec)
    if any(len(t) != 3 for t in trio):
        raise Refused("--color %r: three numbers each for gamma, gain and lift" % spec)
    return {"name": f[4] if len(f) > 4 and f[4] else "Your own", "gamma": trio[0], "gain": trio[1],
            "lift": trio[2], "saturation": sat}


def testcard_p3_mib(test_bytes):
    """The test card's p3 (/games): TESTCARD_P3_MIB, or room for its own test files - every
    file rounded to a 4 KiB block, a tenth over for ext4's own tables, 16 MiB spare."""
    need = int(test_bytes * 1.10) + (16 << 20)
    return max(TESTCARD_P3_MIB, -(-need // (1 << 20)))


def testcard_layout(geom, p3_mib=None):
    """-> (prims [(type, start, count)] x3, ext_base, ext_count, logs [(ebr, start, count)] x2,
    total bytes) for a test card made from `geom`'s p1 and p2."""
    t1, s1, c1 = geom.part(1)
    t2, s2, c2 = geom.part(2)
    if t2 != 0x83:
        raise Refused("p2 is type 0x%02x, not Linux: not a Spike 2 card" % t2)
    mib = (1 << 20) // SECTOR
    p3s = align_up(s2 + c2)
    p3c = (p3_mib or TESTCARD_P3_MIB) * mib
    ext = align_up(p3s + p3c)
    logs = []
    ebr = ext
    for size in (TESTCARD_DATA_MIB, TESTCARD_DUMP_MIB):
        start = ebr + ALIGN
        logs.append((ebr, start, size * mib))
        ebr = align_up(start + size * mib)
    end = logs[-1][1] + logs[-1][2]
    prims = [(t1, s1, c1), (t2, s2, c2), (0x83, p3s, p3c)]
    return prims, ext, end - ext, logs, end * SECTOR


def build_testcard(primary, out, selector_dir, media_dir=None, colour=None, workdir=None, p3_mib=None):
    """Write the TEST CARD `out` from `primary`'s boot and rootfs, inject the selector with
    testcard=on, the media set's test pictures and `colour` (parse_testcard_colour's dict).
    `p3_mib`: the test files partition at least this big (Simon, 2026-11-22: room for test
    files sent later over the network - "the user can make it whatever size they want,
    completely unfettered"); never smaller than its own files need.
    -> the conf text written."""
    need_tools("mke2fs", "debugfs", "e2fsck")
    geom = Geometry.from_file(primary)
    # its own test files ride on its p3, sized to them (the system partition has no room
    # for whole videos); the menu's own media stay with the menu
    media = plan_media(media_dir, 1, tests_apart=True) if media_dir else None
    test_files = media["test_files"] if media else {}
    p3_mib = max(testcard_p3_mib(media["test_bytes"] if media else 0), int(p3_mib or 0))
    prims, ext, ext_count, logs, total = testcard_layout(geom, p3_mib)
    tmp = tempfile.mkdtemp(prefix="mkmulticard.testcard.", dir=workdir)
    try:
        say("test card: boot + rootfs from %s, %s in all" % (os.path.basename(primary), _gb(total)))
        if os.path.exists(out):
            os.remove(out)
        fresh_sparse_file(out, total)
        # the first sectors (u-boot sits in front of p1), p1 and p2, as they are
        p2_end = (prims[1][1] + prims[1][2]) * SECTOR
        copy_range(primary, 0, out, 0, p2_end, "boot + rootfs", sparse=True)
        for what, (start, count) in (("games", prims[2][1:]), ("data", logs[0][1:]), ("dump", logs[1][1:])):
            # an empty tree each, but /games has the test files: mke2fs_games_tree removes it
            empty = os.path.join(tmp, "empty_" + what)
            os.mkdir(empty)
            os.chmod(empty, 0o755)
            if what == "games" and test_files:
                sub = os.path.join(empty, TESTCARD_TEST_SUBDIR)
                os.mkdir(sub)
                os.chmod(sub, 0o755)
                for nm, src in test_files.items():
                    dst = os.path.join(sub, nm)
                    try:
                        os.link(src, dst)
                    except OSError:
                        shutil.copyfile(src, dst)
                    os.chmod(dst, 0o644)
                say("test card: %d test file%s on /games/%s (%s; p3 %d MiB)"
                    % (len(test_files), "" if len(test_files) == 1 else "s", TESTCARD_TEST_SUBDIR,
                       _gb(media["test_bytes"]), p3_mib))
            img = os.path.join(tmp, what + ".img")
            mke2fs_games_tree(empty, img, count, {}, what, label=what)
            copy_range(img, 0, out, start * SECTOR, count * SECTOR, what, sparse=True, progress=None)
            os.remove(img)
        # the tables: p1 p2 p3 and the extended p4 holding p5 and p6
        with open(out, "r+b") as f:
            mbr = bytearray(geom.mbr)
            mbr[0x1BE:0x1FE] = b"".join(entry(t, st, n) for t, st, n in prims) + entry(0x0F, ext, ext_count)
            mbr[510:512] = b"\x55\xaa"
            f.seek(0)
            f.write(bytes(mbr))
            for i, (ebr, start, count) in enumerate(logs):
                eb = bytearray(SECTOR)
                eb[0x1BE:0x1CE] = entry(0x83, start - ebr, count, chs_base=ebr)
                if i + 1 < len(logs):
                    nebr, nstart, ncount = logs[i + 1]
                    eb[0x1CE:0x1DE] = entry(0x05, nebr - ext, nstart + ncount - nebr, chs_base=ext)
                eb[510:512] = b"\x55\xaa"
                f.seek(ebr * SECTOR)
                f.write(bytes(eb))
        conf = render_images_conf(
            [TESTCARD_DEVICE], [TESTCARD_TITLE], [TESTCARD_SUBTITLE], 0, 0, SELECT_DIR + "/font.ttf",
            media["rows"] if media else None, media["sound_move"] if media else None,
            media["sound_confirm"] if media else None, media["volume"] if media else None,
            colours={0: colour or dict(TESTCARD_NO_CHANGE)},
            tests=media["tests"] if media else None, testcard=True,
            test_dir=("/games/" + TESTCARD_TEST_SUBDIR) if test_files else None)
        manifests = None
        if media_dir:
            with open(os.path.join(media_dir, MEDIA_MANIFEST), "rb") as f:
                manifests = collections.OrderedDict([(MEDIA_MANIFEST, f.read())])
        inject_card(out, selector_dir, conf, workdir=tmp, media_files=media["files"] if media else None,
                    manifests=manifests)
        say("test card: %s (%s; write it like any card image)" % (out, _gb(total)))
        return conf
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def inject_card(card, selector_dir, conf_text, workdir=None, media_files=None, replace_media=False,
                manifests=None, mode_sets=None):
    """Extract p2 from the card, inject, e2fsck, write it back.  -> list of card paths written."""
    geom = Geometry.from_file(card)
    t, st, cnt = geom.part(2)
    if t != 0x83:
        raise Refused("%s: p2 is type 0x%02x, not Linux" % (card, t))
    tmp = tempfile.mkdtemp(prefix="mkmulticard.", dir=workdir)
    try:
        p2 = os.path.join(tmp, "p2.img")
        say("extracting p2 (%s) from %s" % (_gb(cnt * SECTOR), card))
        with open(p2, "wb") as f:
            f.truncate(cnt * SECTOR)
        copy_range(card, st * SECTOR, p2, 0, cnt * SECTOR, "p2 extract", sparse=False, progress=None)
        stage = os.path.join(tmp, "stage")
        os.mkdir(stage)
        written = inject_into_p2(p2, selector_dir, conf_text, stage, media_files, replace_media, manifests,
                                 mode_sets=mode_sets, programs=guard_programs(card))
        say("writing the patched p2 back to %s @LBA %d" % (card, st))
        copy_range(p2, 0, card, st * SECTOR, cnt * SECTOR, "p2 write-back", sparse=False, progress=None)
        a, b = md5_file(p2), md5_range(card, st * SECTOR, cnt * SECTOR)
        if a != b:
            raise Refused("p2 write-back mismatch (%s vs %s)" % (a, b))
        # the sidecar verify compares p2 against (rewritten on every injection)
        say("p2 md5 %s recorded in %s" % (write_p2_sidecar(card), p2_sidecar_path(card)))
        return written
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def tree_source_title(plan, part, sub):
    """A default menu title for a games tree: the source image's name."""
    if sub:
        k = plan.multi_subdirs.index(sub) if sub in plan.multi_subdirs else -1
        x = plan.extras[k] if 0 <= k < len(plan.extras) else None
        return default_title(x) if x and x != plan.primary else "image %s" % device_name(part.num, sub)
    return default_title(part.src)


def plan_tree_source(plan, index):
    """(path, part, subdir) to read games tree `index` from: at build the SOURCE image (the card
    does not exist yet), at inject the card itself (plan_from_card lists the card as every
    source).  A part that cannot be located is None; the reader says why."""
    srcs = [plan.primary] + list(plan.extras)
    path = srcs[index] if index < len(srcs) else plan.primary
    if index > 0 and path == plan.primary and index < len(plan.trees):
        part, sub = plan.trees[index]
        return path, part, sub
    try:
        return path, source_part(path), None
    except Exception:
        return path, None, None


def plan_primary_title(plan):
    """The primary image's game folder (jurassic_park_the_pin, ...), or None when its tree cannot
    be read here."""
    try:
        path, part, subdir = plan_tree_source(plan, 0)
        if part is None:
            return None
        f, r = open_source(path, part)
        with f:
            title, _gpath, _gino, _gnode = tree_game(r, tree_root_inode(r, subdir))
        return title or None
    except Exception:
        return None


def edition_for_plan(plan):
    """images.conf's edition contract for the card in `plan` (PAD-495), or Refused with what is
    wrong: every image a tree of the SAME game at the same version, each one's game program
    carrying EDITION (plugins/stern/editions.py) for exactly as many editions as the card has
    images and naming them alike, and every setting captioned alike - one settings store serves
    them all, and a store that meets a different table may be reset by the game."""
    _v, _s, _e, adjustments = _stern_plugins()      # puts the app beside us on sys.path, or refuses
    from pinball_decryptor.plugins.stern import editions
    n = len(plan.devices())
    if n < 2:
        raise Refused("editions: a card of editions needs two images or more")
    first = None
    kinds, defaults = set(), []
    for k in range(n):
        path, part, subdir = plan_tree_source(plan, k)
        if part is None:
            raise Refused("editions: image %d (%s): no games partition located" % (k, path))
        try:
            f, r = open_source(path, part)
            with f:
                root = tree_root_inode(r, subdir)
                title, _gpath, _gino, gnode = tree_game(r, root)
                elf = r.read_file_bytes(gnode)
        except Refused:
            raise
        except Exception as e:
            raise Refused("editions: image %d (%s) could not be read (%s: %s)"
                          % (k, path, type(e).__name__, e))
        name = os.path.basename(str(path))
        ed = editions.in_program(elf)
        pad = None
        if ed is None:
            # Simon (2026-12-03): on sub-pages EDITION is one of PAD's shared settings, in the image's settings file
            pad = editions.in_settings_cfg(_image_settings_cfg(plan, k, path))
            if pad is not None:
                ed = {"values": pad["values"] or n, "help": pad["help"]}
                defaults.append(pad["default"])
        if ed is None:
            raise Refused("editions: image %d (%s) has no EDITION in its menu; name the editions "
                          "in its project and Write it again" % (k, name))
        kinds.add("row" if pad is None else "pad")
        if len(kinds) > 1:
            raise Refused("editions: image %d (%s) keeps EDITION %s and the images before it %s; Write every "
                          "edition with the same service menu layout"
                          % (k, name, "in PAD's settings file" if pad else "as a row of the game's own",
                             "as a row of the game's own" if pad else "in PAD's settings file"))
        if ed["values"] != n:
            raise Refused("editions: image %d (%s)'s EDITION offers %d editions and the card has "
                          "%d images; every image is one edition, in order"
                          % (k, name, ed["values"], n))
        try:
            table = adjustments.AdjustmentTable(elf)
            captions = [adjustments.menu_label(table, i) for i in range(table.count)]
        except Exception as e:
            raise Refused("editions: image %d (%s)'s settings could not be read (%s)" % (k, name, e))
        ident = game_identity(elf, title)
        mine = {"title": title, "version": ident.get("version") if ident else None,
                "help": ed["help"], "captions": captions, "path": name}
        if first is None:
            first = mine
            continue
        if (mine["title"], mine["version"]) != (first["title"], first["version"]):
            raise Refused("editions: image %d (%s) is %s %s and image 0 (%s) is %s %s; the editions "
                          "of a card are one game at one version"
                          % (k, name, mine["title"], mine["version"] or "?", first["path"],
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
    if kinds == {"pad"}:
        if len(set(defaults)) > 1:
            raise Refused("editions: the editions start on different EDITION values (%s); choose the same one in "
                          "every edition's project" % ", ".join(str(d) for d in defaults))
        return {"store": EDITION_PAD_STORE, "key": "edition", "values": n, "default": defaults[0] if defaults else 1}
    return {"store": MACHINE_VOLUME_STORE % first["title"], "key": editions.NVM_KEY, "values": n}


def _image_settings_cfg(plan, index, path):
    """Simon (2026-12-03): the text of games tree `index`'s PAD settings file (settings.cfg in its custom modes' set),
    "" when it has none or it cannot be read: off its SOURCE card at build (that card's rootfs), off the card itself
    at inject (image 0's on the rootfs, the others' under MODES_DIR/img<N>)."""
    try:
        if index > 0 and path == plan.primary and index < len(plan.trees):
            ref = select_ref(path)
            p = "%s/img%d/settings.cfg" % (MODES_DIR, index)
            return debugfs_cat(ref, p).decode("utf-8", "replace") if debugfs_exists(ref, p) else ""
        src = source_file(path)
        if not os.path.isfile(src):
            return ""
        return read_mode_set(src).get("settings.cfg", (b"", 0))[0].decode("utf-8", "replace")
    except Exception:                                   # noqa: BLE001 - no settings file then
        return ""


def machine_volume_for(path, part, subdir=None):
    """images.conf's machine_volume contract for the games tree at (path, part, subdir): the
    store the machine mirrors its settings to (/data/nv/<title>/NVM), the MASTER VOLUME SETTING
    record's key (SHA1 of the caption) and the title's built-in level for a machine that has no
    store yet (:mod:`plugins.stern.factory_volume`).  Nothing here raises: a tree or an ELF this
    cannot read leaves the store or the default None with the reason in "notes"."""
    _v, _s, ext4, adjustments = _stern_plugins()
    out = {"store": None, "key": MACHINE_VOLUME_KEY, "default": None, "title": None, "notes": []}
    try:
        if part is None:
            raise Refused("no games partition located")
        f, r = open_source(path, part)
        with f:
            root = tree_root_inode(r, subdir)
            title, _gpath, _gino, gnode = tree_game(r, root)
            elf = r.read_file_bytes(gnode)
    except Exception as e:
        out["notes"].append("%s could not be read (%s: %s); no store, no factory level"
                            % (path, type(e).__name__, e))
        return out
    out["title"] = title
    out["store"] = MACHINE_VOLUME_STORE % title
    try:
        from pinball_decryptor.plugins.stern import factory_volume
        table = adjustments.AdjustmentTable(elf)
        idx = table.by_name.get(factory_volume.ADJUSTMENT)
        if idx is not None:
            caption = adjustments.menu_label(table, idx)
            if caption and caption.strip().upper() != MACHINE_VOLUME_CAPTION:
                out["notes"].append("this build captions the volume %r, not %r; the record is looked up "
                                    "under the usual caption" % (caption, MACHINE_VOLUME_CAPTION))
        spot = factory_volume.find(table)
        if spot is not None:
            out["default"] = int(spot["value"])
        else:
            out["notes"].append("the title's built-in volume was not located in %s's game ELF; a machine "
                                "with no settings store plays at the plain volume" % title)
    except Exception as e:
        out["notes"].append("%s's game ELF has no adjustment table this reads (%s: %s); a machine with "
                            "no settings store plays at the plain volume" % (title, type(e).__name__, e))
    return out


def conf_for_plan(plan, args, existing=None, media=None, colours=None):
    """images.conf text for the card: --conf verbatim, else generated from the layout with the
    flags, falling back to `existing` (a parsed conf already on the card) then to defaults.
    `media` (plan_media's answer) supplies the per-image media rows, the sounds and the volume;
    without it an `existing` conf's media fields are carried through unchanged.  The theme:
    --theme is the whole answer for the name (and, given alone, drops the card's old colour
    overrides); --color alone keeps the card's theme and replaces its overrides; neither flag
    carries the card's own through; a card with none gets none.  The card log (`log=`) is
    --debug-log's alone: it is never carried through from the card, so an inject without the
    flag - the app's - turns a development card's log off.  `colours` ({image index: built
    profile}, :func:`plan_colours`) is what the trees' game programs say (PAD-307); without it a
    card of the same shape keeps the color_profile= lines it carries."""
    if getattr(args, "conf", None):
        with open(args.conf, "r") as f:
            text = f.read()
        parsed = parse_images_conf(text)
        devs = [d for (d, _t, _s) in parsed["images"]]
        if devs != plan.devices():
            raise Refused("--conf %s lists %r but the card holds %r" % (args.conf, devs, plan.devices()))
        return text
    ex = existing or {"images": [], "media": [], "groups": [], "default": None,
                      "default_card": None, "timeout": None, "back_hold": None,
                      "boot_menu": None, "flip_guard": None, "heading": None, "text_size": None,
                      "counter": None, "countdown_word": None, "footer": None,
                      "font": None, "sound_move": None, "sound_confirm": None,
                      "volume": None, "mixer_volume": None, "theme": None, "colors": {}}
    n = len(plan.trees)
    same_n = len(ex["images"]) == n
    titles = split_list(getattr(args, "titles", None))
    subtitles = split_list(getattr(args, "subtitles", None))
    if not titles:
        titles = [t for (_d, t, _s) in ex["images"]][:n] if same_n else \
                 [tree_source_title(plan, p, s) for (p, s) in plan.trees]
    if not subtitles:
        subtitles = [s for (_d, _t, s) in ex["images"]][:n] if same_n else []
    # PAD-226: --own-scores is the whole answer when given ('' for an image = it shares, all
    # empty = every image shares again); without it a card of the same shape keeps its own
    # PAD-1194: --hiscores likewise - one high-score group per image, apart from its store
    scores, hiscores = own_stores_from_args(args, ex, same_n)
    default = args.default if getattr(args, "default", None) is not None else (ex["default"] if ex["default"] is not None else 0)
    timeout = args.timeout if getattr(args, "timeout", None) is not None else (ex["timeout"] if ex["timeout"] is not None else 15)
    back_hold = getattr(args, "back_hold", None)
    if back_hold is None:
        back_hold = ex.get("back_hold")
    boot_menu = getattr(args, "boot_menu", None)
    if boot_menu is None:
        boot_menu = ex.get("boot_menu")
    flip_guard = getattr(args, "flip_guard", None)
    if flip_guard is None:
        flip_guard = ex.get("flip_guard")
    # Simon (2026-11-27): --menu-rows / --no-menu-rows, else the card keeps what it had
    menu_rows = (True if getattr(args, "menu_rows", False) else False if getattr(args, "no_menu_rows", False)
                 else ex.get("menu_rows"))
    font = SELECT_DIR + "/font.ttf"
    sel = getattr(args, "selector_dir", None)
    if sel and not os.path.isfile(os.path.join(sel, "font.ttf")) and not os.path.isfile(HOST_FONT):
        font = None
    if media is not None:
        rows, move, confirm = media["rows"], media["sound_move"], media["sound_confirm"]
        volume, mixer = media["volume"], media["mixer_volume"]
        tests, backdrop, soundtrack = media.get("tests") or [], media.get("backdrop"), media.get("soundtrack")
    else:
        # the test pictures belong to no image: they ride along whatever the count
        tests = list(ex.get("tests") or [])
        backdrop, soundtrack = ex.get("backdrop"), ex.get("soundtrack")
        rows = list(ex.get("media") or [])[:n] if same_n else []
        move, confirm = ex.get("sound_move"), ex.get("sound_confirm")
        volume, mixer = ex.get("volume"), ex.get("mixer_volume")
    if getattr(args, "volume", None) is not None:
        volume = args.volume
    # THE MACHINE'S OWN VOLUME: --machine-volume reads the default image's title for the store
    # and the factory level; without the flag a card already following its machine keeps doing
    # so unless --volume names a number
    mv = None
    if getattr(args, "machine_volume", False):
        k = int(default) if 0 <= int(default) < n else 0
        mv = machine_volume_for(*plan_tree_source(plan, k))
        for note in mv["notes"]:
            say("note: machine volume: %s" % note)
        say("machine volume: the menu follows %s (key %s..., factory %s)"
            % (mv["store"] or "no store (no title read)", mv["key"][:8],
               "unknown" if mv["default"] is None else "%d/63" % mv["default"]))
    elif ex.get("volume") == "machine" and getattr(args, "volume", None) is None:
        mv = ex.get("machine_volume") or {"store": None, "key": MACHINE_VOLUME_KEY, "default": None}
    if volume == "machine":
        volume = None
    if getattr(args, "mixer_volume", None) is not None:
        mixer = args.mixer_volume
    theme = check_theme(getattr(args, "theme", None))
    colors = check_colors(parse_color_flags(getattr(args, "color", None)))
    if theme is None:
        theme = ex.get("theme")
        if theme and theme != CUSTOM_THEME and theme not in theme_names():
            say("note: the card's theme=%s is not a theme this build knows; the default is written" % theme)
            theme = None
        if not colors:
            colors = dict(ex.get("colors") or {})
    # THE GROUPS: the flags when they were given, else whatever the card already carries.
    grows = list((media or {}).get("group_rows") or [])
    groups = [dict(g) for g in (getattr(args, "groups", None) or ex.get("groups") or [])]
    if grows and len(grows) != len(groups):
        raise Refused("%s lists %d random-card picture(s); the card has %d random card(s)"
                      % (MEDIA_MANIFEST, len(grows), len(groups)))
    for gi, g in enumerate(groups):
        if g.get("media"):
            continue
        # A RANDOM CARD IS A CARD: its picture, its music bed and its confirm sound
        # are its own when the media set carries them (item 106).  Borrowing its first
        # member's was how the bed the owner picked was dropped on the floor (David,
        # 2026-09-11), and "the game's own logo" means nothing on a card that stands
        # for forty of them either.  A null is a field the owner turned OFF, which is
        # why an empty group row still wins over the borrow - only a media set with no
        # groups at all falls back, which is what a card built before this did.
        borrowed = ("", "", "", "")
        if rows and g.get("members"):
            first = g["members"][0]
            if 0 <= first < len(rows):
                borrowed = rows[first]
        if gi < len(grows):
            g["media"] = tuple(grows[gi])
        elif rows and g.get("members"):
            g["media"] = borrowed
    default_card = getattr(args, "default_card", None)
    if default_card is None:
        default_card = ex.get("default_card")
    # THE HEADING: --heading is the whole answer (and '' is a real one - no line at
    # all); without the flag the card keeps whatever it already carries, and a card
    # that never had one still gets no key.
    heading = getattr(args, "heading", None)
    if heading is None:
        heading = ex.get("heading")
    # THE TEXT SIZE, on the same rule: --text-size is the whole answer, and without the
    # flag the card keeps whatever it already says (a card that never said still says
    # nothing, and the selector draws at one size either way)
    text_size = check_text_size(getattr(args, "text_size", None))
    if text_size is None:
        text_size = ex.get("text_size")
    # THE COUNTER LINE and THE COUNTDOWN'S FIRST WORD, on the same rule (PAD-190):
    # the flag is the whole answer ('--countdown-word ""' is a real one - no word at
    # all), and without it the card keeps whatever it already carries
    counter = check_counter(getattr(args, "counter", None))
    if counter is None:
        counter = ex.get("counter")
    countdown_word = getattr(args, "countdown_word", None)
    if countdown_word is None:
        countdown_word = ex.get("countdown_word")
    # THE INSTRUCTIONS LINE has THREE answers, so it has two flags: --footer TEXT is
    # the text ('' = no line at all), --footer-own takes the key off the card again
    # and hands the line back to the selector, and neither keeps what the card says.
    footer = getattr(args, "footer", None)
    if getattr(args, "footer_own", False):
        footer = None
    elif footer is None:
        footer = ex.get("footer")
    if colours is None:
        colours = dict(ex.get("colours") or {}) if same_n else {}
    # THE SETTINGS CARD, on the counter's rule: --settings is the whole answer, and without
    # it the card keeps whatever it says (a card that never said has the card)
    settings = getattr(args, "settings", None)
    if settings is None:
        settings = ex.get("settings")
    # PAD-495: --editions reads every image's EDITION; without it a card of editions stays one
    # while it keeps its image count, and --no-editions gives it its menu back
    edition = None
    if getattr(args, "editions", False):
        edition = edition_for_plan(plan)
        say("editions: no menu; the game's EDITION setting (%s) picks one of %d images at power-up"
            % (edition["store"], edition["values"]))
    elif not getattr(args, "no_editions", False) and ex.get("edition") and same_n:
        edition = ex["edition"]
    # THE TEST CARD ENTRY (Simon, 2026-11-23): --test-entry adds it, --no-test-entry takes it
    # off, neither keeps what the card has.  Its files are in /games/padtest whenever it is there.
    test_entry = ex.get("test_entry")
    if getattr(args, "test_entry", False):
        test_entry = (TEST_ENTRY_TITLE, TEST_ENTRY_SUBTITLE)
    if getattr(args, "no_test_entry", False):
        test_entry = None
    if test_entry and edition:
        raise Refused("the TEST CARD entry is a menu entry, and an editions card has no menu")
    test_dir = "/games/" + TEST_ENTRY_SUBDIR if test_entry else None
    # THE CABINET'S BUTTONS (PAD-2217): from the primary's title; a card whose tree cannot be read
    # here keeps what it carries
    title = plan_primary_title(plan)
    if title is not None:
        start_wire, action = cabinet_keys(title)
    else:
        start_wire, action = ex.get("start_wire"), ex.get("action")
    return render_images_conf(plan.devices(), titles, subtitles, default, timeout, font,
                              rows, move, confirm, volume, mixer, theme=theme, colors=colors,
                              machine_volume=mv, debug_log=bool(getattr(args, "debug_log", False)),
                              groups=groups, default_card=default_card, heading=heading,
                              text_size=text_size, counter=counter,
                              countdown_word=countdown_word, footer=footer, scores=scores,
                              colours=colours, settings=settings, edition=edition, hiscores=hiscores,
                              tests=tests, back_hold=back_hold, boot_menu=boot_menu, flip_guard=flip_guard,
                              test_entry=test_entry, test_dir=test_dir, menu_rows=menu_rows,
                              start_wire=start_wire, action=action,
                              backdrop=backdrop, soundtrack=soundtrack)


# ============================================================================= the JSON sidecars
def build_manifest(plan, conf, sources=None, existing=None, written=None, versions=None):
    """build.json: what the card's menu says, plus WHERE each image came from and WHAT GAME CODE
    it was - the provenance a reload needs and images.conf cannot hold.  Pure.

    plan      the card's Plan (for the layout), or None
    conf      the images.conf about to be written, PARSED (parse_images_conf)
    sources   the build's --primary/--extra in image order; an empty or missing entry falls
              back to `existing`
    existing  the build.json already on the card - its sources AND its recorded versions are
              carried through BY DEVICE, so an inject never loses provenance
    versions  :func:`plan_identities`' records in image order (title dir + game code version):
              what the card was BUILT from.  `inspect` re-reads the live truth off the card, so
              this is a record of the build, not an oracle
    """
    prev = {}
    for im in (existing or {}).get("images") or []:
        if isinstance(im, dict) and im.get("device"):
            prev[im["device"]] = im
    vers = {v["device"]: v for v in (versions or []) if v.get("device")}
    sources = list(sources or [])
    # which group (if any) owns each image, so a loader can rebuild the card rows without
    # re-deriving the members from the conf's index arithmetic
    group_of = {}
    for gi, g in enumerate(conf.get("groups") or []):
        for m in g["members"]:
            group_of[m] = gi
    rows = []
    for i, (dev, title, sub) in enumerate(conf["images"]):
        art, anim, music, confirm = conf["media"][i] if i < len(conf["media"]) else MEDIA_ROW
        given = sources[i] if i < len(sources) else None
        # only a freshly given path is absolutised; a carried one is already absolute and may
        # be spelled for another OS (a /mnt/d path read on Windows must not be mangled)
        old = prev.get(dev) or {}
        src = os.path.abspath(given) if given else old.get("source")
        v = vers.get(dev) or {}
        rows.append(collections.OrderedDict([
            ("device", dev), ("source", src or None), ("title", title), ("subtitle", sub),
            ("art", art or None), ("anim", anim or None), ("music", music or None),
            ("confirm", confirm or None),
            # PAD-226: the store name when this image keeps high scores of its own
            ("own_scores", (conf.get("scores") or {}).get(i)),
            # PAD-1194: its high-score group when that is not simply its store's
            ("hiscores", (conf.get("hiscores") or {}).get(i)),
            ("title_dir", v.get("title") or old.get("title_dir")),
            ("version", v.get("version") or old.get("version")),
            ("node_fw_version", v.get("node_fw_version") or old.get("node_fw_version")),
            # null when this image is a card of its own (item 106)
            ("group", group_of.get(i))]))
    return collections.OrderedDict([
        ("tool", "mkmulticard"),
        ("version", VERSION),
        ("written", written or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
        ("layout", getattr(plan, "layout", None)),
        ("images", rows),
        ("timeout", conf["timeout"]),
        ("back_hold", conf.get("back_hold")),
        ("boot_menu", conf.get("boot_menu")), ("flip_guard", conf.get("flip_guard")),
        ("menu_rows", bool(conf.get("menu_rows"))),            # Simon: the service menus may change the menu
        # the TEST CARD entry (Simon, 2026-11-26: on the Multi-boot tab): a loaded card shows its tick as it is
        ("test_entry", bool(conf.get("test_entry"))),
        ("default", conf["default"]),
        ("volume", conf["volume"]), ("machine_volume", conf.get("machine_volume")),
        ("edition", conf.get("edition")),
        ("mixer_volume", conf["mixer_volume"]),
        ("backdrop", conf.get("backdrop")), ("soundtrack", conf.get("soundtrack")),
        ("sound_move", conf["sound_move"]),
        ("sound_confirm", conf["sound_confirm"]),
        ("heading", conf.get("heading")),
        ("text_size", conf.get("text_size")),
        ("counter", conf.get("counter")),
        # PAD-307: the SETTINGS card's switch (null = the card never said: it is on)
        ("settings", conf.get("settings")),
        ("countdown_word", conf.get("countdown_word")),
        ("footer", conf.get("footer")),
        ("theme", conf.get("theme")),
        ("colors", dict(conf.get("colors") or {})),
        # ONE ENTRY PER GROUP CARD (item 106), with the media *_source keys the tab's
        # staleness check needs - a group card's art is prepared like any other card's
        ("groups", [collections.OrderedDict([
            ("title", g["title"]), ("subtitle", g["subtitle"]), ("members", list(g["members"])),
            # whether its games keep cards of their own, and where its own card sits
            ("keep", bool(g.get("keep"))), ("pos", g.get("pos")),
            ("roll", g.get("roll", ROLL_DEFAULT)),
            ("art", g["media"][0] or None), ("anim", g["media"][1] or None),
            ("music", g["media"][2] or None), ("confirm", g["media"][3] or None)])
            for g in (conf.get("groups") or [])])])


def selector_manifests(plan, conf_text, media_dir=None, sources=None, existing_build=None,
                       existing_media=None, written=None, versions=None, existing_trees=None, trees=None):
    """The JSON sidecars to stage beside images.conf -> OrderedDict {name: text or bytes}.
    build.json is always written (from `conf_text` + `sources`, carrying `existing_build`'s
    sources through); media.json is --media-dir's file verbatim when one was given, else the
    card's own `existing_media` bytes carried through unchanged, else absent; trees.json is
    `trees` (a CardTrees, or its bytes) when given, else the card's own `existing_trees` bytes
    carried through unchanged - an inject must never un-record a card - else absent."""
    out = collections.OrderedDict()
    out[BUILD_MANIFEST] = json.dumps(
        build_manifest(plan, parse_images_conf(conf_text), sources, existing_build, written, versions),
        indent=1) + "\n"
    if media_dir:
        with open(os.path.join(media_dir, MEDIA_MANIFEST), "rb") as f:
            out[MEDIA_MANIFEST] = f.read()
    elif existing_media:
        out[MEDIA_MANIFEST] = existing_media
    if trees is not None:
        out[TREES_MANIFEST] = trees.to_json() if hasattr(trees, "to_json") else trees
    elif existing_trees:
        out[TREES_MANIFEST] = existing_trees
    return out


def parse_manifest(raw, what, warnings=None):
    """A staged JSON sidecar's bytes -> dict, or None.  A malformed one is a warning (a card
    written by a broken run must still load), or a Refusal when no warning list is offered."""
    if raw is None:
        return None
    try:
        obj = json.loads(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw)
        why = None if isinstance(obj, dict) else "top level is %s, not an object" % type(obj).__name__
    except ValueError as exc:                            # 'as' names die with the except block
        why = str(exc)
    if why is None:
        return obj
    msg = "%s on the card is not a JSON object (%s); ignored" % (what, why)
    if warnings is None:
        raise Refused(msg)
    warnings.append(msg)
    return None


# ============================================================================= item 93: writing into a card in place
# `update` changes ONLY what changed: it loop-mounts one partition of the card image (root,
# --direct-io=on: measured ~150 MB/s into a .raw on a Windows drive, 30 MB/s buffered, 13 MB/s
# through debugfs), lets the kernel's ext4 do the file work through treesync.DirOps, and keeps
# the record of what is on each tree in trees.json on p2 beside build.json.  Everything a
# reader needs (plan --quick, update --dry-run, verify, inspect) goes through the pure-Python
# ext4 reader and debugfs and never mounts, so those stay ordinary-user runs.
MOUNT_PREFIX = "/var/tmp/mkmulticard_mnt_"
TMP_MARK_CHILD = ".tmp.drill"                  # what the selftest's crash drill leaves behind
LOCK_SUFFIX = ".lock"
P2_BACKUP_SUFFIX = ".p2.bak"


def _treesync():
    """The treesync module (beside this file), imported when first needed."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import treesync
    return treesync


def _editsource():
    """editsource.py beside this file (PAD-241: a base card + edits folder as an image)."""
    _treesync()                                 # puts this directory on sys.path
    import editsource
    return editsource


def edits_set(path):
    """The checked EditsSet when `path` is a base card + edits folder (PAD-241), else None.
    Every reason the pair cannot be used comes out as a Refused naming it."""
    es_mod = _editsource()
    try:
        return es_mod.load(path)
    except es_mod.EditsError as e:
        raise Refused(str(e))


def open_source(path, part=None):
    """(file, reader) over a source's games partition: an Ext4Reader for a card, and for a
    base card + edits folder (PAD-241) the base's reader with the edited files' bytes in
    place (editsource.EditsReader).  `part` defaults to the source's p3.  The caller closes
    the file."""
    es = edits_set(path)
    base = es.base if es is not None else path
    if part is None:
        part = source_part(base)
    _v, _s, ext4, _a = _stern_plugins()
    f = open(base, "rb")
    try:
        r = ext4.Ext4Reader(f, part.start * SECTOR, part.count * SECTOR)
        if es is not None:
            es_mod = _editsource()
            try:
                r = es_mod.EditsReader(r, es)
            except es_mod.EditsError as e:
                raise Refused(str(e))
    except BaseException:
        f.close()
        raise
    return f, r


def refuse_broken_pair(spec):
    """Refuse a source SPELLED as a base card + edits folder (a '+' and no file by that name)
    whose halves are not both there, saying which - rather than the bare "no such file" the
    table read would give for a name nobody has on disk."""
    es_mod = _editsource()
    if not es_mod.looks_like(spec) or es_mod.split(spec) is not None:
        return
    base, _sep, edits = spec.rpartition(es_mod.JOIN)
    if not os.path.isfile(base):
        raise Refused("%s: no such card image, and not a base card + edits folder either (no card at %s)"
                      % (spec, base))
    raise Refused("%s: %s is not an edits folder (it holds no %s - point at the folder the Emulate tab's "
                  "Try it writes)" % (spec, edits, es_mod.MANIFEST))


def count_edits(paths):
    """How many of these sources are a base card + edits folder (PAD-241); each one is
    checked on the way, so a pair that cannot be used is refused here, by name."""
    return sum(1 for p in paths or () if edits_set(p) is not None)


def source_file(path):
    """The card FILE a source's tables and untouched bytes come from: the path itself, or a
    base card + edits folder's base (PAD-241)."""
    return _editsource().base_of(path)


def source_exists(path):
    """A source that can be read: a card file, or a base card + edits folder whose halves
    are both there."""
    return bool(path) and (os.path.isfile(path) or _editsource().split(path) is not None)


def read_trees(card, ref=None):
    """The card's trees.json as a CardTrees, or None when the card carries none (built before
    item 93 - `update` then hashes the card's own trees once and records them)."""
    ts = _treesync()
    raw = read_select_file(ref or select_ref(card), TREES_MANIFEST)
    if raw is None:
        return None
    try:
        return ts.CardTrees.from_json(raw)
    except ts.TreesError as e:
        raise Refused("%s on %s cannot be read: %s" % (TREES_MANIFEST, card, e))


def loop_available():
    """(ok, why): can this process attach a loop device and mount it?  Root plus util-linux
    plus a kernel with loop support (WSL2 has it; a container may not)."""
    if os.name != "posix" or not hasattr(os, "geteuid"):
        return False, "not a Linux host"
    if os.geteuid() != 0:
        return False, "not root (run under 'wsl -u root')"
    missing = [n for n in ("losetup", "mount", "umount", "findmnt", "fuser", "e2fsck") if shutil.which(n) is None]
    if missing:
        return False, "missing tool(s): " + ", ".join(missing)
    if not os.path.exists("/dev/loop-control"):
        return False, "no /dev/loop-control (the kernel has no loop device support)"
    return True, "root, losetup and /dev/loop-control present"


def _run(argv, ok_rc=(0,)):
    r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = r.stdout.decode("utf-8", "replace")
    if r.returncode not in ok_rc:
        raise Refused("%s failed (rc=%d): %s" % (" ".join(argv), r.returncode, out.strip()))
    return out


def losetup_detach(loop):
    """Detach `loop`.  -> an error string, or None when it is gone.

    ENXIO ("No such device or address") is NOT an error here: it means the
    loop is ALREADY detached, which is the state this call exists to reach.
    The kernel's autoclear gets there first whenever the last opener closed
    before we asked -- seen on the hosted Linux runner 2026-09-09, where it
    failed a card build mid-resize2fs and turned a fully green test suite
    into a red job.  A red job on main yanks a release, so a teardown that
    reports success-by-another-route as failure is a release hazard.
    """
    r = subprocess.run(["losetup", "-d", loop], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    msg = r.stdout.decode("utf-8", "replace").strip()
    if r.returncode == 0 or "no such device or address" in msg.lower():
        return None
    return msg or ("rc=%d" % r.returncode)


def parse_losetup_j(text):
    """`losetup -j FILE` lines -> [(loop device, offset)].  Format: '/dev/loop3: [2049]:1234
    (/path/to/file), offset 364904448' (the offset field is absent for offset 0)."""
    out = []
    for line in text.splitlines():
        m = re.match(r"^(/dev/loop\d+):.*?(?:,\s*offset\s+(\d+))?\s*$", line.strip())
        if m:
            out.append((m.group(1), int(m.group(2) or 0)))
    return out


def loop_mountpoint(loop):
    """Where a loop device is mounted, or None."""
    r = subprocess.run(["findmnt", "-rn", "-S", loop, "-o", "TARGET"], stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL)
    tgt = r.stdout.decode("utf-8", "replace").strip().splitlines()
    return tgt[0] if tgt else None


def mount_in_use(mountpoint):
    """True when a process holds something under the mountpoint (fuser -m says so)."""
    r = subprocess.run(["fuser", "-m", mountpoint], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return bool(r.stdout.strip())


def sweep_stale_loops(card):
    """Detach loop devices an earlier, killed run of THIS tool left on `card`: only those
    mounted under this tool's own mountpoint prefix and held by nobody.  A loop of the same
    file mounted anywhere else (the app's video grow at /var/tmp/pad_grow_*, or a run still
    writing) is a refusal that names the mountpoint - never something to unmount blind.
    -> the number detached."""
    real = os.path.realpath(card)
    r = subprocess.run(["losetup", "-j", real], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    n = 0
    for loop, _off in parse_losetup_j(r.stdout.decode("utf-8", "replace")):
        mp = loop_mountpoint(loop)
        if mp is None:
            losetup_detach(loop)
            say("detached a stale loop %s of %s (attached, not mounted)" % (loop, os.path.basename(card)))
            n += 1
            continue
        if not mp.startswith(MOUNT_PREFIX):
            raise Refused("%s is already mounted at %s (loop %s) by something else - not this tool's mount; "
                          "unmount it first" % (os.path.basename(card), mp, loop))
        if mount_in_use(mp):
            raise Refused("%s is mounted at %s (loop %s) and a process still holds it - an earlier update is "
                          "still running" % (os.path.basename(card), mp, loop))
        say("unmounting a stale mount %s (loop %s) an interrupted run left" % (mp, loop))
        _run(["umount", mp])
        losetup_detach(loop)
        try:
            os.rmdir(mp)
        except OSError:
            pass
        n += 1
    return n


def partition_feature_words(card, offset, length):
    _v, _s, ext4, _a = _stern_plugins()
    with open(card, "rb") as f:
        return ext4.Ext4Reader(f, offset, length).feature_words()


#: Journal (jbd2) incompat features the card's 3.14 kernel knows: REVOKE, 64BIT, ASYNC_COMMIT,
#: CSUM_V2, CSUM_V3.  A first rw mount by any kernel sets REVOKE on a journal made without it;
#: anything above these (FAST_COMMIT, 5.10+) would be a feature the card cannot read.
JOURNAL_INCOMPAT_KNOWN = 0x1F


def feature_words_moved(before, after):
    """True when a mount left the filesystem with a feature the card's kernel may not know:
    any change to the ext4 superblock's three words, or a journal incompat bit outside
    JOURNAL_INCOMPAT_KNOWN.  (A journal gaining REVOKE is the one change every kernel makes.)"""
    if tuple(before[:3]) != tuple(after[:3]):
        return True
    if len(before) >= 6 and len(after) >= 6:
        if after[4] & ~JOURNAL_INCOMPAT_KNOWN:
            return True
        if before[3] != after[3] and (after[3] & ~before[3]):
            return False                                   # compat bits: harmless by definition
    return False


def drop_page_cache(card):
    """After a loop device wrote around the page cache (O_DIRECT), make sure no buffered page
    of the card is stale: sync, then tell the kernel to forget what it cached of the file."""
    os.sync()
    try:
        fd = os.open(card, os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)
    except (OSError, AttributeError):
        pass


class LoopMount:
    """One partition of a card image, attached to a loop device and (unless mount=False)
    mounted rw for the duration of a `with` block -> the mountpoint (or the loop device).

    Order of business: the stale sweep, `losetup --find --show --direct-io=on -o OFF
    --sizelimit LEN` (a retry without direct-io when the kernel or the filesystem refuses,
    with a warning: it is the 5x slower path), the partition's feature words recorded, the
    mount at a fresh /var/tmp/mkmulticard_mnt_* directory.  On the way out, whatever
    happened: umount, losetup -d, rmdir, sync + fadvise, the feature words asserted (a
    foreign kernel must leave nothing the card's 3.14 kernel has never seen), e2fsck -fn.
    SIGTERM/SIGINT become KeyboardInterrupt while inside so the block's finally clauses run.
    """

    def __init__(self, card, offset, length, direct_io=True, mount=True, options="rw,noatime"):
        self.card, self.offset, self.length = card, offset, length
        self.direct_io, self.mount, self.options = direct_io, mount, options
        self.loop = self.mountpoint = None
        self.words = None
        self._old = {}

    def __enter__(self):
        ok, why = loop_available()
        if not ok:
            raise Refused("cannot loop-mount %s: %s" % (self.card, why))
        sweep_stale_loops(self.card)
        self.words = partition_feature_words(self.card, self.offset, self.length)
        base = ["losetup", "--find", "--show", "-o", str(self.offset), "--sizelimit", str(self.length)]
        argv = base[:3] + (["--direct-io=on"] if self.direct_io else []) + base[3:] + [self.card]
        r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if r.returncode != 0 and self.direct_io:
            say("WARNING: losetup --direct-io=on refused (%s); attaching without it - writes will be slower"
                % r.stdout.decode("utf-8", "replace").strip())
            r = subprocess.run(base + [self.card], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if r.returncode != 0:
            raise Refused("losetup %s failed: %s" % (self.card, r.stdout.decode("utf-8", "replace").strip()))
        self.loop = r.stdout.decode("utf-8", "replace").strip().splitlines()[-1]
        import signal

        def interrupt(signum, _frame):
            raise KeyboardInterrupt("signal %d" % signum)
        for sig in (signal.SIGTERM, signal.SIGINT, getattr(signal, "SIGHUP", None)):
            if sig is not None:
                try:
                    self._old[sig] = signal.signal(sig, interrupt)
                except (ValueError, OSError):
                    pass
        if not self.mount:
            return self.loop
        self.mountpoint = tempfile.mkdtemp(prefix=MOUNT_PREFIX)
        try:
            _run(["mount", "-t", "ext4", "-o", self.options, self.loop, self.mountpoint])
        except Refused:
            self._detach()
            raise
        return self.mountpoint

    def _detach(self):
        problems = []
        if self.mountpoint:
            os.sync()
            for attempt in range(5):
                r = subprocess.run(["umount", self.mountpoint], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                if r.returncode == 0:
                    break
                time.sleep(0.5 * (attempt + 1))
            else:
                problems.append("umount %s: %s" % (self.mountpoint, r.stdout.decode("utf-8", "replace").strip()))
            try:
                os.rmdir(self.mountpoint)
            except OSError:
                pass
        if self.loop:
            err = losetup_detach(self.loop)
            if err:
                problems.append("losetup -d %s: %s" % (self.loop, err))
        import signal
        for sig, old in self._old.items():
            try:
                signal.signal(sig, old)
            except (ValueError, OSError):
                pass
        self._old = {}
        drop_page_cache(self.card)
        return problems

    def __exit__(self, exc_type, exc, tb):
        problems = self._detach()
        if problems:
            raise Refused("releasing %s: %s" % (self.card, "; ".join(problems)))
        after = partition_feature_words(self.card, self.offset, self.length)
        if feature_words_moved(self.words, after):
            raise Refused("the mount CHANGED the filesystem's feature words on %s (%r -> %r): a kernel newer "
                          "than the card's may have added a feature it cannot read; the card is left as "
                          "it is for a look" % (os.path.basename(self.card), self.words, after))
        rc, txt = e2fsck(fs_ref(self.card, self.offset))
        if rc != 0:
            raise Refused("e2fsck -fn is not clean after the mount of %s@%d (rc=%d):\n%s"
                          % (os.path.basename(self.card), self.offset, rc, txt.strip()[-800:]))
        return False


class DirOps(object):
    """treesync.FsOps over a directory - the mounted partition.  Paths are relative to it."""

    def __init__(self, root):
        self.root = root
        self._base = _treesync().FsOps

    def _p(self, rel):
        return os.path.join(self.root, rel) if rel else self.root

    def lstat(self, rel):
        try:
            st = os.lstat(self._p(rel))
        except FileNotFoundError:
            return None
        if statmod.S_ISDIR(st.st_mode):
            kind = "dir"
        elif statmod.S_ISREG(st.st_mode):
            kind = "file"
        elif statmod.S_ISLNK(st.st_mode):
            kind = "symlink"
        else:
            kind = "other"
        d = {"kind": kind, "mode": st.st_mode & 0o7777, "uid": st.st_uid, "gid": st.st_gid, "ino": st.st_ino,
             "size": st.st_size, "nlink": st.st_nlink, "mtime": int(st.st_mtime)}
        if kind == "symlink":
            d["target"] = os.readlink(self._p(rel))
        return d

    def listdir(self, rel):
        return os.listdir(self._p(rel))

    def _own(self, p, uid, gid):
        # Only root can give a file to another owner: a plain-user run (the
        # tests' walk of a scratch directory; every real update is root)
        # leaves ownership alone rather than dying on EPERM.
        if hasattr(os, "chown") and getattr(os, "geteuid", lambda: 0)() == 0:
            os.chown(p, uid, gid)

    def mkdir(self, rel, mode, uid, gid):
        os.mkdir(self._p(rel))
        self._own(self._p(rel), uid, gid)
        os.chmod(self._p(rel), mode)

    def rmdir(self, rel):
        os.rmdir(self._p(rel))

    def symlink(self, rel, target, uid, gid):
        os.symlink(target, self._p(rel))
        try:
            os.lchown(self._p(rel), uid, gid)
        except (OSError, AttributeError):
            pass

    def unlink(self, rel):
        os.unlink(self._p(rel))

    def rename(self, a, b):
        os.replace(self._p(a), self._p(b))

    def link(self, src, dst):
        os.link(self._p(src), self._p(dst))

    def write_stream(self, rel, chunks, mode, uid, gid, mtime):
        p = self._p(rel)
        with open(p, "wb") as f:
            for c in chunks:
                f.write(c)
            f.flush()
            # NO fsync per file: on the loop device each one forces a journal commit that
            # waits on the backing file through 9p (measured: 11 MB/s, in jbd2_log_wait_commit,
            # against ~150 MB/s streaming).  Durability comes from commit() - os.sync() before
            # the record is written - and a crash before it is what the dirty flag repairs.
        self._own(p, uid, gid)
        os.chmod(p, mode)
        os.utime(p, (mtime, mtime))

    def read_chunks(self, rel, chunk=1 << 20):
        with open(self._p(rel), "rb") as f:
            while True:
                b = f.read(chunk)
                if not b:
                    return
                yield b

    def set_attrs(self, rel, mode=None, uid=None, gid=None):
        p = self._p(rel)
        if (uid is not None or gid is not None) and hasattr(os, "chown"):
            st = os.lstat(p)
            os.chown(p, st.st_uid if uid is None else uid, st.st_gid if gid is None else gid)
        if mode is not None:
            os.chmod(p, mode)

    def free_bytes(self):
        return shutil.disk_usage(self.root).free

    def commit(self):
        os.sync()

    # the FsOps helpers, borrowed
    def exists(self, rel):
        return self.lstat(rel) is not None

    def walk_files(self, rel=""):
        return self._base.walk_files(self, rel)

    def rmtree(self, rel):
        return self._base.rmtree(self, rel)


class CardLock:
    """`with CardLock(card):` - one update of a card at a time.  A non-blocking flock on
    <card>.lock; a held lock is a LIVE run, never a stale one (the stale-loop sweep runs
    after this, so it can only ever find a dead run's leftovers)."""

    def __init__(self, card):
        self.path = card + LOCK_SUFFIX
        self.fd = None

    def __enter__(self):
        import fcntl
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            holder = ""
            try:
                holder = os.read(self.fd, 64).decode("utf-8", "replace").strip()
            except OSError:
                pass
            os.close(self.fd)
            self.fd = None
            raise Refused("another update of %s is still running%s (%s is locked)"
                          % (os.path.basename(self.path[:-len(LOCK_SUFFIX)]), (" - pid " + holder) if holder else "",
                             os.path.basename(self.path)))
        os.ftruncate(self.fd, 0)
        os.write(self.fd, ("%d\n" % os.getpid()).encode("utf-8"))
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            try:
                os.ftruncate(self.fd, 0)
            except OSError:
                pass
            os.close(self.fd)
            self.fd = None
        return False


def lock_held(card):
    """True when another process holds the card's update lock (a reader then says 'busy')."""
    path = card + LOCK_SUFFIX
    if os.name != "posix" or not os.path.exists(path):
        return False
    import fcntl
    fd = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def p2_backup(card):
    """<card>.p2.bak = the card's p2 as it is now (the rootfs: the one partition an interrupted
    write could leave unbootable; `dd` it back).  -> the path."""
    off, length = p2_range(card)
    bak = card + P2_BACKUP_SUFFIX
    with open(bak, "wb") as f:
        f.truncate(length)
    copy_range(card, off, bak, 0, length, "p2 backup", sparse=False, progress=None)
    return bak


def select_write_commands(items, remove=()):
    """The debugfs -w script that puts `items` = [(staged native path, name)] into SELECT_DIR
    IN PLACE (rm + write + mode/uid/gid) and removes `remove` names.  Pure."""
    cmds = []
    for _staged, name in items:
        cmds.append("rm " + dq(SELECT_DIR + "/" + name))
    for name in remove:
        cmds.append("rm " + dq(SELECT_DIR + "/" + name))
    for staged, name in items:
        cmds.append("write %s %s" % (dq(staged), dq(SELECT_DIR + "/" + name)))
    for _staged, name in items:
        card = dq(SELECT_DIR + "/" + name)
        cmds.append("set_inode_field %s mode 0100644" % card)
        cmds.append("set_inode_field %s uid 0" % card)
        cmds.append("set_inode_field %s gid 0" % card)
    return cmds


def write_select_files(card, files, remove=(), workdir=None):
    """Write small files into the card's p2 SELECT_DIR without extracting the partition: a
    debugfs -w script straight into the card (rm + write + mode/uid/gid), e2fsck -fn, the p2
    md5 sidecar rewritten.  `files` = {name: bytes}; names must be selector sidecars.  A kill
    mid-script leaves at worst one small file half written, which e2fsck -fy reconciles - the
    rootfs stays bootable, which the 352 MB extract/write-back of inject_card cannot promise.
    -> the names written."""
    need_tools("debugfs", "e2fsck")
    off, length = p2_range(card)
    ref = fs_ref(card, off)
    if not debugfs_exists(ref, SELECT_DIR):
        raise Refused("%s has no %s on its p2 (not a multi-boot card)" % (card, SELECT_DIR))
    rc, txt = e2fsck(ref)
    if rc != 0:
        raise Refused("p2 of %s is not clean before the write (e2fsck rc=%d):\n%s" % (card, rc, txt.strip()[-600:]))
    used, total = e2fsck_blocks(txt)
    bs = ext_block_size(card, off)
    free = (total - used) * bs
    need = sum(len(b) for b in files.values())
    reclaim = 0
    for e in debugfs_ls(ref, SELECT_DIR):
        if e[4] in files or e[4] in remove:
            reclaim += e[5]
    if need > free + reclaim - min(P2_FREE_MARGIN, total * bs // 20):
        raise Refused("p2 has %d KB free (+ %d KB the rewrite frees) and %s needs %d KB"
                      % (free >> 10, reclaim >> 10, ", ".join(sorted(files)), need >> 10))
    stage = tempfile.mkdtemp(prefix="mkmulticard.p2w.", dir=workdir)
    try:
        items = []
        for name in sorted(files):
            p = os.path.join(stage, name)
            with open(p, "wb") as f:
                f.write(files[name])
            items.append((p, name))
        present = {e[4] for e in debugfs_ls(ref, SELECT_DIR)}
        # rm only what is there (debugfs reports a missing rm as an error line); the script is
        # every rm, then every write, then every attribute - in that order
        cmds = ["rm " + dq(SELECT_DIR + "/" + n) for (_p, n) in items if n in present]
        cmds += ["rm " + dq(SELECT_DIR + "/" + n) for n in remove if n in present]
        cmds += ["write %s %s" % (dq(p), dq(SELECT_DIR + "/" + n)) for (p, n) in items]
        for _p, n in items:
            c = dq(SELECT_DIR + "/" + n)
            cmds += ["set_inode_field %s mode 0100644" % c, "set_inode_field %s uid 0" % c,
                     "set_inode_field %s gid 0" % c]
        debugfs_write_script(ref, cmds)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    rc, txt = e2fsck(ref)
    if rc != 0:
        raise Refused("p2 of %s is not clean after the write (e2fsck rc=%d):\n%s" % (card, rc, txt.strip()[-600:]))
    for name, data in files.items():
        back = debugfs_cat(ref, SELECT_DIR + "/" + name)
        if back != data:
            raise Refused("%s read back from p2 differs from what was written" % name)
    write_p2_sidecar(card)
    return sorted(files)


def write_trees(card, trees, build_json=None, workdir=None):
    """Record `trees` (a CardTrees) on the card's p2 - and, when given, the new build.json -
    through write_select_files."""
    files = {TREES_MANIFEST: trees.to_json()}
    if build_json is not None:
        files[BUILD_MANIFEST] = build_json if isinstance(build_json, bytes) else build_json.encode("utf-8")
    return write_select_files(card, files, workdir=workdir)


def plan_with_p7_sectors(card, new_sectors):
    """The card's own Plan (plan_from_card) with the multi p7 given `new_sectors` - what
    write_tables needs to grow the last partition in place."""
    G = Geometry.from_file(card)
    subs = multi_subdirs_on(card, 7)
    if not subs or len(G.logical) != 3:
        raise Refused("%s is not a multi-layout card with a p7 to grow" % card)
    base = Geometry(G.size, G.mbr, G.prim, G.ext, G.logical[:2], G.ebr_raw, card)
    return Plan(base, [], card, [], "multi", multi_sectors=int(new_sectors), multi_subdirs=subs, multi_src=None)


def grow_last_partition(card, new_sectors):
    """Grow the multi layout's p7 (the last partition) IN PLACE to `new_sectors`: the image
    file is extended, the extended container's and p7's table entries rewritten, then
    resize2fs runs on the loop device (unmounted) and e2fsck -fn checks the result.  The
    filesystem keeps its identity; only its block count moves.  -> the new Plan."""
    need_tools("resize2fs", "e2fsck", "losetup")
    plan = plan_with_p7_sectors(card, new_sectors)
    p7 = plan.multi_part
    old_total = os.path.getsize(card)
    if plan.total_bytes < old_total:
        raise Refused("p7 can only grow (%d -> %d sectors would shrink the image)" % (old_total // SECTOR, plan.total))
    say("growing p%d of %s to %d sectors (%s); the image becomes %s"
        % (p7.num, os.path.basename(card), p7.count, _gb(p7.count * SECTOR), _gb(plan.total_bytes)))
    set_windows_sparse(card)                       # the growth a hole, not zeros Windows writes out
    with open(card, "r+b") as f:
        f.truncate(plan.total_bytes)
    write_tables(plan, card)
    with LoopMount(card, p7.start * SECTOR, p7.count * SECTOR, mount=False) as loop:
        _run(["e2fsck", "-fp", loop], ok_rc=(0, 1))
        out = _run(["resize2fs", loop])
        say("resize2fs: " + " ".join(line.strip() for line in out.splitlines() if "now" in line))
    return plan


# ============================================================================= item 93: the record and `update`
CACHE_DIRNAME_HINT = "pinball_spike2_multiboot"
UPDATE_SLACK = 0.10                            # --expect-bytes tolerance
UPDATE_SLACK_BYTES = 64 << 20
P2_SKIP = ("usr/local/codeselect", "etc/init.d/game")   # what the primary gate leaves out of p2


def partition_free(path, offset, length):
    """(free, total) bytes of the ext4 at `offset`, from its superblock."""
    used, total = ext_used_bytes(path, offset)
    return max(0, total - used), total


def games_free(card, plan):
    """{partition number: (free, total)} of every games partition the plan names."""
    out = {}
    for p, _sub in plan.trees:
        if p.num not in out:
            out[p.num] = partition_free(card, p.start * SECTOR, p.count * SECTOR)
    return out


def source_tree(path, cache_dir=None, progress=None):
    """(SourceManifest, 'cached'|'hashed') of a SOURCE card's games tree (its p3 root).

    A base card + edits folder (PAD-241) is the BASE's manifest - cached like any card's -
    with the edited files re-described from the folder: only they are hashed, and their
    digests are cached too (plan and build are separate runs of this tool)."""
    ts = _treesync()
    es = edits_set(path)
    if es is not None:
        base_man, how = source_tree(es.base, cache_dir, progress)
        try:
            dcache = ts.cache_dir_for_write(cache_dir)
        except OSError:
            dcache = None
        f, r = open_source(path)
        try:
            tree = _editsource().overlay_manifest(base_man.tree, r, es, ts.TreeManifest, ts.FileRec,
                                                  cache_dir=dcache)
        finally:
            f.close()
        return ts.SourceManifest(tree, ts.source_stamp(path), base_man.uuid, base_man.sub,
                                 used_bytes=base_man.used_bytes), how
    part = source_part(path)
    return ts.source_manifest(path, part.start * SECTOR, part.count * SECTOR, root_ino=2, cache_dir=cache_dir,
                              progress=progress)


def card_tree(card, part, sub, cache_dir=None, progress=None, skip=None):
    """(SourceManifest, how) of one games tree ON a card - what `update` reads off a card built
    before trees.json existed, cached under the CARD's own stamp.  `skip` names root entries
    the walk leaves out (a store card's root: the store and the extras' trees)."""
    ts = _treesync()
    _v, _s, ext4, _a = _stern_plugins()
    with open(card, "rb") as f:
        r = ext4.Ext4Reader(f, part.start * SECTOR, part.count * SECTOR)
        root = tree_root_inode(r, sub)
    return ts.source_manifest(card, part.start * SECTOR, part.count * SECTOR, root_ino=root,
                              sub=device_name(part.num, sub), cache_dir=cache_dir, progress=progress, skip=skip)


def tree_skip(plan, sub):
    """What a walk of a games tree's root leaves out: lost+found - and, at a store card's root,
    the store and the extras' trees, which live beside the primary's own (item 95)."""
    ts = _treesync()
    # the TEST CARD entry's files (/games/padtest) sit at the primary's root and are the menu's, not the
    # game's: a tree record, an update's change check and verify all leave them out
    entry = () if sub else (TEST_ENTRY_SUBDIR,)
    if plan is not None and plan.layout == "store" and not sub:
        return tuple(ts.SKIP_ROOT) + tuple(ts.STORE_SKIP) + tuple(plan.store_subdirs) + entry
    if plan is not None and plan.layout == "store":
        # every store tree may carry its own .multiboot/deltas (item 107): the tool's, not the game's
        return tuple(ts.SKIP_ROOT) + tuple(ts.TREE_SKIP)
    return tuple(ts.SKIP_ROOT) + entry


def p2_digest(path, cache_dir=None):
    """A digest of a card's p2 CONTENT minus what this tool puts there (the selector directory
    and the hooked game script): the same for a source and for the card built from it, however
    many times the menu was re-injected, and unmoved by a rw mount (a range md5 is not).
    Cached under the file's stamp like a games tree."""
    ts = _treesync()
    t, st, cnt = Geometry.from_file(path).part(2)
    if t != 0x83:
        raise Refused("%s: p2 is type 0x%02x, not Linux" % (path, t))
    man, _how = ts.source_manifest(path, st * SECTOR, cnt * SECTOR, root_ino=2, sub="p2", cache_dir=cache_dir)
    # the hooked script is the file a linked game script leads to (PAD-742); the link stays
    game = resolve_link_path("/" + P2_SKIP[1],
                             lambda p: getattr(man.tree.symlinks.get(p.lstrip("/")), "target", None)).lstrip("/")
    files = dict(man.tree.files)
    upd = resolve_link_path(UPDATE_SCRIPT,
                            lambda p: getattr(man.tree.symlinks.get(p.lstrip("/")), "target", None)).lstrip("/")
    if upd in files:                   # PAD-1585: a guarded updater counts as Stern's own
        files[upd] = _unguarded_rec(path, st * SECTOR, cnt * SECTOR, files[upd])
    files.pop(GUARD_PROGRAMS.lstrip("/"), None)          # the guard's list of programs is this tool's too
    keep = ts.TreeManifest(
        {k: v for k, v in files.items() if not k.startswith(P2_SKIP[0]) and k not in (P2_SKIP[1], game)},
        {k: v for k, v in man.tree.symlinks.items() if not k.startswith(P2_SKIP[0])},
        {k: v for k, v in man.tree.dirs.items() if not k.startswith(P2_SKIP[0])})
    return hashlib.sha256(json.dumps(keep.to_dict(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def primary_identity(path, cache_dir=None):
    """{'p1_md5', 'p2_tree'}: what the update gate compares a card's primary with a source's."""
    t, st, cnt = Geometry.from_file(path).part(1)
    return {"p1_md5": md5_range(path, st * SECTOR, cnt * SECTOR), "p2_tree": p2_digest(path, cache_dir)}


def primary_differences(card, source, recorded=None, cache_dir=None):
    """Is the primary source a different BUILD from the card's?  The same one has the same p1 (the
    kernel) byte for byte, the same p2 content minus this tool's files, and a game script that is
    the card's without the hook.  `recorded` (trees.json's primary identity) stands in for the
    card's own p2 digest when present.  -> (the source's identity, [what differs])."""
    src = primary_identity(source, cache_dir)
    got = dict(recorded or {})
    if not got.get("p1_md5") or not got.get("p2_tree"):
        got = primary_identity(card, cache_dir)
    why = []
    if src["p1_md5"] != got["p1_md5"]:
        why.append("the kernel partition (p1) differs")
    if src["p2_tree"] != got["p2_tree"]:
        why.append("the rootfs (p2) differs beyond the boot menu's own files")
    try:
        cref = select_ref(card)
        cur = debugfs_cat(cref, p2_file(cref, GAME_SCRIPT)).decode("utf-8", "replace")
        t2, s2, c2 = Geometry.from_file(source).part(2)
        sref = fs_ref(source, s2 * SECTOR)
        orig = debugfs_cat(sref, p2_file(sref, GAME_SCRIPT)).decode("utf-8", "replace")
        if strip_hook(cur) != orig:
            why.append("%s differs beyond the hook" % GAME_SCRIPT)
    except Refused as e:
        why.append("the game script could not be compared (%s)" % e)
    return src, why


# ---- the primary on a new release (PAD-2329): its system partitions go with it ----------------
#: trees.json's primary identity while the system partitions are being carried: no digest in it, so
#: a run that follows an interrupted one measures the card and carries them again
CARRYING = {"carrying": True}


def system_backup_path(card, n):
    return card + (".boot.bak" if n == 0 else ".p%d.bak" % n)


def check_same_table(card, plan, sources):
    """Refuse a primary whose partitions do not lie where the card's do."""
    try:
        if plan.layout == "parts":
            want = make_plan(sources[0], sources[1:], "parts").table()
        elif plan.layout == "store":
            want = make_plan(sources[0], sources[1:], "store", store_sectors=plan.prims[2].count,
                             multi_subdirs=["img%d" % i for i in range(1, len(sources))],
                             work_sectors=plan.work_part.count if plan.work_part is not None else None).table()
        else:
            want = make_plan(sources[0], sources[1:], "multi", multi_sectors=plan.multi_part.count,
                             multi_subdirs=["img%d" % i for i in range(1, len(sources))]).table()
    except Refused as e:
        raise Refused("%s cannot take this card's place for image 0 (%s); build a fresh card."
                      % (os.path.basename(sources[0]), e))
    if want != plan.table():
        raise Refused("%s is another release than the one this card was built from, and its partitions are laid out "
                      "differently. An update cannot carry that; build a fresh card." % os.path.basename(sources[0]))


def system_range(card, n):
    """(offset, length) of a system area: 0 = the boot area in front of p1, else p1, p2, p5 or p6
    (p1 is the FAT the kernel is in).  The compact layout's bigger p3 moves p5 and p6, so an
    area's offset is each file's own."""
    if n == 0:
        return 0, PRE_P1 * SECTOR
    _t, st, cnt = Geometry.from_file(card).part(n)
    return st * SECTOR, cnt * SECTOR


def system_ranges(source, n):
    """What of the source's system area `n` a card must hold: [(offset in the area, length)].
    0 = the boot area in front of p1, less the partition entries (those are the card's own)."""
    if n == 0:
        return [(0, 0x1BE), (SECTOR, (PRE_P1 - 1) * SECTOR)]
    off, length = system_range(source, n)
    ranges = used_ranges(source, off // SECTOR, length)
    return [(0, length)] if ranges is None else ranges


def system_moved(card, source):
    """The system areas (0 = boot area, 1, 5, 6) the card holds other bytes in than `source`."""
    uc = _used_copy()
    moved = []
    for n in (0, 1, 5, 6):
        pieces = uc.schedule(system_ranges(source, n), [])
        with open(source, "rb") as a, open(card, "rb") as b:
            if uc.run_pass(_reads(a, system_range(source, n)[0]), pieces)[0] != \
                    uc.run_pass(_reads(b, system_range(card, n)[0]), pieces)[0]:
                moved.append(n)
    return moved


def back_up_system(card, areas, keep):
    """<card>.pN.bak of p2 and of each area about to be written.  `keep`: an interrupted run's
    backups are the good ones, the card is no longer what it was."""
    for n in [2] + list(areas):
        bak = system_backup_path(card, n)
        if keep and os.path.isfile(bak):
            continue
        off, length = system_range(card, n)
        fresh_sparse_file(bak, length)
        copy_range(card, off, bak, 0, length, "backup", progress=None)
        say("%s backed up to %s" % ("the boot area" if n == 0 else "p%d" % n, bak))


def carried_p2(card, source, tmp, inject):
    """A work file in `tmp` holding the source's p2 with the card's own menu directory in it,
    then `inject`ed.  -> its path.  Nothing is written to the card."""
    off, length = part_range(source, 2)
    p2 = os.path.join(tmp, "p2.img")
    with open(p2, "wb") as f:
        f.truncate(length)
    copy_range(source, off, p2, 0, length, "p2 of the new release", progress=None)
    out = os.path.join(tmp, "menu")
    os.mkdir(out)
    _run(["debugfs", "-R", "rdump %s %s" % (dq(SELECT_DIR), dq(out)), select_ref(card)])
    held = os.path.join(out, os.path.basename(SELECT_DIR))
    if not os.path.isfile(os.path.join(held, "images.conf")):
        raise Refused("the boot menu could not be read off %s" % card)
    with LoopMount(p2, 0, length) as mp:
        dest = os.path.join(mp, SELECT_DIR.lstrip("/"))
        shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        r = subprocess.run(["cp", "-a", held, dest], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if r.returncode != 0:
            raise Refused("the boot menu does not fit the new release's system partition: %s"
                          % r.stdout.decode("utf-8", "replace").strip()[-300:])
    inject(p2)
    return p2


def carry_system(card, source, inject, workdir=None, resumed=False):
    """Put the new release's system on the card: p2 with the card's menu, then the boot area, p5,
    p6 and p1 where they differ.  Everything is prepared before the first write, and the p2
    written first carries the CARRYING record, so a run cut short anywhere is finished by the
    next one."""
    tmp = tempfile.mkdtemp(prefix="mkmulticard.", dir=workdir)
    try:
        moved = system_moved(card, source)
        p2 = carried_p2(card, source, tmp, inject)
        back_up_system(card, moved, keep=resumed)
        off, length = p2_range(card)
        copy_range(p2, 0, card, off, length, "p2 write", sparse=False, progress=None)
        if md5_file(p2) != md5_range(card, off, length):
            raise Refused("p2 write mismatch")
        write_p2_sidecar(card)
        step_done("p2")
        for n in sorted(moved, key=lambda n: n == 1):       # the kernel last
            src_off, card_off = system_range(source, n)[0], system_range(card, n)[0]
            for o, m in system_ranges(source, n):
                copy_range(source, src_off + o, card, card_off + o, m, "system", sparse=False, progress=None)
            if n:
                drop_sidecars(card, n)
            step_done("p%d" % n)
        left = system_moved(card, source)
        if left:
            raise Refused("the new release's system did not read back from the card: %s" % left)
        say("system of %s carried: p2%s" % (os.path.basename(source), "".join(
            ", boot area" if n == 0 else ", p%d" % n for n in moved)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def step_done(name):
    """The tests stop an update here, after a named step has reached the card."""


def same_rootfs(a, b, cache_dir=None):
    """Do two source cards hold the same rootfs (p2), this tool's own files aside?"""
    return p2_digest(source_file(a), cache_dir) == p2_digest(source_file(b), cache_dir)


def copied_whole(plan, i, path):
    """Is source `i`'s games partition copied straight into the card (so the copy can hash it)?"""
    part, sub = plan.trees[i]
    return plan.layout != "store" and not sub and part.src == path and edits_set(path) is None


def record_copied(plan, rec, copied, cache_dir=None):
    """Put what the copy itself read into the record: the tree of every source whose games
    partition was copied by its used blocks, and - for one the copy could not hash - the tree
    record_sources left out."""
    ts = _treesync()
    srcs = [plan.primary] + list(plan.extras)
    for im in rec.images:
        part, _sub = plan.trees[im.index]
        path = srcs[im.index]
        got = copied.get(part.num) if copied_whole(plan, im.index, path) else None
        if got is None:
            if im.tree is None:
                man, _how = source_tree(path, cache_dir)
                im.tree, im.stamp, im.uuid = man.tree, man.stamp, man.uuid
            continue
        man, _how = ts.source_manifest(path, part.src_start * SECTOR, part.count * SECTOR, cache_dir=cache_dir,
                                       hashes=got.hashes, stamp=got.stamp)
        if im.tree is None:
            say("%s: %d files, %s (hashed as it was copied)"
                % (os.path.basename(path), len(man.tree.files), _gb(man.tree.bytes())))
        im.tree, im.stamp, im.uuid = man.tree, man.stamp, man.uuid


def record_sources(plan, cache_dir=None, progress=None, defer=False):
    """trees.json for a BUILD of `plan`: every source's games tree hashed (or from the cache),
    the primary's identity for the update gate.  -> CardTrees.  Prints one line per source.
    `defer`: a tree that is not in the cache and that the copy will hash anyway is left None,
    for record_copied."""
    ts = _treesync()
    images = []
    srcs = [plan.primary] + list(plan.extras)
    for i, (part, sub) in enumerate(plan.trees):
        path = srcs[i] if i < len(srcs) else None
        if not path:
            continue
        t0 = time.monotonic()
        if defer and copied_whole(plan, i, path):
            man, how = ts.source_manifest(path, part.src_start * SECTOR, part.count * SECTOR, cache_dir=cache_dir,
                                          cached_only=True)
            if man is None:
                images.append(ts.ImageTrees(i, device_name(part.num, sub), sub or "", None, None, None))
                continue
        else:
            man, how = source_tree(path, cache_dir, progress)
        took = "" if how == "cached" else " in %.0f s" % (time.monotonic() - t0)
        say("%s: %d files, %s (%s%s)" % (os.path.basename(path), len(man.tree.files), _gb(man.tree.bytes()), how, took))
        images.append(ts.ImageTrees(i, device_name(part.num, sub), sub or "", man.tree, man.stamp, man.uuid))
    return ts.CardTrees(images, primary=primary_identity(plan.primary, cache_dir), layout=plan.layout, version=VERSION)


def refuse_if_dirty(card, ref=None):
    rec = read_trees(card, ref)
    if rec is not None and rec.dirty:
        which = ", ".join("p%d" % n for n in rec.dirty)
        raise Refused("%s is mid-update (partition%s %s dirty): run `update` again to finish or repair it before "
                      "anything else writes to it" % (os.path.basename(card), "s" if len(rec.dirty) > 1 else "", which))


def card_in_use(card):
    """A sentence when something else holds the card open the way an in-place write would break:
    a fuse2fs mount of it (the emulator with its cache off mounts the ORIGINAL .raw) or a card
    cache copier whose command line names it (a dd publishing a torn copy as valid).  None when
    the card is free.  Linux only; elsewhere None."""
    if os.name != "posix":
        return None
    real = os.path.realpath(card)
    try:
        r = subprocess.run(["findmnt", "-rn", "-t", "fuse.fuse2fs,fuse.ext4,fuse", "-o", "SOURCE,TARGET"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        for line in r.stdout.decode("utf-8", "replace").splitlines():
            parts = line.split()
            if parts and os.path.realpath(parts[0]) == real:
                return "%s is mounted at %s (fuse2fs - the emulator?); stop that first" % (
                    os.path.basename(card), parts[1] if len(parts) > 1 else "?")
    except OSError:
        pass
    home = os.environ.get("PAD_HOME") or os.path.expanduser("~")
    # the same choice cardmount.sh makes (PAD-651): the shared store when it is mounted
    cache = os.environ.get("PAD_CARD_CACHE_DIR") or (
        "/mnt/wsl/cards/cardcache" if os.path.isdir("/mnt/wsl/cards/cardcache")
        else os.path.join(home, "cardcache"))
    if os.path.isdir(cache):
        for name in os.listdir(cache):
            if not name.endswith(".pid"):
                continue
            try:
                with open(os.path.join(cache, name)) as f:
                    pid = int(f.read().split()[0])
                with open("/proc/%d/cmdline" % pid, "rb") as f:
                    cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
            except (OSError, ValueError, IndexError):
                continue
            if card in cmd or real in cmd:
                return "the emulator's card cache is copying %s right now (pid %d); let it finish" % (
                    os.path.basename(card), pid)
    return None


def bypass_tree_bytes(elf, sdata, gpath, title, auto=True):
    """PURE: the validator bypass on a tree's bytes -> (state before, new ELF or None, new .sidx
    or None, notes).  The ELF is patched when armed; the .sidx record is refreshed whenever its
    digest disagrees with the ELF as it will be - NEVER gated on the ELF's state (a tree whose
    game was already patched but whose manifest still says otherwise is exactly the case the
    spk layer flags)."""
    valpatch, sidx, _e, _a = _stern_plugins()
    elf = bytearray(elf)
    state = bypass_state(elf, auto=auto)
    notes = ["%s (%d bytes): %s" % (gpath, len(elf), state)]
    new_elf = None
    if state in ("armed", "half", "auto"):
        overlay, _status = valpatch.bypass_overlay(bytes(elf))
        for poff, b in sorted(overlay.items()):
            elf[poff:poff + len(b)] = b
        new_elf = bytes(elf)
        notes.append("bx lr at ELF offset 0x%x%s" % (
            valpatch.find_validation_exec(bytes(elf)),
            ", grade restore off at 0x%x" % valpatch.find_grade_restore(bytes(elf))
            if valpatch.find_grade_restore(bytes(elf)) is not None else ", grade restore NOT located"))
        for poff, b in sorted((auto_update_overlay(elf) if auto else {}).items()):
            elf[poff:poff + len(b)] = b
            new_elf = bytes(elf)
            notes.append("automatic update install off at ELF offset 0x%x" % poff)
    new_sidx = None
    if sdata is not None and state in ("armed", "half", "auto", "bypassed"):
        recs, _crc, fmt = sidx.parse_records(sdata)
        cands = [gpath, "%s/game" % title, "%s/game_real" % title]
        rec_path = next((c for c in cands if c in recs), None)
        if rec_path is None:
            notes.append("the .sidx has no record for %s - the spk layer may flag the game file" % gpath)
        else:
            hm, md = sidx.digests(bytes(elf))
            buf = bytearray(sdata)
            for foff, rb in sidx.record_field_writes(recs[rec_path], hm, md, fmt):
                buf[foff:foff + len(rb)] = rb
            if bytes(buf) != bytes(sdata):
                new_sidx = bytes(buf)
                notes.append(".sidx record %r (%s) refreshed" % (rec_path, fmt))
    return state, new_elf, new_sidx, notes


def _find_tree_game(root):
    """(title, game rel, sidx rel or None) inside a MOUNTED tree at `root`, the way tree_game
    and tree_sidx find them through the reader."""
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if name in ("lost+found", "spk") or not os.path.isdir(d) or os.path.islink(d):
            continue
        if not os.path.exists(os.path.join(d, "game")):
            continue
        for cand in ("game_real", "game"):
            p = os.path.join(d, cand)
            if os.path.isfile(p) and not os.path.islink(p) and os.path.getsize(p) > 0:
                spath = None
                idx = os.path.join(root, "spk", "index")
                if os.path.isdir(idx):
                    cands, links, other = [], {}, []
                    for s in sorted(os.listdir(idx)):
                        full = os.path.join(idx, s)
                        if not s.endswith(".sidx"):
                            continue
                        if os.path.islink(full):
                            links[s] = os.readlink(full)
                        elif os.path.isfile(full):
                            m = SIDX_NAME_RE.match(s)
                            if m:
                                cands.append((s, m.group("pkg"), version_text(m.group("ver"))))
                            else:
                                other.append(s)
                    order = live_sidx_order(cands, links, name) + other
                    if order:
                        spath = "spk/index/" + order[0]
                return name, "%s/%s" % (name, cand), spath
    raise Refused("no title directory with a game file in %s" % root)


def apply_bypass_fs(ops, prefix, deltas=None):
    """The validator bypass on the tree at `prefix` through a mounted filesystem (never a raw
    write behind a mount): the patched ELF and the refreshed .sidx are written tmp + rename
    with the old files' mode/owner/mtime.  -> (state before, {rel: sha256 of what is now on the
    card}, notes).  `deltas`: the store tree's record of its delta files (item 107).  A game or
    .sidx kept as one is read as the file the tree really holds, base + delta (PAD-1626: its
    own name links the BASE - another tree's stock game - and patching that put the stock game
    under a mode build's image); what is written is that file whole, so the caller drops it
    from the tree's deltas (:func:`drop_bypassed_deltas`)."""
    ts = _treesync()
    root = ops._p(prefix) if prefix else ops.root
    title, gpath, spath = _find_tree_game(root)

    def _read(rel):
        if deltas and rel in deltas:
            try:
                return ts.delta_content(ops, deltas[rel])
            except ValueError as e:
                raise Refused("%s is stored as a delta that can't be rebuilt (%s)" % (rel, e))
        with open(os.path.join(root, rel), "rb") as f:
            return f.read()
    elf = _read(gpath)
    sdata = _read(spath) if spath else None
    state, new_elf, new_sidx, notes = bypass_tree_bytes(elf, sdata, gpath, title)
    written = {}
    for rel, data in ((gpath, new_elf), (spath, new_sidx)):
        if data is None or rel is None:
            continue
        full = ts._join(prefix, rel)
        st = ops.lstat(full)
        tmp = ts.tmp_name(full)
        ops.write_stream(tmp, [data], st["mode"], st["uid"], st["gid"], st["mtime"])
        ops.rename(tmp, full)
        written[rel] = hashlib.sha256(data).hexdigest()
    return state, written, notes, gpath, spath


def carry_bypass_record(old_im, tree, gpath, spath, written):
    """The bypass record an updated tree keeps: the old image's, with the paths of now and the
    digest of every file the bypass just wrote.  A game or .sidx the update REPLACED from the
    source and the bypass left alone (the source came bypassed, its pair already agreeing)
    holds the source's bytes, so the old image's bypass digest for it is dropped - left in,
    verify holds the card to the replaced file's patched digest and fails it (PAD-1715: the
    .sidx of a mode build's new image read FAIL against the old image's refreshed one)."""
    by = dict(old_im.bypass or {}) if old_im is not None else {}
    by["game_path"] = gpath
    by["sidx_path"] = spath
    for rel, sha in written.items():
        by["game" if rel == gpath else "sidx"] = sha
    for rel, key in ((gpath, "game"), (spath, "sidx")):
        if not rel or rel in written or not by.get(key) or not tree.files.get(rel):
            continue
        if old_im is not None and old_im.tree.files.get(rel) != tree.files.get(rel):
            by.pop(key, None)                     # replaced from the source: its digest is the source's
    return by


def adopt_written(ops, prefix, written):
    """After the bypass wrote a patched game / a refreshed .sidx into a store card's tree (a
    new inode each, tmp + rename), link them into the store under their own keys - or replace
    them by a link to the identical blob another tree's bypass already made - so every file of
    every tree stays a link to a blob (what verify holds a store card to)."""
    ts = _treesync()
    for rel, sha in written.items():
        full = ts._join(prefix, rel)
        st = ops.lstat(full)
        if st is None or st["kind"] != "file":
            continue
        blob = ts.BLOBS_DIR + "/" + "%s.%04o.%d.%d" % (sha, st["mode"] & 0o7777, st["uid"], st["gid"])
        bst = ops.lstat(blob)
        if bst is None:
            ops.link(full, blob)
        elif bst["ino"] != st["ino"]:
            tmp = ts.tmp_name(full)
            if ops.exists(tmp):
                ops.unlink(tmp)
            ops.link(blob, tmp)
            ops.rename(tmp, full)


def drop_bypassed_deltas(ops, prefix, deltas, written):
    """After :func:`apply_bypass_fs` wrote a store tree's game / .sidx whole (PAD-1626): the
    tree's deltas without those files, its `.multiboot/deltas` index rewritten to match (so the
    card never rebuilds the old file over the patched one at boot) -> the deltas left, or None."""
    if not deltas or not any(rel in deltas for rel in written):
        return deltas or None
    left = {rel: v for rel, v in deltas.items() if rel not in written}
    _treesync().write_delta_index(ops, prefix, left)
    return left or None


def build_store(plan, out, trees):
    """Turn the freshly copied p3 of a store card into the store (item 95): resize2fs on the
    loop device grows Stern's own filesystem to the plan's size (its UUID, label, features and
    inode numbers untouched); through one rw mount the primary's files are linked into
    `.blobs/` without a byte rewritten (adopt_tree), then every extra is synced into its
    imgK/ writing only the blobs the store does not hold yet."""
    ts = _treesync()
    _v, _s, ext4, _a = _stern_plugins()
    need_tools("resize2fs", "e2fsck", "losetup")
    p3 = plan.prims[2]
    off, length = p3.start * SECTOR, p3.count * SECTOR
    t0 = time.monotonic()
    if p3.count > (plan.store_src_count or p3.count):
        PROGRESS.step("growing the games partition to %s" % _gb(length))
        with LoopMount(out, off, length, mount=False) as loop:
            _run(["e2fsck", "-fp", loop], ok_rc=(0, 1))
            res = _run(["resize2fs", loop])
            say("resize2fs p3: " + " ".join(line.strip() for line in res.splitlines() if "now" in line))
    srcs = [plan.primary] + list(plan.extras)
    with LoopMount(out, off, length) as mp:
        ops = DirOps(mp)
        man0 = trees.image(0).tree
        PROGRESS.step("linking the primary's %d files into the store" % len(man0.files))
        st = ts.adopt_tree(ops, "", man0)
        say("store: the primary's tree adopted - %d files became blobs, %d duplicates inside it freed (%s)"
            % (st["adopted"], st["deduped"], _gb(st["bytes_freed"])))
        for i, (part, sub) in enumerate(plan.trees):
            if i == 0:
                continue
            tree = trees.image(i).tree
            if not ops.exists(sub):
                ops.mkdir(sub, 0o755, 0, 0)
            changes = ts.diff_tree(None, tree)
            deltas = (plan.store_deltas[i] if plan.store_deltas and i < len(plan.store_deltas) else None) or {}
            f, r = open_source(srcs[i])
            with f:
                if not tree.inodes:                              # a cached manifest: find the inodes
                    for rel, kind, ino, _node in r.iter_tree(2):
                        if kind == "file":
                            tree.inodes[rel] = ino
                PROGRESS.step("writing image %d (%s) into the store" % (i, _editsource().describe(srcs[i])),
                              sum(c.size for c in changes if c.op == "write"))
                stats = ts.apply_changes(ops, sub, changes, tree, ts.ReaderSource(r, tree), PROGRESS, store=True,
                                         deltas=deltas)
            say("image %d %s: %d files written (%s), %d linked to blobs the store already held%s"
                % (i, device_name(part.num, sub), stats["written"], _gb(stats["bytes"]), stats["linked"],
                   store_delta_words(stats)))
            # the tree's own index of its deltas (what the card reads at boot) and the record's
            record_deltas(ops, sub, trees.image(i), stats)
        ops.commit()
    if plan.work_part is not None:
        format_work_partition(out, plan)
    say("store built in %.0f s" % (time.monotonic() - t0))


def format_work_partition(card, plan):
    """The deltas' work partition (item 107): an empty ext4 with the stock p3's feature set
    (the card's 3.14 kernel must mount it), written straight into the card file at the
    partition's offset - no loop device, nothing to copy - and e2fsck -fn'd."""
    wp = plan.work_part
    need_tools("mke2fs", "e2fsck")
    PROGRESS.step("formatting the work partition p%d (%s)" % (wp.num, _gb(wp.count * SECTOR)))
    _run(["mke2fs", "-q", "-F", "-t", "ext4", "-m", "0", "-L", WORK_LABEL, "-O", MULTI_FEATURES,
          "-E", "offset=%d,lazy_itable_init=0,lazy_journal_init=0" % (wp.start * SECTOR),
          card, str(wp.count * SECTOR // 1024) + "k"])
    rc, txt = e2fsck(fs_ref(card, wp.start * SECTOR))
    if rc != 0:
        raise Refused("the work partition p%d is not clean after mke2fs (rc=%d):\n%s" % (wp.num, rc, txt))
    say("work partition p%d: %s of empty ext4 (label %s) for the deltas' rebuilt files"
        % (wp.num, _gb(wp.count * SECTOR), WORK_LABEL))


def need_materializer(plan, selector_dir):
    """A plan that stores a delta (item 107) needs materialize.py on the card, or every
    variant boots on the base's songs with nothing said: refuse up front, before the copy,
    naming the file and where it comes from.  A plan without a delta needs nothing."""
    n = sum(len(d) for d in (plan.store_deltas or []))
    if not n:
        return
    if selector_dir is None:
        raise Refused("%d file(s) would be stored as deltas, and a card built with --no-inject has no "
                      "boot menu to rebuild them at boot: inject the selector, or build without deltas" % n)
    if not os.path.isfile(os.path.join(selector_dir, "materialize.py")):
        raise Refused("%d file(s) would be stored as deltas, but selector dir %s has no materialize.py to "
                      "rebuild them at boot - rebuild the selector with %s (it installs the file beside "
                      "select.sh)" % (n, selector_dir, os.path.join(HERE, "buildselect.sh")))


def store_delta_words(stats):
    """The delta half of a store write's line, or '' (item 107)."""
    if not stats.get("delta_files") and not stats.get("delta_skipped"):
        return ""
    out = ", %d stored as delta(s)" % len(stats["delta_files"])
    if stats.get("deltas"):
        out += " (%d written, %s of ranges)" % (stats["deltas"], _gb(stats["delta_bytes"]))
    if stats.get("delta_skipped"):
        out += ", %d planned delta(s) stored whole (no base here)" % stats["delta_skipped"]
    return out


def record_deltas(ops, prefix, im, stats):
    """After apply_changes on a store tree (item 107): the tree's `.multiboot/deltas` index
    written or removed to match what was stored, and the record's entry set."""
    ts = _treesync()
    files = stats.get("delta_files") or None
    ts.write_delta_index(ops, prefix, files)
    if im is not None:
        im.deltas = dict(files) if files else None


def bypass_store(card, plan, trees):
    """The validator bypass on every tree of a store card, THROUGH the mount: a raw write
    behind a shared blob would patch every tree at once and leave the record wrong.  Each
    tree's patched game and refreshed .sidx are written as their own inodes, then linked into
    the store under their own keys (two trees with the same stock game share one patched one);
    the digests go into the record; blobs nothing links any more are removed."""
    print("== validator bypass (through the store's mount)")
    p3 = plan.prims[2]
    with LoopMount(card, p3.start * SECTOR, p3.count * SECTOR) as mp:
        ops = DirOps(mp)
        bypass_store_ops(ops, plan, trees)
        ops.commit()


def bypass_store_ops(ops, plan, trees):
    """:func:`bypass_store`'s work on the store's mounted p3 (`ops`), every tree in turn."""
    ts = _treesync()
    for i, (part, sub) in enumerate(plan.trees):
        dev = device_name(part.num, sub)
        im = trees.image(i)
        try:
            state, written, notes, gpath, spath = apply_bypass_fs(ops, sub or "", im.deltas)
        except Refused as e:
            print("image %d %s: validator: SKIPPED (%s)" % (i, dev, e))
            continue
        adopt_written(ops, sub or "", written)
        im.deltas = drop_bypassed_deltas(ops, sub or "", im.deltas, written)
        if written:
            by = {"game_path": gpath, "sidx_path": spath}
            for rel, sha in written.items():
                by["game" if rel == gpath else "sidx"] = sha
            im.bypass = by
        after = "bypassed" if (written and gpath in written) or state == "bypassed" else state
        line = bypass_words(after)
        if written:
            line += " (%s written)" % ", ".join(sorted(written))
        elif state == "bypassed":
            line += " (already)"
        print("image %d %s: %s - %s" % (i, dev, line, "; ".join(notes)))
    n, nbytes = ts.gc_blobs(ops, keep_deltas=trees.delta_names())
    if n:
        say("store: %d blob(s) no tree links any more removed (%s)" % (n, _gb(nbytes)))


def verify_store(card, plan, rec, check, mode="full"):
    """The store's own invariants (item 95): every blob's name parses and its inode's
    mode/owner match the name; every regular file of every tree IS a link into the store (the
    same inode as a blob); every blob's link count is 1 + the links the trees hold; no
    half-written blob, no orphan; and, in 'full' mode, every blob's content hashes to its
    name (the trees' own content is verify_trees' business)."""
    ts = _treesync()
    _v, _s, ext4, _a = _stern_plugins()
    p3 = plan.prims[2]
    with open(card, "rb") as f:
        r = ext4.Ext4Reader(f, p3.start * SECTOR, p3.count * SECTOR)
        ents = _dir_entries(r, 2)
        if ts.BLOBS_DIR not in ents:
            check("store: %s at the root of p3" % ts.BLOBS_DIR, False)
            return
        blobs, deltas, bad_names, bad_attrs, tmp = {}, {}, [], [], []
        for name, (c, _t) in _dir_entries(r, ents[ts.BLOBS_DIR][0]).items():
            node = r.read_inode(c)
            if ts.is_tmp(name):
                tmp.append(name)
                continue
            if (node["mode"] & ext4.S_IFMT) != ext4.S_IFREG:
                bad_names.append(name)
                continue
            if name.endswith(ts.DELTA_SUFFIX):
                # a delta blob (item 107): its name carries the FILE's mode/owner (the tree's
                # link is the base's inode); the blob itself is nobody's file and is not linked
                if ts.parse_delta_name(name) is None:
                    bad_names.append(name)
                    continue
                deltas[name] = (c, node)
                continue
            key = ts.parse_blob_key(name)
            if key is None:
                bad_names.append(name)
                continue
            if (node["mode"] & 0o7777, node["uid"], node["gid"]) != key[1:]:
                bad_attrs.append(name)
            blobs[name] = (c, node)
        check("store: %d blobs%s, every name a blob's, none half-written"
              % (len(blobs), (" + %d deltas" % len(deltas)) if deltas else ""), not bad_names and not tmp,
              "odd %r tmp %r" % (bad_names[:3], tmp[:3]))
        check("store: blob mode/owner match their names", not bad_attrs, "%r" % bad_attrs[:3])
        if deltas or (rec is not None and rec.has_deltas()):
            verify_deltas(r, rec, blobs, deltas, check, mode)
        by_ino = {c: name for name, (c, _n) in blobs.items()}
        refs = collections.Counter()
        unlinked = []
        for i, (part, sub) in enumerate(plan.trees):
            try:
                root = tree_root_inode(r, sub)
            except Refused as e:
                check("store: image %d %s root" % (i, device_name(part.num, sub)), False, str(e))
                continue
            for rel, kind, ino, _node in r.iter_tree(root, skip=tree_skip(plan, sub)):
                if kind != "file":
                    continue
                if ino in by_ino:
                    refs[ino] += 1
                else:
                    unlinked.append("%s:%s" % (device_name(part.num, sub), rel))
        check("store: every file of every tree is a link into the store", not unlinked, "%r" % unlinked[:5])
        bad_links = ["%s links %d refs %d" % (name, node["links"], refs.get(c, 0))
                     for name, (c, node) in blobs.items() if node["links"] != 1 + refs.get(c, 0)]
        check("store: link count = 1 + references, every blob", not bad_links, "%r" % bad_links[:3])
        orphans = [name for name, (c, _n) in blobs.items() if refs.get(c, 0) == 0]
        check("store: no orphan blobs", not orphans, "%r" % orphans[:3])
        if mode == "full":
            t0 = time.monotonic()
            bad, nbytes = [], 0
            for name, (c, node) in sorted(blobs.items()):
                nbytes += node["size"]
                if ts.hash_inode(r, node) != name.split(".")[0]:
                    bad.append(name)
            check("store: %d blobs hash to their names (%s, %.0f s)" % (len(blobs), _gb(nbytes), time.monotonic() - t0),
                  not bad, "%r" % bad[:3])


def verify_deltas(r, rec, blobs, deltas, check, mode):
    """The delta half of a store's invariants (item 107): every delta the record names is in
    the store and every delta in the store is named (a delta nobody names is what an older
    tool's gc would have removed, and one the record names but the store lacks is a variant
    that boots on the base's songs); each delta's header names a base blob the store holds at
    the right size; and, in 'full' mode, base + delta hashes to the delta's name."""
    ts = _treesync()
    mz = ts._materialize()
    named = rec.delta_names() if rec is not None else set()
    check("store: %d delta blob(s) = the %d the record names" % (len(deltas), len(named)), set(deltas) == named,
          "unnamed %r missing %r" % (sorted(set(deltas) - named)[:3], sorted(named - set(deltas))[:3]))
    bad_base, bad_hash, nbytes = [], [], 0
    t0 = time.monotonic()
    for name, (c, node) in sorted(deltas.items()):
        try:
            head = mz.read_header(_InodeFile(r, node))
        except (ValueError, IOError, OSError) as e:
            bad_base.append("%s: %s" % (name[:20], e))
            continue
        base = blobs.get(head["base"])
        if base is None or base[1]["size"] != head["size"]:
            bad_base.append("%s: base %s %s" % (name[:20], head["base"][:20], "missing" if base is None else "wrong size"))
            continue
        if mode == "full":
            nbytes += head["size"] + node["size"]
            got = mz.hash_with_delta((d for _o, d in r.read_file_chunks(base[1])), _InodeFile(r, node), head)
            if got != ts.parse_delta_name(name)[0]:
                bad_hash.append(name[:20])
    check("store: every delta names a base blob the store holds at its size", not bad_base, "%r" % bad_base[:3])
    if mode == "full":
        check("store: %d delta(s) rebuild to their names over their bases (%s, %.0f s)"
              % (len(deltas), _gb(nbytes), time.monotonic() - t0), not bad_hash, "%r" % bad_hash[:3])


class _InodeFile:
    """A read-only file object over one inode of an Ext4Reader: read/readline/seek/tell, what
    materialize.py's header parser and hasher want.  A read maps its file range to disk
    ranges (Ext4Reader.disk_ranges) and reads exactly those, at least 1 MiB at a time, so a
    header parse is one read and a payload walk reads each range once."""

    def __init__(self, reader, node):
        self.r, self.node = reader, node
        self.size = node["size"]
        self.pos = 0
        self._buf = b""
        self._buf_at = 0

    def _fill(self, upto):
        """Make sure the buffer covers [pos, upto)."""
        if self._buf_at <= self.pos and upto <= self._buf_at + len(self._buf):
            return
        want = min(max(upto - self.pos, 1 << 20), self.size - self.pos)
        out = bytearray()
        for disk, n in self.r.disk_ranges(self.node, self.pos, want):
            self.r.f.seek(disk)
            out += self.r.f.read(n)
        self._buf = bytes(out)
        self._buf_at = self.pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        n = max(0, min(n, self.size - self.pos))
        if n == 0:
            return b""
        self._fill(self.pos + n)
        start = self.pos - self._buf_at
        out = self._buf[start:start + n]
        self.pos += len(out)
        return out

    def readline(self):
        out = bytearray()
        while self.pos < self.size:
            b = self.read(1)
            out += b
            if b == b"\n":
                break
        return bytes(out)

    def seek(self, pos, whence=0):
        if whence == 1:
            pos += self.pos
        elif whence == 2:
            pos += self.size
        self.pos = max(0, min(int(pos), self.size))
        return self.pos

    def tell(self):
        return self.pos


def bypass_explains(reader, root_ino, rels, by):
    """Which of `rels` (files whose content differs from what the record holds) are the
    validator bypass's own work on a card whose record does not name it - every card a
    version before this one built, where the record was injected before the raw bypass
    patched the game and its .sidx.

    A file qualifies only when it is THIS tree's game or THIS tree's .sidx, the record holds
    no bypass digest of its own for it, and the pair on the card is exactly what the bypass
    produces: the game reads 'bypassed' and its .sidx record already matches that very ELF,
    so bypass_tree_bytes has nothing left to write.  Anything else stays a FAIL."""
    out = set()
    if not rels:
        return out
    try:
        title, gpath, _gino, gnode = tree_game(reader, root_ino)
        spath, snode = tree_sidx(reader, root_ino)
        elf = reader.read_file_bytes(gnode)
        sdata = reader.read_file_bytes(snode) if snode is not None else None
        state, new_elf, new_sidx, _notes = bypass_tree_bytes(elf, sdata, gpath, title, auto=False)
    except Exception:                        # noqa: BLE001 - a pair that cannot be read explains nothing
        return out
    if state != "bypassed" or new_elf is not None or new_sidx is not None:
        return out
    for rel in rels:
        if rel == gpath and not by.get("game"):
            out.add(rel)
        elif spath is not None and rel == spath and not by.get("sidx"):
            out.add(rel)
    return out


def verify_trees(card, plan, rec, mode, check, touched=None, hashed=None):
    """Every recorded tree against trees.json: paths, kinds, mode/owner, symlink targets, and
    the CONTENT of every file ('full'), of the touched files + game + .sidx ('touched') or of a
    sample of 32 + game + .sidx ('quick').  The bypass's own digests override the source's for
    the game and the .sidx; on a card built before the build recorded them, bypass_explains
    tells the bypass's own two files from a difference that matters.  `hashed` {partition
    number: {inode number: sha256}} holds what this verify has already read off the card."""
    ts = _treesync()
    hashed = {} if hashed is None else hashed
    _v, _s, ext4, _a = _stern_plugins()
    import random
    for im in rec.images:
        if im.index >= len(plan.trees):
            check("image %d %s recorded but not on the card" % (im.index, im.device), False)
            continue
        part, sub = plan.trees[im.index]
        dev = device_name(part.num, sub)
        want = im.tree
        by = im.bypass or {}
        override = {by.get("game_path"): by.get("game"), by.get("sidx_path"): by.get("sidx")}
        # a delta'd file (item 107) is the BASE blob's inode on the card: it hashes to the base
        for rel in (im.deltas or {}):
            override[rel] = im.base_sha(rel)
        t0 = time.monotonic()
        with open(card, "rb") as f:
            r = ext4.Ext4Reader(f, part.start * SECTOR, part.count * SECTOR)
            root = tree_root_inode(r, sub)
            files, links, dirs, nodes, inos = {}, {}, {}, {}, {}
            for rel, kind, ino, node in r.iter_tree(root, skip=tree_skip(plan, sub)):
                if kind == "file":
                    files[rel] = node
                    inos[rel] = ino
                elif kind == "symlink":
                    links[rel] = r.read_symlink(node)
                elif kind == "dir":
                    dirs[rel] = node
                nodes[rel] = node
            missing = sorted(set(want.files) - set(files))[:5]
            extra = sorted(set(files) - set(want.files))[:5]
            detail = ("missing %r " % missing if missing else "") + ("extra %r" % extra if extra else "")
            check("image %d %s files: %d recorded, %d on the card" % (im.index, dev, len(want.files), len(files)),
                  set(files) == set(want.files), detail)
            links_ok = set(links) == set(want.symlinks) and all(
                links[k] == want.symlinks[k].target for k in want.symlinks if k in links)
            check("image %d %s symlinks" % (im.index, dev), links_ok)
            check("image %d %s directories" % (im.index, dev), set(dirs) == set(want.dirs))

            def attrs_of(rel):
                return files[rel]["mode"] & 0o7777, files[rel]["uid"], files[rel]["gid"]
            bad_attr = [rel for rel, rr in want.files.items()
                        if rel in files and attrs_of(rel) != (rr.mode, rr.uid, rr.gid)]
            check("image %d %s file mode/owner" % (im.index, dev), not bad_attr, "%r" % bad_attr[:5])
            if mode == "full":
                sample = sorted(want.files)
            else:
                sample = set((touched or {}).get(im.index, ()))
                sample |= {k for k in override if k}
                if mode == "quick":
                    pool = [k for k in want.files if k not in sample]
                    random.seed(1)
                    sample |= set(random.sample(pool, min(32, len(pool))))
                sample = sorted(k for k in sample if k in want.files)
            bad = []
            nbytes = 0
            known = hashed.setdefault(part.num, {})
            known.update(ts.hash_inodes(r, {inos[rel]: files[rel] for rel in sample
                                            if rel in files and inos[rel] not in known}))
            for rel in sample:
                if rel not in files:
                    continue
                got = known[inos[rel]]
                nbytes += files[rel]["size"]
                exp = override.get(rel) or want.files[rel].sha256
                if got != exp:
                    bad.append(rel)
            explained = bypass_explains(r, root, bad, by)
            bad = [rel for rel in bad if rel not in explained]
            detail = "differ: %r" % bad[:5] if bad else (
                "the validator bypass patched %s after the record was taken" % ", ".join(sorted(explained))
                if explained else "")
            check("image %d %s content: %d of %d files re-hashed (%s, %.0f s)"
                  % (im.index, dev, len(sample), len(want.files), _gb(nbytes), time.monotonic() - t0),
                  not bad, detail)


def trees_report(card, plan, rec, warnings):
    """inspect's 'trees' block, or None for a card with no record."""
    if rec is None:
        return None
    ts = _treesync()
    free = None
    if plan is not None:
        try:
            free = sum(fr for fr, _t in games_free(card, plan).values())
        except (Refused, OSError, struct.error) as e:
            warnings.append("the games partitions' free space could not be read: %s" % e)
    images = []
    for im in rec.images:
        changed = None
        if im.stamp and im.stamp.get("path") and source_exists(im.stamp["path"]):
            changed = not ts.stamps_equal(ts.source_stamp(im.stamp["path"]), im.stamp)
        images.append(collections.OrderedDict([
            ("index", im.index), ("device", im.device), ("files", len(im.tree.files)),
            ("tree_bytes", im.tree.bytes()), ("source_stamp", im.stamp), ("source_changed", changed)]))
    store = None
    if plan is not None and plan.layout == "store":
        unique, shared = ts.dedup_costs(rec.images)
        store = collections.OrderedDict([("shared_bytes", shared), ("unique_bytes", unique)])
        store["work_bytes"] = plan.work_part.count * SECTOR if plan.work_part is not None else None
        if rec.has_deltas():
            store["deltas"] = [collections.OrderedDict([
                ("index", im.index), ("files", sorted(im.deltas)),
                ("delta_bytes", sum(v["bytes"] for v in im.deltas.values())),
                ("saved_bytes", sum(v["size"] - v["bytes"] for v in im.deltas.values()))])
                for im in rec.images if im.deltas]
    return collections.OrderedDict([
        ("recorded", True), ("written", rec.written), ("version", rec.version), ("free_bytes", free),
        ("layout", plan.layout if plan is not None else rec.layout), ("store", store),
        ("synced", rec.synced), ("dirty", rec.dirty), ("images", images)])


def _print_update_rows(u):
    flags = (" dirty" if u["dirty"] else "") + (" unrecorded" if u["unrecorded"] else "")
    print("update-card %s layout %s%s" % (u["card"], u["layout"], flags))
    for i, dev, how, base in u["sources"]:
        print("update-source %d %s %s %s" % (i, dev, how, base or "-"))
    for i, dev, n, nbytes, action, base in u["files"]:
        print("update-files %d %s %d %d %s %s" % (i, dev, n, nbytes, action, base or "-"))
    print("update-inject %s" % ("yes" if u["inject"] else "no"))
    if u.get("system"):
        print("update-system yes")
    print("update-size %d" % u["size"])
    print("update-peak %d" % u["peak"])
    print("update-free %d" % u["free_after"])
    print("update-grow %s" % ("p%d %d" % u["grow"] if u["grow"] else "none"))
    print("update-fits %s" % ("YES" if u["fits"] else "NO"))
    for note in u["notes"]:
        print("update-note %s" % note)


def update_card(a):
    """`update`: the card changes in place - only what changed since it was built (or last
    updated).  The order of business, each step refusing before anything is written:
    the card is a regular file nobody else holds; the lock; the record (or, for a card built
    before item 93, its trees hashed once off the card); the primary gate; every source's
    stamp against the record (an unchanged source is skipped entirely); the diff per tree and
    the room it needs (the peak, not the net); the dry-run rows.  Then: the p2 backup, the
    dirty flag, the loop mount(s), the changes, the bypass through the mount, the record
    written last, the sidecars, verify."""
    ts = _treesync()
    card = a.card
    if os.path.exists(card) and not os.path.isfile(card):
        raise Refused("%s is not a regular file (a device? flash the finished image instead)" % card)
    check_output_path(card, [a.conf, a.selector_dir, a.media_dir] + ([a.primary] if a.primary else []) + list(a.extra),
                      must_exist=True)
    dry = bool(a.dry_run)
    if a.bypass_validation and getattr(a, "restore_validation", False):
        raise Refused("--bypass-validation and --restore-validation ask for opposite things")
    if not dry:
        check_card_writable(card)
        ok, why = loop_available()
        if not ok:
            raise Refused("update writes the card in place through a loop mount and cannot here: %s" % why)
        busy = card_in_use(card)
        if busy:
            raise Refused(busy)
    elif lock_held(card):
        raise Refused("card busy: an update of %s is running" % os.path.basename(card))
    need_tools("debugfs", "e2fsck")
    lock = CardLock(card) if not dry else None
    if lock:
        lock.__enter__()
    try:
        if not dry:
            sweep_stale_loops(card)          # a foreign mount of this card refuses here, by name
        return _update_locked(a, ts, card, dry)
    finally:
        if lock:
            lock.__exit__(None, None, None)


def restore_changes(old_im, tree, changes, live=None):
    """The writes that put the SOURCE's own game (and .sidx) back on a tree the card holds
    bypassed (item 98).  Two ways to know: the record's bypass digests (an update patched
    it through the mount) name the two files; or `live` - (state, title, game path) read off
    the card, for a tree a BUILD patched with a raw write and never recorded - says
    'bypassed', and then the game and every spk/index .sidx come from the source (identical
    bytes when the source is bypassed too: harmless).  Never a file the diff already
    writes, never one the source lacks."""
    ts = _treesync()
    by = (old_im.bypass or {}) if old_im is not None else {}
    have = {c.rel for c in changes if c.op == "write"}
    want = []
    if by.get("game") or by.get("sidx"):
        for path_key, digest_key in (("game_path", "game"), ("sidx_path", "sidx")):
            if by.get(digest_key):
                want.append(by.get(path_key))
    elif live and live[0] == "bypassed":
        want.append(live[2])
        want += [rel for rel in sorted(tree.files) if rel.startswith("spk/index/") and rel.endswith(".sidx")]
    out = []
    for rel in want:
        if rel and rel in tree.files and rel not in have and rel not in {c.rel for c in out}:
            out.append(ts.Change("write", rel, tree.files[rel].size))
    return out


def tree_as_on_card(im):
    """The recorded tree of one image AS THE CARD HOLDS IT: the record keeps the SOURCE's
    digests and carries the validator bypass's own (the patched game and .sidx) beside them
    (item 98), so a tree read back off the card - or out of an image recovered from it - has
    those two files at the bypass's digests, not the source's.  A tree with no bypass
    record is returned as it is."""
    ts = _treesync()
    by = im.bypass or {}
    files = dict(im.tree.files)
    changed = False
    for path_key, digest_key in (("game_path", "game"), ("sidx_path", "sidx")):
        rel, sha = by.get(path_key), by.get(digest_key)
        if rel and sha and rel in files and files[rel].sha256 != sha:
            files[rel] = files[rel]._replace(sha256=sha)
            changed = True
    # a delta'd file (item 107) is the base blob's bytes on the card until materialize.py
    # rebuilds it at boot: read back, or recovered, it hashes to the base
    for rel in (im.deltas or {}):
        sha = im.base_sha(rel)
        if rel in files and sha and files[rel].sha256 != sha:
            files[rel] = files[rel]._replace(sha256=sha)
            changed = True
    if not changed:
        return im.tree
    return ts.TreeManifest(files, im.tree.symlinks, im.tree.dirs)


def _update_locked(a, ts, card, dry):
    workdir = a.workdir or os.path.dirname(os.path.abspath(card))
    plan = plan_from_card(card)
    ref = select_ref(card)
    conf_now = card_conf(card, ref)
    if conf_now is None:
        raise Refused("%s carries no boot menu (no images.conf on p2) - not a multi-boot card" % card)
    warns = []
    old_build = parse_manifest(read_select_file(ref, BUILD_MANIFEST), BUILD_MANIFEST, warns) or {}
    old_media = None if a.media_dir else read_select_file(ref, MEDIA_MANIFEST)
    rec = read_trees(card, ref)
    dirty = list(rec.dirty) if rec else []
    unrecorded = rec is None
    # the requested list: --primary/--extra, else what build.json recorded
    if a.primary or a.extra:
        sources = [a.primary] + list(a.extra)
        if not a.primary:
            raise Refused("update needs --primary with --extra (or neither, to take both from the card's build.json)")
    else:
        sources = [im.get("source") for im in old_build.get("images") or []]
        if not sources or not all(sources):
            raise Refused("%s records no source paths; pass --primary/--extra" % os.path.basename(card))
    devs_now = plan.devices()
    store = plan.layout == "store"

    def subdir_for(i):
        if i == 0:
            return ""
        return "img%d" % i if plan.layout in ("multi", "store") else (plan.trees[i][1] or "")

    def tree_part(i):
        """The partition image i lives in - p7 for a multi card's new image, p3 for a store's."""
        if i < len(plan.trees):
            return plan.trees[i][0]
        return plan.multi_part if plan.multi_part is not None else plan.prims[2]

    if plan.layout == "parts" and len(sources) != len(plan.trees):
        raise Refused("a parts-layout card holds its extra image as a whole partition: only its CONTENTS can be "
                      "updated (%d images recorded, %d given) - to add, remove or reorder images build a fresh card"
                      % (len(plan.trees), len(sources)))
    u = {"card": card, "layout": plan.layout, "dirty": dirty, "unrecorded": unrecorded, "sources": [], "files": [],
         "grow": None, "inject": False, "size": 0, "peak": 0, "free_after": 0, "fits": True, "notes": []}
    missing = [p for p in sources if not source_exists(p)]
    if missing:
        for i, p in enumerate(sources):
            if p in missing:
                u["sources"].append((i, devs_now[i] if i < len(devs_now) else "?", "missing", os.path.basename(p)))
        _print_update_rows(u)
        raise Refused("image%s %s: the file is not on this machine (%s)" % (
            "s" if len(missing) > 1 else "", ", ".join(str(i) for i, p in enumerate(sources) if p in missing),
            ", ".join(missing)))
    # the card's own trees when it predates the record (hashed once, cached under the card's stamp)
    if rec is None:
        say("%s carries no %s: reading its %d tree(s) once" % (os.path.basename(card), TREES_MANIFEST, len(plan.trees)))
        images = []
        for i, (part, sub) in enumerate(plan.trees):
            man, how = card_tree(card, part, sub, a.cache_dir, skip=tree_skip(plan, sub))
            # a tree the bypass already patched keeps its bypass through an update: without
            # this a source's stock game would be written over it and the machine would show
            # GAME VALIDATION ERROR again
            try:
                carried = {"carried": True} if tree_state(card, part, sub)[0] == "bypassed" else None
            except Exception:                            # noqa: BLE001 - an unreadable tree carries nothing
                carried = None
            images.append(ts.ImageTrees(i, device_name(part.num, sub), sub or "", man.tree, None, man.uuid, carried))
            say("image %d %s: %d files, %s (%s%s)"
                % (i, device_name(part.num, sub), len(man.tree.files), _gb(man.tree.bytes()), how,
                   "; validator bypassed - kept" if carried else ""))
        rec = ts.CardTrees(images, primary=None, layout=plan.layout, version=VERSION)
    if dirty:
        say("WARNING: %s is dirty (%s) - an earlier update was interrupted; its partitions get e2fsck -fy first"
            % (os.path.basename(card), ", ".join("p%d" % n for n in dirty)))
        for n in dirty:
            for p, _sub in plan.trees:
                if p.num == n:
                    r = subprocess.run(["e2fsck", "-fy", fs_ref(card, p.start * SECTOR)], stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT)
                    say("e2fsck -fy p%d: rc %d" % (n, r.returncode))
                    if r.returncode not in (0, 1, 2):
                        raise Refused("e2fsck -fy could not repair p%d (rc=%d):\n%s"
                                      % (n, r.returncode, r.stdout.decode("utf-8", "replace")[-800:]))
                    break
    # the primary gate
    identity, other_release = primary_differences(card, sources[0], rec.primary, a.cache_dir)
    resumed = bool((rec.primary or {}).get("carrying"))
    carry = bool(other_release) or resumed
    if carry:
        check_same_table(card, plan, sources)
        u["system"] = True
        if other_release:
            say("%s is another release than the card's (%s): its system partitions are carried too"
                % (os.path.basename(sources[0]), "; ".join(other_release)))
    # every source: unchanged (skipped), cached, or hashed now
    new_trees = {}                      # index -> (SourceManifest-like tree, stamp, uuid)
    stamps = []
    for i, path in enumerate(sources):
        st = ts.source_stamp(path)
        stamps.append((i, st))
    actions = ts.match_trees(rec, [(i, devs_now[i] if i < len(devs_now) else device_name(tree_part(i).num, "img%d" % i),
                                    st) for i, st in stamps], subdir_for)
    by_index = {a_.index: a_ for a_ in actions if a_.action != "remove"}
    for i, path in enumerate(sources):
        act = by_index[i]
        old_im = rec.image(act.old_index) if act.old_index is not None else None
        st = stamps[i][1]
        if old_im is not None and old_im.stamp and ts.stamps_equal(old_im.stamp, st):
            new_trees[i] = (old_im.tree, st, old_im.uuid, old_im)
            u["sources"].append((i, act.device, "unchanged", os.path.basename(path)))
            continue
        man, how = source_tree(path, a.cache_dir)
        new_trees[i] = (man.tree, st, man.uuid, old_im)
        u["sources"].append((i, act.device, how, os.path.basename(path)))
    # A SOURCE AT ANOTHER PATH WITH THE SAME TREE IS THE SAME IMAGE.  match_trees knows a
    # recorded tree by its source's path and stamp; an image recovered off the card itself
    # (extract - the card came from someone else's machine), or a library reorganised, has
    # neither, and read as "new" it was removed and written again in full - 6 GB, which a
    # parts card has no room for, so a card with NOTHING changed could not be updated at
    # all.  Once hashed, the tree says what it is: matched to the recorded tree it holds
    # no difference from (the diff that would be written is empty), and kept.
    removed = [a_ for a_ in actions if a_.action == "remove"]
    rematched = {}                      # index -> the recorded tree AS THE CARD HOLDS IT
    # the primary is always image 0: a re-hashed one that is the card's own content (an
    # image recovered off the card - patched game and .sidx included) is compared with what
    # the card holds, so it writes nothing rather than the same two files again
    im0 = rec.image(0)
    if im0 is not None and by_index[0].action == "keep" and new_trees[0][3] is not None and im0.bypass \
            and new_trees[0][0] is not im0.tree:
        on_card0 = tree_as_on_card(im0)
        if not ts.diff_tree(on_card0, new_trees[0][0]):
            rematched[0] = on_card0
    if removed:
        swap = {}
        for act in [a_ for a_ in actions if a_.action == "new"]:
            tree = new_trees[act.index][0]
            for rem in removed:
                im = rec.image(rem.old_index)
                on_card = tree_as_on_card(im) if im is not None else None
                if on_card is not None and not ts.diff_tree(on_card, tree):
                    removed.remove(rem)
                    kept = ts.TreeAction(act.index, act.device, im.sub, act.new_sub,
                                         "keep" if im.sub == act.new_sub else "rename", im.index)
                    swap[id(act)] = kept
                    t_, st_, uuid_, _old = new_trees[act.index]
                    new_trees[act.index] = (t_, st_, uuid_, im)
                    rematched[act.index] = on_card
                    say("image %d: %s is not the file image %d was built from, but it holds the same tree - kept"
                        % (act.index, os.path.basename(sources[act.index]), im.index))
                    break
        if swap:
            still_removed = {rem.old_index for rem in removed}
            actions = [swap.get(id(a_), a_) for a_ in actions
                       if a_.action != "remove" or a_.old_index in still_removed]
            by_index = {a_.index: a_ for a_ in actions if a_.action != "remove"}
    # AN IMAGE SWAPPED FOR ANOTHER IN THE SAME SLOT IS THAT SLOT'S TREE, CHANGED (PAD-1386).
    # Read as new, the slot's old tree was removed and the new one written whole - every
    # file copied again, though a new build of the same game (a project's edited image, a
    # newer code version) shares nearly all of them, and a parts card's partition had no
    # room for both trees at once.  A new image no path, stamp or tree claimed takes the
    # removed tree at its own position: the diff then writes only the files that differ
    # and removes the ones the new image lacks, exactly as for a source edited in place.
    # Done AFTER the same-tree matching above, so an image that merely moved (another path,
    # another slot) is still kept or renamed rather than diffed against its neighbour.
    replaced = set()
    if any(a_.action == "remove" for a_ in actions):
        pair, taken = {}, set()
        for act in [a_ for a_ in actions if a_.action == "new" and a_.index != 0]:
            rem = next((r for r in actions if r.action == "remove" and r.old_index == act.index
                        and id(r) not in taken), None)
            im = rec.image(act.index) if rem is not None else None
            if im is None:
                continue
            taken.add(id(rem))
            kept = ts.TreeAction(act.index, act.device, im.sub, act.new_sub,
                                 "keep" if im.sub == act.new_sub else "rename", im.index)
            t_, st_, uuid_, _old = new_trees[act.index]
            new_trees[act.index] = (t_, st_, uuid_, im)
            if im.bypass:
                # the card holds the bypass's game and .sidx: a new image that is the card's
                # own content (recovered off it) writes nothing for them
                on_card = tree_as_on_card(im)
                if not ts.diff_tree(on_card, t_):
                    rematched[act.index] = on_card
            replaced.add(act.index)
            say("image %d: %s replaces %s - only the files that differ are written"
                % (act.index, os.path.basename(sources[act.index]),
                   os.path.basename((im.stamp or {}).get("path", "")) or "the image built there"))
            pair[id(act)] = kept
        if pair:
            actions = [pair.get(id(a_), a_) for a_ in actions if id(a_) not in taken]
            by_index = {a_.index: a_ for a_ in actions if a_.action != "remove"}
    for act in actions:
        if act.action == "remove":
            im = rec.image(act.old_index)
            base = os.path.basename((im.stamp or {}).get("path", "")) if im else None
            u["sources"].append((act.index, act.device, "removed", base))
    # the version gate on the new list
    if plan.layout == "parts":
        # the card's own partitions, but titles and versions are read off the new list's images
        newplan = copy.copy(plan)
        newplan.primary, newplan.extras = sources[0], list(sources[1:])
    elif store:
        newplan = make_plan(sources[0], sources[1:], "store", store_sectors=plan.prims[2].count,
                            multi_subdirs=["img%d" % i for i in range(1, len(sources))],
                            work_sectors=plan.work_part.count if plan.work_part is not None else None)
    else:
        newplan = make_plan(sources[0], sources[1:], "multi", multi_sectors=plan.multi_part.count,
                            multi_subdirs=["img%d" % i for i in range(1, len(sources))])
    versions = plan_identities(newplan, progress=None)
    # a dry run only measures, and a card that already mixes versions was accepted when it was built:
    # the question is for the update that brings the first mix in
    report_versions(versions, a.allow_version_mismatch or a.dry_run or mixes_versions(card_identities(card, plan)))
    # PAD-226: the images' own modes follow the new list - when every source is here to read
    # them; otherwise the card's sets are left exactly as they are, and that is said
    if all(source_exists(p) for p in sources):
        mode_sets = plan_mode_sets(sources)
        report_modes(mode_sets)
    else:
        mode_sets = None
        say("custom modes: not every source image is on this machine, so the card's per-image "
            "modes are left as they are")
    # the diff per tree and the room per partition
    free = games_free(card, plan)
    per_part_adds = {n: 0 for n in free}
    per_part_freed = {n: 0 for n in free}
    changes = {}
    touched = {}
    # on a store card a written file costs nothing when the store already holds its blob
    # (another tree's, or one written earlier in this very update)
    store_keys = set()
    if store:
        for im in rec.images:
            for rel, fr in im.tree.files.items():
                store_keys.add(ts.delta_name(fr) if (im.deltas and rel in im.deltas) else ts.blob_key(fr))
    # ...and a file a delta can express (item 107) costs its ranges, not its size.  The new
    # list's trees are compared in order, exactly as a build plans them, so a variant's base
    # is an earlier tree's full blob; a compare seen before is answered from the cache.
    update_deltas = {}
    if store:
        ordered = [new_trees[i][0] for i in range(len(sources))]
        found = find_source_deltas(sources, [types.SimpleNamespace(tree=t) for t in ordered], a.cache_dir)
        update_deltas = {i: d for i, d in enumerate(found) if d}
        if update_deltas:
            # the machine rebuilds a delta'd file into the card's WORK PARTITION.  A card built
            # before item 107 has none, nor does one whose deltas were skipped because their p7
            # would have cost a card size (PAD-1055); one built for a smaller file cannot hold a
            # bigger one.  A delta the card cannot rebuild would play the base's files on the
            # machine, so such files are stored WHOLE instead (they cost their full size in p3).
            room = (plan.work_part.count * SECTOR - WORK_HEADROOM) if plan.work_part is not None else 0
            dropped = 0
            for i in list(update_deltas):
                keep = {rel: v for rel, v in update_deltas[i].items()
                        if rel in ordered[i].files and ordered[i].files[rel].size <= room}
                dropped += len(update_deltas[i]) - len(keep)
                update_deltas[i] = keep
            update_deltas = {i: d for i, d in update_deltas.items() if d}
            if dropped:
                u["notes"].append("%d file(s) stored whole rather than as deltas: %s" % (
                    dropped, "this card has no work partition (p7) to rebuild them in" if plan.work_part is None
                    else "they outgrow the card's work partition p7 (%s)" % _gb(plan.work_part.count * SECTOR)))
    # --bypass-validation: a tree whose validator is still armed - or half done (item 98:
    # the tick off, the grade restore live) - is patched through the mount even when
    # nothing else changed; its game and .sidx count as writes for the room and the rows
    bypass_pending = {}
    for i, path in enumerate(sources):
        act = by_index[i]
        tree, st, uuid, old_im = new_trees[i]
        old_tree = old_im.tree if (old_im is not None and act.action in ("keep", "rename")) else None
        if i in rematched:
            # matched by what the card HOLDS (the bypass's own digests in the tree): a source
            # that is the card's own content writes nothing, one edited since writes the edit
            old_tree = rematched[i]
        ch = ts.diff_tree(old_tree, tree)
        if a.bypass_validation and i < len(plan.trees):
            try:
                live_b = tree_state(card, plan.trees[i][0], plan.trees[i][1])
            except Exception:                                # noqa: BLE001 - an unreadable tree is left alone
                live_b = None
            if live_b and live_b[0] in ("armed", "half", "auto"):
                written_now = {c.rel for c in ch if c.op == "write"}
                rels = [live_b[2]] + [r for r in sorted(tree.files)
                                      if r.startswith("spk/index/") and r.endswith(".sidx")]
                rels = [r for r in rels if r in tree.files and r not in written_now]
                if rels:
                    bypass_pending[i] = rels
        if getattr(a, "restore_validation", False):
            live = None
            if not ((old_im.bypass if old_im is not None else None) or {}).get("game") and i < len(plan.trees):
                try:
                    live = tree_state(card, plan.trees[i][0], plan.trees[i][1])
                    # a source that is bypassed ITSELF (an image this app wrote) has nothing
                    # stock to put back: the same bytes are on the card already
                    if live[0] == "bypassed" and tree_state(path, source_part(path), None)[0] == "bypassed":
                        live = None
                except Exception:                            # noqa: BLE001 - an unreadable tree restores nothing
                    live = None
            ch = ch + restore_changes(old_im, tree, ch, live)
        changes[i] = ch
        part = tree_part(i)
        need, peak = ts.room_needed(ch, old_tree, tree, margin=0)
        adds = sum(c.size for c in ch if c.op == "write")
        if store:
            adds = 0
            for c in ch:
                if c.op == "write":
                    d = update_deltas.get(i, {}).get(c.rel)
                    k = ts.delta_name(tree.files[c.rel]) if d else ts.blob_key(tree.files[c.rel])
                    if k not in store_keys:
                        store_keys.add(k)
                        adds += int(d["bytes"]) if d else c.size
            need = min(need, adds)
        per_part_adds[part.num] = per_part_adds.get(part.num, 0) + adds
        per_part_freed[part.num] = per_part_freed.get(part.num, 0) + (adds - need)
        pend = bypass_pending.get(i, ())
        adds += sum(tree.files[r].size for r in pend)
        per_part_adds[part.num] += sum(tree.files[r].size for r in pend)
        n = len([c for c in ch if c.op != "attr_dir"]) + len(pend)
        touched[i] = [c.rel for c in ch if c.op == "write"]
        action = act.action if act.action != "keep" else ("sync" if ch else ("bypass" if pend else "keep"))
        if i in replaced and action in ("keep", "sync", "rename"):
            action = "replace"
        u["files"].append((i, act.device, n, adds, action, os.path.basename(path)))
    removed_bytes = 0
    for act in actions:
        if act.action == "remove":
            im = rec.image(act.old_index)
            if im is not None:
                removed_bytes += im.tree.bytes()
                u["files"].append((act.index, act.device, len(im.tree.files), 0, "remove", None))
    p7 = plan.multi_part.num if plan.multi_part else None
    u["size"] = sum(per_part_adds.values())
    peak = 0
    fits = True
    grow = None
    for n, (fr, total) in free.items():
        adds = per_part_adds.get(n, 0)
        if n == p7:
            adds -= removed_bytes                  # whole trees go first and free their bytes
        # the margin keeps a partition from being filled to its last block; it scales with a
        # small partition (a synthetic card) and is nothing when nothing is added
        want = (adds + min(ts.ROOM_MARGIN, total // 20)) if adds > 0 else 0
        peak = max(peak, want)
        if want > fr:
            if n == p7 and plan.layout == "multi":
                cls = next((k for k, v in STERN_SIZES.items() if v >= os.path.getsize(card)), None)
                room_in_class = 0
                if cls:
                    p7_end = plan.multi_part.start + plan.multi_part.count
                    room_in_class = (STERN_SIZES[cls] // SECTOR - TAIL - p7_end) * SECTOR
                extra = want - fr
                extra = (extra + (1 << 20) - 1) // (1 << 20) * (1 << 20)
                if extra <= room_in_class:
                    grow = (n, extra)
                else:
                    fits = False
                    u["notes"].append("p%d needs %s more than its %s free and the %s image size has %s left: build "
                                      "a fresh card on a larger size"
                                      % (n, _gb(want - fr), _gb(fr), cls, _gb(room_in_class)))
            else:
                fits = False
                u["notes"].append("p%d needs %s and has %s free: build a fresh card" % (n, _gb(want), _gb(fr)))
    u["peak"] = peak
    u["grow"] = grow
    u["fits"] = fits
    u["free_after"] = sum(fr for fr, _t in free.values()) - u["size"] + removed_bytes + (grow[1] if grow else 0)
    # the menu: re-injected when the image list moved or the menu flags say something new
    list_changed = any(a_.action != "keep" for a_ in actions)
    # the TEST CARD entry's own files go to p3, not with the menu's media (as inject does)
    entry_on = test_entry_wanted(a, conf_now)
    media = plan_media(a.media_dir, len(newplan.trees), tests_apart=entry_on) if a.media_dir else None
    newconf = conf_for_plan(newplan, a, existing=conf_now, media=media, colours=plan_colours(versions))
    # ...and when an image's custom modes are not the ones on the card: a swapped image (or a
    # source whose modes changed) would otherwise boot the old image's modes (PAD-1386)
    modes_moved = mode_sets_moved(card, mode_sets) if (mode_sets is not None and not list_changed) else []
    if modes_moved:
        say("custom modes changed for image%s %s: the menu is injected again to carry them"
            % ("s" if len(modes_moved) > 1 else "", ", ".join(str(i) for i in modes_moved)))
    u["inject"] = bool(list_changed or modes_moved or a.media_dir or carry
                       or newconf.strip() != render_images_conf_text(conf_now).strip())
    if a.expect_bytes is not None and u["size"] > a.expect_bytes * (1 + UPDATE_SLACK) + UPDATE_SLACK_BYTES:
        u["notes"].append("the update would write %s, more than the %s expected: a source changed since it was measured"
                          % (_gb(u["size"]), _gb(a.expect_bytes)))
        _print_update_rows(u)
        raise Refused(u["notes"][-1])
    _print_update_rows(u)
    if not fits:
        raise Refused("; ".join(u["notes"]))
    if dry:
        return 0
    if (u["size"] == 0 and not any(changes.values()) and not bypass_pending and not list_changed
            and not u["inject"] and not dirty and not unrecorded):
        say("nothing to write: every source is as recorded and the menu is unchanged")
        return 0
    if not a.selector_dir and u["inject"]:
        raise Refused("the menu must be re-injected (the image list or the menu changed): pass --selector-dir")
    # the TEST CARD entry's files must fit p3 BEFORE a game is touched (inject writes them last)
    entry_files = (media or {}).get("test_files") if entry_on else None
    if u["inject"] and entry_files:
        check_test_entry_room(card, entry_files)
    # ---- execute
    t0 = time.monotonic()
    # EVERY PARTITION MOUNTED RW IS A SYNCED ONE from here on - a rw mount alone moves the
    # superblock, so a range md5 against the source can never hold for it again - and only a
    # partition with something to write is mounted at all
    touched_set = {tree_part(i).num for i in changes if changes[i] or i in bypass_pending}
    if list_changed and p7:
        touched_set.add(p7)
    if list_changed and store:
        touched_set.add(3)
    touched_set |= set(dirty)
    if carry:
        touched_set.add(3)
    touched_parts = sorted(touched_set)
    PROGRESS.start(u["size"] + (16 << 20), "writing what changed")
    rec.dirty = touched_parts
    if carry:
        rec.primary = dict(CARRYING)
        interim = selector_manifests(newplan, newconf, a.media_dir, sources, old_build, old_media,
                                     versions=versions, trees=rec)

        def inject(p2):
            stage = p2 + ".stage"
            os.mkdir(stage)
            inject_into_p2(p2, a.selector_dir, newconf, stage, media["files"] if media else None,
                           bool(a.media_dir), interim, mode_sets=mode_sets, programs=guard_programs(card))
        PROGRESS.step("carrying the new release's system")
        carry_system(card, sources[0], inject, workdir=workdir, resumed=resumed)
    else:
        bak = p2_backup(card)
        say("p2 backed up to %s" % bak)
        write_trees(card, rec, workdir=workdir)
    if grow:
        plan = grow_last_partition(card, plan.multi_part.count + grow[1] // SECTOR)
    bypass_digests = {}
    states = {}
    delta_records = {}                  # index -> the deltas that tree holds after this update (item 107)
    # p3 (image 0) then p7 (every extra): one mount each
    mounts = collections.OrderedDict()
    for i in changes:
        if not changes[i] and i not in bypass_pending:
            continue
        mounts.setdefault(tree_part(i).num, []).append(i)
    if list_changed and p7 and p7 not in mounts:
        mounts[p7] = []
    if list_changed and store and 3 not in mounts:
        mounts[3] = []
    for n in dirty:                     # a dirty partition is mounted for its sweep, changes or not
        mounts.setdefault(n, [])
    for n, idxs in mounts.items():
        part = next(p for p, _s in plan.trees if p.num == n) if n != p7 else plan.multi_part
        with LoopMount(card, part.start * SECTOR, part.count * SECTOR) as mp:
            ops = DirOps(mp)
            if dirty:
                say("sweeping temporary files an interrupted run left in p%d: %d" % (n, ts.sweep_tmp(ops, "")))
                ts.sweep_parked(ops)
            if n == p7 or (store and n == 3):
                for what, old, new in ts.apply_tree_actions(ops, actions):
                    say("p%d: %s %s%s" % (n, what, old or "", (" -> " + new) if new else ""))
            for i in idxs:
                act = by_index[i]
                prefix = "" if i == 0 else (act.new_sub or "")
                tree, st, uuid, old_im = new_trees[i]
                src_reader_ctx, r = open_source(sources[i])
                try:
                    if not tree.inodes:                              # a cached manifest: find the inodes
                        for rel, kind, ino, _node in r.iter_tree(2):
                            if kind == "file":
                                tree.inodes[rel] = ino
                    PROGRESS.step("writing image %d (%s)" % (i, os.path.basename(sources[i])),
                                  sum(c.size for c in changes[i] if c.op == "write"))
                    stats = ts.apply_changes(ops, prefix, changes[i], tree, ts.ReaderSource(r, tree), PROGRESS,
                                             store=store, deltas=update_deltas.get(i, {}) if store else None)
                finally:
                    src_reader_ctx.close()
                say("image %d: %d written (%s), %d removed%s%s"
                    % (i, stats["written"], _gb(stats["bytes"]), stats["removed"],
                       (", %d linked to blobs the store already held" % stats["linked"]) if store else "",
                       store_delta_words(stats) if store else ""))
                if store:
                    # the deltas this tree holds NOW: what was just stored for the files that
                    # moved, plus the old record's entries for the files that did not
                    kept = {rel: v for rel, v in ((old_im.deltas if old_im is not None else None) or {}).items()
                            if rel in tree.files and old_im.tree.files.get(rel) == tree.files.get(rel)
                            and not any(c.rel == rel for c in changes[i])}
                    kept.update(stats.get("delta_files") or {})
                    record_deltas(ops, prefix, None, {"delta_files": kept})
                    delta_records[i] = kept
                # the bypass, through the mount, for a tree whose game or .sidx moved (or that was never done)
                want_bypass = a.bypass_validation or (
                    bool(old_im is not None and old_im.bypass) and not getattr(a, "restore_validation", False))
                if want_bypass:
                    state, written, notes, gpath, spath = apply_bypass_fs(
                        ops, prefix, delta_records.get(i) if store else None)
                    states[i] = state
                    for line in notes:
                        say("image %d bypass: %s" % (i, line))
                    bypass_digests[i] = carry_bypass_record(old_im, tree, gpath, spath, written)
                    for rel in written:
                        touched.setdefault(i, []).append(rel)
                    if store:
                        adopt_written(ops, prefix, written)
                        if i in delta_records:
                            delta_records[i] = drop_bypassed_deltas(ops, prefix, delta_records[i],
                                                                    written) or {}
            if store:
                # keep every delta some tree of the NEW list names: the ones just written or
                # kept above, and the untouched trees' recorded ones
                keep = set()
                for j in range(len(sources)):
                    if j in delta_records:
                        keep |= {v["delta"] for v in delta_records[j].values()}
                    else:
                        old_j = new_trees[j][3]
                        if old_j is not None and old_j.deltas:
                            keep |= old_j.delta_names()
                n_gc, b_gc = ts.gc_blobs(ops, keep_deltas=keep)
                say("store: %d blob(s) no tree links any more removed (%s)" % (n_gc, _gb(b_gc)))
            ops.commit()
        step_done("sync p%d" % n)
    # the record, last: the new trees, the stamps, synced, dirty cleared
    images = []
    for i, path in enumerate(sources):
        act = by_index[i]
        tree, st, uuid, old_im = new_trees[i]
        part = tree_part(i)
        sub = "" if i == 0 else (act.new_sub or "")
        carried = old_im is not None and act.action in ("keep", "rename") and not changes[i]
        by = bypass_digests.get(i, old_im.bypass if carried else None)
        deltas = delta_records.get(i, old_im.deltas if (carried and old_im is not None) else None) or None
        images.append(ts.ImageTrees(i, device_name(part.num, sub or None), sub, tree, st, uuid, by, deltas))
    synced = sorted(set(rec.synced) | set(touched_parts))
    newrec = ts.CardTrees(images, primary=identity, synced=synced, dirty=[], layout=plan.layout, version=VERSION)
    PROGRESS.step("recording what is on the card")
    if u["inject"]:
        media = plan_media(a.media_dir, len(newplan.trees), tests_apart=entry_on) if a.media_dir else None
        if entry_on and media and media.get("test_files"):
            put_test_entry_files(card, media["test_files"])
        elif conf_now.get("test_entry") and not entry_on:
            put_test_entry_files(card, {})          # taken off: its files go with it
        manifests = selector_manifests(newplan, newconf, a.media_dir, sources, old_build, old_media,
                                       versions=versions, trees=newrec)
        inject_card(card, a.selector_dir, newconf, workdir=workdir, media_files=media["files"] if media else None,
                    replace_media=bool(a.media_dir), manifests=manifests, mode_sets=mode_sets)
    else:
        bj = json.dumps(build_manifest(newplan, conf_now, sources, old_build, versions=versions), indent=1) + "\n"
        write_trees(card, newrec, build_json=bj, workdir=workdir)
    for n in touched_parts:
        drop_sidecars(card, n)
    os.utime(card)
    PROGRESS.finish()
    say("updated %s: %s written into %s in %.0f s"
        % (os.path.basename(card), _gb(u["size"]), ", ".join("p%d" % n for n in touched_parts) or "nothing",
           time.monotonic() - t0))
    if a.no_verify:
        return 0
    ok = verify_card(card, verify_plan(card, sources), a.selector_dir, a.media_dir, mode="touched", touched=touched)
    return 0 if ok else 1


def verify_plan(card, sources):
    """The Plan `verify` holds `card` to: the card's own layout with the given SOURCES as the
    images (a card is no oracle for its own patched p2)."""
    own = plan_from_card(card)
    if own.layout == "multi":
        return make_plan(sources[0], sources[1:], "multi", multi_sectors=own.multi_part.count,
                         multi_subdirs=own.multi_subdirs)
    if own.layout == "store":
        return make_plan(sources[0], sources[1:], "store", store_sectors=own.prims[2].count,
                         multi_subdirs=own.store_subdirs,
                         work_sectors=own.work_part.count if own.work_part is not None else None)
    return make_plan(sources[0], sources[1:], "parts")


def render_images_conf_text(conf):
    """images.conf text from a parsed conf (what the card holds), for a like-for-like compare."""
    # a card that follows the machine's own volume reads back volume="machine" (item 90):
    # that is the machine_volume line's job in the render, not a number to range-check
    mv = conf.get("machine_volume")
    volume = conf["volume"]
    if volume == "machine":
        volume = None
        mv = mv or {"store": None, "key": MACHINE_VOLUME_KEY, "default": None}
    return render_images_conf(
        [d for (d, _t, _s) in conf["images"]], [t for (_d, t, _s) in conf["images"]],
        [s for (_d, _t, s) in conf["images"]], conf["default"], conf["timeout"], conf["font"],
        conf["media"], conf["sound_move"], conf["sound_confirm"], volume, conf["mixer_volume"],
        media_dir=conf.get("media_dir"), theme=conf.get("theme"), colors=conf.get("colors"),
        backdrop=conf.get("backdrop"),
        soundtrack=conf.get("soundtrack"),
        machine_volume=mv, debug_log=bool(conf.get("debug_log")), groups=conf.get("groups"),
        default_card=conf.get("default_card"),
        # the card's own LOOK keys, or a card that carries one reads back as a card that
        # changed and every update re-injects its menu for nothing
        heading=conf.get("heading"), text_size=conf.get("text_size"),
        counter=conf.get("counter"), countdown_word=conf.get("countdown_word"),
        footer=conf.get("footer"), scores=conf.get("scores"),
        colours=conf.get("colours"), settings=conf.get("settings"), hiscores=conf.get("hiscores"),
        tests=conf.get("tests"), testcard=bool(conf.get("testcard")),
        back_hold=conf.get("back_hold"), test_dir=conf.get("test_dir"),
        boot_menu=conf.get("boot_menu"), flip_guard=conf.get("flip_guard"),
        test_entry=conf.get("test_entry"), menu_rows=conf.get("menu_rows"),
        start_wire=conf.get("start_wire"), action=conf.get("action"))


# ============================================================================= reading a card back
def select_ref(card):
    """The debugfs reference for the card's p2 - where the selector, its images.conf and the two
    JSON sidecars live.  The same read path verify uses."""
    geom = Geometry.from_file(card)
    t, st, _cnt = geom.part(2)
    if t != 0x83:
        raise Refused("%s: p2 is type 0x%02x, not Linux (not a Spike 2 card)" % (card, t))
    return fs_ref(card, st * SECTOR)


def read_select_file(ref, name):
    """SELECT_DIR/<name> as bytes, or None when the card does not carry it."""
    path = SELECT_DIR + "/" + name
    if not debugfs_exists(ref, path):
        return None
    return debugfs_cat(ref, path)


def card_conf(card, ref=None):
    """The images.conf already on a card's p2, parsed, or None."""
    raw = read_select_file(ref or select_ref(card), "images.conf")
    return None if raw is None else parse_images_conf(raw)


def multi_subdirs_on(card, part_num=7):
    """The imgN subdirectories at the root of partition `part_num` (the multi layout's marker),
    numerically ordered, or [] when that partition is a plain games tree / not there / not ext4.
    Pure python (the ext4 reader), so a card is recognised on Windows too."""
    try:
        _vp, _sx, ext4, _adj = _stern_plugins()
        off, size = part_range(card, part_num)
        with open(card, "rb") as f:
            r = ext4.Ext4Reader(f, off, size)
            root = r.read_inode(2)
            names = {n: (c, t) for (n, c, t) in r._iter_dir(root) if n not in (".", "..")}
            if "spk" in names:
                return []
            subs = []
            for n, (c, _t) in names.items():
                m = MULTI_SUBDIR_RE.match(n)
                if m and (r.read_inode(c)["mode"] & ext4.S_IFMT) == ext4.S_IFDIR:
                    subs.append((int(m.group(1)), n))
            return [n for (_k, n) in sorted(subs)]
    except Exception:
        return []


def store_subdirs_on(card):
    """The imgN subdirectories at the root of p3 BESIDE its own spk/ - the store layout's
    marker (item 95: the primary's tree at the root, the extras as imgN/ next to it) -
    numerically ordered, or [] for a plain games partition / anything unreadable."""
    try:
        _vp, _sx, ext4, _adj = _stern_plugins()
        off, size = part_range(card, 3)
        with open(card, "rb") as f:
            r = ext4.Ext4Reader(f, off, size)
            root = r.read_inode(2)
            names = {n: (c, t) for (n, c, t) in r._iter_dir(root) if n not in (".", "..")}
            if "spk" not in names:
                return []
            subs = []
            for n, (c, _t) in names.items():
                m = MULTI_SUBDIR_RE.match(n)
                if m and (r.read_inode(c)["mode"] & ext4.S_IFMT) == ext4.S_IFDIR:
                    subs.append((int(m.group(1)), n))
            return [n for (_k, n) in sorted(subs)]
    except Exception:
        return []


def plan_from_card(card):
    """A Plan describing an existing multi card: p3 + every logical after p6 is an image
    partition; a p7 whose root holds img1/, img2/ ... (and no spk/) is the multi layout; a p3
    whose root holds img1/, img2/ ... BESIDE its spk/ is the store layout (item 95)."""
    G = Geometry.from_file(card)
    stock_logs = G.logical[:2]
    base = Geometry(G.size, G.mbr, G.prim, G.ext, stock_logs, G.ebr_raw, card)
    subs3 = store_subdirs_on(card)
    if subs3 and len(G.logical) in (2, 3):
        # a third logical after a store's p5/p6 is the deltas' work partition (item 107)
        _t3, _s3, c3 = G.part(3)
        work = G.logical[2][3] if len(G.logical) == 3 else None
        return Plan(base, [], card, [], "store", multi_subdirs=subs3, store_sectors=c3, work_sectors=work)
    if len(G.logical) == 3:
        subs = multi_subdirs_on(card, 7)
        if subs:
            _e, _t, _st, cnt = G.logical[2]
            return Plan(base, [], card, [], "multi", multi_sectors=cnt, multi_subdirs=subs, multi_src=None)
    extra_geoms = []
    for ebr, t, st, cnt in G.logical[2:]:
        extra_geoms.append(Geometry(cnt * SECTOR, bytes(SECTOR), [(3, t, st, cnt)], None, [], path=card))
    return Plan(base, extra_geoms, card, [card] * len(extra_geoms))


# ============================================================================= the multi layout
def dump_games_tree(ref, root, dest, owners, prefix="", skip=("lost+found",), what=None):
    """ONE games tree out of the read-only filesystem at `ref` into the directory `dest`:
    every root entry of `root` ('/' for a whole games partition, '/imgN' for a tree inside
    one) rdump'd (symlinks survive - measured), the three links the machine boots through
    re-made as links when they did not, `owners` filled with {prefix + relative path: (uid,
    gid)} for the ownership pass that follows the mke2fs (rdump as a user cannot chown).
    `skip` names root entries left behind (lost+found; at a store card's root the store and
    the extras' trees).  -> (title directories, bytes of regular files copied).

    Shared by the multi layout's p7 build and `extract`, which puts a tree back into a
    partition of its own: the recipe is the one the multi layout has booted on hardware."""
    top = root.strip("/")
    rel0 = len(top) + 1 if top else 0
    ents = [e for e in debugfs_ls(ref, root) if e[4] not in (".", "..") and e[4] not in skip]
    what = what or root
    say("%s <- %s: %d root entries (%s)" % (os.path.basename(dest), what, len(ents),
                                             ", ".join(e[4] for e in ents)))
    # THE WALK COMES BEFORE THE EXTRACTION, not after it.  It is the same walk the
    # ownership pass has always needed; taken first it also says how big each root entry
    # is, which is what gives the meter a budget per rdump - and one root entry of a games
    # tree is most of the card, so "how far into THIS entry" is the whole question.
    walk = []
    for rel, ino, mode, uid, gid, size in debugfs_walk(ref, root):
        rel = rel[rel0:]
        if rel.split("/")[0] in skip:
            continue
        walk.append((rel, ino, mode, uid, gid, size))
    for rel, ino, mode, uid, gid, size in walk:
        owners[prefix + rel] = (uid, gid)
    weigh = {}
    nbytes = 0
    for rel, ino, mode, uid, gid, size in walk:
        if not statmod.S_ISDIR(mode) and not statmod.S_ISLNK(mode):
            head = rel.split("/")[0]
            weigh[head] = weigh.get(head, 0) + (size or 0)
            nbytes += size or 0
    for ino, mode, uid, gid, name, size in ents:
        if PROGRESS.on:
            PROGRESS.step("reading %s out of %s" % (name, what), weigh.get(name, 0))
        debugfs_rdump(ref, root.rstrip("/") + "/" + name, dest, PROGRESS if PROGRESS.on else None)
    # the three links the machine boots through must have survived as links
    for name in ("game", "conagent", "data"):
        src_st = debugfs_stat(ref, root.rstrip("/") + "/" + name) if any(e[4] == name for e in ents) else None
        if src_st and src_st.get("link") is not None:
            p = os.path.join(dest, name)
            if not os.path.islink(p):
                if os.path.lexists(p):
                    shutil.rmtree(p) if os.path.isdir(p) else os.unlink(p)
                os.symlink(src_st["link"], p)
                say("  %s/%s recreated as a symlink -> %s" % (os.path.basename(dest), name, src_st["link"]))
    title = [e[4] for e in ents if statmod.S_ISDIR(e[1]) and e[4] != "spk" and os.path.isfile(os.path.join(dest, e[4], "game"))]
    if not title:
        raise Refused("%s: no title directory with a game file came out of %s" % (os.path.basename(dest), what))
    return title, nbytes


def mke2fs_games_tree(tree, img, sectors, owners, what, label=None, budget=0):
    """`tree` written into the fresh ext4 image `img` (`sectors` long) with the stock p3's
    feature set, ownership put back from `owners` ({relative path: (uid, gid)} - mke2fs -d
    records the running uid), e2fsck -fn before and after.  The scratch tree is removed."""
    fresh_sparse_file(img, sectors * SECTOR)        # a workdir beside a Windows-drive output too
    say("mke2fs -d %s -> %s (%d MiB%s)" % (tree, img, sectors * SECTOR >> 20,
                                           (", label %s" % label) if label else ""))
    if PROGRESS.on:
        PROGRESS.step(what, budget or 0)
    argv = ["mke2fs", "-q", "-F", "-t", "ext4", "-m", "0"]
    if label:
        argv += ["-L", label]
    argv += ["-O", MULTI_FEATURES, "-E", "lazy_itable_init=0,lazy_journal_init=0", "-d", tree, img,
             str(sectors * SECTOR // 1024) + "k"]
    _rc, _so, _se = run_metered(argv, PROGRESS if PROGRESS.on else None)
    r = argparse.Namespace(returncode=_rc, stdout=_so + _se)
    if r.returncode != 0:
        raise Refused("mke2fs failed (rc=%d):\n%s" % (r.returncode, r.stdout.decode("utf-8", "replace")))
    shutil.rmtree(tree, ignore_errors=True)
    rc, txt = e2fsck(img)
    if rc != 0:
        raise Refused("%s is not clean after mke2fs (rc=%d):\n%s" % (os.path.basename(img), rc, txt))
    # ownership: every inode of the new filesystem back to what its source said (by inode
    # number, so symlinks are set and not followed); the root directory is root's
    cmds = ["set_inode_field <2> uid 0", "set_inode_field <2> gid 0"]
    for rel, ino, mode, uid, gid, size in debugfs_walk(img, "/"):
        if rel == "lost+found":
            continue
        want = owners.get(rel, (0, 0))
        if (uid, gid) != want:
            cmds.append("set_inode_field <%d> uid %d" % (ino, want[0]))
            cmds.append("set_inode_field <%d> gid %d" % (ino, want[1]))
    if cmds:
        debugfs_write_script(img, cmds)
        rc, txt = e2fsck(img)
        if rc != 0:
            raise Refused("%s is not clean after the ownership fix (rc=%d):\n%s" % (os.path.basename(img), rc, txt))
    return len(cmds) // 2


#: Where a games tree goes when the scratch folder cannot hold one (PAD-254): the Linux side's
#: own disk, which always takes a symlink.  /var/tmp, not /tmp - a tree is gigabytes and /tmp
#: can be a tmpfs.
LINUX_SCRATCH = "/var/tmp"


def holds_symlinks(d):
    """True when the directory `d` can hold a symlink.  A games tree is full of them (the .sidx
    link in spk/index, the game/conagent/data links the machine boots through) and an exFAT or
    FAT drive mounted into Linux refuses every one: rdump stops at the first with 'Operation
    not permitted while creating symlink'."""
    probe = os.path.join(d, ".mkmulticard-link-probe-%d" % os.getpid())
    try:
        os.symlink("target", probe)
    except OSError:
        return False
    try:
        return os.path.islink(probe)
    finally:
        try:
            os.unlink(probe)
        except OSError:
            pass


def holds_modes(d):
    """True when a file made in `d` keeps the mode it is given.  mke2fs -d takes every file's
    mode from the staged tree, and a Windows drive mounted into WSL without the metadata
    option reads every file back 0777 whatever chmod said (PAD-1336: a 3-image Godzilla card
    built into a folder on C: carried its img1/img2 trees all 0777, and verify's mode/owner
    check failed every one)."""
    probe = os.path.join(d, ".mkmulticard-mode-probe-%d" % os.getpid())
    try:
        with open(probe, "wb"):
            pass
        os.chmod(probe, 0o640)
        return statmod.S_IMODE(os.stat(probe).st_mode) == 0o640
    except OSError:
        return False
    finally:
        try:
            os.unlink(probe)
        except OSError:
            pass


def holds_case(d):
    """True when `d` tells 'A' from 'a': a games tree is a Linux tree, and on a Windows folder
    two names that differ only in case are one file, so the second overwrites the first."""
    probe = os.path.join(d, ".mkmulticard-case-probe-%d" % os.getpid())
    try:
        with open(probe + "A", "wb"):
            pass
        return not os.path.exists(probe + "a")
    except OSError:
        return False
    finally:
        try:
            os.unlink(probe + "A")
        except OSError:
            pass


def tree_unfit(d):
    """Why `d` cannot hold a staged games tree as the card must carry it, or '' when it can."""
    if not holds_symlinks(d):
        return "cannot hold symlinks (an exFAT or FAT drive?)"
    if not holds_modes(d):
        return "does not keep Linux file permissions (a Windows drive?)"
    if not holds_case(d):
        return "does not tell upper from lower case in file names (a Windows drive?)"
    return ""


def tree_scratch(workdir, prefix):
    """A fresh directory for a games tree: in `workdir` when that holds a Linux tree faithfully
    (symlinks, modes, case), else on the Linux side (said out loud, since that is where the
    gigabytes go for a while)."""
    base = workdir or tempfile.gettempdir()
    why = tree_unfit(base)
    if why:
        say("%s %s; the games tree is staged under %s instead" % (base, why, LINUX_SCRATCH))
        base = LINUX_SCRATCH
    d = tempfile.mkdtemp(prefix=prefix, dir=base)
    # mkdtemp makes it 0700 and mke2fs -d gives the new filesystem's root the tree's mode;
    # the games partition's root is 0755, as the plain mkdir this replaced made it
    os.chmod(d, 0o755)
    return d


def build_multi_partition(plan, workdir=None):
    """Build the multi layout's p7 image: every extra's games partition rdump'd into
    <tmp>/tree/imgK (symlinks survive - measured), mke2fs -d of that tree with the stock p3's
    feature set, ownership put back from the sources (rdump as a user cannot chown, and
    mke2fs -d records the running uid), e2fsck -fn.  -> (p7 image path, tmp dir to remove)."""
    need_tools("debugfs", "e2fsck", "mke2fs")
    mp = plan.multi_part
    tmp = tempfile.mkdtemp(prefix="mkmulticard.multi.", dir=workdir)
    # the TREE may not live beside the image: it is full of symlinks, and a scratch folder on an
    # exFAT drive refuses them (PAD-254); the p7 image is one plain file and stays in `tmp`
    tree = tree_scratch(workdir, "mkmulticard.tree.")
    owners = {}
    t0 = time.monotonic()
    try:
        for sub, x, g in zip(plan.multi_subdirs, plan.extras, plan.extra_geoms):
            _t, st, _cnt = g.part(3)
            ref = fs_ref(x, st * SECTOR)
            dest = os.path.join(tree, sub)
            os.mkdir(dest)
            title, _n = dump_games_tree(ref, "/", dest, owners, prefix=sub + "/", what=default_title(x))
            say("  %s: title %s, %d entries copied in %.0f s" % (sub, "/".join(title), len(owners), time.monotonic() - t0))
        img = os.path.join(tmp, "p7.img")
        fixes = mke2fs_games_tree(tree, img, mp.count, owners, "writing the games into p%d" % mp.num,
                                  label=MULTI_LABEL, budget=plan.multi_used or 0)
    except BaseException:
        shutil.rmtree(tree, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    say("p7 image built: %d ownership fixes, e2fsck clean, %.0f s" % (fixes, time.monotonic() - t0))
    return img, tmp


# ============================================================================= recovering an image (extract)
# A multi-boot card downloaded from someone else names, in its build.json, the .raw files it
# was built from - on THEIR machine.  Every rebuild, update and 'add an image' needs those
# sources, so such a card could be admired and have its titles changed, and nothing else
# (David, 2026-09-09: "the references to the files live on their machine, so I cannot do it").
# The card itself holds every byte of every image; `extract` writes one image back out as a
# card of its own - the games tree as p3 (verbatim when it is a whole partition, else written
# into a fresh games filesystem), the card's own p1/p2/p5/p6 around it, the menu taken back
# out of p2 - which is exactly the stock-shaped source every other subcommand takes.

def recovered_plan(card, part, sub, p3_src=None, p3_count=None):
    """A stock-shaped Plan for ONE image of a multi card: the card's own p1, p2, p5 and p6
    (the primary's), and as p3 the games tree asked for - the range of the partition that
    holds it when the tree is a whole partition (p3 itself, or a parts-layout p7/p8), else
    the ext4 image `p3_src` (`p3_count` sectors) the tree was written into.  p5/p6 keep
    their LBAs when p3 keeps its size - the common case, byte for byte the layout the card
    was built from - and are re-laid after a p3 of another size, as the store layout does."""
    G = Geometry.from_file(card)
    base = Geometry(G.size, G.mbr, G.prim, G.ext, G.logical[:2], G.ebr_raw, card)
    plan = Plan(base, [], card, [], "parts")
    t3, s3, c3 = G.part(3)
    if p3_src is not None:
        src, src_start, cnt = p3_src, 0, int(p3_count)
    elif not sub and part.num != 3:
        src, src_start, cnt = card, part.start, part.count
    else:
        src, src_start, cnt = card, s3, c3
    plan.prims[2] = Part(3, t3 or 0x83, s3, cnt, src, src_start, None)
    plan.images = [plan.prims[2]]
    plan.trees = [(plan.prims[2], None)]
    if cnt != c3:
        ext_base = align_up(s3 + cnt)
        logs, prev_end = [], ext_base - 1
        for old in plan.logs:
            ebr = prev_end + 1
            st = align_up(ebr + 1)
            logs.append(Part(old.num, old.ptype, st, old.count, old.src, old.src_start, ebr))
            prev_end = st + old.count - 1
        plan.logs = logs
        plan.ext_base = ext_base
        plan.ext_count = prev_end + 1 - ext_base
        plan.total = prev_end + 1 + TAIL
    return plan


def clean_p2(p2_image):
    """The inverse of :func:`inject_into_p2` on an extracted rootfs image: the hook taken
    back out of the game script (its mode, owner and times kept) and SELECT_DIR removed with
    everything in it, so the image is the stock rootfs again - what the emulator, the version
    gate and a later build all expect of a source.  e2fsck -fn before and after, the script
    read back.  -> (hook removed, files removed)."""
    need_tools("debugfs", "e2fsck")
    rc, txt = e2fsck(p2_image)
    if rc != 0:
        raise Refused("p2 is not clean before the menu is taken out (e2fsck rc=%d):\n%s" % (rc, txt))
    game = p2_file(p2_image, GAME_SCRIPT)             # past a link (PAD-742)
    orig = debugfs_cat(p2_image, game)
    if not orig:
        raise Refused("%s is empty or missing in p2" % game)
    st = debugfs_stat(p2_image, game)
    text = orig.decode("utf-8", "replace")
    stripped = strip_hook(text)
    cmds, nfiles = [], 0
    if debugfs_exists(p2_image, SELECT_DIR):
        walk = debugfs_walk(p2_image, SELECT_DIR)
        for rel, _ino, mode, _u, _g, _s in walk:
            if not statmod.S_ISDIR(mode):
                cmds.append("rm " + dq("/" + rel))
                nfiles += 1
        # deepest directories first: debugfs's rmdir takes an empty one only
        for rel, _ino, mode, _u, _g, _s in sorted(walk, key=lambda e: -e[0].count("/")):
            if statmod.S_ISDIR(mode):
                cmds.append("rmdir " + dq("/" + rel))
        cmds.append("rmdir " + dq(SELECT_DIR))
    staged = None
    if stripped != text:
        staged = tempfile.NamedTemporaryFile("wb", suffix=".game", delete=False)
        staged.write(stripped.encode("utf-8"))
        staged.close()
        mode = (st.get("mode") or 0o755) & 0o7777
        cmds.append("rm " + dq(game))
        cmds.append("write %s %s" % (dq(staged.name), dq(game)))
        cmds.append("set_inode_field %s mode 0%o" % (dq(game), statmod.S_IFREG | mode))
        cmds.append("set_inode_field %s uid %d" % (dq(game), st.get("uid", 0)))
        cmds.append("set_inode_field %s gid %d" % (dq(game), st.get("gid", 0)))
        for k in ("atime", "ctime", "mtime"):
            if k in st:
                cmds.append("set_inode_field %s %s @%d" % (dq(game), k, st[k]))
    try:
        if cmds:
            debugfs_write_script(p2_image, cmds)
    finally:
        if staged is not None:
            os.unlink(staged.name)
    rc, txt = e2fsck(p2_image)
    if rc != 0:
        raise Refused("p2 is not clean after the menu was taken out (e2fsck rc=%d):\n%s" % (rc, txt))
    back = debugfs_cat(p2_image, game).decode("utf-8", "replace")
    if back != stripped or has_hook(back):
        raise Refused("%s read back with the hook still in it" % game)
    if debugfs_exists(p2_image, SELECT_DIR):
        raise Refused("%s is still in p2 after its removal" % SELECT_DIR)
    return stripped != text, nfiles


def clean_card_p2(card, workdir=None):
    """`clean_p2` on the p2 of a whole card image, in place: extracted, cleaned, written back,
    md5-checked (the shape of :func:`inject_card`).  -> (hook removed, files removed)."""
    geom = Geometry.from_file(card)
    t, st, cnt = geom.part(2)
    if t != 0x83:
        raise Refused("%s: p2 is type 0x%02x, not Linux" % (card, t))
    tmp = tempfile.mkdtemp(prefix="mkmulticard.clean.", dir=workdir)
    try:
        p2 = os.path.join(tmp, "p2.img")
        with open(p2, "wb") as f:
            f.truncate(cnt * SECTOR)
        copy_range(card, st * SECTOR, p2, 0, cnt * SECTOR, "p2 extract", sparse=False, progress=None)
        done = clean_p2(p2)
        copy_range(p2, 0, card, st * SECTOR, cnt * SECTOR, "p2 write-back", sparse=False, progress=None)
        a, b = md5_file(p2), md5_range(card, st * SECTOR, cnt * SECTOR)
        if a != b:
            raise Refused("p2 write-back mismatch (%s vs %s)" % (a, b))
        return done
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def recovered_names(card, n, build=None):
    """The file name each of a card's `n` images is written out under: the basename of the
    .raw it was built from when build.json records one (the name the person who built the card
    knew it by), else `<card stem>.imageN.raw`; a name two images would share gets its index."""
    stem = re.sub(r"\.(raw|img)$", "", os.path.basename(card), flags=re.I)
    recs = (build or {}).get("images") or []
    names = []
    for i in range(n):
        src = recs[i].get("source") if i < len(recs) and isinstance(recs[i], dict) else None
        base = os.path.basename((src or "").replace("\\", "/").rstrip("/"))
        if not base or not re.search(r"\.(raw|img)$", base, re.I):
            base = "%s.image%d.raw" % (stem, i)
        names.append(base)
    seen = {}
    for name in names:
        seen[name.lower()] = seen.get(name.lower(), 0) + 1
    out = []
    for i, name in enumerate(names):
        if seen[name.lower()] > 1:
            name = re.sub(r"(\.(raw|img))$", r".image%d\1" % i, name, flags=re.I)
        out.append(name)
    return out


def rebuild_deltas(card, part, deltas, tree, owners):
    """The variants of a delta'd image's files rebuilt in the rdump'd `tree` (PAD-240): each
    file there holds its base blob's bytes, and its delta blob in the card's store puts the
    variant's ranges over them - what materialize.py does at boot.  Mode and owner become
    the ones the delta's name carries (the tree's link is the base's inode), and every file
    must hash to that name, or the extract is refused."""
    ts = _treesync()
    mz = ts._materialize()
    _v, _s, ext4, _a = _stern_plugins()
    with open(card, "rb") as f:
        r = ext4.Ext4Reader(f, part.start * SECTOR, part.count * SECTOR)
        ents = _dir_entries(r, 2)
        if ts.BLOBS_DIR not in ents:
            raise Refused("the record names %d delta(s) but p%d has no %s" % (len(deltas), part.num, ts.BLOBS_DIR))
        blobs = _dir_entries(r, ents[ts.BLOBS_DIR][0])
        for rel, info in sorted(deltas.items()):
            name = info["delta"]
            want = ts.parse_delta_name(name)
            if name not in blobs or want is None:
                raise Refused("%s: its delta %s is not in the store" % (rel, name[:20]))
            dfile = _InodeFile(r, r.read_inode(blobs[name][0]))
            head = mz.read_header(dfile)
            path = os.path.join(tree, *rel.split("/"))
            if not os.path.isfile(path) or os.path.getsize(path) != head["size"]:
                raise Refused("%s: the tree's file is not the delta's base (%s bytes, the delta wants %d)"
                              % (rel, os.path.getsize(path) if os.path.isfile(path) else "no", head["size"]))
            sha, mode, uid, gid = want
            os.chmod(path, 0o600)
            with open(path, "r+b") as w:
                mz.apply_delta(w, dfile, head)
            os.chmod(path, mode)
            owners[rel] = (uid, gid)
            got = mz.hash_file(path)
            if got != sha:
                raise Refused("%s: rebuilt from its delta it hashes to %s, not %s" % (rel, got[:12], sha[:12]))
            say("image: %s rebuilt from its delta (%s of ranges over the base) - sha256 %s"
                % (rel, _gb(mz.delta_payload_bytes(head)), sha[:12]))


def extract_image(card, index, out, workdir=None, force=False, clean=True, plan=None):
    """Image `index` of a multi card written out as a stock-shaped card of its own (sparse):
    the card's p1, p2, p5 and p6 around the games tree as p3 - copied verbatim when the tree is
    a whole partition (image 0's p3, a parts layout's p7), else rdump'd out of the partition
    it lives in (a multi layout's p7/imgN, a store's p3/imgN or the store's own root minus the
    store) and written into a fresh games filesystem the size of the card's p3 or of its
    content, whichever is bigger.  Then, with `clean`, the boot menu taken out of p2 (the hook
    and SELECT_DIR), so what comes out is the stock rootfs.  Proved before it returns: the
    table stock-shaped and byte-regenerated, p3 md5-equal to its range or e2fsck clean, the
    tree readable with its title and version.  -> read_tree's record of the new image."""
    plan = plan or plan_from_card(card)
    if not 0 <= index < len(plan.trees):
        raise Refused("%s holds %d image(s); there is no image %d" % (os.path.basename(card), len(plan.trees), index))
    part, sub = plan.trees[index]
    check_output_path(out, [card], force=force)
    # A DELTA'D IMAGE (item 107): the tree's own file IS the base blob on the card, and the
    # machine rebuilds the variant at boot.  An extract rebuilds it too (PAD-240), from the
    # delta blob the record names, so what comes out plays its own songs.
    try:
        rec_x = read_trees(card)
    except Refused:
        rec_x = None
    im_x = rec_x.image(index) if rec_x is not None else None
    deltas_x = dict(im_x.deltas) if im_x is not None and im_x.deltas else {}
    workdir = workdir or os.path.dirname(os.path.abspath(out))
    os.makedirs(workdir, exist_ok=True)
    G = Geometry.from_file(card)
    _t3, s3, c3 = G.part(3)
    dev = device_name(part.num, sub)
    subtree = bool(sub) or plan.layout == "store"
    tmp = tree = None
    t0 = time.monotonic()
    try:
        if subtree:
            need_tools("debugfs", "e2fsck", "mke2fs")
            tmp = tempfile.mkdtemp(prefix="mkmulticard.extract.", dir=workdir)
            tree = tree_scratch(workdir, "mkmulticard.tree.")     # symlinks: not on exFAT (PAD-254)
            ref = fs_ref(card, part.start * SECTOR)
            root = "/" + sub if sub else "/"
            skip = tree_skip(plan, sub)
            # the meter's budget: the tree out (rdump) and back in (mke2fs), then the image
            # copy - p3 counted at the card's own size, which is what it is unless the tree
            # outgrows it, and finish() squares the last few percent either way
            used = ext_used_bytes(card, part.start * SECTOR)[0]
            copy = PRE_P1 * SECTOR + sum(G.part(n)[2] * SECTOR for n in (1, 2, 3, 5, 6))
            PROGRESS.start(2 * used + copy, "preparing")
            owners = {}
            say("image %d (%s): reading its tree out of p%d%s" % (index, dev, part.num, ("/" + sub) if sub else ""))
            title, nbytes = dump_games_tree(ref, root, tree, owners, skip=skip, what="image %d" % index)
            if deltas_x:
                rebuild_deltas(card, part, deltas_x, tree, owners)
            need = multi_size_sectors(nbytes)
            cnt = need if plan.layout == "store" else max(c3, need)
            p3img = os.path.join(tmp, "p3.img")
            fixes = mke2fs_games_tree(tree, p3img, cnt, owners, "writing image %d's games into p3" % index,
                                      budget=nbytes)
            say("image %d: title %s, %s in %d files' worth of tree, p3 %s, %d ownership fixes"
                % (index, "/".join(title), _gb(nbytes), len(owners), _gb(cnt * SECTOR), fixes))
            rplan = recovered_plan(card, part, sub, p3img, cnt)
        else:
            rplan = recovered_plan(card, part, sub)
            PROGRESS.start(PRE_P1 * SECTOR + sum(p.count * SECTOR for p in rplan.prims + rplan.logs), "preparing")
        say("image %d (%s) -> %s: %s apparent" % (index, dev, out, _gb(rplan.total_bytes)))
        build_image(rplan, out)
        drop_stale_sidecars(out, keep=())
        if clean:
            PROGRESS.step("taking the boot menu out of the rootfs")
            hook, nfiles = clean_card_p2(out, workdir)
            say("p2: the hook %s, %d menu file(s) removed" % ("removed" if hook else "was not there", nfiles))
        PROGRESS.finish()
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        if tree:
            shutil.rmtree(tree, ignore_errors=True)
    # the proof: the shape of a source (p1..p4 with p4 the container, p5 and p6 and nothing
    # after them, p1/p2 the card's own), the table as planned, the tree as it was
    Gout = Geometry.from_file(out)
    issues = []
    if [n for (n, _t, _s, _c) in Gout.prim] != [1, 2, 3, 4] or Gout.ext is None:
        issues.append("primaries are %r" % ([n for (n, _t, _s, _c) in Gout.prim],))
    if len(Gout.logical) != 2:
        issues.append("%d logical partition(s), a source has p5 and p6" % len(Gout.logical))
    for n in (1, 2):
        if Gout.part(n) != G.part(n):
            issues.append("p%d is %r, the card's is %r" % (n, Gout.part(n), G.part(n)))
    if issues:
        raise Refused("%s is not the shape of a source image: %s" % (out, "; ".join(issues)))
    if Gout.sectors != rplan.total or Gout.part(3) != (rplan.prims[2].ptype, rplan.prims[2].start, rplan.prims[2].count):
        raise Refused("%s: the table read back differs from the plan" % out)
    p3 = rplan.prims[2]
    if not subtree:
        ranges = used_ranges(card, p3.src_start, p3.count * SECTOR)
        if ranges is None:
            a = md5_range(card, p3.src_start * SECTOR, p3.count * SECTOR)
            b = md5_range(out, p3.start * SECTOR, p3.count * SECTOR)
            if a != b:
                raise Refused("%s: p3 (%s) differs from %s's %s (%s)" % (out, b, os.path.basename(card), dev, a))
        else:
            # build_image copied the used blocks alone (PAD-2329): what a card that has been
            # updated still holds in its free space is not in the image, and is not compared
            pieces = _used_copy().schedule(ranges, [])
            with open(card, "rb") as f:
                sums, _h = _used_copy().run_pass(_reads(f, p3.src_start * SECTOR), pieces)
            bad, _h = read_back(out, p3, pieces, sums)
            if bad:
                raise Refused("%s: p3 differs from %s's %s (%d of %d pieces, the first at byte %d)"
                              % (out, os.path.basename(card), dev, len(bad), len(pieces), bad[0]))
    if shutil.which("e2fsck"):
        rc, txt = e2fsck(fs_ref(out, p3.start * SECTOR))
        if rc != 0:
            raise Refused("%s: p3 is not clean (e2fsck rc=%d):\n%s" % (out, rc, txt))
    rec = read_tree(out, source_part(out), None)
    say("image %d recovered: %s - title %s, game code %s, %s apparent%s, %.0f s"
        % (index, out, rec.get("title"), rec.get("version") or "unknown", _gb(rplan.total_bytes),
           allocation_note(out), time.monotonic() - t0))
    return rec


def extract_card(card, indexes=None, out=None, out_dir=None, media_out=None, workdir=None, force=False):
    """`extract`: the images `indexes` (every one when None) of `card` written out - to `out`
    for a single image, else into `out_dir` under :func:`recovered_names` - and, with
    `media_out`, the card's menu media (pictures, clips, sounds and media.json) copied there
    flat, the way a load extracts it.  Every line a reader needs is printed as
    `[extract] image N: <path>` / `[extract] media: <dir>`.  -> [(index, path, record)]."""
    if not os.path.isfile(card):
        raise Refused("%s does not exist" % card)
    plan = plan_from_card(card)
    n = len(plan.trees)
    want = list(indexes) if indexes else list(range(n))
    for i in want:
        if not 0 <= i < n:
            raise Refused("%s holds %d image(s); there is no image %d" % (os.path.basename(card), n, i))
    if out and len(want) != 1:
        raise Refused("--out names ONE file; with several images give --out-dir")
    if not out and not out_dir:
        raise Refused("extract needs --out (one image) or --out-dir")
    # every refusal that needs no tool comes before the first debugfs call
    if out:
        check_output_path(out, [card], force=force)
    if out_dir:
        check_library_path(out_dir)
    need_tools("debugfs", "e2fsck")
    ref = select_ref(card)
    warns = []
    build = parse_manifest(read_select_file(ref, BUILD_MANIFEST), BUILD_MANIFEST, warns) if debugfs_exists(ref, SELECT_DIR) else None
    for w in warns:
        say("WARNING: " + w)
    names = recovered_names(card, n, build)
    targets = []
    for i in want:
        path = out if out else os.path.join(out_dir, names[i])
        check_output_path(path, [card], force=force)
        targets.append((i, path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    done = []
    for i, path in targets:
        rec = extract_image(card, i, path, workdir=workdir, force=force, plan=plan)
        print("[extract] image %d: %s" % (i, path), flush=True)
        done.append((i, path, rec))
    if media_out:
        names_on_card = []
        if debugfs_exists(ref, MEDIA_DIR):
            names_on_card = [e[4] for e in debugfs_ls(ref, MEDIA_DIR) if e[4] not in (".", "..")]
        media_json = read_select_file(ref, MEDIA_MANIFEST)
        written, skipped = extract_card_media(ref, media_out, sorted(names_on_card), media_json)
        say("media: %d file(s) into %s%s" % (len(written), media_out,
                                            (" (%d skipped: %s)" % (len(skipped), ", ".join(skipped))) if skipped else ""))
        print("[extract] media: %s" % os.path.abspath(media_out), flush=True)
    print("[extract] done: %d image(s)" % len(done), flush=True)
    return done


# ============================================================================= the validator bypass
def _stern_plugins():
    """(valpatch, sidx, ext4, adjustments) - the app's own Stern modules, imported when first
    needed.  `adjustments` is here for its PT_LOAD parser alone: the game ELF's identity record
    is located exactly the way that module locates the adjustment table, so the two share one
    program-header reader rather than growing a second copy."""
    try:
        from pinball_decryptor.plugins.stern import valpatch, sidx, ext4, adjustments
    except ImportError:
        if REPO_ROOT not in sys.path:
            sys.path.insert(0, REPO_ROOT)
        try:
            from pinball_decryptor.plugins.stern import valpatch, sidx, ext4, adjustments
        except ImportError as e:
            raise Refused("the validator bypass needs the app's pinball_decryptor package "
                          "(looked beside %s): %s" % (REPO_ROOT, e))
    return valpatch, sidx, ext4, adjustments


def auto_update_overlay(elf):
    """Simon (2026-12-17), a machine that restarted every 11 minutes after Stern's 1.17 downloaded: the game
    program asks Stern's updater to install a downloaded update by itself when the operator's setting is
    "Install updates automatically", the update guard refuses it at the restart, and the game asks again.  The
    same change a Write makes (plugins/stern/auto_update.py): that one comparison never matches, so the game
    never asks by itself; the service menu's INSTALL still does.  -> {ELF offset: bytes}, empty when the program
    has no such check or it is already off.  Every game on a multi-boot card gets it with the bypass, Stern's own
    images too: an update installed there lands on the card."""
    _stern_plugins()
    try:
        from pinball_decryptor.plugins.stern import auto_update
        over, site = auto_update.overlay(bytes(elf))
    except Exception:                                    # noqa: BLE001 - a program this does not know is left alone
        return {}
    return over if site and site.get("state") == "open" else {}


def bypass_state(elf, auto=True):
    """'bypassed' (the entry already holds bx lr), 'armed' (a live validator was located),
    'absent' (this build carries none) or 'unlocated' (it carries one we cannot pin).  'auto':
    bypassed, but the game still asks Stern's updater to install a downloaded update on its own
    (*auto* False leaves that out: the validator alone)."""
    valpatch, _s, _e, _adj = _stern_plugins()
    elf = bytes(elf)
    eoff = valpatch.find_validation_exec(elf)
    if eoff is not None:
        if elf[eoff:eoff + 4] != valpatch._BX_LR:
            return "armed"
        # item 98: a bypassed tick whose GRADE RESTORE is still live keeps a fossil
        # grade for ever ('half' - re-apply the bypass to finish the job)
        roff = valpatch.find_grade_restore(elf)
        if roff is not None and elf[roff:roff + 4] != valpatch._MOV_R0_0:
            return "half"
        if auto and auto_update_overlay(elf):
            return "auto"
        return "bypassed"
    return "unlocated" if valpatch.carries_validator(elf) else "absent"


def bypass_words(state):
    return {"bypassed": "validator: bypassed", "armed": "validator: ARMED", "absent": "validator: none on this build",
            "half": "validator: HALF bypassed (the tick is off but a stale grade still restores - re-apply)",
            "auto": "validator: bypassed, but Stern's automatic update install is still on (re-apply)",
            "unlocated": "validator: UNLOCATED (this build carries one the locator cannot pin)"}.get(state, "validator: ?")


def _dir_entries(reader, ino):
    return {n: (c, t) for (n, c, t) in reader._iter_dir(reader.read_inode(ino)) if n not in (".", "..")}


def tree_root_inode(reader, subdir):
    """The inode of a games tree's root: 2, or the subdir's inode under it (multi layout)."""
    _v, _s, ext4, _adj = _stern_plugins()
    if not subdir:
        return 2
    ents = _dir_entries(reader, 2)
    if subdir not in ents:
        raise Refused("no %s directory at the root of this partition" % subdir)
    ino = ents[subdir][0]
    if (reader.read_inode(ino)["mode"] & ext4.S_IFMT) != ext4.S_IFDIR:
        raise Refused("%s is not a directory" % subdir)
    return ino


def tree_game(reader, root_ino):
    """(title, game path relative to the tree root, inode number, inode) of the tree's game ELF:
    the title directory's game_real when it is an ARM ELF, else its game.  Refused when the tree
    has no title directory holding a game."""
    _v, _s, ext4, _adj = _stern_plugins()
    for name, (c, t) in sorted(_dir_entries(reader, root_ino).items()):
        if name in ("lost+found", "spk"):
            continue
        try:
            node = reader.read_inode(c)
        except Exception:
            continue
        if (node["mode"] & ext4.S_IFMT) != ext4.S_IFDIR:
            continue
        inside = _dir_entries(reader, c)
        if "game" not in inside:
            continue
        for cand in ("game_real", "game"):
            if cand in inside:
                gi = inside[cand][0]
                gn = reader.read_inode(gi)
                if (gn["mode"] & ext4.S_IFMT) == ext4.S_IFREG and gn["size"] > 0:
                    return name, "%s/%s" % (name, cand), gi, gn
    raise Refused("no title directory with a game file in this tree")


def tree_sidx(reader, root_ino):
    """(path relative to the tree root, inode) of the tree's LIVE /spk/index/*.sidx
    (:func:`live_sidx_order`), or (None, None).  The first one met was a stale package on a card
    updated on the machine, and the bypass refreshed its record instead of the live one's."""
    try:
        try:
            title = tree_game(reader, root_ino)[0]
        except Refused:
            title = None
        pkgs = tree_packages(reader, root_ino, title)
        if pkgs:
            ino = tree_dir_inode(reader, root_ino, "spk", "index")
            child = _dir_entries(reader, ino).get(pkgs[0][0]) if ino else None
            if child:
                return "spk/index/" + pkgs[0][0], reader.read_inode(child[0])
    except Exception:                        # noqa: BLE001 - an odd index: the walk below
        pass
    for path, ino, node in reader.iter_regular_files(root_ino=root_ino, max_depth=6, min_size=1):
        if path.endswith(".sidx") and path.lstrip("/").startswith("spk/index/"):
            return path.lstrip("/"), node                   # THIS tree's, never an imgN's beneath a store root
    return None, None


def compute_bypass_writes(reader, root_ino):
    """Neuter the tree's validator and refresh its .sidx record, as plugins/stern/valpatch's
    compute_writes does for a whole partition - but rooted at `root_ino` so a multi layout's
    imgN tree patches ITS game and ITS manifest.  -> (state before, [(disk offset, bytes)],
    notes, digests).  No writes when the state is not 'armed'.

    `digests` is what these writes LEAVE on the card: {"game_path", "sidx_path"} plus a
    "game" / "sidx" sha256 for each of the two files they change.  The record keeps them
    (record_bypass_digests) because after a raw bypass those two files are no longer the
    source's bytes, and verify re-hashes them against the record."""
    valpatch, sidx, _e, _adj = _stern_plugins()
    title, gpath, gino, gnode = tree_game(reader, root_ino)
    elf = bytearray(reader.read_file_bytes(gnode))
    state = bypass_state(elf)
    notes = ["%s (%d bytes)" % (gpath, len(elf))]
    digests = {"game_path": gpath, "sidx_path": None}
    if state not in ("armed", "half", "auto"):
        return state, [], notes, digests
    overlay, _status = valpatch.bypass_overlay(bytes(elf))
    auto = auto_update_overlay(elf)
    overlay = {**overlay, **auto}
    writes = []
    for poff, b in sorted(overlay.items()):
        elf[poff:poff + len(b)] = b
        for disk, n in reader.disk_ranges(gnode, poff, len(b)):
            writes.append((disk, b[:n]))
            b = b[n:]
    digests["game"] = hashlib.sha256(bytes(elf)).hexdigest()
    roff = valpatch.find_grade_restore(bytes(elf))
    notes.append("bx lr at ELF offset 0x%x%s" % (valpatch.find_validation_exec(bytes(elf)),
                                                 (", grade restore off at 0x%x" % roff) if roff is not None
                                                 else ", grade restore NOT located"))
    for poff in sorted(auto):
        notes.append("automatic update install off at ELF offset 0x%x" % poff)
    spath, snode = tree_sidx(reader, root_ino)
    if snode is None:
        notes.append("no .sidx manifest in this tree - the spk layer may flag the game file")
        return state, writes, notes, digests
    digests["sidx_path"] = spath
    sdata = reader.read_file_bytes(snode)
    recs, _crc, fmt = sidx.parse_records(sdata)
    # the manifest names the game file by its path in the tree; match by inode (extent block)
    # like valpatch does, so game vs game_real is settled by what is actually on disk
    want = bytes(gnode["i_block"])
    rec_path = None
    for path, ino, node in reader.iter_regular_files(root_ino=root_ino, max_depth=20, min_size=0x10000):
        if ino == gino or bytes(node["i_block"]) == want:
            if path.lstrip("/") in recs:
                rec_path = path.lstrip("/")
                break
    if rec_path is None and gpath in recs:
        rec_path = gpath
    if rec_path is None:
        notes.append("%s has no record for %s - the spk layer may flag the game file" % (spath, gpath))
        return state, writes, notes, digests
    hm, md = sidx.digests(bytes(elf))
    buf = bytearray(sdata)
    for foff, rb in sidx.record_field_writes(recs[rec_path], hm, md, fmt):
        buf[foff:foff + len(rb)] = rb
        for disk, n in reader.disk_ranges(snode, foff, len(rb)):
            writes.append((disk, rb[:n]))
            rb = rb[n:]
    if bytes(buf) != bytes(sdata):
        digests["sidx"] = hashlib.sha256(bytes(buf)).hexdigest()
    notes.append("%s record %r (%s) refreshed" % (spath, rec_path, fmt))
    return state, writes, notes, digests


def record_bypass_digests(rec, digests):
    """Fold {image index: digests} from a raw bypass into a CardTrees record -> the indices
    changed.  This is what keeps verify honest after `build --bypass-validation` or `bypass
    --card`: the record's tree still holds the SOURCE's sha256 for the game and the .sidx
    (it was taken before the patch), and without these two digests beside it verify re-hashes
    the card and reports exactly those two files as differing."""
    changed = []
    for i, by in sorted((digests or {}).items()):
        im = rec.image(i) if rec is not None else None
        if im is None:
            continue
        new = dict(im.bypass or {})
        for key in ("game_path", "sidx_path", "game", "sidx"):
            if by.get(key) is not None:
                new[key] = by[key]
        if new != (im.bypass or {}):
            im.bypass = new
            changed.append(i)
    return changed


def card_trees(card, plan=None):
    """[(index, Part, subdir)] of every games tree on a card, from `plan` (default: read off the card)."""
    plan = plan or plan_from_card(card)
    return [(i, p, s) for i, (p, s) in enumerate(plan.trees)]


def tree_state(card, part, subdir):
    """(bypass state, title, game path) of one tree on `card` - read-only."""
    rec = read_tree(card, part, subdir)
    return rec["bypass"], rec["title"], rec["game_path"]


# ============================================================ game code versions (item 90)
def version_text(ver):
    """Stern's '1_59_0' (a .sidx / .hex name) -> '1.59.0'."""
    return ver.replace("_", ".") if ver else None


def _data_segment(elf):
    """(file start, file end) of the LAST read-write, non-executable PT_LOAD - the game's .data
    - or None.  A read-only text extension (flags R) or an RWX cave is never it."""
    if len(elf) < 0x34 or elf[:4] != b"\x7fELF" or elf[4] != 1 or elf[5] != 1:
        return None
    phoff = struct.unpack_from("<I", elf, 0x1c)[0]
    phentsize, phnum = struct.unpack_from("<HH", elf, 0x2a)
    found = None
    for i in range(phnum):
        at = phoff + i * phentsize
        if at + 32 > len(elf):
            break
        p_type, off, _va, _pa, filesz, _memsz, flags = struct.unpack_from("<7I", elf, at)
        if p_type == 1 and flags & 7 == 6 and filesz:          # PT_LOAD, PF_R|PF_W, no PF_X
            found = (off, min(len(elf), off + filesz))
    return found


def game_identity(elf, title_dir=None):
    """The game ELF's per-build identity record -> {"version", "raw", "strings", "date",
    "name", "title_dir", "offset"} or None.  Reads bytes only; nothing is written.

    HOW IT IS LOCATED (no fixed address, the same shape as :mod:`plugins.stern.adjustments`):
    the record is a MAXIMAL run of consecutive 4-byte words that are pointers to short printable
    C strings, immediately followed by the uint16 version.  The run always holds either the
    build's RELEASE DATE or the title directory's name (usually both), which is what tells this
    record apart from the many other pointer tables in .data.  Everything is derived from the
    ELF's own program headers, so a build that moved the record is found anyway.
    """
    _v, _s, _e, adjustments = _stern_plugins()
    segs = adjustments._load_segments(elf)
    if not segs:
        return None
    want = (title_dir or "").encode()

    def v2o(v):
        for off, va, sz in segs:
            if va <= v < va + sz:
                return off + (v - va)
        return None

    def cstr(v):
        o = v2o(v)
        if o is None:
            return None
        end = elf.find(b"\x00", o, o + IDENT_MAX_STR)
        if end <= o:
            return None
        s = elf[o:end]
        return None if any(c < 0x20 or c > 0x7E for c in s) else s

    # the record lives in the writable data segment (the last PT_LOAD on every stock card
    # measured); a build that put it elsewhere falls back to the whole file rather than going
    # unread.  The segment is found by its FLAGS, not its place: a game program the app has
    # grown (a color profile, edited text, the custom-mode cave - PAD-305) carries a segment
    # of its own whose header comes after the data segment's, and a game too big for the
    # whole-file fallback then read only that and its version went unknown.
    data = _data_segment(elf)
    if data is not None:
        scopes = [data]
    else:
        scopes = [(segs[-1][0], segs[-1][0] + segs[-1][2])] if len(segs) > 1 else []
    if not scopes or len(elf) <= IDENT_FULL_SCAN_MAX:
        scopes.append((0, len(elf)))
    best = None
    for lo, hi in scopes:
        run, run_at, o = [], lo, (lo + 3) & ~3
        while o + 4 <= hi:
            s = cstr(struct.unpack_from("<I", elf, o)[0])
            if s is not None:
                if not run:
                    run_at = o
                run.append(s)
                o += 4
                continue
            if len(run) >= IDENT_MIN_RUN and o + 2 <= len(elf):
                v = struct.unpack_from("<H", elf, o)[0]
                dates = [x for x in run if IDENT_DATE_RE.match(x)]
                named = bool(want) and want in run
                if 0 < v < IDENT_MAX_VER and (v & 0xFF) <= IDENT_MAX_MINOR and (dates or named):
                    score = (100 if named else 0) + (50 if dates else 0) + min(len(run), 8)
                    if best is None or score > best[0]:
                        best = (score, run_at, list(run), v, dates)
            run, run_at = [], o
            o += 4
        if best is not None:
            break
    if best is None:
        return None
    _score, at, run, v, dates = best
    texts = [x.decode("ascii") for x in run]
    # the model name is the string just BEFORE the release date ('TMNT PRO', 'GODZILLA LE');
    # with no date in the run (star_wars_le) it is the one before the title directory
    stop = run.index(dates[-1]) if dates else (len(run) - 1 if want and run[-1] == want else len(run))
    return collections.OrderedDict([
        ("version", "%d.%02d" % (v >> 8, v & 0xFF)), ("raw", v), ("offset", at),
        ("name", texts[stop - 1] if stop else texts[-1]),
        ("date", dates[-1].decode("ascii") if dates else None),
        ("title_dir", texts[-1] if want and run[-1] == want else None),
        ("strings", texts)])


def tree_dir_inode(reader, root_ino, *names):
    """The inode number of `root/names...` when every step is a directory, else None."""
    _v, _s, ext4, _adj = _stern_plugins()
    ino = root_ino
    for name in names:
        ents = _dir_entries(reader, ino)
        if name not in ents:
            return None
        ino = ents[name][0]
        if (reader.read_inode(ino)["mode"] & ext4.S_IFMT) != ext4.S_IFDIR:
            return None
    return ino


#: Where a .sidx records its OWN version: 'SIDX', a u32, the package name and the game's
#: three-letter code in 32 bytes, then major, minor, patch (and 0x02).  Every newest build in
#: the library (59 cards) carries the same three numbers here as in its file name.
SIDX_MAGIC = b"SIDX"
SIDX_VERSION_AT = 40


def sidx_header_version(head):
    """The version a .sidx's own header records ('1.16.0'), or None when `head` is not one."""
    if len(head) < SIDX_VERSION_AT + 3 or head[:4] != SIDX_MAGIC:
        return None
    a, b, c = head[SIDX_VERSION_AT:SIDX_VERSION_AT + 3]
    return "%d.%02d.%d" % (a, b, c)


def tree_packages(reader, root_ino, title=None):
    """[(file name, package, '1.59.0', header version or None)] for every REGULAR
    /spk/index/<pkg>-<M_mm_p>.sidx in the tree - Stern's own name for the build, and the version
    the file's own header records (:func:`sidx_header_version`).  The bare '<pkg>.sidx' symlink
    beside it names no version and is not listed, and neither is anything that is not a .sidx.
    A tree carrying more than one puts the LIVE package first (:func:`live_sidx_order`): a card
    updated on the machine keeps every package it was ever given."""
    _v, _s, ext4, _adj = _stern_plugins()
    ino = tree_dir_inode(reader, root_ino, "spk", "index")
    out, links = [], {}
    for name, (child, _t) in (sorted(_dir_entries(reader, ino).items()) if ino else []):
        m = SIDX_NAME_RE.match(name)
        if not m:
            if name.endswith(".sidx"):
                try:
                    node = reader.read_inode(child)
                    if (node["mode"] & ext4.S_IFMT) == ext4.S_IFLNK:
                        links[name] = reader.read_symlink(node)
                except Exception:
                    pass
            continue
        try:
            node = reader.read_inode(child)
        except Exception:
            continue
        if (node["mode"] & ext4.S_IFMT) == ext4.S_IFREG:
            try:
                head = reader.read_range(node, 0, SIDX_VERSION_AT + 4)
            except Exception:
                head = b""
            out.append((name, m.group("pkg"), version_text(m.group("ver")),
                        sidx_header_version(head)))
    order = live_sidx_order([(r[0], r[1], r[2]) for r in out], links, title)
    return sorted(out, key=lambda r: order.index(r[0]))


def _version_key(v):
    try:
        return tuple(int(x) for x in (v or "").split("."))
    except ValueError:
        return ()


def live_sidx_order(cands, links, title):
    """PURE: the .sidx file names of `cands` [(name, package, version)], the LIVE one first -
    the package the machine's spk layer checks the game against.

    A card updated on the machine keeps every package it was ever given (PAD-1336: a Godzilla
    LE updated 1.13 -> 1.16 carried godzilla_le-1_13_0 ... 1_16_0.sidx), and the old ones are
    leftovers.  The live one is, in order: the target of the bare '<pkg>.sidx' symlink beside
    them (`links` {link name: target}; the title's own link first), then a package named after
    the title directory, newest version first."""
    targets = [os.path.basename(t) for n, t in sorted(links.items(), key=lambda kv: kv[0] != "%s.sidx" % title) if t]
    def key(c):
        name, pkg, ver = c
        linked = targets.index(name) if name in targets else len(targets)
        return (linked, pkg != title, tuple(-x for x in _version_key(ver)), name)
    return [c[0] for c in sorted(cands, key=key)]


def tree_node_firmware(reader, root_ino, title_dir):
    """(sorted .hex names, the one version they share or None) of the title directory's NODE
    BOARD firmware.  This is the set the machine flashes into the node boards, and it is
    recorded per boot: two images whose sets differ can reflash the boards on every swap."""
    _v, _s, ext4, _adj = _stern_plugins()
    ino = tree_dir_inode(reader, root_ino, title_dir) if title_dir else None
    names, vers = [], set()
    for name, (child, _t) in (sorted(_dir_entries(reader, ino).items()) if ino else []):
        m = NODE_FW_RE.match(name)
        if not m:
            continue
        try:
            node = reader.read_inode(child)
        except Exception:
            continue
        if (node["mode"] & ext4.S_IFMT) == ext4.S_IFREG:
            names.append(name)
            vers.add(version_text(m.group("ver")))
    return sorted(names), (vers.pop() if len(vers) == 1 else None)


def read_tree(card, part, subdir=None):
    """Everything one games tree says about ITSELF, read-only and with no mounts: the title
    directory, the game code version, where each answer came from, the node board firmware set
    and the validator state.  -> an OrderedDict; :func:`tree_state` is the two-line view of it.

    THE SOURCES, most reliable first (a disagreement between the first two is reported, never
    silently resolved - it is exactly the kind of thing that means a card was hand-assembled):
      sidx  /spk/index/<pkg>-<M_mm_p>.sidx, Stern's own package name for the build.  It carries
            all three components (1.59.0) and is what the code updater and the menu speak.
      elf   the game ELF's build-identity record (:func:`game_identity`): major.minor only.
      hex   the title directory's node firmware version - a different number (1.33.0 on TMNT
            1.59), never the game code version, so it is reported but never used as one.
    """
    f, r = open_source(card, part)               # a base card + edits folder reads its edits (PAD-241)
    with f:
        root = tree_root_inode(r, subdir)
        title, gpath, _gino, gnode = tree_game(r, root)
        elf = r.read_file_bytes(gnode)                    # one read: the version AND the state
        pkgs = tree_packages(r, root, title)
        fw, fwver = tree_node_firmware(r, root, title)
    ident = game_identity(elf, title)
    notes = []
    sidx_name, package, sidx_ver, head_ver = pkgs[0] if pkgs else (None, None, None, None)
    if len(pkgs) > 1:
        notes.append("this tree carries %d .sidx packages (%s); %s is the live one, the others "
                     "are left over from earlier updates and change nothing"
                     % (len(pkgs), ", ".join(sorted(p[0] for p in pkgs)), sidx_name))
    version, source, more = pick_version(sidx_ver, head_ver, ident)
    notes.extend(more)
    try:
        state = bypass_state(elf)
    except Exception as e:                                # a report never dies on one odd ELF
        state = "error"
        notes.append("the validator locator could not read %s (%s: %s)"
                     % (gpath, type(e).__name__, e))
    try:
        colour = tree_colour(elf)
    except Exception as e:                                # nor on a colour profile it cannot read
        colour = None
        notes.append("the color profile in %s could not be read (%s: %s): the menu cannot adjust it"
                     % (gpath, type(e).__name__, e))
    return collections.OrderedDict([
        ("device", device_name(part.num, subdir)), ("title", title), ("game_path", gpath),
        ("version", version), ("version_source", source),
        ("package", package), ("sidx", sidx_name), ("sidx_version", sidx_ver),
        ("elf_version", ident["version"] if ident else None),
        ("elf_name", ident["name"] if ident else None),
        ("elf_date", ident["date"] if ident else None),
        ("node_fw", fw), ("node_fw_version", fwver), ("node_fw_digest", _fw_digest(fw)),
        ("bypass", state), ("colour", colour), ("notes", notes)])


def pick_version(sidx_ver, head_ver, ident):
    """(version, where it came from, notes) of one games tree, from the .sidx file NAME's
    version, the version its header records, and the game ELF's build record (or None each).

    The game ELF is the code that RUNS, so when the package name disagrees with it the ELF's
    major.minor wins (PAD-697): a stock card updated on the machine (1.08 -> 1.16) kept its
    old '-1_08_0.sidx' name while every game file became 1.16, and the gate refused to pair
    it with another 1.16.  The third component comes from the .sidx (header first) when that
    agrees with the ELF, else it is 0 - the ELF does not carry one.  A record OLDER than the
    package name is not a card that moved on (PAD-1721): the package name stands."""
    notes = []
    elf_ver = ident["version"] if ident else None
    elf_pair = (ident["raw"] >> 8, ident["raw"] & 0xFF) if ident else None
    if sidx_ver and head_ver and head_ver != sidx_ver:
        notes.append("the package file is named %s but its own header says %s" % (sidx_ver, head_ver))
    # compare the NUMBERS, not the text: the ELF holds major.minor as two bytes and the package
    # name spells them however Stern spelled them ('1_00_0' would never prefix-match '0.01')
    pkg = [v for v in (head_ver, sidx_ver) if v]
    pairs = [p for p in (_version_pair(v) for v in pkg) if p]
    if elf_pair and pairs and elf_pair < min(pairs):
        # ...but only a NEWER record says the card moved on.  An update on the machine never
        # leaves the game older than its package name, and Stern's own first releases carry a
        # placeholder record: dungeons_and_dragons_le 1.00.0 and king_kong_le 1.00.0 both say
        # 0.01 (PAD-1721: a Kong 1.00 mod read as '0.01.0' and was refused beside 1.01.0 as a
        # version that does not exist).  The package names the build there.
        version = pkg[0]
        notes.append("the game ELF's own build record says %s, older than the package name %s "
                     "(Stern's first releases carry a placeholder record); %s is used"
                     % (elf_ver, version, version))
        return version, "spk index", notes
    if elf_pair and pkg and all(_version_pair(v) != elf_pair for v in pkg):
        version = "%d.%02d.0" % elf_pair
        notes.append("the package name says %s but the game ELF's own build record says %s; "
                     "%s is used, as the game code this image actually runs (a card updated "
                     "on the machine can keep its old package name)" % (sidx_ver, elf_ver, version))
        return version, "game ELF", notes
    agreed = [v for v in pkg if elf_pair is None or _version_pair(v) == elf_pair]
    version = agreed[0] if agreed else None
    if version and elf_ver:
        return version, "spk index + game ELF", notes
    if version:
        notes.append("the game ELF carries no build-identity record this tool can locate; the "
                     "version is the .sidx package alone")
        return version, "spk index", notes
    if elf_ver:
        notes.append("this tree has no /spk/index/<pkg>-<M_mm_p>.sidx; the version is the game "
                     "ELF's build record alone, which carries no third component")
        return elf_ver, "game ELF", notes
    notes.append("neither a .sidx package name nor a game ELF build record could be read: "
                 "this tree's game code version is UNKNOWN")
    return None, None, notes


def _version_pair(text):
    """'1.59.0' -> (1, 59), the two components the game ELF's record carries; None when the
    text is missing or not a version."""
    try:
        a, b = text.split(".")[:2]
        return int(a), int(b)
    except (AttributeError, ValueError):
        return None


def _fw_digest(names):
    """A short stable digest of a node firmware SET, so a JSON reader can compare two images
    without carrying twenty file names (the names are carried too; this is the cheap key)."""
    return hashlib.md5("\n".join(sorted(names)).encode("utf-8")).hexdigest()[:12] if names else None


# ============================================================================= colour (PAD-307)
#: settings= words the selector knows (the SETTINGS tile's switch)
SETTINGS_WORDS = ("on", "off")
#: the numbers a color_profile= line may carry: the profile file's own range
#: (core/colour_profile.parse), which is what the selector's colour_valid() accepts
_COLOUR_LIMITS = {"gamma": (0.1, 5.0), "gain": (0.0, 4.0), "lift": (0.0, 0.9), "saturation": (0.0, 4.0)}


def check_settings(word):
    w = (word or "").strip().lower()
    if w not in SETTINGS_WORDS:
        raise Refused("settings=%r: 'on' or 'off'" % word)
    return w


def tree_colour(elf):
    """The colour profile a games tree's game program was BUILT with, when it is in the one shape
    the boot menu's Settings > Color correction can adjust on the machine (PAD-307:
    shader_profile.tunable_in) -> {"name", "gamma", "gain", "lift", "saturation"}, else None (a
    stock game, one built with No change, or one built by v1.60 before the shape was fixed)."""
    try:
        from pinball_decryptor.plugins.stern import shader_profile
    except ImportError:
        if REPO_ROOT not in sys.path:
            sys.path.insert(0, REPO_ROOT)
        from pinball_decryptor.plugins.stern import shader_profile
    got = shader_profile.tunable_in(bytes(elf))
    if not got:
        return None
    prof, _n = got
    return collections.OrderedDict([("name", prof.name or ""), ("gamma", list(prof.gamma)),
                                    ("gain", list(prof.gain)), ("lift", list(prof.lift)),
                                    ("saturation", prof.saturation)])


def plan_colours(recs):
    """{image index: built colour profile} out of :func:`plan_identities` records - the images
    whose game the menu can adjust."""
    return {int(r["index"]): r["colour"] for r in (recs or []) if r.get("colour")}


def conf_colour_line(index, col):
    """``color_profile=<image>|<gamma r g b>|<gain r g b>|<lift r g b>|<saturation>|<name>``."""
    def three(key):
        vals = [float(v) for v in col[key]]
        if len(vals) != 3:
            raise Refused("color profile of image %d: %s needs three numbers" % (index, key))
        return vals
    nums = {k: three(k) for k in ("gamma", "gain", "lift")}
    nums["saturation"] = [float(col["saturation"])]
    for k, vals in nums.items():
        lo, hi = _COLOUR_LIMITS[k]
        if any(not lo <= v <= hi for v in vals):
            raise Refused("color profile of image %d: %s must be between %g and %g" % (index, k, lo, hi))
    name = " ".join(str(col.get("name") or "").replace("|", "/").split())
    return "color_profile=%d|%s|%s|%s|%.4f|%s" % (
        index, " ".join("%.4f" % v for v in nums["gamma"]), " ".join("%.4f" % v for v in nums["gain"]),
        " ".join("%.4f" % v for v in nums["lift"]), nums["saturation"][0], name)


def parse_colour_line(val):
    """(index, profile dict) of a color_profile= value; ValueError / Refused when the selector
    would drop it."""
    f = [x.strip() for x in val.split("|")]
    if len(f) < 5 or not f[0].isdigit():
        raise ValueError("not <image>|<gamma>|<gain>|<lift>|<saturation>")

    def nums(text, n):
        v = [float(x) for x in text.replace(",", " ").split()]
        if len(v) == 1 and n == 3:
            v = v * 3
        if len(v) != n:
            raise ValueError("needs %d numbers" % n)
        return v
    col = collections.OrderedDict([("name", f[5] if len(f) > 5 else ""), ("gamma", nums(f[1], 3)),
                                   ("gain", nums(f[2], 3)), ("lift", nums(f[3], 3)),
                                   ("saturation", nums(f[4], 1)[0])])
    conf_colour_line(int(f[0]), col)                     # the same range check the render makes
    return int(f[0]), col


def source_part(path, num=3):
    """The Part of one SOURCE image's games partition - what `plan` and `build` must read
    versions from, since the card does not exist yet."""
    t, st, cnt = Geometry.from_file(path).part(num)
    return Part(num, t, st, cnt, path, st, None)


def plan_identities(plan, progress=say):
    """One :func:`read_tree` record per image, read from the SOURCE images - so `plan` and
    `build` can refuse before a byte is written.  A tree that cannot be read becomes a record
    with version None and the reason in its notes; nothing here raises."""
    out = []
    for i, (dev, path) in enumerate(zip(plan.devices(), [plan.primary] + list(plan.extras))):
        rec = collections.OrderedDict([("index", i), ("device", dev), ("source", path)])
        try:
            rec.update(read_tree(path, source_part(path)))
        except Exception as e:                            # a version read never breaks a build
            rec.update(_unread_tree(dev, "%s could not be read (%s: %s)"
                                    % (path, type(e).__name__, e)))
        rec["device"] = dev                               # the card's device, not the source's
        out.append(rec)
        if progress:
            progress("image %d %s: %s %s (%s)" % (i, dev, rec["title"], rec["version"], rec["version_source"]))
    return out


def card_identities(card, plan=None, progress=None):
    """One :func:`read_tree` record per games tree ON the card (what verify and inspect report)."""
    out = []
    for i, part, sub in card_trees(card, plan):
        dev = device_name(part.num, sub)
        rec = collections.OrderedDict([("index", i), ("device", dev), ("source", card)])
        try:
            rec.update(read_tree(card, part, sub))
        except Exception as e:                            # a version read never breaks a verify
            rec.update(_unread_tree(dev, "this tree could not be read (%s: %s)"
                                    % (type(e).__name__, e)))
        rec["device"] = dev
        out.append(rec)
        if progress:
            progress("image %d %s: %s %s (%s)" % (i, dev, rec["title"], rec["version"], rec["version_source"]))
    return out


def _unread_tree(dev, why):
    """The record of a tree that could not be read: everything unknown, the reason kept."""
    return collections.OrderedDict([
        ("device", dev), ("title", None), ("game_path", None), ("version", None),
        ("version_source", None), ("package", None), ("sidx", None), ("sidx_version", None),
        ("elf_version", None), ("elf_name", None), ("elf_date", None),
        ("node_fw", []), ("node_fw_version", None), ("node_fw_digest", None),
        ("bypass", "error"), ("colour", None), ("notes", [why])])


def _distinct(recs, key):
    """The distinct non-None values of `key`, in image order."""
    seen = []
    for r in recs:
        v = r.get(key)
        if v is not None and v not in seen:
            seen.append(v)
    return seen


def version_findings(recs):
    """What the version table found -> OrderedDict of PLAIN-ENGLISH sentences (or None).

    title_mismatch     the images are not even the same game - the larger warning
    version_mismatch   the umbrella 'these images are not the same game code' sentence: it
                       names the title difference when there is one, so a reader that shows
                       only this key never misses the louder problem
    node_fw_mismatch   the images ship different NODE BOARD firmware sets - the one failure
                       here that needs service, and it can happen with matching versions
    unknown_version    a tree whose version could not be read at all
    version_only       the version sentence WITHOUT the title one folded in, so the refusal can
                       put the two on their own lines; readers want version_mismatch
    """
    # only trees that were actually READ can disagree; one that could not be read is its own
    # finding (unknown_version) and never fabricates a mismatch
    known = [r for r in recs if r.get("title") is not None]
    titles, versions = _distinct(known, "title"), _distinct(known, "version")
    known = [dict(r, node_fw_label=_fw_label(r)) for r in known]
    fws = _distinct(known, "node_fw_label")
    unread = [r for r in recs if r.get("version") is None]
    title_bad = version_bad = fw_bad = unknown = None
    if len(titles) > 1:
        title_bad = ("this card mixes DIFFERENT TITLES (%s): %s. Nothing carries between them - "
                     "settings, audits and high scores are stored per title - and each title "
                     "wants its own node boards, coils and switch table."
                     % (", ".join(titles), _image_list(known, "title")))
    if len(versions) > 1:
        version_bad = ("the images do not all run the same GAME CODE VERSION (%s): %s."
                       % (", ".join(versions), _image_list(known, "version")))
    version_only = version_bad
    if title_bad:
        version_bad = title_bad if not version_bad else title_bad + " " + version_bad
    if len(fws) > 1:
        fw_bad = ("the images ship DIFFERENT NODE BOARD FIRMWARE: %s. %s The machine records the "
                  "running build's node firmware version at every boot, so swapping between "
                  "these images can reflash the node boards on every swap."
                  % (_image_list(known, "node_fw_label"), _fw_diff(known)))
    if unread:
        unknown = ("%d image(s) did not say what game code they run: %s."
                   % (len(unread), "; ".join("image %d (%s)" % (r["index"], "; ".join(r["notes"]))
                                             for r in unread)))
    return collections.OrderedDict([("title_mismatch", title_bad), ("version_mismatch", version_bad),
                                    ("node_fw_mismatch", fw_bad), ("unknown_version", unknown),
                                    ("version_only", version_only)])


def _fw_label(rec):
    """What to CALL one image's node firmware set: its shared version, 'no node firmware' when
    the title directory carries none, or the set's digest when the files disagree among
    themselves - never 'unknown', which would read as 'we did not look'."""
    if rec.get("node_fw_version"):
        return rec["node_fw_version"]
    return ("mixed set " + rec["node_fw_digest"]) if rec.get("node_fw") else "no node firmware"


def _image_list(recs, key, fallback=None):
    """'image 0 = 1.59.0, image 1 = 1.58.0' for a findings sentence."""
    return ", ".join("image %d = %s" % (r["index"], r.get(key) or (r.get(fallback) if fallback else None) or "unknown")
                     for r in recs)


def _fw_diff(recs, limit=6):
    """'images 0, 1 carry a.hex, b.hex; image 2 carries c.hex' - WHICH node firmware files
    differ, so the reader is told what is about to be reflashed rather than that something is.
    Images that ship the SAME set are named together: on a three-image card two of them usually
    agree, and calling either one's files 'only its own' would be a lie."""
    common = set.intersection(*[set(r["node_fw"]) for r in recs]) if recs else set()
    groups = collections.OrderedDict()
    for r in recs:
        groups.setdefault(tuple(sorted(r["node_fw"])), []).append(r["index"])
    parts = []
    for names, idx in groups.items():
        only = sorted(set(names) - common)
        if not only:
            continue
        parts.append("image%s %s carr%s %s%s"
                     % ("s" if len(idx) > 1 else "", ", ".join(str(i) for i in idx),
                        "y" if len(idx) > 1 else "ies", ", ".join(only[:limit]),
                        " and %d more" % (len(only) - limit) if len(only) > limit else ""))
    return ("; ".join(parts) + ".") if parts else "(the file names match; only their versions differ.)"


def print_version_table(recs, findings=None):
    """The VERSION table plan / build / verify / inspect all print - one line per image."""
    print("== game code versions")
    print("%-3s %-22s %-24s %-9s %-22s %s" % ("idx", "device", "title", "version", "read from", "node firmware"))
    for r in recs:
        fw = "%s (%d hex)" % (r["node_fw_version"] or "mixed", len(r["node_fw"])) if r["node_fw"] else "none"
        print("%-3d %-22s %-24s %-9s %-22s %s"
              % (r["index"], r["device"], r["title"] or "?", r["version"] or "UNKNOWN",
                 r["version_source"] or "-", fw))
        for note in r["notes"]:
            print("    NOTE image %d: %s" % (r["index"], note))
    found = version_findings(recs) if findings is None else findings
    for key in ("version_mismatch", "node_fw_mismatch", "unknown_version"):
        if found.get(key):                    # title_mismatch is folded into version_mismatch
            print("WARNING: %s" % found[key])


#: What a version difference actually costs, in the operator's own terms.  Measured on a TMNT
#: 1.59 -> 1.58 -> 1.59 round trip (memory: reference_spike2_settings_are_caption_keyed): the
#: board NVRAM keys every setting by the SHA1 of its MENU CAPTION, so 11 of 11 settings survived
#: the trip even though 202 of the 228 shared captions were renumbered between the builds.
VERSION_COST = """\
Two builds of the SAME title do share a machine's settings, audits and scores: those live in the
node board's NVRAM keyed by the SHA1 of each setting's MENU CAPTION, not by its number, so a
caption both builds spell the same way carries over untouched (11 of 11 measured across a TMNT
1.59 -> 1.58 -> 1.59 round trip, with 202 of the 228 shared captions renumbered in between).

What a version difference DOES cost is narrower, and all of it is real:
  * a setting only ONE build has falls back to that build's compiled default whenever you boot
    the other one (43 settings of TMNT 1.59 and 13 of 1.58 on that measured pair);
  * a setting Stern RENAMED between the builds REVERTS - the new caption hashes to a slot that
    has never been written (3 on that pair);
  * the store keeps only THREE generations, so two boots of the other build erase a
    build-exclusive value for good.

And the part that needs a service call rather than a settings pass: each image ships its OWN
NODE BOARD FIRMWARE, and the machine records the running build's node firmware version at every
boot - so a card whose images disagree can REFLASH the node boards on every single swap.

THE FIX is to give every image on the card the same game code version.  Same title AND same
version costs nothing at all - a re-skin of a build, paired with that same build, differs only
in its artwork and shares every setting the machine holds."""


def report_modes(mode_sets):
    """PAD-226: the `== custom modes` block plan / build / update print - one line per image
    that carries modes of its own, nothing at all on a card with none.  The app reads these
    lines (``modes image N: ...``) to say which images run custom modes."""
    carrying = [(i, ms) for i, ms in enumerate(mode_sets or []) if carries_modes(ms)]
    if not carrying:
        return
    print("== custom modes")
    for i, ms in carrying:
        print("modes image %d: %s (%s)" % (
            i, mode_summary(ms),
            "the primary's own rootfs" if i == 0 else
            "carried to %s/img%d, bound over %s when it boots" % (MODES_DIR, i, PADMODE_DIR)))
    print("every other image boots with no custom modes")


def report_versions(recs, allow=False):
    """Print the VERSION table and apply the gate -> the findings; raises Refused when the images
    are not the same game code and `allow` is not set.  The table always comes out FIRST, and its
    per-finding WARNING lines are left out when the refusal is about to say the same thing at
    length - the reader should meet each sentence once."""
    try:
        found = check_versions(recs, allow)
    except Refused:
        print_version_table(recs, {"unknown_version": version_findings(recs)["unknown_version"]})
        raise
    print_version_table(recs, found)
    return found


VERSION_GATES = ("title_mismatch", "version_only", "node_fw_mismatch")


def mixes_versions(recs):
    """True when these images are not the same game code: what :func:`check_versions` refuses."""
    findings = version_findings(recs)
    return any(findings[k] for k in VERSION_GATES)


def check_versions(recs, allow=False, flag="--allow-version-mismatch"):
    """Refuse a card whose images are not the same game code, unless `allow`.  A refusal you can
    override IS the loud warning, so the message says what it costs and how to fix it.  ->
    the findings (so the caller can report them); raises Refused when it will not proceed."""
    findings = version_findings(recs)
    # one paragraph each, loudest first: a different TITLE, then a different VERSION, then a
    # different NODE FIRMWARE set (which can be the only difference)
    bad = [findings[k] for k in VERSION_GATES if findings[k]]
    if not bad or allow:
        return findings
    rows = "\n".join(
        "  image %-2d %-22s %-22s game code %-9s node firmware %s"
        % (r["index"], r["device"], r["title"] or "?", r["version"] or "UNKNOWN",
           _fw_label(r))
        for r in recs)
    raise Refused("%s\n\n%s\n\n%s\n\nIf you know all of that and want this card anyway, pass %s."
                  % ("\n\n".join(bad), rows, VERSION_COST, flag))


def bypass_card(card, plan=None, dry_run=False):
    """Apply the validator bypass to every games tree on `card`, rewrite the sidecar of every
    partition written into, print one line per tree.  -> ({index: state after}, {index: the
    digests of what was written}) - the second belongs in the card's record, through
    record_bypass_digests, or verify holds the two patched files to the source's bytes."""
    _v, _s, ext4, _adj = _stern_plugins()
    plan = plan or plan_from_card(card)
    states, digests = {}, {}
    touched = {}
    for i, part, sub in card_trees(card, plan):
        dev = device_name(part.num, sub)
        try:
            with open(card, "rb") as f:
                r = ext4.Ext4Reader(f, part.start * SECTOR, part.count * SECTOR)
                root = tree_root_inode(r, sub)
                before, writes, notes, dig = compute_bypass_writes(r, root)
        except Refused as e:
            print("image %d %s: validator: SKIPPED (%s)" % (i, dev, e))
            states[i] = "error"
            continue
        if before in ("armed", "half", "auto") and writes and not dry_run:
            with open(card, "r+b") as f:
                for disk, b in writes:
                    f.seek(disk)
                    f.write(b)
                f.flush()
            touched.setdefault(part.num, []).extend((disk, len(b)) for disk, b in writes)
            digests[i] = dig
            after = "bypassed"
        else:
            after = before
        line = bypass_words(after)
        if before in ("armed", "half", "auto") and after == "bypassed":
            line += " (was %s; %d bytes written)" % (before, sum(len(b) for (_d, b) in writes))
        elif before in ("armed", "half", "auto") and dry_run:
            line += " (dry run: %d bytes would be written)" % sum(len(b) for (_d, b) in writes)
        elif before == "bypassed":
            line += " (already)"
        print("image %d %s: %s - %s" % (i, dev, line, "; ".join(notes)))
        states[i] = after
    for n in sorted(touched):
        say("p%d recorded as patched in %s" % (n, refresh_sidecar(card, n, touched[n])))
    return states, digests


# ============================================================================= verify
def sfdisk_table(image):
    """[(num, start, count, type)] from `sfdisk -d`.  The device column is the image path plus
    the partition number, and the path may hold a SPACE ('.../TMNT 1987/multi.img7 : start=...'),
    so it is matched with .*? rather than \\S+ - the latter parsed such a card to []."""
    r = subprocess.run(["sfdisk", "-d", image], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = r.stdout.decode("utf-8", "replace")
    rows = []
    for line in out.splitlines():
        m = re.match(r"^(.*?)(\d+)\s*:\s*start=\s*(\d+),\s*size=\s*(\d+),\s*type=\s*([0-9a-fA-F]+)", line)
        if m:
            rows.append((int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5), 16)))
    return rows, out


#: What verify prints for a cross-check it cannot run.  A NOTE, never a FAIL.
CROSS_CHECK_NOTE = ("NOTE  %s is not installed here (Ubuntu's `fdisk` package); the parser "
                    "above holds the table byte for byte")


def table_cross_checks(card, plan, check, which=shutil.which, run=subprocess.run):
    """The partition table read a second and a third way - `sfdisk -d` compared with the
    plan, `fdisk -l` printed for a person - WHEN THOSE TOOLS ARE HERE.  They are
    cross-checks: the tool's own parser has already held the table against the plan, and
    check-stock proves that parser regenerates Stern's tables byte for byte.  Ubuntu 24.04
    keeps sfdisk and fdisk in the `fdisk` package, which the PAD runtime image did not carry
    (2026-09-09: every build in the app ended in this verify refusing "missing tool(s):
    sfdisk, fdisk"), so a missing one is SAID, in the same column, and is not a failure.
    -> the names that were missing."""
    missing = []
    if which("sfdisk"):
        rows, sf = sfdisk_table(card)
        want_sf = [(n, st, cnt, t) for (n, t, st, cnt) in plan.table()]
        check("table parse-back (sfdisk -d)", rows == want_sf, "" if rows == want_sf else "got %r" % (rows,))
        print(sf.rstrip())
    else:
        missing.append("sfdisk")
        print("%-58s %s" % ("table parse-back (sfdisk -d)", CROSS_CHECK_NOTE % "sfdisk"))
    if which("fdisk"):
        r = run(["fdisk", "-l", card], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print(r.stdout.decode("utf-8", "replace").rstrip())
    else:
        missing.append("fdisk")
        print("%-58s %s" % ("table listing (fdisk -l)", CROSS_CHECK_NOTE % "fdisk"))
    return missing


def read_back(card, p, pieces, digests, files=False):
    """Read `pieces` of the card's partition `p` off the disk -> ([offset of each piece whose
    digest is another], {inode number: sha256} of its files, when `files`)."""
    uc = _used_copy()
    maps = []
    with open(card, "rb") as f:
        if hasattr(os, "posix_fadvise"):            # what the build just wrote is still in memory
            os.fsync(f.fileno())
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        if files:
            _v, _s, ext4, _a = _stern_plugins()
            maps = uc.file_maps(ext4.Ext4Reader(f, p.start * SECTOR, p.count * SECTOR))
        got, hashes = uc.run_pass(_reads(f, p.start * SECTOR), pieces, maps)
    return sorted(o for (o, _n), a, b in zip(pieces, got, digests) if a != b), hashes


def verify_card(card, plan, selector_dir=None, media_dir=None, mode="full", touched=None):
    """`mode` (item 93) says how much of a RECORDED games tree's content is re-hashed against
    trees.json: 'full' every file (the default of the verify command), 'touched' the files
    `touched` names {image index: [rel]} plus each tree's game and .sidx (what `update` runs
    after itself), 'quick' a sample of 32 files plus the game and .sidx."""
    ok = True
    hash_mode = mode                      # `mode` is reused below as a listing's mode bits

    def check(label, good, detail=""):
        nonlocal ok
        ok &= bool(good)
        print("%-58s %s%s" % (label, "OK" if good else "FAIL", ("  " + detail) if detail else ""))

    need_tools("debugfs", "e2fsck")
    try:
        trees_rec = read_trees(card)
    except Refused as e:
        trees_rec = None
        check("trees.json readable", False, str(e))
    synced = set(trees_rec.synced) if trees_rec else set()
    # THE TEST CARD ENTRY's files were written into the primary's games partition after the copy,
    # so no range md5 of it can hold: like a partition synced in place, it is held to the record
    # (whose walk leaves /games/padtest out)
    if trees_rec is not None and plan.trees:
        p0, sub0 = plan.trees[0]
        if not sub0 and p0.num not in synced and debugfs_exists(fs_ref(card, p0.start * SECTOR),
                                                                "/" + TEST_ENTRY_SUBDIR):
            print("p%d: holds the TEST CARD entry's files (/games/%s) - held to %s, not to a range md5"
                  % (p0.num, TEST_ENTRY_SUBDIR, TREES_MANIFEST))
            synced.add(p0.num)
    O = Geometry.from_file(card)
    got = [(n, t, st, cnt) for (n, t, st, cnt) in O.prim] + [(5 + i, t, st, cnt) for i, (_e, t, st, cnt) in enumerate(O.logical)]
    check("table parse-back (own parser)", plan.table() == got, "" if plan.table() == got else "got %r" % (got,))
    table_cross_checks(card, plan, check)
    check("image size %d" % plan.total_bytes, os.path.getsize(card) == plan.total_bytes, "actual %d" % os.path.getsize(card))
    # the MBR: bootstrap + disk id verbatim, entries regenerated
    with open(card, "rb") as f:
        mbr = f.read(SECTOR)
    check("MBR bootstrap + disk id verbatim", mbr[:0x1BE] == plan.primary_geom.mbr[:0x1BE])
    check("MBR entries", mbr[0x1BE:] == mbr_sector(plan)[0x1BE:])
    a = md5_range(plan.primary, SECTOR, (PRE_P1 - 1) * SECTOR)
    b = md5_range(card, SECTOR, (PRE_P1 - 1) * SECTOR)
    check("sectors 1..%d (u-boot) md5" % (PRE_P1 - 1), a == b, a)
    for i, p in enumerate(plan.logs):
        with open(card, "rb") as f:
            f.seek(p.ebr * SECTOR)
            eb = f.read(SECTOR)
        check("EBR for p%d @%d" % (p.num, p.ebr), eb == ebr_sector(plan, i))
    hashed = {}                           # {partition: {inode: sha256}} read off the card below
    # every copied range: against its source, or against the sidecar recorded when this tool
    # wrote into it after the copy (the validator bypass, the multi layout's built p7)
    for p in plan.prims + plan.logs:
        t0 = time.monotonic()
        if p.num == 2:
            continue
        if p.num in synced:
            # written into in place (item 93): a rw mount stamps the superblock, so a range
            # md5 can never hold; the record holds it instead, below
            print("p%d: synced in place - held to %s, not to a range md5%s" % (
                p.num, TREES_MANIFEST, "" if read_part_sidecar(card, p.num) is None else
                " (a pre-sync sidecar is beside the card and ignored)"))
            continue
        if plan.work_part is not None and p.num == plan.work_part.num:
            # the deltas' work partition (item 107): made empty at build and written by the
            # MACHINE at every boot, so no md5 can hold it; an intact ext4 is the invariant
            rc_w, txt_w = e2fsck(fs_ref(card, p.start * SECTOR))
            check("p%d work partition for the deltas: ext4 clean (%s)" % (p.num, _gb(p.count * SECTOR)), rc_w == 0,
                  txt_w[-300:] if rc_w else "")
            continue
        try:
            want = read_part_sidecar(card, p.num)
            used = read_used_sidecar(card, p.num)
        except Refused as e:
            check("p%d sidecar" % p.num, False, str(e))
            continue
        if used is not None:
            bad, hashed[p.num] = read_back(card, p, *used, files=hash_mode == "full" and trees_rec is not None)
            nbytes = sum(n for _o, n in used[0])
            check("p%d read back vs %s (%s in use; %.0f s)" % (
                p.num, os.path.basename(used_sidecar_path(card, p.num)), _gb(nbytes), time.monotonic() - t0),
                not bad, "%d of %d pieces differ, the first at byte %d of the partition"
                % (len(bad), len(used[0]), bad[0]) if bad else "")
            continue
        ranges = used_ranges(p.src, p.src_start, p.count * SECTOR) if want is None and p.src else None
        if ranges is not None:
            # copied by its used blocks and never written into: the free space is not the source's
            pieces = _used_copy().schedule(ranges, [])
            with open(p.src, "rb") as f:
                sums, _h = _used_copy().run_pass(_reads(f, p.src_start * SECTOR), pieces)
            bad, _h = read_back(card, p, pieces, sums)
            check("p%d vs %s (%s in use; %.0f s)" % (
                p.num, os.path.basename(p.src), _gb(sum(n for _o, n in ranges)), time.monotonic() - t0),
                not bad, "%d of %d pieces differ, the first at byte %d of the partition"
                % (len(bad), len(pieces), bad[0]) if bad else "")
            continue
        b = md5_range(card, p.start * SECTOR, p.count * SECTOR)
        if want is not None:
            check("p%d md5 vs sidecar %s (written into; %.0f s)" % (p.num, os.path.basename(sidecar_path(card, p.num)), time.monotonic() - t0),
                  want == b, b if want == b else "card %s sidecar %s" % (b, want))
        elif p.src:
            a = md5_range(p.src, p.src_start * SECTOR, p.count * SECTOR)
            check("p%d md5 vs %s (%.0f s)" % (p.num, os.path.basename(p.src), time.monotonic() - t0), a == b, a)
        else:
            check("p%d md5" % p.num, False, "no source image and no %s sidecar to hold it to" % os.path.basename(sidecar_path(card, p.num)))
    # p2 is patched, so its source is no oracle: the sidecar written at the last write-back is
    t0 = time.monotonic()
    try:
        want, got = check_p2_sidecar(card)
        if want is None:
            print("p2: no sidecar (built before this check)")
        else:
            check("p2 sidecar md5 (%s, %.0f s)" % (os.path.basename(p2_sidecar_path(card)), time.monotonic() - t0),
                  want == got, got if want == got else "card %s sidecar %s" % (got, want))
    except Refused as e:
        check("p2 sidecar md5", False, str(e))
    # p2: patched
    p2 = plan.prims[1]
    ref = fs_ref(card, p2.start * SECTOR)
    pref = fs_ref(plan.primary, p2.src_start * SECTOR)
    print("p2 (rootfs): patched - selector files and the hooked %s:" % GAME_SCRIPT)
    try:
        game, pgame = p2_file(ref, GAME_SCRIPT), p2_file(pref, GAME_SCRIPT)   # past a link (PAD-742)
        cur = debugfs_cat(ref, game).decode("utf-8", "replace")
        orig = debugfs_cat(pref, pgame).decode("utf-8", "replace")
        diff = list(difflib.unified_diff(orig.splitlines(), cur.splitlines(), "primary:" + GAME_SCRIPT, "card:" + GAME_SCRIPT, lineterm="", n=1))
        print("\n".join("    " + l for l in diff) if diff else "    (identical - NOT hooked)")
        check("%s = primary's + the hook block only" % GAME_SCRIPT, has_hook(cur) and strip_hook(cur) == orig)
        st = debugfs_stat(ref, game)
        ost = debugfs_stat(pref, pgame)
        check("%s mode/uid/gid/mtime kept" % GAME_SCRIPT,
              all(st.get(k) == ost.get(k) for k in ("mode", "uid", "gid", "mtime")),
              "card %r primary %r" % ({k: st.get(k) for k in ("mode", "uid", "gid", "mtime")},
                                      {k: ost.get(k) for k in ("mode", "uid", "gid", "mtime")}))
    except Refused as e:
        check("p2 game script", False, str(e))
    try:
        ents = [e for e in debugfs_ls(ref, SELECT_DIR) if e[4] not in (".", "..")]
        for ino, mode, uid, gid, name, size in ents:
            print("    %s/%-14s mode %o uid %d gid %d %d bytes" % (SELECT_DIR, name, mode & 0o7777, uid, gid, size))
        names = {e[4] for e in ents}
        check("%s holds codeselect, select.sh, images.conf" % SELECT_DIR, {"codeselect", "select.sh", "images.conf"} <= names)
        print("    JSON sidecars: %s" % ", ".join(
            "%s %s" % (n, ("%d bytes" % dict((e[4], e[5]) for e in ents)[n]) if n in names else "absent")
            for n in SIDECAR_MANIFESTS))
        conf = parse_images_conf(debugfs_cat(ref, SELECT_DIR + "/images.conf"))
        devs = [d for (d, _t, _s) in conf["images"]]
        check("images.conf devices = %r" % (plan.devices(),), devs == plan.devices(), "got %r" % (devs,))
        for (d, t, s), m in zip(conf["images"], conf["media"]):
            print("    image %s | %s | %s%s"
                  % (d, t, s, "".join(" | %s" % x for x in m) if any(m) else ""))
        print("    default=%d timeout=%d font=%s log=%s%s" % (conf["default"], conf["timeout"], conf["font"],
                                                              conf.get("debug_log") or "off",
                                                              ("" if conf.get("back_hold") is None
                                                               else " back_hold=%d" % conf["back_hold"])
                                                              + ("" if conf.get("boot_menu") is None
                                                                 else " boot_menu=%s" % conf["boot_menu"])
                                                              + ("" if conf.get("flip_guard") is None
                                                                 else " flip_guard=%d" % conf["flip_guard"])))
        print("    sound_move=%s sound_confirm=%s volume=%s mixer_volume=%s media=%s"
              % (conf["sound_move"], conf["sound_confirm"], conf["volume"], conf["mixer_volume"], conf["media_dir"]))
        print("    heading=%s text_size=%s counter=%s countdown_word=%s"
              % ("(the selector's own)" if conf.get("heading") is None else repr(conf["heading"]),
                 conf.get("text_size") or "(the selector's own: %s)" % TEXT_SIZE_DEFAULT,
                 conf.get("counter") or "(the selector's own: %s)" % COUNTER_DEFAULT,
                 "(the selector's own: %r)" % DEF_COUNTDOWN_WORD
                 if conf.get("countdown_word") is None else repr(conf["countdown_word"])))
        print("    footer=%s"
              % ("(the selector's own)" if conf.get("footer") is None
                 else repr(conf["footer"])))
        if selector_dir:
            for name, (cardname, mode, required) in SELECTOR_FILES.items():
                src = os.path.join(selector_dir, name)
                if os.path.isfile(src) and cardname in names:
                    back = hashlib.md5(debugfs_cat(ref, SELECT_DIR + "/" + cardname)).hexdigest()
                    check("%s/%s == selector dir's" % (SELECT_DIR, cardname), back == md5_file(src))
        # the media directory (item 90 v2): listed, every conf-named file present, md5 vs --media-dir
        wanted = conf_media_names(conf)
        on_card = {}
        if any(e[4] == "media" and statmod.S_ISDIR(e[1]) for e in ents):
            for ino, mode, uid, gid, name, size in debugfs_ls(ref, MEDIA_DIR):
                if name in (".", ".."):
                    continue
                on_card[name] = size
                print("    %s/%-24s mode %o uid %d gid %d %d bytes" % (MEDIA_DIR, name, mode & 0o7777, uid, gid, size))
            print("    media: %d files, %s (budget %s)" % (len(on_card), _gb(sum(on_card.values())), _gb(MEDIA_BUDGET)))
            check("%s total <= budget" % MEDIA_DIR, sum(on_card.values()) <= MEDIA_BUDGET)
            # the JSON sidecars live beside images.conf; the selector scans this directory
            check("no JSON sidecar inside %s" % MEDIA_DIR, not (set(SIDECAR_MANIFESTS) & set(on_card)),
                  "found %r" % sorted(set(SIDECAR_MANIFESTS) & set(on_card)))
        else:
            print("    (no %s)" % MEDIA_DIR)
        missing = [n for n in wanted if n not in on_card]
        check("images.conf media files present on the card (%d named)" % len(wanted), not missing, "missing %r" % (missing,) if missing else "")
        if media_dir:
            for name in sorted(on_card):
                src = os.path.join(media_dir, name)
                if os.path.isfile(src):
                    back = hashlib.md5(debugfs_cat(ref, MEDIA_DIR + "/" + name)).hexdigest()
                    check("%s/%s == %s's" % (MEDIA_DIR, name, os.path.basename(media_dir)), back == md5_file(src))
                else:
                    check("%s/%s in %s" % (MEDIA_DIR, name, media_dir), False, "not in the media dir")
    except Refused as e:
        check("p2 selector files", False, str(e))
    # every ext4 partition
    for p in plan.prims + plan.logs:
        if p.ptype != 0x83:
            continue
        t0 = time.monotonic()
        rc, txt = e2fsck(fs_ref(card, p.start * SECTOR))
        check("e2fsck -fn p%d (%.0f s)" % (p.num, time.monotonic() - t0), rc == 0, "" if rc == 0 else txt.strip().splitlines()[-1])
    # every games tree: its root (title dir + the game link) and the validator's state
    for i, (p, sub) in enumerate(plan.trees):
        dev = device_name(p.num, sub)
        root = ("/" + sub) if sub else "/"
        try:
            ref = fs_ref(card, p.start * SECTOR)
            ents = debugfs_ls(ref, root)
            dirs = [e[4] for e in ents if statmod.S_ISDIR(e[1]) and e[4] not in (".", "..", "lost+found", "spk")]
            has_spk = any(e[4] == "spk" and statmod.S_ISDIR(e[1]) for e in ents)
            links = {}
            for name in ("game", "conagent", "data"):
                if any(e[4] == name and statmod.S_ISLNK(e[1]) for e in ents):
                    links[name] = debugfs_stat(ref, root.rstrip("/") + "/" + name).get("link")
            check("image %d %s root: spk %s, title dir %r, links %r" % (i, dev, "yes" if has_spk else "NO", dirs, links),
                  dirs and has_spk and links.get("game"))
        except Refused as e:
            check("image %d %s root" % (i, dev), False, str(e))
    # every recorded games tree against trees.json (item 93)
    if trees_rec is not None:
        check("%s: not mid-update (dirty %r)" % (TREES_MANIFEST, trees_rec.dirty), not trees_rec.dirty,
              "an update was interrupted; run update again" if trees_rec.dirty else "")
        verify_trees(card, plan, trees_rec, hash_mode, check, touched, hashed)
        if plan.layout == "store":
            verify_store(card, plan, trees_rec, check, hash_mode)
    elif plan.layout == "store":
        check("%s: a store card carries its record" % TREES_MANIFEST, False, "none on the card")
    else:
        print("%s: none (built before item 93; `update` records it)" % TREES_MANIFEST)
    # every games tree's game code version + node board firmware, read off the CARD (item 90):
    # the same table plan and build print, so a finished card can be held to what it claims
    recs = card_identities(card, plan)
    for r in recs:
        print("image %d %s bypass_status: %s (%s)"
              % (r["index"], r["device"], r["bypass"], r["game_path"] or "; ".join(r["notes"])))
    print_version_table(recs)
    # a mismatch is REPORTED here, never a FAIL: a card built with --allow-version-mismatch is a
    # card its owner chose, and verify's job is to say what is on it - build's is to refuse
    alloc = allocated_bytes(card)
    if alloc is not None:
        size = os.path.getsize(card)
        print("allocated %s of %s apparent (%s)" % (_gb(alloc), _gb(size), sparse_word(alloc, size)))
    print("VERIFY %s %s" % (card, "PASS" if ok else "FAIL"))
    return ok


# ============================================================================= inspect
def extract_card_media(ref, out_dir, names, media_json=None):
    """Write the card's media directory (and its media.json when it carries one) into `out_dir`,
    flat - the exact shape selectmedia.py writes and --media-dir reads back, so a loaded card can
    be previewed and re-injected without a rebuild.  -> (names written, names skipped).

    Nothing in `out_dir` is ever deleted (it may be a media set of your own), so give it a
    per-card scratch directory: a file left there by an earlier load is still there afterwards,
    and --media-dir would stage what media.json names, not what the card carries."""
    check_library_path(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    written, skipped = [], []
    for name in names:
        if not MEDIA_NAME_RE.match(name):
            skipped.append(name)                 # never came from this tool; never write it out
            continue
        with open(os.path.join(out_dir, name), "wb") as f:
            f.write(debugfs_cat(ref, MEDIA_DIR + "/" + name))
        written.append(name)
    if media_json is not None:
        with open(os.path.join(out_dir, MEDIA_MANIFEST), "wb") as f:
            f.write(media_json)
        written.append(MEDIA_MANIFEST)
    return written, skipped


def inspect_card(card, media_out=None):
    """Read a finished multi card back: everything a loader needs to fill an editor's fields,
    with no mounts and no writes.  -> the report dict (contract B of "load a card back").

    The menu comes from images.conf, the provenance from build.json, the art/animation SPECS
    from media.json, the file list from the media directory and each image's validator state
    from its games tree.  A card written by an older version carries no JSON sidecars: those
    fields degrade to null with a warning - never an error.  Refused only when the file is not
    a Spike 2 card or carries no selector.  `media_out` also extracts the media directory.
    """
    need_tools("debugfs")
    warnings = []
    path = os.path.abspath(card)
    size = os.path.getsize(path)
    geom = Geometry.from_file(path)
    ref = select_ref(path)
    if not debugfs_exists(ref, SELECT_DIR):
        raise Refused("%s: no %s on its p2 - no boot selector is installed (a stock card, or one "
                      "built without --selector-dir)" % (path, SELECT_DIR))
    ents = [e for e in debugfs_ls(ref, SELECT_DIR) if e[4] not in (".", "..")]
    sizes = {e[4]: e[5] for e in ents}
    isdir = {e[4]: statmod.S_ISDIR(e[1]) for e in ents}
    raw_conf = read_select_file(ref, "images.conf")
    if raw_conf is None:
        raise Refused("%s: %s is on the card but holds no images.conf - there is no menu to read"
                      % (path, SELECT_DIR))
    conf = parse_images_conf(raw_conf)
    build = parse_manifest(read_select_file(ref, BUILD_MANIFEST), BUILD_MANIFEST, warnings)
    media_json = read_select_file(ref, MEDIA_MANIFEST)
    media_man = parse_manifest(media_json, MEDIA_MANIFEST, warnings)
    try:
        trees_rec = read_trees(path, ref)
    except Refused as e:
        trees_rec = None
        warnings.append(str(e))
    if build is None:
        warnings.append("no %s on this card (it predates the sidecar, or another tool wrote it): "
                        "the images' source .raw paths are unknown - re-inject with --primary/"
                        "--extra to record them" % BUILD_MANIFEST)
    if media_man is None and any(any(m) for m in conf["media"]):
        warnings.append("no %s on this card: the art/animation SPECS are unknown (the staged file "
                        "names are still in images.conf)" % MEDIA_MANIFEST)
    plan = None
    try:
        plan = plan_from_card(path)
    except Refused as e:
        warnings.append("the partition table does not read as a multi card (%s); the images below "
                        "come from images.conf alone" % e)
    trees = {device_name(p.num, s): (p, s) for (p, s) in (plan.trees if plan else [])}
    prev = {im["device"]: im for im in ((build or {}).get("images") or [])
            if isinstance(im, dict) and im.get("device")}
    mrows = (media_man or {}).get("images") or []
    images, treerecs = [], []
    for i, (dev, title, subtitle) in enumerate(conf["images"]):
        art, anim, music, confirm = conf["media"][i] if i < len(conf["media"]) else MEDIA_ROW
        b = prev.get(dev) or {}
        m = mrows[i] if i < len(mrows) and isinstance(mrows[i], dict) else {}
        src = b.get("source") or None
        exists = bool(src) and os.path.isfile(src)
        if src and not exists:
            warnings.append("image %d: its source %s is not on this machine - the menu can still "
                            "be edited and re-injected, only a rebuild needs it" % (i, src))
        if dev in trees:
            p, s = trees[dev]
            try:
                tree = read_tree(path, p, s)
            except Exception as e:                        # ...nor an inspect
                tree = _unread_tree(dev, "its games tree could not be read (%s: %s)"
                                    % (type(e).__name__, e))
        else:
            tree = _unread_tree(dev, "images.conf names %s but the card carries no such games "
                                     "tree" % dev)
        for note in tree["notes"]:
            warnings.append("image %d (%s): %s" % (i, dev, note))
        tree["index"] = i
        treerecs.append(tree)
        title_dir = tree["title"]
        state = None if tree["bypass"] == "error" else ("none" if tree["bypass"] == "absent" else tree["bypass"])
        images.append(collections.OrderedDict([
            ("index", i), ("device", dev), ("title", title), ("subtitle", subtitle),
            ("art", art or None), ("anim", anim or None), ("music", music or None),
            # this image's OWN confirm sound; null = it plays the menu-wide one
            ("confirm", confirm or None), ("confirm_source", m.get("confirm_source")),
            ("art_source", m.get("art_source")), ("anim_source", m.get("anim_source")),
            # ...and the music's, which media.json has always recorded and this
            # report used to drop.  A loader that cannot see what a sound was
            # MADE from has to compare a card's file name against a source path
            # and can only conclude "stale", which is how a loaded card's sounds
            # came back as "not rendered" with every one of them right there in
            # the media directory.
            ("music_source", m.get("music_source")),
            ("source", src), ("source_exists", exists),
            # PAD-226: the store name when this image keeps its own high scores, and the custom
            # modes it runs (None = none)
            ("own_scores", (conf.get("scores") or {}).get(i)),
            ("hiscores", (conf.get("hiscores") or {}).get(i)),
            ("modes", card_mode_summary(ref, i)),
            ("title_dir", title_dir), ("bypass", state),
            # what game code this image actually is, read off the card (item 90's version gate);
            # 'built_version' is what build.json recorded when the card was written
            ("version", tree.get("version")), ("version_source", tree.get("version_source")),
            ("sidx", tree.get("sidx")), ("sidx_version", tree.get("sidx_version")),
            ("elf_version", tree.get("elf_version")), ("elf_name", tree.get("elf_name")),
            ("elf_date", tree.get("elf_date")),
            ("node_fw", tree.get("node_fw") or []), ("node_fw_version", tree.get("node_fw_version")),
            ("node_fw_digest", tree.get("node_fw_digest")),
            ("built_version", b.get("version")), ("built_title_dir", b.get("title_dir"))]))
    findings = version_findings(treerecs)
    media = []
    if isdir.get("media"):
        for _ino, _mode, _uid, _gid, name, msize in debugfs_ls(ref, MEDIA_DIR):
            if name not in (".", ".."):
                media.append(collections.OrderedDict([("name", name), ("bytes", msize)]))
        media.sort(key=lambda x: x["name"])
    have = {x["name"] for x in media}
    missing = [n for n in conf_media_names(conf) if n not in have]
    if missing:
        warnings.append("images.conf names %d media file(s) the card does not carry: %s"
                        % (len(missing), ", ".join(missing)))
    sel = collections.OrderedDict([("bytes", sizes.get("codeselect")), ("version", None)])
    if "codeselect" not in sizes:
        warnings.append("no codeselect binary in %s: this card will not show a menu" % SELECT_DIR)
    elif sizes["codeselect"] <= SELECTOR_VERSION_MAX:
        m = SELECTOR_VERSION_RE.search(read_select_file(ref, "codeselect") or b"")
        if m:
            sel["version"] = m.group(1).decode("ascii", "replace")
    out = None
    if media_out:
        written, skipped = extract_card_media(ref, media_out, [x["name"] for x in media], media_json)
        out = collections.OrderedDict([("dir", os.path.abspath(media_out)), ("files", len(written))])
        if skipped:
            warnings.append("%d media file(s) with names this tool never writes were left on the "
                            "card: %s" % (len(skipped), ", ".join(skipped)))
        if media_json is None and os.path.isfile(os.path.join(media_out, MEDIA_MANIFEST)):
            warnings.append("%s already held a %s and this card carries none - it is an EARLIER "
                            "load's, not this card's; use a fresh directory before re-injecting "
                            "from it" % (media_out, MEDIA_MANIFEST))
    parts = [collections.OrderedDict([("num", n), ("type", t), ("start", st), ("count", cnt),
                                      ("bytes", cnt * SECTOR)])
             for (n, t, st, cnt) in ([(x[0], x[1], x[2], x[3]) for x in geom.prim]
                                     + [(5 + i, t, st, cnt) for i, (_e, t, st, cnt) in enumerate(geom.logical)])]
    return collections.OrderedDict([
        ("card", path), ("size", size),
        ("layout", plan.layout if plan else ("multi" if any(":" in d for (d, _t, _s) in conf["images"]) else "parts")),
        ("partitions", parts), ("images", images),
        # what is on every games tree, and whether its source moved since (item 93)
        ("trees", trees_report(path, plan, trees_rec, warnings)),
        ("groups", [collections.OrderedDict([
            ("index", gi), ("title", g["title"]), ("subtitle", g["subtitle"]),
            ("members", list(g["members"])),
            ("keep", bool(g.get("keep"))), ("pos", g.get("pos")),
            ("roll", g.get("roll", ROLL_DEFAULT)),
            ("art", g["media"][0] or None), ("anim", g["media"][1] or None),
            ("music", g["media"][2] or None), ("confirm", g["media"][3] or None)])
            for gi, g in enumerate(conf.get("groups") or [])]),
        ("default_card", conf.get("default_card")),
        ("timeout", conf["timeout"]), ("back_hold", conf.get("back_hold")),
        ("boot_menu", conf.get("boot_menu")), ("flip_guard", conf.get("flip_guard")),
        ("menu_rows", bool(conf.get("menu_rows"))), ("default", conf["default"]),
        # the TEST CARD entry: the build record had it, this report did not, so a loaded card came back with
        # the Multi-boot tab's Test card box unticked and its update in place took the entry off (Simon,
        # 2026-12-04: "Fix the test card box bug")
        ("test_entry", bool(conf.get("test_entry"))),
        ("volume", conf["volume"]), ("machine_volume", conf.get("machine_volume")),
        ("edition", conf.get("edition")),
        ("mixer_volume", conf["mixer_volume"]),
        ("backdrop", conf.get("backdrop")), ("soundtrack", conf.get("soundtrack")),
        ("backdrop_source", (media_man or {}).get("backdrop_source")),
        ("soundtrack_source", (media_man or {}).get("soundtrack_source")),
        ("sound_move", conf["sound_move"]), ("sound_confirm", conf["sound_confirm"]),
        # The SPECS those two were rendered from (media.json's, not the conf's -
        # the conf only knows the file name that landed).  Same reason as
        # music_source above: without them a load cannot tell a sound that is
        # already right from one that needs re-rendering.
        ("sound_move_source", (media_man or {}).get("sound_move_source")),
        ("sound_confirm_source", (media_man or {}).get("sound_confirm_source")),
        ("font", conf["font"]), ("media_dir", conf["media_dir"]),
        ("debug_log", conf.get("debug_log")),
        # null = the card never set one (the selector's own line is drawn); "" = the
        # card asked for no heading at all
        ("heading", conf.get("heading")),
        # null = the card never set one, which the selector draws as 'uniform'
        ("text_size", conf.get("text_size")),
        # null = the card never set it either: the counter line is drawn, and the
        # countdown starts with the selector's own word (PAD-190).  "" on the word is
        # the card asking for no word in front of the title at all
        ("counter", conf.get("counter")),
        ("countdown_word", conf.get("countdown_word")),
        # PAD-307: null = the card never said, and it has the SETTINGS card whenever an
        # image can be adjusted; "off" = the owner left it out.  ...and which images can
        ("settings", conf.get("settings")),
        # PAD-1279: the test pictures, each with the source media.json says it was made from
        ("tests", [collections.OrderedDict([
            ("file", test_parts(t)[0]), ("label", test_parts(t)[1]), ("kind", test_parts(t)[2]),
            ("source", next((m.get("source") for m in ((media_man or {}).get("tests") or [])
                             if isinstance(m, dict) and m.get("file") == test_parts(t)[0]), None))])
            for t in (conf.get("tests") or [])]),
        ("colours", {str(k): v for k, v in sorted((conf.get("colours") or {}).items())}),
        # null = the card never set one, and the selector draws its own instructions
        # line (the one that follows the buttons); "" = the card asked for no line
        ("footer", conf.get("footer")),
        ("theme", conf.get("theme")), ("colors", dict(conf.get("colors") or {})),
        ("media", media), ("media_out", out),
        ("has_media_json", media_json is not None), ("has_build_json", build is not None),
        ("build", None if build is None else collections.OrderedDict(
            [(k, build.get(k)) for k in ("tool", "version", "written")])),
        # the version gate's answers, ready-made sentences so a GUI shows them without
        # re-deriving anything (null when the images agree)
        ("title_mismatch", findings["title_mismatch"]),
        ("version_mismatch", findings["version_mismatch"]),
        ("node_fw_mismatch", findings["node_fw_mismatch"]),
        ("unknown_version", findings["unknown_version"]),
        ("selector", sel), ("warnings", warnings)])


def print_inspect(rep):
    """The human table `inspect` prints without --json."""
    print("card       %s" % rep["card"])
    print("size       %s (%d bytes)" % (_gb(rep["size"]), rep["size"]))
    print("layout     %s" % rep["layout"])
    print("table      %s" % ", ".join("p%d %s %s" % (p["num"], "0x%02x" % p["type"], _gb(p["bytes"]))
                                      for p in rep["partitions"]))
    sel = rep["selector"]
    print("selector   codeselect %s, %s; build.json %s, media.json %s"
          % (sel["version"] or "(version unknown)",
             "%d bytes" % sel["bytes"] if sel["bytes"] else "MISSING",
             "yes" if rep["has_build_json"] else "no", "yes" if rep["has_media_json"] else "no"))
    if rep.get("build"):
        print("built      %s by %s %s" % (rep["build"].get("written"), rep["build"].get("tool"),
                                          rep["build"].get("version")))
    print("menu       default=%s timeout=%s volume=%s mixer_volume=%s sound_move=%s sound_confirm=%s font=%s log=%s%s"
          % (rep["default"], rep["timeout"], rep["volume"], rep["mixer_volume"],
             rep["sound_move"], rep["sound_confirm"], rep["font"], rep.get("debug_log") or "off",
             ("" if rep.get("back_hold") is None else " back_hold=%s" % rep["back_hold"])
             + ("" if rep.get("boot_menu") is None else " boot_menu=%s" % rep["boot_menu"])
             + ("" if rep.get("flip_guard") is None else " flip_guard=%s" % rep["flip_guard"])))
    head = rep.get("heading")
    print("heading    %s" % ("(the selector's own SELECT GAME CODE)" if head is None
                             else "(none - the top of the menu is bare)" if not head
                             else repr(head)))
    colors = "".join(" color_%s=%s" % kv for kv in sorted((rep.get("colors") or {}).items()))
    print("theme      %s%s" % (rep.get("theme") or "(the selector's default)", colors))
    ts = rep.get("text_size")
    print("text size  %s" % ("(the selector's default: one size for every card)" if ts is None
                             else "uniform - one size for every card" if ts == TEXT_SIZE_DEFAULT
                             else "per-card - each card fits its own title"))
    cnt = rep.get("counter")
    word = rep.get("countdown_word")
    foot = rep.get("footer")
    print("instructions  %s"
          % ("(the selector's own, following the buttons the machine has)" if foot is None
             else "(none - no line naming the buttons)" if not foot else repr(foot)))
    print("under the cards  counter %s, countdown %s"
          % ("(the selector's default: drawn)" if cnt is None
             else "drawn" if cnt == COUNTER_DEFAULT else "hidden",
             "(the selector's own %r)" % DEF_COUNTDOWN_WORD if word is None
             else "'<title> in N s' - no word in front of the title" if not word
             else "%r + the title and the seconds" % word))
    # WHAT THE PLAYER ACTUALLY SCROLLS THROUGH (item 106), before the per-image detail:
    # a card that shows five images as three cards is not obvious from the image list,
    # and "which of these do I see" is the first question a group raises.
    for g in rep.get("groups") or []:
        print("group %d    %r / %r  members %d-%d%s"
              % (g["index"], g["title"], g["subtitle"], g["members"][0], g["members"][-1],
                 "  (its games keep their own cards too)" if g.get("keep") else ""))
        print("           art=%s anim=%s music=%s confirm=%s"
              % (g["art"], g["anim"], g["music"], g["confirm"] or "(the menu's)"))
        print("           one card; it boots a different member every power-up")
        if not g.get("keep"):
            print("           its games have no cards of their own")
    for im in rep["images"]:
        gi = next((g["index"] for g in (rep.get("groups") or []) if im["index"] in g["members"]), None)
        print("image %d    %s  %r / %r%s" % (im["index"], im["device"], im["title"], im["subtitle"],
                                            "" if gi is None else "  (in group %d)" % gi))
        print("           art=%s anim=%s music=%s confirm=%s"
              % (im["art"], im["anim"], im["music"],
                 im["confirm"] or "(the menu's)"))
        if im["art_source"] or im["anim_source"] or im["confirm_source"]:
            print("           art_source=%s anim_source=%s confirm_source=%s"
                  % (im["art_source"], im["anim_source"], im["confirm_source"]))
        print("           source=%s%s" % (im["source"], "" if im["source"] is None else
                                          (" (on this machine)" if im["source_exists"] else " (MISSING here)")))
        print("           title dir=%s  validator=%s" % (im["title_dir"], im["bypass"]))
        print("           game code=%s (%s; sidx=%s, ELF=%s %s)  node firmware=%s (%d hex)"
              % (im["version"] or "UNKNOWN", im["version_source"] or "-", im["sidx_version"],
                 im["elf_version"], im["elf_date"], im["node_fw_version"] or "-", len(im["node_fw"])))
        if im["built_version"] and im["built_version"] != im["version"]:
            print("           BUILT FROM %s per build.json - the tree on this card says %s"
                  % (im["built_version"], im["version"]))
    for key in ("version_mismatch", "node_fw_mismatch", "unknown_version"):
        if rep.get(key):
            print("VERSION WARNING: %s" % rep[key])
    tr = rep.get("trees")
    if tr:
        print("trees      recorded %s; %s free for updates; synced %s%s"
              % (tr["written"], _gb(tr["free_bytes"] or 0),
                 ",".join("p%d" % n for n in tr["synced"]) or "none",
                 ("; DIRTY %s - an update was interrupted" % tr["dirty"]) if tr["dirty"] else ""))
        for im in tr["images"]:
            print("           image %d: %d files, %s%s" % (
                im["index"], im["files"], _gb(im["tree_bytes"]),
                {True: " - SOURCE CHANGED on disk since the card was written",
                 False: " - source unchanged", None: " - source not on this machine"}[im["source_changed"]]))
    else:
        print("trees      not recorded (built before item 93; `update` records it)")
    print("media      %d file(s), %d KB of the %d KB budget"
          % (len(rep["media"]), sum(m["bytes"] for m in rep["media"]) >> 10, MEDIA_BUDGET >> 10))
    for m in rep["media"]:
        print("           %-28s %d bytes" % (m["name"], m["bytes"]))
    if rep.get("media_out"):
        print("extracted  %d file(s) into %s" % (rep["media_out"]["files"], rep["media_out"]["dir"]))
    for w in rep["warnings"]:
        print("WARNING: %s" % w)


def check_stock(path):
    """Regenerate the stock card's own table with this writer and compare bytes."""
    plan = make_plan(path, [])
    P = plan.primary_geom
    m = mbr_sector(plan)
    ok = True
    print("MBR entries 0x1be..0x1ff regenerated == stock: %s" % (m[0x1BE:] == P.mbr[0x1BE:]))
    if m[0x1BE:] != P.mbr[0x1BE:]:
        ok = False
        print("  want", P.mbr[0x1BE:].hex())
        print("  got ", m[0x1BE:].hex())
    for i, p in enumerate(plan.logs):
        e = ebr_sector(plan, i)
        raw = P.ebr_raw.get(p.ebr)
        print("EBR @%d regenerated == stock: %s" % (p.ebr, e == raw))
        if e != raw:
            ok = False
            print("  want", (raw or b"").hex())
            print("  got ", e.hex())
    print("stock image sectors %d, plan total %d (%s)" % (P.sectors, plan.total, "OK" if P.sectors == plan.total else "DIFFERENT"))
    for w in P.shape_issues():
        print("WARNING: " + w)
    return ok and P.sectors == plan.total


# ============================================================================= synthetic cards
SYNTH_PARTS = {1: (0x0C, 8192, 2048), 2: (0x83, 10240, 2048), 3: (0x83, 12288, 2046)}
SYNTH_EXT = 14336
SYNTH_LOGS = [(5, 0x83, 16384, 2046), (6, 0x83, 18432, 2046)]
# (built by concatenation: the anchor's trailing space must never sit at a physical line end,
#  where an editor would strip it)
SYNTH_GAME = ("#!/bin/sh\n"
              "# synthetic stand-in for Stern's /etc/init.d/game (mkmulticard selftest)\n"
              "GAMES_PATH=/games\n\n"
              "echo \"checking network bridge code version...\"\n\n"
              + PKILL_LINE + "\n\n"
              + IF_LINE + "\n"
              "\techo \"starting application...\"\n"
              "fi\n")


def _mkext(path, kib, files, links=()):
    """A 1 KiB-block ext4 image holding `files` {card path: bytes} (parents created) and symlinks."""
    with open(path, "wb") as f:
        f.truncate(kib * 1024)
    subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-b", "1024", path, str(kib)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cmds, made = [], set()
    stage = tempfile.mkdtemp(prefix="mkmulticard.synth.")
    for k, (cardpath, data) in enumerate(files.items()):
        parts = cardpath.strip("/").split("/")
        for d in range(1, len(parts)):
            dp = "/" + "/".join(parts[:d])
            if dp not in made:
                made.add(dp)
                cmds.append("mkdir " + dp)
        sp = os.path.join(stage, "f%d" % k)
        with open(sp, "wb") as f:
            f.write(data)
        os.chmod(sp, 0o755)
        cmds.append("write %s %s" % (dq(sp), dq(cardpath)))
    for name, target in links:
        cmds.append("symlink %s %s" % (name, target))
    try:
        debugfs_write_script(path, cmds)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def make_synthetic_card(path, tag, seed, with_fs=False, title=None, version=None, node_fw=None, p2_files=None):
    """A stock-shaped card, 10 MiB: p1@8192x2048 p2@10240x2048 p3@12288x2046 ext@14336 p5@16384x2046
    EBR2@18430 p6@18432x2046.  with_fs=False: random payloads (pure python, for the tests);
    with_fs=True: real ext4 with a stand-in game script in p2 and a title dir + game link in p3.

    `title` names the games tree's title directory (default '<tag>_title').  `version` ('1_59_0')
    and `node_fw` ('1_33_0') give that tree a real GAME CODE VERSION to read: the /spk/index
    manifest is named '<title>-<version>.sidx', the title directory gets '<node>-<fw>.hex' node
    firmware files, and its `game` becomes a :func:`synth_game_elf` carrying the same version.
    Without them the tree keeps the older shape (an unversioned .sidx, a text `game`) - which is
    itself worth a card: it is what "this tree's version is UNKNOWN" looks like."""
    import random
    rnd = random.Random(seed)
    d = os.path.dirname(os.path.abspath(path))
    ebrs = [SYNTH_EXT, SYNTH_LOGS[0][2] + SYNTH_LOGS[0][3]]
    assert align_up(ebrs[1] + 1) == SYNTH_LOGS[1][2]
    prev_end = SYNTH_LOGS[1][2] + SYNTH_LOGS[1][3] - 1
    ext_count = prev_end + 1 - SYNTH_EXT
    total = prev_end + 1 + TAIL
    payload = {}

    def blob(n):
        return rnd.getrandbits(n * 8).to_bytes(n, "little")

    for n, (t, st, cnt) in SYNTH_PARTS.items():
        payload[n] = None
    for n, t, st, cnt in SYNTH_LOGS:
        payload[n] = None
    for n in payload:
        cnt = SYNTH_PARTS[n][2] if n in SYNTH_PARTS else [l for l in SYNTH_LOGS if l[0] == n][0][3]
        if with_fs and n != 1:
            p = os.path.join(d, "%s_p%d.ext4" % (tag, n))
            if n == 2:
                files2 = {"/etc/init.d/game": SYNTH_GAME.encode(), "/usr/local/README": b"synthetic\n"}
                files2.update(p2_files or {})         # PAD-226: a rootfs carrying modes, a game_monitor
                _mkext(p, cnt * SECTOR // 1024, files2)
            elif n == 3:
                # a stock games root in miniature: spk/, the title dir (game, conagent, data/),
                # and the three symlinks the machine boots through
                td = title or ("%s_title" % tag)
                files = {"/%s/game" % td: (synth_game_elf(td, version_text(version) or "1.59.0",
                                                          model="%s MODEL" % tag)
                                           if version else ("%s p3 game\n" % tag).encode()),
                         "/%s/conagent" % td: ("%s p3 conagent\n" % tag).encode(),
                         "/%s/data/marker" % td: ("%s p3 data\n" % tag).encode(),
                         "/spk/index/%s%s.sidx" % (td, "-" + version if version else ""): b"not a manifest\n"}
                for node in ("pinnode-LPC1313", "coil4node-LPC1313", "lcdnode-LPC1113_302"):
                    if node_fw:
                        files["/%s/%s-%s.hex" % (td, node, node_fw)] = (":00000001FF\n").encode()
                _mkext(p, cnt * SECTOR // 1024, files,
                       links=[("/game", "%s/game" % td), ("/conagent", "%s/conagent" % td),
                              ("/data", "%s/data" % td)])
            else:
                _mkext(p, cnt * SECTOR // 1024, {"/MARKER": ("%s p%d\n" % (tag, n)).encode()})
            with open(p, "rb") as f:
                payload[n] = f.read()
        else:
            payload[n] = blob(cnt * SECTOR)
    boot = bytearray(SECTOR)
    boot[:0x4C] = blob(0x4C)                                # fake bootstrap
    boot[0x1B8:0x1BC] = struct.pack("<I", seed & 0xffffffff)  # disk id
    boot[0x1BE:0x1FE] = b"".join([entry(*SYNTH_PARTS[1]), entry(*SYNTH_PARTS[2]), entry(*SYNTH_PARTS[3]),
                                  entry(0x0F, SYNTH_EXT, ext_count)])
    boot[510:512] = b"\x55\xaa"
    with open(path, "wb") as o:
        o.truncate(total * SECTOR)
    with open(path, "r+b") as o:
        o.seek(0)
        o.write(bytes(boot))
        o.seek(2 * SECTOR)
        o.write(blob(654 * SECTOR))                         # fake u-boot at sectors 2..655
        for n, (t, st, cnt) in SYNTH_PARTS.items():
            o.seek(st * SECTOR)
            o.write(payload[n])
        for i, (n, t, st, cnt) in enumerate(SYNTH_LOGS):
            eb = bytearray(SECTOR)
            eb[0x1BE:0x1CE] = entry(t, st - ebrs[i], cnt, chs_base=ebrs[i])
            if i + 1 < len(SYNTH_LOGS):
                _nn, _nt, nst, ncnt = SYNTH_LOGS[i + 1]
                eb[0x1CE:0x1DE] = entry(0x05, ebrs[i + 1] - SYNTH_EXT, nst + ncnt - ebrs[i + 1], chs_base=SYNTH_EXT)
            eb[510:512] = b"\x55\xaa"
            o.seek(ebrs[i] * SECTOR)
            o.write(bytes(eb))
            o.seek(st * SECTOR)
            o.write(payload[n])
    return path


def synth_game_elf(title_dir="turtles_pro", version="1.59.0", model="TMNT PRO", code="TMT",
                   date="AUGUST 25, 2019", extra_names=(), with_title=True, hi=0, grown=False):
    """A tiny 32-bit little-endian ARM ELF carrying ONE build-identity record, exactly the shape
    :func:`game_identity` reads off a real card: a .rodata segment of C strings and a .data
    segment holding [code][model...][date][title dir] pointers followed by the uint16 version.

    with_title=False builds the godzilla shape (no title-directory pointer in the record); `hi`
    puts junk in the version word's high half (the james_bond shape, where the version really is
    a uint16 and the word above it is another field).  grown=True adds the read-only segment
    the app's grow appends (a color profile's shaders), its header AFTER the data segment's.
    Pure python - no card, no WSL."""
    major, minor = (int(x) for x in version.split(".")[:2])
    names = [code, model] + list(extra_names) + [date] + ([title_dir] if with_title else [])
    ro, offs = bytearray(), []
    for s in names:
        offs.append(len(ro))
        ro += s.encode("ascii") + b"\x00"
        ro += b"\x00" * (-len(ro) % 4)
    ehsize, phentsize, shentsize = 0x34, 32, 40
    text = b"\x00" * 16                                # empty enough that no locator matches it
    nph = 3 if grown else 2
    text_off = ehsize + nph * phentsize
    ro_off = text_off + len(text)
    ro_va = 0x8000 + ro_off
    data = bytearray(b"\x00" * 16)                     # a run of non-pointers before the record
    for o in offs:
        data += struct.pack("<I", ro_va + o)
    data += struct.pack("<HH", (major << 8) | minor, hi)
    data += b"\x00" * 32
    data_off = ro_off + len(ro)
    data_va = 0x100000 + data_off
    shstr = b"\x00.text\x00.shstrtab\x00"
    shstr_off = data_off + len(data)
    sh_off = shstr_off + len(shstr)
    elf = bytearray(b"\x7fELF\x01\x01\x01" + b"\x00" * 9)
    elf += struct.pack("<HHIIIIIHHHHHH", 2, 40, 1, ro_va, ehsize, sh_off, 0,
                       ehsize, phentsize, nph, shentsize, 3, 2)
    for off, va, blob in ((ro_off, ro_va, ro), (data_off, data_va, data)):
        elf += struct.pack("<IIIIIIII", 1, off, va, va, len(blob), len(blob), 6, 4)
    ext_off = sh_off + 3 * shentsize
    if grown:
        elf += struct.pack("<IIIIIIII", 1, ext_off, 0x200000, 0x200000, 16, 16, 4, 4)
    elf += text + ro + data + shstr
    elf += struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)                       # SHT_NULL
    elf += struct.pack("<10I", 1, 1, 6, 0x8000, text_off, len(text), 0, 0, 4, 0)    # .text
    elf += struct.pack("<10I", 7, 3, 0, 0, shstr_off, len(shstr), 0, 0, 1, 0)       # .shstrtab
    if grown:
        elf += b"\x00" * 16                                                        # its bytes
    return bytes(elf)


def synth_png(path, w=4, h=3, rgb=(0xC0, 0x30, 0x40)):
    """A tiny valid RGB PNG (zlib only)."""
    import zlib
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t, b):
        return struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b) & 0xffffffff)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(data)
    return data


def synth_gif(path, w=4, h=3, frames=2):
    """A tiny valid animated GIF (2-colour global table, one uncompressed-ish LZW image per frame)."""
    out = bytearray(b"GIF89a" + struct.pack("<HH", w, h) + bytes([0x80, 0, 0]) + b"\x00\x00\x00\xff\xff\xff")
    out += b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"                       # loop for ever
    for i in range(frames):
        out += b"\x21\xf9\x04\x00\x0a\x00\x00\x00"                                # GCE: 100 ms
        out += b"\x2c" + struct.pack("<HHHH", 0, 0, w, h) + b"\x00"               # image descriptor
        # LZW min code size 2: codes clear=4, end=5, 3 bits wide.  A clear before EVERY pixel
        # keeps the decoder's table empty, so the width never grows and each pixel is one
        # 3-bit literal (0 or 1).
        pix = [(x + i) & 1 for x in range(w * h)]
        bits, nb, cur = [], 0, 0
        codes = []
        for p in pix:
            codes += [4, p]
        codes.append(5)
        width = 3
        for c in codes:
            cur |= c << nb
            nb += width
            while nb >= 8:
                bits.append(cur & 0xff)
                cur >>= 8
                nb -= 8
        if nb:
            bits.append(cur & 0xff)
        out += b"\x02"                                                            # LZW minimum code size
        for k in range(0, len(bits), 255):                                        # <= 255-byte sub-blocks
            blk = bits[k:k + 255]
            out += bytes([len(blk)]) + bytes(blk)
        out += b"\x00"
    out += b"\x3b"
    with open(path, "wb") as f:
        f.write(out)
    return bytes(out)


def synth_wav(path, rate=WAV_RATE, ch=2, secs=0.05, bits=16):
    """A short RIFF pcm WAV of silence (the header is what the checks read)."""
    n = int(rate * secs)
    data = bytes(n * ch * (bits // 8))
    fmt = struct.pack("<HHIIHH", 1, ch, rate, rate * ch * bits // 8, ch * bits // 8, bits)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(data)) + data
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", len(body)) + body)
    return path


def synth_media_dir(d, n_images):
    """A media directory with media.json for `n_images` images: art for every image, an anim
    and a music for image 1, the two sounds.  -> path."""
    os.makedirs(d, exist_ok=True)
    imgs = []
    for i in range(n_images):
        synth_png(os.path.join(d, "art%d.png" % i))
        imgs.append({"art": "art%d.png" % i, "anim": None, "music": None})
    if n_images > 1:
        synth_gif(os.path.join(d, "anim1.gif"))
        synth_wav(os.path.join(d, "music1.wav"))
        # image 1 gets a confirm sound of its OWN, so the 7-field line, the staging of
        # confirm1.wav and the fallback for the images without one are all exercised
        synth_wav(os.path.join(d, "confirm1.wav"))
        imgs[1]["anim"], imgs[1]["music"] = "anim1.gif", "music1.wav"
        imgs[1]["confirm"] = "confirm1.wav"
    synth_wav(os.path.join(d, "move.wav"), ch=1)
    synth_wav(os.path.join(d, "confirm.wav"))
    synth_wav(os.path.join(d, "wrong_rate.wav"), rate=48000)                # unreferenced, must NOT be staged
    with open(os.path.join(d, MEDIA_MANIFEST), "w", encoding="utf-8") as f:
        json.dump({"images": imgs, "sound_move": "move.wav", "sound_confirm": "confirm.wav", "volume": 40}, f, indent=1)
    return d


class Checks:
    """``ok &= <expression>`` - or ``ok &= <expression>, <diagnostic>`` - that SAYS
    WHICH EXPRESSION FAILED.

    The selftest is one long chain of `ok &=`, and a False in the middle of
    it used to print nothing at all: the run just ended in FAIL, and the
    only way to find the check was to swap older copies of this file in and
    bisect.  That happened, once, and one line of output would have saved
    it - so this stands in for the plain bool and names the line."""

    def __init__(self):
        self.ok = True
        self.failed = []

    def __iand__(self, value):
        # ok &= <check>, <diagnostic> is an augmented assignment, so Python builds a
        # TUPLE out of the two - and a 2-tuple is always truthy.  Eleven checks in this
        # file were written that way and every one of them was a no-op that could never
        # fail (found 2026-09-10, when a new one passed over a card built the wrong way).
        # The intent is unambiguous, so it is honoured rather than banned: the first item
        # is the check and the second is printed when it fails.
        why = None
        if isinstance(value, tuple) and len(value) == 2:
            value, why = value
        if not value:
            # the CALLER's frame, file and line together: a name taken from
            # this module and a line taken from the caller would point at a
            # line that is not the check
            frame = sys._getframe(1)
            line = frame.f_lineno
            print("    CHECK FAILED at %s:%d%s"
                  % (os.path.basename(frame.f_code.co_filename), line,
                     "" if why is None else "  %r" % (why,)))
            self.failed.append(line)
            self.ok = False
        return self

    def __bool__(self):
        return self.ok


def selftest(d, selector_file=None):
    """PART 1 (parts layout): synthetic A+B+C -> 3-image card with injection + media -> verify ->
    inject again with the media dir present (idempotence) -> verify -> a byte of p2 flipped
    outside the injected files -> verify FAILS on the sidecar -> put back.  Three images on
    purpose (p7 AND p8): the layout arithmetic is exercised past the hardware limit; the plan
    printout says p8 is unreachable, and the build here is what --allow-unreachable would do.
    PART 2 (multi layout): the same three sources as a p3 + p7{img1,img2} card: parse-back of
    the devices, the symlinks and ownership of p7/img1 by debugfs ls, e2fsck, the bypass
    subcommand on trees whose game is not an ELF ('none on this build'), verify PASS.
    The staging directory has a SPACE in its name so the debugfs quoting is exercised."""
    need_tools("debugfs", "e2fsck", "mke2fs", "sfdisk", "fdisk")
    d = os.path.join(d, "self test")
    os.makedirs(d, exist_ok=True)
    A = make_synthetic_card(os.path.join(d, "A.img"), "A", 0x0A0A0A0A, with_fs=True)
    B = make_synthetic_card(os.path.join(d, "B.img"), "B", 0x0B0B0B0B, with_fs=True)
    C = make_synthetic_card(os.path.join(d, "C.img"), "C", 0x0C0C0C0C, with_fs=True)
    sel = os.path.join(d, "seldir")
    os.makedirs(sel, exist_ok=True)
    with open(os.path.join(sel, "codeselect"), "wb") as f:
        # the stand-in carries a VERSION STRING, because the group gate (item 106) reads
        # one off this file before it will write a group= line beside it; a fake with no
        # version is exactly what that gate is meant to refuse, and part 8 covers that too
        f.write(open(selector_file, "rb").read() if selector_file
                else b"#!/bin/sh\n# codeselect 3.0 (selftest stand-in)\necho '[select] chose 0 selftest'\n")
    with open(os.path.join(sel, "select.sh"), "w", newline="\n") as f:
        f.write("#!/bin/sh\n# selftest placeholder\nexit 0\n")
    media = synth_media_dir(os.path.join(d, "media dir"), 3)
    out = os.path.join(d, "multi.img")
    if os.path.exists(out):
        os.unlink(out)
    drop_stale_sidecars(out, keep=())
    plan = make_plan(A, [B, C], layout="parts")
    print("== plan (parts)")
    print_plan(plan)
    ok = Checks()
    ok &= plan.unreachable_note() == "p8 unreachable on the machine"
    try:
        check_reachable(plan)
        print("SELFTEST: check_reachable accepted a p8 image")
        ok &= False
    except Refused as e:
        print("refused without --allow-unreachable, as it should be: %s" % str(e).splitlines()[0])
    check_reachable(plan, allow=True)
    print("== build (parts)")
    build_image(plan, out)
    ms = plan_media(media, 3)
    ok &= list(ms["files"]) == ["art0.png", "art1.png", "anim1.gif", "music1.wav", "confirm1.wav",
                                "art2.png", "move.wav", "confirm.wav"]
    ok &= ms["rows"][1][3] == "confirm1.wav" and ms["rows"][0][3] == ""
    ok &= "wrong_rate.wav" not in ms["files"] and ms["volume"] == 40
    conf = render_images_conf(plan.devices(), ["A stock", "B", "C"], ["synthetic", "", "third"], 1, 7, None,
                              ms["rows"], ms["sound_move"], ms["sound_confirm"], ms["volume"],
                              theme="custom", colors={"frame_hl": "00ff00", "background": "#102030"})
    mans = selector_manifests(plan, conf, media, [A, B, C])
    inject_card(out, sel, conf, workdir=d, media_files=ms["files"], manifests=mans)
    print("== verify")
    ok &= verify_card(out, plan, sel, media)
    print("== inject again with the media directory present (idempotence)")
    inject_card(out, sel, conf, workdir=d, media_files=ms["files"], manifests=mans)
    ok &= verify_card(out, plan, sel, media)
    print("== inject without media: the media directory, media.json and the conf's media fields are carried through")
    ref0 = select_ref(out)
    old_build = parse_manifest(read_select_file(ref0, BUILD_MANIFEST), BUILD_MANIFEST)
    old_media = read_select_file(ref0, MEDIA_MANIFEST)
    carried = conf_for_plan(plan, argparse.Namespace(), existing=card_conf(out, ref0))
    inject_card(out, sel, carried, workdir=d,
                manifests=selector_manifests(plan, carried, None, None, old_build, old_media))
    ok &= verify_card(out, plan, sel, media)
    ref0 = select_ref(out)
    now = parse_manifest(read_select_file(ref0, BUILD_MANIFEST), BUILD_MANIFEST)
    ok &= [im["source"] for im in now["images"]] == [os.path.abspath(x) for x in (A, B, C)]
    ok &= read_select_file(ref0, MEDIA_MANIFEST) == old_media
    print("provenance carried through an inject with no sources: %s"
          % ", ".join(os.path.basename(im["source"] or "?") for im in now["images"]))
    print("== p2 corrupted outside the injected files: verify must FAIL on the sidecar")
    p2off, p2len = p2_range(out)
    spot = p2off + p2len - 3 * 1024            # the last blocks of a 1 MiB ext4: free, so e2fsck stays clean
    with open(out, "r+b") as f:
        f.seek(spot)
        was = f.read(1)
        f.seek(spot)
        f.write(bytes([was[0] ^ 0xff]))
    want, got = check_p2_sidecar(out)
    ok &= want is not None and want != got
    ok &= not verify_card(out, plan, sel)
    with open(out, "r+b") as f:
        f.seek(spot)
        f.write(was)
    want, got = check_p2_sidecar(out)
    ok &= want == got
    print("== p2 put back: verify PASS again")
    ok &= verify_card(out, plan, sel)
    ref = fs_ref(out, plan.prims[1].start * SECTOR)
    back = parse_images_conf(debugfs_cat(ref, SELECT_DIR + "/images.conf"))
    ok &= back["theme"] == "custom" and back["colors"] == {"background": "102030", "frame_hl": "00ff00"}
    ok &= back["images"] == [("/dev/mmcblk0p3", "A stock", "synthetic"), ("/dev/mmcblk0p7", "B", ""), ("/dev/mmcblk0p8", "C", "third")]
    ok &= back["media"] == [("art0.png", "", "", ""),
                            ("art1.png", "anim1.gif", "music1.wav", "confirm1.wav"),
                            ("art2.png", "", "", "")]
    # the seventh field survived the write and the read back: image 1 plays its OWN sound
    ok &= "|art1.png|anim1.gif|music1.wav|confirm1.wav" in conf
    ok &= back["default"] == 1 and back["timeout"] == 7 and back["volume"] == 40
    ok &= (back["sound_move"], back["sound_confirm"], back["media_dir"]) == ("move.wav", "confirm.wav", MEDIA_DIR)
    names = sorted(e[4] for e in debugfs_ls(ref, MEDIA_DIR) if e[4] not in (".", ".."))
    ok &= names == sorted(ms["files"])
    print("media on the card: %s" % ", ".join(names))
    print("== inspect (the card read back) + --media-out")
    mout = os.path.join(d, "loaded media")
    rep = inspect_card(out, mout)
    print_inspect(rep)
    ok &= rep["has_build_json"] and rep["has_media_json"] and rep["layout"] == "parts"
    ok &= [im["device"] for im in rep["images"]] == plan.devices()
    ok &= [im["title"] for im in rep["images"]] == ["A stock", "B", "C"]
    ok &= [im["source"] for im in rep["images"]] == [os.path.abspath(x) for x in (A, B, C)]
    ok &= [im["source_exists"] for im in rep["images"]] == [True, True, True]
    ok &= (rep["default"], rep["timeout"], rep["volume"]) == (1, 7, 40)
    ok &= sorted(m["name"] for m in rep["media"]) == names
    ok &= sorted(os.listdir(mout)) == sorted(names + [MEDIA_MANIFEST])
    # the extracted directory is a --media-dir again: the round trip a GUI reload needs
    ok &= list(plan_media(mout, 3)["files"]) == list(ms["files"])
    for n in (7, 8):
        _t, st, _c = Geometry.from_file(out).part(n)
        link = debugfs_stat(fs_ref(out, st * SECTOR), "/game").get("link")     # a fast symlink has no blocks to cat
        marker = debugfs_cat(fs_ref(out, st * SECTOR), "/" + (link or "game")).decode().strip()
        print("p%d /game -> %r -> %r" % (n, link, marker))
        ok &= marker == ("%s p3 game" % ("B" if n == 7 else "C"))
    print("== a media set that names a missing file / a 48 kHz WAV is refused before anything is written")
    bad = synth_media_dir(os.path.join(d, "bad media"), 3)
    with open(os.path.join(bad, MEDIA_MANIFEST), "w", encoding="utf-8") as f:
        json.dump({"images": [{"art": "art0.png"}, {"art": "nope.png"}, {}], "sound_move": "move.wav"}, f)
    for want_msg, man in (("does not exist", None),
                          ("48000 Hz", {"images": [{}, {}, {}], "sound_move": "wrong_rate.wav"}),
                          ("plain media file name", {"images": [{"art": "../x.png"}, {}, {}]}),
                          ("lists 2 images", {"images": [{}, {}]})):
        if man is not None:
            with open(os.path.join(bad, MEDIA_MANIFEST), "w", encoding="utf-8") as f:
                json.dump(man, f)
        try:
            plan_media(bad, 3)
            print("SELFTEST: a bad media set was accepted (%s)" % want_msg)
            ok &= False
        except Refused as e:
            print("refused: %s" % e)
            ok &= want_msg in str(e)
    print("SELFTEST part 1 (parts layout)", "PASS" if ok else "FAIL")

    # ---------------------------------------------------------------- part 2: the multi layout
    print("== plan (multi)")
    out2 = os.path.join(d, "multi3.img")
    if os.path.exists(out2):
        os.unlink(out2)
    drop_stale_sidecars(out2, keep=())
    plan2 = make_plan(A, [B, C], layout="auto")
    ok &= plan2.layout == "multi" and plan2.multi_subdirs == ["img1", "img2"]
    ok &= plan2.devices() == ["/dev/mmcblk0p3", "/dev/mmcblk0p7:img1", "/dev/mmcblk0p7:img2"]
    ok &= [p.num for p in plan2.logs] == [5, 6, 7] and plan2.unreachable() == []
    print_plan(plan2)
    print("== build (multi)")
    p7img, tmp = build_multi_partition(plan2, workdir=d)
    try:
        plan2 = plan2.with_multi_src(p7img)
        build_image(plan2, out2)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    say("p7 md5 %s recorded in %s" % (write_part_sidecar(out2, 7), sidecar_path(out2, 7)))
    conf2 = conf_for_plan(plan2, argparse.Namespace(titles="A stock;B;C", subtitles="synthetic;;third", timeout=9))
    inject_card(out2, sel, conf2, workdir=d, manifests=selector_manifests(plan2, conf2, None, [A, B, C]))
    print("== the card reads back as a multi card")
    back2 = plan_from_card(out2)
    ok &= back2.layout == "multi" and back2.devices() == plan2.devices() and back2.table() == plan2.table()
    for sub, tag in (("img1", "B"), ("img2", "C")):
        _t, st, _c = Geometry.from_file(out2).part(7)
        ref7 = fs_ref(out2, st * SECTOR)
        ents = {e[4]: e for e in debugfs_ls(ref7, "/" + sub)}
        print("p7/%s: %s" % (sub, ", ".join("%s(%o uid %d)" % (n, e[1] & 0o170777, e[2]) for n, e in sorted(ents.items()) if n not in (".", ".."))))
        ok &= statmod.S_ISDIR(ents["spk"][1]) and statmod.S_ISDIR(ents["%s_title" % tag][1])
        for name in ("game", "conagent", "data"):
            ok &= name in ents and statmod.S_ISLNK(ents[name][1]) and ents[name][2] == 0 and ents[name][3] == 0
        link = debugfs_stat(ref7, "/%s/game" % sub).get("link")
        marker = debugfs_cat(ref7, "/%s/%s" % (sub, link)).decode().strip()
        print("p7/%s/game -> %r -> %r" % (sub, link, marker))
        ok &= marker == "%s p3 game" % tag and link == "%s_title/game" % tag
        ok &= ents["%s_title" % tag][2] == 0 and ents["spk"][2] == 0
    print("== bypass on trees whose game is not an ELF: 'none on this build', nothing written")
    before = md5_file(out2)
    states, digests = bypass_card(out2)
    ok &= states == {0: "absent", 1: "absent", 2: "absent"} and md5_file(out2) == before and digests == {}
    print("== verify (multi)")
    ok &= verify_card(out2, plan2, sel)
    ref2 = fs_ref(out2, plan2.prims[1].start * SECTOR)
    cb = parse_images_conf(debugfs_cat(ref2, SELECT_DIR + "/images.conf"))
    ok &= [dv for (dv, _t, _s) in cb["images"]] == plan2.devices() and cb["timeout"] == 9
    ok &= [t for (_d, t, _s) in cb["images"]] == ["A stock", "B", "C"]
    print("== inspect (multi): the subdirectory devices and the provenance of each tree")
    rep2 = inspect_card(out2)
    print_inspect(rep2)
    ok &= rep2["layout"] == "multi" and [im["device"] for im in rep2["images"]] == plan2.devices()
    ok &= [im["source"] for im in rep2["images"]] == [os.path.abspath(x) for x in (A, B, C)]
    ok &= [im["title_dir"] for im in rep2["images"]] == ["A_title", "B_title", "C_title"]
    ok &= rep2["has_build_json"] and not rep2["has_media_json"] and rep2["media"] == []
    ok &= all(im["version"] is None for im in rep2["images"])          # no versioned .sidx here
    ok &= rep2["title_mismatch"] and "DIFFERENT TITLES" in rep2["title_mismatch"]
    ok &= rep2["unknown_version"] and "did not say what game code" in rep2["unknown_version"]
    print("SELFTEST part 2 (multi layout)", "PASS" if ok else "FAIL")

    # ------------------------------------------------- part 3: the same-version gate (item 90)
    print("== the game code version gate")
    V = [make_synthetic_card(os.path.join(d, "V%d.img" % i), "V%d" % i, 0x0D0D0D00 + i, with_fs=True,
                             title="turtles_pro", version=v, node_fw=fw)
         for i, (v, fw) in enumerate([("1_59_0", "1_33_0"), ("1_59_0", "1_33_0"), ("1_58_0", "1_19_0")])]
    same = plan_identities(make_plan(V[0], [V[1]], "parts"), progress=None)
    print_version_table(same)
    ok &= [r["version"] for r in same] == ["1.59.0", "1.59.0"]
    ok &= [r["version_source"] for r in same] == ["spk index + game ELF"] * 2
    ok &= [r["node_fw_version"] for r in same] == ["1.33.0", "1.33.0"]
    ok &= all(v is None for v in check_versions(same).values())        # same version: SILENT
    diff = plan_identities(make_plan(V[0], [V[2]], "parts"), progress=None)
    print_version_table(diff)
    try:
        check_versions(diff)
        print("SELFTEST: a mismatched pair was accepted")
        ok &= False
    except Refused as e:
        ok &= "GAME CODE VERSION" in str(e) and "NODE BOARD FIRMWARE" in str(e)
        ok &= "--allow-version-mismatch" in str(e) and "1.59.0" in str(e) and "1.58.0" in str(e)
        print("refused, as it should be:\n%s" % e)
    ok &= check_versions(diff, allow=True)["version_mismatch"] is not None
    out3 = os.path.join(d, "versions.img")
    args = ["build", "--primary", V[0], "--extra", V[2], "--out", out3, "--selector-dir", sel,
            "--layout", "parts", "--force"]
    ok &= main(args) == 2 and not os.path.exists(out3)         # refused BEFORE a byte was written
    print("build refused and wrote nothing: %s" % (not os.path.exists(out3)))
    ok &= main(args + ["--allow-version-mismatch"]) == 0 and os.path.isfile(out3)
    rep3 = inspect_card(out3)
    print_inspect(rep3)
    ok &= [im["version"] for im in rep3["images"]] == ["1.59.0", "1.58.0"]
    ok &= [im["built_version"] for im in rep3["images"]] == ["1.59.0", "1.58.0"]
    ok &= [im["node_fw_version"] for im in rep3["images"]] == ["1.33.0", "1.19.0"]
    ok &= rep3["version_mismatch"] and rep3["node_fw_mismatch"] and not rep3["title_mismatch"]
    print("SELFTEST part 3 (version gate)", "PASS" if ok else "FAIL")

    # ------------------------------------------------- part 4: the record (item 93), any user
    print("== the record: build wrote trees.json, verify reads it, inject carries it, a dirty card refuses")
    ts = _treesync()
    plan3 = verify_plan(out3, [V[0], V[2]])
    rec3 = read_trees(out3)
    ok &= rec3 is not None and [im.index for im in rec3.images] == [0, 1]
    ok &= rec3.layout == "parts" and rec3.synced == [] and rec3.dirty == []
    ok &= all(im.stamp and im.stamp["size"] == os.path.getsize(im.stamp["path"]) for im in rec3.images)
    ok &= "turtles_pro/game" in rec3.images[0].tree.files
    ok &= rec3.images[0].tree.symlinks["game"].target == "turtles_pro/game"
    ok &= rec3.primary.get("p1_md5") and rec3.primary.get("p2_tree")
    rep3b = inspect_card(out3)
    ok &= rep3b["trees"] and rep3b["trees"]["recorded"]
    ok &= [i["source_changed"] for i in rep3b["trees"]["images"]] == [False, False]
    print("== verify holds the trees to the record (full)")
    ok &= verify_card(out3, plan3, sel, mode="full")
    raw_before = read_select_file(select_ref(out3), TREES_MANIFEST)
    print("== inject (a menu change) carries trees.json through byte for byte")
    ok &= main(["inject", "--card", out3, "--selector-dir", sel, "--titles", "One;Two"]) == 0
    ok &= read_select_file(select_ref(out3), TREES_MANIFEST) == raw_before
    ok &= card_conf(out3)["images"][0][1] == "One"
    print("== a dirty record refuses an inject, and verify FAILs it")
    rec3.dirty = [7]
    write_trees(out3, rec3, workdir=d)
    ok &= main(["inject", "--card", out3, "--selector-dir", sel]) == 2
    ok &= not verify_card(out3, plan3, sel, mode="quick")
    rec3.dirty = []
    write_trees(out3, rec3, workdir=d)
    ok &= verify_card(out3, plan3, sel, mode="quick")
    # what a RAW bypass wrote goes into the record (record_bypass_digests) and IS what verify
    # holds those two files to: a wrong digest there must FAIL the very file it names
    print("== the record carries the bypass's own digests: verify holds the game to THEM")
    rec3.image(0).bypass = {"game_path": "turtles_pro/game", "sidx_path": None, "game": "0" * 64}
    write_trees(out3, rec3, workdir=d)
    ok &= (read_trees(out3).image(0).bypass or {}).get("game") == "0" * 64
    ok &= not verify_card(out3, plan3, sel, mode="quick")
    rec3.image(0).bypass = None
    write_trees(out3, rec3, workdir=d)
    ok &= verify_card(out3, plan3, sel, mode="quick")
    print("== plan prints the room for updates")
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        print_plan(plan3)
    lines = buf.getvalue().splitlines()
    free_row = [ln for ln in lines if ln.startswith("image-size free ")]
    ok &= len(free_row) == 1 and int(free_row[0].split()[2]) > 0
    rows = [int(ln.split()[3]) for ln in lines if ln.startswith("image-size ") and ln.split()[1].isdigit()]
    over = [int(ln.split()[2]) for ln in lines if ln.startswith("image-size overhead ")]
    ok &= sum(rows) + int(free_row[0].split()[2]) + over[0] == plan3.total_bytes
    print("== the p2 write primitive: a small file in, read back, sidecar right, e2fsck clean")
    write_select_files(out3, {"notes.json": b'{"a": 1}'}, workdir=d)
    ok &= read_select_file(select_ref(out3), "notes.json") == b'{"a": 1}'
    want, got = check_p2_sidecar(out3)
    ok &= want == got
    print("SELFTEST part 4 (the record)", "PASS" if ok else "FAIL")

    # ------------------------------------------------- part 5: update (item 93), root only
    avail, why = loop_available()
    if not avail:
        print("SELFTEST NOTE: part 5 (update) not exercised - %s; run: wsl -u root python3 %s selftest DIR"
              % (why, os.path.abspath(__file__)))
        print("SELFTEST", "PASS" if ok else "FAIL")
        return bool(ok)
    print("== update: nothing changed -> nothing written")
    ok &= main(["update", "--card", out3, "--selector-dir", sel, "--dry-run"]) == 0
    ok &= main(["update", "--card", out3, "--selector-dir", sel]) == 0
    print("== update: the first mix of game versions is a question, and nothing is written before the answer")
    out3b = os.path.join(d, "same_versions.img")
    ok &= main(["build", "--primary", V[0], "--extra", V[1], "--out", out3b, "--selector-dir", sel]) == 0
    swap = ["update", "--card", out3b, "--selector-dir", sel, "--primary", V[0], "--extra", V[2]]
    before3b = md5_file(out3b)
    ok &= main(swap + ["--dry-run"]) == 0                  # it measures; it does not ask
    ok &= main(swap) == 2 and md5_file(out3b) == before3b
    ok &= main(swap + ["--allow-version-mismatch"]) == 0
    os.unlink(out3b)
    print("== update: one file changed in the extra's source -> only that file written")
    v2 = V[2]
    _t, st2, cnt2 = Geometry.from_file(v2).part(3)
    stage_new = os.path.join(d, "newfile.bin")
    with open(stage_new, "wb") as f:
        f.write(b"N" * 70000)
    debugfs_write_script(fs_ref(v2, st2 * SECTOR), ["write %s /turtles_pro/newfile.bin" % dq(stage_new),
                                                    "set_inode_field /turtles_pro/newfile.bin mode 0100644"])
    os.utime(v2)                                          # the stamp moves as a rewrite would move it
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["update", "--card", out3, "--selector-dir", sel, "--dry-run"])
    dry = buf.getvalue()
    print(dry)
    ok &= rc == 0
    files_rows = [ln.split() for ln in dry.splitlines() if ln.startswith("update-files ")]
    ok &= any(r[1] == "1" and r[3] == "1" and r[4] == "70000" and r[5] == "sync" for r in files_rows), files_rows
    ok &= any(r[1] == "0" and r[5] == "keep" for r in files_rows)
    ok &= "update-source 1 /dev/mmcblk0p7 hashed" in dry and "update-source 0 /dev/mmcblk0p3 unchanged" in dry
    ok &= "update-size 70000" in dry and "update-fits YES" in dry and "update-inject no" in dry
    ok &= main(["update", "--card", out3, "--selector-dir", sel]) == 0
    _t, st7, cnt7 = Geometry.from_file(out3).part(7)
    ok &= debugfs_cat(fs_ref(out3, st7 * SECTOR), "/turtles_pro/newfile.bin") == b"N" * 70000
    rec3 = read_trees(out3)
    ok &= rec3.synced == [7] and rec3.dirty == [] and "turtles_pro/newfile.bin" in rec3.images[1].tree.files
    ok &= ts.stamps_equal(rec3.images[1].stamp, ts.source_stamp(v2))
    ok &= os.path.isfile(out3 + P2_BACKUP_SUFFIX) and not os.path.isfile(sidecar_path(out3, 7))
    ok &= verify_card(out3, plan3, sel, mode="full")
    print("== update: the primary's own tree changes -> p3 synced in place")
    v0 = V[0]
    _t, st0, cnt0 = Geometry.from_file(v0).part(3)
    debugfs_write_script(fs_ref(v0, st0 * SECTOR), ["rm /turtles_pro/conagent",
                                                    "write %s /turtles_pro/conagent" % dq(stage_new),
                                                    "set_inode_field /turtles_pro/conagent mode 0100644"])
    os.utime(v0)
    ok &= main(["update", "--card", out3, "--selector-dir", sel]) == 0
    _t, st3, cnt3 = Geometry.from_file(out3).part(3)
    ok &= debugfs_cat(fs_ref(out3, st3 * SECTOR), "/turtles_pro/conagent") == b"N" * 70000
    ok &= read_trees(out3).synced == [3, 7]
    ok &= verify_card(out3, plan3, sel, mode="full")
    print("== update: a parts card refuses a list change")
    ok &= main(["update", "--card", out3, "--primary", v0, "--extra", v2, "--extra", V[1], "--dry-run"]) == 2

    def swap_one(card, primary, extras, slot, title, flags, tag):
        """PAD-1386: image *slot* swapped for a copy at another path holding one more file
        -> a 'replace' row writing that one file, not the image again; the card verifies
        against the new list; then swapped back, which writes nothing and removes it."""
        good = True

        def check(cond, detail):
            if not cond:
                print("swap %s FAILED: %s" % (tag, detail))
            return bool(cond)
        src = extras[slot - 1]
        dst = os.path.join(d, "swap_%s_%d.img" % (tag, slot))
        shutil.copyfile(src, dst)
        _t, sts, _cnt = Geometry.from_file(dst).part(3)
        payload = os.path.join(d, "swap_%s.bin" % tag)
        with open(payload, "wb") as f:
            f.write(b"S" * 50000)
        debugfs_write_script(fs_ref(dst, sts * SECTOR), ["write %s /%s/swapped.bin" % (dq(payload), title),
                                                         "set_inode_field /%s/swapped.bin mode 0100644" % title])
        new = list(extras)
        new[slot - 1] = dst
        for want_size, lst in ((50000, new), (0, list(extras))):
            args = ["update", "--card", card, "--primary", primary]
            for x in lst:
                args += ["--extra", x]
            args += ["--selector-dir", sel] + flags
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = main(args + ["--dry-run"])
            dry = buf.getvalue()
            rows = [ln.split() for ln in dry.splitlines() if ln.startswith("update-files ")]
            row = [r for r in rows if r[1] == str(slot)]
            good &= check(rc == 0 and len(row) == 1 and row[0][5] == "replace" and row[0][3] == "1", rows)
            good &= check(bool(row) and int(row[0][4]) == want_size, rows)
            good &= check(("update-size %d" % want_size) in dry, dry)
            good &= check(not any(r[5] in ("new", "remove") for r in rows), rows)
            good &= main(args) == 0
            good &= verify_card(card, verify_plan(card, [primary] + lst), sel, mode="full")
            good &= ts.stamps_equal(read_trees(card).images[slot].stamp, ts.source_stamp(lst[slot - 1]))
        print("== update (%s): image %d swapped for another file and back - one file each way: %s"
              % (tag, slot, "PASS" if good else "FAIL"))
        return good

    ok &= swap_one(out3, v0, [v2], 1, "turtles_pro", [], "parts")
    print("== update: a primary that is another build has its system carried")
    other = os.path.join(d, "other.img")
    shutil.copyfile(v0, other)
    _t, sto2, cnto2 = Geometry.from_file(other).part(2)
    debugfs_write_script(fs_ref(other, sto2 * SECTOR), ["write %s /usr/local/OTHER" % dq(stage_new),
                                                        "set_inode_field /usr/local/OTHER mode 0100644"])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["update", "--card", out3, "--primary", other, "--extra", v2, "--dry-run"])
    ok &= rc == 0 and "update-system yes" in buf.getvalue().splitlines()
    print("== update: a card built before the record is hashed once, then updated")
    ok &= read_trees(out2) is None
    ok &= main(["update", "--card", out2, "--primary", A, "--extra", B, "--extra", C, "--selector-dir", sel,
                "--allow-version-mismatch"]) == 0
    rec2 = read_trees(out2)
    ok &= rec2 is not None and [im.sub for im in rec2.images] == ["", "img1", "img2"]
    print("== update (multi): reorder = renames and no bytes; remove; add")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["update", "--card", out2, "--primary", A, "--extra", C, "--extra", B, "--selector-dir", sel,
                   "--allow-version-mismatch", "--dry-run"])
    dry2 = buf.getvalue()
    ok &= rc == 0 and "update-size 0" in dry2 and "rename" in dry2 and "update-inject yes" in dry2
    ok &= main(["update", "--card", out2, "--primary", A, "--extra", C, "--extra", B, "--selector-dir", sel,
                "--allow-version-mismatch"]) == 0
    ref7 = fs_ref(out2, Geometry.from_file(out2).part(7)[1] * SECTOR)
    ok &= debugfs_cat(ref7, "/img1/C_title/game") == b"C p3 game\n"
    ok &= debugfs_cat(ref7, "/img2/B_title/game") == b"B p3 game\n"
    ok &= card_conf(out2)["images"][1][0] == "/dev/mmcblk0p7:img1"
    ok &= main(["update", "--card", out2, "--primary", A, "--extra", C, "--selector-dir", sel,
                "--allow-version-mismatch"]) == 0
    ok &= not debugfs_exists(ref7, "/img2") and [im.sub for im in read_trees(out2).images] == ["", "img1"]
    ok &= main(["update", "--card", out2, "--primary", A, "--extra", C, "--extra", B, "--selector-dir", sel,
                "--allow-version-mismatch"]) == 0
    ok &= debugfs_cat(ref7, "/img2/B_title/game") == b"B p3 game\n"
    ok &= verify_card(out2, verify_plan(out2, [A, C, B]), sel, mode="full")
    print("== grow: p7 gains room in place")
    before7 = Geometry.from_file(out2).part(7)[2]
    grow_last_partition(out2, before7 + 4096)
    ok &= Geometry.from_file(out2).part(7)[2] == before7 + 4096
    ok &= plan_from_card(out2).multi_part.count == before7 + 4096
    ok &= verify_card(out2, verify_plan(out2, [A, C, B]), sel, mode="quick")
    print("== the lock: a held lock refuses an update")
    holder = subprocess.Popen([sys.executable, "-c",
                               "import fcntl,os,sys,time; fd=os.open(sys.argv[1], os.O_RDWR|os.O_CREAT); "
                               "fcntl.flock(fd, fcntl.LOCK_EX); print('held', flush=True); time.sleep(30)",
                               out2 + LOCK_SUFFIX], stdout=subprocess.PIPE)
    holder.stdout.readline()
    try:
        ok &= lock_held(out2)
        ok &= main(["update", "--card", out2, "--primary", A, "--extra", C, "--extra", B, "--selector-dir", sel,
                    "--allow-version-mismatch"]) == 2
    finally:
        holder.kill()
        holder.wait()
    print("== the crash drill: a writer killed mid-file leaves a mounted loop and a dirty record; update repairs")
    child = subprocess.Popen([sys.executable, __file__, "selftest-crash", out2], stdout=subprocess.PIPE)
    line = child.stdout.readline().decode("utf-8", "replace").strip()
    ok &= line.startswith("mounted ")
    child.kill()
    child.wait()
    r = subprocess.run(["losetup", "-j", os.path.realpath(out2)], stdout=subprocess.PIPE)
    ok &= bool(parse_losetup_j(r.stdout.decode("utf-8", "replace")))
    ok &= read_trees(out2).dirty == [7]
    ok &= not verify_card(out2, verify_plan(out2, [A, C, B]), sel, mode="quick")
    ok &= main(["update", "--card", out2, "--primary", A, "--extra", C, "--extra", B, "--selector-dir", sel,
                "--allow-version-mismatch"]) == 0
    r = subprocess.run(["losetup", "-j", os.path.realpath(out2)], stdout=subprocess.PIPE)
    ok &= not parse_losetup_j(r.stdout.decode("utf-8", "replace"))
    ok &= read_trees(out2).dirty == []
    ok &= not any(ts.is_tmp(n) for n in [e[4] for e in debugfs_ls(ref7, "/img1/C_title")])
    ok &= verify_card(out2, verify_plan(out2, [A, C, B]), sel, mode="full")
    print("== a loop of the same file mounted by someone else is refused by name")
    _t, st7b, cnt7b = Geometry.from_file(out2).part(7)
    foreign = tempfile.mkdtemp(prefix="mkmulticard.foreign_mnt_")
    loop = _run(["losetup", "--find", "--show", "-o", str(st7b * SECTOR), "--sizelimit", str(cnt7b * SECTOR),
                 out2]).strip()
    try:
        _run(["mount", "-t", "ext4", "-o", "ro", loop, foreign])
        try:
            rc = main(["update", "--card", out2, "--primary", A, "--extra", C, "--extra", B, "--selector-dir", sel,
                       "--allow-version-mismatch"])
            ok &= rc == 2
        finally:
            _run(["umount", foreign])
    finally:
        losetup_detach(loop)
        os.rmdir(foreign)
    ok &= swap_one(out2, A, [C, B], 2, "B_title", ["--allow-version-mismatch"], "multi")
    print("SELFTEST part 5 (update)", "PASS" if ok else "FAIL")

    # ------------------------------------------------- part 6: the store layout (item 95), root only
    print("== the store layout: one blob per unique (content, mode, owner); the primary adopted in place")
    _vp6, _sx6, ext4m, _adj6 = _stern_plugins()
    shared = os.path.join(d, "shared.bin")
    with open(shared, "wb") as f:
        f.write(bytes(range(256)) * 300)                      # 76800 bytes, the same in three trees
    only = os.path.join(d, "only.bin")
    with open(only, "wb") as f:
        f.write(b"C" * 40000)
    S = os.path.getsize(shared)

    def put(src, rel, stage, mode="0100644"):
        _t, st_, _c = Geometry.from_file(src).part(3)
        debugfs_write_script(fs_ref(src, st_ * SECTOR), ["write %s %s" % (dq(stage), rel),
                                                         "set_inode_field %s mode %s" % (rel, mode)])
        os.utime(src)
    put(A, "/A_title/shared.bin", shared)
    put(B, "/B_title/shared.bin", shared)                     # the same bytes at ANOTHER path
    put(C, "/C_title/other.bin", shared)                      # ...and another
    put(C, "/C_title/exec.bin", shared, "0100755")            # the same bytes, another mode: its own blob
    put(C, "/C_title/only.bin", only)
    out6 = os.path.join(d, "store3.img")
    ok &= main(["build", "--primary", A, "--extra", B, "--extra", C, "--out", out6, "--selector-dir", sel,
                "--layout", "store", "--size", "content", "--allow-version-mismatch", "--bypass-validation",
                "--force"]) == 0
    G6 = Geometry.from_file(out6)
    _t3, s3, c3 = G6.part(3)
    ok &= c3 > Geometry.from_file(A).part(3)[2] and len(G6.logical) == 2
    plan6 = plan_from_card(out6)
    ok &= plan6.layout == "store" and plan6.store_subdirs == ["img1", "img2"]
    ok &= plan6.devices() == ["/dev/mmcblk0p3", "/dev/mmcblk0p3:img1", "/dev/mmcblk0p3:img2"]
    ok &= [(p.num, p.start, p.count) for p in plan6.logs] == [(5 + i, st_, cnt_) for i, (_e, _t, st_, cnt_) in enumerate(G6.logical)]
    ok &= card_conf(out6)["images"][2][0] == "/dev/mmcblk0p3:img2"

    def card_inos(sub):
        with open(out6, "rb") as f:
            r = ext4m.Ext4Reader(f, s3 * SECTOR, c3 * SECTOR)
            root = tree_root_inode(r, sub)
            return {rel: (ino, node["links"]) for rel, kind, ino, node in r.iter_tree(root, skip=tree_skip(plan6, sub))}
    i0, i1, i2 = card_inos(None), card_inos("img1"), card_inos("img2")
    ok &= i0["A_title/shared.bin"] == i1["B_title/shared.bin"] == i2["C_title/other.bin"], (i0.get("A_title/shared.bin"), i1.get("B_title/shared.bin"), i2.get("C_title/other.bin"))
    ok &= i0["A_title/shared.bin"][1] == 4                    # three trees + the store's own name
    ok &= i2["C_title/exec.bin"][0] != i0["A_title/shared.bin"][0] and i2["C_title/exec.bin"][1] == 2
    with open(A, "rb") as f:                                  # the primary's inode numbers are the source's
        _t, sa, ca = Geometry.from_file(A).part(3)
        ra = ext4m.Ext4Reader(f, sa * SECTOR, ca * SECTOR)
        src_inos = {rel: ino for rel, kind, ino, _n in ra.iter_tree(2)}
    ok &= {rel: ino for rel, (ino, _l) in i0.items()} == src_inos
    rec6 = read_trees(out6)
    ok &= rec6 is not None and rec6.layout == "store" and rec6.synced == [3] and rec6.dirty == []
    print("== verify holds the store to its invariants (full)")
    ok &= verify_card(out6, verify_plan(out6, [A, B, C]), sel, mode="full")
    print("== plan prints unique bytes per image and the shared row; the rows add up")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        print_plan(make_plan(A, [B, C], "store", size_class="content"))
    lines = buf.getvalue().splitlines()
    shared_row = [ln for ln in lines if ln.startswith("image-size shared ")]
    # the shared bytes by the same arithmetic on the sources: at least the two copies of
    # shared.bin's content (the synthetic cards share a little more, their .sidx stubs)
    _uq, want_shared = ts.dedup_costs([source_tree(x)[0] for x in (A, B, C)])
    ok &= want_shared >= 2 * S
    ok &= len(shared_row) == 1 and int(shared_row[0].split()[2]) == want_shared, (shared_row, want_shared)
    rows = [int(ln.split()[3]) for ln in lines if ln.startswith("image-size ") and ln.split()[1].isdigit()]
    free_row = [int(ln.split()[2]) for ln in lines if ln.startswith("image-size free ")]
    over = [int(ln.split()[2]) for ln in lines if ln.startswith("image-size overhead ")]
    total6 = [int(ln.split()[4]) for ln in lines if ln.startswith("image: ")]
    ok &= sum(rows) + free_row[0] + over[0] == total6[0], (rows, free_row, over, total6)
    rep6 = inspect_card(out6)
    ok &= rep6["layout"] == "store" and rep6["trees"]["layout"] == "store"
    ok &= rep6["trees"]["store"]["shared_bytes"] == want_shared, (rep6["trees"]["store"], want_shared)
    ok &= [im["title_dir"] for im in rep6["images"]] == ["A_title", "B_title", "C_title"]
    print("== parts.py --list-games lists the store's trees under p3")
    parts_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "parts.py")
    r = subprocess.run([sys.executable, parts_py, "--list-games", out6], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    rows6 = [ln.split() for ln in r.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]
    ok &= r.returncode == 0 and [(rw[0], rw[3], rw[4] if len(rw) > 4 else None) for rw in rows6] == [
        ("3", "A_title", None), ("3", "B_title", "img1"), ("3", "C_title", "img2")], rows6
    print("== update on a store card: a new unique file writes once; a file the store holds writes nothing")
    ref3 = fs_ref(out6, s3 * SECTOR)
    ok &= main(["update", "--card", out6, "--selector-dir", sel, "--allow-version-mismatch", "--dry-run"]) == 0
    put(C, "/C_title/new.bin", stage_new)                     # 70000 new bytes
    put(B, "/B_title/again.bin", shared)                      # bytes the store already holds
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["update", "--card", out6, "--selector-dir", sel, "--allow-version-mismatch", "--dry-run"])
    dry6 = buf.getvalue()
    print(dry6)
    ok &= rc == 0 and "update-size 70000" in dry6 and "update-fits YES" in dry6
    rows_f = [ln.split() for ln in dry6.splitlines() if ln.startswith("update-files ")]
    ok &= any(rw[1] == "1" and rw[3] == "1" and rw[4] == "0" for rw in rows_f), rows_f
    ok &= any(rw[1] == "2" and rw[3] == "1" and rw[4] == "70000" for rw in rows_f), rows_f
    ok &= main(["update", "--card", out6, "--selector-dir", sel, "--allow-version-mismatch"]) == 0
    ok &= debugfs_cat(ref3, "/img2/C_title/new.bin") == b"N" * 70000
    i1 = card_inos("img1")
    ok &= i1["B_title/again.bin"] == i1["B_title/shared.bin"] and i1["B_title/again.bin"][1] == 5
    ok &= verify_card(out6, verify_plan(out6, [A, B, C]), sel, mode="full")
    print("== update on a store card: reorder = renames; remove = its blobs go; add = only its own bytes")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["update", "--card", out6, "--primary", A, "--extra", C, "--extra", B, "--selector-dir", sel,
                   "--allow-version-mismatch", "--dry-run"])
    dry6b = buf.getvalue()
    ok &= rc == 0 and "update-size 0" in dry6b and "rename" in dry6b and "update-inject yes" in dry6b
    ok &= main(["update", "--card", out6, "--primary", A, "--extra", C, "--extra", B, "--selector-dir", sel,
                "--allow-version-mismatch"]) == 0
    ok &= debugfs_cat(ref3, "/img1/C_title/game") == b"C p3 game\n" and debugfs_cat(ref3, "/img2/B_title/game") == b"B p3 game\n"
    ok &= card_conf(out6)["images"][1][0] == "/dev/mmcblk0p3:img1"
    ok &= verify_card(out6, verify_plan(out6, [A, C, B]), sel, mode="full")
    n_blobs = len([e for e in debugfs_ls(ref3, "/.blobs") if e[4] not in (".", "..")])
    ok &= main(["update", "--card", out6, "--primary", A, "--extra", C, "--selector-dir", sel,
                "--allow-version-mismatch"]) == 0
    ok &= not debugfs_exists(ref3, "/img2")
    n_after = len([e for e in debugfs_ls(ref3, "/.blobs") if e[4] not in (".", "..")])
    ok &= n_after < n_blobs, (n_blobs, n_after)                # B's own blobs were collected
    ok &= verify_card(out6, verify_plan(out6, [A, C]), sel, mode="full")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["update", "--card", out6, "--primary", A, "--extra", C, "--extra", B, "--selector-dir", sel,
                   "--allow-version-mismatch", "--dry-run"])
    dry6c = buf.getvalue()
    size_c = [int(ln.split()[1]) for ln in dry6c.splitlines() if ln.startswith("update-size ")]
    b_bytes = read_trees(out6) and sum(fr.size for fr in source_tree(B)[0].tree.files.values())
    ok &= rc == 0 and 0 < size_c[0] < b_bytes, (size_c, b_bytes)    # B's shared bytes are linked, not written
    ok &= main(["update", "--card", out6, "--primary", A, "--extra", C, "--extra", B, "--selector-dir", sel,
                "--allow-version-mismatch"]) == 0
    ok &= debugfs_cat(ref3, "/img2/B_title/game") == b"B p3 game\n"
    ok &= verify_card(out6, verify_plan(out6, [A, C, B]), sel, mode="full")
    print("== update on a store card: the primary's own tree changes -> synced in place, still a link")
    put(A, "/A_title/newa.bin", only)
    ok &= main(["update", "--card", out6, "--selector-dir", sel, "--allow-version-mismatch"]) == 0
    i0, i1 = card_inos(None), card_inos("img1")               # img1 is C now: newa.bin is its only.bin's blob
    ok &= debugfs_cat(ref3, "/A_title/newa.bin") == b"C" * 40000
    ok &= i0["A_title/newa.bin"] == i1["C_title/only.bin"] and i0["A_title/newa.bin"][1] == 3
    ok &= verify_card(out6, verify_plan(out6, [A, C, B]), sel, mode="full")
    ok &= swap_one(out6, A, [C, B], 2, "B_title", ["--allow-version-mismatch"], "store")
    print("== a raw bypass of a store card is refused")
    ok &= main(["bypass", "--card", out6, "--dry-run"]) == 2
    print("SELFTEST part 6 (store)", "PASS" if ok else "FAIL")

    # ---- PART 6d: DELTAS (item 107) - a variant's file stored as byte ranges over another tree's blob
    print("== deltas: a same-path same-size file differing in a few blocks is stored as a delta of the earlier tree's blob")
    mz = ts._materialize()
    os.environ["MKMULTICARD_DELTA_MIN"] = "4096"       # the synthetic p3 is 1 MiB: nothing on it reaches the real minimum
    try:
        big_base = bytes((i * 7 + 3) & 0xFF for i in range(300 * 1024))
        big_v1 = bytearray(big_base)
        big_v1[40960:40970] = b"variant-01"
        big_v1 = bytes(big_v1)
        big_v2 = bytearray(big_base)
        big_v2[200000:200012] = b"variant-two!"
        big_v2 = bytes(big_v2)
        # the SAME title directory on both cards: a delta is found by path, and a song-set
        # variant is the same title with a few bodies changed
        D = make_synthetic_card(os.path.join(d, "D.img"), "D", 0x0D0D0D0D, with_fs=True, title="V_title")
        E = make_synthetic_card(os.path.join(d, "E.img"), "E", 0x0E0E0E0E, with_fs=True, title="V_title")
        stage_big = {}
        for tag_, src_, blob_ in (("base", D, big_base), ("v1", E, big_v1), ("v2", None, big_v2)):
            stage_big[tag_] = os.path.join(d, "big_%s.bin" % tag_)
            with open(stage_big[tag_], "wb") as f:
                f.write(blob_)
            if src_:
                put(src_, "/V_title/image.bin", stage_big[tag_])
        base_rec = source_tree(D)[0].tree.files["V_title/image.bin"]
        v1_rec = source_tree(E)[0].tree.files["V_title/image.bin"]
        outd = os.path.join(d, "store_delta.img")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            print_plan(make_plan(D, [E], "store", size_class="content"))
        pl = buf.getvalue()
        print(pl)
        ok &= "1 file(s) stored as byte-range DELTAS" in pl, pl
        rows_d = {int(ln.split()[1]): int(ln.split()[3]) for ln in pl.splitlines()
                  if ln.startswith("image-size ") and ln.split()[1].isdigit()}
        ok &= 4096 <= rows_d[1] < 16384 + 4096, rows_d         # the extra costs one block's delta + its own small files, not 300 KB
        print("== a build that plans a delta refuses a selector dir without materialize.py, before the copy")
        build_d = ["build", "--primary", D, "--extra", E, "--out", outd, "--selector-dir", sel, "--layout", "store",
                   "--size", "content", "--allow-version-mismatch", "--bypass-validation", "--force"]
        ok &= main(build_d) == 2 and not os.path.exists(outd)
        shutil.copyfile(os.path.join(HERE, "codeselect", "materialize.py"), os.path.join(sel, "materialize.py"))
        ok &= main(build_d) == 0
        Gd = Geometry.from_file(outd)
        _td, sd3, cd3 = Gd.part(3)
        pland = plan_from_card(outd)
        refd = fs_ref(outd, sd3 * SECTOR)
        # the work partition: p7 after p6, read back off the table, sized for the delta'd file, clean ext4
        ok &= len(Gd.logical) == 3 and pland.work_part is not None and pland.work_part.num == 7, len(Gd.logical)
        ok &= pland.work_part.count * SECTOR >= len(big_base) + WORK_HEADROOM, pland.work_part.count
        ok &= e2fsck(fs_ref(outd, pland.work_part.start * SECTOR))[0] == 0
        ok &= "work partition" in pl and "p7" in pl

        def delta_card_state():
            with open(outd, "rb") as f:
                rd = ext4m.Ext4Reader(f, sd3 * SECTOR, cd3 * SECTOR)
                blobs_d = _dir_entries(rd, _dir_entries(rd, 2)[ts.BLOBS_DIR][0])
                ino0 = {rel: ino for rel, _k, ino, _n in rd.iter_tree(tree_root_inode(rd, None), skip=tree_skip(pland, None))}
                ino1 = {rel: ino for rel, _k, ino, _n in rd.iter_tree(tree_root_inode(rd, "img1"), skip=tree_skip(pland, "img1"))}
                return blobs_d, ino0, ino1
        blobs_d, ino0, ino1 = delta_card_state()
        dnames = sorted(n for n in blobs_d if n.endswith(ts.DELTA_SUFFIX))
        ok &= dnames == [ts.delta_name(v1_rec)], dnames
        # the variant tree's file IS the base blob's inode, and the index is the tool's, not the tree's
        ok &= ino1["V_title/image.bin"] == ino0["V_title/image.bin"] == blobs_d[ts.blob_key(base_rec)][0], (
            ino1.get("V_title/image.bin"), ino0.get("V_title/image.bin"))
        ok &= ".multiboot/deltas" not in ino1 and ".multiboot" not in ino1
        idx_raw = debugfs_cat(refd, "/img1/.multiboot/deltas")
        want_line = ("V_title/image.bin\t%s\t%s\t%d\n" % (ts.blob_key(base_rec), ts.delta_name(v1_rec), len(big_base))).encode()
        ok &= idx_raw.startswith(b"# PADDELTAS 1\n") and want_line in idx_raw, idx_raw
        recd = read_trees(outd)
        ok &= json.loads(read_select_file(select_ref(outd), TREES_MANIFEST))["format"] == 2
        ok &= recd.image(0).deltas is None and list(recd.image(1).deltas or {}) == ["V_title/image.bin"]
        ok &= recd.image(1).deltas["V_title/image.bin"]["bytes"] == 4096 and recd.image(1).deltas["V_title/image.bin"]["ranges"] == 1
        print("== verify (full) rebuilds base + delta to the record's digest; inspect reports the delta")
        ok &= verify_card(outd, verify_plan(outd, [D, E]), sel, mode="full")
        repd = inspect_card(outd)
        ok &= repd["trees"]["store"]["deltas"] == [collections.OrderedDict([
            ("index", 1), ("files", ["V_title/image.bin"]), ("delta_bytes", 4096), ("saved_bytes", len(big_base) - 4096)])], repd["trees"]["store"]
        print("== materialize.py over the card's own bytes rebuilds the variant, stamp and all")
        mzd = os.path.join(d, "mz store")
        os.makedirs(os.path.join(mzd, ".blobs"), exist_ok=True)
        os.makedirs(os.path.join(mzd, "img1", ".multiboot"), exist_ok=True)
        for n in (ts.blob_key(base_rec), dnames[0]):
            with open(os.path.join(mzd, ".blobs", n), "wb") as f:
                f.write(debugfs_cat(refd, "/.blobs/" + n))
        with open(os.path.join(mzd, "img1", ".multiboot", "deltas"), "wb") as f:
            f.write(idx_raw)
        workd = os.path.join(d, "mz work")
        ok &= mz.main(["--store", mzd, "--tree", "img1", "--games", mzd, "--work", workd, "--no-bind", "--verify"]) == 0
        with open(os.path.join(workd, "V_title", "image.bin"), "rb") as f:
            ok &= f.read() == big_v1
        ok &= mz.read_stamp(os.path.join(workd, "V_title", "image.bin.stamp")) == (ts.blob_key(base_rec), dnames[0])
        print("== update: the variant becomes another one - costed at its ranges; the old delta goes, the new is written, the base stays")

        def replace(src, rel, stage):                       # put() writes a NEW file; debugfs refuses an existing one
            _t, st_, _c = Geometry.from_file(src).part(3)
            debugfs_write_script(fs_ref(src, st_ * SECTOR), ["rm %s" % rel, "write %s %s" % (dq(stage), rel),
                                                             "set_inode_field %s mode 0100644" % rel])
            os.utime(src)
        replace(E, "/V_title/image.bin", stage_big["v2"])
        v2_rec = source_tree(E)[0].tree.files["V_title/image.bin"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["update", "--card", outd, "--selector-dir", sel, "--allow-version-mismatch", "--dry-run"])
        dryd = buf.getvalue()
        print(dryd)
        ok &= rc == 0 and "update-size 4096" in dryd and "update-fits YES" in dryd, dryd
        ok &= main(["update", "--card", outd, "--selector-dir", sel, "--allow-version-mismatch"]) == 0
        blobs_d, ino0, ino1 = delta_card_state()
        ok &= sorted(n for n in blobs_d if n.endswith(ts.DELTA_SUFFIX)) == [ts.delta_name(v2_rec)]
        ok &= ino1["V_title/image.bin"] == blobs_d[ts.blob_key(base_rec)][0]
        ok &= ts.blob_key(v2_rec) not in blobs_d and ts.blob_key(v1_rec) not in blobs_d      # never stored whole
        recd = read_trees(outd)
        ok &= recd.image(1).deltas["V_title/image.bin"]["delta"] == ts.delta_name(v2_rec)
        ok &= debugfs_cat(refd, "/img1/.multiboot/deltas").find(ts.delta_name(v2_rec).encode()) > 0
        ok &= verify_card(outd, verify_plan(outd, [D, E]), sel, mode="full")
        print("== update: nothing changed -> nothing written, the record keeps its delta and its format")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["update", "--card", outd, "--selector-dir", sel, "--allow-version-mismatch"])
        ok &= rc == 0 and "nothing to write" in buf.getvalue(), buf.getvalue()
        ok &= read_trees(outd).image(1).deltas is not None
        ok &= json.loads(read_select_file(select_ref(outd), TREES_MANIFEST))["format"] == 2
        print("== extract of the delta'd image rebuilds the variant: its image.bin is the source's, not the base's (PAD-240)")
        xdd = os.path.join(d, "extracted delta")
        os.makedirs(xdd, exist_ok=True)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            extract_image(outd, 1, os.path.join(xdd, "E_out.img"), plan=pland)
        ok &= "V_title/image.bin rebuilt from its delta" in buf.getvalue(), buf.getvalue()
        xt = source_tree(os.path.join(xdd, "E_out.img"))[0].tree
        ok &= xt.files["V_title/image.bin"].sha256 == v2_rec.sha256 != base_rec.sha256
        ok &= (xt.files["V_title/image.bin"].mode, xt.files["V_title/image.bin"].uid) == (v2_rec.mode, v2_rec.uid)
    finally:
        os.environ.pop("MKMULTICARD_DELTA_MIN", None)
    print("SELFTEST part 6d (deltas)", "PASS" if ok else "FAIL")

    # ---- PART 7: extract - every image back out of a card as a stock-shaped card of its own
    print("== extract (parts): every image of the A+B+C card, named after its source, p3 byte-equal, p2 stock again")
    xd = os.path.join(d, "extracted")
    recs = extract_card(out, out_dir=xd, media_out=os.path.join(xd, "menu media"))
    ok &= [i for (i, _p, _r) in recs] == [0, 1, 2]
    ok &= [os.path.basename(p) for (_i, p, _r) in recs] == ["A.img", "B.img", "C.img"]
    # (against the CARD, not against A/B/C on disk: parts 4 and 5 wrote into those sources
    #  since this card was built from them; and p1/p2/p5/p6 of every recovered image are the
    #  primary's - A's - which is what the parts layout carried)
    pc = plan_from_card(out)
    gA = Geometry.from_file(A)
    for i, (src, (_i, x, rec)) in enumerate(zip((A, B, C), recs)):
        gx = Geometry.from_file(x)
        part, _sub = pc.trees[i]
        _t, xs3, xc3 = gx.part(3)
        ok &= (xs3, xc3) == (gA.part(3)[1], part.count) and gx.sectors == gA.sectors
        ok &= md5_range(out, part.start * SECTOR, part.count * SECTOR) == md5_range(x, xs3 * SECTOR, xc3 * SECTOR)
        ok &= md5_range(A, 0, PRE_P1 * SECTOR) == md5_range(x, 0, PRE_P1 * SECTOR)
        for n in (1, 5, 6):
            cp = [p for p in pc.prims + pc.logs if p.num == n][0]
            ok &= md5_range(out, cp.start * SECTOR, cp.count * SECTOR) == \
                md5_range(x, gx.part(n)[1] * SECTOR, gx.part(n)[2] * SECTOR)
        ok &= check_stock(x)
        ref2 = fs_ref(x, gx.part(2)[1] * SECTOR)
        ok &= not debugfs_exists(ref2, SELECT_DIR)
        ok &= debugfs_cat(ref2, GAME_SCRIPT).decode("utf-8") == SYNTH_GAME
        ok &= rec["title"] == os.path.basename(src)[0] + "_title"
        ok &= plan_from_card(x).layout == "parts" and len(plan_from_card(x).trees) == 1
        # ...and a recovered image is the source a rebuild takes: the primary's identity (p1
        # and p2 minus the menu), so the update gate would take it as the primary
        ok &= primary_identity(x) == primary_identity(A)
    ok &= os.path.isfile(os.path.join(xd, "menu media", "art0.png"))
    ok &= os.path.isfile(os.path.join(xd, "menu media", MEDIA_MANIFEST))
    print("== extract refuses an output that exists, an index the card lacks, and --out with two images")
    ok &= main(["extract", "--card", out, "--image", "1", "--out", recs[1][1]]) == 2
    ok &= main(["extract", "--card", out, "--image", "9", "--out-dir", xd]) == 2
    ok &= main(["extract", "--card", out, "--image", "0", "--image", "1", "--out", os.path.join(xd, "x.img")]) == 2
    print("== extract (multi): a tree inside p7 comes back as a games partition of its own, the same tree")
    ts = _treesync()
    pm = plan_from_card(out2)
    for i, (part, sub) in enumerate(pm.trees):
        x = os.path.join(xd, "multi-image%d.img" % i)
        rec = extract_image(out2, i, x, plan=pm)
        gx = Geometry.from_file(x)
        ok &= check_stock(x) and gx.part(3)[2] >= Geometry.from_file(out2).part(3)[2]
        want, _how = card_tree(out2, part, sub)
        got, _how2 = source_tree(x)
        same = want.tree == got.tree
        if not same:
            # mtime is the one field a copy may legitimately move; everything else must hold
            strip = lambda t: ({k: (r.sha256, r.size, r.mode, r.uid, r.gid) for k, r in t.files.items()},
                               dict(t.symlinks), dict(t.dirs))
            same = strip(want.tree) == strip(got.tree)
            print("  image %d: trees equal apart from mtimes: %s" % (i, same))
        ok &= same
        ok &= bool(rec["title"])
        ref2 = fs_ref(x, gx.part(2)[1] * SECTOR)
        ok &= not debugfs_exists(ref2, SELECT_DIR) and not has_hook(debugfs_cat(ref2, GAME_SCRIPT))
    print("== update: the recovered images ARE the card's images - matched by content, nothing to write")
    xs = [os.path.join(xd, "multi-image%d.img" % i) for i in range(len(pm.trees))]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["update", "--card", out2, "--primary", xs[0]] + sum([["--extra", x] for x in xs[1:]], [])
                  + ["--selector-dir", sel, "--allow-version-mismatch", "--dry-run"])
    text = buf.getvalue()
    print("\n".join(l for l in text.splitlines() if l.startswith("update-") or "same tree" in l))
    if rc != 0:
        print(text[-3000:])
    ok &= rc == 0
    ok &= not re.search(r"^update-source \d+ \S+ (removed|missing) ", text, re.M)
    rows = re.findall(r"^update-files (\d+) (\S+) (\d+) (\d+) (\S+)", text, re.M)
    ok &= len(rows) == len(xs) and all(n == "0" and nbytes == "0" and action == "keep"
                                        for (_i, _d, n, nbytes, action) in rows)
    ok &= re.search(r"^update-size 0$", text, re.M) is not None
    ok &= text.count("holds the same tree - kept") == len(xs) - 1
    print("== update: ...and on a parts card whose extra was patched by the bypass, the recovered extra is "
          "still the card's image - nothing to write (the digest substitution itself is a pytest: "
          "test_the_recorded_tree_as_the_card_holds_it_carries_the_bypass_digests)")
    xb = os.path.join(xd, "versions-image1.img")
    extract_image(out3, 1, xb)
    recb = read_trees(out3)
    ok &= not _treesync().diff_tree(tree_as_on_card(recb.image(1)), source_tree(xb)[0].tree)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["update", "--card", out3, "--primary", v0, "--extra", xb, "--selector-dir", sel, "--dry-run"])
    text = buf.getvalue()
    print("\n".join(l for l in text.splitlines() if l.startswith("update-") or "same tree" in l))
    if rc != 0:
        print(text[-3000:])
    ok &= rc == 0
    rows = re.findall(r"^update-files (\d+) (\S+) (\d+) (\d+) (\S+)", text, re.M)
    ok &= len(rows) == 2 and all(n == "0" and nbytes == "0" and action == "keep"
                                  for (_i, _d, n, nbytes, action) in rows)
    ok &= re.search(r"^update-size 0$", text, re.M) is not None
    ok &= "holds the same tree - kept" in text
    print("== extract (store): the primary's own tree without the store, and an extra out of img1")
    ps = plan_from_card(out6)
    for i, (part, sub) in enumerate(ps.trees[:2]):
        x = os.path.join(xd, "store-image%d.img" % i)
        extract_image(out6, i, x, plan=ps)
        gx = Geometry.from_file(x)
        ok &= check_stock(x)
        want, _how = card_tree(out6, part, sub, skip=tree_skip(ps, sub))
        got, _how2 = source_tree(x)
        strip = lambda t: ({k: (r.sha256, r.size, r.mode, r.uid, r.gid) for k, r in t.files.items()},
                           dict(t.symlinks), dict(t.dirs))
        ok &= strip(want.tree) == strip(got.tree)
        ok &= not any(n in (".blobs", "img1", "img2") for n in
                      (e[4] for e in debugfs_ls(fs_ref(x, gx.part(3)[1] * SECTOR), "/")))
    print("SELFTEST part 7 (extract)", "PASS" if ok else "FAIL")

    # ---- PART 8: a GROUP card - several images the player meets as one (item 106)
    print("== build (store) with a group: A stock, plus B and C as ONE jukebox card")
    out8 = os.path.join(d, "group.img")
    ok &= main(["build", "--primary", A, "--group", "JUKEBOX|a different set every power-up",
                "--member", B, "--member", C, "--out", out8, "--selector-dir", sel,
                "--size", "content", "--allow-version-mismatch", "--force"]) == 0
    # --layout was never given: a group makes `auto` pick the compact build, because the
    # members are the same title with a few songs changed and each would otherwise cost a
    # full copy
    plan8 = plan_from_card(out8)
    ok &= plan8.layout == "store", plan8.layout
    conf8 = card_conf(out8)
    ok &= [d_ for (d_, _t, _s) in conf8["images"]] == [
        "/dev/mmcblk0p3", "/dev/mmcblk0p3:img1", "/dev/mmcblk0p3:img2"], conf8["images"]
    ok &= len(conf8["groups"]) == 1 and conf8["groups"][0]["members"] == [1, 2], conf8["groups"]
    ok &= conf8["groups"][0]["title"] == "JUKEBOX"
    # THE GROUP LINE SITS WHERE ITS CARD SITS: before image 1, not at the end
    raw8 = debugfs_cat(select_ref(out8), SELECT_DIR + "/images.conf").decode("utf-8")
    kinds8 = [ln.split("=")[0] for ln in raw8.splitlines() if ln[:6] in ("image=", "group=")]
    ok &= kinds8 == ["image", "group", "image", "image"], kinds8
    print("== three trees, but the menu draws two cards")
    rep8 = inspect_card(out8)
    ok &= len(rep8["images"]) == 3 and len(rep8["groups"]) == 1
    ok &= rep8["groups"][0]["members"] == [1, 2] and rep8["groups"][0]["title"] == "JUKEBOX"
    ok &= [im["title_dir"] for im in rep8["images"]] == ["A_title", "B_title", "C_title"]
    b8 = json.loads(debugfs_cat(select_ref(out8), SELECT_DIR + "/" + BUILD_MANIFEST).decode("utf-8"))
    ok &= [im["group"] for im in b8["images"]] == [None, 0, 0], b8["images"]
    ok &= b8["groups"][0]["members"] == [1, 2]
    print("== parts.py --list-games still sees three trees: a group is a MENU idea, not a layout one")
    r8 = subprocess.run([sys.executable, parts_py, "--list-games", out8],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    rows8 = [ln.split() for ln in r8.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]
    ok &= r8.returncode == 0 and [(rw[0], rw[3]) for rw in rows8] == [
        ("3", "A_title"), ("3", "B_title"), ("3", "C_title")], rows8
    ok &= verify_card(out8, verify_plan(out8, [A, B, C]), sel, mode="full")
    print("== --layout multi with a group is refused, and the refusal says what it would have cost")
    buf8 = io.StringIO()
    with contextlib.redirect_stdout(buf8), contextlib.redirect_stderr(buf8):
        rc8 = main(["build", "--primary", A, "--group", "J|x", "--member", B, "--member", C,
                    "--out", os.path.join(d, "nope.img"), "--selector-dir", sel,
                    "--layout", "multi", "--allow-version-mismatch", "--force"])
    ok &= rc8 == 2 and "each cost a full copy" in buf8.getvalue(), (rc8, buf8.getvalue()[-400:])
    print("== a selector with no version string is refused a group= conf")
    sel8 = os.path.join(d, "seldir noversion")
    os.makedirs(sel8, exist_ok=True)
    for name in os.listdir(sel):
        if os.path.isfile(os.path.join(sel, name)):
            shutil.copyfile(os.path.join(sel, name), os.path.join(sel8, name))
    with open(os.path.join(sel8, "codeselect"), "wb") as f:
        f.write(b"#!/bin/sh\necho no version here\n")
    buf8b = io.StringIO()
    with contextlib.redirect_stdout(buf8b), contextlib.redirect_stderr(buf8b):
        rc8b = main(["inject", "--card", out8, "--selector-dir", sel8])
    ok &= rc8b == 2 and "carries no version string" in buf8b.getvalue(), (rc8b, buf8b.getvalue()[-400:])
    print("SELFTEST part 8 (group)", "PASS" if ok else "FAIL")
    ok &= selftest_test_entry(d, sel)
    ok &= selftest_modes(d, sel)
    for layout in ("parts", "store"):
        ok &= selftest_release(d, sel, (layout,))
    print("SELFTEST", "PASS" if ok else "FAIL")
    return bool(ok)


def selftest_test_entry(d, sel):
    """PART 10: THE TEST CARD ENTRY's files (/games/padtest on the primary's p3) through build,
    an update whose Test card list changed, an update that takes the entry off, and inject on
    and off - each leaving exactly the list's files there, none of them in the menu's media,
    and a card verify passes (PAD-1615: an update put them with the media and failed its verify)."""
    print("== the TEST CARD entry")
    ok = Checks()
    V = [make_synthetic_card(os.path.join(d, "T%d.img" % i), "T%d" % i, 0x0E0E0E00 + i, with_fs=True,
                             title="turtles_pro", version="1_59_0", node_fw="1_33_0") for i in range(2)]

    def media_set(name, tests):
        m = synth_media_dir(os.path.join(d, name), 2)
        with open(os.path.join(m, MEDIA_MANIFEST)) as f:
            man = json.load(f)
        for t in tests:
            if t["file"].endswith(".png"):
                synth_png(os.path.join(m, t["file"]), rgb=(len(t["file"]), 1, 2))
            else:
                synth_wav(os.path.join(m, t["file"]))
        man["tests"] = tests
        with open(os.path.join(m, MEDIA_MANIFEST), "w") as f:
            json.dump(man, f)
        return m

    def padtest(card):
        _t, s3, _c = Geometry.from_file(card).part(3)
        ref = fs_ref(card, s3 * SECTOR)
        if not debugfs_exists(ref, "/" + TEST_ENTRY_SUBDIR):
            return None
        return sorted(e[4] for e in debugfs_ls(ref, "/" + TEST_ENTRY_SUBDIR) if e[4] not in (".", ".."))

    def p2_media(card):
        return sorted(e[4] for e in debugfs_ls(select_ref(card), MEDIA_DIR) if e[4] not in (".", ".."))

    def entry(card):
        return bool((card_conf(card, select_ref(card)) or {}).get("test_entry"))

    def verify():
        return main(["verify", "--card", card, "--primary", V[0], "--extra", V[1]]) == 0

    m1 = media_set("entry media one", [{"file": "t1.png", "label": "one", "kind": "image"},
                                       {"file": "s1.wav", "label": "beep", "kind": "sound"}])
    m2 = media_set("entry media two", [{"file": "t2.png", "label": "two", "kind": "image"}])
    card = os.path.join(d, "test entry.img")
    global TEST_ENTRY_HEADROOM
    headroom, TEST_ENTRY_HEADROOM = TEST_ENTRY_HEADROOM, 64 << 10      # a synthetic p3 is a few MB
    try:
        ok &= main(["build", "--primary", V[0], "--extra", V[1], "--out", card, "--selector-dir", sel,
                    "--media-dir", m1, "--layout", "parts", "--force", "--test-entry"]) == 0
        ok &= entry(card) and padtest(card) == ["s1.wav", "t1.png"], padtest(card)
        ok &= not {"t1.png", "s1.wav"} & set(p2_media(card)), p2_media(card)
        ok &= verify()
        ok &= main(["update", "--card", card, "--selector-dir", sel, "--media-dir", m2, "--test-entry"]) == 0
        ok &= entry(card) and padtest(card) == ["t2.png"], padtest(card)
        ok &= "t2.png" not in p2_media(card), p2_media(card)
        ok &= verify()
        ok &= main(["update", "--card", card, "--selector-dir", sel, "--no-test-entry", "--timeout", "9"]) == 0
        ok &= not entry(card) and not padtest(card), padtest(card)
        ok &= main(["inject", "--card", card, "--selector-dir", sel, "--media-dir", m1, "--test-entry"]) == 0
        ok &= padtest(card) == ["s1.wav", "t1.png"], padtest(card)
        ok &= main(["inject", "--card", card, "--selector-dir", sel, "--no-test-entry"]) == 0
        ok &= not entry(card) and not padtest(card), padtest(card)
        ok &= verify()
    finally:
        TEST_ENTRY_HEADROOM = headroom
    print("SELFTEST part 10 (TEST CARD entry)", "PASS" if ok else "FAIL")
    return bool(ok)


#: A stock game_monitor in miniature: the restart loop whose bare "\t$1" line the mode hook
#: replaces (modehook.RUN_LINE).
SYNTH_MONITOR = ("#!/bin/sh\nwhile [ true ] ;\ndo\n\t$1\n\t/usr/local/bin/boot_display&\n"
                 "\tsleep 1\n\tpkill boot_display\ndone\n")


def selftest_modes(d, sel):
    """PART 9 (PAD-226): each image's own custom modes.  A (no modes) + B (mode.so, mode.cfg,
    game.port on its rootfs): read_mode_set finds B's and not A's; inject_into_p2 on A's p2 puts
    B's set at MODES_DIR/img1, an empty MODES_DIR/none, a PADMODE_DIR mountpoint, and hooks
    GAME_MONITOR with its clocks kept; e2fsck clean.  Injecting again with no modes anywhere
    takes MODES_DIR off, leaving the rest alone."""
    import contextlib
    import io
    import modehook
    ok = Checks()
    d = os.path.join(d, "modes")
    os.makedirs(d, exist_ok=True)
    mon = {GAME_MONITOR: SYNTH_MONITOR.encode()}
    so = b"\x7fELF synthetic mode object\n" * 8
    A = make_synthetic_card(os.path.join(d, "A.img"), "A", 0x0A0A0A0A, with_fs=True, p2_files=mon)
    B = make_synthetic_card(os.path.join(d, "B.img"), "B", 0x0B0B0B0B, with_fs=True, p2_files=dict(mon, **{
        PADMODE_DIR + "/mode.so": so, PADMODE_DIR + "/mode.cfg": b"title=ATOMIC BREATH\n",
        PADMODE_DIR + "/game.port": b"port=synthetic\n"}))
    print("== PART 9: per-image custom modes")
    sets = plan_mode_sets([A, B])
    ok &= sets[0] == {}, sets[0]
    ok &= sorted(sets[1]) == ["game.port", "mode.cfg", "mode.so"], sorted(sets[1])
    ok &= sets[1]["mode.so"] == (so, 0o755) and sets[1]["mode.cfg"][1] == 0o644
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        report_modes(sets)
    ok &= "modes image 1: 1 mode file, 0 code modes (carried to %s/img1" % MODES_DIR in buf.getvalue(), buf.getvalue()
    geom = Geometry.from_file(A)
    _t, st, cnt = geom.part(2)
    p2 = os.path.join(d, "A p2.img")
    with open(p2, "wb") as f:
        f.truncate(cnt * SECTOR)
    copy_range(A, st * SECTOR, p2, 0, cnt * SECTOR, "p2", sparse=False, progress=None)
    before = debugfs_stat(p2, GAME_MONITOR)
    conf = render_images_conf(["/dev/mmcblk0p3", "/dev/mmcblk0p7"], ["A", "B"])
    stage = os.path.join(d, "stage one")
    os.makedirs(stage, exist_ok=True)
    inject_into_p2(p2, sel, conf, stage, mode_sets=sets)
    for name in ("mode.so", "mode.cfg", "game.port"):
        ok &= debugfs_cat(p2, "%s/img1/%s" % (MODES_DIR, name)) == sets[1][name][0], name
    ok &= debugfs_stat(p2, "%s/img1/mode.so" % MODES_DIR).get("mode") == 0o755
    ok &= debugfs_exists(p2, MODES_DIR + "/none") and debugfs_ls(p2, MODES_DIR + "/none")[2:] == []
    ok &= not debugfs_exists(p2, MODES_DIR + "/img0")
    ok &= debugfs_exists(p2, PADMODE_DIR) and not debugfs_exists(p2, PADMODE_DIR + "/mode.so")
    hooked = debugfs_cat(p2, GAME_MONITOR).decode()
    ok &= modehook.has_hook(hooked), hooked
    after = debugfs_stat(p2, GAME_MONITOR)
    ok &= all(after.get(k) == before.get(k) for k in ("mtime", "ctime", "atime")), (before, after)
    ok &= e2fsck(p2)[0] == 0
    # what inspect reports per image off the built p2
    ok &= card_mode_summary(p2, 1) == "1 mode file, 0 code modes", card_mode_summary(p2, 1)
    ok &= card_mode_summary(p2, 0) is None and card_mode_summary(p2, 2) is None
    print("== PAD-1386: an update knows when an image's modes are not the card's")
    ok &= mode_sets_moved_on(p2, sets) == []
    other = [dict(x) for x in sets]
    other[1]["mode.so"] = (so + b"v38", other[1]["mode.so"][1])
    ok &= mode_sets_moved_on(p2, other) == [1]
    ok &= mode_sets_moved_on(p2, [{}, {}]) == [1]
    ok &= mode_sets_moved_on(p2, [sets[0], sets[1], {}]) == []
    print("== inject again, the same sets: idempotent")
    stage2 = os.path.join(d, "stage two")
    os.makedirs(stage2, exist_ok=True)
    inject_into_p2(p2, sel, conf, stage2, mode_sets=sets)
    ok &= debugfs_cat(p2, "%s/img1/mode.so" % MODES_DIR) == so
    ok &= debugfs_cat(p2, GAME_MONITOR).decode() == hooked
    print("== a menu-only inject (mode_sets=None) leaves the sets where they are")
    stage3 = os.path.join(d, "stage three")
    os.makedirs(stage3, exist_ok=True)
    inject_into_p2(p2, sel, conf, stage3)
    ok &= debugfs_cat(p2, "%s/img1/mode.so" % MODES_DIR) == so
    print("== rebuilt with no modes anywhere: the sets come off")
    stage4 = os.path.join(d, "stage four")
    os.makedirs(stage4, exist_ok=True)
    inject_into_p2(p2, sel, conf, stage4, mode_sets=[{}, {}])
    ok &= not debugfs_exists(p2, MODES_DIR)
    ok &= mode_sets_moved_on(p2, [{}, {}]) == [] and mode_sets_moved_on(p2, sets) == [1]
    ok &= debugfs_exists(p2, SELECT_DIR + "/images.conf") and e2fsck(p2)[0] == 0
    print("SELFTEST part 9 (modes)", "PASS" if ok else "FAIL")
    ok &= selftest_menu_back(d, sel, A, B, sets, conf)
    return bool(ok)


def selftest_menu_back(d, sel, A, B, sets, conf):
    """PART 9b (PAD-1309): a selector dir carrying padmenu.so.  inject_into_p2 writes it to
    MENU_SO (0755) and gives GAME_MONITOR the multi-boot block (MENU_HOOK_LINES) with its
    clocks kept, whether the images carry modes or not; injecting again writes nothing new; a
    mode-set inject leaves the block as it is.  Without padmenu.so the card is as before."""
    import shutil
    import modehook
    ok = Checks()
    print("== PART 9b: hold BACK to come back to the menu (padmenu.so)")
    selm = os.path.join(d, "seldir menu")
    if os.path.isdir(selm):
        shutil.rmtree(selm)
    shutil.copytree(sel, selm)
    so = b"\x7fELF synthetic padmenu\n" * 8
    with open(os.path.join(selm, "padmenu.so"), "wb") as f:
        f.write(so)
    geom = Geometry.from_file(A)
    _t, st, cnt = geom.part(2)
    p2 = os.path.join(d, "A p2 menu.img")
    with open(p2, "wb") as f:
        f.truncate(cnt * SECTOR)
    copy_range(A, st * SECTOR, p2, 0, cnt * SECTOR, "p2", sparse=False, progress=None)
    before = debugfs_stat(p2, GAME_MONITOR)
    for k, mode_sets in enumerate((None, sets, [{}, {}])):
        stage = os.path.join(d, "stage menu %d" % k)
        os.makedirs(stage, exist_ok=True)
        inject_into_p2(p2, selm, conf, stage, mode_sets=mode_sets)
        mon = debugfs_cat(p2, GAME_MONITOR).decode()
        ok &= modehook.has_menu_hook(mon), (k, mon)
        ok &= modehook.strip_hook(mon) == SYNTH_MONITOR, k
        ok &= debugfs_cat(p2, MENU_SO) == so, k
        ok &= debugfs_stat(p2, MENU_SO).get("mode") == 0o755, k
        after = debugfs_stat(p2, GAME_MONITOR)
        ok &= all(after.get(x) == before.get(x) for x in ("mtime", "ctime", "atime")), (k, before, after)
        ok &= e2fsck(p2)[0] == 0, k
    # a card whose selector dir has no padmenu.so: game_monitor stays stock
    p2s = os.path.join(d, "A p2 plain.img")
    with open(p2s, "wb") as f:
        f.truncate(cnt * SECTOR)
    copy_range(A, st * SECTOR, p2s, 0, cnt * SECTOR, "p2", sparse=False, progress=None)
    stage = os.path.join(d, "stage plain")
    os.makedirs(stage, exist_ok=True)
    inject_into_p2(p2s, sel, conf, stage)
    ok &= debugfs_cat(p2s, GAME_MONITOR).decode() == SYNTH_MONITOR
    ok &= not debugfs_exists(p2s, MENU_SO)
    print("SELFTEST part 9b (menu back)", "PASS" if ok else "FAIL")
    return bool(ok)


class Stopped(Exception):
    """The self-test pulled the plug on an update."""


def selftest_release(d, sel, layouts=("parts", "store")):
    """PART 11 (PAD-2329): the primary moves to a new release and its system goes with it, in
    place.  The card must come out as a fresh build of the new list would, in both layouts; an
    update stopped after any step must read as unfinished and be finished by the next one; a
    release whose partitions lie elsewhere is refused with the card untouched."""
    import contextlib
    import io
    import shutil
    global step_done
    ok = Checks()
    print("== PART 11: the first image on a new release, updated in place")
    d = os.path.join(d, "release")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    old, new, B = (os.path.join(d, n) for n in ("old.img", "new.img", "B.img"))
    make_synthetic_card(old, "A", 71, with_fs=True, title="A_title", version="1_00_0")
    make_synthetic_card(new, "A", 72, with_fs=True, title="A_title", version="1_01_0",
                        p2_files={"/usr/local/NEWLIB": b"only the new release has this" * 40})
    make_synthetic_card(B, "B", 73, with_fs=True, title="B_title", version="1_00_0")
    flags = ["--selector-dir", sel, "--allow-version-mismatch"]
    cache = ["--cache-dir", os.path.join(d, "cache")]
    base = os.path.join(d, "base.img")
    keep = b"a picture this list's owner chose" * 30

    def system_of(card):
        """What the primary gives a card outside the games: boot area, p1, p5, p6."""
        uc = _used_copy()
        with open(card, "rb") as f:
            return [uc.run_pass(_reads(f, system_range(card, n)[0]), uc.schedule(system_ranges(new, n), []))[0]
                    for n in (0, 1, 5, 6)]

    def check(card, want, tag):
        good = Checks()
        rec, fresh = read_trees(card), read_trees(want)
        good &= not rec.dirty and rec.primary == fresh.primary == primary_identity(new), (tag, rec.primary)
        good &= [i.tree for i in rec.images] == [i.tree for i in fresh.images], tag
        good &= [i.get("version") for i in json.loads(read_select_file(select_ref(card), BUILD_MANIFEST))["images"]] \
            == ["1.01.0", "1.00.0"], tag
        good &= system_of(card) == system_of(want) == system_of(new), tag
        good &= p2_digest(card) == p2_digest(new), tag
        ref = select_ref(card)
        good &= debugfs_cat(ref, MEDIA_DIR + "/kept.png") == keep, tag
        good &= debugfs_cat(ref, SELECT_DIR + "/images.conf") == \
            debugfs_cat(select_ref(base), SELECT_DIR + "/images.conf"), tag
        good &= verify_card(card, verify_plan(card, [new, B]), sel, mode="full"), tag
        return bool(good)

    for layout in layouts:
        for path in (base, os.path.join(d, "fresh.img")):
            first = old if path == base else new
            ok &= main(["build", "--primary", first, "--extra", B, "--out", path, "--force", "--layout", layout]
                       + flags + cache) == 0
        want = os.path.join(d, "fresh.img")
        art = os.path.join(d, "kept.png")
        with open(art, "wb") as f:
            f.write(keep)
        debugfs_write_script(select_ref(base), ["mkdir " + MEDIA_DIR, "write %s %s/kept.png" % (dq(art), MEDIA_DIR)])
        write_p2_sidecar(base)
        args = lambda card: ["update", "--card", card, "--primary", new, "--extra", B] + flags + cache

        def fresh_copy(name):
            card = os.path.join(d, name)
            for f in os.listdir(d):
                if f.startswith(name):
                    os.unlink(os.path.join(d, f))
            subprocess.run(["cp", "--sparse=always", base, card], check=True)
            return card
        card = fresh_copy("card.img")
        before = md5_file(card)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(args(card) + ["--dry-run"])
        ok &= rc == 0 and "update-system yes" in buf.getvalue().splitlines(), buf.getvalue()[-2000:]
        ok &= md5_file(card) == before
        steps, real = [], step_done
        try:
            step_done = steps.append
            ok &= main(args(card)) == 0
            ok &= check(card, want, layout)
            ok &= steps[:1] == ["p2"] and "p1" in steps and any(x.startswith("sync") for x in steps), steps
            print("== %s: stopped after each of %s, then finished" % (layout, ", ".join(steps)))
            for at in steps:
                card = fresh_copy("cut.img")

                def stop(name, at=at):
                    if name == at:
                        raise Stopped(at)
                step_done = stop
                try:
                    main(args(card))
                    ok &= False, "not stopped at %s" % at
                except Stopped:
                    pass
                step_done = real
                ok &= bool(read_trees(card).dirty), at
                ok &= not verify_card(card, verify_plan(card, [new, B]), sel, mode="full"), at
                ok &= md5_file(system_backup_path(card, 2)) == \
                    md5_range(base, *p2_range(base)), "the backup is not the old p2 (%s)" % at
                ok &= main(args(card)) == 0, at
                ok &= md5_file(system_backup_path(card, 2)) == md5_range(base, *p2_range(base)), at
                ok &= check(card, want, "%s cut at %s" % (layout, at))
        finally:
            step_done = real
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(args(card) + ["--dry-run"])
        ok &= rc == 0 and "update-system yes" not in buf.getvalue(), "nothing is left to carry"
    print("== a release with a smaller games partition: refused on a normal card, carried on a compact one")
    moved = os.path.join(d, "moved.img")
    shutil.copyfile(new, moved)
    with open(moved, "r+b") as f:
        f.seek(0x1BE + 2 * 16 + 12)
        count = struct.unpack("<I", f.read(4))[0]
        f.seek(-4, 1)
        f.write(struct.pack("<I", count - 8))
    card = fresh_copy("card.img")
    before = md5_file(card)
    rc = main(["update", "--card", card, "--primary", moved, "--extra", B] + flags)
    if layout == "parts":
        ok &= rc == 2 and md5_file(card) == before, rc
    else:
        ok &= rc == 0 and system_of(card) == system_of(new), rc
    print("SELFTEST part 11 (release: %s)" % ", ".join(layouts), "PASS" if ok else "FAIL")
    return bool(ok)


def selftest_modes_alone(d, selector_file=None, part=None):
    """`selftest --only modes`/`release`: one part with its own stand-in selector dir."""
    need_tools("debugfs", "e2fsck", "mke2fs")
    d = os.path.join(d, "self test")
    sel = os.path.join(d, "seldir")
    os.makedirs(sel, exist_ok=True)
    with open(os.path.join(sel, "codeselect"), "wb") as f:
        f.write(open(selector_file, "rb").read() if selector_file
                else b"#!/bin/sh\n# codeselect 3.0 (selftest stand-in)\necho '[select] chose 0 selftest'\n")
    with open(os.path.join(sel, "select.sh"), "w", newline="\n") as f:
        f.write("#!/bin/sh\n# selftest placeholder\nexit 0\n")
    return (part or selftest_modes)(d, sel)


def selftest_crash(card):
    """The crash drill's child: take the dirty flag and a mounted loop of p7, start a slow write,
    say so, and wait to be killed."""
    rec = read_trees(card)
    rec.dirty = [7]
    write_trees(card, rec)
    _t, st, cnt = Geometry.from_file(card).part(7)
    lm = LoopMount(card, st * SECTOR, cnt * SECTOR)
    mp = lm.__enter__()
    tmp = os.path.join(mp, "img1", "C_title", "big.bin" + TMP_MARK_CHILD)
    with open(tmp, "wb") as f:
        print("mounted %s" % mp, flush=True)
        while True:
            f.write(b"x" * 4096)
            f.flush()
            time.sleep(0.05)


# ============================================================================= CLI
class _OrderedImage(argparse.Action):
    """--extra / --group / --member / --members-list, IN THE ORDER THEY WERE TYPED.

    A group names its members by image index, and the only thing that fixes an index is
    where the flag sat on the command line - `--group X --member A --member B` means A
    and B are the group's, and the next `--extra` closes it.  argparse's `append` throws
    that ordering away, which is why this exists.

    The action only records; :func:`resolve_image_args` turns the record into
    ``args.extra`` and ``args.groups`` after parsing.  It deliberately never mutates the
    list argparse handed it: that list is the parser's own `default=[]` object, and
    appending to it would leak into the next parse in the same process."""

    def __call__(self, parser, namespace, values, option_string=None):
        order = list(getattr(namespace, "image_order", None) or [])
        order.append((option_string.lstrip("-"), values))
        namespace.image_order = order


def read_members_list(path):
    """One image path per line; blanks and # comments skipped.  For a folder of forty
    song-set variants, which is not a command line anybody should have to type."""
    out = []
    with open(path, "r") as f:
        for raw in f:
            line = raw.strip()
            if line and not line.startswith("#"):
                out.append(line)
    if not out:
        raise Refused("--members-list %s names no image" % path)
    return out


def resolve_image_args(args):
    """Turn the recorded flag order into (extras, groups) and put both on `args`.

    Every image is still an --extra to the rest of this tool: a member IS an image line,
    which is the whole reason select.sh and the choice file never learned that groups
    exist.  What the group adds is a card drawn in front of several of them."""
    order = getattr(args, "image_order", None)
    if order is None:
        args.groups = []
        return args
    extras, groups, open_group = [], [], None
    for kind, value in order:
        if kind == "extra":
            open_group = None
            extras.append(value)
        elif kind == "group":
            title, _sep, subtitle = value.partition("|")
            open_group = {"title": title.strip(), "subtitle": subtitle.strip(), "members": []}
            groups.append(open_group)
        elif kind == "group-over":
            # A GROUP OVER IMAGES THAT ARE ALREADY ON THE CARD.  It adds no games:
            # it puts one more CARD in front of games that keep their own, which is
            # "surprise me, or pick one" (David, 2026-09-10).  Its place in the menu
            # is where the flag sat, which is why this is an ordered action at all.
            spec, _sep, rest = value.partition("|")
            title, _sep, subtitle = rest.partition("|")
            # '@P' after the range names the place outright.  The flag's own place
            # cannot say "before image 0": the primary is not an ordered flag, so the
            # first place a flag can sit is after it - and a random card at the TOP of
            # the menu came out second (PAD-202).
            spec, at, where = spec.partition("@")
            if at:
                try:
                    pos = int(where)
                except ValueError:
                    raise Refused("--group-over %r: '@%s' is not an image index" % (value, where))
            else:
                pos = len(extras) + 1
            open_group = None
            groups.append({"title": title.strip(), "subtitle": subtitle.strip(),
                           "members": parse_member_spec(spec), "keep": True,
                           "pos": pos})
        elif kind in ("member", "members-list"):
            if open_group is None:
                raise Refused("--%s must follow a --group" % kind)
            for path in ([value] if kind == "member" else read_members_list(value)):
                extras.append(path)
                open_group["members"].append(len(extras))     # image 0 is the primary
    args.extra = extras
    args.groups = [g for g in groups]
    # ...and HOW EACH ONE PICKS, by group index: a card's rule is not ordered
    # against the images the way its members are, so it is named rather than
    # positioned.
    for spec in getattr(args, "group_roll", None) or []:
        idx, sep, mode = str(spec).partition("=")
        if not sep or not idx.strip().isdigit():
            raise Refused("--group-roll %r: expected G=MODE, where G is a group index" % (spec,))
        g = int(idx.strip())
        if not (0 <= g < len(args.groups)):
            raise Refused("--group-roll %d: there is no group %d (%d given)"
                          % (g, g, len(args.groups)))
        args.groups[g]["roll"] = check_roll(mode)
    return args


def _add_images(s, out_flag, reach_flag=True, layout_flag=True):
    s.add_argument("--primary", required=True, help="the image whose p1/p2/p3/p5/p6 the card gets (index 0)")
    s.add_argument("--extra", action=_OrderedImage, default=[], metavar="IMG",
                   help="an extra image (its games partition becomes p7 [parts layout] or p7/imgN [multi layout])")
    _add_group_flags(s)
    if out_flag:
        s.add_argument(out_flag, required=True, help="the multi-image card image")
    if layout_flag:
        s.add_argument("--layout", choices=LAYOUTS, default="auto",
                       help="parts = one extra as p7 verbatim; multi = every extra as a tree inside one ext4 p7; "
                            "auto = parts for one extra, multi for two or more; store = EXPERIMENTAL, opt-in "
                            "(item 95): the primary's p3 grown to hold every extra as img1/, img2/ ... and one "
                            "store of the files the images share (root only; never USB-update such a card)")
    if reach_flag:
        _add_reach_flag(s)


def _add_group_flags(s):
    """A GROUP CARD (item 106): several images shown as one card, which boots a member at
    random on every power-up and never the one it booted last.  The flags are ORDERED
    against --extra: --group opens one, the --member flags after it fill it, and the next
    --extra or --group closes it."""
    s.add_argument("--group", action=_OrderedImage, metavar="TITLE|SUBTITLE",
                   help="open a GROUP card: the --member images after this are shown as one card, "
                        "which boots a different one of them every power-up (repeatable; forces "
                        "--layout store, since the members would otherwise each cost a full copy)")
    s.add_argument("--member", action=_OrderedImage, metavar="IMG",
                   help="an image inside the --group just opened (repeatable; at least two per group)")
    s.add_argument("--members-list", action=_OrderedImage, metavar="FILE",
                   help="add every image named in FILE (one path per line, # comments skipped) to the "
                        "--group just opened - a folder of forty song-set variants is not a command line")
    s.add_argument("--group-over", action=_OrderedImage, metavar="A-B|TITLE|SUBTITLE",
                   help="a random card over images ALREADY on the card (0-based, e.g. '1-2|RANDOM|pick "
                        "one or let it roll'): it adds no games and those images KEEP their own cards, "
                        "so the menu offers the builds and a 'surprise me' beside them. Its place in "
                        "the menu is where this flag sits among the --extra ones, or '@P' after the "
                        "range ('0-5@0|...') to sit before image P - '@0' is the top of the menu")
    s.add_argument("--group-roll", action="append", default=[], metavar="G=MODE",
                   help="how random card G picks: not-last (never the one it booted last - "
                        "the default), any (the dice, repeats and all), or shuffle (every "
                        "member once before any of them comes round again)")
    s.add_argument("--default-card", type=int, metavar="N",
                   help="highlight CARD N (menu order) rather than an image - the only way to name a "
                        "--group-over card, whose members all keep cards of their own")


def _add_reach_flag(s):
    s.add_argument("--allow-unreachable", action="store_true",
                   help="accept a parts layout with an image past p7 (the machine's kernel exposes p1..p7 only; "
                        "the emulator can still run it)")


def _add_conf_flags(s):
    s.add_argument("--selector-dir", help="directory holding codeselect (ARM binary), select.sh and optionally font.ttf")
    s.add_argument("--media-dir", help="directory holding media.json (selectmedia.py prepare) and the art/anim/sound files it names")
    s.add_argument("--titles", help="';'-separated titles, one per image (index order)")
    s.add_argument("--subtitles", help="';'-separated subtitles, one per image")
    s.add_argument("--own-scores", metavar="NAMES",
                   help="';'-separated, one per image: a store name gives that image high scores (and "
                        "settings and audits) of its own on the machine, '' leaves it sharing the title's "
                        "store (images.conf scores=; PAD-226). Images given the same name share that store. "
                        "An existing card's are kept when absent; --own-scores '' makes every image share")
    s.add_argument("--hiscores", metavar="NAMES",
                   help="';'-separated, one per image: the high-score table it plays into, apart from "
                        "where its settings are (images.conf hiscores=; PAD-1194). Images of one game given "
                        "the same name share one table even when each keeps its own settings; the selector "
                        "hands the table from the image that played last to the one that boots. '' = its "
                        "scores stay with its settings. Kept from an existing card when absent; "
                        "--hiscores '' clears them all")
    s.add_argument("--timeout", type=int, help="images.conf timeout in seconds (default 15; 0 = wait for ever)")
    s.add_argument("--back-hold", dest="back_hold", type=int, default=None,
                   help="seconds BACK held in a game restarts into the menu (0 = off; card default 3)")
    s.add_argument("--boot-menu", dest="boot_menu", choices=BOOT_MENUS, default=None,
                   help="how the menu is reached: 'menu' at power-up (the default), 'flipper' also by the right "
                        "flipper held 5 s in attract with no game on, 'hidden' only that way (a short screen at "
                        "power-up: hold the right flipper for the menu). Kept from an existing card when absent")
    s.add_argument("--menu-rows", dest="menu_rows", action="store_true",
                   help="let the games' service menus change the boot menu: their BOOT MENU (Off / On) and BOOT "
                        "MENU TIMER rows, the last change in any game winning (images.conf menu_rows=on)")
    s.add_argument("--no-menu-rows", dest="no_menu_rows", action="store_true",
                   help="the boot menu as the card says, whatever the service menus say (without either flag a "
                        "card keeps what it has)")
    s.add_argument("--flip-guard", dest="flip_guard", type=int, default=None,
                   help="seconds the flippers must have been off (no game on) before the right flipper's hold "
                        "counts (0-%d; card default 60)" % FLIP_GUARD_MAX)
    s.add_argument("--test-entry", dest="test_entry", action="store_true",
                   help="add a TEST CARD entry to the menu: the test card screens, its files (the media "
                        "set's test items with a kind) in /games/%s on the primary's games partition. "
                        "It is the last image line, so --default can name it" % TEST_ENTRY_SUBDIR)
    s.add_argument("--no-test-entry", dest="no_test_entry", action="store_true",
                   help="take the TEST CARD entry off (without either flag a card keeps what it has)")
    s.add_argument("--heading", metavar="TEXT",
                   help="images.conf heading=TEXT - the line across the top of the menu (the selector's "
                        "own '%s' when no card ever set one; --heading '' leaves the top bare); an "
                        "existing card's is kept when absent" % DEF_HEADING)
    s.add_argument("--text-size", choices=list(TEXT_SIZES),
                   help="images.conf text_size= - how big a card's title and subtitle are drawn: "
                        "uniform (one size for the whole menu, the largest every card's text fits "
                        "at) or per-card (each card fits its own); an existing card's is kept when "
                        "absent, and a card that says neither draws uniform")
    s.add_argument("--counter", choices=list(COUNTERS),
                   help="images.conf counter= - whether the '<  N / M  >' line under the cards "
                        "is drawn (only a carousel of five cards or more has one); an existing "
                        "card's is kept when absent, and a card that says neither draws it")
    s.add_argument("--editions", action="store_true",
                   help="images.conf edition= (PAD-495): every image is an edition of one game, in "
                        "order, and the game's own EDITION setting (Adjustments > Machine Settings > Attract Mode, put "
                        "there by each edition's Write) picks the one that boots at the next "
                        "power-up; no menu is shown. Every image must carry EDITION for exactly "
                        "this many editions")
    s.add_argument("--no-editions", action="store_true",
                   help="take edition= off a card of editions: its menu comes back")
    s.add_argument("--settings", choices=list(SETTINGS_WORDS),
                   help="images.conf settings= - whether the SETTINGS card (color correction on "
                        "the machine) ends the menu when an image can be adjusted (PAD-307); an "
                        "existing card's is kept when absent, and a card that says neither has it")
    s.add_argument("--countdown-word", metavar="TEXT",
                   help="images.conf countdown_word=TEXT - the first word of the countdown line "
                        "(the selector's own '%s <title> in 9 s' when no card ever set one; "
                        "--countdown-word '' leaves the title and the seconds alone); an "
                        "existing card's is kept when absent" % DEF_COUNTDOWN_WORD)
    s.add_argument("--footer", metavar="TEXT",
                   help="images.conf footer=TEXT - the instructions line under the cards, the one "
                        "naming the buttons (the selector's own wording when no card ever set one, "
                        "which is the only form that follows a machine's Action button; --footer '' "
                        "leaves the line off); an existing card's is kept when absent")
    s.add_argument("--footer-own", action="store_true",
                   help="images.conf: take footer= off the card again, so the selector's own "
                        "instructions line is drawn (the third answer --footer cannot spell)")
    s.add_argument("--default", type=int, help="images.conf default index (default 0)")
    s.add_argument("--volume", type=int, help="images.conf volume 0-100 (software mix gain; overrides media.json)")
    s.add_argument("--mixer-volume", type=int, help="images.conf mixer_volume 0-63 (the game's codec curve on selem PCM; only when set)")
    s.add_argument("--machine-volume", action="store_true",
                   help="images.conf volume=machine: the menu plays at the machine's own MASTER VOLUME SETTING, "
                        "read off the card's /data/nv mirror (the default image's title names the store and the "
                        "factory level for a machine with no store yet); --volume is then only the preview's")
    s.add_argument("--theme", help="the menu's colours: one of codeselect/themes.json's names, or custom "
                                   "(the default theme plus --color overrides); an existing card's is kept when absent")
    s.add_argument("--color", action="append", metavar="ROLE=RRGGBB",
                   help="one colour on top of the theme (repeatable; the roles are in themes.json)")
    s.add_argument("--conf", help="use this images.conf verbatim instead of generating one")
    s.add_argument("--debug-log", action="store_true",
                   help="DEVELOPMENT ONLY: images.conf log=%s - the selector writes its diagnostics to the card "
                        "(a fresh file each boot, the previous boot's kept as .1, 1 MiB at most). Without it the "
                        "menu writes nothing to /dump; an inject without it turns a card's log off again" % CARD_LOG)


def _bypass_after_build(card, plan):
    print("== validator bypass")
    return bypass_card(card, plan)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("plan", help="print the layout + byte totals; writes nothing")
    _add_images(s, None)
    s.add_argument("--media-dir", help="as for build: check the menu media too and print its per-image "
                                       "cost beside the games' (media-size rows)")
    s.add_argument("--size", choices=list(STORE_SIZES), help="as for build (the store layout is sized by it)")
    s.add_argument("--cache-dir", help="where hashed source manifests are kept (the store layout hashes to plan)")
    s = sub.add_parser("check-stock", help="regenerate a stock card's tables with this writer and byte-compare")
    s.add_argument("image")
    s = sub.add_parser("build", help="write the sparse multi card and inject the selector into p2")
    _add_images(s, "--out")
    _add_conf_flags(s)
    s.add_argument("--size", choices=list(STORE_SIZES), help="fill the multi layout's p7 - or the store layout's "
                   "p3 - to the end of this Stern image size (room for later updates and images without a "
                   "re-layout); default: content-sized for multi, the smallest class that fits for store "
                   "('content' = just the content plus a small headroom)")
    s.add_argument("--cache-dir", help="where hashed source manifests are kept (default: the Windows TEMP "
                   "directory's %s seen from WSL, or $MULTIBOOT_CACHE)" % CACHE_DIRNAME_HINT)
    s.add_argument("--bypass-validation", action="store_true",
                   help="neuter Stern's game validator in EVERY games tree on the output card (+ refresh its .sidx record)")
    s.add_argument("--allow-version-mismatch", action="store_true",
                   help="build a card whose images are NOT the same game code - a different game code version, "
                        "a different title, or a different node board firmware set. Read the refusal first: it "
                        "says what each of those costs")
    s.add_argument("--no-inject", action="store_true", help="only copy + tables; leave p2 stock")
    s.add_argument("--dd", action="store_true", help="copy the ranges with dd bs=16M conv=sparse instead of python")
    s.add_argument("--force", action="store_true", help="overwrite an existing --out")
    s.add_argument("--workdir", help="scratch directory for the p2 extract and the multi layout's tree + p7 image (default: beside --out)")
    s = sub.add_parser("testcard", help="PAD-1279: a small TEST CARD - the menu's Settings screens "
                                        "(Color correction, Test pictures) and no game, made from any "
                                        "Spike 2 card's boot and rootfs")
    s.add_argument("--primary", required=True, help="any stock Spike 2 card image (.raw)")
    s.add_argument("--out", required=True)
    s.add_argument("--selector-dir", required=True, help="as for build: the built selector to inject")
    s.add_argument("--media-dir", help="selectmedia.py prepare's output: its test pictures go on the card")
    s.add_argument("--color", default="", help="the profile Color correction starts from, "
                                               "'gamma r g b|gain r g b|lift r g b|saturation[|name]' "
                                               "(default: No change)")
    s.add_argument("--p3-mib", type=int, default=0,
                   help="make the test files partition (p3) at least this many MiB: room for test "
                        "files sent later over the network (default: just what its own files need)")
    s.add_argument("--workdir")
    s = sub.add_parser("inject", help="redo only the p2 injection on an existing multi card (idempotent)")
    s.add_argument("--card", required=True, help="the multi card to modify IN PLACE")
    _add_conf_flags(s)
    s.add_argument("--primary", help="RECORD this path as image 0's source in build.json; nothing is read "
                                     "from it (without it the card's own build.json is carried through)")
    s.add_argument("--extra", action=_OrderedImage, default=[], metavar="IMG",
                   help="RECORD this path as the next image's source in build.json (repeatable); nothing is read from it")
    _add_group_flags(s)
    _add_reach_flag(s)
    s = sub.add_parser("inspect", help="read a finished card back: table, menu, provenance, media, validator state")
    s.add_argument("--card", required=True, help="the card to read (READ-ONLY; nothing is written to it)")
    s.add_argument("--json", action="store_true", dest="as_json",
                   help="print ONE JSON object on stdout instead of the table (the GUI's 'Load card' reads it)")
    s.add_argument("--media-out", help="also extract the card's media directory + media.json into this directory "
                                       "(give it a per-card scratch directory: nothing there is deleted)")
    s = sub.add_parser("extract", help="write an image of a multi-boot card back out as a card of its own (a "
                                       "stock-shaped .raw: its games tree as p3, the boot menu taken out of p2) - "
                                       "the source a rebuild, an update or an added image needs when the .raw the "
                                       "card was built from is not on this machine")
    s.add_argument("--card", required=True, help="the multi-boot card to read (nothing is written to it)")
    s.add_argument("--image", type=int, action="append", default=[], metavar="N",
                   help="the image to write out (0 = the primary); repeatable; default: every image")
    s.add_argument("--out", help="the .raw to write ONE --image to")
    s.add_argument("--out-dir", help="the directory the images are written into, each named after the .raw the "
                                     "card records it was built from (else <card>.imageN.raw)")
    s.add_argument("--media-out", help="also copy the card's menu media (pictures, clips, sounds, media.json) "
                                       "into this directory, flat")
    s.add_argument("--force", action="store_true", help="overwrite an output that exists")
    s.add_argument("--workdir", help="scratch directory (default: beside the output)")
    s = sub.add_parser("bypass", help="apply the validator bypass to every games tree on an existing card (in place)")
    s.add_argument("--card", required=True, help="the card to modify IN PLACE")
    s.add_argument("--dry-run", action="store_true", help="report every tree's state; write nothing")
    s = sub.add_parser("verify", help="check an existing multi card against its sources")
    s.add_argument("--card", required=True)
    _add_images(s, None, reach_flag=False, layout_flag=False)
    s.add_argument("--selector-dir", help="also compare the injected files against this directory")
    s.add_argument("--media-dir", help="also compare the media files against this directory")
    s.add_argument("--quick", action="store_true",
                   help="re-hash a sample of each recorded tree (plus its game and .sidx) instead of every file")
    s = sub.add_parser("update", help="write ONLY what changed since the card was built - in place, in about a "
                                      "minute (root: a loop mount of the card's partitions)")
    s.add_argument("--card", required=True, help="the multi card to update IN PLACE")
    s.add_argument("--primary", help="image 0's source (default: what the card's build.json recorded)")
    s.add_argument("--extra", action=_OrderedImage, default=[], metavar="IMG",
                   help="the extra images in their new order (default: what build.json recorded)")
    _add_group_flags(s)
    _add_conf_flags(s)
    s.add_argument("--bypass-validation", action="store_true",
                   help="neuter Stern's validator in every tree whose game changed (the others keep their state)")
    s.add_argument("--restore-validation", action="store_true",
                   help="put the SOURCE's own game and .sidx back on every tree this tool bypassed, so the validator "
                        "runs again (item 98: a bypassed image never re-grades, so a GAME VALIDATION ERROR an earlier "
                        "card left in the machine's NVRAM stays latched; a pristine image re-grades P and clears it, "
                        "and Insider Connected sees a genuine game); the other trees keep their state")
    s.add_argument("--allow-version-mismatch", action="store_true", help="as for build")
    s.add_argument("--dry-run", action="store_true", help="say what an update would write; write nothing")
    s.add_argument("--expect-bytes", type=int,
                   help="refuse when the update would write more than this (x1.1 + 64 MiB): the number a dialog "
                        "showed before the press")
    s.add_argument("--cache-dir", help="where hashed manifests are kept (see build)")
    s.add_argument("--workdir", help="scratch directory (default: beside --card)")
    s.add_argument("--no-verify", action="store_true", help="skip the verify pass after the update")
    s = sub.add_parser("selftest", help="synthetic end-to-end test (needs debugfs/mke2fs/e2fsck/sfdisk/fdisk)")
    s.add_argument("dir")
    s.add_argument("--selector", help="any small file to stand in for the codeselect binary")
    s.add_argument("--only", choices=["modes", "release-parts", "release-store"],
                   help="run one part alone (modes = PART 9, PAD-226; release-* = PART 11, PAD-2329, one "
                        "layout; in directories of their own they can run side by side)")
    argv = list(sys.argv[1:]) if argv is None else list(argv)
    if argv and argv[0] == "selftest-crash":          # the selftest's own child, not a subcommand
        selftest_crash(argv[1])
        return 0
    a = ap.parse_args(argv)
    resolve_image_args(a)          # --extra/--group/--member in the order they were typed
    try:
        if a.cmd == "plan":
            meter = None
            if resolve_layout(a.layout, len(a.extra), a.groups, edits=count_edits(a.extra)) == "store":
                # the store plan HASHES every image (the first time; the cache answers after):
                # the meter's lines are what the app's size strip shows meanwhile
                PROGRESS.start(measure_total([a.primary] + list(a.extra)), "measuring")
                meter = PROGRESS
            plan = make_plan(a.primary, a.extra, a.layout, size_class=a.size, cache_dir=a.cache_dir,
                             progress=meter, groups=a.groups)
            if meter is not None:
                meter.finish()
            # the media is checked HERE, not after the layout, so `plan` says
            # the same thing `build` would refuse with - before anything is
            # copied (item 105)
            media = plan_media(a.media_dir, len(plan.trees)) if a.media_dir else None
            print_plan(plan, media, getattr(a, "groups", None))
            check_reachable(plan, a.allow_unreachable)
            recs = plan_identities(plan, progress=None)
            try:                                 # plan writes nothing, so it reports and does
                report_versions(recs)            # not refuse - but it says what build will do
            except Refused as e:
                print("\n== build will REFUSE this card\n%s" % e)
            report_modes(plan_mode_sets([plan.primary] + list(plan.extras)))
        elif a.cmd == "check-stock":
            return 0 if check_stock(a.image) else 1
        elif a.cmd == "build":
            check_output_path(a.out, [a.primary] + a.extra + [a.conf, a.selector_dir, a.media_dir], force=a.force)
            check_card_writable(a.out)          # a --force over a read-only or held-open card
            if not a.no_inject and not a.selector_dir:
                raise Refused("build needs --selector-dir (or --no-inject)")
            # THE GROUPS REACH THE PLANNER, not only the conf: --layout auto picks the
            # compact build when one exists, and parts/multi with one is refused. Without
            # this the gate is dead and a group quietly lands on a multi card, where every
            # member costs a full copy - which is the whole thing it exists to prevent.
            plan = make_plan(a.primary, a.extra, a.layout, size_class=a.size,
                             cache_dir=a.cache_dir, groups=a.groups)
            print_plan(plan, groups=a.groups)
            check_reachable(plan, a.allow_unreachable)       # before a byte is written
            if plan.layout == "store":
                ok, why = loop_available()
                if not ok:
                    raise Refused("--layout store grows the primary's games partition and writes the store through "
                                  "a loop mount; it cannot here: %s" % why)
                if a.no_inject:
                    raise Refused("--layout store needs its record on the card: drop --no-inject")
                need_tools("resize2fs")
            if not a.extra:
                say("WARNING: no --extra given; building a one-image card")
            versions = plan_identities(plan)                 # read off the SOURCE images...
            report_versions(versions, a.allow_version_mismatch)  # ...and refuse before --out exists
            # PAD-226: each image's own custom modes, off each source's rootfs, before the copy
            mode_sets = plan_mode_sets([plan.primary] + list(plan.extras))
            report_modes(mode_sets)
            workdir = a.workdir or os.path.dirname(os.path.abspath(a.out))
            os.makedirs(workdir, exist_ok=True)
            conf = media = manifests = None
            trees = None
            if not a.no_inject:
                if a.media_dir:
                    # the TEST CARD entry's own files go to p3, not with the menu's media
                    media = plan_media(a.media_dir, len(plan.trees), tests_apart=bool(a.test_entry))
                    for name in media["files"]:
                        say("media %s: %s" % (name, media["kinds"][name]))
                    say("media: %d files, %s" % (len(media["files"]), _gb(media["total"])))
                conf = conf_for_plan(plan, a, media=media,          # generated (and validated) before the long copy
                                     colours=plan_colours(versions))
                manifests = selector_manifests(plan, conf, a.media_dir, [a.primary] + list(a.extra),
                                               versions=versions)
                stage_selector(a.selector_dir, tempfile.mkdtemp(prefix="mkmulticard.chk."), conf, hook_game_script(SYNTH_GAME),
                               media["files"] if media else None, manifests)
                print("== images.conf to inject\n" + conf.rstrip())
                print("== %s\n%s" % (BUILD_MANIFEST, manifests[BUILD_MANIFEST].rstrip()))
            if a.bypass_validation:
                _stern_plugins()                                  # refuse up front, not after the copy
            for x, g in zip(plan.extras, plan.extra_geoms):
                t2, s2, c2 = g.part(2)
                same = same_rootfs(x, a.primary, a.cache_dir)
                say("extra %s rootfs (p2) == primary rootfs: %s" % (_editsource().describe(x), "YES" if same else
                    "NO - only its games partition is carried; its rootfs changes are NOT on this card"))
            t0 = time.monotonic()
            tmp = None
            # THE RECORD (item 93): every source's tree hashed (or taken from the cache) before
            # the copy, so the card can say what is on it and a later update knows what moved.
            if not a.no_inject:
                trees = record_sources(plan, a.cache_dir, defer=not a.dd)
            need_materializer(plan, a.selector_dir if not a.no_inject else None)
            # THE METER STARTS HERE - the last moment before anything long happens and the
            # first at which every number it needs is known.  Everything above this line
            # refuses in seconds; everything below is the hour the GUI had nothing to show for.
            PROGRESS.start(build_work_bytes(plan), "preparing")
            try:
                if plan.layout == "multi":
                    p7img, tmp = build_multi_partition(plan, workdir)
                    plan = plan.with_multi_src(p7img)
                copied = build_image(plan, a.out, use_dd=a.dd)
            finally:
                if tmp:
                    shutil.rmtree(tmp, ignore_errors=True)
            say("copy + tables took %.0f s" % (time.monotonic() - t0))
            drop_stale_sidecars(a.out, keep=())
            for n, got in sorted(copied.items()):
                write_used_sidecar(a.out, n, got.pieces, got.digests)
            if trees is not None:
                record_copied(plan, trees, copied, a.cache_dir)
            if plan.layout == "store":
                build_store(plan, a.out, trees)
                if a.bypass_validation:
                    bypass_store(a.out, plan, trees)
                trees.synced = [3]                       # written in place: held to the record, never a range md5
            # THE BYPASS BEFORE THE RECORD IS INJECTED (item 90): it patches the game ELF and
            # that tree's .sidx with a raw write, so those two files stop being the source's
            # bytes the record was taken from.  Its digests go into the record below; without
            # them verify re-hashes the card and reports exactly those two files as differing.
            bypassed = {}
            if a.bypass_validation and plan.layout != "store":
                _states, bypassed = _bypass_after_build(a.out, plan)
            if plan.layout == "multi" and plan.multi_part.num not in copied:
                say("p%d md5 %s recorded in %s" % (plan.multi_part.num, write_part_sidecar(a.out, plan.multi_part.num),
                                                  sidecar_path(a.out, plan.multi_part.num)))
            if trees is not None:
                done = record_bypass_digests(trees, bypassed)
                if done:
                    say("%s holds the patched game and .sidx of image%s %s" % (
                        TREES_MANIFEST, "s" if len(done) > 1 else "", ", ".join(str(i) for i in done)))
            if a.test_entry and media and media.get("test_files"):
                put_test_entry_files(a.out, media["test_files"])
            if not a.no_inject:
                t1 = time.monotonic()
                PROGRESS.step("writing the menu into the card")
                manifests = selector_manifests(plan, conf, a.media_dir, [a.primary] + list(a.extra),
                                               versions=versions, trees=trees)
                inject_card(a.out, a.selector_dir, conf, workdir=workdir, media_files=media["files"] if media else None,
                            replace_media=bool(a.media_dir), manifests=manifests, mode_sets=mode_sets)
                say("injection took %.0f s" % (time.monotonic() - t1))
            else:
                # stock p2, still recorded: verify then has something to hold p2 against
                say("p2 md5 %s recorded in %s" % (write_p2_sidecar(a.out), p2_sidecar_path(a.out)))
            PROGRESS.finish()
            say("wrote %s: %d bytes apparent%s in %.0f s" % (a.out, plan.total_bytes,
                allocation_note(a.out), time.monotonic() - t0))
            if conf:
                print(conf.rstrip())
        elif a.cmd == "testcard":
            if a.p3_mib < 0:
                raise Refused("--p3-mib %d: a size is 0 or more MiB" % a.p3_mib)
            build_testcard(a.primary, a.out, a.selector_dir, a.media_dir,
                           parse_testcard_colour(a.color), a.workdir, p3_mib=a.p3_mib)
            return 0
        elif a.cmd == "inject":
            check_output_path(a.card, [a.conf, a.selector_dir, a.media_dir, a.primary] + list(a.extra), must_exist=True)
            check_card_writable(a.card)
            if not a.selector_dir:
                raise Refused("inject needs --selector-dir")
            plan = plan_from_card(a.card)
            if len(plan.trees) < 2:
                say("WARNING: %s holds no extra images (p7...); injecting a one-image selector" % a.card)
            check_reachable(plan, a.allow_unreachable)       # an images.conf naming p8 is one the machine cannot honour
            media = None
            # the TEST CARD entry (asked for, or already on the card and not taken off): its
            # files go to p3, not with the menu's media
            had_entry = bool((card_conf(a.card, select_ref(a.card)) or {}).get("test_entry"))
            entry_on = test_entry_wanted(a, {"test_entry": had_entry})
            if a.media_dir:
                media = plan_media(a.media_dir, len(plan.trees), tests_apart=entry_on)
                for name in media["files"]:
                    say("media %s: %s" % (name, media["kinds"][name]))
            # read the card's own sidecars BEFORE touching it: an inject that is given no source
            # paths carries the old provenance through, and one without --media-dir carries the
            # card's media.json through byte for byte
            ref = select_ref(a.card)
            warns = []
            old_build = parse_manifest(read_select_file(ref, BUILD_MANIFEST), BUILD_MANIFEST, warns)
            old_media = None if a.media_dir else read_select_file(ref, MEDIA_MANIFEST)
            old_trees = read_select_file(ref, TREES_MANIFEST)
            refuse_if_dirty(a.card, ref)
            for w in warns:
                say("WARNING: " + w)
            conf = conf_for_plan(plan, a, existing=card_conf(a.card, ref), media=media)
            sources = [a.primary] + list(a.extra) if (a.primary or a.extra) else None
            manifests = selector_manifests(plan, conf, a.media_dir, sources, old_build, old_media,
                                           existing_trees=old_trees)
            say("%s: %s; %s: %s" % (
                BUILD_MANIFEST,
                "sources given" if sources else ("sources carried through from the card" if old_build
                                                 else "no sources known (pass --primary/--extra to record them)"),
                MEDIA_MANIFEST,
                "from --media-dir" if a.media_dir else ("carried through (%d bytes)" % len(old_media) if old_media
                                                        else "absent")))
            print("== images.conf to inject\n" + conf.rstrip())
            print("== %s\n%s" % (BUILD_MANIFEST, manifests[BUILD_MANIFEST].rstrip()))
            if entry_on and media and media.get("test_files"):
                put_test_entry_files(a.card, media["test_files"])
            elif had_entry and not entry_on:
                put_test_entry_files(a.card, {})    # taken off: its files go with it
            written = inject_card(a.card, a.selector_dir, conf, workdir=os.path.dirname(os.path.abspath(a.card)),
                                  media_files=media["files"] if media else None, replace_media=bool(a.media_dir),
                                  manifests=manifests)
            say("injected into %s: %s" % (a.card, ", ".join(written)))
        elif a.cmd == "inspect":
            if not os.path.isfile(a.card):
                raise Refused("%s does not exist" % a.card)
            rep = inspect_card(a.card, a.media_out)
            if a.as_json:
                json.dump(rep, sys.stdout, indent=1)
                sys.stdout.write("\n")
            else:
                print_inspect(rep)
        elif a.cmd == "extract":
            extract_card(a.card, indexes=a.image or None, out=a.out, out_dir=a.out_dir, media_out=a.media_out,
                         workdir=a.workdir, force=a.force)
        elif a.cmd == "bypass":
            check_output_path(a.card, [], must_exist=True)
            if not a.dry_run:
                check_card_writable(a.card)
            plan = plan_from_card(a.card)
            print("layout: %s; trees: %s" % (plan.layout, ", ".join(plan.devices())))
            if plan.layout == "store":
                raise Refused("a store card's trees share their files: the bypass is applied through the mount by "
                              "build --bypass-validation and by update, never by a raw write")
            states, digests = bypass_card(a.card, plan, dry_run=a.dry_run)
            # the card carries its own record: the two files this just patched are no longer
            # the source's, and verify holds them to trees.json
            if digests:
                try:
                    rec = read_trees(a.card)
                    if rec is not None and record_bypass_digests(rec, digests):
                        write_trees(a.card, rec)
                        say("%s updated: it holds the patched game and .sidx now" % TREES_MANIFEST)
                except (Refused, OSError) as e:
                    say("WARNING: %s could not be updated (%s) - verify will report this card's game and "
                        ".sidx as differing from its sources until it is rebuilt" % (TREES_MANIFEST, e))
            bad = [i for i, st in states.items() if st not in ("bypassed", "absent")]
            if bad:
                print("[card] %d tree(s) NOT bypassed: %s" % (len(bad), ", ".join("image %d (%s)" % (i, states[i]) for i in bad)))
                return 1
        elif a.cmd == "update":
            return update_card(a)
        elif a.cmd == "verify":
            subs = multi_subdirs_on(a.card, 7)
            subs3 = store_subdirs_on(a.card)
            logicals = Geometry.from_file(a.card).logical
            if subs3 and len(logicals) in (2, 3):
                # a store card: p5/p6 after the grown p3, and (item 107) a third logical is
                # the deltas' work partition - the plan is taken off the card, as plan_from_card
                # reads it, so the verify holds the table the build wrote
                if a.extra and len(a.extra) != len(subs3):
                    raise Refused("%s holds %d trees in its store (%s) but %d --extra were given"
                                  % (a.card, len(subs3), "/".join(subs3), len(a.extra)))
                plan = make_plan(a.primary, a.extra, "store", store_sectors=Geometry.from_file(a.card).part(3)[2],
                                 multi_subdirs=subs3, work_sectors=logicals[2][3] if len(logicals) == 3 else None)
            elif subs:
                # the multi layout: p7's size and subdirectories as the build chose them, off the card
                if a.extra and len(a.extra) != len(subs):
                    raise Refused("%s holds %d trees in p7 (%s) but %d --extra were given" % (a.card, len(subs), "/".join(subs), len(a.extra)))
                plan = make_plan(a.primary, a.extra, "multi", multi_sectors=Geometry.from_file(a.card).part(7)[2],
                                 multi_subdirs=subs)
            else:
                plan = make_plan(a.primary, a.extra, "parts")
            return 0 if verify_card(a.card, plan, a.selector_dir, a.media_dir,
                                    mode="quick" if a.quick else "full") else 1
        elif a.cmd == "selftest":
            if a.only == "modes":
                return 0 if selftest_modes_alone(a.dir, a.selector) else 1
            if a.only:
                layout = a.only.split("-")[1]
                return 0 if selftest_modes_alone(a.dir, a.selector,
                                                 lambda d, sel: selftest_release(d, sel, (layout,))) else 1
            return 0 if selftest(a.dir, a.selector) else 1
    except Refused as e:
        print("[card] error: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
