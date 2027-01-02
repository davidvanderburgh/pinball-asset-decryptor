"""The green ? "Tips for this tab" window's text.

Every working-view tab carries a pile of behaviour that used to live only in
inline grey prose or hover tooltips.  This collects those tips per tab so a
user can pull up "everything worth knowing about this page" on demand
(``tabs/shell_extras.py`` ``tips``; the window is ``static/js``).

Content is deliberately static + manufacturer-agnostic (plugin-specific
behaviours say "where available"); if per-manufacturer help is ever needed,
grow ``HELP_CONTENT`` into a hook on ``Manufacturer`` like ``write_intro``.

A body is words in a light markdown, or a list of words and picture blocks
(``webui/tips_render.py`` says what each draws, PAD-386): bullets, steps and
a callout read faster than a paragraph, so new tips use them.
"""

import os

# (title, body) sections per notebook-tab name.  Keys match the tab captions
# exactly (the tab's key, as the ? window asks for it).
HELP_CONTENT = {
    "Select Card": [
        ("The whole job", [
            "A mod is four steps, one tab each.",
            {"flow": [
                {"icon": "sd", "title": "Pick", "text": "the card, here"},
                {"icon": "extract", "title": "Extract",
                 "text": "its files into a project folder"},
                {"icon": "edit", "title": "Replace", "text": "what you like"},
                {"icon": "write", "title": "Write",
                 "text": "a new card image, then flash it"}]},
        ]),
        ("Pick the card",
         "**Browse…** to a card image or update file, or drop the file from your "
         "desktop or a folder on the path or on **Browse…**. Or use **From SD card / "
         "SSD** (where available) to read a card in a reader; on Windows that needs "
         "Administrator.\n\n"
         "The app's **Browse…**, **Choose…** and **Add…** buttons take a dropped "
         "file or folder the same way (so does the path box beside one), and so does a row on the Images, Video and Audio "
         "tabs."),
        ("Is it the right card?",
         "For a Stern Spike 2 card, the page shows what the machine shows as it starts: "
         "the game's loading screen, or a multi-boot card's menu with the default game "
         "lit (a few seconds the first time; a card in a reader shows the first game's "
         "screen).\n\n"
         "**Card details**, under it, lists firmware, edition, games, asset counts and "
         "partitions; on a Stern card, **Official release** says whether it is Stern's own "
         "release or a changed one. **Copy** is for bug reports. Nothing on the card is changed."),
        ("A card for another project",
         "Pick a card while the open project was extracted from a different one (a James "
         "Bond card over a Godzilla project) and **New project** comes up, filled in for "
         "the card you picked: **Create** makes it a project of its own and switches to it; "
         "**Stay in** keeps the open project. Until you switch, the panel on the right says "
         "the project is another card's and keeps the button.\n\n"
         "A card that already has a project of its own opens that project instead."),
        ("What works without an extract",
         "| Tab | Straight from the card |\n"
         "|---|---|\n"
         "| Partitions, Compare, Emulate, Multi-boot | Yes |\n"
         "| Write | Yes on Stern, JJP and CGC (flash an existing image). Others need "
         "an extract. |\n"
         "| Replace tabs, Mod Pack | No. They need an extract. |\n\n"
         "Tabs that need an extract show a lock in the list on the left. They still "
         "open, under a banner saying what is missing."),
        ("Find anything",
         "Press **Ctrl+K** on any tab (**Cmd+K** on a Mac), or the magnifier at the top right, and type a few words. It "
         "lists the sounds, videos, pictures, lines of text, settings, tabs and menu actions that match. Press Enter to go "
         "to one.\n\n"
         "- The words can be in any order, and part of a word is enough.\n"
         "- A callout is found by what it says, once it has been transcribed."),
        ("When PAD stops responding",
         "Pick ⚙ > **Refresh**, or press **F5** or **Ctrl+R** (**Cmd+R** on a Mac). It loads the window again, on the "
         "same tab. Your project and your changes stay. An open dialog closes.\n\n"
         "- If PAD itself is busy or stuck, a box says so. **Keep waiting** leaves it to finish. **Restart PAD** closes it "
         "and opens it again, which stops a job that is running.\n"
         "- In the video mode editor **F5** plays the phase, so use **Ctrl+R** there.\n"
         "- If it keeps happening, send **Report a problem** after the Refresh. The log it sends says what PAD was stuck on."),
    ],
    "Extract": [
        ("What Extract does",
         "Extract copies the ticked kinds (**Audio**, **Video**, **Images**, **Text**) "
         "off the card picked on Select card into the **Project Folder**: the one folder "
         "the Replace, Write and Mod Pack tabs all work out of.\n\n"
         "- **Change** goes back to Select card.\n"
         "- The ticks and auto-name options are remembered per manufacturer."),
        ("Working while it runs",
         "The **Audio**, **Video**, **Images** and **Text** tabs open while Extract is still running. A file not ready yet shows as **Waiting…**, and you can already pick its replacement. Press **Play** on one to get its file next."
         "\n\n"
         "**Write** needs a finished Extract. After a canceled or failed one, run Extract again before building; an image built earlier can still be written."),
        ("Which game is this card?",
         "In **From SD card** mode, the line under the dropdown names the game on the "
         "card (and how many games a boot menu holds), read in place with nothing "
         "copied: plug cards in one by one to sort a stack. Needs Administrator on "
         "Windows; the line says when it's missing."),
        ("Detection",
         "The recognized game and firmware version show in the title bar.\n\n"
         "- **Not recognized** usually means the wrong kind of file, or a copy still "
         "in progress.\n"
         "- A file from another manufacturer gets a one-click switch."),
        ("Save card as image",
         "**Save card as image…** copies the whole card into one file as big as the "
         "card. Nothing on the card is changed. For Stern it is in **From SD card** "
         "mode, for Chicago Gaming in **From card** mode, and for Spooky beside the "
         "file box.\n\n"
         "- Back a stock card up before modding it.\n"
         "- Save a card before and after a change on the machine, then diff the two on "
         "the Compare tab."),
        ("Save machine logs",
         "**Save machine logs…** saves the logs a machine keeps on its SD card or SSD into "
         "one small zip. Nothing on the card or SSD is changed.\n\n"
         "- Use it when a machine freezes, restarts or won't start, and attach the zip to "
         "a problem report.\n"
         "- Switch the machine off, take the card or SSD out and plug it into this PC with a "
         "reader or a USB adapter.\n"
         "- **Where the button is:** on the **Select card** tab. Stern, Jersey Jack, Dutch "
         "Pinball and Chicago Gaming have it beside the drive list, once you pick **From SD "
         "card**, **From SSD** or **From card**. Pinball Brothers, Spooky, American Pinball, "
         "Barrels of Fun and Pedretti have it beside the file box.\n"
         "- **Stern Spike 3:** the card is locked, so add its OTP key first.\n"
         "- **Spooky:** Rob Zombie, America's Most Haunted, Domino's and Jetsons keep no "
         "logs on their cards.\n"
         "- **Chicago Gaming:** a machine that runs from the storage on its board keeps its "
         "logs there. Use **Save the logs** on the Network tab for those.\n"
         "- Do it before you write a new image to the card or SSD. That erases the logs."),
        ("Multi-boot cards",
         "On a card with a boot menu, Extract and Build work on the **first** game. A "
         "notice says so and lists the games; a Build copies the others and the menu "
         "through untouched. **Info** beside the path lists the games any time.\n\n"
         "### To change another game\n"
         "1. Extract and change that game's own image, and build it.\n"
         "2. On the Multi-boot tab, load the card, point that game's row at your build "
         "and update the card in place."),
        ("Godot project",
         "Some Stern Spike 3 games (Pokemon) draw their screens with the Godot "
         "engine. With **Godot project** ticked, Extract also saves that game as a "
         "project the Godot editor opens, in the **godot_project** folder. Open it "
         "with the Godot version the log names (4.4.1 for Pokemon).\n\n"
         "- Write puts the scripts, scenes, pictures, fonts and other files you "
         "changed or added there back onto the card.\n"
         "- A font you swap for another keeps the game's size and smoothing "
         "settings.\n"
         "- A script with an error stops the Write, so a typo never reaches the "
         "machine.\n"
         "- Files you delete from the project stay in the game.\n"
         "- The first time the editor opens the project it imports the game's "
         "pictures. That can take a few minutes.\n"
         "- The video player and clips are Stern's own. In the editor they are "
         "stand-ins (in addons/pad_editor_standins): scenes with them open and "
         "run, but play no video.\n"
         "- If GDRE Tools isn't installed yet, the app downloads it the first "
         "time (35 MB, or 71 MB on a Mac)."),
        ("Projects",
         "The folder you extract into **is** your project: a hidden file in it keeps "
         "the manufacturer, stock image and options, so opening it again restores "
         "everything.\n\n"
         "The blue folder button in the header has **New**, **Open**, **Save as** (a "
         "full copy minus build output), **Recent**, **Properties** and **Projects** "
         "(sizes, notes, and **Archive** to free disk space)."),
        ("Naming the sounds", [
            {"cards": [
                {"icon": "wave", "tone": "info", "title": "Auto-name call-outs",
                 "text": "Speech to text on this PC. First run downloads a ~75 MB "
                         "model, then works offline."},
                {"icon": "audio", "tone": "info", "title": "Auto-name music",
                 "text": "Online AcoustID match. The number after a title (e.g. 0.97) "
                         "is how sure it is."},
                {"icon": "list", "tone": "info", "title": "Length-prefix names",
                 "text": "Where available: `01m22s235 - idx0001.wav`, so the same "
                         "sounds sort together across firmware versions."}]},
            "Some games find each sound by its file name, so the app leaves the name "
            "alone there and puts the words in the sound's comment on the **Audio** tab: "
            "Jersey Jack, Spooky, Barrels of Fun, Pinball Brothers, "
            "Dutch Pinball, American Pinball and Pedretti. Song names go in the comment for "
            "Chicago Gaming too.",
            "Results also go to callouts.csv and music_titles.csv. Better call-out "
            "names: pick a higher **Voice recognition quality** under these options "
            "(slower; bigger model).",
            "Extracted without them? **Auto-name now** names the sounds already in the "
            "project folder, no new extract. Sounds that already have a name keep it, so "
            "running it again names only what is left.",
        ]),
        ("Re-extracting", [
            {"note": "Extracting into a folder with files in it **overwrites your "
                     "edits** (after a confirmation). Use one project folder per "
                     "firmware version.", "kind": "warn"},
            "- Leave the hidden **.checksums.md5** alone: it is how the Replace tabs "
            "and Write tell what you changed.\n"
            "- Into an **archived** project, your edits are set aside and put back "
            "over the fresh extract.\n"
            "- After an extract, **Extract** stays gray until the card, folder or an "
            "option changes, so a second click can't redo it.",
        ]),
        ("\"The source image has changed\"",
         "The image you extracted from is no longer the same file, so the **Original** "
         "names on the Replace tabs may be wrong. Re-extract, or **Dismiss** to silence "
         "it for this image, even after a restart (the next change brings it back)."),
    ],
    "Replace Audio": [
        ("Scan and assign", [
            "Pick a new sound for any slot; the app fits it to the card when you build.",
            {"flow": [
                {"icon": "search", "title": "Scan",
                 "text": "lists every sound slot in the project folder Extract made"},
                {"icon": "audio", "title": "Assign",
                 "text": "a file of your own to each slot you want changed"},
                {"icon": "write", "title": "Build",
                 "text": "on the **Write** tab; there is no separate stage step"}]},
            "- Almost any audio file works: mp3, wav, ogg, flac, m4a and more.\n"
            "- Drop a sound file from your desktop or a folder on a row to make it "
            "that row's replacement.\n"
            "- Any sample rate or bit depth (16, 24 or 32-bit, float or integer). "
            "Length, rate and volume are fitted for you when you build.",
        ]),
        ("Use part of a song", [
            "**Use part of a song…** keeps only a section of a song, without another program. "
            "Right-click a sound and pick it, or press **Use part…** above the replacement.",
            "- Type **Starts at** and **Length**, or drag the two handles on the waveform. "
            "Drag the part between them to move it along the song.\n"
            "- **Play** plays the part you keep round and round until you press **Stop**. It goes on playing while you move "
            "the part, so you can hear where it joins.\n"
            "- **Snap to the beat** puts the ends on a beat of the song when you drag them. On by default. Hold Alt to "
            "put them anywhere. A time you type is used as it is.\n"
            "- **As long as the original** makes the part the length of the sound it replaces.\n"
            "- **Use in this slot** saves the part in the project's **Cut songs** folder and "
            "makes it the sound's replacement. Your own file is not changed.\n"
            "- To change it later, open **Use part of a song…** on the same sound again.",
        ]),
        ("Mix desk", [
            "**Mix desk…** joins several sounds into one, such as a medley of three songs with a callout over it. "
            "Right-click a sound and pick it, or press **Mix…** above the replacement.",
            "- **Add to the row…** puts sounds one after the other. Drag a block to move it. "
            "The round button between two blocks picks a cut or a crossfade.\n"
            "- **Add over it…** lays a sound over the row, at the white line. Drag it to another time. "
            "**Lower the row under it** makes the music quieter while it plays.\n"
            "- Click a block to choose which part of its file plays, how loud it is and how it fades in and out.\n"
            "- **Play** plays the mix just as it will be saved.\n"
            "- **Use in this slot** saves the mix in the project's **Mix desk** folder and "
            "makes it the sound's replacement. Your own files are not changed.\n"
            "- To change it later, open **Mix desk…** on the same sound again.",
        ]),
        ("Voice studio", [
            "**Voice studio…** makes a callout for the selected sound, without another program.",
            "- **Type a line**: a voice on this computer speaks it. Pick the voice and "
            "how fast it talks. The first time, the voices are downloaded; after that "
            "they work offline.\n"
            "- **Record**: say it yourself into a microphone, up to two minutes.\n"
            "- Drag the two handles on the waveform to the part to keep. The arrow keys "
            "move a handle in small steps.\n"
            "- **Use in this slot** saves the take in the project's **Voice studio** "
            "folder and makes it the sound's replacement.\n"
            "- A name said wrong? Spell it the way it sounds.",
        ]),
        ("Translate", [
            "**Translate…** puts the callouts in German, French, Spanish or Italian and speaks them. "
            "If **Auto-name call-outs** was not ticked on Extract, press **Listen** in the window so the app "
            "knows what each callout says.",
            "- Pick the language and press **Translate**. Type over any line you want to change.\n"
            "- Each voice in the game gets its own stock voice. Pick another one above the list.\n"
            "- The play buttons beside a line play the original and the spoken translation.\n"
            "- **Speak callouts** makes each ticked line its sound's replacement. To take one back, untick it "
            "and press the button again.\n"
            "- The first time, the language and the voices are downloaded. After that they work offline.",
        ]),
        ("Voices", [
            "**Find voices** listens to every callout and groups them by who is speaking. "
            "The first time, a small file is downloaded. No sound leaves this computer.",
            "- Pick a voice next to the button to show only its lines. **Unsorted** holds "
            "the lines that sound like nobody else.\n"
            "- **Name** names the voice. The name is kept with the project.\n"
            "- One character can come out as two or three voices, for example calm and "
            "shouting. Give them the same name to make them one.\n"
            "- A line in the wrong voice? Right-click it and pick **Voice**.\n"
            "- **Replace lines…** replaces the lines of the voice together, from a folder "
            "of your own recordings or spoken by a stock voice.",
        ]),
        ("Loudness", [
            "Each replacement is matched to the loudness of the sound it replaces, "
            "so it sits with its neighbours.",
            "- The match measures the speech level, not the loudest peak, so one "
            "stray click in your recording can't leave the voice too quiet. It also "
            "brings a hot music clip down.\n"
            "- How loud you exported your file makes no difference. To make a sound "
            "louder or quieter than stock, use the boxes below, not your editor.",
            {"cards": [
                {"icon": "gear", "tone": "info", "title": "Whole build",
                 "text": "**Replacement loudness** in Advanced Audio Options: match "
                         "the original (default) or full scale, plus a ±12 dB "
                         "offset. On most games it can also keep each file's own "
                         "level. Moves every replacement together."},
                {"icon": "wave", "tone": "ok", "title": "One clip",
                 "text": "**Loudness for this clip**, beside the Replacement preview. "
                         "Stacks on the build-wide offset; the Level column shows "
                         "which clips you leveled."}]},
            "- **Apply to all shown** puts the same offset on every row the list "
            "shows: set Type to Music first to move only the songs (Stern mixes its "
            "music quietly, under the callouts). Where the listed sounds have music "
            "mode files, it asks which to set: their own replacements, one music "
            "mode's files, or every music mode's files.\n"
            "- **Audio balancing…**, beside it, shows how loud each replacement will "
            "play. **Audio balance report** saves a CSV of every replacement file by "
            "music mode, with its levels, its boost and PAD's warnings. **Auto "
            "loudness balancing** sets the boosts of the music modes and types you "
            "pick so every file plays as loud as one file: PAD picks it, or you do. "
            "Each file is a bar as high as it plays, and balancing moves the bars to "
            "a line.\n"
            "- Boosts are soft-limited, never clipped. The build log says which "
            "setting built the card.",
        ]),
        ("Music modes",
         "Spike 2, the latest version of each game (not James Bond 007 Premium/LE, James Bond 60th or Star Wars Premium/LE, whose game programs cannot grow). One card can carry more "
         "than one set of sounds, and the machine's service menu picks the set: **Music "
         "Mode** under Adjustments > Machine Settings > Special Settings (on a game whose "
         "Adjustments have Standard Adjustments: at the end of that list).\n\n"
         "- Right-click a sound > **Music modes** > **Mode 2 (Custom A): choose a "
         "sound…** (modes 2 to 4 are offered; **Add a music mode…** adds more, up to "
         "8). Mode 1 is the sound as it plays now: its replacement, or the stock one.\n"
         "- In a mode a sound has no file for, it plays its mode 1 sound. One file can "
         "go in several modes; it takes the sound bank's room once.\n"
         "- **Name the music modes…** names them on the machine: the Music Mode "
         "setting's help line reads like \"1 = Standard, 2 = Orchestral\" (with many "
         "modes or long names it shortens them to fit). The machine offers modes up to "
         "the highest one any sound has a file for.\n"
         "- A mode's file plays at its own full length, like a replacement (on a "
         "direct-SD write, a file longer than the sound it stands in for is cut to "
         "that length). Either way it is matched to that sound's loudness.\n"
         "- Some songs play in parts: a short opening the Sound Test names (\"SE GZ MX "
         "TUNE 16\") and then a longer piece of music with no name of its own, often "
         "looped. A file for the opening part plays in place of the whole song, once "
         "or looped as the song was, and also where the game plays that song without "
         "its opening (\"SE GZ MX TUNE 16 NO INTRO\"); its length is the whole song's, "
         "and it matches the song's longest part's loudness.\n"
         "- Each music mode's file has a loudness of its own: **Music modes** > **Loudness of "
         "mode 2's sound…**, or play it there and use the box beside the Replacement "
         "preview, which then reads **Mode 2's loudness**. The loudness set "
         "on the sound itself is its own replacement's: it never reaches its mode "
         "files, and on a sound with no replacement the stock sound stays as it is.\n"
         "- Needs an image build, not a direct SD write. The files go into extra sound "
         "banks of their own beside the sound bank (image-sc01.bin and on): the game "
         "holds the main bank in memory all the time and an extra bank only while it "
         "plays, so the music modes leave the game the most room. A file with files of "
         "its own One after another or At random stays in the main bank while it has "
         "room. A file "
         "for a sound the game plays together with other sounds (a song with an intro, "
         "or a medley) takes a copy of those sounds into its extra bank. A file for a "
         "sound the game does not play through its sound list stays in the main bank "
         "and is left out when that is full; the log names it."),
        ("Play in turn",
         "Stern Spike 2 and Spike 3, the latest version of each game. A "
         "sound can play more than one file: each time the game plays it, the next one "
         "plays, and after the last it starts again.\n\n"
         "- Right-click a sound > **Play in turn** > **Add sounds to play in turn…** "
         "(up to 15 more; pick several files at once and they go in by name). Sound 1 is "
         "the sound as it plays now: its replacement, or the stock one. The row shows how "
         "many it plays in turn.\n"
         "- **At random** in the same menu plays one of them at random each time "
         "instead, and none of them again in the same game until all have played: several songs for one "
         "multiball, like a jukebox. **One after another** goes back to taking turns.\n"
         "- **Play sound 2 (…)** previews one; **Take off sound 2 (…)** drops it.\n"
         "- Each file plays for as long as the sound it stands in for: a longer one is "
         "cut to that length, and it is matched to that sound's loudness.\n"
         "- **Loudness of sound 2 (…)…** gives one file a loudness of its own, from "
         "-12 to +12 dB (0 keeps it matched). While **Play sound 2** has it in the "
         "Replacement player, the loudness box there is that file's too. Sound 1's is "
         "the sound's own loudness box. **Loudness of all N sounds…** sets every one of "
         "them at once (its replacement included); each can still be changed on its own "
         "after.\n"
         "- Which one plays first after the machine is switched on is not fixed; every "
         "play after that is the next in turn.\n"
         "- In a music mode a sound has a file of its own for, that file plays every time, "
         "unless that mode's file has sounds in turn of its own: on a sound with music mode "
         "files, the menu has a part for each mode (headed **Mode 2 (…)**), with "
         "its own One after another / At random and loudness. Picking several files for a "
         "mode under **Music modes** makes the first its file and the others its sounds in "
         "turn. Its own sound's part plays in "
         "every mode the sound has no file for. A mode's sounds play as long as its file.\n"
         "- Needs an image build, not a direct SD write. Each file takes room in the "
         "sound bank, and in extra sound banks beside it once that is full, or always "
         "on a card with music modes."),
        ("Jukebox",
         "The Beatles 1.29. **Jukebox**, beside **Find originals…**, gives the five song "
         "modes songs of your own: each time a song mode starts, the game plays one of them, "
         "drawn at random, with its own intro video. No setting and no choosing: every start "
         "throws the dice.\n\n"
         "- **Add songs…** picks one or more audio files (up to 256 in all, every pool's together), and their intro videos "
         "with them: a video goes with the song of the same name (**Hey Jude.mp4** is the "
         "intro of **Hey Jude.wav**). A video with no song of its name is left out; a song "
         "with no video is added without one. Two files of one name (**Hey Jude.wav** and "
         "**Hey Jude.mp3**) ask which one. A song already in the jukebox takes the old one's "
         "place, keeping its place in the list and how often it comes up, and you are told.\n"
         "- **Pools**: the buttons at the top pick which of the game's music the list is "
         "for. **Song modes** are the five song modes, **Special modes** the two multiballs "
         "(each opens with its own intro video), **Background music** the two background "
         "songs (no intro video). Each music plays only its own pool's songs, and a pool "
         "with no songs keeps the game's own. **Add songs…** adds to the pool shown; a song "
         "wanted in two pools is added to each, and once it has played in one pool it is not "
         "picked in another in the same game.\n"
         "- **Clear all…** takes every song of the pool shown out, after asking, to start over.\n"
         "- **…** on a song: **Choose an intro video…** gives it the video its song mode "
         "opens with, the song's name in it. A song without one opens with its song mode's "
         "own intro.\n"
         "- The video button beside an intro video's name (or **Watch the intro video** "
         "under **…**) plays it in a window of its own, with its sound. A video the app "
         "cannot play as it is (an .avi, .wmv, .mpg...) plays from a preview copy it makes "
         "first.\n"
         "- **How often**: a Common song comes up three times as often as a Rare one, a "
         "Normal one twice as often.\n"
         "- A song never comes back within five song modes, so none plays twice in a game.\n"
         "- Any song can come up in any of the five song modes. A song plays to its end, and "
         "again from the start if the mode lasts longer; the mode's end stops it.\n"
         "- The rest of a song mode's screens (its level clips, its Champion name) stay as "
         "they are: make them the same for every song on the Video and Text tabs.\n"
         "- An extract of a card built with a jukebox brings it back.\n"
         "- In the Audio list, the game's own music a pool plays songs in place of (Drive My "
         "Car, Taxman...) says **Jukebox: 1 of N songs at random**. Its **Play** under "
         "Replacement plays one of that pool's songs, drawn as the game draws them; after "
         "**Stop**, or once it has played to its end, the next **Play** draws another.\n"
         "- Drag the window's title bar to move it and its bottom-right corner to resize it. "
         "It opens where you left it; a double-click on the title bar puts it back.\n"
         "- Needs an image build, not a direct SD write."),
        ("Sounds on shots",
         "Stern Spike 2 and Spike 3. While one of the game's modes runs, a hit on a shot you pick "
         "plays a sound you pick: one of the game's own sounds (one it never plays, say) or a "
         "file of yours.\n\n"
         "- Right-click a sound > **Play on a shot in one of the game's modes…** opens the "
         "window with that sound, or **Sounds on shots** at the top of the tab. Pick the mode "
         "(the game's own name for it), the shot (the game's own switch name) and the sound, "
         "then **Add**. Up to 32.\n"
         "- **By the color of its light:** beside the shot, pick **lit** (any color) or a color "
         "(**lit blue**, **lit red**...): the sound plays only when the shot's light showed it at the "
         "hit, so a mode whose lit shots change color with each level plays a sound per level. A "
         "color sound wins over a lit one, which wins over an any-time one. Offered on the shots "
         "whose light the app can read.\n"
         "- The sound plays whole, beside the game's own sounds, and only while that mode runs. "
         "A hit while it still plays adds no other one, so a spinner does not stack them.\n"
         "- On a game whose modes the app cannot tell running, the button says why.\n"
         "- An extract of a card built with them brings them back, and **Save the music modes "
         "to a file…** carries them to another project of the same game.\n"
         "- Needs an image build, not a direct SD write."),
        ("Replace from folder",
         "**Replace from folder…**, beside the project folder, picks a whole folder "
         "of your files at once: each file goes to the slot with its name.\n\n"
         "- Any file type, any capitals: a .wav pairs with a slot that is .ogg.\n"
         "- Subfolders are searched. If two slots share a name, put the file in a "
         "folder named like its slot's folder.\n"
         "- The log names what was left out: files that match no slot, match more "
         "than one, or share a name with another file in the folder.\n"
         "- What comes back are ordinary picks: the next build applies them and "
         "**Clear replacements…** drops them.\n\n"
         "> Keep your files in their own folder OUTSIDE the project folder. The "
         "project folder, or anything inside it, is refused."),
        ("Find originals",
         "**Find originals…**, beside **Replace from folder…**, finds the files "
         "your picks were made from in a folder of yours, by how they sound: the "
         "names, the level, the sample rate and the file type don't matter.\n\n"
         "- For picks that are copies off a card, like the ones **Transfer Mods to "
         "New Version** takes from an extract of a built card. Those were converted "
         "once already by the Write that built that card; with your own files "
         "picked instead, the next Write converts from them.\n"
         "- Every pick on the tab is looked for, and every slot a build changed on "
         "disk with no pick left. Files inside an extract are copies off a card and "
         "are never offered.\n"
         "- Where the folder has the same sound twice (a WAV master and an MP3 "
         "export), the better copy is used. A file longer than the copy was cut to "
         "length by Trim / pad when the card was built, and is cut the same way "
         "again.\n"
         "- Amber rows are worth a listen: ▶ plays the copy and the file found. "
         "Nothing changes until **Use these files**, and what comes back are "
         "ordinary picks."),
        ("Search by content",
         "Tick **Search by content** and the search box also finds sounds by what "
         "they are: type *explosion*, *bell* or *electric guitar*. Sounds whose "
         "name or comment matches come first, then the clearest matches.\n\n"
         "The first time, PAD downloads a search model (about 160 MB) and listens "
         "to every sound once. That takes a few minutes, and you can keep working. "
         "What it learned is kept in the project folder, so next time it is ready "
         "at once and only new sounds are listened to. Everything stays on your "
         "computer. It searches the sounds the game came with, not your "
         "replacements.\n\n"
         "Right-click a sound and pick **Find sounds like this one** to list the "
         "50 nearest to it. **Clear** shows every sound again."),
        ("See it in the game",
         "Right-click a sound > **See it in the game** starts the emulator and plays it "
         "in a running game. No card is built.\n\n"
         "- **Stern Spike 2:** the game runs with your edits. The app starts the mode that "
         "plays this sound, or plays it by itself when no mode is known for it.\n"
         "- **Stern Spike 3 and the other makers:** the app starts a ball and plays "
         "this file over the game.\n"
         "- **The message on the Emulate tab** says what is playing, or why it "
         "could not be played."),
        ("Clearing and undo",
         "Your picks are saved in the project folder itself, so they survive "
         "closing the app and changing the card. They never vanish on their own.\n\n"
         "- **Right-click** a row (Shift-click or Ctrl-click to select several): "
         "**Remove replacement** drops a pick not built yet; **Revert to "
         "original** puts the card's own sound back in a slot already changed.\n"
         "- **Clear replacements…** (the ⋯ More menu at the top) drops every pick "
         "on this tab. Sort by the Replacement column to see your picks together.\n"
         "- **Undo** and **Redo** at the top (Ctrl+Z; Ctrl+Y or Ctrl+Shift+Z) take back "
         "or repeat your last changes: picks, clears, and a sound's loudness, EQ and "
         "length. The list scrolls to the sound that changed and marks it.\n"
         "- A cleared slot that a build or Emulate Start already wrote gets the "
         "card's own file back too, so list, build and emulator agree. Your own "
         "files are never touched.\n"
         "- A slot changed some other way (a file copied over by hand) keeps what "
         "it has: **Revert all changes…** on the Write tab restores everything."),
        ("Change markers", [
            {"cards": [
                {"icon": "plus", "tone": "ok", "title": "Green",
                 "text": "Picked this session. The next build applies it."},
                {"icon": "check", "tone": "info", "title": "✓ changed on disk",
                 "text": "The file in your project folder differs from the extract "
                         "(an earlier build, or a file you copied over it). The next "
                         "build packs it."},
                {"icon": "warn", "tone": "warn", "title": "⚠ not on this card",
                 "text": "In your project folder but not on the card, so the build "
                         "can't place it."}]},
            "- \"Changed on disk\" is about the project folder only: your source card "
            "image is never touched.\n"
            "- So editing files by hand works: drop your versions over the originals "
            "in the project folder, press **Scan**, and they show as changed.\n"
            "- The counter shows every change the next build will pack, not just "
            "this session's.\n"
            "- \"Not on this card\" is usually a mod pack from an older extract whose "
            "names changed. Importing the pack again removes the strays; **Transfer "
            "Mods to New Version** on the Mod Pack tab carries them over by content.",
        ]),
        ("Listening",
         "Two players side by side: **Original (stock)** and **Replacement (your "
         "file)**. Starting one pauses the other; ■ on either silences both.\n\n"
         "- **Previous** and **Next**, either side of each Play, play the row above "
         "or below, following your sort, search and filters. Under Replacement "
         "they play a row's replacement where it has one, its original where not.\n"
         "- **Play sequentially** plays down the list on its own, following your "
         "sort, search and Type filter. It stops at the end, on ■, on a click on "
         "another row, or when you open a replacement picker. The playing row is "
         "selected, so F2 or a right-click works on it right there.\n"
         "- **Play replacements** (turns Play sequentially on too) plays your "
         "replacement wherever a row has one, so the list sounds like the built "
         "card. Anything still stock-sounding is a clip you haven't replaced."),
        ("Making a sound",
         "**Make a sound…**, above the replacement and on the right-click menu, makes an effect or a short piece "
         "of music from your words. You get three takes. Play them, then press **Use as replacement** on the one "
         "you want.\n\n"
         "- Say what makes the sound and what it is like: \"a heavy coin dropping into a metal slot, short "
         "echo\". English works best.\n"
         "- It is good at effects and instrumental music. It cannot speak or sing words. **Voice studio…** makes "
         "spoken lines.\n"
         "- The length starts at that of the game's own sound. It can be 0.5 to 120 seconds.\n"
         "- The window says how long this PC needs before you start. The processor does the work, and nothing is "
         "uploaded.\n"
         "- The first effect and the first piece of music each download their part once (1.7 GB each). A stopped "
         "download carries on where it was.\n"
         "- You can close the window while it works. **Make a sound…** opens it again.\n"
         "- The one you use is saved in your project's **Made sounds** folder.\n\n"
         "Powered by Stability AI. Uses Stable Audio 3 Small. What you make is yours to use and share. If you or "
         "your company earn 1 million US dollars or more a year, its license asks you to get one from Stability "
         "AI."),
        ("Splitting a song",
         "Right-click a sound and pick **Split vocals and music…** to make two "
         "files from its song: the vocals on their own, and the music without "
         "them. Play each one, then press **Use as replacement** on the one you "
         "want. Both stay in your project's Split songs folder.\n\n"
         "The first split downloads the song splitter (about 180 MB). Your PC "
         "does the work, and nothing is uploaded. On Windows, a graphics card "
         "with 4 GB of memory or more is used when you have one, which is "
         "faster."),
        ("Finding things",
         "Click a column header to sort (again to flip). **Search** filters by "
         "name, including transcribed callout words and matched song titles.\n\n"
         "| Filter | Shows |\n"
         "|---|---|\n"
         "| Type: Music | Songs and bank tracks. On a game that names no music, "
         "anything 20 seconds or longer |\n"
         "| Type: Sound FX | Sounds named by the game's Sound Test menu |\n"
         "| Type: Callouts | Speech (needs Auto-name call-outs to have run) |\n"
         "| Show: Changed | Slots you replaced or that differ from the extract |\n"
         "| Show: Unchanged | Only what you haven't touched yet |\n\n"
         "On Stern games the **Requests** column counts the game code's sound "
         "requests that play each sound (hover it for their numbers and Sound Test "
         "names); **None** marks a sound no request plays. Untick **Show unused** "
         "to leave those out of the list.\n\n"
         "**Export CSV** saves the whole table (every slot, not just the filtered "
         "view) for a spreadsheet."),
        ("Where is this on the card?",
         "Right-click a slot, then **Find in Partition Explorer**. Sounds on a Spike 2 "
         "card live inside a bank, so it opens that bank (image.bin, or "
         "image-scNN.bin for music) and says so."),
        ("Renaming a sound",
         "Right-click a slot, then **Properties…** to fix its name (say, a callout "
         "the transcriber misheard).\n\n"
         "- The name follows the sound itself, so a later extract of this or a "
         "newer game version names it again.\n"
         "- Blank puts the stock name back.\n"
         "- On Stern games with a Sound Test menu, the dialog suggests the menu's "
         "names (also saved in sound_test_names.csv). Play a number on the "
         "machine's Sound Test menu, then type that number to find its entry.\n\n"
         "Fixing many at once: correct the text column of the project's "
         "callouts.csv (by hand or in a spreadsheet), save it, then **More > "
         "Rename from callouts.csv…** renames every sound to its corrected text. "
         "Characters a file name can't hold become _, and the names are "
         "remembered like a rename in Properties.\n\n"
         "The other way round: a rename in Properties also updates that "
         "sound's row in callouts.csv, and **More > Update callouts.csv from "
         "the names…** writes every sound's name as it is now into the CSV "
         "(adding rows for named sounds it doesn't list), so your names are "
         "kept there too.\n\n"
         "Comments: the Comment box in Properties (any sound, F2 or "
         "right-click) takes a note of your own, such as who says it, the mode "
         "it belongs to or what plays it. It is kept in the comment column of "
         "the project's callouts.csv, follows the sound through renames and "
         "Auto-name, shows in a Comment column once a sound has one, is found "
         "by the Search box, and goes out with Export CSV. Tick or untick "
         "**Show comments** in the toolbar to show or hide that column.\n\n"
         "Commenting many at once: fill in the comment column of callouts.csv "
         "(by hand, in a spreadsheet or with another tool; a header of "
         "comment, comments or notes all work), save it, then **More > Update "
         "comments from callouts.csv…** brings every comment in and says how "
         "many came in, changed or went. Only the comments change: names and "
         "types stay as they are."),
        ("Blip-free callouts (always on)",
         "Every replaced sound plays your audio all the way through, with no "
         "scrap of the original inside it. There is nothing to switch on.\n\n"
         "- The machine needs a few bytes of each original sound at boot. The "
         "build keeps those bytes in the game program, so the card can carry "
         "only your audio.\n"
         "- It makes the game program slightly bigger, so it needs the card "
         "built as an image (the Linux filesystem driver, as full-size videos "
         "do). A Direct-SD write can't do that, so about 6 ms of the original "
         "plays twice inside each replacement there.\n"
         "- Write Complete says which one your card got.\n"
         "- To get rid of the scrap on a card built before, just build it "
         "again: every replaced sound is redone from your files."),
        ("Longer and shorter replacements (always on)",
         "On Spike 2, each replacement plays at its own length, longer or shorter "
         "than the sound it replaces, unless you tick **Cut to the original's length** "
         "(below). Confirmed on a real machine (no loop, correct cut-off).\n\n"
         "- Your clip is added at the end of the sound bank and the game is "
         "pointed at it; every other sound is untouched. The preview shows the "
         "whole clip with a green line where the original ended.\n"
         "- A clip at least 0.1 s shorter than the original also gets its own "
         "length, so the game stops playing it where your audio ends instead of "
         "holding it through silence: the next callout comes sooner, and a song "
         "loops or moves on sooner.\n"
         "- It needs the card built as an image (the Linux filesystem driver). "
         "A Direct-SD write fits each clip to the original's length (longer is "
         "trimmed, shorter padded with silence).\n"
         "- **Cut to the original's length** (above the list, Spike 2 and Spike 3) cuts "
         "every longer clip to the length of the sound it replaces instead. Music "
         "modes' files and files in turn or at random are cut the same way, and a "
         "song the game plays in parts is cut to the whole song's length. A shorter "
         "clip still ends at its own length. To cut only some clips, right-click them "
         "and tick **Cut to the original's length** there: a scissors mark shows on "
         "their row.\n\n"
         "### How much fits\n"
         "1. **The 2 GB bank.** The game can open a sound bank only up to about "
         "2 GB, and each lengthened sound adds its whole length on top (on "
         "Godzilla 1.16, room for about 45 minutes of stereo). Past that, the "
         "lengthened sounds go into **extra sound banks** of their own beside it "
         "(image-sc01.bin and on, the way Stern's music titles keep their songs), "
         "so the 2 GB does not trim them, songs the game plays in parts (an intro, "
         "the song, an outro) included. A few sounds stay in the main bank and are "
         "trimmed there when it is full (for example one the game never plays through "
         "its sound list, or one that shares its sound ids with a music mode's file "
         "kept in the main bank); the log names them.\n"
         "2. **The games partition.** Lengthened sounds share it with full-size "
         "videos, and a stock 8 GB card may have only a few hundred MB free. When "
         "room runs short, longer sounds are trimmed to fit it; songs marked "
         "**Keep this song whole if the bank fills up** are kept whole first. The "
         "log names each one and the SD card size that would keep them whole.\n\n"
         "> SD card size on the Write tab (Windows and Linux) builds for a bigger "
         "card and gives the games partition more room."),
        ("Leaving sounds out of the game",
         "To make room for your own audio (Stern Spike 2), right-click a stock "
         "sound and pick **Leave out of the game**. The game plays nothing in its "
         "place, and your project folder keeps the sound."),
        ("How much audio fits", [
            "The limits for longer sounds, music modes and sounds in turn or at random "
            "(Stern Spike 2).",
            "| What | Limit |\n"
            "|---|---|\n"
            "| Music modes | 8, the card's own sounds as mode 1 |\n"
            "| In turn or at random | 16 files a sound, its own included |\n"
            "| In a music mode | 15 more for each mode's file |\n"
            "| One sound | about 20 minutes of stereo |\n"
            "| Number of sounds | unlimited |",
            "### How long each one plays\n"
            "- A replacement, a music mode's file, a flipper sound and a sound on a shot "
            "play whole.\n"
            "- Files in turn or at random under the card's own sound are cut to the length "
            "of the game's sound.\n"
            "- In a music mode they are cut to that mode's first file: put the longest first.\n"
            "- The log names each one it cut.",
            "### The machine's memory\n"
            "The machine holds the main sound file all the time, and beside it each sound bank "
            "it is playing from, up to 8 at once. Together they must stay under about 2,180 MB "
            "(on Godzilla 1.16, about 50 minutes of stereo beside the main file).\n\n"
            "- Songs under about 4 minutes share banks; a longer one gets a bank of its own. "
            "The 8 longest songs are what count.\n"
            "- Replacing one of the game's own songs gives its room back.\n"
            "- A song under an attract item counts too, cut to the time its item is up.\n"
            "- **Machine memory** beside the slot count shows the total before you build "
            "(hover it); Write refuses a card that will not fit.",
            {"note": "Many songs of a few minutes fit far more easily than a few very long ones. "
                     "Cut silence from the ends: it takes room like music does."},
        ]),
        ("Save and load settings",
         "**More > Save settings to a file…** keeps this tab's picks, ticks and "
         "options in one small file. **Load settings from a file…** puts them back, "
         "on this card or another.\n\n"
         "- Slots the file doesn't set keep what they have; slots this card lacks "
         "are skipped.\n"
         "- The file only names your sound files, it doesn't hold them."),
    ],
    "Replace Video": [
        ("Scan and assign", [
            "Pick a clip of yours for any video slot; the build puts it on.",
            {"flow": [
                {"icon": "search", "title": "Scan", "text": "lists every video slot"},
                {"icon": "file", "title": "Pick", "text": "a clip of yours for a slot"},
                {"icon": "compare", "title": "Compare",
                 "text": "Original (stock) beside Replacement (your file)"},
                {"icon": "write", "title": "Build",
                 "text": "on the **Write** tab: picks apply then"}]},
            "- No stage step: the assets folder is the one Extract made and Write reads.\n"
            "- Drop a video file from your desktop or a folder on a row to make it "
            "that row's replacement.\n"
            "- The log says at once whether a pick \"already matches this slot\" (copied "
            "in, no re-encode) or \"will be re-encoded to match this slot\". "
            "Transparency is kept where the original has it.\n"
            "- Picks are stored in the project folder, not the card: they survive "
            "closing the app or pointing Extract at another card image.\n"
            "- **Peek at a clip:** move the pointer across a row to see a small picture "
            "of it, first frame at the left and last at the right.\n"
            "- **Full screen:** the button at the right of a player's bar, or a "
            "double-click on the picture, fills the window with it; Esc comes back.\n"
            "- **Play sequentially** plays down the list on its own, following your "
            "sort, search, Show and mode filter, on the side you started it on "
            "(under Replacement, a row with no replacement plays its original). It "
            "stops at the end, on ■, on a click on another row, when you open a "
            "replacement picker, or when you go to another tab.",
        ]),
        ("Use part of a clip", [
            "**Use part of a clip…** keeps only a stretch of a clip, and crops its picture to the slot. "
            "Right-click a video and pick it, or press **Use part…** above the replacement.",
            "- Drag the two handles under the picture, or type **Starts at** and **Length**. "
            "Drag the part between the handles to move it along the clip.\n"
            "- Drag the box on the picture to choose what stays. It always has the slot's shape, so there are "
            "no black bars. Pick **Whole picture** to crop nothing.\n"
            "- **In the slot** shows the result. **Play the part** plays it.\n"
            "- **As long as the original** makes the part the length of the clip it replaces.\n"
            "- **Use in this slot** saves the part in the project's **Cut clips** folder and "
            "makes it the slot's replacement. Your own file is not changed.\n"
            "- To change it later, open **Use part of a clip…** on the same video again.",
        ]),
        ("Cutting room", [
            "**Cutting room…** joins parts of films, clips and pictures into one clip for a slot. "
            "Right-click a video and pick it, or press **Cutting room…** above the replacement.",
            "- Drop your files in the window, or press **Add…**. One file can be used more than once.\n"
            "- Each block on the strip is a part. Drag it to another place. The dashed line shows how long the original is.\n"
            "- Press the round button between two parts to choose a cut or a fade.\n"
            "- **Trim and crop** sets where a part starts, how long it is and what is seen of it.\n"
            "- **Words** puts a line of text over a part.\n"
            "- **Match the slot's length** makes all parts longer or shorter by the same share.",
            "- **Whole clip** shows the clip as it will be, and **Play the clip** plays it.\n"
            "- **Use in this slot** saves the clip in the project's **Cutting room** folder and puts it in the slot. "
            "Your own files are not changed.\n"
            "- The project keeps your parts and their order, so you can open the slot's cutting room again and change it. "
            "Keep your own files where they are for that. PAD asks for a file it cannot find.",
        ]),
        ("Record a clip", [
            "**Record a clip…** films a replacement with your webcam, or records the screen. "
            "Right-click a video and pick it, or press **Record…** above the replacement.",
            "- Pick **Webcam** or **Screen**. The outline on the picture is the slot's shape.\n"
            "- **Record** counts down from 3, then records. **Stop** ends it. The longest recording is 2 minutes.\n"
            "- **Stop at the original's length** ends the recording by itself when it is as long as the clip it replaces. It is on by default for the webcam and off for the screen.\n"
            "- To record the screen, press **Record**, switch to what you want to show, then come back and press **Stop**.\n"
            "- Pick a **Microphone** to record sound too. The bar beside it shows how loud it is. It is off by default.\n"
            "- After **Stop**, **Use part of a clip** opens on the recording, so you can trim and crop it.\n"
            "- The recording you use is saved in the project's **Recorded clips** folder. One you do not use is deleted. "
            "Recordings stay on this computer.",
        ]),
        ("Make a clip", [
            "Right-click a video and choose **Make a clip…** to get a new clip from your own words. It is 3 to 5 seconds "
            "long and has the size of the clip it replaces.",
            "- Say what is in the clip, then what moves. English works best. Lettering comes out garbled.\n"
            "- **Start from a picture…** makes your own picture move. Say what is in it too. The clip comes close to the "
            "picture but is not exact.\n"
            "- The window says how many minutes a clip takes on your PC before you start. You can close the window while "
            "it works.\n"
            "- **Make another** makes a different clip and keeps the ones before. **Use this clip** puts the one you see "
            "in the slot and saves it in the project's **Moving pictures** folder.\n"
            "- **Keep the original's sound** puts the sound of the game's own clip on the new one. It is on by default.",
            "The first time, PAD downloads the clip maker once. It needs a PC with 12 GB of memory or more, and about "
            "9 GB of it free. The processor does the work, and nothing is uploaded.",
        ]),
        ("Bring a picture to life", [
            "Choose a picture instead of a video, or drop one on a row, and PAD makes a moving clip from it. "
            "The clip is as long and as large as the one it replaces.",
            "- **Zoom in** and **Zoom out** move slowly to or from the dot. Drag the dot to what matters.\n"
            "- **Pan** slides over the picture.\n"
            "- **Depth** moves the subject more than what is behind it. The first time, PAD asks to download what "
            "finds the subject. It then works on your PC.\n"
            "- **Still** shows the picture without a move.",
            "- **In the slot** shows the move as it will play. Drag the box on the picture to choose what is seen.\n"
            "- **There and back** ends the move where it began, so the clip repeats without a jump. On by default.\n"
            "- **Keep the original's sound** gives the new clip the sound of the one it replaces. On by default.\n"
            "- **Use in this slot** saves the clip in the project's **Moving pictures** folder and puts it in the slot. "
            "Your own picture is not changed.\n"
            "- To pick another move later, press **Change the move…** above the replacement.",
        ]),
        ("Draft from a movie", [
            "**Draft from a movie…** makes a first retheme for you. Choose your movie, and your songs if you like. "
            "PAD finds a part of the movie for every clip, a spoken line for every callout and music for every piece of "
            "the game's music.",
            "- Each part is as long as the clip it replaces. **Match** says how much it looks like the game's clip.\n"
            "- The game's clip and yours play side by side. **Keep** or **Drop** each one, ask for **Another**, or press "
            "**Change…** to pick the moment yourself.\n"
            "- On the keyboard, K keeps, D drops and A shows another.\n"
            "- **Keep these** keeps every row in the list that you have not decided on.\n"
            "- **Callouts** shows what the game says beside what somebody says in your movie. **Find a line in the movie…** "
            "lists every line with a word you type.\n"
            "- **Music** comes from the movie too. PAD finds where music plays and takes the voices out. A part that is "
            "shorter than the game's tune repeats. Songs you add fill what the movie has no music for. Without the **Music** "
            "tick, only your songs are used.\n"
            "- **Use the clips I kept** puts them in their slots. Until then nothing is replaced. **Undo** on the tab takes "
            "the clips back. The window has a button that takes back the songs and lines.\n"
            "- The movie's music is taken out from under the lines you use, and each is made as loud as its callout.\n"
            "- A whole movie takes 1 to 5 minutes for the clips, and about 7 for the callouts, or under 2 on a fast NVIDIA card. A few 4K movies take 20 minutes or more for the clips on a PC without a graphics card. You can close the window while it works. The draft is kept with the "
            "project, so you can go on another day.",
        ]),
        ("Search by content",
         "Tick **Search by content** and the search box also finds clips by what "
         "they show: type *explosion*, *a red car* or a character's name. The "
         "clearest matches come first, after the ones whose name matches.\n\n"
         "The first time, PAD downloads a search model (about 210 MB) and looks "
         "at every picture and clip once. That takes a few minutes, and you can "
         "keep working. What it learned is kept in the project folder, so next "
         "time it is ready at once and only new or changed files are looked at. "
         "Everything stays on your computer. Famous characters are found by "
         "name; one the model has never seen is not, so describe it instead."),
        ("Wipe: before and after",
         "**Wipe**, on the switch over the preview, lays your clip over the original: drag the line to compare them. One **Play** button runs both in step, and you hear only your clip."),
        ("Replace from a folder", [
            "**Replace from folder…**, beside the project folder, picks each file in a "
            "folder of yours for the clip with its name: a whole set in one go.",
            "- Names pair whatever the file type or capitals (.mp4 for a .mov clip "
            "pairs); each is converted to suit its slot when you build. A clip set to "
            "go on as-is stays that way when the file suits it, and is set to convert "
            "when it doesn't.\n"
            "- Subfolders count. When two slots share a name, put the file under a "
            "folder named like its slot's.\n"
            "- The log names files left out: named like no slot, like several, or "
            "sharing a name with another file.\n"
            "- The rest are ordinary picks: in **Replacement**, applied by the next "
            "build, dropped by **Clear replacements…**.",
            {"note": "Keep your files OUTSIDE the project folder. It holds the card's own "
                     "files, so choosing it, or anything in it, is refused.", "kind": "warn"},
        ]),
        ("Right-click a slot",
         "| Pick | What it does |\n"
         "|---|---|\n"
         "| What this slot needs… | the exact format that goes on untouched, plus an "
         "ffmpeg command ([more](#what-the-machine-can-play)) |\n"
         "| This clip's length | how long this one clip plays ([more](#clip-length)) |\n"
         "| Show scene contents… | the Scenes tab, on the scene that plays it |\n"
         "| Random clips | more clips for this slot, one played at random each time "
         "([more](#random-clips)) |\n"
         "| Remove / revert | drops a pick, or puts back a file a build changed "
         "([more](#clearing-and-undoing)) |"),
        ("See it in the game",
         "Right-click a slot > **See it in the game** starts the emulator and plays it "
         "in a running game. No card is built.\n\n"
         "- **Stern Spike 2:** the game runs with your edits. The app starts the mode that "
         "plays this clip, or plays it by itself when no mode is known for it.\n"
         "- **Stern Spike 3 and the other makers:** the app starts a ball and plays "
         "this file over the game.\n"
         "- **The message on the Emulate tab** says what is playing, or why it "
         "could not be played."),
        ("Clearing and undoing",
         "Right-click a slot, or a selection (Shift-click a range, Ctrl-click to add), "
         "to drop picks. **Clear replacements…** (More menu, the ⋯ button at the top) "
         "drops every pick on this tab.\n\n"
         "- **Undo** and **Redo** at the top (Ctrl+Z; Ctrl+Y or Ctrl+Shift+Z) take back, "
         "or make again, your last changes one at a time: a pick, a clear, Replace from "
         "folder, a clip's own conversion, length, colors or random clips, and the boxes "
         "over the list. The list scrolls to the clip that changed and marks it. They last "
         "until the app closes or another project opens.\n"
         "- Sort by **Replacement** to put every pick together.\n"
         "- A slot a build, or Start on the Emulate tab, already wrote gets the card's "
         "own file put back, so the list, the next build and the emulator agree. Your "
         "own files are never touched.\n"
         "- A slot changed some other way (copied over by hand, or built before the "
         "app kept a saved original) keeps what it has: **Revert all changes…** on the "
         "Write tab restores it."),
        # PAD-2290
        ("Sharpen with AI (small clips)",
         "A clip smaller than its slot is made bigger, and can look soft on the machine. "
         "**Sharpen with AI**, under the preview, redraws it with sharper edges first.\n\n"
         "- It is offered only where your clip is smaller than its slot. Off by default.\n"
         "- The first time, PAD asks to download the tool (Real-ESRGAN, about 45 MB). It runs on this "
         "computer's graphics card, and your files are not sent anywhere.\n"
         "- Fine detail is guessed: small faces and lettering can change. **Wipe** lays your clip as picked "
         "over the sharpened one: drag the line to compare them.\n"
         "- While it is made, a row of its frames under the preview turns sharp one by one.\n"
         "- A long clip takes a while: a 3 second clip about 5 seconds on a gaming card, and "
         "about half a minute on a built-in graphics chip. It is made once and kept.\n"
         "- If it can't run on this computer, the build makes the clip bigger the plain way and the log says why."),
        ("Convert column", [
            "**Convert** says what the build will do with each pick (a row can read "
            "\"…\" while it works it out). Export CSV carries it too.",
            "| Convert | Means |\n"
            "|---|---|\n"
            "| As-is | already matches the slot: copied straight in |\n"
            "| Repackage | the slot's video in the wrong container: rewrapped, every "
            "frame kept |\n"
            "| Re-encode | the picture is converted: slow, and the only one that costs "
            "quality |\n"
            "| As-is ⚠ audio | adds a soundtrack the machine will play: strip it first |\n"
            "| ✗ needs .mov | another kind of file, whatever its name: the build refuses it |\n"
            "| ✗ wrong format | the machine can't play this video |",
            "### Use my files as-is\n"
            "One checkbox for EVERY pick; flip it any time and Convert re-answers, no "
            "re-picking.\n\n"
            "- **On:** files are copied in byte for byte and must be game-ready. The ✗ "
            "answers show only then. An .mp4 can go in a .mov slot, and a .mov in an "
            ".mp4 slot."
            " On Stern Spike 2, a clip bigger than its slot is still converted to the slot's size unless **Keep original size** is ticked, for every clip above the list or for one clip in its row.\n"
            "- **Off:** anything not a match is converted to suit the slot, still at "
            "full size."
            "\n\n### Best size for every clip (Spike 2)\n"
            "It puts every replacement clip on at the biggest size that needs no more video memory than "
            "the original. PAD shows what changes and asks first, and you can undo it.\n\n"
            "A clip of another shape that goes on untouched is stretched. A converted clip keeps its "
            "proportions, with black bars.",
        ]),
        ("What the machine can play", [
            "A Spike 2 card takes a clip untouched only when it is a true drop-in for the "
            "one it replaces.",
            {"cards": [
                {"icon": "check", "tone": "ok", "title": "Plays",
                 "text": "Same container, **H.264**, 8-bit 4:2:0, the slot's size and "
                         "frame rate. Song videos: a key frame every few frames."},
                {"icon": "error", "tone": "err", "title": "Sound, black picture",
                 "text": "MKV, HEVC, ProRes, 10-bit or the wrong size. Spike 2 decodes "
                         "only H.264, in hardware."}]},
            "Anything else is converted first (at full size), and the build log says "
            "which clip and why. A song video with key frames far apart stutters and "
            "slows the whole game, so it is converted too.",
            "### Encoding your own clips\n"
            "Right-click > **What this slot needs…** lists what goes on untouched "
            "(container, codec, H.264 profile and level, size, frame rate, key-frame "
            "spacing, audio track or not), read off the slot's own clip, plus an ffmpeg "
            "command with only the flags that must match: add your own bitrate and "
            "preset.",
            "### Sound in a video\n"
            "Most game clips are silent and the game plays its own sound. The machine never "
            "plays the sound inside a clip: tick **Use my clips' own sound** to use it. Converting matches the slot (silent stays "
            "silent); a file copied as-is shows **As-is ⚠ audio**. Slots with their own "
            "audio keep it.",
        ]),
        ("Wrong-format clips already on",
         "A ⚠ by **Format** means the clip in the slot RIGHT NOW can't be decoded "
         "(ProRes, HEVC, 10-bit), usually one put on as-is before the app checked. "
         "Select the row: a callout under the preview says so.\n\n"
         "- **Format** and **Audio** describe the clip in the slot now, so after a good "
         "pick they show the old one until the next build (the callout turns amber).\n"
         "- **Original (stock)** shows the factory clip whenever its backup exists, and "
         "Convert measures your file against it, so a clip cut to the machine's real "
         "spec still reads As-is."),
        ("Random clips",
         "Spike 2, the latest version of each game. Right-click > **Random clips** > "
         "**Add clips to play at random…** gives a slot more clips than its own: each "
         "time the game plays it, one is picked at random, none of them again in the "
         "same game until all have played, and the slot's own clip is one of them.\n\n"
         "- The row shows a shuffle badge with the count; the same menu takes a clip "
         "off.\n"
         "- Only clips the game plays by name (modes, battles, awards, bonuses). A clip "
         "a scene plays on its own says **Why not this clip?** instead.\n"
         "- Needs an image build, not a direct SD write."),
        ("Full frame (Spike 2)",
         "Some games, Godzilla among them, zoom in on many in-game clips and cut off the edges. "
         "Tick **Full frame for all clips** to show the whole picture of every in-game clip, the game's own too. "
         "Score panels still cover part of the screen. Off by default, and the tick appears only when "
         "the game on the card zooms its clips.\n\n"
         "- On Godzilla, the **Full frame** column does the same for one clip at a time. Right-click to set several at once.\n"
         "- **More** > **Export zoom list (CSV)…** saves how far the game zooms each clip. \"Not known\" marks a zoom the app couldn't work out."),
        ("Clip length",
         "Right-click > **This clip's length**: follow the **Trim / pad** box (default), "
         "match the stock clip, loop your file to it, speed your file to it, keep your "
         "file's full length, or type seconds.\n\n"
         "- A clip with its own length shows it after the **Length** cell.\n"
         "- **Vs stock** shows how much longer (+) or shorter (−) your file runs than "
         "the stock clip and the speed change that would make it run exactly as long, "
         "like −0.25 s • 2.5% slower. Click its header to sort by it.\n"
         "- **Speed my file to the stock clip's length** slows a shorter file down (or "
         "speeds a longer one up) to fill it, with no frozen last frame and no cut; the "
         "sound keeps its pitch. The Replacement player plays it at that speed.\n"
         "- Trim / pad always measures against the stock clip, even on a replaced "
         "slot.\n"
         "- Clips under a second (a sixth of one Batman card's 6331, down to one-frame "
         "stills) show milliseconds, like 0:00.033, not an empty-looking 0:00. The "
         "preview shows their first frame."),
        ("Compare report",
         "More > **Export compare report (CSV)…** saves a row for every replacement, "
         "every random clip and every mode's row of a shared clip, beside the game's "
         "own clip it plays in place of.\n\n"
         "- Both lengths in seconds to two decimals, the difference, and the length it "
         "will have on the card after Write (the stock length when Trim / pad applies, "
         "your own when the clip goes on as-is).\n"
         "- Resolution, frame rate, frames, codec, audio and file size of each, and a "
         "note when Write cuts, pads, scales or changes the frame rate."),
        ("Size limits", [
            "How big a replacement may be depends on the game.",
            {"cards": [
                {"icon": "disk", "tone": "info", "title": "Most games",
                 "text": "**Same size or smaller** fits. Bigger is re-encoded down to the "
                         "slot's byte budget. A clip in the slot's format goes in with no "
                         "quality loss."},
                {"icon": "check", "tone": "ok", "title": "Barrels of Fun",
                 "text": "**No byte budget.** The update's offsets are rewritten around "
                         "the clip."},
                {"icon": "sd", "tone": "warn", "title": "Stern Spike 2",
                 "text": "**No byte budget per slot.** An image build puts clips on at "
                         "full size; the card's free room is the limit."}]},
            "### Stern Spike 2: room on the card\n"
            "- Full-size clips and lengthened sounds share the free room on the card's "
            "games partition. A stock 8 GB card may have only a few hundred MB.\n"
            "- **SD card size on the Write tab (Windows and Linux)** builds for a bigger "
            "SD card with more room.\n"
            "- A build that won't fit is stopped before anything is written to the card "
            "image, and says how much room it needs.\n"
            "- A clip is squeezed to its slot's byte size only on a direct SD write, when "
            "this computer can't write whole files to the card (Windows needs WSL2), or "
            "when its picked file was moved or deleted.",
        ]),
        ("Best quality from your own files", [
            "Stern Spike 2. A pick that isn't an exact match is converted, by default at "
            "the bitrate of the clip it replaces.",
            {"cards": [
                {"icon": "film", "tone": "info", "title": "Default",
                 "text": "**Stock bitrate.** Fits where the old clip was."},
                {"icon": "star", "tone": "ok", "title": "Best quality",
                 "text": "Tick **Best quality** (or toolbar **Best quality…**): each clip "
                         "gets the bits its picture needs."}]},
            "- Too big? Build for a 16, 32 or 64 GB SD card on the Write tab; a build that "
            "won't fit says so before copying.\n"
            "- Converted clips are kept, so a rebuild converts only what changed.\n"
            "- **Use graphics card** converts clips faster on an NVIDIA graphics card. "
            "On by default for Stern Spike 2 only.",
            "### Finding your original files\n"
            "Card built on another PC, or from oddly named files? **Best quality…** finds "
            "them by how they look, not by name or file type.",
            {"flow": [
                {"icon": "folder", "title": "Pick",
                 "text": "your built card, its stock card, your videos folder"},
                {"icon": "search", "title": "Find", "text": "minutes the first time"},
                {"icon": "check", "title": "Use",
                 "text": "untick any, then **Use these files at best quality**"}]},
            "- Color is told from black-and-white, and of several copies the best wins.\n"
            "- Check amber rows. \"already on the card untouched\" means a rebuild from "
            "that file won't improve the clip.",
        ]),
        ("Checking a card you already built", [
            "**Check card…** (More menu, ⋯ at the top) lists the clips on a built card "
            "image whose bitrate is low enough to look blocky. Seconds, image only, no "
            "extract.",
            {"cards": [
                {"icon": "down", "tone": "warn", "title": "Squeezed to fit",
                 "text": "Shrunk into its slot. Build an **image file** (not a direct-SD "
                         "write) with WSL working and it goes on whole."},
                {"icon": "film", "tone": "info", "title": "Just low in bitrate",
                 "text": "Your own export (only a better export helps) or an older app's "
                         "converted copy (a rebuild helps): the card can't tell."}]},
            "- Building again from your original replacement files converts at the "
            "bitrate of the clip it replaces.\n"
            "- Whole clips need room on the games partition. For many squeezed clips or "
            "a big rebuild, use **SD card size on the Write tab (Windows and Linux)**.\n"
            "- A few stock clips (long attract loops) sit under the bar by design.",
        ]),
        ("Colors (Spike 2)", [
            "### The Color column\n"
            "Each replaced clip shows a palette: click it to attach or detach the color "
            "profile. Select several clips and pick a profile in the **Colors** bar to give "
            "it to all of them.",
            {"cards": [
                {"icon": "palette", "tone": "ok", "title": "Green",
                 "text": "Color profile attached: the individual files profile is baked "
                         "in at build (re-encoded)."},
                {"icon": "palette", "tone": "err", "title": "Red",
                 "text": "No color profile attached: goes on as it is."},
                {"icon": "lock", "tone": "info", "title": "Blue lock",
                 "text": "The game's own clip, never changed. **Advanced** on the toolbar "
                         "gives it a palette; detaching puts the original back."}]},
            "Under each player, **Original** (or **Replacement**) and **With its color "
            "profile** switch that player between the clip as it is and the clip through "
            "its color profile, attached or not, as a Compare player does. Only the "
            "player changes; the palette is what attaches it.",
            "The player of the file a profile is attached to opens on **With its color "
            "profile**, and turns to it when you change that profile in the **Colors** "
            "bar: the Replacement player for a replaced clip, the Original player for a "
            "game's own clip (its Replacement player stays empty).",
            "Select several rows (Ctrl-click, Shift-click) with the **Colors** bar open "
            "and a profile you pick goes to every one of them that is not locked, each "
            "attached.",
            "To keep a copy on your PC, right-click a row (or several) and pick **Save "
            "this clip with its color profile…**: the clips are saved to a folder you choose with "
            "their color profile baked in.",
            "### Preview colors\n"
            "Switches above the players show the clips as the machine will (preview "
            "only; no re-encode), drawn the same way Scenes draws a picture, color ranges "
            "and curves included, while they play. All off is your PC's own colors; "
            "click a name to open it on the Color profile tab.",
            {"flow": [
                {"icon": "image", "title": "Whole screen", "text": "the overlay"},
                {"icon": "palette", "title": "Individual files",
                 "text": "picks with a color profile attached"},
                {"icon": "eye", "title": "Machine screen",
                 "text": "every clip, unless the gear menu lets unattached files skip it"}]},
        ]),
        ("Compare clips", [
            "Select up to four rows (Ctrl-click, Shift-click) and press **Compare**: "
            "they play side by side, big, beside the **Colors** bar. One clip shows its "
            "Original beside its Replacement.",
            "- Click a clip: the Colors bar changes that clip's profile, and you see it "
            "against the others as you move a slider or pick a profile (Spike 2).\n"
            "- The clip you clicked is the one you hear; the others are muted.\n"
            "- **Play all**, **From the start** (every clip from its first frame, in "
            "step) and **Loop**. Each clip can switch between Original and Replacement.\n"
            "- A game's own clip is marked on its player: **Locked**, or with **Advanced** "
            "ticked at the top of Compare, **Game's own clip** and a palette under it. "
            "Attach its color profile there and the player turns to **With its color "
            "profile**.\n"
            "- **Close** or Esc goes back to the list.",
        ]),
        ("Which mode plays a clip (Spike 2)", [
            "The **Played in** column names the battles, multiballs and other modes of the "
            "game that play each clip, read from the card's game program (Stern titles "
            "whose modes the app can tell apart, such as Godzilla). The list beside "
            "**All / Changed / Unchanged** shows one mode's clips only.",
            "Some modes share a clip: on Godzilla, the battle vs Gigan and the Ghidorah and "
            "Gigan tag team play two of the same clips. Such a clip has a **row for each "
            "mode**: the second row (marked ↳) says **Same clip as** the first until you "
            "choose a replacement in it.",
            {"flow": [
                {"icon": "film", "title": "Find",
                 "text": "the mode's own row of the clip (↳)"},
                {"icon": "check", "title": "Choose",
                 "text": "a replacement in that row"},
                {"icon": "copy", "title": "Build",
                 "text": "only that mode plays it"}]},
            "- That mode's clip goes on the card as a new clip, so it needs an **image file** "
            "build (a direct-SD write leaves it out); the other mode keeps the clip it had.\n"
            "- Clear the replacement and the row is the **Same clip as** the first again.\n"
            "- **Not played**: nothing in the game asks for the clip, so the machine never "
            "shows it; a replacement there changes nothing. Untick **Show unused** in the "
            "toolbar to leave those clips out of the list.",
            "**Sounds with a clip** (Spike 2): under the panes, the sounds the game plays "
            "with the clip, read from its program: kept with the clip, asked for right after "
            "it, or named after it. Each is named by its file in the project's audio folder; "
            "its play button plays it there, and its name shows it on the **Audio** tab. A "
            "clip with none of those lists the sounds that may be its (named like it, or "
            "asked for in the same part of the program). A sound the game picks at random, "
            "or a clip's own audio track, is not listed.",
            "**A clip's song** (Jersey Jack and others): a song clip carries no sound of its "
            "own; the game plays the song from a separate file. Above the players the Video tab "
            "names that file on one line (hover **Song:** for how it was matched): a sound in the "
            "project named after the same song, both at least "
            "30 seconds long and about as long as each other. Tick **Play it with the clip** "
            "and it plays along with either player, following its pause, seek and stop, so the "
            "clip looks and sounds the way the machine shows it.",
            "**When it plays** (Spike 2): what the emulator saw the game do with each clip. "
            "Play a game on the **Emulate** tab and the playfield window's **CLIPS** list "
            "names each clip as it plays, with the switch made just before it (**after "
            "RIGHT RAMP**) and **loops** when the game starts it again each time it ends. "
            "The Video tab keeps what was seen for the project, so a battle's clips can be "
            "told apart by their shots. The words the game draws over a clip are on the "
            "game's screen while it plays.",
            "The same column also says what the card's game program shows about a clip, with "
            "no emulator run: **In turn with 2 others** (the game plays a set of clips one "
            "after the other, each time the moment comes), **1 of 6** (one of a set it picks "
            "from as it plays) and **loops** (it asks for the clip as a loop). Which shot "
            "starts a clip is only known from the emulator.",
        ]),
        ("Save and load settings",
         "**More > Save settings to a file…** keeps this tab's picks, ticks and options; "
         "**Load settings from a file…** puts them back, on this card or another. Slots "
         "the file doesn't set keep theirs, slots this card lacks are skipped. The file "
         "names your files, it doesn't hold them."),
        ("Scene editor", [
            "The **Scenes** tab draws a scene as the machine does, at one moment, and you "
            "edit it in place. Needs the scene's tree (Extract or **Re-read from card…**). "
            "Edits keep themselves; nothing to save.",
            "### Select and move\n"
            "- Click it in the preview or under **Layers**. Ctrl-click (Cmd on a Mac) "
            "adds or removes; Shift-click in Layers takes a range.\n"
            "- After a click in **Layers** or **Contents**, Up and Down pick the row "
            "above or below (Shift+Up/Down in Layers takes a range).\n"
            "- Drag to move, drag a corner to resize, arrows to nudge (Shift: 10 px).\n"
            "- **Fan out**, by the preview, spreads the layers apart so you can see what is "
            "under what. Click a layer to pick it and the scene folds flat again.\n"
            "- **Snap** under the preview: **Snap to grid** (pick the **Grid size**) and "
            "**Snap to other parts** pull what you drag onto the grid, or onto the edges and "
            "middles of the other pictures, lines of text and the screen, a pink line showing "
            "where. **Snap with** picks the point that snaps: **Auto** (any edge or the middle) "
            "or one of nine (Top left to Bottom right). Hold **Alt** while dragging to place it "
            "freely.\n"
            "- A resize keeps the layer's X and Y (its top-left stays put); **Resize from** "
            "under **Keep its shape** switches it to **Middle** to grow and shrink from the center.\n"
            "- Drag a row in **Layers** above or below another to re-order it; drop an "
            "added layer on a group's row to move it into that group. The game's own "
            "layers stay in their group.\n"
            "- **Ctrl+Z** undo, **Ctrl+Y** or **Ctrl+Shift+Z** redo.",
            "### The panel\n"
            "- Position, size (**W px / H px**), **Turn °** (clockwise; 90° buttons; your own turn, on top of any turn the game gives it, which the panel names under it), "
            "tint and opacity, hide, and layer order (later draws on top).\n"
            "- A picture shows its size and scale; **Draw 1:1** draws it pixel for pixel.\n"
            "- Text: a corner or **W px / H px** resizes its box and the words wrap inside "
            "it; **Size %** scales the words.\n"
            "- Text: **Font controls** opens the **Font** bar on the right edge: "
            "the line's font and **Size** (the sizes the scene was made at draw sharpest), "
            "**Italic**, **Slant** and letter **Width**, letter and line **Spacing**, "
            "**Across** (Left / Center / Right) and **Up/down** "
            "(Top / Middle / Bottom) in its box, wrapping, shrink to fit and line breaks, "
            "**Fit box to text**, and **Add** / **Remove** a drop shadow, in "
            "the preview and in the game. **Font as shipped** puts the font and style back. "
            "Its **Color** gives the line a color of its own: a wheel, **Brightness**, an "
            "exact color, and **Save a copy...** / **Load...** with your **Saved** colors. "
            "The line is drawn in exactly that color and the color profile no longer "
            "changes it; **Default** puts the game's color (and the profile) back. "
            "A score panel line the game paints as it plays shows the game's colors there "
            "instead. "
            "Lines the "
            "game fills in itself on Godzilla's mode screens (a battle's title and "
            "instructions) always sit in the middle of their box and shrink to fit it; the "
            "preview shows them that way.\n"
            "- Text: most text is a font "
            "with baked-in colors, so **Tint** recolours it.\n"
            "- Text the **game fills in** as it plays (a jackpot or award title, a "
            "battle's name) has a gear on its Layers row and a teal dotted outline when "
            "you hover or pick it; the "
            "words on the card are a stand-in for the game's own line. Hover the gear to "
            "see which line (or which mode) fills it; its **T** finds that line on the "
            "Text tab, where the words are changed. The box's size, place and font set "
            "here hold for whatever the game puts in it.\n"
            "- A line the **game paints** in its own colors (the score panel) has a violet "
            "brush on its Layers row and a violet dash-dot outline when you hover or pick "
            "it. The Selected panel's **Filled in by the game** and **Painted by the game** "
            "bars light up for the line you pick and say \"Not this one\" otherwise; "
            "controls that don't apply to it are grayed. Until the project's card has been "
            "read for the boxes the game program names, the Filled-in marks are guesses and "
            "the bar says so: **Re-read from card** there reads them.\n"
            "- A project extracted from a card a Write had already changed says **From a "
            "written card** (or **From a modified card**) beside Revert: As shipped and "
            "Reset go back to that card, so pictures and text that Write added stay. Layers "
            "it hid can be put back with their red stop sign.\n"
            "- **Picture…** and **Text…** add new items.",
            "### Moment and switchable parts\n"
            "- **Moment** picks the point in the timeline; Play runs it, Stop goes back.\n"
            "- **Switchable parts** previews each look the game's code picks between "
            "(which monster Battle Select shows). Preview only.\n"
            "- A layer drawn in only some of a part's looks names them on its Layers row "
            "(the Planet X map's icons: Loop, Select, Destroyed, each in the same place). "
            "Select it and **Show this look** switches the part to that look.\n"
            "- A grayed layer isn't drawn at this moment: click it to show and edit it. "
            "Edits hold at every moment.",
            "### Animating a picture you added\n"
            "Select a picture you added and use its **Animation** box:\n"
            "- **Shows**: all the time, **between frames** (with a fade in and out, in the "
            "scene's own frames), or **like a layer of the game**: it comes on and fades "
            "exactly as that layer does. To put a picture in place of a line of words, "
            "pick that line, then hide the line with its red stop sign.\n"
            "- **Pulse** fades it down and back up, over and over.\n"
            "- **In turn**: more pictures shown one after the other in its place, a "
            "flip-book.\n"
            "- A pulse and pictures in turn keep going for as long as it shows, the scene "
            "resting on its last frame included. Play shows it moving.",
            "### Eyes and hiding",
            {"cards": [
                {"icon": "eye", "tone": "info", "title": "The eye",
                 "text": "Hides a layer **in the preview only**. **H** toggles the "
                         "selection; **Alt+click** an eye solos it."},
                {"icon": "x", "tone": "warn", "title": "Hide in the game",
                 "text": "The mark at a row's end: a green tick is in the game, a red "
                         "stop sign hidden (click to swap; with several rows selected, "
                         "all of them). Write leaves a hidden one off the card; the row "
                         "is struck through."},
                {"icon": "trash", "tone": "err", "title": "Delete",
                 "text": "**Delete** (or right-click) asks first. A layer you added is "
                         "taken out; the game's own are hidden in both. **Undo** brings "
                         "it back."}]},
            "- A new scene opens with eyes shut on layers hidden in the game; **Revert** "
            "puts eyes back.\n"
            "- Selecting shows a layer even with its eye shut; it never changes an eye.\n"
            "- A crossed-out eye: off because its switchable part shows another look. The "
            "eye turns it on in the preview.\n"
            "- The game's own parts are hidden, never deleted: its code finds them by "
            "name.\n"
            "- A row's picture button opens it on **Images**; a text row's **T** opens "
            "**Text**.",
            "### Onto the card\n"
            "- Edits are listed on **Write**. Moves, resizes, tints, hides and order can "
            "go straight to an SD card; an added picture or text needs an image build.\n"
            "- **Revert** puts a scene, or every scene, back to the last Write or as "
            "shipped: its layout, not its color profiles or replaced pictures (**Reset…** in the "
            "project menu puts those back). **Export picture…** only makes a picture for you.\n"
            "- On a running Emulate (**Apply my replaced assets on top**), edits reach the "
            "game live: most screens at their next showing, ones loaded at start (score "
            "display, Battle Select) after a restart. Untick **Include my Scenes tab "
            "edits** to run without them.",
            "### Good to know\n"
            "- An older project reads its scenes off the card the first time (about ten "
            "seconds, once).\n"
            "- Drag the dividers to resize panes; double-click resets one.\n"
            "- Zoom: Ctrl (or Shift, or Cmd) + wheel, or the zoom buttons; middle-drag "
            "to pan.\n"
            "- Rows of W's or AAA are placeholders the game fills in, like high score "
            "initials.\n"
            "- Godzilla's score panel: select a score line for four color swatches, picked "
            "as the machine shows them (**Revert** puts the game's back). The game program "
            "paints them, so Write adds a program step.",
        ]),
        ("Save and load scene edits", [
            "**Save / load edits**, at the head of the Scenes page, saves edits and the "
            "pictures they add to one .zip.",
            {"cards": [
                {"icon": "scenes", "tone": "info", "title": "One or all edited scenes",
                 "text": "Their edits and pictures. One scene also carries its Text-tab "
                         "words."},
                {"icon": "save", "tone": "ok", "title": "The whole look",
                 "text": "**Every scene with pictures, text and color profiles:** scenes, "
                         "every replaced picture, Text edits, profiles (the game's own "
                         "pictures and lines too) and overlay. Not sounds, videos or the "
                         "machine screen."}]},
            "### Loading\n"
            "- Scenes match by path, so an LE file loads on the Pro. Missing scenes and "
            "unplaceable or too-long text are left out and named; clashing picture names "
            "are renamed.\n"
            "- Every load writes a report to the project's **logs** folder: each scene "
            "loaded, kept as yours, not on this card, or starting out otherwise here "
            "(moved, resized, hidden or colored differently), and anything left out.\n"
            "- Pictures go into **Shared pictures**. Nothing is deleted or overwritten.\n"
            "- A file with the game's own pictures or lines colored unlocks them here, so "
            "they show.\n"
            "- When the file would change something you edited yourself (a scene, a "
            "picture, a line of text, the overlay, color profiles), it lists each one "
            "beside the file's "
            "and asks: **Cancel**, **Skip conflicts** (load only the rest), **Replace "
            "all**, tick the ones to replace and **Replace ticked only**, or **Revert my "
            "scenes, then load** (every scene back as the game shipped it, then the whole "
            "file). Before any of "
            "yours is replaced it saves them to a file in the project's **Backups** "
            "folder (untick that to skip it); load that file to put them back.",
        ]),
        ("Cut out the subject", [
            "Choose your clip for a slot, then press **Cut out…** to remove its background. The button shows when the game's own clip in that slot is see-through.",
            "It takes about three seconds a frame on a fast processor, and under half a second on a fast graphics card. You can close the window while it works.",
        ]),
    ],
    "Replace Images": [
        ("How it works", [
            "Pick a picture of your own for any slot, and the next build on the "
            "**Write** tab puts it on the card.",
            {"flow": [
                {"icon": "search", "title": "Scan",
                 "text": "lists the game's pictures in the folder Extract made"},
                {"icon": "image", "title": "Pick",
                 "text": "a replacement per row: almost any image format"},
                {"icon": "fit", "title": "Auto-fit",
                 "text": "scaled to the original's size and format, transparency kept"},
                {"icon": "write", "title": "Build",
                 "text": "on the Write tab: there is no separate stage step"}]},
            "- The folder is the one **Extract** made, the same one Write reads.\n"
            "- Drop an image file from your desktop or a folder on a row to make it "
            "that row's replacement.\n"
            "- Keep the original's resolution for the best result.",
        ]),
        ("Wipe: before and after",
         "**Wipe**, on the switch over the preview, lays your picture over the original: drag the line to compare them. On the **Scenes** tab, **Wipe** lays your version over the scene as it came off the card."),
        ("Search by content",
         "Tick **Search by content** and the search box also finds pictures by what "
         "they show: type *explosion*, *a red car* or a character's name. The "
         "clearest matches come first, after the ones whose name matches.\n\n"
         "The first time, PAD downloads a search model (about 210 MB) and looks "
         "at every picture and clip once. That takes a few minutes, and you can "
         "keep working. What it learned is kept in the project folder, so next "
         "time it is ready at once and only new or changed files are looked at. "
         "Everything stays on your computer. Famous characters are found by "
         "name; one the model has never seen is not, so describe it instead."),
        ("Where pictures come from",
         "The **Source** column says where a picture lives. They all replace the "
         "same way.\n\n"
         "| Source | What it is |\n"
         "|---|---|\n"
         "| File | a plain picture file on the card: menus, apron and test art |\n"
         "| Scene texture | art from the game's display scenes; many are animation "
         "frames or sprite sheets |\n"
         "| Radium | pictures inside the scene descriptions: song-title banners "
         "and the like |\n"
         "| Glyph | one letter cut out of a font (see [Fonts](#fonts)) |\n"
         "| Boot screen | the picture shown while the machine starts (SternLogo.png); "
         "an older extract needs Extract again |\n"
         "| Godot | a picture of the screens a game draws with the Godot engine "
         "(Pokemon's pokedex, battles and arenas); an older extract needs Extract "
         "again |\n\n"
         "The **Source** dropdown narrows the list to one kind; click the Source "
         "header to sort by it."),
        ("Size limits", [
            "A replacement must fit in the original slot's bytes, so the card's "
            "layout never changes.",
            {"cards": [
                {"icon": "check", "tone": "ok", "title": "Fits",
                 "text": "Drops straight in."},
                {"icon": "minus", "tone": "warn", "title": "Too big",
                 "text": "Re-compressed with fewer colors until it fits."},
                {"icon": "x", "tone": "err", "title": "Still too big",
                 "text": "Skipped: the slot is left unchanged. Use a simpler picture."}]},
            "Font and sprite atlases in scenes are the exception: they are re-encoded "
            "losslessly at the slot's exact size, with no byte limit.",
        ]),
        # PAD-2290
        ("Make a picture from a description",
         "**Make a picture…**, beside **Choose…** and on the right-click menu, paints a picture from your "
         "words. You get a few at the slot's exact size and shape. Pick one and it becomes the replacement.\n\n"
         "- Say what is in the picture, then the style: \"a haunted castle on a hill at night, full moon, comic "
         "book art\". English works best.\n"
         "- It is good at places, creatures and characters. A short word or two in quotes often works; long texts, "
         "logos and exact shapes don't.\n"
         "- The first time, PAD asks to download the picture maker (5 to 6.5 GB, once). A stopped download carries on "
         "where it was. After that it works without the internet, and nothing is ever uploaded.\n"
         "- A graphics card with 4 GB of memory or more paints the pictures, four at a time, usually in a few "
         "minutes. Close games first.\n"
         "- Without such a card the processor paints two at a time. That can take 10 minutes or more for each "
         "one, and needs about 6 GB of free memory.\n"
         "- If the graphics card fails, the processor takes over. **Use the graphics card again** gives the card "
         "another try.\n"
         "- It needs 8 GB of memory, and Windows, a newer Linux such as Ubuntu 24.04, or a Mac with an Apple "
         "chip and macOS 26.\n"
         "- You can close the window while it paints. **Make a picture…** opens it again.\n"
         "- **Keep the original's see-through shape** makes the new picture see-through in the same places as "
         "the game's own. It shows only where the original has see-through parts, and is on by default.\n"
         "- **Make 4 more** (or **Make 2 more**) adds different ones from the same words, or from new ones.\n"
         "- The picture you use is saved in the project's **Made pictures** folder.\n"
         "- The graphics card paints a full-screen picture at its real size. The processor paints smaller ones and "
         "makes them bigger, so they look softer.\n"
         "- Sexual pictures are refused."),
        # PAD-2666
        ("Repaint a picture: a new style, or one thing changed",
         "**Repaint…**, beside **Make a picture…** and on the right-click menu, changes the picture that is there. "
         "You get two versions at the slot's exact size. Pick one and it becomes the replacement.\n\n"
         "- **New style** repaints the whole picture. Name the style and what is typical of it: \"comic book, bold "
         "ink outlines\". Everything stays in its place. Small lettering can come out wrong.\n"
         "- **Change one thing** removes or swaps something: \"remove the logo\". Drag a box around it on the "
         "picture. Only the picture in and around the box can change. Without a box, small things can be missed and "
         "other parts can change too.\n"
         "- To give several pictures the same style, select them and right-click one. A group's right-click menu "
         "has it for the whole group. Each picture gets one version, and one **Undo** takes them all back.\n"
         "- You can stop a set and start it again with the same words: it goes on with the pictures still to do. "
         "Closing the app loses what you have not used yet.\n"
         "- The processor paints, also on a PC with a graphics card. That can take 5 to 20 minutes for each "
         "picture, and needs about 6 GB of free memory.\n"
         "- The first time, PAD asks to download what is missing. Nothing is uploaded.\n"
         "- Sexual pictures and undressing people are refused."),
        # PAD-2781
        ("Use a clip: a video or GIF as a dot-matrix animation",
         "On a dot-matrix game, select any picture of an animation and press **Use a clip…**. Pick a video or GIF, the stretch and the part of the picture, and check the dots. **Use these pictures** replaces the whole animation, and one **Undo** takes it back."),
        ("Sharpen with AI (small pictures)",
         "A picture smaller than its slot is made bigger, and can look soft on the machine. "
         "**Sharpen with AI**, under the preview, redraws it with sharper edges first.\n\n"
         "- It is offered only where your picture is smaller than its slot. Off by default.\n"
         "- The first time, PAD asks to download the tool (Real-ESRGAN, about 45 MB). It runs on this "
         "computer's graphics card, and your files are not sent anywhere.\n"
         "- Fine detail is guessed: small faces and lettering can change. **Wipe** lays your picture as picked "
         "over the sharpened one: drag the line to compare them.\n"
         "- **Imported size** keeps a picture as small as it is, so ticking this turns that off.\n"
         "- If it can't run on this computer, the build makes the picture bigger the plain way and the log says why."),
        # Simon (2026-11-21): written for the screen, not "as big as possible"
        ("A bigger picture (Spike 2)",
         "On Stern Spike 2 a picture inside a game scene (Source **Radium**, not a "
         "font) can keep its own size and shape, e.g. a longer name banner or "
         "high-resolution art.\n\n"
         "- **Imported size** (under the preview, and its column) is on for every new pick: "
         "your picture is placed full size where the original was. Scale and move it "
         "on the **Scenes** tab. Off, it is squeezed into the original's pixels.\n"
         "- Your file stays full size in the project, however big it is.\n"
         "- The Write puts it on the card at the most the screen ever shows it: its "
         "place on the screen times the biggest zoom the scene gives it, with your "
         "layout as it is now (the **Current** and **Written** columns). A bigger "
         "picture would not look sharper, and can look grainy, since the game shrinks "
         "pictures without smoothing.\n"
         "- A written card holds those sizes: keep your own artwork, since extracting "
         "the card again gives the reduced pictures.\n"
         "- Needs an image build, not a direct SD write.\n"
         "- A few pictures can't change size (font atlases, for one): the build "
         "squeezes those to the original size and the log names each.\n"
         "- Tested in the PC emulator; no machine has run one yet."),
        ("Color column (Spike 2)", [
            "Every row has a Color mark saying whether a color profile goes into "
            "that picture when you build.",
            {"cards": [
                {"icon": "palette", "tone": "ok", "title": "Green palette",
                 "text": "Attached: the Color profile tab's individual files profile "
                         "is baked in."},
                {"icon": "palette", "tone": "err", "title": "Red palette",
                 "text": "Not attached: it goes on the card as it is."},
                {"icon": "lock", "tone": "info", "title": "Blue lock",
                 "text": "The game's own picture: never changed."}]},
            "- The box under the preview does the same as the palette.\n"
            "- Select several pictures (Shift-click or Ctrl-click) and pick a profile in "
            "the **Colors** bar: all of them get it, attached.\n"
            "- **Preview colors** over the panes draws them as the machine shows them, "
            "and each pane has **Original** / **With its color profile**. Only the "
            "preview changes.\n"
            "- **Compare** puts up to 4 selected pictures side by side beside the "
            "**Colors** bar. Click one: the bar changes its colors while you see the "
            "others.\n"
            "- Open the **Images** padlock under Advanced to give the game's own "
            "pictures a palette too. Detaching one, or locking again, puts the "
            "original back.\n"
            "- To keep a copy on your PC, right-click a row (or several) and pick "
            "**Save this picture with its color profile…** (or **More**): the pictures are saved "
            "to a folder you choose with their color profile baked in.",
        ]),
        ("Replace from folder", [
            "**Replace from folder…**, beside the project folder, gives each file in "
            "a folder of your own to the slot with its name, all in one go.\n\n"
            "- Names pair whatever the file type or capitals (a .png pairs with the "
            "card's .jpg). Subfolders count: when two slots share a name, put the "
            "file in a folder named like its slot's.\n"
            "- Scene pictures and font letters carry a fingerprint of their card, so "
            "another card's copies can't pair by name: **Transfer Mods to New "
            "Version** on the Mod Pack tab carries them over by content.\n"
            "- They come back as ordinary picks in the Replacement column. The log "
            "names files left out: named like no slot, like several, or sharing a "
            "name with another file.",
            {"note": "Keep your files outside the project folder. It holds the card's "
                     "own files, so choosing it, or anything inside it, is refused."},
        ]),
        ("Find originals", [
            "**Find originals…**, beside **Replace from folder…**, finds the files "
            "your picks were made from in a folder of yours, by how they look: the "
            "names, the size and the file type don't matter.",
            "- For picks that are copies off a card, like the ones **Transfer Mods to "
            "New Version** takes from an extract of a built card. Those were squeezed "
            "into the card's format once already; with your own files picked instead, "
            "the next Write converts from them.\n"
            "- Every pick on the tab is looked for, and every slot a build changed on "
            "disk with no pick left. Files inside an extract are copies off a card and "
            "are never offered.\n"
            "- Where the folder has the same picture twice, the biggest best copy is "
            "used. A color picture is never taken for its black-and-white twin.\n"
            "- Each row shows the copy and the file found side by side. Glance down "
            "them: a look-alike (the next frame of an animation, the same letter "
            "from another font) can stand in when the real file isn't in the folder. "
            "Nothing changes until **Use these files**.",
        ]),
        ("See it in the game",
         "Right-click a picture > **See it in the game** starts the emulator and plays it "
         "in a running game. No card is built.\n\n"
         "- **Stern Spike 2:** the game runs with your edits. The app starts the mode that "
         "shows this picture.\n"
         "- **Stern Spike 3 and the other makers:** the app starts a ball and plays "
         "this file over the game.\n"
         "- **The message on the Emulate tab** says what is playing, or why it "
         "could not be played."),
        ("Clearing and undo", [
            "Your picks are saved in the project folder itself, so they survive "
            "closing the app (even with another card picked on Extract) and never "
            "disappear on their own.\n\n"
            "- **Some:** select rows (Shift-click a range, Ctrl-click one more) and "
            "right-click. Sort by Replacement to bring your picks together.\n"
            "- **All:** **Clear replacements…** in the More menu (the ⋯ button at the top).\n"
            "- **The same picture again:** **Clear replacements identical to the "
            "original…** in the same menu compares each pick with the game's own "
            "picture, pixel for pixel, and clears the ones that are the same picture "
            "(a file saved again counts), color correction on or not. It says how "
            "many before it clears.\n"
            "- **One animation:** its scene group's right-click menu.\n"
            "- **Undo** and **Redo** at the top (Ctrl+Z; Ctrl+Y or Ctrl+Shift+Z) take back "
            "or repeat your last changes: picks, clears, Keep size and the color switches. "
            "The list scrolls to the picture that changed and marks it.\n"
            "- **One slot:** right-click it to drop a pick not built yet, or revert a "
            "file already changed.\n\n"
            "A slot a build (or Emulate's Start) already wrote gets the card's own "
            "file back too, so the list, the next build and the emulator agree. Your "
            "own files are never touched.",
            {"note": "A slot changed another way (a file copied over it by hand, or "
                     "a build from before the app kept an original) keeps what it has: "
                     "**Revert all changes…** on the Write tab restores those."},
        ]),
        ("Scene groups and search",
         "**Group by scene** nests each picture under its scene or animation, in "
         "play order.\n\n"
         "- Right-click a group to give every frame one replacement, blank the "
         "animation (transparent), clear its picks, or rename it (factory names "
         "like `unnamed_instance_14` say little; yours is kept and searchable).\n"
         "- **Play animation** shows the whole animation at the game's speed, the "
         "original beside yours.\n"
         "- **Search** matches a file name or any scene a picture is in (name, your "
         "rename, id or hash), so a hit may not have the words in its file name: "
         "Group by scene shows which scene matched."),
        ("Fonts", [
            "A font is a grid of letters (an atlas) the game draws text from. Three "
            "ways to change one:",
            {"cards": [
                {"icon": "image", "tone": "warn", "title": "The whole grid",
                 "text": "Restyle it, but keep every letter in place: the game cuts "
                         "fixed boxes, so a moved letter scrambles the text."},
                {"icon": "edit", "tone": "ok", "title": "One letter",
                 "text": "Source **Glyph**: one picture per letter (e.g. `U+0041 A`), "
                         "put back in its exact box."},
                {"icon": "text", "tone": "info", "title": "A desktop font",
                 "text": "**Fonts…** > **Import font file…** fits a TTF or OTF: every "
                         "letter fits its box, on the baseline, ink color matched."}]},
            "### The Fonts window\n"
            "- Type your own text to see it in the real letters and the game's "
            "spacing, pending edits included.\n"
            "- **Apply** writes the letters (build on Write as usual). **Revert font**, "
            "**Revert all fonts** and **Undo** (one write) go back.\n"
            "- A typeface is baked per size and per scene, so rows read \"copy 2 of "
            "3\". The tick by the buttons makes Apply, Blank font and Revert font "
            "reach every copy.\n"
            "- An outline font (black, behind the letters) is named above the "
            "buttons; **Remove it** blanks it only in this font's scenes.\n"
            "- **Outline**: your own border in pixels (0 for none). **Letter width**: "
            "narrower letters, for a gap between ones that touch.\n"
            "- **Blank font** erases a font's letters (how a shadow font goes). It "
            "asks first, and Revert font undoes it in one go.\n"
            "- **Behind** puts the preview on something other than black.\n"
            "- **Color** repaints the letters on Apply, no font file needed. The scene "
            "multiplies it (the line under the controls names the scene colors): a "
            "font a scene tints black stays black.\n"
            "- Fonts under 30px are marked \"tiny\": a desktop font rarely survives "
            "that small.",
        ]),
        ("Scenes tab",
         "The **Scenes** tab lists every scene with the pictures, fonts and text it "
         "is built from, and previews it as the machine draws it, with your "
         "changes. A picture's right-click **Show scene contents…** opens it there.\n\n"
         "- Double-click an item to jump to its row here, in Fonts or on Replace Text.\n"
         "- Click a heading to sort: image count finds big scenes, Video the ones "
         "with a clip.\n"
         "- **Screen** shows a mode's screens (intro, awards, victory) one at a time; "
         "◀ ▶ step through. **Speed** overrides a moving scene's own frame rate.\n"
         "- **Behind** sets a light backdrop or checkerboard, to see black borders.\n"
         "- **Re-read from card…** re-reads only the layouts off the Extract tab's "
         "card, leaving your pictures and fonts alone (a full re-extract overwrites "
         "them). When that card is not the one the project was extracted from, it "
         "offers the project's own card instead.\n"
         "- **Export picture…** saves a PNG; on a moving scene, **Export video…** "
         "saves an MP4 (needs ffmpeg). **Export all pictures…** / **Export all "
         "videos…** do every listed scene into a folder, in the background, never "
         "overwriting a name already there."),
        ("Text in a scene",
         "Right-click a line in the Scenes **Contents** list to change how that one "
         "scene draws it. The preview follows each change.\n\n"
         "| Item | What it does |\n"
         "|---|---|\n"
         "| Text color… | the line's real color (the font is white so the scene "
         "can tint it) |\n"
         "| Move… | shifts the line's box by the pixels you type |\n"
         "| Alignment | Left, Center or Right |\n"
         "| Font size… | a percentage of this scene's size; shrinking is lossless, "
         "past the master art it blurs |\n"
         "| Blank this font | in this scene, or everywhere (one atlas serves every "
         "scene: prefer this scene) |\n\n"
         "- An edit reaches every keyframe of the line, outline included.\n"
         "- A size change resizes every other line in the scene in that font; the "
         "log names them when you write.\n"
         "- **Back to the original layout** drops the edit. Nothing reaches the card "
         "until Write, which lists these with your other changes.\n"
         "- The words: pick the line in the preview and type them in **Words** under "
         "Selected, or change them on Replace Text. It is the same edit either way, and "
         "the preview draws it at once (\"shows: …\", \"(not built yet)\").\n"
         "- To proof-read every line, leave the search box empty and press its ▲ ▼ (or "
         "the ones beside Words): each line of text of every scene is picked in turn, "
         "where it sits. Typed words narrow it to the lines with them."),
        ("Save and load settings",
         "**More > Save settings to a file…** keeps this tab's picks, ticks and "
         "options in one small file. **Load settings from a file…** puts them back, "
         "on this card or another one.\n\n"
         "- Slots the file doesn't set keep what they have; slots this card doesn't "
         "have are skipped.\n"
         "- The file only names your pictures, it doesn't hold them."),
        ("Cut out the subject", [
            "**Cut out…** beside **Choose…** removes your picture's background. The subject stays and everything around it turns see-through.",
            "**Use as replacement** puts the cut picture in the slot. Your own file is not changed.",
        ]),
    ],
    "Replace Text": [
        ("Scan and edit", [
            "Change the words the game shows on its display.",
            {"flow": [
                {"icon": "search", "title": "Scan",
                 "text": "loads the editable lines from the project folder Extract made"},
                {"icon": "edit", "title": "Edit",
                 "text": "pick a row and type; the original stays beside it"},
                {"icon": "write", "title": "Write",
                 "text": "edits save at once and go onto the card at the next Write"}]},
        ]),
        ("Scene text vs game-program text", [
            {"cards": [
                {"icon": "scenes", "tone": "info", "title": "Scene text",
                 "text": "Lives in a scene file; the Scene column names it."},
                {"icon": "gear", "tone": "info", "title": "Game-program text",
                 "text": "Drawn by the game code itself: titles, battle names, award "
                         "lines. The Scene column reads **game program**."}]},
            {"note": "A scene's line is often a placeholder the code writes over. Where "
                     "the app can tell the game writes a line itself, that scene line is "
                     "locked (Apply to every scene and Replace everywhere skip it): "
                     "edit its game-program row instead. If a line still shows the old "
                     "words on the machine, do the same.", "kind": "tip"},
        ]),
        ("Length limits", [
            "The **Max** column is each line's budget in bytes (letters). A row reading "
            "**96 (grows)** can take up to 96.",
            "| Edit | What happens |\n"
            "|---|---|\n"
            "| Same length or shorter | Padded and patched in place |\n"
            "| Longer scene text | The scene file is rewritten at the new length. "
            "Its box doesn't grow, so check it in the Scenes preview |\n"
            "| Longer game-program text | Placed in a new area of the game program, "
            "with everything that used the old line pointed at it |\n"
            "| Over the budget | Refused, with the reason |",
            "- Longer lines need the card built as an image (the Linux filesystem "
            "driver, as full-size videos do). A Direct-SD write skips them, names why, "
            "and writes everything else.\n"
            "- A few game-program rows can't move; they keep their old budget and say "
            "so when an edit is refused. The build checks every line against the card.\n"
            "- A grown Spike 2 game program has booted on a real machine. A scene rewritten "
            "longer is proven in the PC emulator only.\n"
            "- To keep every line at its original budget, untick **Advanced: grow the "
            "game program / a scene for longer text** on the Write tab.",
            {"note": "Keep your stock card to hand when you write longer lines.",
             "kind": "warn"},
        ]),
        ("Replace everywhere",
         "**Replace everywhere…** (beside Search, and on the right-click menu) is "
         "find-and-replace over the whole list.\n\n"
         "- Every row whose ORIGINAL holds the words gets the change, so EBIRAH to "
         "BIOLLANTE reaches the battle title, its name row and the settings caption "
         "in one go.\n"
         "- Match case is on by default (the originals are upper-case).\n"
         "- It counts matching rows as you type. Rows that would go over budget are "
         "listed, not changed, so you can shorten them by hand.\n"
         "- Opened from an edited row, it fills in the word you changed."),
        ("Translate", [
            "**Translate…** proposes German, French, Spanish or Italian words for every line on the display.",
            "- Pick the language and press **Translate**. Type over any line you want to change.\n"
            "- Only ticked lines are used. Lines the app is not sure of start unticked, and the note beside each says why.\n"
            "- A line too wide for its place is shortened or drawn smaller. If it still does not fit, it starts unticked.\n"
            "- **Use lines** puts the ticked lines on this tab. To take one back, untick it and press the button again.\n"
            "- The first time, the language is downloaded. After that it works offline, and nothing is sent out.",
        ]),
        ("Names inside a longer line",
         "Some names are only the tail end of a longer line: EBIRAH is the end of "
         "GODZILLA VS EBIRAH. That tail gets its own row.\n\n"
         "1. Edit BOTH rows.\n"
         "2. Make the long line END with the new name: GZ VS BIOLLANTE and "
         "BIOLLANTE.\n\n"
         "The app moves the pointer for you. If the two don't agree, the build log "
         "says so and leaves that line alone."),
        ("Which mode shows a line (Spike 2)",
         "The **Shown in** column names the battles, multiballs and other modes of "
         "the game that show each game-program line, read from the card's game "
         "program (Stern titles whose modes the app can tell apart, such as "
         "Godzilla).\n\n"
         "- A line several modes show has a **row for each mode** under it "
         "(marked ↳). Left blank, that mode shows the line's text; given its own, "
         "only that mode shows it.\n"
         "- Two lines that read the same are one row until then: on a card where the "
         "Gigan and Megalon battles' awards were both renamed to the same words, "
         "each battle gets its row back.\n"
         "- When other modes share the string, a mode's own text is a copy placed "
         "in a new area of the game program, so it needs the card built as an "
         "image, like longer lines."),
        ("Apply to all",
         "**Apply to every scene with the same original text** makes the same edit "
         "everywhere that exact line appears (many lines repeat once per scene)."),
        ("Seeing the line in its scene",
         "**Show in Scenes…** (also on the right-click menu) opens the Scenes tab on "
         "the scene that draws the line, with the line picked out: its font, color "
         "and the art behind it.\n\n"
         "- Your edits show there before anything is written (the Contents row says "
         "\"(not built yet)\"), so you can check a longer line fits its box.\n"
         "- A game-program line opens on the screen whose own text reads the same "
         "(a closing ! . or ? aside): the game puts its line in that box as it runs, "
         "so the box's words are a stand-in and the preview shows your edit there. "
         "When several screens hold it, the Scenes search lists them all.\n"
         "- A line no screen's text reads like, but whose **Shown in** names a battle or "
         "other mode, opens on that mode's screens (the Scenes search finds a screen by "
         "the name of the mode that shows it), on the box the game program names for "
         "that screen, else the one that fits the line best: an award line in the award "
         "box, whose own words may be the battle's name.\n"
         "- Other game-program lines have no screen to show."),
        ("Narrowing a big card down",
         "- **Search** finds words in a line or your new text. Typed as **in:** and a "
         "mode's name (in:gigan), it lists the game-program lines that mode shows, "
         "as the **Shown in** column names them.\n"
         "- **Show:** All, Changed or Unchanged. Unchanged is what you haven't done "
         "yet.\n"
         "- **Scene:** the game program or one scene file, each with its line count.\n"
         "- Both are remembered with the project, so you come back to the same view."),
        ("Undo and redo",
         "**Undo** and **Redo** at the top (Ctrl+Z; Ctrl+Y or Ctrl+Shift+Z) take back or "
         "repeat your last changes to the words. The list scrolls to the line that "
         "changed and marks it."),
        ("Naming a scene",
         "Spike 2 scene folders have meaningless hash names. Right-click a row, then "
         "**Name this scene…** to give it your own. It shows in the Name column, the "
         "Scene list, and on the Replace Images tab for that scene too."),
        ("Save and load edits",
         "**Save / load** saves every line you changed to a small file and loads it "
         "onto the same lines of this card or another. Text too long for that card "
         "is skipped."),
    ],
    "Color Profile": [
        ("What it does", [
            "A color profile corrects this project's colors: each channel's middle "
            "shades and level, the color strength and the shadow lift. **No change** "
            "leaves the colors alone. There are three profiles:",
            {"cards": [
                {"icon": "image", "tone": "ok", "title": "Individual files",
                 "text": "Spike 2: baked into only the replaced files it is attached to. "
                         "Other machines: the one profile, corrects the replaced files "
                         "when staged."},
                {"icon": "eye", "tone": "warn", "title": "Machine screen",
                 "text": "Spike 2, preview only: what your machine's screen does. "
                         "Never on the card."},
                {"icon": "sun", "tone": "info", "title": "Whole screen overlay",
                 "text": "Spike 2, under Specialized: the game draws everything "
                         "through it, its own art too."}]},
            "On Spike 2 the tab opens on **Adjust individual files**. The whole "
            "screen overlay is specialized, so it has its own button at the right, "
            "shown only on machines that can draw one.",
        ]),
        ("Machine screen box",
         "Every mode has a **Machine screen** box above the preview.\n\n"
         "- Ticked, every preview shows ALL files through the Machine screen, after "
         "their own color profiles: Scenes, the Images tab, the Video tab's players, "
         "and this tab's preview, whose right side then says **On the machine**.\n"
         "- It is the same switch as Machine screen under Preview colors on those "
         "tabs, all at once.\n"
         "- Only the previews change. Nothing is written to the card."),
        ("Make your own profile",
         "The **Make your own profile** card, under Adjust:\n\n"
         "1. **Download test card...** saves the test card as a PNG. Put it in a "
         "scene, build, show it on your machine and photograph the screen.\n"
         "2. **Download AI template...** saves a profile file whose notes explain "
         "every number, the order they are applied in, their limits and the test "
         "card's exact colors. Hand it to an AI with the photo and the test card, "
         "or fill it in yourself.\n"
         "3. **Load a profile file...** puts the finished file onto the profile on "
         "show, the same as **Load...**."),
        ("Starting points and preview",
         "Pick a starting point, then fine-tune it.\n\n"
         "- **Recommended** is the usual start. **Black and white** suits the "
         "black-and-white playfield editions. Hover one to see how it was made.\n"
         "- Move the sliders and watch the curve graph and the preview. Drag across "
         "the preview to compare before and after (a test card, one of your Images "
         "replacements or another picture).\n"
         "- **See it in the emulator** runs this project's edits with the profile. "
         "Emulate's **Stock colors** tick leaves it out."),
        ("Part of the project",
         "- The profile is a change of this project: Write lists it as pending, "
         "and **Revert all** clears it.\n"
         "- **Save a copy** and **Load** move it between projects. Keep one per "
         "machine.\n"
         "- **Saved profiles** lists the saved copies by file name: pick one to use "
         "it. The one in use shows there, and its starting point is highlighted."),
        ("Individual files (Spike 2)",
         "The overlay reaches the game's own art too, which Stern already made for "
         "that screen. **Individual files** is a second profile, baked only into the "
         "files it is attached to. It starts from Recommended.\n\n"
         "- Attach it one file at a time in the Color column (Images, Video) or the "
         "palette in the Scenes layers, or to several selected at once.\n"
         "- **All images…** / **All videos…** under Which files gives it to every "
         "image or video that is not locked, attached. You are asked first; one "
         "Undo puts them all back.\n"
         "- The game's own pictures show a blue lock until Advanced unlocks them "
         "on the Images or Video tab.\n"
         "- Both can be on: the overlay draws over the baked files like everything "
         "else."),
        ("One profile per file",
         "Any picture, clip or picture added in Scenes can have a profile of its "
         "own.\n\n"
         "1. Click it (a row on Images or Video, a layer in Scenes) with the "
         "**Colors** bar open: **Files** shows the profile baked into it now.\n"
         "2. Pick a starting point or a saved profile, or move a slider: the file "
         "gets it as its own (and is attached if it was not).\n\n"
         "- **Same as the other files** drops it: the file then gets the individual "
         "files profile, the one this tab shows.\n"
         "- **Apply to all profiled images…** / **videos…** (Images and Video, "
         "and a picture in Scenes) gives every file there with a profile "
         "attached the shown file's "
         "profile. Files with none attached are left as they are.\n"
         "- **Apply to all images…** / **videos…** gives it to every file there "
         "that is not locked (each replaced one, and the game's own once "
         "unlocked), attached. For both you are asked first; one Undo puts them "
         "all back.\n"
         "- Hover a file or a Scenes layer to see its Color profile, or None."),
        ("Lines of text (Scenes)",
         "A line of text in the Scenes layers has a palette too, and its own "
         "profile like a file.\n\n"
         "- A line you add has its own palette. The game's lines show a blue lock "
         "until the **Text** padlock (Advanced, beside Preview "
         "colors) is opened.\n"
         "- Most fonts have white letters the scene colors, so the profile goes into "
         "the color the line is drawn in.\n"
         "- A font whose letters have colors of their own (Godzilla's orange title "
         "font) keeps them in its font pictures, which every line in that font "
         "shares, in every scene. A line in it switched on gets its own copy of "
         "the font when you build, the profile in it, so only that line changes. "
         "The copy adds to the scene, so it needs an image build.\n"
         "- To correct every line in such a font at once, attach the profile to "
         "its pictures on the Images tab; its lines' palettes then show green "
         "with a link mark, and clicking one says where its color comes from. "
         "The Colors bar's pick still gives such a line a profile of its own.\n"
         "- **Apply to all profiled lines of text…** / **Apply to all lines of "
         "text…** (and **All text…** under Which files) give the shown profile to "
         "every line in every scene. Lines already corrected through their font "
         "are left out, and the question says how many. One Undo puts them all "
         "back.\n"
         "- A profile bends the colors a line already has, so it cannot make white "
         "letters red: white is already full red, and only turning green and blue "
         "down tints it. To pick a line's color outright, use **Color** in the "
         "Scenes **Font** bar. A line with a color of its own is drawn in exactly "
         "it and the profile leaves it alone; the Colors bar's **Font text color** "
         "row shows it (or **Default**). **Apply to all lines of text…** under "
         "it gives that color (or Default) to every unlocked line in every scene, "
         "as one Undo step."),
        ("Machine screen (Spike 2, preview only)",
         "Not a correction but your machine's screen itself. It is never written to "
         "the card, and Revert all leaves it alone.\n\n"
         "- Scenes and the Video tab's players draw through it when its switch "
         "under Preview colors is on.\n"
         "- Until you set one, it is the **Recommended** screen, tuned on a real "
         "Spike 2.\n"
         "- Extra controls: **Color ranges** (one band of hues: hue, width, soft "
         "edge, hue shift, saturation, brightness; grays protected) and **Curves** "
         "(RGB, Red, Green, Blue; drag or type the points).\n"
         "- Every control has a number box and a reset. Save a copy keeps them; "
         "loaded as an overlay or files profile, they are left out."),
        ("Preview colors (Scenes)", [
            "The row under the Scenes preview draws the scene as the machine will, "
            "with a switch for each step:",
            {"flow": [
                {"icon": "image", "title": "Individual files",
                 "text": "the files it is attached to"},
                {"icon": "sun", "title": "Whole screen overlay",
                 "text": "over everything"},
                {"icon": "eye", "title": "Machine screen",
                 "text": "the Recommended one until you set it"}]},
            "- Switch each on and off to see what it does. All off is your PC's "
            "own colors.\n"
            "- Pictures, videos and test cards go through the Machine screen. Lines "
            "of text don't: they keep their own color and get only the overlay.\n"
            "- **Files with no color profile attached skip the Machine screen**, "
            "on the Color profile tab's Machine screen mode, lets red-palette "
            "files skip it, to compare them with the game's art. They still get "
            "the overlay.\n"
            "- Click a name to open that profile. Only the preview changes, never "
            "the card.",
        ]),
        ("Color profiles bar (Scenes, Images, Video)",
         "The rainbow **Colors** tab on the right edge of Scenes, Images and Video "
         "slides out this tab's controls, so you tune with the page and each "
         "file's color switch in view.\n\n"
         "- One set of profiles everywhere: a saved profile picked on Images is the "
         "one Scenes and Video use too.\n"
         "- **Overlay**, **Files** and **Machine screen** pick the profile, a dot "
         "marking those in use. Images and Video open on Files the first time.\n"
         "- **Copy** and **Paste** carry one profile's numbers (ranges and curves "
         "too) to another. **Undo** and **Redo** (Ctrl+Z, Ctrl+Y) work per profile.\n"
         "- Scenes and the Video players redraw after each move while **Show it in "
         "this preview** is ticked. The Images preview doesn't draw through "
         "profiles, so it has no such switch.\n"
         "- On Scenes the scene list steps aside: the Scenes tab on the left edge "
         "brings it back.\n"
         "- Drag the bar's left edge to resize it (double-click puts it back). Each "
         "tab remembers whether its bar was open."),
    ],
    # The Modes tab's own tips are in PREVIEW_HELP, read through sections_for;
    # the mode maker is in every copy since PAD-763 (core/preview.RELEASED).
    # The key stays so every notebook tab has an entry.
    # PAD-1554: add-ons made by other people, pulled from their author's project (webui/tabs/plugins.py)
    # PAD-2288
    "Play Statistics": [
        ("What it shows",
         "Every game your machine recorded, added up: which shots are made and missed, how long "
         "games and balls last, how scores change, and where the ball goes. It works on Stern Spike 2 and Spike 3, "
         "Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball machines. A "
         "Stern card needs to be written or sent with this app, which puts the game recorder on it. The other "
         "makers' machines record games once PAD's modes are on them.\n\n"
         "**Collect now** copies the machine's new games to this computer and counts them. The app also does this by "
         "itself when it finds the machine on your network.\n\n"
         "A shot is missed when the ball reaches its entrance and does not come out where the shot is made. A shot with "
         "no switch at its entrance shows a dash, because the machine can't tell when it is missed."),
        ("Players",
         "A Stern machine names a player in two ways: they sign in to Insider Connected before the game, or they enter "
         "initials for a high score. If someone does both in one game, the app knows those initials are theirs from "
         "then on. On the other makers' machines, type the names in.\n\n"
         "- **Pick a player** in the table or the list at the top to see only their shots, balls and scores.\n"
         "- **Change a name** in the box beside it. Two players with the same name become one.\n"
         "- **Who played** lists the games. Type a name there for anyone the machine didn't name, such as in games "
         "recorded before this version.\n\n"
         "The names stay on this computer."),
        ("One game",
         "Click a point on a chart, or a game under **Who played**, to see that game switch by switch."),
    ],
    "Retheme Map": [
        ("What it shows",
         "How much of the game your project has replaced: callouts, music, other sounds, clips, pictures and text. "
         "Below that, the same for each of the game's modes, when the app can tell which mode uses what.\n\n"
         "- **Replaced**: changed in this project, or already changed on the card it came from.\n"
         "- **Left to do**: not replaced yet, or marked Needs work.\n"
         "- **Never used**: on the card, but the game never plays or shows it. Not counted in the shares.\n\n"
         "An asset that two modes use counts in both, so the modes add up to more than the whole."),
        ("Opening a list",
         "Click any number to see those rows on their own tab. A number that adds up several kinds asks which "
         "one you want. The list stays the same while you work through it. **Show every row** closes it and "
         "puts your filters back."),
        ("Marks",
         "Right-click a row on the Audio, Video, Images or Text tab and pick **Mark as**. You can mark several "
         "selected rows at once.\n\n"
         "- **To do**: every row starts as this.\n"
         "- **Checked**: you are happy with it. It is no longer counted as left, even if you kept the original.\n"
         "- **Needs work**: it counts as left, even if it is replaced.\n\n"
         "The marks are saved in the project. They never go on the card."),
    ],
    # Simon (2026-12-16): the Themes tab
    "Themes": [
        ("What a theme is",
         "A theme is another look for the game that the operator picks in the service menu (the **Themes** "
         "row). It shows from the next power up.\n\n"
         "On American Pinball, Barrels of Fun, Spooky, Pinball Brothers and Dutch Pinball games the player picks it: "
         "with no game going, hold both flippers for 5 seconds and change the **Theme** row. It changes at once. On "
         "Jersey Jack games it is the **Theme** row under SETTINGS, CUSTOM CODE. Videos and music change at once there, "
         "pictures at the next power up.\n\n"
         "Theme 1 is the project as it is. Each other theme starts the same as theme 1 and keeps only what you "
         "change for it:\n\n"
         "- **Pictures**: choose them on the Images tab with the theme picked (**Edit pictures** takes you there).\n"
         "- **Picture colors**: a color profile of its own for a picture, in the Colors bar on Images or Scenes.\n"
         "- **Scenes**: its own version of a scene, with things moved, resized, hidden or added (**Edit scenes** "
         "takes you there). Loading a scene edits file asks which theme it goes into, "
         "or makes a new theme for it. Stern games only.\n"
         "- **Video look**: a color look over every video the game plays, such as black and white or sepia.\n"
         "- **Music**: one of the project's Music modes.\n\n"
         "A theme can hold any of these alone. A theme with only a video look, or only music, is fine."),
        ("Video look",
         "Tick **Video look** and the Colors bar opens on the theme's look. Use it as you would for a picture: "
         "presets, sliders, curves. Saturation at 0 gives black and white.\n\n"
         "The machine changes the colors as it plays each video, so the videos are not stored twice and the card "
         "is no bigger. Pictures, text and scores drawn over the video are not changed.\n\n"
         "Outside Stern and Barrels of Fun games, the Write makes a second copy of each video with the look on it. A "
         "game with more than 1.5 GB of videos gets the look on the theme's own videos only."),
        ("Music",
         "Pick one of the project's Music modes. Picking the theme in the service menu sets the **Music Mode** "
         "row to it, and the operator can still change that row afterwards. On a card with no Music Mode row, "
         "the theme's music plays. With **As the Music Mode row**, the row decides as it does without themes.\n\n"
         "Make Music modes on the Audio tab first."),
        ("Dates",
         "Tick **Show by date** on a theme and pick its first and last day. The machine shows that theme by itself on "
         "those days, every year: Christmas in December, a birthday on the day. After the last day the usual theme "
         "comes back.\n\n"
         "The ring at the top shows the whole year with every theme's dates on it. Drag a handle to change a first or "
         "last day, or drag a band to move both.\n\n"
         "- The machine looks at its clock when the game starts, so the look changes at the next power up.\n"
         "- If two themes have the same day, the one with fewer days shows. A birthday shows in the middle of "
         "Christmas.\n"
         "- If the operator picks another theme during those days, their pick stays until the days are over.\n"
         "- The machine's clock has to be right. If it was never set, no theme comes on by date."),
    ],
    "Plugins": [
        ("What it's for", [
            "Optional add-ons that other people made and publish themselves. A plugin is not part of this app: "
            "when you install one, the app downloads the version you pick from its author's own project and "
            "keeps it on this computer beside your settings. Updating the app leaves it installed.",
            "Installing a plugin puts nothing on a card. Tick it for a project, then Write: the cards you write "
            "from that project carry it. Untick it and Write again to take it off.",
        ]),
        ("Versions", [
            "Each plugin lists the versions its author has published, and offers the newest. The ones marked "
            "**tested with this app** were proven with this release of the app, and the app checks those "
            "downloads against checksums of its own. The tab says when a newer version than yours is out.\n\n"
            "- A newer version can be installed too. It is checked against its author's published checksums "
            "and is marked as not tested yet, because this page describes the tested one.\n"
            "- **Install from files** is for a computer that cannot reach gitlab.com: download the release's "
            "two .tar.gz files and its SHA256SUMS on another computer and pick all three. Only a tested "
            "version is taken this way.\n"
            "- **Remove** takes the plugin off this computer. Cards already written keep it.",
        ]),
        ("Bluetooth headphones", [
            "Made by mattlqx (https://gitlab.com/mattlqx/spike-pinball-bluetooth). It gives a Stern machine "
            "a Bluetooth entry in the game's own menus, a volume for each headset, and cabinet speakers that "
            "can go quiet while headphones play.\n\n"
            "- A Spike 2 machine needs a USB Bluetooth adapter plugged in. A stick that is Wi-Fi and "
            "Bluetooth in one does both (Realtek RTL8821CU, RTL8851BU or RTL8822BU sticks, such as TP-Link's "
            "Archer T2UB Nano or Archer TX10UB Nano): this app adds their drivers with the plugin. A Spike 3 machine uses its own radio.\n"
            "- It works on the game versions its author lists. From v0.4 it finds what it needs in the game "
            "each time the game starts, so a game program this app has changed (Music Mode "
            "rows, editions) can have the Bluetooth entry too. v0.3 knew exact game programs only and showed "
            "no Bluetooth entry on a changed one: update the plugin if that is what you see.\n"
            "- **How it works on the machine**, at the bottom of the plugin's card, shows pairing, player use "
            "and the volume controls with pictures.\n"
            "- My machines lists the plugin and its version under **From PAD on this card** when it is on a "
            "machine.\n"
            "- With remote access set up, **Put it on the machine now** puts it on the machine's card over "
            "your network, with no card to write, and **Take it off the machine** undoes that. The machine "
            "restarts either way; the game, its settings and high scores stay as they are. The open "
            "project's tick follows, so a card you write from it later matches.\n"
            "- If the Bluetooth entry goes away after the game crashed, the plugin has switched itself "
            "off. With remote access set up, **Check it on the machine** switches it back on. Restarting "
            "the game does not switch it off, except on a machine that got the plugin from an older version "
            "of this app: **Put it on the machine now**, or writing the card again, fixes that.\n"
            "- In the game: hold the left flipper in attract mode and choose Bluetooth, or open Service and "
            "choose Bluetooth with the coin door buttons.\n"
            "- Paired headphones and their settings are kept on the machine, not on the card you write.",
        ]),
    ],
    # PR #38 review: what the card does on the owner's home network (webui/tabs/network.py)
    "Network": [
        ("What it's for", [
            "Everything for a machine connected to your home network, by the same cable or Wi-Fi Insider Connected "
            "uses. Click Network and its pages show under it in the left menu. A green dot means that page's option "
            "is on. You only see the pages your machine can use.",
            "- **Score feed** sends each game's final scores to a computer of yours. Online co-op and mode boards are "
            "set up here too.",
            "- **Room lights** makes smart lights in the room dim, flash and pulse with the game.",
            "- **Speaker** lets a phone play its music through the machine while nobody is playing it.",
            "- **Wi-Fi** makes a machine on Wi-Fi join your network at the first attempt and, with a second tick, on "
            "5 GHz.",
            "- **Remote access** lets a computer of yours log in to the machine, and sends it your changes.",
            "- **Machine screen** shows the machine's own screen on this computer. The remote buttons are here. A "
            "Chicago Gaming machine has a **Remote buttons** page instead, without the screen.",
            "- **Remote buttons** press the machine's service buttons from this computer or your phone. On Jersey Jack, "
            "Spooky, Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball games they press Start and "
            "the flippers too. They are off by default. Tick them, build and install the update, and turn on remote "
            "access. Open the coin door before you press. If the game can't tell whether its door is open, the app "
            "asks you first.",
            "- **The drawn machine** beside the remote buttons shows each press. The button blinks while the machine is "
            "asked and lights when the machine takes the press. A red outline means the press was refused. You can "
            "click the drawn buttons too.",
            "- **Keep the phone and TV pages on when PAD is closed** keeps the phone page, the TV pages, score alerts, trophies, names, "
            "League night and chat votes going from a small PAD icon by the clock. Off by default. Click the icon to open PAD; "
            "a game being played carries on. Pick **Quit** in the icon's menu to stop the pages. After you restart the "
            "computer, open PAD once. Alerts about machine problems and service, and the smart plugs' schedule, still need "
            "PAD open.",
            "- **Phone page** gives you a code to scan. Your phone then shows the machine's scores, its screen and the "
            "remote buttons, on your home network only.",
            "- **Players** (Phone page) keeps a list of the people who play your machine, each with a handicap from **-3** "
            "(hardest) to **+3** (easiest). Pick saved names on the phone before a game, and each player gets their own "
            "level on their turns. A new name starts at 0. After five or more games the app can suggest a level, and you "
            "decide. On a Stern Spike 2 or Spike 3 game, tick **Handicap per player** first. On the other makers, tick "
            "**Handicap** on the Play options tab: it makes your custom modes easier or harder for each player. On Alice's "
            "Adventures in Wonderland the players pick their handicap at the machine instead.",
            "- **House rules** (machines with remote access): save sets of settings such as Family, Party and Tournament, and "
            "switch a machine from one to another with one tap. A set can hold balls per game, extra balls, ball save, tilt "
            "warnings, volume, free play and competition mode. Make the sets on **My machines**: open a machine's **More** "
            "menu and pick **House rules**. After that the sets are on the phone page too. The machine's game starts again "
            "when you switch, and its high scores stay. A Chicago Gaming game changes at once and keeps running. Write or "
            "Send its card once more first, if PAD asks for that. The app won't switch during a game. If it can't tell whether a game "
            "is on, it asks you first. Tick **Ask for a PIN on the phone page** to keep others from switching.",
            "- **Smart plug**: put any machine on a smart plug, and My machines and the phone page switch it on and off, by "
            "hand or by a schedule. It works with Home Assistant, Shelly and Tasmota plugs. PAD won't switch a machine off "
            "while a game is being played or a card is being written. If it can't tell whether a game is on, it asks you "
            "first. A schedule can't ask, so it goes ahead then. PAD has to be open for a schedule to work.",
            "- **Service log**: on **My machines**, a machine's **More** menu keeps what you did to it: cleaned, waxed, new "
            "rubbers, new balls, or a repair with a note. Set how many plays or months each job lasts, and its row says "
            "when one is due. PAD reads the plays from a machine it has remote access to. For any other one, type the "
            "number the machine shows.",
            "- **Phone alerts** send your phone a notice when someone beats a score of yours, when a game ends on a new high "
            "score, when a machine has a problem, or when it is due for service. They work away from home. Turn them "
            "on under Phone page. The phone needs the free ntfy app.",
            "- **Player names** are typed on the phone page before a game, for up to four players. The machine shows and "
            "speaks each player's name when their turn starts, and Play statistics lists the game under those names. "
            "They stay until you change or clear them. The machine needs its score feed set to this computer. Alice's "
            "Adventures in Wonderland sends the names with its scores, but does not show or speak them.",
            "- **Champion photos**: after a high score, the phone page offers to take a photo, and the machine "
            "shows it between games. Not on Chicago Gaming machines.\n"
            "- **League night** draws the matches for a night with friends. Scores fill in from each machine's score "
            "feed, and the standings show on a TV or a phone, with each round's winner shown big when the round is over. "
            "Play for points, everyone against everyone, for the best score on each machine, as a knockout, or as pin-golf: "
            "the fewest balls to reach each machine's target score. For pin-golf the score feed has to send during the game "
            "too, or you type the balls in.",
            "- **TV and topper** gives you pages for other screens, each with a link to copy. The scoreboard "
            "is for a TV: the games being played, today's best scores and the champions. The overlay is for a stream: add its "
            "link to OBS as a Browser source, and the scores, the player up, the ball and the running modes show over "
            "your picture. A champion is the best score a game has sent to this computer.\n"
            "- **Topper screen** (on the same page) is for a screen on top of the machine. Pick a video, a GIF or a picture for "
            "each moment: waiting for a game, game start, each of your modes, game over and a new high score. The screen plays "
            "the clip as the machine gets there, then goes back to the waiting clip. The clips are silent unless you turn "
            "their sound on.\n"
            "- **Trophies** are goals of your own. Pick what earns one: a score, a mode, or several games in a row. Name it and "
            "give it a picture. Each player who reaches it earns it once. The TV page fills the screen with it, and the phone "
            "page lists every player's trophies. The machine has to send its scores to this computer, and only a player whose "
            "name was typed on the phone page can earn one.\n"
            "- **Twitch chat** lets the viewers of your stream vote on what happens next in the game. They type the number of "
            "a choice in your chat. The vote shows on the machine's screen, and the winner happens in the game: one of your "
            "modes starts, the player gets an award, or the game gets harder for a moment. Type your channel's name and tick "
            "**Let chat vote**. You choose what chat can pick. While a vote is open, the page shows the time left and marks the "
            "choice in the lead. On a tie, PAD draws the winner at random. The machine needs its score feed set to this computer and "
            "sending during the game. A Chicago Gaming card also needs at least one of your custom modes. Stern Spike 1 "
            "machines, Pedretti machines and Alice's Adventures in Wonderland can't take votes.",
            "- **Machine care** has the machine's health, logs, recorded games and backups. **Read the scores** "
            "lists the machine's high scores: change the initials on one, or remove it. The machine is backed up first, and "
            "**Undo the last change** puts it back. Chicago Gaming machines keep their scores in a chip on the game board, so "
            "theirs can't be changed.",
            "Set up what you want on the first four, then Write the card. None of them changes a score: a card with "
            "only these stays on Insider Connected.",
        ]),
        ("Score feed", [
            "**Score feed** has the machine send each game's final scores to a server of "
            "your own on your network: for a high-score board on a TV, a league sheet, a home automation "
            "hub. Tick it, type your server's address, then Write:\n\n"
            "- After every game the machine posts one JSON message to the address: the game, how many "
            "played, each player's final score, and for each player who was logged in to Insider "
            "Connected their initials and their account's id (the same id every game). "
            "A game reset with Start held down mid-game is not sent.\n"
            "- The address is plain **http://**, your server's **IP address** (like "
            "`http://192.168.1.50:8080/scores`), as the machine looks no names up and does not do https. "
            "Your server answers with any 2xx status.\n"
            "- When the server is off, the machine tries three times, 10 seconds apart, then lets that game "
            "go. The game itself never waits for it.\n"
            "- Nothing goes to Stern, and no score is changed. On its own it keeps the card on Insider "
            "Connected; a game that stays off Insider Connected (one of your modes started in it, or it was a "
            "co-op game) still comes to your server.\n\n"
            "A message looks like "
            "`{\"source\":\"PAD score feed\",\"game\":\"Godzilla Premium/LE 1.16\",\"players\":2,"
            "\"scores\":[123456780,98765430],\"insider\":[\"3f2a9c1e-...\",null],...}`:\n\n"
            "| Field | What it holds |\n"
            "|---|---|\n"
            "| `game` | the game and its version, as the app names the card |\n"
            "| `port` | the same, in the app's own short form |\n"
            "| `game_number` | the games sent since the machine was switched on: 1, 2, 3... |\n"
            "| `time` | the machine's clock, in Unix seconds (null when it was never set) |\n"
            "| `players` | how many played |\n"
            "| `scores` | each player's final score, player 1 first |\n"
            "| `insider` | each player's Insider Connected account id, null for a player not logged in |\n"
            "| `names` | each player's name: the one typed on the phone page, else a logged-in player's Insider Connected "
            "initials, empty for a player with neither (left out when nobody has one) |\n\n"
            "**What your server receives (API contract)**, on the Score feed card once it is ticked, shows the "
            "whole request as the machine sends it to your address, the body laid out, every field with its type, "
            "and what your server should answer.\n\n"
            "**Also during the game** (under the address, off to start with) has the machine post each thing that "
            "happens while a game is played as well: the game's start, each ball's start and end, a change of "
            "player, the scores within a second as they change, multiballs, bonus and modes starting and ending, "
            "a tilt, and the game's end. Each message carries every score, the player up and their ball, so a "
            "stream overlay or a second screen can show the game live. The machine never waits for your server: "
            "a message it does not take straight away is dropped, and the game plays on.\n\n"
            "**Save the sample overlay...** is for people who write their own server. It saves a small server and a page "
            "to start from, and its README says how to run them. For a ready scoreboard and stream overlay, "
            "turn on the **TV and topper** page.",
        ]),
        # PAD-2575
        ("Initials with each score on Jersey Jack", [
            "Tick **Ask players for their initials** under **Score feed** to let players decide what is sent. After each "
            "game the screen asks **Send scores?**.\n\n"
            "- **To answer:** the flipper buttons pick Yes or No, and Start confirms.\n"
            "- **Yes:** each player enters a name on the game's own name page, player 1 first. A player with a high score "
            "enters it once for both.\n"
            "- **No, or no answer in 20 seconds:** the game's scores are not sent.\n"
            "- **Music:** the name page's music starts with the question and plays until the last name is in.\n"
            "- **Playfield lights:** a fire plays on them meanwhile. Under the tick, pick another effect, its color and its "
            "speed, or **No lights**.\n"
            "- **To stop it asking:** set **Score Feed Initials** to Off on the **CUSTOM CODE** page of the service menu. "
            "Every game's scores are then sent.\n\n"
            "With **Also during the game** ticked, the live scores are sent while the game is played, whatever the players "
            "answer. In an online co-op campaign, scores are sent without asking.",
        ]),
        ("Score feed on Stern Spike 1", [
            "A Spike 1 machine has no networking, so a Wi-Fi stick or a network adapter does not work in it. The score "
            "feed goes out of a USB serial adapter instead. A small board or a computer beside the machine posts the "
            "scores to your server.\n\n"
            "- **Adapter:** one with an **FT232R** chip, set to 3.3 V, in one of the machine's USB ports. A CP2102, "
            "CH340, PL2303 or FT231X does not work.\n"
            "- **Relay:** an ESP32, an ESP8266, a Raspberry Pi or a PC. Two wires go to it from the adapter: "
            "TX to its RX, and GND to GND.\n"
            "- **In the app:** tick **Score feed**, type your server's address, then Write the card. Click **Save the "
            "relay program...** and follow the README in the folder.\n"
            "- **Also during the game:** tick it to send a game's start, what happens in it and the scores while it is "
            "played. The TV page and the topper screen then follow the game live. Off by default.\n"
            "- **Initials:** tick **Ask players for their initials** and the display asks **Send scores?** after each "
            "game. The flipper buttons pick Yes or No, and Start confirms. On Yes, each player types three "
            "initials the same way. On No, nothing is sent. To stop it asking, set **SCORE FEED INITIALS** to No in "
            "the operator menu's feature adjustments.\n"
            "- **Sounds:** the game's own high score music and clicks play while it asks, and a voice says **Enter your "
            "initials** to each player. Under the tick, pick a file of your own for each sound, or **No sound**. The "
            "game's own high score page keeps its sounds.\n\n"
            "Your server gets the same message a Spike 2 machine sends, after each game. It works on every Spike 1 game "
            "but KISS, which uses that port for its topper, and Transformers The Pin.",
        ]),
        ("Score feed on Stern SAM", [
            "A SAM machine has no networking. The score feed goes out of the serial plug on its CPU board instead. A small "
            "board or a computer beside the machine posts the scores to your server.\n\n"
            "- **Plug:** **J4**, marked SERIAL A. Pin 3 sends the scores and pin 5 is GND. Leave the others unconnected.\n"
            "- **Relay:** an ESP32, an ESP8266 or a Raspberry Pi with a MAX3232 level converter, or a PC with a USB to "
            "RS-232 adapter.\n"
            "- **In the app:** tick **Score feed**, type your server's address, then build the game file on the Write tab. "
            "Click **Save the relay program...** and follow the README in the folder.\n"
            "- **Also during the game:** tick it to send a game's start, its end and the scores while it is played. Off by "
            "default.\n"
            "- **Initials:** tick **Ask players for their initials** and the display asks \"Send scores?\" after each game. "
            "The left flipper button picks No, the right one Yes, and Start answers. On Yes, each player types three "
            "initials on the game's own high score page. On No, or with no answer for 20 seconds, the final scores are "
            "not sent. A player who just entered initials for a high score is not asked for them again. The initials page "
            "closes by itself after about 45 seconds when nobody types. With **Also during the game** ticked, the scores "
            "sent while the game is played are sent either way.",
            {"note": "Never wire J4 straight to an ESP32, an ESP8266 or a Raspberry Pi. It carries RS-232, which can damage "
                     "a 3.3 V pin. The level converter goes between them.", "kind": "warn"},
        ]),
        ("Score feed on Stern Whitestar", [
            "A Whitestar machine (Stern's games from 1999 to 2006, like The Lord of the Rings and Terminator 3) has no "
            "networking and no serial plug. The score feed sends the scores out of an unused pin of its driver board. A "
            "small board or a computer beside the machine posts them to your server.\n\n"
            "- **In the app:** tick **Score feed**, type your server's address, then build the ROM zip on the Write tab. "
            "Click **Save the relay program...** and follow the README in the folder.\n"
            "- **Chip:** the zip has a new file for the CPU chip. Burn it to a 1 Mbit EPROM (27C010 or 27C1001) and fit it "
            "in U210. Keep the original chip.\n"
            "- **Pin:** **J3 pin 11** on the I/O power driver board. GND is the test loop near CN7 on the CPU/Sound board.\n"
            "- **Relay:** an ESP32, an ESP8266 or a Raspberry Pi with a 1 kOhm and a 2 kOhm resistor, or a PC with a 5 V USB "
            "serial adapter. The README shows how the two resistors are connected, with an ESP8266 as the example.\n"
            "- **Initials:** tick **Ask players for their initials** and the display asks \"Send scores?\" after each game, "
            "with the high score page's music. The flipper buttons pick No or Yes, and Start confirms. On Yes, the game's own "
            "high score page asks every player. A player who just entered them for a high score is not asked again. The "
            "page closes by itself after about 45 seconds when nobody types. On No, or after 20 seconds without a press, "
            "no final scores are sent.\n"
            "- **Also during the game:** tick it to send a game's start, its end and the scores while it is played. Off by "
            "default.\n\n"
            "It does not fit in Ripley's Believe It or Not! 3.20, whose chip is full, or in Monopoly, "
            "which uses that pin itself.",
            {"note": "If anything is plugged into J3, do not use the score feed on that machine: some UK machines drive a "
                     "coil from this pin. Never wire it straight to an ESP32, an ESP8266 or a Raspberry Pi: it gives 5 V, "
                     "which can damage a 3.3 V pin.", "kind": "warn"},
        ]),
        ("Mode boards", [
            "**Mode boards** compares scores on a custom mode you share with other owners. Each machine sends its best "
            "run of the mode, and the board ranks the machines. It works with the score feed off.\n\n"
            "- **To join:** ask the board's owner for an invite file. Click **Join a board...**, open the file, then "
            "Write the card. You need the same mode on your card.\n"
            "- **To start one:** open **Keep a board for others to join**, pick the mode and type the address of the "
            "computer that will run the board. Save an invite for each machine, and run the command the card shows on "
            "that computer.\n"
            "- **To see it:** open the board's address in a web browser.",
            "**A challenge of the week** is a board with a different mode each week. Tick **A different mode each week** "
            "when you start the board, then add 2 to 12 modes in order. Each mode has to be a challenge of its own.\n\n"
            "- The start menu offers only the week's mode. It changes on Monday, by the machine's clock.\n"
            "- Each week has its own scores. The attract screens show the week's leader and last week's winner. "
            "Some games have no screen for that. They show last week's winner on the start menu, when the name fits.\n"
            "- It does not work on AC/DC Remastered, Alice Cooper or Spooky's older games (Domino's, Jetsons, "
            "Rob Zombie).",
            "A run counts when the mode's rules are the same as the board's. Its name, pictures and sounds can differ. "
            "Runs with a handicap or a changed difficulty don't count, and neither do co-op, team and practice games.",
            {"note": "Each machine signs its scores with its own key, so nobody can post as another machine. A "
                     "machine's own owner could still send a made-up score. The board's owner can remove any machine.",
             "kind": "warn"},
        ]),
        ("Speaker", [
            "**Speaker** makes the machine a speaker on your home network while it waits for a game. Off by "
            "default.\n\n"
            "- Tick **Play music from a phone on the machine**, give it a name if you like, and Write the card.\n"
            "- On an iPhone, an iPad or a Mac, start a song, tap the AirPlay button and pick the machine.\n"
            "- On an Android phone, install an app that plays to DLNA speakers, such as BubbleUPnP. Pick the machine in "
            "the app, then start a song there.\n"
            "- One phone plays at a time. Whoever plays first keeps the speaker until they pause or stop.\n"
            "- The music stops when somebody presses Start. The machine is back in the phone's list a few seconds after the "
            "game. Press play again.",
            "The machine has to be on the same home network as the phone, by cable or Wi-Fi. During a game its sound is "
            "exactly as it was. The machine's volume sets how loud the music can get, and Quiet hours keeps it quiet too.",
            "On Android 10 or newer, BubbleUPnP can also send what other apps are playing (it calls this Audio Cast). Its "
            "free version stops that after 15 minutes. Spotify can't be sent this way.",
            "**Also play over Bluetooth** lets a phone connect to the machine directly. It plays any app on the phone, "
            "Spotify too, and needs no home network. Off by default.\n\n"
            "- A Spike 2 machine needs a USB Bluetooth adapter, such as a TP-Link UB500. A Spike 3 or Jersey Jack machine can "
            "use its own Bluetooth, or an adapter. Tick the box and Write the card.\n"
            "- Open the phone's Bluetooth settings, pick the machine, then play music in any app.\n"
            "- When a game starts the machine lets go of the phone. After the game it connects to the same phone again.",
            "**Show a light show on the screen while music plays** puts bars and a pinball on the machine's screen that "
            "move to the beat. It works with every phone and goes away when somebody presses Start. On by default.",
            "It works on Stern Spike 2 games.",
            {"note": "There is no password. Anyone on your home network can play music on the machine. With Bluetooth on, so "
                     "can anyone near it while no game is on.", "kind": "warn"},
        ]),
        ("Room lights", [
            "**Room lights** makes smart lights in the room follow the game. They dim when a game starts, pulse in "
            "multiball, flash on a jackpot, turn red on a tilt, and go back to how they were when the game is over. The "
            "machine tells the lights itself, so no computer has to be on.\n\n"
            "- **A WLED light:** type its address and click **Add**. The machine talks to it directly.\n"
            "- **Any other light, like Hue:** use Home Assistant. Type its address and the lights that should follow the "
            "game, and click **Add**. Then click **Copy the automation** and paste it into a new automation in Home "
            "Assistant. You do this once.\n"
            "- **What they do:** pick a look, a brightness and a color for each moment. **Try** shows it on your lights "
            "for a few seconds.\n"
            "- When you are happy with it, Write the card.",
            "The machine can drive 4 lights, and a Home Assistant one can stand for a whole room. Give each one an address "
            "that stays the same in your router, because the machine finds it by that number. The game never waits for a "
            "light.",
            "Some games don't tell when a jackpot is scored. The page says so, and the other moments still work.",
            "Room lights work on Stern Spike 2 and Spike 3, Jersey Jack, Spooky, Barrels of Fun, American Pinball, "
            "Dutch Pinball, Pinball Brothers and Chicago Gaming games.",
            {"note": "If you switch the machine off during a game, the lights stay as they are. Flashing lights can trouble "
                     "people with photosensitive epilepsy: pick **Color** instead of **Bright flash** for guests who are "
                     "sensitive to them.",
             "kind": "warn"},
        ]),
        ("Remote access (SSH)", [
            "**Remote access** lets a computer on your home network log in to the machine and copy files to and "
            "from it, without taking the SD card out. People use it to:\n\n"
            "- copy the machine's saved settings and high scores off it, as a backup\n"
            "- read the game's logs when something goes wrong\n"
            "- run add-on programs of their own on the machine",
            "**What you need:** an SSH key on your computer. Paste its **public** half (the line that starts "
            "`ssh-ed25519`, `ssh-rsa` or `ecdsa-`), one per line; a private key is never accepted. Then connect "
            "as **root** on port **22** at the machine's address on your network.",
            {"note": "Leave it off if you are not sure you need it. Anyone with a matching key has full control "
                     "of the machine. There is no password login.", "kind": "warn"},
            "It works on Stern Spike 2 and Spike 3 cards. A Spike 3 card has to be unlocked with your own key on "
            "the Extract tab first.",
        ]),
        ("Building and changing remote access", [
            "Remote access alone is a change: Write lists it in **Modified Files** and builds the card even when "
            "nothing else changed.",
            "- Build the complete card image, then flash that build. A direct SD/SSD write or an emulator asset "
            "override cannot put it on the card. Flashing an existing image is allowed only when it already "
            "matches what is ticked here.\n"
            "- Changing the keys replaces the ones the next build accepts. The machine keeps its own identity "
            "(host keys) on its data partition, so your computer does not warn about a new machine.\n"
            "- Unticking it on a card that already has it turns it off at the next build. Your keys stay in the "
            "box, ready to use again.\n"
            "- The setting and keys stay in this project: they never go into a mod pack you export. **Reset…** "
            "with **Remote access** clears them and goes back to the source card's setting.",
        ]),
        ("Wi-Fi start-up", [
            "For a Stern Spike 2 machine that uses a USB Wi-Fi adapter. **Use the reliable Wi-Fi start-up** "
            "makes the machine join your Wi-Fi at the first attempt when it is switched on.",
            "As shipped, the machine starts its Wi-Fi program, `wpa_supplicant`, with the old `wext` driver "
            "interface (`-D wext`). With it, joining often fails and is tried again, so the machine can take "
            "minutes to appear on your network, or not appear at all until it is switched off and on. The option "
            "starts it with `-D nl80211,wext`: the current Linux Wi-Fi interface, `nl80211`, with `wext` kept as "
            "the fallback for an adapter whose driver cannot do nl80211.\n\n"
            "Exactly what goes on the card:\n\n"
            "| | |\n"
            "|---|---|\n"
            "| File added | `/etc/wpa_supplicant/driver.wlan0` on the system partition (owner root, permissions 644) |\n"
            "| What it says | `nl80211,wext` |\n"
            "| Read by | `/etc/network/if-pre-up.d/wpa-supplicant`, Stern's own start-up script, not changed |\n"
            "| Not changed | the game, the Wi-Fi driver modules, `/etc/wpa_supplicant.conf` |\n\n"
            "- It does not change which Wi-Fi network the machine uses, its password or its band. A machine "
            "still joins on 2.4 GHz where that is what it joined before.\n"
            "- Network's Wi-Fi page lists these same details beside the option, with what the card you picked "
            "has now.\n"
            "- Tick it, then Write the card, or use Send to machine on a machine that already has remote "
            "access. Writing a card without it puts the machine back as shipped.\n"
            "- A card whose system does not have the start-up step this option uses says so here and is left "
            "as it is.",
            "Measured on a Godzilla LE with an AC1200 adapter (RTL8822BU): with `wext`, nine tries of nine "
            "to join failed on one access point; with `nl80211` the machine joined at the first try, 14 to 15 "
            "seconds after `wpa_supplicant` started, on three starts of three.",
        ]),
        ("5 GHz", [
            "**Also use the newer adapter drivers** lets a machine with an AC1200, AC600 or AX900 USB Wi-Fi "
            "adapter join your network on 5 GHz.",
            "- **AC1200** (Realtek RTL8822BU): the driver the machine ships for it, a 2018 build, joins a current "
            "router's 5 GHz signal and is dropped the same moment, so the machine only ever works on 2.4 GHz. A "
            "2019 build of the same Realtek driver holds a 5 GHz connection.\n"
            "- **AC600** (Realtek RTL8821CU) and **AX900** Wi-Fi 6 (Realtek RTL8851BU, such as TP-Link's Archer "
            "TX10UB Nano): the machine has no driver for these at all. This adds Realtek's drivers for them. "
            "They come with the Bluetooth headphones plugin too, so with the plugin on you get them either way.",
            "Exactly what goes on the card:\n\n"
            "| | |\n"
            "|---|---|\n"
            "| File replaced | `/usr/local/spike/8812bu.ko`: Realtek rtl88x2bu v5.3.1 (April 2018) becomes "
            "v5.8.7.1 (November 2019), built from Realtek's unmodified open-source code for the card's own kernel |\n"
            "| Files added | `/usr/local/bin/pad-wifi-band`, `/etc/init.d/padwifi` and its start-up link "
            "`/etc/rc5.d/S31padwifi`; in `/usr/local/padwifi`, `8821cu.ko` and `8851bu.ko` (the AC600 and AX900 "
            "drivers) and `pad-usb-switch` |\n"
            "| What they do | at start-up the AC600 and AX900 drivers are loaded, and a stick that arrives as its "
            "driver disc is switched to the stick. Once the machine has joined on 2.4 GHz, a short script asks "
            "`wpa_supplicant` to move to the same network's 5 GHz access point (`wpa_cli roam`) when one is in "
            "reach |\n"
            "| Menu wording | the game's network menus stop saying \"2.4GHz\" |\n\n"
            "- It needs **Use the reliable Wi-Fi start-up**, and goes off with it.\n"
            "- Nothing is forced. If the move to 5 GHz fails, the machine stays on 2.4 GHz; after three failed "
            "moves the script stops asking until the machine is next switched on.\n"
            "- A driver fits one version of the machine's system only. A card with another version says so here "
            "and keeps its own driver.\n"
            "- Unticking it and writing the card puts Stern's driver back, from the original card image, and "
            "takes the added files off.\n"
            "- A machine with a 2.4 GHz-only adapter (N150 or N300) stays on 2.4 GHz: its chip has no 5 GHz "
            "radio.",
            "Measured on a Godzilla LE with an eero router: the shipped driver was dropped on 12 tries of 12 to "
            "join 5 GHz; the newer one joined and held, 80 MHz wide. The driver's source and how it was built are "
            "in the app's `resources/wifi` folder.",
        ]),
        ("How fast Send to machine is", [
            "What holds a Send back is the machine's own processor, not your Wi-Fi: everything sent over the "
            "encrypted connection has to be decrypted on the machine's small two-core board, which tops out at "
            "about 3 to 4 MB a second on either band.",
            "So on your home network the app sends a Send's big writes over plain connections straight to its "
            "helper on the machine, and keeps everything else on the encrypted one. Every piece is signed with a "
            "key that went over the encrypted connection and is checked on the machine before it is written. Game "
            "files are not secrets; nothing that is (the login, the keys) leaves the encrypted connection.\n\n"
            "- On a Godzilla on 5 GHz this ran at 7 to 13 MB a second, against 3 to 4 the encrypted way.\n"
            "- To keep everything encrypted, start the app with the environment variable `PAD_SEND_RAW=0`.",
        ]),
    ],
    "Modes": [],
    # PAD-1382: the game's service menu with the app's rows in it
    "Service Menu JJP": [
        ("What it's for", [
            "Adds your own rows to the game's settings menu. They go on a page of their own, **Custom Code**, the "
            "last entry under Settings. The tab draws that page as the machine does. Click a row to see its help line.",
            "The operator changes the rows at the machine, and they keep their values when the machine is turned off.",
        ]),
        ("Stock game rows", [
            "Rows the app adds for the game itself. **Pause Timers in Shooter Lane** holds the job timer and "
            "hurry-ups while the ball waits in the shooter lane. It is Off by default.",
            "Untick a row to leave it off the card. Pick a default to change what it starts at.",
        ]),
        ("A mode's own rows", [
            "**Add a row** gives a mode a setting its code reads with jm_setting. Give it a name, its choices (Off, On, "
            "or numbers such as 3-8 or 5-60 by 5), a default and a help line of up to 63 characters.",
            "A row with a problem is marked in red and left off the machine until it is fixed. Rows a mode's C++ "
            "declares are shown too, and are changed in its code.",
        ]),
    ],
    # PAD-2370: the same two tabs on the makers whose modes live in the title's mode folder
    "Service Menu Page": [
        ("What it's for", [
            "Picks the rows on the settings page your custom modes add to the machine. The game's own service menu "
            "stays as it is.",
            "To open the page at the machine, hold both flipper buttons for 5 seconds with no game on. The left "
            "flipper goes to the next row, the right flipper changes it, and both together save and close. It also "
            "closes after 20 seconds with no button pressed.",
            "On Medieval Madness, Attack from Mars and Monster Bash, wait half a minute after using the coin door "
            "buttons before you open it.",
        ]),
        ("The preview", [
            "Shows the page as this game draws it, one row at a time. **Left flipper** and **Right flipper** work it "
            "like the real buttons. Nothing you do on the preview is saved.",
        ]),
        ("The rows", [
            "Tick a row to put it on the page and pick what it starts at. A value the operator has saved at the "
            "machine stays, even if you change where the row starts.",
            "On Stern Spike 1, Chicago Gaming and Pedretti games a change counts from the next game. "
            "**Inactivity Pauses Timers** and **Color Blind** change as soon as the page closes.",
            "On Stern Spike 1 and Chicago Gaming games saved values last until you write the card again.",
            "**Saved Progress** and **Music Mode** appear by themselves when your modes use them, on the games that have "
            "them.",
        ]),
    ],
    "Start Menu Title": [
        ("What it's for", [
            "Arranges the menu a player opens before a game to practice one mode: the order of its lines, folders, "
            "names, and which modes are left off.",
            "To open the menu at the machine, hold both flipper buttons with no game on, for about 1.5 seconds. The "
            "flippers choose a line and Start plays it. Pressing both flippers opens a folder, and pressing them "
            "again goes back.",
            "Tick **Practice menu** to put it on the machine. It lists the game's own modes, so you "
            "need no custom modes. The Wizard of Oz lists custom modes only. Rob Zombie, Jetsons and Domino's have no such menu.",
        ]),
        ("The lines", [
            "Drag a line to move it. Drop it right under a folder to put it in. The arrow buttons do the same.",
            "Type in a line to rename it on the menu. Clear it to get the mode's own name back.",
            "**x** leaves a mode off the menu. It then waits under **Not on the menu**, where you can put it back. On a "
            "folder, **x** removes the folder and keeps what is in it.",
            "A mode you make later shows up at the end of the menu by itself.",
        ]),
        ("The game's own modes", [
            "Pinball Brothers games list each of their own modes, so you can move, rename or leave off any of them.",
            "Jersey Jack games only name theirs while the game runs, so they are one line here. To give one its own "
            "line, type its name as the machine's menu shows it and press **Add one of the game's modes**.",
        ]),
        ("The preview", [
            "Shows the menu as the machine will. The buttons under it work like the real ones, and nothing you do "
            "there is saved.",
        ]),
        ("Closes after", [
            "How many seconds the menu waits with no button pressed, 10 to 120. 30 by default.",
        ]),
    ],
    "Play Options Title": [
        ("What it's for", [
            "Ways to play you can add to the machine: handicaps, custom mode difficulty, co-op, "
            "co-op awards and characters, competition games, practice, timers that wait, quiet hours, color blind inserts, "
            "spoken scores and captions. Each "
            "game shows "
            "the ones it can do. All are off until you tick them.",
            "Most go on the machine even if you have no custom modes. An option that needs one says so in red under it.",
        ]),
        ("What the operator sees", [
            "Each option you tick adds its rows to the machine's settings page, so the operator can change it later. "
            "A value saved at the machine stays, even if you change where it starts here.",
            "On Stern Spike 1 and Chicago Gaming games a saved value lasts until you write the card again.",
            "Spooky's Rob Zombie, Jetsons and Domino's have no settings page. Their options stay as you set them here "
            "until you update the machine again.",
        ]),
        ("Practice mode", [
            "Lets a player pick one mode before a game and play just that mode. When the mode ends the ball drains, and "
            "the menu is back to play it again.",
            "On Stern Spike 1 games: with no game on, hold both flippers for 5 seconds. The right flipper picks the mode "
            "and Start plays it. It needs a credit like any game.",
            "Game of Thrones, Ghostbusters, KISS and WWE WrestleMania list the game's own modes and your custom modes. "
            "Whoa Nellie, Primus and Can Crusher have no modes of their own, so they list your custom modes only.",
        ]),
        ("Handicap levels", [
            "**Levels...** on the Handicap card sets what each level from -3 to +3 does: how long custom modes last, and "
            "on most games how many seconds the game's own ball save gains or loses.",
            "The game's own modes keep their own times and shots.",
        ]),
        ("Timed game", [
            "Every player gets the same minutes of play. Tick **Timed game**, pick 2 to 15 minutes, then Write. TIMED GAME "
            "goes on the machine's start menu, and the service menu can change the minutes.",
            "A drained ball comes straight back. The clock on the screen waits while no ball is in play. When the time is "
            "up, the next drain ends that player's turn.",
            "A tilt ends the ball, not the turn: the player shoots again with the time they have left.",
            "Timed games stay off the game's high scores, Insider Connected, League night and the mode leaderboards.",
        ]),
        ("Co-op awards and characters", [
            "**Co-op awards** shows who did best when a co-op or team game ends. **Awards...** picks the awards and names "
            "them.",
            "**Co-op characters** lets each player pick a character at their first ball, with the flipper buttons. "
            "**Characters...** changes their names and what each one does. A player who launches the ball first gets the "
            "one shown.",
            "Both need Co-op play ticked too. A one-player game has neither.",
        ]),
        ("Captions", [
            "Shows a callout's words on the game's screen while it plays. Off by default. You don't need a custom mode "
            "for it.",
            "The words come from **Transcribe** on the Audio tab. Transcribe the callouts first, then correct any word "
            "that was heard wrong here.",
            "A callout you replaced has no caption until it is transcribed again.",
        ]),
    ],
    # Simon (2026-12-14): the menu both flipper buttons open in attract (2026-12-16: renamed Start Menu)
    "Start Menu": [
        ("Play", [
            "**Play** on the preview presses the right flipper every 2 seconds while the countdown runs. **Stop** "
            "ends it.",
        ]),
        ("What it's for", [
            "The menu the player opens by pressing both flipper buttons in attract, where they pick the kind of game "
            "to play. Lay out everything on it here: the game's own entries, co-op's games and your own folders, and "
            "set how long it waits before it closes.",
        ]),
        ("What is on the map", [
            "Until you lay it out yourself, the map is the game's own menu (STANDARD, COMPETITION and CHALLENGE on "
            "Godzilla), plus what you have switched on. Everything else the menu can have waits in **Not used**: drag "
            "it onto the map to use it.",
            "A box whose setting is off can be placed early. It shows dimmed, and the card leaves it out until you "
            "switch the setting on.",
        ]),
        ("Start and Action", [
            "**Start** plays the game shown. On a closed folder it plays what the folder's **Start** box says.",
            "**Action** opens a folder. On an entry inside one it chooses it, and **Start** then begins it. Set "
            "**Action button** in the Buttons box to **Also starts games** to have Action start games too.",
        ]),
        ("Countdown", [
            "The menu closes on its own after a few seconds (10 on Godzilla). Pick from 10 to 60 seconds. The count "
            "starts again at each flipper press.",
            "Tick **Menu Countdown in the service menu** to let the operator change it at the machine.",
        ]),
        ("PRACTICE folders", [
            "Drag entries and folders on the map to lay out PRACTICE. The drawing beside it shows the menu as the "
            "machine will, and its buttons step through it.",
            "Each folder's box on the map picks how the player moves through it: one entry at a time, one at a time with a "
            "BACK step, or a scrolling list. **Go back by holding** picks the buttons that go back a level.",
            "PRACTICE is only on the machine when Practice Mode is ticked on the Service menu tab.",
        ]),
    ],
    "Service Menu": [
        ("What it's for", [
            "The settings the app adds to the game's own **service menu** (Music Mode, Edition, Handicap), "
            "as this card will show them at the machine. They all go on a page of their own, **Special Settings**: "
            "Service menu > Adjustments > Machine Settings > Special Settings. The tab draws that page as the machine "
            "does, with the way there and the Machine Settings list where it sits.",
            "Click a row to see its help and its Current and Default values, as the machine shows them.",
            "A game with the older dot-matrix menu (Aerosmith, Venom, TMNT and others) has no pages to add to: there "
            "the app's settings are the last rows of Adjustments > Standard Adjustments, shown one adjustment at a "
            "time as that menu does.",
            "The menu is read from the card the project was made from. When that card has been moved or deleted, any "
            "card of the same game and version will do: the project's own Write output, a card the app has been "
            "pointed at, or the copy kept from the last time it was read. The tab says which card it read.",
        ]),
        ("The app's settings", [
            "Tick Handicap to put its row on the card (untick to leave it off). Co-op play has no row: its games are "
            "always on the game's start menu. Music Mode is set on the "
            "Audio tab, Edition on the Write tab. Values are the operator's: they are set at the machine, and **+** "
            "and **-** here only show what each one looks like. Nothing changes on the card until you Write it.",
            "The arrows put them in **your order**: their order on the page, and their numbers on More Settings when "
            "they share. Each one's value is kept by name, so reordering never loses one.",
        ]),
        ("More settings than the game has room for", [
            "A game has only a few spare rows for the app's settings (three on Godzilla). When a card has more "
            "settings than that, they share two rows: **More Settings** picks one, and the row under it becomes that "
            "setting. The card keeps each setting's value in a file of its own, so it stays set after the machine is "
            "switched off.",
        ]),
        ("Quiet hours", [
            "**Quiet Hours** turns the machine down at night. Pick a start time, an end time and a volume beside "
            "it, put it in the menu, then Write. On the machine, set **QUIET HOURS** to On in the operator menu (it is Off "
            "by default).\n\n"
            "Between the two times the machine plays no louder than your volume, and the knocker and shaker stay off. "
            "At the end time everything is as it was. The hours may pass midnight, and they work when the machine is "
            "switched on in the middle of them. Headphones are not turned down.\n\n"
            "The dial shows a whole day with the quiet part shaded. Drag either end, or the shaded part to move both. "
            "Dragging goes in steps of 15 minutes. Type a time for any other minute.\n\n"
            "It goes by the machine's own clock and time zone. If the clock was never set, the machine plays at its "
            "normal volume.",
        ]),
        ("Play times and a PIN", [
            "**Play Times** sets the hours the machine can be played. Pick the two times and a PIN of four digits "
            "beside it, put it in the menu, then Write. On the machine, set **PLAY TIMES** to On in the operator menu (it "
            "is Off by default).\n\n"
            "The week grid shows the hours shaded. Drag either end, or the shaded part to move both. The hours are the "
            "same every day.\n\n"
            "Outside the hours, pressing Start asks for the PIN on the screen. The flippers change a digit and Start "
            "takes it. The right PIN starts one game. A game already going when the hours end plays on, but nobody can "
            "join it.\n\n"
            "**Minutes a day** is an option. Once that many minutes are played, a game needs the PIN until the next "
            "day. 0 is no limit, and games started with the PIN don't count.\n\n"
            "It goes by the machine's own clock and time zone. If the clock was never set, games start as usual. "
            "Forgot the PIN? Turn PLAY TIMES Off in the operator menu.",
        ]),
        ("Race your best (Stern Spike 2 and Spike 3)", [
            "**Race Your Best** shows how far ahead of or behind the machine's best game you are. Put it in the menu, then "
            "Write. On the machine, set **RACE YOUR BEST** to On in the operator menu (it is Off by default).\n\n"
            "The first game played with it On becomes the best game. In later games a small line on the screen compares you "
            "with that game at the same ball and the same time into it. The result is shown larger at the end of each "
            "ball and at game over. A better game, by any player, becomes the new best.\n\n"
            "Only standard games count: not a challenge, a competition, co-op, teams or practice. A player with a "
            "handicap can race the best game but does not replace it. The line is hidden while one of your modes is running.",
        ]),
        ("Duel: two machines race the same game (Stern Spike 2)", [
            "**Duel** lets two machines of the same game race each other, on your network or over the internet. On the Network tab's Score feed "
            "page, tick **Put Duel on the card**, give the machine a name, then Write. Do the same for the other machine. "
            "On both, set **DUEL** to On in the operator menu (it is Off by default).\n\n"
            "Start a game on one machine, then start one on the other while the first is still on ball 1. A small line "
            "on both screens shows who is ahead and by how much. When both games are over, both screens name the winner.\n\n"
            "Each game has one player, and it must be a standard game. If a second player joins, or a machine is switched "
            "off or leaves the network, the duel ends with no winner and the other game carries on.\n\n"
            "A Pro can play a Premium or an LE of the same game. At home, both machines must be on the same network, and that "
            "network must let its devices talk to each other: many guest networks do not.",
            "**Over the internet:** two machines with the same duel code race each other from anywhere. In the Duel card, click "
            "**Make a code** and send the code to your friend, who types it in the Duel card on their computer. Both write their "
            "cards and set **DUEL** to On. Then start a game on one machine, and one on the other while the first is still on "
            "ball 1.\n\n"
            "If a line is slow or drops, the game goes on and the screen shows the rival's last score until the line is back. "
            "After 45 seconds without it the duel ends with no winner.\n\n"
            "The machine's name and its scores go through a relay on the internet, which keeps neither. **Relay** is empty to "
            "use PAD's. To run your own, start `python -m pinball_decryptor.duel_relay` on a computer both machines can reach, "
            "and type its address on both computers. The code is written on the card, so make a new one if you give the "
            "card's image away.",
            "The app can draw the race: both scores as bars, the leader on top, a notch for each ball that ended, and the "
            "winner at the end. It is shown under **Duel** on the Score feed page and on the TV page. At least one of the two"
            " machines must send its scores to this computer, with **Also during the game** ticked.",
        ]),
        ("The game's other pages", [
            "Below, **The game's other pages** shows the rest of the menu, read-only: nothing on them is changed.",
        ]),
        ("The real menu", [
            "**Show the real menu from the emulator** shows the page and row picked above as the game itself draws "
            "them, with this project's edits. The game runs in the emulator, hidden and muted.",
            "The first page can take a minute or more while the game starts. The game then waits, so the next pages "
            "take a few seconds. It stops after 3 minutes without a read, when you untick the box, or when you start "
            "the emulator. An edit to the project makes the next read start the game again.",
            "A Spike 3 game hides some rows until they are needed. The app says so when you pick one of those.",
            "It is off by default. Stop the emulator first if it is running. **Read the real menu** reads the page "
            "again.",
        ]),
    ],
    "Play Options": [
        ("What it's for", lambda: _play_options_intro()),
        ("Handicap per player", [
            "**Handicap per player** lets each player of a game pick a handicap from "
            "**-3** (hardest) to **+3** (easiest), so players of different skill can play one game. Tick "
            "it, then Write. On the machine:\n\n"
            "1. Start a game and add players as usual.\n"
            "2. At each player's first ball the top of the screen shows **P1 HANDICAP 0** (P2 for "
            "player 2, and so on). The **left flipper button** makes it harder, the **right** easier. "
            "It starts at what that player had in the last game, or at 0 for everyone after a game "
            "reset with Start and the left flipper button.\n"
            "3. Plunge: the ball's first score takes the handicap, and it holds for that player until "
            "the game ends.\n\n"
            "- **0** is the game's own settings, as the operator set them.\n"
            "- A level reads the game's own settings easier or harder for that player only: a longer or "
            "shorter ball save, more or less time in its modes, and the game's difficulty settings (how hard "
            "its modes and multiballs are to light) a step at a time, more of them at each level. On Godzilla: +1 lights battles "
            "easier with a longer ball save, +2 adds an easier heat ray and Building Multiball, +3 easier "
            "tanks, bridge, powerline and jets as well; -1 to -3 the same the other way, and -3 has no "
            "ball save.\n"
            "- **Levels…**, under the tick, shows them as a table: a row for each of the game's own "
            "difficulty settings (the ball save, how hard each mode, multiball and qualifier is, the "
            "ball save timers) and a column for each level. Each cell says what the app does there "
            "(app: easier 2); change it to the game's own value, or to any value that setting offers in "
            "the service menu. **Defaults** puts the app's choices back.\n"
            "- The machine's settings are never changed: the game reads the player's level while they "
            "are up.\n"
            "- The service menu gets a **HANDICAP** row (Adjustments > Machine Settings > Special Settings, "
            "or at the end of Standard Adjustments), Off to start with: set it to **On** to play with "
            "handicaps picked on the machine. Off: no player is asked. Names from the phone page's Players list "
            "bring their own level either way. When a card has more "
            "settings of the app's than the game has spare rows, they share two: pick HANDICAP's number on "
            "**MORE SETTINGS** and the row under it becomes HANDICAP (the card keeps each one's value). A "
            "game that cannot give even those has handicaps always on.\n"
            "- Like the operator's own settings, handicaps keep the card on Insider Connected.\n"
            "- In a co-op game each teammate picks one at their first ball.",
        ]),
        ("Game difficulty", [
            "**Game difficulty** sets how hard the game is for every player: **Very Easy**, **Easy**, "
            "**Medium**, **Hard** or **Extra Hard**. Tick it on the Handicap page, then Write.\n\n"
            "- The service menu gets a **GAME DIFFICULTY** row: 0 Very Easy, 1 Easy, 2 Medium, 3 Hard, "
            "4 Extra Hard. Medium by default, which is the game's own settings as the operator set them.\n"
            "- Each preset makes the game's own settings easier or harder: the ball save, how hard modes and "
            "multiballs are to light, and the game's timers. Easy and Very Easy add 4 and 6 seconds of ball "
            "save. Hard and Extra Hard take off 2 and 4 seconds.\n"
            "- Timers, such as the battle timers, the time bonuses and the ball saves in modes and multiballs, "
            "run longer on the easier presets and shorter on the harder ones. Easy adds 10% and Very Easy 25%. "
            "Hard takes off 10% and Extra Hard 25%. Each stays within what the game allows.\n"
            "- On Godzilla, extra balls and jackpots also need fewer shots on the easier presets and more on "
            "the harder ones.\n"
            "- **Presets…**, under the tick, shows what each preset changes, as a table. Change any cell to "
            "the game's own value or to any value that setting offers. **Defaults** puts the app's choices "
            "back.\n"
            "- A player's handicap goes on top of the preset. On Hard, a player at +2 plays Hard made two "
            "levels easier.\n"
            "- The machine's settings are never changed, and the card stays on Insider Connected.",
        ]),
        ("Prolonged Competition", [
            "**Prolonged Competition** adds the start menu entry Venom and Dungeons & "
            "Dragons have to any other game whose start menu the app knows. Tick it, then Write:\n\n"
            "- Hold both flipper buttons in attract to open **CHOOSE YOUR MODE OF PLAY**. The last entry "
            "reads **COMPETITION / UNTIL POWERED OFF**: pick it with Start and that game and every game "
            "after it is a Competition game (all randomness removed), exactly as the game's own "
            "COMPETITION entry makes one game.\n"
            "- It lasts until the machine is switched off. To end it sooner, pick the same entry again: "
            "it now reads **STANDARD / ENDS PROLONGED COMPETITION**.\n"
            "- The machine's settings are never changed.\n"
            "- On its own it keeps the card on Insider Connected, as the game's own Competition does.",
        ]),
        ("Inactivity pauses timers", [
            "**Inactivity pauses timers** shows on Guardians of the Galaxy (Pro and "
            "LE, 1.15). Its operator menu has the setting **ALLOW INACTIVITY TO PAUSE TIMERS** like every "
            "Spike 2 game, but the game ignores it. Tick it, then Write, and the card makes it work as "
            "on Stern's other games:\n\n"
            "- While the setting is on (it is by default), the missions' clocks and the hurry-ups wait "
            "when nobody has scored for 6 seconds: a ball held on a flipper, a ball stuck. They run on "
            "at the next score.\n"
            "- A mission's clock on this game is its song. The song keeps playing while the clock waits, "
            "and if a long wait outlasts the song, the clock counts down the rest by itself.\n"
            "- Turn the setting off in the operator menu and the clocks never wait, as before.\n"
            "- On its own, it keeps the card's scores on Insider Connected.",
        ]),
        ("Phone Wi-Fi QR codes", [
            "**Phone Wi-Fi QR codes** lets the machine join Wi-Fi from the QR code a phone shows when it "
            "shares its Wi-Fi (Android's Share, or an iPhone's). Off by default. Tick it, then Write.\n\n"
            "- Scan the code under **Stern Insider Connected Setup > Scan WiFi QR Code** in the operator "
            "menu, as you would scan Stern's own code. Stern's own codes still work.\n"
            "- A network name or password with a semicolon in it cannot be passed on. Such a code is read "
            "as the game always read it.\n"
            "- It changes no score: on its own it keeps the card on Insider Connected.",
        ]),
        ("Lamp colors", lambda: _lamp_colors_help()),
    ],
    "Attract": [
        ("Play",
         "**Play** shows the attract mode screen by screen and lights the row on show. The arrows step one "
         "screen back or on. The preview has no sound, except on Jersey Jack games, where it plays the sounds you "
         "picked."),
        ("What it's for",
         "Stern Spike 2. Put your own photos, clips and text cards between the screens the game shows in "
         "attract mode, each for as long as you like. The page lists the game's own attract screens in "
         "order (the last scores, PRESS START, the high scores and champions, the tutorial clips, the logos), "
         "read off the game's program, with yours between them.\n\n"
         "- **Add** on a game screen: photos (several at once make a slideshow), a clip or a text card, "
         "after or before it.\n"
         "- **Look**: change how a photo or text card looks, with a preview. Pick the font, the color and "
         "size of the words and where they sit, a background color or picture, and up to four pictures on "
         "one slide, each turned, cropped, or filling its space.\n"
         "- Drag an item, or use its arrows, to move it between the game's screens.\n"
         "- **seconds**: how long it stays up. A clip at 0 plays to its end.\n"
         "- **Sound**: what plays while it is up. **Silent**, a clip's **own sound**, or **a sound file** "
         "of yours (music under a photo or a text card). The sound stops when the item ends. The attract "
         "flipper sounds stay quiet while it plays. Works on Jersey Jack games too.\n"
         "- A screen marked **at times** shows only now and then (after a game, or with one of the game's "
         "settings on); your items next to it show every time round.\n"
         "- Photos and clips are made into the game's clip format when the card is built, with your color "
         "profile, and carried in mod packs and Move Your Mods like your other files.\n"
         "- Your item gives way to the game: a flipper button moves on to the next screen and Start begins "
         "a game at once.\n"
         "- **Run in emulator** starts the emulator with this project's changes.\n"
         "- Needs an image build, not a direct SD write."),
        ("Insider Connected",
         "Attract items and a flipper code's clips change no score, so games still go to Insider Connected."),
        ("Flipper code",
         "A secret for the attract mode. Set a code of flipper presses (3 to 16, left and right) and a set of "
         "your own clips, photos and text cards. In attract, with no game being played, press the flipper "
         "buttons in that order and the machine plays your set instead of the game's attract screens.\n\n"
         "- The right flipper skips to the next item, the left goes back to the one before.\n"
         "- **Action** returns to the game's own attract, and so does starting a game.\n"
         "- **Play the set round until Action is pressed**: off, or on a machine with no Action button, the "
         "set ends after its last item.\n"
         "- A clip at 0 seconds plays to its end, up to 20 minutes, so long behind-the-scenes clips fit.\n"
         "- Clips added to the set play with their own sound. Use an item's **Sound** button to make it "
         "silent or to play a sound file instead.\n"
         "- Up to 16 items. They are made into the game's clip format like your other attract items."),
        ("Which games",
         "Aerosmith, The Beatles, Foo Fighters, Godzilla, Guardians of the Galaxy, James Bond 007, Jaws, "
         "John Wick, Jurassic Park (Home Edition), King Kong, Led Zeppelin, The Mandalorian, Star Wars, "
         "Stranger Things (LE), Teenage Mutant Ninja Turtles and Uncanny X-Men. On the other Spike 2 games "
         "the page says why not yet."),
        ("Attract flipper sounds",
         "Stern Spike 2, every game and version. Most games play a sound or a callout when "
         "a flipper button is pressed in attract mode, with no game being played; James "
         "Bond 007 plays none. "
         "**Flipper sounds** on the **Attract** page gives the flipper "
         "buttons sounds of your own there.\n\n"
         "- **Add a sound…** (up to 16). Each press of either flipper button plays the "
         "next one, and after the last it starts again.\n"
         "- **Play sound 2 (…)** previews one; **Take off sound 2 (…)** drops it.\n"
         "- A press while one is still playing does not start another.\n"
         "- **Time between sounds** spaces them out: any time, or at most one every 10 "
         "seconds up to one every 5 minutes; a press before then plays nothing.\n"
         "- They do not play while the game takes the initials for a high score, nor "
         "during the MATCH at the end of a game.\n"
         "- They ride one of the game's own sounds, so each plays for at most that "
         "sound's length (about 2 seconds on Star Wars, almost 15 on James Bond 007 LE, "
         "45 on Jaws); a longer file is cut to it, and the log says so.\n"
         "- The game's own sound at the press does not play over yours.\n"
         "- Not on TMNT 1.58 (Pro or LE) or Venom LE 1.06 yet; the menu says why.\n"
         "- Needs an image build, not a direct SD write."),
    ],
    # PAD-1040: the cabinet's expression light shows
    "Expression Lights": [
        ("What it's for",
         "Stern Spike 2 and Spike 3. Light shows of your own for the cabinet's expression lights: the blades down the "
         "cabinet's sides and the speaker lights in the backbox. A show can play in attract mode, while a game is played, "
         "or with a song. With a song, the game starts it "
         "whenever it plays that song and keeps it in step with where the song is (held when the song is held, from the "
         "start again when it starts again), so a song you replaced gets lights that follow it "
         "instead of the old song's.\n\n"
         "- **New show**: blank, or from a ready-made one (rock pulse, rainbow, fire, level meter, sweeps, slow "
         "fade).\n"
         "- **Plays with**: **Attract mode**, **While a game is played**, or a song. Type in the box at the top of the list to search it. A song you replaced on the Audio page plays here as you replaced it.\n"
         "- **Attract mode**: the show plays while nobody is playing, and stops when a game starts or the operator menu "
         "is opened.\n"
         "- **While a game is played**: the show plays through the game. When a song that has a show of its own comes on, "
         "that show takes over, and this one comes back after it.\n"
         "- Several shows for attract mode, or for a game, take turns.\n"
         "- **Record**, **Bring in the attract lights**: starts this project's card in the emulator without your changes, "
         "records the game's own attract lights for two minutes, and makes a show of them for you to change.\n"
         "- **Songs you added**: a song added on the Audio page for a music mode, or to play in turn or at random, is "
         "listed under the song it joins and can have a show of its own. The show follows the music mode the player "
         "picks. An added song without its own show plays the original song's show.\n"
         "- The middle of the page is this game's cabinet, read off its card, playing the show with its song: "
         "**Play**, **Stop**, and the slider to go to any moment.\n"
         "- Two lanes of steps, the blades and the speaker lights, over the song's waveform. Press a step to set "
         "its pattern, how long it lasts, its two colors, its pace and how it blends in. On a game whose lights each have one color, you set two brightnesses instead of two colors. **+** adds a step; "
         "**Split at the playhead** cuts the step under the playhead in two, to start a new one on a beat.\n"
         "- **Left and right apart** gives the left and right sides steps of their own, so the two speakers can turn "
         "opposite ways or use different colors. The right side starts with a copy of the left's steps.\n"
         "- **Top and bottom apart** (Spike 3 games) gives the small top speakers and the big bottom ones steps of "
         "their own. With **Left and right apart** ticked too, all four speakers have their own row. The bottom starts "
         "with a copy of the top's steps.\n"
         "- A lane with no steps leaves those lights to the game. After the last step the game's own lights "
         "come back, unless **Start again when its steps are over** is ticked.\n"
         "- **Save to file** saves this show, or every show, to a .json file. Keep it as a backup or load it into "
         "another project. Recordings a show plays are saved with it.\n"
         "- **New show**, **From a file…** adds the shows in such a file to this project. On the same game and "
         "version they keep their songs. On another game, pick a song for each. A show that plays the game's own "
         "light show only works on that game.\n"
         "- **Run in emulator** starts the emulator with this project's changes: play a game and watch the "
         "cabinet's lights in the playfield window.\n"
         "- Needs an image build, not a direct SD write."),
        # PAD-1063
        ("The game's own shows",
         "Led Zeppelin, Rush, AC/DC Remastered and Fallout have expression light shows of their own for their "
         "songs. They are listed under **The game's own**, below your shows. Fallout has one show for each of seven "
         "songs. The other three have two for each song: the game plays the **Original** one, or the **Remix** with "
         "the operator's EXPRESSION LIGHTS MODE set to REMIX SHOWS (ALL SHOWS picks either).\n\n"
         "- Press one to watch it on the cabinet with its song, as the machine plays it.\n"
         "- **Make it a show of mine** makes a show of your own that starts as that one: a step of the game's show "
         "on each lane, for the same song. Change its song to put the game's show with a song you replaced, cut "
         "it with **Split at the playhead**, start a step later into the game's show (**Starts at**), or mix "
         "steps of the game's show with patterns of your own.\n"
         "- A step's pattern **The game's own show** picks any of the game's shows (**Song**, **Show**, **Starts "
         "at**). The card plays it from the game's own program, so nothing of the game's is copied onto the "
         "card.\n"
         "- The game dims its own shows with its brightness settings (90% as shipped); a show of yours plays "
         "them at their full brightness, like its other patterns.\n"
         "- The other games keep no shows of their own the app can read: their cabinet lights are lit by the "
         "game as it goes."),
        ("Change single lights",                                    # PAD-2683
         "A pattern is a list of frames with a color for every light: each light of the cabinet and each light "
         "of the backbox. Stern Spike 2 and Spike 3, Jersey Jack, Spooky, Barrels of Fun and Pinball Brothers.\n\n"
         "- **Edit its lights**, on one of the game's own shows, makes a copy that is yours and opens it light by "
         "light. The game's own show stays as it is. Stern only: the other makers' shows are part of the game's "
         "program.\n"
         "- **Turn into frames**, on a step of your show, does the same for that step.\n"
         "- **New show**, **Blank pattern, light by light** starts with every light off.\n"
         "- Press a light on the cabinet, or drag over the timeline to pick lights and a stretch of time. **Set "
         "color** paints them and **Make dark** turns them off.\n"
         "- **Copy** and **Paste** put a stretch at another time or on other lights. **Insert time** and **Remove "
         "time** move everything after them.\n"
         "- Speaker light 1 is at the top and the numbers go clockwise. Blade light 1 is at the bottom. On other "
         "makers' games, light 1 of a cabinet row is at the bottom of the drawing and light 1 of a backbox row is at the "
         "left.\n"
         "- **Save** keeps your changes. A pattern several shows play changes in all of them."),
        ("Use a part of a show again",
         "**Save this part as a pattern**, on one of the game's own shows or on a recording, keeps the part between "
         "two times. It goes under **Patterns** in the list.\n\n"
         "- Any show can play it: set a step's pattern to **A pattern of yours or a recording** and pick it.\n"
         "- **Repeat until the step ends** plays a short pattern over and over. Off by default.\n"
         "- **Save to file…** saves a pattern for another project. On another game it plays on that cabinet's "
         "lights."),
        ("Make it from the song",
         "**Make it from the song** listens to the song and makes the show for you: it finds the beat and the "
         "bars, and the song's quiet, building and loud parts. Every step starts on a bar line, every pattern "
         "moves in time with the beat (pulses, chases, strobes, side to side), a loud part that hits after a "
         "quiet one opens with a white flash, and the lights fade up at the start and out at the end. Pick a "
         "style: **Punchy (rock)**, **Smooth** or **Colorful (party)**. It replaces the show's steps; change "
         "any of them after."),
        ("Write a show with an AI",
         "**Write with AI…** lets an AI chat, such as ChatGPT, Claude or Gemini, write the show from a request in "
         "your own words. The app itself sends nothing: you copy a text to the AI and paste its answer back.\n\n"
         "- Write what the show should do. Example: \"From 0:45 to 1:10, the chorus: red and pink, and turn the "
         "speaker lights in a circle.\"\n"
         "- **Copy for the AI** copies your request with the show as it is now, the song's name, beat and loud "
         "parts, this game's lights and what each pattern does. Paste it into the AI chat.\n"
         "- An AI agent on this PC, such as Claude Desktop, Claude Code or Cursor, can make the show in the app "
         "itself. **Help me set it up…** connects one, step by step. Then **Copy the request for the agent** and "
         "give it to the agent. There is nothing to paste back.\n"
         "- Paste the AI's whole answer into the last box. **Replace this show** puts its steps in this show. **Add "
         "as a new show** keeps this one and makes another for the same song.\n"
         "- The AI can also set the color of single lights. Example: \"In the intro, light the left blade one light "
         "at a time from the bottom up.\" The app keeps those as patterns you can edit.\n"
         "- The app can't tell which part of a song is the chorus. Write its times for the best result.\n"
         "- If the answer has a mistake, the app lists it. **Copy the problems** gives you a text to paste back to "
         "the AI."),
        ("Insider Connected",
         "The shows change only the cabinet's lights, not the game or its scores: a card that carries only "
         "these shows stays on Insider Connected."),
        ("Which games",
         "Blades and speaker lights: Led Zeppelin, Rush, Foo Fighters LE, John Wick, King Kong and Metallica. "
         "Speaker lights: Batman 66, Deadpool, Dungeons & Dragons, Elvira's House of Horrors, Foo Fighters Pro, "
         "Godzilla, James Bond 007, Jaws, Jurassic Park, Star Wars, Uncanny X-Men and Venom. On the other games "
         "the page says why not."),
        ("Jersey Jack, Spooky, Pinball Brothers and Barrels of Fun",
         "The page makes shows for these games' cabinet and backbox lights too, under each maker's own words "
         "for them:\n\n"
         "- **Hot rails** on Jersey Jack games.\n"
         "- **Backboard lights** on Spooky games.\n"
         "- **Speaker lights** on Barrels of Fun games.\n"
         "- **Backbox lights** on Pinball Brothers games.\n\n"
         "The shows are kept with the "
         "game's modes and go onto the card with them. Pick the game's card on **Select card** first."),
    ],
    "Write": [
        ("What a build does",
         "**Build** copies the untouched original and puts in every file that differs "
         "from the extract baseline, from every session, not just today's.\n\n"
         "- Sounds are re-encoded; videos, pictures and text are patched in, on most "
         "games at the same size, so the build drops in for the original.\n"
         "- On Stern Spike 2 and Spike 3, videos and lengthened sounds go on at full size, in the "
         "free room on the games partition ([SD card size](#sd-card-size-stern-spike-2-and-spike-3)).\n"
         "- **Modified Files** is only a preview; no need to wait for its scan."),
        ("Building again",
         "A rebuild onto this app's own untouched build **updates it in place**: only "
         "what changed since is written, and anything taken back gets its stock content "
         "back. Minutes, not hours, on a big mod.\n\n"
         "- This works on Stern Spike 2 and Chicago Gaming cards. Other games are "
         "always built from the original.\n"
         "- Its record is the **.pad-build.json** beside it. Answer **No**, or delete "
         "it, to build from the original.\n"
         "- A build with modes (Stern Spike 2) is updated too, also when you add, change "
         "or remove a mode.\n"
         "- A different original, a file changed since or a failed copy starts over from "
         "the original; the log says why."),
        ("Several builds in a row",
         "**Build queue…** builds several projects one after another, so you can leave "
         "them running.\n\n"
         "- Drag a project, or use its arrows, to build it earlier or later.\n"
         "- A build that fails, or needs an answer from you, doesn't stop the rest.\n"
         "- The computer stays awake until the last one ends, and a desktop notice "
         "tells you about each one."),
        ("Building from a multi-boot card",
         "A multi-boot original gives a multi-boot build: the **first** game carries "
         "your changes, the other games and the menu are copied as they were. To "
         "change another game, build its own image and put it on from the Multi-boot "
         "tab (point its row at your build, update in place)."),
        ("SD card size (Stern Spike 2 and Spike 3)",
         "Videos and grown sounds go onto the card's **games partition**, which has only "
         "the room Stern left: a few hundred MB on a stock 8 GB card.\n\n"
         "If your machine's SD card is bigger, pick its size under **SD card size**, "
         "below the Build Image line. The games partition grows to fill it; the rest of "
         "the card stays as it was.\n\n"
         "- The image is then that size: it needs an SD card at least that big, and "
         "flashes slower.\n"
         "- Only room: nothing fitted to its slot gets bigger. Lengthened sounds past "
         "the 2 GB the game can open in one sound bank go into extra banks of their "
         "own.\n"
         "- Only bigger sizes are offered, and one smaller: see below. Multi-boot cards "
         "are sized on the Multi-boot tab. Not on macOS yet. A direct write and Port + "
         "build keep each card's own size.\n\n"
         "### Spike 3\n"
         "Stern's Spike 3 cards are all 64 GB. Build for a 128 GB or 256 GB card to give "
         "the games partition about 62 GB or 186 GB more.\n\n"
         "- Flashing takes about two or four times as long, because the whole image is "
         "written, empty room included.\n"
         "- The first image on a Spike 3 multi-boot card sets that card's size, so build "
         "that one for the bigger card to fit more games.\n\n"
         "### Smaller 16 GB card (Spike 2)\n"
         "Stern's 16 GB image (James Bond 1.06, Jaws, Rush...) is 15.49 GB, and some "
         "SD cards sold as 16 GB hold a little less, so it won't fit them. **Smaller "
         "16 GB card** builds a 14.82 GB image instead: the games partition gives up "
         "671 MB of its free room, and nothing else on the card changes.\n\n"
         "- The build takes a couple of minutes more: the files at the end of the "
         "games partition are moved further in, then read back and checked.\n"
         "- Each build is made whole from the original, never updated in place.\n"
         "- The Build / flash dialog points at it when a 16 GB image won't fit the "
         "SD card you picked.\n\n"
         "### 64 GB card (Spike 2)\n"
         "For a project too big for Stern's 32 GB card, mostly video. **64 GB card** "
         "builds a 60.72 GB image, which fits any SD card sold as 64 GB. Stern ships "
         "no 64 GB Spike 2 card: this is the 32 GB card with a games partition 30 GB "
         "bigger.\n\n"
         "A build too big for 32 GB says so and offers this size.\n\n"
         "### Make the image as small as it can be (Spike 2)\n"
         "A finished image still carries all the free room on its games partition: "
         "gigabytes on a card built for a bigger SD card. Tick **Make the image as "
         "small as it can be**, under SD card size, and once everything is on the "
         "card its games partition is cut down to what it holds, plus the free room "
         "you pick under **Free room to keep**, and the image file ends there. The "
         "least it keeps is 268 MB. The machine needs free room there to install a "
         "code update, so keep 3 or 4 GB on a card you will update later. The note "
         "under it says about how big your original comes out; what the build adds "
         "comes on top.\n\n"
         "- The SD card size above is the room the build has while it runs; the image "
         "that comes out is never bigger than that size, and often much smaller.\n"
         "- The build takes a few minutes more: the files at the end of the games "
         "partition are moved further in, then read back and checked. Each build is "
         "made whole from the original.\n"
         "- A card with less than 134 MB to take off keeps its size.\n"
         "- To keep more free room than the card has, pick a bigger SD card size "
         "above.\n"
         "- Not on macOS yet, and not for a multi-boot card or a direct write.\n\n"
         "### Editions\n"
         "For one card that holds several editions of the same game, say a Standard "
         "and a 70th Anniversary look, picked in the game's own menu. Spike 2, the "
         "latest version of each game (not James Bond 007 Premium/LE, James Bond 60th or Star Wars Premium/LE, whose game programs cannot grow), image builds.\n\n"
         "1. Each edition is its own project from the same card. Press **Name the "
         "editions...** and give every project the same names in the same order: "
         "Standard, 70th Anniversary.\n"
         "2. Write each one. Its card gets **EDITION** in the operator menu "
         "(Adjustments > Machine Settings > Special Settings, its help line naming the editions; "
         "on a game whose Adjustments have Standard Adjustments, the last row of that list).\n"
         "3. On the Multi-boot tab, add the images in that order, edition 1 first, "
         "and tick **No menu: boot the edition the game's EDITION setting names** "
         "in Menu settings.\n\n"
         "- The card shows no menu. A change to EDITION takes effect at the next "
         "power-up.\n"
         "- The editions share the machine's settings and high scores, so every "
         "edition has to carry the same settings: if one has music modes, give them "
         "all music modes.\n\n"
         "### When it won't fit\n"
         "Before anything is written to the card image, a build adds up what goes on "
         "the games partition.\n\n"
         "- Longer sounds are trimmed to the room left.\n"
         "- Videos that won't fit: the build is refused, with the numbers and the "
         "smallest SD card size that could take it. The file at the output is left as "
         "it was, and if a bigger size fits, the app offers to switch and rebuild.\n"
         "- A video that has to be converted is counted once it is, so that refusal "
         "can come after the conversions; the converted videos are kept in the "
         "project.\n"
         "- An update that no longer fits is built from the original instead.\n"
         "- A few small files are only estimated, so a build right at the limit can "
         "still stop at the copy at the end.\n"
         "- If the card or this computer can't grow, the note under SD card size says "
         "why, and a build is refused with that reason first.\n\n"
         "### The file name\n"
         "A name carrying its card size, as Stern's do (`…Release.8G.sdcard.raw`), is "
         "renamed for the new size, so both builds sit side by side. Any other name "
         "stays the same at every size, so the bigger build replaces the other: use "
         "**Change…** to keep both."),
        ("Output name",
         "The **Build Image** line shows the exact file the build makes: in the "
         "project's **build** folder, one per project, overwritten each time, named "
         "unlike the stock file (e.g. `…-modified.raw`).\n\n"
         "**Change…** picks another folder and name (say, a local drive for a NAS "
         "project). A missing folder is made, or you're told why it can't be before "
         "any work starts."),
        ("Modified Files and undo",
         "- Click a column header to sort; again to flip; a third time for the scan's "
         "order.\n"
         "- **Export CSV** saves the rows, to compare two projects in a spreadsheet.\n"
         "- **Revert all changes…** opens the project menu's **Reset…** with everything "
         "ticked: the whole project back as extracted (not on any card)."),
        ("Build / flash an SD card", [
            "On Stern Spike 2 and CGC, **Build / flash SD card…** does both; tick "
            "either part, or both. Other machines have a plain **Build**.",
            {"flow": [
                {"icon": "write", "title": "Build", "text": "a fresh card image"},
                {"icon": "sd", "title": "Flash",
                 "text": "it, or any saved image, onto an SD card"},
                {"icon": "play", "title": "Test", "text": "on the machine"}]},
            "- Flashing needs Administrator, and refuses an image too big for the card.\n"
            "- **Keep the SD card's settings, audits and high scores** (Stern Spike "
            "2) reads the card's data partition first and puts it back after the "
            "image, so the machine starts where it left off.\n"
            "- The dialog remembers your last ticks per manufacturer.",
            "- Writing a card again skips the parts it has checked before and that "
            "have not changed. Tick **Check the whole card** to read all of it.",
            "**Test this card**, in the flash window, checks that a new card holds what "
            "it says and how fast it writes. It erases the card, so run it before you flash.",
            {"note": "Flashing **erases the whole card**.", "kind": "warn"},
        ]),
        ("Code mods (CGC)", [
            "A CGC machine runs Debian 7 with glibc 2.13. A library or program "
            "built on a newer Linux won't load there; preloaded at power-up, the "
            "machine boot-loops.",
            "- Put C files in the project's **pad_mods** folder: "
            "`pad_mods/lib/hook.c` is built into `lib/hook.so` in the game folder. "
            "A folder named `<name>.so` inside it builds all its `.c` files into "
            "one library.\n"
            "- The build is linked against the machine's own libraries from the "
            "card being written, so a function the machine lacks stops the build "
            "with its name instead of reaching the card. The sources never ship.\n"
            "- Every program or library going onto the card, built here or dropped "
            "in by hand, is checked first: it must be 32-bit ARM (hard-float) and "
            "need nothing newer than the machine's libraries have. If it fails, "
            "the build stops and nothing is written.",
        ]),
        ("Direct write", [
            {"note": "**Write to SD card / SSD** (where available) changes the card "
                     "itself. Take it out of the machine first, and always keep a "
                     "backup image.", "kind": "warn"},
        ]),
        ("USB install stick (JJP)", [
            "On Jersey Jack the button is **Build / make USB install stick…**: it "
            "formats the stick FAT32 and copies the ISO's files on, the only stick a "
            "JJP machine reads.",
            "Writing a stick again copies only the files that changed when it can. "
            "Tick **Write the whole stick again** to format it and copy everything.",
            {"note": "balenaEtcher, dd or Rufus' DD mode sticks fail with 'Failed to "
                     "mount USB stick'.", "kind": "warn"},
            "1. Plug it into the backbox computer. (The front slot works, but can be "
            "thirty times slower: hours to install.)\n"
            "2. Leave the purple security key in, or it stops on \"Security key not "
            "found\".\n"
            "3. Power on; the installer runs by itself. (The Utilities USB-update menu "
            "is for small delta updates only.)",
        ]),
        ("Onto the game's SSD (JJP)", [
            "The stick dialog's **Onto:** row writes the install ISO straight onto the "
            "game's SSD in a dock on this PC, as the machine's installer would, and "
            "reads it back. No stick or key needed to write (the key is to play).",
            {"note": "This **erases the disk**, and needs Administrator.",
             "kind": "warn"},
            "On a disk already holding this install, **Write:** can swap just the boot "
            "menu or one image (same game version), keeping settings and scores. The "
            "disk is checked to be this install before a byte is written.",
        ]),
    ],
    # PAD-1279 (DragonRR): the test card, a tab of its own
    "Test Card": [
        ("What a test card is",
         "A small card that boots any Stern Spike 2 machine straight into a "
         "**TEST CARD** menu, with no game, so a color profile, a picture, a clip or "
         "a sound can be judged on the machine without building and burning a "
         "whole game. It is under 1 GB plus your videos and builds in seconds.\n\n"
         "The menu: **DEFAULT PAD TEST CARD** (the test card, gray and color ramps, "
         "sharpness lines, full white and full black: always on the card), "
         "**IMAGES**, **VIDEOS**, **SCENES**, **SOUNDS**, and **COLOR CORRECTION**. "
         "An entry with nothing on it does nothing."),
        ("Putting things on it",
         "Tick **Test** on a row of the Images, Video or Audio tab, or on a scene "
         "in the Scenes tab's list. A ticked picture or clip goes on with its color "
         "profile, as the project would put it on the machine; a scene goes on as "
         "its resting frame (the frame the Scenes preview opens on), with its edits "
         "and the project's color profile. A scene is drawn when you tick it, and "
         "again when you build while its project is open.\n\n"
         "**Add files…** on the Test card tab adds pictures, videos and sounds from "
         "your PC. They go as they are, with no color profile.\n\n"
         "The list is yours, not a project's: things from several games can go on "
         "one card, up to 64. Rename an entry to change its name on the machine; "
         "the arrows change its place in its list."),
        ("Trying it before you build",
         "**Show the preview** runs the card's menu on this computer with the files "
         "on your list. No card image is needed.\n\n"
         "The buttons under the screen work it as on the machine. For the keyboard, "
         "click the screen first: arrow keys are the flippers, Enter is Start and "
         "Space is Action. Changing the list starts the menu again, and leaving the "
         "tab stops it."),
        ("Building it",
         "**Pick a Spike 2 card image…**: any Stern Spike 2 card image. The test "
         "card takes only its boot and system partitions; nothing of its game "
         "goes on. Then **Build test card…** and write the file to an SD card like "
         "any card image.\n\n"
         "- A video plays whole, at its own frame rate up to 60 frames a second and "
         "in full color, fitted down to the screen, up to five minutes; its sound "
         "plays with it.\n"
         "- A picture is kept pixel for pixel, only fitted down when it is bigger "
         "than the screen."),
        ("Send to machine",
         "**Send to machine** puts a test card on a Spike 2 or Spike 3 machine over "
         "remote access, without taking the card out."),
        ("On the machine",
         "Flippers move between the entries, **START** opens one, **ACTION** goes "
         "back. In a list, START shows the one picked full screen; the flippers "
         "then step to the previous and the next, and START switches the color "
         "correction on and off (on a sound, it plays it again). The caption hides "
         "itself after a few seconds; any button brings it back.\n\n"
         "A video's caption shows the frame rate the machine really reaches beside "
         "the one the video was made at.\n\n"
         "**COLOR CORRECTION** changes brightness, contrast, saturation and each "
         "color's shades live, with the test card on the screen. Once it looks "
         "right, put the same numbers in the Color profile tab."),
    ],
    "Mod Pack": [
        ("What it's for", [
            "A mod pack is a small zip of only your changed files, to share. It works "
            "with the Project Folder at the top.",
            {"cards": [
                {"icon": "upload", "tone": "info", "title": "Export",
                 "text": "your changes, into one pack"},
                {"icon": "download", "tone": "info", "title": "Import",
                 "text": "a pack, onto a matching extract"},
                {"icon": "copy", "tone": "ok", "title": "Transfer mods",
                 "text": "onto another version or model"},
                {"icon": "modpack", "tone": "ok", "title": "Port + build",
                 "text": "onto stock cards, built, in one click"}]},
        ]),
        ("Export", [
            "**Export** packs every change since you last extracted, from every session.",
            {"note": "Re-extracting makes the folder's files the new baseline: export "
                     "first, and keep each firmware version in its own folder.",
             "kind": "warn"},
        ]),
        ("Import", lambda: _mod_pack_import()),
        ("Mod library",
         "Lists packs other owners made for your maker's games.\n\n"
         "- **Install** downloads a pack and adds it to the open project. You see what "
         "it changes before anything is written.\n"
         "- **Share yours** opens the page that says what can be shared and where to "
         "send your pack.\n"
         "- Without internet, the last list is shown."),
        ("Port + build", [
            "Pick the new **stock version** from the maker (a card image, install ISO or "
            "update file, no extracting by hand) and press **Port + build**: a new firmware, the "
            "other model (Pro, Premium, LE), or several cards at once.",
            {"flow": [
                {"icon": "extract", "title": "Extract", "text": "each card"},
                {"icon": "copy", "title": "Transfer", "text": "your mods onto it"},
                {"icon": "write", "title": "Build", "text": "its modded image"}]},
            "- **What's new in this version?** extracts the card and lists the videos, "
            "sounds, pictures and text it **adds**, changes and drops against your "
            "project's version, so you know what may need a replacement of your own. "
            "It also says whether your modes can run on the new game program. The full "
            "list is saved beside the builds.\n"
            "- Each card is extracted once and kept: a What's new and the Port + build "
            "after it share that extract.\n"
            "- Audio slots that now hold a different sound are skipped; the log names "
            "everything skipped.",
        ]),
        ("Transfer mods",
         "**Advanced** (folded under Port + build) does the same move one step at a "
         "time. **Transfer mods from another extract** (where available) carries your edits "
         "onto a newer firmware's extract, or the other model's.\n\n"
         "| Field | What it is |\n"
         "|---|---|\n"
         "| 1: your old extract | Where your mods come **from**. Always needed. |\n"
         "| 3: a clean copy | Optional: a stock extract to compare your old one "
         "against, so only your own changes move. The same version is best. A stock "
         "copy of the new version works too, for Stern sounds and pictures. |\n\n"
         "- Audio is matched by content, so renumbered slots don't matter. A sound's "
         "music modes go where it goes.\n"
         "- The log shows the plan before you confirm, and why anything can't move; "
         "unmatched text is listed in full in **unmatched-text.txt**.\n"
         "- Running it again **replaces** the last run; your own re-pointing is kept.\n"
         "- From a card this app built, fill field 3 with that card's stock extract to "
         "carry both the baked-in mods and the folder's own."),
    ],
    "Partition Explorer": [
        ("What it's for", [
            "Browse a card image (.raw / .img) like a file manager: pull a file off "
            "an old modded card to reuse, or dump a folder to compare two cards.",
            {"note": "Browsing never changes the card. Only **Replace with…** writes "
                     "to it, and only after you confirm."},
            {"note": "It also opens game files and disk images from Jersey Jack, "
                     "Pinball Brothers, Spooky, Dutch Pinball and Barrels of Fun, and "
                     "Chicago Gaming installer images and saved cards. Files inside "
                     "backups and signed updates are read-only."},
        ]),
        ("Open and browse",
         "Pick the card in **Card Image** and press **Open**.\n\n"
         "- The app opens the first Linux (ext4) partition, or on Chicago Gaming the "
         "game's own (emmc.img p2). Switch with the partition "
         "dropdown. FAT and extended partitions are listed but can't be browsed.\n"
         "- Expand folders in the tree. Each loads as you open it, so even a full card "
         "opens at once.\n"
         "- Pick a file to see it in **Preview**: text as text, images and fonts as a "
         "picture with their format and size. Anything too big or of another kind: "
         "extract it instead."),
        ("The map",
         "The map shows what fills the card. Each block is a partition, drawn to "
         "scale; very small ones are drawn a little wider so you can click them.\n\n"
         "- Click a partition to see its folders by size. Click a folder to look "
         "inside. The tree below opens the same folder.\n"
         "- Click a file to pick it in the tree.\n"
         "- To go back, press **Esc** or click the path above the map."),
        ("The Changed column",
         "**Changed** marks the files PAD replaced on THIS card image, with the date "
         "of the last swap. The mark stays after you close the app.\n\n"
         "- It only knows what PAD did. An edit made outside PAD leaves no mark.\n"
         "- If the image is swapped or rebuilt underneath, the marks are dropped.\n"
         "- **Show:** filters the tree to All, Changed (opened out) or Unchanged.\n"
         "- **Find** always searches the whole partition; it clears the filter first."),
        ("Properties and Extract",
         "- Right-click a file > **Properties…**: its full on-card path (as when the "
         "partition is mounted), partition, size and type, plus every swap PAD made "
         "to it on this image and the file each came from.\n"
         "- **Extract Selected** saves the picked file, or a folder and all inside it.\n"
         "- **Extract Whole Partition** dumps everything, handy for diffing two cards."),
        ("Replace a file on the card", [
            "Right-click a file > **Replace with…** to swap in your own: a boot or game "
            "script, a font, the Stern splash screen (sda2, "
            "/usr/local/spike/SternLogo.png; also on Replace Images as \"Boot screen\"). "
            "Your file does NOT have to be the same size.",
            {"cards": [
                {"icon": "check", "tone": "ok", "title": "Same size",
                 "text": "Written straight over the old file's blocks. Nothing to install."},
                {"icon": "disk", "tone": "info", "title": "Bigger or smaller",
                 "text": "The image is mounted through the Linux filesystem driver "
                         "(**WSL2** on Windows) to find or free space. Needs free "
                         "space on that partition; you are told the numbers if not."}]},
            "- The confirm box says which of the two it will be before anything is written.\n"
            "- The file keeps its name, place and permissions, and its Stern validation "
            "record (size too) is refreshed. Files the record doesn't list (the whole "
            "OS partition, for one) have nothing to refresh; the log says so.",
            {"note": "A replace writes into the image at once and there is no undo. "
                     "Work on a copy if the image is precious.", "kind": "warn"},
        ]),
    ],
    "Default Settings": [
        ("What it's for", [
            "Set the operator-adjustment DEFAULTS baked into a card (free play, volume, "
            "pricing, brightness and more), so a fresh card boots the way you want. "
            "The Card Image is the master image set on the Extract tab.",
            {"note": "**Fresh cards only.** A machine uses these on a fresh flash or "
                     "after a factory reset. A machine already set up keeps its own "
                     "settings: Stern keeps them in the card's data partition, "
                     "apart from the game program, and a card made from Stern's "
                     "download has none.",
             "kind": "warn"},
        ]),
        ("Edit and build", [
            {"flow": [
                {"icon": "edit", "title": "Set", "text": "a **New default** for any row"},
                {"icon": "check", "title": "Staged", "text": "by itself, ● marks it"},
                {"icon": "write", "title": "Build", "text": "the next card gets it baked in"}]},
            "- **On card** is the default in the image now (Stern's, unless changed here "
            "before). Rows are grouped: Game, Sound, Lighting, Insider Connected, High "
            "scores.\n"
            "- The log names each change and both values when you leave the field.\n"
            "- The master image is never changed, and the validation record is refreshed.\n"
            "- **Reset Fields** puts every row back to the image's own and clears the "
            "staged changes.\n"
            "- A Range that looks wrong may be the firmware's own: Led Zeppelin 1.22's "
            "two ELECTRIC MAGIC champions default to 2,000,000 under a stated minimum of "
            "5,000,000. The row counts as unchanged until you edit it, and an edit is "
            "pulled into the range (the game rejects anything else).\n"
            "- Click a row's **Range** to change its **Lowest** and **Highest** value; "
            "a changed range shows as 'a - b (card c - d)' and is built in beside the "
            "default. A default outside a narrowed range moves into it. Not offered for "
            "on/off settings, PAD's own choice lists or Master Volume.\n"
            "- Hover a setting's name to see if the machine edits it outside Adjustments.",
        ]),
        ("Presets",
         "Save the form as a named preset with **Save As…** and pick it from the "
         "dropdown any time (its values stage at once).\n\n"
         "- **Apply this preset automatically to every card I build** belongs to the "
         "picked preset: every Write build gets it, without visiting this tab.\n"
         "- Only the settings a game has are applied, so one preset works across titles.\n"
         "- Leave it off when different machines need different defaults."),
        ("Master Volume",
         "The volume the machine comes up at. **On card** is the number the game was "
         "built with: 30 on Led Zeppelin, 10 on Godzilla, 24 on John Wick.\n\n"
         "- The setting's own default is 64 on every Stern card, one past the 63 the "
         "firmware accepts, so the machine ignores it and uses that built-in number.\n"
         "- Setting this row changes both, including the one a factory reset reads.\n"
         "- Fresh cards only, as always: a set-up machine keeps its volume until a "
         "factory reset."),
        ("High scores",
         "The **High Scores** block at the bottom is the board a fresh card boots "
         "with (Stern ships the design team's initials). Every place on the board is "
         "listed, named or not.\n\n"
         "- Each place takes new initials, a player name and, where the firmware has "
         "it, a score.\n"
         "- Each field is capped at the room that place has in the firmware. Initials "
         "are always 3.\n"
         "- **Allow High Scores** and **Reset High Scores After** sit just above it.\n"
         "- A machine that already has scores keeps them."),
        ("All settings (and \"Debug\")", [
            "Under the form is every adjustment in the firmware, with the caption the "
            "machine prints and its id. The **Menu** column says where the machine "
            "shows it:",
            {"cards": [
                {"icon": "list", "tone": "ok", "title": "Adjustments",
                 "text": "The ordinary operator menu."},
                {"icon": "gear", "tone": "info", "title": "Service menu",
                 "text": "Edited on another screen: volume, speakers, software update, "
                         "tournament, redemption."},
                {"icon": "eye", "tone": "warn", "title": "Debug",
                 "text": "No menu shows it: factory tuning, mech timings, developer "
                         "leftovers."}]},
            "- Read from the menu's own pages in the game program, not guessed. A build "
            "whose menu can't be read flags nothing.\n"
            "- Click a header to sort, again to reverse, a third time for the firmware's "
            "order. Values sort as numbers.\n"
            "- **Double-click** a row to set its default, Debug ones too. It stages like "
            "the form; **Back to card value** unstages it. Values are in the firmware's "
            "own units (the form converts a few, like the volume).",
            {"note": "A row set this way has no help text or safety checks. A factory "
                     "value set to something the game never expected is on you.",
             "kind": "warn"},
        ]),
        ("Coin door (Home Editions)", [
            "Jurassic Park The Pin and Star Wars Home Edition ship without a coin door. "
            "Their game ignores the door's interlock switch, though the cabinet board "
            "still has its input. The **Coin door** box appears on those cards only.",
            "- Tick **This machine has a coin door fitted** and the next Build makes the "
            "game use the door as a Pro does: opening it puts up **48V DISABLED / CLOSE "
            "COIN DOOR** until it is shut.\n"
            "- The service buttons work with the door open or shut, as before.\n"
            "- The game's own **COIN DOOR BALL SAVER** setting works then too (off as "
            "shipped, as on a Pro): with it on, opening the door during a ball saves "
            "that ball. **COIN DOOR DISABLE TILT** has nothing to act on, as these "
            "machines have no tilt switch.\n"
            "- Staged with the project and carried by mod packs. A card that has its "
            "coin door already is left as it is.",
            {"note": "Only with a door and its interlock switch fitted. With nothing on "
                     "that input the game reads the door as open all the time and keeps "
                     "the message up.", "kind": "warn"},
        ]),
        ("Final wizard (ends the game)", [
            "On Godzilla, James Bond 007, Jaws, John Wick, Jurassic Park and Elvira's House "
            "of Horrors, playing the final wizard ends the player's game: every ball they "
            "have left ends the moment it starts. No setting of the game's changes that. "
            "The **Final wizard** box appears on those cards only.",
            "- Tick **The final wizard does not end the game** and the next Build changes "
            "the game so the player goes on to their remaining balls after it.\n"
            "- It changes the game itself (same card size), so it works on a machine that "
            "is already set up.\n"
            "- The other Player Challenge games end as they always have.\n"
            "- Staged with the project and carried by mod packs.",
            {"note": "A Player Challenge game that is the final wizard itself plays on after "
                     "it as well."},
        ]),
        ("Make the game treat the topper as installed", [
            "Some games lock a feature behind the topper accessory being fitted. Venom only "
            "offers the Ghost Rider host on the character-select screen when a topper is "
            "detected; Jaws hides the The Shark Is Broken challenge and John Wick hides "
            "the Tick Tock Mr. Wick challenge from the mode-of-play menu. Godzilla hides "
            "the King of the Monsters Time Attack challenge from its mode-of-play menu. "
            "The **Topper** "
            "box appears only on the games checked to work this way, and names the "
            "feature it frees.",
            "- Tick **Make the game treat the topper as installed** and the next Build "
            "makes the game read the topper as fitted, so the feature is available on a "
            "cabinet that has none.\n"
            "- It changes the game itself (same card size), so it works on a machine that "
            "is already set up.\n"
            "- A cabinet without the topper drives nothing extra and raises no node-board "
            "error (the topper is an optional board).\n"
            "- Staged with the project and carried by mod packs.",
            {"note": "The box is shown only where flipping this gate was confirmed to free "
                     "the feature. A game whose topper content is unlocked another way "
                     "(an in-play unlock, say) does not get the box."},
        ]),
        ("Show hidden settings on the machine", [
            "**Show hidden settings in the machine's menu…** moves where the Feature "
            "Adjustments page stops, so the machine lists and edits the Debug settings "
            "after it.",
            "- The page is one straight run: everything up to your pick comes along. You "
            "can't show one and skip its neighbour.\n"
            "- Staged for the next Build by name, so a different game version can't "
            "show the wrong ones.\n"
            "- The tail often mixes useful settings with factory test entries and the "
            "game's own bookkeeping flags.\n"
            "- Titles whose menu couldn't be fully read don't offer the button.",
            {"note": "This changes one instruction in the game's program (same card "
                     "size, validation refreshed). Checked against the firmware but not "
                     "yet on a real machine.", "kind": "warn"},
        ]),
    ],
    "Emulate Spike1": [
        ("What it runs", [
            "Runs a Stern Spike 1 card image on this PC. Pick the card, press **Start**, "
            "and the game boots to its own attract on its own display, with sound.",
            {"cards": [
                {"icon": "image", "tone": "info", "title": "2015-2016 dot-matrix games",
                 "text": "WrestleMania, KISS, Game of Thrones, Ghostbusters and more."},
                {"icon": "text", "tone": "info", "title": "2012 home models",
                 "text": "Transformers The Pin and its siblings: no dot matrix, two "
                         "8-digit 16-segment displays."}]},
            "The game is an ARM program, so an emulator runs it with a software model "
            "of the machine's boards.",
        ]),
        ("Getting started", [
            "It runs on Windows, and on a Mac in a container (Docker Desktop or Colima). "
            "On a Mac there are no save states, and every start reads the card.",
            {"flow": [
                {"icon": "sd", "title": "Pick", "text": "a Spike 1 card image"},
                {"icon": "download", "title": "Start",
                 "text": "the first time downloads the emulator, checked against this app"},
                {"icon": "play", "title": "Play",
                 "text": "later starts are quick; a card picked before is reused"}]},
            "- Nothing is compiled on your PC and no packages are needed.\n"
            "- **Fix setup** installs whatever is missing and says what is left. Start "
            "does the same by itself, so you only need it when something went wrong.\n"
            "- Network blocks the download? Fix setup offers a file picker: fetch the "
            "file on another machine; it is checked against the same checksum.",
        ]),
        ("The app's own Linux",
         "**Fix setup** can install a private WSL distro, **PAD-Runtime**, with the "
         "emulator already in it. Your own distro is not touched, and a PC with WSL "
         "but no distro can still run a game.\n"
         "- A one-time download of about 414 MB. Start never does it: use **Fix "
         "setup**, **Install** on the Visual Pinball tab's PAD runtime row, or "
         "**Update emulator Linux…** on the Stern Spike 2 Emulate tab (shown there "
         "when the installed one is older than this app).\n"
         "- Once installed, everything the app sends to Linux runs there: the "
         "emulators, extract and write, the disk tools and the card builder.\n"
         "- Set `PAD_RUNTIME=0` to use the PC's default distro instead."),
        ("Freeing space",
         "Right-click **Fix setup** to give space back. Each choice says what it will "
         "delete first, refuses while a game runs, and reports what it freed.\n\n"
         "| Choice | Deletes |\n"
         "|---|---|\n"
         "| Delete the emulator's data | the extracted games, card caches and save states |\n"
         "| Delete downloaded files | the emulator and the runtime image (re-downloadable) |\n"
         "| Remove the app's Linux | the PAD-Runtime distro itself |\n\n"
         "The emulator's work lives on a disk of its own, so removing the runtime "
         "keeps your save states."),
        ("Playing",
         "The display window shows the machine's screen; on a 2012 home model, its two "
         "16-segment displays with the words they spell underneath. A switch/LED "
         "window beside it lists every switch by name and position, read from the "
         "running game.\n\n"
         "| Key | Does |\n"
         "|---|---|\n"
         "| Arrow keys | flippers |\n"
         "| 1 | Start |\n"
         "| 5 | coin |\n"
         "| T | tilt |\n\n"
         "- Keys work in the display window; the full legend is in the window.\n"
         "- Click a switch to pulse it, as a rolling ball would. Right-click to hold "
         "it closed.\n"
         "- The coin door and service buttons are drawn as on the real door, and the "
         "trough shows each ball. Coin up and press Start to serve a ball and play a "
         "full game."),
        ("2012 home models",
         "Transformers The Pin and its siblings have no coin door, no service buttons "
         "and no operator menu, so those are drawn dead.\n"
         "- **Test mode:** hold both flippers for three seconds.\n"
         "- Their sound runs at the rate the game's own DAC asks for, not CD rate."),
        ("Save states", [
            "Snapshot a running game, mid-ball, and come back to it later.",
            {"flow": [
                {"icon": "save", "title": "Save now",
                 "text": "into a named slot; the game freezes a second or two"},
                {"icon": "refresh", "title": "Load",
                 "text": "swaps the running game for the slot, even after a restart"},
                {"icon": "play", "title": "Resume",
                 "text": "right where it was: display, switches and sound live"}]},
            "- A slot loads only into the title it was saved from.\n"
            "- Each takes about 15-50 MB on the WSL disk, survives emulator rebuilds "
            "and stays until deleted. **Rename** and **Delete** are on the same list.",
        ]),
        ("Good to know",
         "- **Volume** and **Mute** are this tab's speaker, live on a running game. The "
         "game's own volume is on the coin door, as on the machine.\n"
         "- The operator adjustments baked into the card are on the **Default "
         "Settings** tab, which works without the emulator.\n"
         "- After you change pictures, or sounds of the same length, the next **Start** "
         "begins from the last boot. Other changes need a full boot, and the log says why.\n"
         "- **Restart WSL…** clears a wedged emulator (a frozen window, a game that "
         "will not stop). It closes **all** WSL sessions and takes about 15 seconds; "
         "your card and settings are untouched."),
    ],
    "Key Server": [
        ("What it is for",
         "- **The keys stay in this PC.** A machine, or PAD on another PC, borrows "
         "its key over your network. This PC has to be on for a machine to start "
         "its game.\n"
         "- **Or a key stays in its machine.** PAD borrows it from there to run the "
         "game on this PC. The machine has to be on.\n"
         "- One key serves one user at a time."),
        ("The key server",
         "- **Start the key server** runs it in the notification area. PAD can be "
         "closed.\n"
         "- **Start with Windows** starts it each time you sign in.\n"
         "- Each key has a row. Pick the game the key is for: a machine asks for "
         "its key by game name.\n"
         "- The row says who has the key. **Take back** frees it.\n"
         "- **Share keys with the network** asks Windows for permission once."),
        ("Setting up a machine", [
            "Pick where the key stays first: **In this PC** or **In the machine**.",
            "Pick the USB stick from the list of sticks plugged into this PC and "
            "press **Write the setup stick**. On the machine, open the service "
            "menu's USB Update screen with the stick in. Hold the left flipper "
            "button and press Plus, Minus, Plus, Minus, then ENTER twice. The game "
            "restarts. The machine then has remote access, and it borrows its key "
            "from this PC or lends its own. The tab shows these steps too.",
            "**Write a take-off stick** takes remote access and key borrowing or "
            "lending off the machine again. It runs the same way.",
            {"note": "Nothing is reinstalled. Scores, audits and settings stay. "
                     "Remote access lets in only the PC that wrote the stick."},
            "A machine that already has remote access needs no stick: type its "
            "address and press **Set up over the network**.",
            "A machine that borrows still uses a key plugged into the machine "
            "itself first."]),
        ("Using the key that stays in the machine", [
            "Choose **In the machine**, set the machine up, and type its address. "
            "The **Network** tab finds it. Then press **Use this machine's key in "
            "Emulate**.",
            "**Start** on the Emulate tab takes the key over the network. The "
            "machine shows SECURITY KEY MISSING meanwhile. **Stop** hands the key "
            "back and the machine's game starts again by itself.",
            "The machine and PAD cannot use the key at the same time."]),
    ],
    "Emulate JJP": [
        ("What it runs",
         "Runs the real Jersey Jack game on this PC, in its own resizable window, with "
         "sound. The game is a native Linux program, so it simply runs: no CPU "
         "emulation. It boots through its own startup into attract."),
        ("The purple USB key", [
            {"note": "The purple JJP security key is required and cannot be worked "
                     "around: the game's code is encrypted, and the key holds the "
                     "decryption key.", "kind": "warn"},
            "- Without it the game stops at once with \"Sentinel key not found\", as a "
            "real machine does.\n"
            "- A key is per title: one game's key will not start another.\n"
            "- Plug it into this PC before **Start**; the app hands it to the emulator.\n"
            "- Key on another PC? Pick **On another PC** in the Security key card, enter "
            "the key server and bus ID, and **Test**: **Start** borrows it over the "
            "network and **Stop** hands it back.\n"
            "- Key in your JJP machine? The **Key Server** tab sets the machine up to "
            "lend it, with remote access. For key lending alone, write a **Key sharing "
            "stick for a JJP machine** "
            "there and run it on the machine with the game's hot fix. Then type the "
            "machine's IP address and leave the bus ID empty. While PAD uses the key "
            "the machine shows SECURITY KEY MISSING; it plays again after **Stop**.",
        ]),
        ("Getting started", [
            {"flow": [
                {"icon": "lock", "title": "Plug in", "text": "the game's purple key"},
                {"icon": "folder", "title": "Pick", "text": "a JJP game ISO"},
                {"icon": "play", "title": "Start",
                 "text": "the first time restores several GB, a few minutes; later quick"}]},
            "The ISO is mounted **read only** and the game runs on a temporary overlay "
            "in memory.\n"
            "- What it writes (settings, high scores, the manual pages it renders on "
            "first boot) is thrown away on Stop.\n"
            "- Every start begins from a known state, and a crash cannot harm the image.",
        ]),
        ("Playing",
         "The switch matrix opens with the game: every switch and light drawn on the "
         "game's own playfield photograph, and the switches listed by name.\n"
         "- Click a switch to pulse it, as a rolling ball would.\n"
         "- Right-click to hold it closed: balls in the trough, the coin door.\n"
         "- The game reacts exactly as on the machine."),
        ("Good to know",
         "- **Restart game**, beside Stop, starts the game again, as switching the "
         "machine off and on does. The game window and the switch matrix stay open, "
         "and the game keeps the settings and scores it saved this run.\n"
         "- **Volume** is this PC's level for the game and its boot menu, not the "
         "machine's own setting. It changes a running game at once.\n"
         "- WSL has no sound card, so sound goes through Windows. If music sounds "
         "wrong, judge by ear: a plain test tone passes cleanly even when music is "
         "distorted.\n"
         "- **Fix stuck state** restarts WSL to clear a wedged emulator (a frozen "
         "window, a game that will not stop). It closes **all** WSL sessions and takes "
         "about 15 seconds; your ISO and settings are untouched."),
    ],
    "Emulate DP": [
        ("What it runs",
         "Runs the real Dutch Pinball game on this PC, with sound, into attract. The "
         "emulator stands in for the machine's controller board and gives you every "
         "switch.\n\n"
         "| | The Big Lebowski | Alice's Adventures in Wonderland |\n"
         "|---|---|---|\n"
         "| Windows | one | two: the main screen and the round one |\n"
         "| Disk image | the machine's `.img` | the `full_image` installer |\n"
         "| Update zip on top | Yes | No |"),
        ("Getting started", [
            {"flow": [
                {"icon": "disk", "title": "Pick", "text": "the machine's disk image"},
                {"icon": "plus", "title": "Add",
                 "text": "an update zip, if you like (The Big Lebowski)"},
                {"icon": "play", "title": "Start",
                 "text": "the first time copies the game out: several GB, a few minutes"}]},
            "- The disk image is the only place most of the game's pictures and sounds "
            "are; update zips carry only what changed.\n"
            "- The update can be the official zip or one the Write tab built. It is laid "
            "over the image's version the way the machine installs it, so you can play "
            "a mod before it goes on a USB stick.\n"
            "- Both files are only read. Later starts are quick.\n"
            "- **On a Mac** the game runs in a container (Docker or similar) and opens "
            "in Screen Sharing. The password is `pinball`.\n"
            "- While a game is starting, **Start** is **Cancel**: it stops the copy and "
            "throws the half-copied game away.",
        ]),
        ("Playing",
         "The switch window opens beside the game: its own drawing of the machine "
         "with every switch on it (for Alice, a list), and all the switches by name.\n"
         "- Hold a switch with the mouse (a flipper, a ball in the scoop). "
         "Right-click to latch it until you right-click again.\n"
         "- Closed it? **Switches window** brings it back.\n\n"
         "### Keys (switch window focused)\n"
         "| Key | The Big Lebowski | Alice |\n"
         "|---|---|---|\n"
         "| Flippers | N and M | the Shift keys |\n"
         "| Start | 1 | 1 |\n"
         "| Coin | 3 | |\n"
         "| Service | 7, 8, 9, 0 | 7 Escape, 0 Enter, 8 and 9 volume |"),
    ],
    "Emulate BoF": [
        ("What it runs",
         "Runs the real Barrels of Fun game on this PC, in its own window, through its "
         "hardware check into attract. The game is a native Linux program; the "
         "emulator answers it as the machine's own boards would.\n\n"
         "| Game | Runs here |\n"
         "|---|---|\n"
         "| Dune | Yes |\n"
         "| Winchester Mystery House | Yes |\n"
         "| Labyrinth | Yes |\n"
         "| Bon Jovi | Yes |"),
        ("Getting started", [
            {"flow": [
                {"icon": "file", "title": "Pick",
                 "text": "the `.fun` update file, or one the Write tab built"},
                {"icon": "play", "title": "Start",
                 "text": "the first time unpacks 2-4 GB, a minute or two"},
                {"icon": "emulate", "title": "Play",
                 "text": "and check a mod before it goes on a USB stick"}]},
            "- The file is only read.\n"
            "- The last two builds are kept, so the same file starts quickly again; a "
            "rebuilt mod is unpacked fresh.\n"
            "- **On a Mac** the game runs in a container (Docker or similar) and opens "
            "in Screen Sharing. The password is `pinball`.\n"
            "- While a game is starting, **Start** is **Cancel**: it stops the unpack "
            "(slow on a slow or busy drive) and throws the half copy away.",
        ]),
        ("Playing",
         "The switch window opens beside the game: its own playfield drawing with "
         "every switch on it, and all the switches by name.\n"
         "- Hold a switch with the mouse (a flipper, a ball in a scoop). Right-click "
         "to latch it until you right-click again.\n"
         "- **Plunge** puts the shooter-lane ball into play, **Drain** sends one back "
         "to the trough, **Coin door** opens or shuts it.\n"
         "- The game's window moves and resizes like any other; the picture scales.\n"
         "- Closed the switch window? **Switches window** brings it back.\n\n"
         "### Keys (switch or game window focused)\n"
         "| Key | Does |\n"
         "|---|---|\n"
         "| Z and / (or Shift) | flippers |\n"
         "| 1 | Start |\n"
         "| 5 | coin |\n"
         "| Space | Launch |\n"
         "| P | Plunge |\n"
         "| D | Drain |"),
        ("Good to know",
         "- Each game keeps its settings, audits and high scores between runs, as a "
         "machine does.\n"
         "- Sound follows **Mute**; the game's own volume is in its service menu."),
    ],
    "Emulate AP": [
        ("What it runs",
         "Runs the real American Pinball game on this PC, in its own window, with "
         "sound, into attract. The game carries its own stand-in for the controller "
         "board; the emulator gives it the Python it runs on, a full trough, the coin "
         "door shut, and every switch.\n\n"
         "| Game | Runs here | Playfield picture |\n"
         "|---|---|---|\n"
         "| Houdini | Yes | Yes |\n"
         "| Oktoberfest | Yes | Yes |\n"
         "| Hot Wheels | Yes | Yes |\n"
         "| Legends of Valhalla | Yes | Yes |\n"
         "| Galactic Tank Force | Yes | Yes |\n"
         "| Barry-O's BBQ Challenge | Yes | Yes |"),
        ("Getting started", [
            {"flow": [
                {"icon": "gear", "title": "Set up",
                 "text": "once: downloads the games' Python, about 600 MB"},
                {"icon": "file", "title": "Pick",
                 "text": "the `.pkg` game-code file, or one the Write tab built"},
                {"icon": "play", "title": "Start",
                 "text": "a new .pkg is unpacked once, under a minute"}]},
            "- Until set-up is done the tab says so, with **Set up emulator…** to do it "
            "now. The same button installs the app's own Linux when this PC lacks it "
            "(this emulator is not built for the PC's own WSL distro).\n"
            "- The file is only read. A rebuilt mod is unpacked fresh.\n"
            "- **Cache…** shows what is kept and deletes it.\n"
            "- **On a Mac** the game runs in a container (Docker or similar) and opens "
            "in Screen Sharing. The password is `pinball`.\n"
            "- While a game is starting, **Start** is **Cancel**.",
        ]),
        ("Playing", [
            "The virtual playfield opens beside the game and looks like the Stern and "
            "JJP ones. Switches, lights and coils sit on the playfield picture where "
            "there is one, lit in the game's colors. A green dot is a switch the game "
            "sees made. A coil's square lights when the game fires it. The cabinet's "
            "own lights, such as the Start button, sit in a column at the left.",
            {"flow": [
                {"icon": "play", "title": "Start", "text": "serves a ball to the shooter lane"},
                {"icon": "up", "title": "Plunge", "text": "puts it into play"},
                {"icon": "grip", "title": "Hit", "text": "press the switches it would hit"},
                {"icon": "down", "title": "Drain",
                 "text": "ends the ball, or re-serves it during ball save"}]},
            "There is no ball physics. Ball save is the first seconds after the ball "
            "reaches the playfield (12 on Legends of Valhalla).\n"
            "- Hold a switch with the mouse; hold the right button on one to rip it "
            "(a spinner spinning).\n"
            "- Closed the playfield, or lost it behind the game? **Playfield window** "
            "beside Stop brings it to the front.\n"
            "- **Stop emulator** at the bottom of the playfield window ends the game.\n\n"
            "### Keys (playfield or game window focused)\n"
            "| Key | Does |\n"
            "|---|---|\n"
            "| Arrow keys | flippers |\n"
            "| 1 | Start |\n"
            "| 5 | coin (two or four make a credit) |\n"
            "| Space | Action button |\n"
            "| T | tilt |\n"
            "| Letters beside switches | press them |\n"
            "| F / D | plunge / drain |\n"
            "| C | open or shut the coin door |\n"
            "| Backspace, -, =, Enter | service buttons |\n"
            "| Pause or F9 | freeze the game (playfield window) |",
        ]),
        ("Good to know",
         "- Hot Wheels, Galactic Tank Force and Barry-O's BBQ Challenge play through "
         "American Pinball's own player, which only one game at a time can use.\n"
         "- **Volume** and **Mute** change the sound while it plays; the game's own "
         "volume is in its service menu.\n"
         "- **Stop** ends the game and closes the switch window. So does closing any "
         "of the game's windows with its X."),
    ],
    "Emulate Spooky": [
        ("What it runs",
         "Runs the real Spooky Pinball game on this PC, in its own window, with sound. "
         "The emulator answers the game as its controller board would, with a full "
         "trough, and gives you every switch. Pick the update file named as the "
         "machine wants it: the emulator tells the games apart by that name.\n\n"
         "| Game | Update file | Runs here |\n"
         "|---|---|---|\n"
         "| Beetlejuice | `v….beetlejuice` | Yes |\n"
         "| Scooby-Doo | `v….scooby` | Yes |\n"
         "| Texas Chainsaw Massacre | `tcm-….pkg` | Yes |\n"
         "| Evil Dead | `….ed` | Yes |\n"
         "| Looney Tunes | `….looney` | Yes |\n"
         "| Halloween | `code_H78.pkg` | Yes |\n"
         "| Ultraman | `code_UM.pkg` | Yes |\n"
         "| Rick and Morty | `rm-gamecode-….pkg` | Yes |\n"
         "| Alice Cooper's Nightmare Castle | `ac-gamecode.pkg` | Yes |\n"
         "| Jetsons | `Jetsons_Code.zip` | Yes, DMD in a window of its own |\n"
         "| Domino's | `DOM_v6.zip` | Yes, DMD in a window of its own |\n"
         "| Rob Zombie | `rzupdate_V26.zip` | Yes, DMD in a window of its own |\n"
         "| Total Nuclear Annihilation | | not yet: its update cannot be opened |\n"
         "| America's Most Haunted | | not yet: its update has no game program |\n\n"
         "The DMD games' window has the display, every switch, the balls and the "
         "sound, and needs no app Linux."),
        ("Getting started", [
            {"flow": [
                {"icon": "file", "title": "Pick",
                 "text": "the update file, or one the Write tab built"},
                {"icon": "play", "title": "Start",
                 "text": "the first time unpacks it in the app's Linux, a few minutes"},
                {"icon": "refresh", "title": "Load",
                 "text": "the game takes a minute or two, as on the machine"}]},
            "- The file is only read; the unpacked copy is kept, so the next start skips "
            "that. **Cache…** beside Browse… shows what is kept and deletes it.\n"
            "- The first Start of Rick and Morty or Alice Cooper also downloads the "
            "Python those two run on (once, a few minutes).\n"
            "- The game draws on this PC's graphics card through WSL. Where WSL has no "
            "graphics card it draws on the processor, much slower.\n"
            "- While a game is starting, **Start** is **Cancel**: it throws a "
            "half-unpacked copy away.",
        ]),
        ("Playing", [
            "The virtual playfield opens beside the game once it reaches attract, as on "
            "the American Pinball and Stern Emulate tabs. Spooky ships no playfield "
            "picture, so the switches are a list; a green dot is a switch the game sees "
            "made.",
            {"flow": [
                {"icon": "play", "title": "Start", "text": "serves a ball to the shooter lane"},
                {"icon": "up", "title": "Plunge",
                 "text": "presses Launch; the game fires the ball"},
                {"icon": "grip", "title": "Hit", "text": "press the switches it would hit"},
                {"icon": "down", "title": "Drain",
                 "text": "ends the ball, or re-serves it during ball save"}]},
            "- There is no ball physics. Hold a switch with the mouse; hold the right "
            "button on one to rip it (a spinner spinning).\n"
            "- Closed the playfield? **Playfield window** beside Stop brings it back.\n\n"
            "### Keys (playfield window focused)\n"
            "| Key | Does |\n"
            "|---|---|\n"
            "| Arrow keys | flippers |\n"
            "| 1 | Start |\n"
            "| 5 | coin |\n"
            "| Space / Down | Launch / Action button |\n"
            "| T | tilt |\n"
            "| Letters beside switches | press them |\n"
            "| F / D | plunge / drain |\n"
            "| Backspace, -, =, Enter | service buttons |\n"
            "| Pause or F9 | freeze the game |\n\n"
            "The same keys work in the game's own window, except the ones the game uses "
            "there itself (Beetlejuice: Enter starts, Space launches, the arrows flip).",
        ]),
        ("Good to know",
         "- **Volume** and **Mute** (and the VOL bar in the playfield window) set the "
         "game's sound live. The game's own volume is in its service menu.\n"
         "- **Stop** ends the game and closes the playfield; so does closing the "
         "game's window.\n"
         "- The game keeps its settings, audits and high scores between runs, as a "
         "machine does."),
    ],
    "Emulate PB": [
        ("What it runs",
         "Runs the real Pinball Brothers game on this PC, in its own window. Each game "
         "is two Linux programs (the rules and the screen); the emulator stands in "
         "for the controller boards (Predator's FAST boards, or the I/O boards the "
         "others share), with six balls in the trough.\n\n"
         "| Game | Runs here |\n"
         "|---|---|\n"
         "| Predator | Yes |\n"
         "| Alien | Yes |\n"
         "| ABBA | Yes, but videos its updates lack play as a dark stand-in |\n"
         "| Queen | Yes |"),
        ("Getting started", [
            "Pick the `.upd` update for the version you want. Pinball Brothers ships a "
            "full update, then follow-ups with only what changed: pick the follow-up, "
            "with the rest in the same folder, and the emulator uses them all.\n\n"
            "| Game | Pick | Also in the folder |\n"
            "|---|---|---|\n"
            "| Predator | `pbpp_predator_game_1_0_1.upd` | the full "
            "`pbpp_predator_game_1_0.upd` |\n"
            "| Alien | `pbap412.upd` | `pbap411.upd`, and the first time "
            "`clonezilla-live-alien40.iso` |\n"
            "| ABBA | `pbap145.upd` | `pbap141.upd`, and the first time "
            "`clonezilla-live-alien40.iso` |\n"
            "| Queen | `pbq0210G.upd` | `clonezilla-live-queen20d.iso` (about 10 GB) |\n\n"
            "- Alien's restore image is the machine's own Linux, which Alien and ABBA "
            "both run on. Queen's holds its pictures, videos and sound.\n"
            "- Pick a restore image itself to play the game as it left the factory. The "
            "files are only read.",
            {"flow": [
                {"icon": "gear", "title": "Set up",
                 "text": "Predator only: about 150 MB of sound and video libraries, once"},
                {"icon": "file", "title": "Pick", "text": "the update, as above"},
                {"icon": "play", "title": "Start",
                 "text": "the first time unpacks it, a few minutes"}]},
            "- **Set up emulator…** does the set-up ahead of time; otherwise the first "
            "Start does it. Alien and ABBA need none.\n"
            "- First-start unpack: Predator about 5 GB, Alien's restore image about "
            "3.5 GB, a full Alien or ABBA update about 2.5 GB. It is kept, so the same "
            "file starts quickly again; **Cache…** beside Browse… shows and deletes it.\n"
            "- **On a Mac** the game runs in a container (Docker or similar) and opens "
            "in Screen Sharing. The password is `pinball`.\n"
            "- While a game is starting, **Start** is **Cancel**: it throws a "
            "half-unpacked copy away.",
        ]),
        ("Playing", [
            "The virtual playfield opens beside the game once it reaches attract, as on "
            "the American Pinball and Stern Emulate tabs. These games ship no playfield "
            "picture, so the switches are a list; a green dot is a switch the game sees "
            "made, and the lights are the LEDs the game has lit.",
            {"flow": [
                {"icon": "play", "title": "Start", "text": "serves a ball to the shooter lane"},
                {"icon": "up", "title": "Launch", "text": "Space fires it into play"},
                {"icon": "grip", "title": "Hit", "text": "press the switches it would hit"},
                {"icon": "down", "title": "Drain", "text": "sends it back to the trough"}]},
            "- There is no ball physics. Hold a switch with the mouse; hold the right "
            "button on one to rip it (a spinner spinning).\n"
            "- **Queen** has no Launch button: both flippers launch, and also start the "
            "song picked on the song select each ball begins with (F does both).\n"
            "- Closed the playfield? **Playfield window** brings it back.\n\n"
            "### Keys (playfield or game window focused)\n"
            "| Key | Does |\n"
            "|---|---|\n"
            "| Arrow keys | flippers |\n"
            "| 1 | Start |\n"
            "| 5 | coin |\n"
            "| Space | Launch button |\n"
            "| T | tilt |\n"
            "| Letters beside switches | press them |\n"
            "| F / D | plunge / drain |\n"
            "| Backspace, -, =, Enter | the coin door's buttons |\n"
            "| Pause or F9 | freeze the game |",
        ]),
        ("Good to know",
         "- **Volume** and **Mute** (and the VOL bar in the playfield window) set the "
         "game's sound live. The game's own volume is in its service menu.\n"
         "- **Stop** ends the game and closes the playfield.\n"
         "- The game keeps its settings, audits and high scores between runs, as a "
         "machine does."),
    ],
    "Emulate SAM": [
        ("What it runs",
         "Plays a Stern (1999 to 2014), Sega or Data East game on this PC. The display is on the tab, the "
         "sound comes from your speakers.\n\n"
         "| Games | File |\n"
         "|---|---|\n"
         "| Stern SAM (2006 to 2014) | the code file (`.bin`) |\n"
         "| Stern Whitestar (1999 to 2006) | the ROM zip |\n"
         "| Sega | the ROM zip |\n"
         "| Data East with a dot matrix display | the ROM zip |\n\n"
         "The games run in PinMAME. If it isn't on this computer, the tab says how to "
         "get it."),
        ("Getting started", [
            "Pick the game's file: the original, or one you built with this app. The file "
            "is only read.",
            {"flow": [
                {"icon": "file", "title": "Pick", "text": "the `.bin` or the ROM zip"},
                {"icon": "play", "title": "Start game",
                 "text": "the display lights up in a few seconds"}]},
            "- A file you built plays with your changes in it.\n"
            "- A ROM zip needs all of the game's ROM files in it, as they came.\n"
            "- Some games check themselves first, The Avengers and Jurassic Park for up to 40 seconds. You can press Start "
            "early: the app presses it again until the game takes it.",
        ]),
        ("Playing", [
            {"flow": [
                {"icon": "play", "title": "Start", "text": "add coins, then Start serves a ball"},
                {"icon": "up", "title": "Launch", "text": "F sends it into play"},
                {"icon": "grip", "title": "Hit", "text": "press the switches it would hit"},
                {"icon": "down", "title": "Drain", "text": "B sends it back to the trough"}]},
            "- There is no ball physics. Hold a switch with the mouse. Right-click keeps "
            "it closed.\n\n"
            "### Keys (click the display first)\n"
            "| Key | Does |\n"
            "|---|---|\n"
            "| Left / Right | flippers |\n"
            "| Up | both flippers |\n"
            "| 5 | coin |\n"
            "| 1 | Start |\n"
            "| F / B | launch / drain |\n"
            "| T | tilt |\n"
            "| C | open or shut the coin door (SAM) |\n"
            "| Enter | service menu, and pick a line (Data East: move one line) |\n"
            "| - / + | move in the service menu. On Whitestar and Sega these are the Red and Green buttons, "
            "which set the volume outside the menu. On Data East + is the Green button, which turns "
            "around which way Enter moves |\n"
            "| Backspace | back out of it (SAM) |",
        ]),
        ("Good to know",
         "- **Volume** and **Mute** set the game's sound live. The game's own volume is "
         "in its service menu, or on the Red and Green buttons of a Whitestar or Sega game.\n"
         "- The game keeps its settings and high scores between runs, as a machine does."),
    ],
    "Emulate CGC": [
        ("What it runs",
         "Runs the real Chicago Gaming game on this PC, in its own window. The emulator "
         "stands in for the machine's boards, with the balls in the trough.\n\n"
         "| Game | Runs here |\n"
         "|---|---|\n"
         "| Medieval Madness | Yes |\n"
         "| Attack From Mars | Yes |\n"
         "| Monster Bash | Yes |\n"
         "| Cactus Canyon | Yes |\n"
         "| Pulp Fiction | Yes, with its service monitor as the picture |"),
        ("Getting started", [
            "Pick the game's installer or card image (`.img`): one from Chicago Gaming, "
            "or one you built with this app. The file is only read.",
            {"flow": [
                {"icon": "file", "title": "Pick", "text": "the game's `.img`"},
                {"icon": "play", "title": "Start",
                 "text": "the first time unpacks it, then it loads in under a minute"}]},
            "- The unpacked game is kept, so the same file starts quickly again. Pulp "
            "Fiction takes about 4 GB, the others under 1 GB. **Cache…** beside Browse… "
            "shows and deletes them.\n"
            "- A card you built plays with your changes in it.\n"
            "- **On a Mac** the game runs in a container (Docker or similar) and opens "
            "in Screen Sharing. The password is `pinball`.\n"
            "- While a game is starting, **Start** is **Cancel**.",
        ]),
        ("Playing", [
            "The virtual playfield opens beside the game. These games ship no playfield "
            "picture, so the switches and lamps are lists. Lamps have numbers, "
            "because the games don't name them.",
            {"flow": [
                {"icon": "play", "title": "Start", "text": "add coins, then Start serves a ball"},
                {"icon": "up", "title": "Plunge", "text": "F fires it into play"},
                {"icon": "grip", "title": "Hit", "text": "press the switches it would hit"},
                {"icon": "down", "title": "Drain", "text": "D sends it back to the trough"}]},
            "- There is no ball physics. Hold a switch with the mouse; hold the right "
            "button on one to rip it (a spinner spinning).\n"
            "- Closed the playfield? **Playfield window** brings it back.\n\n"
            "### Keys (playfield or game window focused)\n"
            "| Key | Does |\n"
            "|---|---|\n"
            "| Arrow keys | flippers |\n"
            "| 1 | Start |\n"
            "| 5 | coin |\n"
            "| F / D | plunge / drain |\n"
            "| Pause or F9 | freeze the game |",
        ]),
        ("Save states", [
            "**Save states** keeps the running game as it is and goes back to it later. "
            "It works on Windows, for every game but Pulp Fiction.",
        ]),
        ("Good to know",
         "- After you change sounds but not their length, the next **Start** begins from "
         "the last boot. Pulp Fiction, multi-boot cards and Macs always boot in full.\n"
         "- **Volume** and **Mute** set the game's sound live. The game's own volume is "
         "in its service menu.\n"
         "- **Stop** ends the game and closes the playfield; so does closing the "
         "game's window.\n"
         "- The game keeps its settings and high scores between runs, as a machine does."),
    ],
    "Emulate Pinball 2000": [
        ("What it runs",
         "Plays Revenge From Mars or Star Wars Episode I on this PC, with the sounds you put in its chips. "
         "It works on Windows and on a Mac."),
        ("Getting started", [
            "Pick a zip with all the machine's chips: your own dumps, or the zip **Write** made from them. The file "
            "is only read.",
            "- The zip needs U100 and U101 (the game), and U109 and U110 (the sounds).\n"
            "- The first **Start** downloads the Encore emulator, about 3 MB."]),
        ("Playing", [
            "The game opens in its own window. Click it, then use the keyboard. There is no ball physics: the keys "
            "work the switches a ball would hit.\n\n"
            "| Key | Does |\n"
            "|---|---|\n"
            "| C | coin |\n"
            "| S or Space | Start |\n"
            "| F7 / F8 | left / right flipper |\n"
            "| F4 | open or shut the coin door |\n"
            "| Enter / Esc | operator menu: enter / back |\n"
            "| Ctrl+Alt+G | let go of the mouse |\n\n"
            "The **Keys** card on the tab lists the picked game's own keys too."]),
        ("Good to know",
         "- **Volume** and **Mute** set the game's sound while it plays.\n"
         "- If Windows does not show the game's window, the app starts the game once more by itself. If that does "
         "not help, press **Restart WSL…**. It closes everything running in WSL.\n"
         "- **On a Mac** the game runs in a container (Docker or similar). **Game window** shows it "
         "in Screen Sharing. The password is `pinball`."),
    ],
    "Emulate Pedretti": [
        ("What it runs",
         "Runs the real Pedretti Gaming game on this PC, in its own window. The emulator "
         "stands in for the machine's boards, with the balls in the trough.\n\n"
         "| Game | Runs here |\n"
         "|---|---|\n"
         "| Tales of the Arabian Nights | Yes |\n"
         "| Funhouse 2.0 | No: it is built for a different computer |"),
        ("Getting started", [
            "Pick the game's update (`update.zip`): the one from Pedretti Gaming, or one "
            "you built with this app. The file is only read.",
            {"flow": [
                {"icon": "file", "title": "Pick", "text": "the game's `update.zip`"},
                {"icon": "play", "title": "Start",
                 "text": "it unpacks the first time, then loads in seconds"}]},
            "- The unpacked game is kept, so the same file starts quickly again. "
            "**Cache…** beside Browse… shows and deletes them.\n"
            "- An update you built plays with your changes in it.\n"
            "- **On a Mac** the game runs in a container (Docker or similar) and opens "
            "in Screen Sharing. The password is `pinball`.\n"
            "- While a game is starting, **Start** is **Cancel**.",
        ]),
        ("Playing", [
            "The virtual playfield opens beside the game. The switches and lamps are "
            "lists, because the game ships no playfield picture.",
            {"flow": [
                {"icon": "play", "title": "Start", "text": "Start serves a ball"},
                {"icon": "up", "title": "Plunge", "text": "F fires it into play"},
                {"icon": "grip", "title": "Hit", "text": "press the switches it would hit"},
                {"icon": "down", "title": "Drain", "text": "D sends it back to the trough"}]},
            "- There is no ball physics. Hold a switch with the mouse; hold the right "
            "button on one to rip it (a spinner spinning).\n"
            "- Closed the playfield? **Playfield window** brings it back.\n\n"
            "### Keys (playfield or game window focused)\n"
            "| Key | Does |\n"
            "|---|---|\n"
            "| Arrow keys | flippers |\n"
            "| 1 | Start |\n"
            "| 5 | coin |\n"
            "| F / D | plunge / drain |\n"
            "| Pause or F9 | freeze the game |",
        ]),
        ("Good to know",
         "- **Volume** and **Mute** set the game's sound live. The game's own volume is "
         "in its service menu.\n"
         "- **Stop** ends the game and closes the playfield; so does closing the "
         "game's window.\n"
         "- The game keeps its settings and high scores between runs, as a machine does."),
    ],
    "Emulate": [
        ("What it does", [
            "Runs the real Stern Spike 2 game on this PC, in its own window, at 60 fps "
            "on the graphics card, with sound and keyboard.",
            {"flow": [
                {"icon": "sd", "title": "Pick a card",
                 "text": "**Browse…** to a card image"},
                {"icon": "play", "title": "Start",
                 "text": "**Start emulator**"},
                {"icon": "emulate", "title": "It boots",
                 "text": "splash, boot, then attract or the operator menu, as a machine does"},
                {"icon": "stop", "title": "Stop",
                 "text": "kills every part of it, then checks nothing survived"}]},
            "- If leftovers are stuck where nothing inside WSL can clear them, Stop says "
            "so and offers a WSL restart.\n"
            "- **On a Mac** the window is Screen Sharing: the picture renders inside the "
            "container and the app opens the viewer once the game is up (the VNC "
            "password is `pinball`). All the emulator's windows live in that one "
            "desktop: click a window once to give it the keyboard, drag title bars to "
            "arrange them.",
        ]),
        ("Getting set up", [
            "The tab checks this PC before you press anything. A ready PC shows "
            "nothing; one that is not gets an amber notice naming each missing piece "
            "and what it is for.",
            {"flow": [
                {"icon": "search", "title": "Check setup…",
                 "text": "looks only, writes the full answer to the log"},
                {"icon": "download", "title": "Set up emulator…",
                 "text": "lists every change first, then installs"},
                {"icon": "play", "title": "First Start",
                 "text": "a few minutes, once"},
                {"icon": "check", "title": "Later runs",
                 "text": "start in seconds"}]},
            {"cards": [
                {"icon": "gear", "tone": "info", "title": "Windows",
                 "text": "Runs in WSL. **Set up emulator…** installs what is missing. "
                         "No password, nothing on the Windows side changes."},
                {"icon": "gear", "tone": "info", "title": "macOS",
                 "text": "Runs in a Docker container that already carries every package. "
                         "The button gets Docker (Colima) if it is missing."},
                {"icon": "gear", "tone": "info", "title": "Linux",
                 "text": "A notice but **no button**: the work needs sudo, so it prints "
                         "the command to run."}]},
            "The first Start builds the game's Linux from your card: several minutes "
            "with no game window, the log saying what it does. The emulator's own "
            "programs come ready built. Later runs only rebuild what an app update "
            "changed.",
        ]),
        ("Set up emulator…",
         "Installs what the amber notice names. It lists every package and file it "
         "will change first, and **No** leaves the machine exactly as it was.\n\n"
         "### On Windows\n"
         "- Installs the packages inside WSL, registers the kernel's handler for "
         "32-bit ARM programs (which is what the game is), and turns on systemd in "
         "`/etc/wsl.conf` so that handler survives a WSL restart.\n"
         "- Two compilers, not interchangeable: the ARM one builds the hardware shim; "
         "plain gcc (with libc6-dev, which gcc does not always bring) builds the "
         "renderer that draws the picture.\n"
         "- If Ubuntu's \"universe\" component is off (apt says \"has no installation "
         "candidate\"), turning it on is the first step. Packages go on one at a time, "
         "so one apt cannot get never blocks the rest.\n"
         "- On Ubuntu 25.10 and 26.04, qemu-user-static is just another name for "
         "qemu-user-binfmt, so that is the one installed. If your Ubuntu does not "
         "publish qemu-user-static at all, the button fetches Ubuntu 24.04's copy, "
         "checks it, and installs the file without changing your package sources.\n"
         "- Anything no fetch can supply: the button goes away, and the notice names "
         "your release and gives the two wsl commands to switch to one that has it.\n\n"
         "### Feature-only pieces\n"
         "Some missing pieces cost a feature, not the emulator, and are listed under "
         "the feature's name:\n\n"
         "- **Save states need:** busybox-static and criu. Without them every title "
         "still runs; only save slots do nothing (\"The emulator runs on this PC. "
         "Save states do not yet.\"). No Ubuntu publishes criu, so the button builds "
         "it from source and says how long first. If only these cannot be had, your "
         "Linux is left alone and save states stay off. A Linux desktop is asked "
         "for them only when the app can run the emulator as root without a "
         "password (it runs as root, or your sudo asks none), because only then "
         "are save states on there.\n"
         "- **Multi-boot cards need:** make, which builds a multi-boot card's boot "
         "menu. Every desktop is asked for it.\n\n"
         "### On Linux and macOS\n"
         "- **Linux:** the notice prints the command, for apt or (on Arch and its "
         "spins) pacman, with the AUR-only ARM cross compiler on its own line.\n"
         "- **macOS:** `docker` is only a client, so a Homebrew or MacPorts docker has "
         "nothing to run a container with. The button installs Colima (and the docker "
         "client if missing) with whichever of Homebrew or MacPorts you have, then "
         "starts it, every line in the log. You never type a command; macOS asks for "
         "a password in its own dialog when one is needed."),
        ("Check setup…", [
            "Always there, on every platform. It **changes nothing**, so it is safe to "
            "press any time, even while a game runs.",
            "- The log gets the whole answer, even when nothing is wrong: which "
            "packages are there, whether the 32-bit ARM handler is registered and "
            "survives a WSL restart, who the distro logs in as, whether it can start "
            "Windows programs, the sound path and the Windows Python it found, the "
            "display, and a last line saying whether this PC can run the emulator.\n"
            "- On a Mac it reports Docker instead (the container carries the packages).\n"
            "- The amber notice only speaks when something is broken; this button tells "
            "\"all fine\" apart from \"never asked\".",
            {"note": "When a run goes wrong, this log is the thing to send.",
             "kind": "tip"},
        ]),
        ("Update emulator Linux… (Windows)",
         "Shows only when the Linux this app installed is from an older version of it.\n\n"
         "- Until you press it, the emulator runs in your PC's default distro, which "
         "lacks the emulator's tools, so things may not work.\n"
         "- Nothing is lost: your cards, extractions and save states are still in the "
         "old one. The button moves you to the current runtime.\n"
         "- Replacing removes the old one, so it asks first and says what is inside.\n"
         "- A PC that never had the runtime is not asked and keeps its own distro."),
        ("Start Docker / Get Docker… (macOS)",
         "A Mac runs the emulator (a Linux program) in a container, so Docker is to "
         "macOS what WSL is to Windows.\n\n"
         "- **Start Docker** starts the engine you have: Docker Desktop, OrbStack, "
         "Rancher Desktop or Colima.\n"
         "- **Get Docker…** opens the Docker Desktop download page, on a Mac with no "
         "package manager for Set up emulator… to use.\n"
         "- It shows only when Docker is not ready and there is nothing to install, "
         "and goes away once Docker is ready.\n"
         "- The app looks for docker in Homebrew's, MacPorts' and Docker Desktop's "
         "places as well as PATH; `PAD_DOCKER` points it elsewhere.\n"
         "- Windows and Linux never need Docker to emulate."),
        ("The card it runs", [
            "This tab ignores the Input box: it runs the card image you pick here.",
            "- The card is mounted **read only** and run in place: nothing is extracted, "
            "nothing writes to it. A stock card and your own build both work.\n"
            "- The path is remembered per project.\n"
            "- **Boot selector** ticks itself when the card carries a boot menu (a "
            "multi-image card); pick the build with the flipper buttons, as on the machine.\n"
            "- Each ball starts in the shooter lane and waits there until you launch it. "
            "Press **F**, or click **Plunge** in the playfield window. The game stays on "
            "the same screen until you do.\n"
            "- **Hold the ball in the shooter lane** is for testing: a served ball waits "
            "in the lane until you plunge it. The game's own TIMED PLUNGER setting, which "
            "launches a waiting ball by itself, is held at Off while it runs; your "
            "machine's own setting comes back at the next Start without the tick.",
            {"cards": [
                {"icon": "check", "tone": "ok", "title": "Green line",
                 "text": "The card the project was extracted from, or one PAD built from it."},
                {"icon": "warn", "tone": "warn", "title": "Amber line",
                 "text": "Another project's build or an unrelated card. **Browse…** to one "
                         "unticks Apply, so it runs as it is."}]},
            "**Use the extracted card** and **Use the last build** switch back to the "
            "project's own cards. The last build is the newest card in the project's "
            "build folder that PAD built from this project.",
        ]),
        ("Run my edits without a build", [
            "Tick **Apply my replaced assets on top, without rebuilding the card** and a "
            "run plays the card you picked plus your edits. No card is built and "
            "nothing is written to the card image.",
            {"flow": [
                {"icon": "edit", "title": "Pick",
                 "text": "replacements on the Replace tabs"},
                {"icon": "save", "title": "Apply",
                 "text": "Start puts them in the project folder, as a build would"},
                {"icon": "copy", "title": "Patch",
                 "text": "copies of just the card files they land in (e.g. image.bin + .sidx)"},
                {"icon": "play", "title": "Run",
                 "text": "the game reads those over the read-only card"}]},
            "- Start takes as long as your edits need to re-encode; after that only "
            "what changed since is redone.\n"
            "- **Assets folder** beside it is the Write tab's, shown read only.\n"
            "- **Include my Scenes tab edits** and **Stock colors: leave out my color "
            "profile** appear under it when they apply; hover them for what they do.\n"
            "- **Leave out of this run** ticks skip chosen kinds of edit (replaced sounds, "
            "videos or pictures, music modes, random clips, modes) for a quicker Start; a "
            "Write build always carries everything, and the ticks clear when the app restarts.\n"
            "- **Show it through the machine's screen** draws the game through your "
            "Machine screen (Color profile tab), so this PC shows the colors the "
            "machine's own screen will. It sits next to Boot selector and Topper and "
            "works with or without replaced assets, on any card; a change takes effect "
            "at the next Start. Emulator only: a Write never carries it.\n"
            "- **Boot-menu card:** edits are prepared from the first game image on it "
            "and applied over whichever image you pick at the menu. To edit another "
            "image, build it on its own and rebuild the multi-boot card.\n"
            "- **A card PAD built:** edits are prepared from the card the project was "
            "extracted from (if it is still there, same game version) and run over the "
            "built one. The log names that card.",
            {"note": "If the edits cannot be delivered (no assets folder, nothing to "
                     "compare them with, or an edit that traces back to no file on the "
                     "card), the run says so and does not start, rather than quietly "
                     "playing the stock card.", "kind": "warn"},
        ]),
        ("Card cache",
         "The first boot of a card copies it to a local cache, so later boots start in "
         "seconds instead of minutes.\n\n"
         "- The copy starts the moment you pick a card (\"Copying card: …\" in the "
         "status line), so it is often done before you press Start.\n"
         "- **Cache…** beside Browse lists every cached card with its size and last "
         "boot, and deletes any of them. The same cards are in **Manage disk space** "
         "(⚙ settings menu).\n"
         "- Extracting a Spike 2 card or a SAM game file keeps its decoded sounds too, "
         "so the next extract of it is much faster. They count toward the cache's size "
         "limit.\n"
         "- Deleting is always safe: the card re-copies on its next boot. When disk "
         "space runs low the cache drops the longest-unbooted cards by itself."),
        ("Country, Power and Topper", [
            "The row under the card is the cabinet it is fitted to. Both choices are "
            "remembered for every project and take effect at the next Start.",
            "- **Country (DIP switches):** sets the CPU board's eight country DIP "
            "switches and the country stored in the machine (the one the boot screen "
            "shows, with its coin settings). A changed country opens the game's Guided "
            "Setup to confirm it, as a real machine does. **As set in the game** leaves "
            "both alone, but a country picked earlier stays stored.",
            {"cards": [
                {"icon": "check", "tone": "ok", "title": "60 Hz mains",
                 "text": "How the emulator has always run."},
                {"icon": "check", "tone": "ok", "title": "European machine",
                 "text": "A 50 Hz board on 50 Hz mains. Runs normally."},
                {"icon": "warn", "tone": "warn", "title": "US machine",
                 "text": "A 60 Hz board on 50 Hz mains. Some games refuse; the line under "
                         "Power says which. A refusal stays on screen."}]},
            "- **Topper:** some machines have a second screen above the backbox "
            "(Mandalorian's hologram, Venom's, Stranger Things' projector); the emulator "
            "opens a window for it at that panel's real size. Untick to run without "
            "one, as a cabinet without the accessory does (losing what needs it).",
        ]),
        ("Starting up",
         "The game window and the virtual playfield come out over this app by "
         "themselves. It can take a few seconds: Windows will not put a window in "
         "front of the one you just clicked, so the rig keeps asking.\n\n"
         "While it starts, **Starting the game** lights a lamp for each step and says "
         "whether it is a full boot or the saved one. A step that stops the start turns "
         "red. The panel goes once the game runs.\n\n"
         "| Status line | Means |\n"
         "|---|---|\n"
         "| Passing Tech Alerts… | The boot's operator readout; the emulator steps past it |\n"
         "| Stuck at Tech Alerts | It pressed several times and nothing changed: read its hint |\n"
         "| Game running | Up. It does not guess between attract, the menu and a game |\n\n"
         "- **What it costs:** about 15% of one CPU core waiting, about a third of a "
         "core running, plus 1–2 GB of memory, shown live in the status line.\n"
         "- **No time limit:** it runs until you press Stop emulator or close its "
         "window.\n"
         "- **Restart game**, beside Stop emulator, starts the game again with "
         "the edits you have made since. The virtual playfield stays open.\n"
         "- **Faster starts after an edit.** With \"Apply my replaced assets\" "
         "ticked, the emulator saves the game once it has booted. If you then "
         "change only videos, or replace sounds, the next start skips the boot. "
         "On Spike 3, pictures of the same size skip it too. Anything else you "
         "change boots the game as usual. The log says which "
         "one happened. If nothing changed, Restart game does a full boot."),
        ("Sound and video",
         "- **Volume** and **Mute** set the emulator's own sound, live, and are "
         "remembered. They are not the game's volume (the coin door's -/+), which "
         "stays as the machine has it.\n"
         "- The sound plays on your PC speakers: through WSL on Windows, through "
         "ffplay on a Mac.\n"
         "- Silence after the boot chime usually means it is still at Tech Alerts.\n"
         "- **Clips play:** the machine's video decoder is a chip this PC lacks, so "
         "ffmpeg on the Linux side decodes each clip for the game. Scenes, text, "
         "lamps, switches and sound all work.\n"
         "- That Linux ffmpeg is not the one this app puts on your PATH. Missing, "
         "everything else works but clips do not; the run checks first and names "
         "the package."),
        ("Play with a game controller", [
            "Plug in a controller, or turn on a Bluetooth one, and start the emulator. The **Game controller** "
            "card says when it is found. It works whichever window is in front.\n\n"
            "- **Triggers and bumpers** are the flippers, **A** launches the ball, **X** is the Action button.\n"
            "- **Start** starts a game and **Back** inserts a coin.\n"
            "- The **D-pad** hits the slingshots and a pop bumper, and drains the ball.\n"
            "- The card draws the controller and lights each button you press. Click a button on the drawing to change "
            "what it does.\n"
            "- **Change buttons…** lets every button do something else, from any shot this game has.\n"
            "- **Rumble** shakes the controller when a coil fires and while the shaker motor runs. On Windows only "
            "Xbox controllers, and ones that act as one, can rumble."]),
        ("The virtual playfield", [
            "A second window beside the game draws the machine's playfield, every "
            "insert lit live and every switch clickable: click one and the game reacts "
            "as if the ball rolled over it.",
            "- **The picture** is the game's own playfield drawing, read from your "
            "card. It shows as an **X-ray** (light lines on dark) so the lit inserts "
            "stand out; the **X-ray / Drawing** switch "
            "in its top corner shows the drawing as the game ships it instead, and the "
            "window remembers your pick.\n"
            "- **Down the right:** the keyboard reference (a row lights when the game "
            "sees that switch), the coin-door buttons (click and hold **BACK**, **-**, "
            "**+**, **SELECT** for the operator menu), a coin door open/close button "
            "(open cuts 48V, like the real interlock) and the ball trough, each "
            "position clickable.\n"
            "- **LEDs / Bulbs** picks how the lights look: LEDs switch at once, Bulbs "
            "warm up and fade out. The pick is kept for each game, and Chicago Gaming "
            "remakes start on Bulbs.\n"
            "- A click on a VUK, scoop or eject drops a ball in: it stays there until "
            "the game kicks it out, as on the machine. Click it again to take it out.\n"
            "- **Down the left:** the cabinet's own lighting, live: the topper, the "
            "speaker lights (a ring, like the lights round the speakers), the "
            "expression lighting blades (a column a side) and a UV lighting kit, on "
            "the games that have them. They are there from the start, dark until the "
            "game lights them: many games leave the topper and speakers off in "
            "attract. Games "
            "with no playfield drawing show them the same way in the LED grid, and "
            "show the SHAKER MOTOR panel too. "
            "Untick **Expression lights** in the side panel's CABINET LIGHTS box to "
            "hide the blades and speaker lights; the window remembers it.\n"
            "- **Insert colors:** an RGB insert is drawn in the color the game "
            "gives it. A single-color insert can only be told how bright to be, and "
            "on the machine it glows in its own color, which the game files don't "
            "name, so it is drawn white. Give each its color in the side panel's "
            "INSERT COLORS box (hover a row to see which insert it is); the window "
            "keeps them for that game. The **Real LEDs / All RGB** switch at the top "
            "left of the picture shows the inserts as the machine has them (Real "
            "LEDs) or as if every insert were RGB (All RGB).\n"
            "- The keyboard works with this window focused too.\n"
            "- It builds itself from the title, so every Spike 2 game gets one. The "
            "switches appear a minute or so into a run, once the game lists them.\n"
            "- **Pause** (or F9), in either window or on the bottom bar, freezes the "
            "whole game, video and sound too. **Resume** carries on from that frame. "
            "The bar also has **Restart game** (as on the Emulate tab), Volume and "
            "Mute.\n"
            "- **SAVE STATES** in the side panel saves the game into a slot and loads "
            "it back. What the last ball press or action did shows in the **BALLS** "
            "section.",
        ]),
        ("Sound and video log", [
            "**Open** beside it under **Windows the emulator opens** shows every sound "
            "and clip the game starts, in order, as it starts them, in a window of its "
            "own you can put anywhere.",
            "- Each row has the time, **Sound** or **Clip**, its name and the sound's "
            "request number or the switch made just before the clip, and its **Length** "
            "(the recording that played; a clip's from its frames). Hover a name for "
            "the rest: a sound's Audio tab files, a clip's Video tab row.\n"
            "- **▶** plays a sound in the log itself; while it plays the button is **■**, "
            "and that, **Stop** in the bar or Esc stops it. **Open** (or a double-click) "
            "shows the row on the Audio or Video tab, selected and playing.\n"
            "- Many sounds are one of several recordings the game picks between (a "
            "spinner's in turn, a call's at random). The row names the one that played, "
            "says which of how many (`2 of 4`), and plays and opens that one. A project "
            "extracted before the log could tell them apart shows the first: extract the "
            "card again to see which one played.\n"
            "- A song in parts (a short opening, then the song) plays its next part when "
            "the one before ends, with no request of its own. Each part gets a row of its "
            "own as it starts, under the song (`↳`, `part 2 of 3`), with its file and length.\n"
            "- Untick **Sounds** or **Clips**, or type in the filter, to see only some. "
            "The newest row is at the top. Scroll down and the list holds still while new "
            "rows arrive; the button at the top counts them and takes you back up.\n"
            "- While a sound or clip plays, a bar in its row runs for its length, and a "
            "clip's picture plays too. With your computer set to show less motion, it is "
            "a plain table.\n"
            "- **Yours** marks a file you replaced that this run played.\n"
            "- The list stays after Stop, even after the app is closed, until the next "
            "Start.\n"
            "- Sounds are named from the project's record of the game's sound requests. "
            "A project extracted before that record existed lists them by number: "
            "extract the card again to name them. A song from a music bank has no "
            "Audio tab file and shows as **Unnamed sound**.\n"
            "- It is read by the virtual playfield window, so it fills while that "
            "window is open. Not on a Mac, where the playfield runs inside the "
            "container.",
        ]),
        ("Save states", [
            "**Save state** on the playfield window (Windows, Mac, and Linux when the app "
            "may run the emulator as root without a password) checkpoints the whole "
            "running game into a slot; **Load state** brings that exact moment back, "
            "mid-game too, even in a later session.",
            "- Every game has its own **ten slots**; one game's saves never load into, "
            "overwrite or show among another's. The tab lists the picked card's slots "
            "(other games' are counted under the list; no card picked shows all).\n"
            "- **Rename** and **Delete** manage them; the line under the list totals "
            "them against free space.\n"
            "- **Launch** starts the emulator straight into the selected slot, or loads "
            "it into the run that is up.\n"
            "- A load after you replaced assets plays the new video and audio; art "
            "already on screen keeps its saved look until the game redraws it.\n"
            "- They need busybox-static and criu in WSL. Without them every title runs; "
            "only slots do nothing, and the tab says so before Start. **Set up "
            "emulator…** gets both.\n"
            "- On a Mac the emulator's container brings them. Docker Desktop cannot "
            "freeze a running game, so there a run starts without save states and the "
            "log says why; colima, which **Set up emulator…** installs, can.",
            {"note": "Each slot takes about 50–150 MB of the emulator's disk, and a save briefly "
                     "needs about 1.5 GB free. Saving freezes the game and its sound for "
                     "a few seconds. A slot only loads on the same app build, game and "
                     "firmware it was saved on: after an update older slots are refused "
                     "with a note. The ⓘ beside the section spells out the cost.",
             "kind": "warn"},
        ]),
        ("Reset windows",
         "Puts the emulator's windows back at their default place and size.\n\n"
         "- The rig reopens each window where you last dragged it, without checking "
         "that spot is still on screen. A window left on an unplugged second monitor "
         "comes back out of reach.\n"
         "- Works on every platform, with or without a game running."),
        ("Game display",
         "Where the game window goes, on Windows: pick a **Monitor** and how it "
         "sits there.\n\n"
         "- **Where I leave it:** the game window opens where you last dragged it, "
         "with its frame, as it always has.\n"
         "- **Full screen:** the game's picture fills the monitor you pick. Made for "
         "a second screen or a cabinet's own LCD.\n"
         "- **Window:** a window of the **Width** and **Height** you give, its top "
         "left corner **X** and **Y** pixels from the top left of that monitor "
         "(1360 x 768, the machine's own screen, to start).\n"
         "- **Borderless** takes away the title bar and frame. A new choice starts "
         "borderless.\n"
         "- Every change is saved at once and applies to a running game within half "
         "a second: no restart. Monitor 1 is the main one, the rest left to right. "
         "If the chosen monitor is unplugged, the game goes on the main one until it "
         "is back.\n"
         "- The Visual Pinball tab's window layouts set this too, for the game's "
         "screen in a cabinet."),
        ("Sharper picture",
         "Draws the game's screen bigger than the machine does. It is on the **Game "
         "display** card, on Windows. Off by default, and a change counts from the "
         "next Start.\n\n"
         "- A Spike 2 game can be drawn at 1080p or 4K instead of 1360 x 768.\n"
         "- A Spike 3 game can be drawn in 4K. Its own screen is 1080p already.\n"
         "- Lines, text and pictures get sharper by themselves.\n"
         "- **Make sharper videos…** makes a bigger copy of every video on the card "
         "with AI, on this computer's graphics card. It first says how many there are "
         "and how much disk space they need. A whole card can take many hours.\n"
         "- A small picture shows the video being made, with a line that moves as it gets sharp. The finished "
         "ones line up beside it.\n"
         "- **Stop** keeps the finished videos, and the next run goes on from there.\n"
         "- A video without a copy plays at its own size.\n"
         "- It also works for VPX tables that run through this emulator.\n"
         "- Your card is not changed. A real machine only plays videos at their own "
         "size.\n"
         "- 4K needs a fast graphics card. If the game stutters, pick 1080p on a "
         "Spike 2 card or Off on a Spike 3 card.\n"
         "- A Spike 3 card must be unlocked on the Extract tab before its videos can "
         "be made sharper.\n"
         "- **Manage disk space** (⚙ settings menu) shows how much room the copies "
         "take and can delete them."),
        ("Black game window",
         "On Windows the usual cause is a WSL that logs in as **root**: the renderer "
         "cannot reach WSLg's shared memory and draws nothing, while sound, switches "
         "and the playfield all work.\n\n"
         "- **Check setup…** names it. **Install emulator Linux…** fixes it: the "
         "emulator gets its own Linux with an ordinary user, and your own WSL distro "
         "is not changed. Or give your distro an ordinary user, make it the default "
         "and restart WSL. The rig will not guess a user for you.\n"
         "- The log's \"picture:\" lines say whether there is a picture (only when "
         "that changes). \"STILL BLACK\" while video frames go in means the game is "
         "drawing black, so **Restart WSL…** is not the cure.\n"
         "- `PAD_GL_PICCHECK` sets the seconds between checks, or 0 to switch them off."),
        ("Restart WSL…", [
            "The cure for faults that live in WSL, not the game:",
            "- a game window that will not close (its X does nothing);\n"
            "- crackly or stuttery sound after a long session;\n"
            "- stale graphics libraries after a driver or WSL update: the run carries "
            "on in software (a few percent slower) and says so in the log, and this "
            "puts the graphics card back.",
            {"note": "It closes **everything** running in WSL, not just the emulator, so "
                     "it asks first and is grayed out while a run is up: stop the game "
                     "first. Nothing on disk is lost.", "kind": "warn"},
            "- A Stop that cannot finish offers the same restart by itself.\n"
            "- Afterwards the tab checks the PC again (the ARM handler only survives on "
            "a distro that boots systemd). If it came back unable to run the emulator, "
            "it says so with **Set up emulator…** beside it.",
        ]),
    ],
    "Compare": [
        ("What it does",
         "Pick two card images of the same game (two releases, or a modded card and "
         "its stock base) and see what changed from A to B:\n\n"
         "- files added, changed and deleted, per kind: videos, images, scenes, music "
         "banks\n"
         "- the sounds\n"
         "- adjustment defaults and the high-score board\n\n"
         "**Copy Report** puts the whole report on the clipboard as plain text."),
        ("Two project folders", [
            "Pick a project folder for A and for B (**Folder…**) to check two versions "
            "of a mod, or a mod against the stock extract. Every manufacturer has this, "
            "not only the ones whose cards can be compared.",
            {"flow": [
                {"icon": "folder", "title": "Folder A", "text": "say, version 1.0 of your mod"},
                {"icon": "folder", "title": "Folder B", "text": "and version 1.1"},
                {"icon": "compare", "title": "Compare",
                 "text": "added, changed, moved and deleted files"}]},
            "- Files are compared as they are in the folders now, so a replacement you "
            "picked counts even though the folder was extracted from the stock card.\n"
            "- By kind: sounds, videos, images, the Text tab's strings, everything else. "
            "A file renamed or moved is one **Moved** row.\n"
            "- **Project settings** lists what a build uses that no file holds: a "
            "sound's Level, a clip's length or conversion, which files get the color "
            "profile.\n"
            "- Stern sounds pair up by slot, whatever names the two extracts gave them.\n"
            "- The first compare of two big projects reads every file once (a few "
            "seconds per GB); after that it is quick.\n"
            "- **Double-click** a file row to open the file straight from its folder.",
        ]),
        ("Reading the report",
         "Every list is complete: a version that renumbers 4,000 sounds lists 4,000 "
         "rows.\n\n"
         "- **Rows per list** (12 / 25 / 50 / 100 / All, next to Copy Report) sets how "
         "many show; the rest fold into one \"… and N more\" line. It only redraws "
         "(the cards are not read again) and is remembered. Copy Report always has "
         "every row.\n"
         "- **Double-click** \"… and N more\" to open just that list, keeping your place.\n"
         "- **Double-click** a file row to open the file itself in your usual program. "
         "Only that file is read off its card (A for a deleted file, B otherwise), so "
         "it is quick. Spike 2 stores videos without a file type, so the app names the "
         "copy .mp4 / .png / .jpg / .wav / .ogg from its first bytes; a file it doesn't "
         "know may not open."),
        ("How files are diffed",
         "Straight off the cards, no Extract needed, in seconds. Every moddable file "
         "on a Spike 2 card is in the card's validation record with its size and a "
         "digest, so \"modified\" means Stern's own digest changed. A scene counts as "
         "modified when any file in its folder changed. Sounds work differently (next)."),
        ("Sounds", [
            "All sounds are packed in one file (image.bin), and Stern repacks it on "
            "every build, so two releases with the same sounds still differ byte for "
            "byte. Compare never judges sounds by that.",
            {"cards": [
                {"icon": "sd", "tone": "", "title": "From the cards alone",
                 "text": "Only the sound and fragment counts and the size."},
                {"icon": "wave", "tone": "ok", "title": "After Extract Both",
                 "text": "Sounds changed, moved to a new slot, added or removed. "
                         "**Double-click** one to play it."}]},
            "- Sounds are matched by content first, so one inserted sound doesn't read "
            "as a thousand changed.\n"
            "- The match is on the audio. A repack changes the first decoded frame of "
            "every sound; the report steps over it and a \"Codec lead-in\" row says how "
            "many pairs needed it.\n"
            "- The extracts are found by the card each one came from, whatever their "
            "names or order.",
        ]),
        ("Extract Both", [
            {"flow": [
                {"icon": "folder", "title": "Pick a folder",
                 "text": "the one to HOLD both, not a project folder"},
                {"icon": "extract", "title": "Card A", "text": "extracted to its own sub-folder"},
                {"icon": "extract", "title": "Card B", "text": "then the same"}]},
            "Use it when the report says WHAT changed and you want both versions' files "
            "side by side (and to see which sounds changed). Each sub-folder is named "
            "after its card file. Canceling, or saying no to an overwrite, stops the "
            "pair there; card B is not left queued.",
        ]),
        ("Adjustments and high scores",
         "Both game programs are read the same way the Defaults tab reads them: "
         "settings added or removed, defaults that changed, and high-score places "
         "whose initials, name or score changed. These are the cards' built-in "
         "defaults; a machine's live settings and scores are in the card's data "
         "partition, apart from the game program."),
    ],
    "Multi-boot": [
        ("What it does", [
            "Builds ONE card that holds several complete game images and shows a "
            "menu at power-up, so stock code and your builds live on one machine "
            "without swapping cards.",
            {"flow": [
                {"icon": "plus", "title": "Add images",
                 "text": "the first one is the primary"},
                {"icon": "gear", "title": "Set the menu",
                 "text": "titles, pictures, music, countdown"},
                {"icon": "write", "title": "Build / flash",
                 "text": "one green button"},
                {"icon": "multiboot", "title": "Power up",
                 "text": "flippers choose, START boots"}]},
            "- The countdown boots the remembered choice by itself.\n"
            "- **Back to the menu without switching off:** during a game, hold **BACK** "
            "on the coin door (**EXIT** on Barrels of Fun and on Rick and Morty and Alice "
            "Cooper) for 3 seconds and the machine restarts into the menu: Stern Spike 2 "
            "and Spike 3, Barrels of Fun and Spooky. **Hold BACK** in Menu settings sets "
            "how long (0 = off). On The Big Lebowski, **Version Select** in its service "
            "menu does it. On Jersey Jack, press **Escape** on a USB keyboard plugged into "
            "the computer in the backbox.\n"
            "- The **first image is the primary**: the card boots from its files, and "
            "the machine falls back to it if the menu ever fails.\n"
            "- Up to **16 images** on a Stern card. From five on, the menu scrolls "
            "three at a time with a counter under the cards.\n"
            "- One card in the menu can stand for several games and boot one at "
            "random (see [Random cards](#random-cards)).\n\n"
            "| | Stern Spike 2 | Jersey Jack | Barrels of Fun |\n"
            "|---|---|---|---|\n"
            "| You build | an SD card | an install stick, or the SSD | one .fun update |\n"
            "| Images | up to 16 | 2, same game version | stock + up to 3 builds |\n"
            "| Random cards | Yes | No | Yes |\n"
            "| Compact build | Yes | No | No |\n"
            "| Run in emulator | Yes | Yes | No |",
        ]),
        ("Random cards", [
            "**Add image or random…** at the foot of the list adds ONE menu card "
            "that boots one of several games, whether you pick it or the countdown does.",
            {"cards": [
                {"icon": "copy", "tone": "info", "title": "Over images on the card",
                 "text": "“Surprise me” beside the very builds it rolls between."},
                {"icon": "folder", "tone": "ok", "title": "Games of its own",
                 "text": "Picked as files, or a whole folder. Forty song sets of one "
                         "title look like one stock card."},
                {"icon": "sd", "tone": "", "title": "Base card + edits",
                 "text": "One stock card and a folder of song sets: the jukebox card. "
                         "See [below](#base-card-and-edits-folder)."}]},
            "### How it picks (Edit image…)",
            {"cards": [
                {"icon": "question", "tone": "info", "title": "Truly random",
                 "text": "Can give you the same one twice. A tick can rule out the "
                         "one it booted last."},
                {"icon": "refresh", "tone": "ok", "title": "Shuffle",
                 "text": "Plays every game before any repeats, remembered across "
                         "power-ups, like a music player. Never the last one twice."}]},
            "- **What it shows:** the games' logos fanned like a hand of cards, in a "
            "pile or a grid, a big ?, the shuffle symbol, each logo in turn, a slot "
            "reel, a picture of your own, or nothing. It has its own music and "
            "confirm sound.\n"
            "- **Select** under the preview shows what the machine draws once the "
            "roll lands: the chosen build, named.\n"
            "- Its **Games** box changes which games it holds (**Add files…**, "
            "**Add folder…**, or ticks for images already on the card). It always "
            "keeps at least two, and a change needs a rebuild.",
        ]),
        ("Base card and edits folder",
         "A song set does not need a whole 8 GB card. **Add base card + edits "
         "folder…** (under **Add image or random…**) takes the stock card plus a "
         "folder of only the files the set changes; everything else is read from "
         "the base.\n\n"
         "- **Add random group from edits folders…** takes one stock card and a "
         "folder of such sets.\n"
         "- Both check the pair first and say why they refuse one: a set edited "
         "from a different card, from another app version, half-built, or changed "
         "since.\n"
         "- Both lock **Compact build** on."),
        ("The tab, top to bottom",
         "One column that never rearranges itself:\n\n"
         "1. **The card path**, with **From SD card…**, **Browse…** and **New card**.\n"
         "2. **The preview**: the boot menu, drawn by the menu program itself.\n"
         "3. **The images table**, with four checks above it (Card image, Images, "
         "Built, Ready to flash). Hover one for the reason behind its mark.\n"
         "4. **The size strip**: the SD card size needed, **Compact build**, and a "
         "bar of what fills the card.\n"
         "5. **The action bar**: **Menu settings…** and **Recover images…** on the "
         "left; **Build / flash card…** (green) and **Run in emulator** on the right.\n\n"
         "Everything the tools print goes to the **Log** at the foot of the window."),
        ("The card path",
         "The path box is the card this tab works on.\n\n"
         "- **A card already there** can be read: pick it with **Browse…**, or type "
         "it and press Enter, and every field fills from it. You are then editing "
         "THAT card. Typing alone never reads a card.\n"
         "- **Nothing there yet** is where **Build / flash card…** writes a new one.\n"
         "- **From SD card…** reads the card in the reader, either the **boot menu "
         "only** (titles, pictures, sounds, settings; no game versions; a build "
         "then writes the menu back onto that card) or the **whole card** into a "
         ".raw you name, which then loads like any card on disk.\n"
         "- Pointing the box elsewhere throws nothing away; typing the path back "
         "picks the card up again. Only **New card** empties the tab.\n"
         "- The whole form comes back on the next launch, per project, but not in "
         "editing mode."),
        ("A card someone else built",
         "A multi-boot card you were given loads and draws its menu, but its "
         "images and media point at files on the PC that built it. The rows say "
         "“not on this machine”, and no update, rebuild or added image "
         "can run.\n\n"
         "**Recover images…** fixes that:\n\n"
         "1. Pick a folder. Each image is written there as a normal card image of "
         "its own, with the boot menu taken out. On Jersey Jack each game is written "
         "as a normal install ISO, and on makers that install from a USB stick as a "
         "normal update.\n"
         "2. The card's pictures and sounds are copied out beside them.\n"
         "3. The rows point at those files, and the card now works like one you "
         "built.\n\n"
         "Pick a recovered image on the **Extract** tab to work on that game alone.\n\n"
         "On The Big Lebowski only the added games can be written out. The stock game "
         "isn't in the file, so get that one from Dutch Pinball.\n\n"
         "It only reads the card. It is grayed when every image is already on this "
         "PC, and for a card read as its menu only (read the whole card)."),
        ("The images table",
         "One row per image, in menu order, each with its own title, subtitle, "
         "picture, animation, music, confirm sound and game code version.\n\n"
         "- The dim **+** row at the end adds an image.\n"
         "- Each row's icons: **✎** opens it, **−** takes it off the card, **▲ ▼** "
         "move it. A double-click, Enter or a right-click works too.\n"
         "- The line under the table names the .raw the selected image came from.\n\n"
         "### Editing one image\n"
         "**✎** opens its title and subtitle, its music and confirm sound, and ONE "
         "list of what its card shows: the game's logo, a picture, the game's "
         "attract video, a video file, or nothing. A video's first frame is the "
         "still shown when the card is not highlighted. The right side of the "
         "dialog draws the card as the menu will.\n\n"
         "**Replace image…** beside the file's name puts another build of that "
         "game in the row, a newer version say. Its place in the menu, title, "
         "picture, sounds, settings and high scores stay as they are, and a "
         "loaded card is then updated with only the files that differ."),
        ("Menu settings",
         "**Menu settings…** on the action bar holds everything that belongs to the "
         "whole menu rather than one image:\n\n"
         "- the heading, the lines under the cards, and one text size for every card\n"
         "- the move and confirm sounds (*auto* takes a click and a stinger from the "
         "primary image, *synth* makes tones; on a Spike 3 card both make tones) and the volume\n"
         "- the countdown (0 = wait for START) and which image is highlighted at "
         "power-up\n"
         "- the menu program's WSL path. Leave it empty and the app builds and "
         "installs it itself; a folder of your own is checked, never written into.\n\n"
         "### The menu's words\n"
         "| Line | What it says | Emptied |\n"
         "|---|---|---|\n"
         "| **Heading** | SELECT GAME CODE, or your own line | the top is left bare |\n"
         "| **Counter** (5+ cards) | < 3 / 7 > | tick it off for artwork cards |\n"
         "| **Instructions** | the menu's own button line | the menu keeps its own |\n"
         "| **Countdown says** | starting The Beatles in 9 s | just the game and seconds |\n\n"
         "- Your countdown word (Launching, Booting...) also replaces LOADING on "
         "the screen while the game starts.\n"
         "- The menu's own button line follows the buttons the machine has (an "
         "ACTION button is only mentioned where there is one). Words you type do not.\n"
         "- The preview shows every change as you type. A card that never asked for "
         "these is written exactly as before."),
        ("The SETTINGS card",
         "**End the menu with a SETTINGS card** (Menu settings; Stern, on by "
         "default) adds a gear card after the last image when an image's game has "
         "an adjustable color profile. A card built before this setting shows none "
         "until rebuilt.\n\n"
         "On the machine, **Settings > Color correction** tunes each game's color "
         "with no computer: Start from (As built, Recommended, No change, Black and "
         "white), brightness, contrast and saturation, then middle shades and color "
         "level per channel and darkest shades, with a test card corrected live. "
         "Then **Save for this "
         "game** or **Save for every game**.\n\n"
         "**Settings > Test pictures** shows test patterns full screen, pixel for "
         "pixel: the test card, a gray ramp with the darkest and lightest steps, "
         "color ramps, one-pixel lines and checks, full white and full black. The "
         "flippers step through them; START draws them through each game's color "
         "correction in turn, or none. **See it on the test pictures** in Color "
         "correction shows them with the numbers you are changing, before you "
         "save. The caption hides itself after a few seconds so the screen can be "
         "photographed whole. Your own pictures, videos, scenes and sounds go on "
         "a card of their own: the **Test card** tab.\n\n"
         "- The new values reach the game at its next start. The game files on the "
         "card are never written; on any failure the game runs as built.\n"
         "- No countdown runs inside Settings, and two idle minutes leave it "
         "without saving (ten on the test pictures)."),
        ("Editions: no menu",
         "**No menu: boot the edition the game's EDITION setting names** (Menu "
         "settings; Stern) is for a card whose images are all editions of one game, "
         "each written with the same edition names on its Write tab (Editions). "
         "Add them edition 1 first.\n\n"
         "On the machine there is no menu. The operator sets **EDITION** in the "
         "game's menu (Adjustments > Machine Settings > Special Settings, or the last row of "
         "Standard Adjustments) and the edition it names boots "
         "at the next power-up. No setting yet means edition 1.\n\n"
         "- The build refuses an image without EDITION, another game or version, "
         "other edition names, or settings captioned differently: the editions "
         "share one settings store.\n"
         "- No random card and no image with its own settings on such a card.\n"
         "- Untick it to give the card its menu back."),
        ("Two code versions on one card",
         "Factory 1.17 beside your own build on 1.16 works, but there is a "
         "catch.\n\n"
         "- Each code version brings its own node board firmware. Node boards run "
         "the flippers, coils and switches. Godzilla LE 1.16 has firmware 1.36.0 "
         "and 1.17 has 1.44.0, so the machine can reflash its node boards every "
         "time you switch between them.\n"
         "- A setting that only one version has goes back to its default when you "
         "boot the other one.\n"
         "- A note under the list tells you when the images you added have "
         "different firmware.\n"
         "- To avoid it, put every image on the same version: **Update to** on the "
         "machine's row in **My machines** moves your changes onto the newer "
         "code."),
        ("Settings, audits and high scores", [
            "A Stern Spike 2 machine keeps its settings, audits and high scores on "
            "the SD card, in the card's data partition, apart from the game "
            "program. A multi-boot card takes that partition from the **first "
            "image**.",
            {"cards": [
                {"icon": "sd", "tone": "ok", "title": "Keep what the machine has",
                 "text": "Read your current SD card into a .raw (**From SD card…**, "
                         "whole card) and make it the first image."},
                {"icon": "download", "tone": "warn", "title": "A fresh download",
                 "text": "Stern's image has none: the machine starts from factory "
                         "settings and runs its Guided Setup."}]},
            "- Every image of the same game shares them, across code versions, as a "
            "Stern update keeps them.\n"
            "- **Fill the whole tile** (✎ on an image) lets its picture or clip "
            "cover the whole tile, with the name drawn over it. What does not fit "
            "is cut off at the edges. A logo with a see-through background is shown "
            "whole. Off by default, and set for each tile on its own.\n"
            "- **Background picture** (Menu settings…) shows a picture behind the "
            "whole boot menu. It is cropped to fill the screen, never stretched. "
            "None by default.\n"
            "- **Background music** (Menu settings…) plays one song under the whole "
            "boot menu, and starts over when it ends. An image with its own music "
            "plays that instead while it is highlighted. None by default.\n"
            "- **Keep its own settings and audits on the machine** and **Keep its "
            "own high scores on the machine** (✎ on an image) are two choices: "
            "an image can keep its own settings and still play into the high-score "
            "table it shares with the other images of the game, or the other way "
            "round. A card can mix them, say an original with everything of its "
            "own and two variants with their own settings and one table between "
            "them.\n"
            "- **Share with** under each tick puts the image in the same settings, "
            "or the same high-score table, as other images you pick: say two "
            "Original images on one table and four Heisei images on another, two "
            "of them on one set of settings too. Images are the same game when "
            "they run the same title (every Godzilla build, stock or modded, is "
            "Godzilla); images of different games never share.\n"
            "- An image starts from a copy of the shared settings, or of the "
            "shared table, so reset its high scores once in the service menu "
            "when it gets a table of its own.\n"
            "- Flashing the whole card writes the image's copy over the machine's, "
            "unless you tick **Keep the SD card's settings, audits and high "
            "scores** in the flash dialog. When only the menu changed, **Only the "
            "boot menu** is quicker and keeps them too.",
        ]),
        ("Sounds",
         "Every sound row (the menu's move and confirm, an image's music and "
         "confirm) has a **▶ Play** beside **Browse…**, played at the "
         "preview's volume even when the preview is muted. The preview's music "
         "stops while Edit image or Menu settings is open, so you hear only the "
         "sound you picked. **Stop** beside it ends that sound, for a long music "
         "file you have heard enough of.\n\n"
         "- A WAV file plays straight off disk. A word (auto, synth, menu) plays "
         "what the last preview made for THAT row. If nothing plays, tick **Sound** "
         "under the preview to make it; the Log says why.\n"
         "- An image's confirm sound plays **when you press START** on it. "
         "Scrolling plays the menu's move click instead.\n"
         "- An image's confirm falls back to the menu's. Edit image names the "
         "sound that image will really play; Menu settings names the images that "
         "have their own.\n"
         "- Every sound list also offers the WAVs this menu already uses, so one "
         "clip on every image is a pick, not a Browse each time. Only files on "
         "this PC are offered."),
        ("The preview",
         "The preview redraws itself about a third of a second after any change, "
         "using the same media the build will put on the card. Selecting a row "
         "shows that image highlighted.\n\n"
         "- **The flipper buttons** under it (or the arrow keys, once clicked) move "
         "the highlight and wrap at the ends, as on the machine.\n"
         "- **Frame** steps through the highlighted image's animation; **Play** runs it.\n"
         "- **Sound** (off at first) plays the image's music loop and the move "
         "sound, at the Menu settings volume. Ticking it also makes the move and "
         "confirm sounds, which arrive when that run finishes.\n"
         "- Right-click the picture to hear the highlighted image's confirm sound.\n\n"
         "> The very first preview on a new PC takes a few minutes: the menu program "
         "is built once, from a card. The Log says so while it runs."),
        ("Bypass game validation",
         "Always on for every image; there is no box. A modified image would fail "
         "the machine's check (GAME VALIDATION ERROR), and one image's failure "
         "would latch onto the next, since the images share one saved grade.\n\n"
         "- Every image has its validator switched off and its saved grades "
         "ignored at boot (proven on a TMNT).\n"
         "- A card already built is repaired by **Apply / Update**, with no "
         "rebuild, and read back to confirm."),
        ("Build / flash card…", [
            "One green button, and a dialog that says what it will do before it "
            "does it.",
            {"cards": [
                {"icon": "plus", "tone": "info", "title": "New path: build",
                 "text": "Every image copied in, the menu added, and everything "
                         "checked afterwards."},
                {"icon": "refresh", "tone": "ok", "title": "Loaded card: update",
                 "text": "A changed title, picture or setting: seconds. A changed "
                         "image: only the changed files, about a minute."},
                {"icon": "sd", "tone": "warn", "title": "Flash to an SD card",
                 "text": "Writes the finished card in the same run. You pick the "
                         "SD card next."}]},
            "- Adding, removing or reordering images on a card built the older way "
            "needs a fresh card; the dialog says so.\n"
            "- Reading the card again throws unapplied edits away.\n"
            "- **Only the boot menu** starts ticked only for a card this app has "
            "already flashed. Otherwise the whole card is written, which a new SD "
            "card needs. Tick it yourself if your SD card already holds that "
            "image; it checks first.\n"
            "- **Keep the SD card's settings, audits and high scores** writes the "
            "whole card but puts the machine's own back on it.\n"
            "- Every run first makes sure the menu program is built, before any "
            "media. If a step refuses, the tab shows the Log line, naming the step.",
            {"note": "Nothing is written to an SD card until you pick it in the "
                     "SD-card picker and confirm. Windows asks for administrator "
                     "access for that write.", "kind": "warn"},
        ]),
        ("Changing a multi-boot you already made",
         "For Barrels of Fun, Dutch Pinball, American Pinball, Pinball Brothers, "
         "Spooky, Chicago Gaming and Stern Spike 1. Load the file or card, change "
         "its games or its menu, and press the Build button.\n\n"
         "- Only a changed game is packed again. A new title or picture takes "
         "seconds.\n"
         "- A card is changed directly. If the update stops, don't use the card "
         "yet: press the button again and it carries on.\n"
         "- A multi-boot made by an older version of this app gets every game "
         "written again the first time."),
        ("Size strip and Compact build", [
            "The strip under the table names the Stern SD card size the images "
            "need before anything is written, and re-checks whenever the list "
            "changes. Click it to measure again.",
            "- The size is tried through the real builder, so it is the size the "
            "build will use.\n"
            "- When the card must be bigger than the games, it adds it up: 10.83 GB "
            "of games + 6.21 GB free for updates = 17.65 GB, so 32 GB, not 16 GB. "
            "The free room lets an image be updated in place instead of rebuilt.\n"
            "- When no size fits, it shows the reason (which part ran out, by how "
            "much); the whole sentence is on the tooltip.\n"
            "- **Compact build** (off by default) stores files the images share only "
            "once: three images of one title that needed 32 GB fit 16 GB. The bar "
            "hatches the saving. The first tick reads every image once, with a "
            "percentage.",
            {"note": "Change a compact card only with this app, never with a Stern "
                     "USB update: that would write through the shared files into "
                     "every image at once.", "kind": "warn"},
        ]),
        ("Run in emulator",
         "**Run in emulator** opens the finished card on the Emulate tab with "
         "**Boot selector** ticked, so the same menu appears in the game window "
         "and each image runs as on the machine. It runs under WSL and logs to the "
         "Log, tagged [multi-boot]."),
        ("Building on a Mac",
         "A Mac builds these cards with **Docker Desktop**, since the tools are "
         "Linux tools.\n\n"
         "- The first card you write downloads a Linux container, reused after that. "
         "If the download fails, the app builds it on your Mac instead, which can "
         "take ten minutes or more on Apple silicon.\n"
         "- No password is asked for.\n"
         "- Colima, which **Set up emulator…** installs, shares your home folder "
         "and your disks (/Volumes). A Colima set up before that sees only your "
         "home folder, so images on another disk would look empty to the tools: "
         "before anything is written, the app asks to restart Colima sharing them, "
         "and Colima keeps that for next time.\n"
         "- Without Docker Desktop, or with it not running, the Log says which and "
         "nothing is written. Reading a card, the preview and the size strip work "
         "without it.\n"
         "- If a step fails, the Log has the container's own output: send that on."),
        ("Jersey Jack (install stick or SSD)", [
            "Pick **Jersey Jack** and the tab takes two JJP install ISOs of the same "
            "game code (stock and a retheme, say) instead of card images.",
            {"flow": [
                {"icon": "disk", "title": "Two ISOs", "text": "same game version"},
                {"icon": "write", "title": "Build / make stick…",
                 "text": "one multi-boot install ISO, onto a USB stick"},
                {"icon": "multiboot", "title": "Install",
                 "text": "like any JJP stick, purple security key in"}]},
            "- Use a USB port on the computer in the backbox.\n"
            "- At power-up: flippers choose, START or **Action** boots, the volume "
            "buttons set the menu's level. A maintenance reboot boots the same image "
            "again without the menu.\n"
            "- **Back to the menu without switching off:** plug a USB keyboard into the "
            "computer in the backbox and press **Escape** during a game. The machine "
            "restarts into the menu.\n"
            "- The dialog's **Onto:** row can install straight onto the game's SSD "
            "in a dock. Its **Write:** choice can then replace only the boot menu, "
            "or only one image (from its own ISO), keeping settings and scores.\n"
            "- No random cards and no Compact build: it holds exactly two images.",
            {"note": "Both images must be the same game version, because they share "
                     "one settings partition. The build refuses a mismatch and says "
                     "why.", "kind": "warn"},
        ]),
        ("Barrels of Fun (one update file)", [
            "Pick **Barrels of Fun** and the tab takes a game's stock .fun plus up "
            "to three more builds (a mod, say). **Build update…** writes ONE .fun "
            "under the game's own name (lab.fun for Labyrinth).",
            {"flow": [
                {"icon": "file", "title": "Build update…", "text": "one .fun"},
                {"icon": "upload", "title": "FAT32 USB stick",
                 "text": "install it like any update"},
                {"icon": "multiboot", "title": "Next power-up",
                 "text": "the menu shows before the game"}]},
            "- Flippers choose, START or LAUNCH boots, and the countdown boots the "
            "build chosen last.\n"
            "- Each build after the first is stored as its difference from the "
            "first, to stay under FAT32's 4 GB file limit. The size strip says when "
            "it does not fit.\n"
            "- Each card can show a picture or a video clip, play music and the move "
            "and confirm sounds, and a random card can boot one of the builds above "
            "it (**Add random over the images above**).\n"
            "- *auto* picture, clip and music are each build's own (a mod's changed "
            "attract or intro shows); *auto* sounds are the game's menu click and "
            "clock bell.\n"
            "- All builds share one set of settings and scores.\n\n"
            "| Game | Supported |\n"
            "|---|---|\n"
            "| Labyrinth | Yes |\n"
            "| Dune | not yet (it updates differently) |\n"
            "| Winchester | not yet (it updates differently) |",
            {"note": "Installing any normal update afterwards takes the menu away "
                     "again.", "kind": "warn"},
        ]),
        ("American Pinball (one update file)", [
            "Pick **American Pinball** and the tab takes up to seven versions of one "
            "game. **Build update…** writes ONE update, such as "
            "lov-gamecode_multi.pkg.",
            {"flow": [
                {"icon": "file", "title": "Build update…", "text": "one .pkg"},
                {"icon": "upload", "title": "USB stick",
                 "text": "the only update on it; run the machine's code update"},
                {"icon": "multiboot", "title": "Next power-up",
                 "text": "the menu shows before the game"}]},
            "- Flippers choose, START boots, and the countdown boots the version "
            "chosen last.\n"
            "- The first version travels whole, and the machine falls back to it if "
            "anything goes wrong. Every other version carries only the files it "
            "changes.\n"
            "- Each version keeps its own settings and scores. They start as a copy "
            "of the first version's.\n"
            "- To see the menu again, switch the machine off and on.\n"
            "- Pick full updates. An update that holds only part of a game is "
            "refused.",
            {"note": "Installing a normal update afterwards takes the menu away. The "
                     "other versions' settings stay on the machine and come back with "
                     "the next multi-boot update.", "kind": "warn"},
        ]),
        ("Pinball Brothers (one update file)", [
            "Pick **Pinball Brothers** and the tab takes up to seven versions of one "
            "game. **Build update…** writes ONE update, such as pbap_multi.upd.",
            {"flow": [
                {"icon": "file", "title": "Build update…", "text": "one .upd"},
                {"icon": "upload", "title": "USB stick",
                 "text": "the only pb*.upd on it; plug it in and switch on"},
                {"icon": "multiboot", "title": "Next power-up",
                 "text": "the menu shows before the game"}]},
            "- Flippers choose, START boots, and the countdown boots the version "
            "chosen last.\n"
            "- Each version keeps its own settings and scores. They start as a copy "
            "of the first version's.\n"
            "- Pinball Brothers sends whole updates (gigabytes) and small ones that "
            "hold only what changed. Put a whole one first and the small ones are "
            "laid over it. A list of small ones only is laid over the game already "
            "on the machine.\n"
            "- To see the menu again, switch the machine off and on.\n"
            "- A normal update installed later goes into the first version, and the "
            "menu stays.\n"
            "- **To take the menu away,** put a text file named pinball.conf on an "
            "empty USB stick with the one line gamedir=/game/abba (or /game/alien, "
            "/game/queen), plug it in and switch on.\n\n"
            "| Game | Supported |\n"
            "|---|---|\n"
            "| Alien, ABBA, Queen | Yes |\n"
            "| Predator | No: that machine starts its game another way, with no "
            "place for a menu |",
        ]),
        ("Stern Spike 1 (one SD card)", [
            "Pick **Stern Pinball · SPIKE 1** and the tab takes up to seven versions "
            "of one game, such as the stock card and your retheme.",
            {"flow": [
                {"icon": "file", "title": "Build / flash card…", "text": "one card image"},
                {"icon": "sd", "title": "Write the SD card",
                 "text": "put it in the machine"},
                {"icon": "multiboot", "title": "Next power-up",
                 "text": "the menu shows on the dot display"}]},
            "- Flippers choose, START boots, and the countdown boots the version "
            "played last.\n"
            "- Each version keeps its own settings and scores. They start as a copy "
            "of the first version's.\n"
            "- If a version can't start, the machine plays the first one.\n"
            "- To see the menu again, switch the machine off and on.\n"
            "- The versions must be for the same machine: a Pro card and an LE card "
            "are refused together.\n\n"
            "| Game | Supported |\n"
            "|---|---|\n"
            "| Game of Thrones LE 1.37, Ghostbusters LE 1.17, KISS LE 1.41, WWE "
            "WrestleMania LE 1.35, Whoa Nellie 1.55, Primus 1.03, Can Crusher 1.01 "
            "| Yes |\n"
            "| Pro machines and older versions | No: PAD has no menu for their game "
            "programs |\n"
            "| WWE WrestleMania with changed sounds or pictures | No: the card has no "
            "room for them twice |\n"
            "| Transformers Pin | No: its card is laid out another way |",
            {"note": "Tested in the emulator, not yet on a real machine. Keep your "
                     "original SD card.", "kind": "warn"},
        ]),
        ("Chicago Gaming (one installer card)", [
            "Pick **Chicago Gaming** and the tab takes up to seven versions of one "
            "remake, such as the stock installer card and your retheme.",
            {"flow": [
                {"icon": "file", "title": "Build / flash card…",
                 "text": "one installer card"},
                {"icon": "upload", "title": "Install it",
                 "text": "the same way as Chicago Gaming's own card"},
                {"icon": "multiboot", "title": "Next power-up",
                 "text": "the menu shows on the display"}]},
            "- Flippers choose, START boots, and the countdown boots the version "
            "played last.\n"
            "- Each version keeps its own settings and scores. They start as a copy "
            "of the first version's.\n"
            "- If a version can't start, the machine plays the first one.\n"
            "- To see the menu again, switch the machine off and on.\n\n"
            "| Game | Supported |\n"
            "|---|---|\n"
            "| Medieval Madness, Attack from Mars, Monster Bash | Yes |\n"
            "| Cactus Canyon | Yes, except 1.1.7 |\n"
            "| Pulp Fiction | No: its game program has no place for the menu |",
            {"note": "Tested in the emulator, not yet on a real machine. Installing "
                     "Chicago Gaming's own card afterwards takes the menu and the "
                     "other versions away.", "kind": "warn"},
        ]),
        ("Spooky Pinball (one update file)", [
            "Pick **Spooky Pinball** and the tab takes a game's stock update plus up "
            "to eight more builds of the same game (Halloween and Ultraman are one "
            "machine, so those two can share one). **Build update…** writes ONE "
            "update of the game's own kind, under the stock update's own name, into "
            "the folder you choose.",
            {"flow": [
                {"icon": "file", "title": "Build update…", "text": "one update file"},
                {"icon": "upload", "title": "USB stick",
                 "text": "install it like any update of the game"},
                {"icon": "multiboot", "title": "Next power-up",
                 "text": "the menu shows before the game"}]},
            "- Flippers choose, START boots, and the countdown boots the build "
            "chosen last.\n"
            "- The first row is the stock build. It travels whole, and the machine "
            "falls back to it if anything goes wrong. Every other build carries only "
            "the files it changes.\n"
            "- Settings and scores follow you from build to build. **Halloween** "
            "and **Ultraman** on one machine each keep their own settings and "
            "scores.\n"
            "- **Beetlejuice** installs an update that is not Spooky's own only in "
            "its developer mode, as with any Beetlejuice mod.\n"
            "- **Alice Cooper's Nightmare Castle** restarts once by itself after the "
            "install; the menu shows from then on.\n"
            "- **Texas Chainsaw Massacre** has about 6 GB free, room for about two "
            "builds. The size strip shows what the update needs.\n\n"
            "| Game | Supported |\n"
            "|---|---|\n"
            "| Beetlejuice, Scooby-Doo, Evil Dead, Texas Chainsaw Massacre, Looney "
            "Tunes, Halloween, Ultraman, Rick and Morty, Alice Cooper's Nightmare "
            "Castle | Yes |\n"
            "| America's Most Haunted, Rob Zombie, Domino's, Jetsons | No (the game "
            "board holds one game, and only the game can read the flippers) |",
            {"note": "Installing any normal update afterwards takes the menu away "
                     "again.", "kind": "warn"},
        ]),
    ],
}

# PAD-2528: the Game controller card is on every maker's Emulate tab, so its section is in every maker's help
_CONTROLLER = next(s for s in HELP_CONTENT["Emulate"] if s[0] == "Play with a game controller")
for _tab in [t for t in HELP_CONTENT if t.startswith("Emulate ")]:
    HELP_CONTENT[_tab].append(_CONTROLLER)
# Dutch Pinball's emulator does not say when a coil fires, so nothing rumbles there
HELP_CONTENT["Emulate DP"][-1] = (_CONTROLLER[0], [_CONTROLLER[1][0].rsplit("\n- **Rumble**", 1)[0]])

# PAD-2770: the tabs whose Start plays the open project (webui/emulate_project.py).
_PLAY_PROJECT = (
    "Play your project",
    "With a project open, Start plays the game with your changes in it. You don't have to Write first.\n\n"
    "- **Play my project's changes, without a Write** is on by default. The line under it says what Start "
    "will play.\n"
    "- The first Start of a game unpacks the original, which can take a few minutes. The original is never "
    "changed.\n"
    "- Another file picked in the field plays as it is. **Play the project** goes back to your project's game.")
for _tab in ("Emulate AP", "Emulate BoF", "Emulate Spooky", "Emulate PB", "Emulate DP", "Emulate Pedretti",
             "Emulate JJP"):
    HELP_CONTENT[_tab].insert(2, _PLAY_PROJECT)

# The Image Info WINDOW (the "Info" button beside the Extract / Write image
# pickers) — not a notebook tab, so it lives outside the per-tab dict and is
# appended to the tabs its launch buttons sit on (see _CONTENT_EXTRAS).
_IMAGE_INFO_SECTIONS = [
    ("The ⓘ button",
     "The **ⓘ** beside the image picker opens a read-only window on that image: file, "
     "detected game and format, firmware, on-card asset counts and partitions. Good "
     "for telling firmware versions apart; **Copy Report** is for bug reports. For the "
     "card picked on Select card it takes you there instead, where the same details "
     "sit."),
    ("Where its details come from",
     "Only from the image and its file name (or, for a card in a reader, the card).\n\n"
     "- **Version** (Stern) is read from the card's update index, so renaming the file "
     "can't change it. If the name disagrees, both show and the card wins.\n"
     "- **Version ID** (like VEN106LE) is built from the title code in the firmware.\n"
     "- All counts are read off the card, no Extract needed.\n\n"
     "| Count | What it is |\n"
     "|---|---|\n"
     "| Sounds | What an Extract decodes to WAVs |\n"
     "| Sound fragments | The bigger pool of audio pieces sounds are built from |\n"
     "| Sound requests | The sound calls the game code can make (left out if "
     "unreadable) |"),
    ("Adjustments and high scores",
     "**Adjustments** is how many operator settings the firmware has; **High scores** "
     "how many places its board keeps (top four, Grand Champion, every champion). The "
     "machine's current settings and scores live in the card's data partition, not in "
     "the game program; "
     "the Defaults tab sets what a freshly flashed machine starts from."),
]

# Non-tab help appended to the tabs whose UI hosts the feature.
_CONTENT_EXTRAS = {
    "Extract": _IMAGE_INFO_SECTIONS,
    "Write": _IMAGE_INFO_SECTIONS,
}
for _tab, _extra in _CONTENT_EXTRAS.items():
    HELP_CONTENT[_tab] = list(HELP_CONTENT[_tab]) + list(_extra)

# The Scenes tab's own tips (PAD-388: its ? window was empty): the scene sections
# the Replace tabs and Color Profile already carry, in the order the tab is used.
HELP_CONTENT["Scenes"] = [
    sec for _tab, _title in (("Replace Images", "Scenes tab"),
                             ("Replace Video", "Scene editor"),
                             ("Replace Images", "Text in a scene"),
                             ("Color Profile", "Preview colors (Scenes)"),
                             ("Replace Video", "Save and load scene edits"))
    for sec in HELP_CONTENT[_tab] if sec[0] == _title]

# Tips only a copy of the app with a PREVIEW FEATURE switched on shows
# (core/preview.py): {feature id: {tab: [(title, body), ...]}}.  Without a
# code none of this is rendered, so the "?" window of a copy without one
# describes the app that copy is (sections_for).  A body may be a function
# returning the text: it is read when the window renders, so a tip that
# lists what the app has right now (the ports) is never a release behind.


#: The "Which games" table's columns (PAD-380): what differs from one build to the next.
MODES_GAMES_HEAD = ("Game", "Screen, clip, sounds", "Countdown", "Ball save", "Lights", "Also")


def modes_games_rows(ports=None):
    """One row per port, in MODES_GAMES_HEAD's order: the "?" window's "Which games" table, and
    the one in MODE_LIMITS.md (a test keeps them equal)."""
    from ..plugins.stern import mode_assets as MA
    from ..plugins.stern import mode_project as MP
    if ports is None:
        ports = MP.profiles().values()
    rows = []
    for p in sorted(ports, key=lambda p: p.label):
        yes = "✓"
        media = yes if all(p.can(k) for k in ("screen", "clip", "own_sound")) else "no"
        if not p.can("lights"):
            lights = "no"
        else:
            lights = "all" if p.lamps == 0 else "shots"
        also = []
        if p.can("screen") and (p.lcd("hud") or "").endswith(MA.HUD_SCENE):
            also.append("HUD")
        if any("button" in n.lower() for n, _m in p.shots):
            also.append("buttons")
        also += [w for k, w in (("magnet", "magnet"), ("scoop", "scoop"), ("coils", "mechanisms"),
                                ("shield", "shield"), ("building", "building"), ("shaker", "shaker"),
                                ("shows", "light shows"), ("wizard", "mini-wizards"), ("roster", "battle slot"),
                                ("challenge", "challenges"), ("place", "game mode places"),
                                ("done", "starts on game modes completed"),
                                ("with", "intros and outros for game modes"), ("video", "video modes"))
                 if p.can(k)]                     # PAD-381: what a mode may hold; PAD-392; PAD-615; PAD-710; PAD-747; PAD-1672
        if p.stack_note and p.can("stack"):
            also.append("waits for multiballs only")
        if not p.can("stack"):
            also.append("never waits")
        if not p.can("events"):
            also.append("no events")
        if not p.proven:
            also.append("never run")
        rows.append((p.label, media, yes if p.can("countdown") else "no",
                     yes if p.can("ball_save") else "no", lights, ", ".join(also)))   # PAD-589: no "not yet"
    return rows


def _modes_which_games():
    """The Modes tab's "Which games" tip, read off the ports when the window
    renders: a line, then a table of every port (PAD-380: the list was a wall of
    names).  Never raises (the "?" window is not the place for a traceback)."""
    try:
        rows = modes_games_rows()
    except Exception:                                   # noqa: BLE001
        rows = []
    if not rows:
        return ("No game list could be read in this copy of the app. The tab "
                "says whether it can make modes for your card.")
    lead = ("Every build below has played modes in the emulator. "
            if all("never run" not in r[-1] for r in rows) else
            "Every build below but those marked \"never run\" has played modes in the emulator. ")
    return {"text": lead + "Shots, scoring, timers, multiball and holding off the game's "
                           "modes work on all of them; the columns are what differs.",
            "table": {"head": list(MODES_GAMES_HEAD), "rows": [list(r) for r in rows]},
            "after": "- **Countdown no:** the game's voice never says a number on its own.\n"
                     "- **Lights:** *shots* lights just the scoring shots' inserts; *all* "
                     "holds every insert in the mode's color.\n"
                     "- **HUD:** counters, a timer and a gauge at the screen's edges.\n"
                     "- **Buttons:** the flipper and Action buttons count as shots.\n"
                     "- **Magnet, scoop, mechanisms:** what a mode may hold for a moment: the "
                     "magnet, a ball in the scoop, the Mechagodzilla magnet and the bridge.\n"
                     "- **Shield:** a mode may turn the shield targets toward the player while it runs.\n"
                     "- **Building:** a mode may move the building to one of the game's own floors.\n"
                     "- **Shaker:** a mode may shake the cabinet (when the machine has a shaker fitted).\n"
                     "- **Battle slot:** a mode may take one of the game's battles' places on its selection "
                     "screen.\n"
                     "- **Light shows:** the game's own light shows, which a mode can play as it "
                     "starts or ends.\n"
                     "- **Your own light shows:** the Light shows view draws the mode's own named "
                     "shows step by step (spirals, ripples, bounces, fades and more), previewed on "
                     "the playfield picture, for the mode's blocks to run. Most inserts on most "
                     "games are single-color: a show only sets how bright they are, and each glows "
                     "in its own color. **Real LEDs** previews that (give each insert its color "
                     "under Insert colors; white = not set); **All RGB** paints every insert in the "
                     "show's colors.\n"
                     "- **Video modes:** a video mode (the Video modes tab) plays here, inside a game, on the "
                     "flipper buttons and Action (Start where the cabinet has no Action button).\n"
                     "- **Never waits:** a mode can't be set to wait for the game's modes.\n\n"
                     "> **Not listed?** Pick the card anyway: the app works out its hooks. "
                     "Press Check this game (about two minutes) before trusting them. "
                     "MODE_SDK.md, \"Making a port for another game or version\", covers the rest."}


def _limits(heading):
    """A part of MODE_LIMITS.md, the Mode SDK's "What a mode can and can't do", read
    when the window renders (PAD-386: the tab opens it HERE, never in another app).
    The file stays the one copy of those words; its tests keep its sizes the
    editor's and its games the ports'."""
    def read():
        from ..plugins.stern import mode_runtime as MR
        from .tips_render import md_part
        return md_part(os.path.join(MR.sdk_dir(), "MODE_LIMITS.md"), heading)
    return read


#: The Modes tips' section "What a mode can and can't do" opens on (PAD-386)
MODES_LIMITS_TITLE = "What a mode can and can't do"


PREVIEW_HELP = {
    "modes": {
        "Modes": [
            ("What it's for", [
                "Make a game mode of your own. A mode is a small file the running "
                "game reads, so it plays like one the game shipped with: it scores "
                "through the game's own scoring and plays through its own light and "
                "sound calls.",
                {"flow": [
                    {"icon": "flag", "title": "Starts",
                     "text": "on a shot made a few times, a run of shots, an event, or after another mode"},
                    {"icon": "modes", "title": "Runs",
                     "text": "on its own clock; the shots you pick score what you set"},
                    {"icon": "film", "title": "Shows",
                     "text": "its own screen, clips, sounds, music and lights"},
                    {"icon": "stop", "title": "Ends",
                     "text": "when time is up, on a shot, or on a drain"}]},
            ]),
            (MODES_LIMITS_TITLE, [
                "Stern's own modes are compiled into the game program, and the app "
                "doesn't rewrite that code. Your mode runs beside it, through hooks "
                "the app knows for each build.",
                {"cards": [
                    {"icon": "check", "tone": "ok", "title": "Your modes",
                     "text": "**Wide open.** Start, shots, scoring, screen, clips, sounds, music, lights."},
                    {"icon": "defaults", "tone": "warn", "title": "The game's modes",
                     "text": "**Numbers only.** Timers and awards, not how they play."},
                    {"icon": "lock", "tone": "err", "title": "Everything else",
                     "text": "**Off limits.** Progression, settings, high scores, Insider Connected, and the game's coils but the mechanisms a mode may hold. Spare switches and outputs you add are yours."}]},
                _limits("Quick answers"),
            ]),
            ("Which games", _modes_which_games),
            ("Co-op play", [
                "**Co-op play**, under the list, lets 2 to 4 players play one game as a team on a "
                "Spike 2 game that has no co-op of its own (the latest version of each game; TMNT, "
                "Venom, The Mandalorian, Dungeons & Dragons, Jaws, Jurassic Park, King Kong and "
                "James Bond 60th keep theirs, so the tick is grayed out on them with the reason beside it). "
                "Tick it, then Write. On the machine:\n\n"
                "1. Hold both flipper buttons in attract to open the start menu, step to **CO-OP PLAY** "
                "and press **Start**. The top of the screen says **START ADDS PLAYERS**: each Start in the "
                "first ball adds a teammate, up to 4. The menu always has the TEAM PLAY games too. With "
                "characters (below), a game on the menu can be played more than one way (see **The start "
                "menu's games**): NORMAL, CHARACTERS or ENHANCED. No service menu setting is needed: they are on "
                "every card with co-op play.\n"
                "2. On the few builds whose start menu PAD cannot add CO-OP PLAY to, start a game as usual and "
                "hold the **right flipper button** while pressing **Start** to add a teammate, once for each. "
                "Where the start menu has CO-OP PLAY, holding the right flipper at Start does nothing special: "
                "a Start adds a competing player as always.\n\n"
                "- The team shares one score and all of the game's progress. Every teammate has a "
                "score panel, and every panel shows the team's score.\n"
                "- Teammates take turns ball by ball: every teammate plays ball 1, then ball 2, and "
                "so on. The top of the screen says whose turn it is (PLAYER 2  BALL 1).\n"
                "- A teammate who earns an extra ball shoots it. The match at the game's end is "
                "drawn once, for the team.\n"
                "- Each team size has its own high score board (2-PLAYER CO-OP, 3-PLAYER CO-OP, "
                "4-PLAYER CO-OP), shown with the game's champions in attract. A team's score never "
                "goes on the game's own boards.\n"
                "- A one-player game where the character's special ability works (ENHANCED STANDARD, or "
                "STANDARD played ENHANCED) has its own board too, ENHANCED STANDARD, shown in attract with "
                "the others. A game with no special ability goes on the game's own boards as usual.\n"
                "- When a team beats its board's high score, every teammate enters their initials, one "
                "after the other (PLAYER 2 - ENTER INITIALS), and the board shows them together: "
                "**DWL+DAV+ABC**. In a team game the same goes for every player on the winning team. "
                "Long names (the game's 10-letter name entry) are shortened so they all fit.\n"
                "- Co-op and team games, and STANDARD or a challenge played ENHANCED or joined by a "
                "teammate, keep their scores and achievements off Insider Connected: they stay on the machine. "
                "Every other game reports to Insider Connected as usual. A game "
                "also stays on the machine from the moment one of your modes starts in it.\n\n"
                "**Awards…**, under the tick, picks the awards shown after each co-op game: who of the "
                "team scored the most points, used the most ball saves, had the longest ball, started "
                "the most modes, and any count the game keeps itself (on Godzilla, the jet fighters "
                "destroyed). Each is a champion page in attract, in the game's own look: the award's "
                "name, PLAYER 2, the count. A tie names every teammate in it (PLAYERS 1+3). They stay "
                "in attract until the next game starts. Untick an award to leave it out, or type new "
                "words for its name; Defaults puts the game's back. With characters (below), each award "
                "is also shown at the game's end on the winner's character card: their picture and name, "
                "the award, PLAYER 2 and the count, a few seconds each over the bonus's own background "
                "video, before the match.\n\n"
                "**Characters…**, beside it, gives the team characters to pick from. Each teammate picks "
                "one at the start of their first ball: the machine shows the character's picture, its "
                "name and what it does, the flippers move to the next one (one another teammate has is "
                "skipped), the Action button takes it, and when the time to pick runs out the one shown is "
                "taken. While the ball waits in the shooter lane the pick has the flippers and the Action "
                "button to itself: the game's own language select (PLAYER LANGUAGE SELECT in its "
                "adjustments) gets the flippers, and the Action button launches, only once the character "
                "is taken. So: Action picks, the flippers choose the language, then the plunger or Action "
                "launches. Each player's first ball only comes to the shooter lane once they have picked, so "
                "neither the Action press that picks nor the game's timed plunger can launch it early. The seconds left count down on the machine, and every flipper press starts them again from the top (so a player can read each character as long as they like; the time only runs out when the flippers are left alone), and the one taken stays on the glass a "
                "moment saying PICKED. A player on their own gets the pick too: pick the game on the start menu "
                "and choose CHARACTERS or ENHANCED (on a build with no such menu, hold the **right flipper "
                "button** while pressing Start to begin the game; the right flipper held through that Start "
                "belongs to the pick, so it does not change the game's language). The machine's top line also "
                "says how to take one (ACTION PICKS). "
                "**Time to pick** sets how long (30 seconds unless you change it, or "
                "no time limit). RANDOM picks one nobody has. The box under a character's name takes a smaller "
                "sub header for its cards, as typed (Godzilla vs Biollante (1989)). **Picture…** gives a "
                "character a picture of your own "
                "(without one it gets a panel with its name), **Pictures from folder…** takes a whole "
                "set at once, and the dialog previews what the machine shows. **Look…** sets the pick screen's "
                "look: the title across the top, a color for each of its words (the title, the count, the "
                "name, the sub header, the ability badge and its words, what it does, how to choose), the "
                "frame and the panel, and a **Background…** picture of your own behind every pick card and "
                "award card, darkened as much as you like so the words stay easy to read; **Default look** "
                "puts the app's own look back. The color well on a character's row gives its cards a "
                "frame color of their own; tick **Name and corners in each character's frame color** in the "
                "look and its name, corners and arrows take that color too, so every character has a color of "
                "its own. **Video…** puts a video of your own in its picture's frame: "
                "it plays over and over while the pick is on that character (on a game the app cannot play "
                "it on yet, the dialog says so and the picture shows). **Intro video…** opens each co-op and "
                "team game with a video of your own, full screen and with its own sound (the video's own "
                "sound track), in place of the game's own start film; pressing both flipper buttons together "
                "skips it. On Godzilla it plays in the game's own intro screen, so when the game's PLAYER "
                "LANGUAGE SELECT is on its language bar shows over the video and a flipper press changes the "
                "language while it plays. When the intro ends (or is skipped) the character pick opens at "
                "once, and the first ball comes to the shooter lane only after a character is taken with the "
                "Action button (then the handicap pick, when handicaps are on). Start adds players while the "
                "intro plays, as at any other moment before the first ball. It needs no characters: "
                "without them the ball comes as the intro ends. At a co-op game's end the award cards show "
                "over the game's End of Ball Bonus loop, with the team's final score in large letters along "
                "the bottom and the score panels, the power-up meter and the credits line off the screen; "
                "**Awards video…** plays a video of your own there instead (looped, silent). "
                "**Awards music…** plays a music track of your own while the cards show (the game's own "
                "sounds faded under it, faded out at the end). **Select music…** loops a music track of "
                "your own while a teammate picks a character (the game's own sounds faded under it); once a "
                "character is taken it stops and the game's own music comes back. **When picked…** on a character gives it a "
                "short clip (a video, or a "
                "picture such as a movie poster, shown 3 seconds or as long as its sound, up to 10) that plays "
                "full screen once a teammate picks it, and a sound (a roar of that era) played at the pick; "
                "a video with no sound of its own here plays its own. Both flipper buttons cut the clip short. "
                "**Show each teammate's character on their End of Ball Bonus** puts the character of the "
                "teammate whose ball ended in the bottom-right corner of the screen: "
                "its picture (or its video, playing) in a big lit frame with its name across the bottom of it. **Powers…** on a character opens "
                "its list of powers, the things the game does differently while its teammate is up, grouped "
                "with a tick each: make any character you like from them. On every game: a longer ball save "
                "and a ball save on two quick presses of the Action button. On Godzilla: the Oxygen Destroyer "
                "timer doubled, every multiball's ball save doubled, the ball save after an added ball (Anguirus's "
                "included) doubled, a ball added with two quick Action presses in regular play, a battle shot "
                "spotted with two quick Action presses once in each battle they start, easier battles, 10 seconds "
                "more on every battle, every battle on the selection screen open (tier 2 included), the heat ray "
                "one spin from ready at the pick and charging in half the spins, a train lit at each of their "
                "balls, the building's damage two steps a shot, Mechagodzilla's spins and shield hits counting "
                "twice, pop bumper hits counting twice toward Saucer Attack, an easier bridge, double power-ups, "
                "rampage letters counting twice, the Destruction Jackpot never below 2X and lit at each of their "
                "balls, an ally lit at each of their balls, Rodan's timer doubled, Hedorah started at each of "
                "their turns, the Maser cannon and Magna Grab lit the whole time they are up, powerline hits "
                "counting double, 4 jets or 4 tanks destroyed at the pick, tanks or jets counting two at a time, "
                "an extra ball as their ball 3 (or ball 1) begins, and any of the game's own lasting power-ups "
                "owned from the pick: LOOP VALUE 2X, RODAN TIMER +15 SECONDS, RAGE COMBO +3 SECONDS, the "
                "Destruction Jackpot, super spinner, Magna Grab, saucer, skill shot, rampage, jet fighter, "
                "battle timer and multiball jackpot perks. Only the powers the game can have are offered; one a "
                "character has that this game lacks is left off its card, and the dialog says so. The badge on "
                "its cards reads its powers' words, or a **header** of your own typed under the list; "
                "**No powers** takes them all off. A character has room for a lot but not "
                "everything at once (the runtime keeps 24 setting parts, 6 one-shot features and a few of each "
                "other kind): the dialog refuses a power past that and says which kind is full. "
                "The app comes with no characters of its own: you make each one.\n\n"
                "**Save…**, beside them, keeps every co-op setting of the project in one zip: co-op on, "
                "the awards, the characters with their abilities and time to "
                "pick, and each character's picture (save a .json instead to leave the pictures out). "
                "**Load…** puts a saved file into any project in place of its co-op settings, and also "
                "takes a characters file (.json) on its own.",
                "**The start menu's games.** Hold both flipper buttons in attract to open the game's start "
                "menu. Besides the game's own entries it always offers these (no service menu setting):\n\n"
                "- **How to play it.** With characters, any game picked on the menu (CO-OP PLAY, a TEAM PLAY "
                "game, the game's own STANDARD or one of its challenges; not Competition) can be played more than one "
                "way, chosen on the menu itself before the game starts. On Godzilla, Jaws, John Wick, King Kong, "
                "Metallica and X-Men: step to the entry (its line says **ACTION TO CHOOSE** in turn with its name) "
                "and press the **Action** button. The line then shows the game and **NORMAL** (no characters: the "
                "game as it is), **CHARACTERS** (each player picks a character at their first ball, with no "
                "special abilities) or **ENHANCED** (each character's ability holds while its player is up), then "
                "what it does; the flipper buttons step through them and **Action** takes one. The line then says "
                "the game and the one taken, and **START TO PLAY**: **Start** starts the game, with no question "
                "after its intro. **Start** without choosing plays the default version set in the service menu. Leaving the entry forgets the choice, "
                "and a menu that times out goes back to attract as the game's always does (no game starts), every "
                "step over the next time it opens. CO-OP PLAY shows under a **CO-OP** heading and the three team "
                "games are one **TEAM PLAY** entry under a **TEAMS** heading: **Action** on it shows **TEAMS 2 VS "
                "2** and who plays it, the flipper buttons step to **2 VS 1** and **3 VS 1**, **Action** takes one, "
                "then it asks NORMAL, CHARACTERS or ENHANCED as above. The game then starts the way the choice "
                "says: STANDARD or a challenge plays the game's own intro (its language select and music), then "
                "the character pick; a co-op or team game at CHARACTERS or ENHANCED plays the co-op intro (with "
                "the language select), then the pick; at NORMAL it is the game's own start. The ball comes to the "
                "shooter lane only once the character is picked, and a handicap (when switched on) is asked after "
                "the pick. The CHOOSE HOW TO PLAY card never comes up after **Start** on this menu. A plain Start "
                "without the menu never asks: it is the game's own game.\n"
                "- **CO-OP PLAY:** step to it and press **Start**; each Start in the first ball then adds a "
                "teammate (or teammates join with the right flipper button held, as above).\n"
                "- **TEAM PLAY 2 VS 2:** players 1 and 3 play against players 2 and 4, picked the way Stern's "
                "own team games are: step to it and press **Start** once. The game starts with all four players, "
                "and the top of the screen says so: **4 PLAYERS ADDED**, **TEAM 1: P1 AND P3**, **TEAM 2: P2 AND P4**. "
                "Each team has one score and its own "
                "progress, and the teams take turns: player 1, player 2, player 3, player 4, then the next "
                "ball. The top of the screen says whose turn it is (**TEAM 1 P3** while player 3 is up), the first two "
                "score panels are team 1's and team 2's, and the higher team score goes on a **TEAM PLAY** "
                "board of its own. Characters (CHARACTERS or ENHANCED) work as in co-op: each player picks one "
                "at their first ball, no two the same. Without the credits for four, "
                "the team game starts with as many players as the credits allow, and each later Start in the first "
                "ball adds the next player.\n"
                "- **TEAM PLAY 2 VS 1:** the same team game for three players: players 1 and 3 against player 2, "
                "who plays both of team 2's turns each ball so both teams get the same number of balls. One Start "
                "adds all three (**3 PLAYERS ADDED**, **TEAM 1: P1 AND P3**, **TEAM 2: P2**); another Start adds no "
                "one, and the higher team score goes on a **TEAM 2V1** board of its own.\n"
                "- **TEAM PLAY 3 VS 1:** the team game for four players: players 1, 3 and 4 against player 2, "
                "who plays all three of team 2's turns each ball (player 1, player 2, player 3, player 2, player 4, "
                "player 2). One Start adds all four (**4 PLAYERS ADDED**, **TEAM 1: P1, P3, P4**, **TEAM 2: P2**), "
                "and the higher team score goes on a **TEAM 3V1** board of its own.\n"
                "- **STANDARD** or a challenge with CHARACTERS or ENHANCED: the game's own game of competing "
                "players. Each Start in the first ball adds a player, as it always does. Every player has their "
                "own score and their own progress, nothing shared, and the scores go on the game's own high score "
                "boards. Each player picks a character at their first ball (no two the same); at ENHANCED its "
                "ability holds while that player is up.\n"
                "- A plain **Start** is still a normal one-player game, and it reports to Insider Connected as it "
                "always has; so do STANDARD and a challenge played NORMAL or CHARACTERS. CO-OP PLAY, the TEAM PLAY "
                "games, ENHANCED (and a game a teammate joined) keep their scores, high scores and achievements on "
                "the machine. A game also stays on the machine from the moment one of your modes starts in it.",
            ]),
            ("Making a mode", [
                "**New mode**, over the list, asks how you want to build it, with a "
                "tile for each way that says what it asks of you and what it can do:\n\n"
                "- **Blocks** (recommended): rules snapped together, no code.\n"
                "- **C** (best with an AI agent): the Mode SDK, for anything a mode can do.\n"
                "- **Form** (a playground): boxes to fill in, nothing more.\n\n"
                "A project with no mode yet shows the same tiles on the page. The Form "
                "makes a blank mode or one from the example, TARGET RUSH, on the card's own "
                "shots. For a form mode, then:\n\n"
                "1. **Name it.**\n"
                "2. **Starts on:** the shot that starts it and how many times (up to "
                "999); the two *or* lists add up to two more shots whose hits count "
                "together with it. It can also ask for up to three more shots in the same ball, in any order or "
                "in order (any other shot starts the sequence over). *Only after* "
                "holds it until another mode has run this ball or game. On Godzilla it can "
                "instead start when the player picks one of the game's battles on the battle "
                "selection screen: your mode runs in that battle's place. Or it can start once the player "
                "has completed a number of the game's own modes in one game (tick which ones count): a "
                "mini-wizard after four of them, a bigger wizard after all of them. Or it can run *with* one "
                "of the game's own modes, as its intro and outro: it starts when the game starts that mode "
                "and ends when the game's mode ends, playing its start clip and sound, then its end clip and "
                "sound. The game's mode plays as always; the game's music is turned down under your sounds, "
                "and where the game shows a clip of its own as the mode starts or ends, yours plays in its "
                "place. Each of the game's own modes has **Add an intro and outro…** on its page. "
                "Or the player can pick it on **Mode Select**: give two or more modes the same shot and pick "
                "*the player picking it on Mode Select* on each. That shot then brings up a list of them on the "
                "screen. The flippers move through it, Action or Start picks, and the picked mode starts. With "
                "no pick in 10 seconds, the highlighted one starts. On games with a scoop, the ball waits in "
                "the scoop while the player chooses.\n"
                "3. **Runs for:** how long it runs.\n"
                "4. **Points per shot:** which shots score and what the first one "
                "pays. A minus number takes that much away on each hit.\n"
                "5. **Ends on** (if you like): a pick of shots, or any shot that "
                "does not score, ends it sooner.\n\n"
                "### Everything else is optional\n"
                "- **Screen:** a panel in your colors or a picture of your own, "
                "showing what each shot paid and the total.\n"
                "- **Clip:** a title card or a video of your own, full screen when "
                "the mode starts or ends.\n"
                "- **Sound:** the countdown, the sound when time is up, and sounds of "
                "its own when it starts, on a scoring shot and underneath.\n"
                "- **Lights:** a color sweep, or the scoring shots lit on the playfield.\n"
                "- **Rules:** how often it can start, whether it runs during the "
                "game's own modes, and an event that starts or ends it.",
                {"note": "Every change saves itself in the project's modes folder about "
                         "half a second after you stop typing. The line at the bottom of "
                         "the form says whether the mode can be built, and a section this "
                         "game can't do is grayed, with the reason."},
            ]),
            ("Try it", [
                "**Try it** builds this project's modes exactly as Write puts them on "
                "a card, then starts the card in the Emulate tab with them.",
                {"flow": [
                    {"icon": "write", "title": "Build", "text": "your modes, as Write would"},
                    {"icon": "emulate", "title": "Run", "text": "the card, on the Emulate tab"},
                    {"icon": "play", "title": "Play",
                     "text": "a mode starts on its shots, or at once with Start mode now"}]},
                "- The button reads **Cancel** while it works, and the line under it "
                "says what is happening. Cancel, here or on the Emulate tab, stops the build.\n"
                "- Building takes longer after a mode's own sound changes. A set nothing "
                "changed since the last Try it is used as it is.\n"
                "- While the game runs, a mode made of blocks lights each block as it runs and "
                "shows its variables and timers in the **Now** column.\n"
                "- **Pause** freezes the whole game, **Step** runs to the mode's next block and "
                "freezes again, and **Resume** carries on.\n"
                "- The mode's other views run with the game too. **Timeline** shows the clock, **Story** "
                "lights where the mode is, and the rest light the rule that ran.\n"
                "- **End mode** ends whichever of this project's modes is running. The "
                "run is the Emulate tab's, and its Stop stops it.\n"
                "- An edit made while the game runs reaches it within a second. A changed "
                "sound file reaches it in a few seconds. For a longer sound, a sound added or "
                "taken away, a new clip, or a screen turned on or off, stop the run and press "
                "Try it again.\n"
                "- A change to a mode made of blocks goes into the running game a few "
                "seconds after you make it. If that mode is being played, the change waits "
                "until it is over. The line under Try it says when the new rules are in.\n"
                "- A new clip, screen or other file in a mode made of blocks needs the game to "
                "start again. The line says why, and **Try it** stops the game and starts it "
                "again for you.\n"
                "- A refusal is shown beside Try it and on the Emulate tab, with the reason.\n"
                "- **Let a bot play it** (modes made of blocks) plays the mode "
                "many times and says how often it was finished. It draws each game on the playfield: "
                "on Spike 2 the way the ball rolled, on Spike 3 a line from the flipper to each shot. On a fast Windows PC several games play at once, "
                "so the report is ready sooner."
                " **Balance**, beside its report, tries other values for the mode's own numbers and lists what it would change. Nothing changes until you accept it.",
            ]),
            ("Several modes",
             "- A card holds as many modes as you make. The count is under the tab's name, with "
             "modes made of blocks and modes written in C counted apart.\n"
             "- **One runs at a time.** A mode whose shots come up while another is "
             "running does not start then, but its next starting shot after that one "
             "ends starts it.\n"
             "- A card carries one end sound of a mode's own: the first mode that has "
             "one. The Sound section says whose."),
            ("Notes",  # PAD-2221
             "- Every mode has a **Notes** tab, last in its row of tabs. Write what the mode "
             "does, how to play it or what is left to do, for yourself or anyone you share it with.\n"
             "- Notes save as you type. They go with the mode when you duplicate it, copy it "
             "or save it to a file. The game never reads them, so changing them never "
             "rebuilds the mode.\n"
             "- Tab indents, and Shift+Tab takes an indent off. With several lines selected, "
             "both move all of them. Press Esc and then Tab to leave the box.\n"
             "- A video mode has its Notes at the bottom of its page on the Video modes tab."),
            ("Sorting",  # PAD-2263
             "- Your modes are listed by name, A to Z. The sort button above them also has "
             "Name Z to A and My order.\n"
             "- Drag a mode to put it where you want it. That switches the list to My order.\n"
             "- Sorting only changes the list, not the game."),
            ("Folders",  # PAD-2264
             "- The folder button above the modes makes a folder: name it and tick the modes "
             "that go in it.\n"
             "- Drag a mode onto a folder to put it in, or right-click the mode. A mode is in "
             "one folder at a time.\n"
             "- Click a folder to fold its modes away. Its **...** button renames it, changes "
             "its modes or removes it. Removing a folder keeps its modes.\n"
             "- Folders only sort the list. The order the modes go on the card does not change."),
            ("A mode from a sentence", [
                "In **New mode > Blocks**, type what the mode should do and press **Write it**. You get a normal "
                "Blocks mode, ready to change by hand.\n\n"
                "- Say what starts it, what scores, how much and for how long: \"a 30 second hurry-up on the left "
                "ramp worth 5 million\". English only.\n"
                "- It can do points, hurry-ups, shots in order, ball saves, extra time, multiballs, words on screen, "
                "light shows and the shaker, where the game has them.\n"
                "- When the mode is ready, its blocks land one at a time and the words behind each one light up. "
                "Click or press Esc to skip to the finished mode.\n"
                "- If a part cannot be done, it marks those words, says why and makes nothing. Change the sentence "
                "and try again.\n"
                "- Read the blocks before you put the mode on a card, and play it with **Try it**.\n"
                "- The first time, it downloads the writer (about 4 GB, once). After that it works without the "
                "internet, and your words never leave this PC. It needs 8 GB of memory."]),
            ("Modes made of blocks", [
                "**New mode > Blocks** makes a small working mode on this card's "
                "shots, built from blocks instead of the form or C.",
                {"cards": [
                    {"icon": "flag", "tone": "info", "title": "When",
                     "text": "Starts each script: the mode starts or ends, a shot is made, "
                             "any shot, every few seconds, some seconds left, the ball "
                             "drains, one of the game's events."},
                    {"icon": "list", "tone": "ok", "title": "Do",
                     "text": "Runs under it, top to bottom: score, a variable, If and If "
                             "... else, a callout, words on screen, light a shot, add "
                             "time, a multiball, a log line, start or end the mode."},
                    {"icon": "blocks", "tone": "warn", "title": "Values",
                     "text": "Snap into a block's slots and nest: hits of a shot this "
                             "ball, points so far, seconds left, sums, compare, and, or, not."}]},
                "- Drag a block from the left into a script, or press it to add it to "
                "the script picked last. A stack's own + adds one too.\n"
                "- The copy button on a block makes another right under it, with "
                "everything inside it. A script's copy button copies the whole script. To "
                "copy a block to another place, drag it by its dots and hold Ctrl "
                "(Option on a Mac) as you drop it.\n"
                "- The pen button on a block adds a comment: your own words on what the block "
                "is for. Hold the mouse over the pen to read it. The pen turns white when there "
                "is one. Comments are saved with the mode and never reach the game.\n"
                "- The arrow on a palette group, a section or a script folds it. **Expand all** and "
                "**Collapse all** do the whole palette or workspace.\n"
                "- A variable holds a number for each player, and resets each ball, each "
                "time the mode starts, or each game. Type a number under **Starts at** to have it "
                "start there and reset to it. Left empty, it starts at 0. **Used** says how many times "
                "your blocks use it, or that it is not used. A shared variable also counts the other modes "
                "that share it. Press the number to list the places.\n"
                "- **My blocks**: the puzzle piece on a block makes a stack into a block of "
                "your own, to use in every mode of the project. **Edit** it once and every "
                "mode that uses it changes.\n"
                "- Every change saves itself; the line at the top says what is left to fix.\n"
                "- **Blocks**, **Rule cards**, **Story**, **Playfield**, **Shot table**, "
                "**Timeline**, **Node graph** and **Script** are views of the same mode: "
                "switch between them at any time, and nothing is converted. **Undo** takes "
                "back a change made in any of them.\n"
                "- **Rule cards** write each rule as When … Then, with a choice in every "
                "blank. **Story** shows the mode's life: what it does while it waits, what "
                "starts it, what it does while it runs and what ends it; drag a shot's rule "
                "to another box to change when it works.\n"
                "- **Playfield** is the game's own playfield, read from your card, with the "
                "shots the mode lights in their colors. Press a shot to see and change what "
                "it does. The ◎ beside any shot's list opens the same picture, to pick the "
                "shot on it.\n"
                "- **Shot table** has a row for every shot, so the ones that do nothing yet "
                "show. **Timeline** lays the mode's clock out left to right, and **Node "
                "graph** wires every rule to the variables and timers it shares.\n"
                "- **Script** is the same mode as text, to type: what you type becomes the "
                "blocks as soon as it reads, and a mistake is marked on its line until it "
                "is put right. It is read, never run.\n"
                "- **Full screen** fills the window with the mode you have open, for a long one. "
                "**Leave full screen** or Esc brings the rest back.\n"
                "- **Save as text…** saves the mode's blocks as a plain text file, to read or print.",
                {"note": "The app turns the blocks into a mode in C, which Try it and "
                         "Write build like any other. **C it makes** shows it, and "
                         "**Edit as C (one way)…** keeps that C and puts the blocks away, for "
                         "carrying on in C. It is a one-way step: C can't be turned back "
                         "into blocks, so press **Duplicate** first to keep a blocks copy."},
            ]),
            ("Modes written in C", [
                "For what the form can't do.\n\n"
                "- **New mode > C**, named, copies the Mode SDK's template into this "
                "project's modes folder and opens it. **Make it and copy for an agent** "
                "does the same, then copies what to tell an AI agent: the mode's file, "
                "the SDK's guide to read first, and what you said the mode should do. "
                "**Open MODE_SDK.md** opens the SDK's guide.\n"
                "- The folder's name is the mode's trigger name (its test triggers are "
                "*folder*.start and .stop), so keep it to letters, digits and _.\n"
                "- An **assets.json** beside the code names a clip, a picture, music "
                "and calls of the mode's own, and Try it and Write compile the mode in "
                "with them. The Code modes line lists each one.\n"
                "- **Start mode now** starts the open code mode through its .start "
                "trigger, once a Try it has built it into the running game.\n"
                "- The Code page edits the C in the app, its words colored and its lines "
                "numbered: **Save** (or Ctrl+S) writes it. **Open … in my editor** opens it "
                "in your computer's editor instead; **Read again** picks up a change made "
                "there.",
            ]),
            ("The game's own modes",
             "They are listed under yours. Pick one to see its page.\n\n"
             "- **How it works** says what starts the mode, and lists the clips and the "
             "sounds and callouts its own code plays, each sound with a Play button. It "
             "is read-only.\n"
             "- **Timers and awards:** type a new value and press Set. Stock puts that "
             "number back to the game's own.\n"
             "- **Shots:** on a game whose port allows it, a shot that counts as one of "
             "its own, or one that takes its place (**instead of**: the mode's own shot "
             "no longer counts, and its light moves to yours), and a rewrite of its shots "
             "in C.\n"
             "- **All timers and awards…**, under the list, shows every number in one "
             "table, and **All to stock** there puts every one back.\n"
             "- A timer that is an operator setting is the same number the Defaults tab "
             "shows. A number the game works out in code can't be changed here: the row "
             "says why.\n"
             "- Changes are saved with the project and put on the card by Write. A "
             "mode's name is changed on the Text tab."),
            ("Cut from a video", [
                "The **Cut from a video** buttons cut this mode's clip, its sound or its "
                "screen's picture from a video file of your own: a film, an episode, anything.",
                {"flow": [
                    {"icon": "film", "title": "Pick", "text": "a video file"},
                    {"icon": "edit", "title": "Trim", "text": "a start time and up to 30 seconds"},
                    {"icon": "fit", "title": "Frame", "text": "keep its letterbox, or fill the frame"}]},
                "The mode keeps only the cut (clip.mp4, end.wav, art.png), never the "
                "video. A title that can't use a clip, a picture or a sound of the "
                "mode's own grays that button, with the reason.",
            ]),
            ("Copy and share",
             "- **Copy to…**, under the list, copies every mode here into another "
             "card's project: pick that project's folder. Each mode goes with its "
             "picture, clip and sounds, and is matched to that card's shots by name.\n"
             "- A mode that loses nothing builds there as it is. One that names a shot "
             "the card lacks is copied as it was: open it there and pick its shots.\n"
             "- Another version of the same game, or its Pro beside the Premium, keeps "
             "every sound number. Another game keeps only the callouts the app "
             "measured on both.\n"
             "- **Port to Pro** (or **Port to Premium/LE**) shows on a game made in "
             "more than one model. It takes every mode here to a project of the other "
             "model in one click: a shot with another name there goes to the shot on "
             "the same switches, and a mechanism that model does not have (the "
             "Premium's bridge) is left out. Each mode keeps its shots and "
             "mechanisms for every model it has been on, so porting back gives them "
             "back. Porting again replaces the earlier port and keeps what you set "
             "for that model there. A mode opened, built or loaded on the other "
             "model's card is matched the same way.\n"
             "- **Save / load** saves the open mode, or every mode, to one .zip holding "
             "each mode's whole folder (picture, clip, sounds and code), to share or "
             "keep. Loading one adds its modes as Copy to… would. A mode already here "
             "exactly as in the file is left as it is. One of the same folder name with "
             "other contents is asked about: **Cancel**, **Keep both** (the file's gets "
             "_2), **Skip conflicts**, **Replace all**, or tick the ones to replace. "
             "Before any is replaced, every mode here is saved to a file in the "
             "project's **Backups** folder (untick that to skip it).\n"
             "- **Load modes from a card image…** takes the modes straight off a card "
             "the app wrote modes onto: another version, model or custom image of this "
             "game too, matched here as a loaded file is. Every card Write builds "
             "carries its project's modes for this (the pictures, clips and sounds "
             "only while they are small; the message names any left behind). A card "
             "built on this PC loads from the project it was built from, whole. An "
             "older card gives back what it holds, and says what did not come back. "
             "**Save a card image's modes to a file…** makes the same .zip without "
             "loading it."),
            ("The rules sheet",
             "**Rules sheet…**, under the list, makes the printable sheet for the cabinet "
             "from the mode files, so it is never out of date: one row per mode (its name "
             "as the game shows it, how it starts with what the 1st / 2nd / 3rd start "
             "take, its stages a line each, and whether it cashes out), the rules every "
             "mode shares under it, and the game and version from the project above it. "
             "A mode made of blocks is played through by the app to word it; a form mode "
             "says its fields; a mode in C says its clock, and the rest is yours to write. "
             "Click a mode to put your own words in any field: yours win, and an empty "
             "field gives the app's back. Untick a mode to leave it off, and move it up "
             "or down. **Save as PDF…** lays it out on one Letter or A4 page when it "
             "fits; **Save as HTML…** saves the same sheet as a web page; **Print…** "
             "prints it, on the paper chosen beside it."),
            ("Five things people ask for", _limits("Examples")),
            ("Why your mode always gives way", _limits("Why your mode always gives way")),
            ("Sizes", _limits("Sizes")),
            ("Before you flash a real machine", [
                {"note": _limits("Before you flash a real machine"), "kind": "warn"},
                "### Scores and Insider Connected\n"
                "Players still log in to Insider Connected, and standard games are sent to it as usual: "
                "scores, high scores and achievements.\n\n"
                "When one of your modes starts, the rest of that game stays on the machine, because a mode's "
                "points are not the game's own scoring. That includes a mode that starts by itself, on a shot, "
                "in a standard game. The next game is sent as usual again. A mode that only starts from the "
                "start menu never touches a standard game.\n\n"
                "Co-op, team and practice games stay on the machine too. On a card with added Pokemon, every "
                "game does.\n\n"
                "The machine sends its list of high scores as a whole. While a score from one of those games is "
                "in that list, the list is not sent. Standard games' own scores still are.\n\n"
                "The page says so under the title. A title whose port cannot do this "
                "(one worked out before the gate existed) cannot carry modes until its "
                "port is worked out again.",
            ]),
            ("Asking for more", [
                _limits("Asking for more"),
            ]),
        ],
    },
    # PAD-802: the Visual Pinball tab; in every copy since PAD-1136
    # (core/preview.RELEASED), read through sections_for like the Modes tips
    "vpx": {
        "Visual Pinball": [
            # PAD-2226: the same notice the tab opens with
            ("No longer developed",
             "PAD is no longer developing Visual Pinball support. What is here keeps working as it "
             "is, but there will be no new tables, maps, platforms or fixes for it, and VPX questions "
             "and requests sent to PAD are not answered. For help, tables and maps, go to the "
             "spike2-vpx and Unspike communities. They are not part of PAD."),
            ("What it's for",
             "Play a Visual Pinball table with the real Stern game behind it. The game "
             "from your own card image runs in the emulator; the table is its playfield. "
             "The game serves the balls, fires the flippers, slings and pops, lights the "
             "table, keeps score, plays its sounds and shows its own screen in a window "
             "of its own."),
            ("Getting started", [
                {"flow": [
                    {"icon": "check", "title": "Setup",
                     "text": "the PAD runtime, Visual Pinball, the controller: each row installs its own"},
                    {"icon": "sd", "title": "Cards",
                     "text": "the folder with your SD card images"},
                    {"icon": "upload", "title": "Patch",
                     "text": "the table you downloaded from its author"},
                    {"icon": "play", "title": "Play",
                     "text": "the game boots by itself; a window shows how far it is"}]},
                "- The app ships no tables. The Tables list names each one it knows and "
                "who made it; download it from there.\n"
                "- **Card images** also says what each card costs the emulator's disk: a "
                "Spike 2 game's first start copies its card image into the card cache "
                "(only what the card uses, not the blank half of the image), and every "
                "later start reads the copy, 36 s to attract. Each row's card says whether "
                "it is in the cache, how much the copy takes, or that there is no room for "
                "it (the game then reads the image where it lies, a slow start of about "
                "2.5 minutes). Untick **Copy a card image into the cache** on a PC with no "
                "room to give; **Cache…** lists and deletes cached cards.\n"
                "- **Choose folder...** on the Tables card names the folder your patched "
                "tables live in; unset, it is Visual Pinball's tables folder.\n"
                "- **Patch...** on a table not patched yet asks for your download of it and "
                "writes a copy named \"(PAD)\" into your tables folder. Your download stays "
                "as it was.\n"
                "- **Patch again** on a patched table runs the patch once more on the "
                "download it was made from, without asking while that file is still there. "
                "A row patched before a fix says what patching again mends.\n"
                "- Patch again keeps the changes you made to a \"(PAD)\" table yourself in "
                "Visual Pinball: lights and objects added, moved or taken out, images, "
                "and script edits. Your table as it was is saved in a \"PAD backups\" "
                "folder inside your tables folder. To start over from the download, "
                "delete the \"(PAD)\" table first, then patch.\n"
                "- **Patch a folder...** patches every table in a folder of downloads at "
                "once; zips in it are counted, unpack them first.\n"
                "- **Setup** shows one line of marks once all of it is ready; **Details** "
                "opens its rows to change a folder.\n"
                "- A backglass (.directb2s) named like the table, beside it or already in "
                "your tables folder, is copied to match the \"(PAD)\" name.\n"
                "- **Machine** at the top lists every machine's tables, whatever manufacturer "
                "is picked; choose one machine to see only its rows.\n"
                "- A title plays the newest build of its card in the card folder.\n"
                "- **Windows**: each window opens where you last moved it. A layout button "
                "(Side by side, Centred) sets them out that way once; drag them anywhere "
                "after that.\n"
                "- The playfield and the game's screen work the same way: drag to move, "
                "grab within 16 pixels of an edge to resize (the pointer shows the arrow), "
                "double-click to fill the screen and again to go back. The playfield keeps "
                "the table's proportions.",
            ]),
            ("For table authors",
             "The game sees a table only through its own switches, coils and lights, so a "
             "table of a Stern game is complete when every one of them has its object. "
             "**Checklist...** opens the checklist for the game chosen: every playfield "
             "switch (its id and number, what kind of part it is, where it sits on the "
             "game's own drawing, and what a table does for one of its kind), every coil "
             "(which ones the node boards fire themselves from their switch, which the game "
             "fires and the table must act on) and every insert (its lamp number, RGB or not), "
             "with the cabinet switches the kit already presses set apart.\n"
             "- **Check a table...** asks for a .vpx and marks, against the app's map for it, "
             "every part the table leaves out: switches with no object, coils nothing fires, "
             "inserts no light shows, and the places the map marks GUESS. A table the app has "
             "no map for gets a starter map beside the checklist, every part of the machine "
             "listed under a TODO key to rename to the table's object.\n"
             "- The picture at the head of a patched table's row is its own playfield, read "
             "from your (PAD) copy (the app ships no picture of any table); hover over it "
             "for the large one. A table whose playfield is baked into its 3D parts shows "
             "its backglass instead (the tooltip says so); one with no picture the app "
             "reads shows an empty outline.\n"
             "- **Coverage** on a table's row is how much of the game the app's map for it "
             "wires (switches, coils and inserts the table owes, less what the map leaves "
             "out); click it for that table's checklist, checked against the download it "
             "was patched from.\n"
             "- The games listed are the ones that have run on this PC: the checklist is read "
             "from the game's own tables, which the emulator writes on a title's first run. "
             "Play a game once and it appears.\n"
             "- **Only what is missing** narrows the sheet to the NO rows. **Export CSV...** "
             "and **Save Markdown...** write it out; **Save starter map...** appears for a "
             "table the app has no map for."),
            ("Playing",
             "| Key | Does |\n"
             "|---|---|\n"
             "| 1 | Start |\n"
             "| 5 | coin (add coins until the game's screen shows a credit) |\n"
             "| Left and right Shift | flippers |\n"
             "| Enter | the plunger: hold to pull it back, let go to shoot (on Godzilla, the launch button) |\n"
             "| Left Alt | the machine's Action button, which also launches the ball (Visual Pinball's lockbar key) |\n"
             "| 7, 8, 9, 0 | the coin door's buttons: Back, Minus, Plus, Select |\n"
             "| Arrow keys | the same buttons: Left Back, Up Minus, Down Plus, Right Select |\n"
             "| Esc | leave; the game stops with the table |\n\n"
             "The game's own menu (its settings, audits and tests): press 0 or the Right "
             "arrow while the game shows its attract screens. The Up and Down arrows move "
             "through it, Right goes in, Left comes back out. An arrow Visual Pinball "
             "already uses for one of its own keys (a flipper or a nudge) stays Visual "
             "Pinball's; 7, 8, 9 and 0 always work.\n\n"
             "The first time, the game's screen may take the keyboard: click the "
             "playfield once and play on."),
            ("If it does not start",
             "- **Check again** says what is missing.\n"
             "- \"WSL is not installed on this PC\": the emulator runs in WSL. Click "
             "**Install Missing** above the tabs, restart Windows when it asks, then Play.\n"
             "- \"no rig slot free\": a game is already running, on the Emulate tab or "
             "from a table closed without Esc. Stop it on the Emulate tab.\n"
             "- The table loads and nothing happens: `%TEMP%\\padcontroller.log` says what "
             "the controller did, and `%TEMP%\\padvpx-<title>.log` is the game's boot log."),
        ],
    },
}

# PAD-1658: the Video modes tab rides the mode maker's switch
PREVIEW_HELP["modes"]["Video Modes"] = [
    ("What it's for", [
        "A video mode is a short game on the machine's screen, played with the left and right flipper buttons and "
        "Action while the ball is held. This tab holds the pictures it is made of: bring art in, set how each "
        "picture plays, give each phase its background, and see what it all costs on the machine before anything "
        "goes on a card.",
    ]),
    ("Make one from a sentence", [
        "**New video mode**, then **Describe it**: type what happens, like \"a speedboat chases smugglers through a "
        "stormy harbor for 40 seconds, dodging mines\", and click **Plan it**. PAD picks the kind of game (chase, aim "
        "and fire, boss fight, button mash, tug of war, rhythm or dodge), sets its numbers, and says who and what is "
        "in it. Words it has no use for are marked before anything is painted.",
        "Change any line of the plan, then click **Make it**. PAD paints each picture, cuts it out, makes the sounds, "
        "and opens the game in the editor. Press **Play** to try it with the keyboard.",
        "**Stop** ends it early and keeps the game with what is done: the other pictures stay drawn shapes. It all "
        "runs on this PC. The first time, it downloads the models it needs and says how large they are.",
    ]),
    ("Bring art in", [
        "**Bring art in…** reads a picture, a numbered run of PNGs (pick any file of the run), an animated GIF, a "
        "sprite sheet cut by a grid or at its empty gutters, or a few seconds of a video. A video is cut out by a "
        "key color (a green or blue screen) or by its own see-through parts (a WebM or a ProRes 4444 MOV). Each "
        "becomes one picture with its frames.",
        "Pick a picture to set its **frame rate**, whether it **loops** or plays **once**, its **anchor** (the cross: "
        "the point that sits where the thing is placed) and its **hit box** (box or circle: what collides). Drag "
        "both on the frame. **Touch up frame** opens a frame in the pixel editor.",
    ]),
    ("Backgrounds", [
        "Each phase has up to 8 layers behind everything, back to front. **Still** is drawn once, **Tiled** is "
        "repeated across the stage, **Scrolling** is tiled and moving at its own speed in pixels a second (minus "
        "is to the left). Layers at different speeds give depth; the preview plays them as they will move.",
    ]),
    ("What it costs", [
        "**Check the cost** packs the pictures as the machine loads them: every frame trimmed to what it shows, "
        "frames that are the same kept once, all packed into atlases no larger than the machine takes, "
        "premultiplied. It shows the memory they take and the card space the mode needs, against what the "
        "machine you pick allows, and how much each picture costs.",
        "**Pack for the card** writes the packed atlases into the mode's build folder. Over a budget, nothing is "
        "written and it names the pictures to shrink.",
    ]),
]

# PAD-2119: the tab shows on every machine the engine makes video modes for; how the mode gets onto each
PREVIEW_HELP["modes"]["Video Modes"] += [
    ("Getting it onto the machine", [
        "- **Barrels of Fun and The Big Lebowski:** **Make the machine's files…** takes the game's update and makes "
        "the mode's folder. Pick that folder in the Video mode row of the Multi-boot tab, and the multi-boot "
        "update carries the mode.\n"
        "- **A mode of your own on Barrels of Fun, American Pinball or The Big Lebowski:** **New video mode** on "
        "the Modes tab makes a mode that plays one. The game holds the ball while it plays, and Write puts it on with your other modes.\n"
        "- **American Pinball:** **Make the machine's files…** takes the game's code package and makes the same "
        "package with the mode in it.\n"
        "- **Pinball Brothers:** **Make the machine's files…** takes the game's update and makes a small update the "
        "machine installs from a USB stick. On Predator it makes the next FAST update.\n"
        "- **CGC and Stern Spike 1:** Write builds the video mode into the card. A card takes one video mode: the "
        "first in the project, by name. On Spike 1, if the game can't take one, Write says so before it starts.",
    ]),
]

# PAD-1671: finding your way round the editor
PREVIEW_HELP["modes"]["Video Modes"] += [
    ("The editor", [
        "**Edit** opens the editor: the stage in the middle, Layers and Assets on the left, the inspector on the "
        "right, the timeline below. Every change is saved as you make it.",
        "- **Right-click** anything (a thing on the stage, a layer, an asset, a HUD part, a storyboard card, a key or "
        "a wave on the timeline) for what can be done with it. The Menu key or Shift F10 opens the same menu for "
        "whatever is picked.\n"
        "- **Drop files from a folder** onto the stage and each picture becomes a thing right there; onto Assets "
        "and it comes in to use later. A numbered run of pictures comes in as one animation, sounds come in as "
        "sounds, and a video dropped on its own opens **Bring art in** to pick the stretch to use.\n"
        "- **Ctrl K** finds every command by name, and **?** lists every shortcut. **F6** walks the panels, and "
        "in Layers the arrow keys walk the things, so the whole editor works from the keyboard.\n"
        "- **History** (the clock, or Ctrl H) lists every change, newest first: click one to go back to just after "
        "it. **Keep** stores the whole mode as a version, with a name if you give it one, and **Go back** returns "
        "to it; going back is itself one step, so Ctrl Z undoes it. The app also keeps how the mode was each time "
        "you sit down to it.\n"
        "- Nothing is lost if the app is closed or stops in the middle of a change: the mode and its whole undo "
        "history are on disk after every step.",
    ]),
]


def _mod_pack_import():
    """The Mod Pack tab's Import section. Its line about the user's own modes
    is there only while the mode maker is on: a copy without the preview
    code shows nothing of it."""
    from ..core import preview
    modes = ""
    if preview.enabled("modes"):
        modes = (
            "- Your own modes come along on every maker that has a Modes tab. If you already "
            "have a different mode of the same name, PAD asks which one to keep.\n")
    return (
        "**Import** writes only the files this extract has; the pack knows which game "
        "and version it came from.\n\n"
        "- Everything else is skipped and counted. **Details** lists each with why. "
        "For a pack from another card (LE onto Pro), use "
        "[Transfer mods](#transfer-mods).\n"
        "- Staged Defaults, high-score defaults and your image group and scene names "
        "come along, ready for the next Build.\n"
        "- Music modes come along too: the pack holds their files, and Import puts "
        "them in the project's **Music mode files** folder.\n"
        + modes +
        "- Files swapped on the Partitions tab (like SternLogo.png) can't be applied: "
        "Import puts them in the project's **card_files** folder for one right-click "
        "**Replace** there.")


def _play_options_intro():
    """The Play Options tab's opening section. The tab rides the game's modes
    capability, not the mode maker's switch, so it names the Modes tab (and
    its co-op play) only while the mode maker is on: a copy where it is a
    preview again, switched off, shows nothing of it."""
    from ..core import preview
    text = ("Options for how the game itself plays, without making a mode: a handicap for each player, Prolonged "
            "Competition, and inactivity pausing the timers on a game that ignores its own setting. Tick what "
            "you want, then Write the card. (The score feed is on the Network tab.)\n\n"
            "**Insider Connected keeps working.** Nothing here changes a score, so ")
    if not preview.enabled("modes"):
        return [text + "players keep Insider Connected as before: scores, high scores and achievements."]
    return [text + "players keep Insider Connected as before: scores, high scores and achievements. Only a game "
            "that one of your own modes, co-op or teams takes part in stays on the machine."]


def _lamp_colors_help():
    """Play Options' Lamp colors: it names the modes only while the mode maker is on, as the intro does."""
    from ..core import preview
    return [
        "**Lamp colors** changes the colors of the playfield inserts. Pick a color "
        "for each of the game's nine, then Write. The playfield picture shows the result first.\n\n"
        "- A color between two of the game's is blended from your two picks.\n"
        "- An insert that can't show every color stays as it is%s."
        % (", and so do the colors in your own modes" if preview.enabled("modes") else "")]


WATCH_TIP = (
    "While the game runs, a mode made of blocks lights each block as it runs and shows its variables "
    "and timers in the **Now** column. **Pause** freezes the game, **Step** runs to the mode's next "
    "block, and **Resume** carries on. The mode's other views run with the game too.")


BOT_HELP = (
    "**Let a bot play it** plays a mode made of blocks many times in the emulator, faster than normal. It says how "
    "often the mode was finished, the scores it gave and any shot that never counted. "
    "It draws each game on the playfield, with a line from the flipper to each shot."
    " **Balance**, beside its report, tries other values for the mode's own numbers and lists what it would change. Nothing changes until you accept it.")
BOT_SEVERAL = " On a fast Windows PC several games play at once, so the report is ready sooner."


def _jjp_modes_games():
    """The JJP titles that can run custom modes, read off their port reports now."""
    from ..plugins.jjp import custom_modes as CM
    names = [t["name"] for t in CM.titles() if t["can_run"]]
    return ("Every game whose code the app has read and found able to run them: "
            + ", ".join(names) + ". The game is the selected card's: select another card for "
            "another game's modes.") if names else ""


def _own_modes_help(points="", more="", jjp=False):
    """The section on changing the game's own modes (PAD-2494), for every maker whose Modes tab lists them; *points*
    and *more* are what differs on that maker's games."""
    out = ["The game's own modes are listed under yours. Pick one to change it. The change is saved at once, and "
           "**Put back to the game's own** undoes it. Only the things that mode can change are shown.",
           ("**Points** multiplies what the mode scores (0.5 is half), or makes each of its awards one set amount. "
            + points).strip()]
    if jjp:
        out.append("**Time** sets how many seconds the mode runs.")
    out.append("**Shots that don't count** are shots the mode ignores. The game's other modes still get them.")
    if jjp:
        out.append("**Extra shots** lets another switch make one of the mode's shots while the mode runs.")
    if more:
        out.append(more)
    out.append("Each changed mode is a **.stock** file in the mode folder. Try it and Build take them along, with or "
               "without modes of your own.")
    return ("Changing the game's own modes", out)


def _sentence_help(blocks=True, form=False, does="multiballs, words on screen and light shows"):
    """PAD-2630: New mode's box that takes a sentence, on the makers' own Modes tabs."""
    out = ["In **New mode%s**, type what the mode should do and press **Write it**. You get a normal mode, ready to "
           "change by hand." % (" > Blocks" if blocks and not form else "")]
    say = ["- Say what starts it, what scores, how much and for how long: \"%s\". English only."
           % ("a 30 second hurry-up on the left ramp worth 5 million" if blocks
              else "30 seconds, the left ramp scores 5 million")]
    if blocks:
        say.append("- %s can do points, hurry-ups, shots in order, ball saves, extra time, %s, where the game has them."
                   % ("A Blocks mode" if form else "It", does))
    if form:
        say.append("- %s can do points for each shot, points that grow, a number of hits that ends it with a bonus, and "
                   "a ball save where the game has one. It can't do hurry-ups, shots in order or multiballs."
                   % ("A mode made with the form" if blocks else "It"))
    if blocks:
        say.append("- When the mode is ready, its blocks land one at a time and the words behind each one light up. Click "
                   "or press Esc to skip to the finished mode.")
    say += ["- If a part cannot be done, it marks those words, says why and makes nothing. Change the sentence and try again.",
            "- Check the mode before you build it.",
            "- The first time, it downloads the writer (about 4 GB, once). After that it works without the internet, and "
            "your words never leave this PC. It needs 8 GB of memory."]
    return ("A mode from a sentence", out + ["\n".join(say)])


#: PAD-2495: a mode written in the game's own language (webui/modes_code.py)
CODE_MODES_HELP = ("Writing a mode in code", [
    "Where the game can run your own code, **New mode** also offers its language: Python, GDScript, C or C#.\n\n"
    "- It starts as a small working mode. Edit it here, or press **Copy for an AI agent** and paste that to "
    "your agent.\n"
    "- Saving checks the code. Where the game needs it built, saving builds it too.\n"
    "- Its Settings page is still the form: how it starts, its shots, seconds, sounds, lamps and panel.",
])

#: PAD-1350: the Modes tab on a Jersey Jack game (webui/modes_jjp.py) - a different editor
#: from Stern's mode maker, so its own tips
JJP_MODES_HELP = [
    ("What it's for", [
        "Make modes of your own for a Jersey Jack game. A mode runs inside the "
        "game's own code: a switch of the game's or one of its own events starts it, "
        "the game's mode timer "
        "times it, its shots score through the game's scoring, it lights the game's "
        "lamps and draws its panel in the game's fonts. The game's own modes and "
        "multiballs wait while yours runs and can start again when it ends. Yours pauses "
        "for the few that cannot wait. The row **The game's own modes** on the form can make "
        "yours pause, end or carry on instead. The game's own modes can be changed too.",
    ]),
    ("Which games", lambda: _jjp_modes_games()),
    ("Making a mode", [
        "The game is the selected card's (its name shows at the top right). Your modes are on the left; **New mode** "
        "starts one from picks that suit the game. Every switch, lamp, lamp group, "
        "sound and font is picked from the game's own list, so nothing can be "
        "misspelt. A game takes 24 modes.\n\n"
        "- **Started by**: the switch (or switches) that start it; **Hits to start** "
        "how many hits that takes.\n"
        "- **Starts**: what else starts it, from the game's own events: **Starts on a "
        "game event** (a ball starting, the first or last ball, a ball saved, an extra "
        "ball, a multiball ending; the picker lists what the game has), **Starts after a "
        "game mode ends** (one of the game's modes, or any), **Starts at a score** (once "
        "a game for each player), or **Starts on a combo**: switches hit in that order, "
        "each within **Combo seconds** of the last. Any of them, or the start switch, "
        "starts it. **Hits to start** counts these too (2 with a game mode: after that "
        "mode ends twice); **Start count resets every** ball or game says when that count "
        "starts over. **Starts at most once a** ball or game keeps it from starting again "
        "sooner. A mode needs a start switch or one of these.\n"
        "- **Scoring shots**, **Points a shot**, **Seconds**, **Shots to complete** and "
        "**Completion bonus**: how it plays.\n"
        "- **Sounds**, **Lamps** and **Screen**: what it plays, lights and shows. "
        "Leave one empty for the game's default.\n"
        "- **Sounds in other music modes**: a different sound or song in each music mode the game has. A mode keeps "
        "the ones it started with.\n"
        "- **Video when it ends**: a clip after the mode, however it ended. It stops early if another of your modes "
        "starts.\n\n"
        "**Every mode of this game** holds defaults for all of them (the fonts, the "
        "colours, where the panel sits).",
    ]),
    _sentence_help(),
    _own_modes_help(jjp=True),
    ("Hearing the sounds", [
        "Extract the game once (the Extract tab) and point **Hear sounds from** at "
        "that folder: every sound the game's list names and the folder holds gets a "
        "**Hear** button, in the list and beside the picked one.",
    ]),
    ("The check", [
        "Every change is checked the way the build checks it: a name the game does "
        "not have, a number that is not one, a mode with nothing to start it. The "
        "Build button waits until the check finds nothing.",
    ]),
    ("Trying your modes", [
        "**Try it** starts the game in the Emulate tab with your modes in it, from the stock "
        "install ISO picked under Build, without building an ISO or writing a stick. Start a "
        "game there and make a mode's start shots: it runs inside the game as it would on the "
        "machine. The first time for an ISO, the mode runtime is built for it in the app's "
        "Linux first (as administrator); after that Try it starts at once. Changed a mode? "
        "Press Try it again: a running game is stopped and started again with the change. The "
        "Emulate tab's own Start button plays your open project: every change a Write would "
        "put in, your modes too. The purple "
        "key is needed, as for any JJP game in the emulator.",
        WATCH_TIP,
        BOT_HELP,
    ]),
    ("Putting it on the machine", [
        "**Write to USB stick** is the everyday way: it writes a hotfix folder to a "
        "FAT32 USB stick, and the game's own USB update screen installs your modes "
        "from it with no reinstall; scores, audits and settings are kept. At the "
        "machine: service menu, Software Update > USB Update, stick in; hold the left "
        "flipper button and press Plus, Minus, Plus, Minus; ENTER, ENTER; the game "
        "reboots with the modes. The card shows these steps. The same card writes a "
        "stick that turns the modes off, back on, or takes them out.",
        "The first stick for a game builds the mode runtime from its stock install "
        "ISO (pick it under Build) in the app's Linux as administrator. The first time, "
        "that ISO's game is unpacked too, which takes a few minutes, or longer if the ISO "
        "is on a slow drive. After that every stick for that ISO is written in seconds.",
        "A stick that already carries another hot fix is never written over.",
        "**Build** writes the game's stock install ISO again with your modes in it "
        "(it runs in the app's Linux as administrator, a few minutes). Install that "
        "ISO the way the stock one installs. To turn the modes off on the machine "
        "without reinstalling, create the file /jjpe/perm/padmodes.off; delete it to "
        "turn them back on.",
    ]),
]


#: PAD-2367: said on the Modes help of every maker whose modes run beside the game's own
MODES_MORE_HELP = ("Screen, multiballs and challenge games", [
    "**Its shot** can open a list instead of starting the mode. Give two or more modes the same start shot and pick "
    "**Opens a list to pick a mode from** on each. The flippers move through the list, and Start or the Action button "
    "picks. With no pick in 10 seconds, the highlighted mode starts.",
    "**Ends on** says what ends a mode. **Its clock only** lets it run on into the same player's next ball. It can also "
    "end when something happens in the game, such as a ball saved.",
    "**Light the shots that score** lights the lamps at the mode's scoring shots while it runs, in a color and pattern "
    "you pick.",
    "**The text panel** and its title, total and time can each have a place of their own on the screen.",
    "**Multiball mode ends at** says whether a mode with its own multiball ends when one ball is left, or plays on "
    "until the last ball drains. A ball the mode adds is launched for the player unless you turn that off.",
    "**A wizard mode** starts once the player has played the game modes you name. A picture board can show which "
    "ones are done.",
    "**Sounds in other music modes** gives a mode a different sound or song in each music mode the game has. A mode "
    "keeps the ones it started with.",
    "**Video when it ends** plays a clip after the mode, however it ended. It stops early if another of your modes "
    "starts, and the game's own bonus or tilt screen can cover it.",
    "**A challenge game** is a mode the player picks before a game: hold both flippers for 1.5 seconds while the "
    "game waits for a player. It can end the game when it ends.",
    "**A high score table** keeps the best scores of one mode, with the players' initials, after the power goes off "
    "too. It shows while the game waits for a player. Each player's best run in a game counts, but a practice game "
    "does not. For a mode the player picks before a game, only those games count. Set the number of places to 0 for "
    "no table.",
    "The form shows only what the selected game can do.",
])


def _spooky_modes_games():
    """The Spooky titles custom modes run on, read off their port reports now."""
    from ..plugins.spooky import custom_modes as SM
    names = [t["name"] for t in SM.titles() if t["can_run"]]
    return ("The games whose update the app has read and run the modes in: " + ", ".join(names)
            + ". The game is the selected update's: select another update for another game's "
            "modes.") if names else ""


def _pb_modes_games():
    """The Pinball Brothers games and versions custom modes run on, read off their port reports now."""
    from ..plugins.pb import custom_modes as PM
    names = [t["name"] for t in PM.titles()]
    return ("Custom modes run on these games and versions: " + ", ".join(names) + ". The game is the selected "
            "update's. Select another update to make modes for another game.") if names else ""


#: PAD-2032: the Modes tab on a Pinball Brothers game (webui/modes_pb.py) - the Spooky page's form
PB_MODES_HELP = [
    ("What it's for", [
        "Make modes of your own for a Pinball Brothers game. A mode runs inside the game. The game's own "
        "switches start it, and its shots score through the game's own scoring. The game's own sounds, lamps "
        "and coils go with it. A panel over the game's screen shows its title, its total and its time left. "
        "The game's own modes and multiballs wait while yours runs and can start again when it ends. "
        "The row **The game's own modes** on the form changes that. "
        "The game's own modes can be changed too.",
    ]),
    ("Which games", lambda: _pb_modes_games()),
    ("Making a mode", [
        "Your modes are on the left. **New mode** starts one. Every switch, sound, lamp and coil is picked from "
        "the game's own list, so nothing can be misspelt.",
        "**Started by** and **Hits to start** say what starts it. **Scoring shots** and **Points a shot** say "
        "what it scores. **Seconds** is how long it runs (0: until the ball ends). **Shots to complete** and "
        "**Completion bonus** end it early with a bonus. A mode also ends when the ball ends or the game tilts.",
        "**Starts** can begin a mode when a ball starts, on the first ball, or on the ball's first playfield "
        "switch. It can also start at a score, or on switches hit in order, and run at most once a ball or a "
        "game. **Lamps** flash while the mode runs and go back after. A **Coil** fires at the start, on each "
        "shot, or when the mode is completed.",
        "**Check** runs after every change and lists anything the game would not take.",
    ]),
    _sentence_help(),
    _own_modes_help(points="The player gets that number: the game does not multiply it again. Awards come out in whole tens."),
    MODES_MORE_HELP,
    ("Trying and building", [
        "**Try it** starts the stock update in the Emulate PB tab with your modes in it. Start a game there and "
        "make a mode's start shots.",
        WATCH_TIP,
        BOT_HELP + BOT_SEVERAL,
        "**Build** writes a small update with your modes. On Alien, ABBA and Queen, copy it to the top folder "
        "of a USB stick and power the machine up with the stick in. On Predator, put it on the update stick "
        "beside the stock update it follows. The modes play only in the game program of the stock update you "
        "picked. A video mode made for the same game can go on too: both play.",
    ]),
]


def _proc_modes_games(key):
    """PAD-2155: the American Pinball / Dutch Pinball games and versions custom modes run on, from their port reports."""
    from ..plugins import proc_modes as P
    names = [t["name"] for t in P.maker(key).titles() if t["can_run"]]
    return ("Custom modes run on these games and versions: " + ", ".join(names) + ". The game is the selected "
            "update's. Select another update to make modes for another game.") if names else ""


def _proc_modes_help(key):
    """PAD-2155: the Modes tab on an American Pinball or Dutch Pinball game (webui/modes_proc.py)."""
    from ..plugins import proc_modes as P
    name = P.MAKERS[key]["name"]
    install = ("**Build** writes the stock game-code file again with your modes in it, under the same name. "
               "Install it the way a stock game-code update installs: on a USB stick in the machine."
               if key == "ap" else
               "**The Big Lebowski:** **Build** makes a folder of your modes. On the Multi-boot tab, choose it in the "
               "Custom modes row and write the card: the game plays your modes from its next start.\n\n"
               "**Alice's Adventures in Wonderland:** build an update on the Write tab. It holds your modes, the score feed's "
               "settings and the files you changed. Put it on a USB stick, plug the stick into the machine and switch the machine on. When the "
               "update is done, switch it off and on once more.")
    return [
        ("What it's for", [
            "Make modes of your own for a %s game. A mode runs inside the game. The game's own switches start "
            "it, and its shots score through the game's own scoring. The game's own sounds announce it. A panel "
            "%sshows its title, its total and its time left over the game's screen. " % (
                name, "in the game's fonts " if key == "ap" else "") + (
                "The game's own modes and multiballs wait while yours runs and can start again when it ends. "
                "The row **The game's own modes** on the form changes that. "
                "The game's own modes can be changed too." if key == "ap" else
                "On The Big Lebowski, the game's own modes and multiballs wait while yours runs and can start again "
                "when it ends. The row **The game's own modes** on the form changes that. The Big Lebowski's own "
                "modes can be changed too. On Alice's Adventures in Wonderland, the game's own modes go on as they "
                "were."),
        ]),
        ("Which games", lambda: _proc_modes_games(key)),
        ("Making a mode", [
            "Your modes are on the left. **New mode** starts one. Every switch, sound, lamp and font is picked "
            "from the game's own list, so nothing can be misspelt.",
            "**Started by** and **Hits to start** say what starts it. **Scoring shots** and **Points a shot** say "
            "what it scores. **Seconds** is how long it runs (0: until the ball ends). **Shots to complete** and "
            "**Completion bonus** end it early with a bonus. A mode also ends when the ball ends or the game "
            "tilts.",
            "**Coils** fires the game's own coils, only those a mode can fire safely. Holding a magnet or the "
            "shaker on is off until **Coil holds on this title** in Every mode of this game is on.",
            "On games whose screen the game draws itself (Hot Wheels, Galactic Tank Force, Barry-O's BBQ) there "
            "is no panel: the mode plays and scores without one.",
            "**Check** runs after every change and lists anything the game would not take.",
        ]),
        _sentence_help(form=key == "dp"),
        _own_modes_help(),
        ("Difficulty and handicap", [
            "A `difficulty =` line in the folder's **title.cfg** makes every mode's time longer or shorter. The "
            "levels are very_easy, easy, medium, hard and extra_hard. Medium keeps the times as written.",
            "A `handicap = on` line gives each player their own time: -3 is the least and +3 the most.",
            "With either line, the operator can change them at the machine. Hold both flipper buttons for five "
            "seconds while the game is in attract. Left moves to the next setting, right changes it, and both "
            "together save and close. The choice is kept from then on.",
        ]),
        MODES_MORE_HELP,
        ("Trying and installing", [
            "**Try it** starts the stock update in the Emulate tab with your modes in it, without building "
            "anything. Start a game there and make a mode's start shots.",
            install,
            "To take the modes out, install the stock update again." + (
                "" if key == "ap" else " On Alice's Adventures in Wonderland, remove them on the Modes tab and install "
                "a new update from the Write tab."),
        ]),
    ]


def _bof_modes_games():
    """The Barrels of Fun games and versions custom modes run on, read off their port reports now."""
    from ..plugins.bof import custom_modes as BM
    names = [t["name"] for t in BM.titles()]
    return ("Custom modes run on these games and versions: " + ", ".join(names) + ". The game is the selected "
            ".fun's. Select another .fun to make modes for another game.") if names else ""


#: PAD-2156: the Modes tab on a Barrels of Fun game (webui/modes_bof.py) - the Spooky page's form
BOF_MODES_HELP = [
    ("What it's for", [
        "Make modes of your own for a Barrels of Fun game. A mode runs inside the game. The game's own "
        "switches start it, and its shots score through the game's own scoring. The game's own callouts, lamps "
        "and coils go with it. A panel over the game's screen shows its title, its total and its time left. "
        "The game's own modes and multiballs wait while yours runs and can start again when it ends. "
        "The row **The game's own modes** on the form changes that. "
        "The game's own modes can be changed too. On Bon Jovi, they go on as they were.",
    ]),
    ("Which games", lambda: _bof_modes_games()),
    ("Making a mode", [
        "Your modes are on the left. **New mode** starts one, made with blocks or with the form. Every switch, "
        "sound, lamp and coil is picked from the game's own list, so nothing can be misspelt.",
        "**Started by** and **Hits to start** say what starts it. **Scoring shots** and **Points a shot** say "
        "what it scores. **Seconds** is how long it runs (0: until the ball ends). **Shots to complete** and "
        "**Completion bonus** end it early with a bonus. A mode also ends when the ball ends or the game tilts.",
        "The game rounds its awards to 10 points, and its playfield multiplier counts for a mode's points as "
        "for its own awards.",
        "**Starts in place of the game's mode** runs your mode when the game would start one of its own, "
        "instead of it.",
        "**Coils** fires the game's own coils: no flippers, trough or plunger. Holding a magnet, post, peg or "
        "diverter on is off until **Coil holds on this title** in Every mode of this game is on.",
        "**Check** runs after every change and lists anything the game would not take.",
    ]),
    _sentence_help(),
    _own_modes_help(points="The game's own multipliers still apply."),
    MODES_MORE_HELP,
    ("Trying and installing", [
        "**Try it** starts the game in the Emulate BoF tab with your modes in it. Start a game there and make "
        "a mode's start shots.",
        WATCH_TIP,
        BOT_HELP + BOT_SEVERAL,
        "On Dune and Winchester, the Write tab puts your modes into the update it builds. Install that update "
        "from a USB stick, like any other. To take the modes out again, install the stock update.",
        "On Labyrinth, **Build** writes a folder with the mode runtime and your modes. Pick that folder as "
        "**Custom modes** on the Multi-boot tab and write the card: the game plays them from its next start.",
        "On Bon Jovi, your modes play in the emulator only. Its updates are signed by Barrels of Fun, so PAD "
        "can't build one with your modes in it.",
    ]),
]


#: PAD-1417: the Modes tab on a Spooky game (webui/modes_spooky.py) - the JJP editor's form
SPOOKY_MODES_HELP = [
    ("What it's for", [
        "Make modes of your own for a Spooky game. A mode runs inside the game: the "
        "game's own switches start it, its shots score through the game's own scoring, "
        "the game's own callouts announce it, and a panel in the game's fonts shows its "
        "title, its total and its time left over the game's screen. "
        "The game's own modes and multiballs wait while yours runs and can start again when it ends. "
        "The row **The game's own modes** on the form changes that. "
        "The game's own modes can be changed too.",
    ]),
    ("Which games", lambda: _spooky_modes_games()),
    ("Making a mode", [
        "The game is the selected update's (its name shows at the top right). Your modes are "
        "on the left; **New mode** starts one. Every switch, sound and font is picked from "
        "the game's own list, so nothing can be misspelt. **Started by** and **Hits to start** "
        "say what starts it; **Scoring shots** and **Points a shot** what it scores; "
        "**Seconds** how long it runs (0: until the ball ends); **Shots to complete** and "
        "**Completion bonus** when it is done early. A mode ends when its time runs out, "
        "when it is completed, and when the ball ends.",
        "Each game rounds its awards: Scooby-Doo to 100 points, Looney Tunes to 10, so the "
        "check asks for points that are a multiple of that. The other games score what a mode "
        "says (Texas Chainsaw Massacre doubles it while its 2X playfield runs, as it does its "
        "own awards). On Looney Tunes the game's playfield multiplier counts for a mode's "
        "points, as for its own awards.",
        "**Check** runs after every change and lists anything the game would not take.",
    ]),
    _sentence_help(),
    _own_modes_help(points="The game's own multipliers still apply. Domino's pays a fixed number as it is.",
                    more="Domino's, Rob Zombie and Jetsons can change the points only."),
    ("Starts, lamps, balls, coils and your own files", [
        "**Starts** begins a mode on a game event (a ball starting, the first or last ball, the "
        "ball's first playfield switch, a ball save, an extra ball, a multiball ending), after one "
        "of the game's own modes ends, at a score, or on switches hit in order; it can also run "
        "at most once a ball or a game.",
        "**A challenge of its own (hold Start)** (Halloween and Ultraman) keeps a mode out of the "
        "normal game. It becomes one more choice of the game's **START BUTTON HOLD** setting "
        "(Feature Settings in the service menu). With it chosen and free play on, holding Start "
        "for 3 seconds at the attract screen plays a one-ball game of just that mode: the game's "
        "own rules, skill shot and wizard stay out of it. Make several and pick one there.",
        "**Lamps** lights the game's own lamps in your colour while the mode runs, flashing if "
        "you like, and hands them back after. The game's ball-save light still shows its save.",
        "**Balls** adds balls: a multiball of up to 6 balls with its own ball save (it ends when "
        "one ball is left), a ball on a switch, or a ball save when the mode starts.",
        "**Coils** fires the game's own coils (only those a mode can fire safely: no flippers, "
        "trough or scoops). Holding a magnet, post, diverter or the shaker on is off until "
        "**Coil holds on this title** in Every mode of this game is on.",
        "Sounds, music, a picture and a video of your own go in this game's mode folder (Open "
        "the mode folder). Sounds and music: .ogg or .wav (.wav only on Looney Tunes). "
        "Pictures: .png or .jpg. Video: .webm (VP8) on Scooby-Doo, Beetlejuice, Texas Chainsaw "
        "Massacre, Evil Dead, Halloween and Ultraman, .ogv (Theora) on Looney Tunes, .mp4 "
        "(H.264) on Rick and Morty. Alice Cooper's screen shows only the game's own pictures "
        "and videos. The game's music goes quiet while your music plays.",
        "On the DMD games (Jetsons, Domino's and Rob Zombie) a mode starts on every game event "
        "above, at a score or on switches in order, but not after one of the game's modes (they "
        "have none a mode can watch). Lamps go by the number the game's lamp test shows "
        "(lamp_0 to lamp_63); these lamps have one colour, so your colour sets how bright. Balls "
        "come from the game's own trough: Jetsons has 2, Domino's 3. Coils: the knocker and "
        "shaker on Jetsons; the knocker, shaker, magnet and stop post on Domino's; none on Rob "
        "Zombie, whose coil test numbers its coils without saying what they are. Sounds are the "
        "game's own from its card, with no files of your own.",
    ]),
    MODES_MORE_HELP,
    ("Trying and installing", [
        "**Try it** starts the game in the Emulate tab with your modes in it, from the stock "
        "update, without building anything. Start a game there and make a mode's start shots.",
        WATCH_TIP,
        BOT_HELP + BOT_SEVERAL,
        "**Build** writes the stock update again with your modes in it, under the same name "
        "(the machine reads an update by its name). Install it as you would a stock update. "
        "Scooby-Doo restarts once by itself on its first start after the update, to take up the "
        "modes; Looney Tunes has them from the next power-up, and the other games from their "
        "first start. Beetlejuice asks before it installs an update the app built, as it does "
        "for any update the Write tab makes for it. The Write tab carries your modes too, with "
        "any pictures or sounds you changed.",
        "To take the modes out, install the stock update again.",
    ]),
]


def _s1_modes_games():
    """The Spike 1 games and versions custom modes run on, read off their port reports now."""
    from ..plugins import padrules_modes as RM
    names = [t["name"] for t in RM.maker("s1m").titles() if t["can_run"]]
    return ("Custom modes run on these games and versions: " + ", ".join(names) + ". The game is the selected "
            "card's. Select another card to make modes for another game.") if names else ""


#: PAD-2162: the Modes tab on a Stern Spike 1 game (webui/modes_proc.py) - the Spooky page's form
S1_MODES_HELP = [
    ("What it's for", [
        "Make modes of your own for a Stern Spike 1 game. A mode runs inside the game. The game's own "
        "switches start it, and its shots score through the game's own scoring. It can light the game's own "
        "lamps and fire its coils. The game's own modes go on as they were.",
    ]),
    ("Which games", lambda: _s1_modes_games()),
    ("Making a mode", [
        "Your modes are on the left. **New mode** starts one with the form. Every switch, sound, lamp and "
        "coil is picked from the game's own list, so nothing can be misspelt.",
        "**Started by** and **Hits to start** say what starts it. **Scoring shots** and **Points a shot** say "
        "what it scores. **Seconds** is how long it runs (0: until the ball ends). **Shots to complete** and "
        "**Completion bonus** end it early with a bonus. A mode also ends when the ball ends or the game tilts.",
        "The form shows only what this game can do. A setting the game's program has no place for is left "
        "out, and **Check** says why when a mode asks for it.",
        "**Check** runs after every change and lists anything the game would not take.",
    ]),
    _sentence_help(blocks=False),
    ("Trying and installing", [
        "**Try it** starts the card in the Emulate Spike 1 tab with your modes in it. Start a game there and "
        "make a mode's start shots.",
        "**Build** writes a copy of the card with your modes in its game program. Write it to the machine's "
        "SD card as you write any card. The Write tab also puts your modes on the card it writes. To take "
        "them out, write the stock card again.",
    ]),
]


#: PAD-2162: the Modes tab on a Chicago Gaming remake (webui/modes_proc.py)
CGC_MODES_HELP = [
    ("What it's for", [
        "Make modes of your own for a Chicago Gaming remake. A mode runs inside the game program. The game's "
        "own switches start it, and its shots add points to the game's own score. It can light lamps and fire "
        "some coils. The game's own modes go on as they were.",
    ]),
    ("Which games", [
        "Medieval Madness, Attack From Mars, Monster Bash, Cactus Canyon 1.1.3 and 1.1.7, and Pulp Fiction "
        "1.0.2 and 1.0.4. Other versions of the last two can't take modes. The game is the one in the selected "
        "project.",
    ]),
    ("Making a mode", [
        "Your modes are on the left. **New mode** starts one with the form. Switches and coils are picked from "
        "the game's own list.",
        "Lamps are picked by number, from Lamp 11 to Lamp 88, because the game names none. Cactus Canyon "
        "and Pulp Fiction do name their lamps, so there you pick them by name. Sounds are the game's own, picked by number.",
        "**Started by** and **Hits to start** say what starts it. **Scoring shots** and **Points a shot** say "
        "what it scores. **Seconds** is how long it runs (0: until the ball ends).",
        "A panel on the display is not on these games. Ball save works on Pulp Fiction only. A mode that starts "
        "by itself with the ball works on Cactus Canyon and Pulp Fiction. The form leaves out what the game can't do, and **Check** says so if a "
        "mode asks for it.",
        "**Check** runs after every change and lists anything the game would not take.",
    ]),
    _sentence_help(blocks=False),
    ("Trying them", [
        "**Try it** starts the game in the Emulate tab with your modes in it, without writing a card. Pick "
        "the game's image (.img) on the Emulate tab first. Then start a game there and make a mode's start "
        "shots.",
    ]),
    ("Putting them on the card", [
        "**Put in the project** adds your modes to the project folder. The Write tab does the same when it "
        "writes the card, so you can go straight there.",
        "To take the modes out, delete them and write the card again.",
    ]),
]


#: PAD-2384, PAD-2516: the Modes tab on Pedretti's two games (webui/modes_proc.py)
PEDRETTI_MODES_HELP = [
    ("What it's for", [
        "Make modes of your own for Tales of the Arabian Nights or Funhouse 2.0. A mode runs inside the game program. The game's "
        "own switches start it, and its shots add points to the game's own score. It can light lamps and fire "
        "some coils. The game's own modes go on as they were.",
    ]),
    ("Which games", [
        "Tales of the Arabian Nights Remake, version 0.992.",
        "Funhouse 2.0, versions 1.0 and 1.0.10. The modes run in the 2.0 game, not in the classic one.",
        "Other versions can't take modes.",
    ]),
    ("Making a mode", [
        "Your modes are on the left. **New mode** starts one with the form. Switches, lamps and coils are picked "
        "by name. Sounds are the game's own, picked from a list.",
        "**Started by** and **Hits to start** say what starts it. **Scoring shots** and **Points a shot** say "
        "what it scores. **Seconds** is how long it runs (0: until the ball ends).",
        "On Tales of the Arabian Nights a mode's sound doesn't play while the game plays a more important one.",
        "On Funhouse 2.0 the mode's title shows on the game's screen when it starts, with its seconds, and again "
        "when it ends, with its total. A mode can also save the ball.",
        "Tales of the Arabian Nights has no ball save and no panel on the display. The form leaves them out, and "
        "**Check** says so if a mode asks for one.",
        "**Check** runs after every change and lists anything the game would not take.",
    ]),
    _sentence_help(blocks=False),
    ("Putting them on the machine", [
        "The Write tab puts your modes into the update it builds. Install that update from a USB drive.",
        "**Try it** runs Tales of the Arabian Nights in the emulator. The emulator can't run Funhouse 2.0.",
        "To take the modes out, delete them and write the update again, or install the official update.",
    ]),
]


def sections_for(tab_name, mfr=None):
    """The (title, body) sections the "?" window shows for *tab_name*: the
    tab's own, plus those of every preview feature switched on in this run
    (:data:`PREVIEW_HELP`).  The Modes tab on a JJP game (*mfr* with
    ``jjp_modes``) is the JJP editor, with tips of its own.  Never raises."""
    caps = getattr(mfr, "capabilities", None)
    if tab_name == "Modes" and getattr(caps, "jjp_modes", False) and not getattr(caps, "modes", False):
        return _render_sections(JJP_MODES_HELP)
    if tab_name == "Modes" and getattr(caps, "spooky_modes", False) and not getattr(caps, "modes", False):
        return _render_sections(SPOOKY_MODES_HELP + [CODE_MODES_HELP])
    if tab_name == "Modes" and getattr(caps, "pb_modes", False) and not getattr(caps, "modes", False):
        return _render_sections(PB_MODES_HELP + [CODE_MODES_HELP])
    for key in ("ap", "dp"):                            # PAD-2155
        if tab_name == "Modes" and getattr(caps, key + "_modes", False) and not getattr(caps, "modes", False):
            return _render_sections(_proc_modes_help(key) + [CODE_MODES_HELP])
    if tab_name == "Modes" and getattr(caps, "bof_modes", False) and not getattr(caps, "modes", False):
        return _render_sections(BOF_MODES_HELP + [CODE_MODES_HELP])
    if tab_name == "Modes" and getattr(caps, "spike1_modes", False) and not getattr(caps, "modes", False):
        return _render_sections(S1_MODES_HELP)           # PAD-2162
    if tab_name == "Modes" and getattr(caps, "cgc_modes", False) and not getattr(caps, "modes", False):
        return _render_sections(CGC_MODES_HELP)          # PAD-2162
    if tab_name == "Modes" and getattr(caps, "pedretti_modes", False) and not getattr(caps, "modes", False):
        return _render_sections(PEDRETTI_MODES_HELP)     # PAD-2384
    out = list(HELP_CONTENT.get(tab_name) or [])
    try:
        from ..core import preview
        for feature, tabs in PREVIEW_HELP.items():
            if preview.enabled(feature):
                out += list(tabs.get(tab_name) or [])
    except Exception:                                   # noqa: BLE001
        pass
    return _render_sections(out)


def _render_sections(out):
    # a body that is a function is read now, at render time (a tip that lists
    # what the app has at the moment); one that fails is left out, not a crash
    sections = []
    for title, body in out:
        if callable(body):
            try:
                body = body()
            except Exception:                           # noqa: BLE001
                body = ""
        if body:
            sections.append((title, body))
    return sections

# Appended to every tab's sections — app-wide behaviours users ask about.
GENERAL_CONTENT = [
    ("The ⚙ settings menu",
     "The gear at the top right holds the app-wide controls. Every choice and "
     "on/off switch is in a submenu (▸):\n\n"
     "- **Appearance** (dark, light or the system's), **Language** and **Zoom**\n"
     "- **Screensaver after 10 minutes** (under Appearance, off by default), and "
     "**Play mini-game** at the bottom of the menu\n"
     "- **Updates**: Check for updates now, and check automatically at startup "
     "only, hourly, every 6 hours or daily\n"
     "- **Save automatically**: every 1, 5 (the default), 15 or 30 minutes, or never. "
     "Changes to files are saved the moment you make them; this saves the rest of "
     "the project (the Multi-boot list, the Emulate card, the Extract options, the "
     "Write file name), which otherwise waits until PAD closes\n"
     "- **Logs**: the log history, this project's log, and whether the log "
     "shows previous sessions\n"
     "- **AI agents**: let an AI agent on this PC use PAD for you. **Connect an agent…** sets it up step by "
     "step. What an agent changes is shown on its tab, and a click on its line in the chat goes back there\n"
     "- disk-space management, and clearing the downloaded voice models\n"
     "- the prerequisite tools: status, re-check, install\n"
     "- **View disclaimer…**, the first-launch disclaimer again"),
    ("Prerequisites",
     "Each manufacturer needs a few tools. While any is being checked or missing, "
     "a strip under the title lists them:\n\n"
     "| Mark | Means |\n"
     "|---|---|\n"
     "| [?] | still checking |\n"
     "| [✗] | missing: **Install Missing** sets it up |\n"
     "| [✓] | ready |\n\n"
     "Once all are ready the strip hides; the ⚙ menu keeps the status and its "
     "**Install / repair prerequisites…** entry. All green means every check passed."),
    ("Reset… (start a project over)",
     "**Reset…** at the bottom of the project menu (the project name at the top) puts parts of the project back the way "
     "they were extracted. Tick what goes, or **Everything**:\n\n"
     "- **Scenes edits**: every scene as shipped, and the score panel's colors\n"
     "- **Color profiles**: the project's and every file's or line's own, switches off\n"
     "- **Replaced images**, **Replaced videos**, **Replaced sounds**: the picks and "
     "the files they changed\n"
     "- **Text edits** and the text colors picked on Text\n"
     "- **Fonts**: every letter back from the game's own font pictures\n"
     "- **Modes**: every mode made in the project (its folder under modes) and every "
     "change to the game's own modes\n\n"
     "You can take a Reset back: PAD keeps the project as it was first, and **Project ▾ > Change history…** goes back "
     "to it. Reset works on the whole project only: one scene goes back "
     "with **Revert** on the Scenes tab. Your own files picked from elsewhere stay "
     "where they are; nothing on a card changes until the next Write."),
    ("Recent paths",
     "Every file or folder box remembers recent paths per manufacturer: open its "
     "dropdown to reuse one."),
    ("Change history",
     "Every pick (and the file it replaced), text edit, staged default, build and "
     "revert is logged with date and time in **.history.log** at the top of the "
     "project folder. So a slot that says \"changed on disk\" still shows, months "
     "later, what it was changed with. Open it from **Project ▾ > Change history…**; "
     "it is plain text."),
    ("Go back to an earlier day",
     "PAD keeps how the project was as you work. **Project ▾ > Change history…** lists those states, newest first, "
     "with what changed at each and which ones you built a card from.\n\n"
     "**Drag along the timeline** at the top to look through them. It shows what changed at each state and what "
     "going back there would change. Dragging changes nothing by itself. A taller bar is a bigger change, its colors "
     "are the kinds of change, and a flag marks a card you built. The arrow keys go one state at a time, "
     "**Page Up** and **Page Down** one day.\n\n"
     "**Go back to this point** puts the whole project back the way it was then: sounds, videos, images, text, "
     "fonts, scenes, colors, modes and settings. PAD first tells you what that changes. How the project is now is "
     "kept too, so you can return to it from the same list.\n\n"
     "A state is kept when you open the project, a few minutes after a change, when PAD closes, and before a "
     "Write, an Extract, a Reset, a Revert all or an import.\n\n"
     "- **Your own files**: a file you picked from elsewhere is never changed. If it has changed or moved since, PAD "
     "puts its own copy in the project's **Restored files** folder and uses that.\n"
     "- **Modes outside the project**: on most makers other than Stern, a game's modes are shared by all your projects "
     "of that game, so they go back in those projects too.\n"
     "- **What stays**: the cards you built, and the history itself.\n"
     "- **Another card**: a state from before you extracted a different card into the folder can't be picked.\n\n"
     "The copies take at most 5 GB of the project folder. Change that at the top of the list, or pick **Off** to "
     "delete them and keep no more. The oldest states go first when the limit is reached. They are not in "
     "a project you send to someone or save under another name."),
    ("Make a video of your retheme",
     "**Retheme map > Share reel…** makes a video of about a minute to post: your "
     "clips beside the originals, up to five new callouts, your music, and a count "
     "of what you replaced.\n\n"
     "**Choose clips** fills a strip of film with what the video will show. Drag a clip "
     "off the strip, or select it and press Delete, to leave it out. **Put back** brings "
     "back every clip you left out. **Make video…** then draws what is on the strip.\n\n"
     "Nothing you did not replace is shown as yours. The game's own music is never "
     "used.\n\n"
     "A project from a custom Stern Spike 2 card has no original clips in it. Pick the "
     "game's official card image in **Original clips from** and they are read from "
     "there. For other games, extract the official version into a folder next to "
     "your project and the reel finds it. A clip with no known original plays alone."),
    ("Print the apron cards",
     "**Project menu > Apron cards…** makes the two printed cards beside the flippers.\n\n"
     "- **Left card**: the rules. Your custom modes are filled in, each with how to start it. Add lines of your own, "
     "and untick a mode to leave it off.\n"
     "- **Right card**: free play or your price, and the scores to beat. **Fill in starting scores** reads the "
     "scores the game starts with.\n"
     "- **Background**: a picture from the project, a file, one from **Make a picture…**, or a plain color.\n"
     "- **Card size**: filled in for Stern, Williams and Bally, Data East, Sega and Capcom. For other makers, measure "
     "a card from your machine and type its size.\n\n"
     "Text that does not fit is made smaller. If it still does not fit, the window names what was left out.\n\n"
     "**Save as PDF…** puts both cards on one sheet with cut marks. Print it at 100% (actual size), then measure the "
     "ruler on the sheet: it should be 50 mm. The cards are saved with the project and go into its mod pack."),
    ("Make a translite",
     "**Project menu > Translite…** makes the art for the backbox glass and saves it as a PDF for a print shop.\n\n"
     "- **Glass size**: filled in for Stern, Jersey Jack, and Williams and Bally WPC. Data East and Sega games came "
     "with different sizes, so pick yours from the list. For other makers, measure the glass and type its size. "
     "Measure your own glass before you pay for a print.\n"
     "- **Screen opening**: on by default for Jersey Jack, whose screen shows through the glass. Nothing is printed "
     "there, and the title and logo keep clear of it. The size comes from a photo of The Hobbit's backglass, so "
     "measure yours and type it.\n"
     "- **Picture**: one from the project, a file, or one from **Make a picture…**. The window warns when it is under "
     "150 dots per inch, too small to print sharp. **Sharpen the picture** makes it 4 times as wide and high.\n"
     "- **Logo**: a picture with a see-through background works best.\n"
     "- **Title**: your own words, in any font on this PC.\n"
     "- **Cut marks and bleed**: on by default. The picture then goes 1/4 in past the cut line, so no white edge "
     "shows. Untick it for a page that is exactly the size of the glass.\n\n"
     "Ask the print shop to print it at 100% (actual size) on backlit film. The translite is saved with the project "
     "and goes into its mod pack."),
    ("Compare two projects",
     "**Project ▾ > Compare projects…** shows how the open project differs from another project of the same game: "
     "pictures, scenes, themes, text, videos, sounds, music modes, options and modes.\n\n"
     "1. Pick the **Project To Compare (B)**. The open project is **(A)**.\n"
     "2. Pick a **Reference For (A)** if you have one: an untouched extraction of "
     "the original game, in the same version as the project. PAD can then say who "
     "made each change: A, B, both, or the game's maker.\n"
     "3. Pick a **Reference For (B)** too if the two projects are not the same "
     "version.\n"
     "4. Tick what to compare and press **Compare**.\n\n"
     "**Wipe** lays Project A over Project B. Drag the line to compare them. Two videos play together, and you hear "
     "Project B. For two sounds, **Hear** picks which one plays, and you can switch while it plays. **Side by side** "
     "shows the two next to each other.\n\n"
     "**Save report…** saves the list as a web page with the pictures in it. "
     "Comparing changes nothing in either project.\n\n"
     "To bring changes from **(B)** into **(A)**, tick the rows you want and press "
     "**Merge into (A)…**. A scene brings the pictures and animation frames it "
     "draws, and its lines' colors and words. If (B) has themes that show the scene in "
     "their own way, PAD asks which of your themes each one goes into. The letters of a font are a row of their own under "
     "Pictures.\n\n"
     "**Save pack…** saves the ticked rows in one file, to merge into another project later or on another PC. "
     "**Open pack…** uses that file in place of Project B. Compare, tick and merge as usual. A pack holds only the "
     "files its rows need, and no folder names from your PC.\n\n"
     "**Themes** lists what each theme of (B) shows in its own way: scenes, fonts, video look, videos and music mode. "
     "It is compared with your theme of the same name, or with theme 1 if you have none. Tick what you want and PAD asks "
     "which theme it goes into, or makes a new one.\n\n"
     "A merge copies videos and sounds into (A), in the folder "
     "**Merged files**, and picks them on its tabs.\n\n"
     "**Service menu** lists the layout and every option. An option, a layout or a mode takes the place of the one (A) "
     "has. The two are not mixed. Server addresses, passwords and PINs are never compared or copied.\n\n"
     "A picture, video or sound that is the same in both projects is still listed when its own ticks differ, such as "
     "Loop or Keep original size. A tick for every video or sound is listed too, but not merged. Change it on its tab.\n\n"
     "If the two projects are not the same game version, PAD pairs their sounds and videos first. What has no sure "
     "partner is counted, not listed.\n\n"
     "If (A) already has changes of its own, PAD makes a backup of them first. "
     "**Undo merge** takes the merge back until you close PAD, and (B) is never changed. To go the other way, open project (B) and compare "
     "again."),
    ("Moved to another PC?",
     "A project records WHERE each replacement came from, not a copy. Move the "
     "project or your media to another drive and the Replace tabs come up empty.\n\n"
     "1. **Project ▾ > Relink moved files…** lists the files it can't reach.\n"
     "2. Give it one folder to look in.\n"
     "3. Press **Relink**: every slot is re-pointed at once, matched by file name, "
     "so a new drive letter or a re-sorted library still works.\n\n"
     "Nothing is copied, and nothing is written until you press Relink."),
    ("Back up the whole project",
     "**Project ▾ > Export replacements / backup modpack…** copies the whole project "
     "into one folder. Exporting again to the same folder copies only what changed.\n\n"
     "- Every video, sound and picture of your own, in **Video**, **Audio** and "
     "**Images**. Each copy is named after the game's file it replaces, then its own "
     "(\"GZ_Intro - my intro.mp4\").\n"
     "- **replacements.json**: every slot's file, the random clips, music modes, "
     "loudness, color profiles, text edits, the Defaults, and every feature you "
     "turned on (co-op play, handicap, lights shows and the rest).\n"
     "- **Scenes.zip** holds the Scenes edits and **Modes.zip** the modes you made.\n"
     "- **Changed files** holds the extract's files you changed, such as font letters.\n"
     "- **Project files** holds files you added to the project, such as lights "
     "recordings, co-op pictures and pixel edits.\n\n"
     "Remote access keys, mode board keys and online connection details are left out.\n\n"
     "With **Use the copies in this project** on, the project builds from that folder "
     "from then on.\n\n"
     "To rebuild the project, extract the stock card, open the new project and pick "
     "replacements.json with **Project ▾ > Import replacements / backup modpack…**. "
     "The folder can move to another drive or PC first."),
    ("The log",
     "The progress dots and log at the bottom follow every job. Right-click the log "
     "to copy text for a bug report."),
]


# Save states on the six PC-program emulators (PAD-2523).
_BOX_SAVES = (
    "**Allow save states**, ticked before you start a game, lets you save the "
    "running game and load it later. Windows only.\n"
    "- **Save now** and **Load** are on the tab.\n"
    "- The processor draws a game started this way, so 3D graphics run slower. "
    "Untick it for full speed.")
_BOX_WARM = (
    "With **Allow save states** ticked, the first start keeps its boot and later "
    "starts skip it.\n"
    "- Changed pictures, videos and sounds usually load without a boot.\n"
    "- A changed game program, settings or anything the game reads while it "
    "boots needs a full boot. The log says why.\n"
    "- The kept boot takes up to 6 GB. Each new one replaces the last.")
_BOX_WARM_PEDRETTI = (
    "With **Allow save states** ticked, the first start keeps its boot and later "
    "starts skip it.\n"
    "- Changed sounds load without a boot when each keeps its length.\n"
    "- Any other change needs a full boot. The log says why.")
_BOX_SAVES_NOTES = {
    "Emulate DP": "- On by default.",
    "Emulate AP": "- On by default.",
    "Emulate PB": "- On by default.",
    "Emulate Pedretti": "- On by default.",
    "Emulate BoF": "- Off by default. A game split over several screens can't "
                   "be saved.",
    "Emulate Spooky": "- Off by default. Rob Zombie, Domino's and The Jetsons "
                      "can't be saved.",
}
for _key, _note in _BOX_SAVES_NOTES.items():
    _at = next((i for i, s in enumerate(HELP_CONTENT[_key])
                if s[0] == "Good to know"), len(HELP_CONTENT[_key]))
    HELP_CONTENT[_key].insert(_at, ("Save states", [_BOX_SAVES, _note]))
    _warm = [_BOX_WARM_PEDRETTI if _key == "Emulate Pedretti" else _BOX_WARM]
    if _key == "Emulate PB":
        _warm.append("- Predator always boots. That is quicker for it.")
    HELP_CONTENT[_key].insert(_at + 1, ("Faster starts after an edit", _warm))

# The Sound and video log on every maker's tab but Spike 2's and Spike 3's, which have a section of their own (PAD-2754).
_PLAY_LOG = (
    "**Open** beside **Sound and video log** opens a window that lists %s the "
    "game starts, as it starts them.\n"
    "- Each row has the time, the file's name in your project and its length.\n"
    "- **▶** plays a sound in the window. **Open** (or a double-click) shows the "
    "file on %s.\n"
    "- **Yours** marks a file you replaced.\n"
    "- A song that goes round and round is listed once.\n"
    "- Extract the game first. Without a project, the rows only have the names "
    "the game uses.")
_PLAY_LOG_CLIPS = _PLAY_LOG % ("every sound and clip", "the Audio or Video tab")
_PLAY_LOG_SOUNDS = _PLAY_LOG % ("every sound", "the Audio tab")
for _key, _text in {
        "Emulate JJP": _PLAY_LOG_CLIPS, "Emulate DP": _PLAY_LOG_CLIPS, "Emulate BoF": _PLAY_LOG_CLIPS,
        "Emulate AP": _PLAY_LOG_CLIPS, "Emulate Spooky": _PLAY_LOG_CLIPS, "Emulate PB": _PLAY_LOG_CLIPS,
        "Emulate Spike1": _PLAY_LOG_SOUNDS, "Emulate SAM": _PLAY_LOG_SOUNDS, "Emulate CGC": _PLAY_LOG_SOUNDS,
        "Emulate Pinball 2000": _PLAY_LOG_SOUNDS, "Emulate Pedretti": _PLAY_LOG_SOUNDS}.items():
    _at = next((i for i, s in enumerate(HELP_CONTENT[_key]) if s[0] == "Good to know"), len(HELP_CONTENT[_key]))
    HELP_CONTENT[_key].insert(_at, ("Sound and video log", [_text]))

# Rewind, on every emulator that has it (PAD-2547, PAD-2735).
_REWIND = (
    "**Rewind** takes the game back about 10 seconds, with the ball, score and lit shots as they were. "
    "It does not work on a Mac.\n"
    "- Press F8, or **Rewind** in the %s. Press it again to go back further, up to a minute.\n"
    "- A key you hold stays held.\n"
    "- High scores and settings the game has saved stay saved.\n"
    "- On by default. Untick **Rewind** before you start a game to save memory.")
_REWIND_BOX = "It works on a game started with **Allow save states** ticked."
_REWIND_NOTES = {
    "Emulate": ("playfield window", None),
    "Emulate Spike1": ("switch window", None),
    "Emulate CGC": ("playfield window", None),
    "Emulate Pedretti": ("playfield window", None),
    "Emulate DP": ("playfield window", _REWIND_BOX),
    "Emulate AP": ("playfield window", _REWIND_BOX),
    "Emulate PB": ("playfield window", _REWIND_BOX),
    "Emulate BoF": ("playfield window", _REWIND_BOX),
    "Emulate Spooky": ("playfield or switch window", "A game with a dot-matrix display can always go back. The others have to be started with "
                       "**Allow save states** ticked."),
}
for _key, (_where, _note) in _REWIND_NOTES.items():
    _at = next((i for i, s in enumerate(HELP_CONTENT[_key])
                if s[0] in ("Save states", "Good to know")), len(HELP_CONTENT[_key]))
    HELP_CONTENT[_key].insert(_at, ("Rewind", [_REWIND % _where] + ([_note] if _note else [])))
