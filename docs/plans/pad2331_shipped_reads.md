# PAD-2331: new Stern builds arrive worked out

The first look at a card works out three things from its game program: the port a mode needs, the table of the
game's own modes, and the operator menu's words for their settings. For a Stern release the answer is the same on
every computer, so the app ships it.

- **Data:** `plugins/stern/data/shipped_reads.json.xz`, one entry per program (by SHA-1), the newest build of each
  title. A port is in it only for a build no shipped port fits.
- **Use:** `shipped_reads.py`. An answer goes into the same cache a read on this computer fills, so everything after
  the readers is unchanged. A shipped port is a derived one: not proven until a Try it ran it here.
- **Not used when it could differ:** a table from another `READER_REV`, or a port whose key (the program,
  `portgen.REVISION`, every reference port, recipe and event map) is not the one computed here. The program is then
  worked out as an unknown one is.
- **Made by:** `scripts/make_shipped_reads.py <folders>`. It refuses a card the app wrote and one whose game program
  is not the one the card's own manifest names. `--check` works every answer out again and compares.
- **Test:** `tests/test_pad2331_shipped_reads.py` fails when an entry is out of date, and says what to run. With no
  cards at hand, `--drop-stale` leaves the out of date ones out.
- **A card with changed numbers** finds the original's table even if the original was never opened.

Measured on 2026-12-23 with an empty cache: King Kong LE 1.03, the one build with no port of its own, 49.5 s before
and 2.7 s after. All 54 Spike 2 cards 93 s before and 9 s after, the 9 Spike 3 cards 40 s before and 2 s after.

The comparison also found a setting whose name changed from run to run (Turtles `reset.award_cap_1` or `_3`, by a
set's order); `stock_scan_cpp` now sorts it.

Spike 3 gets the tables and words. Its ports are never derived, each one ships.
