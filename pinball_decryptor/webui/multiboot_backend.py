"""The Multi-boot tab's PLATFORMS (item 118): what the tab hard-coded for
Stern, gathered into one object per manufacturer, so the same tab builds a
Jersey Jack multi-boot install ISO - and, from PAD-342, a Barrels of Fun
multi-boot update (.fun) - with the same rows, the same preview and the same
green button.

The tab (:mod:`.multiboot_core`) was written for ONE card: the Stern Spike 2
SD card, ``tools/spike2_emu/mkmulticard.py`` behind it.  The 2026-09-12
audit found everything about that card baked into the module - the tool
paths, the selector's home inside the rootfs, the ``p3``/``p7`` device
tokens the preview writes, the ``fits Stern 16G`` line the size strip reads,
the three card sizes it offers, the ``.sdcard.raw`` default name, the words
"SD card" in every sentence, qemu for the preview.  A JJP install is the same
menu on a different medium: two install ISOs in, one ISO out
(``tools/jjp_emu/mkjjpmulti.py``), a FAT32 USB stick rather than an SD card,
``rootA``/``rootB`` for the devices, a natively built ``jjpselect`` that
draws the preview without qemu, and no validator bypass,
no random groups and no compact layout - the A/B slots hold exactly two.

Everything here is DATA or a pure function of a path.  The tab's command
builders take the platform from the form (``MultibootForm.platform``), the
panel from the manufacturer the app switched to (``MultibootPanel.set_platform``),
and the default is Stern, so every argv the Stern tests pin is unchanged.
"""
import os
import re
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class MultibootBackend:
    #: ``stern`` / ``jjp`` - the manufacturer plugin's own key.
    key: str
    label: str
    # ---- the tools, relative to the checkout root the command line cd's into
    tool_dir: str
    tool: str                         # the card / ISO builder
    media_tool: tuple                 # argv prefix of the media step
    selector_src: str                 # the selector's sources (themes.json lives there)
    ensure_tool: str                  # the script that installs the menu program
    # ---- what a finished multi-boot thing is called, and the images it holds
    card_flag: str                    # --card / --iso: how the builder is told which one
    image_exts: tuple                 # what an image file ends in
    image_types: tuple                # the file dialog's filter
    image_noun: str                   # "card image" / "install ISO"
    image_pick_title: str
    out_ext: str                      # the output's extension
    out_suffix: str                   # <stem> + this = the default output name
    out_noun: str                     # "card" / "install ISO": the thing built
    out_label: str                    # the label beside the path box
    empty_path_text: str
    medium: str                       # "SD card" / "USB stick": what it is written onto
    medium_needed: str                # the size strip's label
    medium_holds: str                 # "...than a 32 GB card holds" / "stick holds"
    flash_frame: str                  # the Build / flash modal's second frame
    flash_tick: str
    flash_detail: str
    build_flash_text: str             # the green button
    overhead_label: str               # the size strip's last band
    sizes: tuple                      # ((key, label), ...) the plan measures against
    fits_re: re.Pattern               # the plan's fits line
    total_re: re.Pattern              # the plan's total line
    status_checks: tuple              # ((key, label), ...) the status row
    # ---- what the card can hold
    max_cards: int
    groups: bool                      # random groups
    compact: bool                     # the store layout
    machine_volume: bool              # volume=machine (the card's /data/nv mirror)
    #: THE MENU'S VOLUME, 0-volume_max, and what a new form starts at (item
    #: 120).  A JJP machine keeps its amplifiers at full and turns only the
    #: game's own stream down, so the menu's number is the level the speakers
    #: get: 50 was "very high" on the first GNR.  The builder refuses above
    #: the cap too, and the selector's JJP build cannot pass it.  Both
    #: platforms show 0-100 (PAD-219): the JJP selector plays its 100 at 10%
    #: of the samples, so the number means the same thing on both and the
    #: old 0-40 scale, on which 8 was still "at max" on a Sonic, is gone.
    volume_default: int
    volume_max: int
    #: "The game's own attract video" as a picture choice.  A Stern card's
    #: attract clip is read off the card; a JJP root has none in the clear
    #: (the attract clips sit encrypted in edata), so a JJP image plays a
    #: VIDEO FILE instead - a clip PAD extracted works - and the choice that
    #: could only ever render nothing is not offered.
    attract_clip: bool
    update: bool                      # in-place update of a loaded card
    bypass: bool                      # the validator bypass
    extract: bool                     # Recover images…
    read_card: bool                   # From SD card…
    # ---- the menu program
    selector_default: str             # where the installed menu program lives
    selector_suffix: str              # what marks a directory as the menu program's home
    selector_binary: str              # the binary, relative to that directory
    preview_native: bool              # run the binary itself (no qemu -L rootfs)
    conf_font: str                    # font= in the preview's conf
    #: steps of a writing run that need root
    root_steps: frozenset
    #: THE SETTINGS CARD (PAD-307): the menu's last card, color correction on the
    #: machine.  Only a Stern game can be adjusted (its colors are in its own
    #: drawing shaders), so only Stern offers the tick.
    settings_tile: bool = False
    #: Recover images…'s tooltip where the tab's own words (a card's) don't fit
    recover_tip: str = ""
    #: EDITIONS, NO MENU (PAD-495): every image an edition of one game and the
    #: game's own EDITION setting picks at power-up.  A Stern game program is the
    #: only one that takes the setting.
    editions: bool = False
    #: THE MENU'S SOUND: music, move / confirm sounds and the volume.  Every
    #: platform has it.  A Barrels of Fun menu is one static binary that cannot
    #: load the machine's sound library, so it streams its mix into a pipe and
    #: the machine's own aplay plays it (padselect_bof.sh, PAD-342).
    sound: bool = True
    #: the list's high-scores column: which images keep their own (PAD-226).
    #: Left off where a maker's games never share a store in the first place
    scores_column: bool = True
    #: an image can keep settings and audits of its own, not only a high-score
    #: table (PAD-2088; Spike 3 too since PAD-2148)
    own_settings: bool = True
    #: the builder takes --own-scores / --hiscores and the machine's launcher
    #: puts each image's store in place at boot: Spike 2 and Spike 3 cards, and
    #: JJP and Barrels of Fun installs (PAD-2500), whose games would otherwise
    #: share one settings folder.  False where every game has a folder of its
    #: own already, or keeps scores in a chip or folder of its own
    own_stores: bool = False
    #: PAD-2500: My machines' Update swaps this maker's new version into a multi-boot
    machine_update: bool = False
    #: every game has to be the same version (Jersey Jack: they share one settings partition)
    one_version: bool = False
    #: the first game is the version installed on the machine (Dutch Pinball): its file only says which
    first_installed: bool = False
    #: the machine reads the version off the file's name, and wants one it has not got (Dutch Pinball)
    name_says_version: bool = False
    #: the builder is told what each game's folder was called before (--was), so an updated game keeps its scores
    carries_names: bool = False
    #: ...and there the prices, credits, volume, coil strengths and network
    #: settings stay the machine's whichever image runs (JJP, BOF)
    cabinet_values: bool = False
    #: PAD-2500: who has the machine on the network while the boot menu shows.  "pad": the app adds it when Menu
    #: settings ask (core/menu_network.py).  "own": the machine's own system starts it before the menu.  "": nobody;
    #: a Barrels of Fun game turns its Wi-Fi on itself, once it runs
    menu_network: str = ""
    #: PAD-2500: every version has a settings and scores folder of its own on the machine without asking
    keeps_apart: bool = False
    #: 'Run in emulator': JJP and Stern rigs boot a multi-boot image with its
    #: menu; the BOF rig runs one program and has no menu step yet
    emulate: bool = True
    #: the Build dialog's second box - flash an SD card / make an install
    #: stick.  A BOF update is ONE FILE copied onto a FAT32 stick, which the
    #: tab says in words instead
    flash: bool = True
    #: a video mode can ride in the update (PAD-1677: the builder's --video-mode, a folder the video mode editor's
    #: "Make the machine's files" wrote): Barrels of Fun and The Big Lebowski
    video_mode: bool = False
    #: custom modes can ride in the update (the builder's --modes, the folder the Modes tab's Build wrote):
    #: Barrels of Fun (PAD-2156) and The Big Lebowski (PAD-2155)
    custom_modes: bool = False
    #: the subtitle under the tab's heading
    tab_sub: str = ("Several game images on one SD card, with a boot menu the "
                    "machine shows on power-up.")
    #: WHAT THE LIST'S ADD ROW OFFERS, by method name (None = every choice).  A
    #: BOF update is named for its title (lab.fun), so every build sits in a
    #: folder of its own: no folder holds a group's builds and no file dialog
    #: picks several, so its random card is the one over builds already in the
    #: list.  The edits folders are a Stern card's.
    add_choices: frozenset = None
    #: the BUILDS an output holds, when those and not the rows are the limit
    #: (0 = the rows, max_cards).  A BOF update carries four builds in one FAT32
    #: file, and a random card over them is a row that adds no build.
    max_games: int = 0
    #: THE OUTPUT IS ONE UPDATE FILE the machine's own updater installs (BOF's
    #: .fun, PAD-342; a Big Lebowski update zip, PAD-853): built as the user,
    #: by a tool with the same command line, from a static menu program that
    #: also draws the preview.  The tab's update-file words and steps key on
    #: this, not on one platform's name.
    update_file: bool = False
    #: THE BUILDER TAKES THE SHARED COMMAND LINE (--primary / --extra / --out /
    #: --selector-dir / --titles ..., and plan / build / verify / inject /
    #: media) that the update-file tools brought, and its ensure script prints
    #: the preview's line.  Every update-file backend does; a CARD built that
    #: way too (Spike 3, PAD-1263), whose words stay a card's.
    own_tool: bool = False
    #: A TEST CARD ENTRY in the menu (the builder's --test-entry): the test screens beside the games
    test_entry: bool = False
    #: ...what its pictures are fitted to, when not the media tool's own screen ("1920x1080")
    test_screen: str = ""
    #: ...and whether its menu plays the videos as hardware clips, and sounds
    test_clips: bool = False
    test_sounds: bool = False
    #: THE MENU IS WORDS ON THE MACHINE'S 128 x 32 DOTS (PAD-2514): a title, the line under it, the heading and the
    #: countdown.  No pictures, sounds or colours, so no media step and no menu program to install, and the tab
    #: draws the machine's own dots itself (webui/dot_menu.py).
    words_only: bool = False

    # ---- pure helpers -----------------------------------------------------
    def device(self, img):
        """images.conf's device token for image *img* (0 = the primary).  On
        BOF it is the program FILE the image becomes (mkbofmulti.py); on a Big
        Lebowski the version folder (mkdpmulti.py: the stock version, then
        each build's)."""
        if self.key == "dp":
            return "stock" if img == 0 else "build%d" % img
        if self.key in ("ap", "pb", "s1", "cgc"):
            return "stock" if img == 0 else "version%d" % img   # a version's folder (diffmulti.py)
        if self.key == "spooky":
            return "b%d" % img           # mkspkmulti.py: b0 the primary, carried whole
        if self.key == "bof":
            return "GDCraze.x86_64" if img == 0 else "pad_image%d.bin" % img
        if self.key == "jjp":
            return "rootA" if img == 0 else ("rootB" if img == 1 else "rootB:img%d" % img)
        if self.key == "s3":
            return "img%d" % img         # mks3multi.py: /games/pad/imgN, bound over /games
        return "p3" if img == 0 else ("p7" if img == 1 else "p7:img%d" % img)

    def suggest_title(self, path):
        """``(title, subtitle)`` a fresh row starts with - a suggestion, not
        a fact.  Stern's card names carry a version and a build tag
        (``turtles_pro-1_59_0.1987-upscaled.8G.sdcard.raw``); a JJP ISO's
        name is the whole title (``CHAKAs_LOTLJ_V1.0_GNR_LE_3.03.iso``)."""
        # the name off EITHER kind of path: build.json records the source
        # the way the building machine spelled it, and a card built on
        # Windows is read on Linux too (os.path.basename splits only on /)
        b = re.split(r"[\\/]", path or "")[-1]
        if self.key == "dp":
            # Dutch Pinball's updates are TBL-v<version>.zip; a mod PAD wrote
            # carries the same name or a word after it ("TBL-v1.15 my mod")
            stem = re.sub(r"\.zip$", "", b, flags=re.I)
            m = re.match(r"^TBL-v([\d.]+?)\.?(?:[\s_-]+(.*))?$", stem, flags=re.I)
            if m:
                rest = re.sub(r"[_\s]+", " ", m.group(2) or "").strip()
                return "THE BIG LEBOWSKI", rest or ("Version %s" % m.group(1))
            return "THE BIG LEBOWSKI", re.sub(r"[_\s]+", " ", stem).strip()
        if self.key == "ap":
            # lov-gamecode_24.02.20.pkg; a mod PAD wrote may say more after the version
            stem = re.sub(r"\.pkg$", "", b, flags=re.I)
            m = re.match(r"^(.*?)-gamecode[\s_-]*(.*)$", stem, flags=re.I)
            if m:
                name = AP_GAME_NAMES.get(m.group(1).lower(), re.sub(r"[_\s]+", " ", m.group(1)))
                return name.upper(), _version_words(m.group(2))
            return re.sub(r"[_\s]+", " ", stem).strip(), ""
        if self.key == "pb":
            # pbap145.upd is ABBA 1.4.5, pbap412.upd Alien 4.1.2 (ABBA is at 1.x, Alien
            # past it), pbq0210G.upd Queen 2.10G
            stem = re.sub(r"\.upd$", "", b, flags=re.I)
            m = re.match(r"^pbap(\d+)(.*)$", stem, flags=re.I)
            if m:
                return ("ABBA" if m.group(1)[0] == "1" else "ALIEN",
                        _version_words(".".join(m.group(1)) + " " + m.group(2)))
            m = re.match(r"^pbq0*(\d+?)(\d\d)([a-z]?)(?![a-z0-9])(.*)$", stem, flags=re.I)
            if m:
                return "QUEEN", _version_words("%s.%s%s %s" % (m.group(1), m.group(2),
                                                              m.group(3).upper(), m.group(4)))
            return re.sub(r"[_\s]+", " ", stem).strip(), ""
        if self.key == "s1":
            # GOT_LE-1_37.iso, KISS_LE-1_41_0.iso, transformers_pin-1.0.18.iso
            stem = re.sub(r"\.(iso|img|raw)$", "", b, flags=re.I)
            m = re.match(r"^(.*?)-(\d+(?:[._]\d+)*)(.*)$", stem)
            if m:
                return (re.sub(r"[_\s]+", " ", m.group(1)).strip().upper(),
                        _version_words(m.group(2).replace("_", ".") + " " + m.group(3)))
            return re.sub(r"[_\s]+", " ", stem).strip(), ""
        if self.key == "cgc":
            # MedievalMadness300Installer.img is Medieval Madness 3.00
            stem = re.sub(r"\.(img|raw)$", "", b, flags=re.I)
            m = re.match(r"^([A-Za-z_ ]+?)[_ ]?(\d)(\d\d)Installer(.*)$", stem, flags=re.I)
            if m:
                name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", m.group(1)).replace("_", " ")
                return name.upper(), _version_words("%s.%s %s" % (m.group(2), m.group(3), m.group(4)))
            return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"[_\s]+", " ", stem)).strip(), ""
        if self.key == "spooky":
            # A Spooky update is named for its date or version (v2025.12.01.09.scooby,
            # tcm-1_00.pkg, code_H78.pkg), the same for a mod PAD wrote: the extension
            # says which game, the folder may say which build ("Scooby (my mod)")
            parts = [x for x in re.split(r"[\\/]", path or "") if x]
            folder = re.sub(r"[_\s]+", " ", parts[-2] if len(parts) > 1 else "").strip()
            game = spooky_game_name(b)
            stem = re.sub(r"\.(scooby|beetlejuice|looney|ed|pkg)$", "", b, flags=re.I)
            if folder and game.lower() in folder.lower():
                return folder, stem
            return game, stem
        if self.key == "bof":
            # A .fun is named for its TITLE (lab.fun) whatever build it is, so
            # the file says which game and the folder may say which build:
            # "Labyrinth (Sarah mod)" names the build, "BoF" names a library
            parts = [x for x in re.split(r"[\\/]", path or "") if x]
            folder = re.sub(r"[_\s]+", " ", parts[-2] if len(parts) > 1 else "").strip()
            stem = re.sub(r"\.fun$", "", b, flags=re.I)
            game = BOF_GAME_NAMES.get(b.lower(), stem)
            if folder and game.lower() in folder.lower():
                return folder, ""
            return game, ""
        if self.key == "s3":
            # Stern's Spike 3 cards: fallout_le-0_81_0_spike3.Release.64G.sdcard-secure.raw
            # -> "FALLOUT LE 0.81.0"; a word after the version (a mod PAD wrote,
            # "pokemon_le-0_82_0 my mod.raw") is the subtitle
            stem = re.sub(r"\.(raw|img)$", "", b, flags=re.I)
            stem = re.sub(r"\.Release\..*$", "", stem, flags=re.I)
            m = re.match(r"^([A-Za-z0-9_]+?)-(\d+(?:_\d+)+)(?:_spike3)?(.*)$", stem)
            if m:
                rest = re.sub(r"[_\s]+", " ", m.group(3)).strip(" -.")
                return ("%s %s" % (m.group(1).replace("_", " ").upper(),
                                   m.group(2).replace("_", ".")), rest)
            return re.sub(r"[_\s]+", " ", stem).strip(), ""
        if self.key == "jjp":
            b = re.sub(r"\.(iso|raw|img)$", "", b, flags=re.I)
            return re.sub(r"[_\s]+", " ", b).strip(), ""
        b = re.sub(r"\.(raw|img|bin|iso)$", "", b, flags=re.I)
        b = re.sub(r"\.\d+G\.sdcard$", "", b, flags=re.I)
        b = re.sub(r"\.sdcard$", "", b, flags=re.I)
        head, _, tail = b.partition(".")
        return head, tail

    def updated_name(self, card, was, now):
        """What *card* is called once it is updated: its own name nearly always.  A Dutch Pinball machine only
        installs a version it hasn't got, and reads it off the name, so that file gets a new one.  A Spooky file
        has its first game's own name (*was*), so it follows when that game's file is another one (*now*)."""
        name = os.path.basename(card)
        if self.name_says_version:
            number = int(re.sub(r"\D", "", self.output_name(now)[-8:]))
            while "TBL-v9.%04d.zip" % number == name or os.path.exists(
                    os.path.join(os.path.dirname(card), "TBL-v9.%04d.zip" % number)):
                number = number % 9999 + 1
            return "TBL-v9.%04d.zip" % number
        # parity: only a Spooky machine asks for its games' own file names
        if self.key == "spooky" and was and now and name == os.path.basename(was):
            return os.path.basename(now)
        return name

    def output_name(self, primary):
        """The default output's file name for a primary image.  A BOF update
        keeps its title's own name (lab.fun) - the machine's updater looks
        for exactly that name on the stick - in the multi/ folder the caller
        puts every output in."""
        if self.key in ("bof", "spooky"):
            # Spooky (PAD-980): the machines' update menus list a title's own names
            # (Texas Chainsaw's tcm-N_NN.pkg), so the multi-boot keeps the primary's
            return os.path.basename(primary or "") or "lab.fun"
        if self.key == "ap":
            # the machine's updater takes <title>-gamecode<anything>.pkg, with no spaces
            m = re.match(r"^([A-Za-z0-9]+)-gamecode", os.path.basename(primary or ""), flags=re.I)
            return "%s-gamecode%s" % (m.group(1).lower() if m else "game", self.out_suffix)
        if self.key == "pb":
            # ...and a Pinball Brothers machine takes pb<anything>.upd
            m = re.match(r"^pb[a-z]+", os.path.basename(primary or ""), flags=re.I)
            return (m.group(0).lower() if m else "pb") + self.out_suffix
        if self.key == "dp":
            # the machine's update menu reads the version off the NAME, and it
            # must be one the machine has not got: '9.' and four digits from
            # the minute (mkdpmulti.py default_v), read back by the builder
            minute = int(time.time() // 60)
            return "TBL-v9.%04d.zip" % (minute % 9000 + 1000)
        base = os.path.basename(primary or "")
        stem = re.sub(r"\.(raw|img|iso)$", "", base, flags=re.I)
        return stem + self.out_suffix

    def is_image(self, path):
        return (path or "").strip().strip('"').lower().endswith(self.image_exts)


#: a BOF .fun's own name -> the game it is (the title a fresh row starts with)
BOF_GAME_NAMES = {"lab.fun": "Labyrinth", "dune.fun": "Dune",
                  "winchester.fun": "Winchester Mystery House"}

_SPIKE2 = "tools/spike2_emu"
_JJP = "tools/jjp_emu"

STERN = MultibootBackend(
    key="stern", label="Stern Spike 2", own_stores=True, menu_network="pad",
    test_entry=True, test_clips=True, test_sounds=True,
    tool_dir=_SPIKE2, tool=_SPIKE2 + "/mkmulticard.py",
    media_tool=(_SPIKE2 + "/selectmedia.py", "prepare"),
    selector_src=_SPIKE2 + "/codeselect", ensure_tool=_SPIKE2 + "/ensureselect.sh",
    card_flag="--card",
    image_exts=(".raw", ".img"),
    image_types=(("Card images", "*.raw *.img"), ("All files", "*.*")),
    image_noun="card image", image_pick_title="Pick a Spike 2 card image for the card",
    out_ext=".raw", out_suffix=".multi.raw", out_noun="card",
    out_label="Multi-boot card image:",
    empty_path_text=("No card yet. Add the images below - the path fills "
                     "itself in from the first one - or type where the card "
                     "should be written."),
    medium="SD card", medium_needed="SD card needed:", medium_holds="card holds",
    flash_frame="Flash to an SD card",
    # main's words (PAD-143): the tick says where the SD card is picked
    flash_tick="Write the card onto an SD card (you pick which card next)",
    flash_detail=("WHICH SD CARD? You pick it in the next dialog: "
                  "Start opens the SD-card picker the Write tab uses, "
                  "and nothing is written to any card until you have "
                  "chosen one there and confirmed. Tick this with the "
                  "write above and the picker opens once that write has "
                  "finished, so building and flashing is one step.\n\n"
                  "Flashing the whole image erases and replaces the "
                  "whole SD card, and needs Administrator (approved "
                  "when the write starts).\n\n"
                  "CHANGED ONLY THE MENU? The next dialog offers "
                  "'Only the boot menu' - it writes the menu partition "
                  "and nothing else, which is about a minute instead of "
                  "the whole image, and the machine keeps its settings "
                  "and scores. It checks the card first and refuses if "
                  "this image was not the one flashed onto it."),
    build_flash_text="Build / flash card…",
    overhead_label="Boot, rootfs, /data, /dump and metadata",
    sizes=(("8G", "8 GB"), ("16G", "16 GB"), ("32G", "32 GB")),
    fits_re=re.compile(r"fits Stern\s+(\d+G)\s+image size\s+\d+:\s+(YES|NO)\s*\(spare\s+(-?\d+)\)"),
    total_re=re.compile(r"^image:\s+\d+\s+sectors\s+=\s+(\d+)\s+bytes"),
    status_checks=(("card", "Card image"), ("images", "Images"),
                   ("built", "Built"), ("ready", "Ready to flash")),
    max_cards=16, groups=True, compact=True, machine_volume=True,
    volume_default=50, volume_max=100, attract_clip=True,
    update=True, bypass=True, extract=True, read_card=True,
    selector_default="~/spike2root/usr/local/codeselect",
    selector_suffix="/usr/local/codeselect", selector_binary="codeselect",
    preview_native=False, conf_font="/usr/local/codeselect/font.ttf",
    root_steps=frozenset(("build", "update")), settings_tile=True, editions=True)

#: Recover images…'s words where the games come back as updates: whole ones, ones that lean on the first game's
#: (PAD-2699), and the Spike 1 and Chicago Gaming cards
_RECOVER_UPDATE = (
    "Writes each game in the loaded update back out as an update of its own. Use it when someone else built it and "
    "you don't have the games it was made from. You can then extract, change or install each game like any other. "
    "The menu's pictures and sounds are copied out beside them. Grayed out while every game's own update is already "
    "on this computer.")
_RECOVER_FIRST = (
    "Writes each game in the loaded update back out as an update of its own. Use it when someone else built it and "
    "you don't have the games it was made from. An added game comes back on a copy of the first game's update, so "
    "anything outside the game itself is the first game's. The menu's pictures and sounds are copied out beside "
    "them. Grayed out while every game's own update is already on this computer.")
_RECOVER_CARD = (
    "Writes each game on the loaded card back out as a card image of its own. Use it when someone else built the "
    "card and you don't have the games it was made from. An added game comes back on a copy of the first game's "
    "card, so anything outside the game itself is the first game's. Grayed out while every game's own card image is "
    "already on this computer.")

#: JJP: every writing step mounts something (the ISOs, the scratch root) and
#: the restored roots the emulator shares are root's, so the media step (it
#: reads a root for the logo), the build, the inject and the verify run as
#: root; the plan reads the ISOs through xorriso as the user.  The preview
#: draws with jjpselect itself - a native x86-64 binary - so no qemu, no
#: rootfs, and the font is the one the selector's install put beside it.
JJP = MultibootBackend(
    key="jjp", label="Jersey Jack", machine_update=True, one_version=True, menu_network="own",
    tool_dir=_JJP, tool=_JJP + "/mkjjpmulti.py",
    media_tool=(_JJP + "/mkjjpmulti.py", "media"),
    selector_src=_SPIKE2 + "/codeselect", ensure_tool=_JJP + "/ensurejjpselect.sh",
    card_flag="--iso",
    image_exts=(".iso",),
    image_types=(("JJP install ISOs", "*.iso"), ("All files", "*.*")),
    image_noun="install ISO", image_pick_title="Pick a JJP install ISO for the stick",
    out_ext=".iso", out_suffix=".multi.iso", out_noun="install ISO",
    out_label="Multi-boot install ISO:",
    empty_path_text=("No ISO yet. Add the two install ISOs below - the path "
                     "fills itself in from the first one - or type where the "
                     "multi-boot ISO should be written."),
    medium="USB stick", medium_needed="USB stick needed:", medium_holds="stick holds",
    flash_frame="Make a USB install stick",
    flash_tick="Turn the ISO into a USB install stick",
    flash_detail=("The stick is formatted FAT32 and the ISO's files are copied "
                  "onto it - the only stick layout a JJP machine reads - which "
                  "ERASES the stick and needs Administrator (approved when it "
                  "starts). Tick this with the write above to build and make "
                  "the stick in one step. Installing from the stick wipes the "
                  "machine's settings and scores (JJP's own installer always "
                  "re-partitions)."),
    build_flash_text="Build / make stick…",
    overhead_label="Installer, EFI, boot and perm pieces",
    sizes=(("8G", "8 GB"), ("16G", "16 GB"), ("32G", "32 GB"), ("64G", "64 GB")),
    fits_re=re.compile(r"fits USB\s+(\d+G)\s+stick size\s+\d+:\s+(YES|NO)\s*\(spare\s+(-?\d+)\)"),
    total_re=re.compile(r"^iso-size\s+(\d+)"),
    status_checks=(("card", "Install ISO"), ("images", "Images"),
                   ("built", "Built"), ("ready", "Ready for the stick")),
    own_stores=True, cabinet_values=True,
    max_cards=2, groups=False, compact=False, machine_volume=False,
    volume_default=50, volume_max=100, attract_clip=False,
    # PAD-2454: mkjjpmulti's update writes a changed game's pieces into the finished ISO, in place
    update=True, bypass=False, extract=True, read_card=False,
    recover_tip=(
        "Writes each game on the loaded ISO back out as an install ISO of its own. Use it when someone else built "
        "the ISO and you don't have the games it was made from. You can then extract, change or install each game "
        "like any other. The menu's pictures and sounds are copied out beside them. Grayed out while every game's "
        "own ISO is already on this computer."),
    selector_default="/var/tmp/jjpselect",
    selector_suffix="/jjpe/gen1/padselect", selector_binary="jjpe/gen1/padselect/jjpselect",
    preview_native=True, conf_font="/var/tmp/jjpselect/jjpe/gen1/padselect/font.ttf",
    root_steps=frozenset(("selector", "prepare", "build", "verify", "inject", "update", "extract")),
    tab_sub=("Two game installs on one USB install stick, with a boot menu the "
             "machine shows on power-up."))

#: BARRELS OF FUN (PAD-342): Labyrinth's updater installs a .fun's one program
#: and runs the update's own update.sh, which copies its .bash_profile over the
#: machine's - so ONE .fun carries the stock program, every other build as a
#: delta against it, the menu, and a profile that shows it first
#: (tools/bof_emu/mkbofmulti.py).  Nothing needs root: the .fun files are
#: decrypted into a cache under /var/tmp as the user, and the menu program is
#: one static binary built natively (ensurebofselect.sh), which also draws the
#: preview.  The output is one file on a FAT32 stick, so its size limit is the
#: file system's 4 GiB, which the plan checks.
_BOF = "tools/bof_emu"
BOF = MultibootBackend(
    key="bof", label="Barrels of Fun", machine_update=True, video_mode=True, custom_modes=True,
    tool_dir=_BOF, tool=_BOF + "/mkbofmulti.py",
    media_tool=(_BOF + "/mkbofmulti.py", "media"),
    selector_src=_SPIKE2 + "/codeselect", ensure_tool=_BOF + "/ensurebofselect.sh",
    card_flag="--fun",
    image_exts=(".fun",),
    image_types=(("Barrels of Fun updates", "*.fun"), ("All files", "*.*")),
    image_noun="update (.fun)", image_pick_title="Pick a Barrels of Fun update (.fun) for the menu",
    out_ext=".fun", out_suffix=".fun", out_noun="update",
    out_label="Multi-boot update (.fun):",
    empty_path_text=("No update yet. Add the .fun files below - the stock one "
                     "first - and the path fills itself in, or type where the "
                     "multi-boot .fun should be written."),
    medium="USB stick", medium_needed="USB stick needed:", medium_holds="stick holds",
    flash_frame="Put it on a USB stick",
    flash_tick="Copy the update onto a USB stick",
    flash_detail=("Copy the finished .fun onto a FAT32 USB stick under its own "
                  "name (lab.fun for Labyrinth) and install it on the machine the "
                  "way every Barrels of Fun update is installed. The install "
                  "rebuilds the other builds from the stock one, checks every "
                  "one, and shows the menu from the next power-up. Installing "
                  "any normal update later takes the menu away again."),
    build_flash_text="Build update…",
    overhead_label="The menu, its pictures and the scripts",
    sizes=(("8G", "8 GB"), ("16G", "16 GB"), ("32G", "32 GB"), ("64G", "64 GB")),
    fits_re=re.compile(r"fits USB\s+(\d+G)\s+stick size\s+\d+:\s+(YES|NO)\s*\(spare\s+(-?\d+)\)"),
    total_re=re.compile(r"^fun-size\s+(\d+)"),
    status_checks=(("card", "Update"), ("images", "Images"),
                   ("built", "Built"), ("ready", "Ready for the stick")),
    max_cards=6, groups=True, compact=False, machine_volume=False,
    # the attract clip is the build's own, out of its .fun (mkbofmulti.py media)
    volume_default=50, volume_max=100, attract_clip=True,
    update=True, bypass=False, extract=True, read_card=False,
    recover_tip=_RECOVER_FIRST,
    selector_default="/var/tmp/bofselect",
    selector_suffix="/bofselect", selector_binary="bofselect",
    preview_native=True, conf_font="/var/tmp/bofselect/font.ttf",
    root_steps=frozenset(),
    sound=True, scores_column=True, own_stores=True, cabinet_values=True, emulate=False, flash=False,
    tab_sub=("Several builds of one game in one update file, with a boot menu "
             "the machine shows on power-up."),
    add_choices=frozenset({"_add_image", "_add_random_over_existing"}),
    max_games=4, update_file=True)

#: DUTCH PINBALL - THE BIG LEBOWSKI (PAD-853): the machine's own USB update
#: installs a TBL update zip as a new version folder and its own Version Select
#: switches to one, so ONE zip carries the launcher (its start), the menu and
#: every build's files; the stock version is already on the machine and does
#: not travel (tools/dp_emu/mkdpmulti.py, MULTIBOOT.md).  Nothing needs root:
#: the zips are read with Python, and the menu programs are built natively
#: (ensuredpselect.sh), the static menu also drawing the preview.
_DP = "tools/dp_emu"
DP = MultibootBackend(
    key="dp", label="Dutch Pinball", machine_update=True, first_installed=True, menu_network="own",
    name_says_version=True, video_mode=True, custom_modes=True,
    tool_dir=_DP, tool=_DP + "/mkdpmulti.py",
    media_tool=(_DP + "/mkdpmulti.py", "media"),
    selector_src=_SPIKE2 + "/codeselect", ensure_tool=_DP + "/ensuredpselect.sh",
    card_flag="--zip",
    image_exts=(".zip",),
    image_types=(("Big Lebowski updates", "*.zip"), ("All files", "*.*")),
    image_noun="update (.zip)",
    image_pick_title="Pick a Big Lebowski update (.zip) for the menu",
    out_ext=".zip", out_suffix=".zip", out_noun="update",
    out_label="Multi-boot update (.zip):",
    empty_path_text=("No update yet. Add the update zips below - the stock "
                     "version first - and the path fills itself in, or type "
                     "where the multi-boot zip (TBL-v9.xxxx.zip) should be written."),
    medium="USB stick", medium_needed="USB stick needed:", medium_holds="stick holds",
    flash_frame="Put it on a USB stick",
    flash_tick="Copy the update onto a USB stick",
    flash_detail=("Copy the finished zip onto a USB stick under its own name "
                  "(TBL-v9.xxxx.zip), install it with the service menu's USB "
                  "update, then select that version in Version Select. The "
                  "menu shows from then on; selecting another version takes "
                  "it away again."),
    build_flash_text="Build update…",
    overhead_label="The menu, its pictures and the launcher",
    sizes=(("8G", "8 GB"), ("16G", "16 GB"), ("32G", "32 GB"), ("64G", "64 GB")),
    fits_re=re.compile(r"fits USB\s+(\d+G)\s+stick size\s+\d+:\s+(YES|NO)\s*\(spare\s+(-?\d+)\)"),
    total_re=re.compile(r"^zip-size\s+(\d+)"),
    status_checks=(("card", "Update"), ("images", "Images"),
                   ("built", "Built"), ("ready", "Ready for the stick")),
    max_cards=7, groups=False, compact=False, machine_volume=False,
    # a TBL update has no clip or still the tools can take: 'auto' is none
    volume_default=50, volume_max=100, attract_clip=False,
    update=True, bypass=False, extract=True, read_card=False,
    recover_tip=(
        "Writes the added games in the loaded update back out as updates of their own. Use it when someone else "
        "built it and you don't have the games it was made from. The stock game isn't in the file, so get that one "
        "from Dutch Pinball. The menu's pictures and sounds are copied out beside them. Grayed out while every "
        "game's own update is already on this computer."),
    selector_default="/var/tmp/dpselect",
    selector_suffix="/dpselect", selector_binary="dpselect",
    preview_native=True, conf_font="/var/tmp/dpselect/font.ttf",
    root_steps=frozenset(),
    sound=True, scores_column=False, emulate=False, flash=False,
    tab_sub=("Several builds of The Big Lebowski on one machine, in one update "
             "zip, with a boot menu the machine shows on power-up."),
    add_choices=frozenset({"_add_image"}),
    update_file=True)

#: SPOOKY PINBALL (PAD-980): every Linux Spooky title starts /game/code/uptest/
#: main.x86_64 and installs an update into that folder, so ONE update of the title's
#: own kind carries the launcher as its main.x86_64, the menu, the primary build whole
#: and every other build's differences (tools/spooky_emu/mkspkmulti.py, MULTIBOOT.md).
#: Nothing needs root: the updates are read with Python (the GPG layers with gpg), and
#: the menu programs are built natively (ensurespkselect.sh), the static menu also
#: drawing the preview.
_SPK = "tools/spooky_emu"
SPOOKY = MultibootBackend(
    key="spooky", label="Spooky Pinball", machine_update=True, menu_network="own",
    tool_dir=_SPK, tool=_SPK + "/mkspkmulti.py",
    media_tool=(_SPK + "/mkspkmulti.py", "media"),
    selector_src=_SPIKE2 + "/codeselect", ensure_tool=_SPK + "/ensurespkselect.sh",
    card_flag="--update",
    image_exts=(".scooby", ".beetlejuice", ".looney", ".ed", ".pkg"),
    image_types=(("Spooky updates", "*.scooby *.beetlejuice *.looney *.ed *.pkg"), ("All files", "*.*")),
    image_noun="update",
    image_pick_title="Pick a Spooky game update for the menu",
    out_ext="", out_suffix="", out_noun="update",
    out_label="Multi-boot update:",
    empty_path_text=("No update yet. Add the updates below - the stock one first - and "
                     "the path fills itself in, or type the folder the multi-boot update "
                     "should be written to (it keeps the stock update's name)."),
    medium="USB stick", medium_needed="USB stick needed:", medium_holds="stick holds",
    flash_frame="Put it on a USB stick",
    flash_tick="Copy the update onto a USB stick",
    flash_detail=("Copy the finished update onto a USB stick under its own name and "
                  "install it the way every update of the game is installed. The menu "
                  "shows from the next power-up; installing any normal update later "
                  "takes it away again."),
    build_flash_text="Build update…",
    overhead_label="The menu, its pictures and the launcher",
    sizes=(("8G", "8 GB"), ("16G", "16 GB"), ("32G", "32 GB"), ("64G", "64 GB")),
    fits_re=re.compile(r"fits USB\s+(\d+G)\s+stick size\s+\d+:\s+(YES|NO)\s*\(spare\s+(-?\d+)\)"),
    total_re=re.compile(r"^upd-size\s+(\d+)"),
    status_checks=(("card", "Update"), ("images", "Images"),
                   ("built", "Built"), ("ready", "Ready for the stick")),
    max_cards=9, groups=False, compact=False, machine_volume=False,
    volume_default=50, volume_max=100, attract_clip=False,
    update=True, bypass=False, extract=True, read_card=False,
    recover_tip=_RECOVER_UPDATE,
    selector_default="/var/tmp/spkselect",
    selector_suffix="/spkselect", selector_binary="spkselect",
    preview_native=True, conf_font="/var/tmp/spkselect/font.ttf",
    root_steps=frozenset(),
    sound=True, scores_column=False, emulate=False, flash=False,
    tab_sub=("Several builds of one Spooky game on one machine, in one update, with a "
             "boot menu the machine shows on power-up."),
    add_choices=frozenset({"_add_image"}),
    update_file=True)

#: a Spooky update's file name -> the game (the title a fresh row starts with)
SPOOKY_EXT_NAMES = {".scooby": "Scooby-Doo", ".beetlejuice": "Beetlejuice",
                    ".looney": "Looney Tunes", ".ed": "Evil Dead"}


def _version_words(text):
    """"24.02.20" -> "Version 24.02.20"; "1.4.5 -my_mod" -> "Version 1.4.5 my mod"."""
    s = re.sub(r"[_\s]+", " ", text or "").strip(" -.")
    s = re.sub(r"\s+-\s*", " ", s)
    return "Version " + s if s[:1].isdigit() else s


def spooky_game_name(name):
    n = (name or "").lower()
    for ext, game in SPOOKY_EXT_NAMES.items():
        if n.endswith(ext):
            return game
    if n.startswith("rm-gamecode"):
        return "Rick and Morty"
    if n.startswith("ac-gamecode"):
        return "Alice Cooper's Nightmare Castle"
    if n.startswith("tcm-"):
        return "Texas Chainsaw Massacre"
    if "h78" in n:
        return "Halloween"
    if "um" in n and n.startswith("code"):
        return "Ultraman"
    return re.sub(r"\.[^.]*$", "", name or "")


#: AMERICAN PINBALL (PAD-2374): the machine's updater replaces the game's folder with
#: what the update holds, so ONE <title>-gamecode_<something>.pkg carries the first game
#: whole, the menu, and of every other version the files that differ; a few lines at the
#: top of the game's launcher ask the menu first (tools/ap_emu/mkapmulti.py, MULTIBOOT.md).
#: Every version keeps settings and scores of its own.  Nothing needs root.
_AP = "tools/ap_emu"
AP = MultibootBackend(
    key="ap", label="American Pinball", machine_update=True, carries_names=True, menu_network="own", keeps_apart=True,
    tool_dir=_AP, tool=_AP + "/mkapmulti.py",
    media_tool=(_AP + "/mkapmulti.py", "media"),
    selector_src=_SPIKE2 + "/codeselect", ensure_tool=_AP + "/ensureapselect.sh",
    card_flag="--pkg",
    image_exts=(".pkg",),
    image_types=(("American Pinball updates", "*.pkg"), ("All files", "*.*")),
    image_noun="update (.pkg)",
    image_pick_title="Pick an American Pinball update (.pkg) for the menu",
    out_ext=".pkg", out_suffix="_multi.pkg", out_noun="update",
    out_label="Multi-boot update (.pkg):",
    empty_path_text=("No update yet. Add the updates below and the path fills itself in, "
                     "or type where the multi-boot update should be written."),
    medium="USB stick", medium_needed="USB stick needed:", medium_holds="stick holds",
    flash_frame="Put it on a USB stick",
    flash_tick="Copy the update onto a USB stick",
    flash_detail=("Copy the finished update onto a USB stick as the only update there, and "
                  "run the machine's own code update. The menu shows from the next "
                  "power-up. Installing any normal update later takes it away again."),
    build_flash_text="Build update…",
    overhead_label="The menu, its pictures and the launcher",
    sizes=(("8G", "8 GB"), ("16G", "16 GB"), ("32G", "32 GB"), ("64G", "64 GB")),
    fits_re=re.compile(r"fits USB\s+(\d+G)\s+stick size\s+\d+:\s+(YES|NO)\s*\(spare\s+(-?\d+)\)"),
    total_re=re.compile(r"^zip-size\s+(\d+)"),
    status_checks=(("card", "Update"), ("images", "Images"),
                   ("built", "Built"), ("ready", "Ready for the stick")),
    max_cards=7, groups=False, compact=False, machine_volume=False,
    volume_default=50, volume_max=100, attract_clip=False,
    update=True, bypass=False, extract=True, read_card=False,
    recover_tip=_RECOVER_UPDATE,
    selector_default="/var/tmp/apselect",
    selector_suffix="/apselect", selector_binary="dpselect",
    preview_native=True, conf_font="/var/tmp/apselect/font.ttf",
    root_steps=frozenset(),
    sound=True, scores_column=False, emulate=False, flash=False,
    tab_sub=("Several versions of one American Pinball game on one machine, in one "
             "update, with a boot menu the machine shows on power-up."),
    add_choices=frozenset({"_add_image"}),
    update_file=True)

#: PINBALL BROTHERS (PAD-2374): Alien, ABBA and Queen start the folder /etc/pinball.conf
#: names, and an update is unpacked over the disk's root, so ONE pb<something>.upd carries
#: the first game whole, the menu in a folder of its own, and of every other version the
#: files that differ (tools/pbio_emu/mkpbmulti.py, MULTIBOOT.md).  Every version keeps
#: settings and scores of its own.  Nothing needs root.
_PB = "tools/pbio_emu"
PB = MultibootBackend(
    key="pb", label="Pinball Brothers", machine_update=True, carries_names=True, menu_network="own", keeps_apart=True,
    tool_dir=_PB, tool=_PB + "/mkpbmulti.py",
    media_tool=(_PB + "/mkpbmulti.py", "media"),
    selector_src=_SPIKE2 + "/codeselect", ensure_tool=_PB + "/ensurepbselect.sh",
    card_flag="--upd",
    image_exts=(".upd",),
    image_types=(("Pinball Brothers updates", "*.upd"), ("All files", "*.*")),
    image_noun="update (.upd)",
    image_pick_title="Pick a Pinball Brothers update (.upd) for the menu",
    out_ext=".upd", out_suffix="_multi.upd", out_noun="update",
    out_label="Multi-boot update (.upd):",
    empty_path_text=("No update yet. Add the updates below, a whole one first, and the path "
                     "fills itself in, or type where the multi-boot update should be written."),
    medium="USB stick", medium_needed="USB stick needed:", medium_holds="stick holds",
    flash_frame="Put it on a USB stick",
    flash_tick="Copy the update onto a USB stick",
    flash_detail=("Copy the finished update onto a USB stick as the only .upd file there, "
                  "plug it into the machine and switch it on. The menu shows from then "
                  "on, and it stays when you install a normal update later."),
    build_flash_text="Build update…",
    overhead_label="The menu, its pictures and the launcher",
    sizes=(("8G", "8 GB"), ("16G", "16 GB"), ("32G", "32 GB"), ("64G", "64 GB")),
    fits_re=re.compile(r"fits USB\s+(\d+G)\s+stick size\s+\d+:\s+(YES|NO)\s*\(spare\s+(-?\d+)\)"),
    total_re=re.compile(r"^zip-size\s+(\d+)"),
    status_checks=(("card", "Update"), ("images", "Images"),
                   ("built", "Built"), ("ready", "Ready for the stick")),
    max_cards=7, groups=False, compact=False, machine_volume=False,
    volume_default=50, volume_max=100, attract_clip=False,
    update=True, bypass=False, extract=True, read_card=False,
    recover_tip=_RECOVER_FIRST,
    selector_default="/var/tmp/pbselect",
    selector_suffix="/pbselect", selector_binary="dpselect",
    preview_native=True, conf_font="/var/tmp/pbselect/font.ttf",
    root_steps=frozenset(),
    sound=True, scores_column=False, emulate=False, flash=False,
    tab_sub=("Several versions of one Pinball Brothers game on one machine, in one "
             "update, with a boot menu the machine shows on power-up."),
    add_choices=frozenset({"_add_image"}),
    update_file=True)

#: an American Pinball update's name is <this>-gamecode_<version>.pkg -> the game
AP_GAME_NAMES = {"lov": "Legends of Valhalla", "hotwheels": "Hot Wheels", "okto": "Oktoberfest",
                 "tank": "Galactic Tank Force", "bbq": "Barry-O's BBQ", "houdini": "Houdini"}

#: STERN SPIKE 3 (PAD-1263): a Spike 3 machine runs /games/game off its
#: encrypted games partition, so a multi-boot card is image 0's card with every
#: image's games tree in that partition (/games/pad/imgN) and /games/game the
#: menu's hook, which binds the chosen tree over /games; the signed boot
#: partition and the rootfs stay image 0's (tools/spike3_emu/mks3multi.py,
#: MULTIBOOT.md).  Building maps the card through dm-crypt with the user's own
#: key, so build / verify / inject run as root.  The menu reads the flippers,
#: START and ACTION off the node bus (PAD-2796) and the coin door's buttons, and starts the cabinet's amplifier itself, as the
#: game does (PAD-2793); the preview draws with a native build of the same menu.
_S3 = "tools/spike3_emu"
S3 = MultibootBackend(
    key="s3", label="Stern Spike 3", menu_network="pad",
    tool_dir=_S3, tool=_S3 + "/mks3multi.py",
    media_tool=(_S3 + "/mks3multi.py", "media"),
    selector_src=_SPIKE2 + "/codeselect", ensure_tool=_S3 + "/ensures3select.sh",
    card_flag="--card",
    image_exts=(".raw", ".img"),
    image_types=(("Spike 3 card images", "*.raw *.img"), ("All files", "*.*")),
    image_noun="card image", image_pick_title="Pick a Spike 3 card image for the card",
    out_ext=".raw", out_suffix=".multi.raw", out_noun="card",
    out_label="Multi-boot card image:",
    empty_path_text=("No card yet. Add the Spike 3 card images below - the "
                     "path fills itself in from the first one - or type where "
                     "the card should be written."),
    medium="SD card", medium_needed="SD card needed:", medium_holds="card holds",
    flash_frame="Flash to an SD card",
    flash_tick="Write the card onto an SD card (you pick which card next)",
    flash_detail=("WHICH SD CARD? You pick it in the next dialog: Start opens "
                  "the SD-card picker the Write tab uses, and nothing is written "
                  "to any card until you have chosen one there and confirmed. "
                  "A Spike 3 card image is 64 GB, or bigger if the first image "
                  "was built for a bigger SD card, and the card has to be at "
                  "least that big. Writing it takes a while. The machine's own boot "
                  "and system partitions are the first image's, unchanged: only "
                  "the games partition carries the other images and the menu."),
    build_flash_text="Build / flash card…",
    overhead_label="The menu and its pictures",
    sizes=(("64G", "64 GB"), ("128G", "128 GB"), ("256G", "256 GB")),
    fits_re=re.compile(r"fits SD\s+(\d+G)\s+card size\s+\d+:\s+(YES|NO)\s*\(spare\s+(-?\d+)\)"),
    total_re=re.compile(r"^card-size\s+(\d+)"),
    status_checks=(("card", "Card image"), ("images", "Images"),
                   ("built", "Built"), ("ready", "Ready to flash")),
    # PAD-2148: compact - a file more than one games tree has is kept once (hard links)
    max_cards=9, groups=False, compact=True, machine_volume=False,
    volume_default=50, volume_max=100, attract_clip=False,
    # PAD-2148: a loaded card is updated in place (only the trees that changed), its images recovered as
    # cards of their own, and a card read off the SD card whole (its menu is in the encrypted games
    # partition).  No validator bypass: each image is checked against its own game's file list, which
    # names only its own tree, so a multi-boot card passes as it is.
    update=True, bypass=False, extract=True, read_card=True,
    selector_default="/var/tmp/s3select",
    selector_suffix="/s3select", selector_binary="s3select",
    preview_native=True, conf_font="/var/tmp/s3select/font.ttf",
    root_steps=frozenset(("selector", "build", "verify", "inject", "update", "extract")),
    # PAD-2148: own_settings - the menu's hook binds an image's own /data/nv store over the title's
    sound=True, scores_column=True, own_settings=True, own_stores=True, emulate=True, flash=True,
    tab_sub=("Several Spike 3 game images on one SD card, with a boot menu the "
             "machine shows on power-up."),
    add_choices=frozenset({"_add_image"}),
    # PAD-1325: a card of editions (each Written with EDITION in its menu) boots by the setting
    editions=True,
    # PAD-2380: the test card's screens in this menu too, at the machine's own screen size; no hardware
    # clips, as on a Spike 3 test card
    test_entry=True, test_sounds=True, test_screen="1920x1080",
    own_tool=True)

#: A STERN SPIKE 1 CARD OF SEVERAL VERSIONS (PAD-2514): a game and its rethemes on one card, with a menu on the
#: machine's own dots before the game starts (tools/spike1_emu/mks1multi.py, MULTIBOOT.md).
_DOT_CARD = dict(
    own_tool=True, words_only=True, card_flag="--card", out_ext=".img", out_suffix=".multi.img", out_noun="card",
    out_label="Multi-boot card image:",
    medium="SD card", medium_needed="SD card needed:", medium_holds="card holds",
    flash_frame="Flash to an SD card",
    flash_tick="Write the card onto an SD card (you pick which card next)",
    build_flash_text="Build / flash card…",
    overhead_label="The menu",
    sizes=(("4G", "4 GB"), ("8G", "8 GB"), ("16G", "16 GB"), ("32G", "32 GB")),
    fits_re=re.compile(r"fits SD\s+(\d+G)\s+card size\s+\d+:\s+(YES|NO)\s*\(spare\s+(-?\d+)\)"),
    total_re=re.compile(r"^card-size\s+(\d+)"),
    status_checks=(("card", "Card image"), ("images", "Images"),
                   ("built", "Built"), ("ready", "Ready to flash")),
    max_cards=7, groups=False, compact=False, machine_volume=False,
    volume_default=50, volume_max=100, attract_clip=False,
    update=True, bypass=False, extract=True, read_card=False,
    recover_tip=_RECOVER_CARD,
    selector_src=_SPIKE2 + "/codeselect",
    selector_default="", selector_suffix="", selector_binary="", preview_native=True, conf_font="",
    root_steps=frozenset(("build", "inject", "update", "extract")),
    sound=False, scores_column=False, own_settings=False, emulate=True, flash=True,
    add_choices=frozenset({"_add_image"}))
_S1 = "tools/spike1_emu"
S1 = MultibootBackend(
    key="s1", label="Stern Spike 1", keeps_apart=True,
    tool_dir=_S1, tool=_S1 + "/mks1multi.py", media_tool=(_S1 + "/mks1multi.py", "media"),
    ensure_tool=_S1 + "/mks1multi.py",
    image_exts=(".iso", ".img", ".raw"),
    image_types=(("Spike 1 card images", "*.iso *.img *.raw"), ("All files", "*.*")),
    image_noun="card image", image_pick_title="Pick a Spike 1 card image for the card",
    empty_path_text=("No card yet. Add the Spike 1 card images below and the path fills itself in, "
                     "or type where the card should be written."),
    flash_detail=("You pick the SD card in the next dialog, and nothing is written before you "
                  "confirm there. Put the card in the machine in place of its own, and keep "
                  "the original as it is."),
    tab_sub=("Several versions of one Spike 1 game on one SD card, with a menu on the "
             "machine's dot display at power-up."),
    **_DOT_CARD)
#: ...AND A CHICAGO GAMING REMAKE'S INSTALLER CARD (PAD-2514, tools/cgc_emu/mkcgcmulti.py)
_CGC = "tools/cgc_emu"
CGC = MultibootBackend(
    key="cgc", label="Chicago Gaming", menu_network="own", keeps_apart=True,
    tool_dir=_CGC, tool=_CGC + "/mkcgcmulti.py", media_tool=(_CGC + "/mkcgcmulti.py", "media"),
    ensure_tool=_CGC + "/mkcgcmulti.py",
    image_exts=(".img", ".raw"),
    image_types=(("Chicago Gaming installer cards", "*.img *.raw"), ("All files", "*.*")),
    image_noun="installer card image", image_pick_title="Pick a Chicago Gaming installer card image",
    empty_path_text=("No card yet. Add the installer card images below and the path fills itself in, "
                     "or type where the card should be written."),
    flash_detail=("You pick the SD card in the next dialog, and nothing is written before you "
                  "confirm there. Install it on the machine as you would an update from "
                  "Chicago Gaming."),
    tab_sub=("Several versions of one Chicago Gaming remake on one installer card, with a menu "
             "on the machine's display at power-up."),
    **_DOT_CARD)

BACKENDS = {S1.key: S1, CGC.key: CGC, STERN.key: STERN, JJP.key: JJP, BOF.key: BOF, DP.key: DP, SPOOKY.key: SPOOKY,
            S3.key: S3, AP.key: AP, PB.key: PB}


def backend_for(what):
    """The backend for a key (``'jjp'``), a form (its ``platform``), a
    backend itself, or nothing - Stern, the tab's original platform."""
    if isinstance(what, MultibootBackend):
        return what
    key = what if isinstance(what, str) else getattr(what, "platform", None)
    return BACKENDS.get((key or "stern").strip().lower(), STERN)
