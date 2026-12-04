"""PAD-1882: Spike 3 video - a full packet ring must not hold the game.

AC/DC's song select sends 320-380 packets of each song's clip before it takes
a frame, more than the ring, the host's queue and ffmpeg hold together. The
shim waited for room for up to 2 s on the game's dispatch thread, even with a
decoded frame ready to read, and scrolling the songs froze the game at
0.5-20 fps for ~10 s. A real decoder answers EAGAIN while a frame is ready,
and the game then reads it and sends the same packet again (proven on rig 5).
A game holding a frame in every slot is not waited for either: the host has
nowhere to decode into until the game frees one."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "spike3_emu")


def read(name):
    with open(os.path.join(EMU, name), encoding="utf-8") as f:
        return f.read()


def func(src, head):
    i = src.index(head)
    return src[i:src.index("\n}\n", i)]


def wait_loop():
    body = func(read("s3vid.c"), "int avcodec_send_packet")
    i = body.index("for (i = 0; i < 2000; i++)")
    return body[i:body.index("nanosleep", i)]


def test_a_ready_frame_is_a_busy_answer_at_once():
    loop = wait_loop()
    assert "frame_waiting(c)" in loop
    k = loop.index("frame_waiting(c)")
    assert "return AVERROR(EAGAIN);" in loop[k:]


def test_a_ready_frame_means_one_the_game_has_not_been_handed():
    f = func(read("s3vid.c"), "static int frame_waiting(int c)")
    assert "write_idx != st[c].handed" in f
    # mid-flush nothing is readable: receive_frame answers EAGAIN then too
    assert "flush_ack == feed->ch[c].flush_gen" in f


def test_a_game_holding_every_slot_is_not_waited_for():
    loop = wait_loop()
    m = re.search(r"if \(i >= (\d+) && holds_every_slot\(c\)\)", loop)
    assert m and int(m.group(1)) <= 50       # a short grace, not the 2 s
    f = re.sub(r"/\*.*?\*/", "", func(read("s3vid.c"), "static int holds_every_slot(int c)"), flags=re.S)
    # PAD-1884: counted (handed, not yet released), not walked
    assert "st[c].held >= PADVID_SLOTS" in f and "released[" not in f


def test_the_wait_for_room_stays_bounded():
    body = func(read("s3vid.c"), "int avcodec_send_packet")
    assert "for (i = 0; i < 2000; i++)" in body
    assert "if (!taken) return AVERROR(EAGAIN);" in body          # PAD-1885: ring and spill full
    assert "ch->pkt_w - ch->pkt_r < npkts(c)" in func(read("s3vid.c"), "static int ring_room(int c, unsigned need)")


def test_a_long_wait_and_a_held_ring_are_logged_once_a_stream():
    src = read("s3vid.c")
    body = func(src, "int avcodec_send_packet")
    assert "!st[c].long_wait_said++" in body and "ms for room" in body
    assert "!st[c].busy_held++" in body and "holds all" in body
    # the counters are per stream: an open zeroes the stream
    assert src.count("memset(&st[c], 0, sizeof st[c]);") >= 2
    assert "sends told to read a frame first" in src
