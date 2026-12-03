"""The Jersey Jack rig lock (PAD-1814): tools/jjp_emu/jjplock.sh.

There is one JJP rig (one jail, one key, one display pair) and it had no lock:
two tickets' runs in it swapped each other's mode library mid-game and pressed
switches in each other's games (PAD-1800/1805). The lock is the Spike 2 rig's
lease (riglock.sh) for that one rig: jjp-0.lock on the board beside the run
record jjp-0.run, and every script that changes the rig asks it first.

These run a scratch copy of the rig against a scratch board, so they touch
nothing real; PAD_JJP_NO_PROCS keeps them blind to a real JJP run on this PC.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "jjp_emu")
BASH = shutil.which("bash")

pytestmark = [
    pytest.mark.skipif(not os.path.isdir(RIG), reason="rig not present"),
    pytest.mark.skipif(not BASH, reason="no bash"),
]

# The scripts that change the rig, and say so to the lock before they act.
GATED = ["watch.sh", "run_game.sh", "killgame.sh", "stop.sh", "jail.sh",
         "unjail.sh", "mount.sh", "jjpsw_launch.sh"]


def _posix(p):
    p = p.replace("\\", "/")
    if re.match(r"^[A-Za-z]:/", p):
        probe = subprocess.run([BASH, "-c", "[ -d /mnt/c ] && echo wsl"],
                               capture_output=True, text=True).stdout
        pre = "/mnt/" if "wsl" in probe else "/"
        p = pre + p[0].lower() + p[2:]
    return p


def _sh(script, timeout=90):
    out = subprocess.run([BASH, "-c", 'R="%s"\n%s' % (_posix(RIG), script)],
                         capture_output=True, text=True, timeout=timeout)
    return out.returncode, out.stdout, out.stderr


# Exports live INSIDE the script: here `bash` may be WSL's, and the test's own
# environment does not cross into it.
_RIG = r'''
t=$(mktemp -d) || exit 1
mkdir -p "$t/tools/jjp_emu" "$t/board"
cp "$R"/*.sh "$t/tools/jjp_emu/" && cp "$R/../rigboard.sh" "$t/tools/"
unset PAD_LABEL PAD_TICKET PAD_NO_CLAIM JJP_RIG_USED PYTEST_CURRENT_TEST PAD_LOCK_IDLE
export PAD_BOARD="$t/board" PAD_JJP_NO_PROCS=1
L() { bash "$t/tools/jjp_emu/jjplock.sh" "$@"; }
run_record() {   # <label> : a fresh run record, as run_game.sh posts it
    printf '{"emu":"jjp","slot":0,"game":"Wonka","title":"","label":"%s","distro":"x","pid":1,"started":%s,"hidden":true,"audio":false,"root":""}\n' \
        "$1" "$(date +%s)" > "$PAD_BOARD/jjp-0.run"
}
old() {   # ten minutes back, with GNU's date -d or the BSD/macOS date -v
    touch -t "$(date -d '-10 minutes' +%Y%m%d%H%M.%S 2>/dev/null || date -v-10M +%Y%m%d%H%M.%S)" "$@"
}
mtime() { stat -c %Y "$1" 2>/dev/null || stat -f %m "$1"; }
'''


def test_one_holder_at_a_time_and_the_record_is_board_json():
    rc, out, err = _sh(_RIG + r'''
L take PAD-1800 wonka run
L take PAD-1805 wonka run 2>/dev/null || echo "refused rc=$?"
L take PAD-1800 again
cat "$PAD_BOARD/jjp-0.lock"
L list | tail -1
rm -rf "$t"
''')
    lines = out.splitlines()
    assert lines[:3] == ["rig=jjp", "refused rc=1", "rig=jjp"], (out, err)
    rec = json.loads(lines[3])
    assert rec["who"] == "PAD-1800" and rec["what"] == "wonka run"
    assert rec["emu"] == "jjp" and rec["slot"] == 0 and rec["taken"] > 0
    assert "PAD-1800" in lines[4] and "idle" in lines[4]


def test_use_renews_mine_and_refuses_someone_elses_lease():
    rc, out, err = _sh(_RIG + r'''
L use PAD-1800 run && echo "mine ok"
old "$PAD_BOARD/jjp-0.lock"
L use PAD-1800 stop && echo "renewed"
[ $(( $(date +%s) - $(mtime "$PAD_BOARD/jjp-0.lock") )) -lt 60 ] && echo "fresh"
L use PAD-1805 drive || echo "other refused rc=$?"
rm -rf "$t"
''')
    assert out.splitlines() == ["mine ok", "renewed", "fresh", "other refused rc=1"], (out, err)
    assert "PAD-1800" in err and "not PAD-1805" in err


def test_a_lapsed_lease_is_cleared_and_taken():
    rc, out, err = _sh(_RIG + r'''
L take PAD-1800 run >/dev/null
old "$PAD_BOARD/jjp-0.lock"
L use PAD-1805 drive && echo "taken"
sed -n 's/.*"who":"\([^"]*\)".*/\1/p' "$PAD_BOARD/jjp-0.lock"
rm -rf "$t"
''')
    assert out.splitlines() == ["taken", "PAD-1805"], (out, err)
    assert "lapsed, cleared" in err


def test_a_running_game_keeps_an_old_lease_held():
    """The run record beats while the game lives: a long game is never "lapsed"."""
    rc, out, err = _sh(_RIG + r'''
L take PAD-1800 run >/dev/null
old "$PAD_BOARD/jjp-0.lock"
run_record PAD-1800
L list | tail -1
L use PAD-1805 drive 2>/dev/null || echo "refused"
L release PAD-1800 2>/dev/null || echo "release refused while up"
L release PAD-1800 --force
rm -rf "$t"
''')
    lines = out.splitlines()
    assert "running" in lines[0] and "Wonka up" in lines[0], out
    assert lines[1:] == ["refused", "release refused while up", "released the JJP rig"], (out, err)


def test_a_run_nobody_locked_is_still_somebodys():
    rc, out, err = _sh(_RIG + r'''
run_record PAD-1800
L use PAD-1805 drive 2>/dev/null || echo "other ticket refused"
L use PAD-1800 stop && echo "its own run ok"
rm -f "$PAD_BOARD/jjp-0.lock"
run_record ""
L use PAD-1805 stop 2>&1 >/dev/null | grep -o "David's own run" || echo "not named"
old "$PAD_BOARD/jjp-0.run"
L use PAD-1805 stop && echo "a stale record is no run"
rm -rf "$t"
''')
    assert out.splitlines() == ["other ticket refused", "its own run ok", "David's own run",
                                "a stale record is no run"], (out, err)


def test_only_the_holder_releases():
    rc, out, err = _sh(_RIG + r'''
L take PAD-1800 run >/dev/null
L release PAD-1805 2>/dev/null || echo "not yours"
L release PAD-1800
[ -f "$PAD_BOARD/jjp-0.lock" ] || echo gone
rm -rf "$t"
''')
    assert out.splitlines() == ["not yours", "released the JJP rig", "gone"], (out, err)


def test_who_is_asking():
    """PAD_LABEL, else PAD_TICKET (the app's "PAD" names nobody); nobody named
    (David from main, an installed app) takes no lock at all."""
    rc, out, err = _sh(_RIG + r'''
. "$t/tools/jjp_emu/padpath.sh"
jjp_rig_use run && echo "nobody: ok, lock=$([ -f "$PAD_BOARD/jjp-0.lock" ] && echo yes || echo no)"
( PAD_LABEL=PAD PAD_TICKET=PAD-7; jjp_rig_use run && echo "app for ticket: $PAD_LABEL $JJP_RIG_USED" )
( PAD_LABEL=PAD-9; jjp_rig_use run 2>/dev/null || echo "PAD-9 refused" )
( PAD_LABEL=PAD-9 JJP_RIG_USED=1; jjp_rig_use run && echo "child of a run skips" )
( PAD_LABEL=PAD-9 PAD_NO_CLAIM=1; jjp_rig_use run && echo "no-claim skips" )
rm -rf "$t"
''')
    assert out.splitlines() == ["nobody: ok, lock=no", "app for ticket: PAD-7 1", "PAD-9 refused",
                                "child of a run skips", "no-claim skips"], (out, err)


def test_a_ticket_checkout_names_itself_by_its_branch():
    rc, out, err = _sh(_RIG + r'''
mkdir -p "$t/gd"; echo "ref: refs/heads/ticket/PAD-1814" > "$t/gd/HEAD"
echo "gitdir: $t/gd" > "$t/.git"
. "$t/tools/jjp_emu/padpath.sh"; echo "$(jjp_own_label)"
echo "ref: refs/heads/main" > "$t/gd/HEAD"; echo "[$(jjp_own_label)]"
rm -rf "$t"
''')
    assert out.splitlines() == ["PAD-1814", "[]"], (out, err)


@pytest.mark.parametrize("script", ["killgame.sh", "run_game.sh"])
def test_a_script_on_someone_elses_rig_stops_before_it_acts(script):
    """The collision itself: PAD-1805's run_game.sh/killgame.sh while PAD-1800
    holds the rig exits 75 before it touches the jail or a process."""
    rc, out, err = _sh(_RIG + r'''
[ -r /proc/1/stat ] || { echo "no-proc"; rm -rf "$t"; exit 0; }
L take PAD-1800 run >/dev/null
PAD_LABEL=PAD-1805 bash "$t/tools/jjp_emu/%s"; echo "rc=$?"
rm -rf "$t"
''' % script)
    if out.strip() == "no-proc":
        pytest.skip("no /proc in this bash")
    assert out.splitlines()[-1] == "rc=75", (out, err)
    assert "PAD-1800" in err


def test_every_script_that_changes_the_rig_asks_first():
    for name in GATED:
        with open(os.path.join(RIG, name), encoding="utf-8") as fh:
            src = fh.read()
        src_at = src.index('. "$HERE/padpath.sh"')
        use_at = src.index("jjp_rig_use ")
        assert src_at < use_at, name
        assert re.search(r'jjp_rig_use "\w+" \|\| exit 75', src), name
        # before it does anything at all (the first mount, kill, copy or launch)
        between = src[src_at:use_at]
        assert not re.search(r"\b(kill|rm|cp|mount|chroot|bash)\b", between), name
    for name in ("jjpdrive.py", "jjppoke.py"):
        with open(os.path.join(RIG, name), encoding="utf-8") as fh:
            src = fh.read()
        assert src.index("jjpsw.rig_use(") < src.index("jjpsw.SwitchShm("), name
