"""The pinHeck games' hook tables: where the mode runtime meets each build (PAD-1422, PAD-1423;
docs/plans/spooky_modes.md).

A pinHeck game is compiled C on a PIC32MX795 (``<GAME>_Vnnn.PRG``: raw program flash from
0x9D000000).  There is no mode engine and no loader, so the runtime (``padheck.c``) is linked
into the free flash after the program, per build, and joins the game through ONE re-pointed
call: ``tick_site`` is the ``jal houseKeeping`` inside the function every one of the game's
loops (attract, play, bonus count, tilt, service) calls to wait for the next millisecond.  The
runtime's entry calls ``tick_target`` (the game's houseKeeping, unchanged) and then runs the
modes: once per millisecond, whatever the game is doing.  Everything else is read from or
called in the game as it is:

  switch_ram    8 row bytes the switch interrupt keeps: switch n is bit n & 7 of byte n >> 3,
                set while the switch is closed; the runtime sees a new closure as a bit going
                from 0 to 1 between two ticks
  game state    player / ball (0 between games), ball_active (0 from the drain to the next
                ball, through the bonus count), phase (1 serving, 2 shooter lane, 3 in play),
                tilt (set by the game's tilt routine), tilt_warnings, players (of the last game)
  add_score     AddScore(points): the game's own scoring (player score, its packet, replays)
  play_sfx      playSFX(this, channel, folder, clip0, [16] clip1, [20] priority): sound
                SFX/_F<folder>/<folder><clip0><clip1>.wav from the card
  text_str      text(this, 0, column, line, const char *, [20] colour): packet 0x12, 14
                characters a packet; column in 4-pixel steps, line 0..7 (8 pixels each)
  text_show     textLayer(this, 3, on): packet 13 03 xx shows or hides the text layer
  link_send     the link transfer: the 16-byte packet at data_out, command in a1
  coil_fire     fireCoil(this, coil, time): coil 0..23 as the game's SOLENOID TEST numbers them
  lamp_ram      64 brightness bytes the lamp interrupt multiplexes (lamp = column * 8 + row);
                the game's houseKeeping fills it every millisecond from its lamp tables, so a
                value written after houseKeeping (where the runtime runs) holds for that ms
  free_flash    where the runtime is linked (the first 64 KB boundary after the program)
  ram           the runtime's variables: RAM the game never writes (a whole game watched with
                a canary over 0xA0002F48..0xA001DF48)

PAD-1469 (the start rules, lamps, coils and balls of JJP parity), read from each game's code (the
plan's "Ticket 9" section) and proven in the emulator:

  save_timer    the ball save, ms left: the drain handler serves the ball back while it is not 0
                (and cuts it to 0 doing so, outside a multiball); a mode's ball_save raises it
  load_timer    non-zero from a ball's load (the trough's load coil) until it is in the lane
  ball_queue    balls still to load and launch: while it is not 0, no load is running and the
                lane is clear, the game loads one and counts it down (its own add-a-ball and
                multiballs add to it); the ball ends only once every ball is home in the trough
  extra_balls   the player's extra balls waiting (the next-ball code shoots again while not 0)
  ball_limit    the balls-per-game setting + 1 (the next-ball code ends the game past it)
  coil_busy     fireCoil's off times, one word a coil: not 0 while the coil is on
  coil_scale    ms per fireCoil time unit (time * scale, at most 255 ms)
  trough, lane  the trough switches (any ball locks beside them count as home) and the lane's
  coils         the coils a mode may use: name -> (number, its own pulse in ms, may be held).
                Never the flippers, the trough's load coil, the plunger, slings, pops, scoops or
                an unnamed SOLn (JJP's rule); held only a shaker, magnet or post
  lamp_max      a lamp's full brightness in lamp_ram (0..8)

Every address was read from the game's code and proven in tools/pinheck_emu (the plan's
"pinHeck" section says how).  ``sha1`` is the stock PRG's; ``sigs`` are the first 8 bytes of
each function and the tick site's word, checked again so a build that is not this one is
refused by name, never patched blind.
"""
import hashlib
import struct

FLASH = 0x9D000000
FLASH_SIZE = 0x80000            # PIC32MX795F512L

HOOKS = {
    "JET_V004": dict(
        title="Jetsons", size=0x2FF60, sha1="a70445cae2e013ac8c14dba7507657e6cf1583ca",
        gp=0xA0008200, this=0xA0000658,                 # gp - 0x7BA8: the link object
        tick_site=0x9D02EFC8, tick_target=0x9D018BB4,
        add_score=0x9D02BE84, play_sfx=0x9D02F684, video=0x9D02E58C,
        text_str=0x9D02A314, text_show=0x9D02FC3C, link_send=0x9D028BD8, data_out=0xA0002768,
        coil_fire=0x9D02CE5C, tilt_fn=0x9D01F8A4,
        cabinet=0xA000074C, pick_bit=2, switch_ram=0xA0000740, lamp_ram=0xA0002384, score_array=0xA000271C, millis=0xA000087C,
        player=0xA00006E6, ball=0xA0000720, ball_active=0xA0000690, phase=0xA00006C3,
        tilt=0xA000073C, tilt_warnings=0xA000073D, players=0xA00006EC,
        video_abi="jetsons", text_abi="jetsons",
        dmd=(128, 64), text_columns=32, text_lines=8,
        free_flash=0x9D030000, ram=(0xA0010000, 0x800),
        # PAD-1469
        save_timer=0xA00007CC, load_timer=0xA00007D8, ball_queue=0xA0000510, extra_balls=0xA0000728,
        # PAD-2487: the running game mode's number (0 none; 10 multiball, 0x1E cogs, 0x64 the wizard), and each call
        # that starts one: (the call, the start, where a held one goes on (0: as if it had run), its name)
        hold_status=0xA0000616, hold_kind="mode", hold_reads=(),
        hold_calls=((0x9D012848, 0x9D028DF8, 0x9D012580, "multiball"), (0x9D0222FC, 0x9D02783C, 0, "Cogs"),
                    (0x9D007238, 0x9D0210D4, 0, "wizard mode")),
        ball_limit=0xA0002914, coil_busy=0xA00022E0, coil_scale=15, lamp_max=8,
        trough=(34, 35), lane=32, balls=2,
        plunge=(5, 10), plunge_power=None,              # PAD-2367: the coil and the pulse the game launches with
        coils={'KNOCKER': (0, 30, False), 'SHAKER': (1, 75, True)},
        sigs={
            0x9D02EFC8: "ed62400f",                     # jal 0x9D018BB4
            0x9D018BB4: "ac84838fb4858297",
            0x9D02BE84: "e0828297e0ffbd27", 0x9D02F684: "00a0033c1000a993",
            0x9D02E58C: "2f8682932118a000", 0x9D02A314: "d0ffbd271400b1af",
            0x9D02FC3C: "00a0023c682745a0", 0x9D028BD8: "c0ffbd273800beaf",
            0x9D02CE5C: "e0ffbd27ff00a530", 0x9D01F8A4: "c0ffbd2758848427",
        }),
    # PAD-1423.  Domino's and Rob Zombie are AMH's code base (github.com/benheck/AMH), not
    # Jetsons': video() is AMH's video(this, name0, name1, name2, [16] attributes (bit 7 loops),
    # [20] 0, [24] priority) into packet bytes 0..5 (video_abi "amh"), the text is AMH's
    # text(this, line, const char *) - packet 0x0F, byte 0 the line, 13 characters, centred, no
    # text layer to show or hide (text_abi "amh", text_show None) - and AddScore(points, flag)
    # rounds the points down to a multiple of 10 (points_round).  fireCoil(this, coil, time) is
    # Jetsons' on both, with time x15 on Domino's (as Jetsons) and as given on Rob Zombie
    # (coil_scale).  Domino's game globals are Jetsons' block moved up 0xE4 byte for byte.
    "DOM_V006": dict(
        title="Domino's Spectacular Pinball Adventure", size=0x31990,
        sha1="3fbebce7f885563e61dd2e4f5d7f0a8a54c53b23",
        gp=0xA0008200, this=0xA0000724,                 # gp - 0x7ADC
        tick_site=0x9D030920, tick_target=0x9D019F60,
        add_score=0x9D02AC84, play_sfx=0x9D0311AC, video=0x9D02DD84,
        text_str=0x9D0305C0, text_show=None, link_send=0x9D02DBE0, data_out=0xA000261C,
        coil_fire=0x9D02E028, coil_table=0xA0002188, coil_scale=15, tilt_fn=None,
        cabinet=0xA0000830, switch_ram=0xA0000824, lamp_ram=0xA0002248, score_array=0xA00025A0, millis=0xA000097C,
        player=0xA00007CA, ball=0xA0000804, ball_active=0xA0000774, phase=0xA00007A7,
        tilt=0xA0000820, tilt_warnings=0xA0000821, players=0xA00007D0,
        video_abi="amh", text_abi="amh", points_round=10,
        dmd=(128, 32), text_columns=13, text_lines=2,
        free_flash=0x9D040000, ram=(0xA0010000, 0x800),
        # PAD-1469
        save_timer=0xA00008CC, load_timer=0xA00008D8, ball_queue=0xA0000658, extra_balls=0xA000080C,
        # PAD-2487: the running mode's number, and the reads of it a mode starts after (the scoop's, the last letter's)
        hold_status=0xA0000704, hold_kind="mode", hold_reads=(0x9D01270C, 0x9D023A44), hold_calls=(),
        ball_limit=0xA0002735, coil_busy=0xA00021E8, lamp_max=8,
        trough=(1, 2, 3), lane=0, balls=3,
        plunge=(16, 10), plunge_power=0xA0002714,       # PAD-2367: the operator's plunger strength, gp - 0x5AEC
        coils={'KNOCKER': (0, 30, False), 'SHAKER': (1, 75, True), 'MAGNET': (5, 150, True), 'STOP_POST': (6, 225, True)},
        sigs={
            0x9D030920: "d867400f",                     # jal 0x9D019F60
            0x9D019F60: "9085838fb4868297",
            0x9D02AC84: "38848297e0ffbd27", 0x9D0311AC: "00a0033c1000a993",
            0x9D02DD84: "2f878293d8ffbd27", 0x9D0305C0: "00a0023c1c2645a0",
            0x9D02DBE0: "00a0023ce0ffbd27", 0x9D02E028: "e0ffbd27ff00a530",
        }),
    "RZO_V026": dict(
        title="Rob Zombie's Spookshow International", size=0x4B350,
        sha1="9bf575f033cfdb17dd5abad5e05735ea24f0ef24",
        gp=0xA0008200, this=0xA00009C4,                 # gp - 0x783C
        tick_site=0x9D04A2FC, tick_target=0x9D0283C8,
        add_score=0x9D03C388, play_sfx=0x9D04AA90, video=0x9D0431D0,
        text_str=0x9D049ED4, text_show=None, link_send=0x9D047600, data_out=0xA0002AC0,
        coil_fire=0x9D048000, coil_table=0xA000243C, coil_scale=1, tilt_fn=None,
        cabinet=0xA0000304, switch_ram=0xA00002F8, lamp_ram=0xA00025A4, score_array=0xA000296C, millis=0xA0000A1C,
        player=0xA000028A, ball=0xA00002C8, ball_active=0xA0000230, phase=0xA0000263,
        tilt=0xA00002F4, tilt_warnings=0xA00002F5, players=0xA0000290,
        video_abi="amh", text_abi="amh", points_round=10,
        dmd=(128, 32), text_columns=13, text_lines=2,
        free_flash=0x9D050000, ram=(0xA0010000, 0x800),
        # PAD-1469
        save_timer=0xA0000384, load_timer=0xA0000390, ball_queue=0xA00009A0, extra_balls=0xA00002D0,
        # PAD-2487: 1 while a mode may start: every mode of the game's clears it as it starts
        hold_status=0xA0000957, hold_kind="enable", hold_reads=(), hold_calls=(),
        ball_limit=0xA0002CC1, coil_busy=0xA000249C, lamp_max=8,
        trough=(1, 2, 3, 4, 5, 6, 7), lane=0, balls=None,
        plunge=None, plunge_power=None,                 # no multiball there: its balls are not known
        coils={},
        sigs={
            0x9D04A2FC: "f2a0400f",                     # jal 0x9D0283C8
            0x9D0283C8: "4c80838f6c818297",
            0x9D03C388: "32828293d8ffbd27", 0x9D04AA90: "00a0033c1000a993",
            0x9D0431D0: "e7818293b8ffbd27", 0x9D049ED4: "00a0023cc02a45a0",
            0x9D047600: "00a0023ce0ffbd27", 0x9D048000: "e0ffbd27ff00a530",
        }),
}

#: the names the runtime is linked against (padheck.c's GAME_* symbols), in the order build.sh
#: passes them; every entry must have them all
LINK_KEYS = ("gp", "this", "tick_target", "add_score", "play_sfx", "text_str", "text_show",
             "link_send", "data_out", "coil_fire", "switch_ram", "lamp_ram", "score_array",
             "millis", "player", "ball", "ball_active", "phase", "tilt", "free_flash",
             # PAD-1469
             "save_timer", "load_timer", "ball_queue", "extra_balls", "ball_limit", "coil_busy",
             # PAD-2137: co-op and teams add up the players' scores
             "players",
             # PAD-2367: a mode's ball in the shooter lane launched as hard as the operator set it (None: a fixed pulse)
             "plunge_power",
             # PAD-2487: the byte the game's own modes are known by (hold_kind says how it reads)
             "hold_status",
             # PAD-2493: the cabinet buttons' word (board.py's bits; pick_bit: the launch button's, where there is one)
             "cabinet")


class Refused(Exception):
    pass


def stem_of(name):
    """``JET_V004`` for ``.../Jetsons/JET_V004.PRG``."""
    return name.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0].upper()


def identify(prg):
    """The HOOKS key of a stock PRG (by its sha1), or None."""
    h = hashlib.sha1(prg).hexdigest()
    for stem, t in HOOKS.items():
        if t["sha1"] == h:
            return stem
    return None


def check(prg, stem):
    """Refused unless ``prg`` is the stock build ``stem`` its hook table was read from."""
    t = HOOKS.get(stem)
    if t is None:
        raise Refused("no mode runtime for %s: the builds PAD knows are %s" % (stem, ", ".join(sorted(HOOKS))))
    if len(prg) != t["size"] or hashlib.sha1(prg).hexdigest() != t["sha1"]:
        raise Refused("%s is not the stock %s PAD read its hooks from (%d bytes, sha1 %s); a modes "
                      "build starts from the stock file" % (stem, t["title"], len(prg), hashlib.sha1(prg).hexdigest()[:12]))
    for a, sig in t["sigs"].items():
        got = prg[a - FLASH:a - FLASH + len(sig) // 2].hex()
        if got != sig:
            raise Refused("%s: %08X holds %s, not %s - not the build its hooks were read from" % (stem, a, got, sig))
    return t


def jal(target):
    return 0x0C000000 | ((target >> 2) & 0x3FFFFFF)


def word(prg, a):
    return struct.unpack_from("<I", prg, a - FLASH)[0]
