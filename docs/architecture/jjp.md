# Jersey Jack Pinball (`jjp`) — Architecture

> JJP games ship as a Clonezilla `.iso` containing a gzip-split [partclone](https://partclone.org) image of an **ext4** game partition. Inside that filesystem the asset tree (`edata/`) is per-file XOR-encrypted with a path-keyed PRNG keystream, and a `fl.dat` manifest holds, for every file, a random-filler size plus two CRC32 checksums (encrypted-on-disk + decrypted-content). Extract decrypts the tree to loose PNG/WAV/OGG files; Write re-encrypts modified files using **CRC32 forgery** so the doctored bytes still satisfy `fl.dat`'s checksums *without rewriting `fl.dat`*. Everything Linux-side (partclone, debugfs, xorriso) runs through a platform executor (WSL on Windows, Docker on macOS, native on Linux). A separate **Direct-SSD** path reads/writes the physical game SSD with no ISO intermediate.

## At a glance

- **Plugin dir:** `pinball_decryptor/plugins/jjp/`
- **Key / display:** `jjp` / "Jersey Jack Pinball" — [manufacturer.py:163](../../pinball_decryptor/plugins/jjp/manufacturer.py#L163)
- **Registration order:** 5th of 8 (`pb, ap, spooky, bof, jjp, cgc, williams, dp`) — [registry.py:19](../../pinball_decryptor/core/registry.py#L19)

### Supported games

The GUI "Detected:" badge is driven by `GAME_DB`, a superset of the runtime-detected `config.KNOWN_GAMES`. Every entry is marked `supported: True`; detection is a case-insensitive substring match of `filename_prefixes` against the ISO basename — [games.py:11](../../pinball_decryptor/plugins/jjp/games.py#L11).

| key | display | supported? | notes |
|-----|---------|------------|-------|
| `wonka` | Willy Wonka & the Chocolate Factory | yes | prefix `wonka` |
| `guns_n_roses` | Guns N' Roses | yes | prefixes `gunsnroses`, `gnr` |
| `elton_john` | Elton John | yes | prefixes `eltonjohn`, `elton` |
| `the_hobbit` | The Hobbit | yes | prefix `hobbit` |
| `the_godfather` | The Godfather | yes | prefix `godfather` |
| `avatar` | Avatar | yes | prefix `avatar` |
| `sonic` | Sonic the Hedgehog | detect only | prefix `sonic`; assets do **not** decrypt yet — see below |
| `pirates_of_the_caribbean` | Pirates of the Caribbean | yes | prefixes `pirates`, `potc` |
| `wizard_of_oz` | The Wizard of Oz | yes | prefixes `wizardofoz`, `woz` |
| `toy_story` | Toy Story 4 | yes | prefix `toystory` |
| `dialed_in` | Dialed In! | yes | prefix `dialedin` |
| `harry_potter` | Harry Potter | yes | prefix `harrypotter` |

Only the first six appear in `config.KNOWN_GAMES` (the names the runtime decryptor maps inside the mounted filesystem). That table is a verbatim upstream lift the regression check pins byte-for-byte ([verify_no_upstream_regression.py:143](../../tests/verify_no_upstream_regression.py#L143)), so new titles go in `GAME_DB` only — `KNOWN_GAMES` is just a fast path for the Direct-SSD `debugfs` probe, which falls back to listing `/jjpe/gen1` when no name matches ([pipeline.py:5977](../../pinball_decryptor/plugins/jjp/pipeline.py#L5977)). The others light the badge from the filename but still decrypt via the generic dongle-free path (the crypto is game-independent — the file *path* is the key). The standalone pipeline auto-detects the actual game folder from the mount regardless of `GAME_DB`.

#### Sonic: a new asset encryption (unsolved as of 2026-07-21)

`Sonic-v00.925.iso` mounts, detects and walks fine (16,207 files under `/jjpe/gen1/Sonic/edata`), but **not one asset decrypts**. Measured on the mounted image:

- Every encrypted file — all 16,440 across `edata` *and* the shared `ecoredata` tree — has a size that is an exact multiple of 8. The old container has no such alignment (filler + content + 4-byte CRC suffix lands anywhere). `fl.dat` itself is *not* 8-aligned, so it sits outside whatever the new wrapper is.
- 1,680 combinations of key-path derivation × seeding mode (`set_seeds_for_crypto` / `set_seeds_for_filler`, absolute/relative/case-folded/backslashed paths) produce zero magic-byte hits across 27 sample files spanning png/jpg/wav/ogg/webm/ttf.
- The failure is not title-scoped: the shared `ecoredata` tree, whose paths are identical across JJP titles, is equally undecryptable on this card.
- Not a block cipher in ECB — zero repeated 16-byte blocks in 33 MB WAVs — and not a global keystream: assuming the magic sits at any fixed offset (0/4/8/16/32/64) yields a different implied keystream for every file, so the key is still per-file.
- The `game` ELF is still Sentinel/HASP-wrapped (`strings` shows the LDK runtime), so the routine is not statically visible — the same reason the original scheme had to be recovered from memory dumps.

Recovering a *dongle-free* Python reimplementation needs the original dynamic-analysis approach against the Sonic binary. Until then the plugin detects the title, and both the ISO and Direct-SSD dongle-free decrypt phases fail loudly rather than reporting a complete run over an empty folder ([pipeline.py](../../pinball_decryptor/plugins/jjp/pipeline.py) `_nothing_decrypted_message`). `full_dump` (the Extract tab's **File System** box) still works — the unencrypted side of the card is unaffected.

But a title that isn't supported dongle-free **can still be extracted with its matching HASP dongle** — see *Dongle-decrypt extract* below.

### Dongle-decrypt extract (`dongle_extract` capability)

The advanced **"Decrypt using the game's HASP dongle"** checkbox on the Extract tab (JJP only, off by default) routes an ISO extract through the original dongle-bearing pipeline ([`DecryptionPipeline`](../../pinball_decryptor/plugins/jjp/pipeline.py), phases `Extract / Mount / Chroot / Dongle / Compile / Decrypt / Copy / Cleanup`). It runs the game's own binary under an `LD_PRELOAD` shim ([`resources.py`](../../pinball_decryptor/plugins/jjp/resources.py) `DECRYPT_C_SOURCE`) that overrides `al_install_system`, resolves the game's own crypto functions via `dlsym` (`jcrypt_rand64`, `jcrypt_set_seeds_for_crypto`, `dongle_decrypt_buffer`, `fm_process_filelist`), and drives them to decrypt every asset — `fl.dat` itself is decrypted by the dongle. Because it calls the game's **own** `rand64`, it works **regardless of how the cipher changed** (this is exactly how Sonic can be extracted), as long as the matching dongle is present.

- Windows/WSL only (needs `usbipd` USB passthrough; the pipeline binds + attaches the key itself). A key in **another PC** is attached over USB/IP from inside WSL instead (Emulate > Security key; [`remote_key.py`](../../pinball_decryptor/plugins/jjp/remote_key.py), PAD-529): `_phase_dongle`, `_reattach_dongle` and both cleanup sites branch on it, and cleanup gives back only this run's lease, so it never detaches a key an emulator run is using. See [tools/jjp_emu/README.md](../../tools/jjp_emu/README.md#the-key-on-another-pc-usbip-pad-529). Each JJP title has its **own Sentinel vendor code** — a mismatched dongle fails with `H0007`, so a Sonic extract needs a Sonic dongle.
- **Needs a working C toolchain in WSL** (the shims above are compiled at runtime). `_ensure_compiler` ([pipeline.py](../../pinball_decryptor/plugins/jjp/pipeline.py)) proves it by actually compiling a throwaway file *before* the extract starts, and installs `gcc libc6-dev` itself if that fails. `which gcc` is deliberately not the test: Ubuntu's `gcc` package only **recommends** `libc6-dev`, so a WSL installed without recommended packages has the driver with none of its headers and every compile dies on `stdio.h: No such file or directory` — five phases in, after the extract and the dongle handshake (a tester's Sonic extract, 2026-07-28).
- **Developer capture** ([pipeline.py](../../pinball_decryptor/plugins/jjp/pipeline.py) `DEV_CAPTURE_C_SOURCE` / `_phase_dev_capture`): because a dongle extract has the game's decrypted crypto in memory, a second fast `LD_PRELOAD` pass dumps `jcrypt_rand64` / `jcrypt_set_seeds_for_crypto` (read under a SIGSEGV guard) into `crypto_capture_<game>.tar.gz` in the output folder. That artifact is what a developer needs to reverse the new cipher and add **dongle-free** support for everyone. It never fails the extract — the assets are already decrypted by then.

### Input extensions / InputSpec

- `InputSpec(label="JJP game ISOs", extensions=(".iso",))` — [manufacturer.py:179](../../pinball_decryptor/plugins/jjp/manufacturer.py#L179)
- Direct-SSD mode swaps the file picker for a drive picker; the "input" is then an OS-native physical-disk path (`\\.\PHYSICALDRIVEn` / `/dev/diskN` / `/dev/sdX`).

### Capabilities

`Capabilities(...)` — [manufacturer.py:166](../../pinball_decryptor/plugins/jjp/manufacturer.py#L166):

| flag | value | meaning |
|------|-------|---------|
| `extract` | True | Decrypt an ISO → loose assets |
| `write` | True | Re-encrypt modified assets and rebuild the ISO |
| `modpack` | True | Export/import a delta ZIP of only-changed files (`export_mod_pack` / `import_mod_pack`) |
| `apply_delta` | False | No upstream delta-update concept |
| `iso` | True | Input is an ISO container |
| `direct_ssd` | True | Read/write the physical game SSD directly — surfaces the "From ISO / From SSD" radio on Extract + Write |
| `dongle_extract` | True | Advanced "Decrypt using the game's HASP dongle" Extract checkbox — runs the game under an `LD_PRELOAD` shim so it decrypts itself via the plugged-in key (works for a title whose cipher isn't RE'd yet, e.g. Sonic). Windows/WSL only. See *Dongle-decrypt extract* above |
| `asset_filters` | True | Graphics / Sounds / File System checkboxes → `extract_graphics` / `extract_sounds` / `full_dump` |
| `replace_image` | True | Replace-Images tab (PAD-1612) over every extract folder but `system/` (`image_slot_dirs`). No `scenes`: the Scenes tab, Fonts… and Group by scene stay Stern's. On a pinned (scheme 3) slot `fit_picture_to_size` pads a PNG (tEXt) or JPEG (COM segments), squeezing it with `core.image.recompress_image_to_size` first when it is bigger |
| `replace_audio` | True | Replace-Audio tab scans the extract for loose `.wav`/`.ogg` slots |
| `jjp_modes` | True | The Modes tab's JJP editor (PAD-1350, `webui/modes_jjp.py` + `plugins/jjp/custom_modes.py`): custom modes for the JJP mode SDK per title, every name picked from the title's port report, checked as the build checks, built into the stock install ISO by `tools/jjp_emu/mkjjpmodes.py build` as root in WSL. See `tools/jjp_emu/MODES.md` |

`audio_slot_dirs()` is not overridden, so Replace-Audio scans the whole extract for loose `.wav`/`.ogg` (registry default returns `None`) — [registry.py:283](../../pinball_decryptor/core/registry.py#L283).

### Prerequisites

Probed inside the executor (WSL/Docker/native) — [manufacturer.py:197](../../pinball_decryptor/plugins/jjp/manufacturer.py#L197), checked again per-run by `check_prerequisites` — [pipeline.py:8345](../../pinball_decryptor/plugins/jjp/pipeline.py#L8345):

| tool | where | why |
|------|-------|-----|
| `partclone` (`partclone.ext4`) | wsl/container | compress/decompress the ext4 partition image in/out of the ISO |
| `debugfs` (`e2fsprogs`) | wsl/container/native | read & write files in the ext4 image **without mounting** (Write path) |
| `xorriso` | wsl/container | splice new partition chunks into the original ISO; fallback ISO extraction when loop mounts fail |
| `pigz` | wsl/container | parallel gzip — speeds the partclone re-compress when a Write packs the long way (falls back to `gzip`) |
| `ffmpeg` | wsl/container | audio sample-rate / OGG conversion during Write |

The host backend itself (WSL2 / Docker Desktop / native sudo) is the implicit top-level prereq — [config.py:139](../../pinball_decryptor/plugins/jjp/config.py#L139). A bundled `partclone_to_raw.py` pure-Python decoder is the *primary* ISO→raw method, so `partclone` is only needed for the Write re-compress in practice — [pipeline.py:672](../../pinball_decryptor/plugins/jjp/pipeline.py#L672).

### Phase labels

- **ISO Extract:** `Extract → Mount → Decrypt → Cleanup` — [config.py:98](../../pinball_decryptor/plugins/jjp/config.py#L98) / [manufacturer.py:186](../../pinball_decryptor/plugins/jjp/manufacturer.py#L186)
- **ISO Write:** `Scan → Extract → Prepare → Encrypt → Convert → Build ISO → Cleanup` — [config.py:105](../../pinball_decryptor/plugins/jjp/config.py#L105) / [manufacturer.py:187](../../pinball_decryptor/plugins/jjp/manufacturer.py#L187)
- **Direct-SSD Extract:** `Mount → Decrypt → Cleanup` — [config.py:116](../../pinball_decryptor/plugins/jjp/config.py#L116)
- **Direct-SSD Write:** `Scan → Mount → Encrypt → Cleanup` — [config.py:122](../../pinball_decryptor/plugins/jjp/config.py#L122)

(`config.py` also defines `PHASES` / `MOD_PHASES` — the longer dongle/chroot/compile flows — which are **not exposed** by the manufacturer; see [Container & encryption](#container--encryption-format) and [Gotchas](#gotchas--non-obvious-details).)

## Container & encryption format

### ISO → partclone → ext4 `edata` tree

The `.iso` is a Clonezilla restore image. Under `/home/partimag/img` (`config.PARTIMAG_PATH`) it holds the game partition `sda3` as a split, gzip-compressed partclone v2 stream named `sda3.ext4-ptcl-img.gz.aa`, `.ab`, … — [config.py:25](../../pinball_decryptor/plugins/jjp/config.py#L25). `partclone_to_raw.py` reconstructs the raw ext4 image from the partclone header + block bitmap + data blocks (reading the `image_head_v2` magic `partclone-image`, little-endian `0xC0DE` endianness marker, block size, and per-block bitmap) — [partclone_to_raw.py:56](../../pinball_decryptor/plugins/jjp/partclone_to_raw.py#L56).

Inside the ext4 filesystem the game lives at `/jjpe/gen1/<GameName>/` (`config.GAME_BASE_PATH = /jjpe/gen1`). The encrypted assets are under `<GameName>/edata/` with `graphics/` and `sound/` subtrees, plus `edata/fl.dat` — [config.py:9](../../pinball_decryptor/plugins/jjp/config.py#L9).

### `fl.dat` layout

`fl.dat` is itself encrypted (see below). Decrypted, it is plain `latin-1` text, one CSV line per file:

```
<absolute_path>,<n1 filler_size>,<n2 enc_crc>,<n3 dec_crc>
```

Parsed right-to-left (`rsplit(',', 3)`) so paths containing commas survive — [filelist.py:20](../../pinball_decryptor/plugins/jjp/filelist.py#L20). `FileEntry` fields — [filelist.py:11](../../pinball_decryptor/plugins/jjp/filelist.py#L11):

- `path` — full absolute path, e.g. `/jjpe/gen1/Wonka/edata/graphics/foo.png`
- `filler_size` (**n1**) — count of random padding bytes prepended before real content
- `crc_encrypted` (**n2**) — CRC32 of the *encrypted* bytes as they sit on disk
- `crc_decrypted` (**n3**) — CRC32 of the *decrypted* content after filler removal

The `edata` prefix (e.g. `/jjpe/gen1/Wonka/edata/`) is recovered from the first entry by locating `/edata/` — [filelist.py:61](../../pinball_decryptor/plugins/jjp/filelist.py#L61).

### File stream cipher (`jcrypt_rand64` XOR)

Each `edata` file is XORed with a 64-bit keystream whose seed is derived from the file's absolute path — symmetric, so the same routine encrypts and decrypts. Reimplemented in pure Python from the game's reverse-engineered RNG — [crypto.py:54](../../pinball_decryptor/plugins/jjp/crypto.py#L54):

1. `hash_string` — BKDR hash, multiplier 131, 32-bit — [crypto.py:31](../../pinball_decryptor/plugins/jjp/crypto.py#L31).
2. `set_seeds_for_crypto(path)` builds four derived path buffers (reversed, slash-stripped, reversed+slash-stripped, each-byte+1), hashes the original + all four, and packs the five 32-bit hashes into four `uint64` state words `s0..s3` (`s2` masked to 58 bits) — [crypto.py:98](../../pinball_decryptor/plugins/jjp/crypto.py#L98).
3. `rand64()` is a combined generator per 64-bit output: a 128-bit counter update on `(s2,s3)`, an xorshift64 on `s1` (shifts 13/17/43), and an LCG on `s0` (`mult 0x19baffbed`, `add 0x12d687`); output = `(s3_new + s0_new + s1_new) & M64` — [crypto.py:70](../../pinball_decryptor/plugins/jjp/crypto.py#L70).
4. `xor_keystream` packs each `rand64()` word **little-endian** and XORs it over the next 8 bytes — [crypto.py:141](../../pinball_decryptor/plugins/jjp/crypto.py#L141).

`decrypt_file(enc, filler_size, path)` = `xor_keystream(enc)[filler_size:]` — the filler is decrypted along with everything else, then sliced off — [crypto.py:159](../../pinball_decryptor/plugins/jjp/crypto.py#L159).

### `fl.dat` decryption (`dongle_decrypt_buffer`)

`fl.dat` uses a *different*, dongle-specific routine (`dongle_decrypt_buffer`) — **not** the path-keyed `jcrypt` stream. The pure-Python port does not reimplement it; instead the plugin reads the **already-decrypted** `fl_decrypted.dat` that the Decrypt phase produced (the embedded-C decryptor, when used, calls the real `dongle_decrypt_buffer` from the game binary). In the dongle-free standalone path, when no `fl_decrypted.dat` is present the plugin *reconstructs* the metadata by scanning the filesystem (`scan_edata_files` / `detect_filler_size`) instead of decrypting `fl.dat` — [filelist.py:75](../../pinball_decryptor/plugins/jjp/filelist.py#L75), [crypto.py:481](../../pinball_decryptor/plugins/jjp/crypto.py#L481). The embedded-C `dongle_decrypt_buffer` call lives in `do_decrypt`/`do_encrypt` — [resources.py:100](../../pinball_decryptor/plugins/jjp/resources.py#L100).

### Dongle-free filler detection

Without `fl.dat`, `detect_filler_size` recovers each file's `n1` from the *decrypted* bytes: magic-byte signatures for binary types (PNG/OGG/WAV/JPEG/WebM/…) — [crypto.py:330](../../pinball_decryptor/plugins/jjp/crypto.py#L330) — and an entropy-transition + word-score heuristic for text files (filler is ~37% printable noise, content is ~100% printable) — [crypto.py:481](../../pinball_decryptor/plugins/jjp/crypto.py#L481). The docstring claims 100% accuracy across 26,446 files from Hobbit/GnR/Elton John (unverified beyond the comment).

## Extract pipeline

The manufacturer exposes `StandaloneDecryptPipeline` via `_ExtractWrapper` (auto-scan: `fl_dat_path=None`) — [manufacturer.py:64](../../pinball_decryptor/plugins/jjp/manufacturer.py#L64). It runs `Extract → Mount → Decrypt → Cleanup` — [pipeline.py:3173](../../pinball_decryptor/plugins/jjp/pipeline.py#L3173).

**Phase 0 — Extract** (`_phase_extract`, [pipeline.py:590](../../pinball_decryptor/plugins/jjp/pipeline.py#L590)): loop-mount the ISO read-only (fall back to `xorriso -osirrox` extraction when loop devices are unavailable, e.g. Docker/VirtioFS), enumerate the `sda3` partclone parts, and reconstruct the raw ext4 image into a deterministic cache path `/var/tmp/jjp_raw_<iso>.img` (`/var/tmp` chosen so systemd-tmpfiles-clean won't delete it mid-mount). Primary converter is the bundled `partclone_to_raw.py`; native `partclone.restore` is the fallback (and is auto-truncate-extended to the full superblock size) — [pipeline.py:719](../../pinball_decryptor/plugins/jjp/pipeline.py#L719).

**Phase 1 — Mount** (`_phase_mount`, [pipeline.py:833](../../pinball_decryptor/plugins/jjp/pipeline.py#L833)): `mount -o loop` the raw image at `/mnt/jjp_<uuid>`. If a cached image fails to mount it is deleted and re-extracted once.

**Game detection** (`_detect_game`, [pipeline.py:3255](../../pinball_decryptor/plugins/jjp/pipeline.py#L3255)): `ls /jjpe/gen1/`, pick the subdir that contains a `game` binary.

**Phase 2 — Decrypt** (`_phase_decrypt_standalone`, [pipeline.py:3281](../../pinball_decryptor/plugins/jjp/pipeline.py#L3281)): the heart of the dongle-free flow. `crypto.py` + `filelist.py` are copied into the executor's `/tmp`, and a templated `_DECRYPT_SCRIPT` ([pipeline.py:172](../../pinball_decryptor/plugins/jjp/pipeline.py#L172)) runs as a single in-WSL Python process — decrypting straight from the mounted ext4 to the Windows/host output folder. This avoids per-file cross-OS round-trips. Two modes:
  - **With `fl_decrypted.dat`** (cached): use known filler sizes — fast.
  - **Without** (auto-scan): `os.walk(edata)`, detect filler sizes via `detect_filler_size`, and write a freshly-`computed` `fl_decrypted.dat` (with real `n3` values) at the end so a later Write has the metadata.

Progress is parsed out of `TOTAL_FILES=` / `Progress: … (ok= fail= skip=)` / `Total: …` log lines.

**Asset-filter categories** are applied inside the decrypt script: a relative path under `graphics/` is gated by `EXTRACT_GRAPHICS`, under `sound/` by `EXTRACT_SOUNDS`, everything else (config files) always kept — [pipeline.py:228](../../pinball_decryptor/plugins/jjp/pipeline.py#L228). If neither category is selected, decryption is skipped entirely — [pipeline.py:3221](../../pinball_decryptor/plugins/jjp/pipeline.py#L3221). The **File System** checkbox maps to `full_dump`, which runs `_phase_copy_full_filesystem` ([pipeline.py:3420](../../pinball_decryptor/plugins/jjp/pipeline.py#L3420)): a `tar | tar` stream of every non-`edata`, non-virtual directory into `system/` (game binary, libs, OS configs — *unencrypted*, not in `fl.dat`).

**Checksums:** after all assets+system files land, `_generate_checksums` streams `md5sum` over the output (excluding dotfiles, `fl_decrypted.dat`, `*.img`) into `.checksums.md5` — the baseline that Write's Scan diffs against — [pipeline.py:344](../../pinball_decryptor/plugins/jjp/pipeline.py#L344).

### Output layout

```
<output>/
  graphics/…           # decrypted PNG/JPG/WebM
  sound/…              # decrypted WAV/OGG
  <other edata files>  # configs, lua, etc.
  system/…             # full filesystem dump (only if File System checked)
  fl_decrypted.dat     # the file-list metadata Write needs
  .checksums.md5       # baseline for change detection
```

Decrypted files are written with the `edata/` prefix stripped, so `…/edata/graphics/foo.png` lands at `graphics/foo.png` — [pipeline.py:267](../../pinball_decryptor/plugins/jjp/pipeline.py#L267).

## Write / repack pipeline

Exposed via `StandaloneModPipeline` wrapped by `_WriteWrapper` — [manufacturer.py:81](../../pinball_decryptor/plugins/jjp/manufacturer.py#L81). Phases `Scan → Extract → Prepare → Encrypt → Convert → Build ISO → Cleanup` — [pipeline.py:3611](../../pinball_decryptor/plugins/jjp/pipeline.py#L3611). (The `Convert`/`Build ISO` steps run only for ISO input; Direct-SSD skips them.)

**Scan** (`_phase_scan`, [pipeline.py:2198](../../pinball_decryptor/plugins/jjp/pipeline.py#L2198)): MD5 every tracked file in the assets folder against `.checksums.md5`; only differing files are written. Untracked siblings with a matching stem but a different extension (e.g. user dropped `song.mp3` next to `song.ogg`) are surfaced as a likely "format mismatch / Windows hid the extension" error. If nothing changed, the run ends early.

**Extract / Prepare:** re-extract the raw ext4 image from the ISO (cached), then `_phase_mount_rw` ([pipeline.py:3772](../../pinball_decryptor/plugins/jjp/pipeline.py#L3772)) prepares it for **debugfs** access — no actual mount; files are read/written in the image via `debugfs dump` / `rm` / `write`.

**Encrypt** (`_phase_encrypt_standalone`, [pipeline.py:4378](../../pinball_decryptor/plugins/jjp/pipeline.py#L4378)): the core of Write. `system/…` files are written verbatim via debugfs (no encryption — not in `fl.dat`). First, once per run, `_detect_write_scheme` samples a few originals off the image to decide **which cipher this image uses** (see [Choosing the cipher](#choosing-the-cipher-is-a-read-not-a-guess) below). Then, for each changed `edata` file:

1. Look up its `FileEntry` (`filler_size`, `n2`, `n3`) — fails loudly if no `fl_decrypted.dat` is present, since the CRCs are mandatory.
2. **Audio format-match** if `.wav`/`.ogg` (see [Audio](#audio-assets)).
3. `encrypt_file(content, filler_size, path, orig_n2, orig_n3)` — pure-Python CRC32 forgery — [crypto.py:176](../../pinball_decryptor/plugins/jjp/crypto.py#L176).
4. Round-trip verify: recompute `n2` (CRC of encrypted bytes) and `n3` (CRC of re-decrypted content) and require both to equal the originals; bail the file on mismatch.
5. `debugfs rm` then `debugfs write` the new bytes; verify the on-disk size.

### Choosing the cipher is a read, not a guess

Two asset ciphers are in the wild — the original path-keyed `jcrypt` stream (**scheme 2**) and the engine rebuild that shipped with Sonic (**scheme 3**, [crypto_v3.py](../../pinball_decryptor/plugins/jjp/crypto_v3.py)). Nothing in a file name, a game name or `fl_decrypted.dat` reliably says which an image uses, so `_detect_write_scheme` decides by decrypting a few originals **read off the image itself** and seeing which routine finds their content.

Getting that choice wrong is invisible from inside the app. Write forges the checksums of whichever routine it just used, so the size check, both CRC forges, the post-write spot-check and the ISO build all agree with it; only the machine ever disagrees, by playing a replaced clip black or never playing a replaced sound. That is why:

- **A sample that can't be read is a hard stop**, not a fallback to the older cipher. Sampling and *then* defaulting is the same as guessing, and on a scheme-3 image the older cipher **is** the wrong guess.
- **The read has to happen on debugfs's own side of the fence.** `debugfs dump` writes wherever debugfs runs, so `_debugfs_dump_file` reads the dump back as a host file in native mode and as base64 over the executor when debugfs is inside WSL/Docker. Dumping to the host's `tempfile.gettempdir()` while debugfs ran in a container is exactly how every sample came back unreadable, the detection fell through to scheme 2, and a Sonic build shipped two clips the machine could only render as a black screen (PAD-28).
- **Sampling is bounded** (`_SCHEME_SAMPLE_ATTEMPTS`). A stale sidecar naming a few files this image no longer carries is normal; a reader that is broken rather than unlucky would otherwise burn one failed debugfs round-trip per `fl.dat` entry — 16,232 of them, about 16 minutes, in silence.

### Fitting a replacement to a pinned byte size

Scheme 3 **pins every asset's byte length**: `fl.dat` carries both pads and the length, and that generation encrypts `fl.dat` with the dongle, so it can be neither read nor rewritten. A replacement has to land on the slot's content length to the byte. Every asset type gets there without losing anything, by using a hole the format already has for the purpose:

| Type | How it hits the size |
|---|---|
| PNG | `fit_png_to_size` drops metadata chunks and pads with a `tEXt` chunk — not one pixel changes |
| WAV | `_splice_wav_into_slot` swaps the samples inside the original's own container, keeping its cue points |
| WebM / MKV | `fit_video_to_size` → [`pad_matroska_to_size`](../../pinball_decryptor/core/video.py): an EBML **`Void`** at the end of the Segment |
| MP4 / M4V / MOV | `fit_video_to_size` → [`pad_isobmff_to_size`](../../pinball_decryptor/core/video.py): a trailing **`free`** box |
| OGV / AVI | no ignorable-padding element, so these are still refused unless they already fit |

A clip **at or under** the slot's size is padded with no re-encode at all. A clip **over** it is re-encoded down to the byte budget by `shrink_video_to_size` and then padded onto the exact figure; if even that overshoots it is refused and the original is left on the card.

**The budget is handed to the staging encode, so it rarely comes to that.** Staging (`core/video_slots.stage_replacement`) already re-encodes the replacement to the slot's container, codec, resolution, frame rate and — with trim/pad — duration. It used to do all that with no idea of the slot's byte count, so a clip that came out over the slot was encoded a *second* time by the fit above: cooltoy's `JJP Logo RIP` was staged at 5,189,537 bytes for a 2,620,331-byte slot and then re-encoded down to 2,107,465, paying two generations of loss for one replacement. `transcode_video_to` now takes `max_bytes` and derives its rate from it, so the clip is encoded once. Two things keep that honest:

- **The rate is budget × the length actually being produced**, i.e. after any trim/pad, not the source's own length — the same trap `shrink_video_to_size` documents.
- **A missed budget stages the clip anyway.** libvpx drifts over a low `-b:v` on some material, and the fit above is the backstop it always was. Failing at staging would drop the user's replacement for a quality optimisation rather than a correctness problem.

`Manufacturer.video_pins_byte_size()` says whether to ask, and it is honoured only alongside a duration match — the pairing is the safety argument. A clip held to the slot's duration *and* its bytes is simply being given the slot's own bitrate; budget a clip free to run to its own length and a 30-second replacement for a 3-second slot would be crushed into the 3-second clip's bytes.

Two things make this correct rather than merely arithmetic:

- **The target is the content length, not "everything after the lead pad".** Those differ by the trail pad, and the game takes its content length from `fl.dat`, so a clip built to the larger figure is handed to the player cut short by exactly the pad — a black screen from a write that hit the byte count it was given. `trim_trailing_filler` therefore parses the container's own declared end (`_webm_end` / `_isobmff_end` in [crypto_v3.py](../../pinball_decryptor/plugins/jjp/crypto_v3.py)); both answer −1 the moment the structure disagrees with the bytes, which falls back to leaving the content alone.
- **The trail pad is left where it is.** The replacement occupies `[lead pad, lead pad + content length)` and nothing else, so the bytes past it are the original's, exactly as `fl.dat` describes them.
- **A refit has to be reported back out of `_encrypt_one`.** The fitting happens inside the encrypt step, so the loop that calls it still holds the file the user picked — and those are no longer the same bytes. Padding rewrites the container's own size field (the EBML Segment's, an added `free` box), so a padded clip is not even a *prefix* of the original: cooltoy's differed 13 bytes in. `_encrypt_one` therefore returns `(bytes, note, written_content)`, and the post-write spot-check compares the image against `written_content`. Hashing the user's file instead failed every video replacement in v0.105.4 with "Decrypted content does NOT match replacement file!" — on a write whose *encrypted* bytes the same check had just confirmed byte-for-byte — and stopped the build one step from done (PAD-29). Audio avoids this only by accident: `_maybe_convert_audio` resizes in the caller, where the loop can see it.

### CRC32 forgery — why `fl.dat` is never rewritten

The game validates each asset against the **original** `n2`/`n3` in `fl.dat`. Rather than re-derive and re-sign `fl.dat` (which would require the dongle's `dongle_decrypt_buffer`/re-encrypt), Write forges the modified file so its checksums match the originals byte-for-byte — [crypto.py:176](../../pinball_decryptor/plugins/jjp/crypto.py#L176):

- **n3 forgery (content):** append 4 bytes to the plaintext so `CRC32(content + suffix) == orig_n3`. `crc32_forge_suffix` solves the 4 bytes via `_crc32_forge_4bytes` — [crypto.py:317](../../pinball_decryptor/plugins/jjp/crypto.py#L317).
- **n2 forgery (encrypted on disk):** build `[zero filler][content][n3 suffix]`, XOR-encrypt it, then adjust the **last 4 filler bytes** (positions `n1-4 .. n1-1`) so `CRC32(encrypted) == orig_n2`. Requires `filler_size >= 4` — [crypto.py:203](../../pinball_decryptor/plugins/jjp/crypto.py#L203).
- **The 4-byte solver** (`_crc32_forge_4bytes`, [crypto.py:279](../../pinball_decryptor/plugins/jjp/crypto.py#L279)) is **meet-in-the-middle**: enumerate all `(b0,b1)` forward into a table keyed by the intermediate CRC state, reverse two steps back from the target, and match — `O(2 × 256²)` instead of `2³²`. Standard reflected CRC-32 (poly `0xEDB88320`) with a reverse-lookup table `rev[tab[i]>>24]=i` for un-stepping.

Because both checksums are forged, `fl.dat` is left **completely untouched** — the encrypted bytes are crafted to satisfy it. The embedded-C encryptor even re-restores the original `fl.dat` bytes verbatim and samples 20 unmodified files to confirm the ext4 pipeline (journal/e2fsck) didn't perturb anything — [resources.py:960](../../pinball_decryptor/plugins/jjp/resources.py#L960).

### Tab-separated manifest

In the **embedded-C** (dongle) Write path the changed files are staged into the chroot and a manifest of `game_relative_path\treplacement_path` lines is written to `/tmp/jjp_manifest.txt` (env `JJP_MANIFEST`); the LD_PRELOAD'd encryptor reads it line by line — [pipeline.py:2449](../../pinball_decryptor/plugins/jjp/pipeline.py#L2449), parsed in `do_encrypt` — [resources.py:696](../../pinball_decryptor/plugins/jjp/resources.py#L696). The exposed pure-Python Standalone path does **not** use a manifest file — it iterates `changed_files` directly and calls `encrypt_file` in-process.

### ISO rebuild

**Convert** (`_phase_convert_standalone`, [pipeline.py:4797](../../pinball_decryptor/plugins/jjp/pipeline.py#L4797)): `e2fsck -fy` the modified image, then `_pack_game` runs [jjppack.py](../../tools/jjp_emu/jjppack.py) `pack`, which writes the partition as up to 26 pieces that each stand alone (`rootpieces.py`: own gzip members over fixed block ranges; joined they are one ordinary partclone stream).

**A second Write packs only what changed (PAD-2703).** The last ISO built for the project (the one in the folder the user picked, `_last_build`) carries a record of what each of its pieces was packed from: an empty gzip member with an extra field at the end of piece `aa`, which `gunzip` reads past. `pack` hashes the new game against it and writes only the pieces that differ, plus `aa`; `swap` then puts them into that ISO in place (`isoedit.py`), which reads as the old ISO until one small write at the end. Measured on Guns N' Roses 3.03 after one changed clip: 23-41 s for Convert + Build ISO, against 160-207 s for a whole build. Replaced files get the file system's own creation date (`_read_image_date`), so files that did not change do not dirty their pieces.

A whole new ISO is written instead, and the log says why, when the last one was made from another ISO, was not packed this way, is cut short or changed, is hard-linked or loop-mounted, or would end up over 30% bigger than its contents (`SPARE`). If `jjppack.py` cannot run at all, `_pack_in_one_stream` packs the old way: `partclone.ext4 -c` → `pigz`/`gzip` → `split`.

**Build ISO**, when it is a whole new one (`_phase_build_iso`, [pipeline.py:2879](../../pinball_decryptor/plugins/jjp/pipeline.py#L2879)): `xorriso -indev <orig> -outdev <new> -joliet on -boot_image any replay` to clone the original ISO's boot structure (MBR/El Torito/EFI/Syslinux), then `-find … -exec rm` the old chunks and `-map` the new ones in. **`-joliet on` is load-bearing**: `-indev/-outdev` writes Rock Ridge only without it, so the rebuilt ISO lost the long-name tree Windows reads — `live/vmlinuz` showed as `LIVE/VMLINUZ`, `sda3.ext4-ptcl-img.gz.aa` as `SDA3_EXT4_PTCL_IMG_GZ.AA` — and the stick maker refused the app's own output (`usbstick.iso_has_joliet`), while a hand-made stick stopped in GRUB on `file '/live/vmlinuz' not found` (PAD-165). The result is checked for that tree (`_verify_iso_joliet`) and verified to actually differ from the original partition data — [pipeline.py:3022](../../pinball_decryptor/plugins/jjp/pipeline.py#L3022).

### Output naming & install

Upstream writes `<assets_folder>/<iso_basename>_modified.iso`. `_WriteWrapper._move_output` then `shutil.move`s it to the user's chosen Output Folder (cross-drive safe), preferring the stashed `_output_iso_path` — [manufacturer.py:112](../../pinball_decryptor/plugins/jjp/manufacturer.py#L112). Install help: Rufus **ISO Image mode** on Windows, or format FAT32/MBR + copy the ISO's files on macOS/Linux — **never a raw Etcher/dd write**. The machine does not BIOS-boot the stick; its own boot sequence mounts the stick's FAT volume and runs the installer at power-on, so a raw-imaged (ISO9660) stick yields the on-machine error `Failed to mount USB stick` and the game just boots normally (JJP's PC and Mac PDFs both produce FAT-with-files sticks; the Mac one is plain Disk Utility + Finder copy, no boot sector at all). Help text — [manufacturer.py:287](../../pinball_decryptor/plugins/jjp/manufacturer.py#L287), with linked JJP PDF instructions — [pipeline.py:3695](../../pinball_decryptor/plugins/jjp/pipeline.py#L3695).

### USB install stick (in-app)

`capabilities.flash_image` reuses the shared Build / flash button + dialog, relabelled via the `flash_*` wording attributes (registry) to "Build / make USB install stick…" — but JJP's `make_flash_pipeline` is **not** a dd write: `UsbStickPreparePipeline` ([usbstick.py](../../pinball_decryptor/plugins/jjp/usbstick.py)) formats the stick FAT32 in an MBR table (label `JJPUSB`, the name JJP's own Mac PDF uses), reads the ISO (mounted read-only on Windows, straight out of the image on macOS and Linux; one whose files cannot all be listed is refused before the format, PAD-2851), copies its files onto the stick, size-verifies every file, then flushes + ejects. Per-OS: Windows = PowerShell storage cmdlets (`Clear-Disk`/`New-Partition`/`Format-Volume`, partition capped at 32 GiB — Windows can't create larger FAT32 — with a Rufus pointer if the ISO wouldn't fit) + `Mount-DiskImage`, elevated in-process (launcher.vbs) or via one `RunAs` prompt — and when the cmdlets fail (the Storage-WMI provider can keep serving a stale post-`Clear-Disk` view where `New-Partition` says "Not enough available capacity" through every `Update-Disk` retry), the format is redone via a `diskpart` script (VDS, no shared cache; size from `Win32_DiskDrive`, explicit drive letter from `DriveInfo`); the boot/system-disk guard is re-checked in the fallback, and it is skipped entirely for the safety refusal or a declined UAC prompt; macOS = `diskutil eraseDisk MS-DOS JJPUSB MBR` (no root needed; a stick something holds is unmounted by force and the erase tried again, PAD-2840); Linux = `pkexec` parted/mkfs.vfat + `udisksctl` mount/power-off of the stick. A directory `device_path`/`iso_path` short-circuits format/mount for unit tests. The drive picker uses the strict `flash_target_kind = "usb_stick"` kind (core.drives `_pick_usb_stick`): only a stick-sized external that does not look like an SSD/HDD (model regex + NVMe bus) is ever auto-selected, obvious disks are hidden from the dropdown (with the show-everything fallback so a manual pick stays possible), and when nothing qualifies the dialog selects **nothing** instead of falling back to the first drive.

## Audio assets

Audio lives loose under `edata/sound/` as `.wav` (effects/callouts, varying mono/stereo & 44.1k/48k) and `.ogg` Vorbis (song-select previews). `audio.py` does format detection + matching — [audio.py:1](../../pinball_decryptor/plugins/jjp/audio.py#L1).

During Write, before encryption, replacements are coerced to the **original** file's exact format and duration so the game accepts them:

- **WAV** (`_maybe_convert_audio`, [pipeline.py:3835](../../pinball_decryptor/plugins/jjp/pipeline.py#L3835)): read+decrypt the original from the image, compare `nchannels/sampwidth/framerate`. Pure-Python `convert_wav_python` handles bit-depth (8/24/32→target) and channel (mono↔stereo, multi→stereo/mono) changes — [audio.py:69](../../pinball_decryptor/plugins/jjp/audio.py#L69); sample-rate changes need ffmpeg (`needs_ffmpeg`) via `_convert_wav_ffmpeg`. Then `_resize_wav_to_duration` trims/pads to the original frame count (pure Python) — [pipeline.py:4033](../../pinball_decryptor/plugins/jjp/pipeline.py#L4033). Compressed-WAV codecs are routed through ffmpeg.
- **OGG** (`_maybe_convert_ogg`, [pipeline.py:4100](../../pinball_decryptor/plugins/jjp/pipeline.py#L4100)): parse the Vorbis identification header (`\x01vorbis`) for channels/sample-rate/bitrate — [audio.py:176](../../pinball_decryptor/plugins/jjp/audio.py#L176). Channel/rate mismatches are re-encoded with ffmpeg (`_convert_ogg_ffmpeg`); `_resize_ogg_to_duration` matches length. Magic-byte and header sanity checks guard against the user supplying a non-OGG file.

Duration matching can be disabled via `skip_duration_match` (pipeline ctor flag) — [pipeline.py:4041](../../pinball_decryptor/plugins/jjp/pipeline.py#L4041).

**Replace-Audio tab** complements this: because `replace_audio=True` and `audio_slot_dirs()` returns `None`, the tab scans the whole extract for loose `.wav`/`.ogg`, lets the user assign+preview a replacement per slot, and stages the assignment over the extracted file. The normal Write Scan then sees it as a changed file and the in-Write format-match above converts it on repack — so the user can drop in an arbitrary-format track and Write fixes the format/duration automatically.

## Other asset types

- **Graphics (PNG/JPG/WebM):** decrypted straight to `graphics/`; magic-byte filler detection in dongle-free mode (`_MAGIC_TABLE`) — [crypto.py:330](../../pinball_decryptor/plugins/jjp/crypto.py#L330). On Write they are size-warned (any size delta is logged) but not transformed — only CRC-forged.
- **Full filesystem dump (`system/`):** the entire ext4 tree minus `edata` and virtual dirs (`proc/sys/dev/run/tmp/lost+found`), copied via a `tar | tar` stream — game binary, shared libs, scripts, OS config, kernel modules. Unencrypted, not in `fl.dat`; on Write these are written back verbatim via debugfs (`_write_system_files_debugfs` / `_write_system_files_ssd`) — [pipeline.py:4617](../../pinball_decryptor/plugins/jjp/pipeline.py#L4617). System files are only change-tracked if Extract was run with **File System** checked (else they're untracked and Scan notes it).

## Direct-SSD

Read/write the physically-connected JJP game SSD with no ISO intermediate. `DirectSSDDecryptPipeline` subclasses the standalone Decrypt; `DirectSSDModPipeline` subclasses the standalone Mod — [pipeline.py:5227](../../pinball_decryptor/plugins/jjp/pipeline.py#L5227), [pipeline.py:7013](../../pinball_decryptor/plugins/jjp/pipeline.py#L7013). Factories: `make_direct_ssd_extract_pipeline` / `make_direct_ssd_write_pipeline` — [manufacturer.py:243](../../pinball_decryptor/plugins/jjp/manufacturer.py#L243).

**Device paths & enumeration:** drives are listed per-OS by `list_disk_devices` — Windows WMI (`Win32_DiskDrive`, boot disk excluded, **USB/external only**), macOS `diskutil`, Linux `lsblk` (**USB/removable only**) — [executor.py:583](../../pinball_decryptor/plugins/jjp/executor.py#L583). Device IDs: `\\.\PHYSICALDRIVEn` / `/dev/diskN` / `/dev/sdX`.

**Mount per OS** (`_mount_ssd`, [pipeline.py:6301](../../pinball_decryptor/plugins/jjp/pipeline.py#L6301)):
- **Windows** (`_mount_ssd_windows`, [pipeline.py:6115](../../pinball_decryptor/plugins/jjp/pipeline.py#L6115)): clean stale mounts, `Set-Disk -IsOffline $true` to release Windows drive-letter holds, then `wsl --mount "<device>" --partition N --type ext4` (with `--options ro` for Extract) for each candidate, finding the mount at `/mnt/wsl/<diskname>` and **content-verifying** `/jjpe/gen1` is present before committing; stale `ALREADY_MOUNTED` triggers a `wsl --shutdown` retry.
- **macOS** (Docker path): `diskutil unmountDisk`, then either **native debugfs** (Homebrew e2fsprogs) on the raw `/dev/rdiskNsM` device — no Docker, no partition copy — or fall back to copying the partition. Raw access needs root → elevated mode via osascript "with administrator privileges" (`_debugfs_run_elevated`, password cached once) — [pipeline.py:6328](../../pinball_decryptor/plugins/jjp/pipeline.py#L6328), [pipeline.py:1836](../../pinball_decryptor/plugins/jjp/pipeline.py#L1836).
- **Linux** (native): single pick + validate.

**Elevation:** Direct-SSD on **Windows requires Administrator** — both `Set-Disk -IsOffline` and `wsl --mount <physical drive>` fail elevation otherwise. `core/admin.py:is_admin()` gates the UI (warning banner + disabled buttons when not elevated); the standard "Run as administrator" flow is recommended over the kept-but-unwired `relaunch_as_admin` — [admin.py:1](../../pinball_decryptor/core/admin.py#L1). macOS uses the cached osascript admin prompt; Linux uses sudo/native root.

**Partition auto-discovery / override** (`_discover_partitions`, [pipeline.py:5767](../../pinball_decryptor/plugins/jjp/pipeline.py#L5767)): every partition is enumerated and logged (per-OS parsers `_parse_{windows,macos,linux}_partitions`, module-level + unit-tested). Auto-pick = **largest `linux`-fs partition** (game data dwarfs OS/boot); EFI/swap/MSR/NTFS are filtered out. A manual **"Force partition #"** field (`partition_override`) bypasses discovery entirely — [pipeline.py:5865](../../pinball_decryptor/plugins/jjp/pipeline.py#L5865). On Windows the mount loop tries candidates largest-Linux-first and content-verifies each (`_build_partition_candidates`, fixing the "Habo" bug where a smaller boot-Linux partition enumerated before the game slot).

**A/B partition layout:** JJP firmware can boot from either of two same-sized Linux slots. Same-sized peers (within 5%, >1 GB) are detected as `_ab_partitions` — [pipeline.py:5965](../../pinball_decryptor/plugins/jjp/pipeline.py#L5965). On **Write**, after the primary slot is updated, the same encrypt pass is replayed against each partner (`_mirror_writes_to_partner_slots_windows` on Windows; raw `/dev/rdiskNsM` debugfs on macOS) so both slots match regardless of which the firmware boots — [pipeline.py:7104](../../pinball_decryptor/plugins/jjp/pipeline.py#L7104), [pipeline.py:7376](../../pinball_decryptor/plugins/jjp/pipeline.py#L7376). The `_edata_is_populated` probe distinguishes the live slot (files at leaves) from an inactive skeleton slot (empty `graphics/`/`sound/`).

**Phase sets:** Direct Extract = `Mount → Decrypt → Cleanup`; Direct Write = `Scan → Mount → Encrypt → Cleanup` (no ISO Extract/Convert/Build) — [config.py:116](../../pinball_decryptor/plugins/jjp/config.py#L116). The native-debugfs Extract path uses `_phase_decrypt_native` (dump each file via debugfs, decrypt in-process) — [pipeline.py:5342](../../pinball_decryptor/plugins/jjp/pipeline.py#L5342).

**Safety:** `_PreventSystemSleep` keeps the host awake for the ~30-min run — [pipeline.py:18](../../pinball_decryptor/plugins/jjp/pipeline.py#L18). `_wrote_to_ssd` gates the post-run `e2fsck`/writeback so read-only Extract never fscks the drive. Cleanup brings the disk back online (`Set-Disk -IsOffline $false`) and unmounts — [pipeline.py:6009](../../pinball_decryptor/plugins/jjp/pipeline.py#L6009), [pipeline.py:6657](../../pinball_decryptor/plugins/jjp/pipeline.py#L6657). On success the user is told to eject + reinstall the SSD — **no USB flashing needed** — [pipeline.py:7128](../../pinball_decryptor/plugins/jjp/pipeline.py#L7128).

## Mod Pack / delta

`modpack=True`, `apply_delta=False`. There is no upstream incremental-update format; the "mod pack" is the plugin's own delta-ZIP for sharing edits:

- `export_mod_pack` — [pipeline.py:8211](../../pinball_decryptor/plugins/jjp/pipeline.py#L8211): MD5-diff the assets folder against `.checksums.md5`, ZIP only the changed files **plus `fl_decrypted.dat` and `.checksums.md5`** (the recipient needs `fl_decrypted.dat` for CRC forgery and the checksums to stack further mods).
- `import_mod_pack` — [pipeline.py:8308](../../pinball_decryptor/plugins/jjp/pipeline.py#L8308): extract the ZIP over an existing extract folder; the normal Write Scan then picks the changed files up.

`apply_delta()` is not implemented (raises `NotImplementedError` from the base class).

## Detection

`detect(path)` — [manufacturer.py:220](../../pinball_decryptor/plugins/jjp/manufacturer.py#L220): require a `.iso` extension, then `detect_iso_game` does a case-insensitive substring match of the basename against every game's `filename_prefixes` — [games.py:71](../../pinball_decryptor/plugins/jjp/games.py#L71). Returns a `Game` or `None`. This is filename-only — it does **not** crack the ISO open; the actual game folder is detected later from the mounted filesystem. JJP sits 5th in the registry's detect order, after the AES-magic plugins, which is fine since `.iso` is specific to it (and CGC/DP, which detect by content).

## Gotchas & non-obvious details

- **Two parallel code paths.** `config.py` and `pipeline.py` still carry the *original* dongle pipelines (`DecryptionPipeline` / `ModPipeline`, phases `Extract/Mount/Chroot/Dongle/Compile/Decrypt/Copy/Cleanup`) that LD_PRELOAD a runtime-compiled C hook into the real game binary (`al_install_system` override, `fm_process_filelist` patch) calling the genuine `jcrypt_*` / `dongle_decrypt_buffer` symbols — [resources.py:290](../../pinball_decryptor/plugins/jjp/resources.py#L290). These need a HASP dongle and are **not exposed** by the manufacturer. The shipped flow is entirely the **pure-Python `crypto.py`** reimplementation (Standalone + Direct-SSD). The embedded C in `resources.py` is effectively reference/legacy — but it documents the exact algorithm and the symbol mangling (`_Z27jcrypt_set_seeds_for_cryptoPKc`, `_Z13jcrypt_rand64v`, `_Z21dongle_decrypt_bufferPvj`).
- **`fl.dat` is never rewritten.** The single most important invariant: modified files are CRC-*forged* (n2 over filler tail, n3 over content suffix) so the original `fl.dat` still validates them. This dodges re-signing `fl.dat` (which needs the dongle's `dongle_decrypt_buffer`). See [CRC32 forgery](#crc32-forgery--why-fldat-is-never-rewritten).
- **Filler bytes are load-bearing twice.** The random prefix is (a) decrypted+stripped on Extract and (b) the place where the n2 forgery hides its 4 solver bytes on Write — so n2 forgery requires `filler_size >= 4` ([crypto.py:204](../../pinball_decryptor/plugins/jjp/crypto.py#L204)); the content gets +4 suffix bytes for n3, so the re-encrypted file is 4 bytes larger than the plaintext.
- **The path IS the key.** `set_seeds_for_crypto` hashes the file's absolute path — so a file decrypts correctly only under its real `/jjpe/gen1/<Game>/edata/...` path, and the crypto is game-independent (why unlisted `GAME_DB` titles still work).
- **`rand64` is little-endian.** Keystream words are emitted LE byte order; mismatching endianness silently corrupts every file.
- **Executor model.** All Linux tooling runs through `create_executor()` — WSL on Windows, a privileged Alpine **Docker** container on macOS (bind-mounting host paths under `/host`, cache dir as `/tmp`), native `sudo`/root on Linux — [executor.py:543](../../pinball_decryptor/plugins/jjp/executor.py#L543). `wsl.exe` emits UTF-16LE, decoded specially. WSL only sees drives present at WSL-start; a USB drive plugged in later silently writes into WSL's vfs unless `wsl --shutdown` (`check_path_accessible`) — [executor.py:190](../../pinball_decryptor/plugins/jjp/executor.py#L190).
- **debugfs, not mount, for Write.** The modified ext4 image is edited file-by-file via `debugfs rm`/`write` (no kernel mount of a writable image), with size-verify after each write and a final `e2fsck -fy`.
- **`/var/tmp`, not `/tmp`,** for the big raw image — systemd-tmpfiles-clean can delete `/tmp` files while they're still loop-mounted — [pipeline.py:577](../../pinball_decryptor/plugins/jjp/pipeline.py#L577).
- **Dongle-free metadata is reconstructed,** not decrypted: without a cached `fl_decrypted.dat`, fillers come from `detect_filler_size` heuristics, and the `n3` written into the regenerated `fl_decrypted.dat` is computed from the decrypted content (`n2` from the encrypted bytes) — [pipeline.py:272](../../pinball_decryptor/plugins/jjp/pipeline.py#L272).
- **`updater.py` is vestigial** — it points at the unified repo only to avoid the deprecated standalone `jjp-decryptor` feed misleading users — [updater.py:1](../../pinball_decryptor/plugins/jjp/updater.py#L1).

## Key files

- [manufacturer.py](../../pinball_decryptor/plugins/jjp/manufacturer.py) — `JJPManufacturer`: capabilities, phases, prereqs, detect, the four pipeline factories, and the `_ExtractWrapper`/`_WriteWrapper` adapters.
- [pipeline.py](../../pinball_decryptor/plugins/jjp/pipeline.py) — **~8,500 lines**, all pipelines: dongle `DecryptionPipeline`/`ModPipeline` (legacy), `StandaloneDecryptPipeline`/`StandaloneModPipeline` (shipped), `DirectSSDDecryptPipeline`/`DirectSSDModPipeline`, `RestoreToSSDPipeline`, partition parsers, mod-pack import/export, `check_prerequisites`, and the embedded `_DECRYPT_SCRIPT` template.
- [resources.py](../../pinball_decryptor/plugins/jjp/resources.py) — **the large embedded-C blobs** `DECRYPT_C_SOURCE` / `ENCRYPT_C_SOURCE` (and `STUB_C_SOURCE`): the LD_PRELOAD `fm_process_filelist` hook, `jcrypt_rand64` XOR, `dongle_decrypt_buffer` call, and the C implementation of the CRC32 meet-in-the-middle forgery. Compiled at runtime by the dongle pipelines only.
- [crypto.py](../../pinball_decryptor/plugins/jjp/crypto.py) — pure-Python port: BKDR hash, the LCG+xorshift+counter `PRNG`, `xor_keystream`, `decrypt_file`/`encrypt_file`, the CRC32 forgery (`_crc32_forge_4bytes`, `crc32_forge_suffix`), and dongle-free `detect_filler_size`.
- [filelist.py](../../pinball_decryptor/plugins/jjp/filelist.py) — `fl.dat` parser (`FileEntry`, `parse_fl_dat`), edata-prefix detection, `scan_edata_files`, `write_fl_dat`.
- [audio.py](../../pinball_decryptor/plugins/jjp/audio.py) — WAV/OGG header parsing, format match/diff, pure-Python WAV bit-depth/channel conversion.
- [games.py](../../pinball_decryptor/plugins/jjp/games.py) — `GAME_DB` + `detect_iso_game` (filename badge detection).
- [config.py](../../pinball_decryptor/plugins/jjp/config.py) — paths (`/jjpe/gen1`, `sda3`, `/home/partimag/img`), timeouts, all phase-label lists, `KNOWN_GAMES`, platform prereq names.
- [executor.py](../../pinball_decryptor/plugins/jjp/executor.py) — `CommandExecutor` (WSL/Native/Docker), `create_executor`, `to_exec_path`, `DiskInfo` + `list_disk_devices`, `find_usbipd`.
- [partclone_to_raw.py](../../pinball_decryptor/plugins/jjp/partclone_to_raw.py) — pure-Python partclone-v2 → raw ext4 reconstructor (the primary ISO→raw decoder).
- [wsl.py](../../pinball_decryptor/plugins/jjp/wsl.py) — thin backward-compat re-export shim over `executor.py`.
- [updater.py](../../pinball_decryptor/plugins/jjp/updater.py) — vestigial update-check stub.
- [core/admin.py](../../pinball_decryptor/core/admin.py) — `is_admin` / `relaunch_as_admin` gating Direct-SSD on Windows.

## Related docs

- [ap.md](ap.md), [pb.md](pb.md), [spooky.md](spooky.md), [bof.md](bof.md), [cgc.md](cgc.md) — sibling manufacturer plugins.
- Base plugin contract: [`core/registry.py`](../../pinball_decryptor/core/registry.py) (`Manufacturer`, `Capabilities`, `Game`, `InputSpec`).
