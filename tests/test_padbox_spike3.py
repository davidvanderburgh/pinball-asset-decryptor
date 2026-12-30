"""PAD-2186: a Mac runs Spike 3 games in a box of their own.

padbox.sh routes ``s3launch.sh ...`` (what emulate_core._s3_argv asks for on
macOS) into a privileged container with the app's Spike 3 parts mounted under
/pad/app, the card and key file mounted read-only under /pad/s3in, and two
volumes for the decrypted store and the slots. These tests feed padbox.sh to
bash with `uname` saying Darwin and a `docker` stand-in that prints what it was
asked, as test_padbox_mac_sharing.py does.
"""
import os
import re
import subprocess
import sys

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
    mkdir -p "$a/tools/spike2_emu/docker" "$a/tools/spike3_emu" "$a/tools/replay" \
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


def _box(where, args, extra=""):
    with open(BOX, "rb") as fh:
        body = fh.read().decode("utf-8")
    pin = 'SELF=$(cd "$(dirname "$0")" && pwd)'
    assert pin in body
    body = body.replace(pin, "SELF=$(pwd)", 1)
    prelude = "\n".join([
        _FAKE,
        extra,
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
    # PAD-2189: never the Mac's own 5900, which Screen Sharing refuses
    assert "127.0.0.1:5902:5900" in run and "127.0.0.1:5900:" not in run, run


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


# a box that is up for the first look, whose exec its own ending kills (137)
_ENDING_BOX = r"""
cat > "$W/bin/docker" <<'EOF'
#!/bin/bash
echo "DOCKER $*" >&2
case "$1" in
    ps) [ -e "$HOME/.looked" ] || { touch "$HOME/.looked"; echo pad-spike3; } ;;
    exec) exit 137 ;;
esac
exit 0
EOF
chmod +x "$W/bin/docker"
"""


@needs_bash
def test_a_stop_that_ends_the_box_is_a_stop_that_worked():
    rc, runs, text = _box("home/dev", "--stop 1", _ENDING_BOX)
    assert rc == 0, text
    assert ("exec -u 0 pad-spike3 bash /pad/app/tools/spike3_emu/s3launch.sh --stop 1"
            in text), text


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


# --- the box's own disk (PAD-2186): nothing else evicts the store there ---------

def _s3store():
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location(
        "s3store_pad2186", os.path.join(ROOT, "tools", "spike3_emu", "s3store.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _store(tmp_path, names):
    cards = tmp_path / "cards"
    for i, n in enumerate(names):
        d = cards / n
        d.mkdir(parents=True)
        (d / "manifest.json").write_text("{}")
        stamp = d / ".last_used"
        stamp.write_text("")
        os.utime(stamp, (1000 + i, 1000 + i))      # the first name is the oldest
    (tmp_path / "objects").mkdir()
    return tmp_path


def test_box_room_takes_out_the_least_recently_run_cards_first(tmp_path, monkeypatch):
    s3 = _s3store()
    store = _store(tmp_path, ["old_a", "old_b", "newer", "this_one"])
    (store / "cards" / "this_one.partial").mkdir()
    monkeypatch.setenv("PAD_S3_BOX", "1")
    monkeypatch.setattr(s3, "trees_in_use", lambda st: {"newer"})
    gone = []
    monkeypatch.setattr(s3, "_free_bytes",
                        lambda p: (2 + 5 * len(gone)) * 10 ** 9)
    real = s3.shutil.rmtree
    monkeypatch.setattr(s3.shutil, "rmtree",
                        lambda p, **k: (gone.append(os.path.basename(p)), real(p, **k)))
    s3.box_make_room(str(store), "this_one", 4 * 10 ** 9)   # wants 4 + 8 spare = 12 GB
    assert gone == ["old_a", "old_b"]                         # 2 -> 7 -> 12 GB, oldest first
    left = sorted(os.listdir(store / "cards"))
    assert left == ["newer", "this_one", "this_one.partial"]  # mounted, kept, the build itself


def test_box_room_says_plainly_when_the_disk_cannot_hold_the_card(tmp_path, monkeypatch):
    s3 = _s3store()
    store = _store(tmp_path, ["this_one"])
    monkeypatch.setenv("PAD_S3_BOX", "1")
    monkeypatch.setattr(s3, "_free_bytes", lambda p: 3 * 10 ** 9)
    with pytest.raises(SystemExit) as e:
        s3.box_make_room(str(store), "this_one", 6 * 10 ** 9)
    assert "too full to decrypt this card: 3.0 GB free, 14.0 GB needed" in str(e.value)
    s3.box_make_room(str(store), "this_one", 0)               # after a build: best effort, no error


def test_box_room_is_only_the_boxes_business(tmp_path, monkeypatch):
    s3 = _s3store()
    store = _store(tmp_path, ["old_a", "this_one"])
    monkeypatch.delenv("PAD_S3_BOX", raising=False)
    monkeypatch.setattr(s3, "_free_bytes", lambda p: 0)
    s3.box_make_room(str(store), "this_one", 10 ** 12)        # the WSL store: cardmount.sh's cap
    assert sorted(os.listdir(store / "cards")) == ["old_a", "this_one"]


def test_the_build_makes_room_before_it_writes_and_after():
    with open(os.path.join(ROOT, "tools", "spike3_emu", "s3store.py"), encoding="utf-8") as fh:
        body = fh.read()
    assert "box_make_room(store, cid, meter.total)" in body
    assert "    box_make_room(store, cid, 0)\n" in body.replace("\r\n", "\n")


def test_the_box_has_all_the_app_code_the_store_unlocks_a_card_with(monkeypatch):
    """PAD-2663: PAD-2426 moved the ext4 reader into core/, which the box was not given: no Spike 3 card could be
    unlocked on a Mac."""
    with open(BOX, encoding="utf-8") as fh:
        parts = re.search(r'^ *S3_PARTS="([^"]+)"', fh.read(), re.M).group(1).split()
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "spike3_emu"))
    import s3store
    s3store._app_stern()._luks_otp()
    s3store.sp_keys_source(b"k" * 32)
    used = {os.path.relpath(m.__file__, ROOT).replace(os.sep, "/") for n, m in list(sys.modules.items())
            if n.startswith("pad_s3_stern") and getattr(m, "__file__", None)}
    used |= {"tools/stern-spike-3/tools/luks_otp.py", "tools/spike3_emu/s3read.py", "tools/spike3_emu/winbytes.py"}
    assert "pinball_decryptor/core/ext4_reader.py" in used and len(used) >= 5
    for f in used:
        assert os.path.isfile(os.path.join(ROOT, f)), f
        assert any(f == p or f.startswith(p + "/") for p in parts), "%s is not in the box" % f


# --- a Spike 3 run's windows are named for Spike 3 (PAD-2186) -------------------

def test_spike3_windows_are_titled_for_the_game_and_spike3():
    with open(S3RUN, encoding="utf-8") as fh:
        run = fh.read()
    assert 'PAD_GAME_TITLE="$TGAME" PAD_EMU_LABEL="Spike 3"' in run
    with open(os.path.join(ROOT, "tools", "spike2_emu", "padglhost.c"), encoding="utf-8") as fh:
        c = fh.read()
    assert '"%s%s - Stern %s emulator",\n                 title_tag(), title_game(), emu_label()' \
        in c.replace("\r\n", "\n")
    assert '"%sControls - %s emulator", title_tag(), emu_label()' in c
    assert not [ln for ln in c.splitlines()                    # no hard-coded title left
                if "snprintf" in ln and "Spike 2 emulator" in ln]


@pytest.mark.skipif(sys.platform != "win32", reason="zorder.py loads Windows' user32 as it is imported")
def test_the_window_finders_take_a_spike3_title_as_the_same_window():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "zorder_pad2186", os.path.join(ROOT, "tools", "spike2_emu", "zorder.py"))
    z = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(z)
    assert z.role_of("fallout_le - Stern Spike 3 emulator") == "GAME"
    assert z.role_of("fallout_le [display 2] - Stern Spike 3 emulator") == "GAME2"
    assert z.role_of("Controls - Spike 3 emulator") == "CONTROLS"
    for name in ("padwinpos.py", "screenrec.py"):
        with open(os.path.join(ROOT, "tools", "spike2_emu", name), encoding="utf-8") as fh:
            assert '.replace("Spike 3 emulator", "Spike 2 emulator")' in fh.read(), name


def test_the_spike3_box_lays_its_windows_out_side_by_side():
    with open(S3BOX, encoding="utf-8") as fh:
        box = fh.read()
    game = box.index('title="* - Stern Spike 3 emulator"')
    disp = box.index('title="*[display *] - Stern Spike 3 emulator"')
    assert game < disp                  # openbox: the later matching rule wins
    assert 'title="*virtual playfield"' in box
    assert "openbox --reconfigure" in box
    with open(BOX, encoding="utf-8") as fh:
        assert "PAD_VNC_GEOMETRY=${PAD_VNC_GEOMETRY:-3200x1800x24}" in fh.read()
