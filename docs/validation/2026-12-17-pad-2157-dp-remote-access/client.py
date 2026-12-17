"""PAD-2157 proof, the client side: the app's own code against The Big Lebowski stand-in (netns padc, WSL python).

    ip netns exec padc env PYTHONPATH=/var/tmp/pad2157-py python3 client.py
"""
import json
import os
import sys
import time
import zipfile

WT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, WT)
from pinball_decryptor.core import pad_ssh_key  # noqa: E402

pad_ssh_key.KEY_DIR = '/var/tmp/pad2157-client/remote_access'      # the throwaway key, never this PC's own
from pinball_decryptor.core import (machine_care, machine_replay, machine_scan, network_apply,  # noqa: E402
                                    remote_send, remote_send_jjp)

T = 'tbl'
OUT = '/mnt/c/tmp/PAD-2157/dp/proof'
UPD = '/mnt/c/tmp/PAD-2157/dp/out/on/TBL-v1.15.zip'       # the built update, its Send record beside it
GAME = remote_send_jjp.read_set(UPD)['game']
G = '/home/dp/game/1.16'
PROG = G + '/config/keyboard.yaml'                              # the file the update changed
CONF, OWNERS = G + '/database', 'dp dp'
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


def logins(m):
    return int(sh(m, 'grep -c "dp logged in" %s' % MLOG) or 0)


def games(m):
    return int(sh(m, 'grep -c "game started" %s' % GLOG) or 0)


def owners(m):
    return sh(m, 'stat -c "%%U %%G" %s/database.db' % CONF)


# 1. found on the network (the app's own scan; nothing told it the address)
t = time.time()
found = machine_scan.scan(nets=None)
hit = [f for f in found if str(f.get('address', '')).startswith(addr)]
verdict('found on the network', bool(hit) and hit[0].get('lets_in') and hit[0].get('game') == GAME,
        '%s in %.1f s' % ({k: v for k, v in hit[0].items() if k != 'host_key'} if hit else found, time.time() - t))
if hit and hit[0].get('host_key'):
    pad_ssh_key.remember_host(addr, 22, *hit[0]['host_key'])

# 2. status, as dp
m = remote_send.connect(addr)
rows = machine_care.status(m)
say('status:', rows)
verdict('status', machine_care.kind(m) == 'dp' and m.user == 'dp' and sh(m, 'id -un') == 'dp'
        and any(str(v).split()[:1] == [GAME] for _k, v in rows), 'user %s; %s' % (m.user, rows[:8]))

# the machine as if it had an older build: the file the update changed set back to something else
rec = remote_send_jjp.read_set(UPD)
want = {f['path'].replace('@GAME@', G): f for f in rec['files']}      # the folder, as the Send fills it in
say('record: %d entries' % len(rec['files']))
own0 = sh(m, 'stat -c "%%U %%a" %s' % PROG)
sh(m, "printf 'PAD-2157 OLDER BUILD\\n' >> %s" % PROG)
before_prog = sh(m, 'sha1sum %s | cut -c1-40' % PROG)
say('setup: the machine file now', before_prog, 'the update has', want[PROG]['sha1'], own0)
g0, l0 = games(m), logins(m)
m.close()

# 3. Send: the app's own run (SendPipeline -> send_image -> remote_send_jjp.send_build)
res = {}
t = time.time()
p = remote_send.SendPipeline(UPD, addr, lambda msg, lvl='info': say('  send log:', msg),
                             lambda *a: None, lambda *a: None, lambda ok, s: res.update(ok=ok, s=s))
p.run()
say('send result (%.0f s):' % (time.time() - t), res)
m = remote_send.connect(addr)
time.sleep(8)
after_prog = sh(m, 'sha1sum %s | cut -c1-40' % PROG)
ledger = remote_send_jjp.read_ledger(m)
verdict('send as a delta', bool(res.get('ok')) and after_prog == want[PROG]['sha1'] != before_prog
        and 'Sent 1 changed file' in res.get('s', ''), res.get('s', ''))
new_games = sh(m, 'grep "game started" %s | tail -n +%d' % (GLOG, g0 + 1))
verdict('game restarted on it', len(new_games.splitlines()) == 1 and logins(m) == l0,
        new_games.replace('\n', ' | '))
verdict('no hold left', sh(m, 'ls /tmp/pad-hold 2>&1 | grep -c "No such"') == '1', sh(m, 'ls -la /tmp | head -n 12'))
verdict('original kept', ledger.get('paths', {}).get(PROG) == 'saved'
        and sh(m, 'sha1sum /var/lib/pad/send/orig%s | cut -c1-40' % PROG) == before_prog,
        json.dumps(ledger)[:200] + '; ' + sh(m, 'ls -d /home/dp/.pad/lib/send 2>&1'))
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
verdict('logs pulled', 'report.txt' in names and any(x.endswith('run.log') for x in names),
        '%d files, %d bytes: %s' % (n, size, names))
say('report head:', zipfile.ZipFile(zpath).read('report.txt').decode('utf-8', 'replace')[:300])
logs = machine_replay.read_logs(zpath)
verdict('replay reads them', logs.maker == 'dp', machine_replay.why_no_games(logs))

# 6. settings: back up, change on the machine (a game played), restore
bpath = os.path.join(OUT, T + '-settings.zip')
got = machine_care.backup_settings(m, bpath)
man = json.loads(zipfile.ZipFile(bpath).read(machine_care.MANIFEST))
key = [k for k in man['files'] if k.endswith('database/database.db')]
key = key[0] if key else 'database/database.db'
verdict('settings backed up', got['game'] == GAME and key in man['files'] and man.get('maker') == 'dp',
        '%s %s' % (got, sorted(man['files'])[:8]))
saved = sh(m, 'sha1sum %s/database.db | cut -c1-40' % CONF)
sh(m, "printf 'games played: 13' >> %s/database.db && echo stray > %s/new-after-backup.txt" % (CONF, CONF))
g1, l1, own = games(m), logins(m), owners(m)
r = machine_care.restore_settings(m, bpath, log=lambda *a: say('  restore log:', a[0]))
time.sleep(8)
old = sh(m, 'tar tf /var/lib/pad/database.pad-old.tar | sort | tr "\\n" " "')
verdict('settings restored', sh(m, 'sha1sum %s/database.db | cut -c1-40' % CONF) == saved
        and 'new-after-backup' in old and sh(m, 'ls %s/new-after-backup.txt 2>&1 | grep -c "No such"' % CONF) == '1'
        and owners(m) == own == OWNERS, '%s; owners %r -> %r; old kept: %s' % (r, own, owners(m), old[:300]))
verdict('game back, no new login', games(m) > g1 and logins(m) == l1, sh(m, 'tail -n 1 %s' % GLOG))

# 7. restart the game from Machine care
before, l2 = games(m), logins(m)
said = machine_care.restart_game(m)
time.sleep(8)
verdict('restart the game', said.startswith('PAD_SEND_RESTARTED') and games(m) > before and logins(m) == l2,
        '%s; %s' % (said, sh(m, 'tail -n 1 %s' % GLOG)))

# 8. the machine says where it is: not as dp (its network settings are root's)
try:
    say('announce:', network_apply.announce_to_machine(m))
except Exception as e:                      # noqa: BLE001 - recorded, not a verdict
    say('announce: %s: %s' % (type(e).__name__, e))
say('machine log tail:', sh(m, 'tail -n 6 %s' % MLOG))
m.close()

say('ALL', 'PASS' if all(ok for _n, ok in verdicts) else 'FAIL',
    '%d/%d' % (sum(ok for _n, ok in verdicts), len(verdicts)))
