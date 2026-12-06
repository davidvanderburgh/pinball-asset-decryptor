# PAD-1932 experiments (ephemeral one-offs, kept for the record)

Throwaway scripts from the PAD-1932 GnR un-dongle investigation, preserved
verbatim so the path is reproducible. These are NOT maintained tooling: they
hardcode rig paths (`/var/tmp/jjp_run`, `/jjpe/temp`) and run on the JJP rig
(WSL, root) against a live keyed GnR process. See `../UNDONGLE_FINDINGS.md` for
the narrative and the conclusion (a key-free binary is infeasible).

**ELF / dynamic / recon**
- `maps_recon.py`, `inspect.py`, `dump_dynamic.py` - process map + DYNAMIC recon
- `parse_game_dynsym.py`, `rela_check.py`, `reloc_types.py` - the game's own relocs
- `entropy_hist.py` - the bimodal page-entropy measurement that decides undongle

**GOT analysis + the preinit filler**
- `got_analyze.py`, `got_map.py`, `got_table.py`, `got_table_wide.py`,
  `got_table_full.py` - map the envelope GOT (0xcb7000) and capture base+offset
  per slot
- `decide.py` - classify each slot (library vs absolute)
- `gen_filler.py` - freestanding DT_PREINIT_ARRAY GOT-filler (raw syscalls) with a
  SIGSEGV tracer; `gen_shim.py` - the earlier libc-constructor variant
- `patch_elf.py` - inject the payload PT_LOAD + DT_PREINIT_ARRAY into the ELF
- `link.ld` - linker script placing the payload at 0x3000000
- `marker.c` - minimal load-order probe

**Runtime data regions (the wall)**
- `analyze_data_regions.py` - which GOT slots point at anon/heap, not code/libs
- `region_map.py` - the 4 GB / 213-region proof

**Rig boot drivers**
- `warmdump.sh` - boot keyed, warm to attract, dump `/proc/mem`
- `keyless_boot.sh`, `keyless_boot2.sh`, `keyless_boot3.sh`, `keyless_boot_pre.sh`
  - boot the rebuilt-binary variants
- `keyed_boot_custom.sh`, `reboot_keyed.sh` - keyed control runs
- `keywait.sh`, `rigwait.sh`, `lddbg.sh` - key/rig wait and ld-debug helpers

**Notes (chronological)**
- `gnr_undongle_ticket.md`, `pad1932_note1.md`, `pad1932_wall.md`

Not kept here: compiled outputs (`padfiller.bin`/`.elf`, `marker.bin`/`.elf`),
regenerable from `gen_filler.py` + `link.ld` and `marker.c`.
