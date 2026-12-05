"""hwshim.c's node-board motor: the car john_wick_le screeched for (PAD-237).

David, 2026-09-01: "when i start a game, i continually hear car tire screeches.
I believe this is because the CarMec is supposed to move into position when
the game starts, and it is not getting the feedback that it needs."

The car is a motor the NODE BOARD runs. The game configures it (cmd 51: which
input is the stop switch at each end), sends it to an end (cmd 53 or 54) and
polls the board (cmd 52) until that end's switch reads made. Nothing moved the
switches and the reply to cmd 52 said both ends were made at once, so the game
sent the move again every ~0.9 s for ever - and every send plays the screech.

hwshim.c now plays the car: motor_note() reads the config and the moves off
the wire, motor_tick() lands the car at the end it was sent to. This compiles
those REAL functions out of hwshim.c (the text is extracted, never copied here)
with the switch write and the clock stubbed, and feeds them the frames
john_wick_le 1.01.0 actually sent (rig 2 trace, 2026-09-27). What is worth
failing on:

  * WHICH END IS WHICH. cmd 53 must stop on the config's FIRST switch (CAR
    MOTOR HOME, input 4) and cmd 54 on the SECOND (CAR MOTOR AWAY, input 3).
    Measured on the rig: a reply showing HOME made ended the 53 retries and
    AWAY made the 54 ones. Swapped, the car goes to the wrong end and the game
    retries exactly as before.
  * THE END IT LEAVES OPENS AT ONCE, the end it is sent to closes only after
    the travel time. A car at both ends at once is the state that caused this.
  * A RE-SEND WHILE TRAVELLING IS NOT A NEW MOVE. The game repeats the command
    while the car has not arrived; restarting the clock on each would mean it
    never arrives if the travel time were ever longer than the repeat.
  * PAD_NB_MOTOR=0 moves nothing, which is the comparison run's switch.

Skipped where there is no C compiler, which is most Windows checkouts; it runs
in WSL and anywhere with cc/gcc, which is where the shim is built anyway.
"""
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIM = os.path.join(ROOT, "tools", "spike2_emu", "hwshim.c")

CC = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")

pytestmark = [
    pytest.mark.skipif(not os.path.isfile(SHIM), reason="rig not present"),
    pytest.mark.skipif(not CC, reason="no C compiler on this host"),
]

#: john_wick_le 1.01.0, node 9, as sent (PAD_NB_TRACE=1, 2026-09-27).
CONFIG = "8915510044430f000000d051520000800000000000008800"   # cmd 51, motor 0
HOME = "89075300fa14c8004700"                                  # cmd 53
AWAY = "89075400fa14c8004600"                                  # cmd 54
#: The same config on motor 1 of node 10, to see nothing is pinned to 9/0.
OTHER = "8a15510145420f000000d051520000800000000000008700"


def _src():
    return open(SHIM, encoding="utf-8", errors="replace").read()


def _extract(name):
    """One static function's text, brace-counted out of hwshim.c.

    The DEFINITION, not the forward declaration above it: a match with a `;`
    before its first `{` is a prototype and is skipped.
    """
    src = _src()
    m = None
    for c in re.finditer(r"^static [^\n]*\b%s\(" % re.escape(name), src, re.M):
        brace, semi = src.find("{", c.start()), src.find(";", c.start())
        if brace >= 0 and (semi < 0 or brace < semi):
            m = c
            break
    assert m, "%s not found in hwshim.c - did it get renamed?" % name
    i = src.index("{", m.start())
    depth, j = 0, i
    while j < len(src):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[m.start():j + 1]
        j += 1
    raise AssertionError("unbalanced braces reading %s" % name)


def _state():
    """The model's own declarations: #define NB_MOTORS .. the nb_motors array."""
    src = _src()
    m = re.search(r"^#define NB_MOTORS.*?^static struct nb_motor nb_motors\[.*?;$",
                  src, re.M | re.S)
    assert m, "the motor state declarations moved - update this test"
    return m.group(0)


HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned char nb_motor_cfg[64];
static unsigned long now_ms;
static unsigned long pad_ms(void) { return now_ms; }
static void logmsg(const char *s) { (void)s; }
static void motor_switch(unsigned nid, int bit, int made)
{
    printf("E %%lu %%u %%d %%d\n", now_ms, nid, bit, made ? 1 : 0);
}
/* PAD-1339: the game's switch ids. Node 9 inputs 32..38 are one run, ids
 * 98..104 (jaws_le's SHARK POSITION 7..1); node 10 has the same stops with an
 * unrelated switch (id 7) on input 35, which breaks the run. */
static unsigned motor_switch_id(unsigned nid, unsigned bit)
{
    if (bit >= 32 && bit <= 38 && (nid == 9 || nid == 10))
        return nid == 10 && bit == 35 ? 7 : bit + 66;
    return 0;
}
static const char *motor_switch_name(unsigned nid, unsigned bit) { (void)nid; (void)bit; return 0; }
/* PAD-1392: the car's place as the shim publishes it for a table to draw */
static void stepper_publish(unsigned nid, unsigned k, long pos)
{
    printf("P %%lu %%u %%u %%ld\n", now_ms, nid, k, pos);
}

%s

int main(int argc, char **argv)
{
    int a;
    for (a = 1; a < argc; a++) {
        const char *s = argv[a];
        if (s[0] == 't') {                  /* t<ms>:<node> - clock, then tick */
            char *e;
            now_ms = strtoul(s + 1, &e, 10);
            motor_tick((unsigned)strtoul(e + 1, 0, 10));
        } else if (s[0] == 'r') {           /* r<node> - does it say its count */
            printf("R %%lu %%d\n", now_ms, nb_rx_count_says((unsigned)atoi(s + 1)));
        } else if (s[0] == 's') {           /* s<node>:<motor> - a cmd 52 reply */
            char *e;
            unsigned nid = (unsigned)strtoul(s + 1, &e, 10);
            unsigned char r[4] = {0xee, 0xee, 0xee, 0xee};
            if (motor_status(nid, (unsigned)strtoul(e + 1, 0, 10), r))
                printf("S %%lu %%02x%%02x%%02x%%02x\n", now_ms, r[0], r[1], r[2], r[3]);
            else
                printf("S %%lu none\n", now_ms);
        } else {                            /* f<hex> - a frame on the wire   */
            unsigned char f[64];
            int n = 0;
            s++;
            while (s[0] && s[1] && n < 64) {
                char t[3]; t[0] = s[0]; t[1] = s[1]; t[2] = 0;
                f[n++] = (unsigned char)strtoul(t, 0, 16);
                s += 2;
            }
            motor_note(f, n);
        }
    }
    return 0;
}
"""


@pytest.fixture(scope="module")
def cbin(tmp_path_factory):
    d = tmp_path_factory.mktemp("nbmotor")
    body = chr(10).join([_state(), _extract("motor_place_bit"),
                         _extract("nb_motor_on"), _extract("motor_ms_env"),
                         _extract("motor_ms"), _extract("motor_travel"),
                         _extract("motor_bit_now"), _extract("motor_bit_place"),
                         _extract("motor_say"), _extract("motor_pos"),
                         _extract("motor_status"), _extract("motor_sweep_on"),
                         _extract("motor_sweep"), _extract("motor_path"),
                         _extract("motor_milli_now"), _extract("motor_tick"),
                         _extract("motor_note"), _extract("nb_rx_count_on"),
                         _extract("nb_rx_count_says")])
    src = d / "motor.c"
    src.write_text(HARNESS % body, encoding="utf-8")
    exe = d / ("motor.exe" if os.name == "nt" else "motor")
    r = subprocess.run([CC, "-O1", "-Wall", "-o", str(exe), str(src)],
                       capture_output=True, text=True)
    assert r.returncode == 0, "the shim's motor did not compile:\n" + r.stderr
    return str(exe)


def _run(cbin, steps, **env):
    """The switch edges the model makes, as (ms, node, input, made)."""
    e = dict(os.environ)
    e.pop("PAD_NB_MOTOR", None)
    e.pop("PAD_MOTOR_MS", None)
    e.pop("PAD_MOTOR_SWEEP", None)
    e.update(env)
    r = subprocess.run([cbin] + steps, capture_output=True, text=True, env=e)
    assert r.returncode == 0, r.stderr
    return [tuple(int(x) for x in line.split()[1:])
            for line in r.stdout.splitlines() if line.startswith("E ")]


def _run600(cbin, steps, **env):
    """PAD-1383: a cmd 55 that names a speed takes the time its speed says;
    the routing tests below pin the flat PAD_MOTOR_MS travel instead."""
    env.setdefault("PAD_MOTOR_MS", "600")
    return _run(cbin, steps, **env)


def test_home_is_the_first_stop_switch(cbin):
    """The car powers up at rest on input 4 (CAR MOTOR HOME), the config's
    first stop (PAD-1184), so the game's cmd 53 finds it there: no move."""
    edges = _run(cbin, ["t1000:9", "f" + CONFIG, "f" + HOME,
                        "t1599:9", "t1600:9"])
    assert edges == [(1000, 9, 4, 1)]


def test_away_opens_home_then_makes_away(cbin):
    edges = _run(cbin, ["t0:9", "f" + CONFIG, "f" + HOME, "t600:9",
                        "t5000:9", "f" + AWAY, "t5599:9", "t5600:9"])
    assert edges == [(0, 9, 4, 1),          # at rest home from the configure
                     (5000, 9, 4, 0),       # leaves home at once
                     (5600, 9, 3, 1)]       # reaches away after the travel


def test_never_at_both_ends(cbin):
    """The fault itself: HOME and AWAY made together is what kept it retrying."""
    steps = ["t0:9", "f" + CONFIG]
    t = 0
    for cmd in [HOME, AWAY, HOME, AWAY, AWAY, HOME]:
        t += 1000
        steps += ["t%d:9" % t, "f" + cmd]
        for dt in (100, 300, 599, 600, 900):
            steps.append("t%d:9" % (t + dt))
    made = {3: 0, 4: 0}
    for _ms, _node, bit, level in _run(cbin, steps):
        made[bit] = level
        assert not (made[3] and made[4]), "the car is at both ends at once"


def test_a_resend_while_travelling_is_not_a_new_move(cbin):
    """The game repeats the move until it sees the car arrive."""
    edges = _run(cbin, ["t0:9", "f" + CONFIG, "f" + AWAY,
                        "t300:9", "f" + AWAY, "t500:9", "f" + AWAY,
                        "t600:9", "t900:9"])
    assert edges == [(0, 9, 4, 1), (0, 9, 4, 0), (600, 9, 3, 1)]


def test_a_move_to_where_it_already_is_moves_nothing(cbin):
    edges = _run(cbin, ["t0:9", "f" + CONFIG, "f" + HOME, "t600:9",
                        "t2000:9", "f" + HOME, "t3000:9"])
    assert edges == [(0, 9, 4, 1)]


def test_turned_round_mid_travel(cbin):
    """Sent home while still on its way away: it goes home, nothing half-made."""
    edges = _run(cbin, ["t0:9", "f" + CONFIG, "f" + HOME, "t600:9",
                        "t1000:9", "f" + AWAY, "t1200:9", "f" + HOME,
                        "t1700:9", "t1800:9"])
    assert edges == [(0, 9, 4, 1), (1000, 9, 4, 0), (1800, 9, 4, 1)]


def test_no_config_no_car(cbin):
    """A move for a motor the game never configured is not ours to play."""
    assert _run(cbin, ["t0:9", "f" + HOME, "t5000:9"]) == []


def test_travel_time_knob(cbin):
    edges = _run(cbin, ["t0:9", "f" + CONFIG, "f" + AWAY, "t249:9", "t250:9"],
                 PAD_MOTOR_MS="250")
    assert edges == [(0, 9, 4, 1), (0, 9, 4, 0), (250, 9, 3, 1)]


def test_off_moves_nothing(cbin):
    edges = _run(cbin, ["t0:9", "f" + CONFIG, "f" + HOME, "t600:9",
                        "f" + AWAY, "t1200:9"], PAD_NB_MOTOR="0")
    assert edges == []


def test_node_and_motor_come_from_the_frame(cbin):
    """Node 10 motor 1, stops 5 and 2: nothing about john_wick is hard-coded."""
    edges = _run(cbin, ["t0:10", "f" + OTHER,
                        "f8a075401fa14c8004600", "t600:10"])
    assert edges == [(0, 10, 5, 1), (0, 10, 5, 0), (600, 10, 2, 1)]


# ---- PAD-249: an ENCODER motor, james_bond_le's JETPACK --------------------
#
# The game's EncoderMotor (JetPackMotor derives from it) homes the motor with
# cmd 53, sends it to a position with cmd 55, and every tick reads cmd 52's
# reply for THAT motor: bytes 0-1 the position the board counted, byte 2 the
# flags 0x01 moving / 0x08 homed and done / 0x40 fault. A poll with none of
# them set makes it configure and home the motor again from scratch; the zero
# reply did that every tick (20586 x cmd 53 in 40 s from Start). Frames:
# james_bond_le 1.06, node 9, rig 1 trace 2026-09-28.

#: cmd 51: motor 0, home opto input 1, encoder optos inputs 3 and 2.
JB_CONFIG = "89155100410000434200c04241200028010000000000bf00"
JB_HOME = "890753002820e803ea00"                 # cmd 53: speed 40, accel 32
JB_TO_10 = "890955000a0040e80300e400"            # cmd 55: to position 10
JB_TO_0 = "89095500000040e80300ee00"             # cmd 55: to position 0


def _replies(cbin, steps, **env):
    """The cmd 52 replies asked for with s<node>:<motor>, as (ms, hex)."""
    e = dict(os.environ)
    e.pop("PAD_NB_MOTOR", None)
    e.pop("PAD_MOTOR_MS", None)
    e.update(env)
    r = subprocess.run([cbin] + steps, capture_output=True, text=True, env=e)
    assert r.returncode == 0, r.stderr
    return [(int(line.split()[1]), line.split()[2])
            for line in r.stdout.splitlines() if line.startswith("S ")]


def test_encoder_motor_homes_then_reports_done(cbin):
    """53: moving at once, then homed at position 0 with the home opto made."""
    steps = ["t0:9", "f" + JB_CONFIG, "s9:0", "t1000:9", "f" + JB_HOME,
             "s9:0", "t1300:9", "s9:0", "t1599:9", "s9:0", "t1600:9", "s9:0"]
    assert _replies(cbin, steps) == [
        (0, "00000000"),         # configured, never homed: the game homes it
        (1000, "00000100"),      # moving
        (1300, "00000100"),
        (1599, "00000100"),
        (1600, "00000800"),      # homed and done, position 0
    ]
    assert _run(cbin, steps) == [(1600, 9, 1, 1)]


def test_encoder_motor_goes_to_a_position(cbin):
    """55 to 10: leaves the home opto, the count climbs, then done at 10."""
    steps = ["t0:9", "f" + JB_CONFIG, "f" + JB_HOME, "t600:9",
             "t1000:9", "f" + JB_TO_10, "s9:0", "t1300:9", "s9:0",
             "t1600:9", "s9:0"]
    assert _replies(cbin, steps) == [
        (1000, "00000100"), (1300, "05000100"), (1600, "0a000800")]
    assert _run(cbin, steps) == [(600, 9, 1, 1), (1000, 9, 1, 0)]


def test_encoder_motor_back_to_zero_makes_home_again(cbin):
    steps = ["t0:9", "f" + JB_CONFIG, "f" + JB_HOME, "t600:9",
             "f" + JB_TO_10, "t1200:9", "f" + JB_TO_0, "t1800:9", "s9:0"]
    assert _replies(cbin, steps) == [(1800, "00000800")]
    assert _run(cbin, steps) == [(600, 9, 1, 1), (600, 9, 1, 0),
                                 (1800, 9, 1, 1)]


def test_encoder_motor_resend_is_not_a_new_move(cbin):
    """The game re-sends; the move under way keeps its own clock."""
    steps = ["t0:9", "f" + JB_CONFIG, "f" + JB_HOME, "t300:9", "f" + JB_HOME,
             "t600:9", "s9:0", "f" + JB_TO_10, "t900:9", "f" + JB_TO_10,
             "t1200:9", "s9:0", "f" + JB_TO_10, "t1300:9", "s9:0"]
    assert _replies(cbin, steps) == [
        (600, "00000800"), (1200, "0a000800"), (1300, "0a000800")]


def test_encoder_motor_never_reads_as_a_restart(cbin):
    """Once homed, no poll may show none of moving/done - that is a re-home."""
    steps = ["t0:9", "f" + JB_CONFIG, "f" + JB_HOME]
    t = 0
    for cmd in [None, JB_TO_10, JB_TO_0, JB_HOME, JB_TO_10, JB_TO_10, JB_TO_0]:
        t += 700
        steps += ["t%d:9" % t]
        if cmd:
            steps += ["f" + cmd]
        for dt in (0, 1, 299, 599, 600, 650):
            steps += ["t%d:9" % (t + dt), "s9:0"]
    for ms, hexs in _replies(cbin, steps):
        assert int(hexs[4:6], 16) & 0x09, "a restart reply at %d ms: %s" % (ms, hexs)


def test_end_stop_motor_keeps_its_own_reply(cbin):
    """john_wick's car names no encoder inputs: not the encoder's reply, but
    the end-stop word (PAD-1904), at rest at its cmd 53 end 0x08."""
    assert _replies(cbin, ["t0:9", "f" + CONFIG, "f" + HOME, "t600:9",
                           "s9:0"]) == [(600, "00000800")]


def test_encoder_motor_off(cbin):
    assert _replies(cbin, ["t0:9", "f" + JB_CONFIG, "f" + JB_HOME, "t600:9",
                           "s9:0"], PAD_NB_MOTOR="0") == [(600, "none")]


def _says(cbin, steps, **env):
    """nb_rx_count_says() at each r<node> step, as (ms, 0/1)."""
    e = dict(os.environ)
    for k in ("PAD_NB_MOTOR", "PAD_MOTOR_MS", "PAD_NB_RXCOUNT"):
        e.pop(k, None)
    e.update(env)
    r = subprocess.run([cbin] + steps, capture_output=True, text=True, env=e)
    assert r.returncode == 0, r.stderr
    return [int(line.split()[2]) for line in r.stdout.splitlines()
            if line.startswith("R ")]


def test_every_board_says_its_frame_count(cbin):
    """PAD-255: the `ff` frame count is answered on every board, so no board is
    re-initialised at each service visit. batman's lamps and attract never
    needed the re-init's cmd 70 - its show is the swelf family the wide
    decoders read (see nb_rx_count in hwshim.c)."""
    assert _says(cbin, ["t0:9", "r9", "f" + JB_CONFIG, "r9", "r10"]) == [1, 1, 1]


def test_enc_keeps_the_encoder_only_gate(cbin):
    """PAD_NB_RXCOUNT=enc is PAD-249's rule, kept for the comparison run: only
    a board with a configured encoder motor says its count."""
    assert _says(cbin, ["t0:9", "r9", "f" + JB_CONFIG, "r9", "r10"],
                 PAD_NB_RXCOUNT="enc") == [0, 1, 0]
    assert _says(cbin, ["t0:9", "f" + CONFIG, "r9"], PAD_NB_RXCOUNT="enc") == [0]
    assert _says(cbin, ["t0:9", "f" + JB_CONFIG, "r9"], PAD_NB_RXCOUNT="enc",
                 PAD_NB_MOTOR="0") == [0]


def test_the_count_follows_the_off_switch(cbin):
    assert _says(cbin, ["t0:9", "f" + JB_CONFIG, "r9"], PAD_NB_RXCOUNT="0") == [0]


# ---- PAD-955: cmd 55 on an END-STOP motor, batman's turntable and crane ----
#
# batman 1.14 (rig 1 trace, 2026-11-03) configures node 9 motor 1 (the crane,
# stops 13 = POS. #1 HOME and 8 = POS. #6 AWAY, positions #2..#5 on inputs
# 12..9) and motor 2 (the turntable, stops 2 = POS. #1 HOME and 4 = POS. #3
# AWAY, POS. #2 on input 3), and in attract sends both a cmd 55 whose byte 4
# names the input to run to (0x40|bit). Ignored (PAD-249's rule), neither ever
# arrived, and the turntable a VPX table follows never turned.

BAT_CRANE = "891551014d480f000000b33534000080000014000000bc00"
BAT_TT = "8915510242440f000000b031320000800000e20400000100"
BAT_TT_POS2 = "89095502430080f401025d00"     # turntable to input 3 (POS. #2)
BAT_CRANE_POS6 = "89095501480080c800028600"  # crane to input 8 = its AWAY stop
BAT_TT_HOME = "89075302fa14c8004700"          # cmd 53 on motor 2


def test_cmd_55_runs_an_end_stop_motor_to_the_input_it_names(cbin):
    """The turntable, at rest HOME at boot, reaches POS. #2 (input 3)."""
    edges = _run600(cbin, ["t0:9", "f" + BAT_TT, "t1000:9", "f" + BAT_TT_POS2,
                        "t1599:9", "t1600:9"])
    assert edges == [(0, 9, 2, 1), (1000, 9, 2, 0), (1600, 9, 3, 1)]


def test_cmd_55_leaves_the_stop_it_was_at(cbin):
    """Home, then POS. #2: home opens at once, #2 closes after the travel;
    then home again leaves #2 - never two positions made at once."""
    edges = _run(cbin, ["t0:9", "f" + BAT_TT, "f" + BAT_TT_HOME, "t600:9",
                        "t2000:9", "f" + BAT_TT_POS2, "t2600:9",
                        "t4000:9", "f" + BAT_TT_HOME, "t4600:9"])
    assert edges == [(0, 9, 2, 1),
                     (2000, 9, 2, 0), (2600, 9, 3, 1),
                     (4000, 9, 3, 0), (4600, 9, 2, 1)]


def test_cmd_55_resend_and_already_there_move_nothing(cbin):
    edges = _run(cbin, ["t0:9", "f" + BAT_TT, "f" + BAT_TT_POS2,
                        "t300:9", "f" + BAT_TT_POS2, "t600:9",
                        "t2000:9", "f" + BAT_TT_POS2, "t3000:9"])
    assert edges == [(0, 9, 2, 1), (0, 9, 2, 0), (600, 9, 3, 1)]


def test_cmd_55_to_a_stop_is_that_end(cbin):
    """The crane sent to input 8 is its cmd 54 end: a 54 after it is no move."""
    edges = _run600(cbin, ["t0:9", "f" + BAT_CRANE, "f" + BAT_CRANE_POS6,
                        "t600:9", "t2000:9", "f89075401fa14c8004600",
                        "t3000:9"])
    assert edges == [(0, 9, 13, 1), (0, 9, 13, 0), (600, 9, 8, 1)]


def test_cmd_55_keeps_the_off_switch(cbin):
    """PAD_NB_MOTOR=0 still moves nothing and reports nothing."""
    assert _run(cbin, ["t0:9", "f" + BAT_TT, "f" + BAT_TT_POS2, "t600:9"],
                PAD_NB_MOTOR="0") == []
    assert _replies(cbin, ["t0:9", "f" + BAT_CRANE, "f" + BAT_CRANE_POS6,
                           "s9:1"], PAD_NB_MOTOR="0") == [(0, "none")]


# ---- PAD-971: a cmd 55 move reports when it is done, and batman homes ----
#
# batman 1.14 at boot sends the crane a test move to POS. #6 AWAY and the
# turntable one to POS. #2, polls cmd 52 for each, and on status 0x20 sends
# both HOME (`55 01 4d ..` = crane to input 13, `55 02 42 ..` = turntable to
# input 2). The node's raw switch byte never said 0x20, so both stayed at the
# test move: a VPX table following them showed the crane away from home.

BAT_CRANE_HOME = "890955014d0080c800067d00"   # crane to input 13 = POS. #1 HOME


def test_an_end_stop_motor_not_sent_a_55_gets_the_end_word(cbin):
    """john_wick_le's car (53/54 only, stops 4 and 3) is told which end it
    is at (PAD-1904), not handed node 9's switch byte. PAD-1339: a motor whose
    stops are both past input 7 - batman's crane (13 / 8), jaws_le's fin -
    gets the status word from the start (rig, batman 1.14: the same moves on
    main's shim and this one)."""
    assert _replies(cbin, ["t0:9", "f" + CONFIG, "f" + HOME, "s9:0"]) == [(0, "00000800")]
    assert _replies(cbin, ["t0:9", "f" + BAT_CRANE, "s9:1"]) == [(0, "00002000")]


def test_a_55_move_reports_moving_then_done(cbin):
    steps = ["t0:9", "f" + BAT_CRANE, "f" + BAT_CRANE_POS6, "s9:1",
             "t599:9", "s9:1", "t600:9", "s9:1"]
    assert _replies(cbin, steps, PAD_MOTOR_MS="600") == [(0, "00000100"), (599, "00000100"),
                                     (600, "00002000")]


def test_batman_boot_test_move_then_home(cbin):
    """The test move done, the game's HOME: the crane leaves POS. #6 and makes
    POS. #1 HOME, and says done again."""
    steps = ["t0:9", "f" + BAT_CRANE, "f" + BAT_CRANE_POS6, "t600:9", "s9:1",
             "t650:9", "f" + BAT_CRANE_HOME, "s9:1", "t1250:9", "s9:1"]
    assert _run600(cbin, steps) == [(0, 9, 13, 1), (0, 9, 13, 0), (600, 9, 8, 1),
                                 (650, 9, 8, 0), (1250, 9, 13, 1)]
    assert _replies(cbin, steps, PAD_MOTOR_MS="600") == [(600, "00002000"), (650, "00000100"),
                                     (1250, "00002000")]


def test_each_motor_reports_its_own_move(cbin):
    """The crane done while the turntable still runs."""
    steps = ["t0:9", "f" + BAT_CRANE, "f" + BAT_TT, "f" + BAT_CRANE_POS6,
             "t600:9", "f" + BAT_TT_POS2, "s9:1", "s9:2"]
    assert _replies(cbin, steps, PAD_MOTOR_MS="600") == [(600, "00002000"), (600, "00000100")]


def test_cmd_55_without_an_input_flag_is_not_played(cbin):
    """A 55 whose byte 4 names no input (no 0x40) is left alone."""
    assert _run(cbin, ["t0:9", "f" + BAT_TT, "f89095502030080f401025d00",
                       "t5000:9"]) == [(0, 9, 2, 1)]


def test_batman_turntable_is_home_on_a_boot_with_no_test_move(cbin):
    """PAD-1184. batman 1.14 sends the turntable its test move only on a Guided
    Setup boot; on every later boot it configures it and sends nothing. With
    no position switch made it never commanded the turntable again, so no Bat
    Phone hurry-up ever turned it (Mike St P's v1.429.8 log; the rig on a
    second boot). Configured, it is at rest HOME: switch 77's input 2 made,
    the crane's HOME (input 13) the same, and nothing else."""
    assert _run(cbin, ["t0:9", "f" + BAT_CRANE, "f" + BAT_TT,
                       "t60000:9"]) == [(0, 9, 13, 1), (0, 9, 2, 1)]
    # a later move still leaves HOME first, never two places made at once
    assert _run(cbin, ["t0:9", "f" + BAT_TT, "t9000:9", "f" + BAT_TT_POS2,
                       "t9600:9"]) == [(0, 9, 2, 1), (9000, 9, 2, 0),
                                       (9600, 9, 3, 1)]


# ---- PAD-1339: jaws_le's fin (FinMotor), node 9 motor 0 ---------------------
# The frames jaws_le 1.02 sent (rig 1, PAD_NB_TRACE=1, 2026-11-15): its config
# names stops 38 (SHARK POSITION 1, cmd 53) and 32 (SHARK POSITION 7, cmd 54);
# its self-test sends it to POSITION 7 with a cmd 55 naming 0x40|32.
FIN = "89155100666000000000c84a49230a320000000023006e00"
FIN10 = "8a155100666000000000c84a49230a320000000023006e00"
FIN_TO_7 = "8908550060000a640000"
FIN10_TO_7 = "8a08550060000a640000"


def _status(cbin, steps):
    r = subprocess.run([cbin] + steps, capture_output=True, text=True,
                       env={k: v for k, v in os.environ.items() if not k.startswith("PAD_")})
    assert r.returncode == 0, r.stderr
    return [line.split()[2] for line in r.stdout.splitlines() if line.startswith("S ")]


def _status600(cbin, steps):
    r = subprocess.run([cbin] + steps, capture_output=True, text=True,
                       env=dict({k: v for k, v in os.environ.items() if not k.startswith("PAD_")},
                                PAD_MOTOR_MS="600"))
    assert r.returncode == 0, r.stderr
    return [line.split()[2] for line in r.stdout.splitlines() if line.startswith("S ")]


def test_fin_gets_a_status_word_from_boot(cbin):
    """Before any cmd 55 the fin's cmd 52 got node 9's inputs 0..7 as its
    flags: other switches' levels read as moving (its self-test waited) or as
    an error. Stops past input 7: the status word, at rest 0x20."""
    assert _status600(cbin, ["t0:9", "f" + FIN, "s9:0"]) == ["00002000"]
    assert _status600(cbin, ["t0:9", "f" + FIN, "f" + FIN_TO_7, "t100:9", "s9:0",
                          "t700:9", "s9:0"]) == ["00000100", "00002000"]


def test_the_car_says_which_end_it_is_at(cbin):
    """PAD-1904. john_wick_le's car got node 9's switch byte (0xeb at home):
    0x08 by luck, with 0x01, 0x40 and 0x80 beside it, so the game never saw it
    settled and its CAR FRONT OPTO handler (1.02) dropped every hit. Now the
    word names the end: 0x08 at the cmd 53 end (CAR MOTOR HOME), nothing on
    the way, 0x10 at the cmd 54 end (CAR MOTOR AWAY, the car out), and 0x08
    again back home. Rig: a tap on the car while out scored and sent it home;
    a tap at home did nothing, as on the real game."""
    assert _status(cbin, ["t0:9", "f" + CONFIG, "s9:0"]) == ["00000800"]
    steps = ["t0:9", "f" + CONFIG, "s9:0", "t1000:9", "f" + AWAY, "t1001:9",
             "s9:0", "t1599:9", "s9:0", "t1600:9", "s9:0", "t2000:9", "f" + HOME,
             "t2300:9", "s9:0", "t2600:9", "s9:0"]
    assert _status600(cbin, steps) == ["00000800", "00000000", "00000000",
                                       "00001000", "00000000", "00000800"]


def test_the_car_without_a_stop_says_nothing(cbin):
    """A 53/54 motor whose config names no stop input has no end to report."""
    assert _status(cbin, ["t0:9", "f8915510000430f000000d051520000800000000000008800",
                          "s9:0"]) == ["none"]


def test_fin_passes_positions_2_to_6_on_its_way(cbin):
    """The self-test wants all seven SHARK POSITION switches seen closing, or
    every later fin move is refused (jaws_le 0x4c2a8). From 1 to 7 the fin
    passes 2..6 (inputs 37..33) in order, each made then let go, before 7."""
    steps = ["t0:9", "f" + FIN, "t1000:9", "f" + FIN_TO_7]
    steps += ["t%d:9" % (1000 + 10 * i) for i in range(1, 61)]
    edges = _run600(cbin, steps)
    assert edges[0] == (0, 9, 38, 1) and edges[1] == (1000, 9, 38, 0)
    passed = [(bit, made) for _ms, _n, bit, made in edges[2:-1]]
    assert passed == [(b, m) for b in (37, 36, 35, 34, 33) for m in (1, 0)]
    assert edges[-1] == (1600, 9, 32, 1)
    times = [ms for ms, _n, _b, _m in edges]
    assert times == sorted(times) and all(1000 < ms < 1600 for ms in times[2:-1])


def test_no_sweep_over_a_switch_that_is_not_a_position(cbin):
    """Same stops, but input 35 is some other switch (its id breaks the run):
    nothing between the stops is touched."""
    steps = ["t0:10", "f" + FIN10, "t1000:10", "f" + FIN10_TO_7]
    steps += ["t%d:10" % (1000 + 10 * i) for i in range(1, 61)]
    assert _run600(cbin, steps) == [(0, 10, 38, 1), (1000, 10, 38, 0), (1600, 10, 32, 1)]


def test_sweep_off_jumps_end_to_end(cbin):
    steps = ["t0:9", "f" + FIN, "t1000:9", "f" + FIN_TO_7]
    steps += ["t%d:9" % (1000 + 10 * i) for i in range(1, 61)]
    assert _run600(cbin, steps, PAD_MOTOR_SWEEP="0") == [(0, 9, 38, 1), (1000, 9, 38, 0), (1600, 9, 32, 1)]


# ---- PAD-1383: a move takes the time its speed says ------------------------
# Every move used to arrive in PAD_MOTOR_MS (600 ms), so the harpoon fin - the
# one SLOW move (speed 20, to POSITION 7) - crossed the track in 0.6 s and was
# gone before the post let the ball go. A cmd 55 names its speed (byte 6) and
# the game's time limit (LE16, 10 ms units); the full stop-to-stop run takes
# 150000 / speed ms (PAD-1460: 120000 until Mike found the harpoon fin still
# too quick to hit), never past 85% of the limit, a shorter move its share.
# The frames jaws_le 1.02 sent (rig 2, PAD_NB_TRACE=1, 2026-11-17):
FIN_SELFTEST_TO_7 = "8909550060000fd00702d100"   # speed 15, limit 20 s
FIN_NORMAL_TO_4 = "890955006300538f0206cc00"     # speed 83, limit 6.55 s
# The harpoon move (0x1d1ad4: SLOW, to POSITION 7) on the game's own formula,
# 3000 + (1 - 20/118) x 12000 = 12966 ms -> 1296 = 0x0510:
FIN_SLOW_TO_7 = "890955006000141005020000"
FIN_SLOW_TO_1 = "890955006600141005060000"


def _arrive(edges, bit):
    return [ms for ms, _n, b, made in edges if b == bit and made][-1]


def _ticks(start, stop, step=50, node=9):
    return ["t%d:%d" % (t, node) for t in range(start, stop + 1, step)]


def test_harpoon_fin_crosses_the_track_in_seconds(cbin):
    """SLOW (20): 7.5 seconds from POSITION 1 to 7 (PAD-1460, 6 s before),
    each position on the way made in turn - time for a second shot."""
    steps = ["t0:9", "f" + FIN, "t1000:9", "f" + FIN_SLOW_TO_7] + _ticks(1050, 9500)
    edges = _run(cbin, steps)
    assert _arrive(edges, 32) == 8500
    made = [(ms, b) for ms, _n, b, m in edges if m and b != 38]
    assert [b for _ms, b in made] == [37, 36, 35, 34, 33, 32]
    assert made[0][0] >= 1500 and made[-2][0] <= 8000        # spread over the run


def test_self_test_move_is_slower_still(cbin):
    steps = ["t0:9", "f" + FIN, "t1000:9", "f" + FIN_SELFTEST_TO_7] + _ticks(1050, 12000)
    assert _arrive(_run(cbin, steps), 32) == 11000


def test_a_shorter_move_takes_its_share(cbin):
    """NORMAL (83) from POSITION 7 to 4: half the track, half of 1807 ms."""
    steps = ["t0:9", "f" + FIN, "t1000:9", "f" + FIN_SELFTEST_TO_7] + _ticks(1050, 11000)
    steps += ["f" + FIN_NORMAL_TO_4] + _ticks(11010, 12500, 10)
    edges = _run(cbin, steps)
    assert 11900 <= _arrive(edges, 35) <= 11940


def test_never_past_the_games_own_limit(cbin):
    """Speed 10 with a 1 s limit: 85% of the limit, not 12 s."""
    steps = ["t0:9", "f" + FIN, "t1000:9", "f" + FIN_TO_7] + _ticks(1050, 3000)
    assert _arrive(_run(cbin, steps), 32) == 1850


def test_turned_back_mid_track_starts_where_the_fin_is(cbin):
    """Half way to 7 (input 35 at 3.75 s) and sent home: three stretches back,
    3.75 seconds, not a whole track's run."""
    steps = ["t0:9", "f" + FIN, "t1000:9", "f" + FIN_SLOW_TO_7] + _ticks(1050, 4750)
    steps += ["f" + FIN_SLOW_TO_1] + _ticks(4800, 10000)
    edges = _run(cbin, steps)
    assert _arrive(edges, 38) == 8500
    assert 32 not in [b for _ms, _n, b, m in edges if m]


def test_motor_ms_in_the_environment_still_times_every_move(cbin):
    steps = ["t0:9", "f" + FIN, "t1000:9", "f" + FIN_SLOW_TO_7] + _ticks(1050, 3000)
    assert _arrive(_run(cbin, steps, PAD_MOTOR_MS="600"), 32) == 1600


def test_batman_turntable_at_full_speed(cbin):
    """Speed 128, one stretch of two: 150000/128/2 = 585 ms."""
    steps = ["t0:9", "f" + BAT_TT, "t1000:9", "f" + BAT_TT_POS2] + _ticks(1010, 2000, 2)
    assert _arrive(_run(cbin, steps), 3) == 1586


# ---- PAD-1392: the fin glides ----------------------------------------------
# Mike: "can the fin stay up and move along the path slowly or does it have to
# be separate fins popping up and dropping? The real game is a single fin
# traveling along the arc." The table only heard the seven position switches,
# so it stood one chum line target after another. The shim now publishes the
# car's place (thousandths of an input bit, at the move's own speed) in the
# stepper plane's slot for the motor, and the table slides one fin by it.

def _places(cbin, steps, **env):
    e = dict(os.environ)
    for k in ("PAD_NB_MOTOR", "PAD_MOTOR_MS", "PAD_MOTOR_SWEEP"):
        e.pop(k, None)
    e.update(env)
    r = subprocess.run([cbin] + steps, capture_output=True, text=True, env=e)
    assert r.returncode == 0, r.stderr
    out = {}
    for line in r.stdout.splitlines():
        if line.startswith("P "):
            ms, nid, k, pos = (int(x) for x in line.split()[1:])
            assert (nid, k) == (9, 0)
            out[ms] = pos
    return out


def test_fin_place_glides_along_the_track(cbin):
    """SLOW to POSITION 7 (input 32) from POSITION 1 (input 38): the place
    runs evenly from 38000 to 32000 over the 7.5 seconds, then rests."""
    steps = ["t0:9", "f" + FIN, "t500:9", "t1000:9", "f" + FIN_SLOW_TO_7] + _ticks(1050, 9500)
    p = _places(cbin, steps)
    assert 0 not in p and 500 not in p           # nothing until the game runs it (cmd 55)
    assert p[1050] == 38000 - 6000 * 50 // 7500
    assert p[4750] == 35000                      # half way: POSITION 4
    assert p[8500] == p[9500] == 32000           # arrived, and stays
    run = [p[t] for t in sorted(p) if 1050 <= t <= 8500]
    assert all(b < a for a, b in zip(run, run[1:]))          # never stands still or backs up
    assert max(a - b for a, b in zip(run, run[1:])) <= 60    # no hop: 50 ms is 50 thousandths


def test_fin_place_turned_back_starts_where_the_car_is(cbin):
    """Sent home half way: the place turns at 35000, it does not jump."""
    steps = ["t0:9", "f" + FIN, "t1000:9", "f" + FIN_SLOW_TO_7] + _ticks(1050, 4750)
    steps += ["f" + FIN_SLOW_TO_1] + _ticks(4800, 9000)
    p = _places(cbin, steps)
    assert p[4750] == 35000
    assert abs(p[4800] - 35000) <= 60 and p[4800] > 35000
    assert p[8500] == p[9000] == 38000

