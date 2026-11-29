/* vm_dots.h - the dots renderer (PAD-1676): a video mode's draw list on a 128 x 32 dot-matrix panel.
 *
 * The plan's section 4, "Dot-matrix screens": the panel shows a 4:1 band of the stage, 1360 x 340 from the
 * document's stage.dots.band_top. Each dot is the average of its 2 x 2 samples in linear light (a sample every
 * 5.3125 stage px), then quantised to the panel's levels: 16 a channel on a colour panel ("dots", the coloured
 * dots), or 16 shades of one dot colour on a mono one. Pictures are sampled from their 1/8 copies (the dots pack,
 * texel_scale 8: core/video_mode/dots.py makes them, the same bytes for the app and the machine). Words are not
 * shrunk: each run of words (vm_wordrun) is drawn with the 3 x 5 dot font at a whole number of samples a font
 * pixel, centred on the run's own anchor, its outline as the font grown by one sample.
 *
 * One renderer: the machine's runtime (CGC, Spike 1 dot-matrix titles) and the app's dots preview (vm_wasm.c) run
 * this same C, so the two show the same dots by construction. No floats, no malloc, no stdio (the engine's rules). */
#ifndef VM_DOTS_H
#define VM_DOTS_H

#include "vm_engine.h"

#define VMD_W 128
#define VMD_H 32
#define VMD_SS 2                      /* samples a dot, each way */
#define VMD_SW (VMD_W * VMD_SS)
#define VMD_SH (VMD_H * VMD_SS)
#define VMD_TEXEL_SHIFT 3             /* a picture's texel is 8 of its source px */
#define VMD_BAND_H 340
#define VMD_MAX_PICS 1100             /* picture atlases from 0, font atlases from 1000 (never drawn: words are runs) */

typedef struct {
    const uint8_t *px;                /* premultiplied RGBA, rows top down; NULL = this atlas is not in the set */
    int32_t w, h;                     /* in texels: the source picture's size / 8, rounded up */
} vm_dots_pic;

enum { VMD_COLOUR = 0, VMD_MONO = 1 };
typedef struct {
    int32_t band_top;                 /* stage px: the top of the 1360 x 340 band the panel shows */
    int32_t panel;                    /* VMD_COLOUR or VMD_MONO */
    uint32_t mono_rgb;                /* a mono panel's dot colour, 0xRRGGBB */
    int16_t band_phase[VM_MAX_PHASES];/* a phase's own band top (phases[].dots_band_top), -1: the stage's */
} vm_dots_cfg;

/* a config with the stage's band for every phase */
void vm_dots_cfg_init(vm_dots_cfg *c, int32_t band_top, int32_t panel, uint32_t mono_rgb);
/* the band top the panel shows for the engine's current phase */
int32_t vm_dots_band(const vm_engine *e, const vm_dots_cfg *c);

/* Draw the engine's current list (and its word runs) into out: 128 x 32 dots, RGB, rows top down. pics[atlas] for
 * atlas < npics. Returns the quads drawn. */
int32_t vm_dots_render(const vm_engine *e, const vm_dots_pic *pics, int32_t npics, const vm_dots_cfg *cfg,
                       uint8_t out[VMD_W * VMD_H * 3]);

#endif
