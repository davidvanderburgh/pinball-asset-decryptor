/* padagent: Insider Connected on the machine, with no Stern server (PAD-2091).
 *
 * Stands in for Stern's conagent. The game (its netgame part) listens on the abstract unix socket
 * "\0/usr/local/spike/agent.uds" and talks libagent protocol 6 to whatever connects; conagent relays its requests to
 * Stern over HTTPS and hands the JSON replies back. padagent answers them from a store on the card's data partition
 * instead: logins (the Home Team roster and any scanned Insider QR code), the players' progression (property lists,
 * D&D's saved characters), PAD's own achievement list and the achievements each player earned.
 * docs/plans/pad2091_offline_insider.md has the protocol.
 *
 *   padagent [-c CFGDIR] [-s STOREDIR] [-l LOG] [-u SOCKETNAME] [-d CACHEDIR] [-1] [-v]
 *
 * CFGDIR (default: the program's own folder) holds padinsider.cfg ("user <uuid> <initials> <name>" lines, the Home
 * Team; "model" and "title", the game's own codes), icons/ and achievements/<title>.json (the descriptor list). STOREDIR (default /dump/pad_insider) is the machine's.
 * -u names another abstract socket than the game's (tests); -d another cache folder (tests); -1 serves one connection and exits (tests); -v logs
 * every frame in and out. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#define MAGIC 0x4D506143u
#define FRAME_MAX 0x40000u
#define PROTO 6

enum { T_ACK = 1, T_NACK, T_RESET, T_VERSION, T_HEARTBEAT, T_CFG_SECURITY, T_CFG_NETWORK, T_CFG_TITLE, T_CFG_DIAG,
       T_CFG_ACCEPT, T_CFG_DENY, T_COMMS_ENABLE, T_COMMS_DISABLE, T_COMMS_REJECT, T_SYSTEM_STATUS, T_REGISTER,
       T_SET_UUID, T_PING, T_PING_RESULT, T_SERVER_RESPONSE = 22, T_PLAYER_AUTH = 23, T_ACH_QUERY = 28,
       T_FILE_REQUEST = 33, T_FILE_STATUS = 34,
       T_TIME_QUERY = 39, T_TIME = 40, T_POST = 41, T_GET = 42 };
enum { K_REGISTER = 1, K_AUTH = 2, K_ACH = 7, K_POST = 8, K_GET = 9 };

static const char *cfgdir = ".", *storedir = "/dump/pad_insider", *logpath = "/dump/log/connectivity/padagent.log";
static int one_shot;
static const char *sockname = "/usr/local/spike/agent.uds";
static char title[64] = "unknown", model[64] = "", machine_uuid[40] = "";
static long long session_no;
static char game_code[16];             /* the game's own title code ("POK"), learned from its reports */
static char card_code[16];             /* the same from the card's padinsider.cfg, known before any report (PAD-2839) */

/* ---------- log ---------- */
static void lg(const char *fmt, ...)
{
    FILE *f;
    struct stat st;
    if (stat(logpath, &st) == 0 && st.st_size > (1 << 20)) {
        char old[300];
        snprintf(old, sizeof old, "%s.bak", logpath);
        rename(logpath, old);
    }
    f = fopen(logpath, "a");
    if (!f) f = stderr;
    time_t t = time(NULL);
    struct tm tm;
    localtime_r(&t, &tm);
    fprintf(f, "%04d-%02d-%02d %02d:%02d:%02d ", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday, tm.tm_hour, tm.tm_min,
            tm.tm_sec);
    va_list ap;
    va_start(ap, fmt);
    vfprintf(f, fmt, ap);
    va_end(ap);
    fputc('\n', f);
    if (f != stderr) fclose(f);
}

/* ---------- growable buffer ---------- */
typedef struct { char *p; size_t n, cap; } buf;
static void b_need(buf *b, size_t more)
{
    if (b->n + more + 1 > b->cap) {
        size_t c = b->cap ? b->cap : 256;
        while (c < b->n + more + 1) c *= 2;
        b->p = realloc(b->p, c);
        if (!b->p) { lg("out of memory"); exit(1); }
        b->cap = c;
    }
}
static void b_put(buf *b, const void *d, size_t n) { b_need(b, n); memcpy(b->p + b->n, d, n); b->n += n; b->p[b->n] = 0; }
static void b_str(buf *b, const char *s) { b_put(b, s, strlen(s)); }
static void b_fmt(buf *b, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(NULL, 0, fmt, ap);
    va_end(ap);
    b_need(b, (size_t)n);
    va_start(ap, fmt);
    vsnprintf(b->p + b->n, (size_t)n + 1, fmt, ap);
    va_end(ap);
    b->n += (size_t)n;
}
static void b_u8(buf *b, unsigned v) { unsigned char c = (unsigned char)v; b_put(b, &c, 1); }
static void b_u16(buf *b, unsigned v) { unsigned char c[2] = { v & 255, (v >> 8) & 255 }; b_put(b, c, 2); }
static void b_u32(buf *b, uint32_t v) { unsigned char c[4]; for (int i = 0; i < 4; i++) c[i] = (v >> (8 * i)) & 255; b_put(b, c, 4); }
static void b_u64(buf *b, uint64_t v) { b_u32(b, (uint32_t)v); b_u32(b, (uint32_t)(v >> 32)); }
static void b_wstr(buf *b, const char *s, size_t n) { b_u32(b, (uint32_t)n); b_put(b, s, n); }
/* a JSON string literal of s */
static void b_jstr(buf *b, const char *s)
{
    b_str(b, "\"");
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') b_fmt(b, "\\%c", c);
        else if (c < 0x20) b_fmt(b, "\\u%04x", c);
        else b_put(b, &c, 1);
    }
    b_str(b, "\"");
}

/* ---------- reading a message body ---------- */
typedef struct { const unsigned char *p; size_t n, i; int bad; } rd;
static int r_have(rd *r, size_t k) { if (r->i + k > r->n) { r->bad = 1; return 0; } return 1; }
static unsigned r_u8(rd *r) { return r_have(r, 1) ? r->p[r->i++] : 0; }
static uint32_t r_u32(rd *r)
{
    if (!r_have(r, 4)) return 0;
    uint32_t v = r->p[r->i] | r->p[r->i + 1] << 8 | r->p[r->i + 2] << 16 | (uint32_t)r->p[r->i + 3] << 24;
    r->i += 4;
    return v;
}
static uint64_t r_u64(rd *r) { uint64_t lo = r_u32(r); return lo | (uint64_t)r_u32(r) << 32; }
/* a str field: a pointer into the body and its length */
static const char *r_str(rd *r, size_t *len)
{
    size_t n = r_u32(r);
    if (!r_have(r, n)) { *len = 0; return ""; }
    const char *s = (const char *)r->p + r->i;
    r->i += n;
    *len = n;
    return s;
}
static void uuid_text(const unsigned char *u, char *out)
{
    sprintf(out, "%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x", u[0], u[1], u[2], u[3], u[4],
            u[5], u[6], u[7], u[8], u[9], u[10], u[11], u[12], u[13], u[14], u[15]);
}

/* ---------- a small JSON reader: spans of raw text ---------- */
static const char *j_ws(const char *s, const char *e) { while (s < e && (*s == ' ' || *s == '\t' || *s == '\n' || *s == '\r')) s++; return s; }
/* the end of the value starting at s */
static const char *j_skip(const char *s, const char *e)
{
    s = j_ws(s, e);
    if (s >= e) return e;
    if (*s == '"') {
        for (s++; s < e; s++) {
            if (*s == '\\') s++;
            else if (*s == '"') return s + 1;
        }
        return e;
    }
    if (*s == '{' || *s == '[') {
        int depth = 0;
        for (; s < e; s++) {
            if (*s == '"') { s = j_skip(s, e) - 1; continue; }
            if (*s == '{' || *s == '[') depth++;
            else if ((*s == '}' || *s == ']') && --depth == 0) return s + 1;
        }
        return e;
    }
    while (s < e && *s != ',' && *s != '}' && *s != ']' && *s != ' ' && *s != '\n' && *s != '\r' && *s != '\t') s++;
    return s;
}
/* the value of member `key` of the object [s, e), or NULL */
static const char *j_get(const char *s, const char *e, const char *key, const char **ve)
{
    size_t kl = strlen(key);
    s = j_ws(s, e);
    if (s >= e || *s != '{') return NULL;
    s++;
    for (;;) {
        s = j_ws(s, e);
        if (s >= e || *s == '}') return NULL;
        if (*s != '"') return NULL;
        const char *k = s + 1, *ke = j_skip(s, e) - 1;
        s = j_ws(ke + 1, e);
        if (s >= e || *s != ':') return NULL;
        const char *v = j_ws(s + 1, e), *vend = j_skip(v, e);
        if ((size_t)(ke - k) == kl && memcmp(k, key, kl) == 0) { *ve = vend; return v; }
        s = j_ws(vend, e);
        if (s < e && *s == ',') s++;
    }
}
/* a string or number member as text into out (no unescaping beyond plain text) */
static int j_text(const char *s, const char *e, const char *key, char *out, size_t cap)
{
    const char *ve, *v = j_get(s, e, key, &ve);
    if (!v) return 0;
    if (*v == '"') { v++; if (ve > v) ve--; }
    size_t n = (size_t)(ve - v);
    if (n >= cap) n = cap - 1;
    memcpy(out, v, n);
    out[n] = 0;
    return 1;
}

/* ---------- the store ---------- */
static void mkdirs(const char *path)
{
    char tmp[512];
    snprintf(tmp, sizeof tmp, "%s", path);
    for (char *p = tmp + 1; *p; p++)
        if (*p == '/') { *p = 0; mkdir(tmp, 0755); *p = '/'; }
    mkdir(tmp, 0755);
}
/* only [A-Za-z0-9_-.] names reach the file system */
static int safe_name(const char *s)
{
    if (!*s || strlen(s) > 120 || s[0] == '.') return 0;
    for (; *s; s++)
        if (!((*s >= 'a' && *s <= 'z') || (*s >= 'A' && *s <= 'Z') || (*s >= '0' && *s <= '9') || *s == '-' ||
              *s == '_' || *s == '.')) return 0;
    return 1;
}
static void spath(char *out, size_t cap, const char *kind, const char *name, const char *ext)
{
    snprintf(out, cap, "%s/%s/%s/%s%s", storedir, title, kind, name, ext);
}
static int put_file(const char *path, const char *d, size_t n)
{
    char dir[512], tmp[520];
    snprintf(dir, sizeof dir, "%s", path);
    char *sl = strrchr(dir, '/');
    if (sl) { *sl = 0; mkdirs(dir); }
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) { lg("cannot write %s: %s", tmp, strerror(errno)); return 0; }
    size_t w = 0;
    while (w < n) {
        ssize_t k = write(fd, d + w, n - w);
        if (k <= 0) { close(fd); unlink(tmp); lg("cannot write %s: %s", tmp, strerror(errno)); return 0; }
        w += (size_t)k;
    }
    fsync(fd);
    close(fd);
    if (rename(tmp, path) != 0) { lg("cannot rename %s: %s", tmp, strerror(errno)); return 0; }
    return 1;
}
static char *get_file(const char *path, size_t *n)
{
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    buf b = { 0 };
    char chunk[4096];
    size_t k;
    while ((k = fread(chunk, 1, sizeof chunk, f)) > 0) b_put(&b, chunk, k);
    fclose(f);
    if (!b.p) b_str(&b, "");
    *n = b.n;
    return b.p;
}

/* ---------- players ---------- */
typedef struct { char uuid[40], initials[8], name[40]; } user;
static user users[32];
static int nusers;
/* game_model.number in the machine status. The game compares its first characters with a short list of Stern
 * model codes built into the shared framework (X8, X9, 06, 0A, 0B ...) and stays offline on anything else, so
 * the TITLE model ("UNUSED" on an unregistered machine) can't be used. A "model <code>" line overrides it. */
static char status_model[16] = "X8";
static void load_users(void)
{
    char path[512], line[256];
    nusers = 0;
    snprintf(path, sizeof path, "%s/padinsider.cfg", cfgdir);
    FILE *f = fopen(path, "r");
    if (!f) return;
    while (fgets(line, sizeof line, f) && nusers < 32) {
        user u = { 0 };
        int off = 0;
        char code[16];
        line[strcspn(line, "\r\n")] = 0;
        if (sscanf(line, "model %15s", code) == 1) {
            snprintf(status_model, sizeof status_model, "%s", code);
            continue;
        }
        if (sscanf(line, "title %15s", code) == 1) {
            if (safe_name(code)) snprintf(card_code, sizeof card_code, "%s", code);
            continue;
        }
        if (sscanf(line, "user %39s %7s %n", u.uuid, u.initials, &off) >= 2 && off > 0) {
            snprintf(u.name, sizeof u.name, "%s", line + off);
            users[nusers++] = u;
        }
    }
    fclose(f);
}
static const user *find_user(const char *uuid)
{
    for (int i = 0; i < nusers; i++)
        if (strcasecmp(users[i].uuid, uuid) == 0) return &users[i];
    return NULL;
}
/* the Home Team: the store's (changed on the machine) or else the card's roster */
static void team_json(buf *b)
{
    char path[512];
    size_t n;
    snprintf(path, sizeof path, "%s/%s/team.json", storedir, title);
    char *t = get_file(path, &n);
    if (t && n && t[0] == '[') { b_put(b, t, n); free(t); return; }
    free(t);
    b_str(b, "[");
    for (int i = 0; i < nusers; i++) { if (i) b_str(b, ","); b_jstr(b, users[i].uuid); }
    b_str(b, "]");
}

/* ---------- the link ---------- */
typedef struct qm { struct qm *next; buf body; unsigned type; } qm;
static int sock = -1;
static int verbose;                 /* -v: every frame in and out goes to the log */
static qm *txq;
static unsigned tx_id = 1, rx_expect = 1, rx_last;
static int waiting;               /* the head went out and waits for its ACK */
/* the settings the game still has to send: security (bit 1) and title (bit 3). Network (bit 2) is accepted when it
 * comes but never waited for: a Spike 3 game with no network up never sends it, and offline it changes nothing */
#define NEED_START 0x0A
static unsigned need = NEED_START;

static int send_all(const void *d, size_t n)
{
    const char *p = d;
    while (n) {
        ssize_t k = send(sock, p, n, MSG_NOSIGNAL);
        if (k <= 0) { if (k < 0 && errno == EINTR) continue; return 0; }
        p += k;
        n -= (size_t)k;
    }
    return 1;
}
static int send_frame(unsigned type, unsigned id, const buf *body)
{
    buf h = { 0 };
    b_u32(&h, MAGIC);
    b_u32(&h, body ? (uint32_t)body->n : 0);
    b_u8(&h, type);
    b_u8(&h, id);
    if (verbose) lg("-> type %u id %u, %u bytes", type, id, body ? (unsigned)body->n : 0u);
    int ok = send_all(h.p, h.n) && (!body || !body->n || send_all(body->p, body->n));
    free(h.p);
    return ok;
}
static void kick(void)
{
    if (!waiting && txq) { send_frame(txq->type, tx_id, &txq->body); waiting = 1; }
}
static void queue(unsigned type, buf body)
{
    qm *m = calloc(1, sizeof *m), **t = &txq;
    m->type = type;
    m->body = body;
    while (*t) t = &(*t)->next;
    *t = m;
    kick();
}
static void reply(unsigned kind, uint64_t req, unsigned http, const char *endpoint, size_t elen, const buf *json)
{
    buf b = { 0 };
    b_u64(&b, req);
    b_u32(&b, http);
    b_u16(&b, kind);
    b_u8(&b, json && json->n ? 1 : 0);
    b_u8(&b, 0);
    b_wstr(&b, endpoint, elen);
    b_wstr(&b, json ? json->p : "", json ? json->n : 0);
    queue(T_SERVER_RESPONSE, b);
}

/* ---------- the replies ---------- */
static void machine_status(unsigned kind)
{
    buf j = { 0 }, b = { 0 };
    b_str(&j, "{\"success\":true,\"authorized\":true,\"message\":\"\",\"stern_cdn_url\":\"\",\"stern_cdn_auth_key\":\"\","
              "\"stern_media_url\":\"\",\"stern_media_auth_key\":\"\",\"machine\":{\"uid\":");
    b_jstr(&j, machine_uuid);
    b_str(&j, ",\"game_model\":{\"number\":");
    b_jstr(&j, status_model);
    b_str(&j, "},\"location\":{},\"registered_to\":\"PAD\",\"claimed\":true,\"enabled\":true,\"online\":true,"
              "\"archived\":false,\"is_at_verified_location\":false,\"enable_cloudwatch_logging\":false,\"team\":");
    team_json(&j);
    b_str(&j, "},\"team\":");
    team_json(&j);
    b_str(&j, ",\"feature_settings\":{\"display_all_access\":false,\"display_message_of_the_day\":false,"
              "\"report_player_stats\":true}}");
    b_u32(&b, kind);
    b_u32(&b, 0x2F);
    b_wstr(&b, j.p, j.n);
    free(j.p);
    queue(T_SYSTEM_STATUS, b);
}

static void earned_list(buf *j, const char *uuid)
{
    char path[512];
    size_t n;
    spath(path, sizeof path, "achievements", uuid, ".txt");
    char *t = get_file(path, &n);
    b_str(j, "[");
    int first = 1;
    for (char *line = t ? strtok(t, "\n") : NULL; line; line = strtok(NULL, "\n")) {
        char *code = strchr(line, ' ');                 /* "<key> <code>", or a bare key */
        if (code) *code++ = 0;
        if (!*line) continue;
        b_str(j, first ? "" : ",");
        first = 0;
        b_str(j, "{\"achievement_key\":");
        b_jstr(j, line);
        if (code && *code) { b_str(j, ",\"code\":"); b_jstr(j, code); }
        b_str(j, ",\"available\":true,\"completed\":true,\"verified\":true,\"progress\":0,\"progress_verified\":0}");
    }
    b_str(j, "]");
    free(t);
}

/* PAD-2091: no picture of the player exists, and an empty avatar_url leaves Spike 3 games (Pokemon) showing a
 * loading spinner for the player for good. A link to this machine's own loopback, where nothing answers, fails at
 * once, and the game then shows its own default avatar, on or off the internet. */
#define NO_AVATAR_URL "http://127.0.0.1:9/pad-no-avatar.png"
#define NO_AVATAR_SHA "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

static void player_auth(const unsigned char *u16)
{
    char uuid[40], hash[16], ini[8], name[40], path[512];
    uuid_text(u16, uuid);
    const user *u = find_user(uuid);
    int k = 0;
    for (const char *s = uuid; *s && k < 12; s++) if (*s != '-') hash[k++] = *s;
    hash[k] = 0;
    if (u) { snprintf(ini, sizeof ini, "%s", u->initials); snprintf(name, sizeof name, "%s", u->name); }
    else { snprintf(ini, sizeof ini, "%.3s", hash); for (char *c = ini; *c; c++) if (*c >= 'a') *c -= 32; snprintf(name, sizeof name, "Player %s", ini); }
    buf j = { 0 };
    b_str(&j, "{\"success\":true,\"authorized\":true,\"code\":0,\"descriptor_version\":\"1\",\"user\":{\"first_name\":");
    b_jstr(&j, name);
    b_str(&j, ",\"username\":");
    b_jstr(&j, name);
    b_str(&j, ",\"profile\":{\"user_uuid\":");
    b_jstr(&j, uuid);
    b_str(&j, ",\"initials\":");
    b_jstr(&j, ini);
    b_str(&j, ",\"account_hash\":");
    b_jstr(&j, hash);
    b_str(&j, ",\"background_color_rgb\":3355647,\"avatar_url\":\"" NO_AVATAR_URL "\",\"avatar_sha256\":\"" NO_AVATAR_SHA "\",\"account_number_64\":1},"
              "\"groups\":{\"insider\":true,\"all_access\":false,\"pro_account\":false,\"team_stern\":false},"
              "\"achievements\":");
    earned_list(&j, uuid);
    size_t n, cn;
    spath(path, sizeof path, "properties", uuid, ".json");
    char *pp = get_file(path, &n);
    spath(path, sizeof path, "properties", uuid, ".checksum");
    char *ck = get_file(path, &cn);
    if (pp && n && ck && cn) {
        b_str(&j, ",\"persistent_player_data\":");
        b_put(&j, pp, n);
        b_fmt(&j, ",\"property_checksum\":%lu", strtoul(ck, NULL, 10));
    }
    free(pp);
    free(ck);
    b_str(&j, "}}");
    lg("login %s (%s, %s)%s", uuid, ini, name, u ? "" : " - not on the roster");
    static const char ep[] = "/api/v3/game/player_auth";
    reply(K_AUTH, 0, 200, ep, sizeof ep - 1, &j);
    free(j.p);
}

static void achievement_descriptors(void)
{
    char path[512];
    size_t n = 0;
    snprintf(path, sizeof path, "%s/achievements/%s.json", cfgdir, title);
    char *d = get_file(path, &n);
    if (!d || !n) {                                     /* the list the app built for the card's game */
        free(d);
        snprintf(path, sizeof path, "%s/achievements.json", cfgdir);
        d = get_file(path, &n);
    }
    buf j = { 0 };
    if (d && n) b_put(&j, d, n);
    else b_str(&j, "{\"descriptor_version\":\"1\",\"achievement_descriptors\":[]}");
    free(d);
    lg("achievement list: %s", n ? path : "none on the card");
    static const char ep[] = "/api/v3/game/game_achievement_descriptors";
    reply(K_ACH, 0, 200, ep, sizeof ep - 1, &j);
    free(j.p);
}

/* ---------- progress from the game's events ----------
 * Games such as D&D never post player_properties: each PROP_<NAME> event (top-level user_uuid, "value") is what
 * Stern's server turns into the player's property <name> (lower case), handed back at the next login. */
#define MAXP 400
typedef struct { char k[72]; char v[24]; } kv;
static int kv_set(kv *a, int n, const char *k, const char *v)
{
    for (int i = 0; i < n; i++)
        if (strcmp(a[i].k, k) == 0) { snprintf(a[i].v, sizeof a[i].v, "%s", v); return n; }
    if (n >= MAXP) return n;
    snprintf(a[n].k, sizeof a[n].k, "%s", k);
    snprintf(a[n].v, sizeof a[n].v, "%s", v);
    return n + 1;
}
static int number_text(const char *s)
{
    if (!*s || strlen(s) >= 24) return 0;
    for (; *s; s++) if (!((*s >= '0' && *s <= '9') || *s == '-' || *s == '.')) return 0;
    return 1;
}
/* the members of a flat object of numbers [s, e) into a */
static int kv_read(const char *s, const char *e, kv *a, int n)
{
    s = j_ws(s, e);
    if (s >= e || *s != '{') return n;
    for (s++;;) {
        s = j_ws(s, e);
        if (s >= e || *s != '"') return n;
        const char *k = s + 1, *ke = j_skip(s, e) - 1;
        s = j_ws(ke + 1, e);
        if (s >= e || *s != ':') return n;
        const char *v = j_ws(s + 1, e), *vend = j_skip(v, e);
        char key[72], val[24];
        if ((size_t)(ke - k) < sizeof key && (size_t)(vend - v) < sizeof val) {
            memcpy(key, k, (size_t)(ke - k)); key[ke - k] = 0;
            memcpy(val, v, (size_t)(vend - v)); val[vend - v] = 0;
            if (safe_name(key) && number_text(val)) n = kv_set(a, n, key, val);
        }
        s = j_ws(vend, e);
        if (s < e && *s == ',') s++;
    }
}
static void kv_json(buf *b, const kv *a, int n)
{
    b_str(b, "{");
    for (int i = 0; i < n; i++) { b_str(b, i ? "," : ""); b_jstr(b, a[i].k); b_fmt(b, ":%s", a[i].v); }
    b_str(b, "}");
}
/* the game's own title code: its replies to player_properties are dropped unless game_title matches it. The
 * agent title (UNUSED on most cards) is not it. The card's "title" line names it, read from the game's program by the
 * app: the game asks for its players' progress at start-up, before its first session report (which carries the code as
 * game_title_code), and keeps nothing of a whole game's catches until an answer is accepted. */
static const char *reply_title(void)
{
    char path[512];
    if (!game_code[0] && card_code[0]) return card_code;
    if (!game_code[0]) {
        size_t n = 0;
        snprintf(path, sizeof path, "%s/%s/game_code", storedir, title);
        char *c = get_file(path, &n);
        if (c && n && n < sizeof game_code) { memcpy(game_code, c, n); game_code[n] = 0; }
        free(c);
        if (!safe_name(game_code)) game_code[0] = 0;
    }
    return game_code[0] ? game_code : title;
}
static void learn_game_code(const char *js, size_t jn)
{
    static const char tag[] = "\"game_title_code\"";
    const char *p = memmem(js, jn, tag, sizeof tag - 1), *q, *e = js + jn;
    char c[16], path[512];
    if (!p) return;
    p = j_ws(p + sizeof tag - 1, e);
    if (p >= e || *p != ':') return;
    p = j_ws(p + 1, e);
    if (p >= e || *p != '"') return;
    p++;
    q = memchr(p, '"', (size_t)(js + jn - p));
    if (!q || q - p <= 0 || (size_t)(q - p) >= sizeof c) return;
    memcpy(c, p, (size_t)(q - p)); c[q - p] = 0;
    if (!safe_name(c) || strcmp(c, reply_title()) == 0) return;
    snprintf(game_code, sizeof game_code, "%s", c);
    snprintf(path, sizeof path, "%s/%s/game_code", storedir, title);
    put_file(path, c, strlen(c));
    lg("game code %s", c);
}

/* properties.txt (written by the app from the program's table): "<name> <flags>" per line. Events name a
 * property without Pokemon's "_pk_" (PROP_POK_BERRIES_COLLECTED for pok_pk_berries_collected); the game reads
 * back only the table's name. Flag 0x80 marks a counter whose events are steps, each added to the player's total
 * (the totals Pokemon posts after a game are the same sums). Flag 0x100 keeps the highest value and 0x800 is a set of
 * bits that only grows (PAD-2839). */
#define MAXT 600
static struct { char k[72]; unsigned flags; } tbl[MAXT];
static int ntbl = -1;
static unsigned table_name(char *key, size_t cap)
{
    if (ntbl < 0) {
        char path[512];
        size_t n = 0;
        ntbl = 0;
        snprintf(path, sizeof path, "%s/properties.txt", cfgdir);
        char *d = get_file(path, &n);
        for (char *l = d; l && *l && ntbl < MAXT;) {
            char *nl = strchr(l, '\n');
            if (nl) *nl = 0;
            if (sscanf(l, "%71s %u", tbl[ntbl].k, &tbl[ntbl].flags) == 2 && safe_name(tbl[ntbl].k)) ntbl++;
            l = nl ? nl + 1 : l + strlen(l);
        }
        free(d);
    }
    for (int i = 0; i < ntbl; i++)
        if (strcmp(tbl[i].k, key) == 0) return tbl[i].flags;
    for (int i = 0; i < ntbl; i++) {
        char ev[72];
        const char *pk = strstr(tbl[i].k, "_pk_");
        if (!pk) continue;
        snprintf(ev, sizeof ev, "%.*s_%s", (int)(pk - tbl[i].k), tbl[i].k, pk + 4);
        size_t len = strlen(tbl[i].k);
        if (strcmp(ev, key) == 0 && len < cap) { memcpy(key, tbl[i].k, len + 1); return tbl[i].flags; }
    }
    return 0;
}
static void progress_from_events(const char *js, const char *e)
{
    char uuid[64] = "", path[512];
    const char *ve, *ev = j_get(js, e, "events", &ve);
    if (!j_text(js, e, "user_uuid", uuid, sizeof uuid) || !safe_name(uuid) || !strchr(uuid, '-') || !ev || *ev != '[')
        return;                                       /* a guest ("0") or a machine-wide report: nobody's progress */
    static kv got[MAXP];
    int ng = 0;
    for (const char *s = ev + 1;;) {
        s = j_ws(s, ve);
        if (s >= ve || *s != '{') break;
        const char *end = j_skip(s, ve);
        char evt[96], val[24], key[72];
        if (j_text(s, end, "evt", evt, sizeof evt) && strncmp(evt, "PROP_", 5) == 0 && strlen(evt + 5) < sizeof key &&
            j_text(s, end, "value", val, sizeof val) && number_text(val)) {
            int i = 0;
            for (const char *c = evt + 5; *c; c++) key[i++] = (*c >= 'A' && *c <= 'Z') ? (char)(*c + 32) : *c;
            key[i] = 0;
            unsigned fl = table_name(key, sizeof key);
            size_t vl = strlen(val);
            if ((fl & 0x80) && vl + 1 < sizeof val) { memmove(val + 1, val, vl + 1); val[0] = '+'; }   /* marked: added to the saved total below */
            if (!safe_name(key)) ;
            else if (val[0] == '+') {                 /* a step: two in one report add up too */
                int k = 0;
                while (k < ng && strcmp(got[k].k, key) != 0) k++;
                if (k < ng && got[k].v[0] == '+')
                    snprintf(got[k].v, sizeof got[k].v, "+%lld", strtoll(got[k].v + 1, NULL, 10) + strtoll(val + 1, NULL, 10));
                else ng = kv_set(got, ng, key, val);
            } else {
                int k = 0;
                while (k < ng && strcmp(got[k].k, key) != 0) k++;
                long long was = k < ng ? strtoll(got[k].v, NULL, 10) : 0, now = strtoll(val, NULL, 10);
                if (k < ng && (fl & 0x800) && was >= 0 && now >= 0) snprintf(val, sizeof val, "%lld", was | now);
                else if (k < ng && (fl & 0x100) && was > now) snprintf(val, sizeof val, "%lld", was);
                ng = kv_set(got, ng, key, val);
            }
        }
        s = j_ws(end, ve);
        if (s < ve && *s == ',') s++;
    }
    if (!ng) return;
    static kv list[MAXP], ver[MAXP];
    int nl = 0, nv = 0;
    size_t n = 0;
    spath(path, sizeof path, "properties", uuid, ".json");
    char *old = get_file(path, &n);
    if (old && n) {
        const char *pe, *p = j_get(old, old + n, "property_list", &pe);
        if (p) nl = kv_read(p, pe, list, 0);
        p = j_get(old, old + n, "property_list_verified", &pe);
        if (p) nv = kv_read(p, pe, ver, 0);
    }
    free(old);
    for (int i = 0; i < ng; i++) {
        if (got[i].v[0] == '+') {
            const char *saved = NULL;
            for (int k = 0; k < nl; k++) if (strcmp(list[k].k, got[i].k) == 0) saved = list[k].v;
            long long t = (saved ? strtoll(saved, NULL, 10) : 0) + strtoll(got[i].v + 1, NULL, 10);
            snprintf(got[i].v, sizeof got[i].v, "%lld", t);
        } else {
            unsigned fl = table_name(got[i].k, sizeof got[i].k);
            for (int k = 0; (fl & 0x900) && k < nl; k++) {
                if (strcmp(list[k].k, got[i].k) != 0) continue;
                long long was = strtoll(list[k].v, NULL, 10), now = strtoll(got[i].v, NULL, 10);
                if ((fl & 0x800) && was >= 0 && now >= 0) now |= was;
                else if (was > now) now = was;
                snprintf(got[i].v, sizeof got[i].v, "%lld", now);
            }
        }
        nl = kv_set(list, nl, got[i].k, got[i].v);
        nv = kv_set(ver, nv, got[i].k, got[i].v);
    }
    buf j = { 0 };
    b_str(&j, "{\"property_list\":");
    kv_json(&j, list, nl);
    b_str(&j, ",\"property_list_verified\":");
    kv_json(&j, ver, nv);
    b_str(&j, "}");
    put_file(path, j.p, j.n);
    spath(path, sizeof path, "properties", uuid, ".checksum");
    char *ck = get_file(path, &n);
    if (!ck) put_file(path, "0", 1);
    free(ck);
    lg("progress kept for %s: %d propert%s from the game's events (%d in all)", uuid, ng, ng == 1 ? "y" : "ies", nl);
    free(j.p);
}

/* Achievements: the game awards them itself from the descriptor list and reports each player's completed ones in
 * session_update ("achievements": [{"achievement_key", "code", "completed": true, ...}], top-level user_uuid). Each
 * new one is added to achievements/<uuid>.txt ("<key> <code>" lines), handed back at the player's next login. */
static void achievements_from_session(const char *js, const char *e)
{
    char uuid[64] = "", path[512];
    const char *ve, *l = j_get(js, e, "achievements", &ve);
    if (!l || *l != '[' || !j_text(js, e, "user_uuid", uuid, sizeof uuid) || !safe_name(uuid) || !strchr(uuid, '-'))
        return;
    spath(path, sizeof path, "achievements", uuid, ".txt");
    size_t n = 0;
    char *old = get_file(path, &n);
    buf j = { 0 };
    if (old && n) b_put(&j, old, n);
    int added = 0;
    for (const char *s = l + 1;;) {
        s = j_ws(s, ve);
        if (s >= ve || *s != '{') break;
        const char *end = j_skip(s, ve);
        char key[96] = "", code[24] = "", done[8] = "", line[128];
        if (j_text(s, end, "achievement_key", key, sizeof key) && safe_name(key) &&
            j_text(s, end, "completed", done, sizeof done) && strcmp(done, "true") == 0) {
            j_text(s, end, "code", code, sizeof code);
            if (!safe_name(code)) code[0] = 0;
            int have = 0;
            for (const char *p = j.p, *pe = j.p + j.n; p && p < pe;) {   /* already earned? */
                const char *nl = memchr(p, '\n', (size_t)(pe - p));
                if (!nl) nl = pe;
                size_t kl = strlen(key);
                if ((size_t)(nl - p) >= kl && memcmp(p, key, kl) == 0 && (p + kl == nl || p[kl] == ' ')) { have = 1; break; }
                p = nl + 1;
            }
            if (!have) {
                snprintf(line, sizeof line, "%s%s%s\n", key, *code ? " " : "", code);
                b_str(&j, line);
                lg("achievement earned by %s: %s", uuid, key);
                added++;
            }
        }
        s = j_ws(end, ve);
        if (s < ve && *s == ',') s++;
    }
    if (added) put_file(path, j.p, j.n);
    free(old);
    free(j.p);
}

/* POST and GET by endpoint; json may be empty (GET: the arguments are in args) */
typedef struct { char name[40], val[160]; } arg;
static const char *arg_of(const arg *a, int n, const char *name)
{
    for (int i = 0; i < n; i++) if (strcmp(a[i].name, name) == 0) return a[i].val;
    return NULL;
}
static int ends(const char *ep, size_t n, const char *tail)
{
    size_t t = strlen(tail);
    return n >= t && memcmp(ep + n - t, tail, t) == 0;
}

static void on_request(unsigned kind, uint64_t req, const char *ep, size_t elen, const char *js, size_t jn,
                       const arg *args, int nargs)
{
    const char *e = js + jn;
    buf out = { 0 };
    unsigned http = 200;
    char path[512], uuid[64] = "", key[160] = "";
    learn_game_code(js, jn);
    if (ends(ep, elen, "/session_start")) {
        b_fmt(&out, "{\"session_id\":%lld,\"descriptor_version\":\"1\"}", ++session_no);
    } else if (ends(ep, elen, "/player_properties") && kind == K_POST) {
        const char *ve, *pp = j_get(js, e, "player_properties", &ve);
        char ck[32] = "0";
        j_text(js, e, "user_uuid", uuid, sizeof uuid);
        j_text(js, e, "property_checksum", ck, sizeof ck);
        if (pp && safe_name(uuid)) {
            spath(path, sizeof path, "properties", uuid, ".json");
            put_file(path, pp, (size_t)(ve - pp));
            spath(path, sizeof path, "properties", uuid, ".checksum");
            put_file(path, ck, strlen(ck));
            lg("progress kept for %s (%zu bytes, checksum %s)", uuid, (size_t)(ve - pp), ck);
            b_str(&out, "{\"success\":true,\"user_uuid\":");
            b_jstr(&out, uuid);
            b_str(&out, ",\"game_title\":");
            b_jstr(&out, reply_title());
            b_str(&out, ",\"player_properties\":");
            b_put(&out, pp, (size_t)(ve - pp));
            b_fmt(&out, ",\"property_checksum\":%lu}", strtoul(ck, NULL, 10));
        } else { http = 400; b_str(&out, "{\"success\":false}"); }
    } else if (ends(ep, elen, "/player_properties")) {
        const char *u = arg_of(args, nargs, "user_uuid");
        size_t n = 0, cn = 0;
        char *pp = NULL, *ck = NULL;
        if (u && safe_name(u)) {
            spath(path, sizeof path, "properties", u, ".json");
            pp = get_file(path, &n);
            spath(path, sizeof path, "properties", u, ".checksum");
            ck = get_file(path, &cn);
        }
        if (u && safe_name(u)) {
            /* a player with nothing saved yet (first game on this machine) gets empty lists, as a new account
             * would: a 404 here leaves the game warning "invalid user" and asking again every game */
            b_str(&out, "{\"success\":true,\"user_uuid\":");
            b_jstr(&out, u);
            b_str(&out, ",\"game_title\":");
            b_jstr(&out, reply_title());
            b_str(&out, ",\"player_properties\":");
            if (pp && n) b_put(&out, pp, n);
            else b_str(&out, "{\"property_list\":{},\"property_list_verified\":{}}");
            b_fmt(&out, ",\"property_checksum\":%lu}", ck ? strtoul(ck, NULL, 10) : 0UL);
        } else { http = 404; b_str(&out, "{}"); }
        free(pp);
        free(ck);
    } else if (ends(ep, elen, "/data_store")) {
        const char *ve, *pl = j_get(js, e, "payload", &ve);
        j_text(js, e, "key", key, sizeof key);
        if (pl && safe_name(key)) {
            spath(path, sizeof path, "saves", key, ".json");
            put_file(path, pl, (size_t)(ve - pl));
            lg("save kept: %s (%zu bytes)", key, (size_t)(ve - pl));
            b_str(&out, "{\"success\":true,\"key\":");
            b_jstr(&out, key);
            b_str(&out, "}");
        } else { http = 400; b_str(&out, "{\"success\":false}"); }
    } else if (ends(ep, elen, "/data_retrieve")) {
        size_t n = 0;
        char *d = NULL;
        if (!j_text(js, e, "key", key, sizeof key)) {
            const char *a = arg_of(args, nargs, "key");
            if (a) snprintf(key, sizeof key, "%s", a);
        }
        if (safe_name(key)) { spath(path, sizeof path, "saves", key, ".json"); d = get_file(path, &n); }
        if (d && n) { b_str(&out, "{"); b_jstr(&out, key); b_str(&out, ":"); b_put(&out, d, n); b_str(&out, "}"); }
        else { http = 404; b_str(&out, "{}"); }
        lg("save asked for: %s (%s)", key, d && n ? "found" : "none");
        free(d);
    } else if (ends(ep, elen, "/change_home_team_group")) {
        const char *ve, *l = j_get(js, e, "user_uuids", &ve);
        if (l && *l == '[') {
            snprintf(path, sizeof path, "%s/%s/team.json", storedir, title);
            put_file(path, l, (size_t)(ve - l));
            lg("Home Team changed on the machine");
        }
        b_str(&out, "{\"success\":true}");
    } else if (ends(ep, elen, "/session_update")) {
        achievements_from_session(js, e);
        b_str(&out, "{}");
    } else if (ends(ep, elen, "/game_events")) {
        progress_from_events(js, e);
        b_str(&out, "{}");
    } else if (ends(ep, elen, "/game_configuration")) {
        b_str(&out, "{\"data\":{\"system\":{\"enable_event_reporting\":true}}}");
    } else {
        b_str(&out, "{}");
    }
    /* what the game sends that is not kept yet goes to the log, so the format can be read off a real run */
    if (!ends(ep, elen, "/data_store") && !(ends(ep, elen, "/player_properties") && kind == K_POST))
        lg("%s %.*s -> %u%s%.*s", kind == K_POST ? "POST" : "GET", (int)elen, ep, http, jn ? " body: " : "",
           (int)(jn > 1500 ? 1500 : jn), js);
    reply(kind, req, http, ep, elen, &out);
    free(out.p);
}

/* ---------- pictures ----------
 * PAD-2839: an achievement's icon is one of PAD's own, in CFGDIR/icons. The game names it by the web address the
 * achievement list gave it and says where it wants the file. Only PAD's icons, and only into the game's own cache
 * folder. Returns the file's size, or 0. */
#define ICON_URL "http://127.0.0.1:9/pad-icons/"
static const char *cachedir = "/connectivity/cache/";      /* -d: another (tests) */
/* copy CFGDIR/icons/<name> to `to`, unless it is there already (many achievements share a picture) */
static size_t copy_icon(const char *name, const char *to)
{
    char from[700];
    size_t n = 0, have = 0;
    snprintf(from, sizeof from, "%s/icons/%s", cfgdir, name);
    char *d = get_file(from, &n), *old = d && n ? get_file(to, &have) : NULL;
    if (!d || (n && !(old && have == n && memcmp(old, d, n) == 0) && !put_file(to, d, n))) n = 0;
    free(old);
    free(d);
    return n;
}
static size_t give_icon(const char *url, size_t ul, const char *lp, size_t pl)
{
    char name[130], to[512];
    size_t pre = sizeof ICON_URL - 1;
    if (ul <= pre || ul - pre >= sizeof name || memcmp(url, ICON_URL, pre) != 0) return 0;
    memcpy(name, url + pre, ul - pre);
    name[ul - pre] = 0;
    if (!safe_name(name) || pl >= sizeof to || memchr(lp, 0, pl)) return 0;
    memcpy(to, lp, pl);
    to[pl] = 0;
    if (strncmp(to, cachedir, strlen(cachedir)) != 0 || strstr(to, "..") || !safe_name(strrchr(to, '/') + 1)) return 0;
    size_t n = copy_icon(name, to);
    /* the game never asks for the first achievement's picture, and a game with one counter (Rush, Sword of Rage)
     * uses it nowhere else: the card's others go beside the one asked for */
    char path[700];
    snprintf(path, sizeof path, "%s/icons", cfgdir);
    DIR *dir = n ? opendir(path) : NULL;
    for (struct dirent *f; dir && (f = readdir(dir));) {
        if (!safe_name(f->d_name) || strcmp(f->d_name, name) == 0) continue;
        snprintf(path, sizeof path, "%.*s/%s", (int)(strrchr(to, '/') - to), to, f->d_name);
        copy_icon(f->d_name, path);
    }
    if (dir) closedir(dir);
    return n;
}

/* ---------- the messages from the game ---------- */
static void accept_cfg(unsigned which)
{
    buf b = { 0 };
    need &= ~(1u << which);
    b_u32(&b, which);
    b_u32(&b, need);
    queue(T_CFG_ACCEPT, b);
}

static void on_message(unsigned type, const unsigned char *body, size_t n)
{
    rd r = { body, n, 0, 0 };
    size_t l;
    switch (type) {
    case T_VERSION:
        lg("the game picked protocol %u", n >= 2 ? body[0] | body[1] << 8 : 0);
        break;
    case T_CFG_DIAG: accept_cfg(0); break;
    case T_CFG_SECURITY: accept_cfg(1); break;
    case T_CFG_NETWORK: accept_cfg(2); break;
    case T_CFG_TITLE: {
        const char *f[7];
        size_t fl[7];
        if (r_have(&r, 16)) { uuid_text(body, machine_uuid); r.i += 16; }
        for (int i = 0; i < 7; i++) f[i] = r_str(&r, &fl[i]);
        if (!r.bad) {
            snprintf(title, sizeof title, "%.*s", (int)fl[4], f[4]);
            snprintf(model, sizeof model, "%.*s", (int)fl[5], f[5]);
            if (!safe_name(title)) snprintf(title, sizeof title, "unknown");
        }
        lg("machine %s, serial %.*s, code %.*s %.*s, title %s, model %s", machine_uuid, (int)fl[0], f[0], (int)fl[2],
           f[2], (int)fl[3], f[3], title, model);
        load_users();
        accept_cfg(3);
        break;
    }
    case T_COMMS_ENABLE:
        lg("comms on: answering as Insider Connected, offline (%d on the Home Team)", nusers);
        machine_status(1);
        break;
    case T_TIME_QUERY: {
        /* the server's date and time, which Stern's agent fetches and passes on as the server's own JSON text. Left
         * unanswered, the game's outgoing queue sits behind it for 180 s before anything else (COMMS_ENABLE first)
         * goes out. Offline there is no server, so the machine's own clock answers. */
        char js[96];
        time_t now = time(NULL);
        struct tm t;
        gmtime_r(&now, &t);
        int n = snprintf(js, sizeof js, "{\"datetime\":\"%04d-%02d-%02d %02d:%02d:%02d\",\"server_timezone\":\"UTC\"}",
                         t.tm_year + 1900, t.tm_mon + 1, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec);
        buf b = { 0 };
        b_wstr(&b, js, (size_t)n);
        queue(T_TIME, b);
        break;
    }
    case T_COMMS_DISABLE: {
        buf b = { 0 };
        b_u32(&b, 2);
        b_u32(&b, 0x2E);
        b_wstr(&b, "", 0);
        queue(T_SYSTEM_STATUS, b);
        break;
    }
    case T_REGISTER: {
        buf j = { 0 };
        b_str(&j, "{\"success\":true}");
        static const char ep[] = "/api/v3/game/game_register";
        reply(K_REGISTER, 0, 200, ep, sizeof ep - 1, &j);
        free(j.p);
        break;
    }
    case T_PLAYER_AUTH:
        if (n >= 16) player_auth(body);
        break;
    case T_ACH_QUERY: achievement_descriptors(); break;
    case T_FILE_REQUEST: {
        /* The game asks the agent to fetch a file, a Home Team player's avatar on Pokemon, and waits for the
         * answer: a player stays a loading spinner on its Home Team screen until one comes. Offline there is
         * nothing to fetch, so the answer is at once "failed", and the game shows its own default avatar. An
         * achievement's icon is the exception: PAD's own, copied from the card.
         * Request: u64 id, u64, u32 x3, url, local path. Status: u64 id, bytes, u64 x2, u32 x5 (the 4th is the
         * transfer's state: 5 done, 0-2 or 6-7 failed), url, local path. */
        uint64_t id = r_u64(&r);
        r_u64(&r); r_u32(&r); r_u32(&r); r_u32(&r);
        size_t ul, pl;
        const char *url = r_str(&r, &ul);
        const char *lp = r_str(&r, &pl);
        if (r.bad) { url = lp = ""; ul = pl = 0; }
        size_t got = give_icon(url, ul, lp, pl);
        buf b = { 0 };
        b_u64(&b, id); b_u64(&b, got); b_u64(&b, got); b_u64(&b, 0);
        b_u32(&b, 0); b_u32(&b, got ? 200 : 404); b_u32(&b, 0); b_u32(&b, got ? 5 : 2); b_u32(&b, 0);
        b_wstr(&b, url, ul);
        b_wstr(&b, lp, pl);
        queue(T_FILE_STATUS, b);
        if (got) lg("file %llu %.*s: icon put there (%zu bytes)", (unsigned long long)id, (int)pl, lp, got);
        else lg("file %llu %.*s: nothing to fetch offline, answered failed", (unsigned long long)id, (int)pl, lp);
        break;
    }
    case T_POST: {
        uint64_t req = r_u64(&r);
        const char *ep = r_str(&r, &l);
        size_t el = l, jn;
        const char *js = r_str(&r, &jn);
        if (!r.bad) on_request(K_POST, req, ep, el, js, jn, NULL, 0);
        break;
    }
    case T_GET: {
        arg a[16];
        unsigned char ty[16];
        uint64_t req = r_u64(&r);
        unsigned cap = r_u8(&r), cnt = r_u8(&r);
        (void)cap;
        const char *ep = r_str(&r, &l);
        size_t el = l;
        if (cnt > 16) cnt = 16;
        for (unsigned i = 0; i < cnt; i++) {
            ty[i] = (unsigned char)r_u8(&r);
            const char *nm = r_str(&r, &l);
            snprintf(a[i].name, sizeof a[i].name, "%.*s", (int)l, nm);
            a[i].val[0] = 0;
        }
        uint64_t bits = r_u64(&r);
        for (unsigned i = 0, bi = 0; i < cnt; i++) {
            if (ty[i] == 1) snprintf(a[i].val, sizeof a[i].val, "%s", (bits >> bi++) & 1 ? "true" : "false");
            else if (ty[i] == 2 || ty[i] == 3) snprintf(a[i].val, sizeof a[i].val, "%llu", (unsigned long long)r_u64(&r));
            else if (ty[i] == 4) { const char *v = r_str(&r, &l); snprintf(a[i].val, sizeof a[i].val, "%.*s", (int)l, v); }
        }
        if (!r.bad) on_request(K_GET, req, ep, el, "", 0, a, (int)cnt);
        break;
    }
    default:
        { char hx[1100]; size_t k = 0; for (size_t i = 0; i < n && k + 3 < sizeof hx; i++) k += (size_t)snprintf(hx + k, sizeof hx - k, "%02x", body[i]);
          lg("message type %u (%zu bytes) taken and not answered: %s", type, n, hx); }
    }
}

/* ---------- one connection ---------- */
static void reset_link(void)
{
    while (txq) { qm *m = txq; txq = m->next; free(m->body.p); free(m); }
    tx_id = 1; rx_expect = 1; rx_last = 0; waiting = 0; need = NEED_START;
}

static void serve(void)
{
    unsigned char hdr[10];
    size_t have = 0;
    unsigned char *body = NULL;
    size_t blen = 0, bgot = 0;
    reset_link();
    {
        buf v = { 0 };
        b_u16(&v, PROTO);
        queue(T_VERSION, v);
    }
    for (;;) {
        struct pollfd p = { sock, POLLIN, 0 };
        if (poll(&p, 1, 1000) < 0) { if (errno == EINTR) continue; break; }
        if (!(p.revents & (POLLIN | POLLHUP | POLLERR))) continue;
        ssize_t k;
        if (have < 10) {
            k = recv(sock, hdr + have, 10 - have, 0);
            if (k <= 0) break;
            have += (size_t)k;
            if (have < 10) continue;
            uint32_t m = hdr[0] | hdr[1] << 8 | hdr[2] << 16 | (uint32_t)hdr[3] << 24;
            if (m != MAGIC) { memmove(hdr, hdr + 1, 9); have = 9; continue; }
            blen = hdr[4] | hdr[5] << 8 | hdr[6] << 16 | (size_t)hdr[7] << 24;
            if (blen > FRAME_MAX) { lg("frame of %zu bytes refused", blen); break; }
            free(body);
            body = malloc(blen ? blen : 1);
            bgot = 0;
        }
        if (bgot < blen) {
            k = recv(sock, body + bgot, blen - bgot, 0);
            if (k <= 0) break;
            bgot += (size_t)k;
            if (bgot < blen) continue;
        }
        unsigned type = hdr[8], id = hdr[9];
        have = 0;
        if (verbose) lg("<- type %u id %u, %zu bytes", type, id, blen);
        if (type == T_ACK) {
            if (txq && waiting && id == tx_id) {
                qm *m = txq;
                txq = m->next;
                free(m->body.p);
                free(m);
                waiting = 0;
                tx_id = tx_id == 255 ? 1 : tx_id + 1;
                kick();
            }
        } else if (type == T_NACK) {
            waiting = 0;
            kick();
        } else if (type == T_RESET) {
            send_frame(T_ACK, 0, NULL);
            tx_id = 1; rx_expect = 1; rx_last = 0; waiting = 0;
            kick();
        } else if (id == rx_expect) {
            send_frame(T_ACK, id, NULL);
            rx_last = id;
            rx_expect = id == 255 ? 1 : id + 1;
            on_message(type, body, blen);
        } else if (id == rx_last) {
            send_frame(T_ACK, id, NULL);
        } else {
            send_frame(T_RESET, 0, NULL);
        }
    }
    free(body);
    reset_link();
}

int main(int argc, char **argv)
{
    static char self[512];
    snprintf(self, sizeof self, "%s", argv[0]);
    char *sl = strrchr(self, '/');
    if (sl) { *sl = 0; cfgdir = self; }
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-c") && i + 1 < argc) cfgdir = argv[++i];
        else if (!strcmp(argv[i], "-s") && i + 1 < argc) storedir = argv[++i];
        else if (!strcmp(argv[i], "-l") && i + 1 < argc) logpath = argv[++i];
        else if (!strcmp(argv[i], "-u") && i + 1 < argc) sockname = argv[++i];
        else if (!strcmp(argv[i], "-d") && i + 1 < argc) cachedir = argv[++i];
        else if (!strcmp(argv[i], "-1")) one_shot = 1;
        else if (!strcmp(argv[i], "-v")) verbose = 1;
    }
    signal(SIGPIPE, SIG_IGN);
    session_no = (long long)time(NULL);
    {
        char d[512];
        snprintf(d, sizeof d, "%s", logpath);
        char *s = strrchr(d, '/');
        if (s) { *s = 0; mkdirs(d); }
    }
    lg("padagent (PAD-2091) starting: settings %s, store %s", cfgdir, storedir);
    int said = 0;
    for (;;) {
        struct sockaddr_un a;
        memset(&a, 0, sizeof a);
        a.sun_family = AF_UNIX;
        /* the game's name is abstract (a leading NUL) and its length counts the trailing NUL: 2 + 1 + 26 + 1 */
        size_t nl = strlen(sockname);
        if (nl > sizeof a.sun_path - 2) nl = sizeof a.sun_path - 2;
        memcpy(a.sun_path + 1, sockname, nl);
        sock = socket(AF_UNIX, SOCK_STREAM, 0);
        if (sock >= 0 && connect(sock, (struct sockaddr *)&a, (socklen_t)(2 + 1 + nl + 1)) == 0) {
            lg("connected to the game");
            said = 0;
            serve();
            lg("the game closed the link");
            close(sock);
            sock = -1;
            if (one_shot) return 0;
        } else {
            if (!said) { lg("waiting for the game (%s)", strerror(errno)); said = 1; }
            if (sock >= 0) close(sock);
            sock = -1;
        }
        sleep(1);
    }
}
