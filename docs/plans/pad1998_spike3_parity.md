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

## Still open (next run: take them in this order)

1. **Settings editor** (`settings_editor`). `explorer.adjustment_table` needs
   `wide_ok`, and the save path has to rebuild the Spike 3 game program through
   spike3_write / spike3_menu (the ELF rewrite PAD-1321 already does for menu
   rows), not Spike 2's in-place patch.
2. **Direct SD card read / identify / read card image** (`direct_ssd`,
   `identify_card`, `read_card_image`). Needs RawDeviceFile under
   `spike3_card.open_games`. Extract first; read_card_image only matters once
   direct_ssd is on.
3. **Mode-family items left out on Spike 3** (docs/plans/spike3_modes.md):
   co-op, handicaps and picture settings (64-bit work), stock mode tables
   (`stock_modes` has no Spike 3 builds), and the Video modes tab's mode-clip
   reader (`clip_modes.read_card` is Spike 2 only; `_m_kick` skips Spike 3).
