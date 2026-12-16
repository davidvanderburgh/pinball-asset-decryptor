# Godot editor project for Barrels of Fun and Looney Tunes (PAD-2125)

PAD-2090 made a "Godot project" Extract choice for Stern Spike 3 Pokemon:
GDRE Tools recovers the game's Godot pack into `godot_project/`, which opens
in the stock Godot editor, and Write compiles the changed scripts and scenes
back into the pack. This ticket gives the same choice to Barrels of Fun and
to Spooky's Looney Tunes. Both reuse the same engine
(`stern/spike3_godot_project.py` and `stern/godot_pck.py`).

## The box

- Both makers list `("godot", "Godot project", False)`. It is off by default
  because recovering a big pack adds minutes.
- `Capabilities.extract_categories_extra` marks a maker whose boxes add
  extra output on top of a full Extract. The overwrite check
  (`app._extract_overwrite_risk`) then keeps the plain "folder not empty"
  rule instead of the per-category one.
- The web UI's category box takes its default from the entry's third field.

## Looney Tunes (Spooky)

- `main.x86_64` carries the pack embedded, with an *absolute* file base
  (flags 0). `godot_pck.parse(read, origin)` takes it back to pack-relative,
  and `rewrite` adds the origin again when the flag is absent.
- Extract (`spooky/godot_project.extract`) runs after the asset unpack.
  It runs only when the box is ticked and the program has an embedded pack.
- Write (`spooky/godot_project.build_programs`) rebuilds each changed program
  in a temp folder: the ELF prefix, the new pack, then the trailer.
  `formats.create_tar*` swaps it in through `swaps=`. `godot_project/` is a
  generated folder, so it never goes into the tar itself.

## Barrels of Fun

- Packs are read through `pck_directory` (GBOF magic, v2 / v3, plaintext or
  encrypted directories). For GDRE, Extract writes a stock v2 copy with
  `res://` paths. `DirPack` lets the GP engine read the real program.
- Write: the project's changes go to `may_packer.pack_pck(project=(subs,
  adds))`. That calls `pck_directory.rewrite(adds=...)`, which can now add
  files: after the data, with the directory grown and the v2 file base moved.
- Godot 3 games that need GDRE's `--pck-patch` refuse project changes, with
  a plain message.

## Proof

- Unit: `tests/test_pad2125_godot_project.py`.
- Real: extract Winchester and Looney Tunes with the box ticked, edit a
  visible script, Write, and boot both on their emulator rigs (muted,
  hidden).
