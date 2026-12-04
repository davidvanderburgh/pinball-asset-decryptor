"""PAD-1884: Spike 3 video - a 1024-descriptor packet ring a channel, in the
header's spare room so a saved game still loads.

Every EAGAIN the shim answers is one "Unexpected busy error when SENDING
PACKET" in the game's log. The flood was Fallout's attract: its first clip
is 349 packets sent at once, and the 256 descriptors a channel refused them
2112-5777 times in a 4-minute run. With 1024 the whole attract had about
ten (rig 5). More frame slots (32) or more packet bytes (32 MB) did not
help, and either would change a file's size: criu loads a save state only
into files the size they were when it was saved.

A save state restores the guest's shim as it was, so the old ring stays
where it was and a shim that asks for slot map 1 keeps using it."""
import os
import re
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "spike3_emu")
sys.path.insert(0, EMU)

import s3vidhost  # noqa: E402


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def func(src, head):
    i = src.index(head)
    return src[i:src.index("\n}\n", i)]


def test_neither_file_changes_size():
    """A save state made before this loads only into files of these sizes."""
    assert s3vidhost.S3VID_BYTES == 68157440
    assert s3vidhost.P_SLOTS == 16
    assert s3vidhost.P_BYTES == 452993024
    h = read(os.path.join(EMU, "s3vid.h"))
    assert "#define S3VID_PKTS     256" in h and "#define S3VID_DATA     (8u << 20)" in h
    assert "S3VID_DATA_WIDE" not in h and "S3VID_BYTES_WIDE" not in h


def test_the_wide_ring_follows_clip_in_both_languages():
    h = read(os.path.join(EMU, "s3vid.h"))
    assert "#define S3VID_PKTS_WIDE 1024" in h
    tail = h[h.index("    char clip[S3VID_CHANNELS][S3VID_PATH];"):]
    tail = tail[:tail.index("};")]
    assert "struct s3vid_pkt pkt_wide[S3VID_CHANNELS][S3VID_PKTS_WIDE];" in tail
    assert (s3vidhost.PKTS, s3vidhost.PKTS_WIDE) == (256, 1024)
    assert s3vidhost.PKT_WIDE == 16 + s3vidhost.CH * s3vidhost.CHAN_SZ + s3vidhost.CH * s3vidhost.PATH
    assert s3vidhost.PKT_WIDE % 4 == 0
    assert s3vidhost.PKT_WIDE + s3vidhost.CH * 1024 * 24 <= s3vidhost.HDR


def shm(mode):
    s = object.__new__(s3vidhost.Shm)
    s.f = bytearray(s3vidhost.PKT_WIDE + s3vidhost.CH * 1024 * 24)
    s.v = bytearray(s3vidhost.P_HDR)
    for c in range(s3vidhost.CH):
        s.fset(c, s3vidhost.SLOTMAP_GUEST, mode)
        s.slotmap_reset(c)
    return s


def test_the_host_answers_each_shim_with_what_it_asked_for():
    for guest, host in ((0, 0), (1, 1), (2, 2), (3, 2)):
        s = shm(guest)
        assert s.fget(5, s3vidhost.SLOTMAP_HOST) == host


def test_the_host_reads_packets_where_each_shim_put_them():
    s = shm(2)
    struct.pack_into("<6I", s.f, s3vidhost.PKT_WIDE + (3 * 1024 + 700) * 24, 5, 6, 0, 0, 0, 0)
    assert s.pkt(3, 700 + 1024) == (5, 6, 0)
    s = shm(1)                                      # a saved game's shim
    o = 16 + 3 * s3vidhost.CHAN_SZ + 128 + s3vidhost.EXTRA + 200 * 24
    struct.pack_into("<6I", s.f, o, 7, 8, 0, 0, 0, 0)
    assert s.pkt(3, 200 + 256) == (7, 8, 0)


def test_the_shim_asks_for_and_sends_into_the_wide_ring():
    c = read(os.path.join(EMU, "s3vid.c"))
    assert "ch->slotmap_guest = 2;" in c
    assert "d = pkt_desc(c, ch->pkt_w);" in c
    body = func(c, "int avcodec_send_packet")
    assert "% S3VID_PKTS" not in body and "< S3VID_PKTS" not in body
    assert "slotmap_host == 2 ? S3VID_PKTS_WIDE : S3VID_PKTS" in func(c, "static unsigned npkts(int c)")
    d = func(c, "static struct s3vid_pkt *pkt_desc(int c, unsigned k)")
    assert "&feed->pkt_wide[c][k % S3VID_PKTS_WIDE]" in d
    assert "&feed->ch[c].pkt[k % S3VID_PKTS]" in d


def test_holding_every_slot_is_counted_not_walked():
    """The old walk read released[] by frame number mod 64: a frame kept for
    64 frames looked released. The count is exact."""
    c = read(os.path.join(EMU, "s3vid.c"))
    f = re.sub(r"/\*.*?\*/", "", func(c, "static int holds_every_slot(int c)"), flags=re.S)
    assert "st[c].held >= PADVID_SLOTS" in f and "released[" not in f
    assert "if (++st[c].held > st[c].held_peak)" in c
    assert "if (s->held) s->held--;" in func(c, "static void release(")


def test_each_stream_says_its_counts_as_it_closes():
    f = func(read(os.path.join(EMU, "s3vid.c")), "void avcodec_free_context(")
    assert "closed: at most %ld frames held, %ld packets queued" in f
    assert "told to read a frame first" in f


def test_the_games_loopback_comes_up_without_iproute2():
    """PAD-Runtime has no `ip`: the game's namespace kept lo down and criu
    could not save it ("Unable to connect a socket: Network is unreachable").
    busybox-static, which save states already need, raises it."""
    for name in ("s3run.sh", "s3restore.sh"):
        src = read(os.path.join(EMU, name))
        assert "ip link set lo up 2>/dev/null || /bin/busybox ip link set lo up 2>/dev/null" in src
