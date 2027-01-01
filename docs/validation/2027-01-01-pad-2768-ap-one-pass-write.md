# American Pinball Write in one pass (PAD-2768)

A Write on an American Pinball game used to compress every file of the game again on one core, write a second zip when
custom modes went in, and read the result once more to encrypt it. Now the files that did not change are copied from
the original package compressed as they are, the changed and added ones are packed on several threads, and the package
is encrypted as it is written. There is no temporary copy. The copying is `core/zip_patch.py`, which any maker's zip
update can use.

## Time

Same PC, one sound changed, nothing else running, files in Windows' cache. The second of two Writes, in seconds
(video mode: one Write).

| Game | Size | Write | Before | After |
|---|---|---|---|---|
| Houdini 21.10.25 | 1.65 GB | plain | 35.8 | 3.6 |
| | | with custom modes | 37.1 (first of two) | 3.5 |
| | | video mode build | 56.8 | 3.0 |
| Legends of Valhalla 26.08.22 | 1.09 GB | plain | 28.7 | 2.1 |
| | | with custom modes | 25.4 | 2.1 |
| | | video mode build | 46.8 | 2.2 |
| Galactic Tank Force 26.07.27B | 6.8 GB | plain | 148.5 | 13.7 |
| | | with custom modes | 154.9 | 13.6 |
| | | video mode build | 159.6 | 13.1 |
| Oktoberfest 22.09.19 | 2.65 GB | plain | 55.9 | 5.8 |

Houdini's second Write with modes before the change took 59.6 s on a busy PC, so its first is listed. The first Write
of a project extracted by an older version reads its files once more to compare them with the original: 5.3 s on
Houdini, 3.1 s on Legends of Valhalla, 19.6 s on Tank Force, all with custom modes. A project extracted from now on
skips that.

## Contents

Each package was read back, and every member's size and SHA-1 compared with the one the old code built: no file
differs on any of the ten. What does differ, on purpose: Legends of Valhalla keeps the maker's empty `etc/` folder,
copied files keep the maker's dates and file modes, and the two Oktoberfest names that are not plain ASCII keep the maker's bytes.

## In the emulator

The built packages were unpacked by `tools/ap_emu/prepare.py` and started as they were, hidden and muted.

* Houdini with the two example modes: the runtime joined the game. The spinner started Pop Rush, the three pops
  scored 25,000 each, and it completed with its 250,000 bonus.
* Houdini and Galactic Tank Force with a video mode made by the app: both flippers held started it, 12 of 12 picture
  sheets loaded and its first frame was drawn. On Tank Force it runs in the game's own `apiav`, kept as `apiav.pad`.

Tests: `tests/test_pad2768_zip_patch.py`.
