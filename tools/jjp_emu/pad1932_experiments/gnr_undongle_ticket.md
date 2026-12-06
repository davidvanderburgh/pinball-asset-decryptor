# Virtualize the GnR JJP Sentinel dongle (un-dongle the game binary)

## David's request (verbatim)

> the purple dongle that is inserted for gnr jjp right now i need to be able to
> emulate on this computer (I should be able to virtualize it so i don't have to
> plug it in the computer for emulating gnr or checking things on it).

## Chosen approach (David picked it, 2026-12-05)

Three paths were put to David:
1. **Un-dongle the binary** (CHOSEN) - use the real GnR key ONCE to decrypt the
   whole Sentinel LDK Envelope, rebuild a standalone GnR game ELF that runs on
   the emulator with no key ever again.
2. Remote key over LAN (already shipped: remote_key.py / keyshare.py) - keeps
   the key powered somewhere on the network. Rejected: David wants no physical
   key at all.
3. Software clone of the Sentinel HL - almost certainly infeasible (secure
   element). Not pursued.

## What the dongle actually is

SafeNet/Thales **Sentinel HL Pro** USB key (`0529:0001`). The JJP game binary is
wrapped with **Sentinel LDK Envelope**: per tools/jjp_emu/dongle.sh's own
header, **7,086 of its 8,566 functions are ciphertext at rest**, each fronted by
a 5-byte `call` into a decrypt-and-tail-jump trampoline. The key does NOT answer
a yes/no licence check - it **supplies the AES key that decrypts the code** per
call, inside its secure element (vendor code is per title). Hence dongle.sh:
"no stub, no patch and no LD_PRELOAD defeat."

## Foundation that already exists

- `tools/jjp_emu/undongle.py` - a **114-byte stub** titled "Rebuild a JJP game
  binary that runs WITHOUT the Sentinel USB key." Never implemented; referenced
  nowhere. This ticket builds it out.
- `tools/jjp_emu/jjpelf.py` - parses the stripped envelope ELF (section table
  replaced by one `protect` PROGBITS, e_shnum=2; rebuilds .dynsym from
  PT_DYNAMIC via DT_HASH nchain). ET_EXEC non-PIE, base 0x400000, absolute addrs.
- `tools/jjp_emu/dongle.sh` + hasplmd/aksusbd on port 1947 - drives the key.
- `tools/jjp_emu/jjpdevices.py`, `jjpkeys.py` - existing ELF scanning / key work.
- Asset decryption already works (4190/4191 assets, crypto_v3.py).

## What "done" looks like

GnR boots and runs on the JJP emulator with NO Sentinel key attached, proven on
the real GnR game binary (not a synthetic fixture). The un-dongle step may need
the real key plugged in once to perform the decryptions; after that, never.

## Open questions to resolve in the work (recommend + decide)

- How the envelope decrypt is driven: lazy on-first-call vs. a bulk API. Need to
  recon the trampoline on the real GnR binary.
- Whether every protected function can be forced through the decrypt path in one
  pass, or some only decrypt in certain run states (anti-debug / integrity
  checks in the envelope).
- Where the rebuilt key-free binary plugs into the emulator launch (run_game.sh
  / jail), and whether dongle.sh can be skipped for it.
