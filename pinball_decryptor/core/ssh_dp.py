"""Remote access on Dutch Pinball's The Big Lebowski, carried by the game's own update (PAD-2157).

The Big Lebowski is an x86-64 PC running Arch Linux.  At power-up the console logs the user ``dp`` in by itself;
dp's login starts X, whose ``.xinitrc`` runs ``~/game/run.sh``: it goes into the version folder the file
``~/game/version`` names (``1.13``) and runs that folder's ``start`` (a one-file PyInstaller program) as dp.  The
machine's own OpenSSH server is on, and lets root and dp in by key from ``~/.ssh/authorized_keys``; neither has
one.  Nothing on the machine runs as root that an update could reach: the updater (the game's own USB update, as
dp) unzips the update beside the version folders and, for an update that names the versions it goes on (its
``delta``), copies only the running version's ``assets`` into it.  Validation:
docs/validation/2026-12-17-pad-2157-dp-remote-access.md.

So a PAD update logs this computer in as dp, with the machine's own server:

- the version's ``start`` is renamed ``start.game`` and a small ``start`` (:data:`WRAPPER`) takes its place;
- ``padssh/`` beside it holds the trusted keys, the gate (:data:`GATE`), ``selfpath.so`` and, with remote access
  on, ``on``.

The game program is a PyInstaller 2 program whose loader reads its own path into a stack buffer without ending it
with a 0: under its stock name the stack happens to be clean, renamed it often isn't and the game can't open itself.
The wrapper loads ``selfpath.so`` (``resources/remote/dp-selfpath.c``) into it, which ends that path properly.

At each game start the wrapper puts PAD's keys in dp's ``authorized_keys``, each held to the gate (``command=``),
or takes them out with remote access off; then it runs ``start.game``, and while ``/tmp/pad-hold`` is there (a
Send from PAD under way: dp can't write ``/run``) it waits to start it again.  The gate lets PAD's key in only while
the running version is one of PAD's with remote access on: a stock update's version (its own ``start``) turns it
off, and the gate takes PAD's keys out at the next login.  A login as dp keeps what PAD keeps in system folders
in its own (core/maker_machines.py USER_PATHS).
"""
import hashlib
import os
import zipfile
from pathlib import Path

from .card_extras import ExtrasError
from . import ssh_pb

PLATFORM = 'dp'
#: the user the machine's game runs as, and PAD logs in as
USER = 'dp'
HOME = '/home/dp'
#: PAD's files in dp's home: the gate the keys are held to
GATE_PATH = HOME + '/.pad/gate'
KEYS = HOME + '/.ssh/authorized_keys'
#: the update's folder beside the game program
FOLDER = 'padssh'
#: the game's program, renamed
GAME_PROGRAM = 'start.game'
#: marks PAD's lines in authorized_keys
TAG = 'pad-remote'
#: the hold file (``/run/pad-hold``, as a dp login has it: core/maker_machines.py USER_PATHS)
HOLD = '/tmp/pad-hold'
GAME_SH = 'echo tbl'
#: the readlink fix the wrapper loads into the game program (resources/remote/dp-selfpath.c), and its sha1
SELFPATH = Path(__file__).resolve().parents[1] / 'resources' / 'remote' / 'dp-selfpath.so'
SELFPATH_SHA1 = '9838dc617e39e9dc8cc1706e20364a54d9ec3d5e'
#: the Send record's paths in the version folder start with this; a Send puts the running version's folder there
GAME = '@GAME@'
GAME_DIR_SH = 'V=$(cat %s/game/version 2>/dev/null) && [ -n "$V" ] && echo "%s/game/$V"' % (HOME, HOME)

#: the gate: a PAD key logs in only while the running version is PAD's, with remote access on
GATE = r"""#!/bin/sh
# PAD remote access (PAD-2157): a key of PAD's logs in only while the running version is PAD's, with it on
V="$HOME/game/$(cat "$HOME/game/version" 2>/dev/null)"
if [ -f "$V/padssh/on" ] && grep -q 'PAD remote access' "$V/start" 2>/dev/null; then
  if [ -n "$SSH_ORIGINAL_COMMAND" ]; then exec /bin/sh -c "$SSH_ORIGINAL_COMMAND"; fi
  exec /bin/sh
fi
K="$HOME/.ssh/authorized_keys"
if [ -f "$K" ]; then grep -v ' pad-remote$' "$K" > "$K.pad" ; cat "$K.pad" > "$K"; rm -f "$K.pad"; fi
echo "Remote access is off on this machine." >&2
exit 1
"""

#: the version's ``start``: PAD's keys in or out, then the game, held while a Send is under way
WRAPPER = r"""#!/bin/sh
# PAD remote access (PAD-2157): turns PAD's key on or off, then runs the game (start.game)
cd "$(dirname "$0")" || exit 1
D=$(pwd)
(
  H=$(cd ../.. && pwd)
  K="$H/.ssh/authorized_keys"
  mkdir -p "$H/.ssh" "$H/.pad" && chmod 700 "$H/.ssh"
  touch "$K" && chmod 600 "$K"
  grep -v ' pad-remote$' "$K" > "$K.pad"
  if [ -f "$D/padssh/on" ] && [ -f "$D/padssh/gate" ]; then
    cp "$D/padssh/gate" "$H/.pad/gate.new" && chmod 755 "$H/.pad/gate.new" && mv -f "$H/.pad/gate.new" "$H/.pad/gate"
    sed -n 's/\r$//; /^[a-z]/p' "$D/padssh/authorized_keys" | while IFS= read -r k; do
      echo "command=\"$H/.pad/gate\",no-agent-forwarding,no-X11-forwarding $k pad-remote"
    done >> "$K.pad"
  else
    rm -f "$H/.pad/gate"
  fi
  cat "$K.pad" > "$K"; rm -f "$K.pad"
) >/dev/null 2>&1
chmod +x ./start.game 2>/dev/null
while :; do
  while [ -f /tmp/pad-hold ]; do sleep 1; done
  # remote buttons (PAD-2373), when the update carries them switched on
  B=
  if [ -f "$D/padssh/on" ] && [ -f "$D/padssh/vm/padvm_py.so" ] && [ -z "$PADVM_DIR" ] &&
      grep -qs '^remote_buttons = on' "$D/padssh/vm/buttons.cfg"; then B="$D/padssh/vm"; fi
  LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD:}${B:+$B/padvm_py.so:}$D/padssh/selfpath.so" \
    PADVM_DIR="${PADVM_DIR:-$B}" ./start.game "$@"
  r=$?
  # a Send from PAD stopped the game: start it again once the Send is done
  if [ $r -gt 128 ] && [ -f /tmp/pad-hold ]; then continue; fi
  exit $r
done
"""


def members(config):
    """``padssh/`` for the project's remote access *config*: ``[(name, bytes, mode)]``; empty when the project
    never set remote access."""
    if config is None:
        return []
    out = [('gate', GATE.encode('ascii'), 0o755), ('selfpath.so', selfpath(), 0o755)]
    if config.get('enabled'):
        # ended with a line break: the wrapper's shell read skips a last line without one
        keys = config['public_keys'].replace('\r\n', '\n').rstrip('\n') + '\n'
        out += [('authorized_keys', keys.encode('utf-8'), 0o600),
                ('on', b'', 0o644)] + list(config.get('files') or ())        # PAD-2373: core/title_buttons.py
    return out


def selfpath():
    """The readlink fix's bytes, checked against :data:`SELFPATH_SHA1`."""
    data = SELFPATH.read_bytes()
    if hashlib.sha1(data).hexdigest() != SELFPATH_SHA1:
        raise ExtrasError("PAD's file selfpath.so is damaged; reinstall PAD.")
    return data


def machine_path(rel):
    """Where the version folder's file *rel* is on the machine, in the Send record's terms (:data:`GAME`)."""
    return GAME + '/' + rel.replace('\\', '/')


def installed(config):
    """What PAD puts in the version folder, for the Send record: ``[(path, bytes, mode)]``."""
    if config is None:
        return []
    out = [(machine_path('start'), WRAPPER.encode('ascii'), 0o755)]
    for name, data, mode in members(config):
        out.append((machine_path(FOLDER + '/' + name), data, mode))
    return out


def _version_files(folder):
    """The extract at *folder*: ``(version, its folder)`` of its one version, or ``(None, '')``."""
    tops = [d for d in os.listdir(folder) if os.path.isdir(os.path.join(folder, d)) and d[:1].isdigit()]
    if len(tops) != 1:
        return None, ''
    return tops[0], os.path.join(folder, tops[0])


def game_program(original_zip, folder):
    """The game's program the update runs: the update's own ``<version>/start``, else the extract's.  Raises
    ExtrasError when neither has one, or it is PAD's wrapper (an update PAD already built)."""
    data = None
    with zipfile.ZipFile(original_zip) as z:
        for m in z.infolist():
            parts = m.filename.replace('\\', '/').split('/')
            if len(parts) == 2 and parts[1] == 'start' and not m.is_dir():
                data = z.read(m)
                break
    if data is None:
        _version, top = _version_files(folder)
        full = os.path.join(top, 'start') if top else ''
        if full and os.path.isfile(full):
            with open(full, 'rb') as fh:
                data = fh.read()
    if not data:
        raise ExtrasError("This update has no game program (start), so remote access can't be added to it.")
    if data.startswith(b'#!') and b'PAD remote access' in data[:400]:
        raise ExtrasError("This update was built by PAD with remote access already in it. Build from the "
                          "update Dutch Pinball released instead.")
    return data


def extras(original_zip, folder, config):
    """The files remote access adds to the update, by their place in the version folder: ``[(rel, bytes,
    mode)]``.  Empty when the project never set remote access."""
    if config is None:
        return []
    out = [('start', WRAPPER.encode('ascii'), 0o755),
           (GAME_PROGRAM, game_program(original_zip, folder), 0o755)]
    out += [(FOLDER + '/' + name, data, mode) for name, data, mode in members(config)]
    return out


def is_update(path):
    """True for a The Big Lebowski game update (``TBL-v1.15.zip``)."""
    if not str(path or '').lower().endswith('.zip'):
        return False
    from ..plugins.dp.formats import detect_game
    try:
        return detect_game(str(path)) == 'tbl'
    except (OSError, ValueError, zipfile.BadZipFile):
        return False


def inspect_source(path, project=''):
    """Whether the picked update can take remote access, for the Network tab (``supported``, ``reason``)."""
    base = dict(platform=PLATFORM, enabled=False, public_keys='')
    if str(path or '').lower().endswith('.img'):
        from ..plugins.dp.formats import detect_game
        try:
            aaiw = detect_game(str(path)) == 'aaiw'
        except (OSError, ValueError):
            aaiw = False
        if aaiw:
            from . import maker_machines
            return dict(base, supported=False, reason=maker_machines.CANNOT['dp-aaiw'])
    if not is_update(path):
        return dict(base, supported=False, reason='Select a The Big Lebowski game update first, on the Select '
                                                  'card tab.')
    return dict(base, supported=True, reason='')


def read_update(path):
    """What remote access the update at *path* carries: ``dict(enabled, public_keys, managed)``, from the Send
    record beside it."""
    return dict(ssh_pb.read_update(path), platform=PLATFORM)
