"""PAD-2157 proof, the client side: the app's own code against the Labyrinth or Dune stand-in (netns padc, WSL python).

    ip netns exec padc env PYTHONPATH=/tmp/pad2157-py GAME=lab|dune python3 client.py
"""
import json
import os
import sys
import time
import zipfile

WT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, WT)
from pinball_decryptor.core import pad_ssh_key  # noqa: E402

pad_ssh_key.KEY_DIR = '/tmp/pad2157-client/remote_access'      # the throwaway key, never this PC's own
from pinball_decryptor.core import (machine_care, machine_replay, machine_scan, network_apply,  # noqa: E402
                                    remote_send, remote_send_jjp)

GAME = os.environ.get('GAME', 'lab')
PROGNAME, UDN = {'lab': ('GDCraze.x86_64', 'GDCraze'), 'dune': ('game.x86_64', 'GDHarvest')}[GAME]
UPD = '/mnt/c/tmp/PAD-2157/bof/out/on/%s.fun' % GAME
OUT = '/mnt/c/tmp/PAD-2157/bof/proof-%s' % GAME
PROG = '/home/pinball/craze/' + PROGNAME
UD = '/home/pinball/.local/share/godot/app_userdata/' + UDN
GLOG = '/standin/game.log'
MLOG = '/standin/machine.log'
addr = '192.168.78.50'
verdicts = []


def say(*a):
    print(*a, flush=True)


def verdict(name, ok, detail=''):
    verdicts.append((name, ok))
    say('VERDICT %-26s %s  %s' % (name, 'PASS' if ok else 'FAIL', detail))


def sh(m, cmd):
    return m.sh(cmd, check=False, timeout=300)[1].strip()


def root_mode(m):
    return sh(m, "awk '$2 == \"/\" {print $4}' /proc/mounts | cut -d, -f1")


def reboots(m):
    return int(sh(m, 'grep -c "STANDIN reboot" %s' % MLOG) or 0)


def games(m):
    return int(sh(m, 'wc -l < %s' % GLOG) or 0)


# 1. found on the network (the app's own scan; nothing told it the address)
t = time.time()
found = machine_scan.scan(nets=None)
hit = [f for f in found if str(f.get('address', '')).startswith(addr)]
verdict('found on the network', bool(hit) and hit[0].get('lets_in') and hit[0].get('game') == GAME,
        '%s in %.1f s' % ({k: v for k, v in hit[0].items() if k != 'host_key'} if hit else found, time.time() - t))
if hit and hit[0].get('host_key'):
    pad_ssh_key.remember_host(addr, 22, *hit[0]['host_key'])

# 2. status
m = remote_send.connect(addr)
rows = machine_care.status(m)
say('status:', rows)
verdict('status', machine_care.kind(m) == 'bof' and any(v == GAME for _k, v in rows), str(rows[:5]))

# the machine as if a different build of the game were on it: a few bytes of the program changed (size kept)
rec = remote_send_jjp.read_set(UPD)
want = {f['path']: f for f in rec['files']}
say('record: %d entries: %s' % (len(rec['files']), sorted(want)))
sh(m, "mount -o remount,rw / && printf 'PAD-2157 OLDER BUILD' | dd of=%s bs=1 seek=4096 conv=notrunc 2>/dev/null;"
      " mount -o remount,ro /" % PROG)
before_prog = sh(m, 'sha1sum %s | cut -c1-40' % PROG)
say('setup: the machine program now', before_prog, 'the update has', want[PROG]['sha1'], 'root', root_mode(m))
g0, r0, inode0 = games(m), reboots(m), sh(m, 'stat -c %%i %s' % PROG)
m.close()

# 3. Send: the app's own run (SendPipeline -> send_image -> remote_send_jjp.send_build)
res = {}
t = time.time()
p = remote_send.SendPipeline(UPD, addr, lambda msg, lvl='info': say('  send log:', msg),
                             lambda *a: None, lambda *a: None, lambda ok, s: res.update(ok=ok, s=s))
p.run()
say('send result (%.0f s):' % (time.time() - t), res)
m = remote_send.connect(addr)
time.sleep(3)
after_prog = sh(m, 'sha1sum %s | cut -c1-40' % PROG)
ledger = remote_send_jjp.read_ledger(m)
verdict('send as a delta', bool(res.get('ok')) and after_prog == want[PROG]['sha1'] != before_prog
        and 'Sent 1 changed file' in res.get('s', ''), res.get('s', ''))
new_games = sh(m, 'tail -n +%d %s' % (g0 + 1, GLOG))
verdict('game restarted on it', bool(new_games) and 'inode %s ' % inode0 not in new_games.splitlines()[-1]
        and reboots(m) == r0, new_games.replace('\n', ' | '))
verdict('no reboot, no hold left', reboots(m) == r0 and sh(m, 'ls /run/pad-hold 2>&1 | grep -c "No such"') == '1',
        'reboots %d -> %d' % (r0, reboots(m)))
verdict('root read-only again', root_mode(m) == 'ro', root_mode(m))
verdict('original kept', ledger.get('paths', {}).get(PROG) == 'saved'
        and sh(m, 'sha1sum /var/lib/pad/send/orig%s | cut -c1-40' % PROG) == before_prog, json.dumps(ledger)[:200])
verdict('owner kept', sh(m, 'stat -c "%%U %%a" %s' % PROG) == 'pinball 755', sh(m, 'stat -c "%%U %%a" %s' % PROG))
m.close()

# 4. the same update again: nothing to send
res2 = {}
p = remote_send.SendPipeline(UPD, addr, lambda msg, lvl='info': None, lambda *a: None, lambda *a: None,
                             lambda ok, s: res2.update(ok=ok, s=s))
p.run()
verdict('second send no-op', bool(res2.get('ok')) and 'nothing to send' in res2.get('s', ''), res2.get('s', ''))

# 5. logs, and what a replay makes of them (the vendor's updater emptied the game's log folder: the game writes one)
m = remote_send.connect(addr)
sh(m, "mount -o remount,rw / && echo 'stand-in game log' > %s/logs/godot.log; mount -o remount,ro /" % UD)
zpath = os.path.join(OUT, '%s-logs.zip' % GAME)
n, size = machine_care.grab_logs(m, zpath)
names = zipfile.ZipFile(zpath).namelist()
verdict('logs pulled', 'report.txt' in names and 'app_userdata.tar' in names
        and any(x.endswith(UDN + '/logs/godot.log') for x in names), '%d files, %d bytes: %s' % (n, size, names))
say('report head:', zipfile.ZipFile(zpath).read('report.txt').decode('utf-8', 'replace')[:300])
logs = machine_replay.read_logs(zpath)
verdict('replay reads them', logs.maker == 'bof', machine_replay.why_no_games(logs))

# 6. settings, audits and scores: back up, change on the machine (a game played), restore
bpath = os.path.join(OUT, '%s-settings.zip' % GAME)
got = machine_care.backup_settings(m, bpath)
man = json.loads(zipfile.ZipFile(bpath).read(machine_care.MANIFEST))
verdict('settings backed up', got['game'] == GAME and 'app_userdata/%s/audits.dat' % UDN in man['files']
        and man.get('maker') == 'bof', '%s %s' % (got, sorted(man['files'])))
sh(m, "mount -o remount,rw / && echo 'games played 13' > %s/audits.dat && echo stray > %s/new-after-backup.cfg;"
      " mount -o remount,ro /" % (UD, UD))
g1, r1 = games(m), reboots(m)
r = machine_care.restore_settings(m, bpath, log=lambda *a: say('  restore log:', a[0]))
time.sleep(3)
back = sh(m, 'cd /home/pinball/.local/share/godot && find app_userdata -type f | sort | xargs sha1sum')
backed = {ln.split()[1]: ln.split()[0] for ln in back.splitlines()}
old = sh(m, 'tar tf /var/lib/pad/app_userdata.pad-old.tar | sort | tr "\\n" " "')
verdict('settings restored', backed == man['files'] and 'new-after-backup' in old
        and sh(m, 'cat %s/audits.dat' % UD) == 'games played 12', '%s; old kept: %s' % (r, old[:160]))
verdict('game back, root ro, no reboot', games(m) > g1 and root_mode(m) == 'ro' and reboots(m) == r1,
        '%s; root %s' % (sh(m, 'tail -n 1 %s' % GLOG), root_mode(m)))

# 7. restart the game from Machine care
before, r2 = games(m), reboots(m)
said = machine_care.restart_game(m)
time.sleep(3)
verdict('restart the game', said.startswith('PAD_SEND_RESTARTED') and games(m) > before and reboots(m) == r2,
        '%s; %s' % (said, sh(m, 'tail -n 1 %s' % GLOG)))

# 8. the machine says where it is (the scan finds it by name too)
try:
    say('announce:', network_apply.announce_to_machine(m))
except Exception as e:                      # noqa: BLE001 - recorded, not a verdict
    say('announce: %s: %s' % (type(e).__name__, e))
say('machine log tail:', sh(m, 'tail -n 8 %s' % MLOG))
m.close()

say('ALL', 'PASS' if all(ok for _n, ok in verdicts) else 'FAIL',
    '%d/%d' % (sum(ok for _n, ok in verdicts), len(verdicts)))
