"""PAD-2157: remote access in a Spooky game update.

The machine copies the update whole into ``/game/code/uptest`` and its login profile starts
``/game/code/uptest/main.x86_64``, so the project's Remote access choice rides the update: PAD's launcher in the
game program's place, the program beside it and a ``padssh/`` folder (core/ssh_spooky.py,
plugins/spooky/remote_access.py).  These pin what the update carries, the launcher's staging and the machine facts a
Send and Machine care use; the machine side is proven with the real Scooby-Doo update and the machine's own profile
(docs/validation/2026-12-16-pad-2157-spooky-remote-access.md).
"""
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import machine_care, maker_machines, ssh_card, ssh_spooky
from pinball_decryptor.core.card_extras import ExtrasError

POSIX = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="needs a POSIX sh")


def _key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    pub = ed25519.Ed25519PrivateKey.generate().public_key()
    return pub.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode() + ' t@pad'


def test_update_carries_padssh_on_and_off():
    on = dict(enabled=True, public_keys=_key())
    names = [n for n, _d, _m in ssh_spooky.members(on, 'scooby_doo')]
    assert names == ['dropbear', 'dropbearkey', 'sftp-server', 'sshd', 'authorized_keys', 'pad-boot', 'game']
    files = dict((n, (d, m)) for n, d, m in ssh_spooky.members(on, 'scooby_doo'))
    assert files['authorized_keys'][1] == 0o600
    assert files['game'][0] == b'scooby_doo\n'
    assert b'(Spooky)' in files['sshd'][0] and ssh_spooky.GAME_SH.encode() in files['sshd'][0]
    boot = files['pad-boot'][0].decode()
    assert 'mount -o remount,rw /' in boot
    # Debian's own server is ssh.service; the stop line names each unit once
    stop = [line for line in boot.splitlines() if 'mask --runtime' in line]
    assert stop and all(line.count('ssh.service') == 1 for line in stop)
    off = ssh_spooky.members(dict(enabled=False))
    assert [n for n, _d, _m in off] == ['pad-boot']
    assert b'unmask --runtime' in off[0][1] and b'ssh.service' in off[0][1]
    assert ssh_spooky.members(None) == []
    paths = [p for p, _d, _m in ssh_spooky.installed(on, 'scooby_doo')]
    assert ssh_spooky.UPTEST + '/main.x86_64' in paths and ssh_spooky.UPTEST + '/pad-run' in paths
    assert ssh_spooky.FILES['authorized_keys'] in paths and ssh_spooky.BOOT in paths


@pytest.mark.parametrize('layout', ['uptest/', ''])
def test_extras_put_the_launcher_in_the_program_place(tmp_path, layout):
    prog = tmp_path / layout / 'main.x86_64'
    prog.parent.mkdir(parents=True, exist_ok=True)
    prog.write_bytes(b'\x7fELF game')
    out = dict((a, (d, m)) for a, d, m in ssh_spooky.extras(str(tmp_path), dict(enabled=True, public_keys=_key()),
                                                            'scooby_doo'))
    assert out[layout + 'main.x86_64'][0] == ssh_spooky.LAUNCHER.encode()
    assert out[layout + 'pad-game.x86_64'][0] == str(prog)       # the game's own program, beside the launcher
    assert out[layout + 'padssh/pad-boot'][1] == 0o755
    assert ssh_spooky.machine_path(layout + 'main.x86_64', layout) == '/game/code/uptest/pad-game.x86_64'
    assert ssh_spooky.extras(str(tmp_path), None, 'scooby_doo') == []
    with pytest.raises(ExtrasError):
        ssh_spooky.extras(str(tmp_path / 'none'), dict(enabled=False), 'scooby_doo')


def test_machine_path_leaves_out_what_the_install_does_not_copy():
    assert ssh_spooky.machine_path('assets/a.bank', 'uptest/') == '/game/code/assets/a.bank'
    assert ssh_spooky.machine_path('readme.txt', 'uptest/') is None
    assert ssh_spooky.machine_path('main_Data/x', '') == '/game/code/uptest/main_Data/x'


@POSIX
def test_launcher_runs_the_game_from_its_staging_folder(tmp_path):
    """The real program runs from a folder of links under its own name, in the game folder, with its arguments;
    the hold file makes it start again."""
    up = tmp_path / 'uptest'
    (up / 'main_Data').mkdir(parents=True)
    (up / '.update_file').write_text('')
    run = tmp_path / 'ra'
    hold = tmp_path / 'hold'
    pad_run = ssh_spooky.PAD_RUN.replace(ssh_spooky.RUN, str(run)).replace(ssh_spooky.HOLD, str(hold))
    (up / 'pad-run').write_text(pad_run)
    (up / 'main.x86_64').write_text(ssh_spooky.LAUNCHER)
    (up / 'pad-game.x86_64').write_text(
        '#!/bin/sh\necho "$0|$PWD|$*" >> %s/ran\nls -a "$(dirname "$0")" | tr "\\n" " " >> %s/ran\necho >> %s/ran\n'
        % (tmp_path, tmp_path, tmp_path))
    for f in ('main.x86_64', 'pad-game.x86_64'):
        os.chmod(str(up / f), 0o755)
    r = subprocess.run([str(up / 'main.x86_64'), '-a', 'b'], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    first, names = (tmp_path / 'ran').read_text().splitlines()[:2]
    assert first == '%s/main.x86_64|%s|-a b' % (run, up)
    assert 'main_Data' in names and '.update_file' in names and 'pad-run' not in names
    assert 'pad-game.x86_64' not in names and os.path.islink(str(run / 'main_Data'))


def test_machine_facts():
    assert maker_machines.NAMES['spooky'] == 'Spooky Pinball'
    assert maker_machines.READ_ONLY['spooky'] == '/'
    assert maker_machines.GAMES['spooky'] == 'main.x86_64'
    assert 'spooky' in machine_care.PROFILES and machine_care.PROFILES['spooky']['root'] == 'game'
    assert 'spooky' in ssh_card.QUALIFIED_PLATFORMS and 'spooky' in ssh_card.MAKERS
    assert ssh_card.layout('spooky')['hook'] == ssh_spooky.BOOT


def test_settings_restore_keeps_the_folders_owners():
    # the game's /game and the player's home stay theirs: the restore never copies a folder over them
    assert '--no-overwrite-dir' in machine_care.SPK_RESTORE and '--no-overwrite-dir' in machine_care.SPK_ROLL_BACK
    assert 'rm -rf /game ' not in machine_care.SPK_RESTORE


def test_titles_that_cannot_take_it_say_why():
    from pinball_decryptor.plugins.spooky import remote_access
    said = []
    for game in ('jetsons', 'total_nuclear'):
        assert remote_access.usable(game, dict(enabled=True), lambda m, _k: said.append(m)) is None
    assert len(said) == 2 and all("can't go on" in m for m in said)
    assert remote_access.usable('scooby_doo', dict(enabled=True), None) == dict(enabled=True)
    assert ssh_spooky.inspect_source('C:/x/v2025.12.01.09.scooby')['supported']
    assert all(len(maker_machines.CANNOT[v] % dict(game='X')) < 200 for v in set(ssh_spooky.CANNOT.values()))


@POSIX
@pytest.mark.parametrize("kind, want", [("spooky", "scooby_doo"), ("none", "")])
def test_scan_names_the_game(tmp_path, kind, want):
    from pinball_decryptor.core import machine_scan, remote_send
    root = tmp_path / "m"
    if kind == "spooky":
        (root / "game/code/uptest/padssh").mkdir(parents=True)
        (root / "game/code/uptest/padssh/game").write_text("scooby_doo\n")
    line = remote_send.GAME_LINK
    for path in ("/home/pinball", "/etc/init.d/S02pinprog", "/etc/pinball.conf", "/games/game", "/jjpe/", "/game/code", "/usr/local/lib/pad"):
        line = line.replace(path, str(root) + path)
    out = subprocess.run(["sh", "-c", line], capture_output=True, text=True).stdout
    assert machine_scan.game_of(out) == want
