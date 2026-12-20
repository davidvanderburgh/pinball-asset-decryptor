"""The Funhouse 2.0 game's asset check, and how Write keeps it passing (PAD-2163).

The kit's game program ``update/pinball/pinterface`` (32-bit ARM ELF) checks
its asset files when it starts (``sha256_map`` / ``sha256_map_init``, and the
string ``ASSET CHECK`` / ``FAILED``).  The SHA-256 it expects for each file is
written in the program as a plain 64-character lower-case hex string, near
the file's path (``assets/fh2/videos/rudyhit/rudy_gulp.mp4\\0ec56aa4c...``,
with padding between them, so the pairing isn't strict: match by value).

What the real programs hold (1.0's 5,155,612 bytes and 1.1's 3,344,848
bytes carry the same 460 hashes):

- clips: 309 of 1.0's 311 ``videos/**.mp4`` files, each hash once.  Not
  checked: ``videos/mystery/mystery _extraballislit.mp4`` and
  ``videos/amode/amode_speedrun.mp4``, nor 1.1's
  ``emulation/dot/Fh_Remake_BG_1_15fps_1280x390.mp4``.
- pictures: 130 of 133 ``.png`` files, and 20 of 22 ``.sprites`` indexes.
  ``score_big.sprites`` and ``flare.sprites`` share one hash.
- fonts (``.ttf``), ``.xml`` and ``.txt``: not checked.

So a changed file passes the check once its old hash in the program is
replaced by the new file's hash: the same length, so nothing else in the
program moves.  A file whose hash isn't in the program isn't checked and
goes in as it is.
"""

import hashlib
import re

#: a SHA-256 written out in the program: 64 lower-case hex digits on their own
HASH_RE = re.compile(rb"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")


class CheckError(Exception):
    """A changed file can't be squared with the program's asset check."""


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def hashes(prog):
    """Every hash written in *prog*, as a set of hex strings."""
    return {m.group().decode("ascii") for m in HASH_RE.finditer(prog)}


def checked(prog, sha):
    """How many times the hash *sha* is written in *prog* (0: not checked)."""
    return sum(1 for m in HASH_RE.finditer(prog)
               if m.group() == sha.encode("ascii"))


def patch_program(prog, swaps):
    """*prog* with each old hash in *swaps* (``{old_hex: new_hex}``)
    replaced by its new one, in place.

    Each old hash must be written exactly once; anything else raises
    :class:`CheckError`, so a hash two files share is never changed for
    one of them only.
    """
    out = bytearray(prog)
    for old, new in swaps.items():
        if old == new:
            continue
        if not (len(new) == 64 and HASH_RE.fullmatch(new.encode("ascii"))):
            raise CheckError(f"not a SHA-256: {new!r}")
        spots = [m.start() for m in HASH_RE.finditer(prog)
                 if m.group() == old.encode("ascii")]
        if len(spots) != 1:
            raise CheckError(
                f"the game program holds hash {old[:12]}... "
                f"{len(spots)} times, not once")
        out[spots[0]:spots[0] + 64] = new.encode("ascii")
    return bytes(out)
