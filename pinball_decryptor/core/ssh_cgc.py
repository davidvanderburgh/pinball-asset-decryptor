"""Remote access on a Chicago Gaming machine (PAD-2383): Medieval Madness, Attack from Mars, Monster Bash,
Cactus Canyon and Pulp Fiction.

These machines are a BeagleBone Black (32-bit ARM) whose card or USB installer copies a whole Linux system to the
board's own storage.  PAD's Write edits that system, so remote access goes on with the installer the app builds.

Two kinds of system, told apart by where the game lives:

- **init** (``/home/debian/...``, Debian 7): the kernel starts the game's own ``init.sh`` as process 1.  Nothing in
  ``/etc/init.d`` ever runs, so one marked line goes in ``init.sh`` before the line that runs ``service.sh``.
- **upstart** (``/home/ubuntu/pin``, Ubuntu 12.10): a new job, ``/etc/init/pad-remote.conf``.

Both run :data:`BOOT`, which brings the wired network up by DHCP (the games never do) and starts PAD's own static,
key-only server when it is on the system.  The score feed (plugins/cgc/score_feed.py) needs the network and no
server, so the two are asked for apart: ``config`` (the project's remote access) and ``network``.

The games' own OpenSSH is never used.  On the Debian games root has an empty password and the server would take it;
it never runs there, and PAD does not start it.  On Pulp Fiction it runs with CGC's passwords, so
``/etc/ssh/sshd_not_to_be_run`` (Debian's own off switch) keeps it off for as long as PAD puts the machine on the
network.

Nothing on these machines starts the game again when it ends, so a Send could stop it and never bring it back.
:data:`BOOT` stays on as the loop: while :data:`HOLD` is there the game stays stopped, and when it goes the game's
own start script runs again (core/maker_machines.py HOLD, as on Barrels of Fun, Spooky and American Pinball).

Cactus Canyon 1.1.7 (``/opt/pin``, a small buildroot system) has neither kind of start-up and is refused.
"""
import hashlib
import os
import stat
import struct

from . import ssh_jjp
from .card_extras import ExtrasError
from .ssh_card import HASHES, RESOURCES

PLATFORM = 'cgc'
ARCH = 'armv7'
KEYDIR = ssh_jjp.KEYDIR
SSH_DIR = '/root/.ssh'
BOOT = '/usr/local/sbin/pad-remote'
#: line 1 the game's key (plugins/cgc/games.py): the network scan's name, and how a login knows a Chicago Gaming
#: machine; line 2 the script the machine starts the game with
GAME_FILE = '/usr/local/lib/pad/cgc'
#: there while a Send holds the game
HOLD = '/run/pad-hold'
#: the game programs, by the kernel's names for them
GAME_PROGRAMS = ('emumm', 'pin')
GAME_SH = 'cat %s 2>/dev/null | head -n 1' % GAME_FILE

#: the server's files.  The armv7 server looks for its file-transfer helper at Spike 2's place, /usr/libexec.
SERVER_FILES = {'dropbear': '/usr/local/bin/dropbear', 'dropbearkey': '/usr/local/bin/dropbearkey',
                'sftp-server': '/usr/libexec/sftp-server', 'sshd': '/usr/local/sbin/pad-sshd',
                'authorized_keys': SSH_DIR + '/authorized_keys'}
#: what brings the network up
NETWORK_FILES = {'boot': BOOT, 'game': GAME_FILE}
#: only on an upstart system
UPSTART_FILES = {'job': '/etc/init/pad-remote.conf', 'stock-off': '/etc/ssh/sshd_not_to_be_run'}
FILES = dict(SERVER_FILES, **NETWORK_FILES)
DIRS = ('/usr/libexec', '/usr/local', '/usr/local/bin', '/usr/local/lib', '/usr/local/lib/pad', '/usr/local/sbin',
        SSH_DIR)

INIT, UPSTART = 'init', 'upstart'
#: the game folder's parent tells the system
SYSTEMS = (('/home/debian/', INIT), ('/home/ubuntu/', UPSTART))
REFUSED = ('This Cactus Canyon version (1.1.7, by Lyman Sheats) runs on a different system that PAD can\'t put on '
           'the network yet. Use CGC\'s own Cactus Canyon 1.13 card for remote access and the score feed.')

#: the line put in init.sh
HOOK_LINE = BOOT + ' &  # PAD: network'

BOOT_TEXT = r"""#!/bin/sh
# Put on by Pinball Asset Decryptor: brings the wired network up (an address by DHCP) and starts PAD's key-only
# server if this machine has it.  Runs beside the game, once at each start-up.
mkdir -p /var/run 2>/dev/null
LOG=/var/run/pad-remote.log
if ( : > "$LOG" ) 2>/dev/null; then exec > "$LOG" 2>&1; fi
[ -r /proc/mounts ] || mount -t proc proc /proc
[ -d /sys/class ] || mount -t sysfs sys /sys
if ! grep -q ' /dev/pts ' /proc/mounts; then
  mkdir -p /dev/pts
  mount -t devpts -o gid=5,mode=620 devpts /dev/pts
fi
# On most of these machines /var/run is on the board's storage, so a power cut leaves the last start-up's notes.
now=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)
if [ "$now" != "$(cat /var/run/pad-boot 2>/dev/null)" ]; then
  rm -rf /var/run/pad-sshd.pid /var/run/pad-announce /var/run/pad-dhclient.* /var/run/pad-watch.pid @HOLD@
  echo "$now" > /var/run/pad-boot
fi
game=$(cat @GAME_FILE@ 2>/dev/null | head -n 1 | tr -cd 'a-z0-9_')
name=$(hostname 2>/dev/null)
case "$name" in
  ''|'(none)'|localhost|beaglebone|beaglesnes|arm)
    name=$(echo "${game:-cgc}" | sed 's/_remake$//' | tr _ -)
    hostname "$name" ;;
esac
ip link set lo up
i=0
while [ $i -lt 20 ] && ! ls -d /sys/class/net/eth* >/dev/null 2>&1; do sleep 1; i=$((i + 1)); done
# asked again every 20 s, so a cable plugged in later is found
printf '%s\n' "send host-name \"$name\";" 'timeout 30;' 'retry 20;' \
  'request subnet-mask, broadcast-address, routers, domain-name, domain-name-servers;' > /var/run/pad-dhclient.conf
for n in /sys/class/net/eth*; do
  [ -d "$n" ] || continue
  n=${n##*/}
  p=/var/run/pad-dhclient.$n
  if [ -s "$p.pid" ] && kill -0 "$(cat "$p.pid")" 2>/dev/null; then continue; fi
  ip link set "$n" up
  /sbin/dhclient -nw -cf /var/run/pad-dhclient.conf -pf "$p.pid" -lf "$p.leases" "$n" || echo "no DHCP on $n"
done
if [ -x /usr/local/sbin/pad-sshd ]; then /usr/local/sbin/pad-sshd start; fi

# Nothing starts these games again when they end.  While a Send holds the game the hold file is there; when it goes,
# the game is started the way the machine does it.
start=$(sed -n 2p @GAME_FILE@ 2>/dev/null)
running() {
  for d in /proc/[0-9]*; do
    read -r s < "$d/stat" 2>/dev/null || continue
    case "$s" in *') Z '*) ;; @PROGRAMS@) return 0 ;; esac
  done
  return 1
}
if [ -x "$start" ] && ! { [ -s /var/run/pad-watch.pid ] && kill -0 "$(cat /var/run/pad-watch.pid)" 2>/dev/null; }; then
  (
    while :; do
      if [ -e @HOLD@ ]; then
        while [ -e @HOLD@ ]; do sleep 1; done
        running || "$start" </dev/null >/dev/null 2>&1 &
      fi
      sleep 1
    done
  ) </dev/null >/dev/null 2>&1 &
  echo $! > /var/run/pad-watch.pid
fi
exit 0
""".replace('@GAME_FILE@', GAME_FILE).replace('@HOLD@', HOLD).replace(
    '@PROGRAMS@', '|'.join("*' (%s) '*" % n for n in GAME_PROGRAMS))

JOB_TEXT = """# Put on by Pinball Asset Decryptor: the network, and PAD's key-only server if this machine has it.
start on filesystem
task
script
  %s || true
end script
""" % BOOT

STOCK_OFF_TEXT = """Put here by Pinball Asset Decryptor: this machine's own password login stays off while PAD puts
the machine on the network. Removing this file turns it back on.
"""

_CGC_GAME_LINE = ('  game=$(%s)' % GAME_SH).encode()


def system_of(root):
    """:data:`INIT` or :data:`UPSTART` for a game folder on the card, or None for one PAD can't start on."""
    return next((kind for prefix, kind in SYSTEMS if (root or '').startswith(prefix)), None)


def init_path(root):
    return root.rstrip('/') + '/init.sh'


def start_path(root):
    """The script the machine starts the game with (Pulp Fiction's /etc/rc.local runs startup.sh)."""
    return '/home/ubuntu/startup.sh' if system_of(root) == UPSTART else root.rstrip('/') + '/service.sh'


def hook_init(text, on):
    """``init.sh`` (bytes) with PAD's line in before the line that runs ``service.sh``, or with it taken out."""
    lines = [ln for ln in text.splitlines(True) if BOOT.encode() not in ln]
    if not on:
        return b''.join(lines)
    at = next((i for i, ln in enumerate(lines)
               if ln.strip().split(b' ')[0].endswith(b'/service.sh') and not ln.lstrip().startswith(b'#')), None)
    if at is None:
        raise ExtrasError('This game\'s start-up script (init.sh) has no line that runs service.sh, so PAD can\'t '
                          'tell where to start the network.')
    return b''.join(lines[:at] + [HOOK_LINE.encode() + b'\n'] + lines[at:])


def start_script():
    """resources/ssh/sshd (the start script every remote access machine runs), the host keys kept on the root and
    the game named from :data:`GAME_FILE`."""
    from .ssh_pb import _GAME_LINE
    text = ssh_jjp.start_script()
    if text.count(_GAME_LINE) != 1:
        raise ExtrasError('The bundled remote access start script is not the one PAD expects.')
    return (text.replace(_GAME_LINE, _CGC_GAME_LINE)
                .replace(b'# PAD key-only SSH (JJP)', b'# PAD key-only SSH (Chicago Gaming)'))


def wanted(config, network, system):
    """``{name: path}`` of what the system carries for the project's remote access *config* (None or off = no
    server) and *network* (the score feed needs it)."""
    server = bool(config and config.get('enabled'))
    if not (server or network):
        return {}
    files = dict(NETWORK_FILES)
    if server:
        files.update(SERVER_FILES)
    if system == UPSTART:
        files.update(UPSTART_FILES)
    return files


#: PAD-2513: the remote buttons (tools/cgc_emu/cgc_buttons.c), a library of its own beside the game
BUTTONS_FILES = {'buttons-lib': 'pad_mods/cgc_buttons.so'}
BUTTONS_MARK = b'PAD: remote buttons (PAD-2513)'
BUTTONS_REFUSED = ("Remote buttons can't go on Pulp Fiction yet: its game program is built in a way PAD can't check, so "
                   'PAD leaves its buttons alone.')


def buttons_refusal(root):
    """Why the game in *root* can't have remote buttons, or ''."""
    system = system_of(root)
    return '' if system == INIT else BUTTONS_REFUSED if system == UPSTART else REFUSED


def buttons_files(root):
    return {name: '%s/%s' % (root.rstrip('/'), rel) for name, rel in BUTTONS_FILES.items()}


#: PAD-2815: the house rules' library (tools/cgc_emu/cgc_house.c), on with remote access: the game changes its own settings
HOUSE_FILES = {'house-lib': 'pad_mods/cgc_house.so'}
HOUSE_MARK = b'PAD: house rules (PAD-2815)'
#: where it takes a change, and where it says about once a second how the game stands
HOUSE_ASK, HOUSE_STATE = '/dev/pad-house', '/dev/pad-house.state'


def house_files(root):
    return {name: '%s/%s' % (root.rstrip('/'), rel) for name, rel in HOUSE_FILES.items()}


def read_house(text):
    """What the library says (:data:`HOUSE_STATE`), with ``up <seconds>`` (the machine's own uptime) on a line before it:
    ``{'idle', 'number', 'result', 'values': {setting: (now, lowest, highest)}}``, or None when it says nothing now."""
    lines = [ln.split() for ln in text.splitlines()]
    up = next((float(ln[1]) for ln in lines if len(ln) == 2 and ln[0] == 'up'), None)
    head = next((ln for ln in lines if ln[:2] == ['pad-house', '1'] and len(ln) == 6), None)
    if head is None or up is None or abs(up - int(head[2]) / 100) > 10:     # the game is not running
        return None
    values = {ln[0]: tuple(int(n) for n in ln[1:]) for ln in lines[lines.index(head) + 1:]
              if len(ln) == 4 and all(n.isdigit() for n in ln[1:])}
    return dict(idle=head[3] == '1', number=int(head[4]), result=int(head[5]), values=values)


#: the shell whose answer :func:`read_house` reads
HOUSE_LOOK = 'echo "up $(cut -d" " -f1 /proc/uptime)"; cat %s 2>/dev/null; true' % HOUSE_STATE


#: The score feed (tools/cgc_emu/cgc_feed.c), beside the game: the library its start script loads, and its settings
FEED_FILES = {'feed-lib': 'pad_mods/cgc_feed.so', 'feed-cfg': 'pad_mods/scorefeed.cfg'}
FEED_MARK = b'PAD: score feed (PAD-2383)'


def feed_files(root):
    return {name: '%s/%s' % (root.rstrip('/'), rel) for name, rel in FEED_FILES.items()}


def _hook_library(text, on, root, lib, mark, what):
    """The script that starts the game (bytes, :func:`start_path`) with the line that loads the library *lib* in before
    the line that starts the game, or with it taken out."""
    lines = [ln for ln in text.splitlines(True) if mark not in ln]
    if not on:
        return b''.join(lines)
    at = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith(b'nice ')
               and (b'$BIN_NAME' in ln or b'$binary_name' in ln)), None)
    if at is None:
        raise ExtrasError("This game's start-up script (%s) does not start the game the way PAD knows, so %s "
                          "can't go on it." % (start_path(root), what))
    lib = lib.encode()
    line = b'[ -f %s ] && export LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD }%s"   # %s\n' % (lib, lib, mark)
    return b''.join(lines[:at] + [line] + lines[at:])


def hook_start(text, on, root):
    """The start script with the score feed's library loaded, or not."""
    return _hook_library(text, on, root, feed_files(root)['feed-lib'], FEED_MARK, 'the score feed')


def hook_buttons(text, on, root):
    """The start script with the remote buttons' library loaded, or not."""
    return _hook_library(text, on, root, buttons_files(root)['buttons-lib'], BUTTONS_MARK, 'remote buttons')


def hook_house(text, on, root):
    """The start script with the house rules' library loaded, or not."""
    return _hook_library(text, on, root, house_files(root)['house-lib'], HOUSE_MARK, 'house rules')


#: Custom modes on Pulp Fiction (PAD-2516): the library Write builds, and the mark the other titles' scripts carry
MODES_LIB = 'pad_rules.so'
MODES_MARK = b'PAD: custom modes (PAD-2162)'


def hook_modes(text, on, root):
    """The start script with the custom modes' library loaded, or not."""
    return _hook_library(text, on, root, '%s/%s' % (root.rstrip('/'), MODES_LIB), MODES_MARK, 'custom modes')


def every_file(system):
    """Every file of PAD's a system of this kind can carry."""
    return dict(FILES, **(UPSTART_FILES if system == UPSTART else {}))


def payload_bytes(name, config, game_key, root):
    """The exact bytes one file gets (text with LF line ends, whatever the host)."""
    if name == 'authorized_keys':
        return config['public_keys'].replace('\r\n', '\n').encode('utf-8')
    text = {'boot': BOOT_TEXT, 'job': JOB_TEXT, 'stock-off': STOCK_OFF_TEXT, 
            'game': '%s\n%s\n' % (game_key, start_path(root))}.get(name)
    if text is not None:
        return text.encode('ascii')
    if name == 'sshd':
        return start_script()
    data = (RESOURCES / ARCH / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != HASHES[name]:
        raise ExtrasError('The bundled remote access payload is missing or has an unexpected hash.')
    return data


def mode_of(name):
    return 0o600 if name == 'authorized_keys' else 0o644 if name in ('game', 'job', 'stock-off', 'feed-cfg') else 0o755


def write_commands(staged, dest, mode, uid, gid):
    """The ``debugfs -w`` commands that put the file *staged* at *dest*, in place of what is there."""
    return ['rm %s' % dest, 'write "%s" %s' % (staged, dest),
            'set_inode_field %s mode 0%o' % (dest, stat.S_IFREG | mode),
            'set_inode_field %s uid %d' % (dest, uid), 'set_inode_field %s gid %d' % (dest, gid)]


def debugfs_commands(files, staged, gone):
    """The ``debugfs -w`` commands that leave exactly *files* (:func:`wanted`) of PAD's on the system.

    *staged*: ``{name: path of the file's bytes where debugfs runs}``.  Everything in *gone* (:func:`every_file`)
    is taken off first, so turning it off, or on twice, ends the same way as the first time.  (The ``/root/.ssh`` folder
    stays when remote access goes off; it is the root user's own.)"""
    lines = ['rm %s' % dest for dest in gone.values()]
    if not files:
        return lines
    server = 'sshd' in files
    beside = [files[n].rpartition('/')[0] for n in ('feed-lib', 'buttons-lib', 'house-lib') if n in files]
    if set(files) - set(FEED_FILES) - set(BUTTONS_FILES) - set(HOUSE_FILES):
        lines += ['mkdir %s' % d for d in DIRS if server or d not in (SSH_DIR, '/usr/libexec', '/usr/local/bin')]
    lines += ['mkdir %s' % d for d in dict.fromkeys(beside)]
    for name, dest in files.items():
        lines += write_commands(staged[name], dest, mode_of(name), 0, 0)
    if server:
        lines.append('set_inode_field %s mode 0%o' % (SSH_DIR, stat.S_IFDIR | 0o700))
        lines.append('set_inode_field %s uid 0' % SSH_DIR)
        lines.append('set_inode_field %s gid 0' % SSH_DIR)
    return lines


# --- reading an image back ------------------------------------------------------------------------------------

def _game_partition(f, path):
    """``(Ext4Reader over the game partition, the game folder on it)`` of the CGC image *path*, open as *f*, or
    None for an image that is not one."""
    from ..plugins.cgc import mapped_edit
    from ..plugins.cgc.formats import _ext4_lookup, find_card_layout
    from ..plugins.cgc.games import GAME_DB, asset_subtrees
    from ..plugins.stern.ext4 import Ext4Error, Ext4Reader
    try:
        layout = find_card_layout(path)
        if layout['kind'] == 'unknown':
            return None
        p = layout['part']
        if layout['kind'] == 'direct':
            return Ext4Reader(f, p['start_bytes'], p['size_bytes']), layout['root']
        outer_part = mapped_edit.whole(f, os.path.getsize(path)).part(p['start_bytes'], p['size_bytes'])
        outer = Ext4Reader(outer_part, 0, outer_part.size)
        node = outer.read_inode(_ext4_lookup(outer, layout['emmc_path']))
        pieces = []
        for at, off, n in outer.mapped_ranges(node):
            for disk, length in outer_part.pieces(off, n):
                pieces.append((at, disk, length))
                at += length
        emmc = mapped_edit.MappedFile(f, pieces, node['size'])
        mbr = emmc.read_at(446, 64)
        for i in range(4):
            kind = mbr[i * 16 + 4]
            start, count = struct.unpack('<II', mbr[i * 16 + 8:i * 16 + 16])
            if kind == 0x83 and count:
                inner = emmc.part(start * 512, count * 512)
                r = Ext4Reader(inner, 0, inner.size)
                for info in GAME_DB.values():
                    for sub in asset_subtrees(info):
                        if _ext4_lookup(r, '%s/%s' % (sub, info['data_dir'])):
                            return r, sub
                return None
    except (Ext4Error, OSError, ValueError, KeyError, TypeError, struct.error, mapped_edit.Unsupported):
        pass
    return None


def read_image(path):
    """What remote access the Chicago Gaming image *path* carries, or None when it is not one of their images."""
    from .ssh_card import _node, _read
    with open(path, 'rb') as f:
        found = _game_partition(f, path)
        if found is None:
            return None
        r, root = found
        info = dict(platform=PLATFORM, supported=True, reason='', enabled=False, public_keys='', managed=False,
                    network=False, buttons=False, buttons_reason=buttons_refusal(root))
        system = system_of(root)
        if system is None:
            return dict(info, supported=False, reason=REFUSED, refused=True)
        hooked = (BOOT.encode() in _read(r, init_path(root)) if system == INIT
                  else _node(r, UPSTART_FILES['job']) is not None)
        network = hooked and _node(r, BOOT) is not None
        server = network and _node(r, SERVER_FILES['sshd']) is not None
        info.update(network=network, enabled=server, managed=network)
        if not info['buttons_reason']:
            info['buttons'] = (_node(r, buttons_files(root)['buttons-lib']) is not None
                               and BUTTONS_MARK in _read(r, start_path(root)))
        if server:
            info['public_keys'] = _read(r, SERVER_FILES['authorized_keys']).decode('utf-8', 'replace')
        return info
