## PAD-1932 state: how far the key-free GnR got, and the wall

### Solved
- **Decryption**: `undongle.py` (entropy-based overlay of ciphertext pages from a
  warmed /proc/pid/mem + entry repoint to the real _start 0x5f73e0) recovers ~99%
  of the code. Only ~20 functions residual from a plain attract warm.
- **Library imports (GOT)**: the envelope builds its own PLT (0x557xxx) + GOT
  (DT_PLTGOT 0xcb7000) for ~578 library calls, resolved by its loader before the
  game runs. Reproduced by injecting a **DT_PREINIT_ARRAY** freestanding GOT-filler
  (patch_elf.py adds a PT_LOAD at 0x3000000 + relocates/extends DYNAMIC; the filler
  reads /proc/self/maps and writes base+offset into 1042 GOT slots BEFORE any
  library init - a constructor is too late, preinit runs first). Confirmed:
  filled=1042, and the fault marched forward 0x5573e0 -> 0x5f73ff -> 0x557014
  (gmon null) -> into the game's own ctors.

### The wall (envelope runtime DATA state)
With code + library-GOT done, the game boots through ld.so, _init, and into its
285 INIT_ARRAY ctors (all normal game code, no envelope-init ctor). It then
crashes: a game function (0xdb1da0, via thunk 0xb36043) passes a bad pointer
(0xfcb2050) to a libc call -> SEGV in libc.

Root cause: of the envelope GOT slots, ~225 do NOT point to libraries or game
code - they point to **anonymous/heap memory the envelope's loader mmaps and
fills at load time** (envelope runtime data structures). The key-free binary
never runs that loader, so those regions don't exist and those pointers are
absent. I had zeroed those slots (thinking placeholders); that is why a ctor
reads 0/garbage and derefs 0xfcb2050.

So the envelope loader does THREE things the game depends on: (1) decrypt code
[solved: captured], (2) resolve the library GOT [solved: preinit filler], and
(3) **allocate + populate runtime data regions and store pointers to them**
[NOT reproduced].

### Remaining options for (3), both deep/uncertain
- **A. Run the envelope loader, neutered.** Keep entry at the loader (0x23e3ad0);
  NOP its per-function decrypt (code is already plaintext, so decrypt would
  corrupt) and its key check, letting the rest of the loader do the mmap+fill+GOT
  setup, then jump to _start. Deep RE of the loader; risky.
- **B. Snapshot the data regions.** Capture the envelope's anon/data regions from
  a freshly-loaded (not warmed) process and recreate them as fixed PT_LOADs, plus
  restore the ~225 GOT pointers. Works only if those regions are fixed-address and
  their content is load-time-stable; fragile, close to a process checkpoint.

### Artifacts (scratchpad, ephemeral) + worktree
- Worktree: tools/jjp_emu/undongle.py (the decrypt+rebuild, real & working).
- Scratchpad pipeline: patch_elf.py (preinit injection), gen_filler.py (freestanding
  GOT-filler + SIGSEGV tracer), got_table_full.py (GOT capture), link.ld, the rig
  boot helpers. GnR.free (decrypted) and GnR.pre (preinit-patched) built in /var/tmp.
