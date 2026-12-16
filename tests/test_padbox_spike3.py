"""PAD-2186: a Mac runs Spike 3 games in a box of their own.

padbox.sh routes ``s3launch.sh ...`` (what emulate_core._s3_argv asks for on
macOS) into a privileged container with the app's Spike 3 parts mounted under
/pad/app, the card and key file mounted read-only under /pad/s3in, and two
volumes for the decrypted store and the slots. These tests feed padbox.sh to
bash with `uname` saying Darwin and a `docker` stand-in that prints what it was
asked, as test_padbox_mac_sharing.py does.
"""
import os
import subprocess

import pytest

from tests.conftest import HAS_BASH

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOX = os.path.join(ROOT, "tools", "spike2_emu", "docker", "padbox.sh")
S3BOX = os.path.join(ROOT, "tools", "spike2_emu", "docker", "s3box.sh")
S3LAUNCH = os.path.join(ROOT, "tools", "spike3_emu", "s3launch.sh")
S3RUN = os.path.join(ROOT, "tools", "spike3_emu", "s3run.sh")
DOCKERFILE = os.path.join(ROOT, "tools", "spike2_emu", "docker", "Dockerfile")

needs_bash = pytest.mark.skipif(not (os.path.isfile(BOX) and HAS_BASH),
                                reason="rig or working bash not present")

# $W/home is HOME; $W/apps is a place Docker cannot share (a disk image).
_FAKE = r"""
W=$(mktemp -d)
trap 'rm -rf "$W"' EXIT
mkdir -p "$W/bin" "$W/home/cards" "$W/home/proj" "$W/apps/stray"
for a in "$W/home/dev/app" "$W/apps/app"; do
    mkdir -p "$a/tools/spike2_emu/docker" "$a/tools/spike3_emu" \
             "$a/tools/stern-spike-3/tools" "$a/pinball_decryptor/plugins/stern"
    echo x > "$a/tools/spike2_emu/watch.sh"
    echo x > "$a/tools/rigboard.sh"
done
echo card > "$W/home/cards/p.raw"
echo card > "$W/apps/stray/p.raw"
echo '{}' > "$W/home/proj/padkeys.json"
cat > "$W/bin/docker" <<'EOF'
#!/bin/bash
echo "DOCKER $*"
exit 0
EOF
cat > "$W/bin/uname" <<'EOF'
#!/bin/bash
echo Darwin
EOF
cat > "$W/bin/rsync" <<'EOF'
#!/bin/bash
echo "RSYNC $*"
for a; do :; done; dst=$a
src=${@: -2:1}
cp -R "$src" "$dst"
EOF
chmod +x "$W/bin/"*
export PATH="$W/bin:$PATH" HOME="$W/home"
"""


def _box(where, args):
    with open(BOX, "rb") as fh:
        body = fh.read().decode("utf-8")
    pin = 'SELF=$(cd "$(dirname "$0")" && pwd)'
    assert pin in body
    body = body.replace(pin, "SELF=$(pwd)", 1)
    prelude = "\n".join([
        _FAKE,
        'cd "$W/%s/app/tools/spike2_emu/docker"' % where,
        "set -- s3launch.sh %s" % args,
        "export PAD_BOX_IMAGE=pad2186-test:1 PAD_AUDIO=0",
        "",
    ])
    out = subprocess.run(["bash", "-s"], input=(prelude + body).encode("utf-8"),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         timeout=60)
    text = out.stdout.decode("utf-8", "replace")
    runs = [ln for ln in text.splitlines() if ln.startswith("DOCKER run ")
            and "binfmt.sh" not in ln]
    return out.returncode, runs, text


@needs_bash
def test_a_run_starts_the_spike3_box_with_the_card_and_key_mounted():
    rc, runs, text = _box("home/dev", '"$W/home/cards/p.raw" 1 240 --audio '
                                      '--keyfile "$W/home/proj/padkeys.json"')
    assert rc == 0, text
    assert len(runs) == 1, text
    run = runs[0]
    assert "--privileged" in run and "-u 0" in run and "--init" in run, run
    assert "--name pad-spike3" in run, run
    assert "pad-spike3-home:/var/lib/pad-s3" in run, run
    assert "pad-spike3-slots:/var/tmp/pad-s3" in run, run
    assert "/home/dev/app/tools/spike3_emu:/pad/app/tools/spike3_emu:ro" in run, run
    assert "/home/dev/app/pinball_decryptor/plugins/stern:" \
           "/pad/app/pinball_decryptor/plugins/stern:ro" in run, run
    assert "/home/cards:/pad/s3in/card:ro" in run, run
    assert "/home/proj:/pad/s3in/keyfile:ro" in run, run
    assert run.endswith("docker/s3box.sh /pad/s3in/card/p.raw 1 240 --audio "
                        "--keyfile /pad/s3in/keyfile/padkeys.json"), run
    assert "PAD_S3_BOX=1" in run and "PAD_AUDIO_SINK=relay" in run, run
    assert "127.0.0.1:" in run and ":5900" in run, run


@needs_bash
def test_an_app_outside_home_is_copied_into_home_first():
    rc, runs, text = _box("apps", '"$W/home/cards/p.raw" 1 240')
    assert rc == 0, text
    run = runs[-1]
    stage = "/home/Library/Application Support/pinball_decryptor/spike3_box"
    assert stage + "/tools/spike3_emu:/pad/app/tools/spike3_emu:ro" in run, run
    assert "/apps/app/" not in run, run


@needs_bash
def test_a_card_docker_cannot_share_is_named_not_mounted_empty():
    rc, runs, text = _box("home/dev", '"$W/apps/stray/p.raw" 1 240')
    assert rc == 1, text
    assert "outside the folders Docker can share" in text, text
    assert not any("--name pad-spike3" in r for r in runs), text


@needs_bash
def test_setup_and_check_run_the_launcher_in_a_one_step_box():
    rc, runs, text = _box("home/dev", "--setup")
    assert rc == 0, text
    run = runs[-1]
    assert "--entrypoint /bin/bash" in run, run
    assert run.endswith("/pad/app/tools/spike2_emu/docker/s3box.sh --setup"), run


@needs_bash
def test_stop_with_no_box_up_says_so_and_starts_nothing():
    rc, runs, text = _box("home/dev", "--stop 1")
    assert rc == 0, text
    assert "was not running" in text, text
    assert not runs, text


def test_the_launcher_needs_no_qemu_on_an_arm_host():
    with open(S3LAUNCH, encoding="utf-8") as fh:
        body = fh.read()
    assert '[ "$(uname -m)" = aarch64 ] ||' in body
    with open(S3RUN, encoding="utf-8") as fh:
        run = fh.read()
    assert '[ "$(uname -m)" = aarch64 ] && NATIVE=1' in run
    assert 'GEXEC=(/.padqemu/game "$PROG")' in run


def test_the_image_carries_what_the_spike3_rig_needs():
    with open(DOCKERFILE, encoding="utf-8") as fh:
        body = fh.read()
    for pkg in ("python3-cryptography", "curl", "xz-utils",
                "binutils-aarch64-linux-gnu"):
        assert pkg in body, pkg
    assert os.path.isfile(S3BOX)
