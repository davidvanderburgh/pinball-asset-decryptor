/* s1_names_banner.h - PAD-2736: the name of the player whose turn starts, over the game's picture on its way to the panel
 * (s1_names.h says whose). Big letters where it fits, a band at the top, or at the bottom on a card whose captions are at
 * the top. Included by padvm_s1.c after vm_words.h. */
static int hear_banner(const void *buf, uint8_t *out, unsigned n, int top)
{
    static uint8_t ban[VMD_W * VMD_H];
    char who[HEAR_NAME];
    int p = hear_ban, k, tall, y0;
    if (!p || hear_game != feed_l_games) return 0;
    memcpy(who, hear_s.name[p - 1], sizeof who);
    k = r_width(who, 2) <= VMD_W - 4 ? 2 : 1;
    for (int len = (int)sizeof who - 1; len > 0 && r_width(who, 1) > VMD_W - 2; len--) who[len] = 0;
    tall = 7 * k + 3;
    y0 = top ? 0 : VMD_H - tall;
    r_box(ban, y0, y0 + tall, 0);
    r_words(ban, who, (VMD_W - r_width(who, k)) / 2, y0 + 1, k, 15);
    if ((const void *)out != buf) memcpy(out, buf, n);
    for (int i = y0 * VMD_W; i < (y0 + tall) * VMD_W; i++)
        for (int b = 0; b < 4; b++) {
            uint8_t *at = &out[b * 512 + (i >> 3)], bit = (uint8_t)(0x80 >> (i & 7));
            *at = (uint8_t)(ban[i] >> b & 1 ? *at | bit : *at & ~bit);
        }
    return 1;
}
