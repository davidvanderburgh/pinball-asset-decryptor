"""Remote access on a Barrels of Fun machine (Labyrinth, Dune), carried by the game's own update (PAD-2157).

A Barrels of Fun machine is an x86-64 PC running Arch Linux (systemd).  The tty1 console logs in as ``pinball`` by
itself, and that login's ``~/.bash_profile`` is the game's loop: it runs ``./startgame`` and, when the game ends,
starts it again (Dune) or shows the error screen and reboots (Labyrinth).  The game's update, a ``.fun`` on a USB
stick, is unpacked into ``/home/pinball/extracted/decrypt`` and brings a new profile with it, which the machine
installs: Labyrinth's ``updatecode.sh`` runs the update's ``update/update.sh`` (it copies ``update/.bash_profile``
over ``~/.bash_profile``); on Dune the game copies ``updated_bash_profile`` over it when the date on its line 2
is newer than the running one's (the Write tab moves that date on).  ``pinball`` may run anything with
``sudo`` and no password (the profiles do it throughout).

So the update PAD builds carries, with remote access on:

- a ``padssh/`` folder beside the game program: PAD's own static, key-only Dropbear and SFTP server (the x86-64
  build JJP uses; no password logins are compiled in), its start script, the trusted keys, and ``pad-boot``;
- the profile, changed in two places: at the top it runs ``pad-boot`` as root, and ``./startgame`` becomes
  ``pad_startgame``, which is ``./startgame`` except that while ``/run/pad-hold`` is there it waits instead.  A
  Send from PAD makes that file and ends the game, so the profile waits rather than showing the error screen,
  and the game starts again when the Send takes the file away.

``pad-boot`` runs at every start-up.  The machine's system disk is mounted read-only (the game makes it writable
only to save settings), so pad-boot makes it writable, puts the server's files in place (``/usr/local``,
``/root/.ssh``), sets any SSH server of the machine's own aside for this start-up only (``systemctl mask
--runtime``), starts PAD's, and makes the disk read-only again.  PAD's server makes its host keys on the machine, in
``/var/lib/pad/dropbear``.

With remote access off, ``pad-boot`` is its "off" form: it stops PAD's server, takes its files away, gives the
machine's own SSH server back (if it has one) and removes itself.  A project that never set remote access builds an
update with none of this in it, and its profile untouched.

Winchester and Bon Jovi cannot take it: core/maker_machines.py CANNOT says why.
"""
import hashlib
import re

from .card_extras import ExtrasError
from .ssh_card import RESOURCES
from . import ssh_jjp, ssh_pb

PLATFORM = 'bof'
ARCH = 'x86_64'
HASHES = ssh_jjp.X86_64_HASHES
HOME = '/home/pinball'
#: where the machine's updater unpacks the update, and so where the update's ``padssh/`` folder lands
DECRYPT = HOME + '/extracted/decrypt'
FOLDER = 'padssh'
SRC = DECRYPT + '/' + FOLDER
BOOT = SRC + '/pad-boot'
#: while this is there, the profile holds the game (a Send makes it; /run is cleared at every start-up)
HOLD = '/run/pad-hold'
KEYDIR = '/var/lib/pad/dropbear'
SSH_DIR = '/root/.ssh'
FILES = {'dropbear': '/usr/local/bin/dropbear', 'dropbearkey': '/usr/local/bin/dropbearkey',
         'sftp-server': '/usr/local/libexec/pad-sftp-server', 'sshd': '/usr/local/sbin/pad-sshd',
         'authorized_keys': '/root/.ssh/authorized_keys'}
MODES = {'authorized_keys': 0o600}
#: the profile the update carries: Labyrinth's (installed by update/update.sh), Dune's and Winchester's
PROFILES = ('update/.bash_profile', 'updated_bash_profile')
#: how the root folder was before pad-boot took group and other write off it (put back with remote access off)
ROOT_MODE = '/var/lib/pad/stock/root-mode'

#: the game's name for the announce: the update file the machine's updater looks for (``lab.fun`` -> ``lab``)
GAME_SH = ("sed -n 's#.*/\\([A-Za-z0-9_-]*\\)\\.fun.*#\\1#p' %s/updatecode.sh %s/updatecode.py 2>/dev/null | head -n 1"
           % (HOME, HOME))
_BOF_GAME_LINE = ('  game=$(%s)' % GAME_SH).encode('ascii')

MARK = '# PAD remote access (PAD-2157)'
PROFILE_BLOCK = """%(mark)s, added by Pinball Asset Decryptor: the remote access server is started
# (as root) at each start-up, and while a Send from PAD changes the game, the game waits here.
[ -f %(boot)s ] && sudo -n /bin/sh %(boot)s >/dev/null 2>&1
pad_startgame() {
  while :; do
    if [ -e %(hold)s ]; then
      while [ -e %(hold)s ]; do sleep 1; done
      [ -f %(boot)s ] && sudo -n /bin/sh %(boot)s >/dev/null 2>&1    # what the Send changed there
    fi
    ./startgame
    pad_r=$?
    [ -e %(hold)s ] || return $pad_r
  done
}
""" % dict(mark=MARK, boot=BOOT, hold=HOLD)

_STARTGAME = re.compile(r'(?<![\w./-])\./startgame(?![\w./-])')

_COMMON = r"""#!/bin/sh
# %(what)s
[ "$(id -u)" = 0 ] || exit 0
S=$(cd "$(dirname "$0")" && pwd)
ro=
case ",$(awk '$2 == "/" { o = $4 } END { print o }' /proc/mounts)," in
  *,ro,*) ro=1; mount -o remount,rw / || exit 0 ;;
esac
pad_ro() { sync; [ -n "$ro" ] && mount -o remount,ro / 2>/dev/null; return 0; }
"""

#: PAD-2373: Labyrinth's remote buttons (core/title_buttons.py puts ``padssh/pad`` in the update).  Godot reads
#: override.cfg beside the program and loads one more script from it; a file somebody else made is left alone.
OVERRIDE = '/home/pinball/craze/override.cfg'
_OVERRIDE_MARK = 'PAD remote buttons (PAD-2373)'
_BUTTONS_OFF = "grep -qs '%s' %s && rm -f %s" % (_OVERRIDE_MARK, OVERRIDE, OVERRIDE)
BUTTONS = r"""# remote buttons, when the update carries them switched on
if grep -qs '^remote_buttons = on' "$S/pad/modes/buttons.cfg" && [ -f "$S/pad/pad_modes.gd" ]; then
  if [ ! -e %(file)s ] || grep -qs '%(mark)s' %(file)s; then
    printf '; %(mark)s\n[autoload]\n\nPadModes="*%%s/pad/pad_modes.gd"\n' "$S" > %(file)s && chmod 644 %(file)s
    chmod 777 "$S/pad" "$S/pad/modes"
  fi
else
  %(off)s
fi""" % dict(file=OVERRIDE, mark=_OVERRIDE_MARK, off=_BUTTONS_OFF)

BOOT_ON = _COMMON % dict(what="PAD remote access (key-only SSH, port 22), put on by a game update built with Pinball "
                               "Asset Decryptor.\n# Run as root by the game's login profile at each start-up.") + r"""
%(buttons)s
p=$(cat /var/run/pad-sshd.pid 2>/dev/null)
if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then pad_ro; exit 0; fi
pad_put() {
  cmp -s "$S/$1" "$2" 2>/dev/null && return 0
  mkdir -p "$(dirname "$2")" && cp -f "$S/$1" "$2.pad" && chmod "$3" "$2.pad" && mv -f "$2.pad" "$2"
}
mkdir -p %(ssh_dir)s %(stock)s && chmod 700 %(ssh_dir)s
pad_put dropbear %(dropbear)s 755
pad_put dropbearkey %(dropbearkey)s 755
pad_put sftp-server %(sftp)s 755
pad_put sshd %(sshd)s 755
pad_put authorized_keys %(keys)s 600
# the SSH server refuses keys kept under a folder others may write to
m=$(ls -ld /root | cut -c1-10)
case "$m" in
  ?????w????|????????w?) [ -f %(root_mode)s ] || echo "$m" > %(root_mode)s; chmod go-w /root ;;
esac
# the machine's own SSH server, if it has one, set aside for this start-up only (nothing on the disk changes)
if command -v systemctl >/dev/null 2>&1; then
  systemctl mask --runtime sshd.service sshd.socket >/dev/null 2>&1
  systemctl stop sshd.socket sshd.service >/dev/null 2>&1
fi
%(sshd)s start
pad_ro
exit 0
""" % dict(buttons=BUTTONS, ssh_dir=SSH_DIR, stock=ROOT_MODE.rsplit('/', 1)[0], dropbear=FILES['dropbear'],
           dropbearkey=FILES['dropbearkey'], sftp=FILES['sftp-server'], sshd=FILES['sshd'],
           keys=FILES['authorized_keys'], root_mode=ROOT_MODE)

BOOT_OFF = _COMMON % dict(what="PAD remote access was turned off by a game update built with Pinball Asset "
                                "Decryptor:\n# the machine's own SSH server comes back, PAD's goes, and so does "
                                "this script.") + r"""
%(buttons)s
[ -x %(sshd)s ] && %(sshd)s stop
if [ -f %(root_mode)s ]; then
  m=$(cat %(root_mode)s)
  case "$m" in ?????w????) chmod g+w /root ;; esac
  case "$m" in ????????w?) chmod o+w /root ;; esac
  rm -f %(root_mode)s
fi
rm -f %(files)s
if command -v systemctl >/dev/null 2>&1; then
  systemctl unmask --runtime sshd.service sshd.socket >/dev/null 2>&1
  systemctl is-enabled --quiet sshd.service 2>/dev/null && systemctl start sshd.service >/dev/null 2>&1
  systemctl is-enabled --quiet sshd.socket 2>/dev/null && systemctl start sshd.socket >/dev/null 2>&1
fi
rm -rf "$S"
pad_ro
exit 0
""" % dict(buttons=_BUTTONS_OFF, sshd=FILES['sshd'], root_mode=ROOT_MODE, files=' '.join(v for _k, v in sorted(FILES.items())))


def start_script():
    """resources/ssh/sshd (the start script every remote access machine runs), the host keys kept on the root and
    the game named from the machine's updater."""
    text = ssh_jjp.start_script()
    if ssh_pb._GAME_LINE not in text:
        raise ExtrasError('The bundled remote access start script is not the one PAD expects.')
    return (text.replace(ssh_pb._GAME_LINE, _BOF_GAME_LINE)
                .replace(b'# PAD key-only SSH (JJP)', b'# PAD key-only SSH (Barrels of Fun)'))


def payload(name, config):
    """``(bytes, mode)`` of one file of the update's ``padssh/`` folder with remote access on."""
    if name == 'authorized_keys':
        return config['public_keys'].replace('\r\n', '\n').encode('utf-8'), 0o600
    if name == 'sshd':
        return start_script(), 0o755
    if name == 'pad-boot':
        return BOOT_ON.encode('ascii'), 0o755
    data = (RESOURCES / ARCH / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != HASHES[name]:
        raise ExtrasError('The bundled remote access payload is missing or has an unexpected hash.')
    return data, 0o755


def members(config):
    """The ``padssh/`` folder the update carries for the project's remote access *config*: ``[(name, bytes,
    mode)]``.  Empty when the project never set remote access."""
    if config is None:
        return []
    if not config.get('enabled'):
        return [('pad-boot', BOOT_OFF.encode('ascii'), 0o755)]
    return [(name,) + payload(name, config)
            for name in ('dropbear', 'dropbearkey', 'sftp-server', 'sshd', 'authorized_keys', 'pad-boot')
            ] + list(config.get('files') or ())                                     # PAD-2373: core/title_buttons.py


def installed(config):
    """What a machine has once the update's pad-boot ran, for the Send record: ``[(path, bytes, mode)]`` (the
    server's files where pad-boot puts them, and the ``padssh/`` folder itself, which pad-boot reads at each
    start-up)."""
    out = []
    for name, data, mode in members(config):
        out.append((SRC + '/' + name, data, mode))
        if name in FILES:
            out.append((FILES[name], data, mode))
    return out


def patch_profile(text):
    """The game's login profile *text* with PAD's lines in: the block after the leading comments (Dune's and
    Winchester's line 2 is the date the game compares), and its one ``./startgame`` run through ``pad_startgame``.
    Already PAD's: unchanged.  Raises ExtrasError for a profile PAD doesn't know."""
    if MARK in text:
        return text
    found = _STARTGAME.findall(text)
    if len(found) != 1:
        raise ExtrasError("The game's start-up profile in this update isn't one PAD knows (it starts the game %s), "
                          "so remote access can't be added to it." % ('nowhere' if not found else 'in %d places'
                                                                      % len(found)))
    nl = '\r\n' if '\r\n' in text else '\n'
    lines = _STARTGAME.sub('pad_startgame', text).split(nl)
    i = 0
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith('#')):
        i += 1
    block = PROFILE_BLOCK.replace('\n', nl)
    return nl.join(lines[:i]) + (nl if i else '') + block + nl.join(lines[i:])


def is_patched(text):
    return MARK in text


def is_update(path):
    """True for a Barrels of Fun game update (``.fun``)."""
    import os
    return os.path.basename(str(path)).lower().endswith('.fun')


def read_update(path):
    """What remote access the update at *path* carries: ``dict(enabled, public_keys, managed)``, from the Send
    record beside it (a factory update has none; a PAD build with remote access off has none either)."""
    from . import ssh_pb
    return dict(ssh_pb.read_update(path), platform=PLATFORM)


def game_of(path):
    """The game key of the Barrels of Fun update at *path* (``labyrinth``), or None."""
    import os
    from ..plugins.bof.games import FUN_FILE_TO_GAME
    name = os.path.basename(str(path or '')).lower()
    if name.startswith('bon-jovi') and name.endswith('.fun'):
        return 'bonjovi'
    return FUN_FILE_TO_GAME.get(name)


def inspect_source(path, project=''):
    """PAD-2157: whether the Barrels of Fun game the picked update is of can take remote access, for the Network
    tab (``supported``, ``reason``).  The choice itself is the project's: it goes in each update built from it."""
    from . import maker_machines
    key = game_of(path)
    base = dict(platform=PLATFORM, enabled=False, public_keys='')
    if key in ('bonjovi', 'winchester'):
        return dict(base, supported=False, reason=maker_machines.CANNOT['bof-' + key])
    if key is None:
        return dict(base, supported=False, reason='Select a Barrels of Fun game update (.fun) first, on the '
                                                   'Select card tab.')
    return dict(base, supported=True, reason='')
