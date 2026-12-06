# PAD-1932 - Un-dongle GnR: findings and conclusion

**Status: CLOSED infeasible (2026-12-06).** A standalone key-free GnR binary
cannot be built. This file records what was solved, the wall that stops it, why
the Sentinel key cannot be cloned or emulated, and the practical way to emulate
GnR without the dongle plugged into the PC. Read this before anyone reopens the
binary-rebuild path - it is a proven dead end.

## The goal

Run Guns N' Roses (JJP) on the emulator without the purple Sentinel USB dongle
plugged into the PC. Chosen approach: decrypt the game once with the real key and
rebuild a standalone GnR binary that needs no key afterward.

## What the dongle is

SafeNet/Thales **Sentinel HL Pro** USB key (USB id `0529:0001`), served by
hasplmd/aksusbd on port 1947. The JJP game binary is wrapped with a **Sentinel
LDK Envelope**: 7,086 of its 8,566 functions are AES ciphertext at rest, each
fronted by a `call` into a decrypt-and-tail-jump trampoline. The key does not
answer a yes/no licence check - it supplies the AES key that decrypts each
function on demand, inside its secure element (vendor code is per title; GnR is
vendor 35778, not the Wonka 35508). "No stub, no patch, no LD_PRELOAD defeat"
(dongle.sh). The binary is ET_EXEC non-PIE, base 0x400000, so a virtual address
is a fixed file offset in every run.

## What was SOLVED

**1. Decryption.** The envelope decrypts a function on first call and leaves the
plaintext in the process (no re-encrypt on return), so a game warmed to attract
has ~99% of its code in the clear in RAM. Reading `/proc/<pid>/mem` as root is
safe - it does not trip the envelope's anti-debug gate (which blocks ptrace: a
TracerPid check plus self-ptrace from a child -> "Debugger detected E2011"). You
cannot single-step the 7,086 trampolines; you harvest the decrypted pages.

`undongle.py` does this: per page over every PT_LOAD, a high-entropy page
(>= 7.5 bits/byte = AES ciphertext) is overlaid with the plaintext from
`/proc/mem`; low-entropy pages (data, already-plaintext code) keep the file's
bytes. Page entropies are cleanly bimodal (2,027 ciphertext pages at ~7.99, a
clean gap below 7.0). It repoints `e_entry` from the envelope entry (0x23e3ad0)
past the loader to the real glibc `_start` (0x5f73e0, found by the prologue scan
`f30f1efa31ed4989d15e4889e24883e4f0`). Residual after an attract warm: ~20 of
7,086 functions (exercise more of the game to shrink it). **This part works and
is the tool's real, useful output - decrypted code for analysis.**

**2. Library imports (GOT).** The envelope has its OWN PLT (~0x557xxx) feeding a
GOT at DT_PLTGOT 0xcb7000 (~578 library slots), filled by its loader before the
game runs. The game's own `.rela.plt` targets a DIFFERENT GOT (~0x2a01xxx), so
LD_BIND_NOW / ld.so does not fill the envelope GOT, and an LD_PRELOAD or ordinary
constructor runs too late (the crash is during ld.so init). Reproduced by
injecting a **DT_PREINIT_ARRAY** freestanding GOT-filler (`patch_elf.py` appends
a PT_LOAD at 0x3000000 and relocates+extends DYNAMIC; the payload - raw syscalls,
libc not up yet at preinit - reads `/proc/self/maps` and writes base+offset into
the GOT slots). Confirmed filled=1042; the fault then marched forward
0x5573e0 -> 0x5f73ff -> `_init` (gmon) -> into the game's 285 INIT_ARRAY ctors.

## The wall (unsolved, and unsolvable as a standalone binary)

With code and the library GOT done, the game boots through ld.so, `_init` and
into its 285 constructors, then crashes: a game function (0xdb1da0, via thunk
0xb36043) passes a bad pointer (0xfcb2050) to a libc call -> SEGV in libc.

Cause: ~225 of the envelope GOT slots do not point at libraries or game code -
they point at **anonymous/heap memory the envelope loader mmaps and fills at load
time** (the game's runtime data structures). Mapped from a live keyed process,
that runtime state is **~4,106 MB across 213 non-file-backed regions at
ASLR-randomized addresses** (`region_map.py`; the heap moved between two runs).
The game's constructors dereference pointers scattered through that graph from
the very first one.

So the Sentinel loader does THREE things the game depends on: (1) decrypt code
[solved: harvested], (2) resolve the library GOT [solved: preinit filler], and
(3) allocate + populate the runtime data graph and store pointers to it [cannot
be reproduced]. Only the key-bearing loader can do (3).

Two deep options were considered for (3); both are dead:

- **A. Run the loader with its key-check + per-function decrypt neutered.** Dead:
  the loader needs the key to decrypt, and it crashes on our already-decrypted
  code even WITH the key plugged in - its control flow is welded to the
  decrypt-and-tail-jump trampolines and integrity checks.
- **B. Snapshot the data regions and recreate them as fixed PT_LOADs.** Dead: the
  regions are 4 GB at per-run ASLR addresses, so baked fixed pointers are wrong on
  the next launch; and it is effectively a live-process checkpoint (GL context +
  CUSE fds + threads), not a static binary.

The crash (bad pointer 0xfcb2050, unmapped) is only the symptom of the missing
runtime graph.

## Why the key cannot be cloned or software-emulated

The dongle is a **Sentinel HL** - hardware. The AES secret that decrypts GnR
lives in a secure element (smartcard-grade silicon) and is never exposed on the
USB bus or in host RAM; the API lets you USE it, not read it out. Cloning onto
another stick, or into software, requires that secret, which needs a physical
attack on the chip (decap / microprobe / side-channel) - lab-grade and usually
unsuccessful.

Recording the key's answers and replaying them does not help either: we already
have the decrypted code (decryption was never the blocker), and the envelope
keeps a live login with nonce-based challenge/response, so a replay table cannot
answer a fresh challenge. Every no-key path routes through "get the AES secret
out of the chip", and that is the one thing that cannot be done. This is also why
the standalone binary died: with the key we can decrypt everything, but without
the key we cannot reproduce what the key does.

## The practical way to emulate GnR without the dongle in the PC

Borrow the ONE physical key over the LAN (already shipped: `padkeyshare.py`,
`usbip_standin.py`):

- **Single-seat.** The key serves one consumer at a time; the game process holds
  its HASP login the whole time it runs. So it is the cabinet OR the PC, never
  both at once.
- **A sharing box is a USB/IP bridge, not a licence server.** aksusbd is x86 with
  no reliable ARM build, so an ARM box (Raspberry Pi / CM4) runs `usbipd` and
  exports the raw USB key; the x86 consumer (PC or cabinet) attaches it and runs
  its own aksusbd. A CM4 is capable as the usbip exporter.
- **A powered-off cabinet cannot serve its key** (dead USB port). So "PC emulates
  while the cabinet is off, no manual dongle move" forces the key to live in the
  box permanently AND the cabinet to become a network client (non-stock reconfig;
  the cabinet then depends on the box + LAN to boot GnR, and the key must attach
  before the envelope loads).
- **"Cabinet always wins when powered on"** is preemption, not native to HASP or
  usbip; it needs a watcher that force-detaches the key from the PC on cabinet
  power-up (which kills any live PC emulation). The low-risk alternative: leave
  the key in the cabinet (self-sufficient, always wins by holding it) and move it
  to the box/PC only when the cabinet is off - manual but bulletproof.

## Artifacts

- `undongle.py` - the decrypt-and-rebuild tool. Real and working for its true
  purpose: recovering the game's DECRYPTED CODE for analysis. The ELF it writes
  does NOT boot key-free (the wall above).
- `pad1932_experiments/` - the full investigation pipeline (ELF/GOT/region
  analysis, the preinit GOT-filler, the rig boot drivers, chronological notes).
  One-off scripts kept verbatim so the path is reproducible; not maintained.
- Related shipped tooling: `dongle.sh` (drives the key), `jjpelf.py` (parses the
  stripped envelope ELF), `padkeyshare.py` / `usbip_standin.py` (LAN key share).

## Key addresses (GnR v03.03)

| thing | value |
|---|---|
| image base (ET_EXEC non-PIE) | 0x400000 |
| envelope entry (`e_entry` at rest) | 0x23e3ad0 |
| real glibc `_start` | 0x5f73e0 |
| envelope PLT | ~0x557xxx |
| envelope GOT (DT_PLTGOT) | 0xcb7000 (~578 slots) |
| game's own GOT (`.rela.plt` target) | ~0x2a01xxx |
| ciphertext functions | 7,086 of 8,566 |
| entropy threshold (ciphertext) | 7.5 bits/byte |
| game INIT_ARRAY ctors | 285 |
| crash | fn 0xdb1da0 via thunk 0xb36043 -> bad ptr 0xfcb2050 -> SEGV libc |
| GOT slots filled by preinit | 1042 |
| data-pointer GOT slots (the gap) | ~225 |
| keyed runtime data graph | 4,106 MB across 213 ASLR regions |
