# PAD-2159: the Text tab on every maker that can take it

The Text tab (`caps.replace_text`, `core/text_manifest`, `text/strings.tsv`)
lists the lines a game shows and puts edited ones back at Write. PAD-2159
set out to offer it everywhere it can work, and to say in the code why it
can't where it doesn't.

## Where it works

| Maker / games | Where the words are | Module | Grow? | Proven on |
|---|---|---|---|---|
| Stern SAM | the PinMAME ROM | `stern/sam_text` | no | TRON on libpinmame |
| Stern Spike, Godot titles | game program / Godot resources | `stern` | as before | (before this ticket) |
| Pinball Brothers | game programs | `pb` | as before | (PAD-1732) |
| Spooky (Unity) | the game's DLLs | `spooky/unity_text` | yes | Scooby-Doo on the Spooky rig |
| Barrels of Fun (Godot) | Godot scripts/scenes | `stern/godot_text` | yes | Winchester on the BoF rig |
| American Pinball, Python 3 | asset defs JSON + game source | `ap/ap_text` | yes | Barry-O's BBQ on the AP rig |
| American Pinball, Python 2.7 (Hot Wheels, Houdini, Oktoberfest, Valhalla) | `.pyc` constants | `core/py27_text` via `ap_text` | yes | Houdini on the AP rig |
| CGC WPC remakes (MM, AFM, Monster Bash) | the WPC game ROM | `cgc/wpc_text` | no (16-bit pointers, checksum kept) | Monster Bash on the CGC rig |
| CGC Cactus Canyon | `.rodata` of the ARM `pin` program | `cgc/pin_text` | no (room = text + its padding) | Cactus Canyon on the CGC rig |
| CGC Pulp Fiction | the same, its service/test screens only (in-play words are pictures in `pin`) | `cgc/pin_text` | no | edit checked on 1.02's own `pin`: 21 bytes in place, every pointer still on a line start; no PF rig exists |
| Pedretti TOTAN Remake | `.rodata` of the aarch64 `update/pp` (the CGC engine), reached by adrp+add pairs and relocations | `pedretti/pp_text` | no (room = text + its padding; lines the code copies with plain loads are left out) | 0.9.92's own `pp`: 3,379 lines, Extract then Write, 2 lines changed in place (53 bytes), every line still where it was, only `pp` differs in the update zip. A second check with GNU `aarch64-linux-gnu-objdump` and `readelf` (not PAD's own reader) found each changed line reached by exactly one code reference, at its start, with no code reference or relocation inside it. The program was not run: it needs `libscorbit_sdk`, which only the Pi image has, plus the Pi's hardware, and there is no Pedretti rig |
| Dutch Pinball TBL, Bride of Pinbot 2.0 | Python 2.7 code in the PyInstaller PYZ | `dp/tbl_text` | yes (PYZ and CArchive rebuilt) | TBL 1.15 on the DP rig; BOP2 1.21: 98 lines, an edited build boots exactly as far as stock (BOP2 can't reach attract on a PC: its launcher art is only on the machine's disk, see `tools/dp_emu/README.md`) |

Proof shots: `work/artifacts/PAD-2159/` (`*_rig.png`, `*_text.png`).

The CGC scanners keep a row only if it has a word (three letters in a row)
once its codes are out, which drops lamp and switch tags (`GI3G`, `PL4.3`)
and all-code strings (`%R2OA`).

BOP2's older PyInstaller keeps its module offsets as Python 2 longs, which
`core/py27_text` misread until PAD-2159's second round, so BOP2 had no rows.

## Where it doesn't, and why

- **JJP**: the game is a native ELF sealed by Sentinel LDK, its string
  literals included. Its words in pictures are on the Images tab.
- **Williams** (classic WPC/System 11 ROMs): extract-only, there is no Write.
- **Pedretti Funhouse 2.0**: the game checks its files, so Write takes
  sounds only (TOTAN Remake has the Text tab, above).
- **Dutch Pinball AAIW**: the native game lives under `/opt` on the disk
  image and never comes into a project.

## How the Python 2.7 editor works (AP and DP)

`core/py27_text` reads 2.7 marshal, follows each code object's bytecode to
the constants a display call (`set_text`, `show_message`, `label_text`, ...)
or a text-named field takes, and splices a new marshal string in place.
Strings carry their own length and nothing points at byte offsets, so a
line may grow. Interned strings are left alone (later `R` records count
them).

For DP, `dp/tbl_text` opens the CArchive (the cookie `MEI\x0c\x0b\x0a\x0b\x0e`
at the end), reads the PYZ's marshal table of contents, and on Write
recompresses the edited modules, writes a fresh PYZ and table, and moves
every CArchive entry after the PYZ plus the table and the cookie by the size
difference. PyInstaller's own `ZlibArchiveReader` (taken from the game)
loads all 913 modules of a rebuilt TBL 1.15.
