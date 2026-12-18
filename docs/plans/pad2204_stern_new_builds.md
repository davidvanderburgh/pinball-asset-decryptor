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
| Fallout LE 0.83 | Spike 3 | 0.82 | card ingested; support to do |
| Star Wars FotE LE 0.98 | Spike 3 | 0.96 | card ingested; support to do |
| Star Wars FotE Pro 0.98 | Spike 3 | 0.84 | card ingested; support to do |
| Transformers MTMTE LE 1.00 | Spike 3 | 0.96 | card ingested; support to do |
| Walking Dead Remastered LE 0.95 | Spike 3 | 0.92 | card ingested; support to do |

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
- [ ] Walking Dead Remastered LE 0.95
- [ ] Transformers MTMTE LE 1.00
- [ ] Fallout LE 0.83
- [ ] Star Wars FotE LE 0.98
- [ ] Star Wars FotE Pro 0.98
