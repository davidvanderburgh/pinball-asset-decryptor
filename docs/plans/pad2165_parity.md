# PAD-2165: keep every platform level with Spike 2

New features usually land on Stern Spike 2 first. These rules stop a feature from staying Spike 2 only.

## In this repo

- `scripts/parity.py` makes the feature × platform matrix from the code and writes it into `docs/guide/parity.md`. It covers every tab, every Capabilities feature, and the core checks (remote access, Bluetooth, Wi-Fi, remote buttons, score feed), for all 17 platforms. A cell is on, the PAD ticket that ports it, not applying (with the reason), or open. `tests/test_pad2165_parity.py` fails when the page drifts from the code.
- Every platform gate (`key == "stern"`, `_era == "spike2"`, `is_spike3(...)`, `if spike3:`, `LEFT_OUT` lists and the like, 353 of them) carries a `# parity:` marker. The marker either names the ticket that ports it or gives the technical reason. A gap that nobody is porting yet reads "gap, not ported yet: ...". The same test lists any gate without one.
- `.claude/CLAUDE.md` has a "Platform parity" section: shared layer first and the Spike 2 adapter second, every feature names its platforms, every gate says why, and the matrix is made from the code.
- The README docs table links the new page. `support_docs.py --write` brought the README and `manufacturers.md` up to date after PAD-2140 (main was red on that).

## Outside this repo

- **pad-triage** (branch `pad-2165-parity`):
  - Every feature report carries `platforms` (matrix row, target, now). A feature that leaves it out is sent back once to fill it in.
  - The gate shows a PLATFORMS line.
  - Approving files one queued S3 parity ticket for the rest, linked to the feature.
  - `parityreview.py` runs every 30 days or 25 releases. It queues the top 3 gaps that no ticket covers.
  - `ptc ready --platforms`.
- **/ticket skill**: a feature's record names its platforms when it is opened. Finishing says the platforms outside the request become the queued parity ticket, never a follow-up.

## Keeping it up

- A new core feature with an `offered()` check goes in `CORE_ROWS`.
- A port ticket goes in `PORTS` until it ships.
- Run `python scripts/parity.py --write` after either.
