# Animal shelter donations (PAD-754)

The app takes no money. David tells people who ask how to give back to
donate to an animal shelter near them instead. This feature keeps a running
total of what PAD users report giving, so everyone can see it grow.

## What the user sees

- **The paw chip** in the top bar, beside the version chip: "$4,320 to
  shelters" (or "Animal shelters" before the first total arrives). Click it
  and the window opens. The gear menu has the same entry.
- **The window**: a one-line pitch (no donations here, give to a shelter,
  then tell me so it counts; David is the sole dev, so "me"); a thermometer toward the next milestone on a
  ladder (100, 200, 500, 1k, 2.5k, 5k, 10k, 25k, 50k, 100k, 250k, 500k, 1M;
  David: start mild, few will give much) with the date the last one fell; the last twelve donations (name or Anonymous,
  shelter, the amount in its own currency); a small form: currency, amount,
  shelter and name both optional, where the shelter is (a country from a
  list, a state or province typed), a "show my name" tick, Add to the total.
  Footer line: honor system, nothing else about you is sent.
- **Top places** (David, mid-ticket): a board under the list ranking
  "Texas, US", "United Kingdom" and so on by what was given there, with a
  bar each, so states and countries can race. The place is optional; an
  entry that names one is also easier for David to vet in the admin list
  (shelter name plus location). A drawn map is the follow-up, once there
  are enough places to light up.
- **Once, unasked**: after the first successful card write on an install,
  the window opens with "Your card is written." in front of the pitch. It
  never opens by itself again; the chip is always there.

## What goes over the wire

Amount, currency, shelter text, display name, whether to show the name, and
the app version. No machine id, no email, no paths. The service stores a
salted hash of the address for its rate limit, nothing more, and that
hash is blanked once the row is an hour old. A name the user chose not
to show never leaves the database except through the admin list.

## Pieces

| | |
|---|---|
| `tools/donations_worker/` | the Cloudflare Worker over a D1 table, its schema, config, README and node tests |
| `core/donations.py` | the entry (validate), the wire (fetch, submit), the cache, and `view()` - the one shape the page renders |
| `webui/shellx_donations.py` | the `shellx` mixin: cache + settings, background fetch, the once-only prompt, the `shellx.donations_*` calls |
| `webui/static/js/shellx_dialogs.js` | `DonationsDialog` |
| `webui/static/js/shell.js` | the chip |
| `core/config.py` | `DONATIONS_URL`, `DONATIONS_APP_KEY` |

The cache (`donations_cache.json` beside `settings.json`) holds the last
summary and any entries that could not be sent, so the chip draws at once
with no network and a failed entry goes the next time the app can.
`settings.json` `donations` remembers that the prompt was shown and the
form's last currency and name.

## Confirm, take back, and the casino

An entry is confirmed before it goes ("Is that right?": the amount, the
shelter, the place, the name it is listed as). The Yours list under the
form shows this install's entries; Remove takes one back (the service keeps
a per-entry token only the app that added it knows) and refills the form
with it for a corrected go. A pending entry is dropped locally the same way.

The window has a little casino in it (David: draw people in): the total
spins in on slot reels, marquee lamps chase around the hero band, the
podium rises in, the button has a gloss sweep, and an entry landing is a
jackpot (the band flashes, the lamps race, "+$30" floats, paw prints float
off the button). `prefers-reduced-motion` stills all of it.

## No middle man, said up top

David (2026-10-26): make it extremely clear no money is taken. A notice at
the top of the window: no money changes hands here, PAD takes no donations,
nothing is charged or processed, people give directly to a shelter of their
choice and the window only tallies what they say they gave. The form says
"I gave, on my own" and "Add to the tally"; the confirm step repeats that
nothing is charged. The milestones are a stepper ("reached May 29", "next
up", "later") because chips of "$100 $200 $500" read as amounts to give.
A strip of ASCII animals (a dog chasing a ball past a cat, a bird) plays
above the total, and the window takes nearly the whole screen.

## Every donation, and the map

"All donations" in the window's footer pages through every live entry,
newest first, a hundred at a time (`GET /v1/all?offset=`), with the date,
who, the shelter and place, and the amount.

The map (David, mid-ticket) is a pair of tile-grid maps, the squares-by-
position kind, so no geographic asset ships: a world grid of the countries
on the list and a United States grid of the fifty states and DC, each tile
lit by what was given there (brighter is more) with a World / United States
toggle. A typed state ("Texas", "TX", "new york") is matched to its tile by
`core/donations.py` `state_code`; anything else stays on the country.
"Somewhere else" entries are counted under the map.

## Guards

Self-reported, and the window says so. An entry worth more than $299 is
HELD by the Worker: not in the total, the list or the board until David
approves it from the admin list (README, `/v1/admin/review/<id>`); the
confirm step warns the person and their Yours list says "in review". A
single entry is capped at 10,000 in its currency, one address may add five
an hour, and David can hide any row with the admin key. Currency is converted to USD when the
entry is reported with a fixed table in the Worker; the stored figure never
moves after, and the list shows the original currency.

## Proven end to end, and told on Discord

Three layers (README): the handler against a fake D1 under node; the REAL
worker.js on a SQLite-backed D1 under `wrangler dev --local`, driven by
`scripts/donations_smoke.py` through the app's own client (summary, add,
take back, the hold and the review route, the paged list, leaving nothing
behind) and by `scripts/shot_pad754.py --url` through the real window; and
the same smoke script against production once deployed. The local run
caught a real production bug: a module worker may export only handlers and
functions, so the tables the tests read now come out through `meta()`.

The Worker posts to a Discord webhook (`DISCORD_WEBHOOK` secret) on every
entry, hold (with the approve command) and take-back, after the request is
answered, so a dead webhook never slows or fails an entry.

## Deploying

`tools/donations_worker/README.md`. Until the Worker is deployed and its
URL is in `config.py`, the chip shows no total and an entry is kept locally
with a toast saying so.

## Redesign with a dot-matrix display (PAD-2307)

Once the tally passed $500 the window was rebuilt to invite more reports. The
functions did not change: the total, the milestones, Top places, the map,
Recent, All donations, the confirm step, Yours with take-back, the hold note
over $299, the offline note, Refresh and Star on GitHub are all still there,
and the Worker is untouched.

**Layout.** Two columns. Left: the display, the goal card (total, count,
what is left to the next milestone, the milestone track) and the proof
(Recent, Top places, the map). Right: the pitch, the form with quick amounts
and one big button, the "No money changes hands here." note in full, and
Yours. Under 980 px it is one column and the form comes straight after the
goal card, before the lists.

**The display** (`webui/static/js/shellx_dmd.js`) is a 128 x 32 amber
dot-matrix in the style of a 1990s pinball machine: four brightness steps,
drawn on a canvas at 20 frames a second, the same in the light and dark
themes. It plays four shows:

| Show | When | What plays |
|---|---|---|
| attract | the window is idle | total counting up, next goal with the pets chasing a bone, last milestone, top place, latest gift, "Did you give?" |
| celebrate | once per install, the first time the window opens after a milestone falls | stripe wipe, the figure flashing, the pets running under "MILESTONE REACHED", rosette and trophy |
| confirm | the "Is that right?" step is up | the amount about to be added |
| thanks | an entry was just added | "THANK YOU" with hearts, then the amount as a jackpot |

The install remembers the milestone it has cheered in the donations cache
(`cheered`), set by the `shellx.donations_cheered` call when the show
starts. `core.donations.view()` hands the page `newest`, `cheer`,
`to_go_text` and `to_go_amount`.

The words on the display are English capitals from a 5 x 7 font, as on a
real machine. The canvas carries a label that says the same thing in a
sentence, and that label is translated. Big figures are the app's own font
snapped to dots. With motion off (the system setting, or a scripted page) the
display holds one finished frame of the show.

**The art** comes from the local image generator, never drawn by code. The
jobs are in `scripts/pad2307_art_jobs.json`: every prompt shares one style
("bold black and white cartoon mascot art, very thick black outlines ...
1990s arcade game sprite look") and one description of each pet, with only
the pose words changed, on a green chroma-key background. Seeds picked:
pup walk 22, pup run 22, cat walk 24, pets 74, hug 52, pup face 83, cat face
82, rosette 32, trophy 32, house 92, heart / paw / star / bone 41.
`scripts/pad2307_dmd_art.py` keys out the green and shrinks each pick to a
strip of dot cells (white to full, grey to mid, black to dim), written to
`webui/static/img/donate/` as 14 small PNGs, under 5 KB in all. Nothing else
ships: no full-size pictures.

`scripts/shot_pad2307.py` takes the proof shots against a fake service;
`--motion` records the display.

## Later

- A raised-over-time sparkline once there are a few months of entries.
- A Discord post when a milestone falls (the triage bot can poll the summary).

### Attract show, controls and looks (PAD-2307, later rounds)

While nobody has done anything the display turns through an attract show,
the way a 90s machine does: the total, the next goal, GRAND CHAMPION (the
place given the most), HIGH SCORES (places 2 to 4), the pets finding each
other, the newest milestone, the latest gift, FREE PLAY (no money is taken
here) and the ask.  A screen with nothing to say is skipped.

Under the display: previous and next, a pip for each screen (click one to go
to it), pause, and a click on the display itself goes to the next screen.
A paused display holds its picture; the celebration and the thank-you still
play.  When the app holds still there is no pause button, the screens are
single frames, and a celebration frame makes way after six seconds.

The look switch offers three ways to draw the same scenes, kept in
`localStorage` (`pad.donate.look`):

| Look | What it is |
| --- | --- |
| Amber | 128 x 32 amber dots, four steps (the default) |
| Color | the same dots; every sprite and each kind of text has a three-step palette (`INK`, `SPRITE_INK` in `shellx_dmd.js`) |
| LCD | the same scene calls drawn smooth by `LcdBuf`: the generator's pictures at six times the dot cells (`static/img/donate/lcd/`, written by `scripts/pad2307_dmd_art.py`), tinted with the sprite's palette, and the app's font |

A new scene works in all three looks as long as it only draws through the
buffer's calls (`blit`, `text`, `ctext`, `rtext`, `line`, `big`, `twinkles`).
