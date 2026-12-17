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
GAME_SH = 'cat %s 2>/dev/null' % GAME_FILE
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
        return BOOT_ON.encode('ascii'), 0o755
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
    if not config.get('enabled'):
        return [('pad-boot', BOOT_OFF.encode('ascii'), 0o755)]
    return [(name,) + payload(name, config, game)
            for name in ('dropbear', 'dropbearkey', 'sftp-server', 'sshd', 'authorized_keys', 'pad-boot', 'game')]


def installed(config, game=''):
    """What a machine has once the update is in and pad-boot ran, for the Send record: ``[(path, bytes, mode)]``
    (the server's files where pad-boot puts them, the ``padssh/`` folder and PAD's launcher)."""
    out = [(UPTEST + '/' + PROGRAM, LAUNCHER.encode('ascii'), 0o755),
           (UPTEST + '/pad-run', PAD_RUN.encode('ascii'), 0o755)]
    for name, data, mode in members(config, game):
        out.append((SRC + '/' + name, data, mode))
        if name in FILES:
            out.append((FILES[name], data, mode))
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


def machine_path(rel, prefix):
    """Where the update's file *rel* (``/``-separated, as in the extract) goes on the machine, or None for one the
    install leaves out.  The game program is PAD's ``pad-game.x86_64`` there."""
    rel = rel.replace('\\', '/')
    if prefix:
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
    if prefix is None:
        raise ExtrasError("This update has no game program PAD knows (main.x86_64), so remote access can't be added "
                          "to it.")
    out = [(prefix + FOLDER + '/' + name, data, mode) for name, data, mode in members(config, game)]
    # on or off: the launcher and pad-run (off, pad-run runs pad-boot's "off" form once, then starts the game as on)
    return out + [(prefix + PROGRAM, LAUNCHER.encode('ascii'), 0o755),
                  (prefix + 'pad-run', PAD_RUN.encode('ascii'), 0o755),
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


#: the titles whose update has the game program PAD's launcher takes the place of (Unity and Godot)
TAKES = ('beetlejuice', 'scooby_doo', 'evil_dead', 'texas_chainsaw', 'legends_of_tera', 'halloween_78', 'ultraman')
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
