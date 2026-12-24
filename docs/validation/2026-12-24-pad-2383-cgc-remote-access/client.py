"""client.py build | run : PAD-2383's stand-in proof, the app's own code on this PC (the pattern of PAD-1795's shot script).

build: three real Writes of Medieval Madness that trust the throwaway key made here: v1 (goes on the stand-in),
v2 (one sound changed, the scores posted elsewhere), v3 (as v2, the score feed off).
run:   a server on 127.0.0.1 lets that key in if the card's own trusted keys have it, and runs every command, and the
card's own file helper, inside the stand-in (machine.sh, in.sh); then connect, status, Send, logs, restart."""
import hashlib, json, os, shutil, socket, subprocess, sys, tempfile, threading, time, zipfile
from pathlib import Path
sys.path.insert(0, os.getcwd())
HERE = Path(__file__).resolve().parent; ART = HERE.parent.parent; B = ART / 'build' / 'login'; B.mkdir(exist_ok=True)
from pinball_decryptor.core import pad_ssh_key
pad_ssh_key.KEY_DIR = str(B / 'client')
from pinball_decryptor.core import card_extras, checksums, machine_care, machine_replay, maker_machines, remote_send, remote_send_jjp, ssh_cgc
from pinball_decryptor.plugins.cgc import pipeline as P
from pinball_decryptor.plugins.cgc.formats import _ext4_lookup
from pinball_decryptor.plugins.stern import score_feed as SF
import paramiko
IMG = 'E:/D-drive backup 2026-12-23/Pinball/images/CGC/MedievalMadness300Installer.img'
WAV = 'appdata/wav48000/MM_40DEB2.wav'
pad_ssh_key.ensure()
PUB = Path(pad_ssh_key.__dict__['KEY_DIR'], pad_ssh_key.KEY_NAME + '.pub').read_text().strip()
ROOT = '/home/debian/emumm'
out = lambda v: str(B / ('MedievalMadness300Installer-%s.img' % v))


def build():
    with open(IMG, 'rb') as f:
        r, root = ssh_cgc._game_partition(f, IMG)
        stock = r.read_file_bytes(r.read_inode(_ext4_lookup(r, root + '/' + WAV)))
    new = bytearray(stock); new[5000:9000] = bytes(4000)
    def one(v, feed, url, data):
        proj = B / ('proj_' + v); (proj / WAV).parent.mkdir(parents=True, exist_ok=True); (proj / WAV).write_bytes(data)
        (proj / checksums.CHECKSUMS_FILE).write_text('%s\t%s\n' % (WAV, hashlib.md5(stock).hexdigest()))
        card_extras.save(str(proj), True, PUB); SF.save(str(proj), feed, url); res = []
        P.WritePipeline(IMG, str(proj), out(v), lambda *a: None, lambda *a: None, lambda *a: None, lambda ok, m: res.append((ok, m)), update=False).run()
        print(v, res[0][0], '' if res[0][0] else res, [e['path'] for e in remote_send_jjp.read_set(out(v))['files']][-6:], flush=True)
    ts = [threading.Thread(target=one, args=a) for a in (('v1', True, 'http://10.9.9.1:8/a', stock), ('v2', True, 'http://10.9.9.1:8/b', bytes(new)), ('v3', False, 'http://10.9.9.1:8/b', bytes(new)))]
    [t.start() for t in ts]; [t.join() for t in ts]
    with open(out('v1'), 'rb') as f:
        r, _ = ssh_cgc._game_partition(f, out('v1')); src = r.f if hasattr(r, 'f') else next(v for v in vars(r).values() if hasattr(v, 'read_at') or hasattr(v, 'read'))
        n = r.blocks_count * r.block_size if hasattr(r, 'blocks_count') else src.size
        with open(B / 'v1.part', 'wb') as g:
            at = 0
            while at < n:
                b = src.read_at(at, min(8 << 20, n - at)); g.write(b); at += len(b)
    print('partition', n)


def wsl(p):
    p = os.path.abspath(p).replace('\\', '/'); return '/mnt/' + p[0].lower() + p[2:]


def inside(cmd_file):
    return subprocess.Popen(['wsl', '-d', 'Ubuntu', '-u', 'root', '-e', 'bash', wsl(str(HERE / 'in.sh')), wsl(cmd_file)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


class StandIn:
    def __init__(self):
        self.dir = tempfile.mkdtemp(dir=str(B)); self.n = 0; self.lock = threading.Lock(); self.cmds = 0; self.refused = 0
        self.key = paramiko.ECDSAKey.generate(); self.sock = socket.socket(); self.sock.bind(('127.0.0.1', 0)); self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.trusted = self.text('cat ' + ssh_cgc.SERVER_FILES['authorized_keys'])
        threading.Thread(target=self.accept, daemon=True).start()

    def file(self, text):
        with self.lock: self.n += 1; p = os.path.join(self.dir, 'c%d' % self.n)
        Path(p).write_bytes(text); return p

    def text(self, cmd):
        return inside(self.file(cmd.encode())).communicate()[0].decode()

    def accept(self):
        while True:
            try: c, _ = self.sock.accept()
            except OSError: return
            t = paramiko.Transport(c); t.add_server_key(self.key); st = self

            class I(paramiko.ServerInterface):
                def check_channel_request(self, kind, i): return paramiko.OPEN_SUCCEEDED if kind == 'session' else 1
                def get_allowed_auths(self, u): return 'publickey'
                def check_auth_publickey(self, u, k):
                    ok = u == 'root' and k.get_base64() in st.trusted; st.refused += not ok
                    return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED
                def check_channel_exec_request(self, ch, cmd): threading.Thread(target=st.run, args=(ch, cmd), daemon=True).start(); return True
                def check_channel_subsystem_request(self, ch, name):
                    if name != 'sftp': return False
                    threading.Thread(target=st.run, args=(ch, b'exec ' + ssh_cgc.SERVER_FILES['sftp-server'].encode()), daemon=True).start(); return True
            try: t.start_server(server=I())
            except Exception as e: print('stand-in: handshake', e)

    def run(self, ch, cmd):
        self.cmds += 1; p = inside(self.file(cmd))
        def feed():
            try:
                while True:
                    d = ch.recv(65536)
                    if not d: break
                    p.stdin.write(d); p.stdin.flush()
            except Exception: pass
            try: p.stdin.close()
            except Exception: pass
        def err():
            for d in iter(lambda: p.stderr.read1(65536), b''): ch.sendall_stderr(d)
        threading.Thread(target=feed, daemon=True).start(); e = threading.Thread(target=err, daemon=True); e.start()
        try:
            for d in iter(lambda: p.stdout.read1(65536), b''): ch.sendall(d)
            rc = p.wait(); e.join(5); ch.send_exit_status(rc)
        except OSError: p.kill()
        ch.close()


def run():
    ver = []
    def v(name, ok, detail=''): ver.append(bool(ok)); print('VERDICT %-28s %s  %s' % (name, 'PASS' if ok else 'FAIL', str(detail)[:420]), flush=True)
    st = StandIn(); addr = '127.0.0.1:%d' % st.port
    sh = lambda c: st.text(c).strip()
    games = lambda: int(sh('grep -c "game started" /standin/game.log') or 0)
    good = pad_ssh_key.KEY_DIR; pad_ssh_key.KEY_DIR = str(B / 'other'); pad_ssh_key.ensure()
    try: remote_send.connect(addr).close(); v('a strange key is refused', False)
    except remote_send.SendError as e: v('a strange key is refused', st.refused, e)
    pad_ssh_key.KEY_DIR = good
    m = remote_send.connect(addr); rows = machine_care.status(m)
    v('login and status', machine_care.kind(m) == 'cgc' and any(x == 'mm_remake' for _, x in rows), rows)
    def send(which):
        res = {}; t = time.time(); log = []
        remote_send.SendPipeline(out(which), addr, lambda msg, lvl='info': log.append(msg), lambda *a: None, lambda *a: None, lambda ok, s: res.update(ok=ok, s=s), backup_keep=5).run()
        print('  send', which, '%.0f s' % (time.time() - t), res); [print('    ', x[:200]) for x in log[-14:]]
        return res
    sha = lambda p: sh('sha1sum %s | cut -c1-40' % p)
    rec = {f['path']: f for f in remote_send_jjp.read_set(out('v2'))['files']}; cfg = ROOT + '/pad_mods/scorefeed.cfg'; wav = ROOT + '/' + WAV
    own = sh('stat -c "%U %a" ' + wav); g0 = games(); had = sha(wav)
    r = send('v2'); time.sleep(6)
    v('Send, changed files only', r.get('ok') and sha(wav) == rec[wav]['sha1'] != had and sha(cfg) == rec[cfg]['sha1'], r.get('s'))
    v('the game was started again', games() == g0 + 1 and sh('ls /run/pad-hold 2>&1 | grep -c "No such"') == '1', '%d -> %d' % (g0, games()))
    v('owner and mode kept', sh('stat -c "%U %a" ' + wav) == own, own)
    r = send('v2'); v('second Send has nothing to do', r.get('ok') and 'nothing to send' in r.get('s', ''), r.get('s'))
    r = send('v3'); time.sleep(6)
    v('Send takes the feed off', r.get('ok') and 'restarted' in r.get('s', '') and 'BIN_NAME=./emumm' in sh('cat %s/service.sh' % ROOT) and 'cgc_feed' not in sh('cat %s/service.sh' % ROOT), r.get('s'))
    z = str(B / 'logs.zip'); n = machine_care.grab_logs(m, z); names = zipfile.ZipFile(z).namelist()
    v('logs', 'report.txt' in names and any('pad-remote.log' in x for x in names), (n, names))
    print('  report:', zipfile.ZipFile(z).read('report.txt').decode('utf-8', 'replace')[:900])
    lg = machine_replay.read_logs(z); v('game history says why not', lg.maker == 'cgc', machine_replay.why_no_games(lg))
    try: machine_care.backup_settings(m, str(B / 's.zip')); v('settings backup says why not', False)
    except machine_care.CareError as e: v('settings backup says why not', 'memory chip' in str(e), e)
    g1 = games()
    try: said = machine_care.restart_game(m)
    except Exception as e: said = repr(e)
    time.sleep(6); v('restart the game', games() == g1 + 1, said)
    m.close(); print('%d of %d pass, %d commands' % (sum(ver), len(ver), st.cmds)); shutil.rmtree(st.dir, ignore_errors=True)


if __name__ == '__main__':
    build() if sys.argv[1] == 'build' else run()
