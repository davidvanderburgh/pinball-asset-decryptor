"""PAD-953: the Spooky emulator on a Mac runs in a container, through
tools/spooky_emu/docker/spkbox.sh.

The box is started idle and every rig script - watch.sh included - is a
`docker exec` into it, because watch.sh returns at attract and leaves the game
running. These run the real spkbox.sh against a `docker` stand-in that prints
what it was asked (and a `uname` that says Darwin where the Mac's copying is
the point), as test_padbox_mac_sharing.py does for the Spike 2 box.
"""
import os
import re
import subprocess

import pytest

from tests.conftest import HAS_BASH

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spooky_emu")
BOX = os.path.join(RIG, "docker", "spkbox.sh")

needs_bash = pytest.mark.skipif(not (os.path.isfile(BOX) and HAS_BASH),
                                reason="rig or working bash not present")

# $W/home is HOME; $W/apps/app is an installed app outside it (/Applications),
# $W/home/dev/app a checkout under it. Each holds the files the box mounts.
_FAKE = r"""
W=$(mktemp -d)
trap 'rm -rf "$W"' EXIT
mkdir -p "$W/bin" "$W/home/games" "$W/ctl"
for a in "$W/apps/app" "$W/home/dev/app"; do
    mkdir -p "$a/tools/spooky_emu/docker" "$a/tools/proc_emu" "$a/tools/ap_emu" "$a/tools/replay" \
             "$a/tools/spike2_emu/pfpage" "$a/tools/spike2_emu/docker" \
             "$a/pinball_decryptor/plugins/spooky"
    echo x > "$a/tools/spooky_emu/watch.sh"
    mkdir -p "$a/tools/xbox_emu"; echo x > "$a/tools/xbox_emu/project.sh"; echo x > "$a/tools/xbox_emu/lay_over.py"
    echo x > "$a/tools/spike2_emu/pfweb.py"; echo x > "$a/tools/spike2_emu/prebuilt.sh"
    echo x > "$a/tools/spike2_emu/rig_room.sh"; echo x > "$a/tools/spike2_emu/room_follow.py"
    echo x > "$a/tools/spike2_emu/docker/boxctl.py"
    echo x > "$a/tools/rigboard.sh"
    echo x > "$a/tools/blkwatch_core.py"; echo x > "$a/tools/modebot_core.py"
    echo keys > "$a/pinball_decryptor/plugins/spooky/games.py"
    echo FROM > "$a/tools/spooky_emu/docker/Dockerfile"
    echo x > "$a/tools/spooky_emu/docker/entrypoint.sh"
done
echo pkg > "$W/home/games/ac-gamecode.pkg"
cat > "$W/bin/docker" <<'EOF'
#!/bin/bash
echo "DOCKER $*" >> "$W/log"
# also out: `exec docker ...` replaces the script, so no EXIT trap reads the log
case "$*" in exec*) echo "DOCKER $*" ;; esac
case "$1" in
    ps) [ -f "$W/up" ] && echo pad-spooky; exit 0 ;;
    rm) rm -f "$W/up"; exit 0 ;;
    run) case " $* " in *" -d "*) touch "$W/up" ;; esac; exit 0 ;;
    exec)
        case "$*" in
            *"cat /run/pad-box.ready"*) echo 48000 ;;
            *"test -f"*) [ -f "$W/hidden" ] && exit 1 ;;
            *watch.sh*) echo "== Ready =="; exit "${FAKE_RC:-0}" ;;
            *status.sh*) echo "wsl=1"; echo "running=1" ;;
        esac
        exit 0 ;;
esac
exit 0
EOF
printf '#!/bin/bash\necho Darwin\n' > "$W/bin/uname"
chmod +x "$W/bin/"*
export W PATH="$W/bin:$PATH" HOME="$W/home"
"""


def _box(where, args, env="", setup=""):
    with open(BOX, "rb") as fh:
        body = fh.read().decode("utf-8")
    # $0 is the shell under `bash -s`, so SELF is pinned to the fake app's rig
    pin = 'SELF=$(cd "$(dirname "$0")" && pwd)'
    assert pin in body
    body = body.replace(pin, 'SELF=$(cd "$W/%s/app/tools/spooky_emu/docker" && pwd)'
                        % where, 1)
    prelude = "\n".join([_FAKE, setup, "set -- %s" % args,
                         "export PAD_SPK_BOX_IMAGE=pad953-test:1 %s" % env, ""])
    # spkbox.sh exits; the log is read from an EXIT trap that runs first
    prelude += 'trap \'echo "--LOG--"; cat "$W/log" 2>/dev/null; ' \
               'ls -R "$W/home/Library" 2>/dev/null; rm -rf "$W"\' EXIT\n'
    out = subprocess.run(["bash", "-s"],
                         input=(prelude + body).encode("utf-8"),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         timeout=60)
    text = out.stdout.decode("utf-8", "replace")
    return out.returncode, text


def _lines(text, prefix):
    return [ln for ln in text.splitlines() if ln.startswith(prefix)]


@needs_bash
def test_a_start_runs_an_idle_amd64_box_then_watch_sh_inside_it():
    rc, text = _box("home/dev", 'watch.sh "$W/home/games/ac-gamecode.pkg"',
                    env='PAD_SLOT=0 PAD_VISIBLE=1 PAD_AUDIO=0 '
                        'PAD_TITLE=Alice PAD_AUDIO_CTL="$W/ctl/audio_ctl.json"')
    assert rc == 0, text
    run = [ln for ln in _lines(text, "DOCKER run ") if " -d " in ln]
    assert len(run) == 1, text
    run = run[0]
    # Intel games: the image runs as amd64 everywhere (Rosetta / qemu on
    # Apple silicon); privileged for run_game.sh's namespaces
    assert "--platform linux/amd64" in run and "--privileged" in run
    # under home: the checkout itself is mounted, read only, at /pad/app
    assert "/home/dev/app:/pad/app:ro" in run
    assert "/home/games:/pad/files:ro" in run
    # PAD-1177: the volume folder is no longer mounted (read only, the
    # window's Volume / Mute could not write it); the box keeps a copy
    assert "/pad/ctl" not in run
    assert "127.0.0.1:5901:5900" in run and "127.0.0.1:45998:45998" in run
    text = text.split("--LOG--", 1)[1]
    watch = [ln for ln in _lines(text, "DOCKER exec ") if "watch.sh" in ln]
    assert len(watch) == 1, text
    w = watch[0]
    assert "-u 0" in w
    assert "/pad/app/tools/spooky_emu/watch.sh /pad/files/ac-gamecode.pkg" in w
    assert "-e PAD_SLOT=0" in w and "-e PAD_VISIBLE=1" in w
    assert "-e PAD_TITLE=Alice" in w
    # the box's own copy of the host's Volume / Mute file
    assert "-e PAD_AUDIO_CTL=/tmp/pad_ctl/audio_ctl.json" in w
    # a run that reached attract keeps its box
    assert not [ln for ln in _lines(text, "DOCKER rm ")
                if text.index(ln) > text.index(w)]


@needs_bash
def test_try_its_folder_is_copied_into_the_box():
    """PAD-2501: the Modes tab names a folder on the Mac, which the box has not
    got; Try it on a Mac played the stock game."""
    rc, text = _box("home/dev", 'watch.sh "$W/home/games/ac-gamecode.pkg"',
                    env='SPK_PAD_OVERLAY="$W/home/games"')
    assert rc == 0, text
    log = text.split("--LOG--", 1)[1]
    copy = [ln for ln in _lines(log, "DOCKER exec ") if "tar --no-same" in ln]
    watch = [ln for ln in _lines(log, "DOCKER exec ") if "watch.sh" in ln]
    assert len(copy) == 1 and "/pad/in/overlay" in copy[0]
    assert "-e SPK_PAD_OVERLAY=/pad/in/overlay" in watch[0]


@needs_bash
def test_the_projects_changes_are_copied_into_the_box():
    """PAD-2770: the app makes them in macOS's temp folder, which colima does not share."""
    rc, text = _box("home/dev", 'watch.sh "$W/home/games/ac-gamecode.pkg"', env='PAD_PROJECT="$W/home/games"')
    assert rc == 0, text
    log = text.split("--LOG--", 1)[1]
    copy = [ln for ln in _lines(log, "DOCKER exec ") if "tar --no-same" in ln]
    watch = [ln for ln in _lines(log, "DOCKER exec ") if "watch.sh" in ln]
    assert len(copy) == 1 and "/pad/in/PAD_PROJECT" in copy[0]
    assert "-e PAD_PROJECT=/pad/in/PAD_PROJECT" in watch[0]


@needs_bash
def test_a_failed_start_removes_the_box():
    rc, text = _box("home/dev", 'watch.sh "$W/home/games/ac-gamecode.pkg"',
                    env="FAKE_RC=6")
    assert rc == 6, text
    log = text.split("--LOG--", 1)[1]
    assert log.rstrip().splitlines()[-1].startswith("DOCKER rm -f pad-spooky")


@needs_bash
def test_a_file_the_engine_cannot_see_is_said_not_run():
    """A folder the engine does not share is EMPTY in the box (PAD-884)."""
    rc, text = _box("home/dev", 'watch.sh "$W/home/games/ac-gamecode.pkg"',
                    setup='touch "$W/hidden"')
    assert rc == 4, text
    assert "cannot see" in text and "home folder" in text
    assert not [ln for ln in _lines(text, "DOCKER exec ") if "watch.sh" in ln]


@needs_bash
def test_an_installed_app_is_copied_under_home_with_the_games_keys():
    """/Applications is not shared by colima: the rig, the rigs it borrows
    from and the Spooky plugin's games.py (the .pkg keys) go under home."""
    rc, text = _box("apps", 'watch.sh "$W/home/games/ac-gamecode.pkg"')
    assert rc == 0, text
    run = [ln for ln in _lines(text, "DOCKER run ") if " -d " in ln][0]
    stage = "/home/Library/Application Support/pinball_decryptor/spooky_box"
    assert stage + ":/pad/app:ro" in run
    assert "/apps/app:/pad/app" not in run
    listing = text.split("--LOG--", 1)[1]
    for f in ("games.py", "watch.sh", "pfweb.py", "prebuilt.sh", "rigboard.sh", "boxctl.py", "blkwatch_core.py", "modebot_core.py",
              "project.sh", "lay_over.py"):
        assert f in listing, listing


@needs_bash
def test_status_with_no_box_is_the_rigs_idle_answer():
    rc, text = _box("home/dev", "status.sh")
    assert rc == 0
    out = [ln for ln in text.split("--LOG--")[0].splitlines()
           if not ln.startswith("DOCKER ")]
    assert out == ["wsl=1", "running=0"]


@needs_bash
def test_status_with_a_box_asks_the_box_as_root():
    rc, text = _box("home/dev", "status.sh", setup='touch "$W/up"')
    assert rc == 0, text
    ex = [ln for ln in _lines(text, "DOCKER exec ") if "status.sh" in ln]
    assert ex and "-u 0" in ex[0] and "pad-spooky bash /pad/app/tools/spooky_emu/status.sh" in ex[0]


@needs_bash
def test_the_sound_log_follows_the_game_in_its_box():
    """PAD-2754: with a box the follower runs in it; without one it ends, and builds nothing."""
    rc, text = _box("home/dev", "../ap_emu/playtail.sh spooky")
    assert rc == 0 and not _lines(text, "DOCKER exec ") and not _lines(text, "DOCKER build")
    rc, text = _box("home/dev", "../ap_emu/playtail.sh spooky", env="PAD_PLAYLOG=1", setup='touch "$W/up"')
    (run,) = [ln for ln in _lines(text, "DOCKER exec ") if "playtail.sh" in ln]
    assert rc == 0 and "-u 0" in run and "-e PAD_PLAYLOG=1" in run


@needs_bash
def test_stop_runs_the_rigs_stop_then_removes_the_box():
    rc, text = _box("home/dev", "stop.sh", setup='touch "$W/up"')
    assert rc == 0, text
    log = text.split("--LOG--", 1)[1].splitlines()
    i = next(n for n, ln in enumerate(log) if "stop.sh" in ln)
    assert log[i].startswith("DOCKER exec -u 0 pad-spooky bash")
    assert any(ln.startswith("DOCKER rm -f pad-spooky") for ln in log[i:])


@needs_bash
def test_the_playfield_opens_in_the_box_as_pad_on_its_screen():
    rc, text = _box("home/dev", "playfield /var/tmp/pad_spkproc/rig0/switches.json",
                    env='PAD_AUDIO_CTL="$W/ctl/audio_ctl.json"',
                    setup='touch "$W/up"')
    assert rc == 0, text
    ex = [ln for ln in _lines(text, "DOCKER exec ") if "spkpf.py" in ln][0]
    assert "-d -u pad -e DISPLAY=:99" in ex
    assert "--table /var/tmp/pad_spkproc/rig0/switches.json" in ex
    assert "--audio-ctl /tmp/pad_ctl/audio_ctl.json" in ex


# ---- PAD-1177: the volume file, both ways -----------------------------------
#
# spkbox.sh's ctl_sync runs here with `docker` a shell function and the box a
# folder: the REAL spike2_emu/docker/boxctl.py runs on it, as `docker exec -i`
# runs it in the box, and the REAL AP switch window (appf.App, which spkpf.py
# is) moves Volume and Mute in the box's copy. $D/mac is the app's folder,
# $D/box the box's /tmp/pad_ctl.

BOXCTL = os.path.join(ROOT, "tools", "spike2_emu", "docker", "boxctl.py")
APPF = os.path.join(ROOT, "tools", "ap_emu", "appf.py")

_CTL_PRELUDE = r"""
set -u
D=$(mktemp -d)
NAME=pad-spooky BOX_CTL_DIR=/tmp/pad_ctl BOXCTL=/pad/app/tools/spike2_emu/docker/boxctl.py
mkdir -p "$D/mac"
PAD_AUDIO_CTL="$D/mac/audio_ctl.json"
cat > "$D/boxctl.py" <<'BOXCTLEOF'
%(boxctl)s
BOXCTLEOF
docker() {
  case "$1" in
    inspect) [ -f "$D/up" ] && cat "$D/up"; return 0 ;;
    exec) ;;
    *) return 0 ;;
  esac
  [ -f "$D/up" ] || return 1
  echo "exec ${*:2}" >> "$D/execs"
  python3 "$D/boxctl.py" "$D/box"
}
upto() { for _ in $(seq 1 60); do eval "$1" && return 0; sleep 0.1; done; return 1; }
# the box goes as spkbox.sh's Stop takes it: removed, and its boxctl.py with it
box_down() { rm -f "$D/up"; pkill -f "$D/boxctl.py"; }
# the switch window's own Volume / Mute (appf.App._write_audio, unchanged)
window() {
  python3 - "$D/box/audio_ctl.json" "$1" %(apdir)s <<'PYEOF'
import sys
sys.path.insert(0, sys.argv[3])
import appf
app = appf.App.__new__(appf.App)          # only the volume half is used
app.audio_ctl, app.host = sys.argv[1], None
what, val = sys.argv[2].split("=")
if what == "volume":
    app._write_audio(gain=float(val) / 100.0)
else:
    app._write_audio(muted=val == "1")
PYEOF
}
"""


def _sh_function(body, name):
    m = re.search(r"^%s\(\) \{\n.*?^\}\n" % name, body, re.S | re.M)
    if not m:
        m = re.search(r"^%s\(\) \{.*\}\n" % name, body, re.M)
    assert m, "%s() not found in spkbox.sh" % name
    return m.group(0)


def _wsl(path):
    # `bash` on a Windows runner is WSL's (C:\x -> /mnt/c/x)
    if os.name != "nt":
        return path
    drive, rest = os.path.splitdrive(os.path.abspath(path))
    return "/mnt/%s%s" % (drive[0].lower(), rest.replace("\\", "/"))


def _run_sync(body, timeout=60):
    with open(BOX, "rb") as fh:
        box = fh.read().decode("utf-8")
    with open(BOXCTL, "rb") as fh:
        boxctl = fh.read().decode("utf-8")
    apdir = "'%s'" % _wsl(os.path.dirname(APPF))
    script = "\n".join([_CTL_PRELUDE % {"boxctl": boxctl, "apdir": apdir}]
                       + [_sh_function(box, n) for n in
                          ("box_id", "ctl_feed", "ctl_apply", "ctl_sync")]
                       + [body, 'rm -rf "$D"', ""])
    out = subprocess.run(["bash", "-s"], input=script.encode("utf-8"),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         timeout=timeout)
    return out.returncode, out.stdout.decode("utf-8", "replace")


@needs_bash
def test_the_tabs_slider_reaches_the_boxs_copy():
    rc, text = _run_sync(r"""
echo '{"gain": 0.5, "muted": false}' > "$D/mac/audio_ctl.json"
ctl_sync & CS=$!                            # no box yet: ends at once
wait $CS; echo "NO-BOX-RC=$?"
echo box-1 > "$D/up"
ctl_sync & CS=$!
upto 'grep -q 0.5 "$D/box/audio_ctl.json" 2>/dev/null' && echo IN-1
echo '{"gain": 0.5, "muted": true}' > "$D/mac/audio_ctl.json"
upto 'grep -q true "$D/box/audio_ctl.json"' && echo IN-2
box_down; kill $CS 2>/dev/null; wait $CS 2>/dev/null
""")
    for word in ("NO-BOX-RC=0", "IN-1", "IN-2"):
        assert word in text, (word, text)


@needs_bash
def test_the_sync_ends_with_its_own_box_not_the_next_runs():
    # Stop removes the box and the next Start makes one of the same name:
    # the old sync must not go on feeding the new box beside its own sync
    rc, text = _run_sync(r"""
echo '{"gain": 1.0, "muted": false}' > "$D/mac/audio_ctl.json"
echo box-1 > "$D/up"
ctl_sync & CS=$!
upto '[ -s "$D/box/audio_ctl.json" ]' && echo IN
echo box-2 > "$D/up"; pkill -f "$D/boxctl.py"     # a new box, same name
for _ in $(seq 1 50); do kill -0 $CS 2>/dev/null || break; sleep 0.1; done
kill -0 $CS 2>/dev/null && echo STILL-RUNNING || echo ENDED
box_down; kill $CS 2>/dev/null; wait $CS 2>/dev/null
""")
    assert "IN" in text and "ENDED" in text, text


@needs_bash
def test_no_volume_file_setting_syncs_nothing():
    rc, text = _run_sync(r"""
echo box-1 > "$D/up"
PAD_AUDIO_CTL= ctl_sync; echo "UNSET-RC=$?"
[ -e "$D/execs" ] || echo NO-EXECS
""")
    assert "UNSET-RC=0" in text and "NO-EXECS" in text, text


def test_the_rig_plays_to_the_boxs_sound_server_when_told():
    """Both halves of the rig take their PulseAudio socket from
    PAD_PULSE_SOCK (the box's, entrypoint.sh) and default to WSLg's."""
    for f, var in (("spkpath.sh", "SPK_PULSE"), ("proc/sppath.sh", "SPP_PULSE")):
        with open(os.path.join(RIG, f), encoding="utf-8") as fh:
            assert "%s=${PAD_PULSE_SOCK:-/mnt/wslg/PulseServer}" % var in fh.read()
    for f in ("run_game.sh", "proc/run_game.sh"):
        with open(os.path.join(RIG, f), encoding="utf-8") as fh:
            code = [ln for ln in fh.read().splitlines()
                    if not ln.lstrip().startswith("#")]
        assert not [ln for ln in code if "/mnt/wslg/PulseServer" in ln], f
    with open(os.path.join(RIG, "docker", "Dockerfile"), encoding="utf-8") as fh:
        assert "PAD_PULSE_SOCK=/run/pad-pulse/native" in fh.read()


def test_the_mac_build_carries_the_spooky_rig():
    with open(os.path.join(ROOT, "installer", "build_macos.sh"),
              encoding="utf-8") as fh:
        build = fh.read()
    for src in ("tools/spooky_emu:tools/spooky_emu",
                "tools/proc_emu:tools/proc_emu", "tools/ap_emu:tools/ap_emu",
                "tools/rigboard.sh:tools"):
        assert '--add-data "$ROOT_DIR/%s"' % src in build, src
    assert '"$STAGE_DIR/pinball_decryptor:pinball_decryptor"' in build


# PR #17: a Mac with Podman and no docker. The stand-in becomes `podman`
# (saying PODMAN), and every other docker on PATH is taken off it. Not with
# `sed -i` (BSD sed on macOS reads its next word as the suffix), and not by
# dropping a folder that has a docker: on the Linux runner that is /usr/bin,
# mkdir and all - its other tools stay, as links in a folder of their own.
_PODMAN_ONLY = r"""
sed 's/"DOCKER /"PODMAN /' "$W/bin/docker" > "$W/bin/podman"
rm "$W/bin/docker"
chmod +x "$W/bin/podman"
_p= _n=0
while IFS= read -r d; do
    [ -n "$d" ] || continue
    if [ -x "$d/docker" ]; then
        _n=$((_n + 1))
        mkdir -p "$W/path$_n"
        ln -s "$d"/* "$W/path$_n/" 2>/dev/null
        rm -f "$W/path$_n/docker"
        d="$W/path$_n"
    fi
    _p="$_p:$d"
done <<EOF
$(printf %s "$PATH" | tr : '\n')
EOF
export PATH=${_p#:} TMPDIR="$W/tmp"
mkdir -p "$TMPDIR"
"""


@needs_bash
def test_podman_with_no_docker_runs_the_box_through_a_shim():
    rc, text = _box("home/dev", 'watch.sh "$W/home/games/ac-gamecode.pkg"',
                    setup=_PODMAN_ONLY)
    assert rc == 0, text
    log = text.split("--LOG--", 1)[1]
    assert [ln for ln in _lines(log, "PODMAN run ") if " -d " in ln], text
    assert [ln for ln in _lines(log, "PODMAN exec ") if "watch.sh" in ln], text


@needs_bash
def test_pad_docker_naming_podman_wins_and_the_shim_is_one_per_user():
    tmp = subprocess.run(["bash", "-c", "mktemp -d"], stdout=subprocess.PIPE,
                         timeout=30).stdout.decode().strip()
    # inline, not as $0: `bash -c CMD ARG` through WSL's bash.exe loses ARG
    # (a Mac's mktemp answers under /var/folders/.../T, not /tmp)
    assert tmp.startswith("/") and "/tmp." in tmp, tmp
    try:
        setup = (_PODMAN_ONLY + 'export PAD_DOCKER="$W/bin/podman" '
                 'TMPDIR="%s"\n' % tmp)
        for _ in range(2):
            rc, text = _box("home/dev", "status.sh", setup=setup)
            assert rc == 0, text
            assert "PODMAN ps " in text, text
        shims = subprocess.run(["bash", "-c", 'ls "%s"' % tmp],
                               stdout=subprocess.PIPE, timeout=30)
        shims = shims.stdout.decode().split()
    finally:
        subprocess.run(["bash", "-c", 'rm -rf "%s"' % tmp], timeout=30)
    assert len(shims) == 1 and shims[0].startswith("pad-docker-shim-"), shims


def test_the_spike2_box_finds_podman_the_same_way():
    with open(BOX, encoding="utf-8") as fh:
        spk = fh.read()
    pad = os.path.join(ROOT, "tools", "spike2_emu", "docker", "padbox.sh")
    with open(pad, encoding="utf-8") as fh:
        pb = fh.read()
    start = spk.index("# Podman stands in for docker")
    end = spk.index("command -v docker >/dev/null 2>&1 ||", start)
    assert spk[start:end] in pb


# ------------------------------------------- the ready-made image (PAD-2460)

@needs_bash
@pytest.mark.parametrize("pull_rc", [0, 1])
def test_the_box_is_downloaded_and_built_only_when_that_fails(pull_rc):
    setup = """
sed -i.bak '3,$s/^case "$1" in$/case "$1" in\\
    image) [ -f "$W\\/have" ]; exit ;;\\
    pull) exit %d ;;\\
    tag|build) touch "$W\\/have"; exit 0 ;;/' "$W/bin/docker"
""" % pull_rc
    _rc, text = _box("home/dev", 'watch.sh "$W/home/games/ac-gamecode.pkg"',
                     env="PAD_SPK_BOX_IMAGE=", setup=setup)
    log = text.split("--LOG--", 1)[1]
    pulled = _lines(log, "DOCKER pull ")
    assert len(pulled) == 1, text
    assert "--platform linux/amd64" in pulled[0]
    assert re.search(r"ghcr\.io/davidvanderburgh/pad-spooky-emu:c\d+$",
                     pulled[0]), pulled
    assert bool(_lines(log, "DOCKER build ")) == bool(pull_rc), text
    assert [ln for ln in _lines(log, "DOCKER run ") if " -d " in ln], text
