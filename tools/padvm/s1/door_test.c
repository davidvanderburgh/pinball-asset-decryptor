/* PAD-1677 Spike 1 door test (tools/padvm/s1grow.py; docs/plans/video_mode_other_makers.md, Spike 1): a box drawn into the game's foreground display buffer every time it shows its buffers */
extern void show_pdi(unsigned fg, unsigned bg) __asm__("_Z28sys_display_show_buffers_pdijj");
extern void fill_block(unsigned buf, int x, int y, int w, int h, unsigned char c) __asm__("_Z29sys_display_fill_buffer_blockjiiiih");

static unsigned frames;

void pad_show_buffers(unsigned fg, unsigned bg)
{
    frames++;
    fill_block(fg, 4, 4, 48, 14, 15);                 /* a bright box, top left */
    fill_block(fg, 8 + (frames / 4) % 64, 22, 6, 6, 9); /* and a block that moves: our code runs every frame */
    show_pdi(fg, bg);
}
