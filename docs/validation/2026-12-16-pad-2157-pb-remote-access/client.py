"""PAD-2157 proof, the client side: the app's own code against the Queen stand-in (netns padc, WSL python).

    ip netns exec padc env PYTHONPATH=/tmp/pad2157-py python3 client.py <the built update>
"""
import hashlib
import io
import json
import os
import sys
import tarfile
import time
import zipfile

WT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, WT)
from pinball_decryptor.core import pad_ssh_key  # noqa: E402

pad_ssh_key.KEY_DIR = '/tmp/pad2157-client/remote_access'      # the throwaway key, never this PC's own
from pinball_decryptor.core import (machine_care, machine_replay, machine_scan, network_apply,  # noqa: E402
                                    remote_send, remote_send_jjp)

UPD = sys.argv[1]
STOCK_UPD = '/mnt/d/Pinball/images/Pinball Brothers/pbq0210G.upd'
OUT = '/mnt/c/tmp/PAD-2157/proof'
SND = '/game/queen/audio/Audio_Master_Files/Service_Down.ogg'
LOG = '/mnt/log/standin-game.log'
addr = '192.168.78.50'
verdicts = []


def say(*a):
    print(*a, flush=True)


def verdict(name, ok, detail=''):
    verdicts.append((name, ok))
    say('VERDICT %-24s %s  %s' % (name, 'PASS' if ok else 'FAIL', detail))


def sh(m, cmd):
    return m.sh(cmd, check=False)[1].strip()


# 1. found on the network (the app's own scan; nothing told it the address)
t = time.time()
found = machine_scan.scan(nets=None)
hit = [f for f in found if str(f.get('address', '')).startswith(addr)]
verdict('found on the network', bool(hit) and hit[0].get('lets_in') and hit[0].get('game') == 'queen',
        '%s in %.1f s' % ({k: v for k, v in hit[0].items() if k != 'host_key'} if hit else found, time.time() - t))
if hit and hit[0].get('host_key'):
    pad_ssh_key.remember_host(addr, 22, *hit[0]['host_key'])

# 2. status
m = remote_send.connect(addr)
rows = machine_care.status(m)
say('status:', rows)
verdict('status', machine_care.kind(m) == 'pb' and ('Game on the card', 'queen') in rows, str(rows[:4]))
# the machine as installed from an update with remote access alone: the update's own sound (the stock one)
with tarfile.open(STOCK_UPD, 'r:gz') as tf:
    stock = tf.extractfile('./' + SND.lstrip('/')).read()
assert hashlib.sha1(stock).hexdigest().startswith('2d552d6b'), hashlib.sha1(stock).hexdigest()
with m.sftp.open(SND, 'wb') as f:
    f.write(stock)
m.sh('rm -rf /var/lib/pad/send /var/lib/pad/nvram.pad-old.tar', check=False)
say('setup: stock sound back on the machine; restart:', m.restart_game())
time.sleep(3)
before_snd = sh(m, 'sha1sum %s | cut -c1-40' % SND)
before_game = sh(m, 'cat %s' % LOG)
m.close()

# 3. Send: the app's own run (SendPipeline -> send_image -> remote_send_jjp.send_build)
rec = remote_send_jjp.read_set(UPD)
want = {f['path']: f for f in rec['files']}
say('record: %d entries: %s' % (len(rec['files']), sorted(want)))
res = {}
p = remote_send.SendPipeline(UPD, addr, lambda msg, lvl='info': say('  send log:', msg),
                             lambda *a: None, lambda *a: None, lambda ok, s: res.update(ok=ok, s=s))
p.run()
say('send result:', res)
m = remote_send.connect(addr)
after_snd = sh(m, 'sha1sum %s | cut -c1-40' % SND)
time.sleep(3)
after_game = sh(m, 'cat %s' % LOG)
ledger = remote_send_jjp.read_ledger(m)
verdict('send as a delta', bool(res.get('ok')) and after_snd == want[SND]['sha1'] != before_snd
        and 'Sent 1 changed file' in res.get('s', ''), res.get('s', ''))
new_lines = [ln for ln in after_game.splitlines() if ln not in before_game.splitlines()]
verdict('game restarted on it', any(want[SND]['sha1'][:12] in ln for ln in new_lines), ' | '.join(new_lines))
verdict('original kept', ledger.get('paths', {}).get(SND) == 'saved'
        and sh(m, 'sha1sum /var/lib/pad/send/orig%s | cut -c1-40' % SND) == before_snd, json.dumps(ledger)[:200])
m.close()

# 4. the same update again: nothing to send
res2 = {}
p = remote_send.SendPipeline(UPD, addr, lambda msg, lvl='info': None, lambda *a: None, lambda *a: None,
                             lambda ok, s: res2.update(ok=ok, s=s))
p.run()
verdict('second send no-op', bool(res2.get('ok')) and 'nothing to send' in res2.get('s', ''), res2.get('s', ''))

# 5. logs, and what a replay makes of them
m = remote_send.connect(addr)
zpath = os.path.join(OUT, 'queen-logs.zip')
n, size = machine_care.grab_logs(m, zpath)
names = zipfile.ZipFile(zpath).namelist()
verdict('logs pulled', 'report.txt' in names and 'mnt/log/pinprog.log' in names and 'dmesg.txt' in names
        and 'nvram.tar' in names, '%d files, %d bytes: %s' % (n, size, names))
say('report head:', zipfile.ZipFile(zpath).read('report.txt').decode('utf-8', 'replace')[:300])
logs = machine_replay.read_logs(zpath)
verdict('replay reads them', logs.maker == 'pb', machine_replay.why_no_games(logs))

# 6. settings, audits and scores: back up, change on the machine (a game played), restore
bpath = os.path.join(OUT, 'queen-settings.zip')
got = machine_care.backup_settings(m, bpath)
man = json.loads(zipfile.ZipFile(bpath).read(machine_care.MANIFEST))
verdict('settings backed up', got['game'] == 'queen' and 'nvram/queen.nvr' in man['files']
        and man.get('maker') == 'pb', '%s %s' % (got, sorted(man['files'])))
sh(m, "printf 'XXX' | dd of=/game/queen/nvram/queen.nvr bs=1 seek=100 conv=notrunc 2>/dev/null;"
      " echo stray > /game/queen/nvram/new-after-backup.nvr")
changed = sh(m, 'sha1sum /game/queen/nvram/queen.nvr | cut -c1-40')
game_before = int(sh(m, 'wc -l < %s' % LOG))
r = machine_care.restore_settings(m, bpath, log=lambda *a: say('  restore log:', a[0]))
time.sleep(3)
back = sh(m, 'cd /game/queen && find nvram -type f | sort | xargs sha1sum')
backed = {ln.split()[1]: ln.split()[0] for ln in back.splitlines()}
old = sh(m, 'tar tf /var/lib/pad/nvram.pad-old.tar | sort | tr "\\n" " "')
verdict('settings restored', backed == man['files'] and backed['nvram/queen.nvr'] != changed
        and 'new-after-backup' in old, '%s; old kept: %s' % (r, old[:160]))
verdict('game back after restore', int(sh(m, 'wc -l < %s' % LOG)) > game_before, sh(m, 'tail -n 1 %s' % LOG))

# 7. restart the game from Machine care
before = int(sh(m, 'wc -l < %s' % LOG))
said = machine_care.restart_game(m)
time.sleep(3)
verdict('restart the game', said.startswith('PAD_SEND_RESTARTED') and int(sh(m, 'wc -l < %s' % LOG)) > before,
        said)

# 8. a backup from another maker's machine is refused
jpath = os.path.join(OUT, 'jjp-like.zip')
src = io.BytesIO()
with zipfile.ZipFile(bpath) as b, tarfile.open(fileobj=io.BytesIO(b.read('nvram.tar'))) as t, \
        tarfile.open(fileobj=src, mode='w') as t2:
    for mem in t.getmembers():
        data = t.extractfile(mem).read() if mem.isfile() else None
        mem.name = 'perm' + mem.name[len('nvram'):]
        t2.addfile(mem, io.BytesIO(data) if data is not None else None)
with zipfile.ZipFile(jpath, 'w') as z:
    z.writestr(machine_care.MANIFEST, json.dumps(dict(man, maker='jjp', root='perm', files={
        'perm' + k[len('nvram'):]: v for k, v in man['files'].items()})))
    z.writestr('perm.tar', src.getvalue())
try:
    machine_care.restore_settings(m, jpath)
    verdict('other maker refused', False, 'it was put on')
except machine_care.CareError as e:
    verdict('other maker refused', 'Jersey Jack' in str(e) and 'Pinball Brothers' in str(e), str(e))

# 9. the machine says where it is (the scan finds it by name too)
try:
    said = network_apply.announce_to_machine(m)
    say('announce:', said)
except Exception as e:                      # noqa: BLE001 - recorded, not a verdict
    say('announce: %s: %s' % (type(e).__name__, e))
m.close()

say('ALL', 'PASS' if all(ok for _n, ok in verdicts) else 'FAIL',
    '%d/%d' % (sum(ok for _n, ok in verdicts), len(verdicts)))
