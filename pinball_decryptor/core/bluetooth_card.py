"""Bluetooth headphones on a Stern card: mattlqx's spike-pinball-bluetooth, put on by a build (PAD-1554).

https://gitlab.com/mattlqx/spike-pinball-bluetooth gives a Spike 2 or Spike 3 machine Bluetooth headphones: a
Bluetooth entry in the game's own menus, per-headset volume, cabinet speaker control.  Its author asked that this
app **pull his releases rather than carry his code**, so none of it is in this repository: the user installs the
plugin on the Plugins tab (core/card_plugins.py fetches the release at the version tag they pick and checks it),
and a build copies that release's files to the card **unchanged**.

**What the author's install is** (his README, "Install from binaries"): the release's files in
``/usr/local/spikebt`` with an ``enabled`` file beside them, and the game's supervisor running
``/usr/local/spikebt/run-live.sh <game>`` in place of the game (Spike 3: with ``SPIKEBT_BACKEND=bluez5``).  His
launcher starts his helper, preloads his menu into the game together with this app's own mode runtime when that
is on the card, and runs the plain game whenever anything is missing or fails; a game that exits with anything but
0 switches it off for the next start (``/dump/spikebt/disabled``).  On Spike 2 it also loads his USB Bluetooth
driver, only on the one kernel it was built for and only when the file is the one he built.  Spike 3 uses the
machine's own radio and its BlueZ 5 and BlueALSA services, and gets no driver.

**What this module adds to the card's system partition** (Spike 2: plain ext; Spike 3: the LUKS root filesystem,
rewritten with the user's own key the way remote access is, core/ssh_spike3.py):

* ``/usr/local/spikebt/``: every file of the installed release for that machine as its archive holds it, the
  empty ``enabled``, and ``pad-release`` (the version tag, so the app can say which release a card carries).
* ``/etc/init.d/game_monitor``: the line that starts the game becomes the block that calls his launcher.
  Spike 2: ``remote_buttons.BT_HOOK_LINES`` (tools/spike2_emu/modehook.py knows it, so a mode install keeps it).
  Spike 3: :data:`S3_HOOK_LINES`.
* Spike 2 only, ``/usr/local/bin/pad-bt-game``: his launcher preloads his menu and the mode runtime and nothing
  else, so on a card that also has a boot menu or remote buttons the block hands it this file instead of the
  game: it puts those two in front of the launcher's own list and starts the game.

**Spike 3's exit codes.**  Stern's Spike 3 ``game_monitor`` reads the game's exit code, and three of them are a
normal end, not a fault: 1 (reboot asked for, after a software update), 3 (power switched off) and 6 (deep
sleep).  His launcher cannot tell and would switch Bluetooth off for good after any of them, so the block takes
his switched-off mark away again after exactly those three, and hands the code on to Stern's script unchanged.

**Spike 3's saved pairings (v0.4.4 on, PAD-1647).**  Some Spike 3 firmware forgets, each time it starts, every
Bluetooth device nobody marked trusted (``/etc/init.d/S40bluetoothd``), so headphones would need pairing again
after every power-off.  The release carries ``install-bluez5-bond-retention.sh``, which changes that one line so
the pairings his helper made are kept, and saves the script as it was in ``/etc/init.d/.spikebt-originals``.  That
script is written to be run on the machine; a card build cannot run it, so :func:`s3_keep_bonds_text` makes the
same change, reading the line and what it becomes out of the release's own script (never out of this file), and
leaves a start-up script it does not recognise alone, as his does.

Off takes everything back out: the folder gone, the scripts as the card had them without the plugin.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import struct
from pathlib import Path

from . import bluetooth_rtl as RTL, card_extras, card_plugins, remote_buttons as B, ssh_card
from .card_extras import ExtrasError
from .card_plugins import Plugin, PluginError
from .executor import create_executor
from ..plugins.stern.ext4 import Ext4Reader, Ext4Error

PLUGIN = card_plugins.register(Plugin(
    key='bluetooth',
    name='Bluetooth headphones',
    what="Bluetooth headphones for Stern Spike 2 and Spike 3 machines: a Bluetooth entry in the game's own menus, "
         'a volume for each headset, and the cabinet speakers on, off or off while headphones play.',
    author='mattlqx',
    project='https://gitlab.com/mattlqx/spike-pinball-bluetooth',
    license='GPL-2.0',
    archives={'armv7': 'spike-pinball-bluetooth-armv7.tar.gz', 'arm64': 'spike-pinball-bluetooth-arm64.tar.gz'},
    needs={'armv7': ('menu.so', 'spikebt', 'run-live.sh', 'radio-start.sh', 'btusb.ko'),
           'arm64': ('menu.so', 'spikebt', 'run-live.sh')},
    # PAD-1647 (David: "we should always promote the latest version and test that as well"): the newest release
    # is the one Install offers; each one proven here is pinned.  v0.4.4 on 2026-11-27
    # (docs/validation/2026-11-27-pad-1647-bluetooth-v0.4.4/).  v0.5.0 on 2026-11-28 (PAD-1691: its Spike 2 archive
    # keeps adapters/rtl8761bu-init.sh a folder down; docs/validation/2026-11-28-pad-1691-bluetooth-v0.5.0/).
    # v0.6.2 on 2026-12-18 (PAD-2205: new menu.so and spikebt, the same files on the card;
    # docs/validation/2026-12-18-pad-2205-bluetooth-v0.6.2/).  v0.6.3 on 2026-12-24 (PAD-2434: a new menu.so for
    # five more game builds; docs/validation/2026-12-24-pad-2434-bluetooth-v0.6.3/).  A newer release opens a GitHub issue
    # (scripts/plugin_watch.py, .github/workflows/plugin-watch.yml).
    tested='v0.6.3',
    pinned={
        'v0.3.0': {
            'spike-pinball-bluetooth-armv7.tar.gz': '31433015ed0eccdac49b2625e799b0e5d64c51e28c0d0bb033fbd796e6b77f07',
            'spike-pinball-bluetooth-arm64.tar.gz': 'ff2da6232b156db30ab007937f597c0b3b73ce97dc17452ce998ce5216f46bbf',
        },
        'v0.4.4': {
            'spike-pinball-bluetooth-armv7.tar.gz': '07d3da295f4d6585ce955191818e760cfb5a88fda00701b2fa914ca21af1ef99',
            'spike-pinball-bluetooth-arm64.tar.gz': '95a73b5d0e944a623ca3445d235b28b646804cc93de341eef4d6657d436717b9',
        },
        'v0.5.0': {
            'spike-pinball-bluetooth-armv7.tar.gz': 'ff66e8d819f7ac5fbc07e142c6b24fa99c9d7db103b8526b2faeba92da4da977',
            'spike-pinball-bluetooth-arm64.tar.gz': 'b60bd3bcebb0513215a43837af334a8e038f068c72da53e82add0f7b17b60f97',
        },
        'v0.6.2': {
            'spike-pinball-bluetooth-armv7.tar.gz': '255b858c66beb0892ac818033975a6356112d36e998039e1a31962e60ee8f37a',
            'spike-pinball-bluetooth-arm64.tar.gz': 'c2501a0293b5cf52191b47baa4839011074f0eb5d723a0113ea6235aac5ea468',
        },
        'v0.6.3': {
            'spike-pinball-bluetooth-armv7.tar.gz': '0cd63c474eb6fabfc52851574ff62863112d77daf47451ad63b0241fd7012f86',
            'spike-pinball-bluetooth-arm64.tar.gz': 'b1a9e10554f26dd5d520b57a2733004217a02873ea8b971d686230052ca6bff7',
        },
    },
    # the game programs each release's menu knows, by the hash of the executable (not in the archives)
    source_keep=('profiles/supported-games.json', 'profiles/spike3/'),
))

SPIKE2, SPIKE3 = 'stern-spike2', 'stern-spike3'
ARCHES = {SPIKE2: 'armv7', SPIKE3: 'arm64'}
ARCH = ARCHES[SPIKE2]
DIR = B.BT_DIR
ENABLED = B.BT_ENABLED
RELEASE = DIR + '/pad-release'
WRAPPER = B.BT_GAME
MONITOR = B.MONITOR
DISABLED = '/dump/spikebt/disabled'              # his launcher's own switched-off mark, on the machine
#: ours, not the release's: what the block hands the launcher in place of the game when the card has other
#: objects of this app to preload.  The launcher has already set LD_PRELOAD (its menu, the mode runtime); they
#: load into this sh as well and do nothing there (each acts only inside the game).
WRAPPER_TEXT = ('#!/bin/sh\n'
                "# PAD-1554: spike-pinball-bluetooth's launcher runs this in place of the game on a card that also\n"
                "# has this app's boot menu or remote buttons: put them in front of its own preloads, start the game.\n"
                'LD_PRELOAD="$PADPRE${LD_PRELOAD:+:$LD_PRELOAD}"\n'
                'export LD_PRELOAD\n'
                'exec "$PADGAME"\n')
OURS = ('enabled', 'pad-release')                # the two files in DIR that are not the release's
MARGIN = 1 << 20

# ---- Spike 3's /etc/init.d/game_monitor: the line that starts the game, and the block that replaces it ----
S3_RUN_LINE = '\t\t$GAME'
S3_HOOK_LINES = [
    "\t\t# Bluetooth headphones (PAD-1554): spike-pinball-bluetooth's launcher starts the game when it is on",
    '\t\t# this card, the plain game when it is not.  PADBT is the game\'s own exit code either way.',
    '\t\tif [ -f ' + ENABLED + ' ] && [ -x ' + B.BT_RUN + ' ]; then',
    '\t\t\tSPIKEBT_BACKEND=bluez5 ' + B.BT_RUN + ' $GAME',
    '\t\t\tPADBT=$?',
    '\t\t\t# the launcher switches itself off after any exit but 0; a reboot asked for (1), the power',
    '\t\t\t# switched off (3) and deep sleep (6) are normal ends here (the table above), so it stays on',
    '\t\t\tcase "$PADBT" in 1|3|6) rm -f ' + DISABLED + ' ;; esac',
    '\t\telse',
    '\t\t\t$GAME',
    '\t\t\tPADBT=$?',
    '\t\tfi',
    '\t\t(exit "$PADBT")',
]

#: PAD-2111: a restart of the game (this app's, and the card's own, is kill -9: 137) or a TERM (143) is not a game
#: that ended badly either, so the block takes the mark away after those too.  The block before it is still known.
PRE2111_S3_HOOK_LINES = S3_HOOK_LINES
S3_HOOK_LINES = [l.replace('case "$PADBT" in 1|3|6)', 'case "$PADBT" in 1|3|6|137|143)')
                 .replace('# switched off (3) and deep sleep (6) are normal ends here',
                          '# switched off (3), deep sleep (6) and a restart (137, 143) are normal ends')
                 for l in PRE2111_S3_HOOK_LINES]
S3_BLOCKS = (S3_HOOK_LINES, PRE2111_S3_HOOK_LINES)

# ---- Spike 3's /etc/init.d/S40bluetoothd: the boot clean-up that forgets untrusted devices (v0.4.4 on) ----
S40 = '/etc/init.d/S40bluetoothd'
S40_KEPT_DIR = '/etc/init.d/.spikebt-originals'
S40_KEPT = S40_KEPT_DIR + '/S40bluetoothd'
KEEP_SCRIPT = 'install-bluez5-bond-retention.sh'
KEEP_MARK = 'spikebt-owned-bond-retention'
_KEEP_ORIGINAL = 'if grep -q "Trusted=true" "info"; then'      # only to put a changed line back with no copy kept


def keep_bonds_rule(installer):
    """``(original line, its replacement)`` out of the release's own ``install-bluez5-bond-retention.sh``, or
    None when *installer* is not that script in a form this app reads (then nothing of the kind is done)."""
    text = installer.decode('utf-8', 'replace') if isinstance(installer, bytes) else (installer or '')
    got = {}
    for name in ('marker', 'original', 'replacement'):
        hits = re.findall(r"(?m)^%s=(?:'([^'\n]*)'|([A-Za-z0-9_-]+))$" % name, text)
        if len(hits) != 1:
            return None
        got[name] = hits[0][0] or hits[0][1]
    if got['marker'] != KEEP_MARK or not got['original'].endswith('; then') \
            or not got['replacement'].endswith('# ' + KEEP_MARK) \
            or not got['replacement'].startswith(got['original'][:-len('; then')] + ' ||'):
        return None
    return got['original'], got['replacement']


def s3_keep_bonds_text(text, rule):
    """*text* (a Spike 3 ``S40bluetoothd``) with the release's change made, as its own installer makes it: the
    one line that is *rule*'s original, whatever its indent, becomes the replacement.  None when the script has
    the change already, or is not one the installer would take (not exactly one such line)."""
    text = text.decode('utf-8', 'replace') if isinstance(text, bytes) else text
    if rule is None or KEEP_MARK in text:
        return None
    lines = text.split('\n')
    hits = [k for k, line in enumerate(lines) if line.lstrip(' \t') == rule[0]]
    if len(hits) != 1:
        return None
    line = lines[hits[0]]
    lines[hits[0]] = line[:len(line) - len(line.lstrip(' \t'))] + rule[1]
    return '\n'.join(lines)


def s3_forget_bonds_text(text, kept=None):
    """*text* with the change taken back out: the copy kept beside it (*kept*) when there is one, else the
    marked line put back as Stern wrote it.  None when *text* does not carry the change."""
    text = text.decode('utf-8', 'replace') if isinstance(text, bytes) else text
    if KEEP_MARK not in text:
        return None
    if kept:
        kept = kept.decode('utf-8', 'replace') if isinstance(kept, bytes) else kept
        if KEEP_MARK not in kept:
            return kept
    lines = text.split('\n')
    for k, line in enumerate(lines):
        if line.rstrip().endswith('# ' + KEEP_MARK):
            lines[k] = line[:len(line) - len(line.lstrip(' \t'))] + _KEEP_ORIGINAL
    return '\n'.join(lines)


def _plain(reader, path):
    """The node of the plain file at *path* (not a link, not hard-linked), else None."""
    node = ssh_card._node(reader, path)
    if node is None or stat.S_IFMT(node['mode']) != stat.S_IFREG or node['links'] != 1:
        return None
    return node


def keep_bonds_state(reader):
    """What a Spike 3 system partition says of its saved pairings: ``dict(state, script, kept, mode)``.  *state*
    is ``'done'`` (the change is made), ``'todo'`` (the release on the card carries the installer, the card's
    script is one it takes, and the change is not made), or ``''`` (nothing to do: an older release, or a script
    it would leave alone).  *script* and *kept* are the bytes of the script and of the copy kept beside it."""
    node = _plain(reader, S40)
    script = reader.read_file_bytes(node) if node is not None and node['size'] <= (64 << 10) else None
    knode = _plain(reader, S40_KEPT)
    kept = reader.read_file_bytes(knode) if knode is not None and knode['size'] <= (64 << 10) else None
    state = ''
    if script is not None:
        if KEEP_MARK.encode() in script:
            state = 'done'
        else:
            inode = _plain(reader, DIR + '/' + KEEP_SCRIPT)
            rule = keep_bonds_rule(reader.read_file_bytes(inode)) if inode is not None \
                and inode['size'] <= (64 << 10) else None
            if s3_keep_bonds_text(script, rule) is not None:
                state = 'todo'
    return {'state': state, 'script': script, 'kept': kept,
            'mode': stat.S_IMODE(node['mode']) if node is not None else 0o755}


NOT_OFFERED = 'Bluetooth headphones can be put on Stern Spike 2 and Spike 3 cards only.'
NOT_SPIKE2 = NOT_OFFERED                         # the name the Plugins tab reads
NOT_STOCK = ("This card's game start-up script (/etc/init.d/game_monitor) is not one this app knows, so it is left "
             'as it is and Bluetooth headphones cannot be put on it.')
NOT_INSTALLED = ('The Bluetooth headphones plugin is not installed on this computer. Install it on the Plugins tab, '
                 'or untick it there for this project.')
NO_KEY = 'Unlock this Spike 3 card with your own key on the Extract tab before putting Bluetooth headphones on it.'


def details(platform=SPIKE2):
    """What the Plugins tab shows under "Exactly what it changes on the card": (what, value, in code type)."""
    s3 = platform == SPIKE3
    rows = [
        ('Files added to the card', DIR + "/ (system partition, owner root): the release's files exactly as its "
         'author published them (menu.so, spikebt, run-live.sh, rollback.sh, %sits licence and checksums), an '
         'empty file named enabled, and pad-release holding the version'
         # parity: Spike 3 has no radio-start.sh or btusb.ko, its radio is already set up
         % ('' if s3 else 'radio-start.sh, btusb.ko, '), True),
        ('File changed', MONITOR + ': the one line that starts the game runs ' + B.BT_RUN + ' with the game instead',
         True),
    ]
    # parity: dispatch, each era has its own card format, Spike 3 is encrypted
    if s3:
        rows += [
            ('How the card is changed', 'A Spike 3 system partition is encrypted. It is opened with your own key, '
             'changed, written back and read back, as remote access is. Its header and the signed boot partition '
             'are not touched.', False),
            ('What it needs', "Nothing added: Spike 3 uses the machine's own Bluetooth radio and services.", False),
            ('Normal power-off', "The launcher switches itself off after a game that ended badly. Power off, a "
             'reboot for an update, deep sleep and a restart of the game are not that, so the changed line keeps it '
             'on after those.', False),
            ('Second file changed (v0.4.4 on)', S40 + ': one line, so the headphones you paired are still paired '
             'after the machine is switched off and on (some Spike 3 firmware forgets them each start). The change '
             "is the one the release's own " + KEEP_SCRIPT + ' makes; the script as it was is kept in '
             + S40_KEPT_DIR + '. A script that is not the one it expects is left alone.', True),
        ]
    else:
        rows += [
            ('File added by this app', WRAPPER + ' (6 lines of sh): used only on a card that also has a boot menu '
             'or remote buttons, so the game still loads those', True),
            ('What it needs', 'Spike 2: a USB Bluetooth adapter in the machine (the author tested StarTech '
             'USBBT2EDR4 and USBBT1EDR4). This app adds Realtek adapters: a stick that is Wi-Fi and Bluetooth in '
             "one (TP-Link's Archer T2UB Nano or Archer TX10UB Nano, and other RTL8821CU, RTL8851BU or RTL8822BU "
             'sticks) does both, and Realtek '
             'Bluetooth 5 dongles (TP-Link UB500) work too. The drivers are loaded only on the kernel they were '
             'built for.', False),
            ('Added by this app for Realtek adapters', RTL.DETAIL, False),
        ]
    rows += [
        ('Which games', 'The game versions its author lists (the list is on his project page). From v0.4 the '
         'menu finds what it needs in the game each time the game starts, so a game program this app has changed '
         'can have it too. Where it cannot, the game runs as Stern shipped it, with no Bluetooth entry.', False),
        ('If something fails', "The plain game starts whenever the plugin's own parts are missing or do not start. "
         'If the game crashes, Bluetooth switches itself off until it is switched back on. Restarting the game '
         'does not switch it off.', False),
        ('Kept on the machine', "Paired headphones and settings, in /dump/spikebt on the machine's own data. A "
         'card build does not touch them.', False),
        ('To undo', 'Untick it and write the card, or Take it off the machine: the folder is taken off and the '
         'script put back.', False),
        ('Straight onto the machine', 'Put it on the machine now makes the same changes over remote access, with '
         'no card to write: each file is written beside its place, checked, then moved into place, and the '
         'machine restarts.', False),
    ]
    return tuple(rows)


DETAILS = details(SPIKE2)


def platform_of(mfr):
    """The card platform of *mfr*'s current era that the plugin goes on, or None."""
    # parity: another developer's plugin that only knows Stern's Spike 2 and Spike 3 programs
    if mfr is None or getattr(mfr, 'key', '') != 'stern':
        return None
    return {'spike2': SPIKE2, 'spike3': SPIKE3}.get(getattr(mfr, '_era', ''))


def offered(mfr):
    """Whether *mfr*'s current platform could ever take the plugin (Stern Spike 2 and Spike 3)."""
    return platform_of(mfr) is not None


def _read(reader, path, limit=32 << 20):
    """The bytes of the regular file at *path*, None when there is none."""
    node = ssh_card.resolve(reader, path)[1]                # PAD-1619: Stern's updater links game_monitor
    if node is None:
        return None
    if stat.S_IFMT(node['mode']) != stat.S_IFREG or node['size'] > limit:
        raise ExtrasError('A Bluetooth system file on the card has an unsafe type or size.')
    return reader.read_file_bytes(node)


def _names(reader, path):
    """The entries of the folder at *path* (no dots), [] when there is none."""
    node = ssh_card._node(reader, path)
    if node is None:
        return []
    if stat.S_IFMT(node['mode']) != stat.S_IFDIR:
        raise ExtrasError('A Bluetooth destination folder on the card is a link or special file.')
    return sorted(name for name, _ino, _kind in reader._iter_dir(node) if name not in ('.', '..'))


def _tree(reader, path):
    """``(files, folders)`` under the plugin's folder *path*, as paths relative to it: its files, and the files of
    each folder in it one level down (PAD-1691: a release keeps ``adapters/rtl8761bu-init.sh`` there).  Anything
    deeper, a name this app does not know, or a link is refused."""
    files, folders = [], []
    for name in _names(reader, path):
        if not _SAFE.match(name):
            raise ExtrasError('The Bluetooth folder on the card holds a file this app does not know.')
        node = ssh_card._node(reader, path + '/' + name)
        if node is not None and stat.S_IFMT(node['mode']) == stat.S_IFDIR:
            folders.append(name)
            for inner in _names(reader, path + '/' + name):
                sub = ssh_card._node(reader, path + '/' + name + '/' + inner)
                if not _SAFE.match(inner) or sub is None or stat.S_IFMT(sub['mode']) == stat.S_IFDIR:
                    raise ExtrasError('The Bluetooth folder on the card holds a file this app does not know.')
                files.append(name + '/' + inner)
        else:
            files.append(name)
    return sorted(files), folders


def _folders_of(names):
    """The folders (relative to the plugin's folder) the files *names* sit in."""
    return sorted({n.rsplit('/', 1)[0] for n in names if '/' in n})


def _find(lines, block):
    n = len(block)
    return next((k for k in range(len(lines) - n + 1) if lines[k:k + n] == block), None)


def s3_monitor_text(text, on):
    """A Spike 3 game start-up script for the choice *on*: the block in place of Stern's line, or that line back.
    ExtrasError when the script is not Stern's with exactly one such line."""
    lines = (text.decode('utf-8', 'replace') if isinstance(text, bytes) else text).split('\n')
    for block in S3_BLOCKS:
        k = _find(lines, block)
        if k is not None:
            lines[k:k + len(block)] = [S3_RUN_LINE]
            break
    hits = [i for i, l in enumerate(lines) if l == S3_RUN_LINE]
    if len(hits) != 1 or not any(l.strip() == 'GAME_EXIT_REASON="$?"' for l in lines[hits[0] + 1:hits[0] + 2]):
        raise ExtrasError(NOT_STOCK)
    if on:
        lines[hits[0]:hits[0] + 1] = S3_HOOK_LINES
    return '\n'.join(lines)


def inspect_root(reader, platform=SPIKE2):
    """What a system partition carries: ``dict(enabled, hooked, files, release)``, or ExtrasError when its
    start-up script is not known.  *enabled* is the whole install: the block, the ``enabled`` file, on Spike 2 the
    wrapper, and every file its own SHA256SUMS names, reading back as that list says."""
    script = _read(reader, MONITOR, 64 << 10)
    if not script:
        raise ExtrasError(NOT_STOCK)
    if platform == SPIKE3:
        if b'Stern Pinball Spike 3' not in (_read(reader, '/etc/issue', 64 << 10) or b''):
            raise ExtrasError('This Spike 3 system partition is not one this app knows.')
        s3_monitor_text(script, False)                      # refuses a script that is not a known form
        hooked = any(_find(script.decode('utf-8', 'replace').split('\n'), b) is not None for b in S3_BLOCKS)
        current = _find(script.decode('utf-8', 'replace').split('\n'), S3_HOOK_LINES) is not None
        wrapper, wrapper_ok = None, True
        keep = keep_bonds_state(reader)
    else:
        try:
            B.monitor_text(script, False)
        except ExtrasError:
            raise ExtrasError(NOT_STOCK) from None
        hooked = B.has_block(script, B.BT_HOOK_LINES)
        current = _find(script.decode('utf-8', 'replace').split('\n'), B.BT_HOOK_LINES) is not None
        wrapper = _read(reader, WRAPPER, 64 << 10)
        wrapper_ok = wrapper == WRAPPER_TEXT.encode()
        keep = {'state': '', 'kept': None}
    names, folders = _tree(reader, DIR)
    release = (_read(reader, RELEASE, 64) or b'').decode('ascii', 'replace').strip() if 'pad-release' in names else ''
    intact = False
    if hooked and 'enabled' in names and card_plugins.SUMS in names and card_plugins.TAG.match(release):
        try:
            sums = card_plugins.parse_sums(_read(reader, DIR + '/' + card_plugins.SUMS, 64 << 10) or b'')
        except PluginError:
            sums = {}
        intact = bool(sums) and set(PLUGIN.needs[ARCHES[platform]]) <= set(sums) and all(
            n in names and card_plugins.sha256(_read(reader, DIR + '/' + n) or b'') == h for n, h in sums.items())
    # PAD-2111: a block from before it (the launcher left off after every restart) is not the whole install, so
    # a build puts the current one on
    return {'enabled': bool(intact and current and wrapper_ok and keep['state'] != 'todo'), 'hooked': hooked,
            'files': bool(names or folders) or wrapper is not None or keep['state'] == 'done' or keep['kept'] is not None,
            'release': release if card_plugins.TAG.match(release) else ''}


def inspect_image(path, *, allow_pending=False, key_source=None):
    """Never raises: ``{'supported', 'reason', 'enabled', 'release', 'platform'}`` (and ``'partition'`` on
    Spike 2) for the card image at *path*.  A Spike 3 card needs the user's key to be looked into."""
    platform = ''
    try:
        ssh_card._regular(path, allow_pending=allow_pending)
        with open(path, 'rb') as f:
            parts = ssh_card._partitions(f)
            p2 = next((p for p in parts if p[0] == 2 and p[1] == 0x83), None)
            if p2 is None:
                raise ExtrasError(NOT_OFFERED)
            f.seek(p2[2])
            luks = f.read(6) == b'LUKS\xba\xbe'
            if not luks:
                platform = SPIKE2
                info = inspect_root(Ext4Reader(f, p2[2], p2[3]), SPIKE2)
        if luks:
            platform = SPIKE3
            from . import ssh_spike3
            with ssh_spike3.open_rootfs(path, key_source=key_source) as vol:
                info = inspect_root(Ext4Reader(vol, 0, vol.size), SPIKE3)
        info.update(supported=True, reason='', partition=p2, platform=platform)
        return info
    except (OSError, ValueError, Ext4Error, struct.error) as e:
        reason = str(e).replace('Remote access (SSH) needs', 'This plugin needs')
        if 'before configuring SSH' in reason:
            reason = NO_KEY
        return {'supported': False, 'reason': reason, 'enabled': False, 'release': '', 'platform': platform}


def known_games(platform):
    """``{sha256 of a game program: its name}`` the installed release's menu knows for *platform*, or None when
    the list was not kept at install (then the app says nothing either way)."""
    texts = card_plugins.source_texts(PLUGIN)
    out = {}
    try:
        if platform == SPIKE3:
            rows = [json.loads(t) for p, t in sorted(texts.items()) if p.startswith('profiles/spike3/')]
            for row in rows:
                out[row['executable_sha256']] = '%s %s' % (row['title'], row.get('version', ''))
        elif 'profiles/supported-games.json' in texts:
            for row in json.loads(texts['profiles/supported-games.json'])['games']:
                out[row['executable_sha256']] = row['title']
    except (ValueError, KeyError, TypeError):
        return None
    return {k: v.strip() for k, v in out.items() if re.match(r'^[0-9a-f]{64}$', str(k))} or None


def _hash_node(reader, node):
    if node is None or stat.S_IFMT(node['mode']) != stat.S_IFREG or not 0 < node['size'] <= (512 << 20):
        raise ExtrasError("The card's game program could not be read.")
    digest = hashlib.sha256()
    for _offset, chunk in reader.read_file_chunks(node):
        digest.update(chunk)
    return digest.hexdigest()


def game_program_sha256(path, key_source=None):
    """``(platform, sha256)`` of the game program the card at *path* starts: the file its menu would be loaded
    into.  ExtrasError (or an OSError) when it cannot be told: a multi-boot card, a card that is not unlocked."""
    with open(path, 'rb') as f:
        parts = ssh_card._partitions(f)
        p2 = next((p for p in parts if p[0] == 2), None)
        if p2 is None:
            raise ExtrasError(NOT_OFFERED)
        f.seek(p2[2])
        if f.read(6) != b'LUKS\xba\xbe':
            p3 = next((p for p in parts if p[0] == 3 and p[1] == 0x83), None)
            if p3 is None:
                raise ExtrasError("The card's games partition was not found.")
            reader = Ext4Reader(f, p3[2], p3[3])
            node = ssh_card._node(reader, '/game')
            hops = 0
            while node is not None and stat.S_IFMT(node['mode']) == stat.S_IFLNK and hops < 4:
                target = reader.read_symlink(node)
                target = target.decode('utf-8', 'replace') if isinstance(target, bytes) else target
                node = ssh_card._node(reader, target if target.startswith('/') else '/' + target)
                hops += 1
            return SPIKE2, _hash_node(reader, node)
    from . import ssh_spike3
    from ..plugins.stern import spike3_modes
    with ssh_spike3.open_volume(path, 'games', key_source=key_source) as vol:
        reader = Ext4Reader(vol, 0, vol.size)
        state, target = spike3_modes.card_state(reader)
        if state not in ('stock', 'modes') or not target:
            raise ExtrasError("The card's game program could not be told (a multi-boot card starts several).")
        node = None
        if state == 'modes':                                # the program this app made for the card, when it did
            node = ssh_card._node(reader, '/' + spike3_modes.MODE_DIR + '/game.pad')
        return SPIKE3, _hash_node(reader, node or spike3_modes.game_program(reader, target))


def finds_games(tag):
    """Whether release *tag* looks for what it needs in the game when the game starts (v0.4.0 on), so that a game
    program its author does not list can still get the Bluetooth entry."""
    return bool(card_plugins.TAG.match(tag or '')) and card_plugins.tag_key(tag) >= (0, 4, 0)


def _not_listed(where, tag, count):
    """``dict(known, text)`` for a game program the installed release's list does not name."""
    if finds_games(tag):
        return {'known': None, 'text': (
            "%s game program is not one of the %d its author lists for this kind of machine (a game program this "
            'app has changed never is). spike-pinball-bluetooth %s looks for what it needs in the game each time '
            'the game starts: where it finds it the Bluetooth entry is there, where it does not the game runs as '
            'it is.' % (where, count, tag))}
    return {'known': False, 'text': (
        "%s game program is not one spike-pinball-bluetooth %s knows, so the game will run as it is, "
        'with no Bluetooth entry. It knows exact game versions only (%d of them for this kind of machine), and a '
        'game program this app has changed (Music Mode rows, editions) is not one of them.' % (where, tag, count))}


def game_check(path, key_source=None):
    """Whether the installed release's menu knows the game program of the card at *path*:
    ``dict(known, text)`` with *known* True, False, or None when it cannot be told.  Never raises."""
    rec = card_plugins.installed(PLUGIN)
    if rec is None:
        return {'known': None, 'text': ''}
    try:
        platform, digest = game_program_sha256(path, key_source)
    except (OSError, ValueError, Ext4Error, struct.error, KeyError, TypeError):
        return {'known': None, 'text': ''}
    games = known_games(platform)
    if games is None:
        return {'known': None, 'text': ''}
    if digest in games:
        return {'known': True, 'text': "This card's game is one %s %s knows: %s." % (
            'spike-pinball-bluetooth', rec['tag'], games[digest])}
    return _not_listed("This card's", rec['tag'], len(games))


def describe(info):
    if not info.get('supported'):
        return ''
    return ('spike-pinball-bluetooth %s, started with the game' % info['release'] if info.get('enabled')
            else 'no Bluetooth headphones (as shipped)')


def validate_request(original, project, key_source=None):
    """The project's saved choice (``{'enabled'}``) when a build must apply it, None when it never set one."""
    config = card_extras.load_bluetooth(project)
    if config is None:
        return None
    info = inspect_image(original, key_source=key_source)
    if not info['supported']:
        if not config['enabled']:
            return None
        raise ExtrasError(info['reason'])
    if config['enabled'] and card_plugins.installed(PLUGIN) is None:
        raise ExtrasError(NOT_INSTALLED)
    return config


def wanted_release(config):
    """The release a build with *config* puts on the card ('' for off or nothing installed)."""
    rec = card_plugins.installed(PLUGIN) if config and config.get('enabled') else None
    return rec['tag'] if rec else ''


def guard_flash(project, image):
    config = validate_request(image, project)
    if config is None:
        return
    info = inspect_image(image)
    if info['enabled'] != config['enabled'] or (config['enabled'] and info['release'] != wanted_release(config)):
        raise ExtrasError('Build the complete image first to apply the pending Bluetooth headphones change, then '
                          'flash that build.')


def _stop(cancel):
    if cancel is not None and cancel():
        raise ExtrasError('The Bluetooth headphones preparation was canceled.')


def _command(ex, program, *args):
    try:
        return ssh_card._command(ex, program, *args)
    except ExtrasError:
        raise ExtrasError('Bluetooth headphones preparation failed running %s; no completed build was produced.'
                          % program) from None


def free_bytes(part):
    """The free space of the ext filesystem in the file *part*, from its superblock."""
    with open(part, 'rb') as f:
        f.seek(1024)
        sb = f.read(0x60)
    if len(sb) < 0x60 or sb[0x38:0x3a] != b'\x53\xef':
        raise ExtrasError('The card system partition is not a readable ext filesystem.')
    return struct.unpack_from('<I', sb, 0x0c)[0] * (1024 << struct.unpack_from('<I', sb, 0x18)[0])


def card_files(members, tag):
    """``{name in DIR: (bytes, mode)}`` for the release *members* at *tag*: the archive's files as they are, and
    the two of ours."""
    out = dict(members)
    out['enabled'] = (b'', 0o644)
    out['pad-release'] = ((tag + '\n').encode('ascii'), 0o644)
    return out


def realtek_files():
    """PAD's Realtek adapter files for a Spike 2 card (:mod:`bluetooth_rtl`), ExtrasError when the bundle is
    damaged."""
    try:
        return RTL.files()
    except RTL.MissingFile as e:
        raise ExtrasError(str(e)) from None


def realtek_removal(reader, plain):
    """debugfs commands taking PAD's Realtek adapter files off a card (and its own two folders, when nothing else
    is in them)."""
    out = []
    for dest in sorted(RTL.FILES):
        if plain(reader, dest) is not None:
            out.append('rm %s' % dest)
    for folder in RTL.OWN_DIRS:
        if ssh_card._node(reader, folder) is not None:
            left = [n for n in _names(reader, folder) if folder + '/' + n not in RTL.FILES]
            if not left:
                out.append('rmdir %s' % folder)
    return out


def prepare_rootfs(part, work, on, members=None, tag='', cancel=None, platform=SPIKE2):
    """Bring the scratch plaintext ext filesystem *part* to the choice *on* (with the release *members* at *tag*),
    checked before and after."""
    part, work = Path(part), Path(work)
    size = part.stat().st_size
    s3 = platform == SPIKE3
    ex = create_executor()
    _stop(cancel)
    exec_part = ex.to_exec_path(str(part))
    _command(ex, 'e2fsck', '-fn', exec_part)
    commands, staged_n = [], [0]
    want = card_files(members, tag) if on else {}
    # parity: Realtek adapter files only go on Spike 2, Spike 3 has its own drivers
    rtl = realtek_files() if on and not s3 else {}         # Realtek Wi-Fi + Bluetooth adapters (PAD-1685)
    dirs = ('/usr', '/usr/local', DIR) if s3 else ('/usr', '/usr/local', '/usr/local/bin', '/etc', '/etc/init.d', DIR)
    if rtl:
        dirs += RTL.DIRS

    def stage(data):
        staged_n[0] += 1
        staged = work / ('bt-%03d' % staged_n[0])
        staged.write_bytes(data)
        src = ex.to_exec_path(str(staged))
        if any(c in src for c in ('"', '\n', '\r', '\\')):
            raise ExtrasError('The staging path contains unsupported filesystem-tool characters.')
        return src

    def plain(reader, dest):
        node = ssh_card._node(reader, dest)
        if node is not None and (stat.S_IFMT(node['mode']) != stat.S_IFREG or node['links'] != 1):
            raise ExtrasError('A Bluetooth destination on the card is a link or hard-linked file.')
        return node

    def put(reader, dest, data, mode):
        if plain(reader, dest) is not None:
            commands.append('rm %s' % dest)
        commands.append('write "%s" %s' % (stage(data), dest))
        for fld, val in (('mode', '0100%o' % mode), ('uid', '0'), ('gid', '0')):
            commands.append('set_inode_field %s %s %s' % (dest, fld, val))

    with part.open('rb') as f:
        r = Ext4Reader(f, 0, size)
        state = inspect_root(r, platform)
        script = _read(r, MONITOR, 64 << 10)
        there, there_dirs = _tree(r, DIR)
        # parity: dispatch, each era has its own monitor script
        if s3:
            want_script = s3_monitor_text(script, on).encode('utf-8')
        else:
            buttons = ssh_card._node(r, B.SO) is not None and (
                state['hooked'] or B.has_block(script, B.ALL_HOOK_LINES))
            want_script = B.monitor_text(script, buttons, mode=ssh_card._node(r, B.MODE_SO) is not None,
                                         menu=ssh_card._node(r, B.MENU_SO) is not None, bluetooth=on,
                                         rec=ssh_card._node(r, B.REC_SO) is not None).encode('utf-8')
        if on:
            need = sum(len(d) + 4096 for d, _ in list(want.values()) + list(rtl.values())) + MARGIN
            if free_bytes(part) < need:
                raise ExtrasError("The card's system partition has %.1f MB free and Bluetooth headphones needs "
                                  '%.1f MB.' % (free_bytes(part) / 1e6, need / 1e6))
            for path in dirs:
                node = ssh_card._node(r, path)
                if node is None:
                    commands.append('mkdir %s' % path)
                elif stat.S_IFMT(node['mode']) != stat.S_IFDIR:
                    raise ExtrasError('A Bluetooth destination folder on the card is a link or special file.')
            for name in there:
                if name not in want:                        # a file of another release: it does not stay
                    plain(r, DIR + '/' + name)
                    commands.append('rm %s/%s' % (DIR, name))
            want_dirs = _folders_of(want)
            for sub in there_dirs:                          # a folder of another release, now empty
                if sub not in want_dirs:
                    commands.append('rmdir %s/%s' % (DIR, sub))
            for sub in want_dirs:
                if sub not in there_dirs:
                    commands.append('mkdir %s/%s' % (DIR, sub))
            for name, (data, mode) in sorted(want.items()):
                if name not in there or _read(r, DIR + '/' + name) != data:
                    put(r, DIR + '/' + name, data, mode)
            # parity: the wrapper script is only used on Spike 2
            if not s3 and _read(r, WRAPPER, 64 << 10) != WRAPPER_TEXT.encode():
                put(r, WRAPPER, WRAPPER_TEXT.encode(), 0o755)
            for dest, (data, mode) in sorted(rtl.items()):
                node = plain(r, dest)
                if node is None or _read(r, dest, 8 << 20) != data or stat.S_IMODE(node['mode']) != mode:
                    put(r, dest, data, mode)
        else:
            for name in there:
                plain(r, DIR + '/' + name)
                commands.append('rm %s/%s' % (DIR, name))
            commands += ['rmdir %s/%s' % (DIR, sub) for sub in there_dirs]
            if ssh_card._node(r, DIR) is not None:
                commands.append('rmdir %s' % DIR)
            # parity: the wrapper script is only used on Spike 2
            if not s3 and plain(r, WRAPPER) is not None:
                commands.append('rm %s' % WRAPPER)
        if not rtl:                                         # off (or Spike 3): PAD's Realtek files go
            commands += realtek_removal(r, plain)
        monitor = ssh_card.script_dest(r, MONITOR, 'Bluetooth')
        if want_script != script:
            put(r, monitor, want_script, 0o755)
        want_s40 = None                                     # Spike 3's saved pairings: (script, the copy kept)
        # parity: Spike 3 keeps saved pairings in its own S40 script
        if s3:
            keep = keep_bonds_state(r)
            if on:
                rule = keep_bonds_rule(want[KEEP_SCRIPT][0]) if KEEP_SCRIPT in want else None
                new = s3_keep_bonds_text(keep['script'], rule) if keep['script'] is not None else None
                if new is not None:
                    want_s40 = (new.encode('utf-8'), keep['script'])
                    if ssh_card._node(r, S40_KEPT_DIR) is None:
                        commands.append('mkdir %s' % S40_KEPT_DIR)
                        commands.append('set_inode_field %s mode 040700' % S40_KEPT_DIR)
                    put(r, S40_KEPT, keep['script'], keep['mode'])
                    put(r, S40, want_s40[0], keep['mode'])
            else:
                back = s3_forget_bonds_text(keep['script'], keep['kept']) if keep['script'] is not None else None
                if back is not None:
                    put(r, S40, back.encode('utf-8'), keep['mode'])
                if ssh_card._node(r, S40_KEPT_DIR) is not None:
                    left = _names(r, S40_KEPT_DIR)
                    if 'S40bluetoothd' in left and plain(r, S40_KEPT) is not None:
                        commands.append('rm %s' % S40_KEPT)
                    if left in ([], ['S40bluetoothd']):
                        commands.append('rmdir %s' % S40_KEPT_DIR)
    script_file = work / 'debugfs.commands'
    script_file.write_text('\n'.join(commands) + '\n')
    if commands:
        _command(ex, 'debugfs', '-w', '-f', ex.to_exec_path(str(script_file)), exec_part)
    _command(ex, 'e2fsck', '-fn', exec_part)
    with part.open('rb') as f:
        r = Ext4Reader(f, 0, size)
        after = inspect_root(r, platform)
        node = ssh_card.resolve(r, MONITOR)[1]
        ok = after['enabled'] == on and _read(r, MONITOR, 64 << 10) == want_script \
            and stat.S_IMODE(node['mode']) == 0o755
        if on:
            ok = ok and after['release'] == tag and _tree(r, DIR) == (sorted(want), _folders_of(want)) and all(
                _read(r, DIR + '/' + n) == d and stat.S_IMODE(ssh_card._node(r, DIR + '/' + n)['mode']) == m
                for n, (d, m) in want.items())
            if want_s40 is not None:
                ok = ok and _read(r, S40, 64 << 10) == want_s40[0] and _read(r, S40_KEPT, 64 << 10) == want_s40[1]
            ok = ok and all(_read(r, p, 8 << 20) == d and stat.S_IMODE(ssh_card._node(r, p)['mode']) == m
                            for p, (d, m) in rtl.items())
        else:
            ok = ok and not after['files'] and ssh_card._node(r, DIR) is None
        if not rtl:
            ok = ok and all(ssh_card._node(r, p) is None for p in RTL.FILES)
        if not ok:
            raise ExtrasError('The Bluetooth headphones files did not read back from the card as written.')


def note(on, tag='', platform=SPIKE2):
    if not on:
        return 'Bluetooth headphones: off, as Stern ships it.'
    return ('Bluetooth headphones: spike-pinball-bluetooth %s is on the card. %s' % (
        tag, "It uses the machine's own Bluetooth radio." if platform == SPIKE3
        else 'A Spike 2 machine needs a USB Bluetooth adapter.'))


def apply_to_build(original, output, config, log=None, cancel=None, key_source=None):
    """Put the project's choice *config* on the built image *output* (never *original*), or raise before success.
    Returns the line for the build's summary ('' when nothing is asked or nothing is on the card).  *key_source*
    is the user's Spike 3 key, as a Spike 3 build has it."""
    if config is None:
        return ''
    if type(config.get('enabled')) is not bool:
        raise ExtrasError('Invalid Bluetooth headphones option.')
    on = config['enabled']
    ssh_card._regular(original)
    ssh_card._regular(output, allow_pending=True, writable=True)
    if os.path.samefile(original, output):
        raise ExtrasError('Bluetooth headphones preparation must not write the original image.')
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
    platform = dest['platform']
    tag, members = '', None
    if on:
        try:
            tag, members = card_plugins.files(PLUGIN, ARCHES[platform])
        except PluginError as e:
            raise ExtrasError(str(e)) from None
    if (on and dest['enabled'] and dest['release'] == tag) or (not on and not (dest['hooked'] or dest['files'])):
        if log and on:
            log(note(on, tag, platform), 'info')
        return note(on, tag, platform) if on else ''
    _stop(cancel)

    def prepare(part, work):
        prepare_rootfs(part, work, on, members, tag, cancel=cancel, platform=platform)

    if platform == SPIKE3:
        from . import ssh_spike3
        ssh_spike3.rewrite_rootfs(output, prepare, keys, cancel=cancel, what='Bluetooth headphones', stop=_stop)
    else:
        _, _, start, size = dest['partition']
        if shutil.disk_usage(Path(output).parent).free < size + (64 << 20):
            raise ExtrasError('Not enough free space to prepare Bluetooth headphones on the system partition.')
        ssh_card.rewrite_partition(output, start, size, prepare, cancel, what='Bluetooth headphones', stop=_stop)
    after = inspect_image(output, allow_pending=True, key_source=keys)
    if after.get('enabled') != on or (on and after.get('release') != tag):
        raise ExtrasError('The Bluetooth headphones choice on the built image did not read back as written.')
    said = note(on, tag, platform)
    if log:
        log(said, 'info')
    if on:
        # the card as built: a build that changed the game program made one the menu does not know
        check = game_check(output, keys)
        if check['known'] is False:
            if log:
                log(check['text'], 'warning')
            said += '\n' + check['text']
    return said


# ------------------------------------------------------------------ on the machine, over remote access
#: His launcher switches itself off (the file DISABLED, on the machine's own data) after a game that ended badly,
#: and nothing a card write does brings it back: that file is not on the card.  The Plugins tab asks the machine,
#: and takes the mark away when it is there.
GAME_LOG = '/tmp/spikebt-game.log'                # what his menu said when the game last started
NO_PROFILE = 'no validated profile'              # ... when it does not know the game program (before v0.4)
#: PAD-2111: the launcher's own note of the exit that switched it off, and the line of the block that keeps it on
#: through a restart (a start-up script from before it has not got it)
HELPER_LOG = '/dump/spikebt/live/helper.log'
KEEPS_ON = '137|143)'
STATUS = ('[ -f ' + ENABLED + ' ] && echo on-card; [ -e ' + DISABLED + ' ] && echo switched-off; '
          'echo "release $(cat ' + RELEASE + ' 2>/dev/null)"; pidof spikebt >/dev/null 2>&1 && echo helper-running; '
          'grep -q "' + NO_PROFILE + '" ' + GAME_LOG + ' 2>/dev/null && echo no-profile; '
          'grep -qF "' + KEEPS_ON + '" ' + MONITOR + ' 2>/dev/null && echo keeps-on; '
          "sed -n 's/^Bluetooth menu disabled after game exit \\([0-9]*\\);.*/last-exit \\1/p' " + HELPER_LOG
          + ' 2>/dev/null | tail -n 1; true')


def parse_status(text):
    """``dict(on_card, switched_off, release, helper, no_profile, keeps_on, last_exit)`` from :data:`STATUS`'s
    answer.  *keeps_on*: the start-up script keeps the plugin on through a restart (PAD-2111); *last_exit*: the
    game's exit code the launcher last switched itself off after, None when it has not said."""
    lines = [l.strip() for l in (text or '').splitlines()]
    release = next((l.split(None, 1)[1] for l in lines if l.startswith('release ') and len(l.split()) == 2), '')
    code = next((l.split()[1] for l in lines if l.startswith('last-exit ') and len(l.split()) == 2), '')
    return {'on_card': 'on-card' in lines, 'switched_off': 'switched-off' in lines,
            'release': release if card_plugins.TAG.match(release) else '', 'helper': 'helper-running' in lines,
            'no_profile': 'no-profile' in lines, 'keeps_on': 'keeps-on' in lines,
            'last_exit': int(code) if code.isdigit() and len(code) <= 3 else None}


def _tag(tag):
    return tag if card_plugins.TAG.match(tag or '') else ''


def behind(release, installed, where='The machine'):
    """PAD-1678: the sentence for a machine (or card) that carries release *release* while this computer has
    *installed*, '' when they are the same or either is not known.  Installing a newer release on the computer
    changes no machine and no card: David's Godzilla kept v0.3.0, with no Bluetooth entry in its menus, while the
    Plugins tab said v0.4.4 was installed and, in green, that the plugin was on the machine and switched on."""
    release, installed = _tag(release), _tag(installed)
    if not release or not installed or release == installed:
        return ''
    if card_plugins.tag_key(release) > card_plugins.tag_key(installed):
        return ('%s has spike-pinball-bluetooth %s, newer than the %s installed on this computer.'
                % (where, release, installed))
    if where == 'The machine':
        return ('The machine still has spike-pinball-bluetooth %s; this computer has %s. Installing a version on '
                'this computer does not change the machine: Put it on the machine now puts %s on it.'
                % (release, installed, installed))
    return ('%s has spike-pinball-bluetooth %s; this computer has %s, and a card written from this project gets %s.'
            % (where, release, installed, installed))


def needs_update(release, installed):
    """Whether *release*, on a machine or a card, is older than the *installed* one."""
    release, installed = _tag(release), _tag(installed)
    return bool(release and installed and card_plugins.tag_key(release) < card_plugins.tag_key(installed))


def machine_state(machine):
    """What a connected machine says of the plugin, and nothing changed there: :func:`parse_status`'s dict."""
    answer = machine.sh(STATUS, timeout=20, check=False)
    return parse_status(answer[1] if isinstance(answer, tuple) else answer)


def check_machine(machine, installed=''):
    """Ask a connected ``remote_send`` machine how the plugin is doing there and, when its launcher has switched
    itself off, switch it back on.  The sentence to show; with *installed* (the release on this computer) it
    says so when the machine carries another one."""
    return machine_report(machine, installed)['text']


def machine_report(machine, installed=''):
    """``dict(text, release, on_card, behind)`` for :func:`check_machine`: *behind* is True when the machine's
    release is older than *installed*, and *text* then says how to bring it up to date."""
    def sh(script):
        answer = machine.sh(script, timeout=20, check=False)
        return answer[1] if isinstance(answer, tuple) else answer
    state = parse_status(sh(STATUS))
    old_script = state['on_card'] and not state['keeps_on']
    out = {'release': state['release'], 'on_card': state['on_card'],
           'behind': state['on_card'] and (needs_update(state['release'], installed) or old_script)}
    extra = behind(state['release'], installed) if state['on_card'] else ''
    if old_script:
        extra = (extra + ' ' if extra else '') + OLD_SCRIPT
    if state['on_card'] and state['no_profile'] and not finds_games(state['release']):
        # what David's machine said: the helper runs, and the menu is not in the game
        extra = ('Its menu did not go into the game the last time the game started: %s knows exact game programs '
                 'only, and this one is not one of them (a game program this app has changed never is), so there '
                 'is no Bluetooth entry in the menus.%s' % (state['release'] or 'this release',
                                                            ' ' + extra if extra else ''))
    out['text'] = _check_text(state, sh) + (' ' + extra if extra else '')
    return out


#: PAD-2111: a machine whose start-up script came from an older version of this app
OLD_SCRIPT = ('This machine has an older start-up script that switches Bluetooth off each time the game is '
              'restarted. Put it on the machine now replaces it, so Bluetooth stays on.')


def _why_off(code):
    """When the launcher switched itself off, from the game's exit *code* it noted."""
    if code in (137, 143):
        return 'when the game was restarted'
    if code is not None:
        return 'when the game crashed (exit code %d)' % code
    return 'after a game that ended badly'


def _check_text(state, sh):
    if not state['on_card']:
        return ("This machine's card has no Bluetooth headphones on it. Put it on the machine now with the "
                'button here: there is no card to write.')
    what = 'spike-pinball-bluetooth %s is on the machine' % (state['release'] or '(a release this app did not put on)')
    if state['switched_off']:
        sh('rm -f ' + DISABLED)
        if parse_status(sh(STATUS))['switched_off']:
            raise ExtrasError('%s and has switched itself off; the mark could not be taken away.' % what)
        if state['keeps_on']:
            when = 'the next time the game starts: restart the game on the Network tab, or switch the machine off and on'
        else:                                       # a restart would switch it off again on this script
            when = 'the next time the machine is switched off and on'
        return '%s. It had switched itself off %s. It is switched back on from %s.' % (
            what, _why_off(state['last_exit']), when)
    return '%s and switched on%s.' % (what, ', and its helper is running' if state['helper'] else
                                      '; its helper is not running, which is normal on a game version it does '
                                      'not know or with no Bluetooth adapter')


# ---- PAD-1643: the same install, straight onto a running machine (David: "i don't want to have to re-build my
# card to have bluetooth headphones on it. can we make a feature for updating the card over remote access to
# enable bluetooth?").  A running machine has its system partition mounted (a Spike 3's already unlocked), so the
# files a build would put on the card go on as files: written beside their place, checked by their sha1, moved
# into place, read back.  The game's start-up script is read only when the machine starts, so it restarts.
NOT_A_MACHINE = ('The machine at this address is not a Stern Spike 2 or Spike 3 machine this app knows, so '
                 'Bluetooth headphones cannot be put on it.')
_SAFE = re.compile(r'^[A-Za-z0-9._-]{1,64}$')
NEW = '.pad-new'                                 # a file on its way: written beside its place under this name


def _q(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


def _msh(machine, script, timeout=120):
    answer = machine.sh(script, timeout=timeout, check=False)
    return answer if isinstance(answer, tuple) else (0, answer)


def _mread(machine, path, limit=64 << 10):
    try:
        with machine.sftp.open(path, 'rb') as f:
            data = f.read(limit + 1)
    except (OSError, IOError):
        return None
    if len(data) > limit:
        raise ExtrasError('A Bluetooth system file on the machine has an unsafe size.')
    return data


#: one question, answered in lines: what kind of machine, where its start-up script really is (PAD-1619: Stern's
#: own updater leaves it a link into /spk/packages; the link stays and its file is the one rewritten), which of
#: this app's own objects its card has, what is in the plugin's folder, and the room on its system partition
PROBE = ('echo "arch $(uname -m)"; grep -q "Stern Pinball Spike 3" /etc/issue 2>/dev/null && echo spike3; '
         'p=' + MONITOR + '; n=0; while [ -L "$p" ] && [ $n -lt 8 ]; do t=$(readlink "$p"); '
         'case "$t" in /*) p=$t ;; *) p=$(dirname "$p")/$t ;; esac; n=$((n+1)); done; '
         '[ -f "$p" ] && [ ! -L "$p" ] && echo "monitor $p"; '
         'for f in ' + ' '.join((B.MENU_SO, B.SO, B.MODE_SO, B.REC_SO, WRAPPER) + tuple(sorted(RTL.FILES))) + '; do '
         '[ -f "$f" ] && echo "have $f"; done; '
         'for d in ' + ' '.join(RTL.OWN_DIRS) + '; do [ -d "$d" ] && echo "rtldir $d $(ls -A "$d" | wc -l)"; done; '
         # the plugin's folder, and each folder in it one level down (PAD-1691: ``adapters/``)
         '[ -d ' + DIR + ' ] && { echo dir; for f in ' + DIR + '/* ' + DIR + '/.[!.]*; do '
         '[ -e "$f" ] || [ -L "$f" ] || continue; if [ -f "$f" ] && [ ! -L "$f" ]; then echo "file ${f##*/}"; '
         'elif [ -d "$f" ] && [ ! -L "$f" ]; then s=${f##*/}; echo "sub $s"; for g in "$f"/* "$f"/.[!.]*; do '
         '[ -e "$g" ] || [ -L "$g" ] || continue; if [ -f "$g" ] && [ ! -L "$g" ]; then echo "file $s/${g##*/}"; '
         'else echo "odd $s/${g##*/}"; fi; done; '
         'else echo "odd ${f##*/}"; fi; done; }; '
         'for f in ' + S40 + ' ' + S40_KEPT + '; do [ -f "$f" ] && [ ! -L "$f" ] && echo "have $f"; done; '
         '[ -d ' + S40_KEPT_DIR + ' ] && [ ! -L ' + S40_KEPT_DIR + ' ] && echo "keptdir $(ls -A ' + S40_KEPT_DIR
         + ' 2>/dev/null | wc -l)"; '
         'echo "free $(df -k / 2>/dev/null | tail -n 1)"; true')


def probe_machine(machine):
    """What a connected machine is and has: ``dict(platform, monitor, have, dir, names, free)``.  ExtrasError for
    a machine that is not one the plugin goes on, or whose plugin folder holds something that is not a file."""
    lines = [l.rstrip('\r') for l in _msh(machine, PROBE, 60)[1].splitlines()]
    arch = next((l[5:].strip() for l in lines if l.startswith('arch ')), '')
    monitor = next((l[8:].strip() for l in lines if l.startswith('monitor ')), '')
    if 'spike3' in lines and arch == 'aarch64':
        platform = SPIKE3
    elif arch.startswith('armv7') and 'spike3' not in lines:
        platform = SPIKE2
    else:
        raise ExtrasError(NOT_A_MACHINE)
    if not monitor or not re.match(r'^/[A-Za-z0-9._/+-]{1,200}$', monitor) or '/../' in monitor:
        raise ExtrasError(NOT_STOCK.replace("This card's", "This machine's"))
    names = [l[5:] for l in lines if l.startswith('file ')]
    subs = [l[4:] for l in lines if l.startswith('sub ')]
    if any(l.startswith('odd ') for l in lines) or any(not _SAFE.match(n) for n in subs) or any(
            not all(_SAFE.match(part) for part in n.split('/')) or n.count('/') > 1 for n in names):
        raise ExtrasError('The Bluetooth folder on the machine holds something this app does not know.')
    free = None
    words = next((l.split() for l in lines if l.startswith('free ')), [])
    # busybox df: Filesystem 1K-blocks Used Available Use% Mounted (a long device name wraps: count from the end)
    if len(words) >= 5 and words[-3].isdigit():
        free = int(words[-3]) * 1024
    kept = next((l.split()[1] for l in lines if l.startswith('keptdir ') and len(l.split()) == 2), None)
    rtl_dirs = {}
    for l in lines:
        w = l.split()
        if len(w) == 3 and w[0] == 'rtldir' and w[1] in RTL.OWN_DIRS and w[2].isdigit():
            rtl_dirs[w[1]] = int(w[2])
    return {'platform': platform, 'monitor': monitor, 'have': {l[5:] for l in lines if l.startswith('have ')},
            'rtl_dirs': rtl_dirs,
            'dir': 'dir' in lines, 'names': sorted(names), 'subs': sorted(subs), 'free': free,
            'keptdir': int(kept) if kept is not None and kept.isdigit() else None}


def _sha1s(machine, paths):
    """``{path: sha1}`` of the files at *paths* on the machine (one that is not there is left out)."""
    out = {}
    paths = list(paths)
    for k in range(0, len(paths), 20):
        text = _msh(machine, 'sha1sum %s 2>/dev/null; true' % ' '.join(_q(p) for p in paths[k:k + 20]), 180)[1]
        for line in text.splitlines():
            words = line.split(None, 1)
            if len(words) == 2 and re.match(r'^[0-9a-f]{40}$', words[0]):
                out[words[1].strip().lstrip('*')] = words[0]
    return out


def plan_machine(machine, on):
    """What :func:`to_machine` would do: ``dict(platform, tag, puts, removes, rmdir, script)``.  *puts* is
    ``{path: (bytes, mode)}`` for only the files that differ from the machine's, *script* the start-up script's
    ``(path, bytes)`` when it must change (None when it is right already).  ExtrasError when the machine cannot
    take it (a plugin that is not installed on this computer is said that way too)."""
    state = probe_machine(machine)
    platform = state['platform']
    s3 = platform == SPIKE3
    have = state['have']
    not_stock = NOT_STOCK.replace("This card's", "This machine's").replace('on it', 'on the machine')
    script = _mread(machine, state['monitor'])
    if not script:
        raise ExtrasError(not_stock)
    try:
        # parity: dispatch, each era has its own monitor script
        if s3:
            want_script = s3_monitor_text(script, on).encode('utf-8')
        else:
            buttons = B.SO in have and (B.has_block(script, B.BT_HOOK_LINES) or B.has_block(script, B.ALL_HOOK_LINES))
            want_script = B.monitor_text(script, buttons, mode=B.MODE_SO in have, menu=B.MENU_SO in have,
                                         bluetooth=on, rec=B.REC_SO in have).encode('utf-8')
    except ExtrasError:
        raise ExtrasError(not_stock) from None
    tag, want = '', {}
    if on:
        try:
            tag, members = card_plugins.files(PLUGIN, ARCHES[platform])
        except PluginError as e:
            raise ExtrasError(str(e)) from None
        want = {DIR + '/' + n: v for n, v in card_files(members, tag).items()}
        # parity: the wrapper and Realtek files only exist on Spike 2
        if not s3:
            want[WRAPPER] = (WRAPPER_TEXT.encode(), 0o755)
            want.update(realtek_files())                    # Realtek Wi-Fi + Bluetooth adapters (PAD-1685)
    there = [DIR + '/' + n for n in state['names']]
    # Spike 3's saved pairings (v0.4.4 on): the one line of S40bluetoothd, as a card build changes it
    back, rmdir_kept = None, False
    # parity: Spike 3 keeps saved pairings in its own S40 script
    if s3 and S40 in have:
        script40 = _mread(machine, S40)
        kept40 = _mread(machine, S40_KEPT) if S40_KEPT in have else None
        if on:
            name = DIR + '/' + KEEP_SCRIPT
            new = s3_keep_bonds_text(script40, keep_bonds_rule(want[name][0]) if name in want else None) \
                if script40 else None
            if new is not None:
                want[S40_KEPT] = (script40, 0o755)
                want[S40] = (new.encode('utf-8'), 0o755)
        else:
            text = s3_forget_bonds_text(script40, kept40) if script40 else None
            back = text.encode('utf-8') if text is not None else None
    got = _sha1s(machine, [p for p in want if p in there or p in have])
    puts = {p: v for p, v in want.items() if got.get(p) != hashlib.sha1(v[0]).hexdigest()}
    removes = [p for p in there if p not in want]            # off: all of it; on: a file of another release
    # a folder in the plugin's folder that no file wanted sits in (off: every one), after its files are gone
    keep_subs = _folders_of(p[len(DIR) + 1:] for p in want if p.startswith(DIR + '/'))
    rmdir_subs = [DIR + '/' + d for d in state.get('subs', []) if d not in keep_subs]
    if not on and WRAPPER in have:
        removes.append(WRAPPER)
    rmdir_rtl = []
    # parity: Realtek files only exist on Spike 2
    if not on or s3:
        gone = [p for p in sorted(RTL.FILES) if p in have]
        removes += gone
        for folder in RTL.OWN_DIRS:                         # its own folders, when only its files were in them
            n = state.get('rtl_dirs', {}).get(folder)
            if n is not None and n == sum(1 for p in gone if p.rsplit('/', 1)[0] == folder):
                rmdir_rtl.append(folder)
    # parity: Spike 3 keeps saved pairings in its own S40 script
    if not on and s3:
        if back is not None:
            puts[S40] = (back, 0o755)
        if S40_KEPT in have:
            removes.append(S40_KEPT)
        # the folder goes when the copy kept was all it held (or it holds nothing)
        rmdir_kept = state['keptdir'] is not None and state['keptdir'] == (1 if S40_KEPT in have else 0)
    if on and puts and state['free'] is not None:
        need = sum(len(d) + 4096 for d, _m in puts.values()) + MARGIN
        if state['free'] < need:
            raise ExtrasError("The machine's system partition has %.1f MB free and Bluetooth headphones needs "
                              '%.1f MB.' % (state['free'] / 1e6, need / 1e6))
    return {'platform': platform, 'tag': tag, 'puts': puts, 'removes': removes,
            'rmdir': bool(not on and state['dir']), 'rmdir_kept': rmdir_kept, 'rmdir_rtl': rmdir_rtl,
            'rmdir_subs': rmdir_subs,
            'script': None if want_script == script else (state['monitor'], want_script)}


def _changes(plan):
    return bool(plan['puts'] or plan['removes'] or plan['rmdir'] or plan['script'] or plan.get('rmdir_kept')
                or plan.get('rmdir_rtl') or plan.get('rmdir_subs'))


def machine_game_check(machine, platform, say=None):
    """Whether the installed release's menu knows the game program the machine runs, as :func:`game_check` says
    it of a card: ``dict(known, text)``, *known* None when it cannot be told.  A Spike 2 machine has no sha256
    tool, so its game program is read over the connection (tens of MB).  Never raises."""
    nothing = {'known': None, 'text': ''}
    rec = card_plugins.installed(PLUGIN)
    games = known_games(platform) if rec else None
    if games is None or platform != SPIKE2:
        return nothing
    try:
        if say:
            say("Reading the machine's game program, to see whether this release knows it")
        digest, size = hashlib.sha256(), 0
        with machine.sftp.open('/games/game', 'rb') as f:
            if hasattr(f, 'prefetch'):
                f.prefetch()
            while True:
                chunk = f.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > (512 << 20):
                    return nothing
                digest.update(chunk)
    except Exception:                                       # noqa: BLE001 - a note only; the install is done
        return nothing
    if not size:
        return nothing
    if digest.hexdigest() in games:
        return {'known': True, 'text': "This machine's game is one spike-pinball-bluetooth %s knows: %s."
                % (rec['tag'], games[digest.hexdigest()])}
    return _not_listed("This machine's", rec['tag'], len(games))


def to_machine(machine, on, log=None, restart=True):
    """Put the installed release on *machine* (a connected ``remote_send`` machine), or take the plugin off it,
    and restart it.  ``dict(result, platform, tag, game)``: *result* ``'done'``, or ``'already'`` when the
    machine was that way (then nothing on its card is written and it is not restarted)."""
    say = log or (lambda *_a: None)
    on = bool(on)
    plan = plan_machine(machine, on)
    platform, tag = plan['platform'], plan['tag']
    out = {'result': 'already', 'platform': platform, 'tag': tag, 'game': {'known': None, 'text': ''}}
    doing = ('Putting spike-pinball-bluetooth %s on the machine' % tag if on
             else 'Taking Bluetooth headphones off the machine')
    if _changes(plan):
        say(doing)
        _rc, text = _msh(machine, 'mount -o remount,rw / 2>&1 && echo PAD_RW', 60)
        if 'PAD_RW' not in text:
            raise ExtrasError("The machine's system partition could not be opened for writing: %s"
                              % text.strip()[-160:])
        try:
            puts = dict(plan['puts'])
            if plan['script']:
                puts[plan['script'][0]] = (plan['script'][1], 0o755)
            staged = []
            try:
                if on:
                    folders = [DIR, WRAPPER.rsplit('/', 1)[0]]
                    folders += sorted({p.rsplit('/', 1)[0] for p in puts if p in RTL.FILES})
                    folders += sorted({p.rsplit('/', 1)[0] for p in puts      # a release's own folder in it
                                       if p.startswith(DIR + '/') and p.count('/') > DIR.count('/') + 1})
                    _msh(machine, 'mkdir -p %s' % ' '.join(_q(f) for f in folders), 30)
                    if S40_KEPT in puts:
                        _msh(machine, 'mkdir -p %s && chmod 700 %s' % (_q(S40_KEPT_DIR), _q(S40_KEPT_DIR)), 30)
                for n, (path, (data, mode)) in enumerate(sorted(puts.items())):
                    tmp = path + NEW
                    with machine.sftp.open(tmp, 'wb') as f:
                        f.write(data)
                    staged.append((tmp, path, mode, hashlib.sha1(data).hexdigest()))
                    say('%s: file %d of %d' % (doing, n + 1, len(puts)))
                # every file checked where it was written, before any is moved into place
                got = _sha1s(machine, [t for t, _p, _m, _s in staged])
                bad = [p for t, p, _m, s in staged if got.get(t) != s]
                if bad:
                    raise ExtrasError('%s did not arrive on the machine as sent; nothing was changed.' % bad[0])
            except BaseException:
                if staged:
                    _msh(machine, 'rm -f %s' % ' '.join(_q(t) for t, _p, _m, _s in staged), 30)
                raise
            script_path = plan['script'][0] if plan['script'] else None
            move = [('chmod %o %s && chown 0:0 %s && mv -f %s %s' % (m, _q(t), _q(t), _q(t), _q(p)), p == script_path)
                    for t, p, m, _s in staged]
            # on: the files, then the script that starts them.  Off: the script first, then the files it named.
            steps = [s for s, is_script in move if is_script != on]
            steps += ['rm -f %s' % _q(p) for p in plan['removes']]
            steps += [s for s, is_script in move if is_script == on]
            steps += ['rmdir %s' % _q(d) for d in plan.get('rmdir_subs', [])]
            if plan['rmdir']:
                steps.append('rmdir %s' % _q(DIR))
            if plan.get('rmdir_kept'):
                steps.append('rmdir %s' % _q(S40_KEPT_DIR))
            steps += ['rmdir %s' % _q(f) for f in plan.get('rmdir_rtl', [])]
            _rc, text = _msh(machine, ' && '.join(steps + ['sync', 'echo PAD_PUT']), 180)
            if 'PAD_PUT' not in text:
                raise ExtrasError('The machine did not take the change: %s' % text.strip()[-200:])
        finally:
            _msh(machine, 'sync; mount -o remount,ro / 2>/dev/null; true', 60)
        if _changes(plan_machine(machine, on)):
            raise ExtrasError('The Bluetooth headphones files did not read back from the machine as written.')
        out['result'] = 'done'
    if on:
        # his launcher's switched-off mark (after a game that ended badly) would keep a fresh install off
        _msh(machine, 'rm -f ' + DISABLED, 30)
        out['game'] = machine_game_check(machine, platform, say)
    if out['result'] == 'done' and restart:
        say('Restarting the machine')
        machine.reboot()
    return out


def machine_said(res, on):
    """The sentence the Plugins tab shows for :func:`to_machine`'s answer."""
    if on:
        what = 'spike-pinball-bluetooth %s' % res['tag']
        text = ('The machine already has %s; nothing was changed.' % what if res['result'] == 'already' else
                'The machine has %s now and is restarting; it is back in about a minute.' % what)
        text += (" It uses the machine's own Bluetooth radio." if res['platform'] == SPIKE3
                 else ' A Spike 2 machine needs a USB Bluetooth adapter plugged in.')
        if res['game'].get('text'):
            text += ' ' + res['game']['text']
        return text
    if res['result'] == 'already':
        return 'The machine has no Bluetooth headphones on it; nothing was changed.'
    return ('Bluetooth headphones are off the machine and it is restarting; it is back in about a minute. '
            "Paired headphones and settings stay in the machine's own data.")
