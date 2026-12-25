/* PAD-2372: the practice menu's layout, for the C runtimes (jjpmodes.c, tools/padvm/pbmodes.h).
 *
 * title.cfg's practice_row lines (MODES.md "The practice menu's order") say what the menu shows: folders, the modes in
 * them, their names and what is left off. The host hands in what it can start, in the order it shows with no rows
 * (ml_cand), ml_build lays it out, and the host's menu shows ml_count() lines of the open folder: line 0 is the normal
 * game, or BACK inside a folder.
 *
 * The same walk is in PadModes.cs, pad_modes.gd and padmodes_proc.py; pinball_decryptor/core/practice_layout.py is the
 * reference all of them are tested against. No strtol, sscanf or atoi: a machine's old glibc lacks their C23 names. */
#ifndef PADLAYOUT_H
#define PADLAYOUT_H
#include <stdio.h>
#include <string.h>
#include <strings.h>

#define ML_ROWS 128                          /* mkjjpmodes.py PRACTICE_ROWS_MAX */
#define ML_ITEMS 256
#define ML_DEPTH 4                           /* folders in folders: a row's depth is 0 to this */
#define ML_NAME 32                           /* 31 characters (core/practice.py ENTRY_CHARS) */
#define ML_SECS 30
#define ML_HINT "FLIPPERS: CHOOSE   BOTH: OPEN   START: PLAY"
enum { ML_NONE, ML_FOLDER, ML_MODE, ML_TYPE, ML_GAME, ML_GAMES };

static struct { int depth, kind, hide; char id[64], name[ML_NAME]; } ml_row[ML_ROWS];
static struct { int kind, ref, used; char id[64], label[48]; } ml_c[ML_ITEMS];
static struct { int kind, ref, parent, shown; char label[48]; } ml_it[ML_ITEMS];
static int ml_nrow, ml_nc, ml_ni, ml_open = -1;     /* ml_open: the folder on the screen, -1 the first page */
static int ml_secs = ML_SECS;                       /* practice_count */
static char ml_title[ML_NAME], ml_normal[ML_NAME];  /* practice_title, practice_normal; "" = the host's own */

static void ml_copy(char *out, size_t n, const char *s, size_t len)
{
    while (len && (*s == ' ' || *s == '\t')) { s++; len--; }
    while (len && (s[len - 1] == ' ' || s[len - 1] == '\t' || s[len - 1] == '\r' || s[len - 1] == '\n')) len--;
    if (len >= n) len = n - 1;
    memcpy(out, s, len);
    out[len] = 0;
}

/* `<depth> [hide] <folder|mode|type|game|games> [id] [| name]`: 1 taken, 0 not a row */
static int ml_add_row(const char *v)
{
    char left[128], w[16];
    const char *bar = strchr(v, '|');
    if (ml_nrow >= ML_ROWS) return 0;
    ml_copy(left, sizeof left, v, bar ? (size_t)(bar - v) : strlen(v));
    const char *p = left;
    int depth = 0, digits = 0, hide = 0, kind = ML_NONE;
    while (*p >= '0' && *p <= '9' && digits < 3) { depth = depth * 10 + (*p++ - '0'); digits++; }
    if (!digits) return 0;
    for (int k = 0; k < 2; k++) {
        while (*p == ' ' || *p == '\t') p++;
        const char *e = p;
        while (*e && *e != ' ' && *e != '\t') e++;
        ml_copy(w, sizeof w, p, (size_t)(e - p));
        p = e;
        if (!k && !strcasecmp(w, "hide")) { hide = 1; continue; }
        break;
    }
    static const char *const kinds[] = { "", "folder", "mode", "type", "game", "games" };
    for (int k = 1; k < 6; k++) if (!strcasecmp(w, kinds[k])) kind = k;
    if (!kind) return 0;
    ml_row[ml_nrow].depth = depth > ML_DEPTH ? ML_DEPTH : depth;
    ml_row[ml_nrow].kind = kind;
    ml_row[ml_nrow].hide = hide;
    ml_copy(ml_row[ml_nrow].id, sizeof ml_row[0].id, p, strlen(p));
    ml_copy(ml_row[ml_nrow].name, sizeof ml_row[0].name, bar ? bar + 1 : "", bar ? strlen(bar + 1) : 0);
    ml_nrow++;
    return 1;
}

static void ml_set_secs(const char *v)
{
    int n = 0, d = 0;
    while (*v >= '0' && *v <= '9' && d < 4) { n = n * 10 + (*v++ - '0'); d++; }
    if (d) ml_secs = n < 10 ? 10 : n > 120 ? 120 : n;
}

static void ml_begin(void) { ml_nc = 0; }
/* something the host can start: ref is its own number for it, label what it is called with no name of the person's */
static void ml_cand(int kind, int ref, const char *id, const char *label)
{
    if (ml_nc >= ML_ITEMS) return;
    ml_c[ml_nc].kind = kind; ml_c[ml_nc].ref = ref; ml_c[ml_nc].used = 0;
    snprintf(ml_c[ml_nc].id, sizeof ml_c[0].id, "%s", id);
    snprintf(ml_c[ml_nc].label, sizeof ml_c[0].label, "%s", label);
    ml_nc++;
}
static void ml_item(int kind, int ref, int parent, const char *label)
{
    if (ml_ni >= ML_ITEMS) return;
    ml_it[ml_ni].kind = kind; ml_it[ml_ni].ref = ref; ml_it[ml_ni].parent = parent; ml_it[ml_ni].shown = kind != ML_FOLDER;
    snprintf(ml_it[ml_ni].label, sizeof ml_it[0].label, "%s", label);
    ml_ni++;
}

static void ml_build(void)
{
    static int of_row[ML_ROWS];              /* the row's candidate, -1 none */
    int at[ML_DEPTH + 2], open = 0;          /* at[d]: the folder open at depth d */
    ml_ni = 0; ml_open = -1;
    for (int r = 0; r < ml_nrow; r++) {      /* a line of its own first: `games` is what is left */
        of_row[r] = -1;
        if (ml_row[r].kind == ML_FOLDER || ml_row[r].kind == ML_GAMES) continue;
        for (int c = 0; c < ml_nc; c++)
            if (!ml_c[c].used && ml_c[c].kind == ml_row[r].kind && !strcasecmp(ml_c[c].id, ml_row[r].id)) {
                ml_c[c].used = 1; of_row[r] = c;
                break;
            }
    }
    for (int r = 0; r < ml_nrow; r++) {
        int k = ml_row[r].kind;
        if (ml_row[r].hide) {
            if (k == ML_GAMES) for (int c = 0; c < ml_nc; c++) if (ml_c[c].kind == ML_GAME) ml_c[c].used = 1;
            continue;
        }
        if (k != ML_FOLDER && k != ML_GAMES && of_row[r] < 0) continue;      /* its mode is gone */
        int d = ml_row[r].depth < open ? ml_row[r].depth : open, up = d ? at[d - 1] : -1;
        open = d;
        if (k == ML_FOLDER) {
            if (ml_ni >= ML_ITEMS) continue;
            at[d] = ml_ni; open = d < ML_DEPTH ? d + 1 : d;
            ml_item(ML_FOLDER, -1, up, *ml_row[r].name ? ml_row[r].name : "FOLDER");
        } else if (k == ML_GAMES) {
            for (int c = 0; c < ml_nc; c++) if (ml_c[c].kind == ML_GAME && !ml_c[c].used) {
                ml_c[c].used = 1; ml_item(ML_GAME, ml_c[c].ref, up, ml_c[c].label);
            }
        } else ml_item(k, ml_c[of_row[r]].ref, up, *ml_row[r].name ? ml_row[r].name : ml_c[of_row[r]].label);
    }
    for (int c = 0; c < ml_nc; c++) if (!ml_c[c].used) ml_item(ml_c[c].kind, ml_c[c].ref, -1, ml_c[c].label);
    for (int i = ml_ni - 1; i >= 0; i--)     /* a folder with nothing to play in it is not shown */
        if (ml_it[i].shown && ml_it[i].parent >= 0) ml_it[ml_it[i].parent].shown = 1;
}

/* the lines after line 0 of the page on the screen */
static int ml_count(void)
{
    int n = 0;
    for (int i = 0; i < ml_ni; i++) n += ml_it[i].shown && ml_it[i].parent == ml_open;
    return n;
}
/* line sel's item, -1 for line 0 */
static int ml_at(int sel)
{
    for (int i = 0; i < ml_ni; i++) if (ml_it[i].shown && ml_it[i].parent == ml_open && !--sel) return i;
    return -1;
}
static int ml_line_of(int item)
{
    int n = 0;
    for (int i = 0; i <= item; i++) n += ml_it[i].shown && ml_it[i].parent == ml_it[item].parent;
    return n;
}
static int ml_folders(void)
{
    for (int i = 0; i < ml_ni; i++) if (ml_it[i].kind == ML_FOLDER && ml_it[i].shown) return 1;
    return 0;
}
/* the page that has the item of this kind and number: its line, 0 when it is not on the menu */
static int ml_goto(int kind, int ref)
{
    for (int i = 0; i < ml_ni; i++) if (ml_it[i].kind == kind && ml_it[i].ref == ref) { ml_open = ml_it[i].parent; return ml_line_of(i); }
    return 0;
}
/* both flippers on line sel: into a folder, or back out of one -> the line to pick */
static int ml_both(int sel)
{
    int i = ml_at(sel);
    if (i >= 0 && ml_it[i].kind == ML_FOLDER) { ml_open = i; return 1; }
    if (ml_open < 0) return sel;
    i = ml_open; ml_open = ml_it[i].parent;
    return ml_line_of(i);
}
/* what line sel says; normal: the host's words for a normal game */
static const char *ml_label(int sel, const char *normal)
{
    static char buf[4][56]; static int turn;
    int i = ml_at(sel);
    if (i < 0) return ml_open >= 0 ? "< BACK" : *ml_normal ? ml_normal : normal;
    if (ml_it[i].kind != ML_FOLDER) return ml_it[i].label;
    char *b = buf[turn++ & 3];
    snprintf(b, sizeof buf[0], "%s >", ml_it[i].label);
    return b;
}
static const char *ml_heading(const char *own)
{
    return ml_open >= 0 ? ml_it[ml_open].label : *ml_title ? ml_title : own;
}
#endif
