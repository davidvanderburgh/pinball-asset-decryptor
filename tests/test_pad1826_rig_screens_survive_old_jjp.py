"""PAD-1826: a rig's hidden screen survives the JJP scripts from before PAD-1803.

PAD-1803 anchored JJP's own ``pkill -f "Xvfb :1"``, but sessions working from a
worktree branched before it keep the old script, and pkill -f matches anywhere in
a command line: "Xvfb :1" took every rig screen whose number starts with 1 (Spike 2
:1070+N, DP :120+, AP :140+, Spooky :160+, PB :180+). Each rig now starts its Xvfb
with an option before the display number, so the old pattern no longer reaches it,
and the lookups that find a rig's Xvfb by its command line follow the new form.
"""

import os
import re
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LAUNCHERS = [
    "tools/spike2_emu/watch.sh",
    "tools/ap_emu/run_game.sh",
    "tools/ap_emu/apiav/netns.sh",
    "tools/bof_emu/run_game.sh",
    "tools/dp_emu/machine_sim.sh",
    "tools/dp_emu/run_aaiw.sh",
    "tools/dp_emu/run_game.sh",
    "tools/pb_emu/run_game.sh",
    "tools/pbio_emu/run_game.sh",
    "tools/spooky_emu/run_game.sh",
    "tools/spooky_emu/proc/netns.sh",
]

# What the pre-PAD-1803 JJP display.sh / stop.sh / status.sh ran (JJP_NESTED=:1).
OLD_JJP = ["Xvfb :1", "Xephyr :1"]


def _text(rel):
    with open(os.path.join(ROOT, rel), encoding="utf8", newline="") as f:
        return f.read()


def _code(rel):
    return [ln for ln in _text(rel).splitlines() if not ln.lstrip().startswith("#")]


@pytest.mark.parametrize("rel", LAUNCHERS)
def test_every_rig_xvfb_puts_an_option_before_its_display(rel):
    launches = [ln for ln in _code(rel) if re.search(r"(^|[\s;&(])Xvfb\s", ln)
                and not re.search(r"pgrep|pkill|command -v", ln)]
    assert launches, "no Xvfb launch found in " + rel
    for ln in launches:
        assert re.search(r"Xvfb -nolisten tcp \"?:?\$", ln), "%s: %s" % (rel, ln.strip())


@pytest.mark.parametrize("rel", LAUNCHERS)
def test_lookups_by_command_line_follow_the_launch(rel):
    for ln in _code(rel):
        if re.search(r"pgrep -x?f \"Xvfb", ln):
            assert "Xvfb -nolisten tcp $" in ln, "%s: %s" % (rel, ln.strip())


def test_the_slot_lookups_take_both_forms():
    """A screen an older run started (no option first) is still found, as is a new one."""
    pad = _text("tools/spike2_emu/padpath.sh")
    assert 'pgrep -f "(^|/)Xvfb (-nolisten tcp )?:$n( |\\$)"' in pad
    pb = _text("tools/pb_emu/pbpath.sh")
    assert "Xvfb (-nolisten tcp )?:'\"${PB_DISPLAY#:}\"'( |$)'" in pb
    new = re.compile(r"(^|/)Xvfb (-nolisten tcp )?:1071( |$)")
    assert new.search("Xvfb :1071 -screen 0 1920x1080x24 -ac")
    assert new.search("Xvfb -nolisten tcp :1071 -screen 0 1920x1080x24 -ac")
    assert not new.search("Xvfb -nolisten tcp :10710 -screen 0")


def test_the_old_jjp_pattern_misses_the_new_command_lines():
    for disp in (":1071", ":1075", ":120", ":140", ":160", ":180"):
        line = "Xvfb -nolisten tcp %s -screen 0 1920x1080x24 -ac" % disp
        for old in OLD_JJP:
            assert not re.search(old, line), (old, line)
        assert re.search("Xvfb :1", "Xvfb %s -screen 0" % disp)    # what it hit before


def _wsl_has(cmd):
    try:
        return subprocess.run(["bash", "-c", "command -v " + cmd], capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.mark.skipif(not (_wsl_has("Xvfb") and _wsl_has("pgrep")), reason="no Xvfb/pgrep")
def test_a_real_rig_xvfb_is_missed_by_the_old_pattern_and_found_by_the_new():
    """A real Xvfb started exactly as watch.sh starts it: the old JJP pkill pattern
    does not see it; the rig's own lookups do; the old launch form was seen."""
    script = r'''
n=1079
setsid Xvfb -nolisten tcp ":$n" -screen 0 640x480x24 -ac </dev/null >/dev/null 2>&1 &
for i in $(seq 1 50); do P=$(pgrep -xf "Xvfb -nolisten tcp :$n .*"); [ -n "$P" ] && break; sleep 0.1; done
[ -n "$P" ] || { echo NOSTART; exit 0; }
pgrep -f "Xvfb :1" | grep -qx "$P" && echo OLD_HIT || echo OLD_MISS
pgrep -f "(^|/)Xvfb (-nolisten tcp )?:$n( |\$)" | grep -qx "$P" && echo NEW_HIT || echo NEW_MISS
kill "$P"
exec -a "Xvfb :$n -screen 0 640x480x24" sleep 30 & Q=$!; sleep 0.3
pgrep -f "Xvfb :1" | grep -qx "$Q" && echo OLDFORM_HIT || echo OLDFORM_MISS
pgrep -f "(^|/)Xvfb (-nolisten tcp )?:$n( |\$)" | grep -qx "$Q" && echo OLDFORM_FOUND || echo OLDFORM_LOST
kill "$Q"
'''
    out = subprocess.run(["bash", "-s"], input=script.encode(),     # bytes: no CRLF on Windows
                         capture_output=True, timeout=60).stdout.decode(errors="replace").split()
    if "NOSTART" in out:
        pytest.skip("Xvfb did not start here")
    assert "OLD_MISS" in out and "NEW_HIT" in out, out
    if "OLDFORM_HIT" in out:            # exec -a works: an old-form screen is still found
        assert "OLDFORM_FOUND" in out, out


@pytest.mark.skipif(not (_wsl_has("Xvfb") and _wsl_has("pgrep")), reason="no Xvfb/pgrep")
def test_an_old_form_screen_in_reach_is_restarted_not_reused():
    """pad_hidden_display on slot 9: :79 is another distro's (in the table, no process
    here), so it moves to :1079, where a real Xvfb an older run started in the old
    form sits. That one is ours, so it is stopped and :1079 is handed back to be
    started afresh; the new form on the same number is reused as it was."""
    script = r'''
cd tools/spike2_emu 2>/dev/null || exit 3
T=$(mktemp); printf '0000: 00000002 00000000 00010000 0001 01 1 @/tmp/.X11-unix/X79\n0000: 00000002 00000000 00010000 0001 01 1 @/tmp/.X11-unix/X1079\n' > "$T"
. ./padpath.sh >/dev/null 2>&1
setsid Xvfb :1079 -screen 0 640x480x24 </dev/null >/dev/null 2>&1 &
for i in $(seq 1 50); do P=$(pgrep -xf "Xvfb :1079 .*"); [ -n "$P" ] && break; sleep 0.1; done
[ -n "$P" ] || { echo NOSTART; exit 0; }
echo "PICK=$(PAD_NET_UNIX=$T pad_hidden_display 9 2>/dev/null)"
[ -d /proc/$P ] && echo OLD_ALIVE || echo OLD_STOPPED
setsid Xvfb -nolisten tcp :1079 -screen 0 640x480x24 </dev/null >/dev/null 2>&1 &
for i in $(seq 1 50); do Q=$(pgrep -xf "Xvfb -nolisten tcp :1079 .*"); [ -n "$Q" ] && break; sleep 0.1; done
echo "PICK2=$(PAD_NET_UNIX=$T pad_hidden_display 9 2>/dev/null)"
[ -d /proc/$Q ] && echo NEW_KEPT || echo NEW_STOPPED
kill $Q 2>/dev/null; rm -f "$T"
'''
    os.chdir(ROOT)
    out = subprocess.run(["bash", "-s"], input=script.encode(), cwd=ROOT,
                         capture_output=True, timeout=90).stdout.decode(errors="replace").split()
    if "NOSTART" in out:
        pytest.skip("Xvfb did not start here")
    assert "PICK=1079" in out and "OLD_STOPPED" in out, out
    assert "PICK2=1079" in out and "NEW_KEPT" in out, out
