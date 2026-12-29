"""Remote buttons: press a Spike 2 machine's coin-door service buttons from the PC (PAD-1467).

David, with the live view of the machine's screen on the Network tab: "and remote control pressing buttons from the
computer to navigate the machine remotely would be killer too."

**How the game hears a button.**  The game's cabinet-switch thread loops on an 8-byte SPI transfer on
``/dev/spidev1.0``; the 8 bytes it reads are one bit a cabinet switch, a 0 meaning made.  The machine has no input
device and its kernel no uinput, so nothing can be "typed" at it.  PAD's emulator presses buttons by standing
between the game and that device; ``resources/remote/pad-buttons.so`` is the same idea for a real machine: a 6 KB
object with no library dependency, preloaded into the game, that lets the real transfer happen and then clears the
bits the PC asked for.

**The bits** were read off a Godzilla LE by having the watching build of the shim write down which bit moved as each
real button was pressed: Enter 8, Plus 9, Minus 10, Back 11, and the coin door 23 (1 with the door open).  They are
the CPU board's own wiring, not a playfield board's.

**The coin door is respected.**  A press is applied only while the REAL word says the door is open, which is also
when the machine has cut its coil power: a press from the PC does nothing a hand at the open door could not.
With the door closed the buttons do nothing, as the real ones do.

**On the card** (the project's ``extras.buttons``, set on the Network tab, applied by a build like remote access):
``/usr/local/bin/pad-buttons.so``, and ``/etc/init.d/game_monitor``'s one line that starts the game given the block
that preloads it (:data:`ALL_HOOK_LINES`, beside PAD's own mode runtime and a multi-boot card's menu when the card
has them; ``tools/spike2_emu/modehook.py`` knows the block, so a mode install keeps it).  Off puts the script's
earlier form back and takes the file off.

**A press** is one line in ``/run/pad-buttons`` (a RAM file), written over remote access: the bits, when to let go
(uptime, never more than 3 s ahead), and the door condition.  The shim says it is alive, and what the real word
is, in ``/run/pad-buttons.state`` twice a second.

**Spike 3** (PAD-2147, David's parity survey: "we should strive for parity for all of the major manufacturers and
architectures (even spike 3)").  The CPU board's cabinet word is the same 8 active-low bytes on ``/dev/spidev4.0``:
Select/Enter, Next/Plus, Previous/Minus and Back are bits 0 to 3 (the order Spike 2 has at 8 to 11) and the coin
door bit 15, 1 with it open (``tools/spike3_emu/s3press.py`` measured them).  The game is 64-bit and dynamically
linked, so ``pad-buttons64.so`` (the same source, ``build.sh a64``) hands every call on to the next library by
``dlsym`` and goes on the card as ``/usr/local/bin/pad-buttons.so`` all the same.  Stern's ``game_monitor`` starts
``$GAME`` in a loop that the Bluetooth plugin also rewrites, so this option leaves that loop alone: one line before
it (:data:`S3_HOOK_LINES`) points ``$GAME`` at ``/usr/local/bin/pad-buttons-game``, which puts the shim in front
of whatever the game is started with (a mode card's hook, a boot menu, the Bluetooth launcher) and runs the real
program in its place.  The card's root filesystem is LUKS, opened with the user's own key as remote access does.
"""
import hashlib
import os
import shutil
import stat
import struct
from pathlib import Path

from . import card_extras, maker_machines, ssh_card, ssh_cgc
from .card_extras import ExtrasError
from .executor import create_executor
from ..plugins.stern.ext4 import Ext4Reader, Ext4Error

RESOURCES = Path(__file__).resolve().parents[1] / 'resources' / 'remote'
SHIM = RESOURCES / 'pad-buttons.so'
SHIM_SHA256 = '4a8862ffe22cc4f419f522413dd67a62e8ec90f84a6925b5e3eda464d98a1a46'
SO = '/usr/local/bin/pad-buttons.so'
SPIKE2, SPIKE3 = 'stern-spike2', 'stern-spike3'
#: PAD-2513: a Chicago Gaming remake (tools/cgc_emu/cgc_buttons.c, put on by plugins/cgc/remote_access.py)
CGC = 'cgc'
#: PAD-2147: the shim built for a Spike 3 machine's 64-bit ARM (build.sh a64); on the card it has the same name
SHIM64 = RESOURCES / 'pad-buttons64.so'
SHIM64_SHA256 = '203e2d108459482bc20cf301a50bafab56c553abd577909f96a72a91fa787683'
MONITOR = '/etc/init.d/game_monitor'
DIRS = ('/usr', '/usr/local', '/usr/local/bin', '/etc', '/etc/init.d')
CTL = '/run/pad-buttons'
STATE = '/run/pad-buttons.state'

#: the cabinet word's bits (see the module text for how they were found)
BITS = {'enter': 8, 'plus': 9, 'minus': 10, 'back': 11}
LABELS = (('back', 'Back'), ('minus', '−'), ('plus', '+'), ('enter', 'Enter'))
#: PAD-2373: the makers whose games run PAD's own mode runtime, which presses the buttons itself (core/title_buttons.py)
RUNTIME = 'runtime'
MAKERS = ('jjp', 'pb', 'bof', 'spooky', 'ap', 'dp')
LABELS_RUNTIME = LABELS + (('start', 'Start'), ('left', 'Left flipper'), ('right', 'Right flipper'))
ALL_NAMES = frozenset(name for name, _ in LABELS_RUNTIME)
CTL_RUNTIME = '/dev/shm/pad-buttons'
STATE_RUNTIME = '/dev/shm/pad-buttons.state'
HOLD_RUNTIME_CS = 25                           # these games look at their switches less often than a cabinet board's
DOOR_BIT, DOOR_OPEN = 23, 1
BITS_S3 = {'enter': 0, 'plus': 1, 'minus': 2, 'back': 3}           # PAD-2147: Spike 3's cabinet word
DOOR_BIT_S3 = 15
#: PAD-2513: a Chicago Gaming game has no cabinet word: these are the shim's own, and its files are in /dev, which that
#: system keeps in memory (its /run can be on the board's storage)
BITS_CGC = {'back': 4, 'minus': 5, 'plus': 6, 'enter': 7}
DOOR_BIT_CGC = 8
CTL_CGC = '/dev/pad-buttons'
STATE_CGC = '/dev/pad-buttons.state'
HOLD_CS = 15                                   # a press: 0.15 s, what a finger's was on the machine (15 to 19)

# ---- /etc/init.d/game_monitor: the same blocks as tools/spike2_emu/modehook.py (a test holds them equal) ----
RUN_LINE = '\t$1'
MODE_SO = '/usr/local/padmode/mode.so'
MENU_SO = '/usr/local/codeselect/padmenu.so'
HOOK_LINES = [
    '\t# padmode (item 128): preload a mode of our own into THE GAME only.',
    '\t# Command-scoped, so the restart lines below and conagent never see it.',
    '\tif [ -f ' + MODE_SO + ' ]; then',
    '\t\tLD_PRELOAD=' + MODE_SO + ' $1',
    '\telse',
    '\t\t$1',
    '\tfi',
]
MENU_HOOK_LINES = [
    '\t# padmode (item 128) + padmenu (PAD-1309): preload into THE GAME only.',
    '\t# Command-scoped, so the restart lines below and conagent never see it.',
    '\tPADPRE=',
    '\t[ -f ' + MENU_SO + ' ] && PADPRE=' + MENU_SO,
    '\t[ -f ' + MODE_SO + ' ] && PADPRE=${PADPRE:+$PADPRE:}' + MODE_SO,
    '\tif [ -n "$PADPRE" ]; then',
    '\t\tLD_PRELOAD=$PADPRE $1',
    '\telse',
    '\t\t$1',
    '\tfi',
]
#: the block with the buttons shim: every object preloaded when it is there (the menu first, then the buttons,
#: then the mode runtime: each hands every ioctl on), the stock line when none is
ALL_HOOK_LINES = [
    '\t# padmode (item 128) + padmenu (PAD-1309) + pad-buttons (PAD-1467): preload into THE GAME only.',
    '\t# Command-scoped, so the restart lines below and conagent never see it.',
    '\tPADPRE=',
    '\t[ -f ' + MENU_SO + ' ] && PADPRE=' + MENU_SO,
    '\t[ -f ' + SO + ' ] && PADPRE=${PADPRE:+$PADPRE:}' + SO,
    '\t[ -f ' + MODE_SO + ' ] && PADPRE=${PADPRE:+$PADPRE:}' + MODE_SO,
    '\tif [ -n "$PADPRE" ]; then',
    '\t\tLD_PRELOAD=$PADPRE $1',
    '\telse',
    '\t\t$1',
    '\tfi',
]
#: the block of a card with Bluetooth headphones (PAD-1554, core/bluetooth_card.py): the game started by
#: spike-pinball-bluetooth's own launcher, which preloads its menu and the mode runtime itself.  It knows no other
#: object, so with a boot menu or these buttons on the card it is handed BT_GAME, which puts them in front and
#: starts the game.  Without the launcher (or its `enabled` file) the block does what ALL_HOOK_LINES does.
BT_DIR = '/usr/local/spikebt'
BT_RUN = BT_DIR + '/run-live.sh'
BT_ENABLED = BT_DIR + '/enabled'
BT_GAME = '/usr/local/bin/pad-bt-game'
BT_HOOK_LINES = [
    '\t# padmode (item 128) + padmenu (PAD-1309) + pad-buttons (PAD-1467) + Bluetooth headphones (PAD-1554).',
    '\t# Command-scoped, so the restart lines below and conagent never see it.',
    '\tPADPRE=',
    '\t[ -f ' + MENU_SO + ' ] && PADPRE=' + MENU_SO,
    '\t[ -f ' + SO + ' ] && PADPRE=${PADPRE:+$PADPRE:}' + SO,
    '\tif [ -f ' + BT_ENABLED + ' ] && [ -x ' + BT_RUN + ' ]; then',
    "\t\t# spike-pinball-bluetooth's launcher starts the game: it preloads its menu and mode.so itself",
    '\t\tif [ -n "$PADPRE" ] && [ -x ' + BT_GAME + ' ]; then',
    '\t\t\tPADGAME=$1 PADPRE=$PADPRE ' + BT_RUN + ' ' + BT_GAME,
    '\t\telse',
    '\t\t\t' + BT_RUN + ' $1',
    '\t\tfi',
    '\telse',
    '\t\t[ -f ' + MODE_SO + ' ] && PADPRE=${PADPRE:+$PADPRE:}' + MODE_SO,
    '\t\tif [ -n "$PADPRE" ]; then',
    '\t\t\tLD_PRELOAD=$PADPRE $1',
    '\t\telse',
    '\t\t\t$1',
    '\t\tfi',
    '\tfi',
]
#: PAD-1787: the flight recorder, first in the game's preload list when it is on the card (modehook.py says why)
REC_SO = '/usr/local/bin/pad-rec.so'
REC_LINE = '	[ -f ' + REC_SO + ' ] && PADPRE=' + REC_SO + '${PADPRE:+:$PADPRE}'
LEGACY_HOOK_LINES, LEGACY_MENU_HOOK_LINES = HOOK_LINES, MENU_HOOK_LINES
LEGACY_ALL_HOOK_LINES, LEGACY_BT_HOOK_LINES = ALL_HOOK_LINES, BT_HOOK_LINES


def _with_rec(block, before):
    k = block.index(before)
    return block[:k] + [REC_LINE] + block[k:]


HOOK_LINES = [
    '	# padmode (item 128) + pad-rec (PAD-1787): preload into THE GAME only.',
    '	# Command-scoped, so the restart lines below and conagent never see it.',
    '	PADPRE=',
    '	[ -f ' + MODE_SO + ' ] && PADPRE=${PADPRE:+$PADPRE:}' + MODE_SO,
    REC_LINE,
    '	if [ -n "$PADPRE" ]; then',
    '		LD_PRELOAD=$PADPRE $1',
    '	else',
    '		$1',
    '	fi',
]
MENU_HOOK_LINES = _with_rec(LEGACY_MENU_HOOK_LINES, '	if [ -n "$PADPRE" ]; then')
ALL_HOOK_LINES = _with_rec(LEGACY_ALL_HOOK_LINES, '	if [ -n "$PADPRE" ]; then')
BT_HOOK_LINES = _with_rec(LEGACY_BT_HOOK_LINES, '	if [ -f ' + BT_ENABLED + ' ] && [ -x ' + BT_RUN + ' ]; then')

#: PAD-2111 (DoomWalrus666: "Bluetooth frequently disappears from the menu"): the launcher switches itself off
#: after any exit but 0, and a restart of the game, this app's own after a Send or from the Network tab and the
#: card's own tools alike, is a kill -9 (exit 137).  The block now takes the mark away after a game killed from
#: outside (137, or 143 for a TERM): neither is a game the launcher's menu brought down.  A crash still leaves it.
PRE2111_BT_HOOK_LINES = BT_HOOK_LINES
BT_DISABLED = "/dump/spikebt/disabled"
BT_KEEP_LINES = [
    "\t\t# PAD-2111: a game stopped from outside (a restart is kill -9) did not end badly, so it stays on",
    "\t\tcase $? in 137|143) rm -f " + BT_DISABLED + " ;; esac",
]
_k = BT_HOOK_LINES.index("\t\tfi") + 1
BT_HOOK_LINES = BT_HOOK_LINES[:_k] + BT_KEEP_LINES + BT_HOOK_LINES[_k:]
LEGACY = {id(HOOK_LINES): LEGACY_HOOK_LINES, id(MENU_HOOK_LINES): LEGACY_MENU_HOOK_LINES,
          id(ALL_HOOK_LINES): LEGACY_ALL_HOOK_LINES, id(BT_HOOK_LINES): LEGACY_BT_HOOK_LINES,
          id(PRE2111_BT_HOOK_LINES): LEGACY_BT_HOOK_LINES}
#: PAD-2111: the Bluetooth block's forms before this one, newest first
OLDER = {id(BT_HOOK_LINES): (PRE2111_BT_HOOK_LINES, LEGACY_BT_HOOK_LINES)}
BLOCKS = (BT_HOOK_LINES, PRE2111_BT_HOOK_LINES, ALL_HOOK_LINES, MENU_HOOK_LINES, HOOK_LINES,
          LEGACY_BT_HOOK_LINES, LEGACY_ALL_HOOK_LINES, LEGACY_MENU_HOOK_LINES, LEGACY_HOOK_LINES)

# ---- Spike 3 (PAD-2147): one line before Stern's game loop, and the wrapper it starts the game through ----
S3_WRAP = '/usr/local/bin/pad-buttons-game'
S3_WRAP_TEXT = ('#!/bin/sh\n'
                '# PAD-2147 remote buttons: the game with pad-buttons.so in front of whatever it is started with\n'
                'LD_PRELOAD="' + SO + '${LD_PRELOAD:+:$LD_PRELOAD}"\n'
                'export LD_PRELOAD\n'
                'exec "${PADBTN_GAME:-/games/game}" "$@"\n')
S3_LOOP_LINE = 'if [ -x $GAME ]; then'
S3_HOOK_LINES = [
    '# PAD-2147 remote buttons: with the shim on the card the game is started through its wrapper',
    '[ -x %s ] && [ -f %s ] && { PADBTN_GAME=$GAME; export PADBTN_GAME; GAME=%s; }' % (S3_WRAP, SO, S3_WRAP),
]
S3_DIRS = ('/usr', '/usr/local', '/usr/local/bin')

NOT_SPIKE2 = 'Remote buttons work on Stern Spike 2 and Spike 3 cards only.'
NO_KEY = ('Unlock this Spike 3 card with your own key on the Extract tab first: remote buttons go on its locked '
          'system files.')
NOT_STOCK = ("This card's game start-up script (/etc/init.d/game_monitor) is not one this app knows, so it is left "
             'as it is and remote buttons cannot be put on it.')
#: what the Network tab shows under "Exactly what it changes on the card": (what, value, in code type)
DETAILS = (
    ('File added to the card', SO + ' (system partition, owner root, permissions 755; 6 KB, no library needed)', True),
    ('File changed', MONITOR + ": the one line that starts the game also loads that file into it", True),
    ('What the file does', 'The game reads its cabinet buttons as 8 bytes from /dev/spidev1.0, one bit a switch. '
     'The file lets that read happen and then, for 0.15 s after you click a button here, shows the game the '
     "button's bit as pressed. It reads nothing else and writes only two small RAM files in /run.", False),
    ('Buttons', 'Back, Minus, Plus and Enter on the coin door. Not Start, the flippers or anything on the '
     'playfield.', False),
    ('Coin door', 'A press is applied only while the coin door is open, exactly as the real buttons work, and '
     'that is when the machine has its coil power off. With the door closed the buttons here do nothing.', False),
    ('Who can press', 'Only a computer the card lets in over remote access (its key).', False),
    ('To undo', 'Untick it and write the card (or Send to machine): the file is taken off and the script put '
     'back.', False),
)


#: PAD-2147: the same rows for a Spike 3 card
DETAILS_S3 = (
    ('Files added to the card', SO + ' (system partition, owner root, permissions 755; 7 KB) and ' + S3_WRAP
     + ' (a 5-line script that starts the game with that file loaded)', True),
    ('File changed', MONITOR + ': one line before the game is started points it at that script', True),
    ('What the file does', 'The game reads its cabinet buttons as 8 bytes from /dev/spidev4.0, one bit a switch. '
     'The file lets that read happen and then, for 0.15 s after you click a button here, shows the game the '
     "button's bit as pressed. It reads nothing else and writes only two small RAM files in /run.", False),
) + DETAILS[3:]


#: PAD-2513: the same rows for a Chicago Gaming game
DETAILS_CGC = (
    ('File added', 'pad_mods/cgc_buttons.so in the game\'s folder (owner root, permissions 755; 10 KB)', True),
    ('File changed', "service.sh, the script that starts the game: one line loads that file with it", True),
    ('What the file does', 'The game reads its coin-door buttons many times a second. The file lets that happen and '
     'then, for 0.15 s after you click a button here, shows the game that button as pressed. It writes only two small '
     'files that the machine keeps in memory, and never touches the game program on the card.', False),
) + DETAILS[3:-1] + (
    ('To undo', 'Untick it, then Write or Send again: the file and its line are taken off.', False),
)


DOOR_KNOWN = 'The buttons here work only while the coin door is open.'
#: PAD-2373: what each maker's games can tell about their coin door
DOOR_WORDS = {
    'jjp': DOOR_KNOWN, 'bof': DOOR_KNOWN, 'dp': DOOR_KNOWN,
    'ap': DOOR_KNOWN + ' Houdini cannot tell if its door is open, so the app asks you first.',
    'pb': 'These games cannot tell if their coin door is open, so the app asks you first.',
    'spooky': 'These games cannot tell if their coin door is open, so the app asks you first.',
}


def details_runtime(maker):
    """PAD-2373: the same rows for a game that runs PAD's own mode runtime."""
    return (
        ('Files added', "A few small PAD files in the game's own folder. They pass your presses to the game.",
         False),
        ('What it does', 'For a quarter of a second after you click a button here, the game sees that button as '
         'pressed. It writes only two small files that the machine keeps in memory.', False),
        ('Buttons', 'Back, Minus, Plus, Enter, Start and the two flipper buttons.', False),
        ('Coin door', DOOR_WORDS[maker], False),
        DETAILS[5],
        ('To undo', 'Untick it, then Write or Send again.', False),
    )


def details(platform=SPIKE2, maker=''):
    if platform == RUNTIME:
        return details_runtime(maker)
    return {SPIKE3: DETAILS_S3, CGC: DETAILS_CGC}.get(platform, DETAILS)


def labels(platform=SPIKE2):
    """``((name, label), ...)`` of the buttons *platform*'s machines take."""
    return LABELS_RUNTIME if platform == RUNTIME else LABELS


def by_maker():
    """``{maker: [[name, label], ...]}``, for the page that shows machines of every maker."""
    out = {maker: LABELS_RUNTIME for maker in MAKERS}
    return {maker: [list(pair) for pair in rows] for maker, rows in dict(out, stern=LABELS, cgc=LABELS).items()}


def by_install(platform):
    """Whether the buttons go on with a build or a Send only, never straight onto a card or a machine."""
    return platform in (CGC, RUNTIME)


def platform_of(mfr):
    """Which set of buttons *mfr*'s current platform has, or '' for one that has none."""
    if getattr(mfr, 'key', '') in MAKERS:
        return RUNTIME
    # parity: dispatch, each of these three has a library of its own
    return {('stern', 'spike2'): SPIKE2, ('stern', 'spike3'): SPIKE3, ('cgc', ''): CGC}.get(
        (getattr(mfr, 'key', ''), getattr(mfr, '_era', '') if getattr(mfr, 'key', '') == 'stern' else ''), '')


def offered(mfr):
    """Whether *mfr*'s current platform could ever take the option."""
    return mfr is not None and bool(platform_of(mfr))


def shim_bytes(platform=SPIKE2):
    path, want = (SHIM64, SHIM64_SHA256) if platform == SPIKE3 else (SHIM, SHIM_SHA256)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != want:
        raise ExtrasError('The remote-buttons file that ships with the app is not the one it was built with.')
    return data


def s3_monitor_text(text, on):
    """PAD-2147: a Spike 3 game start-up script for the choice *on*: :data:`S3_HOOK_LINES` just before Stern's
    game loop, or taken away.  The loop itself is left as it is (the Bluetooth plugin's block lives in it).
    ExtrasError when the script is not Stern's with exactly one such loop."""
    lines = _lines(text)
    k = _find(lines, S3_HOOK_LINES)
    if k is not None:
        del lines[k:k + len(S3_HOOK_LINES)]
    hits = [i for i, line in enumerate(lines) if line == S3_LOOP_LINE]
    if len(hits) != 1 or 'source /etc/init.d/shared' not in lines:       # where Stern sets $GAME
        raise ExtrasError(NOT_STOCK)
    if on:
        lines[hits[0]:hits[0]] = S3_HOOK_LINES
    return '\n'.join(lines)


#: PAD-1787: the flight recorder's file as the app ships it (resources/remote/pad-rec.c, build_rec.sh)
REC = RESOURCES / 'pad-rec.so'
REC_SHA256 = "9e54e2774e01d10a0dfec51bd731153ee1ef2cf2c2c94b9280dda39053e04344"
#: PAD-1796: the same recorder built for a Spike 3 machine's 64-bit ARM (build_rec.sh a64), shipped beside the
#: mode runtime as /games/pad/padmode/pad-rec.so
REC64 = RESOURCES / 'pad-rec64.so'
REC64_SHA256 = "f5193c0600270c854dec9c5c597ce08f9f860790099ca88fe34fb52a8c759305"


def rec_bytes():
    data = REC.read_bytes()
    if hashlib.sha256(data).hexdigest() != REC_SHA256:
        raise ExtrasError('The flight recorder file that ships with the app is not the one it was built with.')
    return data


def rec64_path():
    """PAD-1796: the Spike 3 recorder's file, checked against the hash it was built with."""
    if hashlib.sha256(REC64.read_bytes()).hexdigest() != REC64_SHA256:
        raise ExtrasError('The flight recorder file that ships with the app is not the one it was built with.')
    return str(REC64)


def rec_owners():
    """The files that bring the flight recorder with them: the buttons shim, the mode runtime and remote access.
    A card with any of them carries the recorder; one with none of them does not."""
    return (SO, MODE_SO, ssh_card.FILES['dropbear'])


def rec_wanted(have):
    """Whether a card whose files include the paths *have* should carry the flight recorder."""
    return any(p in have for p in rec_owners())


def recorder_in_place(r):
    """Whether the flight recorder is on the system partition *r* reads, when :func:`sync_recorder_rootfs` would
    change nothing there (a start-up script it does not know it leaves alone: False); None when it would."""
    have = {p for p in rec_owners() + (REC_SO,) if ssh_card._node(r, p) is not None}
    script = _read(r, MONITOR, 64 << 10)
    if script is None:
        return False
    want = rec_wanted(have)
    try:
        text = monitor_text(script, has_block(script, ALL_HOOK_LINES), mode=MODE_SO in have,
                            menu=ssh_card._node(r, MENU_SO) is not None, rec=want).encode('utf-8')
    except ExtrasError:
        return False
    if text != script or want != (REC_SO in have) or (want and _read(r, REC_SO) != rec_bytes()):
        return None
    return want


def sync_recorder_rootfs(part, work, cancel=None):
    """Bring the scratch plaintext ext filesystem *part* to carry the flight recorder exactly when one of
    :func:`rec_owners` is on it: the file and the start-up block that loads it. Run after another option has
    changed the card. Returns True when the recorder is on the card afterwards. A start-up script this app does
    not know is left alone (False): the other option's change still stands."""
    part, work = Path(part), Path(work)
    size = part.stat().st_size
    with part.open('rb') as f:
        r = Ext4Reader(f, 0, size)
        have = {p for p in rec_owners() + (REC_SO,) if ssh_card._node(r, p) is not None}
        script = _read(r, MONITOR, 64 << 10)
        if script is None:
            return False
        want = rec_wanted(have)
        try:
            want_script = monitor_text(script, has_block(script, ALL_HOOK_LINES), mode=MODE_SO in have,
                                       menu=ssh_card._node(r, MENU_SO) is not None, rec=want).encode('utf-8')
        except ExtrasError:
            return False
        node = ssh_card._node(r, REC_SO)
        if node is not None and (stat.S_IFMT(node['mode']) != stat.S_IFREG or node['links'] != 1):
            raise ExtrasError('The flight recorder destination on the card is a link or hard-linked file.')
        rec_now = _read(r, REC_SO) if node is not None else None
        monitor = ssh_card.script_dest(r, MONITOR, 'flight recorder')
        missing = [d for d in DIRS if ssh_card._node(r, d) is None]
    data = rec_bytes() if want else None
    commands = []
    ex = create_executor()

    def stage(name, blob):
        staged = work / name
        staged.write_bytes(blob)
        src = ex.to_exec_path(str(staged))
        if any(c in src for c in ('"', '\n', '\r', '\\')):
            raise ExtrasError('The staging path contains unsupported filesystem-tool characters.')
        return src

    if want and rec_now != data:
        commands += ['mkdir %s' % d for d in missing]
        if node is not None:
            commands.append('rm %s' % REC_SO)
        commands.append('write "%s" %s' % (stage('pad-rec.so', data), REC_SO))
        commands += ['set_inode_field %s %s %s' % (REC_SO, k, v) for k, v in (('mode', '0100755'), ('uid', '0'),
                                                                              ('gid', '0'))]
    elif not want and node is not None:
        commands.append('rm %s' % REC_SO)
    if want_script != script:
        commands += ['rm %s' % monitor, 'write "%s" %s' % (stage('game_monitor', want_script), monitor)]
        commands += ['set_inode_field %s %s %s' % (monitor, k, v) for k, v in (('mode', '0100755'), ('uid', '0'),
                                                                               ('gid', '0'))]
    if commands:
        _stop(cancel)
        exec_part = ex.to_exec_path(str(part))
        script_file = work / 'debugfs.rec.commands'
        script_file.write_text('\n'.join(commands) + '\n')
        _command(ex, 'debugfs', '-w', '-f', ex.to_exec_path(str(script_file)), exec_part)
        _command(ex, 'e2fsck', '-fn', exec_part)
        with part.open('rb') as f:
            r = Ext4Reader(f, 0, size)
            if (_read(r, MONITOR, 64 << 10) != want_script
                    or (_read(r, REC_SO) if ssh_card._node(r, REC_SO) is not None else None) != data):
                raise ExtrasError('The flight recorder did not read back from the card as written.')
    return want


def _lines(text):
    return (text.decode('utf-8', 'replace') if isinstance(text, bytes) else text).split('\n')


def _find(lines, block):
    n = len(block)
    return next((k for k in range(len(lines) - n + 1) if lines[k:k + n] == block), None)


def strip_blocks(text):
    """*text* with any of PAD's preload blocks put back to the stock line (modehook.strip_hook's twin)."""
    lines = _lines(text)
    for block in BLOCKS:
        k = _find(lines, block)
        if k is not None:
            lines[k:k + len(block)] = [RUN_LINE]
            break
    return '\n'.join(lines)


def has_block(text, block):
    """Whether the start-up script *text* carries *block* (one of :data:`BLOCKS`), or its form from before the
    flight recorder (PAD-1787) or, for the Bluetooth block, before PAD-2111: any answers the same question."""
    lines = _lines(text)
    return any(_find(lines, b) is not None
               for b in (block,) + OLDER.get(id(block), (LEGACY.get(id(block), block),)))


def monitor_text(text, on, mode=False, menu=False, bluetooth=None, rec=False):
    """The game start-up script for the buttons choice *on*.  Off puts back the form the card would have without
    it: the multi-boot block when the card has a boot menu (*menu*), the mode block when it has modes (*mode*),
    else Stern's own line.  *bluetooth* (PAD-1554) is whether the card starts its game through the Bluetooth
    launcher, whose block serves every other choice as well: None keeps what the script has, and
    core/bluetooth_card.py passes its own choice.  *rec* (PAD-1787): the card carries the flight recorder, so
    even with nothing else on it the game is started by the block that loads it.  ExtrasError when the script is
    not one of the known forms."""
    if bluetooth is None:
        bluetooth = has_block(text, BT_HOOK_LINES)
    lines = _lines(strip_blocks(text))
    hits = [k for k, l in enumerate(lines) if l == RUN_LINE]
    if len(hits) != 1:
        raise ExtrasError(NOT_STOCK)
    block = (BT_HOOK_LINES if bluetooth else ALL_HOOK_LINES if on else MENU_HOOK_LINES if menu
             else HOOK_LINES if mode or rec else [RUN_LINE])
    lines[hits[0]:hits[0] + 1] = block
    return '\n'.join(lines)


def _read(reader, path, limit=1 << 20):
    try:
        return ssh_card._read(reader, path, limit)
    except ExtrasError:
        raise ExtrasError('A remote-buttons system file on the card has an unsafe type or size.') from None


def inspect_root(reader):
    """``{'enabled'}`` for a Spike 2 system partition, or ExtrasError when its start-up script is not known."""
    script = _read(reader, MONITOR, 64 << 10)
    if script is None:
        raise ExtrasError(NOT_STOCK)
    monitor_text(script, True)                              # refuses a script that is not a known form
    there = ssh_card._node(reader, SO) is not None
    so = _read(reader, SO) if there else None
    hooked = has_block(script, ALL_HOOK_LINES)
    # PAD-1554: the Bluetooth block loads the shim as well, and is not this option's to take away
    loads = hooked or has_block(script, BT_HOOK_LINES)
    return {'enabled': bool(loads and so is not None and hashlib.sha256(so).hexdigest() == SHIM_SHA256),
            'hooked': hooked, 'file': there}


def inspect_root_s3(reader):
    """PAD-2147: ``{'enabled', 'hooked', 'file'}`` for a Spike 3 root filesystem, or ExtrasError when its start-up
    script is not known.  *enabled* is the whole install: the line, the wrapper and the 64-bit shim."""
    if b'Stern Pinball Spike 3' not in (_read(reader, '/etc/issue', 64 << 10) or b''):
        raise ExtrasError(NOT_SPIKE2)
    script = _read(reader, MONITOR, 64 << 10)
    if script is None:
        raise ExtrasError(NOT_STOCK)
    s3_monitor_text(script, True)                           # refuses a script that is not a known form
    hooked = _find(_lines(script), S3_HOOK_LINES) is not None
    so = _read(reader, SO) if ssh_card._node(reader, SO) is not None else None
    wrap = _read(reader, S3_WRAP, 64 << 10) if ssh_card._node(reader, S3_WRAP) is not None else None
    return {'enabled': bool(hooked and so is not None and hashlib.sha256(so).hexdigest() == SHIM64_SHA256
                            and wrap == S3_WRAP_TEXT.encode()),
            'hooked': hooked, 'file': so is not None or wrap is not None}


def inspect_source(maker, path, project):
    """PAD-2373: ``{'supported', 'reason', 'enabled', 'platform'}`` for a game of one of :data:`MAKERS`: it can take the
    buttons where it can take remote access, which the presses travel over."""
    if maker == 'jjp':
        info = ssh_card.inspect_image(path)
    else:
        import importlib
        info = importlib.import_module('.ssh_' + maker, __package__).inspect_source(path, project)
    return {'supported': bool(info['supported']), 'reason': info.get('reason') or '', 'enabled': False,
            'platform': RUNTIME}


def inspect_image(path, *, allow_pending=False, key_source=None):
    """Never raises: ``{'supported', 'reason', 'enabled', 'platform'}`` (and ``'partition'``) for the card image
    at *path*.  A Spike 3 card (PAD-2147) needs the user's key to be looked into."""
    platform = ''
    try:
        cgc = ssh_cgc.read_image(path) if os.path.isfile(path or '') else None
        if cgc is not None:                             # PAD-2513
            reason = cgc['reason'] or cgc.get('buttons_reason', '')
            return {'supported': not reason, 'reason': reason, 'enabled': bool(cgc.get('buttons')), 'platform': CGC}
        ssh_card._regular(path, allow_pending=allow_pending)
        with open(path, 'rb') as f:
            parts = ssh_card._partitions(f)
            p2 = next((p for p in parts if p[0] == 2 and p[1] == 0x83), None)
            if p2 is None:
                raise ExtrasError(NOT_SPIKE2)
            f.seek(p2[2])
            luks = f.read(6) == b'LUKS\xba\xbe'
            if not luks:
                platform = SPIKE2
                info = inspect_root(Ext4Reader(f, p2[2], p2[3]))
        if luks:
            from . import ssh_spike3
            try:
                keys = ssh_spike3.key_for(path, key_source)
            except ExtrasError:
                raise ExtrasError(NO_KEY) from None
            platform = SPIKE3
            with ssh_spike3.open_rootfs(path, key_source=keys) as vol:
                info = inspect_root_s3(Ext4Reader(vol, 0, vol.size))
        info.update(supported=True, reason='', partition=p2, platform=platform)
        return info
    except (OSError, ValueError, Ext4Error, struct.error) as e:
        return {'supported': False, 'reason': str(e).replace('Remote access (SSH) needs', 'This option needs'),
                'enabled': False, 'platform': platform}


def describe(info):
    if not info.get('supported'):
        return ''
    if info.get('platform') == CGC and info.get('enabled'):
        return 'cgc_buttons.so loaded with the game'
    return 'pad-buttons.so loaded with the game' if info.get('enabled') else 'no remote buttons (as shipped)'


def validate_request(original, project, key_source=None):
    """The project's saved choice (``{'enabled'}``) when a build must apply it, None when it never set one."""
    config = card_extras.load_buttons(project)
    if config is None:
        return None
    info = inspect_image(original, key_source=key_source)
    if not info['supported']:
        if not config['enabled']:
            return None
        raise ExtrasError(info['reason'])
    return config


def guard_flash(project, image):
    config = validate_request(image, project)
    if config is not None and inspect_image(image)['enabled'] != config['enabled']:
        raise ExtrasError('Build the complete image first to apply the pending remote-buttons change, then flash '
                          'that build.')


def _stop(cancel):
    if cancel is not None and cancel():
        raise ExtrasError('The remote-buttons preparation was canceled.')


def _command(ex, program, *args):
    try:
        return ssh_card._command(ex, program, *args)
    except ExtrasError:
        raise ExtrasError('Remote-buttons preparation failed running %s; no completed build was produced.'
                          % program) from None


def prepare_rootfs(part, work, on, cancel=None, platform=SPIKE2):
    """Bring the scratch plaintext ext filesystem *part* to the buttons choice *on*, checked before and after."""
    if platform == SPIKE3:
        return prepare_rootfs_s3(part, work, on, cancel=cancel)
    part, work = Path(part), Path(work)
    size = part.stat().st_size
    ex = create_executor()
    _stop(cancel)
    exec_part = ex.to_exec_path(str(part))
    _command(ex, 'e2fsck', '-fn', exec_part)
    commands, want_script = [], None

    def stage(name, data):
        staged = work / name
        staged.write_bytes(data)
        src = ex.to_exec_path(str(staged))
        if any(c in src for c in ('"', '\n', '\r', '\\')):
            raise ExtrasError('The staging path contains unsupported filesystem-tool characters.')
        return src

    def put(reader, dest, src, mode):
        node = ssh_card._node(reader, dest)
        if node is not None:
            if stat.S_IFMT(node['mode']) != stat.S_IFREG or node['links'] != 1:
                raise ExtrasError('A remote-buttons destination on the card is a link or hard-linked file.')
            commands.append('rm %s' % dest)
        commands.append('write "%s" %s' % (src, dest))
        for field, val in (('mode', '0100%o' % mode), ('uid', '0'), ('gid', '0')):
            commands.append('set_inode_field %s %s %s' % (dest, field, val))

    with part.open('rb') as f:
        r = Ext4Reader(f, 0, size)
        state = inspect_root(r)
        script = _read(r, MONITOR, 64 << 10)
        have = {p for p in rec_owners() if ssh_card._node(r, p) is not None}
        rec = on or rec_wanted(have - {SO})                 # PAD-1787: the recorder comes with the shim
        want_script = monitor_text(script, on, mode=ssh_card._node(r, MODE_SO) is not None,
                                   menu=ssh_card._node(r, MENU_SO) is not None, rec=rec).encode('utf-8')
        if on:
            for path in DIRS:
                node = ssh_card._node(r, path)
                if node is None:
                    commands.append('mkdir %s' % path)
                elif stat.S_IFMT(node['mode']) != stat.S_IFDIR:
                    raise ExtrasError('A remote-buttons destination folder on the card is a link or special file.')
            if not state['enabled']:
                put(r, SO, stage('pad-buttons.so', shim_bytes()), 0o755)
            rec_node = ssh_card._node(r, REC_SO)
            if rec_node is None or _read(r, REC_SO) != rec_bytes():
                put(r, REC_SO, stage('pad-rec.so', rec_bytes()), 0o755)
        elif not rec and ssh_card._node(r, REC_SO) is not None:
            commands.append('rm %s' % REC_SO)
            if state['file']:
                commands.append('rm %s' % SO)
        elif state['file']:
            commands.append('rm %s' % SO)
        monitor = ssh_card.script_dest(r, MONITOR, 'remote-buttons')    # PAD-1619: the file a link leads to
        if want_script != script:
            put(r, monitor, stage('game_monitor', want_script), 0o755)
    script_file = work / 'debugfs.commands'
    script_file.write_text('\n'.join(commands) + '\n')
    if commands:
        _command(ex, 'debugfs', '-w', '-f', ex.to_exec_path(str(script_file)), exec_part)
    _command(ex, 'e2fsck', '-fn', exec_part)
    with part.open('rb') as f:
        r = Ext4Reader(f, 0, size)
        after = inspect_root(r)
        node = ssh_card.resolve(r, MONITOR)[1]
        if (after['enabled'] != on or _read(r, MONITOR, 64 << 10) != want_script or (not on and after['file'])
                or stat.S_IMODE(node['mode']) != 0o755):
            raise ExtrasError('The remote-buttons files did not read back from the card as written.')


def prepare_rootfs_s3(part, work, on, cancel=None):
    """PAD-2147: the same for a Spike 3 root filesystem: the 64-bit shim, its wrapper and the line before the game
    loop on, all three taken away off.  The flight recorder is not this option's on Spike 3 (it comes with the
    mode runtime, in /games)."""
    part, work = Path(part), Path(work)
    size = part.stat().st_size
    ex = create_executor()
    _stop(cancel)
    exec_part = ex.to_exec_path(str(part))
    _command(ex, 'e2fsck', '-fn', exec_part)
    commands = []

    def stage(name, data):
        staged = work / name
        staged.write_bytes(data)
        src = ex.to_exec_path(str(staged))
        if any(c in src for c in ('"', '\n', '\r', '\\')):
            raise ExtrasError('The staging path contains unsupported filesystem-tool characters.')
        return src

    def regular(reader, dest):
        node = ssh_card._node(reader, dest)
        if node is not None and (stat.S_IFMT(node['mode']) != stat.S_IFREG or node['links'] != 1):
            raise ExtrasError('A remote-buttons destination on the card is a link or hard-linked file.')
        return node

    def put(reader, dest, src, mode):
        if regular(reader, dest) is not None:
            commands.append('rm %s' % dest)
        commands.append('write "%s" %s' % (src, dest))
        for field, val in (('mode', '0100%o' % mode), ('uid', '0'), ('gid', '0')):
            commands.append('set_inode_field %s %s %s' % (dest, field, val))

    with part.open('rb') as f:
        r = Ext4Reader(f, 0, size)
        inspect_root_s3(r)
        script = _read(r, MONITOR, 64 << 10)
        want_script = s3_monitor_text(script, on).encode('utf-8')
        if on:
            for path in S3_DIRS:
                node = ssh_card._node(r, path)
                if node is None:
                    commands.append('mkdir %s' % path)
                elif stat.S_IFMT(node['mode']) != stat.S_IFDIR:
                    raise ExtrasError('A remote-buttons destination folder on the card is a link or special file.')
            data = shim_bytes(SPIKE3)
            if regular(r, SO) is None or _read(r, SO) != data:
                put(r, SO, stage('pad-buttons.so', data), 0o755)
            if regular(r, S3_WRAP) is None or _read(r, S3_WRAP, 64 << 10) != S3_WRAP_TEXT.encode():
                put(r, S3_WRAP, stage('pad-buttons-game', S3_WRAP_TEXT.encode()), 0o755)
        else:
            for dest in (SO, S3_WRAP):
                if regular(r, dest) is not None:
                    commands.append('rm %s' % dest)
        monitor = ssh_card.script_dest(r, MONITOR, 'remote-buttons')
        if want_script != script:
            put(r, monitor, stage('game_monitor', want_script), 0o755)
    if commands:
        script_file = work / 'debugfs.buttons.commands'
        script_file.write_text('\n'.join(commands) + '\n')
        _command(ex, 'debugfs', '-w', '-f', ex.to_exec_path(str(script_file)), exec_part)
    _command(ex, 'e2fsck', '-fn', exec_part)
    with part.open('rb') as f:
        r = Ext4Reader(f, 0, size)
        after = inspect_root_s3(r)
        node = ssh_card.resolve(r, MONITOR)[1]
        if (after['enabled'] != on or _read(r, MONITOR, 64 << 10) != want_script or (not on and after['file'])
                or stat.S_IMODE(node['mode']) != 0o755):
            raise ExtrasError('The remote-buttons files did not read back from the card as written.')


def note(on):
    return ('Remote buttons: Back, Minus, Plus and Enter can be pressed from this computer while the coin door is '
            'open.' if on else 'Remote buttons: off, as Stern ships it.')


def apply_to_build(original, output, config, log=None, cancel=None, key_source=None):
    """Put the project's buttons choice *config* on the built image *output* (never *original*), or raise before
    success.  Returns the line for the build's summary ('' when nothing is asked or nothing is on the card).
    *key_source* is the user's Spike 3 key (PAD-2147), found beside the card when not given."""
    if config is None:
        return ''
    if type(config.get('enabled')) is not bool:
        raise ExtrasError('Invalid remote-buttons option.')
    on = config['enabled']
    ssh_card._regular(original)
    ssh_card._regular(output, allow_pending=True, writable=True)
    if os.path.samefile(original, output):
        raise ExtrasError('Remote-buttons preparation must not write the original image.')
    keys = None
    if inspect_image(original, key_source=key_source)['platform'] == SPIKE3:
        from . import ssh_spike3
        try:
            keys = ssh_spike3.key_for(original, key_source)
        except ExtrasError:
            if not on:
                return ''
            raise ExtrasError(NO_KEY) from None
    dest = inspect_image(output, allow_pending=True, key_source=keys)
    if not dest['supported']:
        if not on:
            return ''
        raise ExtrasError(dest['reason'])
    if dest['enabled'] == on and (on or not (dest['hooked'] or dest['file'])):
        if log and on:
            log(note(on), 'info')
        return note(on) if on else ''
    _stop(cancel)
    if dest['platform'] == SPIKE3:
        from . import ssh_spike3
        ssh_spike3.rewrite_rootfs(output, lambda part, work: prepare_rootfs_s3(part, work, on, cancel=cancel),
                                  keys, cancel=cancel, what='Remote buttons', stop=_stop)
    else:
        _, _, start, size = dest['partition']
        if shutil.disk_usage(Path(output).parent).free < size + (48 << 20):
            raise ExtrasError('Not enough free space to prepare remote buttons on the system partition.')
        ssh_card.rewrite_partition(output, start, size,
                                   lambda part, work: prepare_rootfs(part, work, on, cancel=cancel),
                                   cancel, what='Remote buttons', stop=_stop)
    if inspect_image(output, allow_pending=True, key_source=keys).get('enabled') != on:
        raise ExtrasError('The remote-buttons choice on the built image did not read back as written.')
    if log:
        log(note(on), 'info')
    return note(on)


# ------------------------------------------------------------------ on the machine, over remote access
#: what the app asks before it offers a press: is the shim in the running game, and is the door open
STATUS = ('read u _ < /proc/uptime; echo "up ${u%.*}${u#*.}"; '
          # PAD-2373: one of MAKERS' machines
          'k=$({kind}); case "$k" in {makers}) echo "plat runtime"; cat {state} 2>/dev/null || echo none; exit 0;; esac; '
          .replace('{kind}', maker_machines.kind_script()).replace('{makers}', '|'.join(MAKERS))
          .replace('{state}', STATE_RUNTIME) +
          # PAD-2513: a Chicago Gaming machine names its own start script in this file (core/ssh_cgc.py)
          'if [ -f %s ]; then s=$(sed -n 2p %s); echo "plat cgc"; '
          'case "$s" in */service.sh) grep -q "%s" "$s" && echo "card on" || echo "card off";; *) echo "card never";; esac; '
          'cat %s 2>/dev/null || echo none; exit 0; fi; '
          '[ -f %s ] && echo "card on" || echo "card off"; '
          '[ -d /games/spike3 ] && echo "plat spike3"; '
          'cat %s 2>/dev/null || echo none'
          % (ssh_cgc.GAME_FILE, ssh_cgc.GAME_FILE, ssh_cgc.BUTTONS_MARK.decode(), STATE_CGC, SO, STATE))


def bits(platform=SPIKE2):
    """``(button bits, coin-door bit)`` of *platform*'s cabinet word."""
    return {SPIKE3: (BITS_S3, DOOR_BIT_S3), CGC: (BITS_CGC, DOOR_BIT_CGC)}.get(platform, (BITS, DOOR_BIT))

#: PAD-1634 (David, of "This machine's card has no remote buttons (or its game is not running). Tick Remote buttons
#: below and write the card, or Send to machine.": "the red text here doesn't make sense in this context"): what
#: is in the way is said as ONE thing, with no pointer at a control of some other page; ``need`` names it, and the
#: page offers the step that fits right under the buttons ('install': Turn on remote buttons).
NOT_ON_CARD = "Remote buttons are not on this machine's card yet."
#: PAD-2513: a Chicago Gaming machine takes them with a Write or a Send only
NOT_ON_CGC = ("Remote buttons are not on this machine yet. Tick Remote buttons on the Network tab for this machine's "
              'project, then Write or Send.')
NOT_ANSWERING = ("Remote buttons are on this machine's card, but its game is not answering them. If the machine "
                 'has just started, give it a minute.')
#: PAD-2373: so does a machine whose game runs PAD's mode runtime
NOT_ON_RUNTIME = ("This machine's game is not answering remote buttons. If it has just started, give it a minute. "
                  "If they were never put on it, tick Remote buttons on the Network tab for this machine's project, "
                  'then Write or Send.')
ASK_SURE = ('This game cannot tell the app if its coin door is open. Is someone at the machine, and is nobody\'s hand '
            'inside it?')
#: PAD-2617: the machine answered, but the press could not be written down for the game
NOT_WRITTEN = 'The machine could not take the press. Turn it off and on again if it keeps happening.'
NOT_THIS_BUTTON = 'This game does not take that button from the app.'
DOOR_CLOSED = 'The coin door is closed: open it and the buttons work, as the real ones do.'


def parse_status(text):
    """``dict(ready, door_open, reason, need)`` from :data:`STATUS`'s answer.  ``need`` is what is in the way:
    ``'install'`` (the card has no remote buttons), ``'build'`` (the same, where only a Write or Send puts them on), ``'wait'`` (it has, the game is not answering them),
    ``'door'`` (the coin door is closed), ``'sure'`` (PAD-2373: this game can't tell, so someone has to say) or ``''``."""
    up, state, card, never, platform = None, None, None, False, SPIKE2
    for line in (text or '').splitlines():
        a = line.split()
        if a == ['plat', 'spike3']:
            platform = SPIKE3
        elif a == ['plat', 'runtime']:
            platform = RUNTIME
        elif len(a) > 2 and a[0] == 'pad1' and a[1].isdigit():
            state = a[1:]
        elif a == ['plat', 'cgc']:
            platform = CGC
        elif len(a) == 2 and a[0] == 'up' and a[1].isdigit():
            up = int(a[1])
        elif len(a) == 2 and a[0] == 'card':
            card, never = a[1] == 'on', a[1] == 'never'
        elif len(a) == 2 and a[0].isdigit() and len(a[1]) == 16:
            state = a
    if state is None or up is None or up - int(state[0]) > 300:
        if card:
            return dict(ready=False, door_open=False, reason=NOT_ANSWERING, need='wait', platform=platform)
        if platform == RUNTIME:
            return dict(ready=False, door_open=False, reason=NOT_ON_RUNTIME, need='build', platform=platform)
        if platform == CGC:
            return dict(ready=False, door_open=False, reason=ssh_cgc.BUTTONS_REFUSED if never else NOT_ON_CGC,
                        need='build', platform=platform)
        return dict(ready=False, door_open=False, reason=NOT_ON_CARD, need='install', platform=platform)
    if platform == RUNTIME:
        door = state[1] == 'open'
        ask = state[1] == 'none'
        return dict(ready=True, door_open=door, platform=platform, names=state[2:],
                    reason='' if door else ASK_SURE if ask else DOOR_CLOSED,
                    need='' if door else 'sure' if ask else 'door')
    try:
        word = bytes.fromhex(state[1])
    except ValueError:
        return dict(ready=False, door_open=False, reason='The machine answered in a form this app does not read.',
                    need='wait', platform=platform)
    door_bit = bits(platform)[1]
    door = ((word[door_bit >> 3] >> (door_bit & 7)) & 1) == DOOR_OPEN
    return dict(ready=True, door_open=door, reason='' if door else DOOR_CLOSED, need='' if door else 'door',
                platform=platform)


def press_script(names, hold_cs=None, platform=SPIKE2, sure=False):
    """The shell words that ask the shim to hold *names* (one name or several) for *hold_cs* hundredths of a
    second, coin door permitting, on a *platform* machine.  A hold is capped where the shim caps it."""
    if isinstance(names, str):
        names = [names]
    if hold_cs is None:
        hold_cs = HOLD_RUNTIME_CS if platform == RUNTIME else HOLD_CS
    hold = max(5, min(int(hold_cs), 250))
    if platform == RUNTIME:
        for name in names:
            if name not in ALL_NAMES:
                raise ExtrasError('There is no remote button called %r.' % (name,))
        return ('read u _ < /proc/uptime; u=${u%%.*}${u#*.}; echo "$((u + %d)) %s" > %s'
                % (hold, ' '.join((['sure'] if sure else []) + list(names)), CTL_RUNTIME))
    where, door_bit = bits(platform)
    mask = 0
    for name in names:
        if name not in where:
            raise ExtrasError('There is no remote button called %r.' % (name,))
        mask |= 1 << where[name]
    return ('read u _ < /proc/uptime; u=${u%%.*}${u#*.}; echo "%x $((u + %d)) %d %d" > %s'
            % (mask, hold, door_bit, DOOR_OPEN, CTL_CGC if platform == CGC else CTL))


def status(machine):
    answer = machine.sh(STATUS, timeout=20, check=False)
    return parse_status(answer[1] if isinstance(answer, tuple) else answer)


def press(machine, name, hold_cs=None, sure=False):
    """Press *name* on *machine* (a connected ``remote_send`` machine); ``dict(ok, ready, door_open, reason)``.
    *sure*: someone at the machine said it is safe, for a game that can't tell if its coin door is open."""
    st = status(machine)
    platform = st.get('platform', SPIKE2)
    if st['ready'] and name not in (st.get('names') or [n for n, _ in labels(platform)]):
        return dict(st, ok=False, reason=NOT_THIS_BUTTON, need='')
    ok = bool(st['ready'] and (st['door_open'] or (sure and st['need'] == 'sure')))
    if ok:
        answer = machine.sh(press_script(name, hold_cs, platform, sure=st['need'] == 'sure'), timeout=20, check=False)
        if isinstance(answer, tuple) and answer[0]:
            return dict(st, ok=False, reason=NOT_WRITTEN, need='')
        st = dict(st, reason='', need='')
    return dict(st, ok=ok)
