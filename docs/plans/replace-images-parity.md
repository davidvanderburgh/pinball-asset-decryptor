# Images tab on every maker that can take it (PAD-2158)

Before this, the Images tab (`caps.replace_image`, `core/image_slots`) was on
Stern, JJP and Pedretti only. For each other maker: where its pictures live,
and how Write gets an edited one back onto the machine.

| Maker | Where the pictures are | How Write ships them |
|---|---|---|
| Pinball Brothers | loose PNGs in the update's gzip tar | the tar's member-by-member repack (already there) |
| Barrels of Fun | GST2 `.ctex` in the PCK; Extract writes `pck/_EDITABLE ASSETS/images/` | `encode_image_to_ctex`, now rebuilding every mipmap level |
| Spooky, Unity | Texture2D in `main_Data/*.assets`; Extract writes `_extracted_assets/textures/` plus `.unity_textures.json` | `unity.apply_texture_edits` (UnityPy `set_image`), from the `.orig/` copy |
| Spooky, Godot (Looney Tunes) | `.ctex` in the PCK inside `main.x86_64`; Extract writes `_extracted_assets/textures/` | `godot.apply_pck_texture_edits`: re-encode, add after the last file, repoint the table entry, grow the trailer |
| Spooky, loose | `.png`/`.webp` in the game tree | the normal repack |
| Dutch Pinball, AAIW | loose PNGs | changed files go back by checksum |
| Dutch Pinball, TBL | single-frame `.cdmd` stills | `cdmd._CdmdPictureCodec` via the `core.image` codec hook, same canvas and rectangle |
| CGC | `display_art/` (decoded from cgc.so) | `cc_art.repack_art`; RLE sprites and other sizes can't go back (warning) |
| American Pinball | loose PNG/JPG (`assets/dmd`, service images, playfield art) | the whole-tree re-zip, now leaving out `.orig/`, dot-files and project folders |
| Williams, classic PinMAME | none: the ROM draws every frame | no Write: can't take it (said in the plugins) |

## The codec hook

`core.image.register_codec(ext, codec)` lets a plugin's own format be a
picture: `is_slot`, `open` -> RGBA, `save(im, dst, ref)`. `detect_image_info`,
`thumbnail_png`, `transcode_image_to` and every slot open in the web UI go
through `open_picture`, so the tab needs no special case.

## Fixes found on the way

* AP Write zipped every file in the project, so `.orig/` copies, the
  hash cache and `.write_cache/` went into the package. It now skips them.
* TBL Write packed `.orig/` (pristine copies) and the project folders into
  the update zip. It now skips dot-folders and `NON_ASSET_DIRS`.
* BOF build scratch under `/var/tmp` had fixed names, so two runs at once
  (two tickets) shared them. They carry the pid now.
* UnityPy's texture export needs `fmod_toolkit` / `pyfmodex`; a missing one
  made every texture silently fail. Extract now says so, and the Windows
  build's smoke test imports `UnityPy.export`.
* The Images tab called all 2044 Cactus Canyon screen pictures changed
  and "not part of this extract", because `display_art/` is decoded from
  cgc.so and left out of the baseline. A maker now names such folders
  (`decoded_image_dirs`); their pictures count as changed only once a
  replacement leaves its `.orig/` copy.

## Proof

Real images through the app's own Extract -> stage -> Write, then read back
from the built file; on the emulator rig (muted, hidden) where one exists.

* Pinball Brothers (Queen): a service-menu picture replaced, shown on the
  rig.
* Spooky Halloween (Unity): the blood-drop texture replaced, shown on the
  rig. Looney Tunes (Godot): the back-wall pictures replaced, shown in game.
* American Pinball (Legends of Valhalla): the Loki champion page draws the
  marker on the rig; the package holds no extra files.
* Barrels of Fun (Winchester): the Grand Champion and Replay backdrops
  replaced; both draw the marker in attract on the rig.
* Chicago Gaming (Cactus Canyon): a screen picture repacked into the real
  cgc.so and decoded back: that picture is the marker, the other 2043 are
  unchanged. The rig boots to the service menu, which draws no pictures.
* Dutch Pinball (The Big Lebowski): the bowling menu still replaced; the
  1.16 update installs and plays on the rig, and the installed file decodes
  to the replacement.
