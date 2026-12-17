"""Remote access on a Pinball Brothers machine (Alien, Queen, ABBA), carried by the game's own update (PAD-2157).

A Pinball Brothers machine of these titles is an x86-64 PC running Buildroot (busybox init).  Its game update, a
``pb*.upd`` on a USB stick, is a gzip tar that the machine's ``/etc/init.d/S12zupdate.sh`` unpacks over ``/`` as
root at start-up, and then runs ``/tmp/<the stick's path>.install.sh`` if the update brought one.  Pinball
Brothers' own updates put system files the same way (Alien's pbap412.upd replaces /etc/init.d/S99finish), so the
update is how remote access gets on, with no reinstall and nothing of the machine's settings or scores touched.

The update PAD builds carries, with remote access on:

- PAD's own static, key-only Dropbear and SFTP server (the x86-64 build JJP uses; no password logins are
  compiled in), its start script ``/usr/local/sbin/pad-sshd`` and the trusted keys ``/root/.ssh/authorized_keys``;
- ``/etc/init.d/S49padsshd``, which the machine's start-up runs (busybox rcS runs every ``S??*`` in order);
- ``/tmp/mnt/usb/<update name>.install.sh``, so the server starts in the very start-up that installs it (rcS
  listed the scripts before the update unpacked, so S49padsshd only runs from the next one on).

The machine ships its own OpenSSH server (``S50sshd``), open to root with a password (``PermitRootLogin yes``) and
with host keys baked into the factory image, so every machine answers with the same identity.  While remote
access is on, S49padsshd sets it aside (``/var/lib/pad/stock/S50sshd``; rcS skips a script that is no longer
there) and stops it, so only PAD's key-only server answers on port 22.  PAD's server makes its host keys on the
machine, in ``/var/lib/pad/dropbear``.

With remote access off, the update carries S49padsshd's "off" form instead: it puts the stock server back and
starts it, takes PAD's files away and removes itself (an update can only add files, so the machine takes them
away itself).  A project that never set remote access builds an update with none of this in it.

Predator cannot take it: core/maker_machines.py CANNOT says why.
"""
import hashlib
import io
import os
import tarfile

from .card_extras import ExtrasError
from .ssh_card import RESOURCES
from . import ssh_jjp

PLATFORM = 'pb'
ARCH = 'x86_64'
HASHES = ssh_jjp.X86_64_HASHES
KEYDIR = '/var/lib/pad/dropbear'
HOOK = '/etc/init.d/S49padsshd'
STOCK = '/etc/init.d/S50sshd'
KEPT = '/var/lib/pad/stock/S50sshd'
SSH_DIR = '/root/.ssh'
FILES = {'dropbear': '/usr/local/bin/dropbear', 'dropbearkey': '/usr/local/bin/dropbearkey',
         'sftp-server': '/usr/local/libexec/pad-sftp-server', 'sshd': '/usr/local/sbin/pad-sshd',
         'hook': HOOK, 'authorized_keys': '/root/.ssh/authorized_keys'}
#: what the machine's update script runs after unpacking ``/mnt/usb/<name>`` (S12zupdate.sh: /tmp/${f}.install.sh)
USB_DIR = '/mnt/usb'

#: the game's name for the announce: the folder S02pinprog runs it from (``/game/alien`` -> ``alien``)
_GAME_LINE = (b'  game=$(readlink /games/game 2>/dev/null || { [ -f /jjpe/gen1/setenv.sh ] && . /jjpe/gen1/setenv.sh '
              b'>/dev/null 2>&1 && echo "/jjpe/$GAMENAME/game"; })')
_PB_GAME_LINE = (b'  game=$(sed -n "s/^gamedir=//p" /etc/init.d/S02pinprog /etc/pinball.conf 2>/dev/null | tail -n 1 '
                 b'| tr -d "\\"\'")/game')

#: how the machine's /root was before the hook took group and other write off it (put back with remote access off)
ROOT_MODE = KEPT.rsplit('/', 1)[0] + '/root-mode'

HOOK_ON = """#!/bin/sh
# PAD remote access (key-only SSH, port 22), put on by a game update built with Pinball Asset Decryptor.
# The machine's own SSH server (S50sshd: root logins with a password) is set aside while this is on, so only
# PAD's key-only server answers; a PAD build with remote access off puts it back.
case "$1" in
  stop) /usr/local/sbin/pad-sshd stop; exit 0 ;;
esac
mkdir -p %(kept_dir)s
if [ -f %(stock)s ]; then
  mv -f %(stock)s %(kept)s
fi
# The machine's /root is group-writable (Alien: 0775), and the SSH server refuses keys kept under such a folder.
m=$(ls -ld /root | cut -c1-10)
case "$m" in
  ?????w????|????????w?) [ -f %(root_mode)s ] || echo "$m" > %(root_mode)s; chmod go-w /root ;;
esac
p=$(cat /var/run/sshd.pid 2>/dev/null)
if [ -n "$p" ] && kill "$p" 2>/dev/null; then
  i=0
  while [ $i -lt 25 ] && kill -0 "$p" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
fi
/usr/local/sbin/pad-sshd start
""" % dict(stock=STOCK, kept=KEPT, kept_dir=KEPT.rsplit('/', 1)[0], root_mode=ROOT_MODE)

HOOK_OFF = """#!/bin/sh
# PAD remote access was turned off by a game update built with Pinball Asset Decryptor: the machine's own SSH
# server comes back, PAD's goes, and so does this script.
[ -x /usr/local/sbin/pad-sshd ] && /usr/local/sbin/pad-sshd stop
if [ -f %(kept)s ] && [ ! -f %(stock)s ]; then mv -f %(kept)s %(stock)s; fi
if [ -f %(root_mode)s ]; then
  m=$(cat %(root_mode)s)
  case "$m" in ?????w????) chmod g+w /root ;; esac
  case "$m" in ????????w?) chmod o+w /root ;; esac
  rm -f %(root_mode)s
fi
rm -f %(files)s
rm -f "$0" %(hook)s
case "$1" in
  stop) ;;
  *) [ -x %(stock)s ] && %(stock)s start ;;
esac
exit 0
""" % dict(stock=STOCK, kept=KEPT, hook=HOOK, root_mode=ROOT_MODE,
           files=' '.join(v for k, v in sorted(FILES.items()) if k != 'hook'))


def start_script():
    """resources/ssh/sshd (the start script every remote access machine runs), the host keys kept on the root and
    the game named from S02pinprog's folder."""
    text = ssh_jjp.start_script()
    if _GAME_LINE not in text:
        raise ExtrasError('The bundled remote access start script is not the one PAD expects.')
    return (text.replace(_GAME_LINE, _PB_GAME_LINE)
                .replace(b'# PAD key-only SSH (JJP)', b'# PAD key-only SSH (Pinball Brothers)'))


def install_hook_path(update_name):
    """Where the update's post-install script goes, for an update called *update_name* on the stick."""
    return '/tmp%s/%s.install.sh' % (USB_DIR, update_name)


def payload(name, config):
    """``(bytes, mode)`` of one file the update carries with remote access on."""
    if name == 'authorized_keys':
        return config['public_keys'].replace('\r\n', '\n').encode('utf-8'), 0o600
    if name == 'sshd':
        return start_script(), 0o755
    if name == 'hook':
        return HOOK_ON.encode('ascii'), 0o755
    data = (RESOURCES / ARCH / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != HASHES[name]:
        raise ExtrasError('The bundled remote access payload is missing or has an unexpected hash.')
    return data, 0o755


def members(config, update_name):
    """What the update carries for the project's remote access *config*: ``[(path, bytes or None, mode)]``,
    None for a folder.  Empty when the project never set remote access."""
    if config is None:
        return []
    if config.get('enabled'):
        out = [(SSH_DIR, None, 0o700)]
        for name in ('dropbear', 'dropbearkey', 'sftp-server', 'sshd', 'authorized_keys', 'hook'):
            data, mode = payload(name, config)
            out.append((FILES[name], data, mode))
        start = '#!/bin/sh\n# PAD remote access: started in the same start-up that installs it\nsh %s start\n' % HOOK
    else:
        out = [(HOOK, HOOK_OFF.encode('ascii'), 0o755)]
        start = '#!/bin/sh\n# PAD remote access off: the machine\'s own SSH server back now\nsh %s start\n' % HOOK
    out.append((install_hook_path(update_name), start.encode('ascii'), 0o755))
    return out


def add_to_tar(tar, config, update_name, mtime=None, prefix='./'):
    """Append :func:`members` to the open (writing) *tar*, owned by root, as the machine's update script unpacks
    it (GNU tar as root keeps the owner and mode; it makes a missing parent folder itself, 0755)."""
    import time
    mtime = int(time.time()) if mtime is None else mtime
    entries = members(config, update_name)
    for path, data, mode in entries:
        if data is None:
            m = tarfile.TarInfo(prefix + path.strip('/') + '/')
            m.type, m.mode, m.mtime = tarfile.DIRTYPE, mode, mtime
            tar.addfile(m)
            continue
        m = tarfile.TarInfo(prefix + path.strip('/'))
        m.size, m.mode, m.mtime = len(data), mode, mtime
        tar.addfile(m, io.BytesIO(data))
    return entries


def read_update(path):
    """What remote access the update at *path* carries: ``dict(enabled, public_keys, managed)``.  Reads the tar
    as far as it must (PAD puts its members last; a factory update carries none)."""
    info = dict(platform=PLATFORM, supported=True, reason='', enabled=False, public_keys='', managed=False)
    from . import remote_send_jjp
    try:
        rec = remote_send_jjp.read_set(path, check_files=False)
    except remote_send_jjp.SendError:
        rec = None
    if rec:
        remote = rec.get('remote') or {}
        info.update(enabled=bool(remote.get('enabled')), public_keys=remote.get('public_keys', ''),
                    managed=bool(remote))
    return info


def is_update(path):
    """True for a Pinball Brothers game update (``pb*.upd``)."""
    import os
    name = os.path.basename(str(path)).lower()
    return name.startswith('pb') and name.endswith('.upd')


def inspect_source(path, project=''):
    """PAD-2157: whether the Pinball Brothers game the project is of can take remote access, for the Network tab
    (``supported``, ``reason``).  The choice itself is the project's: it goes in each update built from it."""
    from . import maker_machines
    from ..plugins.pb.formats import detect_assets_game, detect_iso_game
    from ..plugins.pb.games import GAME_DB
    key = detect_assets_game(project) if project else None
    name = os.path.basename(path or '').lower()
    if key is None and name.endswith('.iso'):
        key = detect_iso_game(path)
    if key is None:
        key = next((k for k, i in GAME_DB.items() if name.endswith('.upd') and
                    any(name.startswith(p) for p in i.get('filename_prefixes', ()))), None)
    base = dict(platform=PLATFORM, enabled=False, public_keys='')
    if key == 'predator':
        return dict(base, supported=False, reason=maker_machines.CANNOT['pb-predator'])
    if key is None:
        return dict(base, supported=False, reason='Select a Pinball Brothers game update (.upd) or restore image '
                                                   '(.iso) first, on the Select card tab.')
    return dict(base, supported=True, reason='')
