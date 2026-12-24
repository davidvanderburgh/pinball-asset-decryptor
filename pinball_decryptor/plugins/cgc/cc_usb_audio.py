"""Cactus Canyon ``usb.so`` — CGC's *new* audio bank → WAV.

The Cactus Canyon remake keeps the original 1998 Bally audio in the Williams
DCS sound ROMs (``s2..s7.rom``, decoded elsewhere via DCSExplorer), and CGC's
*added* music / speech / SFX (the "Continued"-style modes — Stampede,
Showdown, High Noon, plus callouts and music loops) in ``ccdata/usb.so``.

Despite the ``.so`` name it is not an ELF — it's an **encrypted DCS sample
bank**.  The game's ``pin`` engine loads it via ``dcs_load_samplefile``
(@0x52174) which calls ``dcs_decrypt`` (@0x52300).  The decryption is a
3-stage, stateless transform over the whole buffer (verified byte-for-byte
against a Unicorn emulation of the real ``pin`` loop — see
``docs/CC_REVISITED_RE.md``):

  1. word-level byte-shuffle exchanging the lower/upper file halves,
  2. XOR every 32-bit word with ``dcsxor13_keys_32[i % 13]``,
  3. a 16-bit running prefix-sum over all halfwords.

The decrypted container is a 16-byte header + ``count`` records of 0x58 bytes
(``filename`` @+0x04, ``data_off`` @+0x44 (absolute), ``frames`` @+0x48,
``decoded_len`` @+0x4C, ``sample_count`` @+0x50), followed by the concatenated
payloads.  The payloads are **raw 48 kHz / mono / 16-bit PCM** (verified:
``decoded_len == 2 * sample_count`` for every record), so each one is sliced
straight out and wrapped in a WAV header — no audio codec needed.

What the game reads back (``pin``, PAD-919): ``dcs_load_samplefile`` mallocs
the file's own size, so the bank may be any length, and points each record at
``buffer + data_off`` (stored @+0x54); ``dcs_subc01_0181`` plays a sound for
its ``frames`` — DCS frames of 240 samples at 31250 Hz, 368.64 samples at
48 kHz, ``ceil(sample_count / 368.64)`` in all 756 stock records.  So a sound
can be given a new length by re-laying the payloads and rewriting those four
fields, which :func:`repack_usb` does.
"""

from __future__ import annotations

import json
import os
import re
import struct
import wave
from typing import Callable, List, Optional

# dcs_decrypt stage-2 key: dcsxor13_keys_32 @ pin VA 0x11a5a8 (13 LE u32).
DCSXOR13 = [
    0x53697CA5, 0x1B2D3A4E, 0xC5B4938D, 0x697CA5D1, 0x2D3A4E53,
    0xB4938D1B, 0x7CA5D1C5, 0x3A4E5369, 0x938D1B2D, 0xA5D1C5B4,
    0x4E53697C, 0x8D1B2D3A, 0xD1C5B493,
]

_REC = 0x58       # bytes per record
_BASE = 0x10      # records start after the 16-byte header
_SAMPLE_RATE = 48000
_CHANNELS = 1
_SAMPLE_WIDTH = 2  # 16-bit
# Zero fill after a re-laid payload: the player reads whole frames, up to one
# frame's worth past the sound's last sample (stock gaps are 100-4900 bytes).
_TAIL_PAD = 64


def frames_for(sample_count: int) -> int:
    """The ``frames`` field the game plays *sample_count* samples for."""
    return -(-sample_count * 3125 // 1152000)  # ceil(n / 368.64), exact


class UsbAudioError(Exception):
    """usb.so wasn't the expected encrypted DCS sample bank."""


def _dcs_decrypt(data: bytes) -> bytes:
    """Decrypt a usb.so buffer.  Requires numpy (185 MB; the pure-Python
    prefix-sum would be far too slow).  Raises ImportError if absent."""
    import numpy as np

    if len(data) % 4:
        data = data + b"\x00" * (4 - len(data) % 4)
    w = np.frombuffer(data, dtype="<u4").copy()
    nwords = w.size
    n_pairs = nwords // 2

    # Stage 1: swap + byte-shuffle the lower/upper halves (word-paired).
    lo = w[:n_pairs].copy()
    hi = w[n_pairs:2 * n_pairs].copy()
    w[:n_pairs] = (hi & 0x00FF00FF) | (lo & 0xFF00FF00)
    w[n_pairs:2 * n_pairs] = (
        ((hi & 0xFF00FF00) >> np.uint32(8))
        | ((lo & 0x00FF00FF) << np.uint32(8))
    )

    # Stage 2: XOR each word with the 13-word repeating key.
    key = np.resize(np.array(DCSXOR13, dtype="<u4"), nwords)
    w ^= key

    # Stage 3: 16-bit running prefix-sum over all halfwords (uint16 wraps).
    h = w.view("<u2").copy()
    np.cumsum(h, dtype="u2", out=h)
    return h.tobytes()


def _dcs_encrypt(plain: bytes) -> bytes:
    """Inverse of :func:`_dcs_decrypt` — turn a decrypted bank back into the
    on-disk usb.so byte stream.  Applies the three stages' inverses in reverse
    order (un-prefix-sum → XOR → un-shuffle).  Requires numpy."""
    import numpy as np

    if len(plain) % 4:
        plain = plain + b"\x00" * (4 - len(plain) % 4)
    # Inverse stage 3: difference over halfwords (uint16 wraps mod 65536).
    s = np.frombuffer(plain, dtype="<u2").copy()
    d = s.copy()
    d[1:] = s[1:] - s[:-1]
    w = d.view("<u4").copy()
    nwords = w.size
    # Inverse stage 2: XOR is its own inverse.
    key = np.resize(np.array(DCSXOR13, dtype="<u4"), nwords)
    w ^= key
    # Inverse stage 1: recover the original lo/hi words from the shuffle.
    n_pairs = nwords // 2
    out_lo = w[:n_pairs].copy()
    out_hi = w[n_pairs:2 * n_pairs].copy()
    w[:n_pairs] = ((out_lo & 0xFF00FF00)
                   | ((out_hi & 0xFF00FF00) >> np.uint32(8)))
    w[n_pairs:2 * n_pairs] = ((out_lo & 0x00FF00FF)
                              | ((out_hi & 0x00FF00FF) << np.uint32(8)))
    return w.tobytes()


def decode_usb_so(usb_so_path: str) -> bytes:
    """Return the decrypted usb.so buffer, validating the integrity word."""
    with open(usb_so_path, "rb") as f:
        raw = f.read()
    dec = _dcs_decrypt(raw)
    if len(dec) < _BASE:
        raise UsbAudioError("usb.so too small to be a DCS sample bank")
    count = struct.unpack_from("<I", dec, 0)[0]
    chk = (struct.unpack_from("<I", dec, 8)[0]
           ^ struct.unpack_from("<I", dec, 0xC)[0])
    # pin's loader checks hdr[8]^hdr[0xc] == original file size.
    if chk != len(raw) or not (0 < count < 1_000_000):
        raise UsbAudioError(
            f"usb.so decrypt failed integrity check "
            f"(count={count}, chk=0x{chk:08x}, size={len(raw)})")
    return dec


def extract_usb_audio(usb_so_path: str, out_dir: str,
                      log_cb: Optional[Callable[[str, str], None]] = None,
                      progress_cb: Optional[Callable[[int, int, str], None]]
                      = None, game_over: bool = False) -> int:
    """Decrypt *usb_so_path* and write every sample to a WAV under *out_dir*.

    With *game_over* (the card's pin can end the game on its own music,
    PAD-2099) and no end-of-game record in the bank yet, one more WAV,
    ``<count>_mu_GameOverMusic.wav``, holds the Gold Mine Multiball song the
    game ends on, for Write to give the end of game when it is changed.

    Returns the number of WAVs written.  Writes a ``manifest.json`` index.
    Raises :class:`UsbAudioError` if the file isn't the expected bank, or
    ``ImportError`` if numpy is unavailable.
    """
    def log(msg, level="info"):
        if log_cb:
            log_cb(msg, level)

    dec = decode_usb_so(usb_so_path)
    count = struct.unpack_from("<I", dec, 0)[0]
    os.makedirs(out_dir, exist_ok=True)

    entries: List[dict] = []
    written = 0
    for i in range(count):
        o = _BASE + i * _REC
        rec = dec[o:o + _REC]
        if len(rec) < _REC:
            break
        name = rec[4:0x44].split(b"\x00")[0].decode("latin1") or f"sound_{i}"
        data_off = struct.unpack_from("<I", rec, 0x44)[0]
        decoded_len = struct.unpack_from("<I", rec, 0x4C)[0]
        sample_count = struct.unpack_from("<I", rec, 0x50)[0]
        pcm = dec[data_off:data_off + decoded_len]
        if not pcm:
            continue
        safe = "".join(c if (c.isalnum() or c in "._-") else "_"
                       for c in name)
        if not safe.lower().endswith(".wav"):
            safe += ".wav"
        fn = f"{i:04d}_{safe}"
        with wave.open(os.path.join(out_dir, fn), "wb") as w:
            w.setnchannels(_CHANNELS)
            w.setsampwidth(_SAMPLE_WIDTH)
            w.setframerate(_SAMPLE_RATE)
            w.writeframes(pcm)
        entries.append({
            "index": i,
            "name": name,
            "wav_filename": fn,
            "duration_seconds": round(sample_count / _SAMPLE_RATE, 4),
            "sample_count": sample_count,
            "pcm_bytes": len(pcm),
        })
        written += 1
        if progress_cb and (i % 32 == 0 or i == count - 1):
            progress_cb(i + 1, count, name)

    gm = gold_mine_record(dec)
    if game_over and gm >= 0 and game_over_record(dec) < 0:
        pcm = _record_pcm(dec, gm)
        fn = f"{count:04d}_{GAME_OVER_NAME}"
        with wave.open(os.path.join(out_dir, fn), "wb") as w:
            w.setnchannels(_CHANNELS)
            w.setsampwidth(_SAMPLE_WIDTH)
            w.setframerate(_SAMPLE_RATE)
            w.writeframes(pcm)
        entries.append({
            "index": count,
            "name": GAME_OVER_NAME,
            "wav_filename": fn,
            "duration_seconds": round(len(pcm) / 2 / _SAMPLE_RATE, 4),
            "sample_count": len(pcm) // 2,
            "pcm_bytes": len(pcm),
            "note": "end-of-game music; starts as the Gold Mine "
                    "Multiball song",
        })
        written += 1

    manifest = {
        "format": "cgc_usb_audio_v1",
        "source": os.path.basename(usb_so_path),
        "sample_rate": _SAMPLE_RATE,
        "channels": _CHANNELS,
        "bits": _SAMPLE_WIDTH * 8,
        "track_count": written,
        "tracks": entries,
    }
    with open(os.path.join(out_dir, "manifest.json"), "w",
              encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    return written


def _read_wav_pcm(path: str):
    """Return raw PCM bytes of a 48 kHz / mono / 16-bit WAV, or raise."""
    with wave.open(path, "rb") as w:
        if (w.getnchannels() != _CHANNELS or w.getsampwidth() != _SAMPLE_WIDTH
                or w.getframerate() != _SAMPLE_RATE):
            raise UsbAudioError(
                f"{os.path.basename(path)} must be "
                f"{_SAMPLE_RATE} Hz / mono / 16-bit")
        return w.readframes(w.getnframes())


def _secs(nbytes: int) -> float:
    return nbytes / (_SAMPLE_RATE * _SAMPLE_WIDTH)


def repack_usb(orig_usb_so_path: str, new_audio_dir: str, out_usb_so_path: str,
               log_cb: Optional[Callable[[str, str], None]] = None,
               fit: bool = False) -> dict:
    """Rebuild usb.so with edited WAVs from *new_audio_dir* spliced in.

    Each ``new_audio/<NNNN>_*.wav`` whose PCM differs from the original
    record ``NNNN`` goes back into the decrypted bank at ITS OWN length: the
    payloads after it move, and the record's offset, frames and lengths plus
    the header's size word are rewritten (PAD-919: this used to cut every
    replacement to the stock length, whatever the "Trim / pad" box said; the
    box does that cut, when ticked, before the WAV gets here).  With *fit*
    each one is cut or silence-padded to its stock record's length instead,
    so the bank keeps its size - what a card with no room for a longer bank
    needs.  The whole bank is then re-encrypted to *out_usb_so_path*.

    A no-op repack (no WAV changed) writes nothing; one whose sounds all keep
    their lengths reproduces every other byte of the original exactly.
    Returns ``{"modified_count", "total", "size", "orig_size", "longer",
    "cut", "game_over", "game_over_dropped"}`` - *longer* and *cut* list
    ``(wav name, stock s, new s)``; *game_over* is ``{"record",
    "gold_mine"}`` when the end-of-game music got a record of its own
    (PAD-2099: the caller then gives it a script and patches pin), and
    *game_over_dropped* says *fit* left it on the Gold Mine song.
    """
    import glob as _glob

    def log(msg, level="info"):
        if log_cb:
            log_cb(msg, level)

    with open(orig_usb_so_path, "rb") as f:
        raw = f.read()
    dec = bytearray(decode_usb_so(orig_usb_so_path))  # validates integrity
    count = struct.unpack_from("<I", dec, 0)[0]

    recs = []          # (data_off, index)
    edits = {}         # index -> new PCM
    longer, cut = [], []
    for i in range(count):
        o = _BASE + i * _REC
        data_off = struct.unpack_from("<I", dec, o + 0x44)[0]
        decoded_len = struct.unpack_from("<I", dec, o + 0x4C)[0]
        recs.append((data_off, i))
        matches = _glob.glob(os.path.join(
            _glob.escape(new_audio_dir), f"{i:04d}_*.wav"))
        if len(matches) != 1:
            continue
        name = os.path.basename(matches[0])
        try:
            pcm = _read_wav_pcm(matches[0])
        except UsbAudioError as e:
            log(f"  skip {name}: {e}", "warning")
            continue
        if fit and len(pcm) != decoded_len:
            if len(pcm) > decoded_len:
                cut.append((name, _secs(decoded_len), _secs(len(pcm))))
            pcm = (pcm + b"\x00" * decoded_len)[:decoded_len]
        if dec[data_off:data_off + decoded_len] == pcm:
            continue  # unchanged
        if len(pcm) > decoded_len:
            longer.append((name, _secs(decoded_len), _secs(len(pcm))))
        edits[i] = pcm

    summary = {"modified_count": len(edits), "total": count,
               "size": len(raw), "orig_size": len(raw),
               "longer": longer, "cut": cut, "game_over": None,
               "game_over_dropped": False}
    split = _game_over_split(dec, count, new_audio_dir, edits, log)
    if split is not None and fit:
        # The card has no room: the end of game keeps the Gold Mine song.
        split, summary["game_over_dropped"] = None, True
    if not edits and split is None:
        return summary

    same_length = all(
        len(p) == struct.unpack_from("<I", dec, _BASE + i * _REC + 0x4C)[0]
        for i, p in edits.items())
    if same_length:
        # Every sound keeps its length: splice in place.
        for i, pcm in edits.items():
            data_off = struct.unpack_from("<I", dec, _BASE + i * _REC + 0x44)[0]
            dec[data_off:data_off + len(pcm)] = pcm
        plain = bytes(dec)
    else:
        plain = _relayout(dec, recs, edits)
    if split is None and same_length:
        out = _dcs_encrypt(plain)[:len(raw)]  # no trailing pad
    else:
        if split is not None:
            gm, pcm = split
            plain = _append_record(plain, GAME_OVER_NAME, pcm, gm)
            summary["game_over"] = {"record": count, "gold_mine": gm}
            summary["modified_count"] += 1
        out = _dcs_encrypt(plain)
        summary["size"] = len(out)
    with open(out_usb_so_path, "wb") as f:
        f.write(out)
    return summary


def _game_over_split(dec, count, new_audio_dir, edits, log):
    """``(gold mine record, PCM)`` when ``<count>_*.wav`` - the end-of-game
    music Extract wrote (PAD-2099) - differs from the song Gold Mine
    Multiball will play, so the end of game needs a record of its own; else
    None.  None too once the bank has that record (it is then an ordinary
    one) or has no Gold Mine song."""
    import glob as _glob
    if game_over_record(dec) >= 0:
        return None
    gm = gold_mine_record(dec)
    if gm < 0:
        return None
    matches = _glob.glob(os.path.join(
        _glob.escape(new_audio_dir), f"{count:04d}_*.wav"))
    if len(matches) != 1:
        return None
    try:
        pcm = _read_wav_pcm(matches[0])
    except UsbAudioError as e:
        if log:
            log(f"  skip {os.path.basename(matches[0])}: {e}", "warning")
        return None
    gold = edits.get(gm)
    if gold is None:
        gold = _record_pcm(dec, gm)
    return None if pcm == gold else (gm, pcm)


def _relayout(dec: bytearray, recs, edits) -> bytes:
    """*dec* with each payload in *edits* at its new length.

    Payloads keep their order; an untouched one keeps its bytes and the zero
    fill after it, an edited one is followed by zeros covering the last frame
    the player reads plus :data:`_TAIL_PAD`, 4-byte aligned.  The header's
    ``hdr[8] ^ hdr[0xc]`` - the loader's file-size check - is rewritten."""
    recs = sorted(recs)
    start = recs[0][0] if recs else len(dec)
    if start < _BASE + len(recs) * _REC:
        raise UsbAudioError("usb.so payloads overlap the record table")
    out = bytearray(dec[:start])
    for k, (data_off, i) in enumerate(recs):
        o = _BASE + i * _REC
        end = recs[k + 1][0] if k + 1 < len(recs) else len(dec)
        new_off = len(out)
        pcm = edits.get(i)
        if pcm is None:
            out += dec[data_off:end]
        else:
            samples = len(pcm) // _SAMPLE_WIDTH
            frames = frames_for(samples)
            reads = -(-frames * 1152000 // 3125) * _SAMPLE_WIDTH
            span = max(len(pcm), reads) + _TAIL_PAD
            span += -span % 4
            out += pcm + b"\x00" * (span - len(pcm))
            struct.pack_into("<IIII", out, o + 0x44,
                             new_off, frames, len(pcm), samples)
        if pcm is None:
            struct.pack_into("<I", out, o + 0x44, new_off)
    out += b"\x00" * (-len(out) % 4)
    struct.pack_into("<I", out, 8,
                     len(out) ^ struct.unpack_from("<I", out, 0xC)[0])
    return bytes(out)


# --- The command scripts: ccdata/i2c.so (PAD-2095) -------------------------
#
# pin never reads the s*.rom sound ROMs.  Every sound command the game sends
# runs a DCS-style script from ccdata/i2c.so (plaintext, read by
# dcs_load_plfile): a table of 4096 LE u32 byte offsets (0xFFFFFFFF = no
# such command) and, from 0x4000, the scripts.  A script is a 2-byte header
# (type 01 = a script, then its channel) and ops: a 16-bit BIG-endian wait in
# frames since the previous op (0xFFFF = forever), the opcode, its operands.
# Play (01) is channel, 24-bit big-endian usb.so record number, repeat count
# (dcs_subc01_0181).  Each song or callout is "Play n; Wait(<n's frames>)
# <next op>", the wait matched to the stock sound - so a longer replacement
# was cut, and a music loop restarted, at the stock length: the record's own
# frames (PAD-919) only say how much of it the channel CAN play.
SCRIPT_TABLE = 0x4000
_NO_SCRIPT = 0xFFFFFFFF
_WAIT_FOREVER = 0xFFFF
# operand bytes after the opcode (pin's dcs_script_0137 dispatch)
_OP_ARGS = {0x00: 1, 0x01: 5, 0x02: 1, 0x03: 3, 0x04: 1, 0x05: 1, 0x06: 2,
            0x07: 2, 0x08: 2, 0x09: 2, 0x0A: 4, 0x0B: 4, 0x0C: 4, 0x0E: 1,
            0x0F: 0}
_OP_END, _OP_PLAY, _OP_STOP, _OP_LOOP_BACK = 0x00, 0x01, 0x02, 0x0F


def record_frames(dec: bytes) -> List[int]:
    """Each usb.so record's ``frames`` (how long the game plays it)."""
    count = struct.unpack_from("<I", dec, 0)[0]
    return [struct.unpack_from("<I", dec, _BASE + i * _REC + 0x48)[0]
            for i in range(count)]


def usb_record_frames(usb_so_path: str) -> List[int]:
    return record_frames(decode_usb_so(usb_so_path))


def _script_spans(data: bytes):
    """(start, end) byte ranges of the scripts in an i2c.so buffer."""
    if len(data) < SCRIPT_TABLE:
        raise UsbAudioError("i2c.so is too small to hold the script table")
    table = struct.unpack_from(f"<{SCRIPT_TABLE // 4}I", data, 0)
    starts = sorted({o for o in table if o != _NO_SCRIPT})
    body = len(data) - SCRIPT_TABLE
    spans = []
    for k, o in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else body
        if not 0 <= o < end <= body:
            raise UsbAudioError("i2c.so's script table points outside it")
        spans.append((SCRIPT_TABLE + o, SCRIPT_TABLE + end))
    return spans


def _script_ops(data: bytes, start: int, end: int):
    """The ops of one script as [pos, wait, opcode, operands]; [] for a
    command that is not a script (type byte other than 01)."""
    if data[start] != 0x01:
        return []
    ops, p = [], start + 2
    while p + 3 <= end:
        op = data[p + 2]
        n = _OP_ARGS.get(op)
        if n is None or p + 3 + n > end:
            raise UsbAudioError(
                f"i2c.so: unknown op 0x{op:02x} at 0x{p:x}")
        ops.append([p, (data[p] << 8) | data[p + 1], op,
                    bytes(data[p + 3:p + 3 + n])])
        p += 3 + n
        if op == _OP_END:
            break
    return ops


def retime_scripts(i2c: bytes, changes: dict):
    """Move the scripts on with each sound whose length changed.

    *changes* maps a usb.so record number to ``(old_frames, new_frames)``.
    For every Play of such a sound, the op that next cuts its channel (a
    Play or Stop on that channel, the loop's jump back, or the script's End)
    waits ``repeat * (new - old)`` frames more (or less), so what came after
    the sound comes after the new one the same way: a song the game waited
    out now plays to its own end, and a loop restarts when it ends.  A wait
    can't pass 0xFFFE frames (8 min 23 s) and can't go below 0.

    Returns ``(new_bytes, retimed, capped)``: *retimed* the record numbers
    whose plays were moved, *capped* those that hit the 16-bit limit.
    """
    out = bytearray(i2c)
    retimed, capped = set(), set()
    for start, end in _script_spans(out):
        ops = _script_ops(out, start, end)
        for i, (_p, _w, op, args) in enumerate(ops):
            if op != _OP_PLAY:
                continue
            rec = int.from_bytes(args[1:4], "big")
            if rec not in changes:
                continue
            old, new = changes[rec]
            delta = (new - old) * max(args[4], 1)
            if not delta:
                continue
            ch = args[0]
            run = []                    # the ops up to the one that cuts it
            for nxt in ops[i + 1:]:
                run.append(nxt)
                if nxt[2] in (_OP_END, _OP_LOOP_BACK) or (
                        nxt[2] in (_OP_PLAY, _OP_STOP) and nxt[3][0] == ch):
                    break
            if not run or run[-1][1] == _WAIT_FOREVER:
                continue
            if delta > 0:
                cut = run[-1]
                cut[1] += delta
                if cut[1] > _WAIT_FOREVER - 1:
                    cut[1] = _WAIT_FOREVER - 1
                    capped.add(rec)
            else:                       # shorter: take it off, last op first
                left = -delta
                for nxt in reversed(run):
                    if nxt[1] == _WAIT_FOREVER:
                        break
                    take = min(left, nxt[1])
                    nxt[1] -= take
                    left -= take
                    if not left:
                        break
            for pos, wait, _op, _a in run:
                struct.pack_into(">H", out, pos, wait)
            retimed.add(rec)
    return bytes(out), sorted(retimed), sorted(capped)


def retime_scripts_file(i2c_path: str, changes: dict) -> dict:
    """:func:`retime_scripts` on the file at *i2c_path*, in place (written
    only when something moved).  Returns ``{"retimed", "capped"}``."""
    with open(i2c_path, "rb") as f:
        data = f.read()
    new, retimed, capped = retime_scripts(data, changes)
    if new != data:
        with open(i2c_path, "wb") as f:
            f.write(new)
    return {"retimed": retimed, "capped": capped}


def frame_changes(before: List[int], after: List[int]) -> dict:
    """``{record: (old, new)}`` for each record whose frames changed."""
    return {i: (a, b) for i, (a, b) in enumerate(zip(before, after))
            if a != b}


# --- End-of-game music of its own (PAD-2099) -------------------------------
#
# pin's game_over_music_proc plays music command 8, the Gold Mine Multiball
# song (start_main_multiball_deff sets the same 8), so a new Gold Mine song
# was also the end-of-game music.  To let the two differ, Write gives the end
# of game its own record (a copy of the Gold Mine record's entry, appended to
# usb.so), its own command (GAME_OVER_CMD, a copy of command 8's script
# playing that record) and patches that one `movs r0, #8` in pin to send it.
# Nothing in cc113's pin sends 0x8B and neither i2c.so nor the 1998 DCS ROM
# defines it.  Extract writes the record's WAV, a copy of the Gold Mine song,
# so the game ends the way it always did until that WAV is changed.
GAME_OVER_NAME = "mu_GameOverMusic.wav"
GAME_OVER_CMD = 0x8B
GOLD_MINE_CMD = 0x08
_GOLD_MINE_PREFIX = "mu_DCS0008_"      # the record command 8 plays
# game_over_music_proc in cc113's pin, up to and including its
# `movs r0, #8; bl sys_music` (file offset 0xb5818); the 8 is at +0x20.
_GAME_OVER_PROC = bytes.fromhex(
    "08b59920d4f7ecf910b914e097f722febd20d4f7e5f9082101284ff00000f5d1"
    "0820d7f711ff")
_GAME_OVER_IMM = 0x20
# Offsets of the 4-byte Thumb-2 `bl` instructions in _GAME_OVER_PROC.
_GAME_OVER_BLS = (0x04, 0x0C, 0x12, 0x22)


def _game_over_pattern() -> "re.Pattern[bytes]":
    """game_over_music_proc as a regex: its four `bl` calls match any `bl`
    (their offsets move when the program is rebuilt) and the music command
    it plays matches 8 or :data:`GAME_OVER_CMD`."""
    # A Thumb-2 bl: halfwords 11110xxx_xxxxxxxx 11x1xxxx_xxxxxxxx, stored
    # little-endian, so the 2nd byte is F0-F7 and the 4th D0-DF or F0-FF.
    bl = rb"[\x00-\xff][\xf0-\xf7][\x00-\xff][\xd0-\xdf\xf0-\xff]"
    slots = {o: bl for o in _GAME_OVER_BLS}
    slots[_GAME_OVER_IMM] = (b"[" + re.escape(bytes([GOLD_MINE_CMD]))
                             + re.escape(bytes([GAME_OVER_CMD])) + b"]")
    parts, i = [], 0
    for o in sorted(slots):
        parts += [re.escape(_GAME_OVER_PROC[i:o]), slots[o]]
        i = o + (1 if o == _GAME_OVER_IMM else 4)
    parts.append(re.escape(_GAME_OVER_PROC[i:]))
    return re.compile(b"".join(parts), re.DOTALL)


_GAME_OVER_RE = _game_over_pattern()

# The same routine in 1.1.7's pin, which is built as ARM code, up to and
# including its `bl sys_music` (file offset 0xe4d94).  None is a `bl` and
# "b" a `b` whose offset moves with the build.  8 is already in r1 there, so
# the word at _GAME_OVER_ARM_IMM is `mov r0, r1` in stock and
# `mov r0, #GAME_OVER_CMD` once changed.
_GAME_OVER_ARM = (
    0xE3A00099, 0xE92D4010, None, 0xE3500000, 0x1A000003, 0xE8BD4010,
    0xE3A00000, "b", None, 0xE3A000BD, None, 0xE3A01008, 0xE3500001,
    0xE3A00000, 0x1AFFFFF8, "music", None)
_GAME_OVER_ARM_IMM = 4 * _GAME_OVER_ARM.index("music")
_GAME_OVER_ARM_STOCK = struct.pack("<I", 0xE1A00001)
_GAME_OVER_ARM_OWN = struct.pack("<I", 0xE3A00000 | GAME_OVER_CMD)


def _game_over_arm_pattern() -> "re.Pattern[bytes]":
    slots = {None: rb"[\x00-\xff]{3}\xeb", "b": rb"[\x00-\xff]{3}\xea",
             "music": b"(?:" + re.escape(_GAME_OVER_ARM_STOCK) + b"|"
                      + re.escape(_GAME_OVER_ARM_OWN) + b")"}
    return re.compile(b"".join(
        slots[w] if w in slots else re.escape(struct.pack("<I", w))
        for w in _GAME_OVER_ARM), re.DOTALL)


_GAME_OVER_ARM_RE = _game_over_arm_pattern()


def _record_name(dec: bytes, i: int) -> str:
    o = _BASE + i * _REC
    return dec[o + 4:o + 0x44].split(b"\x00")[0].decode("latin1")


def _find_record(dec: bytes, pred) -> int:
    count = struct.unpack_from("<I", dec, 0)[0]
    for i in range(count):
        if pred(_record_name(dec, i)):
            return i
    return -1


def game_over_record(dec: bytes) -> int:
    """The end-of-game record Write added, or -1."""
    return _find_record(dec, lambda n: n == GAME_OVER_NAME)


def gold_mine_record(dec: bytes) -> int:
    """The Gold Mine Multiball song's record (music command 8), or -1."""
    return _find_record(dec, lambda n: n.startswith(_GOLD_MINE_PREFIX))


def _record_pcm(dec: bytes, i: int) -> bytes:
    o = _BASE + i * _REC
    data_off = struct.unpack_from("<I", dec, o + 0x44)[0]
    n = struct.unpack_from("<I", dec, o + 0x4C)[0]
    return bytes(dec[data_off:data_off + n])


def _append_record(dec: bytes, name: str, pcm: bytes, like: int) -> bytes:
    """*dec* with one more record, *name* holding *pcm*, its entry copied
    from record *like*.  The table grows by one entry, so every payload
    moves on by its size; the new payload goes at the end."""
    count = struct.unpack_from("<I", dec, 0)[0]
    table_end = _BASE + count * _REC
    rec = bytearray(dec[_BASE + like * _REC:_BASE + (like + 1) * _REC])
    rec[4:0x44] = name.encode("latin1")[:0x3F].ljust(0x40, b"\x00")
    out = bytearray(dec[:table_end]) + bytearray(_REC) + dec[table_end:]
    for i in range(count):
        o = _BASE + i * _REC + 0x44
        struct.pack_into("<I", out, o,
                         struct.unpack_from("<I", out, o)[0] + _REC)
    out += b"\x00" * (-len(out) % 4)
    new_off = len(out)
    samples = len(pcm) // _SAMPLE_WIDTH
    frames = frames_for(samples)
    reads = -(-frames * 1152000 // 3125) * _SAMPLE_WIDTH
    span = max(len(pcm), reads) + _TAIL_PAD
    span += -span % 4
    out += pcm + b"\x00" * (span - len(pcm))
    struct.pack_into("<IIII", rec, 0x44, new_off, frames, len(pcm), samples)
    struct.pack_into("<I", rec, 0x54, 0)     # the loader's pointer, set at load
    out[table_end:table_end + _REC] = rec
    struct.pack_into("<I", out, 0, count + 1)
    struct.pack_into("<I", out, 8,
                     len(out) ^ struct.unpack_from("<I", out, 0xC)[0])
    return bytes(out)


def game_over_patch_state(pin: bytes) -> str:
    """``"stock"`` (ends on music 8), ``"patched"`` (ends on
    :data:`GAME_OVER_CMD`) or ``""`` (not a pin this knows)."""
    at, stock, own = _game_over_site(pin)
    if at < 0:
        return ""
    now = pin[at:at + len(stock)]
    return {stock: "stock", own: "patched"}.get(bytes(now), "")


def _game_over_site(pin: bytes):
    """``(offset, stock bytes, own bytes)`` of the music command the
    end-of-game routine plays; the offset is -1 when the routine is not in
    *pin* exactly once."""
    k = _find_game_over_proc(pin)
    if k >= 0:
        return (k + _GAME_OVER_IMM, bytes([GOLD_MINE_CMD]),
                bytes([GAME_OVER_CMD]))
    hits = [m.start() for m in _GAME_OVER_ARM_RE.finditer(pin)]
    at = hits[0] + _GAME_OVER_ARM_IMM if len(hits) == 1 else -1
    return at, _GAME_OVER_ARM_STOCK, _GAME_OVER_ARM_OWN


def _find_game_over_proc(pin: bytes) -> int:
    """Offset of the Thumb game_over_music_proc in *pin*, or -1 unless it is there
    exactly once.  The four `bl` calls in it are matched as any `bl`: their
    offsets move whenever anything before or after them is rebuilt, so
    another build of the same game still matches (PAD-2100).  The
    immediate the routine plays may be 8 or :data:`GAME_OVER_CMD`."""
    hits = [m.start() for m in _GAME_OVER_RE.finditer(pin)]
    return hits[0] if len(hits) == 1 else -1


def set_game_over_music(pin_path: str, own: bool) -> bool:
    """Make pin end the game on its own music command (*own*) or on the
    Gold Mine song's (not *own*).  True when the file was changed."""
    with open(pin_path, "rb") as f:
        pin = bytearray(f.read())
    state = game_over_patch_state(bytes(pin))
    if not state:
        raise UsbAudioError("pin is not a version whose end-of-game music "
                            "can be changed")
    if (state == "patched") == own:
        return False
    at, stock_code, own_code = _game_over_site(bytes(pin))
    pin[at:at + len(stock_code)] = own_code if own else stock_code
    with open(pin_path, "wb") as f:
        f.write(pin)
    return True


def add_game_over_script(i2c: bytes, record: int, gold_mine: int,
                         old_frames: int, new_frames: int) -> bytes:
    """*i2c* with :data:`GAME_OVER_CMD` playing *record* the way command 8
    plays the Gold Mine song *gold_mine*: its script, copied to the end of
    the file, with the record swapped and the waits moved on from the
    copied song's *old_frames* to *new_frames*.  Unchanged when the command
    already has a script."""
    table = list(struct.unpack_from(f"<{SCRIPT_TABLE // 4}I", i2c, 0))
    if table[GAME_OVER_CMD] != _NO_SCRIPT:
        return i2c
    src = table[GOLD_MINE_CMD]
    if src == _NO_SCRIPT:
        raise UsbAudioError("i2c.so has no script for music command 8")
    span = next(((s, e) for s, e in _script_spans(i2c)
                 if s == SCRIPT_TABLE + src), None)
    script = bytearray(i2c[span[0]:span[1]])
    ops = _script_ops(script, 0, len(script))
    plays = [o for o in ops if o[2] == _OP_PLAY
             and int.from_bytes(o[3][1:4], "big") == gold_mine]
    if not plays:
        raise UsbAudioError("music command 8 does not play the Gold Mine "
                            "song")
    for pos, _w, _op, _a in plays:
        script[pos + 4:pos + 7] = record.to_bytes(3, "big")
    # the copy ends at its End op: what followed it belonged to no script
    end = ops[-1][0] + 3 + len(ops[-1][3])
    script = bytes(script[:end])
    body = len(i2c) - SCRIPT_TABLE
    if body + len(script) > 0x10000:   # dcs_load_plfile reads 64 KB
        raise UsbAudioError("no room in i2c.so for another script")
    table[GAME_OVER_CMD] = body
    out = struct.pack(f"<{SCRIPT_TABLE // 4}I", *table) + \
        i2c[SCRIPT_TABLE:] + script
    if old_frames != new_frames:
        out, _r, _c = retime_scripts(out, {record: (old_frames, new_frames)})
    return out
