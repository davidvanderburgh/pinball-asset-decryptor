/* codeselect.c - the boot-time code selector for Spike 2 (item 90).
 *
 * Shows one card per game image on the LCD (a row of up to four, a carousel
 * beyond that), moves the highlight with the flippers (or Service -/+),
 * confirms with START, with the lockdown-bar ACTION button or with Service
 * Select, boots the highlighted image when the countdown runs out, and writes
 * the chosen index to --out (and --last).
 * Exit 0 = a choice was written, 2 = no choice.
 *
 * Each card can carry a still picture (PNG), an animation (GIF, ticking only
 * while its card is highlighted), a music loop and a confirm sound of its
 * own; a move sound plays on every highlight change and a confirm sound - the
 * chosen card's when it has one, else the menu-wide one - plays TO COMPLETION
 * under the LOADING frame before the program exits. Every media failure is
 * non-fatal: the menu runs without the piece that failed.
 *
 *   --stream              no EGL: a TEST CARD's menu, live, for the app's Test card
 *                         tab (PAD-2726): every changed part of the screen, and the
 *                         sounds it starts and stops, on standard output
 *   --headless FILE.ppm   no EGL: run the loop, write the last menu frame as
 *                         a binary P6 PPM (and the LOADING frame beside it as
 *                         FILE.loading.ppm); with --input none the countdown
 *                         expires and the highlighted image is chosen.
 *   --snapshot FILE.ppm   render ONE menu frame - what the machine shows the
 *                         moment the menu appears - as a P6 PPM and exit 0,
 *                         with no display, input, audio, choice or last file:
 *                         the Multi-boot tab's preview. --highlight N picks
 *                         the card, --anim-frame N its animation frame, and
 *                         --frames K writes a WHOLE RUN of K frames from the
 *                         one load (FILE.ppm is then a "%d" pattern) - the
 *                         preview used to pay a process start, and a re-load
 *                         of every PNG, GIF and font, for each frame it showed.
 *
 * stdout lines are prefixed '[select] ' for the rig's event pane; stderr
 * (and --log) carry the diagnostics.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <errno.h>
#include <time.h>
#include <unistd.h>
#include <fcntl.h>
#include "conf.h"
#include "gfx.h"
#include "egl_stern.h"
#include "input.h"
#include "art.h"
#include "audio.h"
#ifdef SEL_S3_AMP
#include "s3amp.h"
#endif
#include "nvm.h"
#include "scores.h"
#include "codec.h"
#include "log.h"
#include "colour.h"
#include "settings.h"
#include "testpics.h"
#include "gstclip.h"
#include "motion.h"
#include "sprite.h"

#define VERSION "3.3"           /* Simon (2026-12-03): 3.3 reads edition=pad|... */

/* the card's paths.  Stern's unless the build says otherwise: the JJP build
 * (make PLATFORM=jjp) puts the selector under /jjpe/gen1/padselect and its
 * files where JJP keeps such things (Makefile) */
#ifndef DEF_CONF
#define DEF_CONF     "/usr/local/codeselect/images.conf"
#endif
#ifndef DEF_OUT
#define DEF_OUT      "/var/volatile/codeselect.choice"
#endif
#ifndef DEF_LAST
#define DEF_LAST     "/data/codeselect.last"
#endif
#ifndef DEF_FONT
#define DEF_FONT     "/usr/local/codeselect/font.ttf"
#endif
#ifndef DEF_MEDIA
#define DEF_MEDIA    "/usr/local/codeselect/media"
#endif
/* THE OPERATOR'S COLOUR CORRECTION (PAD-307): what Settings > Color
 * correction saves, per image device, on the card's writable /data beside the
 * last-choice file; select.sh hands it to --apply-color at boot */
#ifndef DEF_COLOUR_FILE
#define DEF_COLOUR_FILE "/data/codeselect.color"
#endif
#ifndef CARD_FONT
#define CARD_FONT    "/usr/local/spike/VeraMono.ttf"
#endif
#define BOOTDISP_CMD "/games/data/boot_display_cmd"
#define DEF_TIMEOUT  10
#ifndef DEF_VOLUME
#define DEF_VOLUME   50
#endif
/* THE MENU'S VOLUME CEILING AND ITS MEMORY (item 120).  Nothing - volume=,
 * --volume, the remembered level, the machine's own setting - takes the menu
 * above VOLUME_CEILING, and a conf's volume_max= can only lower it.  The JJP
 * build sets 40 (Makefile): a JJP machine runs its amplifiers at full while
 * the menu plays, so the menu's gain is all that stands between a music bed
 * and the speakers.  DEF_VOLFILE is where the level the front Volume+/-
 * buttons set is kept; empty (the Stern build) = not kept. */
#ifndef VOLUME_CEILING
#define VOLUME_CEILING 100
#endif
#ifndef DEF_VOLFILE
#define DEF_VOLFILE  ""
#endif
#ifndef VOL_STEP
#define VOL_STEP     5              /* one Volume+/- press (the JJP build: 10 of its 0-100) */
#endif
#define VOL_OSD_MS   2000           /* the indicator stays this long after the last press */
/* The indicator is up ONLY after a press.  v1.16.0 (PAD-219) opened every JJP
 * menu with it up for 3 s, to put the level on the glass while cooltoy's
 * Sonic was "at max" whatever the card said; once the scale itself was found
 * to be the cause David had it taken out again (Discord, 2026-09-26: "do we
 * really need the volume popup to come up every time the game starts?"). */
#define HEADLESS_W   1360
#define HEADLESS_H   768
#define MAX_VISIBLE  4              /* cards in a row; more = carousel */
/* the title + subtitle block under a card's picture, at 768 px: what the
 * picture must leave room for (selectmedia.py's TEXT_BLOCK - the two must
 * agree, it is how the tools know the panel's size) */
#define TEXT_BLOCK   118
/* the most frames an animation is read for: 5 s at 30 fps (selectmedia.py's
 * GIF_MAX_FRAMES - the two must agree); frames are decoded on demand, so
 * this bounds a file walk and a --frames run, not memory */
#define ANIM_MAX_FRAMES 150
#define CONFIRM_CAP_MS 8000
/* boot_menu=hidden: how long the start-up screen waits for the right flipper,
 * and what it says (Simon, 2026-11-22: "The short menu is OK at power up") */
#define PEEK_MS 2500
#ifdef SEL_COIN_DOOR
/* Spike 3 (PAD-2141): the coin door's SELECT opens it. The flippers answer only some 4 s after the
 * menu starts (input_s3bus.c: the node boards are switched on and reset first), later than this
 * screen lasts; held when they do answer, the right one opens it as well (PAD-2796) */
#define PEEK_TEXT "Hold SELECT on the coin door for the boot menu"
#define PEEK_EV   EV_SELECT
#define PEEK_EV2  EV_RIGHT
#define PEEK_KEY  "SELECT"
#define PEEK_NONE "SELECT"
#else
#define PEEK_TEXT "Hold the right flipper for the boot menu"
#define PEEK_EV   EV_RIGHT
#define PEEK_EV2  EV_RIGHT
#define PEEK_KEY  "the right flipper"
#define PEEK_NONE "right flipper"
#endif
/* select.sh --reboot's note: the game asked for the menu (CODESELECT_MENU_FLAG overrides) */
#define MENU_FLAG "/data/codeselect.menu"
/* the service menus' BOOT MENU / BOOT MENU TIMER: the card's one value, kept by padmenu.so (menu_rows=on) */
#define BOOT_FILE "/data/padmenu.boot"

/* The two footer lines, and the two long forms of the countdown line. Which
 * pair is drawn depends on whether this title HAS a lockdown-bar Action
 * button: see draw_menu(). They are named constants on their own lines so
 * anything outside this program that has to quote the footer (the GUI's
 * Multi-boot preview) can lift the text from here instead of retyping it. */
#ifdef SEL_COIN_DOOR
/* A Stern Spike 3 machine (PAD-1263, make PLATFORM=s3 and its preview build)
 * is worked from two places, and only one at a time: with the coin door shut
 * the flippers, START and ACTION (input_s3bus.c, PAD-2796), with it open the
 * coin door's NEXT / PREVIOUS / SELECT (stubs_s3.c), as the node boards then
 * have no power. The words follow whichever answers: `action` in this build
 * is 0 for the coin door, 1 for the flippers, and 2 for the flippers of a
 * cabinet with no ACTION button (action=off: the Star Wars Home Edition). */
#define BY_KEYS(action, door, both, flippers) ((action) == 2 ? (flippers) : (action) ? (both) : (door))
#define FOOT_START   "NEXT / PREVIOUS: choose      SELECT: boot"
#define FOOT_ACTION  "LEFT / RIGHT FLIPPER: choose      START or ACTION: boot"
#define FOOT_SETTINGS        "NEXT / PREVIOUS: choose      SELECT: settings"
#define FOOT_FLIPPERS "LEFT / RIGHT FLIPPER: choose      START: boot"
#define FOOT_SETTINGS_FLIPPERS "LEFT / RIGHT FLIPPER: choose      START: settings"
#define PRESS_FLIPPERS "press START to boot "
#define PRESS_SETTINGS_FLIPPERS "press START for the settings"
#define FOOT_SETTINGS_ACTION "LEFT / RIGHT FLIPPER: choose      START or ACTION: settings"
#define PRESS_START  "press SELECT to boot "
#define PRESS_ACTION "press START or ACTION to boot "
#define PRESS_SETTINGS        "press SELECT for the settings"
#define PRESS_SETTINGS_ACTION "press START or ACTION for the settings"
#else
#define BY_KEYS(action, none, both, flippers) ((action) ? (both) : (none))
#define FOOT_START   "LEFT / RIGHT FLIPPER: choose      START: boot"
#define FOOT_ACTION  "LEFT / RIGHT FLIPPER: choose      START or ACTION: boot"
/* ...and the menu's own footer while the SETTINGS tile is highlighted, which
 * opens rather than boots (PAD-307; a conf's own footer= is drawn as it is) */
#define FOOT_SETTINGS        "LEFT / RIGHT FLIPPER: choose      START: settings"
#define FOOT_SETTINGS_ACTION "LEFT / RIGHT FLIPPER: choose      START or ACTION: settings"
#define PRESS_START  "press START to boot "
#define PRESS_ACTION "press START or ACTION to boot "
/* ...and the same line on the SETTINGS tile, which boots nothing (PAD-307) */
#define PRESS_SETTINGS        "press START for the settings"
#define PRESS_SETTINGS_ACTION "press START or ACTION for the settings"
#endif
/* ...and the line across the top, which images.conf's heading= replaces. Same
 * reason it is a named constant here: the GUI offers it as the field's
 * placeholder rather than retyping it. */
#define DEF_HEADING  "SELECT GAME CODE"
/* ...and the FIRST WORD of the countdown line, which images.conf's
 * countdown_word= replaces (BEN, Discord, PAD-190: "have the option to change
 * this text in case you want something like 'Launching' or 'Booting'"). The
 * GUI offers this spelling as that field's placeholder, same as the heading. */
#define DEF_COUNTDOWN_WORD "starting"

struct opts {
    const char *conf, *out, *input, *nodebus, *spi, *padsw, *tables, *last, *log,
               *headless, *font, *preamble, *media, *audio, *audio_fmt, *audio_dump,
               *snapshot, *codec, *jjpio, *volume_file, *fast;
    /* PAD-307: the values file, and the boot hook's apply step:
     * --apply-color --image N --program PATH --to OUT */
    const char *colour_file, *apply_program, *apply_to;
    int apply_colour, apply_image;
    /* PAD-1194: the boot hook's high-score hand-over, no conf needed:
     * --scores-save --store DIR --to FILE | --scores-load --from FILE --store DIR */
    int scores_op;                      /* 0, 1 = save, 2 = load */
    const char *scores_store, *scores_from;
    /* --snapshot --screen settings|color|test [--screen-row N] [--screen-edit]:
     * a settings screen instead of the menu (tests, the preview, screenshots) */
    const char *screen;
    int screen_row, screen_edit;
    int stream;       /* --stream: the test card's menu as a picture stream (PAD-2726) */
    int canvas_w, canvas_h;             /* --stream's screen, --size WxH (HEADLESS_W x HEADLESS_H) */
    int learn;        /* --input jjpio: log the cabinet bytes whenever they change */
    int timeout;      /* -1 = from conf */
    int def;          /* -1 = from conf */
    int invert;       /* -1 = auto */
    int volume;       /* -1 = from conf */
    int anim_frame;   /* -1 = animate; else every animation shows this frame */
    int highlight;    /* --snapshot: the highlighted image; -1 = the conf default */
    int frames;       /* --snapshot: how many frames to write from one load (1) */
    /* THE TWO GROUP KNOBS, FOR TESTS AND PROOF RUNS ONLY (item 106).  Neither
     * is ever written to a card: a jukebox that always picked the same member
     * would look exactly like one that was working. */
    int highlight_card; /* --highlight-card: a CARD index, for a keeping group's card */
    const char *sheet;   /* --sheet-out: with --snapshot, also the pieces the menu moves (write_sheet) */
    const char *over;    /* --over-out: with --snapshot, also what lies over the clips (write_over) */
    const char *loading; /* --loading-out: with --snapshot, ALSO write the
                          * LOADING frame - the one the machine draws once the
                          * card is confirmed, which for a random card is the
                          * one moment the player is told what they got. */
    const char *roll_state; /* --roll-state: the roll's memory for a SNAPSHOT -
                       * what was booted last, and what each shuffle has dealt.
                       * A snapshot reads no last-choice file (it writes nothing
                       * and must not depend on the machine's memory), so a
                       * preview that wants the machine's OWN behaviour names a
                       * file of its own and this reads AND writes that one. */
    int pick;         /* boot this image instead of rolling; -1 = roll */
    int seed;         /* make the roll reproducible; -1 = stir it for real */
};

static volatile sig_atomic_t g_stop;

static void on_signal(int s)
{
    (void)s;
    g_stop = 1;
}

static void usage(FILE *f)
{
    fprintf(f,
        "codeselect " VERSION " - Spike 2 boot-time code selector\n"
        "  --conf PATH        images.conf (default " DEF_CONF ")\n"
        "  --out PATH         choice file, one line '<index>' (default " DEF_OUT ")\n"
        "  --input hw|padsw|jjpio|fast|pipe|none   button source (default hw; jjpio = a JJP machine's I/O\n"
        "                     board; fast = a Barrels of Fun machine's FAST Neuron; pipe =\n"
        "                     \"sw L|R|S 1|0\" lines on stdin, a Dutch Pinball machine's dpprocsw)\n"
        "  --nodebus DEV      node bus tty (default /dev/ttymxc1)\n"
        "  --spi DEV          cabinet spidev, 'none' disables (default /dev/spidev1.0)\n"
        "  --jjpio DEV        jjpio: the I/O board node (default /dev/jjpio100, then /dev/jjpio0)\n"
        "  --fast DEV         fast: the Neuron's NET port (default: ask every /dev/ttyACM* but the\n"
        "                     Audio Controller ID: and take the one answering ID:NET)\n"
        "  --learn            jjpio: log the four cabinet bytes whenever they change (calibration);\n"
        "                     fast: log every switch that changes\n"
        "  --padsw PATH       rig keyboard file (default $PAD_SW_SHM or /dump/padsw)\n"
        "  --tables PATH      switch_list.txt (default /dump/tables/$PAD_GAME/switch_list.txt)\n"
        "  --timeout SEC      countdown, 0 = wait for ever (overrides conf)\n"
        "  --last PATH        last-choice file (default " DEF_LAST ")\n"
        "  --default N        highlight when there is no last choice (overrides conf)\n"
        "  --log PATH         diagnostics: a fresh file each run (the previous run kept as PATH.1),\n"
        "                     at most 1 MiB per run; stderr always carries the same lines\n"
        "  --headless FILE.ppm  no EGL; write the final menu frame as a P6 PPM\n"
        "  --stream           a test card's conf only: no EGL; each changed part of the screen goes to\n"
        "                     standard output as a line 'F x y w h' and its RGBA pixels, each sound as\n"
        "                     'P file' and its stop as 'Q'; what is said goes to stderr; the end of\n"
        "                     standard input (--input pipe) ends it\n"
        "  --size WxH         --stream only: the screen's size (default 1360x768)\n"
        "  --snapshot FILE.ppm  render ONE menu frame as a P6 PPM and exit: no display, input,\n"
        "                     audio, choice or last file (the preview)\n"
        "  --highlight N      --snapshot only: the highlighted card (default conf default=, else 0;\n"
        "                     the last-choice file is never read)\n"
        "  --highlight-card N highlight CARD N (menu order) rather than an image; the only way\n"
        "                     to name a keeping group's card\n"
        "  --pick N           boot image N instead of rolling a group card's member (tests)\n"
        "  --seed N           make a group card's roll reproducible (tests)\n"
        "  --frames K         --snapshot only: write K frames (1-%d) from one load, starting at\n"
        "                     --anim-frame and stepping by one (wrapping); K > 1 makes the\n"
        "                     --snapshot value a printf pattern holding exactly one %%d, the\n"
        "                     frame number (default 1: one frame, the value used as it stands)\n"
        "  --over-out FILE.pam  --snapshot only: also write the menu with a see-through hole where\n"
        "                     each animated picture plays, so a page can play the clips behind it\n"
        "  --sheet-out FILE.pam  --snapshot only: also write the pieces the menu moves (each card, the\n"
        "                     highlight's frame, the arrows) and where they go, so a page can move them\n"
        "  --invert / --no-invert  rotate 180 degrees (default: auto from " BOOTDISP_CMD ")\n"
        "  --preamble min|full  node-bus bring-up to replay before scanning (default min)\n"
        "  --font PATH        TrueType font (default conf font=, " DEF_FONT ", " CARD_FONT ")\n"
        "  --media DIR        where the conf's media names live (default conf media=, " DEF_MEDIA ")\n"
        "  --audio auto|alsa|pulse|fifo:PATH|none  sound sink (default auto: pulse on a JJP build,\n"
        "                     then alsa, else $PAD_AUDIO_PLAY, else none)\n"
        "  --audio-fmt PATH   the rig's fmt file, gets '44100 2' (default $PAD_AUDIO_FMT)\n"
        "  --codec auto|off   auto = power the machine's codecs' line-out over i2c the way the game\n"
        "                     does, put back at exit (only when both SGTL5000s answer); off = leave them\n"
        "  --volume 0-100     software mix gain (overrides conf volume=, default %d)\n"
        "  --volume-file PATH jjpio: where the level the machine's Volume+/- buttons set is kept\n"
        "                     (default '" DEF_VOLFILE "'; '' = not kept); nothing passes %d\n"
        "  --anim-frame N     hold every animation at frame N instead of playing them (headless tests);\n"
        "                     with --snapshot: the highlighted card's frame (wraps), and the\n"
        "                     first of the --frames K run\n"
        "  --audio-dump FILE  raw s16le 44100 Hz stereo of everything mixed\n"
        "  --color-file PATH  the color correction set on this machine (default " DEF_COLOUR_FILE ")\n"
        "  --screen settings|color|test  --snapshot only: draw that settings screen instead of the menu,\n"
        "                     --screen-row N highlighted (--screen-edit: being changed)\n"
        "  --apply-color --image N --program PATH --to OUT   the boot hook's step: when the values\n"
        "                     file sets image N's colors, write a copy of PATH with them in its\n"
        "                     shaders to OUT; exit 0 = written, 1 = nothing to do, 2 = refused\n"
        "  --scores-save --store DIR --to FILE   the boot hook's step (PAD-1194): the high-score\n"
        "                     table of the store DIR (/data/nv/<title>) to FILE; --scores-load\n"
        "                     --from FILE --store DIR puts FILE's table into DIR as a new LKRAM\n"
        "                     generation; both: exit 0 = done, 1 = nothing to do, 2 = refused\n"
        "exit status: 0 = a choice was written, 2 = no choice\n", ANIM_MAX_FRAMES, DEF_VOLUME,
        VOLUME_CEILING);
}

/* With --frames K > 1 the --snapshot value is a printf PATTERN, so the caller
 * keeps its own file naming (the Multi-boot tab names its cache
 * frame_<fingerprint>_<highlight>_<n>.ppm). Exactly one conversion is allowed
 * and it must be a bare %d, the frame number: none would pile every frame into
 * one file, two would hand snprintf an argument it was never given, and a %s or
 * a width is a caller that believes this is a richer format than it is. "%%" is
 * a literal percent and does not count. 0 = usable, -1 = why, in err. */
static int check_frames_pattern(const char *p, char *err, int errlen)
{
    const char *s;
    int n = 0;
    for (s = p; *s; s++) {
        if (*s != '%') continue;
        if (s[1] == '%') { s++; continue; }
        if (!s[1]) {
            snprintf(err, (size_t)errlen, "--snapshot \"%s\" ends in a lone '%%'", p);
            return -1;
        }
        if (s[1] != 'd') {
            snprintf(err, (size_t)errlen,
                     "--snapshot \"%s\" holds '%%%c'; with --frames > 1 it is a printf pattern "
                     "taking exactly one bare '%%d' (the frame number) and '%%%%' for a percent",
                     p, s[1]);
            return -1;
        }
        n++;
        s++;
    }
    if (n != 1) {
        snprintf(err, (size_t)errlen,
                 "--snapshot \"%s\" holds %d '%%d'; with --frames > 1 it is a printf pattern "
                 "taking exactly one, the frame number", p, n);
        return -1;
    }
    return 0;
}

static int parse_args(struct opts *o, int argc, char **argv)
{
    int i;
    memset(o, 0, sizeof *o);
    o->conf = DEF_CONF;
    o->out = DEF_OUT;
    o->input = "hw";
    o->nodebus = "/dev/ttymxc1";
    o->spi = "/dev/spidev1.0";
    o->last = DEF_LAST;
    o->preamble = "min";
    o->audio = "auto";
    o->codec = "auto";
    o->timeout = -1;
    o->def = -1;
    o->invert = -1;
    o->volume = -1;
    o->anim_frame = -1;
    o->highlight = -1;
    o->frames = 1;
    o->highlight_card = -1;
    o->pick = -1;
    o->roll_state = NULL;
    o->seed = -1;
    o->colour_file = DEF_COLOUR_FILE;
    o->apply_image = -1;
    o->screen_row = -1;
    for (i = 1; i < argc; i++) {
        const char *a = argv[i];
        const char *v = i + 1 < argc ? argv[i + 1] : NULL;
#define ARG(name, field) if (!strcmp(a, name)) { if (!v) goto missing; o->field = v; i++; continue; }
        ARG("--conf", conf)
        ARG("--out", out)
        ARG("--input", input)
        ARG("--nodebus", nodebus)
        ARG("--spi", spi)
        ARG("--padsw", padsw)
        ARG("--tables", tables)
        ARG("--last", last)
        ARG("--log", log)
        ARG("--headless", headless)
        ARG("--snapshot", snapshot)
        ARG("--font", font)
        ARG("--preamble", preamble)
        ARG("--media", media)
        ARG("--audio", audio)
        ARG("--audio-fmt", audio_fmt)
        ARG("--audio-dump", audio_dump)
        ARG("--codec", codec)
        ARG("--jjpio", jjpio)
        ARG("--fast", fast)
        ARG("--volume-file", volume_file)
        ARG("--color-file", colour_file)
        ARG("--program", apply_program)
        ARG("--to", apply_to)
        ARG("--store", scores_store)
        ARG("--from", scores_from)
        ARG("--screen", screen)
#undef ARG
        if (!strcmp(a, "--stream")) { o->stream = 1; continue; }
        if (!strcmp(a, "--size")) {
            if (!v) goto missing;
            if (sscanf(v, "%dx%d", &o->canvas_w, &o->canvas_h) != 2 || o->canvas_w < 320 || o->canvas_h < 200
                || o->canvas_w > 4096 || o->canvas_h > 4096) {
                fprintf(stderr, "codeselect: --size %s: expected WxH\n", v);
                return -1;
            }
            i++;
            continue;
        }
        if (!strcmp(a, "--learn")) { o->learn = 1; continue; }
        if (!strcmp(a, "--apply-color")) { o->apply_colour = 1; continue; }
        if (!strcmp(a, "--scores-save")) { o->scores_op = 1; continue; }
        if (!strcmp(a, "--scores-load")) { o->scores_op = 2; continue; }
        if (!strcmp(a, "--image")) { if (!v) goto missing; o->apply_image = atoi(v); i++; continue; }
        if (!strcmp(a, "--screen-row")) { if (!v) goto missing; o->screen_row = atoi(v); i++; continue; }
        if (!strcmp(a, "--screen-edit")) { o->screen_edit = 1; continue; }
        if (!strcmp(a, "--timeout")) { if (!v) goto missing; o->timeout = atoi(v); i++; continue; }
        if (!strcmp(a, "--default")) { if (!v) goto missing; o->def = atoi(v); i++; continue; }
        if (!strcmp(a, "--volume")) { if (!v) goto missing; o->volume = atoi(v); i++; continue; }
        if (!strcmp(a, "--anim-frame")) { if (!v) goto missing; o->anim_frame = atoi(v); i++; continue; }
        if (!strcmp(a, "--highlight")) { if (!v) goto missing; o->highlight = atoi(v); i++; continue; }
        if (!strcmp(a, "--frames")) { if (!v) goto missing; o->frames = atoi(v); i++; continue; }
        if (!strcmp(a, "--highlight-card")) { if (!v) goto missing; o->highlight_card = atoi(v); i++; continue; }
        if (!strcmp(a, "--sheet-out")) { if (!v) goto missing; o->sheet = v; i++; continue; }
        if (!strcmp(a, "--over-out")) { if (!v) goto missing; o->over = v; i++; continue; }
        if (!strcmp(a, "--loading-out")) { if (!v) goto missing; o->loading = v; i++; continue; }
        if (!strcmp(a, "--roll-state")) { if (!v) goto missing; o->roll_state = v; i++; continue; }
        if (!strcmp(a, "--pick")) { if (!v) goto missing; o->pick = atoi(v); i++; continue; }
        if (!strcmp(a, "--seed")) { if (!v) goto missing; o->seed = atoi(v); i++; continue; }
        if (!strcmp(a, "--invert")) { o->invert = 1; continue; }
        if (!strcmp(a, "--no-invert")) { o->invert = 0; continue; }
        if (!strcmp(a, "--help") || !strcmp(a, "-h")) { usage(stdout); exit(0); }
        fprintf(stderr, "codeselect: unknown option %s\n", a);
        usage(stderr);
        return -1;
missing:
        fprintf(stderr, "codeselect: %s needs a value\n", a);
        return -1;
    }
    if (strcmp(o->input, "hw") && strcmp(o->input, "padsw") && strcmp(o->input, "jjpio")
        && strcmp(o->input, "fast") && strcmp(o->input, "pipe") && strcmp(o->input, "none")) {
        fprintf(stderr, "codeselect: --input must be hw, padsw, jjpio, fast, pipe or none\n");
        return -1;
    }
    if (strcmp(o->codec, "auto") && strcmp(o->codec, "off")) {
        fprintf(stderr, "codeselect: --codec must be auto or off\n");
        return -1;
    }
    if (strcmp(o->preamble, "min") && strcmp(o->preamble, "full")) {
        fprintf(stderr, "codeselect: --preamble must be min or full\n");
        return -1;
    }
    if (strcmp(o->audio, "auto") && strcmp(o->audio, "alsa") && strcmp(o->audio, "pulse") &&
        strcmp(o->audio, "none") && strncmp(o->audio, "fifo:", 5)) {
        fprintf(stderr, "codeselect: --audio must be auto, alsa, pulse, fifo:PATH or none\n");
        return -1;
    }
    if (o->snapshot && o->headless) {
        fprintf(stderr, "codeselect: --snapshot and --headless are exclusive\n");
        return -1;
    }
    if (o->highlight >= 0 && !o->snapshot) {
        fprintf(stderr, "codeselect: --highlight is only used with --snapshot\n");
        return -1;
    }
    if (o->frames < 1) {
        fprintf(stderr, "codeselect: --frames must be at least 1\n");
        return -1;
    }
    /* An animation is cut at ANIM_MAX_FRAMES when it is decoded, so a larger K
     * could only ask for frames that cannot exist - and every one of them is a
     * full redraw of the canvas. Refuse it here rather than spin. */
    if (o->frames > ANIM_MAX_FRAMES) {
        fprintf(stderr, "codeselect: --frames %d is more than the %d frames an animation can have\n",
                o->frames, ANIM_MAX_FRAMES);
        return -1;
    }
    if (o->frames > 1) {
        char perr[600];
        if (!o->snapshot) {
            fprintf(stderr, "codeselect: --frames > 1 is only used with --snapshot\n");
            return -1;
        }
        /* refused BEFORE a byte is written: a caller that got the pattern
         * wrong must not find half a run of files on disk */
        if (check_frames_pattern(o->snapshot, perr, sizeof perr) < 0) {
            fprintf(stderr, "codeselect: %s\n", perr);
            return -1;
        }
    }
    if (o->apply_colour && (o->apply_image < 0 || !o->apply_program || !o->apply_to)) {
        fprintf(stderr, "codeselect: --apply-color needs --image N, --program PATH and --to OUT\n");
        return -1;
    }
    if (o->scores_op && (!o->scores_store || (o->scores_op == 1 ? !o->apply_to : !o->scores_from))) {
        fprintf(stderr, "codeselect: --scores-save needs --store DIR and --to FILE, "
                "--scores-load --from FILE and --store DIR\n");
        return -1;
    }
    if (o->screen && !o->snapshot) {
        fprintf(stderr, "codeselect: --screen is only used with --snapshot\n");
        return -1;
    }
    if (o->volume > 100) o->volume = 100;
    return 0;
}

/* boot_display's option file: fgets(500), CR/LF/TAB -> space, strtok ' ',
 * the same parser as its argv; '-invert' = rotate the picture 180 degrees. */
static int detect_invert(void)
{
    FILE *f = fopen(BOOTDISP_CMD, "r");
    char line[500];
    char *tok, *s;
    int inv = 0;
    if (!f) return 0;
    if (fgets(line, sizeof line, f)) {
        for (s = line; *s; s++)
            if (*s == '\r' || *s == '\n' || *s == '\t') *s = ' ';
        for (tok = strtok(line, " "); tok; tok = strtok(NULL, " "))
            if (!strcmp(tok, "-invert")) inv = 1;
    }
    fclose(f);
    sel_log("%s: %s", BOOTDISP_CMD, inv ? "-invert found" : "no -invert");
    return inv;
}

static struct gfx_font *load_font(const struct opts *o, const struct conf *c, char *used, int usedlen)
{
    const char *cand[4];
    int n = 0, i;
    if (o->font) cand[n++] = o->font;
    if (*c->font) cand[n++] = c->font;
    cand[n++] = DEF_FONT;
    cand[n++] = CARD_FONT;
    for (i = 0; i < n; i++) {
        struct gfx_font *f = gfx_font_load(cand[i]);
        if (f) { snprintf(used, (size_t)usedlen, "%s", cand[i]); return f; }
        sel_log("font: %s not usable", cand[i]);
    }
    return NULL;
}

/* ------------------------------------------------------------- the layout */

/* The menu's colours are the THEME the conf picked (theme.h; the built-in
 * themes are themes.json, and 'midnight' there is the look this program had
 * before it could be chosen).  Every draw function reads them off the layout
 * it is handed, by role. */
#define TH(L, role) ((L)->th.rgb[TH_##role])

struct layout {
    float s;
    int n, vis, carousel;     /* images; visible full cards; n > MAX_VISIBLE */
    int margin, gap, top, ch, cw, pad, inner;
    int art_h;                /* the art panel's height; 0 = no art anywhere (v1 picture) */
    /* THE ONE TEXT SIZE every card's title and subtitle are drawn at
     * (images.conf's text_size=uniform, the default), measured over every card
     * by layout_text_px(); 0 = each card fits its own (text_size=per-card) */
    float tpx, spx;
    struct theme th;          /* the colours, resolved from the conf (theme_resolve) */
    int th_known;             /* the conf's theme name was a theme (else the default is up) */
    int th_set;               /* how many roles the conf's color_ keys replaced */
    int plain;                /* the moving menu's cards: every frame thin, the thick one is a sprite */
};

static void layout_compute(struct layout *L, const struct gfx *g, const struct conf *c)
{
    float s = (float)g->h / 768.0f;
    memset(L, 0, sizeof *L);
    L->s = s;
    L->n = c->ncards;
    L->carousel = c->ncards > MAX_VISIBLE;
    L->vis = L->carousel ? 3 : c->ncards;
    L->margin = (int)(60 * s);
    L->gap = (int)(36 * s);
    L->top = (int)(140 * s);
    L->ch = (int)(460 * s);
    L->cw = (g->w - 2 * L->margin - (L->vis - 1) * L->gap) / L->vis;
    L->pad = (int)(24 * s);
    L->inner = L->cw - 2 * L->pad;
    /* THE PICTURE IS THE CARD (David, 2026-09-03: "the most important
     * information is the image / video display, so let's maximize the
     * space used for that"): a 16:9 panel as wide as the card allows,
     * capped so the title + subtitle block below it still fits; the text
     * is then centred in what is left (draw_card).  selectmedia.py
     * mirrors this arithmetic (panel_geometry) to render clips at exactly
     * the size shown. */
    L->art_h = 0;
    if (conf_has_art(c)) {
        int by_width = L->inner * 9 / 16;
        int by_height = L->ch - 2 * L->pad - (int)(TEXT_BLOCK * s);
        L->art_h = by_width < by_height ? by_width : by_height;
    }
    L->th_set = theme_resolve(&L->th, c->theme, c->color, c->color_set, &L->th_known);
}

/* slot 0..vis-1 = the visible full cards; -1 and vis = the carousel's peeking
 * neighbours */
static int card_x(const struct layout *L, int slot)
{
    return L->margin + slot * (L->cw + L->gap);
}

/* which image sits in a slot */
static int slot_image(const struct layout *L, int hl, int slot)
{
    if (!L->carousel) return slot;
    return ((hl + slot - 1) % L->n + L->n) % L->n;
}

static void panel_rect(const struct layout *L, int slot, int *px, int *py, int *pw, int *ph)
{
    *px = card_x(L, slot) + L->pad;
    *py = L->top + L->pad;
    *pw = L->inner;
    *ph = L->art_h;
}

/* what shows of a tile inside its frame, and that opening's corner radius */
static void tile_rect(const struct layout *L, int slot, int on, int *px, int *py, int *pw, int *ph, int *r)
{
    int t = (int)((on && !L->plain ? 8 : 3) * L->s), rad = (int)(22 * L->s);
    *px = card_x(L, slot) + t;
    *py = L->top + t;
    *pw = L->cw - 2 * t;
    *ph = L->ch - 2 * t;
    *r = rad > t ? rad - t : 0;
}

/* --------------------------------------------------------------- media */

struct clip_cache {
    char name[CONF_STR];
    struct audio_clip *clip;
};

/* EVERYTHING BELOW COUNTS CARDS, NOT IMAGES (item 106).  A group card draws
 * one picture, plays one clip and has one confirm sound however many images
 * it can boot, so every per-card array here, and media_tick's moved[] flags,
 * are sized off CONF_MAX_CARDS and live on the stack or in one struct;
 * raising that cap is free up to the point where that stops being true.  The
 * image cap is a different and much larger number that does not reach here:
 * only the boot decision and the two index files still speak in images. */
_Static_assert(CONF_MAX_MENU >= 1 && CONF_MAX_MENU <= 257,
               "CONF_MAX_MENU sizes every per-card array in this file");

/* EVERY `image N` IN THIS FILE'S LOG IS A CARD INDEX from item 106 on.  The
 * wording is kept because the Multi-boot tab parses `anim: image N F frames`
 * and headless.sh greps `anim: cache on image N`; both of those already think
 * in rows, which are cards, so the number they read is the right one.  The
 * conf's own group lines are logged as `card K` and the boot decision as
 * `group: card K boots image N`, where `image` does mean an image. */
struct media {
    struct art_image *art[CONF_MAX_MENU];
    struct art_anim *anim[CONF_MAX_MENU];
    struct audio_clip *music[CONF_MAX_MENU];
    /* an image's OWN confirm sound (conf field 7); NULL = use ->confirm */
    struct audio_clip *own_confirm[CONF_MAX_MENU];
    struct audio_clip *move, *confirm;
    /* every WAV is decoded once and shared by name: at most one music and one
     * confirm per image, plus the two menu-wide sounds and the soundtrack */
    struct clip_cache cache[CONF_MAX_MENU * 2 + 3];
    const struct audio_clip *soundtrack;    /* under every card with no music of its own */
    int ncache;
    int n_art, n_anim, n_music, n_own_confirm, logged;
    /* EVERY animation plays, all the time (David, 2026-09-03: "all boot
     * selections should play video at the same time all the time (not
     * just when hovered)"): each keeps its own frame and the moment its
     * next one is due (sel_now_ms() values; 0 = not ticking: pinned, or
     * a still) */
    int frame[CONF_MAX_MENU];
    double due[CONF_MAX_MENU];
    /* ticks[i]: how many times clip i has advanced since media_start.
     * paints[i]: how many of those advances reached the repaint step.  TWO
     * counters, not one, because the past-32 bug moved the frame and then
     * dropped the repaint - a single "played" count would have read healthy
     * right through it.  With a correct tick the two are EQUAL; a clip whose
     * ticks climb while its paints stay at 0 is animating into a panel
     * nobody is drawing, which is the bug seen from the log. */
    int ticks[CONF_MAX_MENU];
    int paints[CONF_MAX_MENU];
    char dir[CONF_STR];
    /* the SETTINGS tile's card (PAD-307), or -1: its panel shows the test card */
    int settings_card;
    int testcard_card;            /* the TEST CARD ENTRY's card, or -1 */
    /* THE CARDS WHOSE PICTURE FILLS THE TILE (PAD-2788), their names drawn over it; art.h's
     * art_is_full says it from the file's name, so a card with a picture and an animation of
     * different kinds follows the one it shows */
    unsigned char full[CONF_MAX_MENU];
    /* THE PICTURE BEHIND THE MENU (PAD-2788), already cropped to the canvas and flattened on
     * the theme's background; NULL = that plain colour */
    struct gfx back;
    /* --over-out alone: every ANIMATED picture is drawn as this plain colour (1 black,
     * 2 white), which is how what lies over the clips is told from the clips */
    int solid;
};

static void media_path(const struct media *m, const char *name, char *out, int outlen)
{
    if (name[0] == '/') snprintf(out, (size_t)outlen, "%s", name);
    else snprintf(out, (size_t)outlen, "%s/%s", m->dir, name);
}

static struct audio_clip *media_clip(struct media *m, const char *name)
{
    char path[CONF_STR * 2 + 2], err[300];
    struct audio_clip *c;
    int i;
    if (!name || !*name) return NULL;
    for (i = 0; i < m->ncache; i++)
        if (!strcmp(m->cache[i].name, name)) return m->cache[i].clip;
    media_path(m, name, path, sizeof path);
    c = audio_load_wav(path, err, sizeof err);
    if (!c) sel_log("audio: %s", err);
    else sel_log("audio: %s: %d frames (%.2f s)", name, c->frames, c->frames / (double)AUDIO_RATE);
    if (m->ncache < (int)(sizeof m->cache / sizeof m->cache[0])) {
        snprintf(m->cache[m->ncache].name, CONF_STR, "%s", name);
        m->cache[m->ncache].clip = c;
        m->ncache++;
    }
    return c;
}

/* a full redraw copies these pixels where it used to fill a colour, so the picture is scaled
 * and cropped here, once */
static void backdrop_load(struct media *m, const char *name, int w, int h, unsigned rgb)
{
    char path[CONF_STR * 2 + 2], err[300];
    struct art_image *im;
    media_path(m, name, path, sizeof path);
    im = art_load_png(path, w, h, 1, err, sizeof err);
    if (!im) {
        sel_log("backdrop: cannot load %s (%s): the plain background is used", name, err);
        return;
    }
    if (gfx_init(&m->back, w, h) == 0) {
        gfx_fill(&m->back, rgb);
        gfx_blit_cover(&m->back, 0, 0, w, h, im->rgba, im->w, im->h, 0, 0, w, h, 0);
        sel_log("backdrop: %s %dx%d over %dx%d", name, im->w, im->h, w, h);
    } else {
        memset(&m->back, 0, sizeof m->back);
        sel_log("backdrop: out of memory: the plain background is used");
    }
    art_image_free(im);
}

/* the stills, the sounds, and the animations (frame 0 each; the rest decode
 * on demand as the menu ticks) */
#ifdef SEL_S3_AMP
/* does this card carry a sound at all?  One that does not leaves the amplifier alone */
static int conf_has_sound(const struct conf *c)
{
    int i;
    if (c->soundtrack[0] || c->sound_move[0] || c->sound_confirm[0]) return 1;
    for (i = 0; i < c->n; i++) if (c->img[i].music[0] || c->img[i].confirm[0]) return 1;
    for (i = 0; i < c->ncards; i++) {
        const struct conf_image *im = conf_card_face(c, i);
        if (im->music[0] || im->confirm[0]) return 1;
    }
    for (i = 0; i < c->ntest; i++) if (c->test[i].kind != TK_IMAGE && c->test[i].kind != TK_SCENE) return 1;   /* a clip may carry sound */
    return 0;
}
#endif

static void media_load(struct media *m, const struct conf *c, const struct layout *L, const struct gfx *g,
                       int with_audio)
{
    int i;
    char path[CONF_STR * 2 + 2], err[300];
    m->settings_card = c->settings_card;
    m->testcard_card = -1;
    for (i = 0; i < c->ncards; i++) if (conf_image_is_testcard(c, c->cards[i].image)) m->testcard_card = i;
    for (i = 0; i < c->ncards; i++) {
        const struct conf_image *im = conf_card_face(c, i);
        int full;
        if (im->art[0]) {
            media_path(m, im->art, path, sizeof path);
            full = art_is_full(im->art);
            m->art[i] = art_load_png(path, full ? L->cw : L->inner, full ? L->ch : L->art_h, full, err, sizeof err);
            if (m->art[i]) {
                m->full[i] = (unsigned char)full; m->n_art++; sel_log("art: image %d %s -> %dx%d", i, im->art, m->art[i]->w, m->art[i]->h); }
            else sel_log("art: cannot load %s (%s)", im->art, err);
        }
        if (im->anim[0]) {
            media_path(m, im->anim, path, sizeof path);
            full = art_is_full(im->anim);
            m->anim[i] = art_anim_open(path, full ? L->cw : L->inner, full ? L->ch : L->art_h, full,
                                       ANIM_MAX_FRAMES, err, sizeof err);
            if (m->anim[i]) {
                const struct art_anim *a = m->anim[i];
                int k, ms = 0;
                for (k = 0; k < a->n; k++) ms += a->delay_ms[k];
                m->full[i] = (unsigned char)full;
                m->n_anim++;
                sel_log("anim: image %d %d frames %dx%d, a %.1f s loop, decoded a frame at a time",
                        i, a->n, a->w, a->h, ms / 1000.0);
            }
            else sel_log("anim: cannot open %s (%s)", im->anim, err);
        }
        if (im->music[0] && with_audio) {
            m->music[i] = media_clip(m, im->music);
            if (m->music[i]) m->n_music++;
        }
        if (im->confirm[0] && with_audio) {
            m->own_confirm[i] = media_clip(m, im->confirm);
            if (m->own_confirm[i]) m->n_own_confirm++;
            else sel_log("confirm: image %d cannot use %s: the menu-wide sound is used instead", i, im->confirm);
        }
    }
    if (c->backdrop[0]) backdrop_load(m, c->backdrop, g->w, g->h, L->th.rgb[TH_BACKGROUND]);
    if (with_audio) {
        m->move = media_clip(m, c->sound_move);
        m->confirm = media_clip(m, c->sound_confirm);
        if (c->soundtrack[0] && (m->soundtrack = media_clip(m, c->soundtrack)) != NULL) {
            for (i = 0; i < c->ncards; i++) if (!m->music[i]) m->music[i] = (struct audio_clip *)m->soundtrack;
            sel_log("soundtrack: %s under every card without music of its own", c->soundtrack);
        }
    }
}

/* what is playing under the menu, and where the soundtrack was when it last stopped: a card
 * with music of its own, or a settings screen, interrupts it and it goes on from there */
struct music { int voice, song_pos; const struct audio_clip *clip; };

static void music_to(struct music *mu, struct audio *au, const struct media *m, const struct audio_clip *want)
{
    if (want == mu->clip) return;
    if (mu->voice >= 0) {
        if (mu->clip == m->soundtrack) mu->song_pos = audio_pos(au, mu->voice);
        audio_stop(au, mu->voice);
    }
    mu->clip = want;
    mu->voice = want ? audio_play_at(au, want, 1, want == m->soundtrack ? mu->song_pos : 0) : -1;
}

/* how long frame `frame` of an animation stays up: the loop's period for a
 * constant-rate clip, else that frame's own delay */
static double anim_step_ms(const struct art_anim *a, int frame)
{
    return a->period_ms > 0 ? (double)a->period_ms : (double)a->delay_ms[frame];
}

/* an animation that turned out shorter than its file said it was: said once */
static void media_check(const struct media *m, int i)
{
    struct art_anim *a = m->anim[i];
    if (a && a->err[0] && !a->err_said) {
        sel_log("anim: image %d stopped after %d frame(s): %s", i, a->n, a->err);
        a->err_said = 1;
    }
}

/* what the decoding cost, per animation that was played: on demand (the
 * menu's own thread) or the cache thread's fill */
static void media_stats(const struct media *m)
{
    int i;
    for (i = 0; i < CONF_MAX_MENU; i++) {
        const struct art_anim *a = m->anim[i];
        if (!a || !a->decodes) continue;
        if (a->caching)
            sel_log("anim: image %d: played %d drawn %d, %d of %d frames cached, %.2f ms each on the cache thread",
                    i, m->ticks[i], m->paints[i], art_anim_ready(a), a->n,
                    a->decodes ? a->decode_us / 1000.0 / a->decodes : 0.0);
        else
            sel_log("anim: image %d: played %d drawn %d, %d frame decodes, %.2f ms each",
                    i, m->ticks[i], m->paints[i], a->decodes, a->decode_us / 1000.0 / a->decodes);
    }
}

/* HOW LONG THE HIGHLIGHT MUST SIT STILL before the cache is re-aimed.  A
 * re-aim frees and allocates tens of megabytes, so doing one per keypress
 * would have a fast scroll thrashing the allocator and re-decoding clips it
 * is about to pass anyway.  Long enough to ride out a scroll, short enough
 * that a card you stop on is playing from RAM before you have read its
 * subtitle. */
#define CACHE_SETTLE_MS 200

/* PAD_ANIM_SETTLE_MS forces the settle, FOR THE TESTS.  The property worth
 * proving is that several moves inside ONE window produce ONE re-aim, and the
 * fastest a test can drive the switch block is about 320 ms a move - wider
 * than the shipped 200 ms, so at the real value every press legitimately gets
 * its own re-aim and the collapsing can never be seen.  The test widens the
 * window instead of the constant being chosen to suit it. */
static long long cache_settle_ms(void)
{
    const char *forced = getenv("PAD_ANIM_SETTLE_MS");
    if (forced && *forced) {
        long ms = strtol(forced, NULL, 10);
        if (ms >= 0) return (long long)ms;
    }
    return CACHE_SETTLE_MS;
}

/* The clips the cache budget should go to, NEAREST THE HIGHLIGHT FIRST:
 * hl, hl+1, hl-1, hl+2, hl-2 ... wrapping at both ends, which is the order
 * the carousel itself wraps in.  art_cache_set takes them in this order until
 * the budget is gone, so the cached set is a WINDOW around the card being
 * looked at and its size is whatever fits - never a number someone guessed,
 * and never images 0..k, which is what it used to be.  Writes n entries
 * (NULLs and stills included: the cache skips them). */
static int rank_by_distance(struct art_anim **out, struct art_anim *const *anim, int n, int hl)
{
    int d, k = 0;
    if (n <= 0) return 0;
    out[k++] = anim[hl];
    for (d = 1; d <= n / 2 && k < n; d++) {
        int r = (hl + d) % n, l = ((hl - d) % n + n) % n;
        out[k++] = anim[r];
        if (l != r && k < n) out[k++] = anim[l];
    }
    return k;
}

/* RAM for the frame cache: half of what the kernel calls available, capped
 * - the game's own working set is not running yet, and the cache is freed
 * before the game starts; 64 MB when /proc/meminfo cannot be read */
static size_t anim_cache_budget(void)
{
    FILE *f;
    char line[128];
    size_t avail_kb = 0, free_kb = 0, budget;
    /* PAD_ANIM_CACHE_MB forces the budget, FOR THE TESTS.  The interesting
     * behaviour of the cache is what it does when the budget runs out, and on
     * any machine a test can run on there is far too much memory for a
     * synthetic clip set to reach it - so without this the eviction path is
     * unreachable and the window around the highlight cannot be shown to
     * exist.  Never set on a card; the machine's own memory answers there. */
    const char *forced = getenv("PAD_ANIM_CACHE_MB");
    if (forced && *forced) {
        long mb = strtol(forced, NULL, 10);
        if (mb >= 0) return (size_t)mb * 1024 * 1024;
    }
    f = fopen("/proc/meminfo", "r");
    if (f) {
        while (fgets(line, sizeof line, f)) {
            unsigned long v;
            if (sscanf(line, "MemAvailable: %lu", &v) == 1) avail_kb = v;
            else if (sscanf(line, "MemFree: %lu", &v) == 1) free_kb = v;
        }
        fclose(f);
    }
    if (!avail_kb) avail_kb = free_kb;
    if (!avail_kb) return (size_t)64 * 1024 * 1024;
    budget = avail_kb * 1024 / 2;
    if (budget > (size_t)192 * 1024 * 1024) budget = (size_t)192 * 1024 * 1024;
    return budget;
}

static void media_log(struct media *m)
{
    int i, frames = 0;
    if (m->logged) return;
    for (i = 0; i < CONF_MAX_MENU; i++)
        if (m->anim[i]) frames += m->anim[i]->n;
    sel_log("media: %d art, %d anim (%d frames), %d music, %d card confirm, move=%s confirm=%s",
            m->n_art, m->n_anim, frames, m->n_music, m->n_own_confirm,
            m->move ? "y" : "n", m->confirm ? "y" : "n");
    m->logged = 1;
}

static void media_free(struct media *m)
{
    int i;
    for (i = 0; i < CONF_MAX_MENU; i++) {
        art_image_free(m->art[i]);
        art_anim_free(m->anim[i]);
    }
    for (i = 0; i < m->ncache; i++) audio_clip_free(m->cache[i].clip);
    if (m->back.px) gfx_free(&m->back);
}

/* the picture image i shows right now: its animation's current frame
 * (every card's plays, highlighted or not), else its still.  The frame is
 * DECODED HERE if it is not the one in hand (art.h) - the media set is
 * const to every draw, the decoder inside an animation is not. */
static const struct art_image *card_picture(const struct media *m, int i)
{
    struct art_anim *a = m->anim[i];
    if (a && a->n > 0) {
        int f = m->frame[i];
        return art_anim_frame(a, f < 0 ? 0 : f % a->n);
    }
    return m->art[i];
}

/* set every animation to frame f (wrapped): the pinned modes, and the
 * snapshot */
static void media_pin(struct media *m, int n, int f)
{
    int i;
    for (i = 0; i < n; i++) {
        struct art_anim *a = m->anim[i];
        m->frame[i] = (a && a->n > 0) ? ((f < 0 ? 0 : f) % a->n) : 0;
        m->due[i] = 0;
    }
}

/* start every animation at frame 0, its first tick a period from now */
static void media_start(struct media *m, int n, double now)
{
    int i;
    for (i = 0; i < n; i++) {
        struct art_anim *a = m->anim[i];
        m->frame[i] = 0;
        m->ticks[i] = 0;
        m->paints[i] = 0;
        m->due[i] = (a && a->n > 1) ? now + anim_step_ms(a, 0) : 0;
    }
}

/* Advance every animation that is due.  Sets moved[i] for each image whose
 * frame changed and returns how many did, so the caller can repaint just
 * those panels.  ON THE CLIP'S OWN TIMELINE, not the loop's: the swap paces
 * this loop to the LCD's vsync (16.7 ms), so 'now + delay' rounded EVERY
 * frame up to the next vsync and a 30 fps clip played at 24.  Due times
 * accumulate instead - late ticks catch up - and only a stall of more than
 * a frame is forgiven (the timeline restarts from now rather than
 * bursting).
 *
 * A FLAG ARRAY, not the `unsigned moved` bitmask this used to be: `1u << i`
 * is undefined from image 32 up, and it fails SILENTLY - image 32's clip
 * simply never repaints while every log line says the menu is healthy.  The
 * cap is 16 today so nothing could reach it, but item 106 raises
 * CONF_MAX_IMAGES well past 32 and must not inherit the trap. */
static int media_tick(struct media *m, int n, double now, unsigned char *moved)
{
    int i, nmoved = 0;
    for (i = 0; i < n; i++) {
        struct art_anim *a = m->anim[i];
        double step;
        moved[i] = 0;
        if (!a || a->n < 2 || m->due[i] <= 0 || now < m->due[i]) continue;
        m->frame[i] = (m->frame[i] + 1) % a->n;
        step = anim_step_ms(a, m->frame[i]);
        m->due[i] += step;
        if (now - m->due[i] > step) m->due[i] = now + step;
        m->ticks[i]++;
        moved[i] = 1;
        nmoved++;
    }
    return nmoved;
}

/* ----------------------------------------------------------------- draw */

/* THE TEST CARD ENTRY'S PICTURE (Simon, 2026-12-27: the multi-boot screen "shows nothing at
 * all for the test card image ... I want the blank area replaced with something less
 * boring").  Drawn once for the panel's size and kept: the menu redraws at every move. */
static void testcard_picture(struct gfx *g, int x, int y, int w, int h)
{
    static unsigned char *px;
    static int pw, ph;
    if (w < 8 || h < 8) return;
    if (!px || pw != w || ph != h) {
        free(px);
        px = malloc((size_t)w * (size_t)h * 4);
        if (!px) return;
        pw = w; ph = h;
        testpics_tile(px, w * 4, w, h);
    }
    gfx_blit(g, x, y, px, w, h);
}

static void draw_panel(struct gfx *g, const struct layout *L, const struct media *m,
                       int i, int slot, int on)
{
    int px, py, pw, ph;
    const struct art_image *pic;
    if (!L->art_h) return;
    panel_rect(L, slot, &px, &py, &pw, &ph);
    gfx_rect(g, px, py, pw, ph, on ? TH(L, CARD_HL) : TH(L, CARD));
    /* THE SETTINGS TILE'S PICTURE is the menu gear (PAD-307; David,
     * 2026-10-01: "it should have a default 'menu gear' icon on it"), drawn
     * here in the card's own title colour, so it needs no file on the card */
    if (i == m->settings_card) {
        int r = (ph < pw ? ph : pw) * 2 / 5;
        gfx_gear(g, px + pw / 2, py + ph / 2, r, on ? TH(L, TITLE_HL) : TH(L, TITLE));
        return;
    }
    if (m->solid && m->anim[i]) {
        const struct art_image *a = card_picture(m, i);
        if (a) gfx_rect(g, px + (pw - a->w) / 2, py + (ph - a->h) / 2, a->w, a->h, m->solid == 2 ? 0xffffff : 0);
        return;
    }
    pic = card_picture(m, i);
    if (!pic && i == m->testcard_card) {
        testcard_picture(g, px, py, pw, ph);
        return;
    }
    if (pic) gfx_blit(g, px + (pw - pic->w) / 2, py + (ph - pic->h) / 2, pic->rgba, pic->w, pic->h);
}

/* WHAT ONE CARD'S TEXT MEASURES: the title's size and the line (or two) it
 * breaks into, and the subtitle's size and its lines - in whichever layout is
 * up (the art layout leaves the text less room than the v1 picture did, so its
 * sizes are smaller).  ONE definition, because two callers ask the question
 * now: draw_card(), and layout_text_px() measuring the whole menu.
 *
 * `fix_t` / `fix_s` > 0 PIN the sizes (text_size=uniform): the title is then
 * wrapped at that size and never shrunk again, which is right because the size
 * handed in was measured over every card and is no bigger than this card's own.
 * 0 fits the card's own text, byte for byte what the menu always did. */
struct card_text {
    float tpx;                    /* the title's size... */
    int tl;                       /* ...how many lines it takes (1 or 2)... */
    char tlines[2][CONF_STR];     /* ...and what they say */
    float spx;                    /* the subtitle's size... */
    int nl;                       /* ...and its lines (up to 2 with art, 4 without) */
    char lines[4][CONF_STR];
};

static void card_text_measure(struct gfx_font *f, const struct layout *L,
                              const struct conf_image *im,
                              float fix_t, float fix_s, struct card_text *t)
{
    float s = L->s;
    float start_t = (L->art_h ? 48 : 62) * s, floor_t = (L->art_h ? 26 : 34) * s;
    float floor_w = (L->art_h ? 20 : 22) * s;     /* a WRAPPED title's floor */
    float start_s = (L->art_h ? 26 : 30) * s, floor_s = (L->art_h ? 20 : 22) * s;
    int maxsub = L->art_h ? 2 : 4, k;

    memset(t, 0, sizeof *t);
    t->tpx = fix_t > 0 ? fix_t : gfx_fit_px(f, im->title, L->inner, start_t, floor_t);
    if (gfx_text_width(f, t->tpx, im->title) <= L->inner) {
        t->tl = 1;
        snprintf(t->tlines[0], CONF_STR, "%s", im->title);
    } else {
        t->tl = gfx_wrap(f, t->tpx, im->title, L->inner, &t->tlines[0][0], CONF_STR, 2);
        if (fix_t <= 0)
            for (k = 0; k < t->tl; k++)
                t->tpx = gfx_fit_px(f, t->tlines[k], L->inner, t->tpx, floor_w);
    }
    t->spx = fix_s > 0 ? fix_s : gfx_fit_px(f, im->subtitle, L->inner * 2, start_s, floor_s);
    /* the subtitle is measured against two card widths and then wrapped to one:
     * a version line that takes two lines keeps its size */
    t->nl = gfx_wrap(f, t->spx, im->subtitle, L->inner, &t->lines[0][0], CONF_STR, maxsub);
}

/* THE MENU'S ONE TEXT SIZE (images.conf's text_size=uniform, the default).
 *
 * Every card fitting its own title made a card's text size a function of how
 * long its name happens to be: on a three-build menu the short names came up at
 * 48 px beside a long one shrunk to 36, which reads as a mistake rather than as
 * a design (BEN, Discord, 2026-09-20: "is there a way to make the font size
 * consistent across all images in a multiboot?").  So the two sizes are
 * measured over EVERY card - the carousel's off-screen ones as well, or
 * scrolling the row would change the size of the text - and the smallest any
 * card needs is the size all of them draw at.  A card with no subtitle at all
 * measures the starting size and so pulls nothing down.
 *
 * Nothing here can make text OVERFLOW a card: the size chosen is <= the size
 * every card already fits at, and each line still goes through gfx_ellipsize()
 * as it is drawn. */
static void layout_text_px(struct layout *L, struct gfx_font *f, const struct conf *c)
{
    int k;
    L->tpx = L->spx = 0;
    if (!c->text_uniform) return;
    for (k = 0; k < c->ncards; k++) {
        struct card_text t;
        card_text_measure(f, L, conf_card_face(c, k), 0, 0, &t);
        if (!L->tpx || t.tpx < L->tpx) L->tpx = t.tpx;
        if (!L->spx || t.spx < L->spx) L->spx = t.spx;
    }
}

/* whether card i's picture is up and fills its tile: a file that did not load leaves the
 * ordinary card, never a name over nothing */
static int card_fills(const struct media *m, int i)
{
    return m->full[i] && card_picture(m, i) != NULL;
}

/* the picture over everything inside the tile's frame.  It is laid out on the WHOLE tile and
 * the frame covers its edge, so the thicker frame of the highlighted card does not shift it. */
static void draw_full_picture(struct gfx *g, const struct layout *L, const struct media *m,
                              int i, int slot, int on)
{
    const struct art_image *pic = card_picture(m, i);
    int x, y, w, h, r;
    tile_rect(L, slot, on, &x, &y, &w, &h, &r);
    if (m->solid && m->anim[i]) {
        gfx_round_rect(g, x, y, w, h, r, m->solid == 2 ? 0xffffff : 0);
        return;
    }
    /* a see-through picture (a logo) shows the card, not the frame before it */
    gfx_round_rect(g, x, y, w, h, r, on ? TH(L, CARD_HL) : TH(L, CARD));
    gfx_blit_cover(g, card_x(L, slot), L->top, L->cw, L->ch, pic->rgba, pic->w, pic->h, x, y, w, h, r);
}

/* THE NAME'S COLOUR ON A PICTURE is the theme's when that is light enough to read inside the
 * dark outline; a light theme's dark ink gives way to white */
static unsigned ink_over_picture(unsigned rgb, int on)
{
    unsigned y = (((rgb >> 16) & 255) * 77 + ((rgb >> 8) & 255) * 150 + (rgb & 255) * 29) >> 8;
    if (y >= 130)                 /* a third of the way to white: a picture is busier than the card */
        return ((((rgb >> 16) & 255) * 2 + 255) / 3) << 16 | ((((rgb >> 8) & 255) * 2 + 255) / 3) << 8
               | ((rgb & 255) * 2 + 255) / 3;
    return on ? 0xffffff : 0xd4d8e0;
}

static void tile_text(struct gfx *g, struct gfx_font *f, float px, int cx, int baseline,
                      const char *s, unsigned rgb, int outline)
{
    if (outline > 0) gfx_text_center_outlined(g, f, px, cx, baseline, s, rgb, 0x101216, outline);
    else gfx_text_center(g, f, px, cx, baseline, s, rgb);
}

/* the ground every full draw starts on: the backdrop, or the theme's plain colour */
static void draw_ground(struct gfx *g, const struct media *m, unsigned rgb)
{
    if (m->back.px) gfx_copy(g, &m->back);
    else gfx_fill(g, rgb);
}

/* a line of words straight on the ground: outlined, as a filled tile's name is, over a backdrop */
static void ground_text(struct gfx *g, struct gfx_font *f, const struct media *m, float px, int cx,
                        int baseline, const char *s, unsigned rgb, int bright)
{
    int o = m->back.px ? (int)(px / 14) : 0;
    if (m->back.px && o < 2) o = 2;
    tile_text(g, f, px, cx, baseline, s, o ? ink_over_picture(rgb, bright) : rgb, o);
}

static void draw_card(struct gfx *g, struct gfx_font *f, const struct layout *L,
                      const struct conf *c, const struct media *m,
                      int i, int slot, int on)
{
    const struct conf_image *im = conf_card_face(c, i);
    float s = L->s;
    int x = card_x(L, slot), top = L->top, cw = L->cw, ch = L->ch, inner = L->inner;
    struct card_text t;
    int base, sub_y, k, line_h, full;
    /* every line below is drawn through gfx_ellipsize() into cut[]: wrapping
     * splits on spaces, so ONE long word (or a title with none) is still wider
     * than the card, and gfx_fit_px() bottoms out before it shrinks that far */
    char cut[CONF_STR + 8];

    /* NO 'IMAGE N' CAPTION on the card (David, 2026-09-03: "we don't need the
     * text 'Image 1', 'Image 2', etc. on each of the images. that is just
     * taking up extra space").  It named the SLOT, which the '< n / N >'
     * counter under the row and the titles already say; the row that carried
     * it is given back to the title and subtitle below. */
    gfx_round_frame(g, x, top, cw, ch, (int)(22 * s), (int)((on && !L->plain ? 8 : 3) * s),
                    on && !L->plain ? TH(L, FRAME_HL) : TH(L, FRAME), on ? TH(L, CARD_HL) : TH(L, CARD));

    /* THE MENU'S SIZES when it draws at one size, this card's own otherwise */
    card_text_measure(f, L, im, L->tpx, L->spx, &t);

    if (!L->art_h) {
        /* the v1 picture, byte for byte (bar the dropped caption) */
        base = top + (int)((t.tl == 2 ? 0.36f : 0.42f) * ch);
        /* ...except the SETTINGS tile, which has no picture panel here and
         * carries its gear anyway: the gear in the top half, the words below */
        if (conf_card_is_settings(c, i)) {
            int r = (int)(0.15f * ch);
            if (r > cw * 3 / 10) r = cw * 3 / 10;
            gfx_gear(g, x + cw / 2, top + (int)(0.30f * ch), r, on ? TH(L, TITLE_HL) : TH(L, TITLE));
            base = top + (int)(0.62f * ch);
        }
        for (k = 0; k < t.tl; k++) {
            gfx_ellipsize(f, t.tpx, t.tlines[k], inner, cut, sizeof cut);
            gfx_text_center(g, f, t.tpx, x + cw / 2, base + (int)(k * t.tpx * 1.15f), cut,
                            on ? TH(L, TITLE_HL) : TH(L, TITLE));
        }
        sub_y = base + (int)((t.tl - 1) * t.tpx * 1.15f) + (int)(62 * s);
        for (k = 0; k < t.nl; k++) {
            gfx_ellipsize(f, t.spx, t.lines[k], inner, cut, sizeof cut);
            gfx_text_center(g, f, t.spx, x + cw / 2, sub_y + (int)(40 * k * s), cut,
                            on ? TH(L, SUBTITLE_HL) : TH(L, SUBTITLE));
        }
        return;
    }

    /* the art layout: the panel on top, the text packed below it - or the picture over the
     * whole tile and the text, in the same place, on top of it */
    full = card_fills(m, i);
    if (full) draw_full_picture(g, L, m, i, slot, on);
    else draw_panel(g, L, m, i, slot, on);
    {
        /* THE TEXT IS CENTRED IN WHAT THE PICTURE LEAVES (David: "the rest
         * needs to be better vertically centered to look more
         * professional"): the title (one or two lines) and the subtitle (up
         * to two) are measured first, then the block is placed in the middle
         * of the zone between the panel and the card's bottom edge. */
        int zone_top = top + L->pad + L->art_h;
        int zone_h = (top + ch - L->pad) - zone_top;
        int title_h, sub_h, block_h, y0, gap = (int)(14 * s), o = (int)(2.5f * s + 0.5f);
        unsigned ink_t = on ? TH(L, TITLE_HL) : TH(L, TITLE), ink_s = on ? TH(L, SUBTITLE_HL) : TH(L, SUBTITLE);
        line_h = (int)(32 * s);
        title_h = (int)(t.tl * t.tpx * 1.15f);
        sub_h = t.nl ? gap + t.nl * line_h : 0;
        block_h = title_h + sub_h;
        y0 = zone_top + (zone_h - block_h) / 2;
        if (y0 < zone_top) y0 = zone_top;
        if (full && (im->title[0] || t.nl)) {
            int fx, fy, fw, fh, fr;
            tile_rect(L, slot, on, &fx, &fy, &fw, &fh, &fr);
            gfx_fade_down(g, fx, fy, fw, fh, fr, y0 - (int)(70 * s), y0 + block_h / 2, 96);
            ink_t = ink_over_picture(ink_t, on);
            ink_s = ink_over_picture(ink_s, on);
        }
        /* baselines: a line's ascent is ~0.93 of its size in this face */
        base = y0 + (int)(t.tpx * 0.93f);
        for (k = 0; k < t.tl; k++) {
            gfx_ellipsize(f, t.tpx, t.tlines[k], inner, cut, sizeof cut);
            tile_text(g, f, t.tpx, x + cw / 2, base + (int)(k * t.tpx * 1.15f), cut, ink_t, full ? o : 0);
        }
        sub_y = y0 + title_h + gap + (int)(t.spx * 0.93f);
        for (k = 0; k < t.nl; k++) {
            gfx_ellipsize(f, t.spx, t.lines[k], inner, cut, sizeof cut);
            tile_text(g, f, t.spx, x + cw / 2, sub_y + k * line_h, cut, ink_s, full ? (o > 2 ? o - 1 : o) : 0);
        }
    }
}

/* ", card K/M" for a plain card, and what the group is for a group card.  One
 * clause, used by both the snapshot line and the live menu's opening line.
 *
 * NOTHING IS ADDED TO A CONF WITH NO GROUPS, and that is deliberate: there the
 * card index and the image index are the same number, so the clause would say
 * nothing while changing a line the Multi-boot tab and eleven tests already
 * match on.  A card that reached this menu before item 106 gets byte-identical
 * output from it after. */
static void card_note(const struct conf *c, int hl, int ncards, char *out, int outlen)
{
    int nm = conf_card_nmembers(c, hl);
    if (conf_card_is_settings(c, hl))
        snprintf(out, (size_t)outlen, ", card %d/%d (settings)", hl + 1, ncards);
    else if (!c->ngroups)
        out[0] = 0;
    else if (conf_card_boots(c, hl) >= 0)
        snprintf(out, (size_t)outlen, ", card %d/%d", hl + 1, ncards);
    else
        snprintf(out, (size_t)outlen, ", card %d/%d (group %s, %d member%s)",
                 hl + 1, ncards, conf_card_face(c, hl)->title, nm, nm == 1 ? "" : "s");
}

/* WHICH MEMBER a group card boots (item 106).
 *
 * The member the last-choice file names is excluded, so a group of two or
 * more never repeats itself across two power-ups - the whole point of the
 * card is that it changes, and a fair coin would show the same set twice in a
 * row a quarter of the time.
 *
 * FOUR SOURCES ARE STIRRED because not one of them is good enough alone on
 * this machine: /dev/urandom is the real entropy but the card's 3.14 kernel
 * is asked best-effort and the read may not answer, CLOCK_MONOTONIC counts
 * only from power-up and a machine that boots cold reaches this menu at very
 * nearly the same nanosecond every time, time() is one value for a whole run,
 * and the pid barely moves in an init that starts the same processes in the
 * same order.  Taken at the CONFIRM moment rather than at start-up, so a
 * player who reads the menu for a while stirs it further.
 *
 * `seed` >= 0 (--seed, tests only) replaces the lot and makes the roll
 * reproducible.  `why` gets the clause the log prints. */
/* whether card `card` has image `img` among its members */
static int card_has_member(const struct conf *c, int card, int img)
{
    int k, n = conf_card_nmembers(c, card);
    for (k = 0; k < n; k++)
        if (conf_card_member(c, card, k) == img) return 1;
    return 0;
}

/* whether image `img` is in group `g`'s bag - what a shuffle has already dealt */
static int in_bag(const struct conf_bags *bags, int g, int img)
{
    int k;
    if (!bags || g < 0 || g >= CONF_MAX_GROUPS) return 0;
    for (k = 0; k < bags->n[g]; k++)
        if (bags->m[g][k] == img) return 1;
    return 0;
}

static int roll_member(const struct conf *c, int card, int last, int seed,
                       struct conf_bags *bags, char *why, int whylen)
{
    int cand[CONF_MAX_IMAGES], nc = 0, k, n = conf_card_nmembers(c, card);
    int roll = conf_card_roll(c, card), g = conf_card_group(c, card), dealt = 0;
    const char *src = "urandom+clock";
    unsigned s = 0;

    /* EXCLUDED BY DEVICE, not merely by index.  A KEEPING group's members also
     * have cards of their own, so the same build can be reached two ways - and
     * a player who has just booted it from its own card would otherwise have
     * the group hand it straight back, which is the one thing `not-last` -
     * and, since PAD-185, `shuffle` too - promises not to do. */
    {
        const char *lastdev = (last >= 0 && last < c->n) ? c->img[last].device : NULL;
        for (k = 0; k < n; k++) {
            int m = conf_card_member(c, card, k);
            if (roll == CONF_ROLL_SHUFFLE) {
                /* THE DECK: what has not been dealt since the last reshuffle.
                 * Every member comes up once before any of them comes round
                 * again, which is what "shuffle" means on a music player. */
                if (in_bag(bags, g, m)) { dealt++; continue; }
                /* ...AND NOT THE ONE IT BOOTED LAST EITHER.  A deck gives
                 * that for free inside itself and at the join (below), but
                 * NOT when the last boot came from the member's own card: a
                 * keeping group's builds are reachable both ways, and one
                 * booted the other way is not in this group's bag.  The
                 * dialog greys the `Never the one it booted last` tick on
                 * under a shuffle (PAD-185, BEN: "the last option by itself
                 * does not make sense to stand on its own"), so this is the
                 * promise it makes.  For a consuming group it changes
                 * nothing - the only way to have booted a member is to have
                 * been dealt it, and that put it in the bag. */
                if (m == last) continue;
                if (lastdev && *lastdev && !strcmp(c->img[m].device, lastdev)) continue;
                cand[nc++] = m;
                continue;
            }
            if (roll == CONF_ROLL_ANY) { cand[nc++] = m; continue; }
            if (m == last) continue;
            if (lastdev && *lastdev && !strcmp(c->img[m].device, lastdev)) continue;
            cand[nc++] = m;
        }
        /* THE DECK IS OUT: reshuffle, and deal anything but the one just had -
         * so the join between two decks does not repeat a member either. */
        if (roll == CONF_ROLL_SHUFFLE && nc == 0) {
            if (bags && g >= 0) bags->n[g] = 0;
            dealt = 0;
            for (k = 0; k < n; k++) {
                int m = conf_card_member(c, card, k);
                if (m == last) continue;
                if (lastdev && *lastdev && !strcmp(c->img[m].device, lastdev)) continue;
                cand[nc++] = m;
            }
        }
    }
    /* a one-member group, or a last choice that is the only member: the
     * exclusion has to give way, it never leaves the menu with nothing */
    if (nc == 0)
        for (k = 0; k < n; k++) cand[nc++] = conf_card_member(c, card, k);
    if (nc == 1) {
        snprintf(why, (size_t)whylen, "rolled from %s (%s): 1 candidate",
                 conf_card_face(c, card)->title, conf_roll_name(roll));
        if (roll == CONF_ROLL_SHUFFLE && bags && g >= 0 && bags->n[g] < CONF_MAX_IMAGES)
            bags->m[g][bags->n[g]++] = cand[0];
        return cand[0];
    }
    if (seed >= 0) {
        s = (unsigned)seed;
        src = "--seed";
    } else {
        /* open/read, not stdio: this is a character device, and a FILE* here
         * would put a 4 KB buffered read between the menu and four bytes it
         * actually needs. */
        struct timespec ts;
        unsigned char b[4];
        int fd = open("/dev/urandom", O_RDONLY);
        ssize_t got = fd >= 0 ? read(fd, b, sizeof b) : -1;
        if (fd >= 0) close(fd);
        if (got == (ssize_t)sizeof b)
            s = (unsigned)b[0] | ((unsigned)b[1] << 8) | ((unsigned)b[2] << 16) | ((unsigned)b[3] << 24);
        else {
            src = "clock";
            sel_log("group: /dev/urandom gave %ld byte(s) (%s): the clock seeds the roll",
                    (long)got, fd < 0 ? strerror(errno) : "short read");
        }
        if (clock_gettime(CLOCK_MONOTONIC, &ts) == 0)
            s ^= (unsigned)ts.tv_nsec ^ ((unsigned)ts.tv_sec << 16);
        s ^= (unsigned)time(NULL);
        s ^= (unsigned)getpid() << 7;
    }
    snprintf(why, (size_t)whylen, "rolled from %s (%s): %d candidate%s%s, %s",
             conf_card_face(c, card)->title, conf_roll_name(roll), nc,
             nc == 1 ? "" : "s",
             roll == CONF_ROLL_SHUFFLE && dealt ? " left in the deck" : "", src);
    k = cand[s % (unsigned)nc];
    if (roll == CONF_ROLL_SHUFFLE && bags && g >= 0 && bags->n[g] < CONF_MAX_IMAGES)
        bags->m[g][bags->n[g]++] = k;
    return k;
}

/* THE CAROUSEL'S ARROWS (C FB, PAD-135: "would it be more obvious there are
 * more than 3 versions if there were arrows left and right (but only if there
 * are more options available that cannot be displayed on one screen)").
 *
 * A chevron in the margin beside the cards - one each side, and ONLY on a
 * carousel, which is exactly the case where the flippers reach a card that is
 * not on the glass.  A menu whose cards all fit gets none: there would be
 * nothing for them to point at.
 *
 * Drawn a row at a time because gfx has no line primitive: the apex is at
 * (ax, cy) and each arm steps one pixel out per row, so a t-wide run at
 * (ax + dir*d, cy +/- d) covers a 45-degree stroke.  `dir` is +1 for arms that
 * open to the right (a chevron pointing LEFT) and -1 for the mirror.
 */
static void draw_chevron(struct gfx *g, int ax, int cy, int len, int t,
                         int dir, unsigned rgb)
{
    int d;
    if (len < 2 || t < 1)
        return;
    for (d = 0; d <= len; d++) {
        int x = ax + dir * d - (dir > 0 ? 0 : t - 1);
        gfx_rect(g, x, cy - d, t, 1, rgb);
        gfx_rect(g, x, cy + d, t, 1, rgb);
    }
}

/* the arrow in the words' colour, on a dark one two pixels bigger over a backdrop */
static void ground_chevron(struct gfx *g, const struct media *m, int ax, int cy, int len, int t,
                           int dir, unsigned rgb)
{
    if (m->back.px) {
        draw_chevron(g, ax - 3 * dir, cy, len + 2, t + 6, dir, 0x101216);
        rgb = ink_over_picture(rgb, 1);
    }
    draw_chevron(g, ax, cy, len, t, dir, rgb);
}

/* THE INSTRUCTIONS LINE this menu draws: the conf's own words when it set
 * footer= (BEN, PAD-190: "make the instructions also customizable and/or
 * visible"), else this program's own wording for the buttons the machine HAS.
 * An empty footer= is a CHOICE, as an empty heading= is - the line is left off
 * the glass - so "" and "the key was absent" are different answers and only
 * the absent one can still follow the Action button. */
/* do the live menu's words name the ACTION button - on Spike 3, the flippers and START with it? */
#ifdef SEL_COIN_DOOR
#define ACTION_WHAT "flippers and START"
static int names_action(const struct conf *c, const struct input *in)
{
    return input_has(in, EV_LEFT) && input_has(in, EV_START) ? (c->no_action ? 2 : 1) : 0;
}
#else
#define ACTION_WHAT "ACTION button"
static int names_action(const struct conf *c, const struct input *in)
{
    return !c->no_action && input_has(in, EV_ACTION);
}
#endif

static const char *menu_footer(const struct conf *c, int action)
{
    if (c->footer_set)
        return c->footer;
    return BY_KEYS(action, FOOT_START, FOOT_ACTION, FOOT_FLIPPERS);
}

/* THE COUNTDOWN LINE, built: "<word> <title> in <secs> s", or the title and
 * the seconds alone when the conf asked for no word at all (countdown_word=,
 * PAD-190 - the same "an empty value is a choice" rule heading= follows).
 * `secs` is a string so the caller can build the line's WIDEST form ("000")
 * as well as the one it is about to draw. */
static void countdown_text(char *out, int n, const char *word,
                           const char *title, const char *secs)
{
    if (word && *word)
        snprintf(out, n, "%s %s in %s s", word, title, secs);
    else
        snprintf(out, n, "%s in %s s", title, secs);
}

/* THE MENU IN PARTS, because a moving menu (PAD-2764) is made of them: what stands still while
 * the cards move, the words that follow the highlight, and the countdown.  draw_menu() puts
 * them together.  The words' two parts take `oy`, the canvas row their own canvas starts at. */
static void draw_menu_still(struct gfx *g, struct gfx_font *f, const struct layout *L,
                            const struct conf *c, const struct media *m, const char *sound_off)
{
    float s = L->s;
    int W = g->w;
    char buf[300], cut[300];

    draw_ground(g, m, TH(L, BACKGROUND));
    /* THE HEADING IS THE CONF'S when it set one (heading=), and it is then
     * somebody's own words rather than this program's constant - so it is
     * shrunk to the glass and cut with "..." like every other line that is not
     * ours.  A heading set to nothing at all leaves the top of the menu
     * empty on purpose. */
    {
        const char *head = c->heading_set ? c->heading : DEF_HEADING;
        const int wmax = W - (int)(80 * s);
        if (*head) {
            float hpx = gfx_fit_px(f, head, wmax, 60 * s, 30 * s);
            gfx_ellipsize(f, hpx, head, wmax, cut, sizeof cut);
            ground_text(g, f, m, hpx, W / 2, (int)(96 * s), cut, TH(L, HEADING), 1);
        }
    }

    /* THE WAY BACK, SAID ON THE GLASS.  Simon, 2026-11-22: "the only problem is
     * that users just won't know about this" - and David (PR #48 review): BACK
     * and the right flipper are a choice, named on the menu as such.  So a card
     * that says boot_menu= (the Multi-boot tab writes it) gets one small line
     * along the bottom naming each way back that is on; one with neither, none. */
    if (c->boot_menu_set) {
        const int back = c->back_hold > 0, flip = c->boot_menu != BOOT_MENU_MENU;
        buf[0] = 0;
        if (back && flip)
            snprintf(buf, sizeof buf, "To come back to this menu: hold the coin door BACK button %d s during a "
                     "game, or the right flipper %d s when no game is running", c->back_hold, c->flip_hold);
        else if (back)
            snprintf(buf, sizeof buf, "To come back to this menu: hold the coin door BACK button %d s during a game",
                     c->back_hold);
        else if (flip)
            snprintf(buf, sizeof buf, "To come back to this menu: hold the right flipper %d s when no game is running",
                     c->flip_hold);
        if (buf[0]) {
            const int wmax = W - (int)(40 * s);
            float px = gfx_fit_px(f, buf, wmax, 20 * s, 14 * s);
            gfx_ellipsize(f, px, buf, wmax, cut, sizeof cut);
            ground_text(g, f, m, px, W / 2, (int)(756 * s), cut, TH(L, FOOTER), 0);
        }
    }

    /* SOUND OFF, SAID ON THE GLASS.  The GNR's menu came up with no sound anyone
     * could hear (2026-09-14) and nothing on the machine said whether the sink had
     * opened at all; the log lives where no owner reads it.  So a menu that asked
     * for a sink and got none says why, small, along the top edge, LAST
     * (gfx_fill clears the canvas first) - only then:
     * --audio none, a snapshot, and the rig's fifo show nothing. */
    if (sound_off && *sound_off) {
        const int wmax = W - (int)(40 * s);
        float px;
        snprintf(buf, sizeof buf, "SOUND OFF: %s", sound_off);
        px = gfx_fit_px(f, buf, wmax, 20 * s, 14 * s);
        gfx_ellipsize(f, px, buf, wmax, cut, sizeof cut);
        ground_text(g, f, m, px, W / 2, (int)(30 * s), cut, TH(L, FOOTER), 0);
    }
}

/* the carousel's arrow on one side (-1 left, 1 right), its canvas starting at ox, oy */
static void draw_arrow(struct gfx *g, const struct layout *L, const struct media *m, int side, int ox, int oy)
{
    float s = L->s;
    /* an arrow over each peek, in the gap between it and the first full card: the one place
     * on the glass that is neither a card nor text.  Centred on the card row, so it reads as
     * "the flippers go this way" rather than as part of the footer. */
    int cy = L->top + L->ch / 2, len = (int)(26 * s), t = (int)(7 * s), inset = (L->gap - len) / 2;
    if (inset < 0) inset = 0;
    if (side < 0) ground_chevron(g, m, card_x(L, 0) - L->gap + inset - ox, cy - oy, len, t, +1, TH(L, HEADING));
    else ground_chevron(g, m, card_x(L, L->vis) - inset - ox, cy - oy, len, t, -1, TH(L, HEADING));
}

/* the counter and the instructions: the rows from WORDS_TOP to LINE_TOP */
#define WORDS_TOP 600
#define LINE_TOP  676
#define LINE_END  738
static void draw_menu_words(struct gfx *g, struct gfx_font *f, const struct layout *L,
                            const struct conf *c, const struct media *m, int hl, int action, int oy)
{
    float s = L->s;
    int W = g->w;
    char buf[300], cut[300];
    /* WHICH CARD OF HOW MANY, under the row - and only when the conf wants it
     * (counter=off, PAD-190: somebody whose menu is seven cards of their own
     * artwork does not need the menu counting them).  A carousel is the only
     * layout that has it: two to four cards are all on the glass at once. */
    if (L->carousel && c->counter) {
        snprintf(buf, sizeof buf, "<   %d / %d   >", hl + 1, L->n);
        ground_text(g, f, m, 26 * s, W / 2, (int)(626 * s) - oy, buf, TH(L, FOOTER), 0);
    }
    {
        const char *foot = conf_card_is_settings(c, hl) && !c->footer_set
                           ? BY_KEYS(action, FOOT_SETTINGS, FOOT_SETTINGS_ACTION, FOOT_SETTINGS_FLIPPERS)
                           : menu_footer(c, action);
        const int wmax = W - (int)(80 * s);
        if (*foot) {
            float fpx = gfx_fit_px(f, foot, wmax, 30 * s, 20 * s);
            gfx_ellipsize(f, fpx, foot, wmax, cut, sizeof cut);
            ground_text(g, f, m, fpx, W / 2, (int)(662 * s) - oy, cut, TH(L, FOOTER), 0);
        }
    }
}

/* THE COUNTDOWN LINE: the words into cut[], their size returned */
static float countdown_fit(struct gfx_font *f, const struct layout *L, const struct conf *c, int W,
                           int hl, int boots, int remain, int action, char *cut, int cutlen)
{
    float s = L->s, cpx;
    char buf[300], widest[300], press[300];
    const char *title = conf_card_face(c, boots)->title;
    /* "starting", not "booting" (PAD-141): the machine is already up, and
     * what the countdown ends in is the game starting.  It is the DEFAULT
     * rather than the only word since PAD-190 - countdown_word= replaces
     * it, and an empty one drops it altogether. */
    const char *word = c->countdown_word_set ? c->countdown_word
                                             : DEF_COUNTDOWN_WORD;
    const int wmax = W - (int)(80 * s);
    if (conf_card_is_settings(c, hl))
        snprintf(press, sizeof press, "%s", BY_KEYS(action, PRESS_SETTINGS, PRESS_SETTINGS_ACTION, PRESS_SETTINGS_FLIPPERS));
    else
        snprintf(press, sizeof press, "%s%s", BY_KEYS(action, PRESS_START, PRESS_ACTION, PRESS_FLIPPERS),
                 title);
    /* THE SIZE COMES FROM THE LONGEST FORM THIS LINE TAKES, which is the
     * 'press ...' one for the menu's own word but can be the countdown
     * for somebody else's ("Now launching" is longer than "press START to
     * boot").  Measured at three digits - the most timeout= takes - so
     * the size still does not wobble as they drop from 10 to 9.  Text
     * widths are proportional to px, so comparing at one size orders the
     * two at every size. */
    countdown_text(widest, sizeof widest, word, title, "000");
    if (gfx_text_width(f, 38 * s, press) > gfx_text_width(f, 38 * s, widest))
        snprintf(widest, sizeof widest, "%s", press);
    if (remain >= 0) {
        char secs[16];
        snprintf(secs, sizeof secs, "%d", remain);
        countdown_text(buf, sizeof buf, word, title, secs);
    } else
        snprintf(buf, sizeof buf, "%s", press);
    cpx = gfx_fit_px(f, widest, wmax, 38 * s, 24 * s);
    gfx_ellipsize(f, cpx, buf, wmax, cut, cutlen);
    return cpx;
}

/* action = this title has a lockdown-bar ACTION button the menu can read; 0
 * means the footer must not promise one.  `boots` is the card the countdown
 * boots: the highlighted one, except on the SETTINGS tile (PAD-307), which
 * boots nothing - there the countdown still ends in a game, the one the menu
 * opened on, so an unattended machine always plays. */
static void draw_menu_line(struct gfx *g, struct gfx_font *f, const struct layout *L,
                           const struct conf *c, const struct media *m,
                           int hl, int boots, int remain, int action, int oy)
{
    char cut[300];
    float px = countdown_fit(f, L, c, g->w, hl, boots, remain, action, cut, sizeof cut);
    ground_text(g, f, m, px, g->w / 2, (int)(718 * L->s) - oy, cut, TH(L, COUNTDOWN), 1);
}

/* Both bottom lines are SHRUNK and then CUT to the glass. Shrinking alone
 * was not enough: gfx_fit_px() floors at min_px and hands back that floor
 * whether or not the text fits, and a 199-character title (conf.h's limit)
 * is still about twice the panel wide at 24 px - so the line used to run
 * off both edges, which is exactly what gfx_text_center() does with
 * anything too wide. gfx_ellipsize() ends it "..." instead. The countdown
 * line is SIZED from the longest form it takes - whichever of the
 * 'press ...' one and the countdown at three digits is wider - so the
 * size does not wobble as the digits drop from 10 to 9, and somebody
 * else's countdown_word= is measured rather than assumed shorter than
 * ours; but each form is cut on its own, since the shorter one may still
 * fit whole.
 *
 * The footer names the buttons that EXIST. With no Action button resolved
 * - beatles has no lockdown row at all, and a menu still waiting for its
 * switch table has not resolved one either - promising "START or ACTION"
 * named a button nothing on this machine is wired to. */
static void draw_menu(struct gfx *g, struct gfx_font *f, const struct layout *L,
                      const struct conf *c, const struct media *m,
                      int hl, int boots, int remain, int action, const char *sound_off)
{
    float s = L->s;
    int slot;
    draw_menu_still(g, f, L, c, m, sound_off);
    if (L->carousel) {
        /* the neighbours-but-one peek in from the edges: frames only */
        gfx_round_frame(g, card_x(L, -1), L->top, L->cw, L->ch, (int)(22 * s), (int)(3 * s), TH(L, FRAME), TH(L, CARD));
        gfx_round_frame(g, card_x(L, L->vis), L->top, L->cw, L->ch, (int)(22 * s), (int)(3 * s), TH(L, FRAME), TH(L, CARD));
        draw_arrow(g, L, m, -1, 0, 0);
        draw_arrow(g, L, m, 1, 0, 0);
    }
    for (slot = 0; slot < L->vis; slot++) {
        int i = slot_image(L, hl, slot);
        draw_card(g, f, L, c, m, i, slot, i == hl);
    }
    draw_menu_words(g, f, L, c, m, hl, action, 0);
    draw_menu_line(g, f, L, c, m, hl, boots, remain, action, 0);
}

/* THE VOLUME INDICATOR (item 120): a panel over the middle of the card row
 * with the level in words and as a bar of VOL_STEP segments.  Drawn at 0 too:
 * the point is to show the operator the button worked when the speakers say
 * nothing (David, 2026-09-14: "show feedback on the screen that the volume
 * switches are reacting"). */
static void draw_volume(struct gfx *g, struct gfx_font *f, const struct layout *L,
                        int level, int cap)
{
    float s = L->s;
    int bw = (int)(600 * s), bh = (int)(150 * s);
    int x = (g->w - bw) / 2, y = L->top + (L->ch - bh) / 2;
    int nseg = cap > 0 ? (cap + VOL_STEP - 1) / VOL_STEP : 1;
    int lit = (level + VOL_STEP - 1) / VOL_STEP;
    int pad = (int)(28 * s), gap = (int)(6 * s);
    int sx = x + pad, sw = bw - 2 * pad, sy = y + (int)(88 * s), sh = (int)(36 * s);
    int k, segw;
    char buf[64];

    if (lit > nseg) lit = nseg;
    gfx_round_frame(g, x, y, bw, bh, (int)(20 * s), (int)(4 * s), TH(L, FRAME_HL), TH(L, CARD_HL));
    if (level > 0) snprintf(buf, sizeof buf, "VOLUME  %d / %d", level, cap);
    else snprintf(buf, sizeof buf, "VOLUME  OFF");
    gfx_text_center(g, f, 44 * s, g->w / 2, y + (int)(64 * s), buf, TH(L, TITLE_HL));
    segw = (sw - (nseg - 1) * gap) / nseg;
    for (k = 0; k < nseg; k++)
        gfx_rect(g, sx + k * (segw + gap), sy, segw, sh, k < lit ? TH(L, TITLE_HL) : TH(L, FRAME));
}

/* one Volume+/- press: to the next multiple of VOL_STEP that way, so a level
 * the conf left between two (17) lands on the ladder (20 up, 15 down) */
static int volume_step(int v, int dir, int cap)
{
    if (dir > 0) v = (v / VOL_STEP + 1) * VOL_STEP;
    else v = v > 0 ? (v - 1) / VOL_STEP * VOL_STEP : 0;
    return v > cap ? cap : v < 0 ? 0 : v;
}

/* the level on perm, once it has settled - never per press, and never when
 * nothing about it changed */
static void remember_volume(const char *path, int v, int base, int *saved)
{
    if (!path || !*path || v == *saved) return;
    if (conf_write_volume(path, v, base) == 0) {
        sel_log("volume: %d remembered in %s", v, path);
        *saved = v;
    } else {
        sel_log("volume: cannot write %s: %s (the level is not kept)", path, strerror(errno));
    }
}

/* WHAT THE LOADING FRAME SHOWS: the BUILD's own picture when the card knows
 * what that build looks like, else the card's.
 *
 * They are the same thing on an ordinary card.  On a RANDOM card they are not,
 * and the build's is the one worth showing: this frame is the one moment the
 * player is told which of them they got, so it should look like that one
 * (David, 2026-09-11: "on this loading screen, I want to see the random image
 * that was selected").  A member that keeps a card of its own has a picture
 * here; a member a consuming group swallowed has none, and the card's own
 * picture is then the only true answer. */
static const struct art_image *loading_picture(const struct conf *c,
                                               const struct media *m,
                                               int card, int boot)
{
    int own = conf_card_of_image(c, boot);
    if (own >= 0 && own != card && card_picture(m, own))
        return card_picture(m, own);
    return card_picture(m, card);
}

/* THE LOADING FRAME'S FIRST WORD: the owner's countdown_word= when they
 * wrote one of their own, so the countdown and the frame after it read alike
 * (BEN, Discord, PAD-195: "Loading Beatlemania in 30 s" became "LOADING
 * Beatlemania..." the moment the game was picked).  Our own "starting" and
 * no word at all keep the capitals this frame always had - a card that never
 * changed the word draws exactly what it did. */
static const char *loading_word(const struct conf *c)
{
    if (c->countdown_word_set && c->countdown_word[0]
        && strcmp(c->countdown_word, DEF_COUNTDOWN_WORD) != 0)
        return c->countdown_word;
    return "LOADING";
}

/* where the loading frame puts a picture of this size */
static void loading_place(const struct gfx *g, const struct art_image *pic, int *x, int *y, int *w, int *h)
{
    float s = (float)g->h / 768.0f;
    int room = (int)(360 * s);
    *w = pic->w;
    *h = pic->h;
    *y = (int)(200 * s);
    if (pic->h > room) {          /* as gfx_blit_fit fits it */
        *y = (int)(120 * s);
        if (*w > g->w) { *h = (int)((long long)*h * g->w / *w); *w = g->w; }
        if (*h > room) { *w = (int)((long long)*w * room / *h); *h = room; }
        *y += (room - *h) / 2;
    }
    *x = (g->w - *w) / 2;
}

/* the loading frame's words, `y` being the first line's baseline on THIS canvas */
static void draw_loading_words(struct gfx *g, struct gfx_font *f, const struct media *m, const struct theme *th,
                               float s, const char *word, const char *title, const char *subtitle, int y)
{
    char buf[300], cut[300];
    int wmax = g->w - (int)(80 * s);
    float px;
    snprintf(buf, sizeof buf, "%s %s...", word, title);
    px = gfx_fit_px(f, buf, wmax, 64 * s, 30 * s);
    gfx_ellipsize(f, px, buf, wmax, cut, sizeof cut);
    ground_text(g, f, m, px, g->w / 2, y, cut, th->rgb[TH_TITLE_HL], 1);
    /* AND THE SUBTITLE, which is where a jukebox keeps the difference.  Its
     * members are one title with different song sets, so the title alone says
     * "LOADING Godzilla Premium 1..." whichever one the roll landed on - and
     * this frame exists to tell the player which one they got. */
    if (subtitle && *subtitle) {
        float spx = gfx_fit_px(f, subtitle, wmax, 34 * s, 22 * s);
        gfx_ellipsize(f, spx, subtitle, wmax, cut, sizeof cut);
        ground_text(g, f, m, spx, g->w / 2, y + (int)(px * 1.25f), cut,
                    th->rgb[TH_SUBTITLE_HL], 0);
    }
}

/* the first line's baseline: under the picture, or the middle of the screen without one */
static int loading_baseline(const struct gfx *g, const struct art_image *pic)
{
    float s = (float)g->h / 768.0f;
    int room = (int)(360 * s), ph;
    if (!pic) return (int)(400 * s);
    ph = pic->h;
    if (ph <= room) return (int)(200 * s) + ph + (int)(90 * s);
    if (pic->w > g->w) ph = (int)((long long)ph * g->w / pic->w);
    return (int)(120 * s) + (ph > room ? room : ph) + (int)(90 * s);
}

/* the LOADING frame: the chosen card's picture (when it has one) above the
 * line; this frame stays on the LCD until the game's first frame */
static void draw_loading(struct gfx *g, struct gfx_font *f, const struct media *m, const struct theme *th,
                         const char *word, const char *title, const char *subtitle,
                         const struct art_image *pic)
{
    float s = (float)g->h / 768.0f;
    draw_ground(g, m, th->rgb[TH_BACKGROUND]);
    if (pic) {
        /* A TILE-HIGH PICTURE is shown whole, and small enough to leave the words room */
        int room = (int)(360 * s);
        if (pic->h > room) gfx_blit_fit(g, 0, (int)(120 * s), g->w, room, pic->rgba, pic->w, pic->h);
        else gfx_blit(g, (g->w - pic->w) / 2, (int)(200 * s), pic->rgba, pic->w, pic->h);
    }
    draw_loading_words(g, f, m, th, s, word, title, subtitle, loading_baseline(g, pic));
}

/* the slot image i is drawn in, or -1 when it is not on screen */
static int image_slot(const struct layout *L, int hl, int i)
{
    int slot;
    for (slot = 0; slot < L->vis; slot++)
        if (slot_image(L, hl, slot) == i) return slot;
    return -1;
}

/* THE CARD AN UNATTENDED MENU BOOTS when the highlight sits on the SETTINGS
 * tile (PAD-307): the one the menu opened on, which is the last choice or the
 * conf's default - never the tile, which boots nothing.  `opened` is that
 * card; a tile there (only a test's --highlight-card can do it) falls back to
 * the card of image 0. */
static int home_card(const struct conf *c, int opened)
{
    int k;
    if (!conf_card_is_settings(c, opened)) return opened;
    k = conf_card_of_image(c, 0);
    return k >= 0 ? k : 0;
}

/* EDITIONS, NO MENU (PAD-495, images.conf edition=): every image is an edition
 * of one game and the game's own EDITION setting picks, off the NVM mirror the
 * machine wrote when the operator last accepted it.  Nothing is drawn and no
 * button is read: the operator chose in the game's menu, and this boot is the
 * next power-up.  Whatever cannot be read boots edition 1, which is what the
 * game's own default says too.  Exit 0 with the choice written, as a confirm. */
/* Simon (2026-12-03): the runtime's settings file (pad_mode_runtime.c MSET_STATE), "<key> <value>" a line, written
 * whenever the operator changes one of PAD's shared settings - on sub-pages EDITION is one of them, so it takes no
 * spare row of its own. CODESELECT_PAD_STATE names another file (the tests). 0 = *v read */
#define ED_PAD_STATE "/dump/pad_settings.state"
static int pad_state_value(const char *key, int *v, char *from, size_t fromsz, char *why, size_t whysz)
{
    const char *path = getenv("CODESELECT_PAD_STATE");
    char line[256];
    size_t klen = strlen(key);
    FILE *f;
    if (!path || !*path) path = ED_PAD_STATE;
    snprintf(from, fromsz, "%s", path);
    f = fopen(path, "r");
    if (!f) {
        snprintf(why, whysz, "%s: %s", path, strerror(errno));
        return -1;
    }
    while (fgets(line, sizeof line, f)) {
        if (!strncmp(line, key, klen) && line[klen] == ' ') {
            char *end;
            long n = strtol(line + klen + 1, &end, 10);
            if (end != line + klen + 1) {
                fclose(f);
                *v = (int)n;
                return 0;
            }
        }
    }
    fclose(f);
    snprintf(why, whysz, "%s has no %s line yet", path, key);
    return -1;
}

static int edition_boot(const struct opts *o, const struct conf *c)
{
    char why[400] = "", from[600] = "";
    struct conf_bags bags;
    int v = -1, boot = 0, got;
    memset(&bags, 0, sizeof bags);
    got = c->ed_pad ? pad_state_value(c->ed_name, &v, from, sizeof from, why, sizeof why)
                    : nvm_read_value(c->ed_store, c->ed_key, &v, from, sizeof from, why, sizeof why);
    if (got != 0 && c->ed_pad) {
        /* no value yet (never changed in the service menu): the edition the card starts on */
        sel_log("edition: no EDITION in PAD's settings file (%s); the card's default, edition %d, boots",
                why[0] ? why : "unread", c->ed_default);
        v = c->ed_default;
        got = 0;
        snprintf(from, sizeof from, "the card's default");
    }
    if (got == 0) {
        if (v >= 1 && v <= c->ed_values && v <= c->n) {
            boot = v - 1;
            sel_log("edition: the machine's EDITION is %d of %d (%s)", v, c->ed_values, from);
        } else {
            sel_log("edition: the machine's EDITION reads %d, not one of 1-%d on this card (%s); "
                    "edition 1 boots", v, c->ed_values < c->n ? c->ed_values : c->n, from);
        }
    } else {
        sel_log("edition: no EDITION setting read (%s); edition 1 boots", why[0] ? why : "no store");
    }
    if (c->ed_values != c->n)
        sel_log("edition: the conf names %d editions and %d image line(s)", c->ed_values, c->n);
    if (conf_write_last(o->last, boot, -1, &bags) < 0)
        sel_log("cannot write %s: %s (continuing)", o->last, strerror(errno));
    if (conf_write_choice(o->out, boot) < 0) {
        sel_say("error: cannot write %s: %s", o->out, strerror(errno));
        return 2;
    }
    sel_say("chose %d %s (edition %d, by the machine's EDITION setting)", boot, c->img[boot].title, boot + 1);
    return 0;
}

/* --apply-color (PAD-307): the boot hook's step, once image N is mounted.
 * 0 = a copy of the program with the operator's numbers was written to --to
 * (bind it), 1 = nothing to do (the image is not adjustable, or nothing is
 * set, or what is set is what it was built with), 2 = refused (the program
 * keeps the colours it was built with). */
static int apply_colour_main(const struct opts *o, const struct conf *c)
{
    int i = o->apply_image, n;
    struct colour want;
    char msg[700], vals[200];
    if (i >= c->n) {
        sel_say("color: image %d is not on this card (%d images)", i, c->n);
        return 2;
    }
    if (!c->colour[i].set) {
        sel_say("color: image %d (%s) has no adjustable color profile: nothing to do", i, c->img[i].title);
        return 1;
    }
    if (!colour_file_get(o->colour_file, c->img[i].device, &want)) {
        sel_say("color: image %d (%s): nothing set on this machine in %s: as built", i,
                c->img[i].title, o->colour_file);
        return 1;
    }
    if (colour_equal(&want, &c->colour[i].built)) {
        sel_say("color: image %d (%s): what is set is what it was built with: as built", i, c->img[i].title);
        return 1;
    }
    colour_format(&want, vals, sizeof vals);
    n = colour_apply_program(o->apply_program, o->apply_to, &want, msg, sizeof msg);
    if (n < 0) {
        sel_say("color: image %d (%s): %s", i, c->img[i].title, msg);
        return 2;
    }
    sel_say("color: image %d (%s): %s -> %s with %s: %s", i, c->img[i].title, o->apply_program,
            o->apply_to, vals, msg);
    return 0;
}

/* -------------------------------------------------------------- snapshot */

static const char *media_dir(const struct opts *o, const struct conf *c)
{
    return o->media ? o->media : *c->media ? c->media : DEF_MEDIA;
}

/* --over-out: the menu with a HOLE where every animated picture shows, as an RGBA PAM, so the
 * Multi-boot tab can play the clips behind it: a picture that fills its tile has the name, the
 * shading and the rounded corners on top of it, and a clip laid over the frame would hide them.
 * Worked out rather than drawn twice: the same frame with the clips black, then white - what
 * differs is how much of a clip shows through. */
static int write_over(struct gfx *g, struct gfx_font *font, const struct layout *L, const struct conf *c,
                      struct media *m, int hl, int boots, int remain, int action,
                      const char *path, int invert)
{
    size_t n = (size_t)g->w * (size_t)g->h, i;
    unsigned char *dark = malloc(n * 4);
    FILE *f;
    int ok;
    if (!dark) return -1;
    m->solid = 1;
    draw_menu(g, font, L, c, m, hl, boots, remain, action, NULL);
    memcpy(dark, gfx_pixels(g, invert), n * 4);
    m->solid = 2;
    draw_menu(g, font, L, c, m, hl, boots, remain, action, NULL);
    m->solid = 0;
    {
        const unsigned char *light = gfx_pixels(g, invert);
        for (i = 0; i < n; i++) {
            unsigned char *d = dark + i * 4;
            const unsigned char *l = light + i * 4;
            int k, through = 0, a;
            for (k = 0; k < 3; k++) if (l[k] - d[k] > through) through = l[k] - d[k];
            a = 255 - through;
            for (k = 0; k < 3; k++) {
                int v = a ? (d[k] * 255 + a / 2) / a : 0;
                d[k] = (unsigned char)(v > 255 ? 255 : v);
            }
            d[3] = (unsigned char)a;
        }
    }
    f = fopen(path, "wb");
    if (!f) { free(dark); return -1; }
    fprintf(f, "P7\nWIDTH %d\nHEIGHT %d\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n", g->w, g->h);
    ok = fwrite(dark, 4, n, f) == n;
    free(dark);
    return fclose(f) == 0 && ok ? 0 : -1;
}

static int write_sheet(struct gfx *g, struct gfx_font *font, const struct layout *L, const struct conf *c,
                       struct media *m, const char *path);

/* --snapshot: the menu frame the machine shows the moment the menu appears -
 * the countdown at its full value - with EVERY card's animation at frame
 * --anim-frame (0 when unset; past the end each wraps to its own length),
 * cards without one showing their still, exactly as it does live. No
 * input backend, no audio (the WAVs are not even opened), nothing written but
 * the PPM(s). An animation is decoded up to the frame asked for and no
 * further (art.h: on demand).
 *
 * --frames K writes a WHOLE RUN of K frames - --anim-frame, then the next, and
 * the next, wrapping - out of that ONE load. The preview used to play an
 * animation by running this program once per frame, so a 16-frame run cost 16
 * qemu-user starts and 16 re-decodes of every PNG, GIF and font just to move
 * one panel; the draw is the only part that differs between them, and it is
 * the cheap part. K past the animation's length would only rewrite files this
 * same run has already written, and a card with no animation has nothing to
 * step at all, so both are trimmed here and said in the log - the caller reads
 * the real count off the 'frame F of N' it already parses.
 *
 * Returns the exit status: 0 = written, 2 = could not. */
static int snapshot_frame(const struct opts *o, const struct conf *c, struct gfx *g,
                          struct gfx_font *font, const struct layout *L, int hl, int hlimg,
                          const char *how, int timeout, int invert, const char *fontpath,
                          int action)
{
    struct media media;
    char path[600], cardinfo[CONF_STR + 64];
    int n = c->ncards, first = o->anim_frame > 0 ? o->anim_frame : 0, frames = 0;
    /* K == 1 is the old path to the byte: the --snapshot value is a file NAME,
     * never a pattern, so a name that happens to hold a '%' still works */
    int pattern = o->frames > 1, want = o->frames, k;

    memset(&media, 0, sizeof media);
    snprintf(media.dir, sizeof media.dir, "%s", media_dir(o, c));
    media_load(&media, c, L, g, 0);
    media_log(&media);
    /* the run's length and the 'frame F of N' on the line are the
     * HIGHLIGHTED card's; every animation is pinned at the frame asked for
     * (first + k), each wrapping to its own length - a card that is not
     * highlighted plays too, so it is drawn at that frame too */
    if (media.anim[hl]) frames = media.anim[hl]->n;
    if (!frames) {
        if (want > 1) {
            sel_log("snapshot: image %d has no animation: 1 frame, not %d", hl, want);
            want = 1;
        }
    } else {
        if (first >= frames)
            sel_log("snapshot: frame %d wraps to %d (image %d has %d frames)", first, first % frames, hl, frames);
        if (want > frames) {
            sel_log("snapshot: %d frames asked for, image %d has %d: %d written", want, hl, frames, frames);
            want = frames;
        }
    }
    for (k = 0; k < want; k++) {
        int pin = first + k;
        int frame = frames ? pin % frames : 0;
        int len = pattern ? snprintf(path, sizeof path, o->snapshot, frame)
                          : snprintf(path, sizeof path, "%s", o->snapshot);
        if (len < 0 || len >= (int)sizeof path) {
            sel_say("error: snapshot frame %d does not fit %d bytes of path", frame, (int)sizeof path - 1);
            media_free(&media);
            return 2;
        }
        char where[CONF_MAX_MENU * 24 + 8];
        int wn = 0, i;
        media_pin(&media, n, pin);
        draw_menu(g, font, L, c, &media, hl, conf_card_is_settings(c, hl) ? home_card(c, hl) : hl,
                  timeout > 0 ? timeout : -1, action, NULL);
        for (i = 0; i < n; i++) media_check(&media, i);
        if (gfx_write_ppm(g, path, invert) < 0) {
            sel_say("error: cannot write %s: %s", path, strerror(errno));
            media_free(&media);
            return 2;
        }
        /* WHERE EVERY ANIMATED CARD'S PICTURE IS in the PPM - `i:x,y,w,h`
         * per visible card with an animation, `;`-separated, `none` when
         * there is none - the frame blitted into its panel.  The Multi-boot
         * tab's Play lays each GIF's own frames over this one picture
         * instead of asking for a PPM per frame (150 of them at 3 MB each
         * was the alternative). */
        where[0] = 0;
        for (i = 0; i < n; i++) {
            const struct art_image *pic;
            int slot = image_slot(L, hl, i), px, py, pw, ph, rx, ry, rw, rh;
            if (!media.anim[i] || !L->art_h || slot < 0) continue;
            pic = card_picture(&media, i);
            if (!pic) continue;
            if (media.full[i]) {
                /* the whole tile, which the picture covers; --over-out's holes trim it */
                rx = card_x(L, slot); ry = L->top; rw = L->cw; rh = L->ch;
            } else {
                panel_rect(L, slot, &px, &py, &pw, &ph);
                rw = pic->w; rh = pic->h;
                rx = px + (pw - rw) / 2;
                ry = py + (ph - rh) / 2;
            }
            if (invert) { rx = g->w - rx - rw; ry = g->h - ry - rh; }
            wn += snprintf(where + wn, sizeof where - wn, "%s%d:%d,%d,%d,%d",
                           wn ? ";" : "", i, rx, ry, rw, rh);
            if (wn >= (int)sizeof where - 1) break;
        }
        /* WHICH CARD the highlighted image landed on.  `highlight` echoes the
         * IMAGE the caller asked for, because that is what --highlight,
         * default= and the choice file all speak; `card K/M` is where it
         * landed, which is a different number the moment a group card
         * swallows several images.  The tab's _SNAP_RE absorbs between the
         * two with .*?, and _SNAP_PICTURES_RE anchors on the tail: this sits
         * between them and touches neither. */
        card_note(c, hl, n, cardinfo, sizeof cardinfo);
        sel_say("snapshot: %s %dx%d, highlight %d (%s) from %s%s, frame %d of %d, timeout %d s, invert %d, font %s, media %s, footer \"%s\", pictures %s",
                path, g->w, g->h, hlimg, conf_card_face(c, hl)->title, how, cardinfo,
                frame, frames, timeout, invert,
                fontpath, media.dir, menu_footer(c, action), wn ? where : "none");
    }
    if (o->over && *o->over
        && write_over(g, font, L, c, &media, hl, conf_card_is_settings(c, hl) ? home_card(c, hl) : hl,
                      timeout > 0 ? timeout : -1, action, o->over, invert) < 0)
        sel_log("cannot write %s: %s", o->over, strerror(errno));
    /* a screen mounted upside down has its frames turned round: that preview cuts */
    if (o->sheet && *o->sheet && !invert && write_sheet(g, font, L, c, &media, o->sheet) < 0)
        sel_log("cannot write %s: %s", o->sheet, strerror(errno));
    /* THE LOADING FRAME, when it is asked for: what the machine draws the
     * moment the card is confirmed.  A RANDOM card ROLLS for it, because that
     * frame is the one place the player is told which build they got, and a
     * preview that showed a fixed member would be showing a lie.  Nothing else
     * of the confirm happens - no choice file, no last file, no sound, no
     * boot - so this stays what --snapshot is: a picture, and no side effect. */
    if (o->loading && *o->loading) {
        int boot = conf_card_boots(c, hl);
        char why[CONF_STR + 64], rolled[CONF_STR + 80];
        struct conf_bags bags;
        int lastimg = -1;
        rolled[0] = 0;
        memset(&bags, 0, sizeof bags);
        /* THE ROLL'S MEMORY, when the caller named a file for it.  Read before
         * and written after, so a preview rolls exactly as the machine does -
         * the same exclusion and the same deck - without ever touching the
         * machine's own file. */
        if (o->roll_state && *o->roll_state)
            lastimg = conf_read_last(o->roll_state, NULL, &bags);
        if (conf_card_group(c, hl) >= 0) {
            boot = o->pick >= 0 ? o->pick
                                : roll_member(c, hl, lastimg, o->seed, &bags,
                                              why, sizeof why);
            if (o->pick < 0) snprintf(rolled, sizeof rolled, " (%s)", why);
        }
        if (boot < 0) boot = 0;
        if (o->roll_state && *o->roll_state
            && conf_write_last(o->roll_state, boot, hl, &bags) < 0)
            sel_log("cannot write %s: %s", o->roll_state, strerror(errno));
        const struct art_image *pic = loading_picture(c, &media, hl, boot);
        int bx = 0, by = 0, bw = 0, bh = 0;
        draw_loading(g, font, &media, &L->th, loading_word(c),
                     c->img[boot].title, c->img[boot].subtitle, pic);
        if (pic) loading_place(g, pic, &bx, &by, &bw, &bh);
        if (gfx_write_ppm(g, o->loading, invert) < 0)
            sel_log("cannot write %s: %s", o->loading, strerror(errno));
        else
            sel_say("loading: %s %dx%d, card %d boots image %d (%s)%s, picture %d,%d,%d,%d words %d",
                    o->loading, g->w, g->h, hl + 1, boot, c->img[boot].title, rolled,
                    bx, by, bw, bh, loading_baseline(g, pic) - (int)(80 * L->s));
    }
    media_stats(&media);
    media_free(&media);
    return 0;
}

/* ------------------------------------------------------------------ main */

/* THE TEST CARD TAB'S LIVE PREVIEW (--stream, PAD-2726): the same loop as on the machine, its
 * screen written to standard output instead of a display.  Only what changed goes, so a still
 * menu sends nothing.  A reader that is behind holds the write up, and a clip then drops frames
 * as it does on a slow machine; a reader that is gone ends the program. */
static FILE *g_stream;

static void stream_lost(void)
{
    if (!g_stop) sel_log("stream: nobody is reading any more (%s)", strerror(errno));
    g_stop = 1;
}

static void stream_frame(struct gfx *g, const unsigned char *packed, int x, int y, int w, int h)
{
    size_t n = (size_t)w * (size_t)h * 4;
    (void)g;
    if (!packed || !n || g_stop) return;
    if (fprintf(g_stream, "F %d %d %d %d\n", x, y, w, h) < 0 || fwrite(packed, 1, n, g_stream) != n
        || fflush(g_stream)) stream_lost();
}

static void stream_sound(void *ctx, const char *file)
{
    (void)ctx;
    if (g_stop) return;
    if ((file ? fprintf(g_stream, "P %s\n", file) : fprintf(g_stream, "Q\n")) < 0 || fflush(g_stream)) stream_lost();
}

/* present whatever is dirty: one packed sub-rect upload, then a swap */
static void present(struct gfx *g, struct egl_stern *egl, int headless, int invert)
{
    int x, y, w, h;
    const unsigned char *packed = gfx_pack(g, invert, &x, &y, &w, &h);
    gfx_clean(g);
    if (g_stream) {
        stream_frame(g, packed, x, y, w, h);
        if (input_pipe_ended()) g_stop = 1;         /* the app closed it, or is gone */
    }
    if (headless) sel_sleep_ms(16);
    else egl_stern_frame(egl, packed, x, y, w, h);      /* swap EVERY frame */
}

/* ...the same, for the settings screens' own loop (settings.h) */
struct present_ctx {
    struct gfx *g;
    struct egl_stern *egl;
    int headless, invert;
};

static void present_cb(void *ctx)
{
    struct present_ctx *p = ctx;
    present(p->g, p->egl, p->headless, p->invert);
}

/* the test card's clip, drawn by the graphics chip (settings.h; the table, 2026-11-25) */
static int video_cb(void *ctx, const struct gclip_yuv *f, int x, int y, int w, int h)
{
    struct present_ctx *p = ctx;
    if (p->headless) return -1;
    if (!f) return egl_stern_video(p->egl, NULL, 0, 0, 0, 0, 0, 0, 0, 0, 0, p->invert);
    return egl_stern_video(p->egl, f->data, f->fourcc, f->w, f->h, f->stride, f->rows, x, y, w, h, p->invert);
}

/* CODESELECT_VIDEO_CPU=1: the CPU converts a clip, as before (to compare the two) */
static int video_gpu_wanted(int headless)
{
    const char *v = getenv("CODESELECT_VIDEO_CPU");
    return !headless && !(v && *v && *v != '0');
}

/* THE SCREEN TEXTURE, ONCE.  egl_stern_texture makes a new one every call; the
 * menu can now come up more than once in a run (back from the TEST CARD ENTRY,
 * or after the hidden start-up screen), so the second time the whole frame -
 * every screen here starts with a full gfx_fill - goes up as an ordinary present */
static int g_tex_made;

static void screen_texture(struct gfx *g, struct egl_stern *egl, int headless, int invert)
{
    if (headless) { gfx_clean(g); return; }
    if (!g_tex_made) {
        egl_stern_texture(egl, g->w, g->h, gfx_pixels(g, invert));
        g_tex_made = 1;
        gfx_clean(g);
    } else {
        present(g, egl, 0, invert);
    }
}

/* ------------------------------------------------------- the moving menu */

/* THE MENU GLIDES (PAD-2764).  A move is a frame every refresh, and a redraw with its upload is
 * too much for the machine's processor to do sixty times a second.  So while the cards move a
 * frame is a list of ready-made pictures (sprite.h): each card in its two looks, the frame that
 * marks the highlight on its own, and the words.  The cards near the highlight are drawn while
 * the menu rests.  When a move ends the menu is drawn the ordinary way, so what stands on the
 * glass is exactly what always did. */
#define SCENE_CARDS 8             /* kept ready: three each side of the highlight, and one */
#define SCENE_BUDGET_MS 6         /* drawing that may hold up one frame of a move */
#define SCENE_LOOK_MS 6           /* the buttons are looked at this often while the processor draws */
#define SCENE_SPRITES SPRITES_MAX

struct scene_card {
    int card;                     /* -1 = empty */
    int have[2], frame[2];        /* this look is drawn, and with which frame of its clip */
    long long used;
    struct pic look[2];           /* 0 off, 1 highlighted; both with the thin frame */
};

struct scene {
    int on;                       /* 0 = the menu cuts, as it did before */
    int ready;                    /* the canvases exist */
    int gpu;                      /* the graphics chip draws the list */
    struct motion mv;
    struct scene_card slot[SCENE_CARDS];
    struct pic still, words, line, arrow[2], ring, peek, body, ground;
    int words_hl, words_action, line_hl, line_remain, line_action;
    char still_off[200];          /* the SOUND OFF line the still part was drawn with */
    int still_ok, ground_ok;
    struct layout Lc;             /* one card alone on its own canvas */
    int ax[2], ay, pitch;
    struct sprite list[SCENE_SPRITES];
    int nlist;
    struct input *in;
    long long looked;
    int slow;                     /* moves in a row this machine could not draw */
    /* the move being drawn, for the log */
    int frames;
    long long began, last, worst, sent;
};

/* everything the menu is drawn from, handed round as one */
struct menu_now {
    struct gfx *g;
    struct gfx_font *f;
    const struct layout *L;
    const struct conf *c;
    struct media *m;
    struct egl_stern *egl;
    int headless, invert;
    int hl, boots, remain, action;
    const char *sound_off;
};

static int pic_new(struct pic *p, int w, int h)
{
    memset(p, 0, sizeof *p);
    return gfx_init(&p->g, w, h);
}

static void pic_free(struct pic *p)
{
    if (p->g.px) gfx_free(&p->g);
    memset(p, 0, sizeof *p);
}

static void scene_free(struct scene *s)
{
    int k;
    for (k = 0; k < SCENE_CARDS; k++) { pic_free(&s->slot[k].look[0]); pic_free(&s->slot[k].look[1]); }
    pic_free(&s->still); pic_free(&s->words); pic_free(&s->line);
    pic_free(&s->arrow[0]); pic_free(&s->arrow[1]);
    pic_free(&s->ring); pic_free(&s->peek); pic_free(&s->body); pic_free(&s->ground);
    s->ready = 0;
}

/* the canvases, once the menu is up; without the memory for them the menu cuts */
static void scene_make(struct scene *s, const struct menu_now *q)
{
    const struct layout *L = q->L;
    float k = L->s;
    int W = q->g->w, i, bad = 0, rad = (int)(22 * k), t = (int)(8 * k);
    s->Lc = *L;
    s->Lc.margin = s->Lc.top = 0;
    s->Lc.plain = 1;
    s->pitch = L->cw + L->gap;
    bad |= pic_new(&s->still, W, q->g->h);
    bad |= pic_new(&s->words, W, (int)(LINE_TOP * k) - (int)(WORDS_TOP * k));
    bad |= pic_new(&s->line, W, (int)(LINE_END * k) - (int)(LINE_TOP * k));
    bad |= pic_new(&s->ring, L->cw, L->ch);
    bad |= pic_new(&s->peek, L->cw, L->ch);
    bad |= pic_new(&s->body, L->cw, L->ch);
    bad |= q->m->back.px ? pic_new(&s->ground, W, q->g->h) : pic_new(&s->ground, 8, 8);
    for (i = 0; i < 2 && L->carousel; i++) bad |= pic_new(&s->arrow[i], L->gap + 2 * (int)(12 * k), (int)(80 * k));
    for (i = 0; i < SCENE_CARDS; i++) {
        s->slot[i].card = -1;
        if (i < L->n) { bad |= pic_new(&s->slot[i].look[0], L->cw, L->ch); bad |= pic_new(&s->slot[i].look[1], L->cw, L->ch); }
    }
    if (bad) {
        sel_log("motion: no memory for it, the menu cuts from card to card");
        scene_free(s);
        s->on = 0;
        return;
    }
    gfx_round_frame(&s->ring.g, 0, 0, L->cw, L->ch, rad, t, TH(L, FRAME_HL), TH(L, CARD_HL));
    gfx_round_clear(&s->ring.g, t, t, L->cw - 2 * t, L->ch - 2 * t, rad > t ? rad - t : 0);
    gfx_round_frame(&s->peek.g, 0, 0, L->cw, L->ch, rad, (int)(3 * k), TH(L, FRAME), TH(L, CARD));
    gfx_round_rect(&s->body.g, 0, 0, L->cw, L->ch, rad, TH(L, CARD_HL));
    if (!q->m->back.px) gfx_fill(&s->ground.g, TH(L, BACKGROUND));
    if (L->carousel) {
        s->ay = L->top + L->ch / 2 - (int)(40 * k);
        s->ax[0] = card_x(L, 0) - L->gap - (int)(12 * k);
        s->ax[1] = card_x(L, L->vis) - L->gap - (int)(12 * k);
        for (i = 0; i < 2; i++) draw_arrow(&s->arrow[i].g, L, q->m, i ? 1 : -1, s->ax[i], s->ay);
    }
    s->words_hl = s->line_hl = -1;
    s->ready = 1;
}

/* rows y0.. of the ground, on a canvas of their own */
static void ground_rows(struct gfx *to, const struct media *m, unsigned rgb, int y0)
{
    if (m->back.px) gfx_sprite(to, &m->back, 0, (float)y0, (float)to->w, (float)to->h, 0, 0, to->w, to->h, 1, 0, to->h);
    else gfx_fill(to, rgb);
}

/* the parts that follow the highlight and the clock; each only when it changed.  Returns
 * whether anything was drawn */
static int scene_words(struct scene *s, const struct menu_now *q)
{
    const struct layout *L = q->L;
    const char *off = q->sound_off ? q->sound_off : "";
    int drew = 0;
    if (!s->still_ok || strncmp(s->still_off, off, sizeof s->still_off - 1)) {
        snprintf(s->still_off, sizeof s->still_off, "%s", off);
        draw_menu_still(&s->still.g, q->f, L, q->c, q->m, q->sound_off);
        s->still_ok = 1;
        drew = 1;
    }
    if (s->words_hl != q->hl || s->words_action != q->action) {
        int y = (int)(WORDS_TOP * L->s);
        ground_rows(&s->words.g, q->m, TH(L, BACKGROUND), y);
        draw_menu_words(&s->words.g, q->f, L, q->c, q->m, q->hl, q->action, y);
        s->words_hl = q->hl;
        s->words_action = q->action;
        drew = 1;
    }
    if (s->line_hl != q->hl || s->line_remain != q->remain || s->line_action != q->action) {
        int y = (int)(LINE_TOP * L->s);
        gfx_clear(&s->line.g, 0, 0, s->line.g.w, s->line.g.h);
        draw_menu_line(&s->line.g, q->f, L, q->c, q->m, q->hl, q->boots, q->remain, q->action, y);
        s->line_hl = q->hl;
        s->line_remain = q->remain;
        s->line_action = q->action;
        drew = 1;
    }
    return drew;
}

static struct scene_card *scene_find(struct scene *s, int card)
{
    int k;
    for (k = 0; k < SCENE_CARDS; k++) if (s->slot[k].card == card) return &s->slot[k];
    return NULL;
}

/* is this look drawn, and with the picture its clip is at now? */
static int look_fresh(const struct scene_card *k, const struct media *m, int on)
{
    return k && k->have[on] && (!m->anim[k->card] || k->frame[on] == m->frame[k->card]);
}

/* draw one look of one card: the whole card the first time, then only the picture that moved */
static void scene_look(struct scene *s, const struct menu_now *q, int card, int on, long long now)
{
    struct scene_card *k = scene_find(s, card);
    struct gfx *g;
    int i;
    if (!k) {
        for (i = 0; i < SCENE_CARDS; i++)
            if (s->slot[i].look[0].g.px && (!k || s->slot[i].card < 0 || (k->card >= 0 && s->slot[i].used < k->used)))
                k = &s->slot[i];
        if (!k) return;
        k->card = card;
        k->have[0] = k->have[1] = 0;
    }
    k->used = now;
    if (look_fresh(k, q->m, on)) return;
    g = &k->look[on].g;
    if (k->have[on] && !card_fills(q->m, card)) {
        draw_panel(g, &s->Lc, q->m, card, 0, on);
    } else {
        if (!k->have[on]) gfx_clear(g, 0, 0, g->w, g->h);
        draw_card(g, q->f, &s->Lc, q->c, q->m, card, 0, on);
    }
    k->have[on] = 1;
    k->frame[on] = q->m->frame[card];
}

/* WHILE THE MENU RESTS, get the next move ready: one thing a pass, the nearest first, and sent
 * to the graphics chip there and then */
static void scene_prepare(struct scene *s, const struct menu_now *q, long long now)
{
    int d, k, on, n = q->L->n;
    struct pic *first[] = { &s->still, &s->words, &s->line, &s->ring, &s->peek, &s->arrow[0], &s->arrow[1] };
    if (!s->on) return;
    if (!s->ready) { scene_make(s, q); return; }
    if (scene_words(s, q) && !s->gpu) return;
    for (k = 0; s->gpu && k < (int)(sizeof first / sizeof *first); k++) {
        int x, y, w, h;
        if (first[k]->g.px && gfx_dirty(&first[k]->g, &x, &y, &w, &h)) { egl_stern_pic(q->egl, first[k]); return; }
    }
    for (d = 0; d <= 3 && d < n; d++)
        for (k = 0; k < (d ? 2 : 1); k++) {
            int i = q->hl + (k ? -d : d);
            struct scene_card *c;
            if (q->L->carousel) i = (i % n + n) % n;
            else if (i < 0 || i >= n) continue;
            if ((c = scene_find(s, i)) != NULL) c->used = now;
            for (on = 0; on < 2; on++) {
                if (c && c->have[on]) continue;
                scene_look(s, q, i, on, now);
                c = scene_find(s, i);
                if (s->gpu && c) egl_stern_pic(q->egl, &c->look[on]);
                return;
            }
        }
    if (q->m->back.px && !s->ground_ok) {
        gfx_copy(&s->ground.g, &q->m->back);
        if (s->gpu) egl_stern_pic(q->egl, &s->ground);
        s->ground_ok = 1;
    }
}

/* where a card's picture stands in its tile, x and y from the tile's corner; of a picture that
 * fills the tile the middle is shown */
static int picture_place(const struct layout *L, const struct media *m, int card, const struct art_image *pic,
                         int *x, int *y, int *w, int *h)
{
    int px, py, pw, ph, m7 = (int)(7 * L->s);
    if (card_fills(m, card)) {
        *x = *y = m7; *w = L->cw - 2 * m7; *h = L->ch - 2 * m7;
        return 1;
    }
    panel_rect(L, 0, &px, &py, &pw, &ph);
    *w = pic->w < pw ? pic->w : pw; *h = pic->h < ph ? pic->h : ph;
    *x = px - card_x(L, 0) + (pw - *w) / 2;
    *y = py - L->top + (ph - *h) / 2;
    return 0;
}

/* --sheet-out: THE PIECES THE MENU MOVES in one see-through picture (an RGBA PAM), and in its
 * header's comments where each one is and where it goes, so the Multi-boot tab's preview can
 * move them as scene_row() and scene_grow() do.  A card whose picture is a clip has a hole
 * where it plays: the page plays the clip behind it. */
static int write_sheet(struct gfx *g, struct gfx_font *font, const struct layout *L, const struct conf *c,
                       struct media *m, const char *path)
{
    struct scene s;
    struct menu_now q;
    struct gfx out, dark;
    float k = L->s;
    int W = g->w, H = g->h, cols = W / L->cw, cell = L->ch, n = L->n, i, on, x, y, tall = 0, ok;
    size_t at, all;
    FILE *f;
    memset(&s, 0, sizeof s);
    memset(&q, 0, sizeof q);
    q.g = g; q.f = font; q.L = L; q.c = c; q.m = m;
    s.on = 1;
    scene_make(&s, &q);
    if (!s.ready) return -1;
    if (cols < 1) cols = 1;
    for (i = 0; i < n; i++) {
        const struct art_image *pic = card_picture(m, i);
        if (pic && pic->h > tall) tall = pic->h;
    }
    if (tall > H) tall = H;
    /* the still part, the ground, one row of small pieces, the cards, the pictures */
    y = H * (m->back.px ? 2 : 1) + cell * (1 + (2 * n + cols - 1) / cols) + tall * n;
    if (gfx_init(&out, W, y) < 0) { scene_free(&s); return -1; }
    if (gfx_init(&dark, L->cw, L->ch) < 0) { gfx_free(&out); scene_free(&s); return -1; }
    f = fopen(path, "wb");
    if (!f) { gfx_free(&dark); gfx_free(&out); scene_free(&s); return -1; }
    gfx_clear(&out, 0, 0, W, y);
    fprintf(f, "P7\n# menu %d %d %d %d\n", W, H, n, L->carousel);
    fprintf(f, "# tile %d %d %d %d %d %d %d %d\n", L->cw, L->ch, L->top, s.pitch, card_x(L, 0),
            card_x(L, L->carousel ? 1 : 0), (int)(22 * k), L->art_h ? L->pad + L->art_h : (int)(8 * k));
    fprintf(f, "# words %d %d\n", (int)(WORDS_TOP * k), (int)(LINE_END * k));
    fprintf(f, "# ground %06x\n", TH(L, BACKGROUND) & 0xffffff);
    draw_menu_still(&s.still.g, font, L, c, m, NULL);
    gfx_blit(&out, 0, 0, s.still.g.px, W, H);
    y = H;
    if (m->back.px) {
        gfx_blit(&out, 0, y, m->back.px, W, H);
        fprintf(f, "# back 0 %d\n", y);
        y += H;
    }
    {
        struct { const char *name; struct pic *p; int x, y; } small[] = {
            { "ring", &s.ring, 0, 0 }, { "peek", &s.peek, 0, 0 }, { "body", &s.body, 0, 0 },
            { "left", &s.arrow[0], s.ax[0], s.ay }, { "right", &s.arrow[1], s.ax[1], s.ay } };
        for (x = 0, i = 0; i < 5; i++) {
            struct gfx *p = &small[i].p->g;
            int yy;
            if (!p->px) continue;
            if (x + p->w > W) { sel_log("the moving pieces do not fit %d pixels", W); break; }
            /* as they are, the see-through part too */
            for (yy = 0; yy < p->h && yy < cell; yy++)
                memcpy(out.px + ((size_t)(y + yy) * W + x) * 4, p->px + (size_t)yy * p->w * 4, (size_t)p->w * 4);
            fprintf(f, "# %s %d %d %d %d %d %d\n", small[i].name, x, y, p->w, p->h, small[i].x, small[i].y);
            x += p->w;
        }
        y += cell;
    }
    for (i = 0; i < n; i++)
        for (on = 0; on < 2; on++) {
            struct gfx *p = &s.slot[0].look[on].g;
            int slot = i * 2 + on, yy, xx, b;
            x = slot % cols * L->cw;
            gfx_clear(p, 0, 0, p->w, p->h);
            m->solid = 1;
            draw_card(p, font, &s.Lc, c, m, i, 0, on);
            if (m->anim[i]) {
                gfx_copy(&dark, p);
                gfx_clear(p, 0, 0, p->w, p->h);
                m->solid = 2;
                draw_card(p, font, &s.Lc, c, m, i, 0, on);
            }
            m->solid = 0;
            for (yy = 0; yy < p->h; yy++)
                for (xx = 0; xx < p->w; xx++) {
                    unsigned char *to = out.px + ((size_t)(y + slot / cols * cell + yy) * W + x + xx) * 4;
                    const unsigned char *l = p->px + ((size_t)yy * p->w + xx) * 4, *d;
                    int through = 0, a;
                    memcpy(to, l, 4);
                    if (!m->anim[i] || !l[3]) continue;
                    d = dark.px + ((size_t)yy * p->w + xx) * 4;
                    for (b = 0; b < 3; b++) if (l[b] - d[b] > through) through = l[b] - d[b];
                    if (!through) continue;
                    a = 255 - through;
                    for (b = 0; b < 3; b++) {
                        int v = a ? (d[b] * 255 + a / 2) / a : 0;
                        to[b] = (unsigned char)(v > 255 ? 255 : v);
                    }
                    to[3] = (unsigned char)(a * l[3] / 255);
                }
            fprintf(f, "# look%d %d %d %d\n", on, i, x, y + slot / cols * cell);
        }
    y += (2 * n + cols - 1) / cols * cell;
    for (i = 0; i < n; i++) {
        const struct art_image *pic = card_picture(m, i);
        int px, py, pw, ph, w, h, full;
        if (!pic || !L->art_h) continue;
        full = picture_place(L, m, i, pic, &px, &py, &pw, &ph);
        w = pic->w; h = pic->h;
        if (h > tall) { w = (int)((long long)w * tall / h); h = tall; }
        if (w > W) { h = (int)((long long)h * W / w); w = W; }
        {
            struct gfx one;
            int yy;
            if (gfx_init(&one, pic->w, pic->h) < 0) continue;
            gfx_clear(&one, 0, 0, pic->w, pic->h);
            if (w == pic->w && h == pic->h)
                for (yy = 0; yy < h; yy++) memcpy(out.px + (size_t)(y + yy) * W * 4, pic->rgba + (size_t)yy * w * 4, (size_t)w * 4);
            else {
                gfx_blit(&one, 0, 0, pic->rgba, pic->w, pic->h);
                gfx_sprite(&out, &one, 0, 0, (float)pic->w, (float)pic->h, 0, y, w, h, 1, 0, out.h);
            }
            gfx_free(&one);
        }
        fprintf(f, "# art %d %d %d %d %d %d %d %d %d %d\n", i, 0, y, w, h, px, py, pw, ph, full);
        if (m->anim[i]) {
            /* as snapshot_frame() says where a clip plays: the whole tile when it fills it */
            if (full) fprintf(f, "# clip %d 0 0 %d %d\n", i, L->cw, L->ch);
            else fprintf(f, "# clip %d %d %d %d %d\n", i, px, py, pw, ph);
        }
        y += h;
    }
    all = (size_t)W * (size_t)y * 4;
    fprintf(f, "WIDTH %d\nHEIGHT %d\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n", W, y);
    at = fwrite(out.px, 1, all, f);
    ok = at == all;
    gfx_free(&dark);
    gfx_free(&out);
    scene_free(&s);
    return fclose(f) == 0 && ok ? 0 : -1;
}

static void put_part(struct scene *s, struct pic *p, float sx, float sy, float sw, float sh,
                     int x, int y, int w, int h, float alpha)
{
    struct sprite *t;
    if (s->nlist >= SCENE_SPRITES || alpha <= 0.002f || w <= 0 || h <= 0 || sw <= 0 || sh <= 0) return;
    t = &s->list[s->nlist++];
    t->p = p;
    t->sx = sx; t->sy = sy; t->sw = sw; t->sh = sh;
    t->x = x; t->y = y; t->w = w; t->h = h;
    t->alpha = alpha > 1 ? 1 : alpha;
}

static void put_pic(struct scene *s, struct pic *p, int x, int y, float alpha)
{
    put_part(s, p, 0, 0, (float)p->g.w, (float)p->g.h, x, y, p->g.w, p->g.h, alpha);
}

/* a rounded picture of a card's size at any size: the corners kept, the rest stretched */
static void put_nine(struct scene *s, struct pic *p, int r, int x, int y, int w, int h)
{
    int sx[4] = { 0, r, p->g.w - r, p->g.w }, sy[4] = { 0, r, p->g.h - r, p->g.h };
    int dx[4] = { x, x + r, x + w - r, x + w }, dy[4] = { y, y + r, y + h - r, y + h };
    int i, j;
    for (j = 0; j < 3; j++)
        for (i = 0; i < 3; i++)
            put_part(s, p, (float)sx[i], (float)sy[j], (float)(sx[i + 1] - sx[i]), (float)(sy[j + 1] - sy[j]),
                     dx[i], dy[j], dx[i + 1] - dx[i], dy[j + 1] - dy[j], 1);
}

static int iround(float v) { return (int)(v < 0 ? v - 0.5f : v + 0.5f); }
static float lerp(float a, float b, float t) { return a + (b - a) * t; }

/* the whole screen with the highlight at `pos` cards.  `fresh` = every clip in sight must show
 * the picture it is at (the first frame: the glass shows that one now), or else what the
 * budget leaves room for. */
static void scene_row(struct scene *s, const struct menu_now *q, float pos, int fresh, long long now)
{
    const struct layout *L = q->L;
    int k0, k1, k, n = L->n, pass, lo = (int)pos - (pos < 0), drew = 0;
    long long t0 = sel_now_ms();
    k0 = L->carousel ? lo - 2 : 0;
    k1 = L->carousel ? lo + 3 : n - 1;
    /* what the frame needs, the cards nearest the highlight first */
    for (pass = 0; pass < 4; pass++)
        for (k = k0; k <= k1; k++) {
            float d = (float)k - pos;
            int i = (k % n + n) % n, on;
            if (d < 0) d = -d;
            if ((int)d != pass || (L->carousel && d >= 2)) continue;
            for (on = 0; on < 2; on++) {
                struct scene_card *c = scene_find(s, i);
                if (c) c->used = now;
                if ((on && d >= 1) || look_fresh(c, q->m, on)) continue;
                if (drew && !(fresh && c && c->have[on]) && sel_now_ms() - t0 >= SCENE_BUDGET_MS) continue;
                scene_look(s, q, i, on, now);
                drew = 1;
            }
        }
    s->nlist = 0;
    put_pic(s, &s->still, 0, 0, 1);
    put_pic(s, &s->words, 0, (int)(WORDS_TOP * L->s), 1);
    put_pic(s, &s->line, 0, (int)(LINE_TOP * L->s), 1);
    for (k = k0; k <= k1; k++) {
        float d = (float)k - pos, a = d < 0 ? -d : d;
        int i = (k % n + n) % n, x = L->carousel ? card_x(L, 1) + iround(d * (float)s->pitch) : card_x(L, k);
        struct scene_card *c = scene_find(s, i);
        if (x >= q->g->w || x + L->cw <= 0) continue;
        if (!c || !c->have[0]) { put_pic(s, &s->peek, x, L->top, 1); continue; }   /* a burst went past it */
        put_pic(s, &c->look[0], x, L->top, 1);
        if (a < 1 && c->have[1]) put_pic(s, &c->look[1], x, L->top, 1 - a);
        /* the cards at the edges stand as bare frames: the picture comes in with the card */
        if (L->carousel && a > 1.6f) put_pic(s, &s->peek, x, L->top, (a - 1.6f) / 0.4f);
    }
    put_pic(s, &s->ring, L->carousel ? card_x(L, 1) : card_x(L, 0) + iround(pos * (float)s->pitch), L->top, 1);
    if (L->carousel) for (k = 0; k < 2; k++) put_pic(s, &s->arrow[k], s->ax[k], s->ay, 1);
}

/* A TAP IS NEVER MISSED FOR A MOVE: where the processor draws, a frame can take longer than a
 * quick tap lasts, and a press counts from two looks at the button */
static void scene_listen(struct scene *s)
{
    long long now = sel_now_ms();
    if (now - s->looked < SCENE_LOOK_MS) return;
    s->looked = now;
    input_look(s->in, now);
}

/* the list on the glass: the graphics chip, or the canvas rows y0..y1-1 and an ordinary present */
static void scene_show(struct scene *s, const struct menu_now *q, int y0, int y1)
{
    int i;
    long long now;
    if (s->gpu && egl_stern_scene(q->egl, s->list, s->nlist, q->invert) < 0) s->gpu = 0;
    if (!s->gpu) {
        for (i = 0; i < s->nlist; i++) {
            const struct sprite *t = &s->list[i];
            gfx_sprite(q->g, &t->p->g, t->sx, t->sy, t->sw, t->sh, t->x, t->y, t->w, t->h, t->alpha, y0, y1);
            scene_listen(s);
        }
        present(q->g, q->egl, q->headless, q->invert);
    }
    now = sel_now_ms();
    if (s->frames && now - s->last > s->worst) s->worst = now - s->last;
    s->last = now;
    s->frames++;
}

static void scene_began(struct scene *s, const struct menu_now *q, long long now)
{
    s->frames = 0;
    s->worst = 0;
    s->began = now;
    s->sent = q->headless ? 0 : q->egl->uploaded;
}

/* one line a move, so a log from a real machine says how smooth it was there */
static void scene_ended(struct scene *s, const struct menu_now *q, const char *what)
{
    sel_log("motion: %s %d frames in %lld ms, longest %lld ms, %lld KB sent, by the %s", what, s->frames,
            s->last - s->began, s->worst, q->headless ? 0 : (q->egl->uploaded - s->sent) / 1024,
            s->gpu ? "graphics chip" : "processor");
}

/* one frame of the move.  0 = the move is over and the menu is to be drawn as it rests */
static int scene_move(struct scene *s, const struct menu_now *q, long long now)
{
    int first = !s->frames;
    if (motion_done(&s->mv, now)) {
        /* A MACHINE THAT CANNOT DRAW IT does not get a stutter in place of the cut: three
         * moves in a row at under about fifteen pictures a second end it */
        s->slow = s->frames < 3 ? s->slow + 1 : 0;
        scene_ended(s, q, q->L->carousel ? "scroll" : "slide");
        if (s->slow >= 3) { s->on = 0; sel_log("motion: too slow here, the menu cuts from card to card"); }
        motion_rest(&s->mv, q->L->n, q->L->carousel, q->hl);
        return 0;
    }
    scene_words(s, q);
    scene_row(s, q, motion_pos(&s->mv, now), first, now);
    scene_show(s, q, q->L->top, (int)(LINE_END * q->L->s));
    return 1;
}

/* THE COUNTDOWN'S LAST SECONDS BEAT: the line alone, on the canvas of the resting menu.  `ms`
 * since its number changed.  The last picture of a beat is the line as it always was. */
static void scene_beat(struct scene *s, const struct menu_now *q, long long ms)
{
    const struct layout *L = q->L;
    float z = motion_pulse(ms);
    int y0 = (int)(LINE_TOP * L->s), W = q->g->w, h = s->line.g.h, w1, h1, room;
    char cut[300];
    scene_words(s, q);
    gfx_sprite(q->g, &s->still.g, 0, (float)y0, (float)W, (float)h, 0, y0, W, h, 1, 0, q->g->h);
    /* a line that fills the screen has no room to grow into */
    room = gfx_text_width(q->f, countdown_fit(q->f, L, q->c, W, q->hl, q->boots, q->remain, q->action, cut, sizeof cut), cut);
    if (room > 0 && z * (float)room > (float)W - 20 * L->s) z = ((float)W - 20 * L->s) / (float)room;
    if (z < 1) z = 1;
    w1 = iround((float)W * z);
    h1 = iround((float)h * z);
    gfx_sprite(q->g, &s->line.g, 0, 0, (float)W, (float)h, (W - w1) / 2, y0 + (h - h1) / 2, w1, h1, 1, y0, y0 + h);
}

/* START: the chosen card grows until it is the loading screen.  Its frame and its ground grow
 * with it, its picture goes to where the loading screen has it, and the words change over.
 * `pump` runs the sound between frames. */
static void scene_grow(struct scene *s, const struct menu_now *q, struct audio *au, int card,
                       const struct art_image *pic, const char *word, const char *title, const char *subtitle)
{
    const struct layout *L = q->L;
    const struct art_image *own = card_picture(q->m, card);
    struct pic a, b, w;
    struct scene_card *c;
    float k = L->s, pos = s->mv.to;
    long long t0;
    int W = q->g->w, H = q->g->h, x0, y, rad = (int)(22 * k), full = card_fills(q->m, card);
    int bx = 0, by = 0, bw = 0, bh = 0, ax, ay, aw, ah, base = loading_baseline(q->g, pic), wy = base - (int)(80 * k), nrow;
    memset(&a, 0, sizeof a);
    memset(&b, 0, sizeof b);
    memset(&w, 0, sizeof w);
    if (!s->on || !s->ready) return;
    /* the pictures it needs, before the clock starts */
    if (pic && pic_new(&b, pic->w, pic->h) == 0) {
        gfx_clear(&b.g, 0, 0, pic->w, pic->h);
        gfx_blit(&b.g, 0, 0, pic->rgba, pic->w, pic->h);
        loading_place(q->g, pic, &bx, &by, &bw, &bh);
    }
    if (own && own != pic && pic_new(&a, own->w, own->h) == 0) gfx_blit(&a.g, 0, 0, own->rgba, own->w, own->h);
    if (pic_new(&w, W, (int)(190 * k)) == 0) {
        gfx_clear(&w.g, 0, 0, w.g.w, w.g.h);
        draw_loading_words(&w.g, q->f, q->m, &L->th, k, word, title, subtitle, base - wy);
    }
    if (q->m->back.px && !s->ground_ok) { gfx_copy(&s->ground.g, &q->m->back); s->ground_ok = 1; }
    scene_words(s, q);
    if (s->mv.on) pos = motion_pos(&s->mv, sel_now_ms());       /* START in the middle of a move */
    scene_row(s, q, pos, 1, sel_now_ms());
    scene_look(s, q, card, 1, sel_now_ms());
    c = scene_find(s, card);
    /* the frame leaves the row: it grows with the card */
    for (nrow = 0; nrow < s->nlist; nrow++) if (s->list[nrow].p == &s->ring) s->list[nrow].alpha = 0;
    x0 = L->carousel ? card_x(L, 1) + iround((s->mv.to - pos) * (float)s->pitch) : card_x(L, card);
    y = L->top;
    if (s->gpu) {
        egl_stern_pic(q->egl, &s->body);
        egl_stern_pic(q->egl, &s->ground);
        if (w.g.px) egl_stern_pic(q->egl, &w);
        if (b.g.px) egl_stern_pic(q->egl, &b);
        if (a.g.px) egl_stern_pic(q->egl, &a);
    }
    t0 = sel_now_ms() - 16;
    scene_began(s, q, t0 + 16);
    while (!g_stop) {
        long long now = sel_now_ms();
        float t = (float)(now - t0) / GROW_MS, e = motion_ease(t), in = 1 - 2 * t, over = 2 * t - 1;
        int rx = iround(lerp((float)x0, -16 * k, e)), ry = iround(lerp((float)y, -16 * k, e));
        int rw = iround(lerp((float)L->cw, (float)W + 32 * k, e)), rh = iround(lerp((float)L->ch, (float)H + 32 * k, e));
        int i = (int)(12 * k), v;
        if (t >= 1) break;
        audio_pump(au, now);
        s->nlist = nrow;
        put_nine(s, &s->body, rad, rx, ry, rw, rh);
        if (!full && c) {
            /* the card's own words, on the card's own colour, before the ground covers it */
            int tx = (int)(8 * k), ty = L->art_h ? L->pad + L->art_h : tx, tw = L->cw - 2 * tx, th = L->ch - tx - ty;
            put_part(s, &c->look[1], (float)tx, (float)ty, (float)tw, (float)th, rx + (rw - tw) / 2,
                     iround(lerp((float)(y + ty), (float)(y + ty) + 60 * k, e)), tw, th, in);
        }
        {
            int gx = rx + i < 0 ? 0 : rx + i, gy = ry + i < 0 ? 0 : ry + i;
            int gx1 = rx + rw - i > W ? W : rx + rw - i, gy1 = ry + rh - i > H ? H : ry + rh - i;
            float al = 1.4f * t;
            if (q->m->back.px) put_part(s, &s->ground, (float)gx, (float)gy, (float)(gx1 - gx), (float)(gy1 - gy), gx, gy, gx1 - gx, gy1 - gy, al);
            else put_part(s, &s->ground, 2, 2, 4, 4, gx, gy, gx1 - gx, gy1 - gy, al);
        }
        for (v = 0; v < 2; v++) {
            /* from the card's own panel (or the whole tile) to the loading screen's place; a
             * random card's picture gives way to the picked game's on the way */
            struct pic *p = v ? &b : &a;
            float alpha = v ? (a.g.px ? t * 1.5f : 1) : b.g.px ? 1 : 1 - t, sx = 0, sy = 0, sw, sh;
            if (!p->g.px) continue;
            sw = (float)p->g.w; sh = (float)p->g.h;
            {
                struct art_image as = { 0 };
                as.w = p->g.w; as.h = p->g.h;
                picture_place(L, q->m, card, &as, &ax, &ay, &aw, &ah);
                ax += x0; ay += y;
            }
            if (full) {
                if (sw * (float)ah > (float)aw * sh) { float cw = sh * (float)aw / (float)ah; sx = (sw - cw) / 2 * (1 - e); sw = lerp(cw, sw, e); }
                else { float ch = sw * (float)ah / (float)aw; sy = (sh - ch) / 2 * (1 - e); sh = lerp(ch, sh, e); }
            }
            put_part(s, p, sx, sy, sw, sh, iround(lerp((float)ax, (float)(b.g.px ? bx : ax), e)),
                     iround(lerp((float)ay, (float)(b.g.px ? by : ay), e)),
                     iround(lerp((float)aw, (float)(b.g.px ? bw : aw), e)), iround(lerp((float)ah, (float)(b.g.px ? bh : ah), e)), alpha);
            if (full && v == (a.g.px ? 0 : 1) && c) {        /* the name over a tile-filling picture */
                struct sprite *last = s->nlist ? &s->list[s->nlist - 1] : NULL;
                if (last) put_part(s, &c->look[1], 7 * k, 7 * k, (float)L->cw - 14 * k, (float)L->ch - 14 * k,
                                   last->x, last->y, last->w, last->h, in);
            }
        }
        if (w.g.px) put_pic(s, &w, 0, wy, over);
        put_nine(s, &s->ring, rad, rx, ry, rw, rh);
        scene_show(s, q, 0, H);
    }
    scene_ended(s, q, "grow");
    pic_free(&a);
    pic_free(&b);
    pic_free(&w);
}

/* PADSELECT_MOTION=0: the menu cuts, as it did before (to compare the two) */
static int motion_wanted(void)
{
    const char *v = getenv("PADSELECT_MOTION");
    return !(v && *v == '0');
}

int main(int argc, char **argv)
{
    struct opts o;
    struct conf c;
    struct gfx g;
    struct gfx_font *font;
    struct egl_stern egl;
    struct input *in = NULL;
    struct input_cfg icfg;
    struct layout L;
    struct media media;
    struct audio *au = NULL;
    char err[300], fontpath[300], tables[400], padsw[400];
    /* `n` COUNTS CARDS from item 106 on, because that is what the menu draws
     * and what the highlight walks; `nimg` is the image lines behind them.
     * `hl` and `chosen` are CARD indexes, `hlimg`, `lastimg` and `boot` are
     * IMAGE indexes - the choice file, the last-choice file, default= and
     * select.sh have always spoken images and still do. */
    int headless, snapshot, invert, timeout, n, nimg, hl, hlimg, lastimg, lastcard;
    struct conf_bags bags;
    int chosen = -1, boot = -1, w, h, volume, pinned;
    int machine_v = -1;       /* volume=machine: the machine's own 0-63, else -1 */
    /* item 120: whether PLUS/MINUS are this cabinet's volume buttons (jjpio),
     * the ceiling, the level on perm (-1 = none), and whether a press moved it */
    int vol_keys, vol_cap, vol_saved = -1, vol_touched = 0, vol_base = -1, vol_conf;
    const char *vol_how = "default", *vol_file;
    long long osd_until = 0;  /* the volume indicator is up until then; 0 = not up */
    int stall_ms = getenv("PADSELECT_STALL_MS") ? atoi(getenv("PADSELECT_STALL_MS")) : 0;
    int audio_up = 0;         /* the bridge brought the audio section up (hw only) */
    int action;                       /* this title has a lockdown-bar ACTION button */
    struct music mu = { -1, 0, NULL };
    int move_voice = -1;              /* the last move sound's voice (PAD-141) */
    const char *how, *fmt_path;
    static struct scene sc;           /* the moving menu (PAD-2764) */
    struct menu_now mn = { 0 };       /* .g stays NULL until the menu comes up */
    const struct audio_clip *confirm = NULL;
    long long confirm_t0 = 0;
    int confirm_voice = -1;
    long long beat_from = 0;          /* when the countdown's number last changed in its last seconds; 0 = no beat */
    int line_only = 0, moving = 0;    /* moving = the move being drawn is under way */
    long long start, deadline, last_key;   /* sel_now_ms() values: long long, see log.h */
    /* when the cache is due to be re-aimed on the highlight; 0 = not due.
     * Armed by a move, disarmed by the re-aim (item 109). */
    long long reaim_due = 0;
    int remain_shown = -2, dirty;
    int rc = 2;
    /* PAD-307: the card the countdown boots from the SETTINGS tile, and the
     * request to open the tile's screens */
    int home = 0, open_settings = 0, asked_menu = 0;
    struct present_ctx pctx;

    if (parse_args(&o, argc, argv) < 0) return 2;
    if (o.stream) {
        /* standard output is the stream's alone: what is said goes to stderr */
        int fd = dup(1);
        g_stream = fd >= 0 ? fdopen(fd, "wb") : NULL;
        if (!g_stream || dup2(2, 1) < 0) {
            fprintf(stderr, "codeselect: --stream: no standard output\n");
            return 2;
        }
    }
    setvbuf(stdout, NULL, _IOLBF, 0);
    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    signal(SIGHUP, on_signal);
    signal(SIGPIPE, SIG_IGN);                    /* a FIFO reader may go away mid-write */
    sel_log_open(o.log);
    sel_log("codeselect " VERSION " starting (conf %s, input %s%s)", o.conf, o.input,
            o.snapshot ? ", snapshot" : o.headless ? ", headless" : "");

    if (o.scores_op) {
        char smsg[1600];
        rc = o.scores_op == 1 ? scores_save(o.scores_store, o.apply_to, smsg, sizeof smsg)
                              : scores_load(o.scores_from, o.scores_store, smsg, sizeof smsg);
        sel_say("%s", smsg);
        sel_log("exit %d", rc);
        sel_log_close();
        return rc;
    }
    if (conf_load(&c, o.conf, err, sizeof err) < 0) {
        sel_say("error: %s", err);
        return 2;
    }
    if (o.apply_colour) {
        rc = apply_colour_main(&o, &c);
        sel_log("exit %d", rc);
        sel_log_close();
        return rc;
    }
    nimg = c.n;
    n = c.ncards;
    /* everything a group got wrong: dropped, never fatal, and said here so a
     * run log explains a card the builder expected and cannot see */
    {
        int wi;
        for (wi = 0; wi < c.nwarn && wi < CONF_MAX_WARN; wi++) sel_log("conf: %s", c.warn[wi]);
        if (c.nwarn > CONF_MAX_WARN)
            sel_log("conf: %d more problem(s) not listed", c.nwarn - CONF_MAX_WARN);
    }
    if (c.ngroups)
        sel_log("conf: %d image line(s) in %d card(s), %d group(s)", nimg, n, c.ngroups);
    /* PAD-495: an editions card has no menu - the game's EDITION setting
     * picks.  The preview (--snapshot) still draws the cards, so the tab can
     * show what is on the card. */
    if (c.ed_values > 0 && !o.snapshot) {
        rc = edition_boot(&o, &c);
        sel_log("exit %d", rc);
        sel_log_close();
        return rc;
    }
    /* THE SERVICE MENUS' SAY (Simon, 2026-11-27: "No boot menu with facility to enable/disable via service menu.
     * Boot menu with ditto ... boot menu timer OFF/15 seconds. 30 seconds").  A card built with menu_rows=on lets
     * the games' BOOT MENU and BOOT MENU TIMER rows change the menu: padmenu.so keeps the card's one value (the last
     * change in any game's menu) in /data/padmenu.boot, read here at power-up.  Not in a snapshot (the app's
     * preview shows the card as built). */
    if (c.menu_rows && !o.snapshot) {
        const char *bf = getenv("CODESELECT_BOOT_FILE");
        FILE *f = fopen(bf && *bf ? bf : BOOT_FILE, "r");
        char line[64];
        int v;
        if (f) {
            while (fgets(line, sizeof line, f)) {
                if (sscanf(line, "menu %d", &v) == 1 && (v == 0 || v == 1)) {
                    int was = c.boot_menu;
                    if (v == 0)
                        c.boot_menu = BOOT_MENU_HIDDEN;
                    else if (c.boot_menu == BOOT_MENU_HIDDEN)
                        c.boot_menu = BOOT_MENU_FLIPPER;   /* shown, the flipper way back kept */
                    if (c.boot_menu != was)
                        sel_say("boot menu: the service menu says %s", v ? "On (shown)" : "Off (hidden)");
                } else if (sscanf(line, "timer %d", &v) == 1 && v >= 0 && v <= 600 && v != c.timeout) {
                    c.timeout = v;
                    sel_say("boot menu: the service menu's timer, %d s%s", v, v ? "" : " (Off: wait for START)");
                }
            }
            fclose(f);
        }
    }
    timeout = o.timeout >= 0 ? o.timeout : c.timeout >= 0 ? c.timeout : DEF_TIMEOUT;
    /* THE MENU'S VOLUME, most specific first: --volume, then the level the
     * machine's own Volume+/- buttons last set (jjpio is the only backend with
     * such buttons), then the conf's volume=, then the build's default - and
     * never above the ceiling (applied below, once volume=machine has had its
     * say) */
    vol_keys = !strcmp(o.input, "jjpio");
    vol_file = o.volume_file ? o.volume_file : DEF_VOLFILE;
    vol_cap = VOLUME_CEILING;
    if (c.volume_max >= 0 && c.volume_max < vol_cap) vol_cap = c.volume_max;
    vol_saved = vol_keys && !o.snapshot ? conf_read_volume(vol_file, &vol_base) : -1;
    /* A REMEMBERED LEVEL BELONGS TO THE CARD IT WAS SET UNDER (PAD-216): JJP's
     * installer keeps perm on a same-game reinstall, so a rebuilt card with a
     * new volume= found the old card's level (up to the cap) and played at
     * it - a lowered volume= did nothing.  The file names the conf level it
     * was set against; a different one, or none (an older build's file), and
     * the card's own volume= wins until the buttons are pressed again. */
    vol_conf = c.volume >= 0 ? c.volume : DEF_VOLUME;
    if (vol_saved >= 0 && vol_base != vol_conf) {
        if (vol_base >= 0)
            sel_log("volume: remembered %d was set under volume=%d; this card says %d, so the card's level is used",
                    vol_saved, vol_base, vol_conf);
        else
            sel_log("volume: remembered %d in %s names no card level (an older menu wrote it); "
                    "the card's level is used", vol_saved, vol_file);
        vol_saved = -1;
    }
    if (o.volume >= 0) { volume = o.volume; vol_how = "--volume"; }
    else if (vol_saved >= 0) { volume = vol_saved; vol_how = "remembered"; }
    else if (c.volume >= 0) { volume = c.volume; vol_how = "conf volume="; }
    else volume = DEF_VOLUME;
    snapshot = o.snapshot != NULL;
    /* --highlight, --default, default= and the last-choice file all name an
     * IMAGE; the menu highlights the CARD that image belongs to.  That one
     * mapping is what lets a remembered member light its jukebox card up
     * again, and it is why a group needs no state file of its own: the next
     * countdown rolls from that card afresh (item 106). */
    /* ONE LADDER, most specific first.  Two of the rungs name a CARD and the
     * rest name an IMAGE, which is the whole subtlety: `default=` and the
     * last-choice file have always spoken images, and a card named outright is
     * the only way to reach a KEEPING group's card, because once its members
     * keep cards of their own no image index resolves to the group. */
    /* THE LAST CHOICE IS READ BEFORE THE LADDER, not inside one of its rungs.
     * It is TWO things: the highlight's strongest rung, and the roll's
     * exclusion - and a rung that named a card outright used to skip the read
     * entirely, so a group could hand back the very build the player had just
     * booted from its own card.  The file is the machine's memory either way. */
    lastcard = -1;
    memset(&bags, 0, sizeof bags);
    lastimg = snapshot ? -1 : conf_read_last(o.last, &lastcard, &bags);
    hl = -1;
    hlimg = -1;
    if (o.highlight_card >= 0) {
        if (o.highlight_card >= c.ncards) {
            sel_say("error: --highlight-card %d out of range (%d card%s)",
                    o.highlight_card, c.ncards, c.ncards == 1 ? "" : "s");
            return 2;
        }
        hl = o.highlight_card;
        how = "--highlight-card";
    } else if (snapshot) {
        /* the preview never reads the last-choice file: the image asked for,
         * else the conf's default, is what it shows */
        if (o.highlight >= 0) {
            if (o.highlight >= nimg) {
                sel_say("error: --highlight %d out of range (%d image%s)", o.highlight, nimg, nimg == 1 ? "" : "s");
                return 2;
            }
            hlimg = o.highlight;
            how = "--highlight";
        }
        else if (o.def >= 0 && o.def < nimg) { hlimg = o.def; how = "--default"; }
        else if (c.def_card >= 0) { hl = c.def_card; how = "conf default_card"; }
        else if (c.def >= 0 && c.def < nimg) { hlimg = c.def; how = "conf default"; }
        else { hlimg = 0; how = "first"; }
    } else {
        /* THE CARD IS REMEMBERED, NOT ONLY THE BUILD.  A random card's whole
         * point is that the player did not pick what it booted, so coming back
         * to that build's own card (a keeping group leaves it one) would turn
         * "surprise me" into "that one, from now on" after a single power-up.
         * Only a GROUP card is taken from the file: for any other the image
         * below resolves to the same card, and the image is the older, better
         * tested road. */
        hlimg = lastimg;
        if (lastcard >= 0 && lastcard < c.ncards && conf_card_group(&c, lastcard) >= 0
            && card_has_member(&c, lastcard, lastimg)) {
            hl = lastcard;
            hlimg = -1;
            how = "last choice";
        }
        else if (hlimg >= 0 && hlimg < nimg) how = "last choice";
        else if (o.def >= 0 && o.def < nimg) { hlimg = o.def; how = "--default"; }
        /* DEFAULT_CARD OUTRANKS DEFAULT, because a conf carries both and only
         * one of them can be a deliberate answer: every conf this builder has
         * ever written has a `default=`, and `default_card=` is written only
         * when somebody named a card that no image can name.  The other way
         * round, a menu meant to power up on "surprise me" powered up on
         * whichever build `default=` happened to hold (seen on the rig). */
        else if (c.def_card >= 0) { hl = c.def_card; how = "conf default_card"; }
        else if (c.def >= 0 && c.def < nimg) { hlimg = c.def; how = "conf default"; }
        else { hlimg = 0; how = "first"; }
    }
    if (hl < 0) {
        hl = conf_card_of_image(&c, hlimg);
        if (hl < 0) hl = 0;
    }
    /* A CARD-NAMED RUNG LEAVES NO IMAGE BEHIND IT, so one is derived for the
     * log alone.  The other way round it must NOT be: `highlight` echoes the
     * image the caller asked for, and overwriting it with the card's first
     * member would quietly rename what somebody typed. */
    if (hlimg < 0) {
        hlimg = conf_card_boots(&c, hl);
        if (hlimg < 0) hlimg = conf_card_member(&c, hl, 0);
        if (hlimg < 0) hlimg = 0;
    }
    home = home_card(&c, hl);
    headless = o.headless != NULL || o.stream;
    pinned = o.anim_frame >= 0;
    /* the switch list, resolved here because --snapshot needs it too: it runs
     * no input backend, but its footer has to name the same buttons the live
     * menu will */
    if (o.tables) snprintf(tables, sizeof tables, "%s", o.tables);
    else snprintf(tables, sizeof tables, "/dump/tables/%s/switch_list.txt",
                  getenv("PAD_GAME") ? getenv("PAD_GAME") : "");
    /* hw reads node 1 bit 2 off the wire, so there the button is possible
     * unless the card says the cabinet has none (action=off: the Home
     * Editions, the beatles, Iron Maiden, PAD-2217); padsw needs the list to
     * name it */
#ifdef SEL_COIN_DOOR
    /* Spike 3: a picture of the menu shows it with the coin door shut; the live menu starts on the
     * coin door's words and changes them once the flippers answer */
    action = !snapshot ? 0 : c.no_action ? 2 : 1;
#else
    action = c.no_action ? 0 : !strcmp(o.input, "hw") ? 1 : input_padsw_has_action(tables);
#endif
    /* the snapshot is what the PLAYER sees: boot_display's -invert compensates
     * for an LCD mounted upside down, so it is applied only when asked for */
    invert = o.invert >= 0 ? o.invert : snapshot ? 0 : detect_invert();

    font = load_font(&o, &c, fontpath, sizeof fontpath);
    if (!font) {
        sel_say("error: no usable font (tried --font, conf font=, %s, %s)", DEF_FONT, CARD_FONT);
        return 2;
    }

    if (headless || snapshot) {
        w = o.stream && o.canvas_w ? o.canvas_w : HEADLESS_W;
        h = o.stream && o.canvas_h ? o.canvas_h : HEADLESS_H;
    } else {
#ifdef SEL_S3_AMP
        /* the amplifier takes the better part of a second to set up: on a thread, while the
         * display comes up (PAD-2793) */
        if (!strcmp(o.audio, "auto") || !strcmp(o.audio, "alsa")) {
            if (conf_has_sound(&c)) s3amp_start();
            else o.audio = "none";       /* nothing to play is not SOUND OFF on the glass (PAD-2796) */
        }
#endif
        if (egl_stern_init(&egl, 6, 500) < 0) {
            sel_say("error: display bring-up failed");
            gfx_font_free(font);
            return 2;
        }
        w = egl.w;
        h = egl.h;
    }
    if (gfx_init(&g, w, h) < 0) {
        sel_say("error: cannot allocate a %dx%d canvas", w, h);
        return 2;
    }
    layout_compute(&L, &g, &c);
    /* ...and then the text: the sizes need the FONT, which the layout knows
     * nothing about, so they are a second pass over the cards here */
    layout_text_px(&L, font, &c);
    if (L.tpx > 0)
        sel_log("text: one size for every card - title %d px, subtitle %d px",
                (int)(L.tpx + 0.5f), (int)(L.spx + 0.5f));
    else
        sel_log("text: text_size=per-card - each card fits its own title");
    {
        char bad[64] = "";
        if (c.bad_colors)
            snprintf(bad, sizeof bad, ", %d colour value%s ignored", c.bad_colors, c.bad_colors == 1 ? "" : "s");
        if (!L.th_known) sel_log("theme: '%s' is not a theme, using %s", c.theme, THEME_DEFAULT);
        sel_log("theme: %s (%d of %d colours set by the conf%s)", L.th.name, L.th_set, TH_N, bad);
    }
    /* a test card's picture is its own menu (settings_snapshot draws it) */
    if (snapshot && !o.screen && c.testcard) o.screen = "settings";
    if (snapshot && o.screen) {
        struct settings_env se;
        char why[200];
        memset(&se, 0, sizeof se);
        se.g = &g;
        se.font = font;
        se.th = &L.th;
        se.c = &c;
        se.colour_file = o.colour_file;
        se.media_dir = *c.test_dir ? c.test_dir : media_dir(&o, &c);
        se.first_image = hlimg;
        se.testcard = c.testcard;
        if (settings_snapshot(&se, o.screen, o.screen_row, o.screen_edit, why, sizeof why) < 0) {
            sel_say("error: %s", why);
            rc = 2;
        } else if (gfx_write_ppm(&g, o.snapshot, invert) < 0) {
            sel_say("error: cannot write %s: %s", o.snapshot, strerror(errno));
            rc = 2;
        } else {
            sel_say("snapshot: %s %dx%d, screen %s, row %d%s", o.snapshot, g.w, g.h, o.screen,
                    o.screen_row, o.screen_edit ? " (being changed)" : "");
            rc = 0;
        }
        gfx_free(&g);
        gfx_font_free(font);
        sel_log("exit %d", rc);
        sel_log_close();
        return rc;
    }
    if (snapshot) {
        rc = snapshot_frame(&o, &c, &g, font, &L, hl, hlimg, how, timeout, invert, fontpath, action);
        gfx_free(&g);
        gfx_font_free(font);
        sel_log("exit %d", rc);
        sel_log_close();
        return rc;
    }

    /* sound first (the FIFO handshake takes a moment), then the pictures */
    fmt_path = o.audio_fmt ? o.audio_fmt : getenv("PAD_AUDIO_FMT");
    /* THE MACHINE'S OWN VOLUME (volume=machine): the MASTER VOLUME SETTING
     * the owner set on the coin door, read off the card's /data/nv mirror
     * (nvm.h); the title's factory level when the machine has no store yet;
     * the plain default when the conf names neither.  --volume still wins.
     * On the hardware the number goes to the codec's mixer exactly as the
     * game hands it over and the mix runs at 100; a sink with no mixer (the
     * emulator's fifo, a dump) gets the same curve as a software gain.
     * David, 2026-09-03: "it should follow the set volume of the actual
     * machine". */
    if (c.volume_machine && o.volume >= 0) {
        sel_log("audio: --volume %d overrides volume=machine", o.volume);
    } else if (c.volume_machine) {
        char why[400] = "", from[600] = "";
        int live = -1;
        if (c.mv_store[0] && c.mv_key_set
            && nvm_read_value(c.mv_store, c.mv_key, &live, from, sizeof from, why, sizeof why) == 0) {
            machine_v = live > 63 ? 63 : live < 0 ? 0 : live;
            sel_log("audio: volume follows the machine: %d/63 (%s)", machine_v, from);
        } else if (c.mv_default >= 0) {
            machine_v = c.mv_default;
            sel_log("audio: volume follows the machine: no setting read (%s); the title's factory %d/63",
                    why[0] ? why : "no store named", machine_v);
        } else {
            sel_log("audio: volume follows the machine: no setting read (%s) and no factory level; %d%%",
                    why[0] ? why : "no store named", volume);
        }
        if (machine_v >= 0) volume = audio_machine_gain(machine_v);
    }
    if (volume > vol_cap) {
        sel_log("volume: %d (%s) is above the ceiling, %d is used", volume, vol_how, vol_cap);
        volume = vol_cap;
    }
    if (vol_keys)
        sel_log("volume: %d of %d (%s%s%s); Volume+/- step it by %d, %s%s", volume, vol_cap, vol_how,
                *vol_how == 'r' ? " in " : "", *vol_how == 'r' ? vol_file : "", VOL_STEP,
                *vol_file ? "kept in " : "not kept", vol_file);
    else
        sel_log("volume: %d of %d (%s)", volume, vol_cap, vol_how);
    /* THE INPUT FIRST - the node bus is also the way to the CPU board's bridge
     * MCU, which the audio section below is brought up through */
    memset(&icfg, 0, sizeof icfg);
    icfg.nodebus = o.nodebus;
    icfg.spi = o.spi;
    icfg.preamble_full = !strcmp(o.preamble, "full");
    icfg.start_node = c.start_node;     /* -1 = node 1 bit 11 */
    icfg.start_bit = c.start_bit;
    icfg.no_action = c.no_action;
    if (o.padsw) snprintf(padsw, sizeof padsw, "%s", o.padsw);
    else snprintf(padsw, sizeof padsw, "%s", getenv("PAD_SW_SHM") ? getenv("PAD_SW_SHM") : "/dump/padsw");
    icfg.padsw = padsw;
    icfg.tables = tables;
    /* jjpio: the node, the five cabinet buttons' places in the frame (the
     * conf's key_*=, or the defaults), and whether to log the bytes.  ALL
     * FIVE: icfg is zeroed above, and a zero is a valid place (byte 0 bit 0),
     * so a button left out of this copy is silently moved rather than
     * defaulted - the first build of item 120 read Volume+/- off byte 0. */
    icfg.jjpio = o.jjpio;
    icfg.jjp_learn = o.learn;
    icfg.pipe_all = o.stream;
    {
        int k;
        for (k = 0; k < (int)(sizeof icfg.jjp_byte / sizeof *icfg.jjp_byte); k++) {
            icfg.jjp_byte[k] = c.jjp_byte[k];
            icfg.jjp_bit[k] = c.jjp_bit[k];
            icfg.jjp_byte2[k] = c.jjp_byte2[k];
            icfg.jjp_bit2[k] = c.jjp_bit2[k];
        }
    }
    /* fast (PAD-342): the NET port, and LEFT / RIGHT / START as switch
     * numbers (the conf's switch_*=, else the backend's Labyrinth defaults) */
    icfg.fast = o.fast;
    {
        int k;
        for (k = 0; k < 3; k++) {
            icfg.fast_sw[k] = c.fast_sw[k];
            icfg.fast_sw2[k] = c.fast_sw2[k];
        }
    }
    if (!strcmp(o.input, "hw")) in = input_hw_open(&icfg);
    else if (!strcmp(o.input, "padsw")) in = input_padsw_open(&icfg);
    else if (!strcmp(o.input, "jjpio")) in = input_jjpio_open(&icfg);
    else if (!strcmp(o.input, "fast")) in = input_fast_open(&icfg);
    else if (!strcmp(o.input, "pipe")) in = input_pipe_open(&icfg);

    /* THE AUDIO SECTION, in the game's order (0x1fa9c8 then 0x1fb2a8): the
     * codecs as found go in the log; the amplifiers are muted in the cabinet
     * word; the bridge MCU is told to bring the audio section up (08 01 01 -
     * until then it answers `0a 00` with bit 1 clear, "audio not initialized",
     * and no codec register, ALSA switch, SPI bit or GPIO the menu could set
     * made a sound: David's Godzilla, five silent builds); both codecs are
     * waited for at their reset value, the game's 750 ms, its standby table;
     * THEN the stream, and once it runs 0b 01 06 and the unmute.  Every step
     * is a no-op where there is no bridge (the emulator, --input none). */
    codec_configure(o.codec);
    if (strcmp(o.audio, "none")) {
        codec_snapshot("before the menu");
        input_hw_amp_mute(in, 1);
        if (input_hw_bridge(in, 0x08, 0x01) >= 0) {
            codec_after_reset();
            audio_up = 1;
        }
    }
#ifdef SEL_S3_AMP
    s3amp_volume(machine_v >= 0 ? (machine_v * 100 + 31) / 63 : volume);
#endif
    au = audio_open(o.audio, fmt_path, volume, o.audio_dump);
#ifdef SEL_S3_AMP
    /* the amplifier carries the volume, as it does for the game: the mix goes out as it is */
    if (!strcmp(audio_sink_name(au), "alsa")) audio_set_volume(au, 100);
    else
#endif
    if (machine_v >= 0 && !strcmp(audio_sink_name(au), "alsa")) {
        audio_alsa_mixer(machine_v);     /* the machine's own curve, on its own mixer */
        audio_set_volume(au, vol_cap);
    } else if (machine_v < 0 && c.mixer_volume >= 0) {
        if (!strcmp(audio_sink_name(au), "alsa")) audio_alsa_mixer(c.mixer_volume);
        else sel_log("audio: mixer_volume=%d ignored (sink %s)", c.mixer_volume, audio_sink_name(au));
    }
    memset(&media, 0, sizeof media);
    snprintf(media.dir, sizeof media.dir, "%s", media_dir(&o, &c));
    media_load(&media, &c, &L, &g, audio_active(au));
    media_log(&media);
    /* THE FRAME CACHE (art.h): clips decoded once, on a thread below this one,
     * and played from RAM - on the machine a frame costs 13 ms to decode,
     * which is not a cost the menu loop can pay three times in a 33 ms frame,
     * and two clips at their rate were already more than half the CPU here.
     * The budget only stretches to a handful of clips, so it goes to the ones
     * NEAREST THE HIGHLIGHT and follows it from here (item 109).  Not when the
     * frames are pinned: those modes need frame k exactly. */
    if (!pinned) {
        struct art_anim *rank[CONF_MAX_MENU];
        char why[240];
        int k, ai;
        for (ai = 0; ai < n; ai++) if (media.anim[ai]) media.anim[ai]->idx = ai;
        k = rank_by_distance(rank, media.anim, n, hl);
        art_cache_set(rank, k, anim_cache_budget(), why, sizeof why);
        sel_log("anim: cache on image %d: %s", hl, why);
    }

    /* (the input backend was opened before the sound: see THE AUDIO SECTION) */
    /* the backend is the authority once it exists: padsw may resolve its table
     * later than the probe above could, and --input none has no buttons */
    action = !c.no_action && input_has(in, EV_ACTION);
    /* the bring-up's last step (the game's 0x1d7e3c after its audio init), then
     * the amplifiers back on now that the stream is running - no-ops off hw */
    if (audio_up) input_hw_bridge(in, 0x0b, 0x06);
    input_hw_amp_mute(in, 0);

    {
        char cardinfo[CONF_STR + 64];
        card_note(&c, hl, n, cardinfo, sizeof cardinfo);
        sel_say("menu: %d image%s, highlight %d (%s) from %s%s, timeout %d s, input %s, invert %d, %dx%d, font %s, audio %s, media %s, footer \"%s\"",
                nimg, nimg == 1 ? "" : "s", hlimg, conf_card_face(&c, hl)->title, how, cardinfo,
                timeout, o.input, invert, w, h, fontpath,
                audio_sink_name(au), media.dir, menu_footer(&c, action));
    }
    if (L.carousel) sel_log("layout: carousel of %d (3 visible, %d px cards)", n, L.cw);
    /* WHAT THE THREE LINES UNDER THE CARDS SAY (PAD-190).  A line of its own
     * rather than another field on the 'menu:' line above, which several
     * things outside this program already read: the counter can be turned off
     * and the countdown's first word replaced, and "my menu stopped counting"
     * is then answered by the log instead of by a photograph of the glass. */
    sel_log("menu text: counter %s, countdown word \"%s\", instructions %s",
            c.counter ? "on" : "off",
            c.countdown_word_set ? c.countdown_word : DEF_COUNTDOWN_WORD,
            !c.footer_set ? "the menu's own"
            : *c.footer ? "the conf's own" : "off");

    /* A TEST CARD (PAD-1279): no menu and nothing to boot - the Settings
     * screens from power-up until the machine is switched off */
    if (c.testcard) {
        struct settings_env se;
        memset(&se, 0, sizeof se);
        pctx.g = &g;
        pctx.egl = &egl;
        pctx.headless = headless;
        pctx.invert = invert;
        se.g = &g;
        se.font = font;
        se.th = &L.th;
        se.c = &c;
        se.in = in;
        se.au = au;
        se.move = media.move;
        se.colour_file = o.colour_file;
        se.media_dir = *c.test_dir ? c.test_dir : media.dir;
        se.first_image = 0;
        se.present = present_cb;
        se.video = video_cb;
        se.video_gpu = video_gpu_wanted(headless);
        se.ctx = &pctx;
        se.stop = &g_stop;
        se.testcard = 1;
        if (o.stream) se.sound = stream_sound;
        /* THE SCREEN TEXTURE FIRST. The menu creates it just before its own
         * loop, below this branch, and every present() after that is only a
         * sub-rect upload INTO it - so a test card that went straight to the
         * settings loop uploaded every frame into no texture and the glass
         * stayed black (the emulator showed it; --headless never makes one,
         * so the snapshot tests could not). */
        screen_texture(&g, &egl, headless, invert);
        sel_say("testcard: nothing boots: the test card menu until power-off");
        if (o.stream) fprintf(g_stream, "H %d %d\n", g.w, g.h);
        while (!g_stop) settings_run(&se);
        goto testcard_done;
    }

    /* NO MENU UNLESS THE RIGHT FLIPPER IS HELD (boot_menu=hidden).  Simon,
     * 2026-11-22: "No menu appears, available only through flippers", and "The
     * short menu is OK at power up".  So for PEEK_MS a plain screen names the
     * game about to start and says how to get the menu; the right flipper -
     * held from before the menu came up (its level: a key already down at the
     * first scan makes no press) or pressed in that time - opens the menu,
     * and anything else boots the card the menu would have opened on. */
    /* A RESTART THAT ASKED FOR THE MENU (select.sh --reboot: the right flipper or
     * BACK held in the game) leaves a note on /data; it is read once, here, in
     * every boot_menu= so an old one never surprises a card switched to hidden */
    {
        const char *flag = getenv("CODESELECT_MENU_FLAG");
        if (!flag || !*flag) flag = MENU_FLAG;
        asked_menu = unlink(flag) == 0;
        if (asked_menu) sel_say("boot menu: the game asked for it (%s)", flag);
    }
    if (c.boot_menu == BOOT_MENU_HIDDEN && !pinned && !asked_menu) {
        long long t0 = sel_now_ms(), until = t0 + PEEK_MS;
        int want = 0, ev;
        draw_loading(&g, font, &media, &L.th, "STARTING", conf_card_face(&c, home)->title,
                     conf_card_face(&c, home)->subtitle, card_picture(&media, home));
        {
            const float s = (float)g.h / 768.0f;
            const int wmax = g.w - (int)(80 * s);
            char cut[300];
            float px = gfx_fit_px(font, PEEK_TEXT, wmax, 30 * s, 20 * s);
            gfx_ellipsize(font, px, PEEK_TEXT, wmax, cut, sizeof cut);
            gfx_text_center(&g, font, px, g.w / 2, (int)(718 * s), cut, L.th.rgb[TH_FOOTER]);
        }
        screen_texture(&g, &egl, headless, invert);
        sel_say("boot menu hidden: %d ms to hold %s, else card %d (%s)",
                PEEK_MS, PEEK_KEY, home + 1, conf_card_face(&c, home)->title);
        while (!g_stop && !want) {
            long long now = sel_now_ms();
            while ((ev = input_poll(in, now)) != EV_NONE)
                if (ev == PEEK_EV || ev == PEEK_EV2) want = 1;
            if (input_held(in, PEEK_EV) || input_held(in, PEEK_EV2)) want = 1;
            if (now >= until) break;
            audio_pump(au, now);
            present(&g, &egl, headless, invert);
            if (headless) sel_sleep_ms(20);
        }
        if (!want) {
            chosen = home;
            sel_say("boot menu hidden: no %s - booting card %d", PEEK_NONE, chosen + 1);
            goto testcard_done;
        }
        sel_say("boot menu hidden: %s - the menu opens", PEEK_KEY);
    }

    /* the menu comes up here, and again on the way back from the TEST CARD ENTRY */
menu_again:
    start = sel_now_ms();
    last_key = start;
    deadline = timeout > 0 ? start + (long long)timeout * 1000LL : 0;
    /* every card's animation plays from the first frame on - the pinned
     * modes (--anim-frame) hold them all at that frame instead */
    if (pinned) media_pin(&media, n, o.anim_frame);
    else media_start(&media, n, (double)start);
    draw_menu(&g, font, &L, &c, &media, hl, conf_card_is_settings(&c, hl) ? home : hl,
              deadline ? timeout : -1, action, audio_missing(au));
    remain_shown = deadline ? timeout : -1;
    dirty = 0;
    if (o.stream) {
        static int said;
        if (!said) fprintf(g_stream, "H %d %d\n", g.w, g.h);
        said = 1;
        present(&g, &egl, headless, invert);
    } else {
        screen_texture(&g, &egl, headless, invert);
    }
    music_to(&mu, au, &media, media.music[hl]);
    /* (pinned frames are for comparing pictures: nothing moves there) */
    memset(&mn, 0, sizeof mn);
    mn.g = &g; mn.f = font; mn.L = &L; mn.c = &c; mn.m = &media; mn.egl = &egl;
    mn.headless = headless; mn.invert = invert;
    sc.on = motion_wanted() && !pinned;
    sc.gpu = !headless;
    sc.in = in;
    motion_rest(&sc.mv, n, L.carousel, hl);
    beat_from = 0;
    moving = 0;

    /* the loop's own account: how many passes, the longest one (a stall this
     * long is a press that can be missed on a polled backend and a hitch in
     * every picture), and how far the cache has got.  Every 5 s for the first
     * minute (the bring-up and the cache fill), then once a minute: a menu
     * left idle must not talk a log full */
    long long perf_every = 5000, perf_due = start + perf_every, perf_worst = 0;
    int perf_loops = 0;

    while (!g_stop) {
        long long now = sel_now_ms();
        int ev, remain, old_hl = hl;

        sc.looked = now;
        while ((ev = input_poll(in, now)) != EV_NONE) {
            if (ev >= EV_RAW_BASE) {
                /* --learn (jjpio): a frame bit that is not a menu button moved.
                 * To the log, so a machine's own buttons can be read off it - the
                 * GNR's headphone-kit rocker and its Action button were found this
                 * way (2026-09-14).  It was on the glass for 3 s as well until David
                 * asked for that line to go, the same evening. */
                int code = ev - EV_RAW_BASE, bitno = code >> 1;
                sel_say("learn: INPUT byte %d bit %d %s (not a menu button)",
                        bitno / 8, bitno % 8, (code & 1) ? "pressed" : "released");
                continue;
            }
            sel_say("key: %s", input_event_name(ev));
            /* A JJP CABINET'S PLUS AND MINUS ARE ITS VOLUME BUTTONS (item 120):
             * they step the menu's own level, play the move sound at the new
             * one and put the indicator up.  Everywhere else they are what they
             * always were - Stern's service Plus/Minus move the highlight. */
            if (vol_keys && (ev == EV_PLUS || ev == EV_MINUS)) {
                int was = volume;
                volume = volume_step(volume, ev == EV_PLUS ? 1 : -1, vol_cap);
                sel_say("volume: %d -> %d (of %d)%s", was, volume, vol_cap,
                        volume != was ? "" : ev == EV_PLUS ? ", at the top" : ", at the bottom");
                audio_set_volume(au, volume);
                audio_play(au, media.move, 0);
                osd_until = now + VOL_OSD_MS;
                if (beat_from) dirty = 1;   /* the line back at its own size */
                vol_touched = 1;
                last_key = now;             /* the countdown restarts, as for any key */
                continue;
            }
            switch (ev) {
            /* THE MOVE SOUND NEVER PLAYS OVER ITSELF (PAD-141).  audio_play
             * takes a free voice and MIXES, so a clip longer than a click
             * stacked a copy per press: three quick flips of a 2 s sample
             * were three samples at once.  A press while it is still playing
             * moves the highlight and leaves the sound alone.  The presses
             * are never ignored - a menu that eats a flipper is worse than
             * one that is quiet for it - and a click is over long before the
             * next press anyway. */
            case EV_LEFT: case EV_MINUS:
                hl = (hl + n - 1) % n;
                dirty = 1;
                motion_press(&sc.mv, -1, hl, now);
                if (!audio_playing_clip(au, move_voice, media.move))
                    move_voice = audio_play(au, media.move, 0);
                break;
            case EV_RIGHT: case EV_PLUS:
                hl = (hl + 1) % n;
                dirty = 1;
                motion_press(&sc.mv, 1, hl, now);
                if (!audio_playing_clip(au, move_voice, media.move))
                    move_voice = audio_play(au, media.move, 0);
                break;
            case EV_START: case EV_ACTION: case EV_SELECT:
                /* THE SETTINGS TILE OPENS, it never boots (PAD-307) */
                if (conf_card_is_settings(&c, hl)) { open_settings = 1; break; }
                chosen = hl;                        /* ACTION = the lockdown-bar button */
                break;
            default:
                break;                          /* BACK: ignored */
            }
            last_key = now;
            if (chosen >= 0 || open_settings) break;
        }
        if (chosen >= 0) break;
        if (open_settings) {
            /* THE SETTINGS SCREENS take the glass, the buttons and the move
             * sound until the operator leaves them; no countdown runs in there,
             * and the menu comes back with its countdown started afresh */
            struct settings_env se;
            memset(&se, 0, sizeof se);
            pctx.g = &g;
            pctx.egl = &egl;
            pctx.headless = headless;
            pctx.invert = invert;
            se.g = &g;
            se.font = font;
            se.th = &L.th;
            se.c = &c;
            se.in = in;
            se.au = au;
            se.move = media.move;
            se.colour_file = o.colour_file;
            se.media_dir = *c.test_dir ? c.test_dir : media.dir;
            se.first_image = lastimg;
            se.present = present_cb;
            se.video = video_cb;
            se.video_gpu = video_gpu_wanted(headless);
            se.ctx = &pctx;
            se.stop = &g_stop;
            music_to(&mu, au, &media, NULL);
            settings_run(&se);
            open_settings = 0;
            now = sel_now_ms();
            last_key = now;
            if (deadline) { start = now; deadline = now + (long long)timeout * 1000LL; }
            remain_shown = -2;
            dirty = 1;
            motion_rest(&sc.mv, n, L.carousel, hl);
            moving = 0;
            if (g_stop) break;
        }
        if (hl != old_hl) {
            /* WHERE THE HIGHLIGHT WENT, one line per move.  From five images
             * up the menu is a carousel of three and the highlight is the
             * only thing that says where in the set you are, so a run log
             * without this cannot tell a menu that moved twice from one that
             * moved four times and wrapped - which is exactly what a carousel
             * proof has to show.  `card k/n` is the counter the player sees
             * under the panels, 1-based like the display, and `wrap` marks
             * the step that crossed the end. */
            sel_log("menu: highlight %d -> %d (%s), card %d/%d%s", old_hl, hl,
                    conf_card_face(&c, hl)->title, hl + 1, n,
                    (old_hl == 0 && hl == n - 1) || (old_hl == n - 1 && hl == 0) ? " - wrap" : "");
            /* the cache follows, once the scrolling stops (item 109) */
            if (!pinned) reaim_due = now + cache_settle_ms();
        }
        /* a new card: its music takes over (hard switch); the animations all keep
         * running - they were never paused.  Every pass, not only on a move: the
         * settings screens stop the music and come back on the same card */
        music_to(&mu, au, &media, media.music[hl]);
        /* THE CACHE FOLLOWS THE HIGHLIGHT, on a settle rather than on every
         * press.  Everything else about the animations is untouched: every
         * clip's timeline keeps ticking whether or not its frames are cached
         * (media_tick), because all the cards animate together rather than
         * only the highlighted one, and a card you scroll to has to be
         * mid-loop rather than starting over. Only the FRAMES move. */
        if (reaim_due && now >= reaim_due) {
            struct art_anim *rank[CONF_MAX_MENU];
            char why[240];
            int k = rank_by_distance(rank, media.anim, n, hl);
            art_cache_set(rank, k, anim_cache_budget(), why, sizeof why);
            sel_log("anim: cache re-aimed on image %d: %s", hl, why);
            reaim_due = 0;
        }
        if (deadline) {
            /* a key restarts the countdown so a reader is not cut off */
            if (last_key > start) { deadline = last_key + (long long)timeout * 1000LL; start = last_key; }
            if (now >= deadline) {
                /* the SETTINGS tile boots nothing: the countdown ends in the
                 * game the menu opened on (PAD-307) */
                chosen = conf_card_is_settings(&c, hl) ? home : hl;
                sel_log("countdown expired: booting card %d%s", chosen + 1,
                        chosen != hl ? " (the settings tile is highlighted; the card the menu opened on)" : "");
                break;
            }
            remain = (int)((deadline - now + 999) / 1000);
        } else {
            remain = -1;
        }
        if (remain != remain_shown) {
            /* the last seconds beat, and then only the line is drawn again */
            line_only = sc.on && sc.ready && !dirty && !osd_until && !sc.mv.on && remain > 0 && remain <= PULSE_LAST;
            beat_from = line_only ? now : 0;
            remain_shown = remain;
            dirty = dirty || !line_only;
        }
        /* padsw resolves its switch list a moment into the run, so the Action
         * button can appear (or, on a list rewritten under us, go away) after
         * the first frame: repaint the footer when it does */
        if (names_action(&c, in) != action) {
            action = names_action(&c, in);
            sel_log("footer: " ACTION_WHAT " %s%s", action ? "resolved" : "no longer resolved",
                    c.footer_set ? " (the conf's own footer= is drawn either way)" : "");
            dirty = 1;
        }

        /* EVERY animation ticks on its clip's own timeline (media_tick);
         * each frame is decoded by the draw (art.h: on demand), and only
         * the panels that moved are repainted - or none, when the whole
         * menu is about to be */
        {
            unsigned char moved[CONF_MAX_MENU];
            int nmoved = pinned ? 0 : media_tick(&media, n, (double)now, moved);
            int i;
            for (i = 0; nmoved && i < n; i++) {
                if (!moved[i]) continue;
                if (!dirty && !sc.mv.on) {
                    int slot = image_slot(&L, hl, i);
                    /* a picture under the card's name takes the name with it */
                    if (slot >= 0 && card_fills(&media, i)) draw_card(&g, font, &L, &c, &media, i, slot, i == hl);
                    else if (slot >= 0) draw_panel(&g, &L, &media, i, slot, i == hl);
                }
                media.paints[i]++;      /* what the tick was FOR (media_stats) */
                media_check(&media, i);
            }
        }
        audio_pump(au, now);

        mn.hl = hl;
        mn.boots = conf_card_is_settings(&c, hl) ? home : hl;
        mn.remain = remain;
        mn.action = action;
        mn.sound_off = audio_missing(au);
        /* A MOVE DRAWS ITS OWN FRAMES, and the menu as it rests once it is over.  A press starts
         * it from where the last one is, and is read on every pass either way: a move holds no
         * press up.  Under the volume indicator, and on a menu that does not move, the highlight
         * cuts. */
        if (sc.mv.on && (!sc.on || !sc.ready || osd_until)) {
            motion_rest(&sc.mv, n, L.carousel, hl);
            dirty = 1;
        }
        if (sc.mv.on) {
            if (!moving) scene_began(&sc, &mn, now);
            moving = scene_move(&sc, &mn, now);
            dirty = 1;              /* the resting menu is still to be drawn */
        } else {
            moving = 0;
        }
        if (moving || osd_until) beat_from = 0;
        if (dirty && !moving) {
            draw_menu(&g, font, &L, &c, &media, hl, mn.boots, remain, action, mn.sound_off);
            dirty = 0;
        }
        if (beat_from) {
            scene_beat(&sc, &mn, now - beat_from);
            if (now - beat_from >= PULSE_MS) beat_from = 0;
        }
        /* THE VOLUME INDICATOR, on top of whatever was just painted - an
         * animation repaints its panel under it every frame - until VOL_OSD_MS
         * after the last press; then one whole repaint takes it away and the
         * settled level goes to perm */
        if (osd_until && now >= osd_until) {
            osd_until = 0;
            draw_menu(&g, font, &L, &c, &media, hl, conf_card_is_settings(&c, hl) ? home : hl,
                      remain, action, audio_missing(au));
            sel_log("volume: indicator off at %d", volume);
            /* a level no button moved is never written to perm (PAD-219) */
            if (vol_touched) remember_volume(vol_file, volume, vol_conf, &vol_saved);
        } else if (osd_until) {
            draw_volume(&g, font, &L, volume, vol_cap);
        }
        if (!moving) {
            if (!osd_until) scene_prepare(&sc, &mn, now);
            scene_listen(&sc);
            present(&g, &egl, headless, invert);
        }
        /* PADSELECT_STALL_MS: the rig's knob - every pass sleeps this long, the
         * way a vsync-paced loop with slow frames would, so the pump thread's
         * worth is measured rather than assumed (2026-09-14) */
        if (stall_ms > 0) sel_sleep_ms(stall_ms);
        {
            long long dt = sel_now_ms() - now;
            if (dt > perf_worst) perf_worst = dt;
            perf_loops++;
            if (now >= perf_due) {
                char cs[200];
                int ci, cn = 0;
                for (ci = 0; ci < n && cn < (int)sizeof cs - 24; ci++)
                    if (media.anim[ci])
                        cn += snprintf(cs + cn, sizeof cs - (size_t)cn, "%s%d:%d/%d", cn ? " " : "",
                                       ci, art_anim_ready(media.anim[ci]), media.anim[ci]->n);
                sel_log("perf: %d loops in %lld s (%lld/s), longest %lld ms; cache %s",
                        perf_loops, perf_every / 1000, perf_loops * 1000 / perf_every,
                        perf_worst, cn ? cs : "-");
                perf_loops = 0;
                perf_worst = 0;
                if (now - start >= 60000) perf_every = 60000;
                perf_due = now + perf_every;
            }
        }
    }

    /* a level the buttons changed in the last moments before START is kept too */
    if (vol_touched) remember_volume(vol_file, volume, vol_conf, &vol_saved);
testcard_done:

    if (chosen >= 0) {
        /* WHAT THE CARD ACTUALLY BOOTS.  A plain card boots its own image; a
         * group rolls one of its members HERE, at the confirm, so the seed
         * has the whole time the player spent in the menu in it.  --pick
         * names a member outright (tests and proof runs) and is honoured only
         * when it really is one of this card's members: a --pick that misses
         * would otherwise boot something the menu never offered. */
        char rolled[CONF_STR + 80] = "";
        boot = conf_card_boots(&c, chosen);
        if (boot < 0) {
            if (o.pick >= 0) {
                int k, nm = conf_card_nmembers(&c, chosen), ok = 0;
                for (k = 0; k < nm; k++) if (conf_card_member(&c, chosen, k) == o.pick) ok = 1;
                if (ok) {
                    boot = o.pick;
                    snprintf(rolled, sizeof rolled, " (--pick from %s)", conf_card_face(&c, chosen)->title);
                } else {
                    sel_log("--pick %d is not a member of %s: rolling instead",
                            o.pick, conf_card_face(&c, chosen)->title);
                }
            }
            if (boot < 0) {
                char why[CONF_STR + 64];
                boot = roll_member(&c, chosen, lastimg, o.seed, &bags, why, sizeof why);
                snprintf(rolled, sizeof rolled, " (%s)", why);
            }
            sel_log("group: card %d boots image %d%s", chosen + 1, boot, rolled);
        }
        /* THE TEST CARD ENTRY boots nothing (Simon, 2026-11-23: "a 1.16 vanilla
         * plus the test card").  Its screens take the glass until ACTION on their
         * top screen, then the menu comes back on it.  The last-choice file
         * remembers it like a game, so a card that starts where it was left
         * starts here again - and nothing is handed to select.sh. */
        if (conf_image_is_testcard(&c, boot)) {
            struct settings_env se;
            if (conf_write_last(o.last, boot, -1, &bags) < 0)
                sel_log("cannot write %s: %s (continuing)", o.last, strerror(errno));
            lastimg = boot;
            music_to(&mu, au, &media, NULL);
            memset(&se, 0, sizeof se);
            pctx.g = &g;
            pctx.egl = &egl;
            pctx.headless = headless;
            pctx.invert = invert;
            se.g = &g;
            se.font = font;
            se.th = &L.th;
            se.c = &c;
            se.in = in;
            se.au = au;
            se.move = media.move;
            se.colour_file = o.colour_file;
            se.media_dir = *c.test_dir ? c.test_dir : media.dir;
            se.first_image = -1;
            se.present = present_cb;
            se.video = video_cb;
            se.video_gpu = video_gpu_wanted(headless);
            se.ctx = &pctx;
            se.stop = &g_stop;
            se.testcard = 1;
            se.leave = 1;
            gfx_fill(&g, L.th.rgb[TH_BACKGROUND]);
            screen_texture(&g, &egl, headless, invert);
            sel_say("testcard entry: card %d (%s): the test card screens", chosen + 1, c.img[boot].title);
            settings_run(&se);
            if (g_stop) { chosen = -1; goto testcard_done; }
            sel_say("testcard entry: back to the menu");
            hl = chosen;
            chosen = -1;
            boot = -1;
            goto menu_again;
        }
        /* START in the middle of a move or a beat: the picture of the menu is the resting one */
        if (headless && !o.stream && (moving || beat_from))
            draw_menu(&g, font, &L, &c, &media, hl, mn.boots, mn.remain, mn.action, mn.sound_off);
        if (o.headless) {
            if (gfx_write_ppm(&g, o.headless, invert) < 0)
                sel_log("cannot write %s: %s", o.headless, strerror(errno));
            else
                sel_log("wrote %s (%dx%d)", o.headless, w, h);
        }
        /* the confirm sound: the chosen image's OWN when it loaded one, else the menu-wide
         * sound_confirm.  It starts with the press, and the card grows under it. */
        confirm_t0 = sel_now_ms();
        if (audio_active(au)) {
            confirm = media.own_confirm[chosen] ? media.own_confirm[chosen] : media.confirm;
            music_to(&mu, au, &media, NULL);
            if (confirm) confirm_voice = audio_play(au, confirm, 0);
        }
        /* (the countdown on the SETTINGS tile boots a card that is not the highlighted one) */
        if (mn.g && chosen == hl && !osd_until) {
            mn.hl = hl;
            mn.boots = chosen;
            scene_grow(&sc, &mn, au, chosen, loading_picture(&c, &media, chosen, boot), loading_word(&c),
                       c.img[boot].title, c.img[boot].subtitle);
        }
        /* the LOADING frame names the MEMBER under the GROUP's picture: the
         * card said "a different song set every power-up", so this is the one
         * moment the player is told which set they got */
        draw_loading(&g, font, &media, &L.th, loading_word(&c),
                     c.img[boot].title, c.img[boot].subtitle,
                     loading_picture(&c, &media, chosen, boot));
        if (o.headless) {
            char lp[400];
            snprintf(lp, sizeof lp, "%s.loading.ppm", o.headless);
            gfx_write_ppm(&g, lp, invert);
        }
        present(&g, &egl, headless, invert);
        /* the confirm sound plays to completion under the LOADING frame, then
         * the sink is drained and closed - before the choice file, so the
         * game never finds the device busy. */
        if (audio_active(au)) {
            long long t0 = confirm_t0, cap = t0 + CONFIRM_CAP_MS, done_at = 0;
            const struct audio_clip *cc = confirm;
            char cwhich[CONF_STR + 40];
            int cv = confirm_voice;
            /* `image %d` here is a CARD index, like every other one in this
             * file's log: padsw_test.py pins the wording (see the note on
             * struct media), and the number was always the card's anyway */
            if (media.own_confirm[chosen]) snprintf(cwhich, sizeof cwhich, "image %d sound %s", chosen, conf_card_face(&c, chosen)->confirm);
            else if (cc) snprintf(cwhich, sizeof cwhich, "menu sound %s", c.sound_confirm);
            else snprintf(cwhich, sizeof cwhich, "no sound");
            while (!g_stop) {
                long long now = sel_now_ms();
                audio_pump(au, now);
                if (!done_at && (cv < 0 || !audio_playing(au, cv))) done_at = now + audio_lead_ms(au);
                if (done_at && now >= done_at) break;
                if (now >= cap) { sel_log("confirm sound capped at %d ms", CONFIRM_CAP_MS); break; }
                present(&g, &egl, headless, invert);
            }
            sel_log("confirm: %s, %lld ms under the LOADING frame", cwhich, sel_now_ms() - t0);
        }
        audio_close(au);
        au = NULL;
        /* BOTH FILES GET THE IMAGE, never the card: select.sh's awk counts
         * image= lines and run_game.sh translates an image index, and neither
         * has any idea groups exist.  That is the whole reason the grammar
         * put members in the image array. */
        /* THE CARD IS RECORDED ONLY WHEN THE IMAGE DOES NOT FIND IT AGAIN,
         * which is exactly a random card whose members keep cards of their own.
         * Everywhere else the image resolves straight back to the card it was
         * chosen from, so a second number would say nothing and would change
         * this file for every menu - a group-free card's behaviour is
         * byte-identical to 2.9's on purpose. */
        if (conf_write_last(o.last, boot,
                            conf_card_of_image(&c, boot) != chosen ? chosen : -1,
                            &bags) < 0)
            sel_log("cannot write %s: %s (continuing)", o.last, strerror(errno));
        if (conf_write_choice(o.out, boot) < 0) {
            sel_say("error: cannot write %s: %s", o.out, strerror(errno));
        } else {
            sel_say("chose %d %s%s", boot, c.img[boot].title, rolled);
            rc = 0;
        }
    } else {
        sel_say("error: interrupted before a choice");
    }

    media_log(&media);
    media_stats(&media);
    audio_close(au);
    input_close(in);
    if (!headless) egl_stern_close(&egl);
    art_cache_stop();
    media_free(&media);
    gfx_free(&g);
    gfx_font_free(font);
    sel_log("exit %d", rc);
    sel_log_close();
    return rc;
}
