# JJP rig slots: two different titles at once (PAD-2071)

## What and why

David, 2026-12-12: *"Why don't we have multiple jjp rigs? Can we add one?"*

The JJP emulator rig had one jail, one display pair, one set of boards and
one lock (PAD-1814), so tickets took turns. The Spike 2 rig has had slots
since PAD-264 (`docs/plans/rig_slots.md`). This gives the JJP rig the same:
rig 0 as it always was, plus rigs 1 and 2, each with its own jail, display,
boards, switch block, logs, lock and rig board entry.

## One security key per title

A JJP game is Sentinel-encrypted: the key supplies the AES key that decrypts
its code (see `dongle.sh`). A key opens one title, and a running game keeps
it. So two rigs can run two different titles, each with its own key attached,
but never the same title twice. `jjplock.sh` refuses a title another rig is
running and names who has it:

```
the GunsNRoses key is in use on the JJP rig by PAD-2070. One key runs one
title at a time, so wait for that run to end or run another title.
```

`watch.sh` asks right after it mounts the image (`jjplock.sh title`), and
`take --title T` asks up front. A title counts as in use when a fresh run
record names it or a live (not lapsed) lock records it.

## Design

### Lock and slot choice: `jjplock.sh`

- `take PAD-n ...` with no flag: rig 0, prints `rig=jjp` (unchanged).
- `take --any PAD-n ...`: the holder's own slot if it has one, else the first
  free slot 1..N-1. Prints `slot=N`. Refused when every slot is in use.
- `take --slot N PAD-n ...`: that slot.
- Every other command acts on the rig `PAD_SLOT` names (0 when unset).
- `list` shows rig 0 always and each slot that is held or running, so a PC
  that never uses slots sees the same table as before.
- Records: `jjp-N.lock` and `jjp-N.run` on the rig board, beside rig 0's.

### Paths: `padpath.sh`

`PAD_SLOT=N` (N > 0) sets defaults under `/var/tmp/jjp_slotN/`: the jail
(`run`), overlay dirs, logs, pid file, device dumps, board daemon and shim
copies, the switch block `/jjp_switches_N`, the board prefix `padN`, and the
X server `:1N1`. It exports `JJP_SLOT`, so every process a slot starts carries
it, and `jjp_slot_pgrep` / `jjp_slot_pkill` stop only this slot's tools
(the matrix, the volume follower, the key grab). The Python tools get the same
values from `jjpslot.py` when run with only `PAD_SLOT` set.

### Display

The game shows H0027 on any display but :0 or :1 (PAD-1318). A network
namespace cannot give each slot its own :1: abstract X sockets are per netns,
but so is 127.0.0.1:1947, where the licence daemon listens, and a game under
`unshare -n` found no display at all (PAD-264). Instead the slot's game keeps
`DISPLAY=:1` and `pad_xslot.so`, listed in the slot jail's
`/etc/ld.so.preload`, rewrites `connect()` to the X socket of display 1 (and
0) into the slot's server (:111 or :121), abstract or file socket. It is built
with `-nostdlib` and needs only `__errno_location` and `memcpy` from the
image's glibc. Rig 0's jail has no preload.

### Boards

`jjpcuse.sh` names a slot's boards `/dev/pad<N>jjpio100` etc. (LilyPads too).
The slot's game starts through `jjpslotdev.sh`: in the game's own mount
namespace it puts a tmpfs on the jail's `/dev`, copies every host node except
JJP boards, binds the directories (pts, shm, bus/usb, aks ...), and makes the
slot's boards under their usual names. The game opens `/dev/jjpio100` and
gets its own slot's board; rig 0's and the other slots' boards are not there.
The switch block (`JJP_SHM_NAME`) is per slot, and the C daemon and shim
already read it from the environment.

### Licence daemons

One aksusbd and one hasplmd (port 1947) serve every key. `dongle.sh` links
and registers every attached key. When another rig's game is running it does
not restart the daemons (that would pull the key from under that game). It
only registers the keys, through the running daemon's own root. `killgame.sh
--all` leaves the daemons up in that case.

### Images

Slots share the restored images in `/var/tmp/jjp_<title>` (an overlay's lower
layer is read-only). `mount.sh` does not unmount an image another rig's jail
stands on when switching titles, and does not restore it again while it is in
use. `jail.sh`, `mount.sh` and `jjpcuse.sh` count only this rig's game.

### Jail binds are one way

`jail.sh` makes every bind into a jail a slave (`mount --make-rslave`): the
host's mounts still show inside, but nothing mounted or unmounted under a jail
reaches the host or another jail. With shared binds, every jail's `/dev` was a
peer of Ubuntu's `/dev`. With the base jail and two slot jails up, tearing a
slot down took Ubuntu's own `/dev/pts` and `/dev/shm` away, and every
`wsl -e` then failed. `unjail.sh` cuts the link for the whole jail before it
unmounts anything, so jails built by older scripts tear down safely too.

## Limits

- Two titles need two keys attached at once. David has Wonka and Guns N'
  Roses keys. The other PC can lend one over USB/IP (port 3240).
- With two keys on one licence daemon, only the first key's title boots
  (2026-12-12). The daemon listed both keys and Guns N' Roses (first key)
  booted, but Godfather stopped with H0007, "key not found". With the
  Godfather key alone, the same slot booted Godfather. So two titles at once
  need each slot to have its own licence daemon that sees only its own key.
- Every rig user must run these scripts. An older checkout's `dongle.sh` kills
  the licence daemons on each run and would cut a slot's game off, and its
  `jail.sh` / `unjail.sh` still use shared binds that can strip Ubuntu's
  `/dev/pts`.
- A multi-boot card's menu picks its title after boot, so the title check
  covers what the image's first title is, not the one picked in the menu.

## Proof

Repeatable run: `sudo bash tools/jjp_emu/proof/pad2071/two_titles.sh`
(T1, T2 pick the titles; Guns N' Roses and Wonka by default; output under
`/mnt/c/tmp/PAD-2071/proof`). It takes its slots through `jjplock.sh` first.

Done on 2026-12-12:

- Title refusal, live: slot 1 asking for Guns N' Roses while PAD-2070 ran it
  on rig 0 was refused, naming PAD-2070.
- Display rewrite: inside a slot, a client asking for `:1` reached the slot's
  own 640x480 server, not the 1360x768 `:1` another run was using.
- Private `/dev`: a slot's `pad9jjp*` boards showed under the standard names
  inside, with none of the host's boards and the host left unchanged.
- Slot 1 ran Guns N' Roses: attract, then a game started from slot 1's own
  switch block (`/jjp_switches_1`), on slot 1's display. Slot 2 built its own
  jail, boards and display beside it and shared the licence daemons without
  restarting them. It stopped at "key not accepted", because only the Guns N'
  Roses key was attached. Its retries never disturbed slot 1. Stopping slot 1
  ended only slot 1's processes.
- One-way binds: two test jails up and down left Ubuntu's `/dev/pts` and
  `/dev/shm` as they were.

- Two keys attached (Guns N' Roses here, Godfather borrowed from the other
  PC): slot 1 booted Guns N' Roses; slot 2's Godfather stopped with H0007.
  Godfather alone on the borrowed key booted on slot 1. See Limits.
