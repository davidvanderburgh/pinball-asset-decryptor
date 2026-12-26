"""PAD-2157: remote access in the update of an American Pinball game (Legends of Valhalla, Houdini, Hot Wheels,
Oktoberfest, Bonus Barbecue, Galactic Tank Force).

Their game is a Python program on an Arch Linux PC, run as root by the console login's game loop.  The machine's
updater unpacks the update into the game's folder and keeps no file's mode.  PAD's update carries a ``padssh/``
folder and a start line in the game's launcher, before its ``if __name__ == '__main__':``: each game start runs
``padssh/pad-install`` as root, which copies the folder to /usr/local/lib/pad, notes the game folder it came from,
and turns on ``pad-remote.service`` (core/ssh_ap.py).  The machine side is proven with the real Legends of Valhalla
update (docs/validation/2026-12-17-pad-2157-ap-remote-access.md).
"""
import os
import shutil
import subprocess
import sys
import zipfile

import pytest

from pinball_decryptor.core import machine_care, machine_replay, maker_machines, remote_send, remote_send_jjp, ssh_ap
from pinball_decryptor.core.card_extras import ExtrasError

POSIX = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="needs a POSIX sh")
ON = dict(enabled=True, public_keys='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPad t@pad')
OFF = dict(enabled=False, public_keys='')
LOV = (b'"""Legneds: launcher for Legends of Valhalla game\r\n"""\r\n\r\nimport os\r\n\r\n'
       b'os.environ["USING_AVCONTROLLER"] = "0"\r\n\r\nif __name__ == \'__main__\':\r\n'
       b'    from procgame.game.skeletongame import run_proc_game\r\n    from legend_main import LegendsGame\r\n'
       b'    run_proc_game(LegendsGame, .002)\r\n')


def test_update_carries_the_service_on_and_off():
    files = dict((n, (d, m)) for n, d, m in ssh_ap.members(ON, 'legends_of_valhalla'))
    assert list(files) == ['dropbear', 'dropbearkey', 'sftp-server', 'sshd', 'authorized_keys', 'pad-boot',
                           'game', 'pad-off', 'pad-install', 'pad-watch', 'pad-remote.service']
    assert files['game'][0] == b'legends_of_valhalla\n'
    assert files['pad-install'][0] == ssh_ap.PAD_INSTALL.encode()
    assert b'(American)' in files['sshd'][0]
    assert [n for n, _d, _m in ssh_ap.members(OFF)] == ['pad-off', 'pad-install']
    assert ssh_ap.members(None) == []
    # pad-install notes the folder it ran from; the watch checks that folder still has PAD's files
    assert 'echo "$S" > "$L.new/src"' in ssh_ap.PAD_INSTALL
    assert '[ "$(cat "$L/src" 2>/dev/null)" = "$S" ]' in ssh_ap.PAD_INSTALL
    assert 'g=$(cat "$L/src" 2>/dev/null); [ -n "$g" ] && [ -f "$g/pad-install" ] && ok=1' in ssh_ap.PAD_WATCH
    # the network, the machine's own way, when the operator didn't turn it on for the game
    assert 'if [ ! -f /game/.network ] && [ -x /usr/bin/netup ]; then' in ssh_ap.PAD_WATCH
    assert 'systemctl stop getty@tty1.service' in ssh_ap.PAD_WATCH


def test_hook_goes_before_the_first_main_line():
    out = ssh_ap.hook(LOV)
    text = out.decode()
    assert text.index('padssh') < text.index("if __name__ == '__main__':")
    assert '\r\n' in text and '\n' not in text.replace('\r\n', '')         # the launcher's own line ends kept
    assert ssh_ap.hook(out) == out                                          # once only
    # Houdini's launcher has two main blocks: the line goes before the first
    houdini = (b"import procgame\nimport houdini_main\n\nif __name__ == '__main__':\n    print 'update check'\n\n"
               b"if __name__ == '__main__':\n    houdini_main.main()\n")
    text = ssh_ap.hook(houdini).decode()
    assert text.count(ssh_ap.HOOK) == 1 and text.index('pad-install') < text.index('__main__')
    assert text.endswith(houdini.decode()[houdini.index(b'if'):])
    assert ssh_ap.hook(b'import os\nprint("no main")\n') is None
    compile(ssh_ap.hook(LOV).decode().replace('\r\n', '\n'), 'launcher.py', 'exec')


def _tree(tmp_path, files):
    root = tmp_path / 'proj'
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    return str(root)


def test_launchers_and_the_game_version_file(tmp_path):
    lov = _tree(tmp_path / 'lov', {'launcher.py': LOV, 'legend_main.pyc': b'\x03\xf3'})
    assert ssh_ap.launchers(lov) == ['launcher.py']
    assert ssh_ap.identity_file(lov) == 'legend_main.pyc'
    bbq = _tree(tmp_path / 'bbq', {
        'launcher.py': b"if __name__ == '__main__':\n    import bbq.launcher\n",
        'bbq/launcher.py': b"if __name__ == '__main__':\n    from bbq_main import BBQGame\n",
        'bbq/bbq_main.pyc': b'\x03\xf3'})
    assert ssh_ap.launchers(bbq) == ['launcher.py', 'bbq/launcher.py']
    assert ssh_ap.identity_file(bbq) == 'bbq/bbq_main.pyc'
    okto = _tree(tmp_path / 'okto', {
        'oktoberfest/oktoberfest.py': b"if __name__ == '__main__':\n    from oktoberfest_main import OktoGame\n",
        'oktoberfest/oktoberfest_main.pyc': b'\x03\xf3'})
    assert ssh_ap.launchers(okto) == ['oktoberfest/oktoberfest.py']
    assert ssh_ap.identity_file(okto) == 'oktoberfest/oktoberfest_main.pyc'


def test_extras_on_off_and_a_tree_with_no_launcher(tmp_path):
    lov = _tree(tmp_path / 'lov', {'launcher.py': LOV, 'legend_main.pyc': b'\x03\xf3'})
    out = dict((a, (d, m)) for a, d, m in ssh_ap.extras(lov, ON, 'legends_of_valhalla'))
    assert 'padssh/pad-install' in out and 'padssh/dropbear' in out
    assert out['launcher.py'] == (ssh_ap.hook(LOV), 0o644)
    off = [a for a, _d, _m in ssh_ap.extras(lov, OFF, 'legends_of_valhalla')]
    assert off == ['padssh/pad-off', 'padssh/pad-install', 'launcher.py']
    assert ssh_ap.extras(lov, None) == []
    bare = _tree(tmp_path / 'bare', {'main.py': b'print(1)\n'})
    with pytest.raises(ExtrasError):
        ssh_ap.extras(bare, ON, 'legends_of_valhalla')


def test_installed_names_the_game_folder_for_the_send_to_fill_in(tmp_path):
    lov = _tree(tmp_path / 'lov', {'launcher.py': LOV, 'legend_main.pyc': b'\x03\xf3'})
    paths = dict((p, m) for p, _d, m in ssh_ap.installed(ON, 'legends_of_valhalla', lov))
    assert paths['@GAME@/launcher.py'] == 0o644 and paths['@GAME@/padssh/pad-install'] == 0o644
    assert paths['/usr/local/lib/pad/pad-install'] == 0o755 and ssh_ap.UNIT in paths
    assert '/root/.ssh/authorized_keys' in paths
    off = [p for p, _d, _m in ssh_ap.installed(OFF, 'legends_of_valhalla', lov)]
    assert all(not p.startswith(ssh_ap.LIB) for p in off)


def test_the_package_carries_the_extras_with_their_modes(tmp_path):
    from pinball_decryptor.plugins.ap import formats
    lov = _tree(tmp_path / 'lov', {'launcher.py': LOV, 'legend_main.pyc': b'\x03\xf3'})
    out = str(tmp_path / 'out.zip')
    formats.create_zip(lov, out, extras=ssh_ap.extras(lov, ON, 'legends_of_valhalla'))
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        assert names.count('launcher.py') == 1 and z.read('launcher.py') == ssh_ap.hook(LOV)
        info = z.getinfo('padssh/pad-install')
        assert (info.external_attr >> 16) & 0o777 == 0o755 and info.date_time == (2026, 1, 1, 0, 0, 0)
        assert z.read('legend_main.pyc') == b'\x03\xf3'


class _Machine:
    def __init__(self, out):
        self.out = out

    def sh(self, cmd, check=False, timeout=None):
        assert cmd == ssh_ap.GAME_DIR_SH
        return 0, self.out


def test_send_fills_in_the_game_folder_the_machine_noted():
    rec = dict(maker='ap', files=[dict(path='@GAME@/config/version.txt'), dict(path='/usr/local/lib/pad/game')],
               identity={'@GAME@/legend_main.pyc': 'ab'})
    got = remote_send_jjp._ap_paths(rec, _Machine('/game/legends\n'))
    assert [f['path'] for f in got['files']] == ['/game/legends/config/version.txt', '/usr/local/lib/pad/game']
    assert got['identity'] == {'/game/legends/legend_main.pyc': 'ab'}
    for said in ('', '/usr/local/lib\n', '/game/@x\n'):
        with pytest.raises(remote_send_jjp.SendError, match="which folder its game is in"):
            remote_send_jjp._ap_paths(rec, _Machine(said))


def test_machine_facts():
    script = maker_machines.names_script()
    assert script.index('/game/RickAndMorty/RMGame.pyc') < script.index('/usr/bin/gamelauncher')
    assert '/usr/bin/pkgprocess' in maker_machines.DETECT['ap']
    assert maker_machines.NAMES['ap'] == 'American Pinball' and maker_machines.READ_ONLY['ap'] == '/'
    assert 'python2' in maker_machines.GAMES['ap'].split()
    prof = machine_care.PROFILES['ap']
    assert '/game/log.txt' in machine_care.AP_LOG_LIST and '/game/xlog.txt' in machine_care.AP_LOG_LIST
    assert 'local_config' in machine_care.AP_RESTORE and machine_care.AP_OLD in machine_care.AP_RESTORE
    assert prof is not None


def test_replay_knows_american_logs(tmp_path):
    zpath = str(tmp_path / 'logs.zip')
    with zipfile.ZipFile(zpath, 'w') as z:
        z.writestr('report.txt', 'game: legends_of_valhalla\n')
        z.writestr('game/log.txt', 'Running game\n')
        z.writestr('local_config.tar', b'')
    logs = machine_replay.read_logs(zpath)
    assert logs.maker == 'ap'
    assert "On American Pinball machines PAD's modes record the games" in machine_replay.why_no_games(logs)


@POSIX
def test_scan_names_an_american_game(tmp_path):
    from pinball_decryptor.core import machine_scan
    (tmp_path / 'usr/local/lib/pad').mkdir(parents=True)
    (tmp_path / 'usr/local/lib/pad/game').write_text('legends_of_valhalla\n')
    (tmp_path / 'usr/local/lib/pad/src').write_text('/game/legends/padssh\n')
    line = remote_send.GAME_LINK
    for path in ("/home/pinball", "/etc/init.d/S02pinprog", "/etc/pinball.conf", "/games/game", "/jjpe/",
                 "/game/code", "/game/RickAndMorty", "/usr/local/lib/pad"):
        line = line.replace(path, str(tmp_path) + path)
    out = subprocess.run(["sh", "-c", line], capture_output=True, text=True).stdout
    assert machine_scan.game_of(out) == 'legends_of_valhalla'
