Strategy recon done (desk). The approach is forced by the envelope's anti-debug:

- The envelope reads TracerPid and the game ptraces ITSELF from a child, so nothing
  can attach (gdb/strace/ptrace -> "Debugger detected (E2011)" + self-SIGSEGV).
  So we CANNOT single-step or force-call the 7,086 decrypt trampolines one by one.
- Reading /proc/<pid>/mem as root is SAFE (swdump.py/jjpdevices.py already do it:
  "the only way into an encrypted title"). So the un-dongle must HARVEST decrypted
  code from the live GnR process, then splice it into a key-free ELF and neutralise
  the trampolines. Non-PIE, base 0x400000, so live vaddr <-> file offset is fixed
  (jjpelf.v2o), which makes the splice-back clean.

The decisive unknown, which decides whether this is tractable or near-infeasible:
does the Sentinel LDK Envelope BULK-decrypt the whole code section at load (one
/proc/mem dump -> the entire binary, easy) or decrypt per-function and re-encrypt
after return (a coverage problem: a function never exercised stays ciphertext, and
a key-free binary crashes the first time it is finally called)? First real step is
to MEASURE this on the live GnR process: compare on-disk ciphertext vs /proc/mem at
protected-function addresses that are not currently executing.

BLOCKED on the JJP rig: it is a single-rig mutex and PAD-1927 holds it with a live
GnR run (LED channel check). Mounting GunsNRoses-v03.03.iso and booting GnR for the
measurement both need the rig. Not stomping on PAD-1927's run. Will take the rig for
the measurement as soon as it is free (lease lapses 5 min after their last use),
unless David says to interrupt PAD-1927.

Env confirmed: GnR key live in PAD-Runtime (0529:0001, bus 1-1); image at
D:\Pinball\images\JJP\GunsNRoses-v03.03.iso (6 GB); 124 G free in /var/tmp.
