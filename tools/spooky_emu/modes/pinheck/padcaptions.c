/* padcaptions.c - PAD-2489: a callout's words on the DMD while it plays, included by padheck.c.
 *
 * Every call of the game's link_send goes through pad_link_send (padsounds.c), which hands the name of the sound
 * played to cap_sent.  A name with words is put on two free text lines, page by page, until the sound is over.
 *
 * The section ("PHT1", pinheck.py pack_captions) sits after the sounds, before the modes' code.  The pages are cut
 * and wrapped by the build, so there is nothing to work out here:
 *   u32 magic, size; u32 n; struct cap_ent ent[n], by name;
 *   a sound's pages, one after the other: u8 end_ms[2] (from the sound's start), u8 steps, steps times
 *   (u8 ms[2], how many of the page's letters are said by then), line 1, 0, line 2, 0; no steps: the page whole
 */
struct cap_ent { u8 key[3], pages; u32 at; };       /* at: from the section's start */
typedef char cap_run_fits[sizeof(struct cap_run) <= 0x40 ? 1 : -1];
typedef char cap_ent_is_8[sizeof(struct cap_ent) == 8 ? 1 : -1];

static const struct cap_ent *cap_find(volatile const u8 *p)
{
    const u32 *s = (const u32 *)cap_section();
    const struct cap_ent *e;
    u32 want = (u32)(p[0] & 0x7F) << 16 | (u32)(p[1] & 0x7F) << 8 | (p[2] & 0x7F), have;
    int lo = 0, hi, mid;
    if (D.magic != DATA_MAGIC || D.off || s[0] != CAP_MAGIC || !want)
        return 0;
    e = (const struct cap_ent *)(s + 3);
    for (hi = (int)s[2] - 1; lo <= hi;) {
        mid = (lo + hi) / 2;
        have = (u32)e[mid].key[0] << 16 | (u32)e[mid].key[1] << 8 | e[mid].key[2];
        if (have == want)
            return e + mid;
        if (have < want)
            lo = mid + 1;
        else
            hi = mid - 1;
    }
    return 0;
}

static void cap_start(const struct cap_ent *e)
{
    char b[8];
    put_name(b, e->key);
    log3(-1, "caption ", 0, 0, b);
    CAP.page = (const u8 *)cap_section() + e->at;
    CAP.pages = e->pages;
    CAP.at = GAME_millis;
    CAP.sent = 0;
    CAP.shown = 0;
    CAP.next = 0;
}

/* the game sends the sound at p: played now, or (queued) after the one that plays */
static void cap_sent(volatile const u8 *p, int queued)
{
    const struct cap_ent *e;
    if (R.magic != RUN_MAGIC || R.own_snd)
        return;
    e = cap_find(p);
    if (!e)
        return;                             /* an effect: the words of the callout under it stay */
    if (queued && CAP.pages)
        CAP.next = e;
    else
        cap_start(e);
}

static int cap_busy(void)
{
    return CAP.pages != 0;
}

/* the first of two lines no panel uses, -1 when there is none */
static int cap_place(void)
{
#ifdef TEXT_ABI_AMH
    return R.sel_n ? -1 : 0;                /* the panel's own lines: draw() waits for the words */
#else
    static const u8 at[3] = {6, 1, 3};     /* the screen's edge cuts line 0 */
    u32 used = BK.magic == BLK_MAGIC ? BK.xmask : 0;
    int k;
    if (R.drawn_lines)
        for (k = R.drawn_lines - 1; k <= R.drawn_lines || k <= R.drawn_to; k++)
            used |= 1u << k;
    for (k = 0; k < 3; k++)
        if (!(used & (3u << at[k])))
            return at[k];
    return -1;
#endif
}

/* a whole line of the words: on Jetsons' display chip a letter stays till another is written over it (packet 6, which
 * text_line_clear sends, is the line's colour there), so the rest of the line is written too */
static void cap_line(int line, const char *s, int n)
{
#ifdef TEXT_ABI_AMH
    centred(line, s, n);
#else
    char b[33];
    int k, at = (32 - n) / 2;
    for (k = 0; k < 32; k++)
        b[k] = k >= at && k < at + n ? s[k - at] : ' ';
    b[32] = 0;
    GAME_text_str(GAME_this, 0, 0, line, b, 255);
#endif
}

/* the words off the lines they were on; a panel on them comes back at once */
static void cap_wipe(void)
{
    int k = CAP.line - 1;
    if (k < 0)
        return;
    CAP.line = 0;
#ifdef TEXT_ABI_AMH
    if (R.sel_n)
        return;
#endif
    cap_line(k, "", 0);
    cap_line(k + 1, "", 0);
#ifndef TEXT_ABI_AMH
    if (!R.drawn_lines)
        GAME_text_show(GAME_this, 3, 0);
#endif
    R.drawn_ms = GAME_millis - 1000;
    R.drawn_key = ~R.drawn_key;
}

/* PAD-2578: how many of the page's letters are said by now, 255 with no times */
static int cap_said(const u8 *p, u32 now)
{
    int k, n = 0;
    if (!p[2])
        return 255;
    for (k = 0; k < p[2]; k++)
        if (now - CAP.at >= (u32)(p[3 + 3 * k] | p[4 + 3 * k] << 8))
            n = p[5 + 3 * k];
    return n;
}

static void cap_tick(u32 now)
{
    char b[TEXT_MAX + 1];
    const u8 *p = CAP.page;
    const char *l;
    int line, k, n, i, said;
    if (!CAP.pages) {
        cap_wipe();
        return;
    }
    while (now - CAP.at >= (u32)(p[0] | p[1] << 8)) {     /* this page is over */
        for (p += 3 + 3 * p[2], k = 0; k < 2; p++)
            k += !*p;
        CAP.page = p;
        CAP.sent = 0;
        if (!--CAP.pages) {
            if (CAP.next) {
                cap_start(CAP.next);
                return;
            }
            log3(-1, "caption over", 0, 0, 0);
            cap_wipe();
            return;
        }
    }
    line = cap_place();
    said = cap_said(p, now);
    if (line + 1 == CAP.line && CAP.sent && now - CAP.sent < 1000 && said == CAP.shown)
        return;
    if (line + 1 != CAP.line || !said)      /* before the first word of all there is nothing to show */
        cap_wipe();
    if (!said)
        return;
    if (line < 0)
        return;
#ifndef TEXT_ABI_AMH
    GAME_text_show(GAME_this, 3, 1);
#endif
    CAP.shown = (u8)said;
    for (l = (const char *)p + 3 + 3 * p[2], k = 0; k < 2; k++, l += n + 1) {
        n = len_of(l, TEXT_MAX);
        for (i = 0; i < n; i++)             /* the words to come are blanks, so none moves */
            b[i] = i < said ? l[i] : ' ';
        b[n] = 0;
        said = said == 255 ? 255 : said > n ? said - n : 0;
#ifndef TEXT_ABI_AMH
        if (!CAP.line)
            text_line_clear(line + k);      /* the line's colour, once: the game's videos set their own */
#endif
        cap_line(line + k, b, n);
    }
    CAP.line = (u8)(line + 1);
    CAP.sent = now ? now : 1;
}
