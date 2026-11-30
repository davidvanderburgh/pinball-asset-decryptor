"""PAD-1705: the Spike 3 rig's slot keeper (tools/spike3_emu/s3slot.sh).

Nothing ever removed a Spike 3 run's slot dir (/var/tmp/pad-s3/slot<N>), and
proof runs took a new slot number each time: 111 dead slots held 74 GB and
filled Ubuntu's disk. These drive the keeper in bash over a scratch slot base
(PAD_S3_SLOTS): a run's end trims its slot, the reaper clears dead ones and
spares live ones, and ``free`` hands out the lowest free slot again.
"""
import pathlib
import subprocess

import pytest

from tests.conftest import HAS_BASH

ROOT = pathlib.Path(__file__).resolve().parents[1]
KEEPER = ROOT / "tools" / "spike3_emu" / "s3slot.sh"

pytestmark = pytest.mark.skipif(not HAS_BASH, reason="no usable bash")

# The driver gets the keeper on stdin, not by path: on Windows `bash` may be
# WSL's, which cannot open a Windows path as given.
PRELUDE = r'''
set -u
[ "$(uname -s)" = Linux ] && command -v flock >/dev/null && command -v pgrep >/dev/null || exit 77
T=$(mktemp -d); trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$T"' EXIT
export PAD_S3_SLOTS=$T/pad-s3 PAD_S3_REAP_GRACE=10 PAD_S3_APP_SLOTS=5
K=$T/s3slot.sh
cat > "$K" <<'PAD1705_KEEPER_EOF'
@KEEPER@
PAD1705_KEEPER_EOF
B=$PAD_S3_SLOTS
# mkslot N: a slot as a run leaves it (scratch + the game's state + logs)
mkslot() {
    local sd=$B/slot$1
    mkdir -p "$sd"/games.up/title "$sd"/games.wk/work "$sd"/root "$sd"/frames \
        "$sd"/data.up/nvram "$sd"/root.up/var "$sd"/connectivity.up/dump "$sd"/audio
    head -c 3000000 /dev/zero > "$sd/games.up/title/image.bin"
    echo f > "$sd/frames/f1.png"; echo r > "$sd/padgl.ring"; echo v > "$sd/padvid.shm"
    echo n > "$sd/data.up/nvram/settings"; echo m > "$sd/connectivity.up/dump/mode.log"
    echo b > "$sd/bridge.log"; echo l > "$sd/run.log"; echo p > "$sd/games.patched"
}
# age N: last touched an hour ago (past the grace)
age() { find "$B/slot$1" "$B/slot$1.load" -maxdepth 1 -exec touch -h -d '1 hour ago' {} + 2>/dev/null; }
'''


def _run(body):
    script = PRELUDE.replace("@KEEPER@", KEEPER.read_text().replace("\r\n", "\n")) + body
    r = subprocess.run(["bash", "-s"], input=script.encode(), capture_output=True, timeout=120)
    if r.returncode == 77:
        pytest.skip("needs Linux bash with flock and pgrep")
    out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
    assert r.returncode == 0, out
    return out


def test_trim_drops_the_scratch_and_keeps_the_game_state_and_logs():
    out = _run(r'''
mkslot 3; mkdir -p "$B/slot3.load/img"; head -c 100000 /dev/zero > "$B/slot3.load/img/pages"
bash "$K" trim 3
for x in games.up games.wk root frames padgl.ring padvid.shm audio games.patched; do
    [ -e "$B/slot3/$x" ] && echo "KEPT $x"
done
[ -e "$B/slot3.load" ] && echo "KEPT load"
for x in data.up/nvram/settings connectivity.up/dump/mode.log bridge.log run.log root.up; do
    [ -e "$B/slot3/$x" ] || echo "LOST $x"
done
echo done
''')
    assert "KEPT" not in out and "LOST" not in out and "done" in out


def test_reap_clears_dead_slots_and_spares_live_ones():
    out = _run(r'''
mkslot 3; age 3                         # an app rig slot, dead: trimmed, state kept
mkslot 33; mkdir -p "$B/slot33.load"; age 33   # an ad-hoc slot killed outright: removed whole
mkslot 251; age 251                     # another
mkdir -p "$B/slot90.load"; age 90       # a save-state unpack left alone: removed
mkslot 40                               # ended a minute ago: inside the grace
mkslot 41; age 41                       # its run is alive: holds the slot's lock
mkdir -p "$B/.lock"; flock -x "$B/.lock/slot41" sleep 60 & sleep 0.5
mkslot 42; age 42                       # a helper left behind names the slot
bash -c 'exec -a "$0" sleep 60' "$B/slot42/audio/padrelay" & sleep 0.5
mkslot 43; age 43                       # the starting run's own slot
echo x > "$B/old.out"; touch -d '3 days ago' "$B/old.out"; echo y > "$B/new.out"
mkdir -p "$B/x_old.shots" "$B/x_new.shots"; echo s > "$B/x_old.shots/1.png"; echo s > "$B/x_new.shots/1.png"
find "$B/x_old.shots" -exec touch -d '3 days ago' {} +
bash "$K" reap --except 43
for n in 33 33.load 251 90.load; do [ -e "$B/slot$n" ] && echo "STAYED $n"; done
for n in 40 41 42 43; do [ -e "$B/slot$n/games.up/title/image.bin" ] || echo "REAPED $n"; done
[ -e "$B/slot3/games.up" ] && echo "SCRATCH 3"
[ -e "$B/slot3/data.up/nvram/settings" ] || echo "LOST 3"
[ -e "$B/old.out" ] && echo "OLD FILE"
[ -e "$B/new.out" ] || echo "NEW FILE GONE"
[ -e "$B/x_old.shots" ] && echo "OLD FILE dir"
[ -e "$B/x_new.shots" ] || echo "NEW FILE GONE dir"
[ -e "$B/.lock" ] || echo "NEW FILE GONE locks"
echo done
''')
    for bad in ("STAYED", "REAPED", "SCRATCH", "LOST", "OLD FILE", "NEW FILE GONE"):
        assert bad not in out, out
    assert "slot 33: no run on it, removed" in out and "reaped: 3 slot(s) removed, 1 trimmed" in out


def test_free_reuses_the_lowest_slot_instead_of_climbing():
    out = _run(r'''
# ad-hoc slots from 9001 here: a real run on this machine (slot 7, say) is live by its
# command line whatever the base, and must not shift the numbers
export PAD_S3_APP_SLOTS=9000
a=$(bash "$K" free); b=$(bash "$K" free)     # 9001, then 9002: 9001 is reserved for its caller
mkslot 9001; age 9001                        # its run has ended and gone quiet
c=$(bash "$K" free)                          # 9001 again, not 9003
mkdir -p "$B/.lock"; flock -x "$B/.lock/slot9001" sleep 60 & sleep 0.5
age 9001; age 9002; d=$(bash "$K" free)      # 9001 is live again: 9002
echo "free $a $b $c $d"
''')
    assert "free 9001 9002 9001 9002" in out, out
