"""Looking after a machine over remote access: its logs, its status, its settings and scores, and a restart
(PAD-1467).

David, asked what else remote access is good for: "I think grabbing logs from the machine would be very useful.
what else?" and, to the list that followed, "make all of these".

Everything here goes through a connected ``remote_send`` machine (the encrypted connection the app's key opens),
and everything but :func:`restore_settings`, :func:`restart_game` and :func:`restart_machine` only reads.

- :func:`status`: what runs on it, how long for, its Wi-Fi band and signal, the room on its card, and which PAD
  options its card carries.
- :func:`grab_logs`: the system's log, the kernel's, PAD's mode log and the connectivity logs, with a status report,
  as one zip.  No password is in it: ``wpa_supplicant.conf`` is never read.
- :func:`backup_settings` / :func:`restore_settings`: ``/data/nv``, where the game keeps its adjustments, audits and
  high scores (a card written whole loses them).  A restore holds the game, swaps the folder (the one it replaces
  is kept beside it as ``nv.pad-old``), checks every file, and starts the game again.
- :func:`mode_log_tail`: the end of PAD's mode log, for following it while a game is played.

PAD-1587: a Jersey Jack Pinball machine (an x86-64 PC running Ubuntu) gets the same, from its own places: the game's
logs in ``/jjpe/temp``, the system's (syslog, kern.log, Xorg, the systemd journal), and ``/jjpe/perm`` (where the
game keeps its adjustments, audits and high scores, in ``vf``).  ``/jjpe/perm`` is a partition of its own, so a
restore empties it and fills it again, the contents it replaces kept as ``/var/lib/pad/perm.pad-old.tar``.

A copy of the whole card was built and taken out again (David: "takes far too long"): the machine reads its card
at 3.5 to 6 MB a second, so 16 GB held the game for over an hour, and the settings backup is what is worth keeping.
"""
import hashlib
import io
import json
import re
import tarfile
import time
import zipfile

from . import machine_screen, maker_machines, remote_send
from .maker_machines import AP_CONFIG, PB_GAMEDIR

SETTINGS_DIR = '/data/nv'
MODE_LOG = '/dump/mode.log'
LOG_CAP = 8 << 20
#: log files: taken when they are there, the last :data:`LOG_CAP` bytes of each
#: PAD-1786: the mode runtime's record of every switch edge of the last games (the Emulate tab replays them),
#: what the card is (the build PAD wrote, the multi-boot card's list) and the modes' saved progress
INPUT_TRACE = '/dump/pad_input_trace'
#: PAD-1808: the runtime's copy of the NVRAM chip (the Guided Setup mark, the cabinet's identity), for the replay's boot
NVRAM_COPY = '/dump/pad_nvram'
#: PAD-1789: the health numbers PAD's mode runtime samples on the machine (MODE_SDK.md "Health numbers")
HEALTH_NOW = '/run/pad-health.now'
HEALTH_RING = ('/dump/pad_health', '/dump/pad_health.1')
#: PAD-1788: the mode log's older parts (it rotates at 4 MB) and the game's crash records, starts and hangs
CRASH_DIR = '/dump/pad_crashes'
#: PAD-1787: the flight recorder's status and the ask to write what it holds; its files are the game history
#: (PAD-1790, /dump/pad_history, core/machine_history.py), which grab_logs takes by span. The two old files are
#: there only on a card whose recorder is older than the history.
FLIGHT = ('/dump/pad_flight.1', '/dump/pad_flight', '/run/pad-rec.now')
FLIGHT_FLUSH = ('{ [ -f /usr/local/bin/pad-rec.so ] || [ -f /games/pad/padmode/pad-rec.so ]; } && touch /run/pad-rec.flush && '
                'for i in 1 2 3; do sleep 1; [ -e /run/pad-rec.flush ] || break; done; '
                'rm -f /run/pad-rec.flush; true')
LOG_LIST = ('for f in /var/log/messages /var/log/dmesg /var/log/boot %s %s.1 %s.2 %s.3 %s/* %s %s.1 %s %s %s %s '
            '/dump/pad_saved_progress /usr/local/codeselect/build.json /usr/local/codeselect/trees.json '
            '/data/padselect.log /data/padselect.log.1 $(find /dump/log -type f 2>/dev/null); do [ -f "$f" ] && echo "$(wc -c < "$f") $f"; done'
            % (MODE_LOG, MODE_LOG, MODE_LOG, MODE_LOG, CRASH_DIR, INPUT_TRACE, INPUT_TRACE, NVRAM_COPY,
               ' '.join(HEALTH_RING), HEALTH_NOW, ' '.join(FLIGHT)))
#: PAD-1786: the installed modes (Spike 3's in /games/pad/padmode, PAD-1804), file by file, so a replay can tell whether the emulator runs the same ones
PADMODE_LIST = ('{ cd /usr/local/padmode 2>/dev/null || cd /games/pad/padmode 2>/dev/null; } && find . -type f | sort | while read -r f; do '
                'echo "$(wc -c < "$f") $(md5sum < "$f" | cut -c1-32) $f"; done')
#: PAD-1818: a card whose flight recorder sees none of the machine's boards. The mode runtime of PAD v1.694.7 to
#: v1.696.x re-points the game's open/read/write/close (the NVRAM chip copy, PAD-1808: its string /dump/pad_nvram.new)
#: and hands them on past the recorder, which then never sees the node bus; v1.697.0's runtime hands them to the
#: recorder (PAD-1802: its string pad_rec_counts). Only writing the card again replaces the runtime. tr first: the
#: machine's busybox grep stops reading a line at a NUL byte, so it would miss strings in the binary.
REC_BLIND = ('m=/usr/local/padmode/mode.so; [ -f /usr/local/bin/pad-rec.so ] && [ -f $m ] && '
             r'tr "\000" "\n" < $m | grep -q -F /dump/pad_nvram.new && '
             r'! tr "\000" "\n" < $m | grep -q -F pad_rec_counts && echo "pad recorder-blind yes"')
REC_BLIND_SAID = ("Blind: it sees none of the machine's switches, coils or boards. The modes on this "
                  "card were written by a PAD older than 1.697. Write the card again to fix it.")
#: one report of the machine's state; each "== name" line starts a section
REPORT = r'''
echo "== when"; date; uptime
echo "== versions"; readlink /games/game; cat /usr/local/spike/VERSION.txt 2>/dev/null; uname -r; cat /etc/hostname 2>/dev/null
echo "== card"; df -k / /games /data /dump 2>/dev/null
echo "== memory"; cat /proc/meminfo | sed -n 1,5p
echo "== processes"; ps 2>/dev/null | grep -v " \[" | cut -c1-120
echo "== network"; ifconfig 2>/dev/null | grep -E "^[a-z]|inet addr|RX bytes"
echo "== wifi"; wpa_cli -i wlan0 status 2>/dev/null | grep -E "^(wpa_state|freq|ssid|bssid|key_mgmt|ip_address)="; wpa_cli -i wlan0 signal_poll 2>/dev/null
echo "== adapter"; for d in /sys/bus/usb/devices/*; do [ -e $d/idVendor ] && echo "$(cat $d/idVendor):$(cat $d/idProduct) $(cat $d/product 2>/dev/null)"; done
echo "== pad"; ls -la /usr/local/padmode /games/pad/padmode /usr/local/bin/pad-* /etc/wpa_supplicant/driver.wlan0 2>/dev/null; cat /etc/wpa_supplicant/driver.wlan0 2>/dev/null; cat /run/pad-buttons.state 2>/dev/null
''' + REC_BLIND + r'''
echo "== game"; ls -la /games/ 2>/dev/null
echo "== game restarts"; ls -la /tmp/game_restarts 2>/dev/null
echo "== kernel log now"; dmesg 2>/dev/null | tail -n 200
'''
STATUS = r'''
echo "game $(readlink /games/game)"
echo "system $(cat /usr/local/spike/VERSION.txt 2>/dev/null)"
read u _ < /proc/uptime; echo "up ${u%%.*}"
wpa_cli -i wlan0 status 2>/dev/null | grep -E "^(wpa_state|freq|ssid|ip_address)=" | sed "s/^/wifi /"
wpa_cli -i wlan0 signal_poll 2>/dev/null | grep -E "^(RSSI|LINKSPEED)=" | sed "s/^/wifi /"
df -k /games /dump 2>/dev/null | awk 'NR>1 && NF>=6 {print "disk " $6 " " $4 " " $2}'
[ -f /etc/wpa_supplicant/driver.wlan0 ] && echo "pad wifi-startup $(cat /etc/wpa_supplicant/driver.wlan0)"
[ -x /usr/local/bin/pad-wifi-band ] && echo "pad wifi-5ghz yes"
[ -f /usr/local/bin/pad-buttons.so ] && echo "pad buttons yes"
{ [ -f /usr/local/padmode/mode.so ] || [ -f /games/pad/padmode/mode.so ]; } && echo "pad modes yes"
''' + REC_BLIND + r'''
[ -f /usr/local/spikebt/enabled ] && echo "pad bluetooth $(cat /usr/local/spikebt/pad-release 2>/dev/null)"
[ -e /dump/spikebt/disabled ] && echo "pad bluetooth-off yes"
if [ -f /dump/pad_crashes/counts ]; then
  sed "s/^/crashes count /" /dump/pad_crashes/counts
  n=$(ls -t /dump/pad_crashes/crash-*.txt 2>/dev/null | head -n 1)
  [ -n "$n" ] && grep -E "^(time|summary): " "$n" | sed "s/^/crashes newest /"
  tail -n 1 /dump/pad_crashes/starts.log 2>/dev/null | sed "s/^/crashes start /"
fi
[ -f /run/pad-health.now ] && sed "s/^/health /" /run/pad-health.now
[ -f /run/pad-rec.now ] && sed "s/^/rec /" /run/pad-rec.now
'''

#: PAD-1587: a JJP machine's own logs (its jjpe/gen1/scripts/dumplogs.sh collects the same for JJP's support)
#: PAD-1805: /jjpe/temp/pad_input_trace.log(.1) is the mode runtime's record of every switch edge of the last
#: games (the Emulate JJP tab replays them); padmodes/build.json says which game version the mode card is for
JJP_LOG_LIST = ('for f in /jjpe/temp/*.log* /var/log/syslog /var/log/syslog.1 /var/log/kern.log '
                '/var/log/Xorg.0.log /var/log/dmesg /jjpe/gen1/padmodes/build.json /jjpe/gen1/padmodes/version.txt; do '
                '[ -f "$f" ] && echo "$(wc -c < "$f") $f"; done')
#: PAD-1805: PAD's mode files on a JJP machine, as PADMODE_LIST on a Stern
JJP_PADMODE_LIST = ('cd /jjpe/gen1/padmodes 2>/dev/null && find . -type f | sort | while read -r f; do '
                    'echo "$(wc -c < "$f") $(md5sum < "$f" | cut -c1-32) $f"; done')
JJP_GAME = '. /jjpe/gen1/setenv.sh >/dev/null 2>&1; echo "$GAMENAME"'
JJP_REPORT = r'''
echo "== when"; date; uptime
echo "== versions"; . /jjpe/gen1/setenv.sh >/dev/null 2>&1; echo "game $GAMENAME"; grep PRETTY_NAME /etc/os-release; uname -r; cat /etc/hostname 2>/dev/null
echo "== disk"; df -k / /jjpe/perm /jjpe/temp 2>/dev/null
echo "== memory"; sed -n 1,5p /proc/meminfo
echo "== processes"; ps -eo pid,etime,rss,args 2>/dev/null | grep -v " \[" | cut -c1-140
echo "== network"; ip -br addr 2>/dev/null; ip route 2>/dev/null | head -5
echo "== wifi"; nmcli -t -f ACTIVE,SSID,FREQ,SIGNAL,RATE dev wifi 2>/dev/null | grep "^yes"
echo "== usb"; lsusb 2>/dev/null
echo "== pad"; ls -la /usr/local/bin/dropbear /usr/local/sbin/pad-sshd /etc/systemd/system/pad-sshd.service /var/lib/pad/send 2>/dev/null
echo "== game"; ls -la /jjpe/gen1 /jjpe/perm 2>/dev/null
echo "== kernel log now"; dmesg 2>/dev/null | tail -n 200
'''
JJP_STATUS = r'''
. /jjpe/gen1/setenv.sh >/dev/null 2>&1; echo "game $GAMENAME"
echo "system $(. /etc/os-release 2>/dev/null; echo "$PRETTY_NAME")"
read u _ < /proc/uptime; echo "up ${u%%.*}"
nmcli -t -f ACTIVE,SSID,FREQ,SIGNAL dev wifi 2>/dev/null | grep "^yes:" | head -1 | sed "s/^/nm /"
d=$(ip route 2>/dev/null | awk '/^default/ {print $5; exit}'); [ -n "$d" ] && echo "net $d $(ip -4 -br addr show "$d" 2>/dev/null | awk '{print $3}')"
df -k / /jjpe/perm /jjpe/temp 2>/dev/null | awk 'NR>1 && NF>=6 {print "disk " $6 " " $4 " " $2}'
[ -L /etc/systemd/system/multi-user.target.wants/pad-sshd.service ] && echo "pad remote yes"
[ -f /var/lib/pad/send/ledger.json ] && echo "pad send yes"
v=$(head -n 1 /jjpe/gen1/padmodes/version.txt 2>/dev/null); [ -d /jjpe/gen1/padmodes ] && echo "jjpmodes ${v:-?}"
[ -e /jjpe/perm/padmodes.off ] && echo "jjpmodesoff yes"
[ -r /jjpe/gen1/scripts/padkeyclient.sh ] && echo "keyclient $(pgrep -f 'padkeyclient/[p]adkeyclient.py' >/dev/null && echo running || echo stopped) $(tail -n 1 /jjpe/temp/padkeyclient.log 2>/dev/null | cut -c1-160)"
'''

#: PAD-2157: a Pinball Brothers machine (Alien, Queen, ABBA): Buildroot and BusyBox, the game in /game/<title> started
#: by /etc/init.d/S02pinprog (pinprog, the rules, logs to /mnt/log, a partition of its own) and S11vidprog (vidprog,
#: the display); its settings, audits and high scores are in the game folder's nvram/
PB_LOG_LIST = (PB_GAMEDIR + '; for f in /mnt/log/*.log* /var/log/messages /var/log/messages.0 /var/log/vidprog.log '
               '/var/log/Xorg.0.log /etc/pinball.conf "$G"/pad/vm/padvm.log "$G"/pad/vm/pad_input_trace* '
               '$(find "$G"/pad/vm/pad_game_settings -type f 2>/dev/null); do [ -f "$f" ] && echo "$(wc -c < "$f") $f"; done')
PB_REPORT = PB_GAMEDIR + r'''
echo "== when"; date; uptime
echo "== versions"; echo "game $(basename "$G")"; grep PRETTY_NAME /etc/os-release; uname -r; cat /etc/hostname 2>/dev/null; cat /etc/pinball.conf 2>/dev/null
echo "== disk"; df -k / /mnt/log 2>/dev/null
echo "== memory"; sed -n 1,5p /proc/meminfo
echo "== processes"; ps -o pid,time,rss,args 2>/dev/null | grep -v " \[" | cut -c1-140
echo "== network"; ip addr 2>/dev/null; ip route 2>/dev/null | head -5
echo "== wifi"; iw dev 2>/dev/null | grep -E "Interface|ssid|channel"
echo "== usb"; lsusb 2>/dev/null
echo "== pad"; ls -la /usr/local/bin/dropbear /usr/local/sbin/pad-sshd /etc/init.d/S49padsshd /var/lib/pad/send /var/lib/pad/stock 2>/dev/null
echo "== game"; ls -la "$G" "$G/nvram" 2>/dev/null
echo "== kernel log now"; dmesg 2>/dev/null | tail -n 200
'''
PB_STATUS = PB_GAMEDIR + r'''
echo "game $(basename "$G")"
echo "system $(. /etc/os-release 2>/dev/null; echo "$PRETTY_NAME")"
read u _ < /proc/uptime; echo "up ${u%%.*}"
d=$(ip route 2>/dev/null | awk '/^default/ {print $5; exit}'); [ -n "$d" ] && echo "net $d $(ip -4 addr show "$d" 2>/dev/null | awk '/inet / {print $2; exit}')"
df -k / /mnt/log 2>/dev/null | awk 'NR>1 && NF>=6 {print "disk " $6 " " $4 " " $2}'
[ -f /etc/init.d/S49padsshd ] && grep -q pad-sshd /etc/init.d/S49padsshd && [ -x /usr/local/sbin/pad-sshd ] && echo "pad remote yes"
[ -f /var/lib/pad/send/ledger.json ] && echo "pad send yes"
'''
PB_README = ('Logs from a Pinball Brothers machine, collected by Pinball Asset Decryptor over remote access.\n\n'
             'report.txt          the machine at that moment: versions, disk space, processes, network\n'
             'mnt/log/*.log       the game\'s own logs (pinprog.log is what the rules program prints)\n'
             'var/log/...         the system log and the display program\'s log\n'
             'game/.../pad/vm/    the last games PAD\'s modes recorded (pad_input_trace), for a replay on the emulator\n'
             'dmesg.txt           the kernel log since the machine was switched on\n'
             'nvram.tar           the game\'s settings, audits and high scores (the game folder\'s nvram)\n\n'
             'It names your network and the machine\'s addresses. It holds no password.\n'
             'Of a long log only the last %d MB is kept.\n' % (LOG_CAP >> 20))

#: PAD-2157: a Barrels of Fun machine (Arch Linux, systemd): the game program in ~pinball/craze, started by the
#: console login's profile; its settings, audits and high scores are in Godot's user folder (app_userdata/<program>)
BOF_GAME = maker_machines.GAME_SH['bof']
BOF_USER = '/home/pinball/.local/share/godot'
BOF_LOG_LIST = ('for f in ' + BOF_USER + '/app_userdata/*/logs/*.log ' + BOF_USER + '/app_userdata/*/pad/pad_modes.log '
                + BOF_USER + '/app_userdata/*/pad/pad_input_trace* '
                '$(find ' + BOF_USER + '/app_userdata/*/pad/pad_game_settings -type f 2>/dev/null) '
                '/home/pinball/log.txt /home/pinball/craze/nohup.out; do [ -f "$f" ] && echo "$(wc -c < "$f") $f"; done')
BOF_REPORT = r'''
echo "== when"; date; uptime
echo "== versions"; echo "game $(''' + BOF_GAME + r''')"; grep PRETTY_NAME /etc/os-release; uname -r; cat /etc/hostname 2>/dev/null
echo "== disk"; df -k / 2>/dev/null; grep " / " /proc/mounts
echo "== memory"; sed -n 1,5p /proc/meminfo
echo "== processes"; ps -eo pid,time,rss,args 2>/dev/null | grep -v " \[" | cut -c1-140
echo "== network"; ip addr 2>/dev/null; ip route 2>/dev/null | head -5
echo "== wifi"; iw dev 2>/dev/null | grep -E "Interface|ssid|channel"
echo "== usb"; lsusb 2>/dev/null
echo "== pad"; ls -la /usr/local/bin/dropbear /usr/local/sbin/pad-sshd /home/pinball/extracted/decrypt/padssh /var/lib/pad/send 2>/dev/null
echo "== game"; ls -la /home/pinball/craze 2>/dev/null; ls -la ''' + BOF_USER + r'''/app_userdata/* 2>/dev/null
echo "== system log now"; journalctl -b --no-pager 2>/dev/null | tail -n 200
'''
BOF_STATUS = r'''
echo "game $(''' + BOF_GAME + r''')"
echo "system $(. /etc/os-release 2>/dev/null; echo "$PRETTY_NAME")"
read u _ < /proc/uptime; echo "up ${u%%.*}"
d=$(ip route 2>/dev/null | awk '/^default/ {print $5; exit}'); [ -n "$d" ] && echo "net $d $(ip -4 addr show "$d" 2>/dev/null | awk '/inet / {print $2; exit}')"
df -k / 2>/dev/null | awk 'NR>1 && NF>=6 {print "disk " $6 " " $4 " " $2}'
[ -x /usr/local/sbin/pad-sshd ] && grep -q pad_startgame /home/pinball/.bash_profile 2>/dev/null && echo "pad remote yes"
[ -f /var/lib/pad/send/ledger.json ] && echo "pad send yes"
'''
BOF_README = ('Logs from a Barrels of Fun machine, collected by Pinball Asset Decryptor over remote access.\n\n'
              'report.txt          the machine at that moment: versions, disk space, processes, network\n'
              'home/pinball/...    the game\'s own logs, and the last games PAD\'s modes recorded (pad_input_trace), for a\n'
              '                    replay on the Emulate tab\n'
              'journal.txt         the system log since the machine was switched on\n'
              'app_userdata.tar    the game\'s settings, audits and high scores\n\n'
              'It names your network and the machine\'s addresses. It holds no password.\n'
              'Of a long log only the last %d MB is kept.\n' % (LOG_CAP >> 20))


class CareError(Exception):
    """Why it could not be done, in words for the user."""


def _text(answer):
    return answer[1] if isinstance(answer, tuple) else answer


def _sh(machine, script, timeout=60):
    return _text(machine.sh(script, timeout=timeout, check=False)) or ''


def kind(machine):
    """PAD-1587: ``'jjp'`` for a Jersey Jack Pinball machine, ``'pb'`` / ``'bof'`` for a Pinball Brothers or
    Barrels of Fun one (PAD-2157),
    ``'stern'`` otherwise (asked once a connection; core/maker_machines.py)."""
    got = getattr(machine, '_care_kind', None)
    if got is None:
        out = (_sh(machine, maker_machines.kind_script(), 20).strip().splitlines() or ['stern'])[-1].strip()
        got = out if out in maker_machines.DETECT else 'stern'
        try:
            machine._care_kind = got
        except AttributeError:
            pass
    return got


#: the game /games/game runs; PAD-2798: with custom modes a Spike 3 card's link is PAD's own start script, which
#: reads the game it starts from game.target
GAME_LINK = ('readlink /games/game | { read -r g; case "$g" in pad/padmode/*) '
             '[ ! -f /games/pad/padmode/game.target ] || g=$(head -n 1 /games/pad/padmode/game.target);; esac; echo "$g"; }')


def game_on(machine):
    """The game the machine runs."""
    k = kind(machine)
    if k != 'stern':           # parity: dispatch, each maker names its game its own way
        return _sh(machine, maker_machines.GAME_SH[k], 20).strip()
    return _sh(machine, GAME_LINK, 20).strip().split('/')[0]


def _human(n):
    n = float(n)
    for unit in ('bytes', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return ('%d %s' % (n, unit)) if unit == 'bytes' else ('%.1f %s' % (n, unit))
        n /= 1024


def _duration(seconds):
    seconds = int(seconds)
    d, h, m = seconds // 86400, seconds % 86400 // 3600, seconds % 3600 // 60
    if d:
        return '%d day%s %d h' % (d, '' if d == 1 else 's', h)
    return '%d h %d min' % (h, m) if h else '%d min' % m


#: where each disk the status names is, in words
_DISKS = {'/games': 'Room on the card, games', '/dump': 'Room on the card, logs',
          '/var/volatile/multi': 'Room on the card, games',     # a multi-boot card: where its games are mounted
          '/': 'Room on the disk, system', '/jjpe/perm': 'Room on the disk, settings',
          '/jjpe/temp': 'Room on the disk, logs', '/mnt/log': 'Room on the disk, logs'}


def _bluetooth_installed():
    """The Bluetooth headphones release installed on this computer ('' when none).  Never raises."""
    try:
        from . import bluetooth_card, card_plugins
        rec = card_plugins.installed(bluetooth_card.PLUGIN)
        return rec['tag'] if rec else ''
    except Exception:                                       # noqa: BLE001 - a note on a status page only
        return ''


def _since(epoch, now):
    """'since Tuesday' within the week, 'since today', else 'since 1 Dec'."""
    t, n = time.localtime(epoch), time.localtime(now)
    days = (time.mktime(n[:3] + (0, 0, 0, 0, 0, -1)) - time.mktime(t[:3] + (0, 0, 0, 0, 0, -1))) / 86400
    if 0 <= days < 0.5:
        return 'since today'
    if 0 <= days < 6.5:
        return time.strftime('since %A', t)
    return 'since %d %s' % (t.tm_mday, time.strftime('%b', t))


def _ago(epoch, now):
    s = int(now - epoch)
    if s < 0:
        return ''
    if s < 3600:
        return '%d min ago' % max(1, s // 60)
    if s < 86400:
        return '%d h ago' % (s // 3600)
    return '%d day%s ago' % (s // 86400, '' if s < 172800 else 's')


def _crash_rows(counts, newest, last_start, now):
    """PAD-1788: the game's crashes, starts and hangs, from the card's /dump/pad_crashes (PAD's flight recorder keeps
    them, PAD-1787). Nothing when the card has no records."""
    def num(k):
        v = counts.get(k, '')
        return int(v) if v.isdigit() else 0
    if 'starts' not in counts:
        return []
    since = _since(num('since'), now) if num('since') else ''
    rows = []
    n = num('crashes')
    if n:
        said = '%d %s' % (n, since)
        if newest.get('summary'):
            t = newest.get('time', '')
            ago = _ago(int(t), now) if t.isdigit() else ''
            said += '. The newest%s: %s' % (', ' + ago if ago else '', newest['summary'])
        rows.append(('Game crashes', said))
    else:
        rows.append(('Game crashes', 'None %s' % since))
    said = '%d %s' % (num('starts'), since)
    if num('reboots'):
        said += ', %d of them after the machine was switched on' % num('reboots')
    m = re.match(r'.*? start \d+: (.*?)(?: \(time \d+\))?$', last_start)
    if m:
        said += '. The last one: %s' % m.group(1)
    rows.append(('Game starts', said))
    if num('hangs'):
        rows.append(('Game hangs', '%d %s: the game stopped for 5 s or more without crashing' % (num('hangs'), since)))
    return rows


def parse_status(text, bluetooth_installed='', now=None):
    """``[(what, value), ...]`` for the Network tab, from :data:`STATUS`'s (or :data:`JJP_STATUS`'s) answer.
    A value is a sentence, or a list of short lines the page shows as bullets (what PAD put on the card)."""
    got, wifi, disks, pad, health, rec = {}, {}, [], [], [], {}
    counts, newest, last_start = {}, {}, ""
    for line in (text or '').splitlines():
        a = line.split(None, 1)
        if len(a) < 2:
            continue
        key, rest = a[0], a[1].strip()
        if key in ('game', 'system', 'up', 'net'):
            got[key] = rest
        elif key == 'wifi' and '=' in rest:
            k, v = rest.split('=', 1)
            wifi[k] = v
        elif key == 'nm':
            # PAD-1587: NetworkManager's active Wi-Fi (JJP): yes:SSID:FREQ:SIGNAL
            f = rest.split(':')
            if len(f) >= 4:
                wifi.update(wpa_state='COMPLETED', ssid=f[1], freq=re.sub(r'\D', '', f[2]), signal_pct=f[3])
        elif key == 'disk':
            b = rest.split()
            if len(b) == 3 and b[1].isdigit() and b[2].isdigit():
                disks.append((b[0], int(b[1]) * 1024, int(b[2]) * 1024))
        elif key == 'pad':
            pad.append(rest)
        elif key in ('jjpmodes', 'jjpmodesoff', 'keyclient'):     # PAD-1997
            got[key] = rest.strip()
        elif key == 'crashes':
            b = rest.split(None, 1)
            if len(b) == 2 and b[0] == 'count':
                c = b[1].split()
                if len(c) == 2:
                    counts[c[0]] = c[1]
            elif len(b) == 2 and b[0] == 'newest' and ': ' in b[1]:
                k, v = b[1].split(': ', 1)
                newest[k] = v.strip()
            elif len(b) == 2 and b[0] == 'start':
                last_start = b[1]
        elif key == 'health':
            health.append(rest)
        elif key == 'rec':
            b = rest.split(None, 1)
            if len(b) == 2:
                rec[b[0]] = b[1].strip()
    rows = []
    game = got.get('game', '').split('/')[0]
    if game:
        rows.append(('Game on the card', game))
    if got.get('system'):
        rows.append(('System', got['system']))
    if got.get('up', '').isdigit():
        rows.append(('Switched on for', _duration(got['up'])))
    if wifi.get('wpa_state') == 'COMPLETED':
        freq = int(wifi['freq']) if wifi.get('freq', '').isdigit() else 0
        band = '5 GHz' if freq >= 5000 else '2.4 GHz' if freq else 'band not reported'
        said = '%s, %s' % (wifi.get('ssid', 'connected'), band)
        if freq:
            said += ' (%d MHz)' % freq
        if wifi.get('RSSI', '').lstrip('-').isdigit():
            said += ', signal %s dBm' % wifi['RSSI']
        elif wifi.get('signal_pct', '').isdigit():
            said += ', signal %s%%' % wifi['signal_pct']
        if wifi.get('LINKSPEED', '').isdigit():
            said += ', link %s Mbit/s' % wifi['LINKSPEED']
        rows.append(('Wi-Fi', said))
    elif wifi:
        rows.append(('Wi-Fi', 'not connected (%s)' % wifi.get('wpa_state', 'unknown')))
    if got.get('net'):
        rows.append(('Network', got['net']))
    if 'jjpmodes' in got:
        # PAD-1997: the line the machine shows under its high scores, so what someone reads out can be matched
        v = got['jjpmodes'] if got['jjpmodes'] not in ('', '?') else 'installed, from before version lines'
        rows.append(('Custom modes', v + (' (switched off)' if 'jjpmodesoff' in got else '')))
    if 'keyclient' in got:
        state, _, last = got['keyclient'].partition(' ')
        rows.append(('Key borrowing', ('borrows its key from the PC with the key server' if state == 'running'
                                       else 'set up, but not running now') + ('. Last: ' + last if last else '')))
    rows += _crash_rows(counts, newest, last_start, time.time() if now is None else now)
    seen = set()
    for mount, free, total in disks:
        if mount in seen:                       # one disk named twice (a folder that is not its own partition)
            continue
        seen.add(mount)
        rows.append((_DISKS.get(mount, 'Room on ' + mount), '%s free of %s' % (_human(free), _human(total))))
    # PAD-1802: the recorder's rows go with the health numbers, before what taking them costs
    sampled, recorded = health_rows(health), recorder_rows(health, rec)
    if any(item.split()[0] == 'recorder-blind' for item in pad):    # PAD-1818: see REC_BLIND
        recorded = [r for r in recorded if r[0] != 'Flight recorder'] + [('Flight recorder', REC_BLIND_SAID)]
    cost = [r for r in sampled if r[0] == 'Taking these numbers']
    rows += [r for r in sampled if r[0] != 'Taking these numbers'] + recorded + cost
    # PAD-1647 (David: "we should bullet point the features we are adding there instead of a sentence structure",
    # and "see at a glance that my bluetooth plugin is installed"): one line a feature, a list the pages bullet.
    # Remote access is always one of them: the status was read over it.
    names = ['Remote access']
    bt_off = any(item.split()[0] == 'bluetooth-off' for item in pad)
    for item in pad:
        key = item.split()[0]
        if key == 'wifi-startup':
            names.append('Reliable Wi-Fi start-up')
        elif key == 'wifi-5ghz':
            names.append('Newer Wi-Fi adapter driver (5 GHz)')
        elif key == 'buttons':
            names.append('Remote buttons')
        elif key == 'modes':
            names.append("PAD's mode runtime")
        elif key == 'send':
            names.append('Files sent from PAD')
        elif key == 'bluetooth':
            tag = item.split()[1] if len(item.split()) == 2 and re.match(r'^v[0-9.]{1,16}$', item.split()[1]) else ''
            late = ''
            if tag and bluetooth_installed:
                # PAD-1678: a machine left on an older release than this computer has says so here too
                from . import bluetooth_card
                if bluetooth_card.needs_update(tag, bluetooth_installed):
                    late = (' (older than the %s on this computer: Put it on the machine now, on the Plugins tab, '
                            'updates it)' % bluetooth_installed)
            names.append('Bluetooth headphones plugin%s%s%s' % (
                ' ' + tag if tag else '', late,
                ' (switched itself off after a game that ended badly; Check it on the machine, on the Plugins '
                'tab, switches it back on)' if bt_off else ''))
    if 'jjpmodes' in got:                       # PAD-1997: the one stick's parts on a JJP
        names.append('Custom modes')
    if 'keyclient' in got:
        names.append('Key borrowing from the PC')
    rows.append(('From PAD on this card', names))
    return rows


def parse_health(lines):
    """PAD-1789: ``(sample, modes)`` from the health file's lines: the machine's ``s`` line as ``{field: text}``,
    and one ``{field: text}`` a mode (its ``name`` the rest of its line). ``({}, [])`` when there is none."""
    sample, modes = {}, []
    for line in lines:
        a = line.split()
        if len(a) < 2 or a[0] not in ('s', 'm'):
            continue
        rest = line.split(None, 2)[2] if len(a) > 2 else ''
        name = ''
        if a[0] == 'm' and ' name=' in ' ' + rest:
            rest, name = (' ' + rest).split(' name=', 1)
        got = {'time': a[1]}
        for word in rest.split():
            if '=' in word:
                k, v = word.split('=', 1)
                got[k] = v
        if a[0] == 's':
            sample = got
        else:
            got['name'] = name.strip()
            modes.append(got)
    return sample, modes


def _num(d, key):
    v = d.get(key, '')
    return int(v) if v.lstrip('-').isdigit() else None


def _ms(us):
    return '%.1f ms' % (us / 1000.0)


def _count(n, one):
    return '%d %s%s' % (n, one, '' if n == 1 else 's')


def _seconds(seconds):
    return '%d min %d s' % divmod(seconds, 60) if seconds >= 60 else '%d s' % seconds


def health_rows(lines):
    """PAD-1789: the Network tab's rows for the machine's latest health sample (``[]`` when the card has none)."""
    sample, modes = parse_health(lines)
    if not sample:
        return []
    rows = []
    cpu, game, load = _num(sample, 'cpu'), _num(sample, 'game'), _num(sample, 'load')
    if cpu is not None:
        said = '%d%% busy' % round(cpu / 10.0)
        if game is not None:
            said += ', the game %d%% of it' % round(game / 10.0)
        if load is not None:
            said += ', load %.2f' % (load / 100.0)
        rows.append(('Processor', said))
    temp = _num(sample, 'temp')
    if temp is not None:
        rows.append(('Processor temperature', '%d °C' % round(temp / 1000.0)))
    avail, rss, rss0 = _num(sample, 'avail'), _num(sample, 'rss'), _num(sample, 'rss0')
    if avail is not None and avail >= 0:
        said = '%s free' % _human(avail * 1024)
        if rss:
            said += ', the game uses %s' % _human(rss * 1024)
            if rss0 and rss > rss0:
                said += ' (%s more than at its first sample)' % _human((rss - rss0) * 1024)
        rows.append(('Memory', said))
    frame = sample.get('frame', '-').split('/')
    if len(frame) == 3 and all(f.isdigit() for f in frame) and int(frame[0]):
        slow = _num(sample, 'slow') or 0
        rows.append(('Display', '%d frames a second, the longest %s. %s since the game started.' % (
            round(1e6 / int(frame[0])), _ms(int(frame[1])),
            '%s over 50 ms' % _count(slow, 'frame') if slow else 'No frame over 50 ms')))
    tick = sample.get('tick', '-').split('/')
    if len(tick) == 3 and all(t.isdigit() for t in tick) and int(tick[2]):
        late = _num(sample, 'late') or 0
        rows.append(('Game tick', '%s on average, the longest %s. %s since the game started.' % (
            _ms(int(tick[0])), _ms(int(tick[1])), _count(late, 'late tick') if late else 'None late')))
    xrun = _num(sample, 'xrun')
    if xrun is not None:
        rows.append(('Sound', '%s since the game started' % (_count(xrun, 'underrun') if xrun else 'No underruns')))
    wr = _num(sample, 'wr')
    if wr is not None:
        rows.append(('Written to the card', '%s since the machine was switched on' % _human(wr * 1024)))
    drops = _num(sample, 'drops') or 0
    if sample.get('wifi', '-') != '-' or drops:
        rows.append(('Wi-Fi drop-outs', '%s since the game started' % (_count(drops, 'drop-out') if drops else 'None')))
    games = _num(sample, 'games')
    if games is not None:
        balls, ballms = _num(sample, 'balls') or 0, _num(sample, 'ballms') or 0
        said = '%s started' % _count(games, 'game')
        if balls:
            said += ', %s played' % _count(balls, 'ball')
            # PAD-1819: a runtime from before it could time a ball at -1 ms, wrapping the machine's 32-bit total, so
            # 3 balls read "23860 min 55 s a ball". A total past 2^31 ms (24 days of play) is that wrap: no average.
            if ballms * balls < 1 << 31:
                said += ', %s a ball on average' % _seconds(ballms // 1000)
        rows.append(('Games since switched on', said))
    costs = []
    for m in modes:
        calls, us, top = _num(m, 'calls') or 0, _num(m, 'us') or 0, _num(m, 'max') or 0
        over, refused, logs, heap = (_num(m, k) or 0 for k in ('over', 'refused', 'logs', 'heap'))
        bits = []
        if calls:
            bits.append('%s a call on average, the longest %s' % (_ms(us / calls), _ms(top)))
        if over:
            bits.append('%s over 2 ms' % _count(over, 'call'))
        if refused:
            bits.append('%s refused' % _count(refused, 'start'))
        if logs:
            bits.append('%s in 10 s' % _count(logs, 'log line'))
        if heap > 0:
            bits.append('keeps %s of memory' % _human(heap))
        if bits:
            costs.append('%s: %s' % (m.get('name') or 'mode', ', '.join(bits)))
    if costs:
        rows.append(("Each mode's cost", costs))
    self_us = _num(sample, 'self')
    if self_us is not None:
        rows.append(('Taking these numbers', 'costs %.2f%% of the processor' % (self_us / 1e5)))
    return rows


def _recorder_numbers(sample, rec):
    """PAD-1802: the flight recorder's totals since the game started, from the health sample's ``s`` line when it
    has them, else from the recorder's own status file (a card with remote access and none of PAD's modes).
    ``None`` when neither has them."""
    def nums(text, n):
        parts = (text or '').split('/')
        return [int(x) for x in parts] if len(parts) == n and all(x.isdigit() for x in parts) else None

    coils = nums(sample.get('coils'), 3)
    if coils:
        faults = nums(sample.get('faults'), 2) or [0, 0]
        lost = nums(sample.get('rec'), 4) or [0, 0, 0, 0]
        top = sample.get('coil', '-')
        edges = _num(sample, 'edges')
        return {'fires': coils[0], 'rules': coils[1], 'top': '' if top == '-' else top, 'edges': edges,
                'faults': faults[0], 'retries': faults[1], 'lost_bytes': lost[0], 'dropped': lost[1]}
    if not rec.get('coil_fires', '').isdigit():
        return None
    def n(key):
        v = rec.get(key, '')
        return int(v) if v.isdigit() else 0
    top = rec.get('coil_top', '-')
    return {'fires': n('coil_fires'), 'rules': n('coil_rules'), 'top': '' if top == '-' else top,
            'edges': n('switch_edges'), 'faults': n('faults'), 'retries': n('retries'),
            'lost_bytes': n('lost_bytes'), 'dropped': n('dropped_records')}


def recorder_rows(health_lines, rec):
    """PAD-1802: the Network tab's rows for the flight recorder's coil, switch and fault counts, and what it lost.
    *health_lines* are the health file's lines, *rec* the recorder's status file as ``{name: value}``."""
    sample, _ = parse_health(health_lines)
    got = _recorder_numbers(sample, rec or {})
    if got is None:
        return []
    rows = []
    # PAD-1820: 'rules' are the short cmd 40, the game telling a board to fire a coil now with that coil's stored
    # settings - not a switch. A coil a switch fires (flipper, slingshot, pop bumper) fires on its board from a
    # rule and never crosses the bus, so nothing counts it (rig: six slingshot presses, no coil frame).
    said = '%s since the game started.' % _count(got['fires'] + got['rules'], 'fire')
    busiest = []
    for item in got['top'].split(','):
        where, _, times = item.partition(':')
        board, _, coil = where.partition('.')
        if board.isdigit() and coil.isdigit() and times.isdigit():
            busiest.append('board %s coil %s (%s)' % (board, coil, times))
    if busiest:
        said += ' Fired most: %s.' % ', '.join(busiest)
    said += ' Coils a switch fires on its own, like the flippers, slingshots and pop bumpers, are not counted.'
    rows.append(('Coils', said))
    if got['edges'] is not None:
        rows.append(('Switch changes', '%d since the game started' % got['edges']))
    if got['faults'] or got['retries']:
        bits = []
        if got['faults']:
            bits.append(_count(got['faults'], 'board fault'))
        if got['retries']:
            bits.append(_count(got['retries'], 'resent command'))
        rows.append(('Board faults', '%s since the game started' % ' and '.join(bits)))
    else:
        rows.append(('Board faults', 'None since the game started'))
    if got['lost_bytes'] or got['dropped']:
        rows.append(('Flight recorder', 'Missed %s of board traffic and %s' % (
            _human(got['lost_bytes']), _count(got['dropped'], 'record'))))
    else:
        rows.append(('Flight recorder', 'Nothing missed'))
    return rows


def status(machine):
    return parse_status(_sh(machine, _p(machine)['status'], 40), _bluetooth_installed())


# ------------------------------------------------------------------ logs
def _files(machine):
    out = []
    for line in _sh(machine, _p(machine)['logs'], 60).splitlines():
        a = line.split(None, 1)
        if len(a) == 2 and a[0].isdigit() and a[1].startswith('/'):
            out.append((a[1], int(a[0])))
    # PAD-2568: the crash log of PAD's runtime, for Check a logs zip
    from . import trace_history
    listed = {p for p, _size in out}
    return out + [(p, 0) for p in trace_history.crash_files(machine, _p(machine)['key']) if p not in listed]


def _quote(path):
    return "'" + path.replace("'", "'\\''") + "'"


README = ('Logs from a pinball machine, collected by Pinball Asset Decryptor over remote access.\n\n'
          'report.txt                 the machine at that moment: versions, card space, processes, Wi-Fi\n'
          'var/log/messages           the system log since the machine was switched on\n'
          'var/log/dmesg              the kernel log at start-up\n'
          'dump/mode.log              the log of PAD\'s own modes (mode.log.1 to .3 are its older parts)\n'
          'dump/pad_crashes           every game crash (one crash-NN.txt each, the last 20), each game start and why,\n'
          '                           and each time the game stopped for a few seconds without crashing (hangs.log)\n'
          '                           (oom.txt: the kernel\'s report when the machine ran out of memory and it stopped the game)\n'
          'dump/pad_input_trace       every switch of the last games, for a replay on the emulator\n'
          'dump/pad_nvram             a copy of the machine\'s memory chip (setup done, cabinet model), for the same\n'
          'dump/pad_health            the machine\'s health every 10 s: load, memory, heat, the game\'s pace, each mode\'s cost\n'
          'run/pad-health.now         the latest of those numbers\n'
          'dump/pad_history/...       the game history: one file a game, every switch, coil and board fault\n'
          '                           (.crash: the game crashed in it; .cut: the power went before it was done)\n'
          'run/pad-rec.now            the recorder\'s own numbers: what it costs, whether it records\n'
          'dump/log/...               the connectivity logs\n'
          'usr/local/codeselect/...   which card or multi-boot card PAD wrote\n'
          'padmode.txt                the mode files on the card, with their sizes and checksums\n'
          'nv.tar                     the game\'s settings, audits and high scores (/data/nv)\n\n'
          'It names your Wi-Fi network and the machine\'s addresses. It holds no password.\n'
          'Of a long log only the last %d MB is kept.\n' % (LOG_CAP >> 20))
JJP_README = ('Logs from a Jersey Jack Pinball machine, collected by Pinball Asset Decryptor over remote access.\n\n'
              'report.txt          the machine at that moment: versions, disk space, processes, network\n'
              'jjpe/temp/*.log     the game\'s own logs (game.log is what the game and its start-up loop print)\n'
              'var/log/...         the system log, the kernel log and the display server\'s log\n'
              'journal.txt         the systemd journal since the machine was switched on\n'
              'jjpe/temp/pad_input_trace.log  every switch of the last games, for a replay on the emulator\n'
              'padmode.txt         PAD\'s mode files on the machine, with their sizes and checksums\n'
              'perm.tar            the game\'s settings, audits and high scores (/jjpe/perm)\n\n'
              'It names your network and the machine\'s addresses. It holds no password.\n'
              'Of a long log only the last %d MB is kept.\n' % (LOG_CAP >> 20))


# ------------------------------------------------------------------ PAD-1827: a game still being played
# PAD-1803 grabbed the logs mid-game and the replay had only ball 1: the runtime writes a ball's switches to the input
# trace when the ball ends, and the game's over line at its end. So Grab logs waits for a game in play to end.
#: the trace's last start or over line, and the machine's clock and uptime (a start from before the machine last
#: started is a game cut off by a power-off or a restart, not one in play)
GAME_ON = ('grep -E "^\\[trace\\] [0-9]+ ms game [0-9]+ (start|over)" %s 2>/dev/null | tail -n 1; '
           'echo "now $(date +%%s) up $(cut -d" " -f1 /proc/uptime)"')
#: PAD-2715: when the game program started, in 1/100 s of uptime: a game from before that was cut off by a restart of
#: the program alone
GAME_UP = remote_send.PIDS_FN + r'''
for p in $(pids_of $PAD_GAMES); do
  read -r s < "/proc/$p/stat" 2>/dev/null || continue
  set -- ${s##*) }; shift 19; echo "game up $1"
done
'''
JJP_INPUT_TRACE = '/jjpe/temp/pad_input_trace.log'
_GAME_LINE = re.compile(r'^\[trace\] \d+ ms game (\d+) (start at (-?\d+)|over)')
_GAME_CLOCK = re.compile(r'^now (\d+) up ([\d.]+)')
_GAME_UP = re.compile(r'^game up (\d+)$', re.M)
#: how often the wait looks, and the longest it waits before grabbing anyway
GAME_POLL = 10.0
GAME_WAIT_CAP = 90 * 60


def _trace_of(machine):
    """``(shell to run first, the trace file as it is named after it)`` of the games a machine's modes record, or None."""
    trace = _p(machine)['trace']
    if trace:
        return '', trace
    from . import trace_history
    place = trace_history.PLACES.get(kind(machine))     # PAD-2815: the makers whose folder has to be found
    return (place + '\n', '"$T"') if place else None


def game_in_play(machine):
    """The game being played on the machine now, as ``(game number, seconds since it started)``; None when no game
    is in play, or the card's modes do not record games."""
    found = _trace_of(machine)
    if not found:
        return None                             # no PAD mode runtime records games there
    text = _sh(machine, found[0] + GAME_ON % found[1] + '\n' + GAME_UP, 30)
    game = clock = None
    for line in text.splitlines():
        game = _GAME_LINE.match(line.strip()) or game
        clock = _GAME_CLOCK.match(line.strip()) or clock
    if not game or not game.group(3):                  # no game recorded, or the last one is over
        return None
    started = int(game.group(3))
    if clock:
        now, booted = int(clock.group(1)), int(clock.group(1)) - float(clock.group(2))
        if started < booted - 60:                      # cut off by a power-off: no game over line will come
            return None
        up = [int(t) / 100 for t in _GAME_UP.findall(text)]
        if up and started < booted + min(up) - 10:     # cut off by a restart of the game
            return None
        return int(game.group(1)), max(0, now - started)
    return int(game.group(1)), 0


#: when the trace was last written, and when the machine started
# the date, not stat: Spike 3 has no stat (PAD-2777)
GAME_SEEN = 'echo "seen $(date -r %s +%%s 2>/dev/null || echo 0) booted $(date +%%s) $(cut -d" " -f1 /proc/uptime)"'
_GAME_SEEN = re.compile(r'seen (\d+) booted (\d+) ([\d.]+)')


def playing_now(machine):
    """PAD-2601: whether a game is being played: True, False, or None when the card can't tell. A trace nobody wrote
    since the machine started may be from modes the card has no more, so its last word is not taken for a no."""
    if kind(machine) == 'cgc':      # parity: dispatch, the library there says it itself, with or without modes
        from . import ssh_cgc
        house = ssh_cgc.read_house(_sh(machine, ssh_cgc.HOUSE_LOOK, 30))
        return None if house is None else not house['idle']
    found = _trace_of(machine)
    if not found:
        return None
    if game_in_play(machine):
        return True
    got = _GAME_SEEN.search(_sh(machine, found[0] + GAME_SEEN % found[1], 30))
    if not got:
        return None
    return False if int(got.group(1)) > int(got.group(2)) - float(got.group(3)) else None


def wait_for_game_over(machine, said=None, skip=None, poll=None, cap=None, sleep=time.sleep, clock=time.monotonic):
    """Wait while a game is played on the machine. ``said(game, seconds)`` hears each look that finds one in play;
    ``skip()`` true stops the wait. ``'none'`` (no game was in play), ``'over'``, ``'skipped'`` or ``'timeout'``."""
    poll, cap = poll or GAME_POLL, cap or GAME_WAIT_CAP
    playing = game_in_play(machine)
    if not playing:
        return 'none'
    first, t0 = playing[0], clock()
    while True:
        if said:
            said(*playing)
        waited = 0.0
        while waited < poll:                           # look at skip often; the machine every *poll* s
            if skip and skip():
                return 'skipped'
            sleep(min(0.5, poll))
            waited += min(0.5, poll)
        if clock() - t0 >= cap:
            return 'timeout'
        playing = game_in_play(machine)
        if not playing or playing[0] != first:         # over, or over and the next one already started
            return 'over'


def grab_logs(machine, dest, progress=None, history='all'):
    """Write the machine's logs and a status report to the zip at *dest*; ``(files, bytes)``.  *history* is how
    much of the game history goes in (PAD-1790): ``'all'``, ``'week'``, ``'day'``, ``'last'`` game or ``'none'``."""
    p = _p(machine)
    stern = p['key'] == 'stern'    # parity: only Stern's game keeps a flight recorder to flush
    report = _sh(machine, p['report'], 90)
    if stern:
        _sh(machine, FLIGHT_FLUSH, 20)         # PAD-1787: the recorder writes what it holds first
    files = _files(machine)
    extra = 1 if p['kernel'] else 0
    steps = len(files) + 1 + extra             # the journal (JJP) or kernel log (PB), the settings
    total = 0
    with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('README.txt', p['readme'])
        z.writestr('report.txt', report)
        total += len(report)
        for i, (path, size) in enumerate(files):
            if progress:
                progress(i, steps, path)
            data = machine_screen._bytes_of(machine, 'tail -c %d %s 2>/dev/null' % (LOG_CAP, _quote(path)), 120)
            z.writestr(path.lstrip('/'), data)
            total += len(data)
        from . import machine_history
        if history != 'none' and machine_history.records(machine):
            if progress:
                progress(len(files), steps, 'game history')
            games = machine_history.files_of(machine, lambda sizes, now: machine_history.since(sizes, now, history))
            for name, data in sorted(games.items()):
                z.writestr('dump/pad_history/' + name, data)
                total += len(data)
            steps += len(games)
        if p['kernel']:
            # JJP: the systemd journal, what the game's service, the display and the network said since start-up;
            # PB: the kernel log (its system log is in var/log already)
            name, cmd = p['kernel']
            if progress:
                progress(len(files), steps, name.split('.')[0])
            journal = machine_screen._bytes_of(machine, '%s 2>/dev/null | tail -c %d' % (cmd, LOG_CAP), 180)
            z.writestr(name, journal)
            total += len(journal)
        # PAD-1786 (PAD-1805 on JJP): what a replay on the emulator needs beside the logs: the installed modes
        # and the settings
        if progress:
            progress(len(files) + extra, steps, 'settings')
        if p['padmodes']:
            z.writestr('padmode.txt', _sh(machine, p['padmodes'], 60))
        try:
            manifest, raw = _settings_tar(machine, p)
        except CareError as e:
            z.writestr(p['root'] + '-missing.txt', str(e) + '\n')
        else:
            z.writestr(MANIFEST, json.dumps(manifest, indent=1, sort_keys=True))
            z.writestr(p['tar'], raw)
            total += len(raw)
    return steps + 1, total


def mode_log_tail(machine, lines=200):
    """The last *lines* lines of PAD's mode log ('' when the card has none)."""
    return _sh(machine, 'tail -n %d %s 2>/dev/null' % (max(1, min(int(lines), 2000)), MODE_LOG), 30)


# ------------------------------------------------------------------ settings, audits and scores
MANIFEST = 'pad-machine-settings.json'
TAR_NAME = 'nv.tar'
#: PAD-1587: a JJP machine's settings partition, and what of it a backup holds (all but lost+found, the file
#: system's own)
JJP_DIR = '/jjpe/perm'
JJP_TAR = 'perm.tar'
JJP_BACKUP = 'cd /jjpe && tar cf - --exclude=perm/lost+found perm 2>/dev/null'
JJP_UPLOAD = '/var/lib/pad/settings-restore.tar'
JJP_OLD = '/var/lib/pad/perm.pad-old.tar'
#: PAD-2157: a Pinball Brothers machine's settings folder (the game folder's nvram), and what of it a backup holds
PB_BACKUP = PB_GAMEDIR + '; cd "$G" && tar cf - nvram 2>/dev/null'
PB_OLD = '/var/lib/pad/nvram.pad-old.tar'


def _settings_tar(machine, p):
    """``(manifest, tar bytes)`` of the machine's settings, audits and high scores, read now (*p*: its maker's
    entry in :data:`PROFILES`)."""
    if not p['backup']:
        raise CareError(p['no_backup'])
    raw = machine_screen._bytes_of(machine, p['backup'], 180)
    try:
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            members = [m for m in t.getmembers() if m.isfile()]
            sums = {m.name: hashlib.sha1(t.extractfile(m).read()).hexdigest() for m in members}
    except tarfile.TarError as e:
        raise CareError("The machine's settings did not arrive whole (%s); try again." % e) from None
    if not sums:
        raise CareError('The machine has no saved settings yet (%s is empty).' % p['dir'])
    games = sorted({n.split('/')[1] for n in sums if n.count('/') >= 2})
    manifest = dict(kind='pad-machine-settings', version=1, taken=time.strftime('%Y-%m-%d %H:%M:%S'),
                    games=games, game=game_on(machine), files=sums, bytes=sum(m.size for m in members))
    if p['key'] != 'stern':        # parity: dispatch, the other makers' settings carry their maker and folder
        manifest.update(maker=p['key'], root=p['root'])
    return manifest, raw


def no_backup(machine):
    """Why the machine has no settings to back up (PAD-2383), or ``''``."""
    return _p(machine).get('no_backup') or ''


def backup_settings(machine, dest):
    """Save the machine's settings, audits and high scores (``/data/nv``; ``/jjpe/perm`` on JJP) to the zip at
    *dest*.  ``dict(game, files, bytes)``."""
    p = _p(machine)
    manifest, raw = _settings_tar(machine, p)
    with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(MANIFEST, json.dumps(manifest, indent=1, sort_keys=True))
        z.writestr(p['tar'], raw)
    return dict(game=manifest['game'], files=len(manifest['files']), bytes=manifest['bytes'])


def read_backup(path):
    """``(manifest, tar bytes)`` of a settings backup, checked against its own record."""
    try:
        with zipfile.ZipFile(path) as z:
            manifest = json.loads(z.read(MANIFEST).decode('utf-8'))
            top = (manifest.get('root') if isinstance(manifest, dict) else None) or 'nv'
            if top not in {q['root'] for q in PROFILES.values() if q['backup']}:
                raise KeyError(top)
            raw = z.read(top + '.tar')
            # PAD-2157: a Spooky game keeps its settings under /game, and a Godot title's in its user's home
            tops = SPK_TOPS if top == 'game' else (top,)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        raise CareError('That file is not a settings backup this app made.') from None
    if not isinstance(manifest, dict) or manifest.get('kind') != 'pad-machine-settings' or not manifest.get('files'):
        raise CareError('That file is not a settings backup this app made.')
    try:
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            sums = {m.name: hashlib.sha1(t.extractfile(m).read()).hexdigest() for m in t.getmembers() if m.isfile()}
            bad = [m.name for m in t.getmembers()
                   if not any(m.name == r or m.name.startswith(r + '/') for r in tops) or '..' in m.name.split('/')
                   or not (m.isfile() or m.isdir())]
    except tarfile.TarError:
        raise CareError('The settings backup is damaged.') from None
    if bad or sums != manifest['files']:
        raise CareError('The settings backup is damaged or was changed: it is not put on the machine.')
    return manifest, raw


#: PAD-2715: on a multi-boot card an image with settings of its own has them mounted over its game's folder
#: (codeselect/select.sh).  Moving the whole folder away would put the backup into the settings the images share, under
#: that mount, and the next restore's rm -rf would empty the image's own: its files are changed in place instead.
OWN_NV = r'''
own() { grep -q " /data/$1 " /proc/mounts; }
empty() { for f in "$1"/* "$1"/.[!.]*; do rm -rf "$f"; done; }
move_nv() {  # move_nv <from> <to>: every game's settings, a mounted one's by its files
  mkdir -p "$2"
  for d in "$1"/*; do
    [ -e "$d" ] || continue
    t="$2/${d##*/}"
    if own "$d" || own "$t"; then
      mkdir -p "$t"; empty "$t"
      cp -a "$d/." "$t/"; empty "$d"
    else mv "$d" "$t"; fi
  done
}
'''
RESTORE = r'''
set -e
cd /data
''' + OWN_NV + r'''
rm -rf nv.pad-new && mkdir nv.pad-new
tar xf /dump/pad-settings-restore.tar -C nv.pad-new
[ -d nv.pad-new/nv ]
if grep -q " /data/nv.pad-old/" /proc/mounts; then echo "a mount is left in nv.pad-old" >&2; exit 1; fi
rm -rf nv.pad-old
if grep -q " /data/nv/" /proc/mounts; then
  move_nv nv nv.pad-old
  move_nv nv.pad-new/nv nv; rm -rf nv.pad-new
else
  if [ -d nv ]; then mv nv nv.pad-old; fi
  mv nv.pad-new/nv nv && rmdir nv.pad-new
fi
rm -f /dump/pad-settings-restore.tar
sync
cd /data && find nv -type f | sort | while read f; do echo "$(sha1sum "$f" | cut -d" " -f1) $f"; done
'''
ROLL_BACK = 'cd /data && ' + OWN_NV.strip() + r'''
if [ -d nv.pad-old ] && ! grep -q " /data/nv.pad-old/" /proc/mounts; then
  if grep -q " /data/nv/" /proc/mounts; then
    for d in nv/*; do if own "$d"; then empty "$d"; else rm -rf "$d"; fi; done
    move_nv nv.pad-old nv; rm -rf nv.pad-old
  else rm -rf nv; mv nv.pad-old nv; fi
  sync
fi; rm -rf /data/nv.pad-new'''
#: PAD-1587: /jjpe/perm is a partition (its folder can't be renamed away): what is on it goes into a tar first, it
#: is emptied and filled from the backup; the rollback empties it and unpacks that tar
#: PAD-2157: the same refill for a Pinball Brothers machine's nvram folder (its base, the game folder, is looked up)
REFILL = r'''
set -e
@CD@
[ -d @R@ ]
B=$(pwd)
rm -rf /var/lib/pad/settings-new && mkdir -p /var/lib/pad/settings-new
tar xf @UP@ -C /var/lib/pad/settings-new
[ -d /var/lib/pad/settings-new/@R@ ]
tar cf @OLD@.tmp --exclude=@R@/lost+found @R@ && mv -f @OLD@.tmp @OLD@
find "$B/@R@" -mindepth 1 -maxdepth 1 ! -name lost+found -exec rm -rf {} +
cp -a /var/lib/pad/settings-new/@R@/. "$B/@R@/"
rm -rf /var/lib/pad/settings-new @UP@
sync
cd "$B" && find @R@ -type f ! -path "@R@/lost+found/*" | sort | while read f; do echo "$(sha1sum "$f" | cut -d" " -f1) $f"; done
'''
REFILL_BACK = ('@CD@; B=$(pwd); [ -f @OLD@ ] && { find "$B/@R@" -mindepth 1 -maxdepth 1 ! -name lost+found -exec rm -rf {} +; '
               'tar xf @OLD@; sync; }; rm -rf /var/lib/pad/settings-new @UP@')


def _refill(script, cd, root, old):
    return script.replace('@CD@', cd).replace('@R@', root).replace('@UP@', JJP_UPLOAD).replace('@OLD@', old)


JJP_RESTORE = _refill(REFILL, 'cd /jjpe', 'perm', JJP_OLD)
JJP_ROLL_BACK = _refill(REFILL_BACK, 'cd /jjpe', 'perm', JJP_OLD)
PB_RESTORE = _refill(REFILL, PB_GAMEDIR + '; cd "$G"', 'nvram', PB_OLD)
PB_ROLL_BACK = _refill(REFILL_BACK, PB_GAMEDIR + '; cd "$G"', 'nvram', PB_OLD)
BOF_OLD = '/var/lib/pad/app_userdata.pad-old.tar'
BOF_RESTORE = _refill(REFILL, 'cd ' + BOF_USER, 'app_userdata', BOF_OLD)
BOF_ROLL_BACK = _refill(REFILL_BACK, 'cd ' + BOF_USER, 'app_userdata', BOF_OLD)

#: PAD-2157: a Spooky machine (Debian, the game started by norville's console login: sway or i3 runs
#: /game/code/uptest/main.x86_64).  Its settings, audits and high scores are spread over /game: audits/,
#: highscores.config and other top-level .config/.json files, code/config/settings.json on a title whose update is
#: the game folder itself (Scooby-Doo, Beetlejuice; on the others code/config comes with the update), and the user
#: folder of a Godot title.  The backup is a tar of them from /, and the restore swaps just those paths.
#: A P-ROC title (Alice Cooper, Rick and Morty) keeps them in its game folder's config/: game_user_data.yaml (audits,
#: high scores), game_user_settings.yaml and their .bak copies, game_user_volume.txt, and Alice Cooper's
#: servodata.txt.  Its logs are /game/log.txt (the game's), the updater's and Rick and Morty's /tmp/runlog.
SPK_GAME = maker_machines.GAME_SH['spooky']
SPK_PATHS = ('L=; for p in game/audits game/settings game/game_settings game/*.config game/*.json '
             'home/*/.local/share/godot/app_userdata root/.local/share/godot/app_userdata '
             'game/code/config/game_user_* game/code/config/servodata.txt game/RickAndMorty/config/game_user_*; '
             'do [ -e "/$p" ] && L="$L $p"; done; '
             # (an if: the restore runs under set -e, and Rick and Morty has no /game/code at all)
             'if [ ! -d /game/code/assets ] && [ -d /game/code/config ]; then L="$L game/code/config"; else '
             # PAD-2798: Beetlejuice's scores and Scooby-Doo's settings and scores, however its folders are laid out
             'if [ -f /game/code/config/beetlejuice_scores.json ]; then L="$L game/code/config/beetlejuice_scores.json"; fi; '
             'if grep -qs \'"high_scores"\' /game/code/config/settings.json; then L="$L game/code/config/settings.json"; fi; '
             'fi')
SPK_LOG_LIST = ('for f in /game/logs/*log /game/logs/*.txt /game/logs/pad_input_trace* '
                '$(find /game/logs/pad_game_settings -type f 2>/dev/null) /home/*/.config/unity3d/*/*/Player*.log '
                '/root/.config/unity3d/*/*/Player*.log /home/*/.local/share/godot/app_userdata/*/logs/*.log '
                '/game/godot/app_userdata/*/logs/*.log '
                '/game/media/pad_logs/* /game/media/pad_logs/*/* /game/log.txt /game/updatelog.txt /game/updatemon.log '
                '/game/display.log /tmp/runlog; do [ -f "$f" ] && echo "$(wc -c < "$f") $f"; done')
SPK_REPORT = r'''
echo "== when"; date; uptime
echo "== versions"; echo "game $(''' + SPK_GAME + r''')"; cat /game/code/uptest/version*.txt 2>/dev/null | head -3; grep PRETTY_NAME /etc/os-release; uname -r; cat /etc/hostname 2>/dev/null
echo "== disk"; df -k / /game 2>/dev/null; grep -E " / | /game " /proc/mounts
echo "== memory"; sed -n 1,5p /proc/meminfo
echo "== processes"; ps -eo pid,time,rss,args 2>/dev/null | grep -v " \[" | cut -c1-140
echo "== network"; ip addr 2>/dev/null; ip route 2>/dev/null | head -5
echo "== usb"; lsusb 2>/dev/null
echo "== pad"; ls -la /usr/local/bin/dropbear /usr/local/sbin/pad-sshd /game/code/uptest/pad-run /game/code/uptest/padssh /usr/local/lib/pad /var/lib/pad/send 2>/dev/null; systemctl status --no-pager pad-remote.service 2>/dev/null | head -5
echo "== game"; ls -la /game /game/code/uptest /game/RickAndMorty 2>/dev/null | head -60
echo "== system log now"; journalctl -b --no-pager 2>/dev/null | tail -n 200
'''
SPK_STATUS = r'''
echo "game $(''' + SPK_GAME + r''')"
echo "system $(. /etc/os-release 2>/dev/null; echo "$PRETTY_NAME")"
read u _ < /proc/uptime; echo "up ${u%%.*}"
d=$(ip route 2>/dev/null | awk '/^default/ {print $5; exit}'); [ -n "$d" ] && echo "net $d $(ip -4 addr show "$d" 2>/dev/null | awk '/inet / {print $2; exit}')"
df -k /game 2>/dev/null | awk 'NR>1 && NF>=6 {print "disk " $6 " " $4 " " $2}'
[ -x /usr/local/sbin/pad-sshd ] && { [ -f /game/code/uptest/pad-run ] || [ -f /etc/systemd/system/pad-remote.service ]; } && echo "pad remote yes"
[ -f /var/lib/pad/send/ledger.json ] && echo "pad send yes"
'''
SPK_README = ('Logs from a Spooky Pinball machine, collected by Pinball Asset Decryptor over remote access.\n\n'
              'report.txt          the machine at that moment: versions, disk space, processes, network\n'
              'game/logs/...       the game\'s own logs\n'
              'game/media/pad_logs the games PAD\'s modes recorded on the USB stick, when one is in\n'
              'journal.txt         the system log since the machine was switched on\n'
              'game.tar            the game\'s settings, audits and high scores\n\n'
              'It names your network and the machine\'s addresses. It holds no password.\n'
              'Of a long log only the last %d MB is kept.\n' % (LOG_CAP >> 20))
SPK_BACKUP = 'cd / && ' + SPK_PATHS + '; [ -n "$L" ] && tar cf - $L 2>/dev/null'
SPK_OLD = '/var/lib/pad/game-settings.pad-old.tar'
SPK_TOPS = ('game', 'home', 'root')
#: PAD-2157: unpack a settings tar onto the machine, each top folder into where it really is.  Rick and Morty's
#: /game is a link onto the /home disk, and tar 1.35 will not write through a link that crosses onto another disk
#: ("Invalid cross-device link"), so each top is unpacked inside the folder the link names.
SPK_UNTAR = ('for t in $(tar tf @F@ | cut -d/ -f1 | sort -u); do '
             'tar xpf @F@ -C "$(readlink -f "/$t")" --strip-components=1 --no-overwrite-dir "$t" || exit 1; done')
SPK_RESTORE = (r'''
set -e
tar tf @UP@ | grep -v '/$' | sort > /var/lib/pad/settings-new.list
[ -s /var/lib/pad/settings-new.list ]
cd /
''' + SPK_PATHS + r'''
if [ -n "$L" ]; then tar cf @OLD@.tmp $L; else tar cf @OLD@.tmp -T /dev/null; fi
mv -f @OLD@.tmp @OLD@
rm -rf $L
''' + SPK_UNTAR.replace('@F@', '@UP@') + r'''
while read f; do echo "$(sha1sum "/$f" | cut -d" " -f1) $f"; done < /var/lib/pad/settings-new.list
rm -f /var/lib/pad/settings-new.list @UP@
sync
''').replace('@UP@', JJP_UPLOAD).replace('@OLD@', SPK_OLD)
#: (the machine's own folders, /game and /home/norville, keep their owner: only what is in the backup is put back)
SPK_ROLL_BACK = ('cd /; [ -f @OLD@ ] && { ' + SPK_PATHS + '; rm -rf $L; ' + SPK_UNTAR.replace('@F@', '@OLD@') + '; '
                 'sync; }; rm -f /var/lib/pad/settings-new.list @UP@').replace('@UP@', JJP_UPLOAD).replace('@OLD@', SPK_OLD)

#: PAD-2157: an American Pinball machine (Arch Linux, systemd): the game folder is the title's own (/game/legends),
#: which PAD's files name (core/ssh_ap.py); every title keeps its settings, audits and high scores in
#: /game/local_config, and its logs in /game (log.txt, rotated as log.txt.1 and on, and the X and updater logs)
AP_GAME = maker_machines.GAME_SH['ap']
AP_DIR = 'S=$(cat /usr/local/lib/pad/src 2>/dev/null); G=${S%/*}'
#: PAD-2376: with what PAD's modes record of each game (its switches, the settings it began with) for a replay, and
#: the modes' own log
AP_LOG_LIST = (AP_DIR + '; for f in /game/log.txt* /game/xlog.txt /game/updatelog.txt /game/configure.txt '
               '/game/logs/pad_input_trace* "$G/pad/padmodes.log" /tmp/pad_modes.log $(find /game/logs/pad_game_settings -type f 2>/dev/null); '
               'do [ -f "$f" ] && echo "$(wc -c < "$f") $f"; done')
AP_REPORT = r"""
echo "== when"; date; uptime
echo "== versions"; echo "game $(""" + AP_GAME + r""")"; cat /etc/osversion 2>/dev/null; uname -r; cat /etc/hostname 2>/dev/null
echo "== disk"; df -k / /game 2>/dev/null; grep -E " / | /game " /proc/mounts
echo "== memory"; sed -n 1,5p /proc/meminfo
echo "== processes"; ps -eo pid,time,rss,args 2>/dev/null | grep -v " \[" | cut -c1-140
echo "== network"; ip addr 2>/dev/null; ip route 2>/dev/null | head -5
echo "== usb"; lsusb 2>/dev/null
echo "== pad"; ls -la /usr/local/bin/dropbear /usr/local/sbin/pad-sshd /usr/local/lib/pad /var/lib/pad/send 2>/dev/null; cat /usr/local/lib/pad/src 2>/dev/null; systemctl status --no-pager pad-remote.service 2>/dev/null | head -5
echo "== game"; """ + AP_DIR + r"""; ls -la /game "$G" /game/local_config 2>/dev/null | head -80
echo "== system log now"; journalctl -b --no-pager 2>/dev/null | tail -n 200
"""
AP_STATUS = r"""
echo "game $(""" + AP_GAME + r""")"
echo "system Arch Linux $(cat /etc/osversion 2>/dev/null)"
read u _ < /proc/uptime; echo "up ${u%%.*}"
d=$(ip route 2>/dev/null | awk '/^default/ {print $5; exit}'); [ -n "$d" ] && echo "net $d $(ip -4 addr show "$d" 2>/dev/null | awk '/inet / {print $2; exit}')"
df -k /game 2>/dev/null | awk 'NR>1 && NF>=6 {print "disk " $6 " " $4 " " $2}'
[ -x /usr/local/sbin/pad-sshd ] && [ -f /etc/systemd/system/pad-remote.service ] && echo "pad remote yes"
[ -f /var/lib/pad/send/ledger.json ] && echo "pad send yes"
"""
AP_README = ('Logs from an American Pinball machine, collected by Pinball Asset Decryptor over remote access.\n\n'
             'report.txt          the machine at that moment: versions, disk space, processes, network\n'
             'game/log.txt...     the game\'s own logs, and the updater\'s\n'
             'game/logs/pad_...   the last games PAD\'s modes recorded, for a replay on the Emulate tab\n'
             'journal.txt         the system log since the machine was switched on\n'
             'local_config.tar    the game\'s settings, audits and high scores\n\n'
             'It names your network and the machine\'s addresses. It holds no password.\n'
             'Of a long log only the last %d MB is kept.\n' % (LOG_CAP >> 20))
AP_OLD = '/var/lib/pad/local_config.pad-old.tar'
AP_RESTORE = _refill(REFILL, AP_CONFIG + '; cd "$C"', 'local_config', AP_OLD)
AP_ROLL_BACK = _refill(REFILL_BACK, AP_CONFIG + '; cd "$C"', 'local_config', AP_OLD)

#: PAD-2157: a Dutch Pinball machine (The Big Lebowski: Arch Linux, the game run as the user dp, whom PAD logs in
#: as): the game is in a folder named after its version (/home/dp/game/1.15), which keeps the settings, audits and
#: high scores in database/; the game's output goes to /home/dp/game/run.log.  PAD's own state is in
#: /home/dp/.pad/lib (core/maker_machines.py USER_PATHS: the scripts here say /var/lib/pad)
DP_DIR = 'V=$(cat /home/dp/game/version 2>/dev/null); G=/home/dp/game/$V'
DP_LOG_LIST = (DP_DIR + '; for f in /home/dp/game/run.log /home/dp/game/logs/pad_input_trace* "$G"/pad/vm/padmodes.log '
               '$(find /home/dp/game/logs/pad_game_settings -type f 2>/dev/null) /home/dp/.local/share/xorg/Xorg.0.log '
               '/home/dp/.local/share/xorg/Xorg.0.log.old; do [ -f "$f" ] && echo "$(wc -c < "$f") $f"; done')
DP_REPORT = r"""
echo "== when"; date; uptime
echo "== versions"; echo "game tbl $(cat /home/dp/game/version 2>/dev/null)"; uname -r; cat /etc/hostname 2>/dev/null
echo "== disk"; df -k / /home 2>/dev/null; grep -E " / | /home " /proc/mounts
echo "== memory"; sed -n 1,5p /proc/meminfo
echo "== processes"; ps -eo pid,time,rss,args 2>/dev/null | grep -v " \[" | cut -c1-140
echo "== network"; ip addr 2>/dev/null; ip route 2>/dev/null | head -5
echo "== usb"; lsusb 2>/dev/null
echo "== pad"; """ + DP_DIR + r"""; ls -la "$G/start" "$G/start.game" "$G/padssh" /home/dp/.pad /var/lib/pad/send 2>/dev/null
echo "== game"; ls -la /home/dp/game "$G" "$G/database" 2>/dev/null | head -80
echo "== system log now"; journalctl -b --no-pager 2>/dev/null | tail -n 200
"""
DP_STATUS = r"""
echo "game tbl $(cat /home/dp/game/version 2>/dev/null)"
echo "system Arch Linux $(uname -r)"
read u _ < /proc/uptime; echo "up ${u%%.*}"
d=$(ip route 2>/dev/null | awk '/^default/ {print $5; exit}'); [ -n "$d" ] && echo "net $d $(ip -4 addr show "$d" 2>/dev/null | awk '/inet / {print $2; exit}')"
df -k /home 2>/dev/null | awk 'NR>1 && NF>=6 {print "disk " $6 " " $4 " " $2}'
""" + DP_DIR + r"""; [ -f "$G/padssh/on" ] && grep -q "PAD remote access" "$G/start" 2>/dev/null && echo "pad remote yes"
[ -f /var/lib/pad/send/ledger.json ] && echo "pad send yes"
"""
DP_README = ('Logs from a Dutch Pinball machine, collected by Pinball Asset Decryptor over remote access.\n\n'
             'report.txt          the machine at that moment: versions, disk space, processes, network\n'
             'game/run.log        the game\'s own output, and the screen\'s logs\n'
             'game/logs/pad_...   the last games PAD\'s modes recorded, for a replay on the Emulate tab\n'
             'journal.txt         the system log since the machine was switched on\n'
             'database.tar        the game\'s settings, audits and high scores\n\n'
             'It names your network and the machine\'s addresses. It holds no password.\n'
             'Of a long log only the last %d MB is kept.\n' % (LOG_CAP >> 20))
DP_OLD = '/var/lib/pad/database.pad-old.tar'
DP_RESTORE = _refill(REFILL, DP_DIR + '; cd "$G"', 'database', DP_OLD)
DP_ROLL_BACK = _refill(REFILL_BACK, DP_DIR + '; cd "$G"', 'database', DP_OLD)

# PAD-2383: a Chicago Gaming machine (core/ssh_cgc.py).  PID 1 is the game's own init.sh or upstart, so there is no
# journal: the kernel log is dmesg.  Its settings, audits and high scores are in a memory chip (an SPI FRAM) on the
# game's board, which only the game program reads and writes: there is no file to copy, and no card PAD writes and no
# Send touches them.
CGC_GAME = maker_machines.GAME_SH['cgc']
CGC_DIR = ('S=$(sed -n 2p /usr/local/lib/pad/cgc 2>/dev/null); D=${S%/*}; G=$D; '
           '[ -x "$G/emumm" ] || [ -x "$G/pin" ] || G=$D/pin')
CGC_LOG_LIST = ('for f in /run/pad-feed.log /var/run/pad-remote.log /var/log/syslog /var/log/messages '
                '/var/log/kern.log /var/log/boot.log /var/log/dmesg /var/log/upstart/*.log; '
                'do [ -f "$f" ] && echo "$(wc -c < "$f") $f"; done')
CGC_REPORT = r"""
echo "== when"; date; uptime
echo "== versions"; echo "maker cgc"; echo "game $(""" + CGC_GAME + r""")"; cat /etc/issue.net 2>/dev/null; uname -r; cat /etc/hostname 2>/dev/null
echo "== disk"; df -k 2>/dev/null; cat /proc/mounts
echo "== memory"; sed -n 1,5p /proc/meminfo
echo "== processes"; ps -eo pid,time,rss,args 2>/dev/null | grep -v " \[" | cut -c1-140
echo "== network"; ip addr 2>/dev/null; ip route 2>/dev/null | head -5
echo "== pad"; ls -la /usr/local/bin/dropbear /usr/local/sbin/pad-sshd /usr/local/lib/pad /var/lib/pad/send 2>/dev/null; cat /usr/local/lib/pad/cgc 2>/dev/null
echo "== game"; """ + CGC_DIR + r"""; ls -la "$G" "$G/pad_mods" 2>/dev/null | head -80
"""
CGC_STATUS = r"""
echo "game $(""" + CGC_GAME + r""")"
echo "system $(sed 's/ *\\[a-z].*//;s/ *$//;q' /etc/issue 2>/dev/null) $(uname -r)"
read u _ < /proc/uptime; echo "up ${u%%.*}"
d=$(ip route 2>/dev/null | awk '/^default/ {print $5; exit}'); [ -n "$d" ] && echo "net $d $(ip -4 addr show "$d" 2>/dev/null | awk '/inet / {print $2; exit}')"
df -k / 2>/dev/null | awk 'NR>1 && NF>=6 {print "disk " $6 " " $4 " " $2}'
[ -x /usr/local/sbin/pad-sshd ] && [ -f /usr/local/lib/pad/cgc ] && echo "pad remote yes"
[ -f /var/lib/pad/send/ledger.json ] && echo "pad send yes"
"""
CGC_README = ('Logs from a Chicago Gaming machine, collected by Pinball Asset Decryptor over remote access.\n\n'
              'report.txt          the machine at that moment: versions, disk space, processes, network\n'
              'run/pad-feed.log    what the score feed did, when it is on\n'
              'dmesg.txt           the kernel log since the machine was switched on\n\n'
              'The settings, audits and high scores are not here: they are in a memory chip on the game board.\n'
              'It names your network and the machine\'s addresses. It holds no password.\n'
              'Of a long log only the last %d MB is kept.\n' % (LOG_CAP >> 20))
CGC_NO_BACKUP = ("A Chicago Gaming machine keeps its settings, audits and high scores in a memory chip on the game's "
                 "board, not on its card. Writing or sending a game leaves them alone, and PAD can't back them up.")

#: PAD-2157: what machine care runs and reads on each maker's machine (core/maker_machines.py says which it is)
PROFILES = {
    'stern': dict(key='stern', status=STATUS, logs=LOG_LIST, report=REPORT, readme=README, kernel=None,
                  padmodes=PADMODE_LIST, trace=INPUT_TRACE, backup='cd /data && tar cf - nv 2>/dev/null',
                  dir=SETTINGS_DIR, root='nv', tar=TAR_NAME, upload='/dump/pad-settings-restore.tar',
                  restore=RESTORE, roll_back=ROLL_BACK),
    'jjp': dict(key='jjp', status=JJP_STATUS, logs=JJP_LOG_LIST, report=JJP_REPORT, readme=JJP_README,
                kernel=('journal.txt', 'journalctl -b -o short-precise --no-pager'), padmodes=JJP_PADMODE_LIST,
                trace=JJP_INPUT_TRACE, backup=JJP_BACKUP, dir=JJP_DIR, root='perm', tar=JJP_TAR, upload=JJP_UPLOAD,
                restore=JJP_RESTORE, roll_back=JJP_ROLL_BACK),
    'pb': dict(key='pb', status=PB_STATUS, logs=PB_LOG_LIST, report=PB_REPORT, readme=PB_README,
               kernel=('dmesg.txt', 'dmesg'), padmodes=None, trace=None, backup=PB_BACKUP,
               dir="the game folder's nvram", root='nvram', tar='nvram.tar', upload=JJP_UPLOAD,
               restore=PB_RESTORE, roll_back=PB_ROLL_BACK),
    'bof': dict(key='bof', status=BOF_STATUS, logs=BOF_LOG_LIST, report=BOF_REPORT, readme=BOF_README,
                kernel=('journal.txt', 'journalctl -b -o short-precise --no-pager'), padmodes=None, trace=None,
                backup='cd %s && tar cf - app_userdata 2>/dev/null' % BOF_USER,
                dir="the game's user folder", root='app_userdata', tar='app_userdata.tar', upload=JJP_UPLOAD,
                restore=BOF_RESTORE, roll_back=BOF_ROLL_BACK),
    'spooky': dict(key='spooky', status=SPK_STATUS, logs=SPK_LOG_LIST, report=SPK_REPORT, readme=SPK_README,
                   kernel=('journal.txt', 'journalctl -b -o short-precise --no-pager'), padmodes=None, trace=None,
                   backup=SPK_BACKUP, dir="the game's settings in /game", root='game', tar='game.tar',
                   upload=JJP_UPLOAD, restore=SPK_RESTORE, roll_back=SPK_ROLL_BACK),
    'ap': dict(key='ap', status=AP_STATUS, logs=AP_LOG_LIST, report=AP_REPORT, readme=AP_README,
               kernel=('journal.txt', 'journalctl -b -o short-precise --no-pager'), padmodes=None, trace=None,
               backup=AP_CONFIG + '; cd "$C" && tar cf - local_config 2>/dev/null', dir='the game settings folder in /game',
               root='local_config', tar='local_config.tar', upload=JJP_UPLOAD, restore=AP_RESTORE,
               roll_back=AP_ROLL_BACK),
    'dp': dict(key='dp', status=DP_STATUS, logs=DP_LOG_LIST, report=DP_REPORT, readme=DP_README,
               kernel=('journal.txt', 'journalctl -b -o short-precise --no-pager'), padmodes=None, trace=None,
               backup=DP_DIR + '; cd "$G" && tar cf - database 2>/dev/null', dir="the game's database folder",
               root='database', tar='database.tar', upload=JJP_UPLOAD, restore=DP_RESTORE,
               roll_back=DP_ROLL_BACK),
    # parity: Chicago's settings are in a chip on the game board, so there is no backup (no_backup says it)
    'cgc': dict(key='cgc', status=CGC_STATUS, logs=CGC_LOG_LIST, report=CGC_REPORT, readme=CGC_README,
                kernel=('dmesg.txt', 'dmesg'), padmodes=None, trace=None, backup=None, no_backup=CGC_NO_BACKUP,
                dir='', root='settings', tar='', upload='', restore='', roll_back=''),
}


def _p(machine):
    return PROFILES[kind(machine)]


def _maker_of(manifest):
    """The maker a settings backup is from (backups from before PAD-2157 say only their root)."""
    return manifest.get('maker') or ('jjp' if manifest.get('root') == 'perm' else 'stern')


def restore_settings(machine, path, log=None):
    """Put a settings backup back on *machine*: the game is held, ``/data/nv`` swapped (the one it replaces kept
    as ``/data/nv.pad-old``; on JJP ``/jjpe/perm`` refilled, its old contents kept as
    ``/var/lib/pad/perm.pad-old.tar``), every file checked, and the game started again.  ``dict(game, files)``."""
    manifest, raw = read_backup(path)
    p = _p(machine)
    if _maker_of(manifest) != p['key']:
        raise CareError('That backup is from a %s machine and this one is a %s machine. It is not put on.'
                        % (maker_machines.NAMES.get(_maker_of(manifest), 'another'), maker_machines.NAMES[p['key']]))
    game = game_on(machine)
    if manifest.get('game') and game and manifest['game'] != game:
        raise CareError('That backup is from another game (%s); this machine runs %s. It is not put on.'
                        % (manifest['game'], game))
    say = log or (lambda *a, **k: None)
    say("Holding the machine's game while its settings are put back...", 'info')
    machine.pause_game()
    ok = False
    # PAD-2157: a Barrels of Fun machine's system disk is read-only but while its game saves settings
    ro = maker_machines.READ_ONLY.get(p['key'])
    try:
        if ro:
            machine.remount(ro, True)
        if p['key'] != 'stern':    # parity: dispatch, Stern's settings folder is always there
            _sh(machine, 'mkdir -p /var/lib/pad', 20)
        with machine.sftp.open(p['upload'], 'wb') as f:
            f.write(raw)
        out = _sh(machine, p['restore'], 180)
        got = {}
        for line in out.splitlines():
            a = line.split(None, 1)
            if len(a) == 2 and len(a[0]) == 40:
                got[a[1]] = a[0]
        if got != manifest['files']:
            raise CareError("The settings did not read back from the machine as saved; the machine's own were put "
                            'back.')
        ok = True
    finally:
        if not ok:
            try:
                _sh(machine, p['roll_back'], 60)
            except Exception:                               # noqa: BLE001 - the first failure is the one to report
                pass
        if ro:
            try:
                machine.remount(ro, False)
            except Exception:                               # noqa: BLE001 - its next start-up mounts it read-only
                pass
        machine.resume_game()
    return dict(game=game, files=len(manifest['files']))


def restart_game(machine):
    machine.restart_why = 'app'             # PAD-1788: the card's next game start says "restarted from PAD"
    return machine.restart_game()


#: PAD-1793: "play one game with PAD's modes off". PAD's mode runtime (pad_mode_runtime.c, STOCK_ONCE) deletes this
#: file as the game starts and then hooks nothing, so that run of the game is the stock game. The flight recorder
#: still records it, so Check this machine can compare games with and without the modes.
STOCK_ONCE = '/dump/pad_stock_once'
STOCK_ONCE_SCRIPT = ('[ -f /usr/local/padmode/mode.so ] || { echo NO_MODES; exit 0; }; '
                     ': > ' + STOCK_ONCE + ' && sync && echo FLAGGED')
STOCK_ONCE_LEFT = '[ -f ' + STOCK_ONCE + ' ] && { rm -f ' + STOCK_ONCE + '; echo LEFT; } || echo TAKEN'


def play_stock_once(machine):
    """Restart the game once without PAD's modes. Their next start (a restart or power on) has them again."""
    out = _sh(machine, STOCK_ONCE_SCRIPT, 30)
    if 'NO_MODES' in out:
        raise CareError("This machine's card has none of PAD's modes, so its game is already the stock game.")
    if 'FLAGGED' not in out:
        raise CareError("Couldn't leave the note on the machine that turns PAD's modes off.")
    line = restart_game(machine)
    if 'LEFT' in _sh(machine, STOCK_ONCE_LEFT, 30):
        raise CareError("The game restarted with PAD's modes on: the modes on this card are from an older PAD. "
                        "Write the card again with this version to play a game without them.")
    return line


def restart_machine(machine):
    machine.restart_why = 'app'
    machine.reboot()


_SAFE = re.compile(r'[^A-Za-z0-9_.-]+')


def file_stem(game, what):
    """A file name for something saved from a machine: ``godzilla_le-logs-20261120-1432``."""
    return '%s-%s-%s' % (_SAFE.sub('_', game or 'machine').strip('_') or 'machine', what, time.strftime('%Y%m%d-%H%M'))
