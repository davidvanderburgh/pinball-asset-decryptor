/* padvid.h - the video bridge's shared block, shared by the guest shim
 * (gstvid.c, ARM, inside the chroot), the host decoder (padvidhost.py, WSL)
 * and the renderer (padglhost.c, which reads finished frames straight out of
 * the ring). Same host-path/guest-path split as the GL ring and the keyboard.
 *
 * WHY A BRIDGE AT ALL: the guest has no software H.264 decoder. Of the 175
 * plugins in its gstreamer-0.10, the only one that decodes h264 is
 * libmfw_vpu.so, the i.MX6 hardware element, and there is no i.MX6 here. The
 * host has ffmpeg. So the host decodes and the guest is handed finished planes.
 *
 * VERSION 2: CHANNELS. Version 1 held exactly one stream, because Godzilla's
 * attract loop only ever showed one clip - until it crossfaded to the next
 * page, at which point the game had TWO pipelines alive at once and the two
 * requests fought over the single request slot. The loser's rewind saw the
 * ack generation jump past the one it was waiting for ("[vid] host did not
 * answer"), its pipeline identity was stolen by the newer pipeline_new, and
 * the game retried seek+play on it ~25 times a second for the rest of the run
 * (14,837 "Unable to set the pipeline to the playing state" errors in one
 * log). A channel per stream removes the fight: each guest-side stream owns
 * one channel, requests and rings included, and channels never share state.
 *
 * LAYOUT RULES, because three languages have to agree on this:
 *   - every field is u32 and little-endian on both sides
 *   - the header is a fixed PADVID_HDR bytes, frames start there
 *   - channel c's slots start at PADVID_HDR + c * SLOTS * SLOT_BYTES
 *   - nothing is added in the middle; append only, and bump PADVID_VERSION
 *     when an older reader would MISREAD the change (one it simply never
 *     reads, like start_ms at the end of the header, needs no bump)
 *
 * EACH CHANNEL'S RING IS SINGLE PRODUCER / SINGLE CONSUMER. The host only
 * ever advances write_idx, the guest only ever advances read_idx, and neither
 * writes the other's index. That is what makes it safe without a lock across
 * two processes that cannot share one.
 */
#ifndef PADVID_H
#define PADVID_H

#define PADVID_MAGIC   0x56444150u      /* 'PADV' */
/* VERSION 3: EIGHT CHANNELS, and a bigger header to hold them. Bumped rather
 * than changed quietly because the channel count IS the layout - a padglhost
 * and a padvidhost that disagree would read each other's rings - and both
 * sides already refuse a version they do not know, loudly. */
#define PADVID_VERSION 3

/* Eight concurrent streams.
 *
 * FOUR WAS NOT ENOUGH, and the way it failed was invisible. The note this
 * replaces said "the most ever observed alive at once is two (the attract
 * crossfade); four leaves room for a game mode that layers more" - and that was
 * an honest reading of ATTRACT, which is all anyone had watched. A real game
 * layers more: the Planet X Controller taunt built THREE pipelines in 130 ms
 * (measured 2026-08-06, padvid.log at 223.49 / 223.56 / 223.62), and because
 * `pipeline` is never cleared, every slot was already spoken for and all three
 * landed on the same channel, each stealing it from the one before.
 *
 * That is item 6: the taunt's own 520x294 stream lost its channel to a
 * 1360x768 clip 0 frames in, and its decoder went on reading the ring. Eight
 * costs 100 MB of sparse file and nothing else. */
#define PADVID_CHANNELS   8

/* 1360x768 I420 is 1566720 bytes. Four slots is 6 MB and about 130 ms of
 * buffering at 30 fps - enough to ride out a scheduling hiccup in an emulated
 * guest, small enough that a seek does not have to throw much away. */
#ifndef PADVID_SLOTS      /* overridable: the Spike 3 build uses 16 (PAD-1090) */
#define PADVID_SLOTS      4
#endif
/* Overridable at build time for the Spike 3 rig only (PAD-1090: its clips
 * run to 1940x1100), whose s3build.sh builds its own padglhost and s3vid.so
 * with -DPADVID_MAX_W=2048 -DPADVID_MAX_H=1152 and whose s3vidhost.py writes
 * the matching layout. Every Spike 2 reader and writer keeps these values. */
#ifndef PADVID_MAX_W
#define PADVID_MAX_W      1920
#endif
#ifndef PADVID_MAX_H
#define PADVID_MAX_H      1088
#endif
#define PADVID_SLOT_BYTES ((PADVID_MAX_W) * (PADVID_MAX_H) * 3 / 2)

/* Eight channels of 564 bytes plus three globals is 4524, so the old 4096 no
 * longer fits. The static assert at the bottom of this file is what caught
 * that, and it is why it is there. */
#define PADVID_HDR        8192
#define PADVID_RING_BYTES ((unsigned)PADVID_CHANNELS * PADVID_SLOTS * PADVID_SLOT_BYTES)
#define PADVID_BYTES      (PADVID_HDR + PADVID_RING_BYTES)

#define PADVID_PATH_MAX   512

/* status */
#define PADVID_IDLE  0
#define PADVID_OK    1
#define PADVID_ERR   2

/* One stream. 13 u32 fields + the path = 564 bytes; four of these plus the
 * block header fit in the 4096-byte header page with room to spare. */
struct padvid_chan {
    /* request: the guest writes path[] then bumps req_gen. The host serves it
     * and copies req_gen into ack_gen. Generation counters rather than a flag
     * so a second request for the same file is still seen as new. */
    unsigned req_gen;
    unsigned ack_gen;
    unsigned status;            /* PADVID_* , valid once ack_gen == req_gen */

    unsigned width, height;
    unsigned nframes;
    unsigned fps_num, fps_den;
    unsigned frame_bytes;       /* width*height*3/2, what one slot holds */

    unsigned write_idx;         /* HOST only. frames produced, monotonic */
    unsigned read_idx;          /* GUEST only. frames consumed, monotonic */
    unsigned playing;           /* guest: 1 = keep decoding, 0 = stop */
    unsigned eos;               /* host: 1 = no more frames for this request */

    char path[PADVID_PATH_MAX]; /* guest-relative, e.g. ./assets/lcd/... */
};

struct padvid_shm {
    unsigned magic;
    unsigned version;
    unsigned host_alive;        /* host bumps this so the guest can tell */
    struct padvid_chan ch[PADVID_CHANNELS];
    /* PAD-456: where in the clip channel c's request starts, in ms. The guest
     * writes it with the path, before it bumps req_gen; the host starts its
     * decode there. 0 is the clip's start, which is all the bridge could do
     * before: James Bond LE seeks its film reels to where its own sound is
     * (3-39 s in), every seek restarted the reel from frame 0, and the
     * picture fell out of step with the effects and callouts by the seek.
     *
     * APPENDED WITHOUT A VERSION BUMP, on purpose. The version is an equality
     * gate on all three readers, so bumping it turns any one of them that the
     * rig failed to rebuild into no video at all. This array sits past every
     * field an older reader knows, which reads it as nothing: an older host
     * starts at 0, an older guest leaves it 0, and either way the run gets
     * exactly what it got before. */
    unsigned start_ms[PADVID_CHANNELS];
    /* PAD-2547: the game goes back in time, in two steps. ODD: the host lets
     * go of every clip it is decoding and answers per channel. Then
     * padrewind.c puts ch[] back to what it was and makes this EVEN: the host
     * decodes each channel's clip again from the frame ch[] says is on screen
     * (the slots hold frames of later) and answers again once that one is in.
     * Appended without a version bump, as above. */
    unsigned rewind_gen;                 /* padrewind.c only                  */
    unsigned rewind_ack[PADVID_CHANNELS];/* padvidhost.py only                */
};

/* The header page must actually hold the header. A negative array size is the
 * portable static assert for a -nostdlib build. */
typedef char padvid_hdr_fits[(int)(PADVID_HDR - (int)sizeof(struct padvid_shm))];

#endif
