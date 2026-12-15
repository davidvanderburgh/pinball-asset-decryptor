# PAD-2154: menu reveal, start volume, coin door, final wizard and topper on Spike 3

Default Settings left five program patches out on Spike 3 because they were
32-bit patchers. This ticket checked each one against the nine Spike 3
programs in the library (AC/DC 0.87, Fallout LE 0.82, Pokemon LE/Pro 0.88,
Star Wars 2025 LE 0.96 / Pro 0.84, Star Wars ELG 1.10, Transformers LE 0.96,
TWD Remastered LE 0.92).

| Patch | Spike 3 | Titles |
|---|---|---|
| Start volume (`factory_volume`) | yes, `_find64` | all nine (one byte; 30, Fallout 10) |
| Menu reveal (`menu_visibility`) | yes, range getter | Pokemon LE and Pro (4 rows each) |
| Coin door (`coin_door`) | no | nothing to relink: ELG has no CN4 interlock record, the rest already link it |
| Final wizard (`final_wizard`) | no | the six Spike 2 game-ending titles have no Spike 3 build; the stub check finds 0 on all nine |
| Topper unlock (`topper`) | no, not yet | see below |

Both patches go through `spike3_settings.patch_extras` on the Build path
(`bake`, the title's program and a modes card's `game.pad`), same size, with
`.sidx` refreshed as for the settings.

## Rig proof (Pokemon LE 0.88, muted, hidden)

Volume 40 staged and the menu opened through Start Pikachu vs. Magikarp:
Adjustments > Game Play Settings > Game Types lists Light Mini Wizard Mode,
Light Pokemon Arena, Award 7 Magikarp Letters and Start Pikachu vs. Magikarp
under the four stock rows; Audio Settings shows Master Volume Setting 40,
current and default (stock 30). Frames in `work/artifacts/PAD-2154`.

## How the Spike 3 menu reads its rows

- The game pages (Player and Ball, Game Settings, Game Types, Device
  Enables, Coil Settings, Audio ...) each list the rows of ONE category out of
  one id range. The category is the u16 at +0x3a of the row's 64-byte record.
- The range comes from a five-instruction getter, in every title:
  `mov x1,x0 ; mov w2,#first ; movk w2,#last,lsl#16 ; mov w0,#1 ; str w2,[x1]`.
  The game range is the one reaching furthest. Rewriting the `movk` is the
  patch. The page builder call (`mov w2,#last ; mov w1,#first ; mov x0,#0 ; b`)
  is NOT what the pages use: patching it alone showed nothing on the rig.
- Pokemon and Fallout also keep a 64-bit hide mask next to the getter
  (`sub wB,#base ; lsr x0,xMask,xB ; cmp wB,#n`): a set bit keeps the row off
  every page. Pokemon LE hides the two Light Pokemon Master rows this way
  (rig: they stay hidden after the widening).
- A row is offered only when its category already has more than one stock row
  in range, and is not 0 or 0x17. 0x17 is Pokemon's Magikarp topper page,
  drawn only with that topper fitted, and Transformers' fixture / debug rows;
  0 is no page. That rules out Transformers' only row above its range (Light
  Choreography Assign, 0x17) and Pokemon's Photo Shoot.
- The other six titles have nothing above their range that would show.

## Topper

Spike 2's unlock rewrites `device_usable(<topper device>)`. Spike 3 has no such
device check for the topper content found:

- Transformers' Ghost in the Machine ("EXCLUSIVE TOPPER MODE") is entry 9 of
  the 13 64-byte mode-of-play records at 0xa9ba60 (flag bytes +0x10/+0x11,
  read by 0x27d6c0 / 0x27d810). No code found writes those flags apart from
  the static init, and the `RuleTopper` singleton's methods index a different
  vector. The gate that makes the mode available was not found.
- Pokemon's topper rows are its Magikarp topper page (category 0x17), which
  is fitted hardware, not a locked mode.
- Fallout's AD_TOPPER_* rows are topper light and motor settings.

So the topper unlock stays off on Spike 3 until the Transformers gate is found.
