/* conf.h - images.conf, the last-choice file and the choice file.
 *
 * images.conf v2 (one image per line, index = order, 0-based):
 *   # comment
 *   image=<device>|<title>|<subtitle>[|<art>|<anim>|<music>[|<confirm>]]
 *   group=[+]<members>|<title>|<subtitle>[|<art>|<anim>|<music>[|<confirm>]]
 *                            several images shown as ONE card; confirming it
 *                            boots one member at random (item 106).  <members>
 *                            is 0-based image indexes as a range and/or a list
 *                            ('3-5', '3,5,7-9'); the rest of the line is a
 *                            card's display fields, exactly as an image line
 *                            carries them.  The line is written immediately
 *                            before its first member and the card sits in the
 *                            menu where the line sits.  Members are ordinary
 *                            image= lines and keep their image indexes, so
 *                            select.sh and the choice file are untouched.
 *                            A LEADING '+' KEEPS THE MEMBERS VISIBLE: they get
 *                            their own cards as well as the group's, so one
 *                            card can offer "surprise me" beside the very
 *                            builds it rolls between (David, 2026-09-10:
 *                            "what if i want RANDOM|CUSTOM1|CUSTOM2?").
 *                            Without it a group CONSUMES its members, which is
 *                            the forty-variant jukebox and stays the default.
 *   default=<index>          highlight when there is no usable last-choice file
 *                            (an IMAGE index; a member highlights its group's
 *                            card, unless that member keeps a card of its own)
 *   default_card=<index>     highlight this CARD instead, 0-based in menu
 *                            order.  THE ONLY WAY TO NAME A KEEPING GROUP'S
 *                            CARD: once its members keep cards of their own,
 *                            no image index resolves to the group, and a
 *                            random card the countdown cannot land on is
 *                            useless for an unattended power-up - which is the
 *                            whole point of the card.  Wins over default=.
 *   timeout=<seconds>        0 = wait for ever
 *   boot_menu=<word>         HOW THE MENU IS REACHED (Simon, 2026-11-22: "1. Multiboot
 *                            menu alone 2. Multiboot menu plus facility to reinvoke
 *                            [it with] the flippers 3. No menu appears, available only
 *                            through flippers"): 'menu' (the default) = at power-up,
 *                            as always; 'flipper' = at power-up, and the RIGHT
 *                            FLIPPER held flip_hold= seconds in attract (no game on)
 *                            comes back to it (padmenu.so, in the game); 'hidden' =
 *                            no menu: a short screen names the image about to start
 *                            and says to hold the right flipper, which opens the
 *                            menu; otherwise that image boots, and the flipper
 *                            comes back to the menu from attract as with 'flipper'.
 *                            An unknown word is warned about and read as 'menu'
 *   back_hold=<seconds>      PAD-1309: BACK held this long in a game restarts into the
 *                            menu (padmenu.so; default 3, 0 off).  A card that says
 *                            boot_menu= gets a line on the menu naming the ways back
 *                            that are on (BACK, the right flipper, both)
 *   menu_rows=on             the games' service menus may change the menu (Simon,
 *                            2026-11-27): their BOOT MENU (Off / On) and BOOT MENU
 *                            TIMER rows; padmenu.so keeps the card's one value in
 *                            /data/padmenu.boot ("menu <0|1>", "timer <s>"), which
 *                            wins over boot_menu= (Off: hidden; On: shown, with the
 *                            flipper way back if hidden had it) and timeout=.
 *                            Absent or anything else: the file is never read
 *   flip_hold=<seconds>      the right flipper's hold for boot_menu=flipper|hidden
 *                            (default 5; 1..30)
 *   flip_guard=<seconds>     ...and how long the flippers must have been off - no
 *                            game on - before a hold counts: a tilt, the bonus
 *                            between balls and the initials after a game switch them
 *                            off too (default 60; 0..600).  Read by padmenu.so.
 *   heading=<text>           the line across the top (default "SELECT GAME
 *                            CODE"); free UTF-8 text, shrunk and then cut to
 *                            the glass, and a line of nothing but spaces
 *                            leaves the top of the menu empty
 *   footer=<text>            the INSTRUCTIONS line under the cards, the one
 *                            that names the buttons ("LEFT / RIGHT FLIPPER:
 *                            choose      START: boot").  Absent = this
 *                            program's own wording, which names the buttons
 *                            this machine HAS (an Action button on the
 *                            lockdown bar is named only where one is wired);
 *                            free UTF-8 text replaces it for every machine,
 *                            and an empty one leaves the line off the glass
 *                            altogether (BEN, PAD-190: "make the instructions
 *                            also customizable and/or visible")
 *   counter=<on|off>         whether the "<  N / M  >" line under the cards is
 *                            drawn (default on; a carousel is the only layout
 *                            that has one).  'off' takes it off the glass -
 *                            somebody whose cards are their own artwork does
 *                            not need the menu counting them (BEN, PAD-190).
 *                            An unknown word is warned about and the line is
 *                            drawn: a typo must never take something off the
 *                            glass silently
 *   countdown_word=<text>    the first word of the countdown line ("starting
 *                            <title> in 9 s"); default "starting", free UTF-8
 *                            text, and an empty one is a CHOICE - the line is
 *                            then "<title> in 9 s" with no word at all
 *                            (PAD-195: a word of the owner's own also opens
 *                            the LOADING frame - "Loading <title>..." - where
 *                            "starting" and no word keep "LOADING <title>...")
 *   text_size=<word>         how big a card's title and subtitle are drawn:
 *                            'uniform' (the default) = ONE size for the whole
 *                            menu, the largest every card's text fits at, so a
 *                            long name does not come up smaller than a short
 *                            one; 'per-card' = each card fits its own, which is
 *                            what the menu did before there was a choice.  An
 *                            unknown word is warned about and 'uniform' is used
 *   font=<path>              optional TrueType font
 *   media=<dir>              where the media names resolve (default
 *                            /usr/local/codeselect/media; --media overrides)
 *   backdrop=<png>           a picture behind the whole menu and its loading
 *                            screen, cropped to cover the glass (PAD-2788);
 *                            absent or not readable = the theme's background
 *   soundtrack=<wav>         one song looped under the whole menu; a card with
 *                            music of its own plays that while highlighted, and
 *                            the song goes on where it was (PAD-2788)
 *   sound_move=<wav>         played on every LEFT/RIGHT/-/+ edge
 *   sound_confirm=<wav>      played to completion on START/Select, for every
 *                            image that does not name a <confirm> of its own
 *   volume=<0-100>|machine   software mix gain (default 50), or 'machine' = the
 *                            machine's own MASTER VOLUME SETTING, read off the
 *                            card's /data/nv mirror (nvm.h); --volume still wins
 *   machine_volume=<dir>|<sha1 hex>|<0-63>  with volume=machine: the store
 *                            (/data/nv/<title>/NVM), the record's key, and the
 *                            title's factory level for a machine with no store yet
 *   edition=<dir>|<sha1 hex>|<n>  EDITIONS, NO MENU (PAD-495): every image is an
 *                            edition of one game, in order, and the game's own
 *                            EDITION setting (values 1..n, set in its operator
 *                            menu) says which boots - read off the same
 *                            /data/nv/<title>/NVM mirror as machine_volume=,
 *                            before anything is drawn.  Edition k boots image
 *                            k-1; no setting read, or one outside 1..n or past
 *                            the image lines, boots image 0.  The menu never
 *                            shows on such a card.
 *   mixer_volume=<0-63>      optional: apply the game's codec curve to the
 *                            ALSA 'PCM' selem (hardware only; untouched when absent)
 *   theme=<name>             the menu's colours: a built-in theme (themes.json;
 *                            the default is 'midnight') or 'custom'
 *   color_<role>=RRGGBB      one colour on top of the theme (the roles are in
 *                            themes.json); a bad value is counted and ignored
 *   volume_max=<0-100>       the menu's level never goes above this, whatever
 *                            volume=, --volume or the remembered level say
 *                            (item 120; the build's own VOLUME_CEILING, 100,
 *                            is the most it can be; the JJP build's 100 plays
 *                            at 10% of the samples, VOLUME_FULL_PCT, PAD-219)
 *   color_profile=<image>|<gamma r g b>|<gain r g b>|<lift r g b>|<saturation>[|<name>]
 *                            image N's game draws through a colour profile in
 *                            the one shape the menu can adjust (PAD-307), and
 *                            these are the numbers it was BUILT with: the
 *                            starting point of Settings > Color correction and
 *                            what "Back to as built" puts back.  A line whose
 *                            image is not on the card, or whose numbers are
 *                            out of range, is warned about and dropped - that
 *                            image is then simply not adjustable.  (Not one of
 *                            the color_<role>= theme keys: it is matched
 *                            first.)
 *   settings=<on|off>        the SETTINGS tile at the end of the menu (PAD-307):
 *                            'on' (the default) offers it whenever it has
 *                            something to set - today, any color_profile=
 *                            line or test= line; 'off' never does.  An unknown word is
 *                            warned about and read as 'on'
 *   testcard=<on|off>        PAD-1279: 'on' makes this a TEST CARD - no menu
 *                            and nothing to boot: the Settings screens (Color
 *                            correction for its image= lines' color_profile=,
 *                            Test pictures) from power-up to power-off, with
 *                            no way back to a menu and no idle exit
 *   image=testcard|<title>|<subtitle>  THE TEST CARD ENTRY on a game card
 *                            (Simon, 2026-11-23: "a 1.16 vanilla plus the test
 *                            card").  An image line whose device is the word
 *                            `testcard` boots nothing: choosing it (by hand,
 *                            the countdown, or a card with no menu at power-up)
 *                            opens the test card screens, and ACTION on their
 *                            top screen comes back to the menu.  It is an image
 *                            like any other otherwise - default= can name it and
 *                            the last-choice file remembers it - so "start on the
 *                            test card" is default=<its index>.  Its files are
 *                            in test_dir= (mkmulticard --test-entry: /games/padtest)
 *   test=<file>|<label>      one of the card's own test items (PAD-1279), up
 *                            to CONF_MAX_TESTS: a PNG, an animated GIF or a
 *                            WAV in the media directory, shown or played by
 *                            Settings > Test pictures after the built-in
 *                            patterns (testpics.h).  The label defaults to the
 *                            file name; a name with a '/' is dropped
 *   test_dir=<dir>           PAD-1279: where the test files are, when not with
 *                            the media - a TEST CARD keeps them on its own p3
 *                            (/games, which fstab mounts before the menu runs),
 *                            sized to them, as the system partition has no room
 *   test_image=<file>|<label>  the TEST CARD's own lists (PAD-1279, DragonRR:
 *   test_video=<file>|<label>  "DEFAULT PAD TEST CARD / IMAGES / VIDEOS /
 *   test_scene=<file>|<label>  SCENES / SOUNDS"): the same as test= with the
 *   test_sound=<file>|<label>  list it goes in said.  An image or scene is a
 *   test_layered=<file>|<label>  (LAYERED SCENE TESTS: a clip, its overlay beside it)
 *                            PNG, a video a .padv (video.h) or a GIF, a sound
 *                            a WAV; test= puts a .png under IMAGES, a .gif or
 *                            .padv under VIDEOS and a .wav under SOUNDS
 *   key_left=<byte>.<bit>    JJP only (--input jjpio): where the LEFT flipper
 *   key_right=<byte>.<bit>   / RIGHT flipper / START / Volume+ / Volume- sit
 *   key_start=<byte>.<bit>   in the I/O board's 64-byte frame, active low.
 *   key_plus=<byte>.<bit>    Absent = the places JJP's own installer reads
 *   key_minus=<byte>.<bit>   (1.0, 1.2, 3.0) and the device table's volume
 *                            pair (1.5, 1.6); a value that is not
 *                            <0-63>.<0-7> is warned about and ignored.  A
 *                            comma and a second <byte>.<bit> is the same
 *                            button in a second place - the GNR's lockdown-
 *                            bar Action button beside START is
 *                            key_start=3.0,3.4 (David, 2026-09-14).  A Stern
 *                            card ignores them.
 *   switch_left=<n>[,<n2>]   Barrels of Fun only (--input fast, PAD-342): the
 *   switch_right=<n>[,<n2>]  LEFT flipper / RIGHT flipper / START as switch
 *   switch_start=<n>[,<n2>]  numbers in the FAST Neuron's SA: reply, and after
 *                            a comma a second switch that does the same
 *                            (Labyrinth's LAUNCH button beside START:
 *                            switch_start=14,20).  Absent = Labyrinth's 15,
 *                            22, 14; a value that is not 0-255 is warned
 *                            about and ignored.
 *   start_wire=<node>.<bit>  Stern only (--input hw, PAD-2217): where START
 *                            sits on the node bus.  Absent = node 1 bit 11,
 *                            every full-size Spike 2.  The Home Editions have
 *                            no node 1 board: Jurassic Park Home is 8.39,
 *                            Star Wars Home 8.35.  Node 1 or 8, bit 0-63; any
 *                            other value is warned about and ignored.
 *   action=on|off            Stern only (PAD-2217): off = the cabinet has no
 *                            lockdown-bar Action button, so the footer names
 *                            START alone and node 1 bit 2 is not read.
 *                            Absent or on = the button is read.
 *
 * A GROUP IS NEVER FATAL.  A member index naming no image line is dropped, a
 * group left with no member is dropped, an image named by two groups belongs
 * to the first, and image 0 is a member only in a KEEPING group - in a
 * consuming one the primary would lose its card, and the primary is what the
 * machine boots when the menu is not honoured.  Each of those is recorded in conf.warn[] for
 * the caller to log.  Only the LIMITS below refuse a file, exactly as too
 * many image lines always has.
 *
 * <device> is the block device on hardware ('/dev/mmcblk0p3', '/dev/mmcblk0p7',
 * or '/dev/mmcblk0p7:img2' = a partition plus a subdirectory holding a whole
 * games tree) and an opaque token in the emulator (p3, p7, p7:img2). Titles
 * and subtitles are free UTF-8 text. Fields 4-7 are media FILE NAMES relative
 * to the media directory (empty = none); 3-field and 6-field lines stay valid.
 * Field 7 is that image's OWN confirm sound: empty or absent falls back to the
 * menu-wide sound_confirm=. Unknown keys are ignored so the file can grow.
 */
#ifndef CODESELECT_CONF_H
#define CODESELECT_CONF_H

#include "theme.h"
#include "colour.h"

/* THREE limits, because a group card makes images and cards different things.
 *
 *   CONF_MAX_IMAGES  image= lines, which are the trees on the card.  A group
 *                    of 40 song-set variants is 40 of these behind ONE card,
 *                    so this is the number item 106 raised.
 *   CONF_MAX_CARDS   what the menu draws and what the player scrolls through:
 *                    ungrouped images plus groups.  Every per-card array in
 *                    codeselect.c is sized off this one.
 *   CONF_MAX_GROUPS  group= lines.
 *
 * CONF_MAX_CARDS is overridable from the command line ONLY so `make check`
 * can build a second binary past 32 and prove the animation tick has no width
 * limit any more (item 105); a card is built against the defaults and
 * mkmulticard.py's MAX_IMAGES / MAX_CARDS / MAX_GROUPS must match them. */
#ifndef CONF_MAX_IMAGES
#define CONF_MAX_IMAGES 64
#endif
#ifndef CONF_MAX_CARDS
#define CONF_MAX_CARDS 16
#endif
#ifndef CONF_MAX_GROUPS
#define CONF_MAX_GROUPS 8
#endif
/* ...and the SETTINGS TILE (PAD-307) rides on top of them: it is a card the
 * menu draws and the player scrolls to, but not one of the conf's, so a menu
 * of CONF_MAX_CARDS still has room for it.  Every per-card array that the
 * menu walks is sized off this. */
#define CONF_MAX_MENU (CONF_MAX_CARDS + 1)
#define CONF_STR 200
/* boot_menu= (Simon, 2026-11-22) */
#define BOOT_MENU_MENU    0          /* the menu at power-up, as always */
#define BOOT_MENU_FLIPPER 1          /* ...and the right flipper back to it from attract */
#define BOOT_MENU_HIDDEN  2          /* no menu unless the right flipper is held */
#define FLIP_HOLD_DEFAULT 5
#define FLIP_GUARD_DEFAULT 60
#define BACK_HOLD_DEFAULT 3          /* padmenu.so's own when back_hold= is absent */

/* dropped members, dropped groups and the like: never fatal, so they are
 * collected here and the caller logs them */
#define CONF_MAX_WARN 16
#define CONF_WARN_STR 200

struct conf_image {
    char device[CONF_STR];
    char title[CONF_STR];
    char subtitle[CONF_STR];
    char art[CONF_STR];       /* still picture (PNG), or "" */
    char anim[CONF_STR];      /* animated GIF, or "" */
    char music[CONF_STR];     /* WAV looped while highlighted, or "" */
    char confirm[CONF_STR];   /* WAV played when THIS image is confirmed, or
                               * "" = use the menu-wide sound_confirm */
};

/* A GROUP CARD.  `card` is what the menu draws - the same seven display
 * fields an image line carries, so every drawing path takes one of these and
 * neither knows nor cares which kind of card it came from; `card.device` is
 * unused, because a group boots whichever member the roll picks. */
/* HOW A RANDOM CARD PICKS (item 106).  The word sits in the member spec,
 * before the range and after the optional '+': `group=+shuffle:1-2|...`.
 *
 *   any       every member every time - dice, with no memory.  Two members
 *             means it can hand you the same one twice, because that is what
 *             random does.
 *   not-last  never the one it booted last.  With two members this alternates
 *             for ever, which is why it is not the default any more.
 *   shuffle   every member once before any of them comes round again - a deck,
 *             dealt and reshuffled.  What "shuffle" means on a music player,
 *             and what a forty-set jukebox wants.
 */
/* NOT_LAST IS ZERO, so a conf with no word behaves as every card built
 * before there was a choice did.  What the tab writes on a NEW card is its own
 * decision and it writes the word out, so the menu says what it does. */
enum conf_roll { CONF_ROLL_NOT_LAST = 0, CONF_ROLL_ANY, CONF_ROLL_SHUFFLE };
const char *conf_roll_name(int roll);
int conf_roll_from_name(const char *word);      /* -1: not one of them */

/* WHAT A SHUFFLE HAS ALREADY DEALT, per group, kept across power-ups in the
 * last-choice file.  A deck with every card dealt is reshuffled. */
struct conf_bags {
    int n[CONF_MAX_GROUPS];
    int m[CONF_MAX_GROUPS][CONF_MAX_IMAGES];
};

struct conf_group {
    struct conf_image card;
    int member[CONF_MAX_IMAGES];
    int nmember;
    /* the members keep their own cards too ('+' on the member spec) */
    int keep;
    int roll;                /* enum conf_roll */
};

/* ONE ENTRY PER THING THE MENU DRAWS, in conf-file line order.  Exactly one
 * of the two is >= 0 - except the SETTINGS tile, which boots nothing and is
 * neither (conf_card_is_settings). */
struct conf_card {
    int image;    /* a plain card: the image it boots */
    int group;    /* a group card: the group it draws and rolls from */
};

/* THE COLOUR PROFILE AN IMAGE'S GAME WAS BUILT WITH, from its color_profile=
 * line (PAD-307); set = 0 for an image the menu cannot adjust */
struct conf_colour {
    int set;
    struct colour built;
    char name[64];
};

/* ONE OF THE CARD'S OWN TEST ITEMS (PAD-1279): a media file name and what
 * Settings > Test pictures calls it */
#define CONF_MAX_TESTS 64
/* the TEST CARD menu's lists (TK_NONE: the file is not one any list takes).  TK_LAYERED (Simon, 2026-11-26: "add
 * another menu item 'Layered Scene Tests' so Layered tests have their own area rather than being grouped into
 * videos"): a clip with the scenes drawn over it (overlay.h, the .pado beside it) */
enum { TK_NONE, TK_IMAGE, TK_VIDEO, TK_SCENE, TK_SOUND, TK_LAYERED };
struct conf_test {
    char file[CONF_STR];
    char label[CONF_STR];
    int kind;                        /* TK_* */
};

struct conf {
    struct conf_image img[CONF_MAX_IMAGES];
    int n;
    struct conf_group grp[CONF_MAX_GROUPS];
    int ngroups;
    struct conf_card cards[CONF_MAX_MENU];
    int ncards;                      /* the settings tile included, when there is one */
    struct conf_colour colour[CONF_MAX_IMAGES];
    int ncolour;                     /* images with a usable color_profile= line */
    struct conf_test test[CONF_MAX_TESTS];   /* test= lines, in order (PAD-1279) */
    int ntest;
    int ntest_flat;                  /* ...of them plain test= lines (Settings > Test pictures);
                                        the rest, test_<kind>=, are the test card's own lists */
    int testcard;                    /* testcard=on: a TEST CARD, no menu, nothing boots (PAD-1279) */
    int boot_menu;                   /* boot_menu= BOOT_MENU_* (Simon, 2026-11-22) */
    int flip_hold;                   /* flip_hold= seconds (5) */
    int flip_guard;                  /* flip_guard= seconds (60; padmenu.so's) */
    int back_hold;                   /* back_hold= seconds (3; 0 off) - padmenu.so's, said on the menu */
    int boot_menu_set;               /* the card said boot_menu= at all: its menu names the ways back */
    int menu_rows;                   /* menu_rows=on: the games' BOOT MENU rows decide (Simon, 2026-11-27) */
    int settings;                    /* settings=: 1 = offer the tile when it has something to set */
    int settings_card;               /* the tile's card index (always the last), or -1 */
    struct conf_image settings_face; /* what the tile draws */
    short card_of[CONF_MAX_IMAGES];  /* the card each image belongs to */
    char warn[CONF_MAX_WARN][CONF_WARN_STR];
    int nwarn;                       /* may exceed CONF_MAX_WARN: the count is honest, the text is capped */
    int def;          /* default=  (-1 when absent) */
    int def_card;     /* default_card=  (-1 when absent); wins over def */
    int timeout;      /* timeout=  (-1 when absent) */
    char heading[CONF_STR];        /* heading= ("" when absent = the built-in line) */
    int heading_set;               /* ...and whether the key was there at all, so an
                                    * empty one can mean "no heading" (C FB, PAD-135) */
    int text_uniform;              /* text_size=: 1 = one text size for the whole menu
                                    * (the default), 0 = each card fits its own */
    int counter;                   /* counter=: 1 = the "< N / M >" line under a
                                    * carousel is drawn (the default), 0 = it is not */
    char footer[CONF_STR];         /* footer= ("" = no instructions line at all)... */
    int footer_set;                /* ...and whether the key was there at all, so an
                                    * absent one keeps THIS program's wording, which
                                    * follows the buttons the machine has (PAD-190) */
    char countdown_word[CONF_STR]; /* countdown_word= ("" = a countdown with no word
                                    * in front of the title at all)... */
    int countdown_word_set;        /* ...and whether the key was there at all, so an
                                    * empty one can mean that (PAD-190, heading='s rule) */
    char font[CONF_STR];
    char media[CONF_STR];          /* media= ("" when absent) */
    char test_dir[CONF_STR];       /* test_dir= (PAD-1279): where test files are, "" = media */
    char backdrop[CONF_STR];       /* the picture behind the menu, "" when absent */
    char soundtrack[CONF_STR];     /* the song under the whole menu, "" when absent */
    char sound_move[CONF_STR];     /* "" when absent */
    char sound_confirm[CONF_STR];  /* "" when absent */
    int volume;        /* volume= 0..100 (-1 when absent; the program defaults to 50) */
    int volume_machine;            /* volume=machine: follow the machine's own setting */
    char mv_store[CONF_STR];       /* machine_volume= the store dir ("" when absent)... */
    unsigned char mv_key[20];      /* ...the record's SHA1 key... */
    int mv_key_set;                /* ...(1 when a valid one was given)... */
    int mv_default;                /* ...and the title's factory level (-1 when absent) */
    char ed_store[CONF_STR];       /* edition= the store dir ("" when absent)... */
    unsigned char ed_key[20];      /* ...EDITION's SHA1 key... */
    int ed_key_set;                /* ...(1 when a valid one was given)... */
    int ed_values;                 /* ...and how many editions (0 = not an editions card) */
    /* Simon (2026-12-03): edition=pad|<key>|<n>|<default> - EDITION kept as one of PAD's shared settings, its pick read
     * from the runtime's settings file (ED_PAD_STATE, "<key> <value>" lines) instead of the game's NVM mirror */
    int ed_pad;                    /* 1 for that kind... */
    char ed_name[CONF_STR];        /* ...the setting's key in the file ("edition")... */
    int ed_default;                /* ...and the edition booted while the file has no value for it (1..n) */
    int mixer_volume;  /* mixer_volume= 0..63 (-1 when absent = leave the mixer alone) */
    int volume_max;    /* volume_max= 0..100 (-1 when absent = the build's ceiling) */
    char theme[CONF_STR];          /* theme= ("" when absent = the default) */
    unsigned color[TH_N];          /* color_<role>= overrides... */
    unsigned char color_set[TH_N]; /* ...and which roles the conf set */
    int bad_colors;    /* color_ keys with an unknown role or a value that is not RRGGBB: ignored, counted */
    int jjp_byte[5], jjp_bit[5];   /* key_left/right/start/plus/minus= (byte -1 when absent) */
    int jjp_byte2[5], jjp_bit2[5]; /* ...and the second position after the comma (byte -1 = none) */
    int fast_sw[3], fast_sw2[3];   /* switch_left/right/start= (-1 when absent), and the second switch */
    int start_node, start_bit;     /* start_wire= (node -1 when absent = node 1 bit 11) */
    int no_action;                 /* action=off: no lockdown-bar Action button */
};

/* 0 ok (c->n >= 1), -1 error with a message in err. */
int conf_load(struct conf *c, const char *path, char *err, int errlen);

/* 1 when any CARD names art or an animation (the art layout is used) */
int conf_has_art(const struct conf *c);

/* THE CARD ACCESSORS.  Everything visual walks cards through these; only the
 * boot decision and the two index files still speak in images. */

/* what card `k` draws: its own fields for a plain card, the group's for a
 * group card.  Never NULL for 0 <= k < c->ncards. */
const struct conf_image *conf_card_face(const struct conf *c, int k);

/* the card image `i` belongs to, or -1 when the index names no image.  A
 * member's card is its GROUP's, which is how a remembered member re-highlights
 * the jukebox card. */
int conf_card_of_image(const struct conf *c, int i);

/* the image card `k` boots, or -1 when it is a group and the caller must roll
 * (or the settings tile, which boots nothing: ask conf_card_is_settings first) */
int conf_card_boots(const struct conf *c, int k);
/* is card `k` the SETTINGS tile (PAD-307)? */
int conf_card_is_settings(const struct conf *c, int k);
/* the device word of the TEST CARD ENTRY, and is image `i` it? */
#define CONF_TESTCARD_DEVICE "testcard"
int conf_image_is_testcard(const struct conf *c, int i);

/* how many images card `k` can boot (1 for a plain card), and the m'th of
 * them (-1 when out of range) */
/* which GROUP a card is, or -1 for an ordinary one.  conf_card_nmembers()
 * answers 1 for an ordinary card - it has one image - so it cannot be asked
 * this question. */
int conf_card_group(const struct conf *c, int k);
int conf_card_nmembers(const struct conf *c, int k);
int conf_card_member(const struct conf *c, int k, int m);

/* The last-choice file holds one line "<index>\n". -1 when missing/invalid. */
/* The menu's own memory: the IMAGE that booted, and the CARD it was chosen
 * from (-1 when the file predates the second number, or does not say).  THE
 * CARD IS THE HONEST MEMORY for a random card whose members keep cards of
 * their own: the player chose "roll one", not the build the roll landed on. */
int conf_read_last(const char *path, int *card, struct conf_bags *bags);
int conf_write_last(const char *path, int idx, int card, const struct conf_bags *bags);
/* which group a card is, and how that group picks */
int conf_card_roll(const struct conf *c, int k);

/* The choice file: "<index>\n", written atomically (tmp + rename). 0 ok. */
int conf_write_choice(const char *path, int idx);

/* THE LEVEL THE FRONT VOLUME BUTTONS SET (JJP, item 120): one line
 * "<0-100>\n" on perm beside the last-choice file, then "conf <0-100>\n":
 * the card's own level it was set against (PAD-216), written atomically.
 * Read: the level, or -1 when the path is empty, the file is missing or it
 * holds anything but a number 0-100; *base gets the second line's level, or
 * -1 when there is none (a file an older build wrote).  Write: 0 ok, -1
 * with errno. */
int conf_read_volume(const char *path, int *base);
int conf_write_volume(const char *path, int volume, int base);

#endif
