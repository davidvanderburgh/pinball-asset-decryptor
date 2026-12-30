# American Pinball multi-boot (PAD-2374)

Several versions of one American Pinball game on one machine, and a boot menu at power-up:
the flippers choose, START boots, the countdown boots the remembered choice. The menu is the
code selector the Stern, Jersey Jack and Big Lebowski machines carry
(`tools/spike2_emu/codeselect`), in its `dpselect` build. `mkapmulti.py` writes the update,
`codeselect/padselect_ap.sh` is the launcher on the machine.

STATUS: proven on the rig with Legends of Valhalla 25.08.27 + 26.08.22
(`docs/validation/2026-12-24-pad-2374-ap-multi-boot`). Not run on a real machine: the
buttons through a real P-ROC, and the other titles' whole chain.

## The update

An AP update, `<title>-gamecode_<version>.pkg`, is a zip in an AES envelope. The machine's
updater unpacks it beside the game, replaces `/game/<title>` and restarts. A multi-boot
update is the first version's own .pkg with these added:

    pad/boot/                 the menu: dpselect, padselect.sh, apsw.py, font, images.conf, media/
    pad/boot/files/<v>/       the files of version <v> that differ from the first version's
    pad/boot/removed/<v>.txt  the files the first version has and <v> has not
    <launcher>                its own, with a few lines at the TOP that start the menu

Its name is `<title>-gamecode_<something>.pkg` with no spaces: the updater looks for that.
`diffmulti.py` (shared with Pinball Brothers) finds what differs.

## On the machine

* The launcher runs `padselect.sh menu`. It makes the folder of each version that is not
  there yet (hard links to media it shares, real copies of everything else), shows the menu
  and leaves the picked name in `pad/boot/start`. No name = the first version, which goes on
  starting as it always has.
* Another version runs under `unshare -m`: its folder is laid over `/game/<title>` and its
  settings over `/game/local_config`, for that process and its children alone. So every path
  the game has built in still works.
* The buttons come from `apsw.py` on the game's own Python: flipperLwL, flipperLwR and
  startButton, by name, from the game's own switch list.
* Settings: the first version's stay in `/game/local_config`; another's are in
  `/game/pad_boot/<v>/local_config`, a copy of the first's when it first runs. They are
  outside `/game/<title>`, so the maker's next update does not take them away.
* **Every failure ends on the first version:** no menu program, a menu that dies or hangs, a
  version that cannot be made or laid over.
* The maker's next update replaces `/game/<title>`, and the menu with it.

## PAD's other tools on such a machine

* Backup and restore (machine care) work on the version that plays, `pad/boot/start`.
* Sending files over Wi-Fi goes to the first version's folder. Hard-linked files are safe:
  the send writes a temp file and renames it, so the other versions keep theirs.

## Refused, with the reason

Part-only packages, two different titles, versions made for another Python than the first's,
a version that starts another way, a game with no flipper or START switch in its list, an
update that is a multi-boot already, a damaged or foreign file, more than seven versions.

## The network at the menu (PAD-2500)

On, wired, when the machine has `/game/.network`: `xinitrc` runs `netup` before it starts the launcher. Without that
file the machine has no network with a single game either. Read from the machine's own start-up scripts.

## Changing a finished multi-boot (PAD-2524)

`mkapmulti.py update` takes `build`'s flags on a finished file. An unchanged game's packed pieces are copied
from the old file, even when its own file is gone. A changed game needs the first game's own file,
and a changed first game needs every game's. The new file is written beside the old one and
replaces it at the end. `--dry-run` lists what would be written.

## Giving the games back (PAD-2699)

`mkapmulti.py extract --pkg MULTI --out-dir DIR [--image N ...] [--media-out DIR]` writes each game back out as a `.pkg`,
checked against the id the build noted for it. A file is never renamed or written over (a clash goes into `Game N`),
and a game that does not check out is refused with nothing left behind.
