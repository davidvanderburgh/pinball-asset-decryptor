# PAD-2160: scene layout editing beyond Stern

Goal (David, 2026-12-14): move, resize and recolour what a screen shows on
every maker whose screen files can be read and written back, proven on a real
image of each (and its emulator rig where one exists); where a maker cannot,
the code says why.

## Survey (2026-12-16)

| Maker / titles | How screens are laid out | Editable here |
| --- | --- | --- |
| Stern Spike 2/3 | radium scene trees | yes (existing Scenes tab) |
| Barrels of Fun, Spooky Looney Tunes | Godot 4 text scenes (.tscn) | yes, `core/godot_scenes.py` (done) |
| Stern Spike 3 Pokemon | Godot 4.4 scenes, many inside box containers | yes, same module; containers laid out as Godot does (done) |
| Spooky Unity titles | Unity binary asset files | no: binary serialized scenes, no writer |
| JJP | drawn in compiled code (`core/screen_layout.py`) | no scene file |
| Pinball Brothers | drawn by the C++ `vidprog` binary | no scene file |
| Dutch Pinball | Python code (TBL) and encoded clips (AAIW) | no scene file |
| Pedretti | layout compiled into `pp` | no scene file |
| American Pinball, apiav titles: Hot Wheels (157 files), Galactic Tank Force (104), BBQ | `<game>/assets/defs/*.json`, AP's apiav player | **yes, to build** |
| American Pinball, SkeletonGame titles: Houdini, Legends of Valhalla, Oktoberfest | layout in game code (.pyc); text colours (`Fonts: FontStyles:`) and the loading screen (`UserInterface:`) in `config/asset_list*.yaml` | **colours + loading screen, to build** |

AP Extract unpacks the whole game tree and Write re-zips every changed file,
so an edited defs .json or asset list goes back with no Write work.

### SkeletonGame facts (from the games' own procgame/assetmanager.pyc)

Read keys: `UserInterface.splash_screen`, `.single_line`,
`.progress_bar.{border,fill,x_center,y_center,width,height}`,
`.text.{color,y_center}`; `text.x_center` is NOT read (Oktoberfest sets it,
it does nothing: the text is centred across). Defaults: border (120,120,120),
fill (255,84,84), bar x 0.5 y 0.25 w 0.8 h 0.15, text y 0.15 colour
(255,255,0). FontStyles: `key`, `interior_color`, `line_width`, `line_color`;
they may sit in any file of `AssetListFiles`. Same keys in Houdini, Hot Wheels,
LoV, Oktoberfest.

### apiav defs facts

Commented JSON (`#` lines), a list of `{"Type": {...}}`. Types that draw:
Container, Video, Image, Text, Rectangle; Style (props merged by `style`),
Transformer (animations), Font (`pathname`, `pointSize`), GLOBALS (`$NAME`
values used in `{$EXPR}`). Ids starting "." are relative to the item's
container. x/y/width/height are pixels or "%"; halign/valign are words or
"%"; text `hjustify`/`vjustify`; colours `"#rrggbb"`, `"rrggbb"` or `[r,g,b]`
(`textColor`, `fillColor`, `borderColor`). `screens.json` gives the screen
(1920x1080 on Tank). `assets/ROOT` lists the defs files apiav loads, in
order; a file not in it is never opened.

Layout rules, measured on the rig with a calibration screen (apiav 1.7.1;
every box matched to the pixel, `tests/test_pad2160_ap_defs.py` pins them):
halign/valign beat x/y; center = (whole - size) // 2, right/bottom =
whole - size, "N%" puts the near edge at N% of the parent (fractions
truncate). No width/height: containers and rectangles fill the parent,
pictures are their own size x scale, text is its own size. Borders draw
inside the box; text's outline is a stroke and the letters sit in by its
width; a line whose first letter leans left is pushed right (SDL_ttf).
Text colour is fillColor when given, else textColor. An item's own x, y,
sizes and colours beat its style's, but a style's halign/valign mixes with
the item's own in no single rule, so such items are left fixed (their
colours can still change). Container `scale` is not modelled.

## Plan

1. Godot: done and committed (containers, tests `tests/test_pad2160_godot_scenes.py`).
2. AP SkeletonGame page: list FontStyles with a sample in the game font,
   fill / outline colour / outline width; draw the loading screen (splash +
   bar + text) and let the bar move/resize/recolour and the text move up/down
   and recolour. Edits rewrite the value text only.
3. Done: AP apiav page (core/ap_defs.py). Parse defs keeping value spans; resolve ids, styles,
   containers, globals; draw a screen (Images, Rectangles, Text, first video
   frame); move/resize/recolour an item by rewriting its own x/y/width/height
   or colour (adding the key when it inherits it).
4. Scenes tab: `text_styles`/`ap_screens` capability on AP; the tab picks the
   page by what the project holds.
5. Proof on the AP rig (hidden, muted): Write a .pkg with an edit, boot it,
   `shot.sh`, compare with stock. Before/after app shots.
