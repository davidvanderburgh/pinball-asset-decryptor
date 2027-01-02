# Spooky Write in one pass (PAD-2811)

The Spooky games whose update is a zip now write the way American Pinball does (PAD-2768): the files that did not change
are copied from the original update compressed as they are, only the changed and added ones are packed, and Rick and
Morty's and Alice Cooper's package is encrypted as it is written, with no temporary zip beside it.

| Update | Games | Write |
|---|---|---|
| AES zip | Rick and Morty, Alice Cooper | one pass |
| zip | America's Most Haunted, Rob Zombie, Domino's, Jetsons | one pass |
| tar.gz (plain, signed or encrypted) | Evil Dead, Scooby-Doo, Texas Chainsaw Massacre, Ultraman, Halloween, Beetlejuice | as before: one compressed stream over the whole game, with no separately packed files to copy |
| tar | Looney Tunes | as before: not compressed, a Write only copies already |

## Time

Same PC, one sound changed, files in Windows' cache. The second of two Writes, in seconds.

| Game | Size | Before | After |
|---|---|---|---|
| Rick and Morty 2022.09.02 | 3.27 GB | 13.3 | 8.6 |
| Alice Cooper 1.1.0.5 | 1.41 GB | 6.3 | 3.7 |
| America's Most Haunted V023 | 0.87 GB | 2.2 | 1.0 |
| Domino's V6 | 0.51 GB | 1.5 | 0.6 |
| Rob Zombie V26 | 0.53 GB | 1.4 | 0.6 |
| Jetsons V004 | 0.35 GB | 0.9 | 0.4 |

Packing everything from the folder (no original, or a card image) takes 2.2 s on Jetsons, where it was 0.9 to 1.3.

Every copied file is unpacked on the way to check it against its CRC, so an original damaged since the Extract is noticed
and the update is packed from the folder instead. American Pinball's Write now does this
too; on Houdini it takes 3.7 s with the check and 3.8 s without.

## Contents

Every member's size and SHA-1 was compared with the package the old code builds, on all six games, and again on the first
two and Jetsons with two custom modes in. Nothing differs but what should:

* The maker's folder entries, dates and file modes stay.
* Rick and Morty holds `E_close.mp4` and `e_close.mp4`, and `t_close.mp4` and `T_close.mp4`, and the game asks for all
  four. Windows keeps one file of each pair, and the old Write sent an update without the other two. They are in it again.
  A changed clip goes in under both its names.

On Jetsons and Alice Cooper, read back file by file: no original, a damaged original (both packed from the folder, right
contents, with a line in the log saying so), a Write canceled part way (the file that was there unchanged, nothing left
beside it), a Write onto its own original, and a project with no CRC record. Another version's original is in
`tests/test_pad2811_spooky_one_pass.py`.

## In the emulator

The built packages with the two starter modes, hidden and muted:

* Rick and Morty: boots, a game starts, Portal Rush starts on the two inlanes, three shots score, completed.
* Alice Cooper: the same with Sling Rush. The first run stopped at boot, and the old code's package was the same: since its
  `uptest/` folder holds the game's screen, the modes went to `uptest/pad`, where the game does not look. They go to `pad`
  now.
* Jetsons in `tools/pinheck_emu`: boots, Astro Rush starts on its two hits and scores.
