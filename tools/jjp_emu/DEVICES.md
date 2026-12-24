# What the game sends each JJP board, and what it expects back

Read out of the shipping Wonka game (3.03), its kernel modules (Wonka image,
`/lib/modules/5.13.0-40-generic/extra/jjp_*.ko`) and a live run for PAD-1925.  What is proven
and what is not is marked.  Wonka never talks to the stepper, LilyPad, ACC,
TOP or TOP2 boards (see the census below).

## The boards are frame pipes, nothing more

Every board driver (`jjp_bulk_io`, `jjp_bulk_led`, `jjp_int_acc`, `_cab`,
`_led`, `_lily`, `_step`, `_top`) moves fixed 64-byte frames: `write()` sends
one OUT frame, `read()` returns the last IN frame without blocking.  There is
no command set in the drivers.  The only ioctl anywhere is `0x6465`, on the
LilyPad and stepper drivers, and it returns the board's USB revision (the
device's bcdDevice) as the call's value; the game uses it to decide whether a
board needs a firmware update.  So every motor, stepper and coil command is
inside the frames.

| node          | board (jjpshm.h) | units           |
|---------------|------------------|-----------------|
| jjpio100      | IO   0           | coils, switches |
| jjpled100     | LED  1           | lamps           |
| jjpacc100     | ACC  2           |                 |
| jjpcab100     | CAB  3           | cabinet buttons in, cabinet LED pages out (channels 801 on) |
| jjptop100     | TOP  4           |                 |
| jjptop2100    | TOP2 5           |                 |
| jjplp100..115 | LILY 6           | 16 LilyPads     |
| jjpstep100..115 | STEP 7         | 16 stepper boards |

## Coils, flippers and motors on the IO board (proven from the game)

Each coil is one bit of the IO board's OUT frame (swdump.py reads its byte and
bit out of the game's Coil objects).  The board has no PWM and no rules: the
game writes the frame about every millisecond and does the timing itself.

- **Pulse**: the bit goes high for the coil's pulse time, then low.
- **Hold / PWM**: `Coil::coil_duty` picks one of 33 patterns from
  `coil_duty_table`.  Pattern k has k of its 32 bits set, spread out evenly,
  and the game steps through it one bit per write.  The duty is k/32.
- **Dual duty** (`coil_dual_duty`, flippers): a full-on pulse, then a hold
  pattern.
- **Flippers are software.** `Flipper::realtime_work` reads the button and
  drives the coil each tick. `change_hold_duty_cycle` and the `adj_*_duty`
  adjustments set the hold. A byte in each `Flipper` turns it on and off;
  `jjpe_flippers_active(bool)` only answers whether flipping is allowed now.  The board takes no rule, so the block has no `rule_enabled`.
- **Motors driven straight off IO bits**: `coil_motor_stepper_1..4`,
  `coil_motor_gobstopper`, `coil_motor_shaker`, `coil_motor_ticket_mech`.  They
  are on/off (or PWM) bits like any coil.  The home switch the game watches for
  the gobstopper is `switch_gobstopper_disc_home`, an ordinary switch in the IN
  frame (the mech bytes 20-36).

## What Wonka actually drives (live census, key attached, PAD-1925)

An 8-minute recorded run on the rig: attract, coin-up, start, plunge, target
hits.  All 16 stepper and 16 LilyPad nodes and the TOP2 node were up, and the
game ran normally.

- **The game only talked to the IO and LED boards.**  It held `/dev/jjpio100`
  and `/dev/jjpled100` open and wrote about 387,000 frames to each, one every
  1.2 ms.  It never opened a stepper, LilyPad or TOP2 node, and wrote nothing
  to ACC, CAB or TOP.  The stepper and LilyPad code is in the game but unused
  on Wonka, so it has no frame layout to measure here.
- **Wonka's stepper is four IO bits.**  `Stepper Motor Drive #1..#4` are IO
  byte 5, bits 0-3.  The game walks an 8-phase half-step sequence (bit i =
  drive #(i+1)):

      0001 0101 0100 0110 0010 1010 1000 1001   ('+' direction)

  It moves at about 490 half-steps/s (one phase every 2 ms) and leaves the last
  phase energised when it stops.  At power-up it took a short '+' run, then a
  14-second '-' run, which is homing.  `jjpblock.stepper_state()` decodes this
  into moving / direction / half-steps per second / held, and `jjpblock.py
  state` prints it.
- **Duties measured** (bits high per 32 writes, the game's k/32): Trough VUK
  16/32 while held, Gobstopper Motor 3/32, flipper holds 16/32, Ramp Lower
  Diverter 5-6/32.  Optional Topper and the Start Button Light sit on.

## Stepper boards (from the game's symbols; Wonka does not use them)

Up to 16 boards, each with its motors.  The game talks to each through comm
pages (`jjpe_cb_stepper_NN_*`, 96 bytes each), one per kind of message:
`chip_setup`, `logic_setup`, `microstep_slew`, `debounce`, `home_handling`,
`motion` and `programming` (the firmware update).

- **Commands**: `stepper_send_new_simple_motion_command(board, motor, …,
  target, …)` and `stepper_send_new_motion_command(board, stepper_motion_cmd_t*)`.
  These carry a target step, a speed and direction flags.
- **What the game reads back**: the board's IN frame, decoded by
  `get_stepper_current_step`, `get_stepper_current_speed`,
  `get_stepper_current_microstep`, `get_stepper_current_debounced_home_switch`
  and `get_stepper_current_debounced_limit_switch(board, motor)`.  So the home
  and limit switches of a stepper come back from the stepper board, not from
  the IO frame.
- `stepper_controller_motor_positions_are_lost/found`: the game re-homes a
  motor when its position is lost, and expects the home switch to close.
- `stepper_automated_update_process_proc` and `adj_stepper_autoupdate`: the
  game reflashes a board whose revision (the ioctl above) is out of date.

## LilyPads (from the game's symbols)

Proximity-sensing pads (`LilyPadCommBuffer`,
`lp_prox_sensor_send_new_offsets_and_thresholds`).  They have their own
firmware update, keyed off the same revision ioctl.

They carry lamps too (PAD-1929, from `led_exec` on Wonka). Each LilyPad gets
up to 25 pages of 63 bytes (`jjpe_cb_lilypad_led_pages`). The first pages hold
RGB triplets from the main lamp buffer. The rest hold single bytes from a second
buffer, one byte per channel, filled by kind 8 lamps. Wonka has no lamp on a
LilyPad, so this layout is read from the code, not seen in frames.

Godfather 02.03 puts nearly all its lamps on LilyPads (PAD-1973): the inserts,
both hot rails (62 lamps each) and the back panel (60). Seen in live frames:

- Unit u (`/dev/jjplp100+u`) carries channels 1701 + 399u on: 19 pages of 21
  RGB triplets, page 0x80 first. Every lit slot of all ten units, 410 of 410,
  lands on a lamp's channel by this rule and by no other unit size.
- Left rail = 1701-1762, right rail = 1848-1909 (unit 0), back panel =
  5292-5351 (unit 9). Each unit writes about 560 frames a second.
- A unit copies the buffer as it is, as ACC and TOP do: a triplet holds B, R,
  G. A mode's blue 2070ff, read in plain order, came out pink ff2070.
- Every unit numbers its pages from 0x80, so the shared block keeps each
  unit's pages apart (`lily_pages`, JJP6).
- The game sets its lamps' channels a while after its tables can first be
  read. `jjpsw_launch.sh --rewire-lamps` reads them again until they are set.
- A lamp the machine lacks keeps channel 0: on a Limited Edition key the
  Collector's Edition topper strip, spots and headlights and the `lp_cab_*`
  lamps. The Limited Edition topper is one lamp, `lp_le_topper_spot` (TOP
  board, channel 1687).

## Servos

Wonka 3.03 has no servo code at all: no servo class, no servo symbols.  The
other JJP titles are only on disc images here.  Which of them drive servos, and
from which board, is still to survey.

## Bringing the mechanism boards up on the rig

`jjpcuse.sh` starts IO, LED, ACC, CAB and TOP.  The others are opt-in, by name:

    JJP_MECH_NODES="jjpstep100 jjpstep101 jjplp100 jjptop2100" \
    JJP_BOARD_REV=0x0102 wsl -u root -- bash tools/jjp_emu/jjpcuse.sh

They are opt-in for two reasons.  The game asks each board for its revision
(answered from `JJP_BOARD_REV`, default 0) and may start a firmware update it
cannot finish.  And until something fills the board's IN row, the game reads
an all-zero reply: no home switch, no position.

## In the block (jjpshm.h, JJP5), and how to read it

`jjpblock.py` is the Python view of the block, without tkinter, and checks
itself against the C header in the tests.

| field | what it is |
|-------|------------|
| `out[board]` | the board's last OUT frame (every board, units merged) |
| `out_rise[board][bit]` | rising edges per bit, 8-bit counter |
| `out_rise_us / out_fall_us / out_pulse_us / out_high_us` | per bit: last rise, last fall, length of the last high run, total high time (µs, CLOCK_MONOTONIC, low 32 bits: take differences) |
| `out_ring[board][32]` | the board's last 32 frames |
| `unit_out[kind][unit]`, `unit_writes`, `unit_write_us` | each LilyPad's and stepper board's own last frame |
| `unit_in[kind][unit]`, `board_in[board]` | the IN frame each unit or board serves the game (IO and CAB serve `in_frame`) |
| `rec_on`, `rec_head`, `rec_ring` | the recording ring, idle unless a recording is running |
| `led_page_count[board][page]`, `led_pages[board][page]` | each LED page's write count and last 64-byte frame (page id in byte 63), so one read is the whole LED state |

`Block.out_state(board, byte, mask)` decodes one bit into a state:

- **hold**: the bit flipped 3 or more times in the last 32 frames, and the
  board was written in the last 40 ms.  The duty is the share of those frames
  with the bit high, which is the game's own k/32.
- **on**: high and steady, with how long it has been high.
- **pulse**: low again, but its last high run ended in the last 250 ms.  The
  run's length is given in ms.
- **off**: otherwise.

`python3 tools/jjp_emu/jjpblock.py state` prints every bit that is not off,
plus each unit's last frame.

## Recording a session and replaying it

    python3 tools/jjp_emu/jjprec.py record run.jjprec --seconds 60
    python3 tools/jjp_emu/jjprec.py dump run.jjprec | head
    python3 tools/jjp_emu/jjprec.py replay run.jjprec --shm /jjp_test --speed 1 --loop

A recording holds every OUT frame to every board, and every IN frame whose
content changed.  Its header carries the device dump (`/var/tmp/jjp_devices.json`)
and the block's state at the start.  A replay feeds the frames back through
the drivers' own publish code, so the timing, decoder and unit rows read just
as they did live.  Replay will not write into a block a running game is
using, unless you pass `--force`.

## Still to measure

- The stepper-board, LilyPad, ACC, TOP and TOP2 frame layouts.  Wonka sends
  them nothing (see the census above), so this needs a title that uses them.
  Record it with `JJP_MECH_NODES` set and compare the frames with the game's
  motion commands.
- A servo survey across the other titles.  None is unpacked on this machine
  yet.
