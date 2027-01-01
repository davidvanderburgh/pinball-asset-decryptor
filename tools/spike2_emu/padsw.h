/* padsw.h - the keyboard -> switch channel, shared by the host and the guest.
 *
 * The two halves of this rig are different architectures in different address
 * spaces: padglhost is a native x86-64 process that owns the X11 window (and so
 * is the only thing that can see a key press), while the switches themselves
 * are filled in by hwshim.so, an ARM library inside the emulated game. The GL
 * ring already proves the pattern - a file under spike2root/dump/ that the host
 * opens by its WSL path and the chrooted guest opens by its /dump path - so the
 * switch channel is the same trick with a much smaller payload.
 *
 * There is deliberately no locking. A writer writes bytes and then bumps its
 * generation; the guest reads the generation, reads the bytes, and re-reads the
 * generation. A torn read costs one frame of a switch being wrong, which is far
 * cheaper than any of the alternatives and is indistinguishable from ordinary
 * switch bounce.
 *
 * ---- THREE REGIONS, ONE WRITER EACH. This is the whole point of the layout.
 *
 * There used to be ONE array, and both the keyboard and the scripts wrote it.
 * padglhost REBUILDS its picture of the switch matrix from scratch on every key
 * event - deliberately, so two keys bound to one switch cannot leave it stuck -
 * so every key press erased every byte swpoke.py, plunge.py, swhold.py or a
 * virtual-playfield click had put there. That is REMAINING item 7: a scoop
 * click that did not register, and a plunge that looked dead, both because
 * David's hands were on the flipper keys at the time.
 *
 *   held[]     KEYBOARD    written only by padglhost, `gen` its counter
 *   scr_held[] SCRIPTS     written only by the .py helpers, `scr_gen`
 *   mrg[]      THE ANSWER  written only by the guest shim, `mrg_gen`
 *
 * The shim merges the first two by LAST EDGE WINS, PER ID - not by OR. An OR
 * cannot work here: padglhost latches the coin door (C) and all six trough
 * balls (B) ON when its window opens, because that is a machine at rest, so
 * under an OR plunge.py could never take a ball OUT of the trough again.
 * Last-edge-wins means a writer only ever moves the ids it actually changed,
 * and a rebuild that re-asserts what was already there moves nothing.
 *
 * mrg[] is what the game is ACTUALLY handed, published back so a reader outside
 * the guest (playfield.py, over 9p) can see it without having to guess at the
 * merge. Reading held[] instead is reading one of the two inputs.
 */
#ifndef PADSW_H
#define PADSW_H

#define PADSW_MAGIC   0x53444150u        /* 'PADS' little-endian */
#define PADSW_MAX_ID  256
#define PADSW_BYTES   4096

/* The boot menu's buttons, by NAME - see cab[] at the end of the block. The
 * order is the menu's own (codeselect's KEY_OF(EV_*)) and padsw.py's CAB_NAMES;
 * a test pins all three. */
#define PADSW_CAB_N        8
#define PADSW_CAB_LEFT     0
#define PADSW_CAB_RIGHT    1
#define PADSW_CAB_START    2
#define PADSW_CAB_ACTION   3
#define PADSW_CAB_SELECT   4
#define PADSW_CAB_PLUS     5
#define PADSW_CAB_MINUS    6
#define PADSW_CAB_BACK     7

struct padsw_shm {
    unsigned magic;
    unsigned gen;                        /* KEYBOARD generation; padglhost only */
    unsigned char held[PADSW_MAX_ID];    /* 1 = this switch id is held ACTIVE */

    /* ---- ONE-SHOT TAP, measured in SPI TRANSFERS rather than milliseconds ----
     *
     * A held cabinet switch AUTO-REPEATS in the game's menus, and the number of
     * repeats depends on how many SPI transfers happen to land inside the hold.
     * That makes a wall-clock press a lottery: measured on the Main Menu, 120 ms
     * and 200 ms moved the cursor 0 rows, 250 ms moved 1 or 2, and 300 ms moved
     * 3. Two "identical" sequences landing on different screens is this, and it
     * is why the handoff's menu recipes never quite reproduce.
     *
     * So do not express a tap in time at all. The guest serves the cabinet word
     * to the game one transfer at a time, and it can simply report the switch
     * made for exactly `tap_reads` of them and then stop - which is the same
     * count on every run, on any host, at any emulation speed.
     *
     * `tap_reads` is a knob rather than a constant because "one transfer" is our
     * unit, not the game's: it debounces over some number of reads of its own,
     * and that number is its business to have and ours to measure.
     *
     * THE SINGLE-WRITER RULE STILL HOLDS. The host writes these and bumps
     * tap_gen; the guest only ever READS them, and remembers separately, in its
     * own memory, which generation it has already served. Nothing here is
     * written from both sides.
     */
    unsigned tap_gen;                    /* host bumps to request a tap        */
    unsigned tap_id;                     /* which switch id                    */
    unsigned tap_reads;                  /* transfers to hold it; 0 means 1    */

    /* ---- THE SCRIPT REGION. Everything that is not a key press writes here:
     * swpoke.py, swhold.py, plunge.py, coilact.py, swinit.py, and the virtual
     * playfield through them. padglhost never touches these two fields, and
     * never zeroes them - not even in its own init, which is why it checks the
     * magic first rather than memsetting the whole block. */
    unsigned scr_gen;                    /* scripts bump after every change    */
    unsigned char scr_held[PADSW_MAX_ID];

    /* ---- WHAT THE GAME IS ACTUALLY BEING HANDED, published by the guest.
     * Written only by hwshim's sw_shm_merge(); read by anyone who wants the
     * truth rather than one of the two inputs. This is a diagnostic output, so
     * nothing in the input path may ever read it back. */
    unsigned mrg_gen;
    unsigned char mrg[PADSW_MAX_ID];

    /* ---- PROVENANCE AND THE CLOCK. Both exist for REMAINING item 16, replaying
     * a session's switch inputs from its log, and both answer a question the
     * `[sw]` line could not.
     *
     * WHY THE REGION IS NOT ENOUGH, which is the whole reason these are here.
     * "Keyboard or script" falls straight out of which array moved, and it is
     * the wrong split: autoattract.sh presses Service Back through swpoke.py,
     * so the rig's own boot press is a SCRIPT edge, indistinguishable from a
     * flipper poke. A replay that re-delivers it doubles up with the
     * autoattract of the new run. The other half is the same shape from the
     * other side - padglhost latches the coin door and six trough balls when
     * its window opens, and that lands in the KEYBOARD array looking exactly
     * like David pressing C and B.
     *
     * So each writer says who it is, in the byte below its own region, BEFORE
     * it bumps its generation. The shim reads the tag in the same pass that
     * observes the change and attributes it to every id that moved. One letter:
     *
     *   k  a real key event          w  padglhost's window-open latch
     *   K  PAD_SW_KEYSIM             a  autoattract.sh's Service Back
     *   p  swpoke.py                 h  swhold.py
     *   l  plunge.py                 c  coilact.py
     *   i  swinit.py                 f  a virtual-playfield click
     *   g  longplay.sh's gameplay    r  swreplay.py re-delivering a log
     *   b  ballfeed.py, answering the game's own trough eject
     *   v  vpx/padcontroller.py: a Visual Pinball table's ball (PAD-775)
     *   m  hwshim.c itself: a node board's MOTOR reaching an end stop
     *      (PAD-237). Not a script - it writes the merge directly, so it
     *      never appears in held[] or scr_held[], only in mrg[] and [sw]
     *   ?  nobody said
     *
     * THE ONE HONEST LIMIT: the shim attributes per MERGE, not per write. Two
     * scripts that both write and bump between two merges collapse into one
     * tag, and the later one wins. In practice autoattract has exited before
     * longplay starts and the playfield is a human clicking, so this has no
     * overlap to lose - but it is an approximation and not a receipt.
     *
     * `guest_t0_ms` is the shim's pad_ms() origin: CLOCK_MONOTONIC in ms, the
     * same clock and the same truncation. A host-side script that reads it can
     * compute the guest's own millisecond WITHOUT tailing a log and without
     * drifting, because qemu-user runs on this same host clock - the two are
     * not merely close, they are the same counter with a different zero. */
    unsigned kbd_src;                    /* padglhost's tag for its last publish */
    unsigned scr_src;                    /* the scripts' tag for theirs          */
    unsigned guest_t0_ms;                /* the shim writes; everyone else reads */

    /* ---- THE RIP (item 26): right-hold makes a spinner spin. --------------
     *
     * A rip is not a hold. The 0x11 switch scan replies with a per-switch
     * LEVEL, and the game counts spins by DIFFING successive scans of that
     * switch's own node - so "held made" is ONE closure however long it lasts,
     * and no pulse loop on the host can beat the scan rate either: each host
     * action is a ~80 ms wsl.exe spawn (measured, item 24) and each closure
     * needs two, a ceiling near 6/s that also saturates SwitchDriver's queue.
     *
     * So the host does not pulse anything. It sets ONE flag here, and the shim
     * ALTERNATES the level it reports on each scan of that switch's node for
     * as long as the flag is set - a closure per two scans, which is the
     * maximum rate a diffed level can carry, by construction, at any scan
     * rate, for one interop call on press and one on release.
     *
     * SINGLE WRITER, like every other region: swspin.py (and only it) writes
     * these; the shim only reads them. The rip never touches scr_held[] or the
     * merge - mrg[] stays the resting level throughout, so a rip that ends
     * simply stops being overridden and the switch is OPEN by construction.
     * That is the stuck-switch property item 24 fought for, inherited free. */
    unsigned spin_gen;                   /* swspin.py bumps after every change */
    unsigned char spin[PADSW_MAX_ID];    /* 1 = rip this switch id             */

    /* ---- THE CABINET BUTTONS BY NAME: what the boot menu reads BEFORE a title
     * has a switch list.
     *
     * Everything above is indexed by the TITLE'S OWN switch ids, and a title's
     * ids come from a list that is built from the game's own run - about a
     * minute into the first start of a title. The boot menu of a multi-image
     * card runs BEFORE that game does, so on a title's first run it had no id
     * for the flippers or for Action, and padglhost (which refuses to publish a
     * playfield key on another title's ids, item 49) had nothing to send: the
     * arrow keys were dead until the menu had counted itself down and booted
     * the default image (beatles, first run on a fresh runtime, 2026-09-19).
     *
     * The menu's eight buttons are the same eight WIRES on every title
     * measured (node 8 bits 25/24 the flippers, node 1 bit 11 Start, bit 2
     * Action, node 0 bits 8-11 the service cluster), so they need no id at
     * all: they are held here BY NAME, in this fixed order, whatever the title
     * or its table. Nothing in the game path reads them - the shim's merge and
     * its [sw] log stay over held[]/scr_held[] only - so a key mapped here can
     * never press a switch on the title that happens to own that index.
     *
     * TWO ARRAYS, ONE WRITER EACH, for the reason held[] and scr_held[] are
     * two: padglhost rebuilds its own on every key event and would erase
     * whatever the virtual playfield's keyboard had written beside it. The
     * reader ORs them. */
    unsigned char cab[PADSW_CAB_N];      /* KEYBOARD's; written only by padglhost */
    unsigned char scr_cab[PADSW_CAB_N];  /* SCRIPTS' (the playfield's keyboard)   */
    /* ---- PAUSE (PAD-204): the Pause key freezes the whole game. -----------
     *
     * padglhost SIGSTOPs the guest and SIGCONTs it on the next press, so every
     * thread, the video pull and the audio feed stop together. The catch is
     * the game's own watchdog: its dispatch loop waits on a condvar with a
     * 10 s pthread_cond_timedwait and calls exit(5) on ETIMEDOUT (PAD-200).
     * The deadline is absolute, so a pause longer than 10 s would expire it
     * and the game would end itself the moment it was resumed.
     *
     * So padglhost counts how long the game has been frozen, and hwshim
     * subtracts that from every clock the game reads and adds it to every
     * absolute deadline the game hands the kernel - for the game, the frozen
     * time never passed. That is also what makes it a TRUE pause: with only
     * the deadline fixed (v1.6.0), the video schedule and the game's timers
     * caught up at resume and the show jumped ahead. padglhost is the only
     * writer; it adds to paused_ms BEFORE the SIGCONT, so the guest can never
     * see a resumed run with a stale count, and it credits a hair less than
     * the real gap, so the game's clock never steps backwards. */
    unsigned paused;                     /* 1 while frozen; padglhost only      */
    unsigned paused_ms;                  /* total ms frozen; padglhost only     */
    /* A pause asked for from ANOTHER window. The key only reached padglhost
     * with the game window focused, and the playfield window is where hands
     * usually are - there Pause and F9 did nothing at all. swkeys.py bumps
     * this counter per press; padglhost toggles once per step it has not
     * seen yet, from the idle poll that keeps running while the game is
     * frozen. A COUNTER, not a flag, so two presses between polls are two
     * toggles and nothing ever has to be cleared by the other side. */
    unsigned pause_req;                  /* presses so far; the scripts only    */
    /* ---- THE ROOT HAND THAT STOPS THE GAME (PAD-204, round 3). A run from
     * the app is a PAD_PIVOT run: the guest runs as ROOT and watch.sh drops
     * the helpers - padglhost included - to the desktop user, and a user
     * cannot SIGSTOP a root process. kill() said EPERM, padglhost logged "no
     * running game to pause" to a file nobody reads, and Pause did nothing
     * at all on every real install; the rig proofs ran watch.sh as the
     * user, where the guest is the user's own.
     *
     * So on those runs padglhost does not signal the game itself. It says
     * what it wants here - stop_want, then a new stop_gen - and pausekeep.py,
     * which watch.sh leaves running as root, signals every `game` process and
     * answers with the count and the generation it served. padglhost waits
     * for that answer before it starts the frozen-time clock, so the credit
     * still errs short. One writer per field, as everywhere in this block. */
    unsigned stop_want;                  /* 1 = frozen, 0 = running; padglhost  */
    unsigned stop_gen;                   /* bumped per request;       padglhost */
    unsigned stop_n;                     /* games signalled;          keeper    */
    unsigned stop_ack;                   /* stop_gen served (after n); keeper   */
    /* ---- GAME SPEED (PAD-484): the game's clock runs k times the wall's. ----
     *
     * A sweep is bound by the game's own waiting - Tech Alerts, ball saves, a
     * 30 s mode - not by the CPU (a rig in a game costs half a core), so the
     * shim runs every clock the game reads, and every wait it makes, k times
     * fast (hwshim.c warp_poll). padspeed.py asks; the shim takes it up at its
     * next clock read and answers. x1000, so 4000 is 4x and 500 slow motion;
     * 0 is "never asked" and means 1x. One writer per field, as everywhere. */
    unsigned speed_req;                  /* x1000 asked for; padspeed.py only   */
    unsigned speed_now;                  /* x1000 in effect;  the shim only     */
    /* ---- REWIND (PAD-2547): padrewind.c takes the game back ten seconds. ----
     *
     * padrewind writes all of these but the two press counters. It bumps
     * paused_ms too, while the game is frozen and padglhost is not pausing it:
     * that credit is what makes the game's clock go back.
     *
     * WHICH FIELDS OF THIS BLOCK GO BACK with the game, and which are now's:
     * mrg, scr_held and the tap go back (they are the game's side, and the balls
     * in the trough); held, cab, spin, the pause and the speed do not (they are
     * the player's hands, which are wherever they are).
     *
     * A helper that remembers what the game did (ballfeed.py, playfield.py)
     * keeps a copy of what it knows per rw_snap and puts back rw_to's copy when
     * rw_gen moves. A counter going DOWN is a rewind, not a fire. */
    unsigned rw_on;                      /* 1 while snapshots are being kept    */
    unsigned rw_snap;                    /* id of the newest snapshot           */
    unsigned rw_gen;                     /* rewinds done; bumped last           */
    unsigned rw_to;                      /* the snapshot the last one went to   */
    unsigned rw_busy;                    /* 1 while a rewind is under way       */
    unsigned rw_avail_ms;                /* how far back it can go now          */
    unsigned rw_back_ms;                 /* how far the last one went           */
    unsigned rw_none;                    /* presses with nothing to go back to  */
    unsigned rw_key;                     /* presses in the game window; padglhost */
    unsigned rw_req;                     /* presses elsewhere; the scripts only */
    /* ---- A VIDEO BEING RECORDED (PAD-2709): the picture on the game's clock. -
     *
     * A sweep at 4x wants no more pictures a real second than at 1x (eglshim.c
     * now_us), but a video recorded at 4x wants every picture the game draws a
     * GAME second. While `film` is 1 the swaps are paced on the game's clock,
     * and the shim counts them, and the ones that came late, so the recorder
     * can tell a game that keeps up from one that does not. They do not go back
     * in a rewind. replayrun.sh clears `film`: the block outlives a run. */
    unsigned film;                       /* 1 while recording; clipcap.py only  */
    unsigned film_swaps;                 /* swaps while filming; the shim only  */
    unsigned film_late;                  /* ... that came late;  the shim only  */
};

#endif
