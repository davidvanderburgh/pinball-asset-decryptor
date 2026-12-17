/* padclips.h - PAD-2135: RANDOM CLIPS on Jersey Jack, Spooky (Unity) and Pinball Brothers games.
 *
 * Stern's random clips (pinball_decryptor/plugins/stern/clip_variants.py, PAD-446) on the makers whose games play a
 * clip by opening its file: one of the game's clips plays one of several at random, the game's own (or its replacement)
 * among them, and none again until all have played.  The app's Write converts each slot's extra clips into the slot's
 * own format and puts them in the title's mode folder (``clips/``) with ``clips.cfg``, one line a slot, TAB-separated:
 *
 *     <the clip's path in the game, from its tree's root>  <file in clips/>  <file in clips/> ...
 *
 * A line starting with '#' is a note.  The runtime asks pcl_map() with every path the game opens; a path ENDING in a
 * slot's path ("/" + it) gets that slot's pick: NULL for the game's own file, or the full path of one of ours.  The
 * same slot asked again within PCL_STICKY_MS gets the same answer, so a player that opens a clip twice for one play
 * (a probe of its header, then the play) reads one file.
 *
 * The host defines PCL_LOG(fmt, ...) before including it (its log line).  Every function is static; one copy per
 * runtime.  pcl_load() reads the file once; nothing here opens a file after that, so it is safe inside an open hook.
 * Included by tools/jjp_emu/jjpmodes.c, tools/spooky_emu/modes/unity/padunity.c and tools/padvm/padvm_pbio.c.
 */
#ifndef PADCLIPS_H
#define PADCLIPS_H
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define PCL_CFG "clips.cfg"
#define PCL_DIR "clips"
#define PCL_SLOTS 512              /* clip_variants.MAX_SLOTS */
#define PCL_PICKS 16               /* the game's own + clip_variants.MAX_EXTRA */
#define PCL_STICKY_MS 1500

struct pcl_slot {
    char *tail;                    /* "/" + the clip's path in the game */
    size_t ntail;
    int n;                         /* picks, the game's own (0) included */
    char *file[PCL_PICKS];         /* [0] NULL: the game's own */
    unsigned left;                 /* the bag: picks not played since it was last full */
    int last;
    long long last_ms;
};
static struct pcl_slot pcl_slots[PCL_SLOTS];
static int pcl_n;
static volatile int pcl_on;        /* the table is read and has a slot */
static pthread_mutex_t pcl_mx = PTHREAD_MUTEX_INITIALIZER;
static unsigned long long pcl_rng;

static long long pcl_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static unsigned pcl_rand(void)
{
    if (!pcl_rng) pcl_rng = ((unsigned long long)time(NULL) << 20) ^ (unsigned long long)getpid() ^ (unsigned long long)pcl_ms();
    pcl_rng ^= pcl_rng << 13; pcl_rng ^= pcl_rng >> 7; pcl_rng ^= pcl_rng << 17;
    return (unsigned)(pcl_rng >> 16);
}

/* Read <dir>/clips.cfg; its files are in <dir>/clips/.  Returns the slots read (0: none, the hooks stay idle). */
static int pcl_load(const char *dir)
{
    if (!dir || !*dir || pcl_on) return pcl_n;
    char path[1024];
    snprintf(path, sizeof path, "%s/%s", dir, PCL_CFG);
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    char line[8192];
    int bad = 0;
    while (fgets(line, sizeof line, f) && pcl_n < PCL_SLOTS) {
        line[strcspn(line, "\r\n")] = 0;
        if (!*line || *line == '#') continue;
        struct pcl_slot *s = &pcl_slots[pcl_n];
        memset(s, 0, sizeof *s);
        char *save = NULL, *tok = strtok_r(line, "\t", &save);
        if (!tok || !*tok) continue;
        while (*tok == '/') tok++;
        size_t nt = strlen(tok) + 2;
        if (!(s->tail = malloc(nt))) break;
        snprintf(s->tail, nt, "/%s", tok);
        s->ntail = strlen(s->tail);
        s->n = 1;
        while ((tok = strtok_r(NULL, "\t", &save)) && s->n < PCL_PICKS) {
            if (!*tok || strchr(tok, '/')) { bad++; continue; }
            char full[1200];
            snprintf(full, sizeof full, "%s/%s/%s", dir, PCL_DIR, tok);
            if (access(full, R_OK)) { PCL_LOG("random clips: %s is missing; left out", full); bad++; continue; }
            s->file[s->n++] = strdup(full);
        }
        if (s->n < 2) { free(s->tail); continue; }
        s->left = (1u << s->n) - 1;
        s->last = -1;
        pcl_n++;
    }
    fclose(f);
    PCL_LOG("random clips: %d clip(s) play one of several (%s)%s", pcl_n, path, bad ? ", some lines' files left out" : "");
    if (pcl_n) pcl_on = 1;
    return pcl_n;
}

/* The file to open instead of *path*: NULL for the path itself (not a slot, or the game's own was picked). */
static const char *pcl_map(const char *path)
{
    if (!pcl_on || !path) return NULL;
    size_t np = strlen(path);
    for (int i = 0; i < pcl_n; i++) {
        struct pcl_slot *s = &pcl_slots[i];
        if (np < s->ntail || memcmp(path + np - s->ntail, s->tail, s->ntail)) continue;
        pthread_mutex_lock(&pcl_mx);
        long long t = pcl_ms();
        int k = s->last;
        if (k < 0 || t - s->last_ms > PCL_STICKY_MS) {
            if (!s->left) s->left = (1u << s->n) - 1;          /* all have played: the bag again */
            int avail = __builtin_popcount(s->left), r = (int)(pcl_rand() % (unsigned)avail);
            for (k = 0; k < s->n; k++)
                if ((s->left >> k & 1) && r-- == 0) break;
            s->left &= ~(1u << k);
            PCL_LOG("random clips: %s plays %s (%d of %d)", s->tail + 1, k ? strrchr(s->file[k], '/') + 1 : "the game's own",
                    k + 1, s->n);
        }
        s->last = k;
        s->last_ms = t;
        pthread_mutex_unlock(&pcl_mx);
        return k ? s->file[k] : NULL;
    }
    return NULL;
}
#endif
