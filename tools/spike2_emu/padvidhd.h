/* padvidhd.h - the bigger copies of the video frames in padvid.h's ring
 * (PAD-2526). Written by the rig's video host (padvidhost.py; s3vidhost.py on
 * Spike 3, PAD-2532), read by padglhost.c; the guest never sees it, and
 * padvid.h itself is unchanged by it.
 *
 * Same channels and slots as the ring: the guest names a frame by its ring
 * offset, which is a (channel, slot), and the bigger copy of that frame is in
 * the same place here. The two are filled by two decoders, so each slot says
 * which frame it holds: nat[] is what the ring's slot holds, hd[] what this
 * one does. Equal and not 0 = the same frame, show the bigger one. Anything
 * else (it is late, the clip has no bigger copy, it ended early) = show the
 * ring's own frame. 0 while a slot is being written.
 *
 * Offsets are mirrored in hdvideo.py (layout, by PADVID_SLOTS). */
#ifndef PADVIDHD_H
#define PADVIDHD_H

#include "padvid.h"

#define PADVIDHD_MAGIC      0x44485650u
#define PADVIDHD_VERSION    1u
#define PADVIDHD_MAX_W      3840u
#define PADVIDHD_MAX_H      2176u
#define PADVIDHD_SLOT_BYTES (PADVIDHD_MAX_W * PADVIDHD_MAX_H * 3u / 2u)
#define PADVIDHD_HDR        4096u
#define PADVIDHD_BYTES      ((unsigned long)PADVIDHD_HDR + \
                             (unsigned long)PADVID_CHANNELS * PADVID_SLOTS * PADVIDHD_SLOT_BYTES)

struct padvidhd_shm {
    unsigned magic, version, slot_bytes, spare;
    unsigned nat[PADVID_CHANNELS][PADVID_SLOTS];
    unsigned hd[PADVID_CHANNELS][PADVID_SLOTS];
    unsigned w[PADVID_CHANNELS][PADVID_SLOTS];
    unsigned h[PADVID_CHANNELS][PADVID_SLOTS];
};

#endif
