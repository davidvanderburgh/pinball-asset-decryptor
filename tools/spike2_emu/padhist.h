/* padhist.h - the last minute of the game's screen, small (PAD-2723).
 *
 * padglhost.c writes <dump>/padhist while the rewind keeps snapshots, one
 * picture every PADHIST_EVERY ms of the time the player played. playfield.py
 * reads it (the numbers are written out there too) and plays the pictures
 * backwards when the game is rewound.
 *
 * The file: struct padhist, then PADHIST_CAP pictures of w * h * 3 bytes, RGB,
 * top row first. Picture i (0 = the first ever) is in place i % PADHIST_CAP.
 *
 * A REWIND takes the game's clock back, so pictures stamped later than the
 * clock are of a time that no longer happened: head goes down to the last one
 * that did, and cut_from / cut_to / cut_n say which were dropped. They stay in
 * the file until the new time writes over them, oldest first, two a second,
 * which is what lets a rewind already done still be shown. */
#ifndef PADHIST_H
#define PADHIST_H

#define PADHIST_MAGIC 0x54534850u        /* 'PHST' little-endian */
#define PADHIST_VER   1u
#define PADHIST_CAP   128
#define PADHIST_EVERY 500
#define PADHIST_WIDE  240

struct padhist {
    unsigned magic, version;
    unsigned w, h, cap;
    volatile unsigned head;              /* pictures so far; written last       */
    volatile unsigned cut_from, cut_to;  /* the last rewind: head before, after */
    volatile unsigned cut_n;             /* rewinds seen; written last          */
    unsigned pad[7];
    double stamp[PADHIST_CAP];           /* the play clock, ms, by place        */
};

#endif
