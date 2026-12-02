# PAD-1787: the machine's flight recorder

Part 1 of the machine-troubleshooting set. Builds on PAD-1786 (the input trace and the replay).

## What it is

`pad-rec.so` (`pinball_decryptor/resources/remote/pad-rec.c`, built by `build_rec.sh`) is a small preload
that sits first in the game's `LD_PRELOAD` on a Spike 2 machine. It wraps `open`/`read`/`write`/`close` on
`/dev/ttymxc1`, the node bus. Each call goes straight through to libc first. After that, the bytes are
copied into a RAM ring (a lock-free copy, nothing that can block). A thread decodes the ring and writes
16-byte records to `/dump/pad_flight`. The file moves to `.1` when it passes its cap, so the two files hold
2 x 4 MB at most.

It needs no library (`-nostdlib`). Every libc call resolves from the game, the same way PAD's mode runtime
does it. The decoder is tested under qemu by `t_rec.c` (23 checks, `build_rec.sh`).

### Records (format 1)

`u32 ms, u8 kind, u8 node, u16 id, u32 a, u32 b`, little endian. `core/flight_record.py` reads them.

- Session header (magic `PADR`, format, unix start time). Text parts: recorder version, game program path.
- Switch edges per board and bit. A snapshot of each board's switches at its first scan.
- Every coil command: fire (power and times), fire by rule, off. Nothing is held back or merged.
- Lamp, LED and other output frames: state changes only, at most one per 100 ms per frame kind. The latest
  one is always written.
- Board faults: no answer, short answer, bad checksum, error status, retry, answered again, and lost frames.
  Lost frames are decoded from the `0xff` status poll's word B, using the game's own `0x8010211f` check
  (hwshim PAD-249). Eight of each kind per board per minute go in one by one; past that they are counted.
- Marks from PAD's mode runtime (`pad_rec_event`): game start, each ball's end and game over, each with the
  four scores. Ball end and game over also ask for a flush.
- Its own cost: lost bytes, dropped records, CPU in the copy and in the thread, bytes and writes to the card.

Names are never looked up on the machine. `flight_record.names(tables_dir)` maps (board, bit) and
(board, coil) to names from the title's `switch_list.txt` and `coilmap.for_game`.

The `0xff` status poll's bytes 0..3 count the frames the board received, so they change on every poll. They
are not voltages. The bus has no voltage reading that we know of, so none is recorded. Tech alerts come from
the game, not the bus. They are left for the runtime marks in a later part.

## Where it is installed

The file goes to `/usr/local/bin/pad-rec.so`. Every PAD start-up block in `game_monitor` (`modehook.py`,
`remote_buttons.py`) now starts with
`[ -f /usr/local/bin/pad-rec.so ] && PADPRE=/usr/local/bin/pad-rec.so${PADPRE:+:$PADPRE}`. The block forms
from before this ticket are still recognised and stripped (`LEGACY`).

- **Remote access on** (`ssh_card._apply_ssh` -> `remote_buttons.sync_recorder_rootfs`). This covers a card
  with remote access and none of our modes.
- **A mode write** (`mode_install.py --rec`, passed by `mode_write.install_command`).
- **Remote buttons**, on a built card and live over the network (`prepare_rootfs`, `network_apply`).

The recorder stays on a card while any of those is there (`rec_owners`). Remote access off with no modes
and no buttons takes it away again.

On by default: no row. The measured cost is below.

## Proof (rig 1, Godzilla LE 1.16, two runs of about 193 s of game each)

Second run, with the status poll decoded:

- Coils: 5 coils, 16 recorded fires, the same 16 in hwshim's coil counters (the coilwatch numbers).
  No mismatch. The first run gave 18 = 18.
- Switches: exactly 2 edges per press. 10 for each flipper button (5 presses), 6 for each of 4 lanes
  (3 presses). The final levels match padsw's merged array (active-low on the bus).
- Faults: none. Lost bytes: 0. Dropped records: 0.
- Cost: 5.42 MB of bus traffic copied in 0.44 s of CPU (0.23% of a core, under qemu). The thread used
  0.49 s (0.25%). 27.5 KB written in 3 writes, about 8.5 KB a minute, so 2 x 4 MB holds about 16 hours of
  play.
- Before the status poll was decoded, the same run wrote 83 KB, 1906 of the 3048 records being board answers.
  Now there are 30.
- Latency: the game's write and read return libc's own result before any copy. The copy is a `memcpy` into
  the ring.

## Left for later

- Move the PAD-1788 crash handler into this preload once PAD-1788 is on main.
- The Emulate tab's replay still reads the text trace (`pad_input_trace`), which is unchanged. Reading the
  binary record for a replay is a follow-up.
- Tech alerts, tilt and slam marks from the runtime.
- A mode remove takes the mode block away. A card that also has remote access then starts the game without
  the recorder until remote access is written again.
