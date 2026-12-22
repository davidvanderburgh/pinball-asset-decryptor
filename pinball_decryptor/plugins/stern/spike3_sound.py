#!/usr/bin/env python3
"""
spike3_sound.py - decode a Stern "Spike 3" image.bin sound container to per-sound WAVs.

The Spike 3 extract pipelines (spike3_extract / spike3_spk) call
:func:`decode_container` on every image.bin they pull out (PAD-1077), so a
project gets ``sound/<game>/audio/idxNNNN.wav``; the standalone CLI
``tools/stern-spike-3/tools/image_sound.py`` loads this same file.

Pure Python, stdlib only (struct + wave). NO keys and NO machine required: the
sound container inside an already-extracted image.bin is plaintext, so once the
games partition has been decrypted and image.bin pulled out (see luks_otp.py and
the SD/.spk extract path), the audio drops straight out.

------------------------------------------------------------------------------
THE CONTAINER (identical master-directory geometry to Spike 2)
------------------------------------------------------------------------------
image.bin is a flat asset container. Its 128-byte header carries, little-endian:

    hdr[0x40] : u64  md_off   - byte offset of the sound master directory
    hdr[0x60] : u32  count    - number of sound records

and the whole file satisfies the Spike 2/3 invariant

    filesize == md_off + align16(24 * count) + 8

(the trailing 8 bytes hold a seed word that the directory does NOT need - the
directory is plaintext here, unlike Spike 2 where it was AES-wrapped).

The directory is `count` records of 24 bytes each at md_off, little-endian:

    off  size  field
    0x00  u64  offset      byte offset of this sound's PCM body in image.bin
    0x08  u32  flags_lo    low 16 bits reserved; bit 0x0002_0000 = STEREO,
                           i.e. channel count lives in the HIGH half (>>16)
    0x0c  u32  param       per-record value (crc/id); not needed to decode
    0x10  u32  frames      sample frames (per channel)
    0x14  u32  param2      per-record value; not needed to decode

The body is raw interleaved signed-16-bit little-endian PCM:

    channels   = 2 if (flags_lo >> 16) & 0x0002 else 1
    body_bytes = frames * channels * 2
    sample rate = 44100 Hz   (the game's ALSA mixer runs 44100/S16_LE/stereo and
                              feeds these sources without resampling; both flag
                              groups measure the same spectral centroid at 44100)

So each record decodes to a WAV with no codec and no decryption. The bodies tile
the file contiguously from the first record's offset up to md_off.

------------------------------------------------------------------------------
Usage
------------------------------------------------------------------------------
    python spike3_sound.py info    <image.bin>
    python spike3_sound.py list    <image.bin> [--limit N]
    python spike3_sound.py extract <image.bin> --out <dir> [--limit N]
    python spike3_sound.py selftest

`extract` writes <dir>/idxNNNN.wav (zero-padded to the directory width).
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import sys
import wave
from dataclasses import dataclass
try:
    from ...core.pad_temp import mkdtemp as _mkdtemp   # PAD-1596: who made it
except ImportError:                       # run on its own, as a script
    from tempfile import mkdtemp as _mkdtemp

HEADER_SIZE = 0x80
MD_OFF_FIELD = 0x40          # u64
COUNT_FIELD = 0x60           # u32
RECORD_SIZE = 24
STEREO_FLAG = 0x0002         # tested in the high half of flags_lo (<< 16)
SAMPLE_RATE = 44100
SAMPLE_WIDTH = 2             # bytes (signed 16-bit)


def _align16(n: int) -> int:
    return (n + 15) & ~15


@dataclass
class SoundRecord:
    index: int
    offset: int
    channels: int
    frames: int
    flags_lo: int
    param: int
    param2: int

    @property
    def body_bytes(self) -> int:
        return self.frames * self.channels * SAMPLE_WIDTH

    @property
    def duration_s(self) -> float:
        return self.frames / SAMPLE_RATE


class ImageSound:
    """Parsed view of an image.bin sound container."""

    def __init__(self, path: str):
        self.path = path
        self.filesize = os.path.getsize(path)
        with open(path, "rb") as fh:
            hdr = fh.read(HEADER_SIZE)
            if len(hdr) < HEADER_SIZE:
                raise ValueError("file too small to be an image.bin container")
            self.md_off = struct.unpack_from("<Q", hdr, MD_OFF_FIELD)[0]
            self.count = struct.unpack_from("<I", hdr, COUNT_FIELD)[0]
            self._check_invariant()
            fh.seek(self.md_off)
            dir_bytes = fh.read(RECORD_SIZE * self.count)
        if len(dir_bytes) < RECORD_SIZE * self.count:
            raise ValueError("directory truncated: wanted %d bytes, got %d"
                             % (RECORD_SIZE * self.count, len(dir_bytes)))
        self.records = self._parse_directory(dir_bytes)

    @classmethod
    def from_file(cls, fh, filesize=None):
        """The view of the open binary file *fh* (a container still on its
        card), its sounds not read."""
        if filesize is None:
            filesize = fh.seek(0, 2)
        fh.seek(0)
        hdr = fh.read(HEADER_SIZE)
        if len(hdr) < HEADER_SIZE:
            raise ValueError("file too small to be an image.bin container")
        md_off = struct.unpack_from("<Q", hdr, MD_OFF_FIELD)[0]
        count = struct.unpack_from("<I", hdr, COUNT_FIELD)[0]
        directory = b""
        if md_off + RECORD_SIZE * count <= filesize:
            fh.seek(md_off)
            directory = fh.read(RECORD_SIZE * count)
        return cls.from_parts(hdr, directory, filesize)

    @classmethod
    def from_parts(cls, hdr: bytes, dir_bytes: bytes, filesize: int,
                   path: str = "") -> "ImageSound":
        """The view from the container's header and directory bytes alone
        (read off a card volume without pulling the whole file out,
        PAD-1186's Spike 3 Write)."""
        self = cls.__new__(cls)
        self.path = path
        self.filesize = filesize
        if len(hdr) < HEADER_SIZE:
            raise ValueError("file too small to be an image.bin container")
        self.md_off = struct.unpack_from("<Q", hdr, MD_OFF_FIELD)[0]
        self.count = struct.unpack_from("<I", hdr, COUNT_FIELD)[0]
        self._check_invariant()
        if len(dir_bytes) < RECORD_SIZE * self.count:
            raise ValueError("directory truncated")
        self.records = self._parse_directory(dir_bytes)
        return self

    def _check_invariant(self) -> None:
        expect = self.md_off + _align16(RECORD_SIZE * self.count) + 8
        if expect != self.filesize:
            raise ValueError(
                "not a Spike 3 sound container: filesize %d != md_off %d + "
                "align16(24*%d) + 8 = %d"
                % (self.filesize, self.md_off, self.count, expect))

    def _parse_directory(self, dir_bytes: bytes) -> list:
        recs = []
        for i in range(self.count):
            off, flags_lo, param, frames, param2 = struct.unpack_from(
                "<QIIII", dir_bytes, i * RECORD_SIZE)
            channels = 2 if (flags_lo >> 16) & STEREO_FLAG else 1
            recs.append(SoundRecord(
                index=i, offset=off, channels=channels, frames=frames,
                flags_lo=flags_lo, param=param, param2=param2))
        return recs

    def validate(self) -> None:
        """Raise if any record points outside the body region."""
        for r in self.records:
            if r.offset < HEADER_SIZE or r.offset >= self.md_off:
                raise ValueError("record %d offset 0x%x outside body region"
                                 % (r.index, r.offset))
            end = r.offset + r.body_bytes
            if end > self.md_off:
                raise ValueError("record %d body [0x%x,0x%x) overruns directory"
                                 % (r.index, r.offset, end))

    def read_body(self, rec: SoundRecord) -> bytes:
        with open(self.path, "rb") as fh:
            fh.seek(rec.offset)
            data = fh.read(rec.body_bytes)
        if len(data) != rec.body_bytes:
            raise ValueError("record %d: short read (%d of %d bytes)"
                             % (rec.index, len(data), rec.body_bytes))
        return data

    def write_wav(self, rec: SoundRecord, path: str, rate: int = SAMPLE_RATE) -> None:
        pcm = self.read_body(rec)
        with wave.open(path, "wb") as w:
            w.setnchannels(rec.channels)
            w.setsampwidth(SAMPLE_WIDTH)
            w.setframerate(rate)
            w.writeframes(pcm)

    @property
    def name_width(self) -> int:
        return max(4, len(str(self.count - 1)))


def wav_name(img: "ImageSound", rec: SoundRecord, duration_names=False) -> str:
    """``idxNNNN.wav``, zero-padded to the directory width (the CLI's names).

    PAD-1998: with *duration_names* (the Extract tab's length-prefix option) the
    play length leads, as on Spike 2: ``01m22s235 - idx0001.wav``."""
    name = "idx%0*d.wav" % (img.name_width, rec.index)
    if not duration_names:
        return name
    ms = int(round(rec.frames * 1000.0 / SAMPLE_RATE))
    m, rem = divmod(ms, 60000)
    s, ms = divmod(rem, 1000)
    return "%02dm%02ds%03d - %s" % (m, s, ms, name)


#: an earlier extract's idx WAVs, bare or length-prefixed, renamed or not (Spike 2's styles)
_OLD_IDX_WAV = re.compile(r"^(?:\d+m\d+s\d+ - )?idx\d+(?: - .*)?\.wav$", re.IGNORECASE)


def sound_file_name(img, rec, stem=None, duration_names=False):
    """The WAV *rec* of the container *img* comes out as: :func:`wav_name`, or
    ``<stem>_NNNN.wav`` for a music bank."""
    if stem:
        return "%s_%04d.wav" % (stem, rec.index)
    return wav_name(img, rec, duration_names)


def clear_old(out_dir, stem=None):
    """Remove the WAVs an earlier extract of this container left in *out_dir*."""
    lead = (stem + "_").lower() if stem else "idx"
    for name in os.listdir(out_dir):
        low = name.lower()
        if (low.startswith(lead) and low.endswith(".wav")) or (
                not stem and _OLD_IDX_WAV.match(name)):
            try:
                os.remove(os.path.join(out_dir, name))
            except OSError:
                pass


def write_pcm(path, rec, pcm):
    """The samples *pcm* of *rec* as the WAV *path*."""
    if len(pcm) != rec.body_bytes:
        raise ValueError("record %d: short read (%d of %d bytes)"
                         % (rec.index, len(pcm), rec.body_bytes))
    with wave.open(path, "wb") as w:
        w.setnchannels(rec.channels)
        w.setsampwidth(SAMPLE_WIDTH)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)


def decode_container(path, out_dir, progress=None, cancel=None, stem=None,
                     duration_names=False):
    """Decode every sound in the image.bin at *path* to ``out_dir/idxNNNN.wav``.

    With *stem* (``"music_cat07"``, for an ``image-sc07.bin`` music bank) the
    files are ``<stem>_NNNN.wav`` instead, Spike 2's bank names (PAD-1185).

    Validates the container first (raises ``ValueError`` if it is not one), and
    clears the files of that name (``idx*.wav`` / ``<stem>_*.wav``) left in
    *out_dir* by an earlier extract so a build with fewer sounds leaves no
    strays. *progress(done, total)* is called after each WAV; *cancel()* is
    polled before each and may raise to stop. Returns
    ``{"sounds", "seconds", "mono", "stereo"}``."""
    img = ImageSound(path)
    img.validate()
    os.makedirs(out_dir, exist_ok=True)
    clear_old(out_dir, stem)
    total = img.count
    seconds = 0.0
    mono = 0
    with open(path, "rb") as fh:
        for i, r in enumerate(img.records):
            if cancel:
                cancel()
            fh.seek(r.offset)
            pcm = fh.read(r.body_bytes)
            write_pcm(os.path.join(out_dir, sound_file_name(
                img, r, stem, duration_names)), r, pcm)
            seconds += r.duration_s
            mono += r.channels == 1
            if progress:
                progress(i + 1, total)
    return {"sounds": total, "seconds": seconds, "mono": mono,
            "stereo": total - mono}


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------

def _cmd_info(args) -> int:
    img = ImageSound(args.image)
    mono = sum(1 for r in img.records if r.channels == 1)
    stereo = img.count - mono
    total_s = sum(r.duration_s for r in img.records)
    print("image.bin     : %s" % img.path)
    print("file size     : %d bytes" % img.filesize)
    print("directory off : 0x%x" % img.md_off)
    print("sounds        : %d  (mono %d, stereo %d)" % (img.count, mono, stereo))
    print("sample rate   : %d Hz, signed 16-bit PCM" % SAMPLE_RATE)
    print("total audio   : %.1f s" % total_s)
    img.validate()
    print("integrity     : OK (invariant holds, all bodies in range)")
    return 0


def _cmd_list(args) -> int:
    img = ImageSound(args.image)
    n = img.count if args.limit is None else min(args.limit, img.count)
    for r in img.records[:n]:
        print("idx%0*d  off=0x%09x  ch=%d  frames=%-7d  %.3fs"
              % (img.name_width, r.index, r.offset, r.channels, r.frames, r.duration_s))
    return 0


def _cmd_extract(args) -> int:
    img = ImageSound(args.image)
    img.validate()
    os.makedirs(args.out, exist_ok=True)
    n = img.count if args.limit is None else min(args.limit, img.count)
    written = 0
    for r in img.records[:n]:
        out = os.path.join(args.out, wav_name(img, r))
        img.write_wav(r, out, rate=args.rate)
        written += 1
    print("wrote %d WAV(s) to %s" % (written, args.out))
    return 0


def _synth_container(path: str) -> None:
    """Build a tiny valid container for selftest: two sounds (mono + stereo)."""
    import math
    # mono: 100 frames, stereo: 50 frames
    mono = b"".join(struct.pack("<h", int(3000 * math.sin(i / 4.0)))
                    for i in range(100))
    stereo = b"".join(struct.pack("<hh", int(2000 * math.sin(i / 3.0)),
                                  int(-2000 * math.sin(i / 3.0)))
                      for i in range(50))
    bodies = mono + stereo
    md_off = HEADER_SIZE + len(bodies)
    count = 2
    hdr = bytearray(HEADER_SIZE)
    struct.pack_into("<Q", hdr, MD_OFF_FIELD, md_off)
    struct.pack_into("<I", hdr, COUNT_FIELD, count)
    directory = b"".join([
        struct.pack("<QIIII", HEADER_SIZE, 0, 0, 100, 0),                 # mono
        struct.pack("<QIIII", HEADER_SIZE + len(mono),
                    STEREO_FLAG << 16, 0, 50, 0),                          # stereo
    ])
    pad = _align16(len(directory)) - len(directory)
    seed = struct.pack("<Q", 0x0123456789abcdef)
    with open(path, "wb") as fh:
        fh.write(bytes(hdr))
        fh.write(bodies)
        fh.write(directory)
        fh.write(b"\x00" * pad)
        fh.write(seed)


def _cmd_selftest(args) -> int:
    import tempfile
    tmp = _mkdtemp(prefix="image_sound_selftest_")
    cpath = os.path.join(tmp, "image.bin")
    _synth_container(cpath)
    img = ImageSound(cpath)
    assert img.count == 2, img.count
    img.validate()
    assert img.records[0].channels == 1 and img.records[0].frames == 100
    assert img.records[1].channels == 2 and img.records[1].frames == 50
    outdir = os.path.join(tmp, "out")
    os.makedirs(outdir)
    for r in img.records:
        p = os.path.join(outdir, "idx%04d.wav" % r.index)
        img.write_wav(r, p)
        with wave.open(p, "rb") as w:
            assert w.getframerate() == SAMPLE_RATE
            assert w.getsampwidth() == SAMPLE_WIDTH
            assert w.getnchannels() == r.channels
            assert w.getnframes() == r.frames
    print("selftest OK (parse, invariant, validate, mono+stereo WAV round-trip)")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Decode a Spike 3 image.bin to WAVs")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("info", help="print container summary")
    pi.add_argument("image")
    pi.set_defaults(func=_cmd_info)

    pl = sub.add_parser("list", help="list sound records")
    pl.add_argument("image")
    pl.add_argument("--limit", type=int, default=None)
    pl.set_defaults(func=_cmd_list)

    pe = sub.add_parser("extract", help="write per-sound WAVs")
    pe.add_argument("image")
    pe.add_argument("--out", required=True)
    pe.add_argument("--limit", type=int, default=None)
    pe.add_argument("--rate", type=int, default=SAMPLE_RATE)
    pe.set_defaults(func=_cmd_extract)

    ps = sub.add_parser("selftest", help="run a self-contained round-trip test")
    ps.set_defaults(func=_cmd_selftest)

    args = p.parse_args(argv)
    try:
        return args.func(args)
    except ValueError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
