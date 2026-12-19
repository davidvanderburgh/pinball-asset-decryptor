# PAD-2204: Stern's December 2026 builds

Ticket: get the latest Stern images, store them compacted with replaced
builds moved to the archive (also compacted), and support the new builds
throughout the app. It also asks for a skill to repeat this every time
Stern ships: `.claude/skills/stern-new-builds/SKILL.md`, on top of
`scripts/stern_library.py`.

## What Stern's page had on 2026-12-18

`python scripts/stern_library.py check`:

| Build | Platform | Held before | Status |
|---|---|---|---|
| Godzilla LE 1.17 | Spike 2 | 1.16 | ports shipped in PAD-2185; card ingested here |
| Godzilla Pro 1.17 | Spike 2 | 1.16 | ports shipped in PAD-2185; card ingested here |
| Fallout LE 0.83 | Spike 3 | 0.82 | supported (PAD-2204) |
| Star Wars FotE LE 0.98 | Spike 3 | 0.96 | supported (PAD-2204), plus Editions and Music Mode |
| Star Wars FotE Pro 0.98 | Spike 3 | 0.84 | supported (PAD-2204), plus Editions and Music Mode |
| Transformers MTMTE LE 1.00 | Spike 3 | 0.96 | supported (ball save not proven: greyed) |
| Walking Dead Remastered LE 0.95 | Spike 3 | 0.92 | supported (PAD-2204) |

OTHER_MODEL (not kept in the library, so not fetched): Fallout Pro 0.83,
Transformers Pro 1.00, Pokemon Home 1.05, and the Spike 1 Pro ISOs (KISS,
Ghostbusters, GOT Pro, WWE).

## The library

- Each platform folder holds the newest Release build of each game.
  Replaced builds are in `<platform>\older versions`, listed in
  `moved.log`.
- Spike 3 had no archive before this ticket. Fallout LE 0.81, Pokemon LE
  0.82, Pokemon Pro 0.87, and the builds this wave replaces moved there.
- Every card is sparse and NTFS-compressed (`stern_library.py compact`).
- Tests reach a moved card through `tests/stern_cards.py`. Spike 3 rig runs
  find one through `s3run.sh`, and Spike 2 rig runs through their launcher.

## Support per Spike 3 build (the PAD-2016 pattern)

Per build: port drafted with `s3port.py` from the build it replaces,
switch census, title env bump, rig proofs for every table the old build is
in, KNOWN_STOCK, editions, music, spoken-score carriers, tests, then
`support_docs.py --write`. Until a build's port ships, the app refuses
modes on that card with "no port for this build". It does not guess.

Order: Walking Dead 0.95, Transformers 1.00, Fallout 0.83, Star Wars LE
0.98, Star Wars Pro 0.98. Progress below is updated run by run.

### Progress

- [x] library tool, skill, test lookup, rig fallback
- [x] cards ingested and archived, all compacted
- [x] Walking Dead Remastered LE 0.95 (every 0.92 part, plus Editions and Music Mode)
- [x] Transformers MTMTE LE 1.00 (all but ball save, which the game's own save hides in the rig: greyed)
- [x] Fallout LE 0.83
- [x] Star Wars FotE LE 0.98 (every 0.96 part, plus Editions and Music Mode)
- [x] Star Wars FotE Pro 0.98 (every 0.84 part, plus Editions and Music Mode; the LE 0.98's code)

## Editions and Music Mode walk

`tools/spike3_emu/proofs/edmusproof.sh` proves both features on a new build
in one rig run. It builds a Try it set of the build from the card store:
three music modes, where mode 1 keeps one of the game's sounds and modes 2 and 3
put a 700 Hz and an 1100 Hz tone in its place, plus two editions. It finds
the MUSIC MODE and EDITION rows on the grown menu by name. On the rig it
walks the service menu to set Music Mode to 3, then 1, then 2, and reads
each value back from the game's NVM. After each one it fires that sound
and measures the muted PCM. Last it sets Edition to 2 and reads that back.
`$OUT/verdict.txt` holds `VERDICT PASS` or `FAIL` and one line per check,
and the log ends `EDMUS_DONE`. Run it as root in WSL:
`TITLE=<title env> PAD_LABEL=PAD-2204 OUT=<dir> bash tools/spike3_emu/proofs/edmusproof.sh`.
This proves a Try it program, not a multi-boot Write. It also skips the
proven-build check for this one run only, because the proof has to come
before the flag.

Three things it handles that a hand walk tripped on. The game runs in its
own mount namespace, so the fire file goes in through the game's process
(as `gfxrun.sh` does); a file dropped into the slot's dump from outside is
never seen. The PCM's rate comes from s3alsa's line in the game's stderr
(WD 0.95 plays at 44.1 kHz, so a 48 kHz guess moves the tones out of their
bands). And the walk counts Device Enables and Coil Settings on the Machine
Settings screen, which the menu reader leaves out because they hold no
adjustment rows.
