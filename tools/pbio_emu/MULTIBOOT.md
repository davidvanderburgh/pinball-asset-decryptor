# Pinball Brothers multi-boot (PAD-2374)

Several versions of one Pinball Brothers game on one machine, and a boot menu at power-up.
The menu is the shared code selector (`tools/spike2_emu/codeselect`, its `dpselect` build).
`mkpbmulti.py` writes the update, `codeselect/padselect_pb.sh` is the launcher on the
machine and `codeselect/pbiosw.c` reads the buttons from the board.

STATUS: proven on the rig with ABBA 1.4.1 + 1.4.5 under the maker's own start scripts
(`docs/validation/2026-12-24-pad-2374-pb-multi-boot`). Not run on a real machine or board;
Alien and Queen use the same scripts and board protocol but were not booted here.

## The update

A PB update, `pb<something>.upd`, is a gzipped tar the machine unpacks over `/` from a USB
stick at start-up. zcat reads gzip members one after another, so a multi-boot update is:

    etc/pinball.conf, game/padboot/    the menu (one member; `inject` replaces only this one)
    game/padboot/files/<v>/            the files of version <v> that differ
    the first version's own update     byte for byte as the maker made it

Install it as the only `pb*.upd` on the stick.

## On the machine

* `/etc/pinball.conf` says `gamedir=/game/<title>`, then `gamedir=/game/padboot` when the
  menu is there. The maker's `S02pinprog` and `S11vidprog` read it and start
  `/game/padboot/pinprog` and `vidprog`, which are the launcher.
* `vidprog` (the X server is up) makes the missing version folders, shows the menu, notes the
  pick and becomes the picked version's vidprog. `pinprog` waits for the note, so the board
  is the menu's alone until then. One pick lasts one power-up: a game that crashes comes back
  as the same version with no menu.
* Another version is `/game/<title>-<v>/`: hard links to shared media, its own programs and
  its own `nvram/` (settings, scores). `/game/padboot/current` links to the one that plays.
* Buttons: Alien and Queen left 77, right 78, START 75; ABBA 16, 18, 5.
* **Every failure ends on the first version.**
* The maker's later update goes into `/game/<title>`, the first version. The menu stays.

## Whole and part-only updates

* A part-only update is laid over the first whole one in the list. The whole one goes first.
* A list of part-only updates only is laid over the game on the machine. It is refused when
  the first holds a game file another lacks, as the two would mix.

## Taking the menu away

A USB stick with a file `pinball.conf` holding `gamedir=/game/<title>` does it (the machine
copies it to `/etc`). `/game/padboot` stays on the disk, so installing a video mode later,
which writes `pinball.conf` again, brings the menu back.

## PAD's other tools on such a machine

* Backup and restore (machine care) work on the version that plays, `/game/padboot/current`.
* Sending files over Wi-Fi goes to the first version's folder; the send writes a temp file
  and renames it, so hard-linked files in the other versions are safe.

## Refused, with the reason

Predator (it starts its game another way), two different titles, an update with its own
`etc/pinball.conf` (a video mode or custom modes), one that is a multi-boot already, a
damaged file, more than seven versions. Only `.upd` files are taken, not restore images.

## The network at the menu (PAD-2500)

On, wired. `S11vidprog` shows the menu and init goes on past it: `S40network` asks for an address by DHCP a few
seconds later. Read from the machine's own start-up scripts.

## Changing a finished multi-boot (PAD-2524)

`mkpbmulti.py update` takes `build`'s flags on a finished file. An unchanged game's packed pieces are copied
from the old file, even when its own file is gone. A changed game needs the first game's own file,
and a changed first game needs every game's. The new file is written beside the old one and
replaces it at the end. `--dry-run` lists what would be written.

## Giving the games back (PAD-2699)

`mkpbmulti.py extract --upd MULTI --out-dir DIR [--image N ...] [--media-out DIR]` writes each game back out as a `.upd`,
checked against the id the build noted for it. A file is never renamed or written over (a clash goes into `Game N`),
and a game that does not check out is refused with nothing left behind.
An added game is put on a copy of the first game's update, so what lies outside the game itself is the first game's.
