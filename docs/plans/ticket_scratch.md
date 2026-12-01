# Ticket scratch on every disk (PAD-1704)

On 2026-11-29 C: was down to 3 GB free. David: "our tickets should NEVER be
filling up either."

## Where it was

There were about 180 GB of scratch from done tickets across C:\tmp, %TEMP%, and Ubuntu's
and PAD-Runtime's /tmp and /var/tmp, all of it on C:, since the distros' disk
files live there and never shrink by themselves. pad-triage's sweep
(`padtriage/scratch.py`) missed most of it, for three reasons:

* **Names.** On C:\tmp it matches only `PAD-<n>` (case-sensitive), so
  `pad1072` (14.5 GB), `pad680` and `pad-1657` were never seen. In WSL it
  needs a separator after the number, so `pad1585bofsim` (11.5 GB) was
  never seen either.
* **Grace.** It acts 24 h after a ticket is done, so the tickets closed on
  11-29 were all still in it.
* **Shared caches** (pad_spooky, pad_ap, pad_dp, ...) belong to no ticket.
  The app's space keeper removed their games only when they were unused for
  30 days or room ran short, so they grew while every game had been played
  this month. PAD-Runtime held 74 GB of them.

## What filled /var/tmp/pad_spooky/nv1 (18 GB)

`tools/spooky_emu/machine_sim.sh`, the multi-boot updater proof, installs the
update into the slot's settings folder (`nv<slot>/<title>/game`). The
launcher then keeps the stock game whole as `game/pad/b0`: 5.3 GB for
Beetlejuice, 4.5 GB for Scooby, and more for every title proved. Nothing
removed it.

The proof now tidies up on exit (`msim_tidy`, an EXIT trap): it stops the
game and removes `game/code`, `game/pad` and `game/backup` plus its own work
copies. `MSIM_KEEP=1` keeps everything for a look afterwards. The process-level
`proc/machine_sim.sh` does the same. Proven on slot 1 with Looney Tunes
2025.10.08: every check passed, and afterwards the slot held only `tmp`,
`update` and `vosk`, with 1.7 MB of shots and logs in the work folder.

PAD-1755 (2026-12-01): the trap was not enough. PAD-Runtime's nv1 still held
17.5 GiB from the proofs of 2026-11-03/26, written before the trap and never
removed, and a run killed outright skips any trap. PAD-1753's disk tree showed
them as saved data, so removing one also threw away that game's settings. Now:

* the proof installs into its own work folder (`<work dir>/game`, bound as
  `/game` through `SPK_GAME_DIR`), seeded with a copy of the slot's settings.
  `run_game.sh` refuses an `SPK_GAME_DIR` inside `nv*`. A killed run leaves
  the install in its work folder, which the disk window lists as a leftover;
* a plain run removes a proof install it finds in its own settings folder
  (`pad`, `backup`, `code/uptest`, `code/assets`; it binds the game over the
  last two anyway), keeping the settings, audits and scores;
* the space keeper finds proof installs in every `pad_spooky/nv*/*/game` and
  removes those same four parts once nothing has touched them for an hour and
  no Spooky game runs.

Proven on PAD-Runtime: Looney Tunes 2025.10.08 machine_sim PASS on slot 1
with nothing written into nv1/looney during or after it. A plain boot removed
a planted 48 MB install and kept its config and audits. The keeper's scan
found all six old installs (17.5 GiB) and, on a planted one in nv9, removed
the four parts and left the config, audits and high scores.

## The rule

Ticket scratch is named for its ticket: `C:\tmp\PAD-<n>\` on Windows, and
`/var/tmp/pad<n>_<what>` in WSL. `scripts/ticket_scratch.py` reads every form
seen in the wild: `PAD-n`, `pad-n`, `pad_n`, `padn`, and any suffix
(`pad1677_card`, `pad1660rig-xxxx`, `pad1585bofsim`). A name with no ticket
number (`pad_proofs`, `dpsim2`) breaks the rule. The listing shows those in
a group of their own, so they can be renamed or given a home.

## The shared caches: a cap, not a move

Moving the caches to the rig data disk (/mnt/wsl/paddata) was ruled out: that
disk is capped at 32 GB and the caches together hold more. Instead the space
keeper now caps the unpacked emulator games of one Linux at 40 GB
(`CACHE_CAP_BYTES`, or `PAD_EMU_CACHE_CAP_GB`, where 0 means no cap). Over
the cap, the least recently played games go first. A running game, or one
played in the last hour, never goes, though it still counts toward the total.

## Removing a done ticket's scratch

`scripts/ticket_scratch.py` lists by default and removes only with
`--apply` (`--ticket PAD-n` for one ticket). An entry is removed only when
all of these hold:

* its ticket is done (RELEASED, AWAITING_USER, CLOSED, REJECTED or SPAM,
  the same states pad-triage's sweep uses);
* the ticket holds no rig slot (`riglock.sh list`);
* no process has its working folder or an open file in it;
* it is on C: (never D:), or in /tmp or /var/tmp of Ubuntu or PAD-Runtime.

Old proof installs (`pad_spooky/nv*/*/game/pad|backup`) go too, unless
something on that slot is running, has a file open there, or is mounted from
it. Every removal is logged with its size in `C:\tmp\ticket_scratch_removed.tsv`.
Removing a `C:\tmp\PAD-<n>` folder leaves pad-triage's own
`PAD-<n>.removed` marker, so a resumed session knows to rebuild.
pad-triage's markers themselves are never listed.

The one-time sweep was listed for David (`artifacts/PAD-1704/sweep_list.txt`)
and has not been applied.

## Left for pad-triage (outside this repo)

Its own sweep should use these name rules, run when a ticket is CLOSED with a
short grace (or call this script with `--ticket`), and cover C:\tmp's
lower-case forms.
