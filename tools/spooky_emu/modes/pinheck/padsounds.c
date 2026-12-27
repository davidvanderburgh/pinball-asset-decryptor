/* padsounds.c - PAD-2134: music modes and sounds on the pinHeck games, included by padheck.c.
 *
 * The game's sounds are files on the card the sound board plays by name (SFX/_F<f>/<f><c0><c1>.wav); the game
 * CPU sends the board the name in a link packet.  The build points every call of the game's link_send at
 * pad_link_send below, which swaps the name in the packet for the one sounds.cfg gives before the game's own
 * link_send sends it: the Write adds those files to the card under free names.  The music mode the person
 * picked (title.cfg's musicmode) is baked in by the build, as are the loudness levels (in the files), so the
 * section holds only what plays in place of what.
 *
 * The section ("PHS1", pinheck.py pack_sounds) sits after the levels, before the blocks:
 *   u32 magic, size; u8 n_ent, n_shot, mode, pad;
 *   struct snd_ent ent[n_ent];      a game sound and what plays in its place, in turn, at random or by weight
 *   struct snd_shot shot[n_shot];   a switch hit that plays a file
 */
#define SND_MAGIC 0x31534850u   /* "PHS1" */
#define SND_PLAYS 24            /* files one game sound can turn through (pinheck.py SND_PLAYS) */

enum { SND_TURN, SND_RANDOM, SND_JUKEBOX };

struct snd_ent {
    u8 key[3], kind, n, pad;
    u8 w[SND_PLAYS];            /* the jukebox's weights (3 Common, 2 Normal, 1 Rare) */
    u8 name[SND_PLAYS][3];
};
struct snd_shot { u8 sw, name[3]; };
struct snd_sec { u32 magic, size; u8 n_ent, n_shot, mode, pad; };
typedef char snd_ent_is_102[sizeof(struct snd_ent) == 102 ? 1 : -1];

static const struct snd_sec *snd(void)
{
    u32 at = after_data() + (levels() ? sizeof(struct pad_levels) : 0);
    const struct snd_sec *s = (const struct snd_sec *)at;
    return D.magic == DATA_MAGIC && s->magic == SND_MAGIC ? s : 0;
}

static const struct snd_ent *snd_ent(const struct snd_sec *s, int i)
{
    return (const struct snd_ent *)((const u8 *)(s + 1) + i * sizeof(struct snd_ent));
}

static const struct snd_shot *snd_shot(const struct snd_sec *s, int i)
{
    return (const struct snd_shot *)((const u8 *)snd_ent(s, s->n_ent) + i * sizeof(struct snd_shot));
}

static u32 snd_rand(void)
{
    if (!R.snd.rng)
        R.snd.rng = GAME_millis * 2654435761u + 1;
    R.snd.rng ^= R.snd.rng << 13;
    R.snd.rng ^= R.snd.rng >> 17;
    R.snd.rng ^= R.snd.rng << 5;
    return R.snd.rng;
}

static int snd_recent(int k)
{
    int j;
    for (j = 0; j < SND_RECENT; j++)
        if (R.snd.recent[j] == k + 1)
            return 1;
    return 0;
}

/* the jukebox: a song by weight, none of the last five again (fewer when it has fewer songs) */
static int snd_song(const struct snd_ent *e)
{
    u32 total = 0, r;
    int k, avoid = 1;
    for (k = 0; k < e->n; k++)
        if (!snd_recent(k))
            total += e->w[k];
    if (!total) {
        avoid = 0;
        for (k = 0; k < e->n; k++)
            total += e->w[k];
    }
    if (!total)
        return 0;
    r = snd_rand() % total;
    for (k = 0; k < e->n; k++) {
        if (avoid && snd_recent(k))
            continue;
        if (r < e->w[k])
            break;
        r -= e->w[k];
    }
    if (k >= e->n)
        k = e->n - 1;
    for (r = SND_RECENT - 1; r > 0; r--)
        R.snd.recent[r] = R.snd.recent[r - 1];
    R.snd.recent[0] = (u8)(k + 1);
    return k;
}

static char *put_name(char *p, const u8 *n)
{
    int j;
    for (j = 0; j < 3; j++)
        *p++ = (char)(n[j] & 0x7F);
    *p = 0;
    return p;
}

/* the name at p (3 bytes, bit 7 the game's flags) for the one sounds.cfg plays in its place */
static void snd_swap(volatile u8 *p)
{
    const struct snd_sec *s = snd();
    int i, j, k;
    char b[40], *q;
    if (!s || R.magic != RUN_MAGIC)
        return;
    for (i = 0; i < s->n_ent && i < SND_ENTS; i++) {
        const struct snd_ent *e = snd_ent(s, i);
        if ((p[0] & 0x7F) != e->key[0] || (p[1] & 0x7F) != e->key[1] || (p[2] & 0x7F) != e->key[2] || !e->n)
            continue;
        if (e->kind == SND_JUKEBOX)
            k = snd_song(e);
        else if (e->kind == SND_RANDOM && e->n > 1) {
            k = (int)(snd_rand() % (u32)(e->n - 1));     /* never the same twice in a row */
            if (k >= R.snd.last[i])
                k++;
        } else
            k = R.snd.turn[i] % e->n;
        R.snd.turn[i] = (u8)((k + 1) % e->n);
        R.snd.last[i] = (u8)k;
        if (e->name[k][0] == e->key[0] && e->name[k][1] == e->key[1] && e->name[k][2] == e->key[2])
            return;                                     /* its own turn */
        for (j = 0; j < 3; j++)
            p[j] = (u8)((e->name[k][j] & 0x7F) | (p[j] & 0x80));
        q = put_name(put_str(b, "sounds: ", 8), e->key);
        put_name(put_str(q, " plays ", 7), e->name[k]);
        log3(-1, b, 0, 0, 0);
        return;
    }
}

/* PAD-2367: a running mode has the game's sounds off (a packet with no name only empties the queue: that goes) */
static int snd_quiet(volatile const u8 *p)
{
    int i;
    if (D.magic != DATA_MAGIC || R.magic != RUN_MAGIC || R.own_snd || !R.live ||
        !((p[0] | p[1] | p[2]) & 0x7F))
        return 0;
    for (i = 0; i < D.count; i++)
        if (R.m[i].running && (R.quiet & (1u << i)))
            return 1;
    return 0;
}

/* the game's link_send, every call of it (the build re-points them): a sound's name swapped first */
void pad_link_send(void *self, int cmd)
{
    if ((cmd == 1 || cmd == 8) && snd_quiet(GAME_data_out + 1))
        return;
    if (cmd == 1 || cmd == 8 || cmd == 0x0D)            /* play, queue, pan: the name in bytes 1..3 */
        snd_swap(GAME_data_out + 1);
    else if (cmd == 9)                                  /* music by name: bytes 0..2 */
        snd_swap(GAME_data_out);
    if (cmd == 1 || cmd == 8 || cmd == 0x0D)
        cap_sent(GAME_data_out + 1, cmd == 8);          /* PAD-2489: a callout's words */
    GAME_link_send(self, cmd);
}

/* the shots: a hit on a switch plays its file while a ball is in play */
static void snd_tick(void)
{
    const struct snd_sec *s = snd();
    int k, b, i;
    char t[40];
    if (!s)
        return;
    if (!R.snd.seen) {
        R.snd.seen = 1;
        for (k = 0; k < 8; k++)
            R.snd.prev[k] = GAME_switch_ram[k];
        log3(-1, "sounds: music mode ", 1, s->mode, 0);
        return;
    }
    for (k = 0; k < 8; k++) {
        u8 cur = GAME_switch_ram[k], rose = cur & ~R.snd.prev[k];
        R.snd.prev[k] = cur;
        if (!rose || !GAME_ball || GAME_tilt)
            continue;
        for (b = 0; b < 8; b++) {
            if (!(rose & (1 << b)))
                continue;
            for (i = 0; i < s->n_shot; i++) {
                const struct snd_shot *h = snd_shot(s, i);
                if (h->sw != k * 8 + b)
                    continue;
                put_name(put_str(t, "sounds: a shot plays ", 24), h->name);
                log3(-1, t, 0, 0, 0);
                own_sfx((const char *)h->name);
            }
        }
    }
}
