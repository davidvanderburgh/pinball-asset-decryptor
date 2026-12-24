"""PAD-2374: with several versions on one American Pinball or Pinball Brothers machine, backups, restores and reports
use the folder of the version that plays, while the game's name stays the installed game's."""

import shutil
import subprocess
import sys
import tarfile

import pytest

from pinball_decryptor.core import machine_care, maker_machines, remote_send
from pinball_decryptor.plugins.pb import video_modes

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="needs a POSIX sh")


def _sh(root, script):
    for path in ("/etc/", "/game", "/var/lib/pad"):
        script = script.replace(path, str(root) + path)
    r = subprocess.run(["sh", "-c", script], capture_output=True)
    assert r.returncode == 0, r.stderr.decode()
    return r.stdout


def _pb(tmp_path, menu):
    for d in ("etc/init.d", "game/abba/nvram", "game/abba-1.4.5/nvram", "game/padboot", "var/lib/pad"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "etc/init.d/S02pinprog").write_text("gamedir=/game/unknown\n")
    (tmp_path / "game/abba/nvram/audits").write_text("first")
    (tmp_path / "game/abba-1.4.5/nvram/audits").write_text("second")
    (tmp_path / "game/padboot/current").symlink_to(tmp_path / "game/abba-1.4.5")
    conf = "gamedir=%s/game/abba\n" % tmp_path
    if menu:
        conf += "[ -f /game/padboot/pinprog ] && gamedir=/game/padboot\n"
    (tmp_path / "etc/pinball.conf").write_text(conf)


@pytest.mark.parametrize("menu, want", [(True, b"second"), (False, b"first")])
def test_pb_backup_and_restore_follow_the_version_that_plays(tmp_path, menu, want):
    _pb(tmp_path, menu)
    tar = tmp_path / "b.tar"
    tar.write_bytes(_sh(tmp_path, machine_care.PB_BACKUP))
    with tarfile.open(tar) as tf:
        assert tf.extractfile("nvram/audits").read() == want
    plays, other = ("abba-1.4.5", "abba") if menu else ("abba", "abba-1.4.5")
    (tmp_path / "game" / plays / "nvram/audits").write_text("later")
    kept = (tmp_path / "game" / other / "nvram/audits").read_bytes()
    shutil.copy(tar, str(tmp_path) + machine_care.JJP_UPLOAD)
    _sh(tmp_path, machine_care.PB_RESTORE)
    assert (tmp_path / "game" / plays / "nvram/audits").read_bytes() == want
    assert (tmp_path / "game" / other / "nvram/audits").read_bytes() == kept


def test_pb_name_stays_the_games(tmp_path):
    _pb(tmp_path, True)
    assert _sh(tmp_path, maker_machines.GAME_SH["pb"]).decode().strip() == "abba"
    assert _sh(tmp_path, remote_send.GAME_LINK).decode().strip().endswith("/game/abba/pinprog")


@pytest.mark.parametrize("start, want", [("1.2", b"second"), ("gone", b"first"), (None, b"first")])
def test_ap_backup_follows_the_version_that_plays(tmp_path, start, want):
    for d, text in (("game/local_config", "first"), ("game/pad_boot/1.2/local_config", "second")):
        (tmp_path / d).mkdir(parents=True)
        (tmp_path / d / "scores").write_text(text)
    (tmp_path / "game/legends/pad/boot").mkdir(parents=True)
    if start:
        (tmp_path / "game/legends/pad/boot/start").write_text(start + "\n")
    tar = tmp_path / "b.tar"
    tar.write_bytes(_sh(tmp_path, machine_care.PROFILES["ap"]["backup"]))
    with tarfile.open(tar) as tf:
        assert tf.extractfile("local_config/scores").read() == want


def test_a_video_mode_keeps_the_boot_menu(tmp_path):
    conf = tmp_path / "pinball.conf"
    conf.write_text(video_modes.conf_text("queen"))
    ask = '. "%s"; echo "$gamedir $LD_PRELOAD"' % conf
    assert subprocess.run(["sh", "-c", ask], capture_output=True, text=True).stdout == "/game/queen \n"
    (tmp_path / "game/padboot").mkdir(parents=True)
    (tmp_path / "game/padboot/pinprog").write_text("")
    conf.write_text(conf.read_text().replace("/game/", str(tmp_path) + "/game/"))
    out = subprocess.run(["sh", "-c", ask], capture_output=True, text=True).stdout
    assert out == "%s/game/padboot \n" % tmp_path
