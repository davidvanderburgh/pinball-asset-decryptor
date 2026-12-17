"""PAD-2157 proof, the client side: the app's own code against the P-ROC stand-in (netns padc, WSL python).

    ip netns exec padc env PYTHONPATH=/tmp/pad2157-py python3 client.py rm|ac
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

T = sys.argv[1]
OUT = '/mnt/c/tmp/PAD-2157/proc/proof-' + T
if T == 'rm':
    GAME, UPD = 'rick_and_morty', '/mnt/c/tmp/PAD-2157/proc/out/on/rm-gamecode-20220902.pkg'
    PROG = '/game/RickAndMorty/new_events.txt'                      # the file the update changed
    CONF, OWNERS = '/game/RickAndMorty/config', 'launch launch'
else:
    GAME, UPD = 'alice_cooper', '/mnt/c/tmp/PAD-2157/proc/out/on/ac-gamecode.pkg'
    PROG = '/game/code/WHATSNEW.txt'
    CONF, OWNERS = '/game/code/config', 'root root'
GLOG = '/standin/game.log'
MLOG = '/standin/machine.log'
addr = '192.168.78.50'
verdicts = []


def say(*a):
    print(*a, flush=True)


def verdict(name, ok, detail=''):
    verdicts.append((name, ok))
    say('VERDICT %-30s %s  %s' % (name, 'PASS' if ok else 'FAIL', detail))


def sh(m, cmd):
    return m.sh(cmd, check=False, timeout=300)[1].strip()


def root_mode(m):
    return sh(m, "awk '$2 == \"/\" {print $4}' /proc/mounts | tail -n 1 | cut -d, -f1")


def reboots(m):
    return int(sh(m, 'grep -c "STANDIN reboot" %s' % MLOG) or 0)


def games(m):
    return int(sh(m, 'grep -c "game started" %s' % GLOG) or 0)


def owners(m):
    return sh(m, 'stat -c "%%U" %s %s/game_user_data.yaml | tr "\\n" " "' % (CONF, CONF))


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
verdict('status', machine_care.kind(m) == 'spooky' and any(v == GAME for _k, v in rows), str(rows[:6]))

# the machine as if it had an older build: the file the update changed set back to something else
rec = remote_send_jjp.read_set(UPD)
want = {f['path']: f for f in rec['files']}
say('record: %d entries' % len(rec['files']))
own0 = sh(m, 'stat -c "%%U %%a" %s' % PROG)
sh(m, "mount -o remount,rw /; printf 'PAD-2157 OLDER BUILD' | dd of=%s bs=1 seek=100 conv=notrunc 2>/dev/null; "
      "sync; mount -o remount,ro /" % PROG)
before_prog = sh(m, 'sha1sum %s | cut -c1-40' % PROG)
say('setup: the machine file now', before_prog, 'the update has', want[PROG]['sha1'], 'root', root_mode(m), own0)
g0, r0 = games(m), reboots(m)
m.close()

# 3. Send: the app's own run (SendPipeline -> send_image -> remote_send_jjp.send_build)
res = {}
t = time.time()
p = remote_send.SendPipeline(UPD, addr, lambda msg, lvl='info': say('  send log:', msg),
                             lambda *a: None, lambda *a: None, lambda ok, s: res.update(ok=ok, s=s))
p.run()
say('send result (%.0f s):' % (time.time() - t), res)
m = remote_send.connect(addr)
time.sleep(10)
after_prog = sh(m, 'sha1sum %s | cut -c1-40' % PROG)
ledger = remote_send_jjp.read_ledger(m)
verdict('send as a delta', bool(res.get('ok')) and after_prog == want[PROG]['sha1'] != before_prog
        and 'Sent 1 changed file' in res.get('s', ''), res.get('s', ''))
new_games = sh(m, 'grep "game started" %s | tail -n +%d' % (GLOG, g0 + 1))
verdict('game restarted on it', len(new_games.splitlines()) == 1 and reboots(m) == r0,
        new_games.replace('\n', ' | '))
verdict('no reboot, no hold left', reboots(m) == r0 and sh(m, 'ls /run/pad-hold 2>&1 | grep -c "No such"') == '1'
        and sh(m, 'ls /run/getty.off 2>&1 | grep -c "No such"') == '1', 'reboots %d -> %d' % (r0, reboots(m)))
verdict('root read-only again', root_mode(m) == 'ro', root_mode(m))
verdict('original kept', ledger.get('paths', {}).get(PROG) == 'saved'
        and sh(m, 'sha1sum /var/lib/pad/send/orig%s | cut -c1-40' % PROG) == before_prog, json.dumps(ledger)[:200])
verdict('owner kept', sh(m, 'stat -c "%%U %%a" %s' % PROG) == own0, '%s -> %s' % (own0, sh(m, 'stat -c "%%U %%a" %s' % PROG)))
m.close()

# 4. the same update again: nothing to send
res2 = {}
p = remote_send.SendPipeline(UPD, addr, lambda msg, lvl='info': None, lambda *a: None, lambda *a: None,
                             lambda ok, s: res2.update(ok=ok, s=s))
p.run()
verdict('second send no-op', bool(res2.get('ok')) and 'nothing to send' in res2.get('s', ''), res2.get('s', ''))

# 5. logs, and what a replay makes of them
m = remote_send.connect(addr)
zpath = os.path.join(OUT, T + '-logs.zip')
n, size = machine_care.grab_logs(m, zpath)
names = zipfile.ZipFile(zpath).namelist()
verdict('logs pulled', 'report.txt' in names and any(x.endswith('log.txt') for x in names),
        '%d files, %d bytes: %s' % (n, size, names))
say('report head:', zipfile.ZipFile(zpath).read('report.txt').decode('utf-8', 'replace')[:300])
logs = machine_replay.read_logs(zpath)
verdict('replay reads them', logs.maker == 'spooky', machine_replay.why_no_games(logs))

# 6. settings: back up, change on the machine (a game played), restore.  (Alice Cooper's update brings none back:
# the game writes them as it runs.)
sh(m, "[ -f {c}/game_user_data.yaml ] || {{ echo 'games_played: 12  # Morty' > {c}/game_user_data.yaml && "
      "chown {o} {c}/game_user_data.yaml; }}".format(c=CONF, o=OWNERS.replace(' ', ':')))
bpath = os.path.join(OUT, T + '-settings.zip')
got = machine_care.backup_settings(m, bpath)
man = json.loads(zipfile.ZipFile(bpath).read(machine_care.MANIFEST))
key = CONF.lstrip('/') + '/game_user_data.yaml'
verdict('settings backed up', got['game'] == GAME and key in man['files'] and man.get('maker') == 'spooky',
        '%s %s' % (got, sorted(man['files'])))
saved = sh(m, 'cat %s/game_user_data.yaml' % CONF)
sh(m, "echo 'games_played: 13' > %s/game_user_data.yaml && echo stray > %s/game_user_new-after-backup.yaml" % (CONF, CONF))
g1, r1, own = games(m), reboots(m), owners(m)
r = machine_care.restore_settings(m, bpath, log=lambda *a: say('  restore log:', a[0]))
time.sleep(10)
old = sh(m, 'tar tf /var/lib/pad/game-settings.pad-old.tar | sort | tr "\\n" " "')
verdict('settings restored', sh(m, 'cat %s/game_user_data.yaml' % CONF) == saved
        and 'new-after-backup' in old and sh(m, 'ls %s/game_user_new-after-backup.yaml 2>&1 | grep -c "No such"' % CONF) == '1'
        and owners(m).strip() == own.strip() == OWNERS, '%s; data %r; owners %r -> %r; old kept: %s'
        % (r, sh(m, 'cat %s/game_user_data.yaml' % CONF), own, owners(m), old[:300]))
verdict('game back, root ro, no reboot', games(m) > g1 and root_mode(m) == 'ro' and reboots(m) == r1,
        '%s; root %s' % (sh(m, 'tail -n 1 %s' % GLOG), root_mode(m)))

# 7. restart the game from Machine care
before, r2 = games(m), reboots(m)
said = machine_care.restart_game(m)
time.sleep(10)
verdict('restart the game', said.startswith('PAD_SEND_RESTARTED') and games(m) > before and reboots(m) == r2,
        '%s; %s' % (said, sh(m, 'tail -n 1 %s' % GLOG)))

# 8. the machine says where it is (the scan finds it by name too)
try:
    say('announce:', network_apply.announce_to_machine(m))
except Exception as e:                      # noqa: BLE001 - recorded, not a verdict
    say('announce: %s: %s' % (type(e).__name__, e))
say('machine log tail:', sh(m, 'tail -n 10 %s' % MLOG))
m.close()

say('ALL', 'PASS' if all(ok for _n, ok in verdicts) else 'FAIL',
    '%d/%d' % (sum(ok for _n, ok in verdicts), len(verdicts)))
