"""Every emulator posts its runs to the rig board (PAD-296).

Only the Spike 2 rig used to write %USERPROFILE%\\.pad-rig; a hidden run of any
other emulator (Beetlejuice, PAD-266) played with no window and nothing on the
triage dashboard. tools/rigboard.sh is the one helper every other emulator's
launcher sources: <emu>-<n>.run, kept fresh by a beater while the game's pid
lives, removed by the beater when it dies and by killgame.sh on a stop.

The helper runs under bash with a scratch board, so nothing real is touched.
Environment is set INSIDE the script: `bash` on a Windows dev box is WSL's,
which does not inherit this process's environment.
"""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPO, "tools")
BASH = shutil.which("bash")

needs_bash = pytest.mark.skipif(not BASH, reason="no bash")


def _src(*parts):
    with open(os.path.join(TOOLS, *parts), encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _sh(body, timeout=60):
    """Run `body` in bash with the helper sourced and a scratch board in $B."""
    t = TOOLS.replace("\\", "/")
    head = ""
    if re.match(r"^[A-Za-z]:/", t):
        # Git Bash spells C:/ as /c/, WSL's bash as /mnt/c/.
        d, rest = t[0].lower(), t[2:]
        head = ('T=/mnt/%s%s; [ -d "$T" ] || T=/%s%s\n' % (d, rest, d, rest))
    else:
        head = 'T="%s"\n' % t
    script = head + r'''
for v in $(env | sed -n 's/^\(PAD_[A-Z_]*\)=.*/\1/p'); do unset "$v"; done
B=$(mktemp -d); export PAD_BOARD=$B
. "$T/rigboard.sh"
''' + body + '\nrm -rf "$B"\n'
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True,
                         timeout=timeout)
    return out.returncode, out.stdout, out.stderr


@needs_bash
def test_a_run_posts_what_the_dashboard_shows():
    rc, out, err = _sh(r'''
sleep 30 & P=$!
PAD_LABEL=PAD PAD_TICKET=PAD-296 rigboard_post ap 2 "$P" lov "Legends of Valhalla" 0 1
cat "$B/ap-2.run"
kill $P
''')
    assert rc == 0, err
    rec = json.loads(out.splitlines()[0])
    assert rec["emu"] == "ap" and rec["slot"] == 2
    assert rec["game"] == "lov" and rec["title"] == "Legends of Valhalla"
    # the app labels its windows "PAD"; the board wants the ticket
    assert rec["label"] == "PAD-296"
    assert rec["hidden"] is True and rec["audio"] is True
    assert isinstance(rec["pid"], int) and rec["started"] > 0


@needs_bash
def test_a_visible_muted_run_and_an_apostrophe_title():
    rc, out, err = _sh(r'''
sleep 30 & P=$!
PAD_LABEL=PAD-12 rigboard_post dp 0 "$P" aaiw "Alice's Adventures in Wonderland" 1 0
cat "$B/dp-0.run"
kill $P
''')
    assert rc == 0, err
    rec = json.loads(out.splitlines()[0])
    assert rec["title"] == "Alice's Adventures in Wonderland"
    assert rec["label"] == "PAD-12"
    assert rec["hidden"] is False and rec["audio"] is False


@needs_bash
def test_the_record_goes_when_the_game_dies():
    rc, out, err = _sh(r'''
command -v setsid >/dev/null && [ -d /proc/self ] || { echo SKIP; exit 0; }
sleep 1 & P=$!
RIGBOARD_BEAT_S=0.2 rigboard_post bof 1 "$P" dune "" 0 0
[ -f "$B/bof-1.run" ] && echo posted
for _ in $(seq 1 50); do [ -f "$B/bof-1.run" ] || break; sleep 0.1; done
[ -f "$B/bof-1.run" ] && echo still || echo gone
''')
    assert rc == 0, err
    if out.strip() == "SKIP":
        pytest.skip("no setsid or /proc")
    assert out.split() == ["posted", "gone"]


@needs_bash
def test_a_new_run_on_the_rig_is_not_removed_by_the_old_beater():
    rc, out, err = _sh(r'''
command -v setsid >/dev/null && [ -d /proc/self ] || { echo SKIP; exit 0; }
sleep 1 & OLD=$!
RIGBOARD_BEAT_S=0.2 rigboard_post proc 3 "$OLD" game.py Beetlejuice 0 0
sleep 30 & NEW=$!
RIGBOARD_BEAT_S=0.2 rigboard_post proc 3 "$NEW" game.py Beetlejuice 0 0
sleep 2
grep -q "\"pid\":$NEW," "$B/proc-3.run" && echo new-kept
rigboard_clear proc 3
[ -f "$B/proc-3.run" ] && echo still || echo cleared
kill $NEW
''')
    assert rc == 0, err
    if out.strip() == "SKIP":
        pytest.skip("no setsid or /proc")
    assert out.split() == ["new-kept", "cleared"]


@needs_bash
def test_a_hidden_run_is_muted_unless_sound_was_asked_for():
    rc, out, err = _sh(r'''
rigboard_audio 0 1
PAD_AUDIO_ASKED=1 rigboard_audio 0 1
rigboard_audio 1 1
rigboard_audio 0 0
''')
    assert rc == 0, err
    assert out.split() == ["0", "1", "1", "0"]
    assert "hidden run plays no sound" in err


@needs_bash
def test_no_pid_posts_nothing():
    rc, out, err = _sh(r'''
rigboard_post ap 0 "" lov "" 1 0
ls "$B" | wc -l
''')
    assert rc == 0, err
    assert out.split() == ["0"]


@needs_bash
def test_the_board_is_the_windows_profile_the_tools_live_under():
    rc, out, err = _sh(r'''
unset PAD_BOARD
RIGBOARD_HERE=/mnt/c/Users/pat/AppData/Local/PAD/tools rigboard_dir
PAD_BOARD=/x/y rigboard_dir
''')
    assert rc == 0, err
    assert out.splitlines() == ["/mnt/c/Users/pat/.pad-rig", "/x/y"]


# --------------------------------------------------------------------------
# Every emulator's run path posts, and its stop clears
# --------------------------------------------------------------------------

POSTS = {
    ("ap_emu", "run_game.sh"): "rigboard_post ap ",
    ("bof_emu", "run_game.sh"): "rigboard_post bof ",
    ("cgc_emu", "run_game.sh"): "rigboard_post cgc ",
    ("cgcpf_emu", "run_game.sh"): "rigboard_post cgcpf ",
    ("dp_emu", "run_game.sh"): "rigboard_post dp ",
    ("dp_emu", "run_aaiw.sh"): "rigboard_post dp ",
    ("jjp_emu", "run_game.sh"): "rigboard_post jjp ",
    ("p2k_emu", "run_game.sh"): "rigboard_post p2k ",
    ("pb_emu", "run_game.sh"): "rigboard_post pb ",
    ("proc_emu", "run_py.sh"): "rigboard_post proc ",
    ("spike1_emu", "start.sh"): "rigboard_post spike1 ",
    ("spooky_emu", "run_game.sh"): "rigboard_post spooky ",
}
CLEARS = {
    ("ap_emu", "killgame.sh"): "rigboard_clear ap ",
    ("bof_emu", "killgame.sh"): "rigboard_clear bof ",
    ("cgc_emu", "killgame.sh"): "rigboard_clear cgc ",
    ("cgcpf_emu", "killgame.sh"): "rigboard_clear cgcpf ",
    ("dp_emu", "killgame.sh"): "rigboard_clear dp ",
    ("jjp_emu", "killgame.sh"): "rigboard_clear jjp ",
    ("p2k_emu", "killgame.sh"): "rigboard_clear p2k ",
    ("pb_emu", "killgame.sh"): "rigboard_clear pb ",
    ("proc_emu", "killgame.sh"): "rigboard_clear proc ",
    ("spike1_emu", "stop.sh"): "rigboard_clear spike1 ",
    ("spooky_emu", "killgame.sh"): "rigboard_clear spooky ",
}


@needs_bash
def test_a_zombie_run_is_flagged_stuck():
    """PAD-1341: a run that lives but no longer progresses still beats (a
    zombie passes kill -0), so the beater says so in the record."""
    rc, out, err = _sh(r"""
command -v setsid >/dev/null && command -v ps >/dev/null && [ -d /proc/self ] || { echo SKIP; exit 0; }
bash -c 'sleep 0.1 & kill -STOP $$' & P=$!        # frozen, its game dead under it
sh -c 'sleep 0.1 & exec sleep 30' & OK=$!        # alive, never reaps a helper (PAD-2540)
RIGBOARD_BEAT_S=0.2 RIGBOARD_STUCK_BEATS=3 rigboard_post jjp 0 "$P" GunsNRoses "" 0 0
RIGBOARD_BEAT_S=0.2 RIGBOARD_STUCK_BEATS=3 rigboard_post spike3 1 "$OK" star_wars_le "" 0 0
for _ in $(seq 1 60); do grep -q '"state":"Z"' "$B/jjp-0.run" && break; sleep 0.1; done
cat "$B/jjp-0.run" "$B/spike3-1.run"
kill -KILL $P $OK
""")
    assert rc == 0, err
    if out.strip() == "SKIP":
        pytest.skip("no setsid, ps or /proc")
    stuck, fine = (json.loads(l) for l in out.splitlines()[:2])
    assert stuck["state"] == "Z" and stuck["emu"] == "jjp"
    assert "state" not in fine


# A stand-in for runuser: it stops itself when its child is stopped and is not
# resumed with it (su's job control). The real one needs root.
WRAPPER = r"""
command -v setsid >/dev/null && command -v ps >/dev/null && command -v pgrep >/dev/null \
    && command -v python3 >/dev/null && [ -d /proc/self/fd ] || { echo SKIP; exit 0; }
W=$(mktemp -d)
cat > "$W/w.py" <<'EOF'
import ctypes, os, signal, subprocess, sys
ctypes.CDLL(None).prctl(15, b"runuser", 0, 0, 0)
p = subprocess.Popen(["sleep", "60"])
print(p.pid, flush=True)
while True:
    _, s = os.waitpid(p.pid, os.WUNTRACED)
    if not os.WIFSTOPPED(s):
        break
    os.kill(os.getpid(), signal.SIGSTOP)
    os.kill(p.pid, signal.SIGCONT)
EOF
start() {   # <rig dir>: G = the game, its wrapper frozen by a pause
    setsid -f python3 "$W/w.py" "HOME=$1" > "$W/pid" 2>/dev/null < /dev/null
    for _ in $(seq 1 50); do [ -s "$W/pid" ] && break; sleep 0.1; done
    G=$(cat "$W/pid"); : > "$W/pid"
    kill -STOP $G; sleep 0.3; kill -CONT $G; sleep 0.2
}
"""


def _wrapped(body):
    rc, out, err = _sh(WRAPPER + body)
    if out.strip() == "SKIP":
        pytest.skip("needs setsid, ps, pgrep, python3 and /proc")
    assert rc == 0, err
    return out.split()


@needs_bash
def test_a_stop_ends_the_wrapper_a_pause_froze():
    """PAD-2540: runuser stays stopped after a pause, with its killed game a
    zombie under it. And rig1's Stop leaves rig10's alone."""
    assert _wrapped(r"""
start "$W/rig10"; OTHER=$G
start "$W/rig1"; kill -KILL $G; sleep 0.2
ps -o stat= -p $G | cut -c1
rigboard_wrappers "$W/rig1" | wc -l
rigboard_unwrap "$W/rig1"; echo $?
[ -d /proc/$G ] && echo left || echo gone
rigboard_wrappers "$W/rig10" | wc -l
kill -KILL $OTHER; rigboard_unwrap "$W/rig10"
""") == ["Z", "1", "0", "gone", "1"]


@needs_bash
def test_a_game_that_dies_by_itself_is_cleared_with_no_stop():
    assert _wrapped(r"""
start "$W/rig1"
RIGBOARD_BEAT_S=0.2 rigboard_post ap 1 "$G" lov "" 0 0
kill -KILL $G
for _ in $(seq 1 60); do [ -f "$B/ap-1.run" ] || break; sleep 0.1; done
[ -f "$B/ap-1.run" ] && echo posted || echo cleared
[ -d /proc/$G ] && echo left || echo gone
rigboard_wrappers "$W/rig1" | wc -l
""") == ["cleared", "gone", "0"]


@pytest.mark.parametrize("path", ["ap_emu", "ap_emu/apiav", "bof_emu", "cgc_emu", "dp_emu",
                                  "pb_emu", "spooky_emu", "spooky_emu/proc"])
def test_every_stop_whose_game_runs_under_runuser_unwraps_it(path):
    s = _src(*path.split("/"), "killgame.sh")
    assert s.index("rigboard_unwrap ") < s.index("echo stopped")


@needs_bash
def test_the_stuck_state_is_set_and_cleared_in_place():
    rc, out, err = _sh(r"""
echo '{"emu":"jjp","slot":0,"pid":5,"hidden":false}' > "$B/r"
rigboard_set_state "$B/r" D; cat "$B/r"
rigboard_set_state "$B/r" Z; cat "$B/r"
rigboard_set_state "$B/r" ""; cat "$B/r"
""")
    assert rc == 0, err
    a, b, c = (json.loads(l) for l in out.splitlines())
    assert a["state"] == "D" and b["state"] == "Z" and "state" not in c
    assert c == {"emu": "jjp", "slot": 0, "pid": 5, "hidden": False}


def test_spike3_posts_the_running_games_pid_and_follows_a_load():
    s = _src("spike3_emu", "s3run.sh")
    assert 'rigboard_post spike3 "$SLOT" "${INNERPID:-$GPID}"' in s
    load = s[s.index("serve_load() {"):s.index("rm -f \"$SD/load.req\" \"$SD/load.result\"\nT0=")]
    assert "s3_board" in load
    # posted before the run's loop, cleared right after it
    assert s.index("\ns3_board\n") < s.index("while game_alive; do") < s.index("rigboard_clear spike3")


@pytest.mark.parametrize("where,call", sorted(POSTS.items()))
def test_every_emulator_posts_its_run(where, call):
    assert call in _src(*where)


@pytest.mark.parametrize("where,call", sorted(CLEARS.items()))
def test_every_emulator_clears_on_stop(where, call):
    assert call in _src(*where)


@pytest.mark.parametrize("emu", ["ap_emu", "bof_emu", "dp_emu", "pb_emu", "spooky_emu"])
def test_the_hidden_mute_runs_before_the_launch(emu):
    s = _src(emu, "run_game.sh")
    assert 'AUDIO=$(rigboard_audio "$VISIBLE" "$AUDIO")' in s
    assert s.index("rigboard_audio") < s.index("rigboard_post")


@pytest.mark.parametrize("path", ["ap_emu/appath.sh", "bof_emu/bofpath.sh", "cgc_emu/cgcpath.sh",
                                  "dp_emu/dppath.sh", "proc_emu/procpath.sh",
                                  "jjp_emu/padpath.sh", "p2k_emu/p2kpath.sh", "pb_emu/pbpath.sh",
                                  "spooky_emu/spkpath.sh"])
def test_a_missing_helper_is_a_no_op(path):
    """An old install's tools folder without rigboard.sh still runs."""
    s = _src(*path.split("/"))
    assert "../rigboard.sh" in s
    assert "rigboard_post() { :; }" in s


def test_spike2_record_says_which_emulator_and_whether_it_plays_sound():
    s = _src("spike2_emu", "watch.sh")
    assert '{"emu":"spike2","slot":%s' in s
    assert '"hidden":%s,"audio":%s,"speed":%s}' in s      # the game's speed too (PAD-649)


def test_the_installer_ships_the_helper():
    with open(os.path.join(REPO, "installer", "pinball_decryptor.iss"),
              encoding="utf-8", errors="replace") as fh:
        assert r'Source: "{#ProjectDir}\tools\rigboard.sh"; DestDir: "{app}\tools"' in fh.read()


# --------------------------------------------------------------------------
# The app hands the board and the ticket to every emulator it launches
# --------------------------------------------------------------------------

def test_board_env_names_the_board_and_the_ticket(monkeypatch, tmp_path):
    from pinball_decryptor.core import rigslot
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("PAD_BOARD_WIN", r"C:\Users\pat\.pad-rig")
    monkeypatch.setenv("PAD_TICKET", "PAD-296")
    monkeypatch.delenv("PAD_LABEL", raising=False)
    assert rigslot.board_env() == ["PAD_BOARD=/mnt/c/Users/pat/.pad-rig",
                                   "PAD_TICKET=PAD-296"]
    monkeypatch.delenv("PAD_TICKET")
    assert rigslot.board_env() == ["PAD_BOARD=/mnt/c/Users/pat/.pad-rig"]


def test_board_env_is_empty_off_windows(monkeypatch):
    from pinball_decryptor.core import rigslot
    monkeypatch.setattr(sys, "platform", "linux")
    assert rigslot.board_env() == []


@pytest.mark.parametrize("tab", ["emulate_ap", "emulate_bof", "emulate_cgc", "emulate_dp",
                                 "emulate_jjp", "emulate_pb", "emulate_spike1",
                                 "emulate_spooky"])
def test_every_emulate_tab_launch_carries_the_board(tab):
    with open(os.path.join(REPO, "pinball_decryptor", "webui", "tabs", tab + ".py"),
              encoding="utf-8") as fh:
        assert "rigslot.board_env()" in fh.read()


# --------------------------------------------------------------------------
# A session's runs are hidden and muted (PAD-309). David, 2026-10-01:
# "shouldn't the rigs always be headless (no window) when running?"
# --------------------------------------------------------------------------

@needs_bash
def test_a_labelled_run_is_hidden_unless_it_says_otherwise():
    rc, out, err = _sh(r'''
rigboard_visible
PAD_LABEL=PAD-309 rigboard_visible
PAD_TICKET=PAD-309 rigboard_visible
PAD_LABEL=PAD rigboard_visible
PAD_LABEL=PAD-309 PAD_VISIBLE=1 rigboard_visible
PAD_LABEL=PAD-309 PAD_HIDDEN=0 rigboard_visible
PAD_HIDDEN=1 rigboard_visible
PAD_VISIBLE=0 rigboard_visible
''')
    assert rc == 0, err
    # unlabelled: seen; a ticket's: hidden; the app's own "PAD" label is
    # nobody's; the caller's word wins either way
    assert out.split() == ["1", "0", "0", "1", "1", "1", "0", "0"]


@pytest.mark.parametrize("emu", ["ap_emu", "bof_emu", "dp_emu", "pb_emu",
                                 "pbio_emu", "spooky_emu"])
def test_every_emulators_watch_asks_whether_to_be_seen(emu):
    s = _src(emu, "watch.sh")
    assert '[ "$(rigboard_visible)" = 1 ] && ARGS+=(--visible)' in s
    assert "PAD_VISIBLE:-1" not in s


@pytest.mark.parametrize("path", ["ap_emu/appath.sh", "bof_emu/bofpath.sh",
                                  "cgc_emu/cgcpath.sh", "cgcpf_emu/cgcpfpath.sh",
                                  "dp_emu/dppath.sh", "jjp_emu/padpath.sh",
                                  "pb_emu/pbpath.sh", "pbio_emu/pbiopath.sh",
                                  "proc_emu/procpath.sh", "spooky_emu/spkpath.sh"])
def test_an_old_install_without_the_helper_keeps_its_old_default(path):
    assert 'rigboard_visible() { echo "${PAD_VISIBLE:-1}"; }' in _src(*path.split("/"))


def _spike2_hidden_default():
    """watch.sh's own PAD_HIDDEN decision, cut out of it as written."""
    s = _src("spike2_emu", "watch.sh")
    start = s.index('if [ -z "${PAD_HIDDEN:-}" ]; then')
    return s[start:s.index("export PAD_HIDDEN", start)]


@needs_bash
@pytest.mark.parametrize("env,want", [
    ("PAD_LABEL= PAD_SLOT=0", "0"),                 # David's own rig, from main
    ("PAD_LABEL=PAD-309 PAD_SLOT=0", "1"),          # a ticket's run
    ("PAD_LABEL= PAD_SLOT=2", "1"),                 # a rig of its own
    ("PAD_LABEL=PAD-309 PAD_SLOT=2 PAD_HIDDEN=0", "0"),
    ("PAD_LABEL=PAD-309 PAD_SLOT=2 PAD_VISIBLE=1", "0"),
    ("PAD_LABEL= PAD_SLOT=0 PAD_HIDDEN=1", "1"),
])
def test_spike2_hides_a_ticket_run_unless_told(env, want):
    script = "unset PAD_HIDDEN PAD_VISIBLE\n%s\n%s\necho $PAD_HIDDEN\n" % (
        "\n".join(env.split()), _spike2_hidden_default())
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True,
                         timeout=30)
    assert out.stdout.split() == [want], out.stderr


def test_a_sessions_app_runs_hidden_and_muted(monkeypatch):
    from pinball_decryptor.core import rigslot
    assert not rigslot.hidden() and not rigslot.muted()
    assert rigslot.quiet_env() == ["PAD_HIDDEN=0"]
    monkeypatch.setenv("CLAUDECODE", "1")
    assert rigslot.hidden() and rigslot.muted()
    assert rigslot.quiet_env() == ["PAD_HIDDEN=1", "PAD_VISIBLE=0", "PAD_AUDIO=0"]


def test_a_session_shows_or_sounds_a_run_only_when_it_says_so(monkeypatch):
    from pinball_decryptor.core import rigslot
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("PAD_HIDDEN", "0")
    assert rigslot.quiet_env() == ["PAD_HIDDEN=0", "PAD_AUDIO=0"]
    monkeypatch.setenv("PAD_AUDIO", "1")
    assert rigslot.quiet_env() == ["PAD_HIDDEN=0"]
    # and anyone may hide one; a hidden run is silent whatever was asked
    monkeypatch.delenv("CLAUDECODE")
    monkeypatch.setenv("PAD_HIDDEN", "1")
    assert rigslot.quiet_env() == ["PAD_HIDDEN=1", "PAD_VISIBLE=0", "PAD_AUDIO=0"]


@needs_bash
def test_the_quiet_words_win_over_a_tabs_own(monkeypatch):
    """env(1) applies NAME=value in order: put last, they override the tab's
    PAD_VISIBLE=1 / PAD_AUDIO=1."""
    import shlex
    from pinball_decryptor.core import rigslot
    monkeypatch.setenv("CLAUDECODE", "1")
    env = ["PAD_VISIBLE=1", "PAD_AUDIO=1", "PAD_LABEL=PAD"] + rigslot.quiet_env()
    script = "env %s bash -c 'echo $PAD_VISIBLE $PAD_AUDIO $PAD_HIDDEN'" % \
        " ".join(shlex.quote(e) for e in env)
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True,
                         timeout=30)
    assert out.stdout.split() == ["0", "0", "1"], out.stderr


@pytest.mark.parametrize("tab", ["emulate", "emulate_ap", "emulate_bof", "emulate_cgc",
                                 "emulate_dp", "emulate_jjp", "emulate_pb",
                                 "emulate_spike1", "emulate_spooky"])
def test_every_emulate_tab_start_ends_with_the_quiet_words(tab):
    with open(os.path.join(REPO, "pinball_decryptor", "webui", "tabs", tab + ".py"),
              encoding="utf-8") as fh:
        s = fh.read()
    assert "rigslot.quiet_env()" in s
    if tab != "emulate":
        assert s.index("rigslot.board_env()") < s.index("rigslot.quiet_env()")


@pytest.mark.parametrize("tab", ["emulate_ap", "emulate_bof", "emulate_cgc", "emulate_dp",
                                 "emulate_pb", "emulate_spooky"])
def test_a_hidden_run_opens_no_playfield_window(tab):
    with open(os.path.join(REPO, "pinball_decryptor", "webui", "tabs", tab + ".py"),
              encoding="utf-8") as fh:
        s = fh.read()
    body = s[s.index("def _open_switches(self, info=None):"):]
    assert body.split("\n", 2)[1].strip() == "if rigslot.hidden():"
