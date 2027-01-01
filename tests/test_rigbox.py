"""PAD-2501, PAD-2592: every maker's emulator but Stern Spike 2 / 3's and
Spooky's runs in a container on a Mac, through tools/rigbox/rigbox.sh.

These run the real rigbox.sh against a `docker` stand-in that prints what it
was asked, as test_spkbox.py does for Spooky's box.
"""
import os
import re
import subprocess

import pytest

from pinball_decryptor.webui import macbox
from tests.conftest import HAS_BASH

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOX = os.path.join(ROOT, "tools", "rigbox", "rigbox.sh")

needs_bash = pytest.mark.skipif(not (os.path.isfile(BOX) and HAS_BASH),
                                reason="rig or working bash not present")

#: rig -> its maker (one container per maker) and whether its games are Intel
RIGS = {"ap": ("ap", True), "bof": ("bof", True), "cgc": ("cgc", False),
        "cgcpf": ("cgc", False), "dp": ("dp", True), "pb": ("pb", True),
        "pbio": ("pb", True), "pedretti": ("pedretti", False),
        "p2k": ("p2k", True), "spike1": ("spike1", False)}


def _start(rig):
    """The script that starts a rig's game."""
    return "start.sh" if rig == "spike1" else "watch.sh"


_FAKE = r"""
W=$(mktemp -d)
mkdir -p "$W/bin" "$W/home/games" "$W/home/more" "$W/ctl" "$W/try"
for a in "$W/apps/app" "$W/home/dev/app"; do
    t=$a/tools; p=$a/pinball_decryptor
    for r in ap_emu bof_emu cgc_emu cgcpf_emu dp_emu pb_emu pbio_emu proc_emu \
             p2k_emu pedretti_emu spike1_emu \
             spooky_emu jjp_emu padvm proc_modes replay rigbox; do
        mkdir -p "$t/$r"; echo x > "$t/$r/watch.sh"; echo x > "$t/$r/start.sh"
    done
    mkdir -p "$t/xbox_emu"; for f in project.sh project_kept.sh lay_over.py boxrigs.sh; do echo x > "$t/xbox_emu/$f"; done
    mkdir -p "$t/spike2_emu/docker" "$t/spike2_emu/pfpage" "$t/spike2_emu/codeselect" \
             "$p/core/video_mode/engine" "$p/plugins/ap" "$p/plugins/bof" "$p/plugins/cgc" \
             "$p/plugins/stern" "$p/plugins/pinball2000"
    for f in pfweb.py rig_room.sh room_follow.py gpupick.py copylock.sh ensurebuild.sh playfield.py prebuilt.sh docker/boxctl.py docker/binfmt.sh; do
        echo x > "$t/spike2_emu/$f"
    done
    echo x > "$t/rigboard.sh"; echo x > "$t/blkwatch_core.py"; echo x > "$t/modebot_core.py"; echo x > "$t/battlebot_core.py"
    for f in __init__.py core/__init__.py plugins/__init__.py plugins/ap/games.py \
             plugins/bof/pck.py plugins/cgc/mods.py plugins/stern/spike1.py \
             plugins/pinball2000/chips.py; do echo x > "$p/$f"; done
    echo FROM > "$t/rigbox/Dockerfile"; echo x > "$t/rigbox/entrypoint.sh"
done
echo g > "$W/home/games/game one.bin"; echo u > "$W/home/more/update.zip"
echo m > "$W/try/mode.so"
cat > "$W/bin/docker" <<'EOF'
#!/bin/bash
echo "DOCKER $*" >> "$W/log"
case "$1" in
    ps) [ -f "$W/up" ] && cat "$W/up"; exit 0 ;;
    rm) rm -f "$W/up"; exit 0 ;;
    run) case " $* " in *" -d "*) n=${*#*--name }; echo "${n%% *}" > "$W/up" ;; esac; exit 0 ;;
    exec)
        case "$*" in
            *"cat /run/pad-box.ready"*) echo 48000 ;;
            *"test -f"*) [ -f "$W/hidden" ] && exit 1 ;;
            *pgrep*) [ -f "$W/window" ] || exit 1 ;;
            *"tar --no-same-owner"*) tar -tf - | sed 's/^/COPIED /' >> "$W/log" ;;
            *cuse.sh*) [ ! -f "$W/nocuse" ] || exit 3 ;;
            *watch.sh*) echo "KEYS-IN-ENV=${BOF_KEYS:-}" >> "$W/log"; exit "${FAKE_RC:-0}" ;;
            *status.sh*) echo "wsl=1"; echo "running=1" ;;
        esac
        exit 0 ;;
esac
exit 0
EOF
printf '#!/bin/bash\necho Darwin\n' > "$W/bin/uname"
chmod +x "$W/bin/"*
export W PATH="$W/bin:$PATH" HOME="$W/home"
unset PAD_DOCKER PAD_RIGBOX_IMAGE PAD_RIGBOX_STAGE PAD_RIGBOX_NAME PAD_RIGBOX_PLATFORM \
      PAD_RIGBOX_VNC_PORT PAD_RIGBOX_AUDIO_PORT PAD_VNC_GEOMETRY PAD_SLOT PAD_AUDIO_CTL
"""


def _box(args, where="home/dev", env="", setup=""):
    with open(BOX, "rb") as fh:
        body = fh.read().decode("utf-8")
    # $0 is the shell under `bash -s`, so SELF is pinned to the fake app's rig
    pin = 'SELF=$(cd "$(dirname "$0")" && pwd)'
    assert pin in body
    body = body.replace(
        pin, 'SELF=$(cd "$W/%s/app/tools/rigbox" && pwd)' % where, 1)
    trap = ('trap \'echo "--LOG--"; cat "$W/log" 2>/dev/null; '
            'find "$W/home/Library" -type f 2>/dev/null; rm -rf "$W"\' EXIT')
    # in a shell of its own: its `exec docker` would take the trap with it.
    # One stream: WSL's bash.exe relays two, in either order.
    script = "\n".join(["exec 2>&1", _FAKE, trap, setup, "set -- %s" % args,
                        "export PAD_AUDIO=0 %s" % env,
                        "(\n%s\n)\nexit $?\n" % body])
    out = subprocess.run(["bash", "-s"], input=script.encode("utf-8"),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         timeout=60)
    text = out.stdout.decode("utf-8", "replace")
    said, _, log = text.partition("--LOG--\n")
    return out.returncode, said, log.splitlines()


def _calls(log, *words):
    return [ln for ln in log if ln.startswith("DOCKER ")
            and all(w in ln for w in words)]


GAME = '"$W/home/games/game one.bin"'


@needs_bash
@pytest.mark.parametrize("rig", sorted(RIGS))
def test_a_start_runs_the_makers_idle_box_then_watch_sh_inside_it(rig):
    maker, intel = RIGS[rig]
    rc, said, log = _box("%s %s %s" % (rig, _start(rig), GAME), env="PAD_SLOT=0")
    assert rc == 0, said
    (run,) = _calls(log, "DOCKER run ", " -d ")
    assert "--name pad-rig-%s " % maker in run and "--privileged" in run
    assert ("--platform linux/amd64" in run) == intel
    # the checkout and the game's folder are both read only
    assert "/home/dev/app:/pad/app:ro" in run
    assert "/home/games:/pad/files/0:ro" in run
    assert "-v pad-rig-%s-var:/var/tmp" % maker in run
    # the screen the app opens is the one this box publishes, on loopback
    assert "-p 127.0.0.1:%d:5900" % macbox.VNC_PORTS[maker] in run
    (watch,) = _calls(log, "DOCKER exec ", "/" + _start(rig))
    assert "-u 0" in watch and "-e PAD_SLOT" in watch
    assert ("bash /pad/app/tools/%s_emu/%s /pad/files/0/game one.bin"
            % (rig, _start(rig))) in watch
    # a game that came up keeps its box
    assert not _calls(log[log.index(watch):], "DOCKER rm ")


def test_every_maker_has_its_own_ports():
    """Two makers' games can be up at once, beside Stern's and Spooky's, and
    none takes 5900, the Mac's own screen (PAD-2189)."""
    with open(BOX, encoding="utf-8") as fh:
        body = fh.read()
    found = re.findall(r"MAKER=(\w+);\s+PORT=(\d+); AUDIO_PORT=(\d+)", body)
    assert {m: int(p) for m, p, _ in found} == macbox.VNC_PORTS
    vnc = [int(p) for _, p, _ in found]
    audio = [int(a) for _, _, a in found]
    assert len(set(vnc)) == len(set(audio)) == 8
    assert not {5900, 5901, 5902} & set(vnc)
    assert "UNSEEN=%d " % macbox.UNSEEN in body
    assert "NOCUSE=%d\n" % macbox.NOCUSE in body


@needs_bash
def test_spike1_runs_on_what_the_image_carries():
    """Its emulator is in the image, and the engine's own ARM handler (one for
    every container there is) is never touched."""
    rc, said, log = _box("spike1 start.sh %s" % GAME)
    assert rc == 0, said
    (start,) = _calls(log, "/start.sh")
    for v in ("S1_BOX=1", "S1_QEMU_SELF=1", "S1_PIVOT=0", "S1_DEV=/run/devtmpfs",
              "S1_QEMU=/opt/spike1/qemu-arm"):
        assert "-e %s " % v in start
    # its devices are there before the game is
    (cuse,) = _calls(log, "cuse.sh")
    assert log.index(cuse) < log.index(start)
    assert not _calls(log, "modprobe")


@needs_bash
def test_an_engine_with_no_cuse_is_said_and_leaves_no_box():
    rc, said, log = _box("spike1 start.sh %s" % GAME, setup='touch "$W/nocuse"')
    assert rc == macbox.NOCUSE and "no CUSE" in said
    assert len(_calls(log, "modprobe cuse")) == 1
    assert not _calls(log, "/start.sh")
    assert _calls(log)[-1].startswith("DOCKER rm -f pad-rig-spike1")


@needs_bash
def test_spike1_s_idle_answer_and_its_files():
    rc, said, _log = _box("spike1 status.sh")
    assert rc == 0 and {"wsl=1", "running=0", "distro=box", "qemu_built=1"} <= set(said.split())
    rc, _said, log = _box("spike1 s1io.py")
    assert rc == 1 and not _calls(log, "s1io.py")            # no box, no files
    rc, _said, log = _box("spike1 s1io.py", setup='echo pad-rig-spike1 > "$W/up"')
    assert rc == 0 and _calls(log, "exec -i -u 0", "python3 -u /pad/app/tools/spike1_emu/s1io.py")


@needs_bash
@pytest.mark.parametrize("rig", ["p2k", "spike1"])
def test_a_rig_with_no_playfield_window_opens_none(rig):
    rc, said, log = _box("%s playfield" % rig, setup='echo pad-rig-%s > "$W/up"' % rig)
    assert rc == 0, said
    assert not _calls(log, "python3")
    rc, said, _log = _box("%s playfield" % rig)
    assert rc == 1 and "not running" in said


def test_the_ready_made_image_is_built_from_the_same_files():
    """scripts/toolbox_image.py tags the published image, rigbox.sh asks for it."""
    from scripts import toolbox_image
    with open(BOX, encoding="utf-8") as fh:
        body = fh.read()
    src = re.search(r"^BOX_SRC=\((.*?)\)$", body, re.S | re.M).group(1)
    names = [os.path.basename(p) for p in re.findall(r'"([^"]+)"', src)]
    mine = toolbox_image.sources("pad-rigs-emu")
    assert [os.path.basename(p) for p in mine] == names
    with open(os.path.join(ROOT, "tools", "rigbox", "Dockerfile"), encoding="utf-8") as fh:
        docker = fh.read()
    for n in names[1:]:
        assert n in docker, n


@needs_bash
def test_two_files_from_two_folders_are_both_mounted():
    """The Big Lebowski's disk image and its update."""
    rc, said, log = _box('dp watch.sh %s "$W/home/more/update.zip"' % GAME)
    assert rc == 0, said
    (run,) = _calls(log, "DOCKER run ", " -d ")
    assert "/home/games:/pad/files/0:ro" in run
    assert "/home/more:/pad/files/1:ro" in run
    (watch,) = _calls(log, "DOCKER exec ", "watch.sh")
    assert watch.endswith("/pad/files/0/game one.bin /pad/files/1/update.zip")


@needs_bash
def test_the_update_passphrases_are_not_on_a_command_line():
    """Every user's `ps` shows a command line."""
    rc, said, log = _box("bof watch.sh %s" % GAME, env="BOF_KEYS=hush-hush")
    assert rc == 0, said
    assert "KEYS-IN-ENV=hush-hush" in log
    assert _calls(log, "watch.sh", "-e BOF_KEYS ")
    assert not _calls(log, "hush-hush") and "hush-hush" not in said


@needs_bash
def test_a_failed_start_removes_the_box_and_keeps_the_rigs_exit_code():
    rc, _said, log = _box("ap watch.sh %s" % GAME, env="FAKE_RC=6")
    assert rc == 6
    assert _calls(log)[-1].startswith("DOCKER rm -f pad-rig-ap")


@needs_bash
def test_a_file_the_engine_cannot_see_is_said_not_run():
    """A folder the engine does not share is EMPTY in the box (PAD-884)."""
    rc, said, log = _box("pb watch.sh %s" % GAME, setup='touch "$W/hidden"')
    assert rc == macbox.UNSEEN
    assert "cannot see" in said and "home folder" in said
    assert not _calls(log, "DOCKER exec ", "watch.sh")


@needs_bash
def test_a_missing_game_file_starts_nothing():
    rc, said, log = _box('ap watch.sh "$W/home/games/none.pkg"')
    assert rc == 2 and "no such game file" in said
    assert not _calls(log, "DOCKER run ")


@needs_bash
def test_an_installed_app_is_copied_under_home():
    """/Applications is not shared by colima."""
    rc, said, log = _box("cgc watch.sh %s" % GAME, where="apps")
    assert rc == 0, said
    (run,) = _calls(log, "DOCKER run ", " -d ")
    stage = "/home/Library/Application Support/pinball_decryptor/rig_box"
    assert stage + ":/pad/app:ro" in run and "/apps/app:/pad/app" not in run
    staged = "\n".join(log)
    for f in ("tools/cgc_emu/watch.sh", "tools/rigboard.sh",
              "tools/spike2_emu/docker/boxctl.py", "tools/spike2_emu/pfweb.py", "tools/spike2_emu/prebuilt.sh",
              "plugins/ap/games.py", "plugins/bof/pck.py", "plugins/cgc/mods.py",
              "tools/spike1_emu/start.sh", "plugins/stern/spike1.py",
              "plugins/pinball2000/chips.py", "tools/xbox_emu/project.sh", "tools/xbox_emu/lay_over.py"):
        assert stage + "/" in staged and f in staged, f


@needs_bash
@pytest.mark.parametrize("var", ["PADMODES_DIR", "PADVM_DIR", "BOF_PAD_OVERLAY",
                                 "PAD_MODS", "PAD_PROJECT"])
def test_try_its_folder_is_copied_in(var):
    """It can sit in macOS's temp folder, which colima does not share."""
    rc, said, log = _box("ap watch.sh %s" % GAME, env='%s="$W/try"' % var)
    assert rc == 0, said
    assert "COPIED ./mode.so" in log
    (watch,) = _calls(log, "DOCKER exec ", "watch.sh")
    assert "-e %s=/pad/in/%s" % (var, var) in watch


@needs_bash
def test_the_game_kept_from_the_last_start_is_asked_for_by_its_key():
    """PAD-2770: no folder to copy in, and the question is asked before there is a box."""
    rc, said, log = _box("bof watch.sh %s" % GAME, env="PAD_PROJECT=kept:abc")
    assert rc == 0, said
    (watch,) = _calls(log, "DOCKER exec ", "watch.sh")
    assert "-e PAD_PROJECT=kept:abc" in watch and not [ln for ln in log if "/pad/in/" in ln]
    rc, said, log = _box("bof ../xbox_emu/project_kept.sh bof abc")
    (ask,) = _calls(log, "DOCKER run ", "project_kept.sh")
    assert "--rm" in ask


@needs_bash
def test_status_with_no_box_is_the_rigs_idle_answer():
    rc, said, log = _box("dp status.sh")
    assert rc == 0 and said.split() == ["wsl=1", "running=0"]
    # asked every two seconds: one question, nothing built or downloaded
    assert len(_calls(log)) == 1


@needs_bash
@pytest.mark.parametrize("rig, script", [("dp", "../ap_emu/playtail.sh"), ("spike1", "playtail.sh")])
def test_the_sound_log_follows_the_game_in_its_box(rig, script):
    """PAD-2754: with a box the follower runs in it; without one it ends, and builds nothing."""
    rc, _said, log = _box("%s %s %s" % (rig, script, rig))
    assert rc == 0 and len(_calls(log)) == 1
    rc, _said, log = _box("%s %s %s" % (rig, script, rig), env="PAD_PLAYLOG=1", setup='echo pad-rig-%s > "$W/up"' % rig)
    (run,) = _calls(log, "DOCKER exec ", "playtail.sh")
    assert rc == 0 and "-u 0" in run and "-e PAD_PLAYLOG" in run


@needs_bash
def test_another_makers_box_is_not_this_ones():
    rc, said, _log = _box("dp status.sh", setup='echo pad-rig-ap > "$W/up"')
    assert "running=0" in said


@needs_bash
def test_stop_runs_the_rigs_stop_then_removes_the_box():
    rc, said, log = _box("pbio stop.sh", setup='echo pad-rig-pb > "$W/up"')
    assert rc == 0, said
    (stop,) = _calls(log, "stop.sh")
    assert "-u 0" in stop and "/pad/app/tools/pbio_emu/stop.sh" in stop
    assert _calls(log)[-1] == "DOCKER rm -f pad-rig-pb"


@needs_bash
@pytest.mark.parametrize("rig,script", [
    ("ap", "ap_emu/appf.py"), ("bof", "bof_emu/bofpf.py"),
    ("cgc", "cgc_emu/cgcpf.py"), ("cgcpf", "cgc_emu/cgcpf.py"),
    ("dp", "dp_emu/dppf.py"), ("pb", "pb_emu/pbpf.py"),
    ("pbio", "pb_emu/pbpf.py"), ("pedretti", "cgc_emu/cgcpf.py")])
def test_the_playfield_opens_once_on_the_boxs_screen(rig, script):
    assert os.path.isfile(os.path.join(ROOT, "tools", *script.split("/")))
    up = 'echo pad-rig-%s > "$W/up"; ' % RIGS[rig][0]
    args = "%s playfield --slot 0 --table /var/tmp/t.json" % rig
    env = 'PAD_AUDIO_CTL="$W/ctl/audio_ctl.json"'
    rc, said, log = _box(args, setup=up, env=env)
    assert rc == 0, said
    (win,) = _calls(log, "python3 /pad/app/tools/" + script)
    assert "-d -u pad -e DISPLAY=:0" in win and "--table /var/tmp/t.json" in win
    # BoF's and DP's windows know no --audio-ctl
    assert ("--audio-ctl /tmp/pad_ctl/audio_ctl.json" in win) == (
        rig not in ("bof", "dp"))
    assert ("--stop-req" in win) == (rig == "ap")
    # asked again with it open: no second window
    rc, said, log = _box(args, setup=up + 'touch "$W/window"', env=env)
    assert rc == 0 and not _calls(log, "python3")


@needs_bash
def test_the_windows_stop_button_reaches_the_tabs_file():
    """AP's playfield has Stop emulator: boxctl.py says STOP, and the tab
    watches a file of its own for it."""
    with open(BOX, encoding="utf-8") as fh:
        fn = re.search(r"^ctl_apply\(\) \{\n.*?^\}\n", fh.read(), re.S | re.M)
    script = ('D=$(mktemp -d); PAD_AUDIO_CTL="$D/a.json"; PAD_STOP_REQ="$D/stop"\n'
              + fn.group(0) +
              "printf 'CTL {\"gain\": 0.5}\\nSTOP\\n' | ctl_apply\n"
              'cat "$D/a.json"; [ -f "$D/stop" ] && echo ASKED; rm -rf "$D"\n')
    out = subprocess.run(["bash", "-s"], input=script.encode("utf-8"),
                         stdout=subprocess.PIPE, timeout=30).stdout.decode()
    assert '{"gain": 0.5}' in out and "ASKED" in out


@needs_bash
def test_the_two_cpu_types_have_tags_of_their_own():
    """An engine may hold one platform per tag."""
    tags = {}
    for rig in ("cgc", "ap"):
        _rc, _said, log = _box("%s watch.sh %s" % (rig, GAME))
        run = _calls(log, "DOCKER run ", " -d ")[0]
        tags[rig] = re.search(r"pad-rigs-emu:c\d+\S*", run).group(0)
    assert tags["cgc"] == tags["ap"] + "-own"


def test_an_unknown_rig_is_refused():
    if not HAS_BASH:
        pytest.skip("no bash")
    rc, said, log = _box("jjp watch.sh x")
    assert rc == 2 and "no such emulator" in said and not _calls(log)
