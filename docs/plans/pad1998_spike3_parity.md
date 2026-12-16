# PAD-1998: Spike 3 feature parity with Spike 2

The ticket: "Stern spike 3 modes tab is missing. Also do a parity check with
spike 2. We should have parity of features for all games."

Method: diff the Stern plugin's `_SPIKE2_CAPS` against `_SPIKE3_CAPS`
(`plugins/stern/manufacturer.py`), then for each flag Spike 3 lacked, find out
if the code behind it can read or write a Spike 3 card. Real-card proofs use
the library cards in `D:\Pinball\images\Stern\spike3` with
`PAD_SPIKE3_KEYFILE=C:/Users/david/.pad/spike3_padkeys.json`.

## Done (on ticket/PAD-1998)

| Spike 2 feature | Spike 3 now | Proof |
|---|---|---|
| Modes, Attract, Video modes, Play options, Service menu, Expression lights tabs | `modes=True` (the tabs already had Spike 3 paths: spike3_modes, Try it) | `tests/test_pad1998_spike3_mode_tabs.py`, shots |
| Visual Pinball tab | the gate no longer excludes Spike 3 (PAD-1560 bridge) | `tests/test_webui_emulate_spike3.py` |
| Build / flash dialog | `flash_image=True`; keep-data, menu-only and network options off (properties) | `tests/test_webui_write.py` (spike3 param) |
| Replacement loudness matched to stock, per-clip Level, profiles, balancing | `spike3_write._level_to_stock` (engine._fit_level), `audio_level_offset=True` | `tests/test_spike3_write.py` |
| Video quality report, source search | `engine.open_card_reader` unlocks the games volume | Fallout LE 0.82: 1073 clips, 29 s |
| Compare: Adjustments | `compare._firmware_tables` reads 64-bit programs; `info._game_elf_bytes` takes `<title>/game`, not the spike_menu program beside image.bin (Info tab too) | Fallout LE 0.81 -> 0.82: 435 -> 421 settings, 16 added |
| Compare: High scores | `high_scores` walks 8-byte records (stride 0x40) and needs plain-text initials on 64-bit | all 7 library titles start at GRAND CHAMPION; Fallout 0.81 -> 0.82: 70 -> 79 places; `artifacts/PAD-1998/compare_high_scores_fallout_081_082.txt` |
| Length-prefixed sound names | `spike3_sound.wav_name(duration_names)`, both extract pipelines | `test_length_prefixed_names_extract_and_write_back` |
| Default Settings tab (settings editor) | `settings_editor=True`; the tab reads the 64-bit program (`wide_ok`); a build bakes defaults, ranges and high-score names in place through the encrypted games volume (`spike3_settings.bake`: the title's program and a modes card's `game.pad`, `.sidx` refreshed, `send_ranges` extended). PAD-2154: start volume on all nine titles and the menu reveal on Pokemon LE/Pro; coin door, final wizard and topper stay Spike 2 only: no Spike 3 build has a cut coin door, a game-ending final wizard or a topper-gated feature (docs/plans/pad2154_spike3_menu_patches.md) | Fallout LE 0.82 copy: Compare shows AD_BALLS_PER_GAME 3 -> 5, AD_FREE_PLAY 0 -> 1, GRAND CHAMPION FLN -> PAD; 0 stale `.sidx` records of 2918 (`artifacts/PAD-1998/spike3_settings_bake_proof.txt`). Note: a name string the linker shares (Fallout's co-op GC P1 uses the same FLN/FLYNN) changes with it, as on Spike 2 |
| SD card in the reader: direct extract, card line, save card as image | `direct_ssd`, `identify_card`, `read_card_image`; `spike3.open_card_file` (RawDeviceFile for a device) under `is_spike3_card` / `open_games`; `spike3_card.identify` names the game off the games volume; picking a drive switches the era (`card_era`) and keeps the picked card. Writing in place onto the card stays off (`direct_ssd_write`): a Spike 3 Write builds an image for Build / flash | Fallout LE 0.82 read as a device: "Fallout LE (Spike 3) 0.82.0", 308 images extracted (`artifacts/PAD-1998/spike3_direct_sd_extract_proof.txt`); tests in `test_pad1998_spike3_mode_tabs.py`, `test_webui_extract.py::test_stern_eras` |

## Still open

Picture settings need nothing: `picture_settings.OFFERED` is False, so no card
of either era offers them.

1. **Mode-family items left out on Spike 3**: split into their own tickets.
   They all need the program analyser (`stock_scan`) ported to 64-bit first.
   - PAD-2000: 64-bit program analyser, plus the Video modes tab's mode-clip reader.
   - PAD-2001: stock mode tables (waits on PAD-2000).
   - PAD-2002: co-op play: done, the start menu's CO-OP PLAY and TEAM PLAY on all eight programs, and the end-of-game awards and the characters (general powers, picked on the top line). Still left out: the picture cards and co-op videos (Spike 3's screens not found). See spike3_modes.md.
   - PAD-2003: handicaps (waits on PAD-2000).
