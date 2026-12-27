/* PAD-2488: quiet hours on Pinball Brothers: between two times of day the game plays no louder than a night volume, with
 * its knocker and shaker off.  Included by padvm_pbio.c before pbgate.h.
 *
 * Volume: the game works a level out for each SDL_mixer channel from its own volume setting (0-31 on a dB curve, Alien's
 * 0-62 straight) and gives it to Mix_Volume / Mix_VolumeMusic.  pq_vol / pq_vmus stand between pbsounds.h's hooks and the
 * mixer: what the game asked for is kept, and the mixer gets that times the night's share, so our own sounds and every
 * duck go down with it.  The game's setting is only read, never written.
 * Coils: the board's fire commands of the two drivers are taken back (game_out, fast_out); Predator's shaker is a motor
 * on an expansion board, whose run line is made its brake line.
 *
 * padmodes.cfg: quiet_hours <start> <end> <volume, -1 half> <the volume's place, hex> <unit> <1 straight, 0 dB>
 *               <knocker coil> <shaker coil> <motor table, hex> <shaker motor>    (times in minutes, -1 / 0: none) */
#include <math.h>
#include <time.h>
#define PQ_EVERY 0.5
static struct {
    int have, row;                         /* the QUIET HOURS row; 0 Off (the default), 1 On */
    int start, end, vol;
    unsigned long at, mot;                 /* the places as the cfg has them */
    int unit, straight, coil[2], motor;
    volatile uint8_t *cur;                 /* the game's own volume */
    uint8_t *pin;                          /* the shaker motor's place in the game's table: its board and number */
    volatile int on;
    double g;                              /* the night's share of the game's level, 1 none taken */
    int want[64], music;                   /* what the game asked for, -1 not known yet */
    volatile int held[2];                  /* pulses taken back tonight: knocker, shaker */
    int said[2], cur_was, exp;             /* exp: the expansion board the game last picked */
    double next;
    int noclock, told;
} QH = {.vol = -1, .unit = 1, .coil = {-1, -1}, .motor = -1, .g = 1, .exp = -1};
static const char *pq_what[2] = {"knocker", "shaker"};

static int (*pq_rvol)(int, int);
static int (*pq_rmus)(int);
static int pq_find(void)
{
    if (!pq_rvol) *(void **)&pq_rvol = dlsym(RTLD_NEXT, "Mix_Volume");
    if (!pq_rmus) *(void **)&pq_rmus = dlsym(RTLD_NEXT, "Mix_VolumeMusic");
    return pq_rvol && pq_rmus;
}

static int pq_scale(int v) { return v <= 0 ? 0 : (int)((v > 128 ? 128 : v) * QH.g + 0.5); }

/* Mix_Volume and Mix_VolumeMusic, for pbsounds.h's hooks */
static int pq_vol(int ch, int vol)
{
    if (!pq_find()) return 0;
    if (!QH.on || ch >= 64) return pq_rvol(ch, vol);
    if (ch < 0) {                                                 /* every channel */
        if (vol < 0) return QH.want[0] >= 0 ? QH.want[0] : pq_rvol(ch, vol);
        for (int c = 0; c < 64; c++) QH.want[c] = vol;
        return pq_rvol(ch, pq_scale(vol));
    }
    int was = QH.want[ch] >= 0 ? QH.want[ch] : pq_rvol(ch, -1);
    if (vol >= 0) { QH.want[ch] = vol; pq_rvol(ch, pq_scale(vol)); }
    return was;
}

static int pq_vmus(int vol)
{
    if (!pq_find()) return 0;
    if (!QH.on) return pq_rmus(vol);
    int was = QH.music >= 0 ? QH.music : pq_rmus(-1);
    if (vol >= 0) { QH.music = vol; pq_rmus(pq_scale(vol)); }
    return was;
}

/* every level again: the share changed (fresh), or a channel came up louder than the night lets it (one the game made
 * since, which starts at full) */
static void pq_apply(int fresh)
{
    static int (*fading)(int);
    if (!fading) *(void **)&fading = dlsym(RTLD_DEFAULT, "Mix_FadingChannel");
    if (!pq_find()) return;
    for (int c = 0; c < 64; c++) {
        int real = pq_rvol(c, -1);
        if (QH.want[c] < 0) QH.want[c] = real;
        else if (!fresh && real > pq_scale(QH.want[c]) && !(fading && fading(c))) QH.want[c] = real;
        else if (!fresh) continue;
        pq_rvol(c, pq_scale(QH.want[c]));
    }
    int real = pq_rmus(-1);
    if (QH.music < 0 || (!fresh && real > pq_scale(QH.music))) QH.music = real;
    else if (!fresh) return;
    pq_rmus(pq_scale(QH.music));
}

/* the game's level at volume v: its own curve (audio_write_sdl_volume), or straight */
static double pq_level(double v)
{
    if (v <= 0) return 0;
    if (QH.straight) return v;
    double db = 38 + 3.467 * ((v < 5 ? v : 5) - 1);
    if (v > 5) db += 1.733 * ((v < 25 ? v : 25) - 5);
    if (v > 25) db += 0.867 * (v - 25);
    return pow(10, db * 0.035);
}

static double pq_now(void) { return QH.cur ? *QH.cur / (double)(QH.unit > 0 ? QH.unit : 1) : -1; }

static double pq_night(double now)                               /* the volume tonight: never louder than now */
{
    double n = QH.vol < 0 ? now / 2 : QH.vol;
    return n < now ? n : now;
}

/* is it between the two times; -1 the clock was never set */
static int pq_inside(int *hh, int *mm)
{
    time_t t = time(NULL);
    struct tm tm;
    localtime_r(&t, &tm);
    *hh = tm.tm_hour; *mm = tm.tm_min;
    if (tm.tm_year + 1900 < 2024) return -1;
    int m = tm.tm_hour * 60 + tm.tm_min;
    if (QH.start == QH.end) return 0;
    return QH.start < QH.end ? m >= QH.start && m < QH.end : m >= QH.start || m < QH.end;
}

static void pq_cfg(const char *v)
{
    QH.have = sscanf(v, "%d %d %d %lx %d %d %d %d %lx %d", &QH.start, &QH.end, &QH.vol, &QH.at, &QH.unit, &QH.straight,
                     &QH.coil[0], &QH.coil[1], &QH.mot, &QH.motor) == 10;
}

static void pq_arm(uintptr_t bias)                               /* the game is the one the places are for */
{
    if (!QH.have) return;
    if (QH.at) QH.cur = (volatile uint8_t *)(QH.at + bias);
    if (QH.mot && QH.motor >= 0) QH.pin = (uint8_t *)(QH.mot + bias) + 24 * QH.motor;
    char v[16] = "half";
    if (QH.vol >= 0) snprintf(v, sizeof v, "%d", QH.vol);
    say("quiet hours: the row is %s, %02d:%02d to %02d:%02d, volume %s", QH.row ? "On" : "Off", QH.start / 60, QH.start % 60,
        QH.end / 60, QH.end % 60, v);
}

static const char *pq_coils(void)
{
    int k = QH.coil[0] >= 0, s = QH.coil[1] >= 0 || QH.pin;
    return k && s ? "knocker and shaker off" : k ? "knocker off" : s ? "shaker off" : "no knocker or shaker in this game";
}

static void pq_tick(void)
{
    if (!QH.have) return;
    double now = now_s();
    for (int i = 0; i < 2; i++)
        if (QH.held[i] && !QH.said[i]) { QH.said[i] = 1; say("quiet hours: %s not fired", pq_what[i]); }
    if (now < QH.next) return;
    QH.next = now + PQ_EVERY;
    int hh, mm, in = pq_inside(&hh, &mm);
    if (in < 0) {
        if (!QH.noclock) { QH.noclock = 1; say("quiet hours: this machine's clock was never set: not quiet"); }
        in = 0;
    }
    int want = QH.row && in;
    double cur = pq_now();
    if (want != QH.on) {
        if (want) {
            for (int c = 0; c < 64; c++) QH.want[c] = -1;
            QH.music = -1;
            QH.held[0] = QH.held[1] = QH.said[0] = QH.said[1] = 0;
            QH.g = cur > 0 ? pq_level(pq_night(cur)) / pq_level(cur) : 1;
            QH.cur_was = QH.cur ? *QH.cur : -1;
            pq_apply(1);
            QH.on = 1;
            if (cur >= 0) say("quiet hours: on (%02d:%02d, volume %g -> %g, %s)", hh, mm, cur, pq_night(cur), pq_coils());
            else say("quiet hours: on (%02d:%02d, this game's volume was not found, %s)", hh, mm, pq_coils());
        } else {
            QH.g = 1;
            pq_apply(1);
            QH.on = 0;
            char n[64] = " nothing";
            if (QH.held[0] || QH.held[1]) {
                int k = 0;
                for (int i = 0; i < 2; i++)
                    if (QH.held[i]) k += snprintf(n + k, sizeof n - (size_t)k, " %s %d", pq_what[i], QH.held[i]);
            }
            say("quiet hours: off (%02d:%02d, volume %g, not fired:%s)", hh, mm, cur, n);
        }
        return;
    }
    if (!QH.on) return;
    if (QH.cur && *QH.cur != QH.cur_was) {                        /* the operator turned the volume */
        QH.cur_was = *QH.cur;
        QH.g = cur > 0 ? pq_level(pq_night(cur)) / pq_level(cur) : 1;
        pq_apply(1);
        say("quiet hours: volume %g -> %g", cur, pq_night(cur));
    } else pq_apply(0);
}

/* the game, or a mode, asks for coil d: 1 = the board must not get it (wr_mx held) */
static int pq_take(int d)
{
    if (!QH.on || d < 0) return 0;
    for (int i = 0; i < 2; i++)
        if (d == QH.coil[i]) { QH.held[i]++; return 1; }
    return 0;
}

/* a FAST line to an expansion board, *s* its L bytes: "EA:48" picks the board, "MF:06,FFFF" runs its motor, and
 * "MB:06,FFFF" brakes it, as the game itself stops one */
static void pq_exp(char *s, size_t L)
{
    unsigned a, m;
    char t[12];
    if (L < 5 || L >= sizeof t || s[2] != ':') return;
    memcpy(t, s, L);
    t[L] = 0;
    if (t[0] == 'E' && t[1] == 'A') { if (sscanf(t + 3, "%x", &a) == 1) QH.exp = (int)a; return; }
    if (strchr(t + 3, ',') != strrchr(t + 3, ',')) return;      /* three fields: the wake-up at the start */
    if (!QH.on || !QH.pin || t[0] != 'M' || (t[1] != 'F' && t[1] != 'R') || sscanf(t + 3, "%x,%x", &m, &a) != 2) return;
    uint8_t *board = *(uint8_t **)QH.pin;
    if (!board || (int)m != QH.pin[0x10] || (*(int *)(board + 0x14) & 0xff) != (QH.exp & 0xff)) return;
    s[1] = 'B';
    QH.held[1]++;
}
