/* sprite.h - ready-made pictures and where to put them (PAD-2764).  While the menu moves, a
 * frame is a LIST of these instead of a redraw: the graphics chip gets each picture once and
 * only its place after that (sprites_gl.h), and where there is no graphics chip to ask the
 * processor puts the same list on the canvas (gfx_sprite). */
#ifndef CODESELECT_SPRITE_H
#define CODESELECT_SPRITE_H

#include "gfx.h"

#define SPRITES_MAX 64        /* the longest list */

struct pic {
    struct gfx g;             /* its dirty rectangle = what the graphics chip has not got yet */
    unsigned tex;             /* the chip's copy; 0 = none */
    int tw, th;
};

struct sprite {
    struct pic *p;
    float sx, sy, sw, sh;     /* the part of the picture shown */
    int x, y, w, h;           /* where, in canvas pixels */
    float alpha;
};

#endif
