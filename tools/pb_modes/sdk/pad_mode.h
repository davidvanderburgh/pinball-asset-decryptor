/* PAD-2495: a mode's own code in C, on Pinball Brothers' games and on Spooky's Jetsons, Domino's and Rob Zombie.
 * "code = <name>" in the .mode file names <name>.c beside it; Check and Try it build it, and the game loads that.
 *
 * On the three Spooky games: whole numbers only (no float or double, but m->now() in m->text()), and the variables of all
 * your modes share about 6,000 bytes. Check names the calls those games have nothing for.
 *
 * The game calls the functions below that your file has; every one is optional. m is the mode: m->score(1000), m->end().
 * The calls are the same ones as in the other games' languages (tools/jjp_emu/MODES.md, "A mode's own code on the other
 * makers"). Names of switches, lamps, coils and sounds are the ones the Modes page lists. A 0 or NULL where a text or a
 * name goes means none. Keep your own numbers in static variables, and set them again in start(). */
#ifndef PAD_MODE_H
#define PAD_MODE_H

typedef struct pad_mode {
    /* score and time */
    void (*score)(long long points);
    long long (*total)(void);                       /* what the mode has scored this run */
    int (*hits)(const char *sw);                    /* one switch's hits this run; NULL: the form's scoring shots */
    int (*seconds_left)(void);
    void (*set_seconds)(int seconds);
    void (*add_seconds)(int seconds);               /* a number below 0 takes time away; 1 second always stays */
    long long (*ms)(void);                          /* milliseconds since the game started up */
    double (*now)(void);                            /* the same in seconds */
    long long (*div)(long long a, long long b);     /* 0 when b is 0 */
    long long (*mod)(long long a, long long b);
    /* starting and ending */
    void (*start)(void);
    void (*end)(void);
    int (*running)(void);
    int (*can_start)(void);
    void (*start_mode)(const char *mode);           /* another of your modes, by its file name without .mode */
    void (*end_mode)(const char *mode);
    void (*place_pass)(void);                       /* in place(): the game's own mode runs too */
    int (*setting)(const char *key);                /* one of the mode's own settings */
    /* the screen */
    void (*title)(const char *text);
    void (*words)(const char *text, int rgb);       /* big, in the middle; "" takes it away */
    void (*hud)(const char *text);                  /* one line over the game's picture */
    void (*award)(const char *text, const char *sub, int ms);
    void (*progress)(long long value);              /* the number on the mode's panel */
    const char *(*text)(const char *fmt, ...) __attribute__((format(printf, 1, 2)));    /* m->hud(m->text("%d HITS", n)) */
    /* sound */
    void (*sound)(const char *name);                /* one of the game's own */
    void (*file_sound)(const char *file);           /* a sound file beside the mode */
    void (*music)(const char *file);                /* NULL: the form's music again */
    void (*game_sounds)(int on);
    void (*music_duck)(int keep);                   /* the music's volume under the mode, 0 to 100 */
    /* lights */
    int (*lamp)(const char *name, int rgb, int flashes);    /* 0xRRGGBB; flashes a second, 0: steady. 0: no such lamp */
    void (*lamp_fade)(const char *name, int rgb, int ms);
    void (*lamp_off)(const char *name);             /* the game's own light again */
    /* show 0 to 7 over a list of lamps that ends with NULL (no list: that show is off). effect: "dark", "fill", "chase",
     * "wave", "rise", "drain" or "breathe" */
    void (*lights)(int show, const char *const *names, const char *effect, int rgb, int rgb2, int ms, int size);
    void (*game_show)(const char *name);
    /* the playfield */
    void (*coil)(const char *name, int ms);         /* 0: its own pulse */
    void (*multiball)(int balls, int ball_save);
    void (*ball_save)(int seconds);
    void (*hold_ball)(int on);
    void (*flippers)(int on);
    int (*balls)(void);
    /* the game */
    int (*player)(void);                            /* 1 to 4 */
    int (*played)(const char *game_mode);           /* whether this player has played it this game */
    long long (*saved_get)(const char *key, int player, long long none);    /* player 0: everyone's */
    void (*saved_put)(const char *key, long long value, int player);
    void (*log)(const char *text);
} pad_mode;

#ifndef PAD_MODE_RUNTIME
#ifndef NULL
#define NULL ((void *)0)
#endif

void start(pad_mode *m);                            /* the mode has just started */
int shot(pad_mode *m, const char *sw);              /* a switch was hit while it runs; return 1: the form does not score it */
void scored(pad_mode *m, const char *sw);           /* one of the form's scoring shots was paid */
void tick(pad_mode *m);                             /* ten times a second while it runs */
void end(pad_mode *m, const char *why);
void idle(pad_mode *m, const char *sw);             /* a switch was hit while it does not run */
void always(pad_mode *m);                           /* ten times a second while a ball is in play */
void ball(pad_mode *m, const char *what);           /* "game", "start", "drain" or "end" */
void game_mode(pad_mode *m, const char *name, int started);
void place(pad_mode *m, const char *name);          /* the game was about to start its own mode, one of place_of */
extern const char *const place_of[];                /* the game's modes this one takes the place of; ends with NULL */

/* Whether two names are the same one: is(sw, "left ramp"). Capitals do not matter, and a space is a _. */
static inline __attribute__((unused)) int is(const char *a, const char *b)
{
    if (!a || !b) return 0;
    for (;; a++, b++) {
        int x = *a >= 'A' && *a <= 'Z' ? *a + 32 : *a == ' ' ? '_' : *a;
        int y = *b >= 'A' && *b <= 'Z' ? *b + 32 : *b == ' ' ? '_' : *b;
        if (x != y) return 0;
        if (!x) return 1;
    }
}
#endif
#endif
