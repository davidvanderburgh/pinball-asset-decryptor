"""PAD-2157: remote access in a Pinball Brothers game update.

The machine's GAME UPDATE unpacks a ``pb*.upd`` over ``/`` as root and runs ``/tmp/<usb path>.install.sh``, so the
project's Remote access choice rides the update (core/ssh_pb.py, plugins/pb/remote_access.py).  These pin what the
build puts in the update and in its Send record; the machine side is proven on the real Alien root
(docs/validation/2026-12-16-pad-2157-pb-remote-access.md).
"""
import os
import subprocess
import tarfile

import pytest

from tests import synthetic
from tests._runner import run_pipeline_sync

from pinball_decryptor.core import card_extras, maker_machines, remote_send_jjp, ssh_card, ssh_pb


def _quiet(*_a, **_k):
    pass


def _key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    pub = ed25519.Ed25519PrivateKey.generate().public_key()
    return pub.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode() + ' t@pad'


def _project(tmp_path, game='queen', name='pbq0210G.upd'):
    upd = synthetic.make_pb_upd(tmp_path / name, game_key=game)
    out = tmp_path / game
    out.mkdir()
    from pinball_decryptor.plugins.pb.pipeline import ExtractPipeline
    r = run_pipeline_sync(ExtractPipeline(str(upd), str(out), _quiet, _quiet, _quiet, _quiet))
    assert r.success, r.summary
    return upd, out


def _build(pb, src, project, out):
    r = run_pipeline_sync(pb.make_write_pipeline(str(src), str(project), str(out),
                                                 _quiet, _quiet, _quiet, _quiet))
    assert r.success, r.summary
    return r


def _built(folder):
    return os.path.join(folder, [f for f in os.listdir(folder) if f.endswith('.upd')][0])


def test_pb_is_offered_and_predator_says_why_not():
    assert 'pb' in ssh_card.QUALIFIED_PLATFORMS and 'pb' in ssh_card.MAKERS
    assert ssh_card.layout('pb')['arch'] == 'x86_64'
    assert 'pb-os' in maker_machines.CANNOT['pb-predator'] or 'Predator' in maker_machines.CANNOT['pb-predator']


def test_install_hook_is_where_the_update_script_runs_it():
    # S12zupdate.sh: f=/mnt/usb/<name>; zcat $f | tar xf - -U -C /; sh /tmp/${f}.install.sh
    assert ssh_pb.install_hook_path('pbq0210G.upd') == '/tmp/mnt/usb/pbq0210G.upd.install.sh'


def test_an_iso_project_with_only_remote_access_makes_an_update(manufacturers_by_key, tmp_path):
    pb = manufacturers_by_key['pb']
    _upd, project = _project(tmp_path)
    key = _key()
    card_extras.save(str(project), True, key)
    iso = tmp_path / 'clonezilla-live-queen20d.iso'              # never opened
    _build(pb, iso, project, tmp_path / 'build' / 'q.upd')
    built = _built(tmp_path / 'build')
    name = os.path.basename(built)
    with tarfile.open(built, 'r:gz') as tar:
        got = {m.name: m for m in tar.getmembers()}
        hook = tar.extractfile('./etc/init.d/S49padsshd').read().decode()
        keys = tar.extractfile('./root/.ssh/authorized_keys').read().decode()
        start = tar.extractfile('./tmp/mnt/usb/%s.install.sh' % name).read().decode()
    home = got['.' + ssh_pb.SSH_DIR]
    assert home.isdir() and home.mode == 0o700
    assert got['./root/.ssh/authorized_keys'].mode == 0o600
    for p in ('./usr/local/bin/dropbear', './usr/local/sbin/pad-sshd', './etc/init.d/S49padsshd'):
        assert got[p].mode == 0o755 and got[p].uid == 0 and got[p].gid == 0
    assert key.split()[1] in keys
    assert ssh_pb.KEPT in hook and ssh_pb.STOCK in hook
    assert 'S49padsshd start' in start
    # the Send record: the members that land for good, never the one-boot hook in /tmp
    rec = remote_send_jjp.read_set(built)
    assert rec['maker'] == 'pb' and rec['game'] == 'queen' and rec['remote']['enabled']
    paths = {f['path'] for f in rec['files']}
    assert '/etc/init.d/S49padsshd' in paths and '/root/.ssh/authorized_keys' in paths
    assert not [p for p in paths if p.startswith('/tmp/')]


def test_remote_access_off_puts_the_machines_own_server_back(manufacturers_by_key, tmp_path):
    pb = manufacturers_by_key['pb']
    _upd, project = _project(tmp_path)
    card_extras.save(str(project), False, '')
    _build(pb, tmp_path / 'clonezilla-live-queen20d.iso', project, tmp_path / 'build' / 'q.upd')
    built = _built(tmp_path / 'build')
    with tarfile.open(built, 'r:gz') as tar:
        files = sorted(m.name for m in tar.getmembers() if m.isfile())
        hook = tar.extractfile('./etc/init.d/S49padsshd').read().decode()
    assert files == ['./etc/init.d/S49padsshd', './tmp/mnt/usb/%s.install.sh' % os.path.basename(built)]
    assert 'mv -f %s %s' % (ssh_pb.KEPT, ssh_pb.STOCK) in hook or ssh_pb.KEPT in hook
    assert not remote_send_jjp.is_build(built)             # nothing a Send could use: it would lock this PC out


def test_a_full_update_carries_remote_access_at_its_end(manufacturers_by_key, tmp_path):
    pb = manufacturers_by_key['pb']
    upd, project = _project(tmp_path, 'alien', 'pbap412.upd')
    card_extras.save(str(project), True, _key())
    out = tmp_path / 'out' / 'pbap412.upd'
    _build(pb, upd, project, out)
    with tarfile.open(out, 'r:gz') as tar, tarfile.open(upd, 'r:gz') as orig:
        names = tar.getnames()
        assert names[:len(orig.getnames())] == orig.getnames()  # the factory update first, as it was
    assert './etc/init.d/S49padsshd' in names and './tmp/mnt/usb/pbap412.upd.install.sh' in names
    assert remote_send_jjp.read_set(str(out))['game'] == 'alien'


def test_a_project_without_a_remote_choice_builds_as_before(manufacturers_by_key, tmp_path):
    pb = manufacturers_by_key['pb']
    upd, project = _project(tmp_path, 'alien', 'pbap412.upd')
    out = tmp_path / 'out' / 'pbap412.upd'
    _build(pb, upd, project, out)
    with tarfile.open(out, 'r:gz') as tar, tarfile.open(upd, 'r:gz') as orig:
        assert tar.getnames() == orig.getnames()


def test_predator_updates_leave_remote_access_out(manufacturers_by_key, tmp_path):
    pb = manufacturers_by_key['pb']
    upd, project = _project(tmp_path, 'predator', 'pbpp_predator_game_1_0_1.upd')
    card_extras.save(str(project), True, _key())
    out = tmp_path / 'out' / 'pbpp_predator_game_1_0_1.upd'
    r = _build(pb, upd, project, out)
    with tarfile.open(out, 'r:gz') as tar:
        assert not [n for n in tar.getnames() if 'padsshd' in n or 'install.sh' in n]
    assert 'Remote access is left out of this update' in r.log_text()


def test_machine_shell_parses():
    sh = maker_machines.kind_script() + '\n' + maker_machines.names_script()
    for text in (sh, ssh_pb.HOOK_ON, ssh_pb.HOOK_OFF, ssh_pb.start_script()):
        try:
            r = subprocess.run(['sh', '-n'], input=text if isinstance(text, bytes) else text.encode(), capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            pytest.skip('no sh here')
        assert r.returncode == 0, r.stderr


@pytest.mark.skipif(os.name == 'nt', reason='needs POSIX file modes')
def test_the_hook_tightens_a_group_writable_root_folder_and_off_puts_it_back(tmp_path):
    # Alien's /root is 0775, and the key-only server refuses keys kept under a group-writable home
    root = tmp_path / 'root'
    root.mkdir()
    os.chmod(root, 0o775)
    for d in ('etc/init.d', 'var/lib/pad', 'var/run', 'usr/local/sbin'):
        (tmp_path / d).mkdir(parents=True)
    server = tmp_path / 'usr/local/sbin/pad-sshd'
    server.write_text('#!/bin/sh\nexit 0\n')
    os.chmod(server, 0o755)

    def run(script):
        text = script.decode() if isinstance(script, bytes) else script
        for p in ('/root', '/etc/init.d', '/var/lib/pad', '/var/run', '/usr/local'):
            text = text.replace(' ' + p, ' ' + str(tmp_path) + p).replace('>' + p, '>' + str(tmp_path) + p).replace('\n' + p, '\n' + str(tmp_path) + p)
        r = subprocess.run(['sh', '-c', text, 'hook', 'start'], capture_output=True, timeout=30)
        assert r.returncode == 0, r.stderr

    run(ssh_pb.HOOK_ON)
    assert os.stat(root).st_mode & 0o777 == 0o755
    assert (tmp_path / 'var/lib/pad/stock/root-mode').read_text().strip() == 'drwxrwxr-x'
    run(ssh_pb.HOOK_ON)                                  # every boot: the first mode is the one kept
    assert (tmp_path / 'var/lib/pad/stock/root-mode').read_text().strip() == 'drwxrwxr-x'
    run(ssh_pb.HOOK_OFF)
    assert os.stat(root).st_mode & 0o777 == 0o775
    assert not (tmp_path / 'var/lib/pad/stock/root-mode').exists()


def test_replay_reads_a_pb_logs_zip_and_says_why_there_is_no_game(tmp_path):
    import zipfile
    from pinball_decryptor.core import machine_replay
    z = tmp_path / 'alien-logs.zip'
    with zipfile.ZipFile(z, 'w') as f:
        f.writestr('report.txt', 'game alien\n')
        f.writestr('mnt/log/pinprog.log', '0000064 amode waiting on xeno\n')
        f.writestr('nvram.tar', b'')
    logs = machine_replay.read_logs(str(z))
    assert logs.maker == 'pb' and not logs.games
    assert 'Pinball Brothers' in machine_replay.why_no_games(logs)
