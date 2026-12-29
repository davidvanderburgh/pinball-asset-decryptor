/* s1_captions.h - a callout's words on a Stern Spike 1 game's display while it plays (PAD-2489).
 *
 * Included by padrules_s1.h; S1_CAPTIONS is how many recordings have words (0 = title.cfg asks for none) and S1_CAP the
 * table, by where each recording starts in the card's image.bin (plugins/stern/spike1_captions.py writes both).
 *
 * The game's sound scripts start a recording by asking where it is in the flash (sys_flash_memory_decode_location_pdi,
 * called from sscr_execute_op_play); s1grow turns that one call into pad_decode_pdi. The second argument points into
 * the sound channel, and the byte after it is 1 while the recording plays. The words go on the picture as it is sent to
 * the panel, two lines at a time on black, and never into the game's own buffers. With `due`, when each word is said (ms;
 * 0: not known), a word shows as it is said and the lines turn as the first word of the next two is (PAD-2578).
 */
#ifndef S1_CAPTIONS_H
#define S1_CAPTIONS_H

#if S1_CAPTIONS
#define CAP_QUIET 150                   /* ms: the callout is over once its channel is quiet this long */
#define CAP_WAIT 600                    /* ms the channel may take to begin */
#define CAP_LINES 48
#define CAP_LETTER 60                   /* ms a letter, for a recording of unknown length */

extern uint32_t g_decode_pdi(uint64_t off, uint8_t *dev, uint64_t *out) __asm__("_Z36sys_flash_memory_decode_location_pdiyRhRy");

static volatile int cap_ask;                             /* the sound thread's: the recording that starts, -1 = one with no words */
static const volatile uint8_t *volatile cap_chan;
static volatile unsigned cap_seq;
static unsigned cap_done;                                /* the display thread's */
static int cap_now = -1, cap_begun, cap_nlines, cap_shown;       /* cap_shown: the letters of the words to show */
static int64_t cap_t0, cap_heard;
static struct { uint16_t at, len; } cap_ln[CAP_LINES];

static int cap_find(uint64_t off)
{
    int lo = 0, hi = S1_CAPTIONS - 1;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (S1_CAP[mid].off == off) return mid;
        if (S1_CAP[mid].off < off) lo = mid + 1; else hi = mid - 1;
    }
    return -1;
}

/* on the game's sound thread, its lock held: only remember what starts */
uint32_t pad_decode_pdi(uint64_t off, uint8_t *dev, uint64_t *out)
{
    int k;
#if S1_FEED_INITIALS && S1_INI_SWAPS
    off = ini_swap(off);                                 /* PAD-2695: the initials page's own sounds */
#endif
    k = cap_find(off);
    if (k >= 0 || dev == cap_chan) { cap_ask = k; cap_chan = dev; cap_seq = cap_seq + 1; }
    return g_decode_pdi(off, dev, out);
}

/* the words in lines the panel is wide enough for */
static void cap_wrap(const char *s)
{
    const char *from = s;
    for (cap_nlines = 0; cap_nlines < CAP_LINES; cap_nlines++) {
        int n = 0, brk = 0, w = 0;
        while (*s == ' ') s++;
        if (!*s) return;
        for (;; n++) {
            if (!s[n]) { brk = n; break; }
            if (s[n] == ' ') brk = n;
            w += r_glyph(s[n])->w + 1;
            if (w - 1 > VMD_W - 2) { if (!brk) brk = n; break; }
        }
        cap_ln[cap_nlines].at = (uint16_t)(s - from);
        cap_ln[cap_nlines].len = (uint16_t)brk;
        s += brk;
    }
}

/* the letters its words said `gone` ms in end at */
static int cap_said(const char *s, const uint16_t *due, uint32_t gone)
{
    int at = 0, end = 0;
    for (; s[at] && *due <= gone; due++) {
        while (s[at] && s[at] != ' ') at++;
        end = at;
        while (s[at] == ' ') at++;
    }
    return end;
}

/* the first line of the page to show now, -1 = no words */
static int cap_tick(void)
{
    int64_t now = now_ms();
    uint32_t ms, gone, all = 0, upto = 0;
    if (cap_done != cap_seq) {
        cap_done = cap_seq;
        cap_now = cap_ask;
        cap_t0 = cap_heard = now;
        cap_begun = 0;
        if (cap_now >= 0) {
            cap_wrap(S1_CAP[cap_now].words);
            if (PG.captions) SAY("%s: captions: %.150s", S1_SLUG, S1_CAP[cap_now].words);
        }
    }
    if (cap_now < 0) return -1;
    if (cap_chan[1]) { cap_heard = now; cap_begun = 1; }
    ms = S1_CAP[cap_now].ms;
    gone = (uint32_t)(now - cap_t0);
    if (now - cap_heard > (cap_begun ? CAP_QUIET : CAP_WAIT) || (ms && gone > ms + CAP_WAIT)) { cap_now = -1; return -1; }
    cap_shown = 1 << 20;
    if (S1_CAP[cap_now].due) {
        int i = 0;
        cap_shown = cap_said(S1_CAP[cap_now].words, S1_CAP[cap_now].due, gone);
        while (i + 2 < cap_nlines && cap_shown > cap_ln[i + 2].at) i += 2;
        return cap_shown ? i : -1;                       /* nothing said yet: no empty box */
    }
    for (int i = 0; i < cap_nlines; i++) all += cap_ln[i].len;
    if (!ms) ms = all * CAP_LETTER;
    for (int i = 0; i < cap_nlines; i += 2) {
        upto += cap_ln[i].len + (i + 1 < cap_nlines ? cap_ln[i + 1].len : 0u);
        if (gone * all < ms * upto || i + 2 >= cap_nlines) return i;
    }
    return -1;
}

/* the words over the packed picture *out*: 1 when there are some */
static int s1r_caption(const void *buf, uint8_t *out, unsigned n)
{
    static uint8_t sh[VMD_W * VMD_H];
    char t[VMD_W / 2 + 1];
    int at = cap_tick(), rows, y0;
    if (at < 0 || !PG.captions) return 0;
    rows = at + 1 < cap_nlines ? 2 : 1;
    y0 = PG.cap_top ? 0 : VMD_H - 8 * rows - 1;
    r_box(sh, y0, y0 + 8 * rows + 1, 0);
    for (int r = 0; r < rows; r++) {
        int len = cap_ln[at + r].len, x, show = cap_shown - cap_ln[at + r].at;
        if (len > (int)sizeof t - 1) len = sizeof t - 1;
        memcpy(t, S1_CAP[cap_now].words + cap_ln[at + r].at, (unsigned)len);
        t[len] = 0;
        x = (VMD_W - r_width(t, 1)) / 2;                 /* the whole line's place, so no word moves as others come */
        if (show <= 0) break;
        if (show < len) t[show] = 0;
        r_words(sh, t, x, y0 + 1 + 8 * r, 1, 15);
    }
    memcpy(out, buf, n);
    for (int i = y0 * VMD_W; i < (y0 + 8 * rows + 1) * VMD_W; i++)
        for (int p = 0; p < 4; p++) {
            uint8_t *b = &out[p * 512 + (i >> 3)], bit = (uint8_t)(0x80 >> (i & 7));
            *b = (uint8_t)(sh[i] >> p & 1 ? *b | bit : *b & ~bit);
        }
    return 1;
}
#else
static int s1r_caption(const void *buf, uint8_t *out, unsigned n) { (void)buf; (void)out; (void)n; return 0; }
#endif

#endif
