"""PAD-2796: the flippers, START and ACTION work the Spike 3 boot menu.

They are switches of the node boards, which nothing reads until the game runs, so the menu brings the
node bus up itself (codeselect/input_s3bus.c). Built natively here and run against the emulator's own
bridge (s3bridge.Bridge) over a pty, with the Spike 3 power board switched on: the node boards have no
power until they are asked for, nor with the coin door open.
"""
import io
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools")
SEL = os.path.join(ROOT, "spike2_emu", "codeselect")
sys.path.insert(0, os.path.join(ROOT, "spike3_emu"))
import s3bridge  # noqa: E402

MAIN = r"""
#include "input_s3bus.c"
#include <assert.h>
#include "input.h"
static const struct input_ops OPS = { 0 };

/* stubs_s3.c's chain: what it sends goes to a file, as in the emulator */
unsigned char s3_chain_pins;
int s3_chain_open(void) { return open(getenv("CHAIN"), O_WRONLY | O_TRUNC | O_CREAT, 0666); }
int s3_chain_send(int fd) { unsigned char c = s3_chain_now(); return (int)pwrite(fd, &c, 1, 0); }

static void hex(const unsigned char *p, int n) { while (n--) printf("%02x", *p++); puts(""); }

static int frames(void)
{
    /* frames cut from a real exchange with the emulator, whose bridge was read off Stern's firmware */
    unsigned char out[64], body[64], d[4] = { 0x11, 0xfc }, sw[8];
    unsigned char buf[64] = { 0x55, 0x02, 0x25, 0x06, 0xd5, 0x03, 0x02, 0x16 };
    unsigned char r[12] = { 0 };
    int n = 8, i;
    hex(out, s3f_build(out, 0x11, 1, (const unsigned char *)"\x02", 1));      /* every special byte escaped */
    hex(out, s3f_node(out, 8, 0, d, 2, 12));
    hex(out, s3f_node(out, 8, 1, d, 2, 12));
    assert(s3f_take(buf, &n, body, sizeof body) == 0 && body[0] == 0x25 && body[1] == 6);  /* junk skipped */
    assert(n == 2 && s3f_take(buf, &n, body, sizeof body) == -1);              /* half a frame: wait */
    memcpy(buf, "\x02\x25\x07\xff\x03", 5); n = 5;
    assert(s3f_take(buf, &n, body, sizeof body) == -2 && n == 0);              /* a bad sum is dropped */
    for (i = 0; i < 8; i++) r[i] = (unsigned char)(0xa5 << i | 0xa5 >> ((8 - i) & 7)) ^ (i == 3 ? 0xfe : 0xff);
    for (i = 0; i < 10; i++) r[10] -= r[i];
    assert(!s3f_switches(r, 12, 0xa5, sw) && sw[0] == 0xff && sw[3] == 0xfe);
    r[0] ^= 1; assert(s3f_switches(r, 12, 0xa5, sw) < 0); r[0] ^= 1;
    r[11] = 4; assert(s3f_switches(r, 12, 0xa5, sw) < 0);
    return 0;
}

int main(int argc, char **argv)
{
    struct input in;
    struct input_cfg cfg = { 0 };
    struct s3bus *bus;
    struct pollfd p = { 0, POLLIN, 0 };
    int k, was = -1;
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (argc > 1 && !strcmp(argv[1], "frames")) return frames();
    if (argc > 1) {                     /* the Star Wars Home Edition's cabinet: no node 1 */
        cfg.start_node = 8;
        cfg.start_bit = 35;
        cfg.no_action = 1;
    }
    input_base_init(&in, &OPS);
    in.threaded = 1;
    for (k = 0; k < KEY_COUNT; k++) in.present[k] = 0;
    if (!getenv("NO_NODE_POWER")) s3_chain_set(S3_PIN_NODES);     /* input_hw_open does */
    s3_chain_send(s3_chain_open());
    bus = s3bus_open(&in, &cfg);
    for (;;) {
        int ev, has = input_has(&in, EV_LEFT) && input_has(&in, EV_START);
        char line[32];
        if (has != was) printf("%s\n", (was = has) ? "answers" : "silent");
        while ((ev = input_poll(&in, sel_now_ms())) != EV_NONE) printf("press %s\n", input_event_name(ev));
        if (poll(&p, 1, 5) <= 0) continue;
        k = (int)read(0, line, sizeof line);
        if (k <= 0) break;
        s3bus_door(bus, line[0] == 'o');
    }
    s3bus_close(bus);
    puts("closed");
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("Linux C; needs gcc on Linux")
    tmp = tmp_path_factory.mktemp("s3bus")
    (tmp / "h.c").write_text(MAIN)
    out = str(tmp / "h")
    r = subprocess.run(["gcc", "-std=gnu17", "-O1", "-Wall", "-Werror", "-DS3BUS_RESET_MS=150", "-DS3BUS_OFF_MS=300", "-DS3BUS_ON_MS=50", "-I", SEL, str(tmp / "h.c"),
                        os.path.join(SEL, "input.c"), os.path.join(SEL, "log.c"), "-o", out, "-lpthread"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    return out


def test_the_frames_are_the_games_own(exe):
    got = subprocess.run([exe, "frames"], capture_output=True, text=True, check=True).stdout.split()
    assert got[:2] == ["0211011b82ec03", "880311fc680c"]
    # the bridge's own unmask gives the plain exchange back, its sum taken over the masked address
    masked = bytes.fromhex(got[2])
    assert masked[:2] == b"\xc8\x03" and masked[-1] == 12
    assert s3bridge.unmask(masked[0], masked[2:-1]) == bytes.fromhex("11fc28")


BOARD = dict(fw=(1, 41, 0), part=0, hwid=100, variant=1, type="pinnode", hex="x", partno=0, partstr="x")


class Rig:
    """The menu's bus thread on one end of a pty, the emulator's bridge on the other."""

    def __init__(self, exe, tmp_path, silent=False, noise=b"", home=False, power=True, deaf=0):
        import pty
        import tty
        self.master, slave = pty.openpty()
        tty.setraw(self.master)
        tty.setraw(slave)
        self.br = s3bridge.Bridge(0, io.StringIO(), {n: BOARD for n in ((8,) if home else (1, 8, 9))})
        self.br.powerdist, self.br.was_on = True, False
        self.sw = tmp_path / "nodesw"
        self.sw.write_bytes(bytes(512))
        self.br.attach_inputs(str(self.sw))
        self.br.set_polarity({1: b"\xff" * 8, 8: b"\xff" * 8, 9: b"\xff" * 8})
        self.open_door = False
        self.br.door = lambda: self.open_door
        self.chain, self.seen, self.deaf = tmp_path / "chain", [], deaf
        self.br.chain = self._chain
        self.silent, self.noise, self.cmds, self.stop = silent, noise, [], False
        env = dict(os.environ, PADSELECT_BUS=os.ttyname(slave), CHAIN=str(self.chain))
        env.update({} if power else {"NO_NODE_POWER": "1"})
        self.p = subprocess.Popen([exe] + ["home"] * home, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
        self.out = []
        threading.Thread(target=self._serve, daemon=True).start()
        threading.Thread(target=lambda: [self.out.append(x.strip()) for x in self.p.stdout], daemon=True).start()

    def _chain(self):
        """The chain's last byte; with deaf=n the boards come up only after the n-th time the power goes on."""
        b = self.chain.read_bytes()[:1] if self.chain.exists() else b""
        pins = b[0] if b else 0
        if b and (not self.seen or self.seen[-1] != pins):
            self.seen.append(pins)
        return (pins if self.seen.count(0x40) > self.deaf else 0), 0

    def _serve(self):
        import select
        pend = b""
        while not self.stop:
            self._chain()
            if not select.select([self.master], [], [], .05)[0]:
                continue
            got, pend = s3bridge.frames_in(pend + os.read(self.master, 4096))
            for cmd, ident, p, ok in got:
                assert ok
                self.cmds.append((cmd, p))
                r = None if self.silent else self.br.handle(cmd, ident, p)
                if r:
                    os.write(self.master, self.noise + r)

    def key(self, node, bit, down):
        with open(self.sw, "r+b", buffering=0) as f:
            f.seek(8 * node + bit // 8)
            f.write(bytes([1 << (bit % 8) if down else 0]))

    def tap(self, node, bit):
        self.key(node, bit, True)
        time.sleep(.15)
        self.key(node, bit, False)
        time.sleep(.15)

    def door(self, is_open):
        self.open_door = is_open
        self.p.stdin.write("o" if is_open else "s")
        self.p.stdin.flush()

    def wait(self, line, n=1, secs=15):
        end = time.time() + secs
        while time.time() < end:
            if self.out.count(line) >= n:
                return
            time.sleep(.02)
        raise AssertionError("no %r x%d in %r" % (line, n, self.out))

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)
        self.stop = True


@pytest.fixture
def rig(exe, tmp_path):
    made = []

    def start(**kw):
        made.append(Rig(exe, tmp_path, **kw))
        return made[-1]
    yield start
    for r in made:
        r.close()


LEFT, RIGHT, START, ACTION = (8, 25), (8, 24), (1, 11), (1, 2)


@pytest.mark.parametrize("noise", [b"", b"\x55" + s3bridge.frame(0x26, 0x99, b"\x01")])
def test_each_button_is_one_press(rig, noise):
    r = rig(noise=noise)            # ...and frames nobody asked for do not get in the way
    r.door(False)
    r.wait("answers")
    time.sleep(.2)
    for at in (RIGHT, LEFT, START, ACTION):
        r.tap(*at)
    r.wait("press action")
    assert [x for x in r.out if x.startswith("press")] == ["press right", "press left", "press start", "press action"]
    assert (0x11, b"\x02") in r.cmds and all(p == b"\x02" for c, p in r.cmds if c == 0x11)  # never the door override


def test_a_cabinet_with_start_on_the_flippers_board_and_no_action(rig):
    r = rig(home=True)
    r.door(False)
    r.wait("answers")
    time.sleep(.2)
    for at in (RIGHT, LEFT, (8, 35)):
        r.tap(*at)
    r.wait("press start")
    assert [x for x in r.out if x.startswith("press")] == ["press right", "press left", "press start"]


def test_the_card_says_where_the_buttons_are(monkeypatch):
    import mks3multi as M
    import s3nodes
    usual = [("START BUTTON", 1, 11, "switch"), ("L FLIPPER BUTTON", 8, 25, "switch")]
    home = [("START BUTTON", 8, 35, "switch"), ("L FLIPPER BUTTON", 8, 25, "switch"), ("START BUTTON", 8, 3, "led")]
    monkeypatch.setattr(s3nodes, "Elf", lambda p: open(p, "rb").read())

    def keys(rows):
        monkeypatch.setattr(s3nodes, "devices", lambda e: rows)
        return M.with_cabinet("image=img0|A|\nstart_wire=1.3\n", M.cabinet_keys(b"x"))
    assert keys(usual + [("ACTION BUTTON", 1, 2, "switch")]) == "image=img0|A|\n"
    assert keys(usual + [("LOCKDOWN BUTTON", 1, 2, "switch")]) == "image=img0|A|\n"        # Star Wars' name for it
    assert keys(home) == "image=img0|A|\nstart_wire=8.35\naction=off\n"
    assert keys([]) == "image=img0|A|\n"
    monkeypatch.undo()
    assert M.cabinet_keys(b"no program") == {"start_wire": None, "action": None}


def test_start_held_at_power_up_boots_nothing(rig):
    r = rig()
    r.key(*START, True)
    r.wait("answers")
    time.sleep(.5)
    r.key(*START, False)
    time.sleep(.2)
    assert not [x for x in r.out if x.startswith("press")]
    r.tap(*START)
    r.wait("press start")


def test_the_coin_door_takes_the_flippers_away_and_gives_them_back(rig):
    r = rig()
    r.door(False)
    r.wait("answers")
    r.door(True)
    r.wait("silent", 2)             # the first is before the boards were found
    r.key(*START, True)             # pressed with the door open...
    r.door(False)
    r.wait("answers", 2)
    time.sleep(.3)
    assert not [x for x in r.out if x.startswith("press")]      # ...is no press when it shuts
    r.key(*START, False)
    time.sleep(.2)
    r.tap(*RIGHT)
    r.wait("press right")


def test_a_bridge_that_never_answers_leaves_the_coin_door_menu(rig):
    r = rig(silent=True)
    time.sleep(1.5)
    assert r.out == ["silent"]
    t = time.time()
    r.close()                       # ...and booting a game does not wait for it
    assert time.time() - t < 3 and r.p.returncode == 0


def test_without_the_chains_power_bit_the_boards_are_dead(rig):
    """PAD-2793, the reporter's machine: everything asked for on the bus, and nobody has power to answer. The
    menu's own off-and-on puts it right even so."""
    r = rig(power=False)
    time.sleep(1)
    r.tap(*START)
    assert r.out == ["silent"] and (0x11, b"\x02") in r.cmds
    r.door(False)
    r.wait("answers")


def test_boards_that_do_not_answer_get_their_power_cut_as_the_game_does(rig):
    r = rig(deaf=2)
    r.door(False)
    r.wait("answers")
    assert r.seen == [0x40, 0, 0x40, 0, 0x40]
    time.sleep(.2)
    r.tap(*START)
    r.wait("press start")


def test_it_gives_up_cutting_the_power_and_leaves_it_on(rig):
    r = rig(deaf=99)
    r.door(False)
    time.sleep(9)
    assert r.seen == [0x40] + [0, 0x40] * 3 and r.out == ["silent"]


def test_an_open_coin_door_is_no_reason_to_cut_it(rig):
    r = rig()
    r.door(True)
    time.sleep(3)
    assert r.seen == [0x40]
    r.door(False)
    r.wait("answers")
    assert r.seen == [0x40]


def test_the_emulators_boards_need_the_chains_power(tmp_path):
    for spike3 in (False, True):
        log = io.StringIO()
        br = s3bridge.Bridge(0, log, {8: BOARD})
        br.powerdist, br.force_off = spike3, False
        sent = [0x2c, 0]                            # what the menu sent before: the amplifier alone
        br.chain = lambda: tuple(sent)
        assert not br.powered()
        sent[0] = 0x6c
        assert br.powered()
        br.discovered.add(8)
        sent[1] = 1                                 # off and on between two looks
        assert br.powered() and not br.discovered and "power-cycled" in log.getvalue()


def test_a_loaded_games_boards_still_have_their_power():
    """It sent the bit before the save, and sends it again only when the byte changes."""
    def bridge(sent):
        br = s3bridge.Bridge(0, io.StringIO(), {8: BOARD})
        br.chain = lambda: tuple(sent)
        br.chain_put = lambda *b: sent.__setitem__(slice(None), b)
        return br
    a = bridge([0x6c, 2])
    a.powered()
    a.nodes[8].registered, a.nodes[8].in_service = 1, True
    fresh = [0, 0]                                      # s3run.sh's spi.out for the new run
    b = bridge(fresh)
    b.load(a.saved())
    assert fresh == [0x6c, 2] and b.powered()
    assert b.nodes[8].in_service and "power" not in b.log.getvalue()
    fresh[0] = 0x4c                                     # the amplifier's bit moves, the power does not
    assert b.powered() and b.nodes[8].in_service
    fresh[:] = [0, 0]                                   # a save from before the boards needed it
    b = bridge(fresh)
    b.load({})
    assert b.powered() and b.nodes[8].in_service


def test_rewind_takes_the_boards_power_back_with_the_game():
    with open(os.path.join(ROOT, "spike3_emu", "s3rewind.sh"), encoding="utf-8") as f:
        assert '--back "$SD/spi.out"' in f.read()


def test_the_power_board_as_its_firmware_works():
    br = s3bridge.Bridge(0, io.StringIO(), {8: BOARD})
    br.powerdist, br.was_on = True, False
    shut = [True]
    br.door = lambda: not shut[0]

    def state():
        return s3bridge.frames_in(br.handle(0x16, 1, b""))[0][0][2]
    assert state() == b"\x00\x00\x00\x00"           # forced off when it starts
    br.handle(0x11, 1, b"\x02")
    assert state() == b"\x00\x02\x02\x02"
    shut[0] = False
    assert state()[:2] == b"\x01\x00"
    br.handle(0x11, 1, b"\x0c")                      # the door override
    assert state()[:2] == b"\x01\x02"


def test_the_menu_names_the_buttons_that_answer():
    src = open(os.path.join(SEL, "codeselect.c"), encoding="utf-8").read().split("#ifdef SEL_COIN_DOOR\n/* A Stern Spike 3")[1]
    s3 = src.split("#else")[0]
    assert "NEXT / PREVIOUS: choose      SELECT: boot" in s3
    assert "LEFT / RIGHT FLIPPER: choose      START or ACTION: boot" in s3
    assert '"LEFT / RIGHT FLIPPER: choose      START: boot"' in s3         # a cabinet with no ACTION
