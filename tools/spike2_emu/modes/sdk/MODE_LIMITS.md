# What a mode can and can't do

Where the Modes tab's reach ends, with the things people ask for most as examples.

## The short version

Stern's own modes are compiled into the game program, and the app doesn't rewrite that code. Your mode runs next to it and talks to the game through hooks the app knows for each build. Or your mode can be the whole game: Stern's rules are switched off underneath it and only the game's machinery is left (see "Make my own game" below). That gives three zones:

- **Your modes:** wide open. Your own start, shots, scoring, screen, clips, sounds, music and lights.
- **The game's modes:** you can change their numbers (timers, awards), not how they work.
- **Everything else:** progression, settings, high scores and Insider Connected are off limits, and so are the game's coils, apart from the mechanisms a mode may hold for a moment. Hardware you add on inputs and outputs the game never uses is yours (spare switches and outputs).

## Quick answers

### Your modes

| I want to... | Answer |
|---|---|
| Make a new mode with its own name, screen, clip, music and callouts | Yes. [Example 2](#2-a-mothra-mode-of-my-own) |
| Give a ball save | Yes, up to 120 s: its light solid then flashing, a grace time, the ball launched for the player or left to them, a limit on the balls it saves, and a block that stops it early. |
| Start it on shots, a timer or a game event (ball start, skill shot, multiball...) | Yes. Events vary by game. |
| Start it on a flipper, Action or Start button: a press, a release, a hold of 1 s or 3 s, or a flipper + Action combo | Yes, every title (no Action button on The Beatles, Iron Maiden, Jurassic Park The Pin, Star Wars ELG). [The cabinet buttons as shots](MODE_SDK.md#the-cabinet-buttons-as-shots-pad-1403) |
| Start it after another of my modes | Yes, with "Only after" |
| Start it when the player picks one of the game's battles | Godzilla: yes, in that battle's place. [Example 1](#1-add-mothra-to-godzillas-battle-selection) |
| Start it when the player beats one of the game's battles | No. No game reports a win. |
| Start it as one of the game's challenges (a Player Challenge game, one ball, picked as the game starts or set by Default Game Mode) | James Bond 007 LE / Pro 1.06 (Chaos at Crab Key, Ahoy Mr. Bond, Goldfinger's Jackpot, Duel on the Disco Volante, Her Majesty's Secret Service) and Stranger Things 1.13 / LE 1.12 / LE 1.13 (Demogorgon, Send It Back, Light the Fire, Final Showdown): yes, in that challenge's place, at the first ball. Mode > Starts on > a challenge game of, or the block When the player picks the challenge. A quick way to play a mode that is hard to reach. On James Bond the start menu also shows the mode's name, and a mode can be a new challenge of its own after the game's five (room for 2). A challenge game a mode played keeps the mode's own high score, entered under its name. The attract mode shows that champion after the game's own challenge champions. Other games' challenges are not a list a mode can join |
| Run two of mine at once | Yes, as layers. A mode runs one at a time unless you set it to run over your other modes (Mode > With my other modes, in Blocks and the form): then it starts while another of yours runs and sits on top of it - the whole game at the bottom, the modes stacking on it, a multiball or wizard over those. Up to 8 layers at once, the higher priority on top. A layer can live inside one of your modes (it starts only while that one runs and ends with it), make the ones under it wait (their clocks stop) and keep the shots to itself. The top one's screen and HUD show; a light it holds stays its while one under it lights the same insert, which gets it back after. A layer never takes over the game's modes being held off or the backdrop: those stay the bottom one's |
| Make my own game: switch Stern's rules off and have mine be the whole game | Yes, on every Spike 2 game (tested in the emulator on 52 of the 53 newest builds; Dungeons & Dragons LE could not be tested there). Also on the newest version of every Spike 3 title, each tested in the emulator. There the game's own light shows and award screens still play. Mode > The game's own modes > *are off: this is the whole game* (or the same choice in Blocks). It starts with every game, lasts every ball and every player (each keeps their own count), and ends with the game. While a ball is in play none of Stern's rules does anything: no points, calls, award screens, light shows, modes, multiballs or ball saves of the game's, so every point scored in play is yours. The game still runs the balls, the trough, ball search, tilt and the high scores, and its own end-of-ball bonus (on some games it counts every switch hit, so it adds points of the game's). A ball that lands in a lock stays there until your mode lets it go (Blocks: *The ... lets its balls go*) or the game's ball search frees it; a scoop kicks it out at once unless your mode holds it. A few of the game's light shows and award screens still play, where its own code needs them. On older versions more of them still play, and its features may still count your shots quietly. Your own modes run inside it as layers (Run two of mine at once, above) |
| Take points away | Form modes only (a minus number under Points per shot) |
| Give it sounds of its own | Yes, up to 16. Each rides on a game sound that never plays; the card has a fixed number of those (21 on Godzilla), shared by every mode on it. |
| Make a video mode: a small game on the screen, played with the flipper buttons and Action while the ball waits | Yes, on the newest version of every Spike 2 title (all 53 played one inside a real game in the emulator, frame for frame with the app's player). On The Beatles, Iron Maiden, Jurassic Park The Pin and Star Wars ELG, which have no Action button, Start plays its part. Not on an older version the app has not found how to keep the ball, the flippers and the buttons from the game on (the Modes tab says so on the video mode's row, and Write and Try it refuse it there), and on Spike 3 as [Video modes](#video-modes) below says |

### The game's modes

| I want to... | Answer |
|---|---|
| Change a timer or an award | Usually. [Example 3](#3-make-ebirah-30-seconds-and-pay-more) |
| Change which shots it needs | A few modes, Godzilla only |
| Rewrite how it plays | No. Build your own instead. [Example 4](#4-rework-gigans-battle-into-a-three-phase-boss-fight) |
| Rename it | Yes, on the Text tab |
| Give it different music | Not for one mode. A swap on the Audio tab changes it everywhere. |
| Add a monster to Godzilla's battle selection | No, but you can take over a slot. [Example 1](#1-add-mothra-to-godzillas-battle-selection) |
| Keep them from starting while mine runs | Yes, and that's the usual: while yours runs, nothing of the game's starts or counts. [Example 5](#5-running-alongside-the-games-modes) |
| Switch them all off for the whole game | Yes: a mode set to be the whole game (above, "Make my own game") |
| Make their screens wait for mine | No. [Why](#why-your-mode-always-gives-way) |
| Change progression (Godzilla's cities, tier 2 battles, King of the Monsters, wizard modes) | No |

### Video modes

A video mode is a small game on the screen, played with the flipper buttons and Action while the ball waits: made and
played on the Video modes tab, the same game on every machine below (one engine, so what you play in the app is what
the machine plays). New mode > Video mode starts one from a starter: a boat chase with a boss, a thrust flight, a
rhythm and button-sequence fight, a shooting gallery, or holding both sides against wolves, each whole and playable, with placeholder art, music, sounds and clips to swap for
your own.

| Platform | Plays a video mode? |
|---|---|
| Stern Spike 2 | Yes, on the newest version of every title (all 53 newest builds played one inside a real game in the emulator, frame for frame with the app's player). It starts as your mode says (a blocks mode's Play video mode step, a shot, Start mode now) and pays into the pinball game: points, add-a-balls, an extra ball, a lit jackpot, a multiplier. The operator's VIDEO MODES row in the service menu sets it Off, Short, Normal or Long. Older versions: no, update the game. |
| Stern Spike 3 | Yes, on Star Wars ELG 1.10 (played inside a real game in the emulator, frame for frame with the app's player), Star Wars 2025 LE 0.96 and 0.98 and Pro 0.84 and 0.98, The Walking Dead Remastered LE 0.92, Pokémon LE 0.82 and 0.87, Pokémon Pro 0.87 and Fallout LE 0.82 and 0.83 (the ball held and the buttons handed over, proven in the emulator). Not yet on Transformers LE 0.96. |
| Stern Spike 1 (dot-matrix) | Yes, on all seven titles (Game of Thrones LE, KISS LE, WWE LE, Ghostbusters LE, Whoa Nellie, can crusher, Primus), as dots on the DMD. Both flipper buttons held as the ball comes to the shooter lane start it (the auto-plunger is held back while it plays; on the one-ball titles the ball simply waits in the lane), the flippers are off, and a play the engine ends itself pays into the player's score. Played in a real game in the emulator, every title. |
| Jersey Jack | Yes, on Guns N' Roses (and LE), The Wizard of Oz, Willy Wonka, The Godfather, Dialed In, Elton John, The Hobbit, Pirates of the Caribbean and Toy Story 4, from the JJP Modes page: the ball held at a VUK, scoop or saucer while it plays. Proven in the emulator on Willy Wonka; the others are read from their game programs. Not on Harry Potter, Avatar or Sonic. |
| Spooky | Yes, on Scooby-Doo, Beetlejuice, Evil Dead, The Texas Chainsaw Massacre, Halloween, Ultraman, Rick and Morty and Looney Tunes, from the Spooky Modes page, each proven in the emulator. Not on Alice Cooper's Nightmare Castle (its screen is a separate program) or the pinHeck titles (Jetsons, Domino's, Rob Zombie: a dot-matrix display of their own). |
| Chicago Gaming remakes | Medieval Madness: yes, as colored dots on its dot-matrix display, in place of the game's own video mode (lit by spelling F-I-R-E, started in the left popper). Attack From Mars, Monster Bash and Cactus Canyon: yes, as colored dots too. They have no video mode of their own to replace, so every third ball a player puts in the left popper (Attack From Mars), the right popper (Monster Bash) or the saloon popper (Cactus Canyon) starts one; the game pauses with the ball held and the play's score is added to the player's. Each proven in a real game in the emulator. |
| American Pinball | Yes, on Houdini, Oktoberfest, Legends of Valhalla, and the apiav titles Barry-O's BBQ, Hot Wheels and Galactic Tank Force. Both flipper buttons held with the ball in the shooter lane start it; the flippers and the launch are held off while it plays (Houdini has no Action button: its Start is Action), and a play the engine ends itself pays into the player's score. Played in a real game in the emulator. |
| Barrels of Fun | Yes, on Labyrinth, Dune and Winchester. The same start, the ball held in the shooter lane and the flippers off while it plays; its score is its own (a BoF game has no door to the game's score). Played in a real game in the emulator. |
| Dutch Pinball | Yes, on The Big Lebowski. The same start, the flippers and the launch held off while it plays; a play the engine ends itself pays into the player's score. Played in a real game in the emulator. |
| Pinball Brothers | Yes, on Alien, ABBA, Queen and Predator. The same start (on Queen, whose flippers launch the ball, only from the app for now), the ball held in the shooter lane and every coil off while it plays; a finished play pays into the player's score (Alien 4.1.1, 4.1.2 and 4.0, and Predator). Played in a real game in the emulator. Not on Alice's Adventures in Wonderland: nothing the app writes reaches its program. |
| Multimorphic | No. |

### The machine

| I want to... | Answer |
|---|---|
| Hold the ball on Godzilla's magnet | Godzilla 1.16: up to 5 s when the Godzilla target is hit. [Limits](#why-your-mode-always-gives-way) |
| Hold a ball in the scoop | Godzilla 1.16: up to 10 s, then the game kicks it out as usual |
| Hold the Mechagodzilla magnet or the bridge | Godzilla Premium/LE 1.16: up to 5 s, as it starts or on a shot |
| Turn the shield targets toward the player | Godzilla Premium/LE 1.16: while the mode runs, then back where they were. Only while the game's modes can't start. Tested in the emulator so far |
| Play one of the game's own light shows as it starts or ends | Godzilla Premium/LE 1.16: ten shows by name (flashy, subdued, accent), a few seconds each; none as the ball drains. Every build marked *light shows* in "Which games" below: up to twelve of its own, found by playing every show process of the game's in the emulator and named from what it lit; a Pro offers its LE's by the same names where they are the same show (Godzilla Pro has eight of the Premium/LE's). On Spike 3, a mode picks any of the game's shows by its number, except the few that stop the game when played on their own. Tested in the emulator so far |
| Start the game's own mini-wizard from a film (or any start) | James Bond 007 LE / Pro 1.06: Chaos at Crab Key, Ahoy Mr. Bond, Goldfinger's Jackpot, Duel on the Disco Volante - lit for the Right ramp (the only one lit until it starts), or started at once or the moment the game would start one; the game's own lighting no longer lights one a mode hands out. The other games marked *mini-wizards* below (their own, by name: Godzilla's Monster Zero, King Kong's Crash the Gate, ...): started at once, or the moment none of the game's own modes is in the way, that ball; lit for the start shot only where the game lights it through a mode of its own (Star Wars' Lightsaber Duel, TMNT's Team-Up); Rush's Cygnus X-1 Books, when the ball is not in the Time Machine, wait for it to drain before their intro plays; Aerosmith's Medley Tour and Guardians' Cherry Bomb Multiball start only while none of the game's own songs or modes runs (the game's rule), so they wait for one to end or the next ball's launch; the game's own rules still start them too. One handed over never starts while another of the game's own mini-wizards runs. The Munsters, Star Wars Home and Bond 60th have none of their own. The game's own mode runs, nothing of yours |
| Move the building | Godzilla Premium/LE 1.16: to one of the game's own floors (floor 3 is the furthest it ever goes), as the mode starts or on a shot, and back where it was when the mode ends. Only while the game's modes can't start. A ball hitting the building has the game move it back itself. Tested in the emulator so far |
| Shake the cabinet | Every build marked *shaker* in "Which games" below, with a shaker fitted (an optional kit on most models, fitted on many LEs): as the mode starts, on a shot or as it ends - a shake of its own, at a strength the game itself uses and never longer than its own longest (Godzilla: up to 1 s hard, 5 s soft; most others one strength, 1 to 2 s), or one of the game's (Godzilla's jackpot shake, its multiball start; another game's short, medium or long shake). Tested in the emulator so far |
| Count toward an online co-op campaign | Every build the score feed works on (every Spike 2 build with its game's end known, and Spike 3): as the mode starts, on a shot, when it is won or as it ends, n added to one of the game's online counts - up to 4 lines a mode, 8 names a game; sent with the game's report to the campaign's server (PAD-1479) |
| Switch the flippers off and back on | In a mode that is the whole game (above, "Make my own game"), on every build: through the game's own switch for them, the flippers alone, for the rest of the ball at most; back on by itself when the mode ends and at the next ball. Never back on after a tilt. Tested in the emulator on all 53 newest builds |
| Spin the disc in the playfield, with or without its magnet | The Beatles and Teenage Mutant Ninja Turtles, the only games with a motor under a disc: the disc alone, its magnet alone or both, steady or in pulses; clockwise or counterclockwise on the Turtles Premium/LE. At most 30 s of turning before an equal rest, at one speed. While the game turns the disc itself, a mode's turn waits. The magnet holds 5 s at most, or longer in pulses. Off by itself when the mode or the ball ends, on a tilt and at the end of the game, and never against the operator's setting that switches it off. Tested in the emulator, where the commands are seen and the ball is not |
| Make the pop bumpers kick softer or harder | Every newest build of a game that has pop bumpers (Dungeons & Dragons, Foo Fighters and King Kong have none; ten older Spike 2 builds cannot): all of them or one by name, from 25 to 150 % of the machine's own strength, through the game's own table and the same way the operator's pop bumper power goes. What changes is how long the coil is on (8 to 48 ms; 32 is every game's default). Back to normal by itself when the mode or the ball ends, on a tilt and at the end of the game. Tested in the emulator, where the pulse time is seen and the force is not |
| Make the slingshots kick softer or harder | Every newest build of every Spike 2 and Spike 3 game (ten older Spike 2 builds cannot): all of them or one by name, from 25 to 150 % of the machine's own strength, the same way the operator's slingshot power goes. What changes is how long the coil is on (8 to 64 ms). Back to normal by itself when the mode or the ball ends, on a tilt and at the end of the game. Tested in the emulator, where the pulse time is seen and the force is not |
| Hold balls in a lock, scoop or eject of the game's, and let them go | In a mode that is the whole game, on every build that has them (by the game's own name for each: Turtles' Upper Lock, Godzilla's Scoop...): the game's own call for it, so they are kicked out at the game's power with its retries. Not the trough or the auto plunger. Tested in the emulator |
| Move a toy of the game's | In a mode that is the whole game, where the app knows the toy's own commands: Uncanny X-Men LE's Sentinel head, up or down, by the game's own command for each (its motor, its switches). Tested in the emulator |
| Switch the kickbacks on or off | In a mode that is the whole game, on Guardians of the Galaxy (the only newest build with kickbacks of the framework's): through the game's own switch for them, each back as the game had it when the mode ends. Tested in the emulator |
| Raise a post or move a toy of the game's, or fire its kicking toy | In a mode that is the whole game, where the app knows the device: Uncanny X-Men LE and Pro 0.98's Cerebro post and Sentinel jaw (the LE also its Sentinel hand ramp and finger), held up to the game's own longest, and the Sentinel's kicking target fired once at a time - each the game's own command at the operator's settings. Tested in the emulator |
| Fire a flipper, slingshot, pop bumper (only its strength can be set, above), kickback, lock, the trough or any other coil of the game's | No |
| Use a switch you added (wired to a node board input the game has no switch on) | Yes, as a shot of its own: Blocks' When a spare switch closes, or pm_spare_shot. Only an input nothing of the game's uses; anything else is refused. On the builds tested in the emulator |
| Fire a coil, flasher or toy you added (wired to a driver output the game never fires) | Yes, one command at a time: Blocks' Drive a spare output, or pm_spare_drive. 48 V into wiring PAD has never seen, so the limits cannot be raised: only while the mode runs in a game, a pulse of at most 1 s, 5 s a command, on at most half of any 10 s, off when the mode, the ball or the game ends. An output the game uses is refused. On the builds tested in the emulator |
| Add a switch or a shot of the game's | No. A mode sees the shots the game reports, and the spare switches you add. |
| Change settings, audits or high scores from a mode | No. Settings are on the Defaults tab. |
| Send scores to Insider Connected | Not from a mode. From the moment a mode starts, the rest of that game sends no scores and earns no Insider achievements. Standard games are sent as usual. |
| Write modes from a Mac, or straight to an SD card | No. Write an image file on Windows or Linux. |
| Make modes for another platform or maker | Stern Spike 2: everything on this page. Stern Spike 3: the builds marked *(Spike 3)* in [Which games](#which-games). Jersey Jack and Spooky: modes of their own on those games' Modes pages, video modes included (below). Chicago Gaming's remakes: a video mode on all four ([Video modes](#video-modes)). Spike 1 and the other makers: video modes (the next row); their other modes not yet. |
| Play a video mode on a game of a maker with no mode runtime of its own | Barrels of Fun (Labyrinth, Dune, Winchester): yes. Started by holding both flipper buttons with the ball in the shooter lane, which holds the ball; the flippers are off while it plays; its score is its own (a BoF game has no door to the game's score). Played in a game in the emulator. Pinball Brothers (Alien, ABBA, Queen): yes. The same start (on Queen, whose flippers launch the ball, only from the app for now), the ball held in the shooter lane and every coil off while it plays; a play the engine ends itself pays into the player's score (Alien 4.1.1, 4.1.2 and 4.0; a stripped program only when the mode was made from that very program). Played in a game in the emulator. Dutch Pinball's The Big Lebowski: yes. The same start (both flipper buttons held with the ball in the shooter lane, in a game), the flippers off and the launch held off while it plays; a play the engine ends itself pays into the player's score. Played in a game in the emulator. American Pinball (Houdini, Oktoberfest, Legends of Valhalla, and the apiav titles Barry-O's BBQ, Hot Wheels and Galactic Tank Force, whose picture apiav draws): yes. The same start, the flippers off and the launch held off while it plays (Houdini has no Action button: its Start is Action); a play the engine ends itself pays into the player's score. Played in a game in the emulator. Spike 1 (Game of Thrones LE, KISS LE, WWE LE, Ghostbusters LE, Whoa Nellie, can crusher, Primus): yes, as dots on its DMD. Both flipper buttons held as the ball comes to the shooter lane start it (the game's auto-plunger is held back while it plays), the flippers are off, and a play the engine ends itself pays into the player's score. On Whoa Nellie, can crusher and Primus (one ball, no auto-plunger) the ball simply waits in the lane. Played in a game in the emulator, every title. Pinball Brothers' Predator: yes, the same start, the flippers and auto-launcher off while it plays, a finished play paid into the player's score; played in a game in the emulator. Alice's Adventures in Wonderland: no, nothing the app writes reaches its program. Multimorphic: no. (docs/plans/video_mode_other_makers.md) |

## Examples

### 1. "Add Mothra to Godzilla's battle selection"

**No.** The screen has seven slots: Ebirah, Titanosaurus, Gigan, Megalon, King Ghidorah, Megalon & Gigan, King Ghidorah & Gigan. Seven is baked into the game's code in more than a dozen places, and the artwork has exactly seven pictures.

**You can take over a slot instead.** On the Mode page, set *Starts on* to *the player picking* Ebirah on the battle selection screen, and:

- picking Ebirah starts your mode, 3 seconds later so the screen has closed. Ebirah's battle never runs.
- the ramps stay dark until your mode ends, as in a real battle.
- it counts toward the player's city, as the battle would.
- the old callout is silenced.
- the slot can show your picture and name: change them on the Scenes tab (Kaiju Battle Select), like any other screen.

The catches:

- One mode per slot, and a slot the game shows as locked can't be picked until the player opens it.
- The slot still shows Ebirah's 0/4 and never says Completed. Anything unlocked by finishing Ebirah may stay locked.
- King of the Monsters still runs the real Ebirah.
- A drain ends your mode. The game would have resumed its battle.
- The operator menu, audits and champion still say Ebirah. Rename them on the Text tab.
- Godzilla only (Pro and Premium/LE). Tested in the emulator so far.

### 2. "A Mothra mode of my own"

*Three left ramps start it, it runs 45 seconds, orbits pay 2,000,000, it has a title card and its own music, and the orbit inserts blink.*

**Yes, all of it.** That's what the tab is for. Start from an example, the form, or blocks when the form runs out.

| | What a mode of yours can do |
|---|---|
| Start | a shot made N times, several shots in one ball (any order or in order), after another mode, a game event, a battle picked on Godzilla's selection screen, a challenge game (Bond, Stranger Things), a block |
| Score | any shot, with variables, conditions and timers for hurry-ups, combos, boss health or phases |
| End | its clock, chosen shots, a block, a drain if ticked; always at game over or the next player |
| Show | its own screen (a panel or your picture), full-screen clips, a countdown. On Godzilla, a HUD and clips behind the score; on James Bond LE, a clip that loops in the TV and comes back after the others, its name and clock in the game's own bar under the TV, and its words alone over the video. On Spike 3, the app places the screen itself and draws it over the game's display, with its meters, fades and menus. |
| Sound | its own sounds and callouts, and its own music in place of the game's |
| Light | its scoring shots' inserts (solid, blink, pulse, chase, a blink that speeds up) and light shows |
| Multiball | 2 to 6 balls, with a ball save |

It can't leave anything changed after it ends, or touch the hardware beyond lights and sound.

### 3. "Make Ebirah 30 seconds and pay more"

**Yes.** Pick Ebirah under the game's own modes in the list and type new numbers. That works for any timer or award the game stores as a single number. Rows the app can't change say why:

- **Computed in play**, like a base times a multiplier.
- **Shared** with other modes. Change it for one and it changes for all.
- **An operator setting.** It's also on the Defaults tab, and a machine that already stored a value keeps it until a factory reset.

Shots: on Godzilla you can change the tank attack's path, Ebirah's spinner counts, and let another shot "count as" one of the mode's. On other games the shots are fixed.

Screens: many of the game's modes share one start screen, so one can't get its own.

### 4. "Rework Gigan's battle into a three-phase boss fight"

**Not by editing Gigan.** Its logic is Stern's code. Instead:

1. Build the fight as your own mode. Blocks handle phases, health, timers, a HUD and music.
2. Set the game's modes to "cannot start" and tick the battles.
3. On Godzilla, take Gigan's slot ([Example 1](#1-add-mothra-to-godzillas-battle-selection)) so picking Gigan starts yours.
4. Rename what's left on the Text tab.

For C programmers: a C mode can replace what a shot does inside Ebirah's battle (Godzilla Pro 1.15 and Premium/LE 1.16), but the battle's own screen text still describes the old shots.

### 5. Running alongside the game's modes

Each mode picks one:

| Setting | While yours runs |
|---|---|
| cannot start (the usual) | Yours runs alone. None of the game's modes starts, and none of its features (on Godzilla: the Destruction Jackpot, the building locks, the bridge, the cities, the Powerup...) sees a shot, so nothing of theirs lights, locks, counts or awards, and no multiball of theirs can be lit. Tick a feature to keep it counting. |
| may start (this one carries on) | Both run. Your words step aside while theirs are on screen. |
| may start, and end this one | Yours starts only when none of theirs is running, and one of theirs starting ends yours. |

The catches:

- **A multiball of the game's is never stopped once it starts.** Balls may be sitting in a lock or on a magnet. With "cannot start" none can be lit or locked while yours runs, so it doesn't happen. If one was already on its way (a lock lit before yours began, a ball save), theirs starts and yours ends.
- **One screen, one voice.** A clip of yours and one of the game's on the same shot replace each other. Your full-screen clips start half a second late so the game's doesn't win.
- Some games can't tell which of their modes are running. There the option is grayed out, or your mode just gives way.
- On some games a held-off start uses up whatever lit it.

## Why your mode always gives way

Modes used to be able to hold the screen so the game's lesser displays waited. On a real Godzilla Premium that held up the Magna-Grab screen, and the game keeps the ball on the magnet until that screen plays. The magnet stayed on until the machine was switched off.

So a mode never makes the game wait for anything now. The Display priority setting is still there for older modes, but it doesn't hold anything back. Same thinking behind the other hard limits: multiballs always win, and a mode ends cleanly whenever the game moves on.

The few mechanisms a mode may hold (Godzilla's magnet and scoop, and on a Premium/LE the Mechagodzilla magnet and the bridge) give way the same way, and a mode can't raise their limits:

- One hold at a time per mechanism, up to 5 s (the scoop 10 s), then at least 3 s of rest, and no more than 6 a minute.
- At the game's own power: the same pulse and hold it uses itself.
- Never while the game is using it or the operator has switched it off. If the game wants it in the middle of a hold, yours lets go at once.
- Let go when the mode ends, the ball drains, the player tilts or the game ends.
- The scoop's kick-out is always the game's own.
- The shield platform turns at most once every 1.5 s and 12 times a minute, never while one of the game's own modes or multiballs runs. It stays toward the player only while the game's own Mechagodzilla Shield feature isn't counting, because that feature turns it back. It turns back where it was when the mode ends, the ball drains, the player tilts or the game ends.

- The shaker shakes only the way the game itself shakes it, so the operator's Shaker Motor setting always applies (off means nothing). One shake at a time - a longer one takes over, a shorter one is skipped, as in the game - never over one of the game's own, never longer than the game's own longest at that strength, at most 30 s of the motor running a minute, the game's own shakes counted too (counted as it runs). It runs out when the mode ends, and stops when the ball drains, the player tilts or the game ends.

All of it was tested on a real Godzilla Premium, except the shield and the shaker, so far tested only in the emulator.

## Which games

Every build below has played modes in the emulator, and Godzilla Premium/LE 1.16 has run them on a real machine. Shots, scoring, timers, multiball and holding off the game's modes work on all of them; the columns are what differs.

| Game | Screen, clip, sounds | Countdown | Ball save | Lights | Also |
|---|---|---|---|---|---|
| AC/DC Remastered 0.87 (Spike 3) | ✓ | ✓ | ✓ | shots | mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes, waits for multiballs only |
| Aerosmith 1.16 | ✓ | no | ✓ | shots | buttons, scoop, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Aerosmith LE 1.15 | ✓ | no | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Aerosmith LE 1.16 | ✓ | no | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Avengers: Infinity Quest LE 1.09 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Avengers: Infinity Quest LE 1.10 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes |
| Avengers: Infinity Quest LE 1.12 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Avengers: Infinity Quest Pro 1.10 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes |
| Avengers: Infinity Quest Pro 1.12 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Batman 66 1.13 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Batman 66 1.14 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Deadpool LE 1.14 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Deadpool LE 1.16 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Deadpool Pro 1.16 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Dungeons & Dragons LE 1.00 | ✓ | ✓ | ✓ | all | buttons, light shows, starts on game modes completed |
| Dungeons & Dragons LE 1.10 | ✓ | ✓ | ✓ | shots | buttons, magnet, scoop, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes |
| Dungeons & Dragons LE 1.11 | ✓ | ✓ | ✓ | all | buttons, magnet, scoop, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Dungeons & Dragons Pro 1.10 | ✓ | ✓ | ✓ | shots | buttons, magnet, scoop, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes |
| Dungeons & Dragons Pro 1.11 | ✓ | ✓ | ✓ | all | buttons, magnet, scoop, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Elvira 1.13 | ✓ | no | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Fallout LE 0.82 (Spike 3) | no | no | ✓ | no | challenges, video modes, never waits |
| Fallout LE 0.83 (Spike 3) | ✓ | ✓ | ✓ | shots | mechanisms, shaker, light shows, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes, waits for multiballs only |
| Foo Fighters LE 1.04 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes |
| Foo Fighters LE 1.05 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Foo Fighters Pro 1.04 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes |
| Foo Fighters Pro 1.05 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Godzilla Premium/LE 1.16 | ✓ | ✓ | ✓ | shots | HUD, buttons, magnet, scoop, mechanisms, shield, building, shaker, light shows, mini-wizards, battle slot, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Godzilla Premium/LE 1.17 | ✓ | ✓ | ✓ | shots | HUD, buttons, magnet, scoop, mechanisms, shield, building, shaker, light shows, mini-wizards, battle slot, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Godzilla Pro 1.15 | ✓ | ✓ | ✓ | shots | HUD, buttons, magnet, scoop, light shows, battle slot, challenges, game mode places, starts on game modes completed |
| Godzilla Pro 1.16 | ✓ | ✓ | ✓ | shots | HUD, buttons, magnet, scoop, shaker, light shows, mini-wizards, battle slot, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Godzilla Pro 1.17 | ✓ | ✓ | ✓ | shots | HUD, buttons, magnet, scoop, shaker, light shows, mini-wizards, battle slot, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Guardians of the Galaxy 1.15 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Guardians of the Galaxy LE 1.14 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Guardians of the Galaxy LE 1.15 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Iron Maiden LE 1.16 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Iron Maiden LE 1.18 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Iron Maiden Pro 1.18 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| James Bond 007 LE 1.06 | ✓ | ✓ | ✓ | shots | buttons, magnet, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| James Bond 007 Pro 1.06 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| James Bond 60th LE 1.11 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, light shows, game mode places, intros and outros for game modes, video modes |
| Jaws LE 1.02 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Jaws Pro 1.02 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| John Wick LE 1.01 | ✓ | no | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| John Wick LE 1.02 | ✓ | no | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| John Wick Pro 1.02 | ✓ | no | ✓ | shots | buttons, scoop, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Jurassic Park LE 1.16 | ✓ | ✓ | ✓ | shots | buttons, magnet, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Jurassic Park Pin 1.05 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Jurassic Park Pro 1.16 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| King Kong LE 0.97 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes |
| King Kong LE 1.00 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes |
| King Kong LE 1.01 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| King Kong Pro 0.97 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes |
| King Kong Pro 1.01 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Led Zeppelin LE 1.22 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Led Zeppelin Pro 1.22 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Metallica Remastered 1.03 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Metallica Remastered 1.04 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes |
| Metallica Remastered 1.05 | ✓ | ✓ | ✓ | all | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Pokemon LE 0.82 (Spike 3) | no | no | ✓ | no | challenges, video modes, never waits |
| Pokemon LE 0.87 (Spike 3) | no | no | ✓ | no | light shows, challenges, video modes, never waits |
| Pokemon LE 0.88 (Spike 3) | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes, waits for multiballs only |
| Pokemon Pro 0.87 (Spike 3) | no | no | ✓ | no | challenges, video modes, never waits |
| Pokemon Pro 0.88 (Spike 3) | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes, waits for multiballs only |
| Rush LE 1.18 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Rush LE 1.19 | ✓ | ✓ | ✓ | shots | buttons, magnet, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Rush Pro 1.19 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Star Wars 2025 LE 0.96 (Spike 3) | no | no | ✓ | no | challenges, video modes, never waits |
| Star Wars 2025 LE 0.98 (Spike 3) | ✓ | ✓ | ✓ | shots | shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes, waits for multiballs only |
| Star Wars 2025 Pro 0.84 (Spike 3) | no | no | ✓ | no | challenges, video modes, waits for multiballs only |
| Star Wars 2025 Pro 0.98 (Spike 3) | ✓ | ✓ | ✓ | shots | shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes, waits for multiballs only |
| Star Wars ELG 1.10 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, light shows, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Star Wars ELG 1.10 (Spike 3) | ✓ | ✓ | ✓ | shots | mechanisms, light shows, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Star Wars LE 1.30 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Star Wars LE 1.31 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Star Wars Pro 1.31 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Stranger Things 1.13 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Stranger Things LE 1.12 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Stranger Things LE 1.13 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Sword of Rage LE 1.18 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| Sword of Rage LE 1.19 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Sword of Rage Pro 1.19 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| TMNT LE 1.59 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| TMNT Pro 1.58 | no | no | ✓ | no | buttons, light shows, challenges, game mode places, starts on game modes completed, never waits |
| TMNT Pro 1.59 | ✓ | ✓ | ✓ | shots | buttons, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| The Beatles 1.29 | ✓ | ✓ | ✓ | shots | buttons, magnet, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes, waits for multiballs only |
| The Mandalorian LE 1.44 | ✓ | ✓ | ✓ | all | buttons, light shows, challenges, game mode places, starts on game modes completed |
| The Mandalorian LE 1.45 | ✓ | ✓ | ✓ | shots | buttons, magnet, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| The Mandalorian Pro 1.45 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| The Munsters LE 1.28 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| The Munsters Pro 1.28 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Transformers LE 0.96 (Spike 3) | no | no | ✓ | no | challenges, never waits |
| Transformers LE 1.00 (Spike 3) | ✓ | ✓ | no | shots | mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, waits for multiballs only |
| Uncanny X-Men LE 0.98 | ✓ | ✓ | ✓ | shots | buttons, magnet, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Uncanny X-Men Pro 0.98 | ✓ | ✓ | ✓ | shots | buttons, magnet, mechanisms, shaker, light shows, mini-wizards, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Venom LE 1.07 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Venom Pro 1.07 | ✓ | ✓ | ✓ | shots | buttons, scoop, mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes |
| Walking Dead Remastered LE 0.92 (Spike 3) | no | no | ✓ | no | challenges, video modes, never waits |
| Walking Dead Remastered LE 0.95 (Spike 3) | ✓ | ✓ | ✓ | shots | mechanisms, shaker, light shows, mini-wizards, challenges, game mode places, starts on game modes completed, intros and outros for game modes, video modes, waits for multiballs only |

- **Countdown no:** the game's voice never says a number on its own.
- **When time is up:** the voice of The Beatles, Deadpool, Elvira, John Wick, Jurassic Park Pin, Led Zeppelin, Star Wars (LE, Pro and ELG), TMNT and Uncanny X-Men has no line saying the time is up, so the game's own call cannot end a mode there; a sound of your own can. The Beatles and Deadpool play every piece of their music themselves, so a mode cannot have music of its own there.
- **No magnet:** Aerosmith, Avengers, Batman 66, Foo Fighters LE, King Kong, Led Zeppelin LE, The Munsters and Rush Pro use their magnet themselves at the shot it sits at, so a mode's hold there would always give way to the game's; Guardians of the Galaxy and TMNT use theirs only inside a feature of their own, and Sword of Rage's is the player's magna-save. Metallica Remastered has no magnet that catches the ball.
- **Lights:** *shots* lights just the scoring shots' inserts; *all* holds every insert in the mode's colour.
- **HUD:** counters, a timer and a gauge at the screen's edges, like Godzilla's own battles.
- **Buttons:** the flipper and Action buttons count as shots.
- **Magnet, scoop, mechanisms:** what a mode may hold for a moment: the magnet, a ball in the scoop, the Mechagodzilla magnet and the bridge.
- **Shield:** a mode may turn the shield targets toward the player while it runs.
- **Building:** a mode may move the building to one of the game's own floors.
- **Shaker:** a mode may shake the cabinet (when the machine has a shaker fitted).
- **Battle slot:** a mode may take one of the game's battles' places on its selection screen.
- **Game mode places:** a mode may run in the place of one of the game's own modes, and the game counts it as that mode: its starts, its completions and what the game gives for them. A challenge that is one of the game's modes counts the same way.
- **Starts on game modes completed:** a mode may start once the player has completed a number of the game's own modes in one game (you tick which ones count), like a mini-wizard after four of them or a bigger wizard after all of them.
- **Video modes:** a video mode (the Video modes tab) plays here, inside a game, on the flipper buttons and Action (Start where the cabinet has no Action button). Proven in the emulator on every title's newest version; on an older version without it the Modes tab says why, and Write and Try it refuse it there.
- **Never waits:** a mode can't be set to wait for the game's modes.
- **Not listed?** Pick the card anyway. The app works out its hooks; press Check this game (about two minutes) before trusting them.

## Sizes

| | Limit |
|---|---|
| Form modes | 64 per project (blocks and C modes not counted) |
| Running at once | 1 |
| Clock | up to 600 seconds (0 = no clock) |
| Blocks mode | 48 scripts, 600 blocks, nested at most 10 deep |
| Variables | 24 per mode, names up to 24 characters |
| Timers | 8 per mode, up to 600 seconds each |
| Numbers | whole numbers |
| Mode name | 40 characters |
| Screen words, log lines | 60 characters |
| HUD (Godzilla) | title, line or award 40 characters; 3 counters with 16-character labels; badge 12; gauge up to 12 pips |
| Light show | 10 steps |
| Multiball | 2 to 6 balls, ball save up to 60 seconds |
| Clips | form mode: one at the start, one at the end. Blocks or C: 32. Up to 30 seconds each, any common video format, silent. |
| Pictures | up to 1360 x 768 (bigger is scaled down) |
| Sounds | form mode: start, scoring shot, end and music. Blocks or C: 96. WAV only. |
| Form end sound | one per card, from the first mode that has one |
| Music | loops after 150 seconds |

## Before you flash a real machine

- Treat a card with modes as a test card and keep your stock image.
- A game one of your modes starts in sends no scores to Insider Connected and earns no Insider achievements. Standard games are sent as usual.
- Modes are built for one game version. After a Stern update, Write the card again: until then the modes don't run and the game plays stock.

## Asking for more

Hit a wall that isn't here, or think one shouldn't be? Post in the preview channel with the game and version, what you wanted, and what happened. Some of these noes can move as the app learns more of a game. The ones that come from Stern's compiled code are much harder to move.
