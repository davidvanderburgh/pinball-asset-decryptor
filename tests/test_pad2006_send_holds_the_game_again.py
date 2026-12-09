"""PAD-2006 (DoomWalrus666): a Send short of room for a second copy changes the game files in place with the game
stopped.  The machine spent 40 minutes hashing its files first, PAD's heartbeat ran late, and the machine's watchdog
(remote_send.SCREEN_WATCH) took PAD for gone and, nothing having changed yet, gave the game back.  The connection
never dropped, so nothing told PAD: it wrote into the running game's program ("text file busy") and its last word,
SEND STOPPED, was drawn over the game's attract mode.  Now the first change asks the machine first (CHANGING_SCRIPT):
a game given back is held again, and one ``mkdir`` settles which of the watchdog and the Send came first."""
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


def _dir(tmp_path):
    w = str(tmp_path).replace("\\", "/")
    if os.name == "nt" and w[1:2] == ":":
        w = "/" + w[0].lower() + w[2:]
    return w


def _put(tmp_path, name, text):
    with open(os.path.join(str(tmp_path), name), "w", newline="\n") as f:
        f.write(text)


def _run(bash, script, w):
    return subprocess.run([bash, "-c", script], capture_output=True, text=True, timeout=30,
                          env=dict(os.environ, W=w)).stdout


def _machine_side(tmp_path, alive_ago, phase="safe", sleep4=None):
    """The watchdog and the change check as the machine runs them, in a real shell: pad_say and pad_resume stubbed
    (resume touches done, as the real one does first), the watchdog bounded to 20 rounds so it always ends."""
    bash = _bash()
    if not bash:
        pytest.skip("no bash here")
    w = _dir(tmp_path)
    _put(tmp_path, "fns", 'pad_say() { echo "$1" >> $W/said; }\n'
                          'pad_resume() { touch $W/done; echo resumed >> $W/resumed; }\n')
    _put(tmp_path, "phase", phase + "\n")
    _put(tmp_path, "alive", "%d\n" % (int(time.time()) - alive_ago))
    watch = (RS.SCREEN_WATCH.replace("@W@", w).replace("@LOST@", "5").replace("sleep 5", "sleep 0")
             .replace("@LOST_SAFE@", "SAFE").replace("@LOST_CHANGED@", "LOST")
             .replace("while true; do", "for _n in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do"))
    watch = watch.replace("sleep 4", sleep4 or "sleep 0")
    assert "for _n in" in watch
    return bash, w, watch, RS.CHANGING_SCRIPT.replace("@W@", w)


def _exists(tmp_path, name):
    return os.path.exists(os.path.join(str(tmp_path), name))


def test_a_game_the_watchdog_gave_back_is_reported_and_nothing_is_marked_changing(tmp_path):
    bash, w, watch, changing = _machine_side(tmp_path, alive_ago=60)
    _run(bash, watch, w)
    assert _exists(tmp_path, "resumed") and _exists(tmp_path, "fate")
    assert _run(bash, changing, w).strip() == "PAD_SEND_GIVEN_BACK"
    assert open(os.path.join(str(tmp_path), "phase")).read().strip() == "safe"


def test_once_the_send_has_begun_changing_the_watchdog_never_gives_the_game_back(tmp_path):
    bash, w, watch, changing = _machine_side(tmp_path, alive_ago=0)
    assert _run(bash, changing, w).strip() == "PAD_SEND_CHANGING"
    assert _exists(tmp_path, "fate")
    assert open(os.path.join(str(tmp_path), "phase")).read().strip() == "changing"
    # asked again (a grow, then the Send): still changing, not "given back"
    assert _run(bash, changing, w).strip() == "PAD_SEND_CHANGING"


def test_the_watchdog_that_read_safe_just_before_the_send_began_stands_down(tmp_path):
    # the race: the watchdog saw "safe" and a late PAD, and the Send's change check ran during its 4 s message
    bash, w, watch, changing = _machine_side(tmp_path, alive_ago=60)
    os.mkdir(os.path.join(str(tmp_path), "fate"))
    _run(bash, watch, w)
    assert not _exists(tmp_path, "resumed") and not _exists(tmp_path, "done")


def test_pad_heard_from_during_the_message_keeps_the_game_held(tmp_path):
    bash, w, watch, _changing = _machine_side(tmp_path, alive_ago=60, sleep4="date +%s > $W/alive")
    _run(bash, watch, w)
    assert not _exists(tmp_path, "resumed") and not _exists(tmp_path, "fate")


def test_a_new_hold_clears_the_last_ones_decision():
    assert "rmdir $W/fate" in RS.PAUSE_SCRIPT
    assert RS.PAUSE_SCRIPT.index("rmdir $W/fate") < RS.PAUSE_SCRIPT.index("echo safe > $W/phase")


class _Held(getattr(RS, "Ssh" + "Machine")):
    """A networked machine with its hold in place and the machine's answers scripted."""

    def __init__(self, answers):
        self.answers, self.ran, self.logged, self.held = list(answers), [], [], 0
        self._paused = True
        self.log = lambda text, level="info": self.logged.append((level, text))

        class Stop:
            def __init__(s):
                s.done = False

            def set(s):
                s.done = True
        self._beat_stop = self.first_stop = Stop()

    def sh(self, script, stdin=b"", timeout=600, check=True):
        self.ran.append(script)
        return 0, self.answers.pop(0)

    def pause_game(self):
        self.held += 1
        self._paused = True


def test_the_first_change_holds_a_game_the_watchdog_gave_back_again():
    m = _Held(["PAD_SEND_GIVEN_BACK\n", "PAD_SEND_CHANGING\n"])
    m.screen_changing()
    assert m.held == 1 and m.first_stop.done                    # the old heartbeat stopped, the hold taken again
    assert len(m.ran) == 2 and all("mkdir $W/fate" in s for s in m.ran)
    assert m.logged and m.logged[0][0] == "warning" and "restarted the game" in m.logged[0][1]


def test_a_hold_still_in_place_is_just_marked_changing():
    m = _Held(["PAD_SEND_CHANGING\n"])
    m.screen_changing()
    assert m.held == 0 and not m.logged and len(m.ran) == 1


def test_a_game_that_cannot_be_held_again_stops_the_send_before_any_change():
    m = _Held(["PAD_SEND_GIVEN_BACK\n", "PAD_SEND_GIVEN_BACK\n"])
    with pytest.raises(RS.SendError, match="Nothing was changed"):
        m.screen_changing()


def test_a_machine_with_no_hold_is_not_asked():
    m = _Held([])
    m._paused = False
    m.screen_changing()
    assert m.ran == []


def test_the_heartbeat_link_probe_also_tells_the_watchdog_pad_is_there():
    m = _Held(["dev=wlan0\n"])
    m._read_link(beat=True)
    assert m.ran[0].startswith("date +%%s > %s/alive" % RS.SCREEN_DIR)
    m2 = _Held(["dev=wlan0\n"])
    m2._read_link()
    assert "/alive" not in m2.ran[0]
