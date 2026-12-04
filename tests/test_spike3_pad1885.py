"""PAD-1885: Spike 3 video - packets the shared ring has no room for wait in
the game's own memory (the spill) instead of being refused.

AC/DC's song select sends 400-1100 packets of a song's clip before it takes
its first frame: it sends until a send is refused. The shared ring holds
1024 (8 MB), so 1-2.6 sends a clip scrolled past were answered EAGAIN, each
one "Unexpected busy error when SENDING PACKET" in the game's log. The ring
cannot grow (a save state loads only into files of the size it was saved
with), and a send that waits for room froze the game (PAD-1882). The spill
takes the packet at once and never waits; a full spill falls back to the old
wait-or-EAGAIN."""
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


def code(text):
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def define(src, name):
    m = re.search(r"#define\s+%s\s+\(?(\d+)(ul)?( << (\d+))?\)?" % name, src)
    return int(m.group(1)) << int(m.group(4) or 0)


SRC = read("s3vid.c").replace("\r\n", "\n")


def test_the_spill_is_bounded_and_larger_than_a_clips_read_ahead():
    # the song select sent up to 1106 packets before its first frame
    assert define(SRC, "SPILL_PKTS") + 1024 >= 2 * 1106
    assert define(SRC, "SPILL_BYTES") == 64 << 20


def test_a_packet_goes_to_the_ring_only_behind_every_spilled_one():
    t = code(func(SRC, "static int take("))
    assert t.index("spill_flush(c);") < t.index("ring_put(")
    assert "if (!st[c].sp_head && ring_room(c, size))" in t
    assert "st[c].sp_n >= SPILL_PKTS || st[c].sp_bytes + size > SPILL_BYTES) return 0;" in t
    f = code(func(SRC, "static void spill_flush(int c)"))
    assert "while ((p = st[c].sp_head) && ring_room(c, p->size))" in f


def test_a_send_is_taken_at_once_and_refused_only_with_the_spill_full():
    body = code(func(SRC, "int avcodec_send_packet"))
    loop = body[body.index("for (i = 0; i < 2000; i++)"):]
    # the spill is tried before any EAGAIN or sleep in the loop
    assert loop.index("taken = take(") < loop.index("frame_waiting(c)") < loop.index("nanosleep")
    assert "if (taken) break;" in loop
    assert "pthread_mutex_lock(&spill_mu);" in loop and "pthread_mutex_unlock(&spill_mu);" in loop
    assert "if (!taken) return AVERROR(EAGAIN);" in body
    # a drain spilled behind its clip still counts as sent
    assert "if (drain) st[c].eof_sent = 1;" in body


def test_packet_times_are_taken_as_packets_enter_the_ring():
    """The pts table (MAXPTS) sized for the ring stays so: spilled packets
    are added to it only as they reach the ring."""
    assert "st[c].pts[st[c].npts++] = t;" in func(SRC, "static void ring_put(")
    assert "npts++" not in func(SRC, "static int take(")


def test_receiving_moves_spilled_packets_on_and_counts_them_owed():
    r = func(SRC, "int avcodec_receive_frame")
    assert "if (st[c].sp_head && !pthread_mutex_trylock(&spill_mu)) {" in r
    assert r.index("spill_flush(c);") < r.index("flush_ack != feed->ch[c].flush_gen")
    assert "owed = st[c].npts + (int)st[c].sp_n;" in r


def test_a_seek_a_close_and_a_new_run_drop_the_spill():
    assert "spill_drop(c);" in func(SRC, "void avcodec_flush_buffers(")
    assert "spill_drop(c);" in func(SRC, "void avcodec_free_context(")
    o = func(SRC, "int avcodec_open2(")
    assert o.index("spill_free(c);") < o.index("memset(&st[c], 0, sizeof st[c]);")
    r = func(SRC, "static void resync(int c)")
    assert r.index("spill_drop(c);") < r.index("memset(&st[c], 0, sizeof st[c]);")


def test_the_spill_lock_is_never_taken_with_mu_held():
    """take() locks mu (packet times) inside spill_mu, so spill_drop() must
    never run between a lock and unlock of mu."""
    for head in ("static void resync(int c)", "void avcodec_flush_buffers(",
                 "void avcodec_free_context(", "int avcodec_open2("):
        f = code(func(SRC, head))
        depth = 0
        for tok in re.findall(r"pthread_mutex_lock\(&mu\)|pthread_mutex_unlock\(&mu\)|spill_drop\(c\)", f):
            if tok.startswith("pthread_mutex_lock"):
                depth += 1
            elif tok.startswith("pthread_mutex_unlock"):
                depth -= 1
            else:
                assert depth == 0, head


def test_a_stream_that_spilled_says_so_as_it_closes():
    f = func(SRC, "void avcodec_free_context(")
    assert "the ring was full: at most %ld packets waited in the game's memory" in f
