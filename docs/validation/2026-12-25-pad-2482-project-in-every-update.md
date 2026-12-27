# PAD-2482: the project in every maker's card or update (2026-12-25)

Write puts the project in what it builds, and Extract of that card or update offers it back. Until now only Stern did.
`core/project_carrier.py` holds the logic; each maker's writer calls it where its container has room.

## Where it goes

| Maker | Carrier |
| --- | --- |
| Pinball Brothers, Spooky `.ed` / `.looney`, BoF `.fun`, Pedretti Funhouse | after the end marker of the update's tar |
| Spooky zips and `.pkg`, American Pinball, Dutch Pinball, Pedretti TOTAN | a stored `pad_project.zip` in the archive |
| Jersey Jack | a `pad_project.zip` file on the installer ISO |
| Chicago Gaming | a `pad_project.zip` file on the card's own partition |

## Full circle on real files

Extract, change a picture and a setting, add a mode, Write, Extract the result with another PC's settings, bring back.
"Standard" unless noted. All passed, and every title that had modes got all three back.

Alien pbap145.upd, Jetsons_Code.zip (Standard and Full), TBL-v1.15.zip, Legends of Valhalla 25.08.27, Halloween H78,
Evil Dead 2026.07.15, Looney Tunes 2025.10.08, Winchester, Wizard of Oz v08.02, Monster Bash installer card (no mode
added on that one).

## What each installer does with the extra data

No machine was used. Where the installer's own steps were at hand they were run on the stock and the built file.

| Maker | Check | Result |
| --- | --- | --- |
| Pinball Brothers | the machine's own `S12zupdate.sh` in a chroot | same output, trees differ only in the edited picture |
| American Pinball | the update's own unpack and codeupdate steps | exit 0; `pad_project.zip` stays in `legends/` until the next update clears it |
| Dutch Pinball, Spooky zips | Python, `unzip`, busybox `unzip` | exit 0 |
| Spooky tars | GNU and busybox `tar` | exit 0, listing differs only in the edited picture |
| BoF | `gpg --output` then `tar -xzf`, the updater's commands (read from Labyrinth's) | exit 0, same four files, md5 file matches |
| Jersey Jack | the installer script read; its restore line run for all four partitions, `e2fsck -fn` on the three ext4 ones | exit 0, clean; the script never lists other files; boot records unchanged |
| Chicago Gaming | the installer read; it opens files by name | stock cards already hold stray files it ignores |

## Not proven

- Pedretti: no real update was at hand. Synthetic files only, unpacked with GNU, busybox and Python tools.
- Chicago Gaming's older one-partition card (Cactus Canyon 1.1.7) was not at hand; covered by a synthetic card.
- Nothing was installed on a real machine.

## Who can't

BoF Bon Jovi and Dutch Pinball's Alice: the Write tab says why. Spike 1 came later (PAD-2533).

## Found on the way

- An OpenPGP update (Halloween H78) was first tried as an AP-key package, whose size field was then nonsense, and the
  look inside failed, so its project was never offered.
- The project set aside at Extract was counted as one of the project's own files.
