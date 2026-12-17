"""PAD-1794: the machine sends its own crash reports (core/machine_cloud.py, resources/remote/pad-cloud.sh, the
worker's /v1/machine/reports)."""
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import zipfile

import pytest

from pinball_decryptor.core import machine_cloud as MC
from pinball_decryptor.core import machine_history as H

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKER = os.path.join(ROOT, 'tools', 'donations_worker')


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(H, 'root', lambda: str(tmp_path / 'machine_history'))
    monkeypatch.setattr(MC, '_maker_path', lambda: str(tmp_path / 'pad_maker.key'))
    return tmp_path


class FakeCard:
    """A machine over remote access: what was run, and the files written through sftp."""

    def __init__(self, can=True, last='', spike3=False):
        self.ran, self.files, self.can, self.last, self.spike3 = [], {}, can, last, spike3
        card = self

        class _F(io.BytesIO):
            def __init__(self, path):
                super().__init__()
                self.path = path

            def __exit__(self, *a):
                card.files[self.path] = self.getvalue()
                return False

        class _Sftp:
            def open(self, path, mode):
                return _F(path)
        self.sftp = _Sftp()

    def sh(self, script, timeout=60, check=False):
        self.ran.append(script)
        out = []
        if 'jjpe/gen1' in script:
            out.append('stern')
        if 'command -v openssl' in script and self.can:
            out.append('PAD_CAN /etc/init.d' if self.spike3 else 'PAD_CAN')
        if 'remount,rw / 2>&1 && echo PAD_RW' in script:
            out.append('PAD_RW')
        if script.startswith('sha1sum '):
            for p in re.findall(r"'([^']+)'", script):
                out.append('%s  %s' % (hashlib.sha1(self.files[p]).hexdigest(), p))
        if 'echo PAD_PUT' in script:
            for t in re.findall(r"mv -f '([^']+)' '([^']+)'", script):
                self.files[t[1]] = self.files.pop(t[0])
            for p in re.findall(r"rm -f '([^']+)'", script):
                self.files.pop(p, None)
            out.append('PAD_PUT')
        if 'echo PAD_STARTED' in script:
            out.append('PAD_STARTED')
        if 'PAD_LAST' in script:
            if MC.CFG in self.files:
                share = re.search(rb'^share (\d)', self.files[MC.CFG], re.M).group(1).decode()
                out.append('PAD_ON %s' % share)
            out.append('PAD_LAST %s' % self.last)
        if ' once' in script:
            out.append(self.last)
        return 0, '\n'.join(out) + '\n'


def test_turning_it_on_puts_the_uploader_its_key_and_the_boot_link_on_the_card(store):
    card = FakeCard()
    mid = MC.turn_on(card, share=True, mid='m1', server='https://example.test')
    assert mid == 'm1'
    key = H.state('m1')['cloud_key']
    assert re.match(r'^[0-9a-f]{64}$', key)
    with open(MC.SCRIPT, 'rb') as f:
        assert card.files[MC.BIN] == f.read().replace(b'\r\n', b'\n')
    cfg = card.files[MC.CFG].decode()
    assert 'url https://example.test/v1/machine/reports\n' in cfg
    assert 'key %s\n' % key in cfg and 'share 1\n' in cfg
    # the settings only root reads; the boot link to the script; the loop started; written read-only again
    assert any("chmod 600 '%s.pad-new'" % MC.CFG in s for s in card.ran)
    assert any("ln -sfn %s %s" % (MC.BIN, MC.LINK) in s and 'start' in s for s in card.ran)
    assert 'remount,ro' in card.ran[-2] or any('remount,ro' in s for s in card.ran[-3:])
    st = H.state('m1')
    assert st['cloud_on'] is True and st['cloud_share'] is True
    # on again keeps the key
    MC.turn_on(card, share=False, mid='m1', server='https://example.test')
    assert H.state('m1')['cloud_key'] == key
    assert b'share 0\n' in card.files[MC.CFG]


def test_turning_it_off_takes_it_all_off_the_card(store, monkeypatch):
    card = FakeCard()
    MC.turn_on(card, mid='m1', server='https://example.test')
    gone = []
    monkeypatch.setattr(MC, 'delete', lambda mid, server=None: gone.append(mid))
    MC.turn_off(card, mid='m1')
    assert MC.BIN not in card.files and MC.CFG not in card.files
    assert any("rm -f '%s'" % MC.LINK in s for s in card.ran)
    assert any('rm -rf %s' % MC.STATE_DIR in s for s in card.ran)
    assert gone == ['m1'] and H.state('m1')['cloud_on'] is False


def test_on_spike3_the_boot_link_goes_where_its_rcs_starts_things(store):
    """PAD-2147: a Spike 3 card has no /etc/rc5.d; its rcS starts /etc/init.d/S??* in order (the game at S95)."""
    assert "Spike 3" in MC.CAN and "/etc/rc5.d" in MC.CAN
    card = FakeCard(spike3=True)
    MC.turn_on(card, mid='m3', server='https://example.test')
    assert any("ln -sfn %s %s" % (MC.BIN, MC.LINK_S3) in s for s in card.ran)
    assert not any(MC.LINK in s for s in card.ran)
    MC.turn_off(card, mid='m3', forget=False)
    assert any("rm -f '%s'" % MC.LINK_S3 in s for s in card.ran) and MC.BIN not in card.files


def test_a_card_that_cannot_is_told_so_and_nothing_is_written(store):
    card = FakeCard(can=False)
    with pytest.raises(MC.CloudError, match='Spike 2'):
        MC.turn_on(card, mid='m1', server='https://example.test')
    assert not card.files and not H.state('m1').get('cloud_key')


def test_the_cards_last_try_in_words():
    assert MC.parse_last('1764600000 sent 3 201') == {'at': 1764600000, 'ok': True, 'count': 3, 'why': '201'}
    assert MC.parse_last('nonsense') is None
    assert 'last sent 3 reports' in MC.last_words(MC.parse_last('1764600000 sent 3 201'))
    assert "couldn't reach the server" in MC.last_words(MC.parse_last('1764600000 failed 1 no-network'))
    assert "certificate didn't check out" in MC.last_words(MC.parse_last('1764600000 failed 1 certificate'))
    assert MC.last_words(None) == 'The machine has not sent anything yet.'


def test_a_shared_mode_carries_its_makers_id_onto_the_card(store, tmp_path):
    a, b, c = (tmp_path / s for s in ('kaiju_rush', 'mine', 'bad slug'))
    for d in (a, b, c):
        d.mkdir()
    (a / MC.MAKER_FILE).write_text('1' * 32 + '\n')
    assert MC.makers_text({'kaiju_rush': str(a), 'mine': str(b)}) == 'kaiju_rush %s\n' % ('1' * 32)
    own = MC.maker_id(create=True)
    assert own == hashlib.sha256(MC.maker_key().encode()).hexdigest()[:32]
    assert MC.makers_text({'kaiju_rush': str(a), 'mine': str(b), 'bad slug': str(c)}) == \
        'kaiju_rush %s\nmine %s\n' % ('1' * 32, own)


def test_saving_modes_to_a_file_stamps_the_makers_id(store, tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import code_modes as CM
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    project = tmp_path / 'proj'
    for slug in ('mine', 'theirs'):
        (project / 'modes' / slug).mkdir(parents=True)
        (project / 'modes' / slug / (slug + '.c')).write_text('int x;\n')
    (project / 'modes' / 'theirs' / MC.MAKER_FILE).write_text('2' * 32 + '\n')
    monkeypatch.setattr(MP, 'list_modes', lambda p: ([], []))
    monkeypatch.setattr(CM, 'code_slugs', lambda p: ['mine', 'theirs'])
    monkeypatch.setattr(VMB, 'video_slugs', lambda p: [])
    monkeypatch.setattr(VMB, 'is_video', lambda p, s: False)
    out = tmp_path / 'm.zip'
    MP.export_modes(str(project), str(out))
    with zipfile.ZipFile(out) as z:
        assert 'modes/mine/maker.id' not in z.namelist()          # no maker key: nothing stamped
    own = MC.maker_id(create=True)
    MP.export_modes(str(project), str(out))
    with zipfile.ZipFile(out) as z:
        assert z.read('modes/mine/maker.id').decode().strip() == own
        assert z.read('modes/theirs/maker.id').decode().strip() == '2' * 32   # someone else's keeps theirs


# ---- the uploader itself, in a POSIX shell ---------------------------------------------------------------------------
def _posix_sh():
    if sys.platform == 'darwin' or os.name == 'nt':
        return None                                 # BSD sed/stat; on Windows "sh" is not the card's
    return shutil.which('dash') or shutil.which('sh')


@pytest.mark.skipif(not _posix_sh(), reason='needs a Linux shell (GNU sed and stat, as busybox has)')
def test_the_uploader_sends_crashes_hangs_and_a_daily_health_line_scrubbed(tmp_path):
    r = tmp_path / 'card'
    for d in ('usr/local/bin', 'dump/pad_crashes', 'run', 'usr/local/padmode', 'games'):
        (r / d).mkdir(parents=True)
    os.symlink('/games/godzilla_le-1_16_0', str(r / 'games' / 'game'))
    (r / 'usr/local/bin/pad-cloud.cfg').write_text('url https://example.test/v1/machine/reports\nkey %s\napp a\n'
                                                   'share 1\n' % ('k' * 64))
    crash = r / 'dump/pad_crashes/crash-01.txt'
    crash.write_text('number: 1\ntime: 1764600000\nmode: kaiju_rush (in the callback of kaiju_rush)\n'
                     'log: wifi up 192.168.1.42 ssid=HomeNet\ninitials: DAV\n@ starts with at\n')
    old = time.time() - 60
    os.utime(str(crash), (old, old))
    fresh = r / 'dump/pad_crashes/crash-02.txt'
    fresh.write_text('time: 1764600500\n')          # still being written: waits for the next pass
    (r / 'dump/pad_crashes/hangs.log').write_text('== hang 1, Mon Dec  1 (time 1764600100): the tick stopped\n'
                                                  'game: godzilla\n')
    (r / 'usr/local/padmode/makers').write_text('kaiju_rush %s\n' % ('3' * 32))
    (r / 'run/pad-health.now').write_text('s 1764600200 up=3600 load=40\n')
    env = dict(os.environ, PAD_CLOUD_ROOT=str(r))
    out = subprocess.run([_posix_sh(), MC.SCRIPT, 'body'], env=env, capture_output=True, text=True, timeout=30).stdout
    lines = out.splitlines()
    assert lines[:3] == ['pad-cloud 1', 'game godzilla_le-1_16_0', '@crash 1764600000 crash-01.txt']
    assert lines[3] == 'maker ' + '3' * 32
    assert 'initials: [initials]' in lines and ' @ starts with at' in lines
    assert '192.168' not in out and 'HomeNet' not in out and '1764600500' not in out
    assert '@hang 1764600100 hang-1' in lines and 'game: godzilla' in lines
    assert any(re.match(r'^@health \d+ daily$', l) for l in lines) and 's 1764600200 up=3600 load=40' in lines
    # not shared with makers: no maker line
    (r / 'usr/local/bin/pad-cloud.cfg').write_text('url https://example.test/v1/machine/reports\nshare 0\n')
    out = subprocess.run([_posix_sh(), MC.SCRIPT, 'body'], env=env, capture_output=True, text=True, timeout=30).stdout
    assert 'maker ' not in out
    # /games/game can link to the program inside the game's folder (as on the rig): still the folder's name
    os.remove(str(r / 'games' / 'game'))
    os.symlink('godzilla_le/game', str(r / 'games' / 'game'))
    out = subprocess.run([_posix_sh(), MC.SCRIPT, 'body'], env=env, capture_output=True, text=True, timeout=30).stdout
    assert out.splitlines()[1] == 'game godzilla_le'
    # the worker reads what it sends
    if shutil.which('node'):
        js = ("import { parseMachineBody } from %s; const [b] = parseMachineBody(process.argv[1]);"
              "console.log(JSON.stringify(b.recs.map(r => [r.kind, r.maker || ''])))"
              % json.dumps('file://' + os.path.join(WORKER, 'worker.js')))
        got = subprocess.run(['node', '--input-type=module', '-e', js, out], capture_output=True, text=True,
                             timeout=30)
        assert json.loads(got.stdout) == [['crash', ''], ['hang', ''], ['health', '']]


def test_the_uploader_uses_only_what_the_cards_busybox_has():
    # busybox 1.23.1 on Spike 2 cards (PAD-1794 rig proof: "head -c" there is "invalid option" and every record went
    # out empty). These are missing there or differ from GNU; the Linux test above runs GNU tools and cannot see it.
    with open(MC.SCRIPT, encoding='utf-8') as f:
        code = '\n'.join(l for l in f.read().splitlines() if not l.lstrip().startswith('#'))
    for bad in (r'\bhead\s+-c', r'\btail\s+-c', r'\bnice\s', r'\bsetsid\b', r'\btimeout\s', r'\breadlink\s+-[fem]',
                r'\bsed\s+-i', r'\bcurl\b', r'\bwget\b', r'\bbase64\b', r'\bmktemp\b', r'\bstat\s+--', r'\bdate\s+-d',
                r'\bsort\s+-V', r'\bxargs\s+-r', r'\[\['):
        assert not re.search(bad, code), bad


# ---- the app and the server --------------------------------------------------------------------------------------
def _free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def worker():
    node = shutil.which('node')
    if not node:
        pytest.skip('needs node for the local worker')
    ok = subprocess.run([node, '-e', 'require("node:sqlite")'], capture_output=True)
    if ok.returncode:
        pytest.skip('node has no node:sqlite')
    port = _free_port()
    p = subprocess.Popen([node, os.path.join(WORKER, 'local_worker.mjs'), str(port)], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True)
    try:
        assert 'local worker on' in p.stdout.readline()
        yield 'http://127.0.0.1:%d' % port
    finally:
        p.kill()
        p.wait()


def _post(server, key, body, app='pad-shelters-2026'):
    import urllib.request
    req = urllib.request.Request(server + '/v1/machine/reports', data=body.encode(), method='POST', headers={
        'Authorization': 'Bearer ' + key, 'X-PAD-Key': app, 'Content-Type': 'text/plain'})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def test_the_app_reads_what_its_machine_sent_and_deletes_it(store, worker, monkeypatch):
    from pinball_decryptor.core import config
    monkeypatch.setattr(config, 'REPORTS_APP_KEY', 'pad-shelters-2026')
    key = MC.key_of('m1', create=True)
    other = MC.key_of('m2', create=True)
    body = ('pad-cloud 1\ngame godzilla_le-1_16_0\n@crash 1764600000 crash-01.txt\nsignal: SIGSEGV\n'
            'mode: crash_test (in the callback of crash_test)\n')
    assert _post(worker, key, body)['added'] == 1
    _post(worker, other, body.replace('1764600000', '1764600009'))
    assert MC.fetch('m1', worker) == 1
    rows = MC.kept('m1')
    assert [(r['kind'], r['at'], r['mode']) for r in rows] == [('crash', 1764600000,
                                                                 'crash_test (in the callback of crash_test)')]
    assert MC.fetch('m1', worker) == 0                      # nothing new the second time
    # History shows it
    from pinball_decryptor.webui.tabs import network
    H._note('m1', cloud_on=True)
    view = network._cloud_view('m1', H.state('m1'))
    assert view['on'] and view['rows'][0][1] == 'Crash' and view['rows'][0][3] == 'crash_test'
    assert 'holds 1 report' in view['summary']
    # deleted on the server and here; the other machine's stays
    assert MC.delete('m1', worker) == 1
    assert MC.kept('m1') == []
    assert MC.fetch('m2', worker) == 1
    # a machine with no key reads nothing and asks nothing
    assert MC.fetch('m3', worker) == 0


def test_a_maker_reads_crashes_of_their_modes_with_no_machine(store, worker, monkeypatch):
    from pinball_decryptor.core import config
    monkeypatch.setattr(config, 'REPORTS_APP_KEY', 'pad-shelters-2026')
    mine = MC.maker_id(create=True)
    key = MC.key_of('m1', create=True)
    _post(worker, key, 'pad-cloud 1\ngame g\n@crash 1764600000 crash-01.txt\nmaker %s\nmode: kaiju_rush\n'
                       '@crash 1764600001 crash-02.txt\nmode: other\n' % mine)
    rows = MC.maker_reports(worker)
    assert [r['mode'] for r in rows] == ['kaiju_rush']
    assert sorted(rows[0]) == ['at', 'body', 'game', 'id', 'kind', 'mode', 'name']


def test_the_app_reads_the_server_once_a_run_not_on_a_timer(monkeypatch):
    # Cloudflare's free plan: the start-up read, then only when Game history opens or the owner asks
    import threading
    from types import SimpleNamespace
    from pinball_decryptor.webui.shellx_machines import MachinesMixin
    calls = []
    monkeypatch.setattr(MC, 'url', lambda: 'http://server.test')
    monkeypatch.setattr(MC, 'fetch_all', lambda: calls.append(1) or {})
    app = SimpleNamespace(ctx=SimpleNamespace(loop=SimpleNamespace(post=lambda *a: None)), window=None)
    assert MachinesMixin._cloud_pass(app) is True
    for t in threading.enumerate():
        if t.name == 'pad-machine-cloud':
            t.join(10)
    assert MachinesMixin._cloud_pass(app) is False
    assert MachinesMixin._cloud_pass(app) is False
    assert calls == [1]
