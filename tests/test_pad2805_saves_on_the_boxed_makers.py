"""PAD-2805: saves on the boxed makers' rigs (BoF, DP, Pedretti, PB, Spooky) load, have a picture, and start from a
whole copy of the game."""
import io
import os
import shutil
import subprocess
import sys
import tarfile
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the rig's scripts run on Linux")


def _read(*parts):
    with open(os.path.join(TOOLS, *parts), encoding="utf-8") as f:
        return f.read()


def _exe(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


@on_linux
def test_a_proc_game_s_picture_comes_from_its_own_display(tmp_path):
    """Rick and Morty and Alice Cooper: the save asked the Unity rig's script, which said "not running"."""
    rig = tmp_path / "spooky_emu"
    rig.mkdir()
    for n in ("shot.sh", "spkpath.sh"):
        shutil.copy(os.path.join(TOOLS, "spooky_emu", n), rig / n)
    _exe(rig / "proc" / "shot.sh", '#!/bin/bash\necho "proc $1"\n')
    run = tmp_path / "proc_root" / "rig3"
    run.mkdir(parents=True)
    (run / "game.pid").write_text(str(os.getpid()))
    env = dict(os.environ, SPP_ROOT=str(tmp_path / "proc_root"), SPK_ROOT=str(tmp_path / "unity"), PAD_SLOT="3")

    def shot():
        return subprocess.run(["bash", str(rig / "shot.sh"), "/x.png"], env=env, capture_output=True, text=True)
    assert shot().stdout == "proc /x.png\n"
    (run / "game.pid").unlink()
    r = shot()
    assert r.returncode == 1 and "not running" in r.stderr


def test_an_older_save_loads_with_this_version_s_criu_fixes():
    sh = _read("xbox_emu", "boxload.sh")
    assert 'cp "$XBOX_TOOLS/criufix.so" "$BOX/criufix.so"' in sh
    assert "LD_PRELOAD_CRIU=$BOX/criufix.so" in sh


@on_linux
@pytest.mark.skipif(not shutil.which("gcc"), reason="needs gcc")
def test_writing_back_a_full_serial_line_does_not_wait_for_a_reader(tmp_path):
    """Dune: criu wrote 16 KB back to a line that holds 12 and that nobody read yet, and the load never ended."""
    so = tmp_path / "criufix.so"
    subprocess.run(["gcc", "-shared", "-fPIC", "-o", str(so), os.path.join(TOOLS, "xbox_emu", "criufix.c"), "-ldl"],
                   check=True)
    (tmp_path / "w.c").write_text("""
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <unistd.h>
int main(int argc, char **argv) {
    static char b[16384], r[16384]; struct termios t; int m = posix_openpt(O_RDWR | O_NOCTTY), s;
    long n, got = 0, k;
    for (n = 0; n < (long)sizeof b; n++) b[n] = 'a' + n % 26;
    grantpt(m); unlockpt(m); s = open(ptsname(m), O_RDWR | O_NOCTTY);
    tcgetattr(s, &t); cfmakeraw(&t); tcsetattr(s, TCSANOW, &t);
    n = write(s, b, sizeof b);
    printf("%d ", (fcntl(s, F_GETFL) & O_NONBLOCK) != 0);
    fcntl(m, F_SETFL, O_RDWR | O_NONBLOCK);
    usleep(100000);
    while (got < n && (k = read(m, r + got, sizeof r - got)) > 0) { got += k; usleep(20000); }
    printf("%ld %ld %d\\n", n, got, memcmp(b, r, got) != 0);
    return 0;
}
""")
    exe = tmp_path / "w"
    subprocess.run(["gcc", "-o", str(exe), str(tmp_path / "w.c")], check=True)
    r = subprocess.run([str(exe)], env=dict(os.environ, LD_PRELOAD=str(so)), capture_output=True, text=True,
                       timeout=20)
    nonblock, wrote, got, wrong = map(int, r.stdout.split())
    assert nonblock == 0 and wrong == 0             # the line is left as it was, the bytes are the first ones
    assert 4096 <= wrote <= 16384 and got == wrote


def _update(path, files):
    with tarfile.open(path, "w:gz") as t:
        for name, data in files.items():
            i = tarfile.TarInfo("opt/game/" + name)
            i.size = len(data)
            t.addfile(i, io.BytesIO(data))


@pytest.fixture
def predator(tmp_path):
    root = tmp_path / "pb"
    _exe(root / "env" / "bin" / "patchelf", "#!/bin/sh\nexit 0\n")
    upd = tmp_path / "pbpp_predator_game_1_0.upd"
    _update(upd, {"pinprog": b"x", "vidprog": b"x", **{"media/%d.mp4" % n: os.urandom(20000) for n in range(200)}})
    env = dict(os.environ, PB_ROOT=str(root))
    return root / "cache", ["bash", os.path.join(TOOLS, "pb_emu", "prepare.sh"), str(upd)], env


def _whole(build):
    return len(os.listdir(os.path.join(build, "media"))) == 200 and os.path.exists(os.path.join(build, ".complete"))


@on_linux
def test_two_starts_of_one_predator_update_leave_one_whole_copy(predator):
    cache, cmd, env = predator
    runs = []
    for _ in range(3):
        runs.append(subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        time.sleep(0.15)
    outs = [(p.communicate(timeout=60), p.returncode) for p in runs]
    assert [rc for _o, rc in outs] == [0, 0, 0], outs
    builds = {o[0].splitlines()[-1] for o, _rc in outs}
    assert len(builds) == 1 and len(os.listdir(cache)) == 1
    assert _whole(builds.pop().split("=", 1)[1])


@on_linux
def test_a_copy_two_starts_damaged_is_unpacked_again(predator):
    cache, cmd, env = predator
    first = subprocess.run(cmd, env=env, capture_output=True, text=True)
    build = first.stdout.splitlines()[-1].split("=", 1)[1]
    os.unlink(os.path.join(build, "media", "7.mp4"))
    os.makedirs(os.path.join(build, os.path.basename(build) + ".tmp", "media"))
    again = subprocess.run(cmd, env=env, capture_output=True, text=True)
    assert "progress 100" in again.stdout and _whole(build)
    assert not [n for n in os.listdir(build) if n.endswith(".tmp")]
    assert "progress" not in subprocess.run(cmd, env=env, capture_output=True, text=True).stdout


@pytest.mark.parametrize("rig", ["pb", "pedretti", "cgc", "p2k"])
def test_every_unpack_into_a_shared_folder_waits_its_turn(rig):
    sh = _read(rig + "_emu", "prepare.sh")
    assert sh.index("flock -w") < sh.index('if [ -f "$DEST/.complete" ]')
    assert sh.index('touch "$DEST.tmp/.complete"') < sh.index('rm -rf "$DEST"\nmv "$DEST.tmp" "$DEST" || exit 5')
