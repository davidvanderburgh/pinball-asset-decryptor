/* ---- quiet hours (PAD-2488) ----------------------------------------------------
 * title.cfg `quiet_hours = off | on | HH:MM HH:MM [volume]` (MODES.md "Quiet hours"): between the two times the game
 * plays no louder than that volume, with its knocker and shaker off.  mkjjpmodes.py parse_quiet reads the same line.
 *
 * The volume: the game's sound thread sets its master mixer's gain every frame to (volume / 50)^4, volume being Master
 * Volume plus the game's own "volume effect" (GNR 3.03, read live).  Allegro's calls are resolved by name like
 * al_flip_display, so ours sees that gain go by and passes on a smaller one.  No setting is written.  With headphones in
 * the cabinet's jack, or on Bluetooth, the game plays at their own volume instead: that is left alone.
 *
 * The coils: a jump at the start of Coil::coil_pulse, coil_duty, coil_latch and coil_dual_duty, written in the
 * constructor before the game runs a line, asks qh_drop first.  A call that switches a coil off always goes through. */

#define QH_HELP "Lower volume at night, no knocker or shaker. Off by default."     /* mkjjpmodes.py QUIET_ROW, word for word */
#define QH_COILS 6
static int qh_on, qh_start = 22 * 60, qh_end = 8 * 60;
static double qh_vol = -1;                         /* < 0: half of what the machine is set to */
static volatile int qh_quiet;                      /* now, inside the hours */
static volatile double qh_cap;
static struct { void *coil; int shaker; volatile unsigned n; unsigned said; } qh_coil[QH_COILS];
static int qh_ncoil, qh_hooked;
static void *volatile qh_mixer;                    /* the mixer the game plays into its voice */
static volatile float qh_asked;                    /* the gain the game last asked for on it */
static unsigned char *qh_master, *qh_jack;
static int (*qh_bt)(void);

static int qh_time(const char **s)
{
    while (**s == ' ' || **s == '\t') (*s)++;
    int h = 0, m = 0, n = 0;
    while (n < 2 && isdigit((unsigned char)**s)) { h = h * 10 + *(*s)++ - '0'; n++; }
    if (!n || *(*s)++ != ':') return -1;
    for (n = 0; n < 2 && isdigit((unsigned char)**s); n++) m = m * 10 + *(*s)++ - '0';
    if (n != 2 || h > 23 || m > 59 || (**s && **s != ' ' && **s != '\t')) return -1;
    return h * 60 + m;
}
/* 1 = used, 0 = not a line we know */
static int qh_parse(const char *v)
{
    while (*v == ' ' || *v == '\t') v++;
    if (!strcasecmp(v, "off") || !strcasecmp(v, "no") || !*v) { qh_on = 0; return 1; }
    if (!strcasecmp(v, "on") || !strcasecmp(v, "yes")) { qh_on = 1; qh_start = 22 * 60; qh_end = 8 * 60; qh_vol = -1; return 1; }
    int a = qh_time(&v), b = a < 0 ? -1 : qh_time(&v);
    if (b < 0) return 0;
    while (*v == ' ' || *v == '\t') v++;
    double vol = -1;
    if (*v) {
        char *e; vol = strtod(v, &e);
        while (*e == ' ' || *e == '\t') e++;
        if (e == v || *e || !(vol >= 0) || vol > 100) return 0;
    }
    qh_on = 1; qh_start = a; qh_end = b; qh_vol = vol;
    return 1;
}
static void qh_cfg(const char *v)
{
    if (!qh_parse(v)) lg("title.cfg: quiet_hours = %s: want off, on, or two times and a volume, 22:00 08:00 13 (ignored)", v);
}
static void qh_rows(void)
{
    if (qh_on) cc_declare("", "quiet | Quiet Hours | Off, On | Off | " QH_HELP);
}
static int qh_row(void) { int found; long long v = cc_value("", "quiet", &found); return qh_on && found && v == 1; }

/* the same start and end: never */
static int qh_inside(int now) { return qh_start <= qh_end ? now >= qh_start && now < qh_end : now >= qh_start || now < qh_end; }

/* ---- the volume */
static int qh_phones(void)                         /* the game is playing at a headphone volume, not at Master Volume */
{
    if (qh_jack && (qh_jack[0x50] ^ (qh_jack[0x24] >> 1 & 1))) return 1;
    return qh_bt && (qh_bt() & 255);
}
static int qh_setting(void) { return qh_master && cc_get_fn ? (int)cc_get_fn(qh_master) : 0; }
static int qh_max(void)
{
    long long m = 0;
    if (qh_master) memcpy(&m, qh_master + 0x68, 8);
    return m >= 5 && m <= 1000 ? (int)m : 50;
}
bool al_attach_mixer_to_voice(void *mixer, void *voice)
{
    static bool (*real)(void *, void *);
    if (!real) real = (bool (*)(void *, void *))dlsym(RTLD_NEXT, "al_attach_mixer_to_voice");
    bool ok = real && real(mixer, voice);
    if (ok && !qh_mixer) qh_mixer = mixer;
    return ok;
}
/* jjpmodes.c's al_set_mixer_gain asks this last */
static float qh_gain(void *mixer, float gain)
{
    if (!mixer || mixer != qh_mixer) return gain;
    qh_asked = gain;
    if (qh_quiet && !qh_phones()) {
        double r = qh_cap / qh_max(), lim = r * r * r * r;
        if (gain > lim) gain = (float)lim;
    }
    return gain;
}

/* ---- the coils */
static void (*qh_pulse)(void *, unsigned);
static void (*qh_duty)(void *, unsigned, unsigned, unsigned char);
static void (*qh_latch)(void *);
static void (*qh_dual)(void *, unsigned, unsigned, unsigned char, unsigned, unsigned, unsigned char);
static int qh_drop(void *c)
{
    if (!qh_quiet) return 0;
    for (int i = 0; i < qh_ncoil; i++) if (qh_coil[i].coil == c) { __sync_fetch_and_add(&qh_coil[i].n, 1); return 1; }
    return 0;
}
static void qh_on_pulse(void *c, unsigned ms) { if (!ms || !qh_drop(c)) qh_pulse(c, ms); }
static void qh_on_duty(void *c, unsigned ms, unsigned pat, unsigned char steps) { if (!pat || !steps || !qh_drop(c)) qh_duty(c, ms, pat, steps); }
static void qh_on_latch(void *c) { if (!qh_drop(c)) qh_latch(c); }
static void qh_on_dual(void *c, unsigned a, unsigned b, unsigned char s, unsigned d, unsigned e, unsigned char t)
{ if (!qh_drop(c)) qh_dual(c, a, b, s, d, e, t); }

/* how long the instruction at p is, of the few a function starts with that run the same anywhere; 0 = another one */
static int qh_insn(const unsigned char *p)
{
    int o = (p[0] & 0xf0) == 0x40;                                           /* a REX byte */
    unsigned char c = p[o], m = p[o + 1];
    if ((c & 0xf8) == 0x50) return o + 1;                                    /* push */
    if ((c == 0x89 || c == 0x8b || c == 0x85 || c == 0x31) && m >= 0xc0) return o + 2;   /* mov, test, xor between registers */
    if (c == 0x8b && (m & 0xc0) == 0x40 && (m & 7) != 4) return o + 3;       /* mov reg, disp8(reg) */
    if (c == 0x83 && m == 0xec) return o + 3;                                /* sub rsp, imm8 */
    return 0;
}
static unsigned char *qh_jmp(unsigned char *p, const void *to)               /* jmp *0(%rip); no register is used */
{
    static const unsigned char j[6] = { 0xff, 0x25, 0, 0, 0, 0 };
    memcpy(p, j, 6); uint64_t v = (uintptr_t)to; memcpy(p + 6, &v, 8);
    return p + 14;
}
static int qh_hook(const char *name, void *ours, void *real)
{
    unsigned char *f = sym(name);
    if (!f || ((uintptr_t)f & 7)) return 0;
    int o = f[0] == 0xf3 && f[1] == 0x0f && f[2] == 0x1e && f[3] == 0xfa ? 4 : 0, n = o, k;
    while (n < 5) { if (!(k = qh_insn(f + n))) return 0; n += k; }
    unsigned char *s = cc_stub((uintptr_t)f, 48);
    if (!s) return 0;
    memcpy(s + 16, f + o, (size_t)(n - o));                                  /* the game's own start, then on into it */
    qh_jmp(s + 16 + n - o, f + n);
    qh_jmp(s, ours);
    void *t = s + 16; memcpy(real, &t, sizeof t);
    unsigned char b[8]; int32_t rel = (int32_t)(s - (f + 5));
    memcpy(b, f, 8); b[0] = 0xe9; memcpy(b + 1, &rel, 4);
    return cc_poke(f, b, 8);
}
/* in the constructor: the coils' functions, when title.cfg asks for quiet hours */
static void qh_early(const char *dir)
{
    char path[512], line[400];
    snprintf(path, sizeof path, "%.480s/title.cfg", dir);
    FILE *f = fopen(path, "r");
    if (!f) return;
    int want = 0;
    while (fgets(line, sizeof line, f)) {
        char *p = line + strspn(line, " \t"), *e;
        if (strncmp(p, "quiet_hours", 11)) continue;
        p += 11; p += strspn(p, " \t");
        if (*p++ != '=') continue;
        if ((e = strpbrk(p, "#\r\n"))) *e = 0;
        for (e = p + strlen(p); e > p && (e[-1] == ' ' || e[-1] == '\t'); ) *--e = 0;
        want = qh_parse(p) && qh_on;
    }
    fclose(f);
    qh_on = 0;                                                               /* the loader reads the line again */
    if (!want) return;
    static const char *const names[4] = { "coil_knocker", "coil_knocker_1", "coil_knocker_2", "coil_motor_shaker" };
    for (int i = 0; i < 4; i++) {
        void *c = sym(names[i]);
        if (c) { qh_coil[qh_ncoil].coil = c; qh_coil[qh_ncoil++].shaker = i == 3; }
    }
    if (!qh_ncoil) { lg("quiet hours: this game names no knocker or shaker"); return; }
    qh_hooked = qh_hook("_ZN4Coil10coil_pulseEj", (void *)qh_on_pulse, &qh_pulse)
              + qh_hook("_ZN4Coil9coil_dutyEjjh", (void *)qh_on_duty, &qh_duty)
              + qh_hook("_ZN4Coil10coil_latchEv", (void *)qh_on_latch, &qh_latch)
              + qh_hook("_ZN4Coil14coil_dual_dutyEjjhjjh", (void *)qh_on_dual, &qh_dual);
    lg("quiet hours: the knocker and shaker can be held (%d coils, %d of 4 calls)", qh_ncoil, qh_hooked);
}

/* ---- the clock: once a second, on a thread of its own */
static void *qh_thread(void *arg)
{
    (void)arg;
    int said_row = -1, said_clock = 0, was_now = -1;
    const char *coils = !qh_hooked ? "" : qh_ncoil && !qh_coil[0].shaker ? ", knocker and shaker off" : ", shaker off";
    qh_master = sym("master_volume"); qh_jack = sym("dswitch_headphone_jack_sense");
    qh_bt = (int (*)(void))sym("_Z38pi_bt_get_last_known_connection_statusv");
    for (;; sleep(1)) {
        int row = qh_row();
        if (row != said_row) {
            char vol[24] = "half"; if (qh_vol >= 0) snprintf(vol, sizeof vol, "%g", qh_vol);
            lg("quiet hours: the row is %s, %02d:%02d to %02d:%02d, volume %s", row ? "On" : "Off", qh_start / 60, qh_start % 60,
               qh_end / 60, qh_end % 60, vol);
            said_row = row;
        }
        time_t t = time(NULL); struct tm tm; localtime_r(&t, &tm);
        int set = tm.tm_year + 1900 >= 2024, now = tm.tm_hour * 60 + tm.tm_min, in = row && set && qh_inside(now);
        if (row && !set && !said_clock) { said_clock = 1; lg("quiet hours: this machine's clock is not set: never quiet"); }
        int v = qh_setting();
        double cap = qh_vol >= 0 ? qh_vol : v / 2.0;
        if (cap > v) cap = v;
        if (in && !qh_quiet) {
            for (int i = 0; i < qh_ncoil; i++) qh_coil[i].n = qh_coil[i].said = 0;
            qh_cap = cap; was_now = v; __sync_synchronize(); qh_quiet = 1;
            lg("quiet hours: on (%02d:%02d, volume %d -> %g%s)%s", tm.tm_hour, tm.tm_min, v, cap, coils,
               qh_mixer ? "" : " - the game's mixer was never seen: the volume stays");
        } else if (in) {
            if (v != was_now) lg("quiet hours: volume %d -> %g", v, cap);
            was_now = v; qh_cap = cap;
            for (int i = 0; i < qh_ncoil; i++) if (qh_coil[i].n && !qh_coil[i].said) {
                qh_coil[i].said = 1; lg("quiet hours: %s not fired", qh_coil[i].shaker ? "shaker" : "knocker");
            }
        } else if (qh_quiet) {
            qh_quiet = 0;
            unsigned k = 0, s = 0;
            for (int i = 0; i < qh_ncoil; i++) { if (qh_coil[i].shaker) s += qh_coil[i].n; else k += qh_coil[i].n; }
            char what[64] = "nothing";
            if (k && s) snprintf(what, sizeof what, "knocker %u, shaker %u", k, s);
            else if (k || s) snprintf(what, sizeof what, "%s %u", k ? "knocker" : "shaker", k ? k : s);
            lg("quiet hours: off (%02d:%02d, volume %d, not fired: %s)", tm.tm_hour, tm.tm_min, v, what);
        }
    }
    return NULL;
}
static void qh_go(void)                            /* the rows are up (or this game has no menu of ours: then never) */
{
    static int gone; pthread_t t;
    if (qh_on && !gone && (gone = 1) && pthread_create(&t, NULL, qh_thread, NULL) == 0) pthread_detach(t);
}
