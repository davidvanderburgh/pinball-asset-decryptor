"""Remote access on a Spooky Pinball machine, carried by the game's own update (PAD-2157).

A Spooky machine of the Unity and Godot games (Beetlejuice, Scooby-Doo, Evil Dead, Texas Chainsaw Massacre, Looney
Tunes, Halloween, Ultraman) is an x86-64 PC running Linux.  At power-up the console logs in by itself and its
profile starts the game: ``/game/code/uptest/main.x86_64``, under sway, i3 or X (tools/spooky_emu/MULTIBOOT.md has
the table per title).  The game's update, on a USB stick, is copied into ``/game/code/uptest`` (and, for the titles
whose update holds them, ``/game/code/assets`` and ``/game/code/config``) whole: the login profile does it at the
next start-up (Beetlejuice, Scooby-Doo, Evil Dead, Texas Chainsaw, Looney Tunes) or the update's own helper does it
at once (Halloween, Ultraman).  The system disk is read-only (the profile's ``unlock-root`` / ``lock-root`` make it
writable around its own changes); ``/game`` is a disk of its own, writable.

So the update PAD builds carries, with remote access on, in the folder that becomes ``/game/code/uptest``:

- ``main.x86_64``: PAD's launcher, a short script in the game program's place, which the machine starts as it always
  starts the game.  It hands over at once to ``pad-run`` beside it (so the running loop is named ``sh``, never the
  game's name, which Send and Machine care stop the game by).
- ``pad-game.x86_64``: the game's own program, unchanged.  pad-run starts it as ``/game/pad/ra/main.x86_64`` (a
  link to it, beside links to everything else in the game folder), so the game finds its data, its libraries and
  its own name exactly as before, and runs in ``/game/code/uptest`` as before.
- ``padssh/``: PAD's own static, key-only Dropbear and SFTP server (the x86-64 build JJP uses; no password logins
  are compiled in), its start script, the trusted keys, the game's name for the network scan, and ``pad-boot``
  (core/ssh_bof.py's, which works from any folder).

At each start, pad-run runs ``pad-boot`` as root (``sudo`` on the titles that log in as ``norville``, which may run
anything with sudo, as their profile does throughout; directly on those that log in as root).  pad-boot makes the
system disk writable, puts the server's files in place (``/usr/local``, ``/root/.ssh``), sets any SSH server of the
machine's own aside for this start-up only (``systemctl mask --runtime``), starts PAD's and makes the disk
read-only again.  Then pad-run starts the game, and when the game ends it ends too, as the game would have, unless
``/run/pad-hold`` is there: a Send from PAD makes that file and ends the game, so pad-run waits, and starts the game
again when the Send takes the file away.

With remote access off, ``padssh/`` holds only ``pad-boot``'s "off" form, which pad-run runs at the next start: it
stops PAD's server, takes its files and the trusted keys away, gives the machine's own SSH server back and removes
the ``padssh/`` folder.  The launcher stays (the game keeps its own name through it) until a stock update.  A project that never set remote access builds an
update with none of this in it.

A stock update installed later wipes ``/game/code/uptest`` (the profile's ``rm -rf /game/code/uptest/*``) and so
PAD's launcher with it: the machine starts its own game again, and PAD's server is not started any more.

Spooky's two P-ROC titles, Alice Cooper's Nightmare Castle and Rick and Morty, are Python games on the same kind of
PC, updated by the machine's own ``codeupdate`` from a ``.pkg`` it decrypts and unpacks over the game folder
(``/game/code`` and ``/game/RickAndMorty``; Rick and Morty's ``/game`` is a link onto its ``/home`` disk).  Their
update carries ``padssh/`` too, and ``pad-install``, run as root as the update goes on (Rick and Morty's own
``run-on-update.sh`` runs it, :data:`RM_HOOK`; on Alice Cooper PAD's launcher in ``uptest/main.x86_64``, which
the console login starts as root), copies it to ``/usr/local/lib/pad`` and installs a start-up service,
``pad-remote.service``.  At each start-up that service's ``pad-watch`` waits out an update in progress, turns
itself off when the game folder no longer holds ``pad-install`` (a stock update), brings up the network if the
machine has none, runs ``pad-boot``, and then stops the console login (and so the game) while ``/run/pad-hold``
is there.  Validation: docs/validation/2026-12-16-pad-2157-spooky-proc-remote-access.md.

The titles that cannot take it (the pinHeck games, Total Nuclear Annihilation) are in
core/maker_machines.py CANNOT, with why.
"""
import hashlib
import os

from .card_extras import ExtrasError
from . import ssh_bof, ssh_jjp, ssh_pb

PLATFORM = 'spooky'
ARCH = 'x86_64'
HASHES = ssh_jjp.X86_64_HASHES
UPTEST = '/game/code/uptest'
FOLDER = 'padssh'
SRC = UPTEST + '/' + FOLDER
BOOT = SRC + '/pad-boot'
PROGRAM = 'main.x86_64'
#: the game's own program, kept beside PAD's launcher under this name
REAL = 'pad-game.x86_64'
#: where pad-run lays out the folder the game is started from (links into /game/code/uptest)
RUN = '/game/pad/ra'
HOLD = ssh_bof.HOLD
KEYDIR = ssh_bof.KEYDIR
SSH_DIR = ssh_bof.SSH_DIR
FILES = dict(ssh_bof.FILES)
#: the game's key (plugins/spooky/games.py), for the network scan's name
GAME_FILE = SRC + '/game'
# (a P-ROC title: PAD's own copy, core/ssh_spooky.py LIB)
GAME_SH = 'cat %s /usr/local/lib/pad/game 2>/dev/null | head -n 1' % GAME_FILE
_SPOOKY_GAME_LINE = ('  game=$(%s)' % GAME_SH).encode('ascii')

#: Debian names its SSH server ssh.service (sshd.service is an alias): both are set aside, and given back
_UNITS_OLD = 'sshd.service sshd.socket'
_UNITS = 'ssh.service ssh.socket sshd.service sshd.socket'
_START_OLD = ("  systemctl is-enabled --quiet sshd.service 2>/dev/null && systemctl start sshd.service >/dev/null 2>&1\n"
              "  systemctl is-enabled --quiet sshd.socket 2>/dev/null && systemctl start sshd.socket >/dev/null 2>&1\n")
_START = ("  for u in ssh.service ssh.socket sshd.service sshd.socket; do\n"
          "    systemctl is-enabled --quiet $u 2>/dev/null && systemctl start $u >/dev/null 2>&1\n"
          "  done\n")


def _units(text, start=False):
    if _UNITS_OLD not in text or (start and _START_OLD not in text):
        raise ExtrasError('The bundled remote access start-up script is not the one PAD expects.')
    text = text.replace(_UNITS_OLD, _UNITS)
    text = text.replace('systemctl stop sshd.socket sshd.service', 'systemctl stop ' + _UNITS)
    return text.replace(_START_OLD, _START) if start else text


BOOT_ON = _units(ssh_bof.BOOT_ON)
BOOT_OFF = _units(ssh_bof.BOOT_OFF, start=True)

LAUNCHER = """#!/bin/sh
# PAD remote access (PAD-2157), put in by a game update built with Pinball Asset Decryptor.  The game's own
# program is pad-game.x86_64 beside this; padssh/pad-run starts PAD's server, then the game.
exec /bin/sh "$(dirname "$0")/pad-run" "$@"
"""

PAD_RUN = r"""#!/bin/sh
# PAD remote access (PAD-2157): the game's start, run by main.x86_64 (PAD's launcher in the game's place).
# It starts PAD's SSH server (pad-boot, as root), then the game's own program (pad-game.x86_64) from a folder of
# links to the game folder, under its own name (main.x86_64), in the game folder.  While %(hold)s is there (a
# Send from PAD under way) it waits, then starts the game again.
U=$(cd "$(dirname "$0")" && pwd)
R=%(run)s
B=$U/%(folder)s/pad-boot
if [ -f "$B" ]; then
  if [ "$(id -u)" = 0 ]; then /bin/sh "$B"; else sudo -n /bin/sh "$B"; fi >/dev/null 2>&1
fi
pad_stage() {
  rm -rf "$R" && mkdir -p "$R" || return 1
  for f in "$U"/* "$U"/.[!.]*; do
    [ -e "$f" ] || [ -L "$f" ] || continue
    case "${f##*/}" in %(program)s|%(real)s|%(folder)s|pad-run) continue ;; esac
    ln -s "$f" "$R/${f##*/}"
  done
  ln "$U/%(real)s" "$R/%(program)s" 2>/dev/null || cp -p "$U/%(real)s" "$R/%(program)s"
}
while :; do
  while [ -e %(hold)s ]; do sleep 1; done
  pad_stage || exec "$U/%(real)s" "$@"
  cd "$U"
  "$R/%(program)s" "$@"
  r=$?
  [ -e %(hold)s ] || exit $r
done
""" % dict(hold=HOLD, run=RUN, folder=FOLDER, program=PROGRAM, real=REAL)


#: PAD-2157: Spooky's P-ROC titles (Python games driving a P-ROC board from an Arch Linux PC): the game folder the
#: machine's update unpacks into, which a stock update empties first
PROC = {'alice_cooper': '/game/code', 'rick_and_morty': '/game/RickAndMorty'}
#: where each one's ``padssh/`` folder is: Alice Cooper's game folder holds uptest/ (its display, a Unity program,
#: which PAD's launcher takes the place of as on the Unity titles); Rick and Morty's is the update itself
PROC_SRC = {'alice_cooper': SRC, 'rick_and_morty': PROC['rick_and_morty'] + '/' + FOLDER}
#: where the P-ROC titles keep PAD's own copy of ``padssh/`` (root's; Rick and Morty's updater hands the game folder
#: to the game's user), and the start-up service that runs from it
LIB = '/usr/local/lib/pad'
UNIT = '/etc/systemd/system/pad-remote.service'
UNIT_LINK = '/etc/systemd/system/multi-user.target.wants/pad-remote.service'
#: the console login that runs the game on a P-ROC title (getty restarts it whenever the game ends)
LOGIN = 'getty@tty1.service'

#: the key file for root's own home, when it isn't /root (Alice Cooper's root lives in /game): Dropbear reads the
#: home the system gives root.  A file of the machine's own there is kept aside, and put back with remote access off.
_HOME_ON = r"""
H=$(awk -F: '$1 == "root" { print $6; exit }' /etc/passwd)
if [ -n "$H" ] && [ "$H" != /root ] && [ -d "$H" ]; then
  if [ -f "$H/.ssh/authorized_keys" ] && ! cmp -s "$S/authorized_keys" "$H/.ssh/authorized_keys" \
     && [ ! -f /var/lib/pad/stock/home-keys ]; then
    cp -p "$H/.ssh/authorized_keys" /var/lib/pad/stock/home-keys
  fi
  mkdir -p "$H/.ssh" && chmod 700 "$H/.ssh" && pad_put authorized_keys "$H/.ssh/authorized_keys" 600
  m=$(ls -ld "$H" | cut -c1-10)
  case "$m" in
    ?????w????|????????w?) [ -f /var/lib/pad/stock/home-mode ] || echo "$m" > /var/lib/pad/stock/home-mode; chmod go-w "$H" ;;
  esac
fi
"""
_HOME_OFF = r"""
H=$(awk -F: '$1 == "root" { print $6; exit }' /etc/passwd)
if [ -n "$H" ] && [ "$H" != /root ] && [ -d "$H" ]; then
  rm -f "$H/.ssh/authorized_keys"
  [ -f /var/lib/pad/stock/home-keys ] && mv -f /var/lib/pad/stock/home-keys "$H/.ssh/authorized_keys"
  if [ -f /var/lib/pad/stock/home-mode ]; then
    m=$(cat /var/lib/pad/stock/home-mode)
    case "$m" in ?????w????) chmod g+w "$H" ;; esac
    case "$m" in ????????w?) chmod o+w "$H" ;; esac
    rm -f /var/lib/pad/stock/home-mode
  fi
fi
"""
_KEYS_LINE = 'pad_put authorized_keys /root/.ssh/authorized_keys 600\n'
_OFF_LINE = 'rm -f /root/.ssh/authorized_keys '


def _proc_boot(on):
    text = BOOT_ON if on else BOOT_OFF
    line = _KEYS_LINE if on else _OFF_LINE
    if text.count(line) != 1:
        raise ExtrasError('The bundled remote access start-up script is not the one PAD expects.')
    if on:
        return text.replace(line, line + _HOME_ON)
    return text.replace(line, _HOME_OFF.lstrip('\n') + line)


PROC_BOOT_ON = _proc_boot(True)
PROC_BOOT_OFF = _proc_boot(False)

PROC_UNIT = """[Unit]
Description=PAD remote access (key-only SSH, port 22), put on by a game update built with Pinball Asset Decryptor

[Service]
ExecStart=/bin/sh %(lib)s/pad-watch
Restart=on-failure
RestartSec=2
# the SSH server pad-watch starts, and the logins to it, outlive pad-watch
KillMode=process

[Install]
WantedBy=multi-user.target
""" % dict(lib=LIB)

#: run as root from the update's ``padssh/`` folder: by the update's own install script (Rick and Morty) or by PAD's
#: launcher at each start-up (Alice Cooper).  On: copies the folder to LIB and turns the start-up service on.  Off
#: (the folder has no server), or ``pad-install off``: turns it off and takes PAD's server and files away.
PAD_INSTALL = r"""#!/bin/sh
# PAD remote access (key-only SSH, port 22), put on by a game update built with Pinball Asset Decryptor (PAD-2157).
[ "$(id -u)" = 0 ] || exit 0
S=$(cd "$(dirname "$0")" && pwd)
L=%(lib)s
U=%(unit)s
W=%(link)s
ro=
pad_rw() {
  case ",$(awk '$2 == "/" { o = $4 } END { print o }' /proc/mounts)," in
    *,ro,*) ro=1; mount -o remount,rw / ;;
  esac
}
pad_ro() { sync; [ -n "$ro" ] && mount -o remount,ro / 2>/dev/null; ro=; return 0; }
if [ "$1" = off ] || [ ! -f "$S/dropbear" ]; then
  [ -f "$U" ] || [ -d "$L" ] || [ -x /usr/local/sbin/pad-sshd ] || exit 0
  # from pad-watch itself (the game folder lost PAD's files to a stock update), the service is ending already
  [ "$1" = off ] || systemctl stop pad-remote.service >/dev/null 2>&1
  pad_rw
  rm -f "$W" "$U"
  [ -f "$L/pad-off" ] || { mkdir -p "$L" && cp -f "$S/pad-off" "$L/pad-off"; }
  pad_ro
  systemctl daemon-reload >/dev/null 2>&1
  # stops PAD's server, takes its files away, gives the machine its own SSH server back, and removes $L
  /bin/sh "$L/pad-off" >/dev/null 2>&1
  exit 0
fi
same=1
for f in "$S"/*; do cmp -s "$f" "$L/${f##*/}" || same=; done
if [ -n "$same" ] && cmp -s "$L/pad-remote.service" "$U" && [ -L "$W" ]; then
  systemctl is-active --quiet pad-remote.service || systemctl start --no-block pad-remote.service >/dev/null 2>&1
  exit 0
fi
pad_rw
rm -rf "$L.new" && mkdir -p "$L.new" && cp -f "$S"/* "$L.new"/ && chown -R 0:0 "$L.new" && chmod 755 "$L.new" \
  && rm -rf "$L" && mv "$L.new" "$L" || { pad_ro; exit 1; }
mkdir -p "$(dirname "$W")" && cp -f "$L/pad-remote.service" "$U" && chmod 644 "$U" && ln -sf "$U" "$W"
# new keys reach a server that is running already
if [ -f /root/.ssh/authorized_keys ]; then
  cp -f "$L/authorized_keys" /root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys
  H=$(awk -F: '$1 == "root" { print $6; exit }' /etc/passwd)
  [ -n "$H" ] && [ "$H" != /root ] && [ -f "$H/.ssh/authorized_keys" ] \
    && cp -f "$L/authorized_keys" "$H/.ssh/authorized_keys" && chmod 600 "$H/.ssh/authorized_keys"
fi
pad_ro
systemctl daemon-reload >/dev/null 2>&1
systemctl restart --no-block pad-remote.service >/dev/null 2>&1
exit 0
""" % dict(lib=LIB, unit=UNIT, link=UNIT_LINK)

#: pad-remote.service's own program, from LIB: waits for the machine's updater to finish, gives a machine with no
#: network of its own one (Rick and Morty), starts PAD's server, then holds the game while a Send is under way.
PAD_WATCH = r"""#!/bin/sh
# PAD remote access (PAD-2157): run by pad-remote.service at each start-up.  It starts PAD's SSH server, then
# while %(hold)s is there (a Send from PAD under way) it keeps the game stopped (the console login that runs it),
# and starts it again when the Send takes the file away.
L=$(cd "$(dirname "$0")" && pwd)
pad_updating() {
  for c in /proc/[0-9]*/cmdline; do
    tr '\0' ' ' < "$c" 2>/dev/null | grep -q '[c]odeupdate' && return 0
  done
  return 1
}
n=0
while pad_updating && [ $n -lt 1800 ]; do sleep 1; n=$((n + 1)); done
if [ ! -e /run/pad-remote.checked ]; then
  : > /run/pad-remote.checked
  # a stock update emptied the game folder: PAD's remote access goes with it, as the update meant
  ok=
  for g in %(srcs)s; do [ -f "$g/pad-install" ] && ok=1; done
  if [ -z "$ok" ]; then
    /bin/sh "$L/pad-install" off
    exit 0
  fi
fi
# no network of the machine's own (Rick and Morty has none set up): an address by DHCP, for this start-up only
if ! command -v dhcpcd >/dev/null 2>&1 && ! command -v NetworkManager >/dev/null 2>&1 \
   && ! ls /etc/systemd/network/*.network >/dev/null 2>&1 && [ ! -f /run/systemd/network/50-pad-dhcp.network ]; then
  mkdir -p /run/systemd/network
  printf '[Match]\nName=en* eth*\n\n[Network]\nDHCP=yes\n' > /run/systemd/network/50-pad-dhcp.network
  systemctl start systemd-networkd.service >/dev/null 2>&1
fi
/bin/sh "$L/pad-boot" >/dev/null 2>&1
while :; do
  if [ -e %(hold)s ]; then
    systemctl stop %(login)s >/dev/null 2>&1
    while [ -e %(hold)s ]; do sleep 0.3; done
    systemctl start %(login)s >/dev/null 2>&1
  fi
  sleep 0.2
done
""" % dict(hold=HOLD, login=LOGIN, srcs=' '.join(sorted(PROC_SRC.values())))

#: Rick and Morty's update runs its own ``run-on-update.sh`` as root once it is unpacked: this goes at its top (the
#: stock script ends ``sync; exit 0``, and may exit sooner)
RM_HOOK = """# PAD remote access (PAD-2157): the update's padssh/ folder turns PAD's SSH server on or off
[ -f %(src)s/pad-install ] && /bin/sh %(src)s/pad-install
""" % dict(src=PROC_SRC['rick_and_morty'])


def rm_hook(script):
    """Rick and Morty's ``run-on-update.sh`` *script* (bytes) with PAD's lines after its first (``#!``) line."""
    text = script.decode('utf-8', 'replace').replace('\r\n', '\n')
    if RM_HOOK in text:
        return text.encode('utf-8')
    if text.startswith('#!'):
        first, _, rest = text.partition('\n')
        return (first + '\n' + RM_HOOK + rest).encode('utf-8')
    return ('#!/bin/bash\n' + RM_HOOK + text).encode('utf-8')


def start_script():
    """resources/ssh/sshd (the start script every remote access machine runs), the host keys kept on the root and
    the game named from the file the update carries."""
    text = ssh_jjp.start_script()
    if ssh_pb._GAME_LINE not in text:
        raise ExtrasError('The bundled remote access start script is not the one PAD expects.')
    return (text.replace(ssh_pb._GAME_LINE, _SPOOKY_GAME_LINE)
                .replace(b'# PAD key-only SSH (JJP)', b'# PAD key-only SSH (Spooky)'))


def payload(name, config, game=''):
    """``(bytes, mode)`` of one file of the update's ``padssh/`` folder with remote access on."""
    if name == 'authorized_keys':
        return config['public_keys'].replace('\r\n', '\n').encode('utf-8'), 0o600
    if name == 'sshd':
        return start_script(), 0o755
    if name == 'pad-boot':
        return (PROC_BOOT_ON if game in PROC else BOOT_ON).encode('ascii'), 0o755
    if name == 'pad-off':
        return PROC_BOOT_OFF.encode('ascii'), 0o755
    if name == 'pad-install':
        return PAD_INSTALL.encode('ascii'), 0o755
    if name == 'pad-watch':
        return PAD_WATCH.encode('ascii'), 0o755
    if name == 'pad-remote.service':
        return PROC_UNIT.encode('ascii'), 0o644
    if name == 'game':
        return (game + '\n').encode('ascii'), 0o644
    data = (RESOURCES() / ARCH / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != HASHES[name]:
        raise ExtrasError('The bundled remote access payload is missing or has an unexpected hash.')
    return data, 0o755


def RESOURCES():
    from .ssh_card import RESOURCES as r
    return r


def members(config, game=''):
    """The ``padssh/`` folder the update carries for the project's remote access *config*: ``[(name, bytes,
    mode)]``.  Empty when the project never set remote access."""
    if config is None:
        return []
    if game in PROC:
        if not config.get('enabled'):
            return [(name,) + payload(name, config, game) for name in ('pad-off', 'pad-install')]
        return [(name,) + payload(name, config, game)
                for name in ('dropbear', 'dropbearkey', 'sftp-server', 'sshd', 'authorized_keys', 'pad-boot', 'game',
                             'pad-off', 'pad-install', 'pad-watch', 'pad-remote.service')]
    if not config.get('enabled'):
        return [('pad-boot', BOOT_OFF.encode('ascii'), 0o755)]
    return [(name,) + payload(name, config, game)
            for name in ('dropbear', 'dropbearkey', 'sftp-server', 'sshd', 'authorized_keys', 'pad-boot', 'game')]


def installed(config, game=''):
    """What a machine has once the update is in and pad-boot ran, for the Send record: ``[(path, bytes, mode)]``
    (the server's files where pad-boot puts them, the ``padssh/`` folder and PAD's launcher)."""
    if game in PROC:
        return _proc_installed(config, game)
    out = [(UPTEST + '/' + PROGRAM, LAUNCHER.encode('ascii'), 0o755),
           (UPTEST + '/pad-run', PAD_RUN.encode('ascii'), 0o755)]
    for name, data, mode in members(config, game):
        out.append((SRC + '/' + name, data, mode))
        if name in FILES:
            out.append((FILES[name], data, mode))
    return out


#: Alice Cooper's root user lives in /game: the server reads the trusted keys there too
PROC_HOME = {'alice_cooper': '/game'}
#: Alice Cooper's pad-run: as the Unity titles', but it runs pad-install (the start-up service runs the server)
PROC_PAD_RUN = PAD_RUN.replace('/%s/pad-boot\n' % FOLDER, '/%s/pad-install\n' % FOLDER)
assert PROC_PAD_RUN != PAD_RUN


def _proc_installed(config, game):
    src = PROC_SRC[game]
    out = []
    if game == 'alice_cooper':
        out += [(UPTEST + '/' + PROGRAM, LAUNCHER.encode('ascii'), 0o755),
                (UPTEST + '/pad-run', PROC_PAD_RUN.encode('ascii'), 0o755)]
    on = bool(config and config.get('enabled'))
    for name, data, mode in members(config, game):
        out.append((src + '/' + name, data, mode))
        if on:
            out.append((LIB + '/' + name, data, mode))
            if name in FILES:
                out.append((FILES[name], data, mode))
            if name == 'authorized_keys' and game in PROC_HOME:
                out.append((PROC_HOME[game] + '/.ssh/authorized_keys', data, mode))
            if name == 'pad-remote.service':
                out.append((UNIT, data, mode))
    return out


def program_dir(folder):
    """Where the game program is in an extracted update at *folder*: ``'uptest/'`` (the update holds uptest/,
    assets/ and config/), ``''`` (the update is the game folder), or None (no ``main.x86_64``: a P-ROC or pinHeck
    title)."""
    if os.path.isfile(os.path.join(folder, 'uptest', PROGRAM)):
        return 'uptest/'
    if os.path.isfile(os.path.join(folder, PROGRAM)):
        return ''
    return None


def machine_path(rel, prefix, game=None):
    """Where the update's file *rel* (``/``-separated, as in the extract) goes on the machine, or None for one the
    install leaves out.  The game program is PAD's ``pad-game.x86_64`` there."""
    rel = rel.replace('\\', '/')
    if game == 'rick_and_morty':
        # its updater runs run-on-update.sh, then deletes it; the script deletes payload/ (what it installs)
        if rel == 'run-on-update.sh' or rel.split('/')[0] == 'payload':
            return None
        return PROC[game] + '/' + rel
    if game == 'alice_cooper':
        path = PROC[game] + '/' + rel
    elif prefix:
        top, _, rest = rel.partition('/')
        if top not in ('uptest', 'assets', 'config') or not rest:
            return None
        path = '/game/code/%s/%s' % (top, rest)
    else:
        path = UPTEST + '/' + rel
    if path == UPTEST + '/' + PROGRAM:
        return UPTEST + '/' + REAL
    return path


def extras(folder, config, game):
    """The files PAD's remote access adds to the update built from the extract at *folder*, in the archive's own
    terms: ``[(arcname, bytes or a file's path, mode)]``; each takes the place of the extract's file of that name.
    Empty when the project never set remote access.  Raises ExtrasError for an update with no game program."""
    if config is None:
        return []
    prefix = program_dir(folder)
    if game == 'rick_and_morty':
        if not os.path.isfile(os.path.join(folder, 'RMGame.pyc')):
            raise ExtrasError("This update has no Rick and Morty game (RMGame.pyc), so remote access can't be added "
                              "to it.")
        hook = os.path.join(folder, 'run-on-update.sh')
        script = open(hook, 'rb').read() if os.path.isfile(hook) else b'#!/bin/bash\nexit 0\n'
        return ([(FOLDER + '/' + name, data, mode) for name, data, mode in members(config, game)]
                + [('run-on-update.sh', rm_hook(script), 0o755)])
    if prefix is None:
        raise ExtrasError("This update has no game program PAD knows (main.x86_64), so remote access can't be added "
                          "to it.")
    out = [(prefix + FOLDER + '/' + name, data, mode) for name, data, mode in members(config, game)]
    # on or off: the launcher and pad-run (off, pad-run runs pad-boot's "off" form once, then starts the game as on)
    return out + [(prefix + PROGRAM, LAUNCHER.encode('ascii'), 0o755),
                  (prefix + 'pad-run', (PROC_PAD_RUN if game in PROC else PAD_RUN).encode('ascii'), 0o755),
                  (prefix + REAL, os.path.join(folder, *(prefix + PROGRAM).split('/')), 0o755)]


def game_of(path):
    """The game key (plugins/spooky/games.py) of the Spooky update at *path*, as Extract names it, or None."""
    from ..plugins.spooky import games as G
    name = os.path.basename(str(path or ''))
    low = name.lower()
    for ext, (key, _fmt) in G.KNOWN_GAMES.items():
        if low.endswith(ext):
            return key
    for pat, key, _fmt in G.PKG_FILENAME_PATTERNS + G.ZIP_GAME_PATTERNS:
        if low.startswith(pat.lower()):
            return key
    return None


#: the titles whose update can carry it: the Unity and Godot titles (PAD's launcher in the game program's place)
#: and the P-ROC ones (the start-up service PROC_UNIT)
TAKES = ('beetlejuice', 'scooby_doo', 'evil_dead', 'texas_chainsaw', 'legends_of_tera', 'halloween_78', 'ultraman',
         'alice_cooper', 'rick_and_morty')
#: the others, and the CANNOT entry (core/maker_machines.py) that says why
CANNOT = {'americas_most_haunted': 'spooky-pinheck', 'rob_zombie': 'spooky-pinheck', 'dominos': 'spooky-pinheck',
          'jetsons': 'spooky-pinheck', 'total_nuclear': 'spooky-tna'}


def cannot_reason(key):
    """Why the Spooky title *key* can't take remote access (core/maker_machines.py CANNOT, its name filled in)."""
    from . import maker_machines
    from ..plugins.spooky.games import GAME_DB
    return maker_machines.CANNOT[CANNOT[key]] % dict(game=GAME_DB[key]['display'])


def is_update(path):
    """True for a Spooky game update of a title that can take remote access."""
    return game_of(path) in TAKES


def inspect_source(path, project=''):
    """Whether the Spooky title the picked update is of can take remote access, for the Network tab (``supported``,
    ``reason``).  The choice itself is the project's: it goes in each update built from it."""
    key = game_of(path)
    base = dict(platform=PLATFORM, enabled=False, public_keys='')
    if key in CANNOT:
        return dict(base, supported=False, reason=cannot_reason(key))
    if key is None:
        return dict(base, supported=False, reason='Select a Spooky game update first, on the Select card tab.')
    return dict(base, supported=True, reason='')


def read_update(path):
    """What remote access the update at *path* carries: ``dict(enabled, public_keys, managed)``, from the Send
    record beside it."""
    return dict(ssh_pb.read_update(path), platform=PLATFORM)
