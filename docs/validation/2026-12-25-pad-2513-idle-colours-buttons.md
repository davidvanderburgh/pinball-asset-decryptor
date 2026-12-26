# PAD-2513: idle pause, insert colours and remote buttons on Spike 1, Chicago Gaming and Pedretti

One made-up form mode per game (25 s, two switches), started in a real game on each emulator, hidden and muted. The ball
is left alone for 10 s, a shot is made, then it is left alone again.

| game | idle pause | insert colours |
|---|---|---|
| Game of Thrones LE 1.37, KISS LE 1.41, Ghostbusters LE 1.17 (Spike 1) | paused after 6 s, back on the shot | `ff0000` leaves for the LED board as `ff0016`, as `core/accessibility.py` says; with the option off it stays |
| WWE LE 1.35 (Spike 1) | same; with the option off the panel's clock counts on | same on its five coloured arrows (boards 9 and 11); white stays white |
| Whoa Nellie 1.55, Can Crusher 1.01, Primus 1.03 (Spike 1) | same | no colour inserts |
| Medieval Madness 3.00, Cactus Canyon 1.1.3, Attack From Mars 1.00, Monster Bash 1.03 | same | no colour inserts |
| Tales of the Arabian Nights 0.992 | same | every colour on the lamp table changed as the app says, off = stock |

Some Ghostbusters boots sent every LED dark, with the option on and with it off. That was the emulator: the game took a gap
in the made-up mains wave for a power cut, and it sends all lamps as 0 during one. Watched live in the game's memory, the
flag was up in every boot checked. `s1patch.py` now makes the emulated game always read it as "no power cut", and the lamps
were lit in all three Ghostbusters boots after that. One early Game of Thrones boot was dark the same way; its cause was
not looked at then. Real machines are not touched by this patch.

Remote buttons: Enter, Plus, Minus and Back walked the service menu of Medieval Madness 3.00 and Cactus Canyon 1.1.3 with
the app's own commands; with the coin door shut they do nothing. A real Write of both installer images with the buttons on
reads back as on. Pulp Fiction is refused before anything is written. The emulator stands in for the board exchange, so the
order of the press against the board's own report was read from the program, not seen on a machine.
