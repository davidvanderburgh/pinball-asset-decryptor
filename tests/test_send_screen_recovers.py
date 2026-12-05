"""Simon (2026-12-03): a Send's screen said "CONNECTION LOST / SEND AGAIN FROM PAD" while the Send carried on.

The machine's watchdog (remote_send.SCREEN_WATCH) gives up when PAD's heartbeat is 45 s late. On Wi-Fi a heartbeat ran
late but the connection held, so PAD's reconnect step (REHOLD_SCRIPT, PAD-1436) never ran and the message stayed up
over a Send that finished. The watchdog now leaves a "lost" mark; the next heartbeat (HEARTBEAT_SCRIPT) clears it,
starts the watchdog again and redraws the progress. These run the scripts in a real shell."""
import os
import shutil
import subprocess
import time

import pytest

from pinball_decryptor.core import remote_send as RS

GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"


def _bash():
    if os.name == "nt":
        return GIT_BASH if os.path.isfile(GIT_BASH) else None
    return shutil.which("bash")


def _run(bash, script, w):
    return subprocess.run([bash, "-c", script], capture_output=True, text=True, timeout=30,
                          env=dict(os.environ, W=w))


def test_the_heartbeat_brings_the_progress_back_after_a_false_alarm(tmp_path):
    bash = _bash()
    if not bash:
        pytest.skip("no bash here")
    w = str(tmp_path).replace("\\", "/")
    if os.name == "nt" and w[1:2] == ":":
        w = "/" + w[0].lower() + w[2:]
    with open(os.path.join(str(tmp_path), "fns"), "w", newline="\n") as f:
        f.write('pad_say() { echo "$1" >> $W/said; }\npad_resume() { touch $W/done; }\n')
    # Simon (2026-12-05, "my fans are running"): the watchdog the heartbeat starts again ran on in the background after
    # the test - a busy loop of "sleep 0" that never stopped once pytest removed this folder, one left by every run. Here
    # it may go round 20 times at most, so it always ends.
    watch = (RS.SCREEN_WATCH.replace("@W@", w).replace("@LOST@", "1").replace("sleep 5", "sleep 0")
             .replace("@LOST_SAFE@", "SAFE").replace("@LOST_CHANGED@", "LOST")
             .replace("while true; do", "for _n in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do"))
    assert "for _n in" in watch                         # the bound is in the script the test runs
    with open(os.path.join(str(tmp_path), "watch"), "w", newline="\n") as f:
        f.write(watch)
    with open(os.path.join(str(tmp_path), "phase"), "w", newline="\n") as f:
        f.write("changing\n")
    with open(os.path.join(str(tmp_path), "alive"), "w", newline="\n") as f:
        f.write("%d\n" % (int(time.time()) - 60))
    # the heartbeat is late: the watchdog gives up, says so and marks it
    _run(bash, watch, w)
    said = open(os.path.join(str(tmp_path), "said")).read().split()
    assert said and set(said) == {"LOST"}
    assert os.path.exists(os.path.join(str(tmp_path), "done")) and os.path.exists(os.path.join(str(tmp_path), "lost"))
    # PAD's next heartbeat: the mark cleared, the progress back on the screen (the watchdog it starts again waits the
    # real 45 s, so it does not fire again while this looks)
    with open(os.path.join(str(tmp_path), "watch"), "w", newline="\n") as f:
        f.write(watch.replace("-lt 1 ]", "-lt %d ]" % RS.SCREEN_LOST).replace("sleep 0", "sleep 0.2"))
    beat = RS.HEARTBEAT_SCRIPT.replace("@W@", w) + "PROGRESS"
    _run(bash, beat, w)
    time.sleep(0.5)
    said = open(os.path.join(str(tmp_path), "said")).read().split()
    assert said[-1] == "PROGRESS" and said[0] == "LOST"
    assert not os.path.exists(os.path.join(str(tmp_path), "lost"))
    open(os.path.join(str(tmp_path), "done"), "w").close()      # the watchdog it started stops


def test_a_finished_send_is_not_redrawn():
    # the Send's own last word touches done with no "lost" mark: the heartbeat leaves the screen alone
    assert "rm -f $W/lost $W/done" in RS.HEARTBEAT_SCRIPT
    assert "[ -f $W/done ] || pad_say" in RS.HEARTBEAT_SCRIPT
    assert "touch $W/done $W/lost" in RS.SCREEN_WATCH
    assert "rm -f $W/done $W/lost" in RS.REHOLD_SCRIPT
