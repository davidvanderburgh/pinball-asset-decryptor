# Video modes: a small game on the machine's screen

[← Back to the README](../../README.md)

A video mode is a short video game played on the machine's screen while the ball is held: steer and fire with the
flipper buttons, Action to shoot, thrust or block. It is a chain of short phases (a chase, a boss, a rhythm fight...)
with clips between them, and winning or losing pays into the pinball game: points, an add-a-ball, an extra ball, a lit
jackpot.

You make one on the **Video modes** tab and play it right there on this PC. What you play in the app is what the
machine plays: the same game code runs in both.

Which machines can play one is in [What a mode can and can't do](../../tools/spike2_emu/modes/sdk/MODE_LIMITS.md#video-modes):
the newest version of every Stern Spike 2 title, seven Spike 1 titles and most Spike 3 titles, most Jersey Jack and Spooky
titles, all four Chicago Gaming remakes, American Pinball, Barrels of Fun, Dutch Pinball's The Big Lebowski, and Pinball
Brothers' Alien, ABBA, Queen and Predator. Not Multimorphic.

## Make one from a sentence

On the Video modes tab, press **New video mode**, then **Describe it**, and type what happens. For example: "a speedboat chases smugglers through a stormy harbor for 40 seconds, dodging mines".

- **Plan it** picks the kind of game, sets its numbers and says who and what is in it. Change any line of the plan.
- **Make it** paints the pictures, makes the sounds and opens the game in the editor.
- **It all runs on your PC.** The first time, it downloads the models it needs and says how large they are.

## Start from a starter

Open the **Modes** tab, press **New**, and pick **Video mode**. Five starters are ready to start from, each a whole
game you can play at once:

| Starter | What it is |
|---|---|
| **Night Harbour** | A boat chase with a boss: steer between lanes and shoot the drones, hit the warship's weak points as the sight passes, then alternate the flippers to get away. |
| **Star Hopper** | A thrust flight: hold Action to climb through a rock field while the right flipper fires, knock out the mothership's engines, then pull away from its tractor beam. |
| **Rooftop Showdown** | A rhythm and button-sequence fight: trade blows on the beat, press a combination back from memory, dodge fast attacks and hold a shield. |
| **Lakeside Gallery** | A shooting gallery: boats cross the lake in near, middle and far rows, and any button fires one cork straight up, so lead them. Twenty shots; a miss splashes out at the horizon, the far rows pay more, hitting 15 and 20 pays an accuracy bonus, and the golden prize boat that comes after the third far hit lights an add-a-ball. It is built all on rule cards, like Torpedo Bay, so every part of it can be changed. |
| **Wolf Moon** | Hold both sides: wolves run in from the left and the right, and each flipper shoots a crossbow bolt that way. Twenty-one bolts, and five to spare; a wolf that reaches the hunter ends it. |

Each has an intro clip, a win clip and a loss clip, music and sounds. Or pick **Empty** to start from nothing. Give it a
name (or keep the starter's) and press **Make it**. The **New video mode** button on the Video modes tab offers the same
choice.

![The New mode wizard's Video mode step: the five starters and Empty in the Detailed look, Lakeside Gallery picked](../screenshots/video-modes-wizard.png)

### Example art: Simple or Detailed

Each starter's example art comes in two looks. **Simple** is plain drawn shapes, so it is easy to see what each picture
is. **Detailed** is painted pictures made for the app, at the same sizes as the drawn ones: the game plays exactly the
same, it just looks richer.

Pick one with the **Example art** switch under the starters; each starter's picture shows
the look you picked. Change your mind later with the same switch on the Video modes tab. Every picture and clip you
have not swapped yet changes; anything you have swapped stays yours. Undo takes a switch back.

## Swap the art first

Everything in a starter is a placeholder made for the app: shapes or painted pictures, made-up music and plain title cards. The
Video modes tab says so at the top and lists every picture, sound and clip that is still a placeholder, each with a
**Swap** button:

- **A picture:** pick your own (a PNG, a GIF, a sprite sheet, a numbered run of PNGs, or a stretch of video). It takes
  the placeholder's place everywhere it is used, and keeps its animations, its anchor and its hit box (scaled to your
  picture's size).
- **A sound or a clip:** pick your own file. It plays wherever the placeholder played.

What you have swapped drops off the list. Hide the list with its **×** when you are done (Undo brings it back).
Pictures still a placeholder are marked **placeholder** in the Pictures grid.

![A mode made from Night Harbour in the Detailed look: the note to swap its art, with its Example art switch and a Swap for each placeholder, and the Pictures grid](../screenshots/video-modes-page.png)

## The editor

Press **Edit**. The first time you open the editor, a short tour shows where everything is: the stage, the art, the
layers, the inspector, the storyboard, the timeline and Play. Skip it at any step with **Skip the tour** or Esc; it is
not shown again by itself.

To see it again, press **?** (the shortcuts) and **Take the tour**, or Ctrl K and type
"tour".

![The editor's first-run tour on a mode made from Night Harbour](../screenshots/video-modes-tour.png)

- **The stage** is the machine's screen as the phase starts. Drag things to move them; the handles scale and turn them.
- **Assets** (left) are the pictures; drag one onto the stage to put a thing there. **Layers** above lists everything
  on the stage and the HUD (score, health, the clock).
- **The inspector** (right) tunes whatever is picked. With nothing picked it is the phase: its game kind and its
  settings in plain words, and how it is won and lost.
- **Storyboard** (Ctrl B) shows the whole mode: the intro clip, each phase, where a win and a loss go.
- **The timeline** (bottom) is what moves and when: keyframes, spawn waves, markers and sounds.

![The editor on Night Harbour's chase: the stage, layers and assets, the inspector and the timeline](../screenshots/video-modes-editor.png)

## Play it

**Play** (F5 in the editor) plays it in the app: the left and right flipper buttons are Left Shift and Right Shift,
Action is Space. A gamepad or the mouse works too. The panel beside the stage shows what the play pays into the
pinball game and what it costs on the machine.

![Night Harbour playing in the app: the warship boss](../screenshots/video-modes-play-night-harbour.png)

![Star Hopper playing in the app: the mothership's engines](../screenshots/video-modes-play-star-hopper.png)

![Rooftop Showdown playing in the app: a combination from memory](../screenshots/video-modes-play-rooftop-showdown.png)

![Lakeside Gallery playing in the app: a cork leading a boat across the lake](../screenshots/video-modes-play-lakeside-gallery.png)

![Wolf Moon playing in the app: a bolt to the right as a wolf closes in](../screenshots/video-modes-play-wolf-moon.png)

## On the machine

On a Stern Spike 2 or Spike 3 game a video mode goes on the card like any of your modes: **Try it** plays it in the emulator,
**Write** puts it on the card. Another of your modes starts it (in Blocks: **Play video mode**) and hears how it went;
the operator can set it Off, Short, Normal or Long with **VIDEO MODES** in the game's service menu. On Jersey Jack and
Spooky games it is made from that game's Modes page.

On the other makers' games the **Video modes** tab shows when you pick that maker at the top, and the mode gets onto
the machine like this:

- **Barrels of Fun and The Big Lebowski:** **Make the machine's files…** on the Pack card takes the game's update and
  makes the mode's folder. Pick that folder in the **Video mode** row of the Multi-boot tab, and the multi-boot update
  carries the mode.
- **American Pinball:** **Make the machine's files…** takes the game's code package and makes the same package with the
  mode in it.
- **Pinball Brothers:** **Make the machine's files…** takes the game's update and makes a small update the machine
  installs from a USB stick. On Predator it makes the next FAST update.
- **Chicago Gaming and Stern Spike 1:** **Write** builds the video mode into the card. A card takes one video mode: the
  first in the project, by name. On Spike 1 it plays on Game of Thrones LE, KISS LE, WWE LE, Ghostbusters LE, Whoa
  Nellie, can crusher and Primus; on any other Spike 1 game, Write says so before it starts.

## Share it

**Save to a file** on the Modes tab carries a video mode with its pictures, sounds and clips, like any mode; **Load
from a file** brings it into another project. A file of modes picked on the Mod Pack tab is recognised and loaded on
the Modes tab.

## For C programmers

None of this needs code. To read how a video mode works, play one from a C mode of your own, or add code of your own
to a phase, see "Video modes for C authors" in the
[Mode SDK guide](../../tools/spike2_emu/modes/sdk/MODE_SDK.md#video-modes-for-c-authors-where-to-start-pad-1670).
