/* padsaved.h - PAD-2133: SAVED PROGRESS on Jersey Jack and Pinball Brothers games.
 *
 * Stern's saved progress (PAD-1402, pad_mode_runtime.c "SAVED PROGRESS") on the makers that run the shared mode files
 * (MODES.md "Saved progress"): a blocks variable whose reset is "saved" (each player's) or "saved_all" (one for
 * everyone) keeps its value over games and power cycles, in a small store of numbers by name on the machine's own
 * persistent folder, until the operator's SAVED PROGRESS row clears it.
 *
 * THE FILE. Stern's: one line a value, `<owner> <key> <value>`; owner m (the machine's: everyone's) or p1..p8 (that
 * player slot's: these makers have no player login), key letters, digits and _ . : - (below PS_KEY_MAX), value a
 * signed decimal.  Kept whole in memory and written whole to <file>.new, synced and renamed over the file, PS_FLUSH_MS
 * after the first change (a mode can change a value every tick).  A changed value moves to the end; when the file
 * would pass PS_MAX the lines at the front, the values longest unchanged, make room.
 *
 * The host defines PS_LOG(fmt, ...) before including it (its log line).  Every function is static; one copy per
 * runtime, called from one thread at a time (the host's own lock).  Included by tools/jjp_emu/jjpmodes.c and
 * tools/padvm/padvm_pbio.c (pbmodes.h); the Spooky runtimes carry ports of it in their own languages.
 */
#ifndef PADSAVED_H
#define PADSAVED_H
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define PS_MAX       16384
#define PS_KEY_MAX   48
#define PS_OWNER_MAX 8
#define PS_FLUSH_MS  2000L

static char ps_buf[PS_MAX + 1];
static long ps_len;
static int ps_ready, ps_dirty;
static long ps_dirty_at;
static unsigned ps_gen = 1;                 /* a clear's count: ps_stamp() */
static char ps_file[600];

/* key: 1..PS_KEY_MAX-1 of letters, digits and _ . : - (Stern's sv_key_ok) */
static int ps_key_ok(const char *k)
{
    unsigned i;
    if (!k || !k[0]) return 0;
    for (i = 0; k[i]; i++) {
        char c = k[i];
        if (i >= PS_KEY_MAX - 1) return 0;
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '.'
              || c == ':' || c == '-')) return 0;
    }
    return 1;
}

/* the line [i, e) is owner's key's (Stern's sv_line_is) */
static int ps_line_is(const char *b, long i, long e, const char *owner, const char *key)
{
    long j = i;
    unsigned k;
    for (k = 0; owner[k]; k++, j++) if (j >= e || b[j] != owner[k]) return 0;
    if (j >= e || b[j++] != ' ') return 0;
    for (k = 0; key[k]; k++, j++) if (j >= e || b[j] != key[k]) return 0;
    return j < e && b[j] == ' ';
}

/* owner's key's value from the text b (n bytes) into *v: 1 when it is there (Stern's sv_get_in) */
static int ps_get_in(const char *b, long n, const char *owner, const char *key, long long *v)
{
    long i = 0;
    while (i < n) {
        long e = i, j;
        while (e < n && b[e] != '\n') e++;
        if (ps_line_is(b, i, e, owner, key)) {
            long long x = 0;
            int neg = 0, digits = 0;
            for (j = e - 1; j > i && b[j] != ' '; j--) ;
            j++;
            if (j < e && b[j] == '-') { neg = 1; j++; }
            for (; j < e && b[j] >= '0' && b[j] <= '9'; j++, digits++) x = x * 10 + (b[j] - '0');
            if (digits && j == e) { *v = neg ? -x : x; return 1; }
        }
        i = e + 1;
    }
    return 0;
}

/* the text b (n bytes, room for cap) with owner's key's line taken out and `owner key v` put at the end; the lines at
 * the front go while it would not fit.  The new length, or -1 when the one line cannot fit (Stern's sv_put_in) */
static long ps_put_in(char *b, long n, long cap, const char *owner, const char *key, long long v)
{
    char line[PS_OWNER_MAX + PS_KEY_MAX + 32];
    long i = 0, o = 0, len;
    while (i < n) {
        long e = i, k;
        while (e < n && b[e] != '\n') e++;
        if (e > i && !ps_line_is(b, i, e, owner, key)) {
            for (k = i; k < e; k++) b[o++] = b[k];
            b[o++] = '\n';
        }
        i = e + 1;
    }
    len = snprintf(line, sizeof line, "%s %s %lld\n", owner, key, v);
    if (len <= 0 || len >= (long)sizeof line || len > cap) return -1;
    if (o + len > cap) {
        long cut = 0;
        while (cut < o && o - cut + len > cap) {
            while (cut < o && b[cut] != '\n') cut++;
            cut++;
        }
        for (i = cut; i < o; i++) b[i - cut] = b[i];
        o -= cut;
    }
    for (i = 0; i < len; i++) b[o++] = line[i];
    return o;
}

/* player p's owner: m (0, everyone's), else p<n> */
static void ps_owner(int p, char *out, unsigned cap)
{
    if (p <= 0) snprintf(out, cap, "m");
    else snprintf(out, cap, "p%u", (unsigned)(p > 99 ? 99 : p));   /* players 1-8; 99 at most fits PS_OWNER_MAX */
}

/* the store's file, read once: how many values it holds (-1: none yet) */
static int ps_init(const char *path)
{
    int fd, n = 0;
    long r, i;
    if (ps_ready && !strcmp(path, ps_file)) return -2;
    snprintf(ps_file, sizeof ps_file, "%s", path);
    ps_ready = 1; ps_len = 0; ps_dirty = 0;
    fd = open(path, O_RDONLY);
    if (fd < 0) { PS_LOG("saved progress: nothing saved yet (%s)", path); return -1; }
    r = read(fd, ps_buf, PS_MAX);
    close(fd);
    ps_len = r > 0 ? r : 0;
    if (ps_len && ps_buf[ps_len - 1] != '\n') {          /* a torn last line: dropped */
        while (ps_len && ps_buf[ps_len - 1] != '\n') ps_len--;
    }
    for (i = 0; i < ps_len; i++) if (ps_buf[i] == '\n') n++;
    ps_buf[ps_len] = 0;
    PS_LOG("saved progress: %d values read from %s", n, path);
    return n;
}

static void ps_flush(const char *why)
{
    char tmp[620], dir[600], *s;
    int fd, ok, n = 0;
    long i;
    ps_dirty = 0;
    if (!ps_ready) return;
    snprintf(dir, sizeof dir, "%s", ps_file);
    if ((s = strrchr(dir, '/'))) { *s = 0; mkdir(dir, 0755); }
    snprintf(tmp, sizeof tmp, "%s.new", ps_file);
    unlink(tmp);
    fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    ok = fd >= 0 && (ps_len == 0 || write(fd, ps_buf, (size_t)ps_len) == ps_len);
    if (fd >= 0) { fsync(fd); ok = close(fd) == 0 && ok; }
    if (!(ok && rename(tmp, ps_file) == 0)) {
        PS_LOG("saved progress: FAIL - %s cannot be written (%s); the changes are lost at power-off", ps_file, strerror(errno));
        return;
    }
    if (s && (fd = open(dir, O_RDONLY)) >= 0) { fsync(fd); close(fd); }
    for (i = 0; i < ps_len; i++) if (ps_buf[i] == '\n') n++;
    PS_LOG("saved progress: written (%d values, %s)", n, why);
}

/* player p's (0: everyone's) value of key, or dflt */
static long long ps_get(const char *key, int p, long long dflt)
{
    char o[PS_OWNER_MAX];
    long long v;
    if (!ps_ready || !ps_key_ok(key)) return dflt;
    ps_owner(p, o, sizeof o);
    return ps_get_in(ps_buf, ps_len, o, key, &v) ? v : dflt;
}

/* player p's (0: everyone's) key is v from now: written PS_FLUSH_MS after the first change */
static void ps_put(const char *key, int p, long long v, long now)
{
    char o[PS_OWNER_MAX];
    long long was;
    long n;
    if (!ps_ready || !ps_key_ok(key)) return;
    ps_owner(p, o, sizeof o);
    if (ps_get_in(ps_buf, ps_len, o, key, &was) && was == v) return;
    n = ps_put_in(ps_buf, ps_len, PS_MAX, o, key, v);
    if (n < 0) return;
    ps_len = n; ps_buf[ps_len] = 0;
    if (!ps_dirty) { ps_dirty = 1; ps_dirty_at = now; }
}

/* every value gone (the SAVED PROGRESS row read Clear), written at once */
static void ps_clear(const char *why)
{
    ps_len = 0; ps_buf[0] = 0;
    ps_gen++;
    ps_flush(why);
}

/* a clear's count: a mode reads its values again when it changes */
static unsigned ps_stamp(void) { return ps_gen; }

/* each tick: the file written once a change is PS_FLUSH_MS old */
static void ps_tick(long now)
{
    if (ps_dirty && now - ps_dirty_at >= PS_FLUSH_MS) ps_flush("changed");
}
#endif
