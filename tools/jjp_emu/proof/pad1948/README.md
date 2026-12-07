# PAD-1948 proof: Godfather's Kiss the Ring, played inside Guns N' Roses 03.03

Godfather's own Sentinel key was away, and a JJP game runs only with its own key. The Guns N' Roses
key was at hand, so the mode was played inside that game: the same rules, clips, panes, music and
narrator lines, with Guns N' Roses' shots standing in for Godfather's (the pack's
`preview_GunsNRoses-v03.03.map`).

## Making the preview folder

    # 1. the pack, added to a mode folder from a Godfather extract (what the Modes tab's button does)
    PAD_JJP_MODES_DIR=<scratch> python -c "from pinball_decryptor.plugins.jjp import mode_packs as MP; \
        print(MP.add_pack('Godfather-v02.03', 'kiss_the_ring', r'<the Godfather extract>'))"
    # 2. that folder for Guns N' Roses
    python tools/jjp_emu/jjppreview.py --modes <scratch>/Godfather-v02.03 --only kiss_the_ring \
        --map tools/jjp_emu/modes/packs/Godfather-v02.03/kiss_the_ring/preview_GunsNRoses-v03.03.map \
        --port tools/jjp_emu/modes/ports/GunsNRoses-v03.03.json --extract <the Godfather extract> --out <preview>
    # 3. its code, and the runtime against the image's glibc (in Linux)
    python3 tools/jjp_emu/mkjjpmodes.py code --modes <preview>
    JJP_MODS_SO=/var/tmp/pad1948/jjpmodes.so bash tools/jjp_emu/buildmods.sh      # GnR mounted and jailed
    cp -r <preview> /var/tmp/pad1948/preview

## The runs (as root in Ubuntu, hidden and muted)

    bash run.sh                    # steps.txt: the attract challenge and the whole mode
    PAD_TEST_GAMEMODE=welcome_to_the_jungle_mode,its_so_easy_mode,nightrain_mode \
    PAD_TEST_SWITCH=switch_keyboard_insert_1,switch_keyboard_insert_2,switch_keyboard_insert_3 \
    PAD_TEST_END_SWITCH=switch_target_upf bash run.sh steps_board.txt      # the stained-glass window
    JJP_MODS_DIR=/var/tmp/pad1948/preview_music bash run.sh steps_music.txt # music = se_*

`steps.txt` (2026-12-06, every wait met): both flipper buttons held in attract open the menu over
JJP's ring clip; the right button picks KISS THE RING; coins and Start start the game with it. The
mode starts with its opening: the Don's office, the kiss on his hand, the ring, the four families'
crests one by one. Each family takes three shots (each paying more, MAKE 3 / 2 / 1 SHOTS counting
down), lights its Don (TAKE DOWN!), and falls to two hits behind its clip from the film; the screen
changes colour for the next family and the balls are asked back up to four. The fourth family down
lights the ring (SHOOT THE SCOOP). The scoop pays the mode's whole total again and plays the finale:
the kiss, the window, THE RING IS YOURS, TOTAL counting up to 941,000,000. The mode ends 12 s after
the kiss and its total screen stays 2.5 s more. The game's see-through clips (the crests, the shot
counts) are decoded by libvpx and keep their transparency. In this game a Tour mode starts off the
orbits past the hold, so the preview's map sets `game_modes = ignore`; the Godfather mode keeps the
default. The text is in this game's fonts; on Godfather it is in Godfather's.

`steps_board.txt` (every wait met): in a normal game three of the game's own modes are started by the
test hook; each lights its pane of the window, drawn over the game's screen at the place JJP's layout
notes give it. Started out of their place, this game's song modes end at once, so each board shows
straight away.

`steps_music.txt` (every wait met), with the preview's `music` line set to one of this game's own
sounds (`JJP_MODS_DIR=<that folder> bash run.sh steps_music.txt`): `music = se_*` plays the game's own
sound as the mode's music with no file of ours, which is how the Godfather mode plays
`se_BG_WizardMode_KissTheRing`.

To play it by hand, with its window and sound: `bash play.sh`.

To record it: `bash record.sh` plays `steps.txt` hidden and muted and leaves
`/var/tmp/pad1948/rec/kiss_the_ring.mp4` (103 s): the game's screen (ffmpeg on the hidden run's own X
screen), its sound (audio.sh's capture and `jjpaudiocap.py --wav`: written to a file, never played) and,
under the screen, a strip of the lamps and coils the mode's code drives (`JJP_MODS_TRACE_LAMPS=1` logs
each lamp's colour as it changes; the strip is drawn by `ktrvideo.py`). On the run of 2026-12-06 the
log had 3,096 lamp changes, 23 shaker pulses and 6 knocker pulses, every sound the code asked for was
found, and the flash-bulb topper was refused each time because this game drives its own. The video
shows JJP's art and plays its sound, so it is not kept here.

Shots land in `/var/tmp/pad1948` (the menu, then `s0` to `s14`: the opening to the screen after). They show JJP's
art, so none is kept here.
