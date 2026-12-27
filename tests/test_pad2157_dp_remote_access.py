"""PAD-2157: remote access in the update of Dutch Pinball's The Big Lebowski.

The game is a one-file PyInstaller program (``<version>/start``) run as the console user dp on an Arch Linux PC,
whose own OpenSSH server is on.  PAD's update renames it ``start.game`` and puts a small ``start`` in its place: at
each game start it writes PAD's keys into dp's ``authorized_keys``, each held to a gate that lets them in only while
the running version is PAD's with remote access on, then runs the game (core/ssh_dp.py).  A login as dp keeps PAD's
system folders in its own (core/maker_machines.py USER_PATHS).  The machine side is proven on the real image
(docs/validation/2026-12-17-pad-2157-dp-remote-access.md).
"""
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile

import pytest

from pinball_decryptor.core import machine_care, machine_replay, maker_machines, remote_send, remote_send_jjp, ssh_dp
from pinball_decryptor.core.card_extras import ExtrasError

POSIX = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="needs a POSIX sh")
KEY = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPad t@pad'
ON = dict(enabled=True, public_keys=KEY)
OFF = dict(enabled=False, public_keys='')


def _update(tmp_path, start=b'\x7fELF game'):
    path = str(tmp_path / 'TBL-v1.16.zip')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('1.16/start', start)
        z.writestr('1.16/database/database_default.db', b'db')
    return path


def test_members_carry_the_keys_only_with_remote_access_on():
    on = {n: (d, m) for n, d, m in ssh_dp.members(ON)}
    assert set(on) == {'gate', 'selfpath.so', 'authorized_keys', 'on'}
    assert on['authorized_keys'] == (KEY.encode() + b'\n', 0o600) and on['gate'][1] == 0o755
    off = {n for n, _d, _m in ssh_dp.members(OFF)}
    assert off == {'gate', 'selfpath.so'}
    assert ssh_dp.members(None) == []


def test_readlink_fix_is_the_one_proven():
    data = ssh_dp.selfpath()
    assert hashlib.sha1(data).hexdigest() == ssh_dp.SELFPATH_SHA1 and data[:4] == b'\x7fELF'


def test_extras_rename_the_game_and_put_the_wrapper_in_its_place(tmp_path):
    got = {rel: (data, mode) for rel, data, mode in ssh_dp.extras(_update(tmp_path), str(tmp_path), ON)}
    assert got['start'] == (ssh_dp.WRAPPER.encode('ascii'), 0o755)
    assert got['start.game'] == (b'\x7fELF game', 0o755)
    assert 'padssh/on' in got and 'padssh/authorized_keys' in got
    assert ssh_dp.extras(_update(tmp_path), str(tmp_path), None) == []


def test_an_update_pad_built_is_refused(tmp_path):
    with pytest.raises(ExtrasError, match="already in it"):
        ssh_dp.extras(_update(tmp_path, ssh_dp.WRAPPER.encode('ascii')), str(tmp_path), ON)


def test_installed_names_the_version_folder():
    paths = [p for p, _d, _m in ssh_dp.installed(ON)]
    assert paths[0] == '@GAME@/start' and '@GAME@/padssh/authorized_keys' in paths
    assert ssh_dp.installed(None) == []


def _home(tmp_path, on=True, wrapper=True):
    home = tmp_path / 'home'
    ver = home / 'game' / '1.16'
    (ver / 'padssh').mkdir(parents=True)
    (home / 'game' / 'version').write_text('1.16\n')
    for name, data, mode in ssh_dp.members(ON if on else OFF):
        (ver / 'padssh' / name).write_bytes(data)
        os.chmod(ver / 'padssh' / name, mode)
    (ver / 'start').write_text(ssh_dp.WRAPPER if wrapper else 'stock\n')
    os.chmod(ver / 'start', 0o755)
    (ver / 'start.game').write_text('#!/bin/sh\necho ran > "$(dirname "$0")/ran"\n')
    return home, ver


@POSIX
def test_wrapper_puts_the_keys_in_held_to_the_gate_then_runs_the_game(tmp_path):
    home, ver = _home(tmp_path)
    (home / '.ssh').mkdir()
    (home / '.ssh' / 'authorized_keys').write_text('ssh-rsa AAAAowner owner@pc\nold pad-remote\n')
    env = dict(os.environ, LD_PRELOAD='')
    assert subprocess.run(['sh', str(ver / 'start')], env=env, timeout=30).returncode == 0
    assert (ver / 'ran').read_text() == 'ran\n'
    keys = (home / '.ssh' / 'authorized_keys').read_text().splitlines()
    assert keys[0] == 'ssh-rsa AAAAowner owner@pc'
    assert keys[1:] == ['command="%s/.pad/gate",no-agent-forwarding,no-X11-forwarding %s pad-remote' % (home, KEY)]
    assert (home / '.pad' / 'gate').read_text() == ssh_dp.GATE


@POSIX
def test_wrapper_with_remote_access_off_takes_the_keys_out(tmp_path):
    home, ver = _home(tmp_path, on=False)
    (home / '.ssh').mkdir()
    (home / '.ssh' / 'authorized_keys').write_text('ssh-rsa AAAAowner owner@pc\nx pad-remote\n')
    subprocess.run(['sh', str(ver / 'start')], env=dict(os.environ, LD_PRELOAD=''), timeout=30)
    assert (home / '.ssh' / 'authorized_keys').read_text() == 'ssh-rsa AAAAowner owner@pc\n'
    assert not (home / '.pad' / 'gate').exists()


@POSIX
@pytest.mark.parametrize('on, wrapper, lets_in', [(True, True, True), (False, True, False), (True, False, False)])
def test_gate_lets_in_only_while_the_running_version_is_pads_with_it_on(tmp_path, on, wrapper, lets_in):
    home, _ver = _home(tmp_path, on=on, wrapper=wrapper)
    (home / '.ssh').mkdir()
    (home / '.ssh' / 'authorized_keys').write_text('own\npadkey pad-remote\n')
    gate = tmp_path / 'gate'
    gate.write_text(ssh_dp.GATE)
    r = subprocess.run(['sh', str(gate)], env=dict(os.environ, HOME=str(home), SSH_ORIGINAL_COMMAND='echo in'),
                       capture_output=True, text=True, timeout=30)
    assert (r.returncode == 0 and r.stdout == 'in\n') is lets_in
    assert (home / '.ssh' / 'authorized_keys').read_text() == ('own\npadkey pad-remote\n' if lets_in else 'own\n')


class _Machine:
    def __init__(self, out):
        self.out = out

    def sh(self, cmd, check=False, timeout=None):
        assert cmd == ssh_dp.GAME_DIR_SH
        return 0, self.out


def test_send_fills_in_the_running_version_folder():
    rec = dict(maker='dp', files=[dict(path='@GAME@/start'), dict(path='@GAME@/padssh/on')],
               identity={'@GAME@/start.game': 'ab'})
    got = remote_send_jjp._ap_paths(rec, _Machine('/home/dp/game/1.16\n'), 'dp')
    assert [f['path'] for f in got['files']] == ['/home/dp/game/1.16/start', '/home/dp/game/1.16/padssh/on']
    assert got['identity'] == {'/home/dp/game/1.16/start.game': 'ab'}
    for said in ('', '/home/dp/game/\n', '/game/legends\n'):
        with pytest.raises(remote_send_jjp.SendError, match="which folder its game is in"):
            remote_send_jjp._ap_paths(rec, _Machine(said), 'dp')


def test_a_dp_login_keeps_pads_folders_in_its_own():
    assert maker_machines.user_path('/var/lib/pad/send /run/pad-hold', 'dp') == '/home/dp/.pad/lib/send /tmp/pad-hold'
    assert maker_machines.user_path('/run/pad-hold', 'root') == '/run/pad-hold'
    # the Send's screen scripts go up as files: they too must name dp's folders, or the game is never held
    m = remote_send.SshMachine.__new__(remote_send.SshMachine)
    m.user = 'dp'
    assert remote_send.SCREEN_DIR not in m._fns('W=@W@; touch /run/pad-hold')
    assert m._fns('W=@W@; touch /run/pad-hold') == 'W=%s; touch /tmp/pad-hold' % (
        maker_machines.user_path(remote_send.SCREEN_DIR, 'dp'))
    m.user = 'root'
    assert m._fns('W=@W@') == 'W=' + remote_send.SCREEN_DIR


def test_machine_facts():
    assert maker_machines.NAMES['dp'] == 'Dutch Pinball' and maker_machines.GAMES['dp'] == 'start.game'
    assert 'dp' in maker_machines.LOGINS and '/home/dp/game/run.sh' in maker_machines.DETECT['dp']
    prof = machine_care.PROFILES['dp']
    assert prof['tar'] == 'database.tar' and prof['restore'] == machine_care.DP_RESTORE
    assert '/home/dp/game/run.log' in machine_care.DP_LOG_LIST


def test_replay_knows_dutch_logs(tmp_path):
    zpath = str(tmp_path / 'logs.zip')
    with zipfile.ZipFile(zpath, 'w') as z:
        z.writestr('report.txt', 'game: tbl\n')
        z.writestr('home/dp/game/run.log', 'started\n')
        z.writestr('database.tar', b'')
    logs = machine_replay.read_logs(zpath)
    assert logs.maker == 'dp'
    assert "On Dutch Pinball machines PAD's modes record the games" in machine_replay.why_no_games(logs)


def test_alice_is_told_why_it_cant_take_remote_access(tmp_path):
    import struct
    mbr = bytearray(512)
    mbr[446:462] = bytes([0, 0, 0, 0, 0x83, 0, 0, 0]) + struct.pack('<II', 2048, 1 << 20)
    mbr[510:512] = b'\x55\xaa'
    img = tmp_path / 'AAIW_1.00_full_image.img'
    img.write_bytes(bytes(mbr))
    got = ssh_dp.inspect_source(str(img))
    assert got['supported'] is False and got['reason'] == maker_machines.CANNOT['dp-aaiw']
    assert "Alice's Adventures in Wonderland" in got['reason']
    assert ssh_dp.inspect_source(str(tmp_path / 'x.zip'))['reason'].startswith('Select a The Big Lebowski')


def test_send_record_keeps_the_game_files_mode_on_the_machine(tmp_path):
    from pinball_decryptor.plugins.dp import remote_access
    (tmp_path / 'x' / '1.16' / 'config').mkdir(parents=True)
    (tmp_path / 'x' / '1.16' / 'config' / 'keyboard.yaml').write_text('k: 1\n')
    out = str(tmp_path / 'TBL-v1.15.zip')
    open(out, 'wb').close()
    rec = remote_access.write_send_record(out, str(tmp_path / 'x'), ['1.16/config/keyboard.yaml'], ON, b'game',
                                          'TBL-v1.15.zip', lambda *a: None)
    by = {f['path']: f for f in rec['files']}
    assert by['@GAME@/config/keyboard.yaml']['mode_from'] == 'file'
    assert 'mode_from' not in by['@GAME@/start'] and by['@GAME@/start']['mode'] == 0o755
    assert remote_access.write_send_record(out, str(tmp_path / 'x'), [], OFF, b'game', '', lambda *a: None) is None
