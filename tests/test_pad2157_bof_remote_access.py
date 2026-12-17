"""PAD-2157: remote access in a Barrels of Fun game update.

The machine unpacks the ``.fun`` into ``/home/pinball/extracted/decrypt`` and installs the login profile it carries,
and that profile is the game's loop, so the project's Remote access choice rides the update (core/ssh_bof.py,
plugins/bof/remote_access.py).  These pin the profile change, what the update carries and the machine facts a Send
and Machine care use; the machine side is proven with the vendor's own update scripts and profiles
(docs/validation/2026-12-16-pad-2157-bof-remote-access.md).
"""
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import machine_care, maker_machines, ssh_bof, ssh_card
from pinball_decryptor.core.card_extras import ExtrasError

# the shape of the vendor's profiles (Labyrinth's update/.bash_profile, Dune's updated_bash_profile), not their text
LAB = """#
# ~/.bash_profile
#

[[ -f ~/.bashrc ]] && . ~/.bashrc

while true
do
 clear
 ./startgame
 sleep .2
 if [ ! -f /home/pinball/GAMEUPDATING ]; then sudo systemerror; sudo reboot; fi
break;
done
"""
DUNE = """# Update check string - Godot Code looks for the date on the next line
# 2025.06.23
# ~/.bash_profile
#

clear
while true; do ./startgame; if test -f /home/pinball/CODEUPDATE; then sleep 1; fi; done
./error
"""


def _key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    pub = ed25519.Ed25519PrivateKey.generate().public_key()
    return pub.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode() + ' t@pad'


@pytest.mark.parametrize('text', [LAB, DUNE])
def test_profile_runs_pad_boot_and_holds_the_game(text):
    out = ssh_bof.patch_profile(text)
    assert './startgame' in out                         # once, inside pad_startgame
    assert out.count('./startgame') == 1
    assert out.count('pad_startgame') == 2              # its definition and the loop's call
    assert out.index(ssh_bof.BOOT) < out.index('pad_startgame()')
    assert 'sudo -n /bin/sh %s' % ssh_bof.BOOT in out
    assert ssh_bof.HOLD in out
    # the leading comments stay first: Dune's game reads the date on line 2
    assert out.splitlines()[:2] == text.splitlines()[:2]
    assert ssh_bof.patch_profile(out) == out            # already PAD's: unchanged


def test_profile_pad_does_not_know_is_refused():
    with pytest.raises(ExtrasError):
        ssh_bof.patch_profile('while true; do ./game; done\n')
    with pytest.raises(ExtrasError):
        ssh_bof.patch_profile('./startgame\n./startgame\n')


def test_profile_keeps_crlf():
    out = ssh_bof.patch_profile(DUNE.replace('\n', '\r\n'))
    assert '\n' not in out.replace('\r\n', '')


def test_update_carries_padssh_on_and_off():
    on = dict(enabled=True, public_keys=_key())
    names = [n for n, _d, _m in ssh_bof.members(on)]
    assert names == ['dropbear', 'dropbearkey', 'sftp-server', 'sshd', 'authorized_keys', 'pad-boot']
    files = dict((n, (d, m)) for n, d, m in ssh_bof.members(on))
    assert files['authorized_keys'][1] == 0o600
    boot = files['pad-boot'][0].decode()
    assert 'mount -o remount,rw /' in boot and 'systemctl mask --runtime sshd.service' in boot
    assert b'Barrels of Fun' in files['sshd'][0]
    off = ssh_bof.members(dict(enabled=False))
    assert [n for n, _d, _m in off] == ['pad-boot']
    assert b'unmask --runtime' in off[0][1] and b'rm -rf "$S"' in off[0][1]
    assert ssh_bof.members(None) == []
    paths = [p for p, _d, _m in ssh_bof.installed(on)]
    assert ssh_bof.FILES['authorized_keys'] in paths and ssh_bof.BOOT in paths


def test_machine_facts():
    assert maker_machines.NAMES['bof'] == 'Barrels of Fun'
    script = maker_machines.names_script()
    assert 'PAD_HOLD="/run/pad-hold"' in script and script.rstrip().endswith('PAD_HOLD=""; fi')
    assert maker_machines.READ_ONLY['bof'] == '/'
    assert 'bof' in machine_care.PROFILES and machine_care.PROFILES['bof']['root'] == 'app_userdata'
    assert 'bof' in ssh_card.QUALIFIED_PLATFORMS and 'bof' in ssh_card.MAKERS


def test_games_that_cannot_take_it_say_why():
    from pinball_decryptor.plugins.bof import remote_access
    said = []
    for game in ('winchester', 'bonjovi'):
        assert remote_access.usable(game, dict(enabled=True), lambda m, _k: said.append(m)) is None
    assert len(said) == 2 and all("can't go on" in m for m in said)
    assert remote_access.usable('labyrinth', dict(enabled=True), None) == dict(enabled=True)
    assert ssh_bof.inspect_source('C:/x/lab.fun')['supported']
    assert ssh_bof.inspect_source('C:/x/dune.fun')['supported']
    assert not ssh_bof.inspect_source('C:/x/winchester.fun')['supported']
    assert not ssh_bof.inspect_source('C:/x/bon-jovi_2026.10.01.fun')['supported']


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="needs a POSIX sh")
@pytest.mark.parametrize("kind, want", [("bof", "lab"), ("pb", "queen"), ("none", "")])
def test_scan_names_the_game(tmp_path, kind, want):
    """The scan's game line answers on each maker's machine and only there: the Pinball Brothers branch once
    answered "unknown" on every other machine, so a Barrels of Fun machine was never named."""
    from pinball_decryptor.core import machine_scan, remote_send
    root = tmp_path / "m"
    if kind == "bof":
        (root / "home/pinball/craze").mkdir(parents=True)
        (root / "home/pinball/updatecode.sh").write_text('if [ -f "$MOUNTPOINT/lab.fun" ]; then\n')
    if kind == "pb":
        (root / "etc/init.d").mkdir(parents=True)
        (root / "etc/init.d/S02pinprog").write_text("gamedir=/game/queen\n")
    line = remote_send.GAME_LINK
    for path in ("/home/pinball", "/etc/init.d/S02pinprog", "/etc/pinball.conf", "/games/game", "/jjpe/"):
        line = line.replace(path, str(root) + path)
    out = subprocess.run(["sh", "-c", line], capture_output=True, text=True).stdout
    assert machine_scan.game_of(out) == want
