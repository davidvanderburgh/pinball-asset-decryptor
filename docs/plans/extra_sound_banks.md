# Extra sound banks on a title that ships with one (PAD-595)

David, 2026-10-16: "I want to be able to have unlimited number of new sounds
and songs on any Spike 2 game ... make the app build new ones."

## The limit

A Spike 2 game opens `image.bin` with the 32-bit calls, so a sound bank past
2 GiB reads no sounds (PAD-175/176), and a loader patch that opens a bigger
one (PAD-593) still played a sound stored past the 2 GiB mark as white noise:
the game streams long sounds with 32-bit reads. So on a title with ONE bank,
every appended sound -- a longer replacement, the modes' own calls and music
beds, a music mode's files -- shares whatever `image.bin` has left under 2 GiB.
The tester's Heisei V1.99D card is a 2.01 GB `image.bin` (2643 records) and
David's eleven modes want 250 MB more.

## What the game does with banks (Godzilla LE 1.16, read from its program)

Six music titles keep their songs in `image-scNN.bin` banks beside `image.bin`
(`spike2/category.py`). The boot tail (`0x4d6318`) does, after
`MASTERDIR_DECODE(0)`:

    n = hdr0[0x68]                       # 0x3b5a68: image.bin's category count
    for i in 0..n-1:
        cat = hdr0[0x6c + 4*i]           # 0x3b5a88: the id array, in image.bin's header
        load_category_assets(cat)        # 0x3b5aac: open "image-sc%02d.bin" % cat, fstat, mmap,
                                         #           copy its first 0x68 bytes, keep base + size
        MASTERDIR_DECODE(cat)            # 0x4d4c4c: decode its directory, band-build every record
        release(cat)                     # 0x3b5758: munmap it (cat 0 is never released)

`load_category_assets` builds the file name from the id alone and reads
nothing of the bank but its first 0x68 bytes (the header) and its size. Header
fields are reached through `container_get(cat, field)` (counts at
`hdr+0x50/0x54/0x30/0x5c/0x60/0x64`) and `container_ptr(cat, field)` =
`base + hdr[8*field]` (field 5 = `hdr[0x28]`, the fragment table; 8 =
`hdr[0x40]`, the master directory; 9 = `hdr[0x48]`). A released bank is
mapped again on its first play through the same loader (`container_ptr`'s
not-mapped branch), so each bank is its own 2 GiB window.

A vendor bank's header (Deadpool LE 1.16, 16 banks) is 0x68 bytes of mostly
zeros: `0x28 = 0x68` (the fragment table follows the header), `0x38 = size -
4`, `0x40 = md_off`, `0x48` = where the data after the fragment table starts,
`0x5c` = fragments, `0x60` = records. The fragment table is 40 whitened bytes
per fragment: the descriptor index the resolver (`get_asset_descriptor`) reads
for a sid of that category. `image.bin`'s own header is the same layout plus
the tables at `0x08..0x20`, the category count at `0x68` and the id array at
`0x6c` (Godzilla: header 0xb0 bytes, fragment table at 0xf8, so 18 free id
slots between them; Deadpool: 0xf0 / 0x138, the same 18). The V1.99D card's
`0x38` still says the stock file end, so that word is not checked.

**A record's container key carries its category.** Measured on Deadpool LE
1.16 by capturing the find key the band build registers (`keys.py`, this
ticket's scratch): bank 55's one record keys `d4eb405f 8ae606e0`, bank 1's
second record `d4eb405f 8a2600e0` -- the same w1, w2 differing only in bits
13..28 = 0x37 / 0x01, the category id; cat-0 records have 0 there. The
resolver's callers assemble `key.w2 = (payload.w2 & mask) | ((sid >> 16) << 13)`
(engine `_repoint_descriptors`), so a descriptor for a cat-0 sid can only ever
name a cat-0 record: re-pointing a play table at a bank record is impossible.
What reaches a bank record is a key handed to the game's record lookup --
exactly what the mode runtime's `sound_lookup` hook does (`pm_sound_swap`,
item 163): every lookup of the carrier's stock key takes ours, eight bytes,
category bits included.

**The format is accepted.** `bank_e1.py` (scratch) wrote a one-record
`image-sc01.bin` for stock Godzilla LE 1.16 -- header as above with
`0x5c = 0` fragments and `0x28 = 0x48 = 0x68` (no fragment table, no data
block), a copy of stock record 1898 with its geometry replaced, the stock body
repeated as a scaffold, the directory packed by `masterdir.write_directory`
(the cipher is the firmware's, not the file's) -- and the firmware's own
`load_category_assets(1)` + `MASTERDIR_DECODE(1)` registered it, derived its
row (`body_off 0x78, length 397190, stereo`) with key `5bf98007 d73e0000`
(cat bits = 1), and `decode_cat` decoded it.

## The change

**Where a sound goes.** `image.bin` keeps what fits, as today (the path every
machine has proven); the modes' own sounds that would take it past the game's
2 GiB go into a bank of their own, `image-scNN.bin` (NN the lowest id the card
does not use), one or more, each under 2 GiB. The user's longer replacements
and the music modes' files still need a re-pointed descriptor, so they stay in
`image.bin` and are trimmed as before when it is full; the budget's words say
what went where.

**How a bank sound is played -- the swap route FAILED on the rig (2026-10-16,
run1/run2s below).** The game's record lookup took the bank record's key for
seven of nine spilled beds, and every one of them played as white noise
(spectral flatness 0.56, no left/right correlation; the two beds left in
`image.bin` matched their WAVs at 0.95). A qemu syscall trace of one bed
(`QEMU_STRACE=1`, run2s) shows why: the game `munmap`s the bank after its
boot-time decode and never opens it again; while the bed played it streamed
with `pread64` from `image.bin`'s own fd at the BANK record's body offsets
(99.38 MB..100.4 MB, 44800 bytes a call), so it decoded `image.bin`'s bytes
there. The file a long sound streams from is chosen by the CATEGORY OF THE
SID being played (the key's category bits come from `sid >> 16`, so a bank
song's sid is `cat << 16 | n`), not by the record the lookup found. A swap
that hands the lookup a bank record under a cat-0 sid therefore streams the
wrong file. Short sounds read through the cat-0 mapping the same way.

So a bank sound is played the vendor's way: a sid of the bank's own
category. **How the game resolves a bank sid** (`get_asset_descriptor`,
Deadpool LE 1.16 `0x3c928c`, Godzilla LE 1.16 `0x43c104`, driven in `CatEmu`
with the bank registered, `frag_probe*.py` in scratch):

    cat = sid >> 16; table = container_ptr(cat, 5)            # hdr[0x28]
    stride = byte 7 of container_ptr(0, 2)                     # 5 on every card seen
    variant = a global (random 0..4 when it is 5)              # fn 0x2e4bf8
    slot = (sid & 0xffff) * stride + variant                   # 8 bytes each
    off = slot.lo ^ vf2[((slot >> 6) & 0x3f) << 8 | (slot & 0x7f) .. +4]
    out[0] = VF2 + ((off ^ X) & M)        # Godzilla: off & 0x2a6; Deadpool: (off ^ 0xb8162db5) & 0xb95
    return bank base + off                 # the descriptor, whitened with vf2 at out[0]

So a fragment is `stride` 8-byte slots (the game picks one at random: all
five name the same descriptor), the descriptor can lie anywhere in the bank
(the vendor keeps them just before the directory; so do we), and its
keystream offset follows from its offset by a per-build rule that
`bank_build.resolver_rule` measures off the card's own cat-0 sids. The
descriptor is a copy of the sound's carrier's (a bed's carrier is a looping
tune, a call's the call it rides in on) with the declared duration set to the
bank record's and the op11 key the bank record's own key VERBATIM: on the
vendor pairs (Deadpool bank 55 sid 0x370000, bank 1 sids 0x10000/0x10001)
the record key equals the payload with a few bits cleared and the category's
bits set, and a key the band build registered already has both.

**How the mode plays it.** A bed: `music <request> <bank sid>` (the line the
runtime already had; `pm_sound_sid` points the carrier's request at a 32-bit
sid). A call: a new line, `sid <request> <bank sid> [call:<cue>]`
(`mode_file.c`, `pad_mode_assets.h`): the carrier is pointed at the bank sid
before the play and its own list put back when the call's stop fires. No
swap line for a bank sound. Proven on the desk harness
(`test_a_call_in_a_sound_bank_points_its_carrier_at_the_banks_sid_for_that_play`)
and headless (`bank_e3.py`: a two-record bank on stock Godzilla LE 1.16,
both sids resolved through the game's own resolver to our descriptors and
records, `verify_tables`).

The committed bank build (records, chain encode, verify, header ids) stands:
the game registered every record and found it by key.

(The original design, kept for the record.) Every bank sound was a SWAP: the mode file's
`swap <request> <stock key> <our key>` names the carrier's stock record key
and the bank record's. A call already swaps on every title. A music bed keeps
its `music <request> <sid>` line (the carrier is pointed at the bed sid) AND
gets a swap line (the bed's stock key -> the bank record's), which mode_file.c
already supports together (its `music.sid` and `music.swap`); the bed sid's
descriptor is still rewritten as the carrier's looping music descriptor with
the bank record's duration, but keeps its STOCK key, since the swap supplies
the bank's.

**How a bank is built.** `spike2/soundbank.py`: the header layout, the
category slots in `image.bin`'s header, the plan (`plan_bank`: one record per
sound, a copy of its host record with the bank geometry, bodies scaffolded
from the host's stock audio) and the file (`write_bank`). The records are
derived along the firmware's own chain for THAT bank (`CatEmu.derive_bank`,
with `after_step` as `derive_params` has it) and encoded along it
(`_chain_encode_bank`, the bank's `_chain_encode_appended`), so every window
holds the sound's own audio and every key is the one the finished bank
registers. `image.bin`'s header gains the id (`0x68` + 1, `0x6c + 4n`), as an
in-place patch or in the staged grown bank. The bank goes on the card as a new
file with a manifest record, as the modes' clips do, and into a Try it set the
same way (`overrides.new`). The bank's trailer word is `PADB`, so Extract
knows it for this app's and does not decode it as a music bank of songs.

**Proof.** Emulator: the synthetic bank above; the chain encode decoded back
bit-exact; a Try it set of the Heisei modes on stock Godzilla LE 1.16 with the
bank ceiling lowered (`PAD_STERN_BANK_CAP`) so the modes spill into a bank,
booted on a rig, each spilled bed and call matched in the game's own PCM; then
the real case, the V1.99D card with the eleven modes. See "Runs" below.

## Runs

Headless, 2026-10-16, all on stock Godzilla LE 1.16 (`C:\tmp\PAD-595`, scratch):

- `keys.py` (Deadpool LE 1.16): the category id in a bank record's key, above.
- `bank_e1.py`: the one-record synthetic bank the firmware's own loader and
  directory decode accept (above).
- `hdr_e3.py`: `image.bin` with `0x68 = 1, 0x6c = 1` written over the first of
  the 17 words after the (empty) id array -- the boot, the first 30 records'
  codec objects and keys, and 13 descriptors resolved through
  `get_asset_descriptor` are byte-identical to the stock header's. Those 17
  words (and the 0x48-byte block `hdr[0x00]` points at, which follows them)
  are not read by anything the boot, the derive or the resolver runs; the
  block is reached through `hdr[0x00]`, not by position. The V1.99D card's
  stale `0x38` says the vendor's own tools leave such words alone too.
- `bank_e2.py`: `bank_build` end to end: a two-record bank (KIRYU's music.wav
  on stereo record 1898, fire.wav on mono record 1147) staged, encoded along
  the bank's chain (scales 13 and 6, as the chain gives them), the finished
  file re-derived to the same codec objects and keys, and decoded back:
  normalised cross-correlation with the WAVs 0.99 (mono), 0.987 / 0.999
  (stereo, at 0 s and 10 s), lengths exact.
- The first Try it set with the cap at 1.70 GB failed with "the firmware did
  not register sound bank image-sc01.bin": the bank's directory had been
  packed under a 32-byte key. Nothing had read a directory on that emulator,
  so `keygen` guessed the key length from the key's shape, and Godzilla's
  AES-192 key schedule leaves non-zero words past byte 24. `stage_bank` now
  reads `image.bin`'s directory first (the checksum confirms the length), and
  `write_directory` refuses an unsettled key length outright.
- The second Try it build encoded its nine beds in 136, 355 and 816 s and
  counting: `CatEmu` paged the bank window in 4 KiB pieces, and the chain
  encode writes whole bodies into that window, so every later guest access
  searched thousands of tiny regions -- the quadratic trap
  `Spike2Emu._map_card_window` documents for `image.bin`. The bank window is
  now backed in one piece the same way (a private copy-on-write view); the
  same nine beds then took 106, 87, 84 s each.
- run1 (rig 1, Try it set of the nine spilled beds): booted, 0 segv, the
  lookup took the bank key for 7 beds (JET JAGUAR's bus was held by the game's
  music; ZILLA never started). `bedcheck.py` on `audio.raw`: the two
  image.bin beds 0.95/0.94, every bank bed <= 0.09 -- white noise in their
  windows. run2s: the same boot under `QEMU_STRACE=1`, one bed: the trace
  above (`C:	mp\PAD-595
ig
uns
un2s\game.out`, `stracecheck.py`).
- The real case (`tryit595b.py`, the tester's V1.99D card + the eleven
  modes, no proof knob) needs PAD-593's branch (merged here): main itself
  stops on that card with "idx 31: no descriptor ... names this sound's
  record" (a card builder's longer sound), and the spill has to be measured
  from the FILE END (`image_grow_geometry`): the header alone said 1.9 GB
  where the file would come to 2.26 GB. With both: "5 of the modes' own
  sound(s) go into image-sc01.bin (135.9 MB): image.bin would come to
  2260 MB, past the 2147 MB the game can open; 60 stay in image.bin."
- run3 (rig 1, 2026-10-16, the same nine-bed set rebuilt with the play
  tables; `rig/bankcheck.py`): the game booted and started a game (0 segv);
  every mode that reached its bed pointed request 125 at its bank sid
  (`plays its own bed, sound id 65540` ...), and in the capture all seven
  of those bank beds match their WAVs at 0.97-0.98, the same as the two
  beds left in image.bin (run1 had the bank beds at 0.09: noise). JET
  JAGUAR ended the instant it started (its entrance waits for the game's
  battle screen) and ZILLA was refused (no multiball ready), in run1 too:
  drive conditions, not bank ones.
- The finished-bank check: a full `derive_bank` of the real nine-bed bank
  (211 MB of encoded audio) left the bank emulator unable to run the
  resolver afterwards (sid 1 and bank sids alike ran off into data at
  0x43c78c), where the scaffold banks of `bank_e3.py`/`bank_e4.py` and a
  stock image padded to 1.9 GB did not; reproduced offline on the kept Try
  it inputs (`C:/tmp/PAD-595/keep`, `repro_keep.py`, `bisect*.py`). The
  check now registers the bank through the game's loader alone
  (`CatEmu.register_bank`: `load_category_assets` and the count, no
  directory replay) and resolves every bank sid on that; the records are
  `verify_bank`'s business. The emulator maps a bank right after image.bin's
  window, so a bank is split at the room left under 4 GiB
  (`soundbank.emulator_bank_room`, about 400 MB beside a 2 GB image.bin).
- run5, THE REAL CASE (rig 1, 2026-10-16): the tester's Godzilla Premium 1.16
  Heisei Custom V1.99D Kaiju Edition card (image.bin 2.01 GB, 2643 records)
  with David's eleven modes, no proof knob (`tryit595b.py`, `tryit2`): five
  beds spilled into `image-sc01.bin` (135.9 MB; "image.bin would come to
  2260 MB, past the 2147 MB the game can open"), 60 sounds stayed in
  image.bin, all five bank sids resolved through the game's resolver, the
  card booted on the rig and started a game (0 segv), and the three bank
  beds whose modes reached them (KAMACURAS, GODZILLA ANGRY, MELTDOWN) match
  their WAVs at 0.97 in the capture, the same as the six beds left in
  image.bin; JET JAGUAR and ZILLA did not reach theirs for the same gameplay
  reasons as on the stock card.
- run6, CALLS (rig 1, 2026-10-16, `tryit4`, ceiling 1.5 GB): every one of the
  modes' 69 own sounds in `image-sc01.bin` (251 MB), nothing of theirs in
  image.bin (the path where image.bin grows nothing of its own). 0 segv;
  all nine beds that played match at 0.97; the four bank calls the drive
  triggered (each mode's lost call, `sid <request> <bank sid> call:lost`,
  "played (sound id N, its own in a sound bank)") match their WAVs at
  0.85-0.95 in the capture: a short bank sound, read through the bank's
  mapping rather than streamed, plays too.

## Every Spike 2 title (David, 2026-10-16: "Need it to work on all spike 2 games")

Headless sweep over the 49 current builds on hand (`sweep_lib.py`, results
in `docs/plans/pad595/library_headless.tsv`): per build, image.bin's
category slots and stride read, a two-record scaffold bank staged, the
firmware's own loader and directory decode asked to register it
(`derive_bank`: both records registered with keys), the resolver found and
its keystream rule measured (`resolver_rule`), the play tables written and
every bank sid resolved through the game's own resolver on the finished
file (`verify_tables`). **49 of 49 pass.** Every build has its own rule
(`(off ^ X) & M`: Aerosmith `^0x880 &0xcc0`, Jaws Pro `^0x6 &0xf8e`, X-Men
Pro `^0x4 &0x64` ...), so a hard-coded one would have failed all but one
title; the stride is 5 everywhere; the music titles take the first id past
their own banks (Deadpool 2, Metallica 25, D&D 30). Godzilla LE 1.16 is
proven separately on the rig above.

Rig sweep (`rig/bankboot.sh` through `rigbatch.sh`, `rig/prep_ovr.py`): each
title boots its stock card with an override set holding image.bin with the
header naming the bank, the bypassed game program, the scaffold bank, and a
CONTROL bank under an id the header does not name; an inotify watch on each
staged file says what the game opened. Aerosmith 1.16 dry run: the named
bank OPENED 8 s into the boot, the control never.

Full rig sweep, 2026-10-16 15:00-16:20, four rigs
(`docs/plans/pad595/library_rig.tsv`): **49 of 49 titles opened the named
bank at boot (8-24 s in) and none opened the CONTROL bank.** 36 of 49 came
up (attract, or Tech Alerts a stock boot does not leave on a rig either:
Aerosmith, Batman, D&D, Guardians, Iron Maiden, Jurassic Park, Mando Pro,
Munsters Pro, Sword of Rage, X-Men, King Kong Pro). 13 runs died 40-180 s
into the boot, after the bank was opened and released: Avengers LE,
Elvira 3, Foo Fighters Pro, Bond Pro, Jaws Pro, John Wick Pro, King Kong
LE, Munsters LE, Rush LE and Pro, Star Wars LE, Stranger Things LE, Venom
LE; eight by a segv, five by the game's own watchdog (GAME EXIT DISPATCH
TIMEOUT). Their siblings (Venom Pro, Bond LE, John Wick LE, Foo LE ...)
passed, so it is not a code path. Venom LE's segv (rig 3's log survived):
pc 0x4ae5d8 inside a 64-byte-block hash routine (`0x4ae3a4` compress,
`0x4af25c` update, called from `0x4af4fc` out of the 0x376d20 code), the
data pointer in a thread mapping, right after the audio device opened.
Prime suspect is the sweep's scaffold, not the feature: `sweep_lib.py`
copied only the first 256 KB of each picked record but kept the record's
real length in the directory (Avengers LE's picks are 258 MB each), so a
boot-time read of a bank body past the file's end faults. The Write
pipeline copies whole bodies, and the three Godzilla LE rig runs above,
with real banks, had 0 segv. Elvira 3 passed on a second run with the same
set, so some of the 13 are rig flakes too. Started and not finished (both
jobs were stopped by the host for memory): `sweep_lib2.py` rebuilds the
scaffold banks with whole bodies (Avengers LE done, 500 MB bank, its sids
resolve), and `rig/bankboot_ctl.sh` reboots the 13 with the rebuilt banks.
The "control" attempt was no control: the env var that was to leave the
header stock never reached `python.exe` (WSL passes nothing to a Windows
process without WSLENV), so it was a plain second run of the same sets.
As such it says the failures are mostly reproducible per title (Avengers
LE, Foo Fighters Pro, Bond Pro, Jaws Pro, John Wick Pro, King Kong LE died
the same way again) and partly flaky (Elvira 3 and Rush LE passed the
second time).

Resolution, 2026-10-16 18:31-18:55 (`docs/plans/pad595/library_rig_rerun.tsv`):
the scaffold banks rebuilt with whole record bodies (`sweep_lib3.py`: the
body sized by the gap to the next record's body; the record's +16 word is
an encoded length word, not a byte count, so the first rebuild attempt
with it was wrong), and **all 13 titles boot with the named bank: 11 to
attract, Foo Fighters Pro and Munsters LE alive in Tech Alerts at the
deadline, 0 died.** The six that had died twice the same way (Avengers LE,
Foo Fighters Pro, Bond Pro, Jaws Pro, John Wick Pro, King Kong LE) all
come up. Together with the first sweep: **49 of 49 titles open a sound
bank of the app's own at boot and come up.** The crash was the test
scaffold's: Venom LE's segv site (`0x4af4fc` out of the 0x376a40 routine,
std::map + mlock + a 0x200-byte hash window placed from the record's
length over the mapped body) reads body windows the record's length
promises, and a 256 KB scaffold body under a longer record left those
windows past the file's end: a fault on a machine, zeros in the emulator
(whose mapping covers the whole window), which is why `derive_bank`
registered those banks without complaint. The Write pipeline copies whole
bodies, as the Godzilla LE runs did. Second run of the first sets
(`library_rig_second_run.tsv`): 6 died again, 7 passed, so the shorter
records sat near the boundary.

## The game's own sounds in a bank (PAD-606)

David, 2026-10-17: a longer replacement of one of the GAME's own sounds (the Audio
tab) still had to stay in `image.bin`, so those were bounded by its room (about
2.14 GB beside a bank). Now they can go into a bank too.

**How the game plays it.** A game sound reaches its record through the
descriptor of the sid that plays it, and a cat-0 sid's descriptor can only name
an `image.bin` record (above: the key's category bits come from the sid). So a
banked game sound gets a sid of the bank's category, as a mode's own sound does,
with a descriptor copied from the game sid's OWN descriptor (its bus, its
script, the declared duration moved by the growth as a re-pointed one is), and
the game is made to play that sid: the request table's sid lists
(`spike2/sound_requests.py`), which the play worker reads at every play, name
the bank sid where they named the game's. That is how the music titles play
their own banks' songs (their lists carry `cat << 16 | n` sids). The lists are
plain data in the game program, so the words are written like the score
colours' (PAD-507): into the staged program, or in place with the validator
bypass refreshing the `.sidx` record over them (`engine._sound_list_writes`).

**Which sounds can move** (`bank_build.game_sound_sids`): exactly one game sid
plays the record, that sid's descriptor names nothing else, a request list
names the sid, and no mode of the same Write uses that request. Stock Godzilla
LE 1.16: 2438 of 2534 (96%); the rest are 62 records two sids play, 29 sids the
game never plays (no list names them: PAD-784), and 5 multi-part sids. No fragment on
that card has variants that differ (all five slots name one descriptor), so a
bank fragment's five equal slots lose nothing. A sound that cannot move stays in
`image.bin`, trimmed there when it is full, and the log says why.

**How many banks can be mapped at once** (Godzilla LE 1.16's code): a sound's
start takes a reference on its sid's bank (`0x43cdcc` -> `0x3b583c`), its stop
drops it (`0x43c254` -> `0x3b5884`), and mapping a bank unmaps only the OTHER
banks with no reference (`0x3b57d8`, called from the loader at `0x3b5b1c` and
`0x3b5b64`). So every bank with a sound playing stays mapped beside
`image.bin`, up to one per sound channel (the voice loop at `0x43c210` runs
8). PAD-593's check (`image.bin` + the biggest bank <= `MAPPED_MAX`) assumed
one; now banks are cut at `(MAPPED_MAX - image.bin) / 8` (and Stern's 40 MB), a
game sound too long for that stays in `image.bin`, a mode's sound too long for
it gets a bank of its own sized by the middle rule below, and a build whose
`image.bin` and its 8 biggest banks pass `MAPPED_MAX` is refused with the
reason.

**With PAD-607's long-song bank (merge, David 2026-10-18: "the middle
rule").** PAD-607 sized a long song's bank to all of `MAPPED_MAX - image.bin`,
on the reading that only one bank is ever mapped; its own rig proof played the
song under a GODZILLA ANGRY call from another bank, two banks live at once, as
the code above says. So a long sound's bank gets the room left beside
`image.bin` once the 7 biggest OTHER banks (the ones that can play beside it,
one a channel less its own) are counted, never past `alone_bank_room`
(`BANK_MAX_SEEN`, the emulator's window); the longest is placed first, and one
that does not fit is refused by name with the minutes it may have.

**A later Write of the same card.** Each bank carries a sid map
(`soundbank.SID_MAP_MAGIC`, between the descriptors and the directory; nothing
the game runs reads it): which game sid each fragment stands in for. A Write
reads the card's banks' maps (`bank_build.card_sid_map`) and treats a list
place holding an earlier bank sid as the game sid it stands for: a sound this
Write replaces again gets this Write's bank sid, or its own sid back when it
stays in `image.bin`; a sound it leaves alone keeps the earlier bank's.

**Also fixed here:** a build whose only edits all went into banks was refused
as "Nothing could be written", and its Write summary counted 0 sounds.
## How big a bank is (PAD-593, PAD-607)

The game maps `image.bin` for good and the bank it is playing beside it, both
whole, in its 32-bit address space (the boot tail maps and releases every bank
in turn, so only ONE bank is mapped with image.bin at boot -- but in play every
bank with a sound playing stays mapped, PAD-606 above, so the middle rule there
sizes the long-song bank: Rush 1.19's
image.bin and all 17 of its banks come to 3,049 MiB). A Godzilla custom card
at 2,125 MB + one 136 MB bank died on the machine at its first bank sound
("FATAL: error 232 (Flash memory init mmap failed)", PAD-593), while every
Stern card plays. What Stern ships (`banksizes.py`, every Spike 2 card on D:,
MiB):

| title | image.bin | banks | largest bank | image.bin + largest |
|---|---|---|---|---|
| Dungeons & Dragons 1.10 | 2,043 | 29 | 37 | **2,080** (the largest pair: `MAPPED_MAX`) |
| Rush 1.19 | 1,751 | 17 | **208** (218,349,330 bytes: `BANK_MAX_SEEN`) | 1,959 |
| James Bond 1.06 | 1,456 | 5 | 205 | 1,662 |
| Foo Fighters 1.04 | 1,269 | 16 | 129 | 1,399 |
| Metallica 1.04 | 734 | 24 | 98 | 832 |
| Deadpool 1.16 | 1,541 | 16 | 76 | 1,618 |
| John Wick 1.02 | 1,497 | 14 | 52 | 1,549 |

The failure is the PAIR, not the bank: Rush plays a 208 MiB bank, PAD-593's
card died on a 130 MiB one with a bigger image.bin. So:

* PAD-593: every bankable sound leaves image.bin once one has to, and banks
  are cut at `BANK_SLICE` (40 MB, D&D's size).
* PAD-607: a sound too long for a slice (a whole song as a mode's music: past
  ~3.8 min stereo) gets a bank to itself, `alone_bank_room(image.bin)` =
  `MAPPED_MAX - image.bin`, no bigger than `BANK_MAX_SEEN` (or the build
  emulator's window). Every pair then stays within D&D's and every bank within
  Rush's, both shipped and played on machines. David's Heisei build (image.bin
  2,010 MB) has 171 MB, about 16 minutes of stereo; a longer sound is refused
  by name, with the minutes it may have.

Proof (2026-10-17, `C:\tmp\PAD-607`): David's Heisei project with MASER BARRAGE's
music made a 9-minute stereo song (95 MB; every 4-s window unique: the beds
sped up under seeded noise) and the mode's clock 400 s. Main refuses it ("sound
idx 973 alone (95 MB) is bigger than a sound bank can be"); this branch builds a
16 GB card with the song alone in `image-sc03.bin` (95.3 MB, sid 0x30000;
image.bin 1,917 MiB + 90 MiB = 2,008 MiB, under D&D's 2,081) beside eight
slices. Rig 1, hidden and muted: the mode plays sound id 196608 = 0x30000, and
`songcheck.py` finds every window of the song at its own place in the capture
(song 1..290 s at capture +46.9 s, NCC 0.92-0.94; 200 s at 0.48 under a
GODZILLA ANGRY call), so the bank streams in order past 227 s, where a 40 MB
slice would have ended. No segv, no fatal. The rig cannot show the machine's
mapping limit (it gives the game 4 GiB); the sizes above are what keep every
pair and every bank within ones Stern's own cards play.

## The music modes' files and the sounds in turn in a bank (PAD-608)

The music modes (PAD-494) and the sounds in turn (PAD-565) switch their files at RUN
time: a mode's file by a descriptor the runtime hands the resolver (`get_asset_descriptor`
wrapped), a file in turn by a record key swapped at the lookup. Both name a record under
the game's own cat-0 sid, so both could only reach `image.bin` records, and a file that
did not fit was left out. PAD-606's route (the request lists rewritten in the program)
does not reach them: which file plays is decided while the game runs.

**At build time** (`engine._sound_modes_for_banks`, `_bank_mode_descs`): a host (one
file; one file in several modes of a slot is one host) can move when every game sid that
plays its slot -- and, for a song in parts (PAD-511), the sids that play the song without
its opening -- is a plain `image.bin` sid a request list names, plays the slot alone or
as the song it opens, and is not one a mode of the same Write plays. Such hosts are
bankable beside the modes' own sounds and the longer game sounds (`_plan_sound_banks`
`sm_frags`; a long one gets a bank to itself, as a mode's music does). In the bank the
host is ONE record and one FRAGMENT per (mode or turn, game sid): the first fragment is
the record's own, the rest come after the records (`soundbank.plan_bank(aliases=...)`,
`BankPlacement.record`; the header's fragment count covers them, the directory and the
sid map count records only). Each fragment's descriptor is the game sid's own,
rewritten by `_mode_descriptor_table` (so a song plays the file in place of every part,
once or looped as the song was) with every payload naming the bank record's key
verbatim (`_bank_descriptor`; a descriptor that still names another record cannot be a
bank sid's, so that sid plays its own). The music modes' sids are left out of PAD-606's
static list rewrite (`exclude_sids`), since the runtime swaps them.

**At run time** (`pad_mode_runtime.c` "IN A SOUND BANK"): `sounds.cfg` lines
`bsid <mode> <list id> <bank sid>` and `tsid <k> <slot key> <list id> <bank sid>`
(`list id` is what the request lists hold: the game sid, or an earlier Write's bank sid
for a sound this one leaves alone, `_list_ids`). At start the runtime finds every request
whose sid list names one of those ids (`blist_arm`) and hooks the play worker
(`site sound_worker`, which every shipped port but Turtles Pro 1.58 names; the sound log
shares the hook). At the worker's entry (`blist_play`) the request is pointed at a copy
of its own list with each id swapped for the bank sid the setting (or the turn) wants
now, or at its own list again -- `pm_sound_sid`'s pointer at +8 of the record, which the
worker reads at every play; a pointer someone else put there is left alone. A slot with a
file in turn in a bank takes its turns from the worker (`sndt_play`: a play of a request
naming the slot moves the turn on, `SNDT_GAP` apart), and the record lookup only swaps in
the turn's image.bin file, so the first play after power-on is now the sound's own.
Any request priority: Godzilla LE 1.16's request 12 has priority byte 253 (the first rig
run skipped it under `pm_sound_sid`'s `<= 9` guard).

**Read back** (PAD-553's record): a file in a bank names its record `<bank>:<record>` on
its `#file` / `#turn` line (an app before PAD-608 skips the line: the field is not a
number). An extract reads the card's `sounds.cfg` first (`engine._card_bank_records`) and
decodes just those records of the app's own banks (`category.extract_category_audio_parallel
(only=...)`) into `Music mode files/.from_card`, which the read-back copies from and
removes.

**Proof** (2026-10-17, `C:\tmp\PAD-608`, `artifacts/PAD-608/emulator/RESULTS.txt`): stock
Godzilla LE 1.16, image.bin's ceiling lowered to the stock file (`PAD_STERN_BANK_CAP`):
TUNE 16 (idx 2241) with a Music Mode 2 file (a 30 s 880 Hz pulsed tone) and idx 1239
(sid 16, request 12) replaced by a 500 Hz tone with two files in turn (1000 / 2000 Hz).
`write_overrides` put all three in `image-sc01.bin` (5.5 MB): TUNE 16's file as one record
with four fragments, 0x10000 / 0x10003-0x10005 for the game's 2500 / 2536 / 2541 / 2587,
the turn files 0x10001 / 0x10002; every one resolves through the game's resolver. Rig 1,
hidden and muted, the sound_fire instrument firing requests by hand: Music Mode 2 --
request 12 six times sounded 500, 1000, 2000, 500, 1000, 2000 Hz, and requests 94, 95,
152, 153 each played the 880 Hz file for their whole 12 s; Music Mode 1 -- the same turns,
and TUNE 16's opening (request 94) and its NO INTRO body (95) are the game's own (NCC
0.97 / 0.98; 0.02 in mode 2). 0 segv, 0 fatal in all three runs.

## Songs in parts in a bank (PAD-779)

Iron Maiden plays its songs as sequences: a sound id's descriptor names an intro, the song
and an outro (15 of its 22 songs), or chains songs (medleys). PAD-606 moved a longer game
sound only when one sound id played it alone, so a longer Iron Maiden song stayed in
`image.bin` and, with a card full of them, was trimmed (PAD-777).

**Which songs move** (`bank_build.game_sound_groups`): every sound id whose descriptor plays
a longer song, and every record those name, go into ONE bank (a bank sound id's descriptor
can only name records of its own bank). Songs that share a sound id (a medley) are one
group. A group moves only when every one of its sound ids is a plain `image.bin` id a request
list names, none is a mode's of the same Write, every part is a record of the card's
directory that nothing else of this Write uses, and no script is longer than
`soundbank.DESC_SLOT_MAX`; otherwise the whole group stays in `image.bin`, and the log says
why. The descriptors are read through their own end (`engine._wide_descriptors`: the play
tables read 80 bytes, and sound id 974 plays its fourth record, idx 919, at byte 76).

**In the bank** the group's longer songs are their user files, the game's own parts copies
of the stock sounds (decoded off `image.bin` at build time and encoded along the bank's
chain; a part the user replaced at its own length keeps the user's file, in `image.bin`
too). Each record gets a fragment; a sound id that opens with a record takes that record's
fragment, every other sound id a fragment past the records (`bank_build.seq_fragments`,
`plan_bank(aliases=...)`), and a record no sound id opens with a descriptor nothing plays.
Each sound id's descriptor is its own, every payload naming the bank copy's key verbatim
and the declared duration moved by the longer parts' growth (`bank_build.seq_descriptor`).
A bank with such a script gets descriptor slots up to 0x60 bytes (`plan_bank(desc_slot=)`;
the game's own descriptors run to 108 bytes, at keystream offsets from the same rule).
The request lists name the bank sound ids as PAD-606's do, and the sid map's extension
(`SID_MAP_EXT_MAGIC`, before the map) names the game sid of every fragment past the
records, so a later Write can put the lists back. A group is placed whole
(`soundbank.split_units`); one too big for a bank stays in `image.bin` whole.

**Iron Maiden LE 1.18** (PAD-777's shape: 20 longer songs of 55 MB, four 38 MB Option B
files): 13 of the 20 now go into banks (10 groups, 16 of the game's own parts copied),
where none did; image.bin 1,531 MB beside them. The other 7 are played by sound ids the
game starts other than through its request lists (954, 978, 267, 969), which PAD-606's
route cannot reach.

**Proof** (2026-10-27, `artifacts/PAD-779/emulator`): the real Iron Maiden LE 1.18 card, idx 150
(63 s) replaced by a 70 s 700 Hz tone and idx 618 (138 s) by a 145 s 1100 Hz one, image.bin's
ceiling lowered to the stock file (`PAD_STERN_BANK_CAP`), an override set (`write_overrides`):
`image-sc01.bin` (43.3 MB) holds 618, 150 and the game's own 919 and 222; its 5 fragments
resolve through the game's resolver, and requests 555 / 554 / 552 name 0x10003 / 0x10001 /
0x10004 for sound ids 974 / 960 / 976. Rig 3, hidden and muted, the sound_fire instrument:
request 555 played the game's intro (idx 222, NCC 0.81 against its stock decode) 0-7 s, the
700 Hz file 7-78 s, the 1100 Hz file 78-223 s, the game's outro (idx 919, NCC 0.81) from 223 s;
554 the 700 Hz file for 70 s, then the 1100 Hz one; 552 the intro, then the 700 Hz file. Both
files whole, past their stock lengths. 0 segv, 0 fatal. (The capture is 44.1 kHz.)

## Sound ids no request names (PAD-784)

PAD-779 kept 7 of Iron Maiden LE 1.18's 20 longer songs in `image.bin` because a sound id
that plays them (954, 978, 267, 969) is in none of the game's request lists, taken for one
the game starts some other way. It starts none that way. The game's descriptor resolver
(`site sound_resolve`, 0x1403a4) has five callers on Iron Maiden LE 1.18 and five at the same
places of the shared sound code on Godzilla LE 1.16 (0x43c104), no pointer to it anywhere: the
play worker (`site sound_worker`), which resolves the sound id it picks from the request's
list; a query that walks a request's list; one that reads a request record's list; a query of
one sound id's descriptor flags (its caller stores a flag, plays nothing); and the bank
loader, which walks a category's ids at load. Only the resolver and the loader read the
descriptor keystream (0x5d759c). The request table's lists are static data (all 572 point
into the file) and nothing writes the table; the four ids appear nowhere in the program, and
no descriptor names a sound id. So 954, 978, 267 and 969, like the other 127 of the card's 983
ids no list names, never play.

`bank_build.never_played` names such ids (plain `image.bin` ids no list names and no mode of
the Write plays; none when the request table cannot be read), and `game_sound_sids`,
`game_sound_groups` and `engine._sound_modes_for_banks` leave them out: a song moves with the
ids that do play it, and the idle id keeps naming `image.bin`'s record. A song only idle ids
play stays where it is, and the log says the game never plays it.

**Iron Maiden LE 1.18**, PAD-777's shape again: 17 of the 20 songs plan into banks (12
groups), where 13 did; idx 205 moves with 949 and 956 (954 left), idx 895 with 962 (978
left; 281 and 426 join it as a medley through 979). The 3 left, idx 612, 786 and 930, are
played only by 267, 978 and 969: the game never plays them.

## A music mode's file for a song in parts in a bank (PAD-791)

PAD-608 banked a music mode's file only when every sound id that plays its slot plays it
alone (or as the song it opens, PAD-511). Iron Maiden plays most songs as intro, song and
outro sequences and medleys, so 7 of the PAD-777 reporter's 8 "Swapped Songs Version" files
(slots 150, 178, 492, 575, 618, 623, 880) stayed in `image.bin` and were left out when it
filled.

**Which files move** (`engine._sound_modes_for_banks`, `bank_build.mode_seq_groups`): a host
whose sound ids play its slot together with other records is no longer refused for that; its
sound ids are read through their own end (`engine._wide_descriptors_once`, the same read
PAD-779's songs use, done once a Write). Each (mode, sound id) is a LINE; hosts one line
plays (a medley's two songs with files in the same mode: 150 and 618 under 960, 974, 976)
are one group, placed whole (`soundbank.split_units`). The group's bank gets a COPY of every
other record its lines play: the game's own decoded off `image.bin`, the user's same-length
file, or the user's longer replacement at its length (`ModeSeq.grown`; 492's intro 307). A
line for a file that plays in place of a whole song (PAD-511 `song` / `bodies`) needs none.
A group moves only when every line's sound id is a plain listed `image.bin` id no mode of the
Write plays, its script fits `DESC_SLOT_MAX`, and no part is another file's host, a mode's
own grown sound or a record of several variants; otherwise its files stay in `image.bin`, and
the log says why.

**In the bank** each file's record and each copy is a record; a line takes its host's own
fragment when it is the first to open with it, and every other line a fragment past the
records (`bank_build.mode_seq_fragments`; a copy never gives a line its own fragment, since a
PAD-779 song in the same bank may share the copy). Each line's descriptor is
`_mode_descriptor_table`'s for that mode, off the game's own descriptor through its own end
(`ends=`), every slot of that mode it plays swapped for its file, then every payload pointed
at the bank's records (`bank_build.seq_descriptor`; a longer copy moves the declared
duration). A line whose descriptor would name a record outside the bank plays the game's own
(logged); a fragment no line plays gets a descriptor naming its record. The runtime is
unchanged: `bsid <mode> <list id> <bank sid>`, one line per (mode, sound id) (`_bank_sid_lines`
drops the medley's duplicate).

**The game's longer song on the same slot** (the reporter lengthened those songs too): the
sound ids of a music mode's file used to be kept out of PAD-606/779's banks altogether
(`exclude_sids`), so those songs stayed in `image.bin`; with the files' banks taking memory
beside it, a first run of this ticket cut 8 of them (PAD-777 cut 2). Now only the sound ids of a file that stays in
`image.bin` (and of the files the runtime swaps by key: files in turn of a mode's file that
stay in `image.bin`, PAD-1005, the attract flipper sounds, the jukebox) are kept out; a game song on a banked file's sound ids
goes into a bank of its own, its request lists name its bank id, and the file's `bsid` line
names that id (`_list_ids`), which the runtime swaps from in the file's mode. If the planner
then keeps such a file in `image.bin` after all (too big), the song stays with it
(`_sm_kept_sids`): the runtime plays that file under the game's own id.

**The file's host record** (`_sound_mode_host`, `parts=`) is a record the game plays in a
sequence only when nothing else fits: such a host cannot be a part's copy as well, and on the
reporter's card 5 of the 8 hosts were parts (919 kept the 150/618 medley's files out; 91 kept
idx 70's song out). The sequences are read off the descriptors whole before the hosts are
picked (Iron Maiden's 974 plays idx 919 past the play tables' 80 bytes); `_wide_descriptors_once`
keeps that read for the planner (5.8 s on Iron Maiden).

**A record in two banks**: a part's copy can sit in a music mode's bank and, as the user's
longer song, in PAD-779's bank of the game's (307, 492's intro). Banks know their groups by
the units placed in them, not by record idx (an idx match put 307's song in the file's bank
too, whose descriptors then failed: KeyError 492).

**Iron Maiden LE 1.18**, the reporter's shape (17 longer songs, 8 Option B files, 16 GB card,
`his777.py` through the app's Write): all 8 files go into banks where 1 did (0 left out,
PAD-777 left out 7), and his longer songs on those slots into banks of the game's beside
them: 17 banks, all verified and every bank sound id resolving through the game's resolver,
together at most 2,172 MB with image.bin (Stern's largest 2,181 MB); 1 song trimmed, idx 930,
which the game never plays (PAD-777 trimmed 2).

**Proof** (2026-10-28, `artifacts/PAD-791/emulator/RESULTS.txt`): stock Iron Maiden LE 1.18,
music mode 2 files of pure tones on the 7 slots (30 s each), the user's longer intro 307
(300 Hz, 19 s) and longer 150 (450 Hz, 70 s), image.bin capped a little past stock, an
override set: 4 banks verified, every sound id resolving. Rigs 1 and 2, hidden and muted, the
sound_fire instrument, `force 2` then `force 1` in sounds.cfg. Mode 2: request 554 (960)
played the 500 Hz file then the 700 Hz one; 555 (974) the game's intro 222, both files, the
outro 919; 571 (945) 900 Hz then 94; 568 (975) 900 Hz; 535 (935) the longer 307 then 1100 Hz
then 212; 543 (940) 1300 then 1500 Hz then 935; 539 (958) 818, 1700 Hz, 758. Every copied part
matched its stock decode (NCC 0.89-0.96; noise 0.02, the wrong part at most 0.44). Mode 1:
554 played the longer 150 whole (70 s) from the game's bank, then 618 (NCC 0.95); 555 222,
the longer 150, 618; 535 the longer 307, then 492 (NCC 0.95). 0 segv, 0 fatal.

## image.bin without the bodies nothing plays (PAD-880)

A replaced sound longer than its slot plays from a record of its own or from a bank, and the
game's own record stayed in `image.bin` whole; `image.bin` is mapped whole beside every bank the
game plays from (`MAPPED_MAX`). An Iron Maiden LE 1.18 card with 23 replaced songs carried
834 MB of their stock bodies in its 1,312 MB `image.bin`, and the build was refused for 35 MB.

`image_compact.py` takes those bodies out after the build (`engine._compact_after_build`, at the
point the grown bank is composed), and the bank plan counts `image.bin` without them
(`_dead_credit`; `plan.image_room` gains the same, and `_memory_check` refuses a build whose
`image.bin` did not come out that small). What the firmware needs, measured on that card:

* every record keeps its place in the directory, its length word and its identity;
* the boot derive reads about 1 KB of each body, in two windows spread over it (a quarter and
  three quarters in), into the chain that sets every later record's parameters and key: a
  record that comes out keeps its windows at the same distance from its body offset, in one
  sparse region of zeros (the widest record's spread, 67 MB for 23 songs);
* a body's keystream does not follow its offset: a body moved anywhere (16 bytes to 1 MB, or
  past the end) decodes the same, and its directory entry is all that names it;
* the descriptors sit after the last body, before the directory (74,640 bytes on Iron Maiden
  LE 1.18), and the fragment table (`hdr[0x28]`) names them by offset (whitened with
  `slot_vf2_offset`'s four vf2 bytes). The first rig run moved them with everything else and
  the game played none of `image.bin`'s sounds (the bank songs played): no sound id resolved.
  The range holding them moves by a multiple of 0x4000, which keeps each descriptor's
  whitening (`(off ^ xor) & mask`, every mask inside the 0x3F00 window), and the slots naming
  them are rewritten (`fragment_slots`, `slot_writes`).

Which records come out (`engine._dead_keys`): the stock record of a sound this build replaced
(a longer one in `image.bin`, a game sound or a song in parts in a bank) whose key no play
table names, except those of the sound ids the request lists now name a bank's id for, and no
mode plays or swaps by. A body another record shares stays whole. With the blip-free cave its
windows move with their bodies and the cave is rebuilt on the build's own program (a first
rebuild from the stock program dropped the request lists that name the banks, and every bank
song played as noise; the rebuilt program may now differ from the build's by its cave alone).

Every compaction is checked before it is used: a full derive of the result (every record's
every field the same, its body offset aside), eight sounds decoded the same, and every sound id
resolved through the game's own resolver to the same descriptor bytes. A failed check leaves
`image.bin` as the build made it. `PAD_STERN_COMPACT=0` turns it off.

**Proof** (2026-10-31, `C:\tmp\PAD-880`, rig A/B against the same set built uncompacted; the
sound_fire instrument firing ten requests in attract on each, captures compared):
1. 5 songs into banks: `image.bin` 1,312 -> 1,147 MB; requests 20/120/220 bit-identical (NCC
   1.000), the four bank songs' tones identical, the three random-variant requests (320/420/
   500) each matching a stock run's pick.
2. The same with idx 655 replaced in place (blip-free cave rebuilt for the moved windows): the
   1500 Hz file on request 20, the game's sounds and bank songs identical.
3. The songs grown inside `image.bin`, no banks (976 records): 1,529 -> 1,365 MB, the tones and
   the game's sounds as before.
4. The reporter's shape, 23 songs: the plan that refused the card puts them in 15 banks beside
   an `image.bin` of 544 MB, 1,429 MB at most in memory.
0 segv, 0 fatal on every run. The bisection that found the descriptor block (moving a record
past the end with its old copy zeroed plays; zeroing the old range of the last 271 records does
not; then idx 970, i.e. the bytes after its body) is in `C:\tmp\PAD-880\tools\variants.py`.

## Music modes' files in banks even when image.bin has room (PAD-749)

A build used to keep every sound a bank can hold in `image.bin` while it fitted under 2 GiB, and
only once one had to leave did they all go to banks. A Heisei Godzilla card with four music modes
carried them all in `image.bin`: 2,020 MB against the stock 1,650 MB, about 2,170 MB mapped with its
biggest banks, near `MAPPED_MAX`, and its owners' city map video failed to start on some first
balls (not proven to be the cause: the emulator decodes video on the PC with 4 GiB of address
space). The game holds `image.bin` for good and a bank only while it plays, so a build with music
modes' files a bank can hold now puts every bankable sound into banks whether or not `image.bin`
has room (`_plan_sound_banks`, `forced`). A mode file with files in turn of its own (PAD-638) stays
in `image.bin`: those are turned at its record key, which a bank sound is never played by
(`_sm_turn_hosts` -> `sm_hold`). Builds without music modes are unchanged.

Proof (2026-11-03, `C:\tmp\PAD-749`): David's v38 card (Heisei V2.1 base) with eight stand-in songs
(64-279 s) as music mode 2. main: `image.bin` 1,956 MB. This change: `image.bin` 1,765 MB, the songs
in six banks (`image-sc21..26`, 192 MB). On the rig (PAD-Runtime, `sounds.cfg` `force 2`,
`sound_fire_mode.c`), request 76 (sid 2504, idx 1304) played the stand-in's 285/415 Hz tones on both
builds, on this one from `image-sc21.bin` (sound id 0x150000); no segv. The capture is 44.1 kHz.

## Only looping music modes' files, and nothing else, while image.bin has room (PAD-994)

DoomWalrus666's Heisei Pro card, rebuilt on v1.332.5+: calls "playing at odd times or not at all",
his longer replacements and stock ones alike (idx2034, 1870, 1103 GODZILLA POWERUP, a London call).
PAD-749's `forced` path had moved every bankable sound into banks beside the music modes' files:
the user's longer replacements of the game's sounds (`game_sids`) and the modes' own sounds too.
**A sound the game plays once from a bank keeps its sound channel after it ends.** Emulator,
Godzilla Pro 1.16 (`C:\tmp\PAD-994`), one music mode file plus 32 longer calls: request 1900's
7.4 s call (idx2034, `image-sc01.bin`) sounded whole, then channel 7 stayed taken 225 s later, and
requests 999, 1904 and 1327 fired after it played nothing; on the v1.332.4 build (the calls in
`image.bin`) the channel freed at 7.6 s and all of them played. The bank descriptor is
byte-identical to `image.bin`'s re-pointed one but for its record key (same duration, same wait);
the hold is not the runtime's (the same with no `bsid` lines, so no `sound_worker` hook); a
looping tune in a bank keeps looping and is stopped by the game; the audio thread is not wedged
(another channel plays on). Why the game does not end a bank one-shot is not known.

So while `image.bin` has room, only the music modes' files every game sound id of which LOOPS
(`_sm_loop_hosts`: `_MUSIC_LOOP_TAIL` after a record, `_loops_at_end`) go into banks; every other
sound stays in `image.bin`, as before PAD-749, and the log names a file kept for being played once
(Godzilla Pro 1.16's TUNE 1 slot is also played once by request 134, sound id 2556, so its file
stays). Proof (fixed build, same card, same firing with no stops): 1900, 999, 1904 and four
1327s all played in turn, our calls whole (tone seconds) and the stock ones at 0.88-0.96
correlation, and request 76 played the mode 2 file. A build whose `image.bin` is FULL still moves
the user's calls into banks (PAD-593/606): those still hold their channel after they end.

## Why a bank sound played once kept its channel: its script was cut at 80 bytes (PAD-995)

PAD-994's hold, found. The channel struct (196 bytes at `data sound_channels`) is the game's
sound-script state (`sscr_state`, named in a Spike 2 build that kept its symbols,
`reference/spike2 decompile`, in git at 57d54941b): `+0x88`/`+0x8c` the script's two read pointers (the descriptor
in the mapped file, and the vf2 keystream: a byte is their XOR), `+0x90` the WAIT op's count
down, `+0x5c` the eight voice pointers (a voice's `+0x2d` says it is playing). Dumped once a
second on the rig (`C:\tmp\PAD-995\rig`, `voicedump_mode.c`), the same 7.4 s call from
`image.bin` and from `image-sc01.bin`: both voices ran to the record's end; then both scripts
moved 0x77 bytes on to a WAIT, which counted 0 from `image.bin` and 0x7c0ffe7b (about two
billion ticks) from the bank. The channel waited out that count.

The script was the game's own, cut short. A descriptor runs to its end op, and the game reads
it in place; the app read every one through the resolver's 80-byte window (`DESC_WINDOW`) and
wrote that much into a bank's 0x50-byte slot. 1661 of Godzilla Pro 1.16's 2599 descriptors are 94
bytes (a call: duck the buses, play, wait, two `0x09` ops that put the buses back, the second at
0x4b..0x5a, `11 01` for the voice, `00`); the three longest are 108. Past byte 0x50 the bank
held zeros, which de-whiten to keystream: the music never came back up and a false WAIT held the
channel. A looping tune's script is shorter, so the music modes' files played right. In
`image.bin` the app only ever rewrites a descriptor in place, so its tail stayed the game's.

Now every descriptor is read whole once a build (`engine._whole_descriptors`: to where the next
one starts, they lie back to back; the last cut at its end op) and copied whole: a game sound's
or a mode's own sound's carrier (`bank_build.write_bank_tables`), a music mode's file in a bank
(`_bank_mode_descs`), and the runtime's mode descriptors (`_sound_mode_descriptors`, up to the 96
bytes the runtime holds, `sound_modes.RUNTIME_DESC`; they were 80 too). A bank's descriptor slot is
0x100 (`soundbank.DESC_SLOT`), what a whole read ever takes.

With the cause gone, PAD-994's rule (only looping music modes' files into banks while
`image.bin` has room) is lifted: a build with music modes' files puts every bankable sound into
banks again, as PAD-749 had it, the user's longer calls included.

Proof (2026-11-04, `C:\tmp\PAD-995`): PAD-994's project (Godzilla Pro 1.16, one music mode file and
32 longer calls), built on this branch: all 32 calls and both of the mode file's sound ids in
`image-sc01.bin`; request 1900's bank descriptor (sound id 0x10015) now ends `09 02 18 .. 11 01 00`
as `image.bin`'s does. On the rig, the same firing with no stops: 1900 (our 7.4 s call, from the
bank) freed channel 7 7.5 s after it started, where PAD-994's bank build held it for good; then
999 (ours, 9.4 s, from the bank), 1904 and four 1327s (stock, 0.88-0.96 correlation) and 76 (the
mode 2 file) each played and freed it in turn. Request 134, which plays TUNE 1 once (sound id 2556,
the mode file's bank id 0x10021), played the 60 s file and freed the channel at 60.3 s.

## A music mode's own files in turn go into banks with their mode file (PAD-1005)

DoomWalrus666's Godzilla card, three to six songs at random on each of the seven multiball tracks
(PAD-638's files in turn of a music mode's file), was refused: "image.bin (2846 MB) ... at most 0
MB". Those files were turned at the mode file's record key, which a bank record is never played by,
so they and their mode file were kept in `image.bin` (`_sm_key`, `sm_hold`): a whole song each. The
reproduction (stock Godzilla Pro 1.16, 7 slots x 3 five-minute songs) had `image.bin` at 2,390 MB,
past `MAPPED_MAX` on its own.

Now a mode file's own files in turn go through `_sound_modes_for_banks` with it, each a bank sound
id of its own for every game sound id that plays the slot (its descriptor the mode's, naming the
file's bank record, `_bank_mode_descs`). `sounds.cfg` names them on `tsid` lines with the mode in a
6th field and a key of the set's own (`sound_modes.mode_turn_key`, never a record's: nothing looks
it up), and a `random` line names that key. The runtime (`bsid_now`) plays, for a game id in mode m:
the mode's own file in turn at the set's pick, else the mode's file (`bsid`, pick 0), else a
slot's plain turn; the worker (`blist_play`) moves a set's turn on only while the setting says m. A
set one of which has to stay in `image.bin` (its mode file a song in parts, a sound id that cannot
be a bank's) all stays, turned at the record key as before, and the log says why. An extract
decodes them back out of their banks (`card_bank_records` names `mode_turns`).

Proof (2026-11-04, `C:\tmp\PAD-1005`): the reproduction's build has 21 banks of 52.9 MB, `image.bin`
1,649 MB, at most 2,073 MB in memory. On the rig (Godzilla Pro 1.16, `force 2`), request 76 (TUNE 1,
sound id 2544) fired ten times played 3, 2, 1, 2, 3, 1, 3, 2, 1, 3 from the banks, the runtime's picks
exactly, never one twice running; with `force 1` it played the game's own TUNE 1 (NCC 0.97) and no
turn moved. 0 segv, 0 fatal.

## A game's own sound banks, and the memory known before a Write (PAD-1005, rounds 2-3)

The Audio tab's "Machine memory" chip estimates what `_plan_sound_banks` will: `image.bin` (the
project's extracted `idx` sounds' PCM, which add up to it: Godzilla Pro 1.16 1,647.7 MB vs 1,650,
Deadpool Pro 1.16 1,612 vs 1,616.9) plus the biggest banks (`memory_budget.estimate`). A game that
ships banks of its own (Deadpool 16, Metallica 24, D&D 29; `music_catNN_*` in its extract, which add
up to each `image-scNN.bin` exactly) plays from them beside ours, so the Write now counts its biggest
in one of the 8 places (`soundbank.room_beside`: the cap beside `image.bin` is `MAPPED_MAX` less that
bank, and ours share the other 7). Every card Stern ships fits `image.bin` plus its biggest bank in
`MAPPED_MAX` (D&D's pair sets it), so D&D 1.10 has no room left for banks of ours. A slot no sound
request plays keeps its files in `image.bin` (`_sound_modes_for_banks`); the chip counts them there
and names the slot.

Checked against real Writes (`C:\tmp\PAD-1005`): Godzilla Pro 1.16 7 x 3 five-minute songs, chip 2,071
MB vs planned 2,073; seven-minute songs, 2,240 vs a refusal at 2,241. Deadpool Pro 1.16 (6 tracks x 3
five-minute songs), chip 2,063 vs planned 2,067 with its 80 MB bank; with idx 2131 (no request plays it)
too, image.bin 1,771 vs 1,775 and both over.

## Music modes for the game's own bank songs (PAD-1378)

Seven Spike 2 titles keep their licensed songs in banks of their own (the library's newest builds, read off the
cards: Deadpool LE/Pro 1.16 16 banks, Dungeons & Dragons LE/Pro 1.10 29, Foo Fighters LE/Pro 1.04 16, James Bond
LE/Pro 1.06 5, John Wick LE/Pro 1.02 14, Metallica 1.04 24, Rush LE/Pro 1.19 17). An extract decodes them as
`music_catNN_NNNN.wav` (NNNN the record in bank NN), and the Audio tab refused music modes' files for them.

Read off Deadpool LE 1.16 (every fragment of all 16 banks resolved through the game's resolver,
`bank_songs.read_banks`):

- **The game plays a bank song by a sound id of the bank's own**, `NN << 16 | n`, and its request lists name those
  ids as they name any other: 89 of them on Deadpool LE (request 89 = `0x10000` five times and two others, request
  106 = `0x70001` alone, request 62 one of five songs, `0x70001` among them).
- **A fragment's descriptor is an image.bin script** (`05 01 01 <duration>`, `01`, `02`, then `0b` plays, `11` waits,
  `07` marks, `03` loops) naming the bank's records by key. Within a bank a record is named by the first four bytes
  of its key (the row's `key0`); the rest carries bits the game fills from the sound id. Many ids play a song in
  parts: bank 07's `0x70001` plays record 1 (26.1 s) once, then loops record 0 (151.8 s); bank 22's `0x160002` plays
  three records. Several ids play one record (bank 01's record 1: `0x10000` and `0x10002`).

So a mode file for a bank song goes PAD-608's road: it is grown into a host record as an idx slot's file is
(`_sound_modes_grow`, the slot's channels and length off the bank's row; `slot` = `sound_modes.bank_slot_key`, below
zero; `vbank` = `[cat, record]`), and then always into a bank of ours (`_sound_modes_for_banks`): one fragment for each
of the game's bank ids whose descriptor plays the record and a request list names (where files for two songs of one
id share a mode, the longer song's has it). Each fragment's descriptor is the game's own for that id rewritten by
`bank_songs.mode_descriptor`: every play names the file's record, a part played straight after the first is dropped
with its wait, a play in a later loop names the file too (so an intro + looped song plays the file and loops it), the
declared length the file's per play kept. The `bsid` lines swap the game's id for ours while the setting says the
mode; the runtime is unchanged (`blist_play` compares whole 32-bit ids). A file that finds no bank road is taken off
the card again (it has no image.bin road: a cat-0 descriptor under a bank id streams from the wrong file). The file
matches the song's loudness off the project's copy of it (`level_ref` `"wav:<path>"`, `engine._LEVEL_WAV`), as no
record of image.bin holds the song. Reading the banks costs about 80 s a bank on the Write (two emulator boots each),
only for the banks whose songs have files.

Proof (2026-11-17, rigs 2-4, hidden, MUTED, 4x; `C:\tmp\PAD-1378`): an override set of Deadpool LE 1.16 from the
library built by `engine.write_overrides` with a 700 Hz file for bank 01's song (record 1) in mode 2 and an 1100 Hz
file for bank 07's record 0 in mode 3. The Write put both in `image-sc02.bin` (7.1 MB), the game's resolver verified
its 3 ids, and the runtime hooked 7 requests for the 3 `bsid` lines. Booted with the build's sounds.cfg (`force`
1, 2, 3) and the sound-fire instrument: request 89 played 100% 700 Hz in mode 2 and the game's song in modes 1 and
3; request 106 played 100% 1100 Hz in mode 3 (the intro + song id rewritten) and the game's song in modes 1 and 2.
Tests: tests/test_pad1378_spike2_bank_song_modes.py.

Every other title (2026-11-17, `C:\tmp\PAD-1378\sweep_all.py` + `rig\score_sw.py`): each newest build's library
card, a request that plays one bank id alone, a 700 Hz mode 2 file on the song it plays, the override set built by
`write_overrides`, then fired on the rig in modes 1 and 2. Deadpool Pro 1.16 (req 63, bank 16), Foo Fighters LE/Pro
1.04 (62, bank 01), James Bond Pro 1.06 (79, bank 03's `0x30002`, two records), John Wick LE/Pro 1.02 (112, bank
01), Metallica 1.04 (63, bank 02), Rush LE/Pro 1.19 (89, bank 01): mode 2 100% 700 Hz, mode 1 0% (the game's
song), 9 of 9. James Bond LE 1.06 has no music modes at all (title refusal).

**Dungeons & Dragons LE/Pro 1.10 have no room.** Its `image.bin` (2,142,352,388) and biggest bank (39,598,976) are
`MAPPED_MAX` exactly, and the game may hold its biggest bank beside ours, so a bank of ours can be 0 bytes. The
Audio tab refuses its bank songs up front (`sound_modes.BANK_SONG_NO_ROOM` / `NO_BANK_ROOM`), and a Write with such
a file from an older project leaves just that file out with a warning (the `SoundRoomError` retry in
`_compute_patches_inner`) instead of failing: proven on the D&D LE 1.10 card (bank 22's song, the Write finished).

