# Notes for AI coding agents

This file is read by Claude Code (and similar agents) for everyone who works on
this repo, maintainers and contributors alike. Keep it short; it is about how
the app talks to its users, keeping features from staying on one platform, and
how work is handed back.

## Words the user reads

This covers tooltips, help text, notes under a tick box, service-menu row
help, dialog text and log lines shown in the app. It does not cover code
comments or commit messages.

- **Say what it does, plainly.** A tooltip says what ticking or picking it
  does, in one or two short sentences, for an operator standing at the
  machine. Start with the effect ("Lets 2 to 4 players share one game"), not
  with where it is set or how it is built.
- **Name the fact. Don't point at it.** Never write "as the rows below say",
  "as with no row", "as Boot Menu" or "see the help". If another row or tab
  matters, say what it does in your own sentence.
- **List values only when they aren't obvious.** Do it as short separate
  sentences ("0 Off: no co-op. 1 On: co-op and team games."), not as one
  sentence of semicolon-joined clauses. Off / On rows rarely need a list.
- **Say the default plainly:** "On by default", not "On to start with".
- **Leave a contributor's wording alone unless it is wrong.** If someone
  rewrote a tooltip by hand, that is the wording they want. Don't "polish" it
  back into the house style. Fix facts, not voice.
- **Don't copy the dense style around you.** Older strings in this code are
  often packed and full of cross-references. Write new ones by these rules
  instead. When you touch an old one anyway, rewrite it plainly.
- **Read it twice.** If a sentence needs a second read to make sense, rewrite
  it. Shorter almost always wins.
- **Mind the hard limits.** A service-menu help line on the machine has 63
  characters (`coop_play.MENU_HELP` and friends). Tests pin those lengths.

Example, the Co-op Play row on the Service menu tab:

- Before: "Ticking it switches co-op play on too. On the machine the row is
  Off / On: On, the start menu offers the co-op and team games (as with no
  row); Off, the stock game, reporting to Insider Connected as it always has."
- After: "Ticking it adds co-op play to the card, with an Off / On row in the
  operator menu (On by default). On: the start menu offers the co-op and team
  games. Off: no co-op or team games, and scores go to Insider Connected as
  usual."

## Platform parity

New features usually land on Stern Spike 2 first. Keep "Spike 2 first" from
turning into "Spike 2 only":

- **Shared layer first, Spike 2 adapter second.** Put a feature's logic in
  `core/` or in the shared mode-file format (`tools/jjp_emu/MODES.md`), and
  keep the Stern-specific part (card layout, menu rows, the Spike 2 runtime)
  behind it in `plugins/stern/`.
- **Say which platforms it is for.** Every feature ticket names the platforms
  it targets and the ones it ships on now.
- **Every platform gate says why.** A line that keeps a feature to one maker,
  era or CPU (`key == "stern"`, `_era == "spike2"`, `arch == "a64"`,
  `is_spike3(prof)`, `if spike3:`, a `LEFT_OUT` list) carries a
  `# parity: PAD-n` marker naming the ticket that ports it, or
  `# parity: <the technical reason>`. Picking each era's own code for the
  same feature is a reason too ("dispatch, each era has its own reader").
  `tests/test_pad2165_parity.py` fails on a gate without one.
- **The matrix is made from the code.** `python scripts/parity.py --write`
  rewrites `docs/guide/parity.md` (every feature against every platform);
  `python scripts/support_docs.py --write` rewrites the README table and
  `docs/guide/manufacturers.md`. Both have tests that fail when the pages
  drift. A new core feature with an `offered()` check goes in `CORE_ROWS` in
  `scripts/parity.py`; a ticket that ports a feature to more platforms goes
  in `PORTS` there until it ships.
- **A port gap gets a ticket, not a remark.** When something is left as "not
  supported yet" (another maker, another era, Mac or Linux), open the ticket
  for it, or propose it ready to open, and give its number where you say so.
  A gap that is only mentioned gets lost.

## Handing work back

- **Don't leave a list of loose ends.** A leftover that belongs to what the
  ticket asked for is finished in that ticket before you call it ready, not
  offered as a follow-up. One that is truly separate gets its own ticket.
- **Say how to try it, step by step.** Whoever tests it is standing at the
  machine without the ticket's history. Give the full path of the built card
  or file, which image to boot on a multi-boot card, any setting to turn on
  first, and the exact shots, buttons or menu picks that start the feature.
  If there is more than one way in, list them all.
