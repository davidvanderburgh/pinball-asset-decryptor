"""Remote access on an American Pinball machine, carried by the game's own update (PAD-2157).

An American Pinball machine (Houdini, Hot Wheels, Oktoberfest, Legends of Valhalla, Galactic Tank Force, Barry
O's BBQ Challenge) is an x86-64 PC running Arch Linux with systemd, driving a P-ROC board.  Its system disk is
read-only (the machine's own ``unlock-root`` / ``lock-root`` remount it around a change); ``/game`` is a disk of
its own, writable.  At power-up the console (``getty@tty1``) logs root in by itself, and root's login runs
``/usr/bin/gamelauncher``: a loop of ``startx``, whose ``xinitrc`` runs either the machine's updater
(``/usr/bin/codeupdate``, when an update was asked for) or the game: ``cd`` into the game folder and
``python launcher.py`` (Houdini's is ``houdini.py``).  So the game runs as root.

The update is a ``.pkg`` (an AES-encrypted zip, plugins/ap/crypto.py) that the updater decrypts with
``pkgprocess``, empties the game folder (``/game/legends``, ``/game/houdini``, ...) and unpacks it there, as it is:
the update's root is the game folder.  Validation: docs/validation/2026-12-17-pad-2157-ap-remote-access.md.

So the update PAD builds carries, with remote access on:

- ``padssh/``: PAD's own static, key-only Dropbear and SFTP server (the x86-64 build JJP uses), its start script,
  the trusted keys, the game's name for the network scan, ``pad-boot`` (core/ssh_spooky.py's P-ROC one),
  ``pad-install``, ``pad-watch`` and the start-up service ``pad-remote.service``.
- the game's launcher with a few lines put in before its ``if __name__ == '__main__':``: when ``padssh/`` is
  beside it they run ``padssh/pad-install`` (as root, as the game is), at each game start.

``pad-install`` copies the folder to ``/usr/local/lib/pad``, notes there which game folder it came from (the
machine says nothing else about it: each title has its own), and installs ``pad-remote.service``.  At each
start-up the service's ``pad-watch`` waits out an update in progress, turns everything off when the game folder
no longer holds ``pad-install`` (a stock update emptied it), brings the network up the machine's own way
(``netup``) when its operator has not, starts PAD's server, and then stops the console login (and so the game)
while ``/run/pad-hold`` is there (a Send from PAD under way).

With remote access off, ``padssh/`` holds only ``pad-install`` and ``pad-off``, and the next game start takes
PAD's server, its files and the start-up service away.  A project that never set remote access builds an update
with none of this in it.
"""
import os
import re

from .card_extras import ExtrasError
from . import ssh_pb, ssh_spooky

PLATFORM = 'ap'
ARCH = ssh_spooky.ARCH
HASHES = ssh_spooky.HASHES
FOLDER = ssh_spooky.FOLDER
LIB = ssh_spooky.LIB
UNIT = ssh_spooky.UNIT
UNIT_LINK = ssh_spooky.UNIT_LINK
LOGIN = ssh_spooky.LOGIN
HOLD = ssh_spooky.HOLD
SSH_DIR = ssh_spooky.SSH_DIR
FILES = dict(ssh_spooky.FILES)
BOOT = LIB + '/pad-boot'
#: the game folder PAD's files came from, as pad-install notes it (``/game/legends/padssh``)
SRC_FILE = LIB + '/src'
#: the game's key (plugins/ap/games.py), for the network scan's name
GAME_FILE = LIB + '/game'
GAME_SH = 'cat %s 2>/dev/null | head -n 1' % GAME_FILE
#: the Send record's paths in the game folder start with this; a Send puts the machine's own folder in its place
#: (the folder of SRC_FILE's)
GAME = '@GAME@'
GAME_DIR_SH = 'S=$(cat %s 2>/dev/null) && [ -n "$S" ] && dirname "$S"' % SRC_FILE

BOOT_ON = ssh_spooky.PROC_BOOT_ON
BOOT_OFF = ssh_spooky.PROC_BOOT_OFF


def _swap(text, old, new):
    if text.count(old) != 1:
        raise ExtrasError('The bundled remote access start-up script is not the one PAD expects.')
    return text.replace(old, new)


#: as Spooky's, and it notes the folder it was run from (each title has its own game folder)
PAD_INSTALL = _swap(_swap(
    ssh_spooky.PAD_INSTALL,
    '  && rm -rf "$L" && mv "$L.new" "$L" || { pad_ro; exit 1; }\n',
    '  && echo "$S" > "$L.new/src" && rm -rf "$L" && mv "$L.new" "$L" || { pad_ro; exit 1; }\n'),
    'if [ -n "$same" ] && cmp -s',
    'if [ -n "$same" ] && [ "$(cat "$L/src" 2>/dev/null)" = "$S" ] && cmp -s')

#: as Spooky's, with the game folder pad-install noted, and the machine's own ``netup`` (its game brings the
#: network up only when the operator made /game/.network)
PAD_WATCH = _swap(_swap(
    ssh_spooky.PAD_WATCH,
    '  for g in %s; do [ -f "$g/pad-install" ] && ok=1; done\n' % ' '.join(sorted(ssh_spooky.PROC_SRC.values())),
    '  g=$(cat "$L/src" 2>/dev/null); [ -n "$g" ] && [ -f "$g/pad-install" ] && ok=1\n'),
    '# no network of the machine\'s own (Rick and Morty has none set up): an address by DHCP, for this start-up only\n'
    'if ',
    '# the game brings the network up only when /game/.network is there: PAD does, the machine\'s own way\n'
    'if [ ! -f /game/.network ] && [ -x /usr/bin/netup ]; then\n'
    '  /usr/bin/netup >/dev/null 2>&1\n'
    'elif ! [ -x /usr/bin/netup ] && ')

#: the lines put in the game's launcher, before its ``if __name__ == '__main__':`` (Python 2 and 3 alike: Tank's
#: 2026 game is Python 3).  The launcher may be in a folder of the game folder (Oktoberfest's), so padssh/ is
#: looked for beside it, then one folder up.
HOOK = (
    "# PAD remote access (PAD-2157): the update's padssh/ folder turns PAD's SSH server on or off\n"
    "try:\n"
    "    import os as _pad_os\n"
    "    _pad_d = _pad_os.path.dirname(_pad_os.path.abspath(__file__))\n"
    "    for _pad_r in (_pad_d, _pad_os.path.dirname(_pad_d)):\n"
    "        if _pad_os.path.isfile(_pad_os.path.join(_pad_r, 'padssh', 'pad-install')):\n"
    "            _pad_os.system(\"/bin/sh '%s/padssh/pad-install' >/dev/null 2>&1\" % _pad_r)\n"
    "            break\n"
    "except Exception:\n"
    "    pass\n")
_MAIN = re.compile(r"^if __name__ == ['\"]__main__['\"]:", re.M)
#: the launchers a title may start (tools/ap_emu/prepare.py LAUNCHERS), and the one-folder-down ones
LAUNCHERS = ('houdini.py', 'launcher.py', 'hotWheels/launcher.py', 'oktoberfest/oktoberfest.py')


def hook(script):
    """The launcher *script* (bytes) with PAD's lines before its ``if __name__ == '__main__':``, or None for one
    with no such line."""
    text = script.decode('utf-8', 'replace')
    nl = '\r\n' if '\r\n' in text else '\n'
    if HOOK.replace('\n', nl) in text:
        return text.encode('utf-8')
    m = _MAIN.search(text)
    if m is None:
        return None
    return (text[:m.start()] + HOOK.replace('\n', nl) + nl + text[m.start():]).encode('utf-8')


def launchers(folder):
    """The launchers in the extracted update at *folder* (``/``-separated rels) that have a main line."""
    out = []
    for rel in LAUNCHERS + tuple(sorted('%s/launcher.py' % d for d in os.listdir(folder)
                                        if os.path.isfile(os.path.join(folder, d, 'launcher.py')))):
        full = os.path.join(folder, *rel.split('/'))
        if rel in out or not os.path.isfile(full):
            continue
        with open(full, 'rb') as fh:
            if _MAIN.search(fh.read().decode('utf-8', 'replace')):
                out.append(rel)
    return out


def start_script():
    """The start script every remote access machine runs, named for American Pinball."""
    return ssh_spooky.start_script().replace(b'# PAD key-only SSH (Spooky)', b'# PAD key-only SSH (American)')


def payload(name, config, game=''):
    """``(bytes, mode)`` of one file of the update's ``padssh/`` folder."""
    if name == 'sshd':
        return start_script(), 0o755
    if name == 'pad-boot':
        return BOOT_ON.encode('ascii'), 0o755
    if name == 'pad-install':
        return PAD_INSTALL.encode('ascii'), 0o755
    if name == 'pad-watch':
        return PAD_WATCH.encode('ascii'), 0o755
    return ssh_spooky.payload(name, config, game)


#: what ``padssh/`` holds with remote access on, and off
ON = ('dropbear', 'dropbearkey', 'sftp-server', 'sshd', 'authorized_keys', 'pad-boot', 'game', 'pad-off',
      'pad-install', 'pad-watch', 'pad-remote.service')
OFF = ('pad-off', 'pad-install')


def members(config, game=''):
    """The ``padssh/`` folder the update carries for the project's remote access *config*: ``[(name, bytes,
    mode)]``.  Empty when the project never set remote access."""
    if config is None:
        return []
    return [(name,) + payload(name, config, game) for name in (ON if config.get('enabled') else OFF)]


def machine_path(rel):
    """Where the update's file *rel* goes on the machine, in the Send record's terms (:data:`GAME`)."""
    return GAME + '/' + rel.replace('\\', '/')


def installed(config, game='', folder=None):
    """What a machine has once the update is in and pad-install ran, for the Send record: ``[(path, bytes,
    mode)]`` (``padssh/`` and the hooked launchers in the game folder, PAD's copy, the server's files and the
    start-up service).  Every file the update unpacks is 644: the updater keeps no file's mode."""
    out = []
    if folder is not None:
        for rel in launchers(folder):
            with open(os.path.join(folder, *rel.split('/')), 'rb') as fh:
                out.append((machine_path(rel), hook(fh.read()), 0o644))
    on = bool(config and config.get('enabled'))
    for name, data, mode in members(config, game):
        out.append((machine_path(FOLDER + '/' + name), data, 0o644))
        if on:
            out.append((LIB + '/' + name, data, mode))
            if name in FILES:
                out.append((FILES[name], data, mode))
            if name == 'pad-remote.service':
                out.append((UNIT, data, mode))
    return out


def extras(folder, config, game=''):
    """The files PAD's remote access adds to the update built from the extract at *folder*: ``[(arcname, bytes,
    mode)]``, each in the place of the extract's file of that name.  Empty when the project never set remote
    access.  Raises ExtrasError for an update with no launcher PAD knows."""
    if config is None:
        return []
    found = launchers(folder)
    if not found:
        raise ExtrasError("This update has no game launcher PAD knows (launcher.py, houdini.py), so remote access "
                          "can't be added to it.")
    out = [(FOLDER + '/' + name, data, mode) for name, data, mode in members(config, game)]
    for rel in found:
        with open(os.path.join(folder, *rel.split('/')), 'rb') as fh:
            out.append((rel, hook(fh.read()), 0o644))
    return out


def identity_file(folder):
    """The update's file that says which version of the game it is (``legend_main.pyc``): the module the
    launcher starts the game from, or None."""
    for rel in launchers(folder):
        base = os.path.dirname(rel)
        with open(os.path.join(folder, *rel.split('/')), 'rb') as fh:
            text = fh.read().decode('utf-8', 'replace')
        for m in re.finditer(r'^\s*from\s+([A-Za-z_][\w.]*)\s+import\s+\w+Game\b', text, re.M):
            stem = m.group(1).replace('.', '/')
            for top in ([base] if base else []) + ['']:
                for ext in ('.pyc', '.py'):
                    cand = (top + '/' if top else '') + stem + ext
                    if os.path.isfile(os.path.join(folder, *cand.split('/'))):
                        return cand
    return None


def game_of(path):
    """The game key (plugins/ap/games.py) of the American Pinball update at *path*, or None."""
    if not str(path or '').lower().endswith('.pkg'):
        return None
    from ..plugins.ap.formats import detect_game
    try:
        gf = detect_game(str(path))
    except (OSError, ValueError):
        return None
    return gf.game_key if gf else None


def _keys():
    from ..plugins.ap.games import GAME_DB
    return tuple(GAME_DB)


def is_update(path):
    """True for an American Pinball game update of a title PAD knows."""
    return game_of(path) in _keys()


def inspect_source(path, project=''):
    """Whether the picked update can take remote access, for the Network tab (``supported``, ``reason``)."""
    base = dict(platform=PLATFORM, enabled=False, public_keys='')
    if game_of(path) is None:
        return dict(base, supported=False, reason='Select an American Pinball game update first, on the Select '
                                                  'card tab.')
    return dict(base, supported=True, reason='')


def read_update(path):
    """What remote access the update at *path* carries: ``dict(enabled, public_keys, managed)``, from the Send
    record beside it."""
    return dict(ssh_pb.read_update(path), platform=PLATFORM)
