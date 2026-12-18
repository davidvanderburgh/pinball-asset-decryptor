"""PAD-2157: remote access in the update of a Spooky P-ROC title (Alice Cooper, Rick and Morty).

Their game is a Python program on an Arch Linux PC, started by the console login (getty starts it again when it
ends).  The update carries a ``padssh/`` folder whose ``pad-install`` (run as root by Rick and Morty's own install
script, or by PAD's launcher in Alice Cooper's display program's place) copies it to /usr/local/lib/pad and turns on
a start-up service, ``pad-remote.service``: it starts PAD's server and stops the console login while a Send holds
the game (core/ssh_spooky.py).  The machine side is proven with the real updates
(docs/validation/2026-12-16-pad-2157-spooky-proc-remote-access.md).
"""
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import machine_care, maker_machines, remote_send, ssh_spooky
from pinball_decryptor.core.card_extras import ExtrasError

POSIX = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="needs a POSIX sh")
ON = dict(enabled=True, public_keys='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPad t@pad')
OFF = dict(enabled=False, public_keys='')


def test_update_carries_the_service_on_and_off():
    for game in ('alice_cooper', 'rick_and_morty'):
        files = dict((n, (d, m)) for n, d, m in ssh_spooky.members(ON, game))
        assert list(files) == ['dropbear', 'dropbearkey', 'sftp-server', 'sshd', 'authorized_keys', 'pad-boot',
                               'game', 'pad-off', 'pad-install', 'pad-watch', 'pad-remote.service']
        assert files['game'][0] == game.encode() + b'\n'
        assert files['pad-boot'][0] == ssh_spooky.PROC_BOOT_ON.encode()
        assert files['pad-remote.service'][1] == 0o644
        assert [n for n, _d, _m in ssh_spooky.members(OFF, game)] == ['pad-off', 'pad-install']
        assert ssh_spooky.members(None, game) == []
    # the keys go to root's own home too (Alice Cooper's root lives in /game), and come away with it off
    assert '"$H/.ssh/authorized_keys"' in ssh_spooky.PROC_BOOT_ON
    assert 'rm -f "$H/.ssh/authorized_keys"' in ssh_spooky.PROC_BOOT_OFF
    assert 'rm -rf "$S"' in ssh_spooky.PROC_BOOT_OFF
    unit = ssh_spooky.PROC_UNIT
    assert 'ExecStart=/bin/sh /usr/local/lib/pad/pad-watch' in unit and 'KillMode=process' in unit
    assert 'WantedBy=multi-user.target' in unit
    # the watch stops and starts the console login around a Send, and waits out the machine's own updater
    watch = ssh_spooky.PAD_WATCH
    assert 'systemctl stop getty@tty1.service' in watch and 'systemctl start getty@tty1.service' in watch
    assert '[c]odeupdate' in watch
    assert 'for g in /game/RickAndMorty/padssh /game/code/uptest/padssh; do [ -f "$g/pad-install" ]' in watch


def _rm(tmp_path, script=b'#!/bin/bash\n# stock\nunlock-root\nsync; exit 0\n'):
    folder = tmp_path / 'rm'
    folder.mkdir(parents=True)
    (folder / 'RMGame.pyc').write_bytes(b'\x03\xf3\r\n')
    if script is not None:
        (folder / 'run-on-update.sh').write_bytes(script)
    return folder


def test_rick_and_morty_update_runs_the_install_from_its_own_script(tmp_path):
    out = dict((a, d) for a, d, _m in ssh_spooky.extras(str(_rm(tmp_path)), ON, 'rick_and_morty'))
    assert 'padssh/pad-install' in out and 'padssh/dropbear' in out
    script = out['run-on-update.sh'].decode()
    # straight after the first line: the stock script ends "sync; exit 0"
    assert script.startswith('#!/bin/bash\n' + ssh_spooky.RM_HOOK + '# stock\n')
    assert script.endswith('sync; exit 0\n')
    assert ssh_spooky.rm_hook(out['run-on-update.sh']) == out['run-on-update.sh']   # once only
    off = dict((a, d) for a, d, _m in ssh_spooky.extras(str(_rm(tmp_path / 'o')), OFF, 'rick_and_morty'))
    assert sorted(off) == ['padssh/pad-install', 'padssh/pad-off', 'run-on-update.sh']
    made = dict((a, d) for a, d, _m in ssh_spooky.extras(str(_rm(tmp_path / 'n', None)), ON, 'rick_and_morty'))
    assert made['run-on-update.sh'].startswith(b'#!/bin/bash\n' + ssh_spooky.RM_HOOK.encode())
    empty = tmp_path / 'e'
    empty.mkdir()
    with pytest.raises(ExtrasError):
        ssh_spooky.extras(str(empty), ON, 'rick_and_morty')


def test_rick_and_morty_send_leaves_the_modes_its_own_update_does(tmp_path):
    from pinball_decryptor.core import remote_send_jjp
    from pinball_decryptor.plugins.spooky import remote_access
    folder = _rm(tmp_path)
    (folder / 'new_events.txt').write_text('new')
    (folder / 'config').mkdir()
    (folder / 'config' / 'asset_list.yaml').write_text('a: 1')
    out = tmp_path / 'rm-gamecode-20220902.pkg'
    out.write_bytes(b'built')
    remote_access.write_send_record(str(out), str(folder), 'rick_and_morty',
                                    ['new_events.txt', 'config/asset_list.yaml'], ON, None, str(out), lambda *a: None)
    modes = {f['path']: f['mode'] for f in remote_send_jjp.read_set(str(out))['files'] if 'mode' in f}
    # its updater makes the whole game folder 750 (config/ 770), the game's user's
    assert modes['/game/RickAndMorty/new_events.txt'] == 0o750
    assert modes['/game/RickAndMorty/config/asset_list.yaml'] == 0o770
    assert modes['/game/RickAndMorty/padssh/pad-install'] == 0o750
    assert modes[ssh_spooky.UNIT] == 0o644



def test_alice_cooper_send_keeps_the_mode_its_package_gives(tmp_path):
    """Alice Cooper's updater sets no modes: a file is as PAD's package stored it, the file's own mode here."""
    import zipfile
    from pinball_decryptor.core import remote_send_jjp
    from pinball_decryptor.plugins.spooky import formats, remote_access
    folder = tmp_path / 'ac'
    (folder / 'uptest').mkdir(parents=True)
    (folder / 'uptest' / 'main.x86_64').write_bytes(b'\x7fELF')
    (folder / 'ACGame.py').write_text('')
    (folder / 'WHATSNEW.txt').write_text('new')
    out = tmp_path / 'ac-gamecode.pkg'
    out.write_bytes(b'built')
    remote_access.write_send_record(str(out), str(folder), 'alice_cooper', ['WHATSNEW.txt'], ON, None, str(out),
                                    lambda *a: None)
    modes = {f['path']: f['mode'] for f in remote_send_jjp.read_set(str(out))['files'] if 'mode' in f}
    zpath = tmp_path / 'c.zip'
    formats.create_zip(str(folder), str(zpath))
    zmode = (zipfile.ZipFile(zpath).getinfo('WHATSNEW.txt').external_attr >> 16) & 0o777
    assert modes['/game/code/WHATSNEW.txt'] == zmode == os.stat(folder / 'WHATSNEW.txt').st_mode & 0o777

def test_alice_cooper_update_runs_the_install_from_its_display(tmp_path):
    (tmp_path / 'uptest').mkdir()
    (tmp_path / 'uptest' / 'main.x86_64').write_bytes(b'\x7fELF')
    (tmp_path / 'ACGame.py').write_text('')
    out = dict((a, d) for a, d, _m in ssh_spooky.extras(str(tmp_path), ON, 'alice_cooper'))
    assert out['uptest/main.x86_64'] == ssh_spooky.LAUNCHER.encode()
    assert out['uptest/pad-game.x86_64'] == str(tmp_path / 'uptest' / 'main.x86_64')
    run = out['uptest/pad-run'].decode()
    assert run == ssh_spooky.PROC_PAD_RUN and 'B=$U/padssh/pad-install\n' in run
    assert out['uptest/padssh/pad-watch'] == ssh_spooky.PAD_WATCH.encode()


def test_machine_paths():
    mp = ssh_spooky.machine_path
    assert mp('config/game_user_settings.yaml', None, 'rick_and_morty') == \
        '/game/RickAndMorty/config/game_user_settings.yaml'
    assert mp('run-on-update.sh', None, 'rick_and_morty') is None
    assert mp('payload/mesa.pkg.tar.xz', None, 'rick_and_morty') is None
    assert mp('ACGame.py', 'uptest/', 'alice_cooper') == '/game/code/ACGame.py'
    assert mp('uptest/main.x86_64', 'uptest/', 'alice_cooper') == '/game/code/uptest/pad-game.x86_64'
    paths = [p for p, _d, _m in ssh_spooky.installed(ON, 'alice_cooper')]
    assert '/game/.ssh/authorized_keys' in paths and ssh_spooky.UNIT in paths
    assert '/usr/local/lib/pad/pad-watch' in paths and '/game/code/uptest/pad-run' in paths
    paths = [p for p, _d, _m in ssh_spooky.installed(ON, 'rick_and_morty')]
    assert '/game/RickAndMorty/padssh/pad-install' in paths and '/game/code/uptest/pad-run' not in paths
    assert all(not p.startswith(ssh_spooky.LIB) for p, _d, _m in ssh_spooky.installed(OFF, 'rick_and_morty'))
    assert {'alice_cooper', 'rick_and_morty'} <= set(ssh_spooky.TAKES)


def test_machine_facts():
    script = maker_machines.names_script()
    # the P-ROC titles' test comes before Spooky's own line (Alice Cooper has /game/code/uptest/main.x86_64 too)
    assert script.index('ACGame.py') < script.index('/game/code/uptest/main.x86_64')
    assert 'PAD_GAMES="python python2 python2.7 main.x86_64"; PAD_HOLD="/run/pad-hold"' in script
    assert '/game/RickAndMorty/RMGame.pyc' in maker_machines.DETECT['spooky']
    assert '/usr/local/lib/pad/game' in maker_machines.GAME_SH['spooky']
    assert 'game/RickAndMorty/config/game_user_*' in machine_care.SPK_PATHS
    assert 'game/code/config/game_user_*' in machine_care.SPK_PATHS
    assert '/game/log.txt' in machine_care.SPK_LOG_LIST and '/tmp/runlog' in machine_care.SPK_LOG_LIST
    assert '/etc/systemd/system/pad-remote.service' in machine_care.SPK_STATUS


@POSIX
def test_scan_names_a_rick_and_morty(tmp_path):
    from pinball_decryptor.core import machine_scan
    (tmp_path / 'usr/local/lib/pad').mkdir(parents=True)
    (tmp_path / 'usr/local/lib/pad/game').write_text('rick_and_morty\n')
    line = remote_send.GAME_LINK
    for path in ("/home/pinball", "/etc/init.d/S02pinprog", "/etc/pinball.conf", "/games/game", "/jjpe/",
                 "/game/code", "/usr/local/lib/pad"):
        line = line.replace(path, str(tmp_path) + path)
    out = subprocess.run(["sh", "-c", line], capture_output=True, text=True).stdout
    assert machine_scan.game_of(out) == 'rick_and_morty'


@POSIX
def test_install_turns_the_service_on_then_off(tmp_path):
    """pad-install, its paths moved under *tmp_path*, systemctl and mount stubbed: on copies the folder and turns
    the service on, a second run changes nothing, off takes it all away through pad-off."""
    root = tmp_path / 'm'
    calls = tmp_path / 'calls'
    stub = tmp_path / 'bin'
    stub.mkdir()
    for name in ('systemctl', 'mount', 'chown'):
        (stub / name).write_text('#!/bin/sh\necho "%s $*" >> %s\n' % (name, calls))
        os.chmod(stub / name, 0o755)

    def script():
        text = ssh_spooky.PAD_INSTALL.replace('[ "$(id -u)" = 0 ] || exit 0', '')
        for path in ('/usr/local/lib/pad', '/etc/systemd/system', '/root/.ssh', '/etc/passwd',
                     '/usr/local/sbin/pad-sshd'):
            text = text.replace(path, str(root) + path)
        return text

    def padssh(config):
        src = root / 'game/RickAndMorty/padssh'
        shutil.rmtree(src, ignore_errors=True)
        src.mkdir(parents=True)
        for name, data, _mode in ssh_spooky.members(config, 'rick_and_morty'):
            (src / name).write_bytes(data if name != 'pad-off' else
                                     b'#!/bin/sh\necho pad-off >> %s\nrm -rf "$(dirname "$0")"\n' % str(calls).encode())
        (src / 'pad-install').write_text(script())
        return src

    env = dict(os.environ, PATH='%s:%s' % (stub, os.environ['PATH']))
    (root / 'etc').mkdir(parents=True)
    (root / 'etc/passwd').write_text('root:x:0:0::/root:/bin/bash\n')

    def run(src, *args):
        subprocess.run(['sh', str(src / 'pad-install')] + list(args), env=env, check=True)
        text = calls.read_text() if calls.exists() else ''
        calls.write_text('')
        return text

    lib, unit = root / 'usr/local/lib/pad', root / 'etc/systemd/system/pad-remote.service'
    link = root / 'etc/systemd/system/multi-user.target.wants/pad-remote.service'
    said = run(padssh(ON))
    assert (lib / 'pad-watch').read_bytes() == ssh_spooky.PAD_WATCH.encode()
    assert unit.read_text() == ssh_spooky.PROC_UNIT and os.readlink(link) == str(unit)
    assert 'systemctl daemon-reload' in said and 'systemctl restart --no-block pad-remote.service' in said
    said = run(root / 'game/RickAndMorty/padssh')
    assert 'restart' not in said and 'daemon-reload' not in said          # nothing new: nothing done
    said = run(padssh(OFF))
    assert 'systemctl stop pad-remote.service' in said and 'pad-off' in said
    assert not unit.exists() and not os.path.lexists(link) and not lib.exists()
    assert run(root / 'game/RickAndMorty/padssh') == ''                 # off, nothing there: nothing done


@POSIX
def test_settings_go_back_into_the_folder_a_linked_game_names(tmp_path):
    """Rick and Morty's /game is a link onto the /home disk.  tar 1.35 will not write through a link onto another
    disk, so a restore unpacks each top folder inside the folder it really is."""
    import tarfile
    src = tmp_path / 'src'
    (src / 'game/RickAndMorty/config').mkdir(parents=True)
    (src / 'game/RickAndMorty/config/game_user_data.yaml').write_text('games_played: 12\n')
    up = tmp_path / 'up.tar'
    with tarfile.open(up, 'w') as t:
        t.add(src / 'game/RickAndMorty/config/game_user_data.yaml', 'game/RickAndMorty/config/game_user_data.yaml')
    root = tmp_path / 'm'
    (root / 'home/game/RickAndMorty/config').mkdir(parents=True)
    os.symlink('home/game', root / 'game')
    script = machine_care.SPK_UNTAR.replace('@F@', str(up)).replace('"/$t"', '"%s/$t"' % root)
    env = None
    if subprocess.run(['tar', '--no-overwrite-dir', '--version'], capture_output=True).returncode:
        # the machine's tar is GNU tar 1.35; a Mac's own is bsdtar, with no --no-overwrite-dir
        gtar = shutil.which('gtar')
        if not gtar:
            pytest.skip('needs GNU tar, the machine\'s own')
        (tmp_path / 'bin').mkdir()
        os.symlink(gtar, tmp_path / 'bin' / 'tar')
        env = dict(os.environ, PATH='%s:%s' % (tmp_path / 'bin', os.environ['PATH']))
    r = subprocess.run(['sh', '-c', script], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert os.path.islink(root / 'game')
    assert (root / 'home/game/RickAndMorty/config/game_user_data.yaml').read_text() == 'games_played: 12\n'
    assert '@F@' not in machine_care.SPK_RESTORE + machine_care.SPK_ROLL_BACK
    assert '-C / ' not in machine_care.SPK_RESTORE + machine_care.SPK_ROLL_BACK
