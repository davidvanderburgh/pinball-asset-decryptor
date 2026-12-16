# Longer replacement sounds on Spike 1, JJP, Pulp Fiction and SAM (PAD-2161)

Spike 2 and Spike 3 already played a longer replacement at its own length.
This brings that to every other maker whose sound container can be rebuilt,
behind one hook, `Manufacturer.audio_grows(assets_dir)`.  Where it is True
the Audio tab offers "Cut to the original's length" (the box for every sound,
or a right-click tick for one, read from `.staged_changes.json` by
`core/audio_cut.py`) instead of Trim / pad.

## Per maker

| Maker | Container | How a longer sound fits | Proof |
|---|---|---|---|
| Stern Spike 1 | `image.bin` on the card's ext4 | New bodies go where the master directory began; the directory moves down by the growth; the front pointer table and header2's size word move by the same; each record gets its new body and length (`spike1._grow_image_bin`). The file is assembled on the PC and copied over the card's with `core.ext4_grow`. If the card has no room, the sound is cut and the log says so. | Ghostbusters LE 1.17 on the Spike 1 rig, muted and hidden: the coin sound, grown by 3 s of 1 kHz, plays the stock sound and then the full 3 s of tone. The card's `.sidx` HMAC and MD5 match the grown file. |
| JJP | `fl.dat` sound banks | Scheme 2 has no size field, so the bank is rebuilt with the new length. Scheme 3 (Sonic-era) stores each sound at a fixed byte size and stays fitted. | Earlier in the ticket (bank rebuild and re-read). |
| CGC Pulp Fiction | JPS `.bnk` | The bank's sound list holds each buffer's PCM length and position, ciphered with a square-free modulus (every length below about 3.9 GB round-trips). A grown buffer rewrites its list entry, every later position, and its zlib header's two length words. Music (RIFF) keeps the compiler's RIFF-size overshoot. If the card runs out of room, the build cuts the longer sounds and names each one. | On the PF rig: the grown UI sound plays its extra 2 s of 1 kHz after the stock part; the stock run has silence there. Real banks: 1056 of 1057 buffers readable (pfsndfx buffer 464 falls back to the fit). |
| CGC remakes (MM, AFM, MB) | loose `.wav` | Already played at their own length. | - |
| CGC Cactus Canyon | its own bank | Unchanged: full length while the card has room (PAD-1741). | - |
| Stern SAM | fixed-size flash image | Can't. See below. | PinMAME (libpinmame, in-process, no window, no speaker). |

## Why SAM stays fitted

The `.bin` is a flash image PinMAME loads at a fixed size, so the file can't
grow.  The only free bytes are the erased tails of each 8 MB bank (TRON 47 KB,
TWD 437 KB).  PAD-2161 wrote a longer sample there, repointed every PLAY and
fixed every checksum, and got silence.  A byte-exact copy of a stock sample
in that tail is silent too, while the same copy inside the sound data plays.
Cutting a sample's header count to shorten it also changed the game's sound
flow (TRON 1.74 dropped its coin sound).  So a longer SAM sound could only
take another sound's room, and every SAM sound is fitted to its slot
(`stern.manufacturer._GROW_ERAS`).

Early Spike 1 cards without `image.bin` (Whoa Nellie, Primus and the like)
have no sound Write at all, so there is nothing to grow.
