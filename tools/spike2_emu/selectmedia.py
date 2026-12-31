#!/usr/bin/env python3
"""selectmedia.py - media preparation for the Spike 2 boot selector (item 90, v2).

The boot selector (tools/spike2_emu/codeselect/) can show a picture and an
animation per image, play a sound when the highlight moves, a sound on
confirm, and a music bed while an image is highlighted.  This tool turns card
images and loose files into the flat media directory the card builder
(mkmulticard.py --media-dir DIR) injects into /usr/local/codeselect/media/:

    art<N>.png     still art, PRE-SCALED to the panel size (RGBA)
    anim<N>.gif    animated GIF <= 512x288, <= 150 frames (5 s at 30 fps), <= 10 MB
    music<N>.wav   music bed, RIFF pcm_s16le 44100 Hz stereo
    move.wav       played on every LEFT/RIGHT/-/+ edge
    confirm.wav    played on START/SELECT, to completion, before the game boots
    confirm<N>.wav image N's OWN confirm sound; an image without one falls back
                   to confirm.wav
    media.json     the manifest (contract B of the v2 design):
                   {"images":[{"art":..,"anim":..|null,"music":..|null,"confirm":..|null},...],
                    "sound_move":..|null,"sound_confirm":..|null,"volume":50}

Subcommands (every one runs under WSL python3 and Windows python; ffmpeg is
used where it exists, PIL is the fallback for stills, nothing here derives
codec parameters - a cold card is REFUSED, not derived for minutes):

    logo  <card.raw> <out.png> [--size WxH]
          the title's own logo off the games partition (GameLogo.png,
          GameLogos/backglass_<model>.png, ALGameLogo.png), trimmed at IEND,
          scaled to the panel size.
    anim  <source> <out.gif> [--size WxH] [--seconds 5] [--fps N] [--start 0]
          source = a video file, or '<card.raw>:attract' = the clip the card's
          scene data names attract_background; ffmpeg two-pass palette GIF at
          the source's own frame rate (--fps pins one), shrunk along a fixed
          ladder - length first, the rate last - until it fits 10 MB / 150
          frames.
    sound <card.raw> <idx> <out.wav> [--max-seconds 2] [--fade-ms 200]
          ONE sound decoded off the card with the Spike 2 emulator; needs the
          Extract-time params cache for that card (never derives).
    synth click|chime <out.wav>
          the built-in fallbacks (pure python, no ffmpeg needed).
    wav   <in> <out.wav>
          any audio file -> the selector's WAV format.
    prepare --primary P --extra E... --out DIR [...]
          the whole set + media.json.  Per-image specs:
            --art  N=auto | none | PATH (a still) | VIDEO@T (the frame T seconds into
                   an .mp4/.mov/.mkv/.avi)
            --anim N=auto | none | PATH | '<card.raw>:attract', each optionally
                   '@START[:SECONDS[:FPS]]' (START seconds into the clip; a
                   length or rate left out follows --seconds and the source's
                   OWN frame rate, up to 5 s / 30 fps / 150 frames)
            --music N=PATH | none
            --sound-confirm  a BARE auto|synth|none|PATH is the menu-wide sound
                   (confirm.wav); 'N=auto|synth|none|PATH' gives image N its own
                   confirm<N>.wav.  'auto' there is that IMAGE's own card sound
                   (not the primary's), 'auto@IDX' another index of the same
                   catalog, and 'none' means "no sound of its own" - image N
                   falls back to confirm.wav.  Both forms may be given together.
            --keep-sound SLOT=WAV   take that finished WAV as it is: no source is
                   opened, nothing is cut, faded or levelled.  SLOT is move,
                   confirm, music:N, confirm:N, gmusic:G or gconfirm:G.  The app
                   passes it for a sound of the loaded card the user has not
                   changed; the slot's own spec is only recorded, never read
          --visual-only skips the sounds (sound_move/sound_confirm null, no WAV
          work; --music entries are still honoured) - the GUI's preview path.
          Every art<N>.png / anim<N>.gif / confirm<N>.wav gets a sidecar
          '<name>.src.json' {source, mtime, size, params}; when the sidecar still
          matches the source file and the parameters the file is kept and
          'cached' is printed, so a preview after a text-only change costs
          nothing (and a per-image confirm never re-boots the emulator).
          media.json records each image's 'art_source' / 'anim_source' /
          'confirm_source' (the spec strings) for the GUI to round-trip.  A
          synthetic sound is never cached: it is the fallback a cold params
          cache leaves behind, and the next run must try the card again.
          Leftovers of an earlier, bigger set are swept AFTER the targets are
          decided - a file the run keeps or regenerates is never deleted; a
          --visual-only run sweeps only art/anim leftovers (it says nothing
          about the sounds).
    check <DIR>
          validate a media directory against the contract, print the table
          (the .src.json sidecars are ignored: only what media.json names counts).
    info  <FILE>...
          dimensions / frames / duration / peak of media files.

See DESIGN.md ('Media') for the contract; mkmulticard.py consumes media.json.
"""
import argparse
import array
import hashlib
import json
import math
import os
import pickle
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

# ============================================================================ the contract
#: The whole set, bytes.  p2 has ~194 MB free on a stock rootfs and the
#: builder refuses at inject time against the REAL free space; this is the
#: number that stops a set from growing past what a card can take before a
#: byte is copied.  Raised from 20 MB with the 5 s / 30 fps animations (a
#: two-image card's two clips alone are ~15 MB now).
MEDIA_BUDGET = 96 << 20
MEDIA_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
#: THE ANIMATION CONTRACT (David, 2026-09-03: "we need them to run at
#: original fps (minimum 30fps would be ideal). we can limit them to 5
#: second clips to help with storage concerns").  A loop is at most
#: GIF_MAX_SECONDS long and plays at the source's own rate up to
#: GIF_MAX_NATIVE_FPS, so the frame cap is the product of the two; the byte
#: cap leaves room for an explicit --size up to the 512x288 ceiling (a busy
#: attract loop measures 7.65 MB there, ~5 MB at the two-card panel's own
#: 522x294, ~2.8 MB at three cards' 338x190 - what prepare renders at).
#: The selector
#: decodes a GIF ON DEMAND, one frame per tick, so the count costs it no
#: memory - only the card's storage, which is why there is a length cap at
#: all.  (Before: 30 frames / 1.5 MB, which turned a 13 s clip into 2 fps.)
GIF_MAX_SECONDS = 5.0
GIF_MAX_NATIVE_FPS = 30
GIF_MAX_FRAMES = int(GIF_MAX_SECONDS * GIF_MAX_NATIVE_FPS)     # 150
#: The fastest an EXPLICIT ':FPS' is honoured: the selector's own floor is
#: 20 ms a frame (art.c DELAY_MIN), and a GIF's centisecond delays alias
#: above that anyway.  A source's own rate is capped lower (30): a 60 fps
#: clip halves cleanly to 30, where 50 would drop every sixth frame.
GIF_MAX_FPS = 50
GIF_MAX_BYTES = 10 << 20                    # 10 MB
GIF_MAX_W, GIF_MAX_H = 512, 288
GIF_DEFAULT_DELAY_MS = 100                  # what the selector uses when a frame says 0
#: THE TEST PICTURES (PAD-1279): the card's own files for the boot menu's Settings >
#: Test pictures, one test= line each in images.conf.  A picture is kept PIXEL FOR
#: PIXEL - never enlarged, only fitted down to the screen - because judging a screen
#: is the point; a video or an animated GIF becomes a clip under the menu's own GIF
#: contract (the menu decodes GIF frames on the CPU, so a bigger one would crawl: it is
#: a preview, not a frame-rate test); any sound becomes the menu's WAV.
TEST_MAX = 64                               # codeselect conf.h CONF_MAX_TESTS
#: THE TEST CARD's lists (PAD-1279, DragonRR): what --test KIND:PATH puts an item under
#: "layered" (Simon, 2026-11-26): a clip with scenes over it, in the TEST CARD menu's own LAYERED SCENE TESTS list
TEST_KINDS = ("image", "video", "scene", "sound", "layered")
#: Simon (2026-11-22): --test clip:PATH puts a video on the card AS IT IS (.mp4/.mov/.m4v),
#: for the menu to play through the machine's own decoder (codeselect/gstclip.c) - in the
#: Videos list, beside the .padv ones
TEST_CLIP_EXTS = (".mp4", ".mov", ".m4v")
#: a test video plays WHOLE on the machine (codeselect video.h, a .padv: JPEG frames, 4:4:4)
#: - up to this long, at its own rate up to this fast; its sound is a WAV beside it
TEST_VIDEO_MAX_SECONDS = 300
TEST_VIDEO_MAX_FPS = 60
#: the JPEG quality of a .padv frame (ffmpeg -q:v: 2 best .. 31 worst)
PADV_QUALITY = 3
PADV_MAGIC = b"PADVJPG1"
TEST_PNG_MAX = (1360, 768)                  # the screen
TEST_AUDIO_EXTS = (".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".wma", ".aif", ".aiff")
TEST_LABEL_MAX = 199                        # codeselect CONF_STR - 1
WAV_RATE = 44100
#: THE SELECTOR'S OWN CARD GEOMETRY at the 1360x768 LCD (codeselect.c
#: layout_compute), mirrored here so a clip is rendered at EXACTLY the
#: size the panel shows it: art.c's fit_size never upscales and only fits
#: a bigger picture down, so a clip at (or under) the panel is blitted 1:1
#: - nothing resampled per frame on the machine (the old 384x216 was
#: box-filtered on every tick: 20 ms a frame under qemu against 1 ms),
#: nothing stored that is never shown.  The panel is the widest 16:9 the
#: card allows, capped so the title + subtitle block (TEXT_BLOCK px, the
#: C's TEXT_BLOCK) still fits under it (David, 2026-09-03: the picture is
#: the most important thing on the card).  Even sides, for ffmpeg.
LCD_W = 1360
CARD_MARGIN, CARD_GAP, CARD_H, CARD_PAD, TEXT_BLOCK = 60, 36, 460, 24, 118


def panel_geometry(n_images):
    """``(inner, art_h)`` of a card's picture panel for an n-image menu -
    layout_compute's numbers at scale 1."""
    vis = 3 if n_images > 4 else max(1, int(n_images))
    cw = (LCD_W - 2 * CARD_MARGIN - (vis - 1) * CARD_GAP) // vis
    inner = cw - 2 * CARD_PAD
    art_h = min(inner * 9 // 16, CARD_H - 2 * CARD_PAD - TEXT_BLOCK)
    return inner, art_h


#: A PICTURE THAT FILLS ITS TILE (PAD-2788) says so in its NAME: art0-full.png,
#: anim0-full.gif, gart0-full.png.  The menu program reads it there (art.c
#: art_is_full), so it needs no field of its own in images.conf or media.json.
FULL_SUFFIX = "-full"


def tile_size_for(n_images):
    """(w, h) of a whole card for an n-image menu - what a filled picture covers."""
    vis = 3 if n_images > 4 else max(1, int(n_images))
    return (LCD_W - 2 * CARD_MARGIN - (vis - 1) * CARD_GAP) // vis, CARD_H


#: The still of a filled tile is made at the size the tile has on a 1920x1080 screen (Spike 3
#: and most of the others): the menu shrinks it on a smaller one, and never has to enlarge it.
FULL_STILL_LINES = 1080


def full_still_size(n_images):
    """(w, h) of the PNG a filled tile is drawn from."""
    w, h = tile_size_for(n_images)
    return round(w * FULL_STILL_LINES / 768.0), round(h * FULL_STILL_LINES / 768.0)


def is_full_name(name):
    """Whether a media file's name says its picture fills the tile."""
    return os.path.splitext(os.path.basename(name or ""))[0].endswith(FULL_SUFFIX)


DEFAULT_VOLUME = 50
# Where the sound defaults come from (turtles_pro 1.59 catalog; the art report):
MOVE_IDX = 1717                 # 0.079 s stereo transient
MOVE_MAX_SECONDS = 0.5
#: ...and a move sound from a FILE, which had no limit at all (PAD-141: "maybe
#: put in a physical cap on the audio so people don't shoot themselves in the
#: foot by putting in a 30 second sample").  The selector never plays a move
#: sound over itself, so a long one is not a pile-up any more - it is a flipper
#: that goes quiet until the sample ends.  3 s keeps a short sting whole.
MOVE_FILE_MAX_SECONDS = 3.0
MOVE_FILE_FADE_MS = 150

#: HOW LONG A MUSIC BED MAY BE, and why it has a limit at all.  The selector
#: LOOPS this under a menu somebody looks at for a few seconds before pressing
#: START, so the useful length is a phrase, not a song - and the whole media
#: set has to fit MEDIA_BUDGET.  A 44100 Hz stereo 16-bit WAV is 176 KB per
#: second, so one three-minute game track is 31 MB: over the budget by itself,
#: with nothing left for the pictures.  Picking a track off a card and having
#: the tool refuse the whole set afterwards is the wrong way round (David,
#: 2026-09-02: two tracks made 46.38 MB and the preview simply stopped
#: drawing), so a bed is CUT to this by default and faded out of, which also
#: stops the loop clicking at the seam.  A spec may ask for a different
#: length: `--music 1=path.wav@30`.
MUSIC_MAX_SECONDS = 15.0
MUSIC_FADE_MS = 400
CONFIRM_IDX = 350               # 'SOUND: STINGER' 1.54 s
CONFIRM_SECONDS = 1.5
CONFIRM_FADE_MS = 200
ATTRACT_CLIP = "attract_background"
LOGO_CANDIDATES = ("assets/lcd/GameLogo.png",
                   "assets/lcd/GameLogos/backglass_{model}.png",
                   "assets/lcd/ALGameLogo.png")
FORBIDDEN_OUTPUT_PREFIXES = ("/mnt/d/Pinball/images", "D:/Pinball/images", "D:\\Pinball\\images",
                             "/mnt/wsl/cards/library")       # the library on the card store (PAD-966)
PARAMS_CACHE_DIRNAME = "pinball_spike2_params"
PARAMS_REV_TAG = ".r2"
# an art spec 'PATH@T' grabs a frame of these.  .webm and .flv (item 120): what PAD
# extracts from a JJP game (GNR's clips are VP9 .webm); the tab's VIDEO_EXTS matches.
# .ogv (PAD-342): a Barrels of Fun game's clips are Theora .ogv files in its pack.
VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv", ".ogv")
SIDECAR_SUFFIX = ".src.json"                            # art<N>.png.src.json / anim<N>.gif.src.json
STILL_SIGNATURES = ((b"\x89PNG\r\n\x1a\n", "PNG"), (b"\xff\xd8\xff", "JPEG"), (b"GIF87a", "GIF"),
                    (b"GIF89a", "GIF"), (b"BM", "BMP"), (b"II*\x00", "TIFF"), (b"MM\x00*", "TIFF"))
STILL_KINDS = "PNG/JPEG/GIF/BMP/TIFF/WebP"
_NUM_RE = r"\d+(?:\.\d+)?"
ANIM_PARAMS_RE = re.compile(r"^(%s)(?::(%s)(?::(\d+))?)?$" % (_NUM_RE, _NUM_RE))   # START[:SECONDS[:FPS]]
ART_AT_RE = re.compile(r"^%s$" % _NUM_RE)                                             # T
SOUND_AT_RE = re.compile(r"^\d+$")                                                    # auto@IDX
# THE PICTURE BEHIND THE WHOLE MENU (PAD-2788): made at a 1080-line screen's size, which the
# menu shrinks to a smaller one; --backdrop-size names another (Spike 2's LCD)
BACKDROP_FILE = "backdrop.png"
# ONE SONG UNDER THE WHOLE MENU (PAD-2788): played whole, so it may be much longer than a tile's
# bed; five minutes is 53 MB of the 96 MB budget.  Only a song that is cut gets a fade.
SOUNDTRACK_FILE = "soundtrack.wav"
SOUNDTRACK_MAX_SECONDS = 300.0
SOUNDTRACK_FADE_MS = 3000
BACKDROP_SIZE = (1920, 1080)
STALE_FULL_RE = re.compile(r"^(?:backdrop\.png|soundtrack\.wav|(?:art|anim|music)\d+(?:-full)?\.(?:png|gif|wav)"
                           r"|test\d+\.(?:png|gif|wav|padv)"
                           r"|confirm\d+\.wav|(?:move|confirm)\.wav"
                           r"|gart\d+(?:-full)?\.png|ganim\d+(?:-full)?\.gif"
                           r"|(?:gmusic|gconfirm)\d+\.wav)$")
STALE_VISUAL_RE = re.compile(r"^(?:backdrop\.png|g?art\d+(?:-full)?\.png|g?anim\d+(?:-full)?\.gif)$")


class Refused(Exception):
    """A request the tool will not carry out; the message says why."""


def say(msg):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


# ============================================================================ pure helpers
def parse_size(s):
    """'512x288' -> (512, 288)."""
    m = re.match(r"^\s*(\d+)\s*[xX]\s*(\d+)\s*$", s or "")
    if not m:
        raise Refused("size must be WxH, not %r" % (s,))
    w, h = int(m.group(1)), int(m.group(2))
    if w < 8 or h < 8:
        raise Refused("size %dx%d is too small" % (w, h))
    return w, h


def panel_size_for(n_images):
    """The picture (still and animation) for an n-image menu: the largest
    even 16:9 that fits the panel - 522x294 for one or two cards, 338x190
    for three (and the carousel of five and more), 234x132 for four."""
    inner, art_h = panel_geometry(n_images)
    w = min(inner, art_h * 16 // 9)
    return w - w % 2, art_h - art_h % 2


def is_png(data):
    return data[:8] == b"\x89PNG\r\n\x1a\n"


def trim_png(data):
    """The PNG up to and including its IEND chunk.

    A slot-replaced logo (the 1987 card) is a 71,925-byte PNG zero-padded to
    the original's 379,645 bytes; stb stops at IEND so it decodes, but the
    padding wastes card space and confuses digests.  Raises Refused when the
    bytes are not a PNG or have no IEND."""
    if not is_png(data):
        raise Refused("not a PNG (no signature)")
    pos = 8
    n = len(data)
    while pos + 8 <= n:
        length = struct.unpack_from(">I", data, pos)[0]
        ctype = data[pos + 4:pos + 8]
        end = pos + 8 + length + 4
        if end > n:
            break
        if ctype == b"IEND":
            return bytes(data[:end])
        pos = end
    raise Refused("PNG has no IEND chunk (truncated?)")


def png_size(data):
    """(w, h) from the IHDR, or None."""
    if not is_png(data) or len(data) < 24 or data[12:16] != b"IHDR":
        return None
    return struct.unpack_from(">II", data, 16)


def gif_info(data):
    """{'w','h','frames','delays_ms','bytes','duration_ms'} of a GIF, parsed by hand
    (no PIL): walks every block; a frame's delay is the Graphic Control Extension
    that precedes it (0 -> the selector's 100 ms, reported as such)."""
    if data[:6] not in (b"GIF89a", b"GIF87a"):
        raise Refused("not a GIF")
    w, h, packed = struct.unpack_from("<HHB", data, 6)
    pos = 13
    if packed & 0x80:
        pos += 3 * (2 << (packed & 7))
    delays = []
    pending = None
    n = len(data)

    def skip_subblocks(p):
        while p < n:
            ln = data[p]
            p += 1
            if ln == 0:
                return p
            p += ln
        return p

    while pos < n:
        b = data[pos]
        if b == 0x3B:
            break
        if b == 0x21:
            label = data[pos + 1]
            if label == 0xF9 and pos + 7 < n:
                pending = struct.unpack_from("<H", data, pos + 4)[0] * 10
            pos = skip_subblocks(pos + 2)
        elif b == 0x2C:
            lp = data[pos + 9]
            pos += 10
            if lp & 0x80:
                pos += 3 * (2 << (lp & 7))
            pos += 1                       # LZW min code size
            pos = skip_subblocks(pos)
            delays.append(pending if pending else GIF_DEFAULT_DELAY_MS)
            pending = None
        else:
            raise Refused("GIF: unknown block 0x%02x at %d" % (b, pos))
    return {"w": w, "h": h, "frames": len(delays), "delays_ms": delays,
            "bytes": len(data), "duration_ms": sum(delays)}


def check_media_name(name):
    if not MEDIA_NAME_RE.match(name or ""):
        raise Refused("media name %r: only [A-Za-z0-9._-] are allowed (flat, no directories)" % (name,))
    return name


def model_from_title(title):
    """'turtles_pro' -> 'pro' (the GameLogos/backglass_<model>.png suffix); '' when unknown."""
    m = re.search(r"_(le|prem|pro)$", title or "")
    return m.group(1) if m else ""


def split_source(s):
    """A video path, or '<card.raw>:<clip>' -> (path, clip|None).  Windows drive
    letters are not clips: the prefix must be an existing file."""
    if os.path.isfile(s):
        return s, None
    if ":" in s:
        path, tok = s.rsplit(":", 1)
        if tok and "/" not in tok and "\\" not in tok and os.path.isfile(path):
            return path, tok
    raise Refused("source %r is neither a file nor '<card.raw>:attract'" % (s,))


def split_index_spec(spec, n):
    """The grammar every per-image flag shares: 'N=value' -> (N, 'value'), a bare
    'value' -> (None, 'value').  Refuses an index outside 0..n-1."""
    if "=" not in spec:
        return None, spec
    idx, val = spec.split("=", 1)
    idx = idx.strip()
    if not idx.isdigit() or not (0 <= int(idx) < n):
        raise Refused("image index in %r must be 0..%d" % (spec, n - 1))
    return int(idx), val.strip()


def parse_index_spec(specs, n, default):
    """['1=auto', '0=none'] (or a bare 'none' for every image) -> a list of n values.
    Refuses an index outside 0..n-1 and a spec without '='."""
    out = [default] * n
    for spec in specs or []:
        idx, val = split_index_spec(spec, n)
        if idx is None:
            out = [val] * n
        else:
            out[idx] = val
    return out


def parse_sound_specs(specs, n, default):
    """--sound-confirm's mixed forms -> (menu_wide, [per_image|None, ...]).

    A BARE value ('auto', 'synth', 'none', a path) is the menu-wide sound - the one
    every image falls back to; 'N=value' is image N's OWN sound.  The two forms may be
    given together and in any order; the last bare value wins, as does the last entry
    for an index.  An image nobody named gets None: no sound of its own.  This is the
    one place the per-image grammar differs from --art/--anim/--music, where a bare
    value applies to every image - here it names the fallback instead."""
    wide = default
    per = [None] * n
    for spec in specs or []:
        idx, val = split_index_spec(spec, n)
        if idx is None:
            wide = val
        else:
            per[idx] = val
    return wide, per


# ---- per-image specs (pure: nothing here touches the filesystem) ---------------------------
def _split_at(spec):
    """'X@tail' -> ('X', 'tail') when the tail looks like parameters (digits, dots,
    colons - possibly empty), else (spec, None): a path holding a literal '@'
    ('clip@home.mp4') stays a path."""
    if "@" in spec:
        head, tail = spec.rsplit("@", 1)
        if re.match(r"^[\d.:]*$", tail):
            return head, tail
    return spec, None


def is_video_path(path):
    return (path or "").lower().endswith(VIDEO_EXTS)


def parse_anim_spec(spec, start=0.0, seconds=GIF_MAX_SECONDS, fps=GIF_MAX_NATIVE_FPS):
    """One --anim value -> {'kind': 'none'} or
    {'kind': 'auto'|'file', 'source': PATH|'<card>:clip'|None, 'start', 'seconds', 'fps', 'spec'}.

    'auto' / 'auto@START[:SECONDS[:FPS]]' = the card's attract clip; 'PATH' / 'PATH@...'
    a video file; '<card.raw>:attract' / '...:attract@...' a clip off another card.
    START is seconds into the source; SECONDS falls back to the run's --seconds
    and FPS to the source's own rate (the run's --fps only when that cannot be
    read); the GIF budget ladder clamps them."""
    spec = (spec or "").strip()
    if not spec:
        raise Refused("animation spec is empty (use none, auto, or a path)")
    if spec == "none":
        return {"kind": "none", "spec": spec}
    if spec.startswith(("auto@", "none@")):
        head, tail = spec.split("@", 1)          # a keyword's '@' is always the separator
    else:
        head, tail = _split_at(spec)
    # ``*_explicit`` = the spec pinned this number, so keep it; otherwise the
    # length and rate are free to follow the source (native fps, see
    # _prepare_anim).  The app sends a bare 'auto' / '<path>' now (the
    # Start/Length/FPS controls are gone), so the common case is not explicit.
    p = {"start": float(start), "seconds": float(seconds), "fps": int(fps),
         "seconds_explicit": False, "fps_explicit": False}
    if tail is not None:
        m = ANIM_PARAMS_RE.match(tail)
        if not m:
            raise Refused("animation %r: after '@' comes START[:SECONDS[:FPS]], not %r" % (spec, tail))
        p["start"] = float(m.group(1))
        if m.group(2):
            p["seconds"] = float(m.group(2))
            p["seconds_explicit"] = True
        if m.group(3):
            p["fps"] = int(m.group(3))
            p["fps_explicit"] = True
    if p["seconds"] <= 0 or p["fps"] <= 0:
        raise Refused("animation %r: seconds and fps must be positive" % (spec,))
    if p["start"] < 0:
        raise Refused("animation %r: start must be >= 0" % (spec,))
    if head == "none":
        raise Refused("animation %r: 'none' takes no parameters" % (spec,))
    if head == "auto":
        return dict(kind="auto", source=None, spec=spec, **p)
    if not head:
        raise Refused("animation %r: no source before '@'" % (spec,))
    return dict(kind="file", source=head, spec=spec, **p)


def parse_art_spec(spec):
    """One --art value -> {'kind': 'none'|'auto'} or {'kind': 'file', 'source': PATH} or
    {'kind': 'video', 'source': PATH, 'at': T} ('VIDEO@T' = the frame T seconds into an
    .mp4/.mov/.mkv/.avi; a bare video path is its first frame).  Every dict carries 'spec'."""
    spec = (spec or "").strip()
    if not spec:
        raise Refused("art spec is empty (use none, auto, or a path)")
    if spec in ("none", "auto"):
        return {"kind": spec, "spec": spec}
    head, tail = _split_at(spec)
    if tail is not None:
        if not ART_AT_RE.match(tail):
            raise Refused("art %r: after '@' comes the time in seconds, not %r" % (spec, tail))
        if not is_video_path(head):
            raise Refused("art %r: '@T' picks a frame of a video (%s), and %s is not one"
                          % (spec, "/".join(e[1:] for e in VIDEO_EXTS), head or "''"))
        return {"kind": "video", "source": head, "at": float(tail), "spec": spec}
    if is_video_path(head):
        return {"kind": "video", "source": head, "at": 0.0, "spec": spec}
    return {"kind": "file", "source": head, "spec": spec}


def parse_sound_spec(spec, idx=None):
    """One --sound-move / --sound-confirm value (bare or the right of 'N=') ->
    {'kind': 'none'|'synth'|'auto'|'file', 'source': PATH|None, 'idx': int|None, 'spec': ...}.

    'none' = no sound, 'synth' = the built-in click/chime, 'auto' = the catalog sound
    the tool picked for that slot off the card, 'auto@IDX' another index of the same
    catalog ('selectmedia.py sound <card.raw> IDX out.wav' auditions one), and anything
    else an audio file.  A path holding a literal '@' stays a path: only digits after
    it are an index, exactly as --art's '@T' only takes a number."""
    spec = (spec or "").strip()
    if not spec:
        raise Refused("sound spec is empty (use none, synth, auto, or a path)")
    if spec in ("none", "synth", "auto"):
        return {"kind": spec, "source": None, "idx": None if spec != "auto" else idx, "spec": spec}
    if spec.startswith(("auto@", "synth@", "none@")):
        head, tail = spec.split("@", 1)          # a keyword's '@' is always the separator
    else:
        head, tail = _split_at(spec)
    if tail is None:
        return {"kind": "file", "source": spec, "idx": None, "spec": spec}
    if not SOUND_AT_RE.match(tail):
        raise Refused("sound %r: only auto takes a number after '@' (auto@12 is the card's own "
                      "sound 12), and a sound file always plays from its start; use the file's "
                      "name without '@%s'" % (spec, tail))
    if head != "auto":
        raise Refused("sound %r: only auto takes a number after '@' (auto@12 is the card's own "
                      "sound 12); use the file's name without '@%s'" % (spec, tail))
    return {"kind": "auto", "source": None, "idx": int(tail), "spec": spec}


def still_kind(path):
    """'PNG'/'JPEG'/'GIF'/'BMP'/'TIFF'/'WebP' by signature, or None (a card image, a
    video, a text file...).  Sniffed BEFORE any decoder sees the file, so a 7.8 GB
    card handed in as art is refused in microseconds."""
    with open(path, "rb") as f:
        head = f.read(16)
    for sig, kind in STILL_SIGNATURES:
        if head.startswith(sig):
            return kind
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "WebP"
    return None


# ---- the sidecar cache ----------------------------------------------------------------------
def sidecar_path(target):
    return target + SIDECAR_SUFFIX


def source_stamp(path):
    """{'source': abspath, 'mtime', 'size'} of a source file (a still, a video, or a
    whole card - stat only, never opened)."""
    st = os.stat(path)
    return {"source": os.path.abspath(path), "mtime": st.st_mtime, "size": st.st_size}


def _json_norm(params):
    return json.loads(json.dumps(params))


def cache_matches(sidecar, stamp, params):
    """True when a sidecar dict records exactly this source (path, mtime, size) and
    these generation parameters (compared after a JSON round trip: tuples == lists)."""
    if not isinstance(sidecar, dict):
        return False
    return (sidecar.get("source") == stamp["source"] and sidecar.get("mtime") == stamp["mtime"]
            and sidecar.get("size") == stamp["size"] and sidecar.get("params") == _json_norm(params))


def read_sidecar(target):
    try:
        with open(sidecar_path(target), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_sidecar(target, stamp, params):
    d = dict(stamp)
    d["params"] = _json_norm(params)
    with open(sidecar_path(target), "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, sort_keys=True)
        f.write("\n")


def drop_sidecar(target):
    try:
        os.remove(sidecar_path(target))
    except OSError:
        pass


def is_cached(target, stamp, params):
    """The target exists and its sidecar matches: keep it, print 'cached'."""
    return os.path.isfile(target) and cache_matches(read_sidecar(target), stamp, params)


def check_output_dir(path):
    """Refuse an output under David's card library; return the absolute path."""
    a = os.path.abspath(path)
    n = os.path.normpath(os.path.realpath(a) if os.path.exists(a) else
                         os.path.join(os.path.realpath(os.path.dirname(a)), os.path.basename(a)))
    # the spelled path is tested too: a WSL-style /mnt/d/... typed on Windows (or the
    # reverse) must still be recognised, whatever abspath makes of it
    forms = {n.replace("\\", "/").lower(), path.replace("\\", "/").lower().rstrip("/")}
    for pre in FORBIDDEN_OUTPUT_PREFIXES:
        p = pre.replace("\\", "/").lower()
        for f in forms:
            if f == p or f.startswith(p + "/"):
                raise Refused("refusing to write under %s (David's card library): %s" % (pre, path))
    return a


# ---- the manifest ---------------------------------------------------------------------------
def build_manifest(images, sound_move=None, sound_confirm=None, volume=DEFAULT_VOLUME,
                   sources=None, sound_move_source=None, sound_confirm_source=None,
                   groups=None, backdrop=None, backdrop_source=None, soundtrack=None,
                   soundtrack_source=None):
    """images = [(art|None, anim|None, music|None[, confirm|None]), ...] -> the media.json
    dict.  A row's fourth field is the image's OWN confirm sound; null (or a 3-field row)
    means it falls back to the menu-wide sound_confirm.
    sources = [(art_spec, anim_spec[, confirm_spec[, music_spec]]), ...] (one per image)
    adds 'art_source' / 'anim_source' / 'confirm_source' / 'music_source' - the spec
    strings the GUI round-trips; a shorter row leaves the rest null.
    groups = [{"members": [i, ...], "art": name|None, "anim": name|None,
    "art_source": spec|None, "anim_source": spec|None}, ...] is a RANDOM card's own
    picture (item 106) - one entry per group, in group order.  It is a CARD's media,
    not an image's, which is why it cannot live in the rows: a group card has no
    image of its own.  The key is left OUT of the manifest when there are no groups,
    so a card without one is byte for byte what this tool has always written.
    sound_move_source / sound_confirm_source are the specs the two MENU sounds were
    rendered from, so a set whose sound was CHANGED (its file is still there, but from
    a different source) reads as stale rather than ready - see the GUI's
    _sounds_missing (David: "i changed the move sound, but it's not playing").
    backdrop / backdrop_source are the picture behind the whole menu and the file it was
    made from (PAD-2788); left out without one, like the groups.  soundtrack /
    soundtrack_source are the song under the whole menu, the same way."""
    vol = int(volume)
    if not (0 <= vol <= 100):
        raise Refused("volume must be 0..100")
    out = {"images": [], "sound_move": sound_move or None,
           "sound_confirm": sound_confirm or None, "volume": vol,
           "sound_move_source": sound_move_source or None,
           "sound_confirm_source": sound_confirm_source or None}
    if backdrop:
        check_media_name(backdrop)
        out["backdrop"], out["backdrop_source"] = backdrop, backdrop_source or None
    if soundtrack:
        check_media_name(soundtrack)
        out["soundtrack"], out["soundtrack_source"] = soundtrack, soundtrack_source or None
    if sources is not None and len(sources) != len(images):
        raise Refused("build_manifest: %d sources for %d images" % (len(sources), len(images)))
    for i, row_in in enumerate(images):
        art, anim, music = row_in[0], row_in[1], row_in[2]
        confirm = row_in[3] if len(row_in) > 3 else None
        for nm in (art, anim, music, confirm, sound_move, sound_confirm):
            if nm:
                check_media_name(nm)
        row = {"art": art or None, "anim": anim or None, "music": music or None,
               "confirm": confirm or None}
        if sources is not None:
            src = tuple(sources[i])
            row["art_source"], row["anim_source"] = src[0], src[1]
            row["confirm_source"] = src[2] if len(src) > 2 else None
            row["music_source"] = src[3] if len(src) > 3 else None
        out["images"].append(row)
    for gi, g in enumerate(groups or []):
        members = [int(m) for m in (g.get("members") or [])]
        if not members:
            raise Refused("build_manifest: group %d has no members" % gi)
        for nm in (g.get("art"), g.get("anim")):
            if nm:
                check_media_name(nm)
        out.setdefault("groups", []).append(
            {"members": members, "art": g.get("art") or None,
             "anim": g.get("anim") or None,
             "music": g.get("music") or None,
             "confirm": g.get("confirm") or None,
             "art_source": g.get("art_source") or None,
             "anim_source": g.get("anim_source") or None,
             "music_source": g.get("music_source") or None,
             "confirm_source": g.get("confirm_source") or None})
    return out


def validate_manifest(m):
    """Raise Refused unless *m* has exactly the media.json shape."""
    if not isinstance(m, dict) or not isinstance(m.get("images"), list):
        raise Refused("media.json: 'images' must be a list")
    if not m["images"]:
        raise Refused("media.json: no images")
    for i, im in enumerate(m["images"]):
        if not isinstance(im, dict):
            raise Refused("media.json: images[%d] is not an object" % i)
        for k in ("art", "anim", "music", "confirm"):
            v = im.get(k)
            if v is not None:
                if not isinstance(v, str):
                    raise Refused("media.json: images[%d].%s must be a name or null" % (i, k))
                check_media_name(v)
        for k in ("art_source", "anim_source", "confirm_source", "music_source"):
            v = im.get(k)
            if v is not None and not isinstance(v, str):
                raise Refused("media.json: images[%d].%s must be a spec string or null" % (i, k))
        extra = set(im) - {"art", "anim", "music", "confirm",
                           "art_source", "anim_source", "confirm_source",
                           "music_source"}
        if extra:
            raise Refused("media.json: images[%d] has unknown keys %s" % (i, sorted(extra)))
    groups = m.get("groups")
    if groups is not None:
        if not isinstance(groups, list):
            raise Refused("media.json: 'groups' must be a list")
        for gi, g in enumerate(groups):
            if not isinstance(g, dict):
                raise Refused("media.json: groups[%d] is not an object" % gi)
            members = g.get("members")
            if not isinstance(members, list) or not members or \
                    not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0
                            for x in members):
                raise Refused("media.json: groups[%d].members must be a list of image "
                              "indexes" % gi)
            for k in ("art", "anim", "music", "confirm"):
                v = g.get(k)
                if v is not None:
                    if not isinstance(v, str):
                        raise Refused("media.json: groups[%d].%s must be a name or null"
                                      % (gi, k))
                    check_media_name(v)
            for k in ("art_source", "anim_source", "music_source", "confirm_source"):
                v = g.get(k)
                if v is not None and not isinstance(v, str):
                    raise Refused("media.json: groups[%d].%s must be a spec string or null"
                                  % (gi, k))
            extra = set(g) - {"members", "art", "anim", "music", "confirm",
                              "art_source", "anim_source", "music_source",
                              "confirm_source"}
            if extra:
                raise Refused("media.json: groups[%d] has unknown keys %s"
                              % (gi, sorted(extra)))
    for k in ("sound_move", "sound_confirm", "backdrop", "soundtrack"):
        v = m.get(k)
        if v is not None:
            if not isinstance(v, str):
                raise Refused("media.json: %s must be a name or null" % k)
            check_media_name(v)
    for k in ("sound_move_source", "sound_confirm_source", "backdrop_source", "soundtrack_source"):
        v = m.get(k)
        if v is not None and not isinstance(v, str):
            raise Refused("media.json: %s must be a spec string or null" % k)
    vol = m.get("volume", DEFAULT_VOLUME)
    if not isinstance(vol, int) or isinstance(vol, bool) or not (0 <= vol <= 100):
        raise Refused("media.json: volume must be an integer 0..100")
    # PAD-1279: the test pictures, [{"file", "label", "source"}] (absent: none)
    tests = m.get("tests")
    if tests is not None:
        if not isinstance(tests, list) or len(tests) > TEST_MAX:
            raise Refused("media.json: 'tests' must be a list of at most %d" % TEST_MAX)
        for k, t in enumerate(tests):
            if not isinstance(t, dict) or not isinstance(t.get("file"), str)                     or not isinstance(t.get("label", ""), str):
                raise Refused("media.json: tests[%d] must be {\"file\", \"label\"}" % k)
            check_media_name(t["file"])
            if t.get("kind") is not None and t["kind"] not in TEST_KINDS:
                raise Refused("media.json: tests[%d].kind is %r, not one of %s"
                              % (k, t["kind"], ", ".join(TEST_KINDS)))
            if t.get("sound") is not None:
                if not isinstance(t["sound"], str) or not t["sound"].lower().endswith(".wav"):
                    raise Refused("media.json: tests[%d].sound must be a .wav name" % k)
                check_media_name(t["sound"])
            # THE LAYERED TEST (Simon, 2026-11-23): a test video's scene overlay, beside it with
            # its name (codeselect/overlay.h) - only a TEST CARD video's, which plays whole
            if t.get("overlay") is not None:
                ov = t["overlay"]
                # Simon (2026-11-26): a layered test is its own kind ("layered"), the overlay's only owner now
                if not isinstance(ov, str) or not ov.lower().endswith(".pado") \
                        or t.get("kind") not in ("video", "layered") \
                        or os.path.splitext(ov)[0] != os.path.splitext(t["file"])[0]:
                    raise Refused("media.json: tests[%d].overlay must be the video's own name as a .pado" % k)
                check_media_name(ov)
            extra = set(t) - {"file", "label", "source", "kind", "sound", "overlay"}
            if extra:
                raise Refused("media.json: tests[%d] has unknown keys %s" % (k, sorted(extra)))
    return m


def test_card_files(m):
    """The files of the TEST CARD's own items (those with a kind, PAD-1279): they ride on
    the card's own p3, not in the menu's media budget."""
    out = []
    for t in (m.get("tests") or []):
        if t.get("kind"):
            out += [n for n in (t.get("file"), t.get("sound"), t.get("overlay")) if n]
    return out


def manifest_files(m):
    """Every media name the manifest references, in order, without duplicates."""
    names = []
    for t in (m.get("tests") or []):
        for key in ("file", "sound", "overlay"):
            if t.get(key) and t[key] not in names:
                names.append(t[key])
    for im in m["images"]:
        for k in ("art", "anim", "music", "confirm"):
            if im.get(k) and im[k] not in names:
                names.append(im[k])
    # a RANDOM card's own picture is referenced by nothing else: it is not any
    # image's, so without this it is neither staged onto the card nor kept by
    # the stale sweep
    for g in (m.get("groups") or []):
        for k in ("art", "anim", "music", "confirm"):
            if g.get(k) and g[k] not in names:
                names.append(g[k])
    for k in ("sound_move", "sound_confirm", "backdrop", "soundtrack"):
        if m.get(k) and m[k] not in names:
            names.append(m[k])
    return names


def media_costs(m, sizes):
    """What each CARD asks the budget for -> ([(index, bytes, heaviest, its bytes)], shared).

    Biggest card first.  A file two cards name is counted for BOTH: the
    question these rows answer is "which card is expensive", not "what does
    the directory store", and the two differ only when art is reused.
    `shared` is the menu-wide move/confirm sounds and background, which no card owns.
    mkmulticard.py's plan_media derives the same rows for its own refusal.
    """
    rows = []
    for i, im in enumerate(m.get("images") or []):
        names = [im.get(k) for k in ("art", "anim", "music", "confirm")]
        names = [n for n in names if n and n in sizes]
        big = max(names, key=lambda n: sizes[n]) if names else None
        rows.append((i, sum(sizes[n] for n in names), big, sizes[big] if big else 0))
    # the menu-wide sounds, the background picture and (PAD-1279) the test pictures: no card owns them
    shared_names = [m.get("sound_move"), m.get("sound_confirm"), m.get("backdrop"), m.get("soundtrack")] +         [t.get("file") for t in (m.get("tests") or [])]
    shared = sum(sizes[n] for n in set(shared_names) if n and n in sizes)
    rows.sort(key=lambda r: -r[1])
    return rows, shared


def budget_share(nimages, shared):
    """What ONE card may spend: the budget less the menu-wide sounds, split evenly."""
    return max(0, MEDIA_BUDGET - shared) // max(1, nimages)


def check_budget(sizes, manifest=None):
    """{name: bytes} -> total; Refused when the set is over MEDIA_BUDGET.

    With the manifest the refusal SAYS WHERE THE BUDGET WENT - the per-image
    share and the heaviest cards - because "over budget" on its own leaves the
    owner to guess which of five animations to re-encode (item 105).
    """
    total = sum(sizes.values())
    if total <= MEDIA_BUDGET:
        return total
    why = ["media set is %s, over the %s budget (%d files)"
           % (fmt_bytes(total), fmt_bytes(MEDIA_BUDGET), len(sizes))]
    rows, shared = media_costs(manifest, sizes) if manifest else ([], 0)
    if rows:
        share = budget_share(len(rows), shared)
        why.append("  the menu-wide sounds and background cost %s, leaving %s for %d images: %s each"
                   % (fmt_bytes(shared), fmt_bytes(max(0, MEDIA_BUDGET - shared)),
                      len(rows), fmt_bytes(share)))
        why.append("  heaviest: " + ", ".join(
            "image %d asks %s%s" % (i, fmt_bytes(b), " (%s %s)" % (big, fmt_bytes(bb)) if big else "")
            for i, b, big, bb in rows[:3] if b))
        over = [i for i, b, _, _ in rows if b > share]
        if over:
            why.append("  over the share: %s" % ", ".join("image %d" % i for i in over))
        why.append("  a file two images share is counted for both")
    raise Refused("\n".join(why))


def fmt_bytes(n):
    if n >= 1 << 20:
        return "%.2f MB" % (n / float(1 << 20))
    if n >= 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%d B" % n


# ---- the GIF budget planner ---------------------------------------------------------------
class GifPlan(object):
    """One encode attempt: size, length and rate.  cost() orders the ladder."""
    __slots__ = ("w", "h", "seconds", "fps")

    def __init__(self, w, h, seconds, fps):
        self.w, self.h, self.seconds, self.fps = int(w), int(h), float(seconds), int(fps)

    @property
    def frames(self):
        return int(round(self.seconds * self.fps))

    def cost(self):
        return self.w * self.h * self.frames

    def __repr__(self):
        return "%dx%d %.1fs %dfps (%d frames)" % (self.w, self.h, self.seconds, self.fps, self.frames)

    def __eq__(self, o):
        return isinstance(o, GifPlan) and (self.w, self.h, self.seconds, self.fps) == (o.w, o.h, o.seconds, o.fps)


GIF_MIN_W = 256                 # the smallest panel the menu draws (4+ images)
GIF_MIN_SECONDS = 1.5
GIF_MIN_FPS = 5


def _even(x):
    """Nearest even integer (ffmpeg's scalers and the GIF panel want even sizes;
    rounding to nearest keeps the aspect from drifting down the ladder)."""
    return 2 * int(round(x / 2.0))


def _scaled(w, h, factor, floor_w):
    nw = max(floor_w, _even(w * factor))
    nh = max(2, _even(h * nw / float(w)))
    return nw, nh


def _fit_panel(size):
    """*size* inside the 512x288 cap, aspect kept, even sides."""
    w, h = size
    if w > GIF_MAX_W or h > GIF_MAX_H:
        f = min(GIF_MAX_W / float(w), GIF_MAX_H / float(h))
        w, h = _even(w * f), _even(h * f)
    return w, h


def full_gif_size(n_images):
    """The size a filled tile's GIF is made at: the tile's shape, even sides, and no
    more PIXELS than any other clip (512x288) - what a frame costs the machine to
    decode is its area.  The menu enlarges it to the tile as it draws."""
    w, h = tile_size_for(n_images)
    f = min(1.0, math.sqrt(GIF_MAX_W * GIF_MAX_H / float(w * h)))
    return 2 * int(w * f / 2), 2 * int(h * f / 2)


def _fit_length(seconds, fps, max_seconds=GIF_MAX_SECONDS):
    """The loop's length at *fps*: at most *max_seconds*, GIF_MAX_SECONDS and
    GIF_MAX_FRAMES, at least one frame.  LENGTH IS WHAT GIVES, NEVER THE
    RATE - the old clamp did it the other way round and turned a 13 s ask at
    30 fps into 13 s at 2 fps (David's clip, 2026-09-03)."""
    seconds = min(float(seconds), float(max_seconds), GIF_MAX_SECONDS)
    if round(seconds * fps) > GIF_MAX_FRAMES:
        seconds = GIF_MAX_FRAMES / float(fps)
    return max(1.0 / fps, seconds)


def gif_first_plan(size, seconds=GIF_MAX_SECONDS, fps=GIF_MAX_NATIVE_FPS, fill=False):
    """Clamp an EXPLICIT request to the contract: <= 512x288 (aspect kept),
    the rate as asked up to GIF_MAX_FPS (the selector's own 20 ms floor), the
    length cut to fit GIF_MAX_SECONDS / GIF_MAX_FRAMES - length first, rate
    kept."""
    w, h = size if fill else _fit_panel(size)
    seconds = float(seconds)
    fps = int(fps)
    if seconds <= 0 or fps <= 0:
        raise Refused("seconds and fps must be positive")
    fps = min(fps, GIF_MAX_FPS)
    return GifPlan(w, h, _fit_length(seconds, fps), fps)


def gif_native_plan(size, fps, max_seconds=GIF_MAX_SECONDS, fill=False):
    """A plan at the SOURCE's own frame rate (GIF_MIN_FPS..GIF_MAX_NATIVE_FPS;
    a 60 fps clip is rendered at 30), its length cut so the loop fits
    GIF_MAX_SECONDS / GIF_MAX_FRAMES - the same length-first rule as
    :func:`gif_first_plan`.  David: "10fps sucks... make it the original
    fps", then "minimum 30fps would be ideal. we can limit them to 5 second
    clips"."""
    w, h = size if fill else _fit_panel(size)
    fps = max(GIF_MIN_FPS, min(GIF_MAX_NATIVE_FPS, int(round(fps or 0)) or GIF_MIN_FPS))
    return GifPlan(w, h, _fit_length(GIF_MAX_SECONDS, fps, max_seconds), fps)


#: The rates the byte-budget ladder falls back through, in order - and THE
#: RATE IS THE LAST THING TO GIVE (David: "minimum 30fps would be ideal"):
#: only after the loop is down to 2 s and the picture to 320 wide does it
#: leave 30, and the low steps come after everything else is at its floor.
LADDER_FPS_HIGH = (24, 20, 15)
LADDER_FPS_LOW = (10, 8, 6, GIF_MIN_FPS)


def gif_shrink(plan):
    """The next cheaper plan, or None at the floor.  Order of the ladder: the
    length down a second at a time to 2 s, the picture down in 12.5 % steps
    to 320 wide, the rate to 24 / 20 / 15, the picture to 256 wide, the
    length to 1.5 s, and last the rate to 10 / 8 / 6 / 5.  Every step
    strictly lowers cost().  A 5 s / 30 fps attract loop at 512x288 measures
    7.65 MB, so in practice the first step (4 s) is as far as a busy clip
    falls."""
    w, h, s, f = plan.w, plan.h, plan.seconds, plan.fps

    def steps():
        if s > 2.0:
            yield GifPlan(w, h, max(2.0, s - 1.0), f)
        if w > 320:
            nw, nh = _scaled(w, h, 0.875, 320)
            yield GifPlan(nw, nh, s, f)
        for rate in LADDER_FPS_HIGH:
            if f > rate:
                yield GifPlan(w, h, s, rate)
        if w > GIF_MIN_W:
            nw, nh = _scaled(w, h, 0.875, GIF_MIN_W)
            yield GifPlan(nw, nh, s, f)
        if s > GIF_MIN_SECONDS:
            yield GifPlan(w, h, GIF_MIN_SECONDS, f)
        for rate in LADDER_FPS_LOW:
            if f > rate:
                yield GifPlan(w, h, s, rate)
    # a step that changes nothing the encoder sees (1.7 s and 1.5 s are the
    # same 8 frames at 5 fps) is skipped for the next, so the ladder never
    # re-encodes the same picture twice
    for cand in steps():
        if cand.cost() < plan.cost():
            return cand
    return None


def gif_ladder(plan):
    """Every plan the encoder will try, first to last."""
    out = [plan]
    while True:
        nxt = gif_shrink(out[-1])
        if nxt is None:
            return out
        out.append(nxt)


def gif_fits(info, full=False):
    """None when a gif_info() result meets the contract, else the reason.  *full*: a
    filled tile's clip is any shape, up to the same number of pixels."""
    if info["bytes"] > GIF_MAX_BYTES:
        return "%s > %s" % (fmt_bytes(info["bytes"]), fmt_bytes(GIF_MAX_BYTES))
    if info["frames"] > GIF_MAX_FRAMES:
        return "%d frames > %d" % (info["frames"], GIF_MAX_FRAMES)
    if full:
        if info["w"] * info["h"] > GIF_MAX_W * GIF_MAX_H:
            return "%dx%d is more pixels than %dx%d" % (info["w"], info["h"], GIF_MAX_W, GIF_MAX_H)
        return None
    if info["w"] > GIF_MAX_W or info["h"] > GIF_MAX_H:
        return "%dx%d > %dx%d" % (info["w"], info["h"], GIF_MAX_W, GIF_MAX_H)
    return None


# ---- WAV ------------------------------------------------------------------------------------
def wav_info(path):
    """{'rate','channels','sampwidth','frames','seconds'} via the wave module (PCM only)."""
    with wave.open(path, "rb") as w:
        rate, ch, sw, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
    return {"rate": rate, "channels": ch, "sampwidth": sw, "frames": n,
            "seconds": n / float(rate) if rate else 0.0}


def wav_contract_error(info):
    """None when a wav_info() meets the contract (pcm_s16le 44100 Hz 1-2 ch), else why."""
    if info["sampwidth"] != 2:
        return "%d-bit, need 16-bit PCM" % (info["sampwidth"] * 8)
    if info["rate"] != WAV_RATE:
        return "%d Hz, need %d" % (info["rate"], WAV_RATE)
    if info["channels"] not in (1, 2):
        return "%d channels, need 1 or 2" % info["channels"]
    return None


def wav_stats(path):
    """peak and RMS in dBFS of a 16-bit WAV (pure python; fine for a few seconds)."""
    with wave.open(path, "rb") as w:
        raw = w.readframes(w.getnframes())
        sw = w.getsampwidth()
    if sw != 2 or not raw:
        return None, None
    a = array.array("h")
    a.frombytes(raw[:len(raw) - len(raw) % 2])
    if sys.byteorder != "little":
        a.byteswap()
    peak = max(abs(x) for x in a) if a else 0
    sq = 0
    for x in a:
        sq += x * x
    rms = math.sqrt(sq / float(len(a))) if a else 0
    to_db = lambda v: (20 * math.log10(v / 32768.0)) if v > 0 else -120.0
    return to_db(peak), to_db(rms)


def write_wav_s16(path, left, right, rate=WAV_RATE):
    """Interleave two equal-length sequences of ints (clipped to s16) into a stereo WAV."""
    n = len(left)
    inter = array.array("h", [0]) * (2 * n)
    for i in range(n):
        l, r = int(left[i]), int(right[i])
        inter[2 * i] = -32768 if l < -32768 else (32767 if l > 32767 else l)
        inter[2 * i + 1] = -32768 if r < -32768 else (32767 if r > 32767 else r)
    if sys.byteorder != "little":
        inter.byteswap()
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(inter.tobytes())
    return path


def apply_fade(samples, fade_ms, rate=WAV_RATE, fade_in_ms=0):
    """Linear fade-out over the last fade_ms (and a fade-in over fade_in_ms) in place-ish."""
    out = list(samples)
    n = len(out)
    fo = min(n, int(rate * fade_ms / 1000.0))
    for i in range(fo):                       # ends exactly at 0
        out[n - fo + i] = int(out[n - fo + i] * (fo - 1 - i) / float(fo))
    fi = min(n, int(rate * fade_in_ms / 1000.0))
    for i in range(fi):                       # starts exactly at 0
        out[i] = int(out[i] * i / float(fi))
    return out


# ---- synthetic sounds (pure python, no ffmpeg) ----------------------------------------------
def _tone(freq, seconds, amp, fade_in_ms, fade_out_ms, rate=WAV_RATE):
    n = int(rate * seconds)
    s = [int(amp * 32767 * math.sin(2 * math.pi * freq * i / rate)) for i in range(n)]
    return apply_fade(s, fade_out_ms, rate, fade_in_ms)


def synth_samples(kind):
    """click = 1400 Hz, 40 ms, faded; chime = 660 Hz 150 ms then 990 Hz 250 ms, faded."""
    if kind == "click":
        return _tone(1400, 0.040, 0.5, 4, 20)
    if kind == "chime":
        return _tone(660, 0.150, 0.45, 8, 60) + _tone(990, 0.250, 0.45, 8, 120)
    raise Refused("synth kind must be click or chime, not %r" % (kind,))


def synth_wav(kind, out):
    s = synth_samples(kind)
    return write_wav_s16(out, s, s)


# ============================================================================ ffmpeg / PIL
def find_ffmpeg(name="ffmpeg"):
    try:
        from pinball_decryptor.core import audio as _audio
        p = _audio.find_ffmpeg() if name == "ffmpeg" else _audio.find_ffprobe()
        if p:
            return p
    except Exception:
        pass
    return shutil.which(name)


def run(cmd, what):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        tail = r.stderr.decode("utf-8", "replace").strip().splitlines()[-6:]
        raise Refused("%s failed (rc %d): %s" % (what, r.returncode, " | ".join(tail)))
    return r


#: What ffprobe says about a track whose format this ffmpeg has NO DECODER for.
#: ffmpeg 6 (Ubuntu 24.04) leaves codec_name out of its answer altogether,
#: ffmpeg 8 prints 'unknown', and ffmpeg's own log calls the same track 'none'
#: ("Decoding requested, but no decoder found for: none").
UNDECODABLE = ("", "none", "unknown")


def video_tracks(path):
    """The file's video tracks in ``-map 0:v:N`` order, as
    ``[{'codec': 'h264', 'tag': 'avc1'}, ...]`` - ``codec`` is "" for a track
    this ffmpeg cannot decode, ``tag`` the four characters the container
    stores the format under.  ``[]`` when the file holds no video at all, and
    None when there is no ffprobe to ask (the caller then leaves ffmpeg's own
    stream picking alone, exactly as before)."""
    fp = find_ffmpeg("ffprobe")
    if not fp:
        return None
    r = subprocess.run([fp, "-v", "error", "-select_streams", "v",
                        "-show_entries", "stream=codec_name,codec_tag_string",
                        "-of", "json", path],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        return None
    try:
        streams = json.loads(r.stdout.decode("utf-8", "replace"))["streams"]
    except (ValueError, KeyError, TypeError):
        return None
    return [{"codec": (s.get("codec_name") or "").strip().lower(),
             "tag": (s.get("codec_tag_string") or "").strip()}
            for s in streams]


def undecodable_video(path, tracks):
    """Why no picture can come out of *path*, as a sentence for the operator -
    the file, the format its picture is stored in, and what to do about it.
    Never ffmpeg's own words: what it says ("no decoder found for: none")
    names neither the file nor the fix."""
    if not tracks:
        return ("%s holds no video, so there is no picture to take from it - "
                "check it really is the clip you meant (an audio file with a "
                "video file's name reads exactly like this)." % path)
    tags = ", ".join(sorted(set(t["tag"] or "?" for t in tracks)))
    return ("no picture can be read out of %s: its video is stored as %s, and "
            "this machine's ffmpeg has no decoder for that. Re-export the clip "
            "as an ordinary H.264 .mp4 from whatever plays it - converting it "
            "here would need the very decoder that is missing." % (path, tags))


def video_stream(src):
    """Which video track of *src* to decode: the first one ffmpeg can actually
    decode, or None when there is no ffprobe and its own pick has to stand.
    Refuses, in words, when nothing in the file can be decoded.

    FFMPEG PICKS THE BIGGEST TRACK, NOT A READABLE ONE.  A track whose format
    it has no decoder for is a candidate like any other, so one junk track in
    front of the picture killed the whole run - the media step ended on
    ``Decoding requested, but no decoder found for: none`` with the file it
    could not read named nowhere in it (DoomWalrus666, 2026-09-11, a
    multi-boot card whose second image had its art taken from such a clip)."""
    tracks = video_tracks(src)
    if tracks is None:
        return None
    for i, t in enumerate(tracks):
        if t["codec"] not in UNDECODABLE:
            return i
    raise Refused(undecodable_video(src, tracks))


def colour_vf(colour):
    """',<filters>' that put a color profile (core.colour_profile.Profile) on a picture, to
    append to a filter chain - '' for None."""
    return "".join("," + f for f in (colour.ffmpeg_filters() if colour is not None else []))


def scale_png(src, out, size, seek=None, colour=None):
    """Aspect-fit *src* (any image ffmpeg/PIL reads) into an RGBA WxH PNG, letterboxed
    with transparency.  ffmpeg (lanczos) when present, PIL otherwise.  seek=T grabs
    the frame T seconds into a video (ffmpeg only; refused past the end).  *colour*,
    a color profile, is applied after the scale - where the game's shader applies it."""
    w, h = size
    ff = find_ffmpeg()
    if ff:
        vf = ("scale=%d:%d:force_original_aspect_ratio=decrease:flags=lanczos,"
              "pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=#00000000,format=rgba%s"
              % (w, h, w, h, colour_vf(colour)))
        cmd = [ff, "-y", "-v", "error"]
        if seek is not None:
            cmd += ["-ss", "%.3f" % float(seek)]
        try:
            os.remove(out)                 # an old file must not pass for a frame ffmpeg never wrote
        except OSError:
            pass
        # A STILL IS TAKEN AS IT COMES (one picture, one stream); only a clip
        # is asked which of its tracks holds the picture.
        idx = video_stream(src) if (seek is not None or is_video_path(src)) else None
        pick = [] if idx is None else ["-map", "0:v:%d" % idx]
        run(cmd + ["-i", src] + pick + ["-frames:v", "1", "-vf", vf, out], "ffmpeg scale")
        if not os.path.isfile(out) or os.path.getsize(out) == 0:
            raise Refused("ffmpeg wrote no frame from %s%s (past the end of the clip?)"
                          % (src, " at %.2f s" % float(seek) if seek is not None else ""))
        return out
    if seek is not None:
        raise Refused("ffmpeg is required to grab a video frame (%s at %.2f s)" % (src, float(seek)))
    try:
        from PIL import Image
    except ImportError:
        raise Refused("neither ffmpeg nor PIL is available to scale %s" % src)
    im = Image.open(src).convert("RGBA")
    im.thumbnail((w, h), Image.LANCZOS)
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    canvas.paste(im, ((w - im.width) // 2, (h - im.height) // 2))
    if colour is not None:
        canvas = colour.apply_image(canvas)
    canvas.save(out, "PNG", optimize=True)
    return out


def _edges_see_through(src):
    """Whether most of the picture's edge is transparent: a logo on nothing, rather
    than a picture that ends at its edges (rounded corners alone do not count)."""
    ff = find_ffmpeg()
    if not ff:
        return False
    n = 24
    r = run([ff, "-v", "error", "-i", src, "-frames:v", "1", "-vf",
             "format=rgba,scale=%d:%d:flags=neighbor" % (n, n),
             "-pix_fmt", "rgba", "-f", "rawvideo", "-"], "ffmpeg decode")
    px = r.stdout
    if len(px) != n * n * 4:
        return False
    edge = [px[(y * n + x) * 4 + 3] for y in range(n) for x in range(n)
            if x in (0, n - 1) or y in (0, n - 1)]
    return sum(1 for a in edge if a < 64) * 2 > len(edge)


def fill_png(src, out, size, seek=None, colour=None, whole_logo=True):
    """*src* over a whole tile (PAD-2788): scaled up or down until it covers WxH, the
    middle kept.  A LOGO with nothing round it is kept whole instead - cropping one to
    a tall tile cuts the name off - as wide as the tile's text, in the upper half, on
    the tile's own colour (not with whole_logo=False: the menu's background)."""
    ff = find_ffmpeg()
    if not ff:
        raise Refused("ffmpeg is required to fill a tile with %s" % src)
    w, h = size
    clip = seek is not None or is_video_path(src)
    if whole_logo and not clip and _edges_see_through(src):
        pad = CARD_PAD * h // CARD_H                    # the still is larger than the tile it is for
        iw, ih, box = w - 2 * pad, h - 2 * pad, int(h * 0.52)
        vf = ("scale=%d:%d:force_original_aspect_ratio=decrease:flags=lanczos,format=rgba,"
              "pad=%d:%d:(ow-iw)/2:'max(%d,%d+(%d-ih)/2)':color=#00000000"
              % (iw, ih, w, h, pad, pad, box))
    else:
        vf = ("scale=%d:%d:force_original_aspect_ratio=increase:flags=lanczos,"
              "crop=%d:%d,format=rgba" % (w, h, w, h))
    cmd = [ff, "-y", "-v", "error"]
    if seek is not None:
        cmd += ["-ss", "%.3f" % float(seek)]
    try:
        os.remove(out)
    except OSError:
        pass
    idx = video_stream(src) if clip else None
    pick = [] if idx is None else ["-map", "0:v:%d" % idx]
    run(cmd + ["-i", src] + pick + ["-frames:v", "1", "-vf", vf + colour_vf(colour), out], "ffmpeg scale")
    if not os.path.isfile(out) or os.path.getsize(out) == 0:
        raise Refused("ffmpeg wrote no frame from %s%s (past the end of the clip?)"
                      % (src, " at %.2f s" % float(seek) if seek is not None else ""))
    return out


def make_gif(src, out, plan, start=0.0, workdir=None, colour=None, fill=False):
    """Two-pass palette GIF (palettegen stats_mode=diff, paletteuse bayer 5,
    diff_mode rectangle, -loop 0) of *plan* seconds from *start*.  *colour*, a color
    profile, goes into both passes, so the palette is cut from the corrected frames."""
    ff = find_ffmpeg()
    if not ff:
        raise Refused("ffmpeg is required to build a GIF")
    pal = os.path.join(workdir or os.path.dirname(out) or ".", "_pal_%d.png" % os.getpid())
    pre = ["-y", "-v", "error"]
    if start:
        pre += ["-ss", "%.3f" % start]
    pre += ["-t", "%.3f" % plan.seconds, "-i", src]
    fit = (":force_original_aspect_ratio=increase:flags=lanczos,crop=%d:%d" % (plan.w, plan.h)
           if fill else ":flags=lanczos")
    fps_scale = "fps=%d,scale=%d:%d%s%s" % (plan.fps, plan.w, plan.h, fit, colour_vf(colour))
    # Both passes are pinned to the track the picture is in (see video_stream):
    # the first as a mapping, the second as the filtergraph's own input label,
    # because a -lavfi graph picks its unlabelled input the same way ffmpeg does.
    idx = video_stream(src)
    pick = [] if idx is None else ["-map", "0:v:%d" % idx]
    label = "" if idx is None else "[0:v:%d]" % idx
    run([ff] + pre + pick + ["-vf", fps_scale + ",palettegen=max_colors=256:stats_mode=diff", pal],
        "ffmpeg palettegen")
    try:
        run([ff] + pre + ["-i", pal, "-lavfi",
                          label + fps_scale + "[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle",
                          "-frames:v", str(plan.frames), "-loop", "0", out], "ffmpeg paletteuse")
    finally:
        try:
            os.remove(pal)
        except OSError:
            pass
    return out


def gif_fit(src, out, plan, start=0.0, workdir=None, log=say, colour=None, fill=False):
    """Encode along gif_ladder(plan) until the result meets the contract.  Returns
    (gif_info, plan_used, attempts).  Says so when it had to shrink."""
    attempts = 0
    for p in gif_ladder(plan):
        attempts += 1
        make_gif(src, out, p, start, workdir, colour=colour, fill=fill)
        with open(out, "rb") as f:
            info = gif_info(f.read())
        why = gif_fits(info, full=fill)
        if why is None:
            if attempts > 1:
                log("  gif: %s did not fit; shrunk to %r (%s, %d frames)"
                    % (repr(plan), p, fmt_bytes(info["bytes"]), info["frames"]))
            return info, p, attempts
        log("  gif: %r is %s - shrinking" % (p, why))
    raise Refused("GIF from %s does not fit %s / %d frames even at the ladder's floor"
                  % (src, fmt_bytes(GIF_MAX_BYTES), GIF_MAX_FRAMES))


def split_music_spec(spec):
    """``PATH`` or ``PATH@SECONDS`` -> ``(path, seconds)``.

    The length is optional and defaults to :data:`MUSIC_MAX_SECONDS`; a path
    that really does end in ``@`` and digits keeps working, because the split
    is only taken when what follows parses as a positive number AND what
    precedes it is a file that exists."""
    text = (spec or "").strip()
    base, sep, tail = text.rpartition("@")
    if sep and base:
        try:
            seconds = float(tail)
        except ValueError:
            seconds = 0.0
        if seconds > 0 and (os.path.isfile(base) or not os.path.isfile(text)):
            return base, seconds
    return text, MUSIC_MAX_SECONDS


def normalise_wav(src, out, max_seconds=None, fade_ms=0):
    """Any audio -> pcm_s16le 44100 Hz stereo (mono duplicated), optionally cut and faded.
    ffmpeg when present; without it only a 44100 Hz 16-bit PCM WAV can be rewritten."""
    ff = find_ffmpeg()
    if ff:
        cmd = [ff, "-y", "-v", "error", "-i", src]
        af = []
        if max_seconds:
            cmd += ["-t", "%.3f" % max_seconds]
        if fade_ms:
            dur = _duration_of(src)
            if max_seconds and dur:
                dur = min(dur, max_seconds)
            elif max_seconds:
                dur = max_seconds
            if dur:
                st = max(0.0, dur - fade_ms / 1000.0)
                af.append("afade=t=out:st=%.3f:d=%.3f" % (st, fade_ms / 1000.0))
        if af:
            cmd += ["-af", ",".join(af)]
        # Simon (2026-12-04): no hidden personal data (the picked sound's artist / title / comment tags)
        cmd += ["-ar", str(WAV_RATE), "-ac", "2", "-c:a", "pcm_s16le", "-map_metadata", "-1", "-fflags", "+bitexact", out]
        run(cmd, "ffmpeg wav")
        return out
    info = wav_info(src)
    if wav_contract_error(info):
        raise Refused("no ffmpeg; %s is %s" % (src, wav_contract_error(info)))
    with wave.open(src, "rb") as w:
        raw = w.readframes(w.getnframes())
    a = array.array("h")
    a.frombytes(raw[:len(raw) - len(raw) % 2])
    if sys.byteorder != "little":
        a.byteswap()
    if info["channels"] == 2:
        L, R = a[0::2], a[1::2]
    else:
        L = R = a
    if max_seconds:
        n = int(WAV_RATE * max_seconds)
        L, R = L[:n], R[:n]
    if fade_ms:
        L, R = apply_fade(L, fade_ms), apply_fade(R, fade_ms)
    return write_wav_s16(out, L, R)


def level_wav(path, peak_dbfs):
    """Scale a 16-bit WAV IN PLACE so its peak sits at *peak_dbfs* (item 120).  A JJP
    machine plays the boot menu through amplifiers it keeps at full, so no sound may
    arrive louder than planned - and one that is quieter is brought up to the same
    mark, so the menu's volume means the same for every sound on it.  Silence is left
    alone, and a file already at the mark is not rewritten, so a second run changes
    nothing.  Returns the line for the log."""
    name = os.path.basename(path)
    with wave.open(path, "rb") as w:
        params = w.getparams()
        raw = w.readframes(w.getnframes())
    if params.sampwidth != 2 or not raw:
        return "level: %s left alone (not 16-bit PCM)" % name
    a = array.array("h")
    a.frombytes(raw[:len(raw) - len(raw) % 2])
    if sys.byteorder != "little":
        a.byteswap()
    peak = max(max(a), -min(a))
    if peak <= 0:
        return "level: %s is silent, left alone" % name
    target = min(32767, int(round(32768 * 10 ** (peak_dbfs / 20.0))))
    before = 20 * math.log10(peak / 32768.0)
    if abs(peak - target) <= 1:
        return "level: %s already peaks at %.1f dBFS" % (name, before)
    g = target / float(peak)
    b = array.array("h", [int(round(x * g)) for x in a])
    if sys.byteorder != "little":
        b.byteswap()
    with wave.open(path, "wb") as w:
        w.setparams(params)
        w.writeframes(b.tobytes())
    return "level: %s peak %.1f -> %.1f dBFS" % (name, before, 20 * math.log10(target / 32768.0))


def probe_fps(path, default=None, stream=0):
    """The video's native frame rate (frames per second), or *default* when
    it cannot be read (no ffprobe, an audio-only or odd file).  *stream* is
    which video track to read it off - the one the GIF will be made from,
    which is not always the first (see :func:`video_stream`)."""
    fp = find_ffmpeg("ffprobe")
    if not fp:
        return default
    r = subprocess.run(
        [fp, "-v", "error", "-select_streams", "v:%d" % int(stream),
         "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", path],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    text = r.stdout.decode("utf-8", "replace").strip().splitlines()
    if not text:
        return default
    num, _, den = text[0].strip().partition("/")
    try:
        n = float(num)
        d = float(den) if den else 1.0
    except ValueError:
        return default
    if d <= 0 or n <= 0:
        return default
    return n / d


def _duration_of(path):
    try:
        return wav_info(path)["seconds"]
    except Exception:
        pass
    fp = find_ffmpeg("ffprobe")
    if not fp:
        return None
    r = subprocess.run([fp, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        return float(r.stdout.decode().strip())
    except ValueError:
        return None


# ============================================================================ the card
def open_card(path):
    # a base card + edits folder (PAD-241): the menu's pictures and sounds come off the base
    # card - the same title, whose logo and attract the edits do not touch
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import editsource
    path = editsource.base_of(path)
    if not os.path.isfile(path):
        raise Refused("card image %s does not exist" % path)
    from pinball_decryptor.plugins.stern.explorer import CardImage
    return CardImage(path)


def games_part(ci):
    """The browsable ext partition whose root has no 'usr' and holds a title directory."""
    for p in ci.partitions():
        if not p.browsable:
            continue
        try:
            names = {e.name for e in ci.list_dir(p.index, "/")}
        except Exception:
            continue
        if "usr" in names or "lib" in names:
            continue
        if title_dir(ci, p.index, names):
            return p.index
    raise Refused("%s: no games partition (a browsable ext4 without /usr holding <title>/game)" % ci.path)


def title_dir(ci, part, names=None):
    """The title directory of a games partition: the real directory holding a 'game' file
    ('turtles_pro' on the TMNT cards); the root 'game' symlink's target decides ties."""
    entries = ci.list_dir(part, "/")
    link = next((e.link_target for e in entries if e.name == "game" and e.is_symlink), None)
    if link and "/" in link:
        cand = link.split("/", 1)[0]
        if any(e.name == cand and e.is_dir for e in entries):
            return cand
    for e in entries:
        if not e.is_dir or e.is_symlink or e.name in ("lost+found", "spk"):
            continue
        try:
            kids = {k.name for k in ci.list_dir(part, e.path)}
        except Exception:
            continue
        if "game" in kids:
            return e.name
    return None


def logo_bytes(ci, part, title):
    """(png_bytes trimmed at IEND, card_path) of the title's logo, trying the known layouts."""
    model = model_from_title(title)
    for rel in LOGO_CANDIDATES:
        if "{model}" in rel and not model:
            continue
        path = "/%s/%s" % (title, rel.format(model=model))
        try:
            data = ci.preview(part, path, cap=64 << 20)
        except FileNotFoundError:
            continue
        if data is None:
            raise Refused("%s is not a regular file under 64 MB" % path)
        return trim_png(data), path
    raise Refused("%s: no logo under /%s/assets/lcd/ (tried %s)"
                  % (ci.path, title, ", ".join(LOGO_CANDIDATES)))


# ============================================================================ the color profile
#: In the cache key of every picture taken off a card: it is drawn with the color profile that
#: card's game draws everything through (PAD-305).  One cached before carries no such key and
#: is rendered again, once; after that the card's own stamp says when it changed.
COLOUR_KEY = "game-profile"
#: The biggest game program in the library is rush_le's 190 MB.
GAME_MAX = 512 << 20
_profiles = {}


def card_profile(path, card, log=say):
    """The color profile *path*'s GAME draws everything through (PAD-305), read back out of
    its game program's shaders - a core.colour_profile.Profile - or None: a stock game, or one
    built with No change.

    A Spike 2 profile lives in the game's shaders, not in its pictures, so a black-and-white
    edition's logo and attract clip are still in colour ON THE CARD.  The menu puts the same
    maths on what it takes off the card, or that edition's menu card would be the one thing on
    the machine still in colour.  A base card + edits folder reads the folder's own game
    program when the edits rebuilt it.  Never raises: a game this cannot read keeps its own
    colours, and says so."""
    if path in _profiles:
        return _profiles[path]
    prof = None
    try:
        from pinball_decryptor.plugins.stern import shader_profile
        ci, part, title = card(path)
        raw = None
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import editsource
        sp = editsource.split(path)
        own = os.path.join(sp[1], title, "game") if sp else None
        if own and os.path.isfile(own):
            with open(own, "rb") as f:
                raw = f.read()
        else:
            raw = ci.preview(part, "/%s/game" % title, cap=GAME_MAX)
        prof = shader_profile.profile_in(raw) if raw else None
    except Exception as e:                                # noqa: BLE001
        log("  %s: its color profile could not be read (%s), so its pictures keep the "
            "card's own colours" % (os.path.basename(path), e))
    _profiles[path] = prof
    return prof


def _with_colour(prof):
    """``colour=`` for an encoder call when there is a profile, nothing when there is not:
    a picture with no profile is made by exactly the call it always was."""
    return {"colour": prof} if prof is not None else {}


def profile_words(prof):
    """' with its <name> color profile' for a log line, '' for none."""
    if prof is None:
        return ""
    return " with its %s color profile" % (prof.name or "own")


def find_clip(reader, name):
    """(card_path, node) of the video asset whose scene.radium names it *name* - the walk
    engine.extract_videos does (ftyp sniff + _parse_radium of the scene's radium)."""
    from pinball_decryptor.plugins.stern import engine
    vids = []
    radiums = {}
    for path, _ino, node in reader.iter_regular_files(min_size=1):
        if path.endswith("/scene.radium"):
            radiums[path[:-len("/scene.radium")]] = node
        elif node["size"] >= 0x1000:
            b = reader.peek(node, 12)
            if len(b) >= 12 and b[4:8] == b"ftyp":
                vids.append((path, node))
    parsed = {}
    want = name.lower()
    for path, node in vids:
        if "/scene.assets/" not in path:
            continue
        hashdir, ref = path.rsplit("/scene.assets/", 1)
        rn = radiums.get(hashdir)
        if rn is None:
            continue
        if hashdir not in parsed:
            try:
                parsed[hashdir] = (engine._parse_radium(reader.read_file_bytes(rn))
                                   if rn["size"] <= 0x2000000 else {})
            except Exception:
                parsed[hashdir] = {}
        title = parsed[hashdir].get(ref)
        if title and title.lower() == want:
            return path, node
    raise Refused("no video named %r on this card (%d videos, %d scenes)" % (name, len(vids), len(radiums)))


#: The scene names a Stern game gives its power-up loop, best first.  Not every
#: title uses 'attract_background' (Godzilla does not - David, 2026-09-03: "the
#: game's own attract video errors out"), so :func:`find_attract_clip` tries
#: each, then any title CONTAINING one of these words, before giving up.
ATTRACT_NAMES = ("attract_background", "attract", "attractloop", "attract_loop",
                 "background_attract", "intro")


def find_attract_clip(reader):
    """The card's own attract-loop video, found by trying the known names and
    then a looser contains-match - or a Refused naming what IS on the card.

    A single hard-coded name does not travel between titles; the whole point
    of 'the game's own attract video' is that it works without the operator
    knowing what Stern called it."""
    from pinball_decryptor.plugins.stern import engine
    vids = []
    radiums = {}
    for path, _ino, node in reader.iter_regular_files(min_size=1):
        if path.endswith("/scene.radium"):
            radiums[path[:-len("/scene.radium")]] = node
        elif node["size"] >= 0x1000:
            b = reader.peek(node, 12)
            if len(b) >= 12 and b[4:8] == b"ftyp":
                vids.append((path, node))
    titled = []       # (title_lower, path, node), scene-referenced videos only
    parsed = {}
    for path, node in vids:
        if "/scene.assets/" not in path:
            continue
        hashdir, ref = path.rsplit("/scene.assets/", 1)
        rn = radiums.get(hashdir)
        if rn is None:
            continue
        if hashdir not in parsed:
            try:
                parsed[hashdir] = (engine._parse_radium(reader.read_file_bytes(rn))
                                   if rn["size"] <= 0x2000000 else {})
            except Exception:
                parsed[hashdir] = {}
        title = parsed[hashdir].get(ref)
        if title:
            titled.append((title.lower(), path, node))
    for want in ATTRACT_NAMES:                      # an exact name, best first
        for t, path, node in titled:
            if t == want:
                return path, node
    for want in ATTRACT_NAMES:                      # then a looser contains
        for t, path, node in titled:
            if want in t:
                return path, node
    sample = ", ".join(sorted({t for t, _p, _n in titled})[:8]) or "none named"
    raise Refused("no attract-loop video on this card (%d videos, %d scenes; "
                  "named: %s)" % (len(vids), len(radiums), sample))


def extract_clip(card, name, out):
    ci = open_card(card)
    part = games_part(ci)
    reader = ci.reader(part)
    path, node = find_clip(reader, name)
    reader.extract_file(node, out)
    return path, node["size"]


def extract_attract_clip(card, out):
    """The card's own attract-loop video (:func:`find_attract_clip`), for
    ``--anim N=auto`` - it does not know Stern's name for it."""
    ci = open_card(card)
    part = games_part(ci)
    reader = ci.reader(part)
    path, node = find_attract_clip(reader)
    reader.extract_file(node, out)
    return path, node["size"]


# ============================================================================ the sound pull
def params_cache_candidates(extra=None):
    """Where a params cache may live, in order: the app's own temp dir, --params-cache /
    $SELECTMEDIA_PARAMS_CACHE, and under WSL every Windows user's %TEMP% copy."""
    dirs = [os.path.join(tempfile.gettempdir(), PARAMS_CACHE_DIRNAME)]
    for d in (extra, os.environ.get("SELECTMEDIA_PARAMS_CACHE")):
        if d:
            dirs.append(d)
    if os.path.isdir("/mnt/c/Users"):
        try:
            for u in sorted(os.listdir("/mnt/c/Users")):
                d = os.path.join("/mnt/c/Users", u, "AppData", "Local", "Temp", PARAMS_CACHE_DIRNAME)
                if os.path.isdir(d):
                    dirs.append(d)
        except OSError:
            pass
    seen, out = set(), []
    for d in dirs:
        a = os.path.abspath(d)
        if a not in seen:
            seen.add(a)
            out.append(a)
    return out


def card_fingerprint(reader):
    """engine._fingerprint() computed off the card: sha256 of the whole game ELF + the
    first 0x20000 bytes of image.bin, read through the ext4 reader (no extract)."""
    img_ino, fw_ino = reader.find_spike_assets()
    if img_ino is None or fw_ino is None:
        raise Refused("no image.bin / game ELF on this games partition")
    fw, img = reader.read_inode(fw_ino), reader.read_inode(img_ino)
    h = hashlib.sha256()
    h.update(reader.read_file_bytes(fw))
    # the first 0x20000 bytes exactly as extract_file() lays them out (the walk
    # read_file_bytes does, stopped early; disk_ranges() is absolute-offset, for writes)
    want = min(0x20000, img["size"])
    head = bytearray(want)
    bs = reader.block_size
    for log, phys, cnt in reader._runs(img):
        for j in range(cnt):
            fo = (log + j) * bs
            if fo >= want:
                break
            n = min(bs, want - fo)
            head[fo:fo + n] = reader._read((phys + j) * bs, n)
    h.update(bytes(head))
    return h.hexdigest(), fw, img


def find_params_cache(fp, extra_dir=None):
    """The <fp32>.r2.pkl for a fingerprint, or None."""
    for d in params_cache_candidates(extra_dir):
        p = os.path.join(d, fp[:32] + PARAMS_REV_TAG + ".pkl")
        if os.path.isfile(p):
            return p
    return None


class SoundSource(object):
    """One card's sound catalog, decoded on the Spike 2 emulator - ONLY when the
    Extract-time params cache for the card exists (a cold derive is minutes)."""

    def __init__(self, card, workdir=None, params_cache=None, log=say):
        self.card = card
        self.log = log
        self.ci = open_card(card)
        self.part = games_part(self.ci)
        self.reader = self.ci.reader(self.part)
        self.fp, self.fw_node, self.img_node = card_fingerprint(self.reader)
        self.cache = find_params_cache(self.fp, params_cache)
        self.workdir = workdir
        self.emu = None
        self.params = None
        self._tmp = None

    @property
    def warm(self):
        return self.cache is not None

    def refuse_reason(self):
        return ("%s: no params cache for fingerprint %s (looked in %s); an Extract of this card "
                "on this machine would create it - this tool never derives"
                % (os.path.basename(self.card), self.fp[:32], ", ".join(params_cache_candidates())))

    def open(self):
        if self.emu is not None:
            return
        if not self.warm:
            raise Refused(self.refuse_reason())
        from pinball_decryptor.plugins.stern import engine
        from pinball_decryptor.plugins.stern.spike2.emulator import Spike2Emu
        self._tmp = tempfile.mkdtemp(prefix="selectmedia_snd_", dir=self.workdir)
        gr = os.path.join(self._tmp, "game_real")
        im = os.path.join(self._tmp, "image.bin")
        t0 = time.time()
        self.reader.extract_file(self.fw_node, gr)
        self.reader.extract_file(self.img_node, im)
        self.log("  sound: streamed game ELF + image.bin (%s) off the card in %.1f s"
                 % (fmt_bytes(self.img_node["size"]), time.time() - t0))
        self.emu = Spike2Emu(gr, im)
        self.emu.boot()
        with open(self.cache, "rb") as f:
            params = pickle.load(f)
        if not params or "key0" not in params[0]:
            raise Refused("%s is a pre-SFX-naming cache the app would re-derive; refusing" % self.cache)
        own = os.path.join(tempfile.gettempdir(), PARAMS_CACHE_DIRNAME)
        if os.path.dirname(os.path.abspath(self.cache)) == os.path.abspath(own):
            params = engine._load_or_derive_params(self.emu, gr, im, lambda *a, **k: None, None)
        self.params = {p["idx"]: p for p in params}
        self.log("  sound: %d sounds from %s (boot %.1f s)" % (len(self.params), self.cache, time.time() - t0))

    def decode(self, idx, max_seconds=None):
        """(L, R) lists of ints at 44100 Hz, stereo (mono duplicated), or Refused."""
        self.open()
        p = self.params.get(int(idx))
        if p is None:
            raise Refused("idx%04d is not in this card's catalog (%d sounds)" % (int(idx), len(self.params)))
        res = self.emu.decode(p, max_secs=max_seconds)
        if res is None:
            raise Refused("idx%04d did not decode" % int(idx))
        L, R, stereo = res
        L = L.tolist()
        R = R.tolist() if stereo else L
        return L, R

    def close(self):
        if self.emu is not None:
            try:
                self.emu.close()
            except Exception:
                pass
            self.emu = None
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None


def render_sound(src, idx, out, max_seconds=None, fade_ms=0):
    L, R = src.decode(idx, max_seconds)
    if fade_ms:
        L, R = apply_fade(L, fade_ms), apply_fade(R, fade_ms)
    write_wav_s16(out, L, R)
    return wav_info(out)


# ============================================================================ reporting
def describe(path):
    """One line about a media file: kind, dimensions/frames/duration, bytes."""
    name = os.path.basename(path)
    size = os.path.getsize(path)
    ext = name.lower().rsplit(".", 1)[-1]
    try:
        if ext == "png":
            with open(path, "rb") as f:
                d = f.read()
            wh = png_size(d)
            return "%-14s %9s  PNG %dx%d" % (name, fmt_bytes(size), wh[0], wh[1]) if wh else \
                   "%-14s %9s  PNG (bad header)" % (name, fmt_bytes(size))
        if ext == "gif":
            with open(path, "rb") as f:
                gi = gif_info(f.read())
            return "%-14s %9s  GIF %dx%d %d frames %.1f s (delay %d ms)" % (
                name, fmt_bytes(size), gi["w"], gi["h"], gi["frames"], gi["duration_ms"] / 1000.0,
                gi["delays_ms"][0] if gi["delays_ms"] else 0)
        if ext == "wav":
            wi = wav_info(path)
            pk, rms = wav_stats(path)
            return "%-14s %9s  WAV %d Hz %dch %d-bit %.3f s peak %.1f dBFS rms %.1f dBFS" % (
                name, fmt_bytes(size), wi["rate"], wi["channels"], wi["sampwidth"] * 8, wi["seconds"],
                pk if pk is not None else -120, rms if rms is not None else -120)
    except Exception as e:
        return "%-14s %9s  (unreadable: %s)" % (name, fmt_bytes(size), e)
    return "%-14s %9s" % (name, fmt_bytes(size))


def check_media_dir(d, log=say):
    """Validate DIR/media.json + every file it names against the contract; returns the
    manifest.  Raises Refused on the first violation; prints the table."""
    mp = os.path.join(d, "media.json")
    if not os.path.isfile(mp):
        raise Refused("%s has no media.json" % d)
    with open(mp, encoding="utf-8") as f:
        m = validate_manifest(json.load(f))
    sizes = {}
    for name in manifest_files(m):
        p = os.path.join(d, name)
        if not os.path.isfile(p):
            raise Refused("media.json names %s but it is not in %s" % (name, d))
        sizes[name] = os.path.getsize(p)
        ext = name.lower().rsplit(".", 1)[-1]
        if ext == "padv":
            padv_info(p)                          # refuses a broken one; never read whole
            continue
        if ext == "pado":
            # a layered test's scene overlay (codeselect/overlay.h): its magic is all this checks
            with open(p, "rb") as f:
                if f.read(8) != b"PADOVL01":
                    raise Refused("%s is not a scene overlay (.pado)" % name)
            continue
        if "." + ext in TEST_CLIP_EXTS:
            # a clip as it is (Simon, 2026-11-22): an MP4 / QuickTime box at its head is
            # all this checks; the machine's decoder says the rest on the test screen
            with open(p, "rb") as f:
                head = f.read(12)
            if len(head) < 8 or head[4:8] not in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"):
                raise Refused("%s is not an MP4 / QuickTime file" % name)
            continue
        with open(p, "rb") as f:
            data = f.read()
        if ext == "png":
            if not is_png(data) or not png_size(data):
                raise Refused("%s is not a PNG" % name)
            if len(trim_png(data)) != len(data):
                raise Refused("%s has bytes after IEND" % name)
        elif ext == "gif":
            why = gif_fits(gif_info(data), full=is_full_name(name))
            if why:
                raise Refused("%s: %s" % (name, why))
        elif ext == "wav":
            why = wav_contract_error(wav_info(p))
            if why:
                raise Refused("%s: %s" % (name, why))
        else:
            raise Refused("%s: only png/gif/wav/padv (and a test clip's mp4/mov/m4v) belong in a media set" % name)
    # A TEST CARD's own items (a kind said: PAD-1279) go on the card's own p3, sized to
    # them - mkmulticard.py testcard; they are not the menu's budget
    apart = test_card_files(m)
    sizes_all = sizes
    sizes = {k: v for k, v in sizes_all.items() if k not in apart}
    if apart:
        log("test card files: %d, %s (on the card's own partition, not the menu's budget)"
            % (len(apart), fmt_bytes(sum(sizes_all[k] for k in apart))))
    total = check_budget(sizes, m)
    for name in sizes:
        log(describe(os.path.join(d, name)))
    own = sum(1 for im in m["images"] if im.get("confirm"))
    rows, shared = media_costs(m, sizes)
    log("%d files, %s of the %s budget; media.json OK (%d images, move=%s confirm=%s%s volume=%d)"
        % (len(sizes), fmt_bytes(total), fmt_bytes(MEDIA_BUDGET), len(m["images"]),
           "y" if m["sound_move"] else "n", "y" if m["sound_confirm"] else "n",
           " +%d own" % own if own else "", m["volume"]))
    # where the budget went, so a set that is merely CLOSE says so before the
    # next image tips it over (item 105)
    if rows:
        log("per image: %s each is the share (%s menu-wide); heaviest %s"
            % (fmt_bytes(budget_share(len(rows), shared)), fmt_bytes(shared),
               ", ".join("%d=%s" % (i, fmt_bytes(b)) for i, b, _, _ in rows[:3] if b) or "none"))
    return m


# ============================================================================ subcommands
def cmd_logo(a):
    ci = open_card(a.card)
    part = games_part(ci)
    title = title_dir(ci, part)
    data, path = logo_bytes(ci, part, title)
    size = parse_size(a.size)
    tmp = a.out + ".src.png"
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        scale_png(tmp, a.out, size)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    src_wh = png_size(data)
    say("logo: %s (%s, %s) -> %s" % (path, fmt_bytes(len(data)),
                                    "%dx%d" % src_wh if src_wh else "?", describe(a.out)))
    return 0


def cmd_anim(a):
    src, clip = split_source(a.source)
    size = parse_size(a.size) if a.size else (GIF_MAX_W, GIF_MAX_H)
    work = tempfile.mkdtemp(prefix="selectmedia_anim_", dir=a.work)
    try:
        if clip:
            name = ATTRACT_CLIP if clip == "attract" else clip
            mov = os.path.join(work, "clip.mov")
            path, n = extract_clip(src, name, mov)
            say("anim: %s = %s (%s)" % (name, path, fmt_bytes(n)))
            src = mov
        # the source's own rate unless --fps pinned one (as prepare does)
        if a.fps:
            plan = gif_first_plan(size, a.seconds, a.fps)
        else:
            plan = gif_native_plan(size, probe_fps(src, default=GIF_MAX_NATIVE_FPS,
                                                   stream=video_stream(src) or 0), a.seconds)
        info, used, tries = gif_fit(src, a.out, plan, a.start, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    say("anim: %s (%r, %d attempt%s)" % (describe(a.out), used, tries, "" if tries == 1 else "s"))
    return 0


def cmd_sound(a):
    src = SoundSource(a.card, a.work, a.params_cache)
    if not src.warm:
        raise Refused(src.refuse_reason())
    try:
        render_sound(src, a.idx, a.out, a.max_seconds, a.fade_ms)
    finally:
        src.close()
    say("sound: idx%04d -> %s" % (a.idx, describe(a.out)))
    return 0


def cmd_synth(a):
    synth_wav(a.kind, a.out)
    say("synth: %s -> %s" % (a.kind, describe(a.out)))
    return 0


def cmd_wav(a):
    normalise_wav(a.src, a.out, a.max_seconds, a.fade_ms)
    say("wav: %s -> %s" % (a.src, describe(a.out)))
    return 0


def cmd_check(a):
    check_media_dir(a.dir)
    return 0


def cmd_info(a):
    for p in a.files:
        say(describe(p))
    return 0


# ---- prepare ----------------------------------------------------------------------------------
def _card_sound(card, idx, out, max_seconds, fade_ms, synth_kind, sources, name, log):
    """One catalog sound off *card* into *out*.  Every refusal on the way - a card that
    is not there, a cold params cache (this tool NEVER derives: that is minutes), an idx
    the catalog does not hold - falls back to the built-in synth_kind and says why.
    Returns True when the card's own sound landed, False when the fallback did."""
    try:
        src = sources.get(card)
        if src is None:
            src = sources[card] = SoundSource(card, log=log)
        if not src.warm:
            raise Refused("params cache is cold for %s" % os.path.basename(card))
        render_sound(src, idx, out, max_seconds, fade_ms)
    except Refused as e:
        log("  %s: %s; synthetic %s instead" % (name, e, synth_kind))
        synth_wav(synth_kind, out)
        return False
    log("  %s: idx%04d of %s" % (name, idx, os.path.basename(card)))
    return True


KEEP_SLOT_RE = re.compile(r"^(move|confirm|(?:music|confirm|gmusic|gconfirm):\d+)$")


def parse_keep_specs(specs, n, groups, log=say):
    """--keep-sound's 'SLOT=WAV' entries -> {slot: path}, only the ones that can be used.

    A WAV that is gone or that the menu cannot play is said out loud and left out, so
    that slot is made from its own spec as if nothing had been asked.  A slot that does
    not exist is a mistake in the call and refused."""
    keep = {}
    for spec in specs or []:
        slot, sep, path = str(spec).partition("=")
        slot = slot.strip()
        kind, _, num = slot.partition(":")
        if (not sep or not KEEP_SLOT_RE.match(slot)
                or (kind in ("music", "confirm") and num and int(num) >= n)
                or (kind in ("gmusic", "gconfirm") and int(num) not in groups)):
            raise Refused("--keep-sound %r: expected SLOT=WAV, SLOT one of move, confirm, music:N, "
                          "confirm:N, gmusic:G, gconfirm:G" % (spec,))
        if num:
            slot = "%s:%d" % (kind, int(num))
        try:
            why = wav_contract_error(wav_info(path))
        except (OSError, EOFError, wave.Error) as e:
            why = "it does not read (%s)" % e
        if why:
            log("  %s: the loaded card's sound %s cannot be kept: %s; making it again"
                % (slot, path, why))
            keep.pop(slot, None)
            continue
        keep[slot] = path
    return keep


def _keep_sound(src, name, out, log=say):
    """*src* as out/<name>, byte for byte; returns the name."""
    target = os.path.join(out, name)
    if not (os.path.exists(target) and os.path.samefile(src, target)):
        shutil.copyfile(src, target + ".part")
        os.replace(target + ".part", target)
    drop_sidecar(target)
    log("  %s: kept from the loaded card" % name)
    return name


def _kept_source(spec):
    """What media.json records for a kept sound: the spec as given.  A card that
    recorded no source gives none, and none is recorded again."""
    return None if spec in (None, "", "none") else spec


def _sound_default(spec, sources, primary, idx, max_seconds, fade_ms, synth_kind, out, log,
                   file_seconds=None, file_fade_ms=0):
    """Resolve PATH|auto|auto@IDX|synth|none for a MENU-WIDE sound into *out*; returns
    the name or None.  'auto' takes it off the primary card - the menu-wide sound is the
    whole menu's, so it is the primary's catalog that names it.  *max_seconds* and
    *fade_ms* shape only that card sound; *file_seconds* cuts a PATH to that long and
    fades the cut by *file_fade_ms* (None = the file as it is)."""
    p = parse_sound_spec(spec, idx)
    name = os.path.basename(out)
    if p["kind"] == "none":
        return None
    if p["kind"] == "synth":
        synth_wav(synth_kind, out)
        log("  %s: synthetic %s" % (name, synth_kind))
        return name
    if p["kind"] == "auto":
        _card_sound(primary, p["idx"], out, max_seconds, fade_ms, synth_kind, sources, name, log)
        return name
    if not os.path.isfile(p["source"]):
        raise Refused("%s: %s is not a file" % (name, p["source"]))
    whole = _duration_of(p["source"]) if file_seconds else None
    if whole and whole > file_seconds + 0.05:
        normalise_wav(p["source"], out, file_seconds, file_fade_ms)
        log("  %s: %s (the first %.4g s of %.4g s, faded out)"
            % (name, p["source"], file_seconds, whole))
    else:
        # a length nobody could read is still cut, just not faded: a fade on
        # a clip that was short all along would take the end off a click
        normalise_wav(p["source"], out, file_seconds)
        log("  %s: %s" % (name, p["source"]))
    return name


def _prepare_music(i, spec, out, log=say, prefix="music"):
    """music<i>.wav for one card, or None when it has none.  The bed is
    normalised and faded exactly as every other one is - a RANDOM card's own
    music goes through this too, which is why it takes the name."""
    if spec == "none" or not spec:
        return None
    src, seconds = split_music_spec(spec)
    if not os.path.isfile(src):
        raise Refused("music %d: %s is not a file" % (i, src))
    target = os.path.join(out, "%s%d.wav" % (prefix, i))
    normalise_wav(src, target, seconds, MUSIC_FADE_MS)
    whole = _duration_of(src)
    log("  %s: %s (%s)"
        % (os.path.basename(target), src,
           "the first %.4g s of %.4g s, faded out" % (seconds, whole)
           if whole and whole > seconds + 0.05 else "%.4g s" % (whole or seconds)))
    return os.path.basename(target)


def _prepare_confirm(i, card, spec, out, sources, log=say, prefix="confirm"):
    """confirm<i>.wav for one image, or None when the image has no confirm sound of its
    own and falls back to the menu-wide confirm.wav ('none', or no 'N=' spec at all).

    'auto' pulls CONFIRM_IDX off THIS image's own card - its sounds, not the primary's -
    and 'auto@IDX' another index of that card's catalog; a cold params cache falls back
    to the built-in chime rather than deriving for minutes.  Anything else is an audio
    file.  The sidecar cache keeps a file whose source and parameters have not changed,
    so a second prepare never re-boots the emulator for a sound it already has; the
    synthetic fallback is deliberately NOT cached, so the run after an Extract warms the
    params cache picks the real sound up."""
    if spec is None:
        return None
    p = parse_sound_spec(spec, CONFIRM_IDX)
    if p["kind"] == "none":
        return None
    target = os.path.join(out, "%s%d.wav" % (prefix, i))
    name = os.path.basename(target)
    if p["kind"] == "synth":
        drop_sidecar(target)
        synth_wav("chime", target)
        log("  %s: synthetic chime" % name)
        return name
    if p["kind"] == "auto":
        params = {"kind": "auto", "idx": int(p["idx"]), "seconds": CONFIRM_SECONDS,
                  "fade_ms": CONFIRM_FADE_MS}
        if os.path.isfile(card):
            stamp = source_stamp(card)
            if is_cached(target, stamp, params):
                log("  %s: cached (idx%04d of %s)" % (name, p["idx"], os.path.basename(card)))
                return name
        else:
            stamp = None                          # _card_sound will say what is missing
        drop_sidecar(target)
        if _card_sound(card, p["idx"], target, CONFIRM_SECONDS, CONFIRM_FADE_MS,
                       "chime", sources, name, log) and stamp is not None:
            write_sidecar(target, stamp, params)
        return name
    src = p["source"]
    if not os.path.isfile(src):
        raise Refused("%s: %s is not a file" % (name, src))
    stamp = source_stamp(src)
    params = {"kind": "file"}
    if is_cached(target, stamp, params):
        log("  %s: cached (%s)" % (name, src))
        return name
    drop_sidecar(target)
    normalise_wav(src, target)
    log("  %s: %s" % (name, src))
    write_sidecar(target, stamp, params)
    return name


def _prepare_art(i, img, spec, size, out, work, card, log=say, full=False):
    """art<i>.png from a parsed --art spec (or None for 'none'): the card's logo, a
    still, or a video frame; kept when the sidecar cache matches.  Returns the name.
    *full*: art<i>-full.png, to cover the whole tile, which is then what *size* is."""
    if spec["kind"] == "none":
        return None
    draw = fill_png if full else scale_png
    target = os.path.join(out, "art%d%s.png" % (i, FULL_SUFFIX if full else ""))
    name = os.path.basename(target)
    params = {"kind": spec["kind"], "size": list(size)}
    if spec["kind"] == "auto":
        src = img
        if not os.path.isfile(src):
            raise Refused("card image %s does not exist" % src)
        params["colour"] = COLOUR_KEY
    else:
        src = spec["source"]
        if not os.path.isfile(src):
            raise Refused("art %d: %s is not a file" % (i, src))
        if spec["kind"] == "video":
            params["at"] = float(spec["at"])
        elif still_kind(src) is None:
            raise Refused("art %d: %s is not a still image (%s by signature; %s) - a video frame is 'VIDEO@T'"
                          % (i, src, STILL_KINDS, fmt_bytes(os.path.getsize(src))))
    stamp = source_stamp(src)
    if is_cached(target, stamp, params):
        log("  %s: cached (%s)" % (name, spec["spec"] if spec["kind"] != "auto"
                                   else "auto, the logo of %s" % os.path.basename(img)))
        return name
    drop_sidecar(target)
    if spec["kind"] == "auto":
        ci, part, title = card(img)
        data, path = logo_bytes(ci, part, title)
        tmp = os.path.join(work, "logo%d.png" % i)
        with open(tmp, "wb") as f:
            f.write(data)
        prof = card_profile(img, card, log)
        draw(tmp, target, size, **_with_colour(prof))
        log("  %s: %s of %s (%s)%s" % (name, path, os.path.basename(img), fmt_bytes(len(data)),
                                       profile_words(prof)))
    elif spec["kind"] == "video":
        draw(src, target, size, seek=spec["at"])
        log("  %s: the frame %.2f s into %s" % (name, spec["at"], src))
    else:
        draw(src, target, size)
        log("  %s: %s (%s)" % (name, src, still_kind(src)))
    write_sidecar(target, stamp, params)
    return name


def _prepare_anim(i, img, spec, size, out, work, log=say, card=None, full=False):
    """anim<i>.gif from a parsed --anim spec (or None for 'none'): the card's attract
    clip, a video file, or a clip off another card, START seconds in, SECONDS long at
    FPS, down the GIF budget ladder; kept when the sidecar cache matches.  The card's
    own clip ('auto') is drawn with that card's color profile (:func:`card_profile`).
    *full*: anim<i>-full.gif, cropped to the tile's shape (:func:`full_gif_size`)."""
    if spec["kind"] == "none":
        return None
    target = os.path.join(out, "anim%d%s.gif" % (i, FULL_SUFFIX if full else ""))
    name = os.path.basename(target)
    if spec["kind"] == "auto":
        src_path, clip = img, "attract"
        if not os.path.isfile(src_path):
            raise Refused("card image %s does not exist" % src_path)
    else:
        src_path, clip = split_source(spec["source"])
    # The cache key is the SPEC's intent, not the resolved numbers: a length
    # or rate left free reads 'native', so a set rendered before the
    # native-fps change (which stored fps=10) re-renders, and a re-run with
    # the same source does not.
    fps_key = int(spec["fps"]) if spec["fps_explicit"] else "native"
    secs_key = float(spec["seconds"]) if spec["seconds_explicit"] else "native"
    stamp = source_stamp(src_path)
    params = {"kind": spec["kind"], "clip": clip, "size": list(size),
              "start": float(spec["start"]), "seconds": secs_key, "fps": fps_key}
    if spec["kind"] == "auto":
        params["colour"] = COLOUR_KEY
    if is_cached(target, stamp, params):
        log("  %s: cached (%s)" % (name, spec["spec"] if spec["kind"] != "auto"
                                   else "%s, the attract clip of %s" % (spec["spec"], os.path.basename(img))))
        return name
    drop_sidecar(target)
    prof = None
    if clip:
        mov = os.path.join(work, "clip%d.mov" % i)
        try:
            if spec["kind"] == "auto":
                path, nbytes = extract_attract_clip(src_path, mov)
            else:
                path, nbytes = extract_clip(src_path, ATTRACT_CLIP, mov)
        except Refused as exc:
            # AUTO DEGRADES, it does not crash (David: "the game's own
            # attract video errors out").  Not every card has a clip the
            # tool can name; when it has none, the image keeps its still and
            # simply does not animate, said in words.  An EXPLICIT
            # '<card>:attract' still fails - the operator asked for that
            # card's clip by name.
            if spec["kind"] == "auto":
                log("  %s: no attract clip on %s, so no animation - %s"
                    % (name, os.path.basename(src_path), exc))
                return None
            raise
        prof = card_profile(src_path, card, log) if (spec["kind"] == "auto" and card) else None
        log("  %s: %s of %s (%s)%s" % (name, path, os.path.basename(src_path), fmt_bytes(nbytes),
                                       profile_words(prof)))
        src = mov
    else:
        src = src_path
        log("  %s: %s" % (name, src))
    # THE FRAME RATE FOLLOWS THE SOURCE unless the spec pinned it (David:
    # "make it the original fps"), and the loop is as long as the source
    # and the 5 s cap allow at that rate - length-first budgeting either
    # way (see gif_native_plan / gif_first_plan).
    if spec["fps_explicit"]:
        plan = gif_first_plan(size, spec["seconds"], spec["fps"], fill=full)
    else:
        native = probe_fps(src, default=spec["fps"], stream=video_stream(src) or 0)
        plan = gif_native_plan(size, native, spec["seconds"], fill=full)
        log("  %s: the source's own %.3g fps, a %.3g s loop (%d frames)"
            % (name, plan.fps, plan.seconds, plan.frames))
    fit = dict(_with_colour(prof), fill=True) if full else _with_colour(prof)
    gif_fit(src, target, plan, spec["start"], work, log, **fit)
    write_sidecar(target, stamp, params)
    return name


def sweep_stale(out, manifest, visual_only=False, log=say):
    """Remove media files (and their sidecars) an earlier, bigger run left behind: files
    matching the media naming that the manifest does not reference.  Called AFTER the
    targets are decided, so a file this run kept or regenerated is never touched.  A
    visual-only run sweeps only art/anim leftovers (it says nothing about sounds).

    A FILE THAT WILL NOT GO IS A WARNING, NOT THE END OF THE RUN.  The media directory is
    usually on a Windows drive, where a file something else still has open cannot be
    unlinked - and the thing holding it is often the very preview this prepare is feeding.
    The leftover costs nothing: `plan_media` stages what media.json REFERENCES, so a
    stranded anim2.gif never reaches a card.  Dying here, on the other hand, took the whole
    prepare with it and left the picture as it was (David, having deleted an image: "the
    preview didn't regen")."""
    referenced = set(manifest_files(manifest))
    pat = STALE_VISUAL_RE if visual_only else STALE_FULL_RE
    removed, kept = [], []
    for fn in sorted(os.listdir(out)):
        base = fn[:-len(SIDECAR_SUFFIX)] if fn.endswith(SIDECAR_SUFFIX) else fn
        if base == "media.json" or base in referenced or not pat.match(base):
            continue
        try:
            os.remove(os.path.join(out, fn))
        except OSError as exc:
            kept.append(fn)
            log("  stale %s could not be removed (%s) - left where it is; it is not "
                "referenced, so nothing stages it" % (fn, exc.strerror or exc))
            continue
        removed.append(fn)
        log("  removed stale %s" % fn)
    if kept:
        log("  %d stale file(s) left behind: %s" % (len(kept), ", ".join(kept)))
    return removed


# ============================================================ a GROUP card's picture
#
# A RANDOM card has no single game, so "the game's own logo" means nothing for
# it: its picture has to say "several games, one of them at random".  These draw
# that from the MEMBERS' own logos, so the card shows the very builds it rolls
# between (David, 2026-09-10: "the options for a Random group need to be bespoke
# to a random group... 'stack of logos', 'big ?'").
#
# NO PIL.  The app's own runtime does not have it, has no pip and no apt lists,
# and "no user ever builds or resolves a dependency" is this repo's rule - so a
# picture that needs a library the user has to install is a picture nobody sees
# (David, 2026-09-11, from the app: "i can't get the app to show me the random
# group preview", with `refused: a random card's picture needs PIL`).  ffmpeg is
# already required here and is good at exactly the parts that are hard to write:
# decoding a logo, scaling it with lanczos, and writing a PNG or a palette GIF.
# The compositing in between is a few hundred lines of arithmetic over a
# bytearray, which is the half a filtergraph would have made write-only.


#: The still styles, and what each says.
GROUP_ART_STYLES = {
    "fan": "the members' logos fanned out like a hand of cards",
    "stack": "the members' logos in a pile, slightly offset",
    "mosaic": "every member at once, as a grid",
    "question": "a big '?' over a dimmed mosaic of the members",
    "shuffle": "the shuffle glyph every music player uses",
}
#: ...and the animated ones.
GROUP_ANIM_STYLES = {
    "cycling": "each member's logo in turn, a second each",
    "reel": "a slot reel that spins and eases onto one",
}
#: The menu's own 'midnight' colours, which is what a card gets unless its
#: theme says otherwise.
GROUP_CARD_RGB = (26, 31, 41)
GROUP_FRAME_RGB = (60, 70, 88)
GROUP_HL_RGB = (255, 196, 45)
GROUP_DIM_RGB = (150, 162, 180)
#: How long each member holds the panel in the cycling style.
GROUP_CYCLE_MS = 1000
#: ...and how many frames the reel spends easing to a stop.
GROUP_REEL_FRAMES = 24
#: How many members the reel actually threads onto its strip.  It is a reel,
#: not a list: past this it says the same thing and costs a blur per cell.
GROUP_REEL_CELLS = 8


def parse_group_specs(specs, what):
    """``["0=mosaic", "1=cycling"]`` -> ``{0: "mosaic", 1: "cycling"}``.

    A group index, not an image index: a RANDOM card's picture belongs to the
    CARD, and the whole point of it is that it is not any one game's."""
    out = {}
    for spec in specs or []:
        idx, sep, val = str(spec).partition("=")
        if not sep or not idx.strip().isdigit():
            raise Refused("--%s %r: expected G=VALUE, where G is a group index"
                          % (what, spec))
        g = int(idx.strip())
        if g in out:
            raise Refused("--%s: group %d is given twice" % (what, g))
        out[g] = val.strip()
    return out


def parse_group_members(specs):
    """``["0=1,2,3"]`` -> ``{0: [1, 2, 3]}`` - which IMAGES each group covers."""
    out = {}
    for g, val in parse_group_specs(specs, "group-members").items():
        members = []
        for tok in val.split(","):
            tok = tok.strip()
            if not tok.isdigit():
                raise Refused("--group-members %d=%r: %r is not an image index"
                              % (g, val, tok))
            members.append(int(tok))
        if not members:
            raise Refused("--group-members %d: no images" % g)
        out[g] = members
    # THE GROUPS ARE 0..N-1, WITH NO HOLES: media.json lists them in order and
    # mkmulticard matches its own group flags to that list BY POSITION, so a gap
    # here would hand group 2's picture to group 1 - silently, and only on the
    # machine.
    if sorted(out) != list(range(len(out))):
        raise Refused("--group-members: the groups must be numbered 0..%d with no "
                      "gaps (got %s)" % (len(out) - 1, sorted(out)))
    return out


# ---- the panel: a WxH RGBA bytearray, and the few things a card needs -------
class Panel(object):
    """One RGBA image as a flat bytearray, row-major, 4 bytes a pixel.

    Everything a random card's picture needs and nothing else.  The operations
    are the ones the styles use: fill, alpha-blit, a rectangle, a thick line, a
    filled polygon, a rotation about a point, a box blur and a crop.  Alpha is
    STRAIGHT, never premultiplied, because that is what a logo pulled off a card
    carries and what ffmpeg hands over."""

    __slots__ = ("w", "h", "px")

    def __init__(self, w, h, fill=None, px=None):
        self.w, self.h = int(w), int(h)
        if self.w < 1 or self.h < 1:
            raise Refused("a panel of %dx%d has no pixels" % (w, h))
        if px is not None:
            if len(px) != self.w * self.h * 4:
                raise Refused("panel %dx%d wants %d bytes, got %d"
                              % (self.w, self.h, self.w * self.h * 4, len(px)))
            self.px = bytearray(px)
        else:
            self.px = bytearray(_rgba(fill) * (self.w * self.h))

    def copy(self):
        return Panel(self.w, self.h, px=self.px)

    # -- reading ------------------------------------------------------------
    def at(self, x, y):
        i = (y * self.w + x) * 4
        return tuple(self.px[i:i + 4])

    def colours(self):
        """{(r, g, b, a): count} - what a test asks to see the whole picture."""
        out = {}
        px = self.px
        for i in range(0, len(px), 4):
            k = (px[i], px[i + 1], px[i + 2], px[i + 3])
            out[k] = out.get(k, 0) + 1
        return out

    # -- drawing ------------------------------------------------------------
    def fill(self, colour):
        self.px = bytearray(_rgba(colour) * (self.w * self.h))

    def blit(self, src, x, y):
        """*src* over this panel at (x, y), HONOURING ITS OWN TRANSPARENCY.

        A logo pulled off a card is a PNG with anything at all stored under its
        alpha - flat magenta, on the 1987 card - so a blit that ignored it
        painted a coloured box (seen in the emulator, 2026-09-10)."""
        x, y = int(x), int(y)
        for sy in range(max(0, -y), min(src.h, self.h - y)):
            si = sy * src.w * 4
            di = ((y + sy) * self.w + x) * 4
            for sx in range(max(0, -x), min(src.w, self.w - x)):
                s = si + sx * 4
                a = src.px[s + 3]
                if not a:
                    continue
                d = di + sx * 4
                if a == 255:
                    self.px[d:d + 4] = src.px[s:s + 4]
                    continue
                ia = 255 - a
                for c in range(3):
                    self.px[d + c] = (src.px[s + c] * a + self.px[d + c] * ia + 127) // 255
                self.px[d + 3] = a + (self.px[d + 3] * ia + 127) // 255

    def rect(self, x0, y0, x1, y1, colour):
        """A filled rectangle, [x0, x1) x [y0, y1), clipped."""
        px4 = _rgba(colour)
        x0, x1 = max(0, int(x0)), min(self.w, int(x1))
        y0, y1 = max(0, int(y0)), min(self.h, int(y1))
        if x1 <= x0 or y1 <= y0:
            return
        row = px4 * (x1 - x0)
        for y in range(y0, y1):
            i = (y * self.w + x0) * 4
            self.px[i:i + (x1 - x0) * 4] = row

    def outline(self, x0, y0, x1, y1, colour, width=1):
        width = max(1, int(width))
        self.rect(x0, y0, x1, y0 + width, colour)
        self.rect(x0, y1 - width, x1, y1, colour)
        self.rect(x0, y0, x0 + width, y1, colour)
        self.rect(x1 - width, y0, x1, y1, colour)

    def dot(self, cx, cy, r, colour):
        r = max(1, int(r))
        rr = r * r
        for dy in range(-r, r + 1):
            span = int(math.sqrt(max(0, rr - dy * dy)))
            self.rect(cx - span, cy + dy, cx + span + 1, cy + dy + 1, colour)

    def line(self, points, colour, width):
        """A thick polyline: a disc stamped along each segment.  Round joints
        for nothing, which is what the shuffle glyph's corners want."""
        r = max(1, int(width) // 2)
        for k in range(len(points) - 1):
            (ax, ay), (bx, by) = points[k], points[k + 1]
            steps = int(max(abs(bx - ax), abs(by - ay))) + 1
            for t in range(steps + 1):
                f = t / float(steps)
                self.dot(ax + (bx - ax) * f, ay + (by - ay) * f, r, colour)

    def poly(self, points, colour):
        """A filled polygon, even-odd, one scanline at a time."""
        if len(points) < 3:
            return
        ys = [p[1] for p in points]
        for y in range(max(0, int(min(ys))), min(self.h, int(max(ys)) + 1)):
            xs = []
            for k in range(len(points)):
                (x0, y0), (x1, y1) = points[k], points[(k + 1) % len(points)]
                if (y0 <= y < y1) or (y1 <= y < y0):
                    xs.append(x0 + (y - y0) * (x1 - x0) / float(y1 - y0))
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                self.rect(xs[k], y, xs[k + 1] + 1, y + 1, colour)

    # -- whole-panel operations ---------------------------------------------
    def crop(self, x, y, w, h):
        """A WxH window, wrapping VERTICALLY - which is what a reel is."""
        out = Panel(w, h)
        for row in range(h):
            sy = (int(y) + row) % self.h
            si = (sy * self.w + max(0, int(x))) * 4
            out.px[row * w * 4:(row + 1) * w * 4] = self.px[si:si + w * 4]
        return out

    def rotated(self, degrees, cx, cy):
        """Turned about (cx, cy), sampled backwards so no destination pixel is
        missed.  Nearest neighbour: at a menu panel's size the difference from
        a bilinear sample is invisible and the cost is not."""
        out = Panel(self.w, self.h)
        rad = math.radians(-float(degrees))
        cos_r, sin_r = math.cos(rad), math.sin(rad)
        for y in range(self.h):
            dy = y - cy
            i = y * self.w * 4
            for x in range(self.w):
                dx = x - cx
                sx = int(cx + dx * cos_r - dy * sin_r + 0.5)
                sy = int(cy + dx * sin_r + dy * cos_r + 0.5)
                if 0 <= sx < self.w and 0 <= sy < self.h:
                    s = (sy * self.w + sx) * 4
                    out.px[i:i + 4] = self.px[s:s + 4]
                i += 4
        return out

    def blurred(self, radius):
        """A box blur, horizontal then vertical, with a running sum - so the
        cost is the pixel count and not the radius."""
        r = int(radius)
        if r < 1:
            return self.copy()
        out = self.copy()
        for _pass in (0, 1):
            src, dst = out.px, bytearray(len(out.px))
            if _pass == 0:
                n, m, step, jump = self.w, self.h, 4, self.w * 4
            else:
                n, m, step, jump = self.h, self.w, self.w * 4, 4
            span = min(r, n - 1)
            for line_i in range(m):
                base = line_i * jump
                for c in range(4):
                    total = 0
                    for k in range(0, span + 1):
                        total += src[base + k * step + c]
                    count = span + 1
                    for k in range(n):
                        dst[base + k * step + c] = total // count
                        lo, hi = k - span, k + span + 1
                        if hi < n:
                            total += src[base + hi * step + c]
                            count += 1
                        if lo >= 0:
                            total -= src[base + lo * step + c]
                            count -= 1
            out.px = dst
        return out

    def over(self, colour):
        """This panel composed onto a flat colour, so what comes out is
        opaque - a still the menu blits into a panel, not a layer."""
        out = Panel(self.w, self.h, colour)
        out.blit(self, 0, 0)
        return out

    def dimmed(self, amount):
        """Darkened towards black by *amount* (0..1), alpha untouched."""
        f = max(0.0, min(1.0, 1.0 - float(amount)))
        px = self.px
        for i in range(0, len(px), 4):
            px[i] = int(px[i] * f)
            px[i + 1] = int(px[i + 1] * f)
            px[i + 2] = int(px[i + 2] * f)
        return self


def _rgba(colour):
    """(r, g, b) or (r, g, b, a) or None -> four bytes."""
    if colour is None:
        return bytes((0, 0, 0, 0))
    c = tuple(int(v) & 0xFF for v in colour)
    if len(c) == 3:
        c += (255,)
    if len(c) != 4:
        raise Refused("a colour is (r, g, b) or (r, g, b, a), not %r" % (colour,))
    return bytes(c)


def panel_from_file(src, size, colour=None):
    """*src* (any image ffmpeg reads) scaled to FIT *size*, centred, the rest
    transparent -> a Panel.  ffmpeg does the decode and the lanczos, and puts
    *colour* (a color profile) on it after the scale."""
    ff = find_ffmpeg()
    if not ff:
        raise Refused("ffmpeg is required to read %s" % src)
    w, h = int(size[0]), int(size[1])
    vf = ("scale=%d:%d:force_original_aspect_ratio=decrease:flags=lanczos,"
          "pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=#00000000,format=rgba%s"
          % (w, h, w, h, colour_vf(colour)))
    r = run([ff, "-v", "error", "-i", src, "-frames:v", "1", "-vf", vf,
             "-pix_fmt", "rgba", "-f", "rawvideo", "-"], "ffmpeg decode")
    return Panel(w, h, px=r.stdout)


def panel_to_png(panel, out):
    """A Panel -> a PNG, through ffmpeg's own encoder."""
    ff = find_ffmpeg()
    if not ff:
        raise Refused("ffmpeg is required to write %s" % out)
    r = subprocess.run([ff, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
                        "-s", "%dx%d" % (panel.w, panel.h), "-i", "-",
                        "-frames:v", "1", out],
                       input=bytes(panel.px), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    if r.returncode != 0 or not os.path.isfile(out) or os.path.getsize(out) == 0:
        tail = r.stderr.decode("utf-8", "replace").strip().splitlines()[-4:]
        raise Refused("ffmpeg wrote no PNG for %s: %s" % (out, " | ".join(tail)))
    return out


def write_group_gif(frames, delay_ms, out, work=None):
    """Frames -> a looping palette GIF the selector can read.

    The same two-pass palettegen/paletteuse every other animation on a card goes
    through (see make_gif), fed from the raw frames rather than from a clip."""
    if not frames:
        raise Refused("a random card's animation came out with no frames")
    ff = find_ffmpeg()
    if not ff:
        raise Refused("ffmpeg is required to build a GIF")
    w, h = frames[0].w, frames[0].h
    fps = 1000.0 / max(1, int(delay_ms))
    d = work or os.path.dirname(os.path.abspath(out)) or "."
    raw = os.path.join(d, "_group_%d.rgba" % os.getpid())
    pal = os.path.join(d, "_group_%d.png" % os.getpid())
    try:
        with open(raw, "wb") as f:
            for fr in frames:
                if (fr.w, fr.h) != (w, h):
                    raise Refused("a random card's frames are not all %dx%d" % (w, h))
                f.write(bytes(fr.px))
        pre = ["-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
               "-s", "%dx%d" % (w, h), "-r", "%.6f" % fps, "-i", raw]
        run([ff] + pre + ["-vf", "palettegen=max_colors=256:stats_mode=diff", pal],
            "ffmpeg palettegen")
        run([ff] + pre + ["-i", pal, "-lavfi",
                          "[0:v][1:v]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle",
                          "-loop", "0", out], "ffmpeg paletteuse")
    finally:
        for f in (raw, pal):
            try:
                os.remove(f)
            except OSError:
                pass
    return out


def group_style_names(animated=False):
    return sorted(GROUP_ANIM_STYLES if animated else GROUP_ART_STYLES)


def _fit(panel, w, h):
    """*panel* scaled to fit WxH, aspect kept - nearest neighbour, which is
    what a second scale of an already-scaled logo can afford."""
    w, h = max(1, int(w)), max(1, int(h))
    f = min(w / float(panel.w), h / float(panel.h))
    nw, nh = max(1, int(panel.w * f)), max(1, int(panel.h * f))
    out = Panel(nw, nh)
    for y in range(nh):
        sy = min(panel.h - 1, int(y / f))
        si = sy * panel.w * 4
        di = y * nw * 4
        for x in range(nw):
            sx = min(panel.w - 1, int(x / f))
            out.px[di + x * 4:di + x * 4 + 4] = panel.px[si + sx * 4:si + sx * 4 + 4]
    return out


def _face(logo, w, h, frame, edge):
    """One card in a deck: the logo on a slate face with an edge.

    AN EDGE, or a face is just a lighter rectangle - with the logos' own
    transparency honoured there is nothing else to tell one card in the pile
    from the panel behind it."""
    t = _fit(logo, w, h)
    face = Panel(t.w + 12, t.h + 12, frame)
    face.outline(0, 0, face.w, face.h, edge, 2)
    face.blit(t, 6, 6)
    return face


def render_group_still(style, logos, size, colors=None):
    """One Panel for a group card, drawn from its members' logos."""
    card, frame, hl, dim = colors or (GROUP_CARD_RGB, GROUP_FRAME_RGB,
                                      GROUP_HL_RGB, GROUP_DIM_RGB)
    w, h = int(size[0]), int(size[1])
    if not logos:
        raise Refused("a random card's picture needs at least one member logo")

    def mosaic(n):
        im = Panel(w, h, card)
        cols = 3 if n <= 9 else int(math.ceil(math.sqrt(n * w / float(h))))
        cols = max(1, min(cols, n))
        rows = int(math.ceil(n / float(cols)))
        cw, ch = max(1, w // cols), max(1, h // rows)
        for i in range(cols * rows):
            cell = _fit(logos[i % len(logos)], cw - 3, ch - 3)
            im.blit(cell, (i % cols) * cw + 1 + (cw - 3 - cell.w) // 2,
                    (i // cols) * ch + 1 + (ch - 3 - cell.h) // 2)
        return im

    if style == "mosaic":
        return mosaic(len(logos))
    if style == "question":
        im = mosaic(min(len(logos), 9)).dimmed(0.74)
        _question_mark(im, hl)
        return im
    if style == "shuffle":
        im = Panel(w, h, card)
        cx, cy = w // 2, h // 2
        arm, rise, thick = int(w * 0.30), int(h * 0.17), max(4, int(h * 0.055))
        for dy in (-rise, rise):
            im.line([(cx - arm, cy + dy), (cx - int(arm * 0.30), cy + dy),
                     (cx + int(arm * 0.30), cy - dy), (cx + int(arm * 0.72), cy - dy)],
                    hl, thick)
            ax, ay = cx + int(arm * 0.72), cy - dy
            head = max(6, int(h * 0.10))
            im.poly([(ax + head * 1.6, ay), (ax, ay - head), (ax, ay + head)], hl)
        return im
    if style in ("fan", "stack"):
        # EACH CARD ON ITS OWN FULL-PANEL LAYER, so the turn cannot shift it:
        # rotating a small bitmap and pasting it by its corner turns the ones
        # behind into slivers, which is exactly what the first attempt did.
        im = Panel(w, h, card)
        show = logos[:5]
        base = _fit(show[0], int(w * 0.60), int(h * 0.60))
        spread = 17.0
        for k in range(len(show) - 1, -1, -1):
            face = _face(show[k], base.w, base.h, frame, dim)
            layer = Panel(w, h)
            if style == "stack":
                off = k * max(6, int(h * 0.045))
                layer.blit(face, (w - face.w) // 2 + off - int(w * 0.04),
                           (h - face.h) // 2 + off - int(h * 0.07))
            else:
                layer.blit(face, (w - face.w) // 2,
                           (h - face.h) // 2 - int(h * 0.04))
                # A HAND OF CARDS SPLAYS BOTH WAYS around the one in front, on a
                # pivot BELOW the panel so they turn from their corner the way
                # real cards do.  k == 0 is the front card and stays upright.
                step = (k + 1) // 2
                ang = spread * step * (1 if k % 2 else -1)
                if ang:
                    layer = layer.rotated(ang, w // 2, h + int(h * 0.30))
            im.blit(layer, 0, 0)
        return im
    raise Refused("a random card's picture style %r is not one of %s"
                  % (style, ", ".join(group_style_names())))


def _question_mark(im, colour):
    """A big '?' drawn rather than typed.

    NO FONT: the app's runtime has no PIL to render one and no promise of a
    typeface either, and a glyph made of an arc, a stem and a dot is the same
    mark in every install."""
    w, h = im.w, im.h
    r = int(h * 0.20)
    cx, cy = w // 2, int(h * 0.34)
    thick = max(4, int(h * 0.085))
    arc = []
    for deg in range(200, 381, 10):          # over the top, left to right
        a = math.radians(deg)
        arc.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    im.line(arc, colour, thick)
    tail = arc[-1]
    im.line([tail, (tail[0], cy + r * 0.55), (cx, cy + r * 1.15),
             (cx, cy + r * 1.7)], colour, thick)
    im.dot(cx, int(cy + r * 2.5), max(3, thick // 2 + 1), colour)


def render_group_frames(style, logos, size, colors=None):
    """(frames, delay_ms) for an animated group card."""
    card, _frame, hl, _dim = colors or (GROUP_CARD_RGB, GROUP_FRAME_RGB,
                                        GROUP_HL_RGB, GROUP_DIM_RGB)
    w, h = int(size[0]), int(size[1])
    if not logos:
        raise Refused("a random card's picture needs at least one member logo")
    if style == "cycling":
        # ONE FRAME PER MEMBER, held a second each.  The panel is what a member
        # would show on its own card, so the random card is a slideshow of the
        # very things it can boot - and the selector's own animation path plays
        # it with no new code at all.
        frames = []
        for l in logos[:GIF_MAX_FRAMES]:
            im = Panel(w, h, card)
            t = _fit(l, w, h)
            im.blit(t, (w - t.w) // 2, (h - t.h) // 2)
            frames.append(im)
        return frames, GROUP_CYCLE_MS
    if style == "reel":
        # A STRIP OF MEMBERS SCROLLING BY, easing to a stop with the winner
        # between two rails.
        cells = logos[:GROUP_REEL_CELLS]
        n_cells = max(2, len(cells))
        cell = max(8, h // 2)
        strip_h = cell * n_cells
        strip = Panel(w, strip_h, card)
        for i in range(n_cells):
            t = _fit(cells[i % len(cells)], w, cell - 6)
            strip.blit(t, (w - t.w) // 2, i * cell + (cell - t.h) // 2)
        # THE BLUR IS PRE-BAKED, not per frame.  Blurring 32 frames costs 32
        # blurs; blurring the strip twice costs two, and every frame after that
        # is a crop - which on a row-major buffer is a memory copy.  It also
        # reads better: the reel is sharp the instant it stops.
        smeared = [strip, strip.blurred(max(1, int(h * 0.03))),
                   strip.blurred(max(2, int(h * 0.07)))]
        frames = []
        n = GROUP_REEL_FRAMES
        spins = 2.0
        for k in range(n):
            # ease-out cubic: fast, then crawling onto the stop
            f = (k + 1) / float(n)
            p = 1.0 - (1.0 - f) ** 3
            y = int((spins * strip_h + cell * 0.5) * p) % strip_h
            speed = 1.0 - p
            src = smeared[2] if speed > 0.45 else (smeared[1] if speed > 0.12 else strip)
            im = src.crop(0, y, w, h)
            rail = max(2, int(h * 0.012))
            im.rect(0, int(h * 0.33), w, int(h * 0.33) + rail, hl)
            im.rect(0, int(h * 0.64), w, int(h * 0.64) + rail, hl)
            frames.append(im)
        frames += [frames[-1]] * 8          # hold the result a beat
        return frames, 60
    raise Refused("a random card's animation style %r is not one of %s"
                  % (style, ", ".join(group_style_names(animated=True))))


def _prepare_group(g, members, art_style, anim_style, images, size, out, work,
                   card, log=say, music=None, confirm=None, sources=None, logo_files=None,
                   anim_size=None):
    """gart<g>.png / ganim<g>.gif for one RANDOM card, from its members' logos.

    Cached on the member CARDS' stamps and the style, so re-running with the
    same list and the same style costs nothing - the logos are pulled out of
    the card images, which is the slow part.  *logo_files* ({image: picture},
    ``--logo``) names a member's logo outright, for an image that is not a
    Stern card (a Barrels of Fun .fun, PAD-342).  *anim_size* is given for a
    picture that FILLS the tile: *size* is then the tile's, and this the GIF's."""
    logo_files = logo_files or {}
    full = anim_size is not None
    suffix = FULL_SUFFIX if full else ""
    names = {}
    if not members:
        raise Refused("group %d has no members to draw from" % g)
    for m in members:
        if not (0 <= m < len(images)):
            raise Refused("group %d names image %d, which is not one of the %d"
                          % (g, m, len(images)))
    # A SIDECAR RECORDS ONE SOURCE and this picture is drawn from several, so the
    # first member's stamp is the sidecar's and EVERY member's goes in the
    # params: a change to any of them, or to the list, misses the cache.
    stamps = [source_stamp(images[m]) for m in members]
    stamp = stamps[0]
    sources = [[x["source"], x["mtime"], x["size"]] for x in stamps]
    # a logo given by file is part of what the picture is made of: a new one misses too
    for m in members:
        if m in logo_files:
            x = source_stamp(logo_files[m])
            sources.append([x["source"], x["mtime"], x["size"]])

    def logos(size):
        out_logos = []
        for m in members:
            if m in logo_files:
                out_logos.append(panel_from_file(logo_files[m], size))
                continue
            ci, part, title = card(images[m])
            data, _path = logo_bytes(ci, part, title)
            tmp = os.path.join(work, "glogo%d_%d.png" % (g, m))
            with open(tmp, "wb") as f:
                f.write(data)
            # THE LOGO KEEPS ITS ALPHA all the way here: see Panel.blit - what
            # is stored under it is anything at all, and painting it was how the
            # first real card came out as a coloured box.  Each member's logo
            # carries ITS game's color profile: a random card over a colour and
            # a black-and-white edition shows one of each.
            out_logos.append(panel_from_file(
                tmp, size, colour=card_profile(images[m], card, log)))
        return out_logos

    if art_style and art_style != "none":
        target = os.path.join(out, "gart%d%s.png" % (g, suffix))
        name = os.path.basename(target)
        own_file = art_style not in GROUP_ART_STYLES      # a picture of their own
        if own_file and not os.path.isfile(art_style):
            raise Refused("group %d art %r is neither a style (%s) nor a file"
                          % (g, art_style, ", ".join(group_style_names())))
        # THE SIDECAR'S SOURCE IS WHAT THE PICTURE IS MADE OF: the file when there
        # is one, else the members.  Writing one and checking the other is how a
        # cache never hits.
        art_stamp = source_stamp(art_style) if own_file else stamp
        params = {"style": art_style, "size": list(size),
                  "members": list(members), "sources": sources}
        if not own_file:
            params["colour"] = COLOUR_KEY
        if is_cached(target, art_stamp, params):
            log("  %s: cached (%s)" % (name, art_style))
        elif own_file:
            (fill_png if full else scale_png)(art_style, target, size)
            write_sidecar(target, art_stamp, params)
            log("  %s: %s" % (name, art_style))
        else:
            panel_to_png(render_group_still(art_style, logos(size), size), target)
            write_sidecar(target, art_stamp, params)
            log("  %s: %s of %d member(s)" % (name, art_style, len(members)))
        names["art"] = name

    if anim_style and anim_style != "none":
        target = os.path.join(out, "ganim%d%s.gif" % (g, suffix))
        size = anim_size or size
        name = os.path.basename(target)
        params = {"style": anim_style, "size": list(size),
                  "members": list(members), "sources": sources, "colour": COLOUR_KEY}
        if is_cached(target, stamp, params):
            log("  %s: cached (%s)" % (name, anim_style))
        else:
            frames, delay = render_group_frames(anim_style, logos(size), size)
            write_group_gif(frames, delay, target, work=work)
            with open(target, "rb") as f:
                info = gif_info(f.read())
            if not info:
                raise Refused("group %d's %s animation did not come out as a GIF"
                              % (g, anim_style))
            # gif_fits() answers with the REASON and None when it fits, so this
            # reads as it does everywhere else in this file - and the reason is
            # what the owner needs ("40 members > 150 frames", not "too big")
            why = gif_fits(info, full=full)
            if why:
                raise Refused("group %d's %s animation does not fit the selector's "
                              "limits (%s)" % (g, anim_style, why))
            write_sidecar(target, stamp, params)
            log("  %s: %s, %d frames (%s)"
                % (name, anim_style, len(frames), fmt_bytes(os.path.getsize(target))))
        names["anim"] = name

    # THE CARD'S OWN SOUNDS.  A random card is a card: it has a music bed and a
    # confirm sound of its own, and borrowing its first member's was how the one
    # the owner picked was dropped on the floor (David, 2026-09-11: "i'm not
    # hearing music that i selected when hovering over the random card").  An
    # 'auto' confirm is pulled off the FIRST member's card, because that is the
    # only .raw a random card has any claim on.
    if music and music != "none":
        names["music"] = _prepare_music(g, music, out, log=log, prefix="gmusic")
    if confirm and confirm != "none":
        names["confirm"] = _prepare_confirm(g, images[members[0]], confirm, out,
                                            sources if sources is not None else {},
                                            log=log, prefix="gconfirm")
    return names


def parse_test_spec(spec):
    """'[KIND:]PATH[|LABEL]' -> (path, label, kind); the label defaults to the file's name,
    the kind (image, video, scene, sound: the TEST CARD's lists) to None - the file decides
    where it goes and a video becomes a menu clip, as on a multi-boot card."""
    spec = str(spec)
    kind = None
    head, colon, rest = spec.partition(":")
    if colon and (head in TEST_KINDS or head == "clip"):
        kind, spec = head, rest
    path, sep, label = spec.partition("|")
    path = path.strip()
    label = (label.strip() if sep else "") or os.path.splitext(os.path.basename(path))[0]
    if not path:
        raise Refused("--test %r: expected PATH or PATH|LABEL" % spec)
    if "\n" in label or "|" in label or len(label.encode("utf-8")) > TEST_LABEL_MAX:
        raise Refused("--test %r: a label is one line of at most %d bytes, without '|'"
                      % (spec, TEST_LABEL_MAX))
    if not os.path.isfile(path):
        raise Refused("--test %s: not a file" % path)
    if kind == "clip" and os.path.splitext(path)[1].lower() not in TEST_CLIP_EXTS:
        raise Refused("--test %s: a clip for the machine's own decoder is a %s file"
                      % (path, " / ".join(TEST_CLIP_EXTS)))
    if kind:
        got = test_kind(path)
        fits = {"image": ("picture",), "scene": ("picture",), "video": ("anim",), "sound": ("sound",),
                "clip": ("anim",), "layered": ("anim",)}[kind]
        if got not in fits:
            raise Refused("--test %s: a %s is asked for, but it is a %s"
                          % (path, kind, {"picture": "picture", "anim": "video", "sound": "sound"}[got]))
    return path, label, kind


def test_kind(path):
    """'picture', 'anim' (a video or an animated GIF) or 'sound', from the file itself
    where it can tell (a still's signature, a GIF's frame count), else its name."""
    kind = still_kind(path)
    if kind == "GIF":
        with open(path, "rb") as f:
            info = gif_info(f.read())
        return "anim" if info and info.get("frames", 1) > 1 else "picture"
    if kind:
        return "picture"
    ext = os.path.splitext(path)[1].lower()
    if ext in TEST_AUDIO_EXTS:
        return "sound"
    if is_video_path(path):
        return "anim"
    raise Refused("--test %s: not a picture, a video or a sound this tool can read" % path)


def _test_png(src, out):
    """A still as the menu draws it: the file's own pixels when it is a PNG that fits the
    screen, else re-encoded and fitted DOWN (never enlarged)."""
    with open(src, "rb") as f:
        data = f.read()
    if is_png(data):
        d = png_size(data)
        if d and d[0] <= TEST_PNG_MAX[0] and d[1] <= TEST_PNG_MAX[1]:
            with open(out, "wb") as f:
                f.write(trim_png(data))
            return "as it is, %dx%d" % d
    try:
        from PIL import Image
    except ImportError:
        scale_png(src, out, TEST_PNG_MAX)
        return "fitted to %dx%d" % TEST_PNG_MAX
    im = Image.open(src)
    im.load()
    im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
    w, h = im.size
    if w > TEST_PNG_MAX[0] or h > TEST_PNG_MAX[1]:
        f = min(TEST_PNG_MAX[0] / float(w), TEST_PNG_MAX[1] / float(h))
        im = im.resize((max(1, int(round(w * f))), max(1, int(round(h * f)))), Image.LANCZOS)
    im.save(out, "PNG")
    return "%dx%d%s" % (im.size[0], im.size[1], "" if im.size == (w, h) else " (fitted down from %dx%d)" % (w, h))


def _prepare_test(k, path, out, work, log=say, want=None):
    """Test item k -> {"file": its name in *out*, "sound": a video's own WAV or None}:
    test<k>.png / .gif / .wav, or for a TEST CARD video (want='video') test<k>.padv and
    test<k>.wav beside it - converted only when the source or its kind changed since the
    last run (the sidecar)."""
    kind = test_kind(path)
    if want == "video":
        kind = "padv"
    if want == "clip":
        kind = "clip"
    ext = {"picture": ".png", "anim": ".gif", "sound": ".wav", "padv": ".padv",
           "clip": os.path.splitext(path)[1].lower()}[kind]
    name = "test%d%s" % (k, ext)
    target = os.path.join(out, name)
    snd = os.path.join(out, "test%d.wav" % k) if kind in ("padv", "clip") else None
    stamp = source_stamp(path)
    params = {"test": kind}
    if os.path.isfile(target) and cache_matches(read_sidecar(target), stamp, params):
        side = read_sidecar(target) or {}
        sound = side.get("params", {}).get("sound") if isinstance(side.get("params"), dict) else None
        if kind in ("padv", "clip"):
            sound = os.path.basename(snd) if os.path.isfile(snd) else None
        log("  test %d: %s (kept, %s unchanged)" % (k, name, os.path.basename(path)))
        return {"file": name, "sound": sound}
    for other in (".png", ".gif", ".wav", ".padv") + TEST_CLIP_EXTS:
        stale = os.path.join(out, "test%d%s" % (k, other))
        if other != ext and os.path.exists(stale) and not (snd and stale == snd):
            os.remove(stale)
            drop_sidecar(stale)
    sound = None
    if kind in ("padv", "clip"):
        if kind == "clip":
            # as it is: the machine's decoder reads the file the game would
            shutil.copyfile(path, target)
            how = "the clip as it is, %s" % fmt_bytes(os.path.getsize(target))
        else:
            how = _test_padv(path, target, work, log=log)
        if snd and os.path.exists(snd):
            os.remove(snd)
        try:
            if audio_stream_count(path):
                normalise_wav(path, snd, max_seconds=TEST_VIDEO_MAX_SECONDS)
                sound = os.path.basename(snd)
                how += ", its sound"
            else:
                how += ", no sound"
        except Exception as exc:                  # a sound that will not convert: the picture still plays
            how += ", its sound could not be read (%s)" % exc
    elif kind == "picture":
        how = _test_png(path, target)
    elif kind == "sound":
        normalise_wav(path, target, max_seconds=TEST_VIDEO_MAX_SECONDS)
        how = "sound"
    else:
        with open(path, "rb") as f:
            head = f.read()
        info = gif_info(head) if still_kind(path) == "GIF" else None
        if info and gif_fits(info) is None:
            shutil.copyfile(path, target)
            how = "as it is"
        else:
            plan = gif_native_plan((GIF_MAX_W, GIF_MAX_H),
                                   probe_fps(path, default=GIF_MAX_NATIVE_FPS,
                                             stream=video_stream(path) or 0))
            _info, used, _tries = gif_fit(path, target, plan, 0.0, work, log=log)
            how = "clip %dx%d" % (used.w, used.h)
    write_sidecar(target, stamp, params)
    log("  test %d: %s <- %s (%s)" % (k, name, os.path.basename(path), how))
    return {"file": name, "sound": sound}


# ---- the TEST CARD's videos (PAD-1279): .padv, codeselect video.h ---------------------------
def padv_info(path):
    """(width, height, fps, frames) of a .padv, its header and index checked; Refused if broken.
    Reads the header and the index only - a test video can be hundreds of MB."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        hd = f.read(32)
        if len(hd) != 32 or hd[:8] != PADV_MAGIC:
            raise Refused("%s is not a test video (.padv)" % os.path.basename(path))
        w, h, fps1000, n, _r1, _r2 = struct.unpack("<6I", hd[8:])
        if not (0 < w <= TEST_PNG_MAX[0] and 0 < h <= TEST_PNG_MAX[1]):
            raise Refused("%s: frames %dx%d, over the screen's %dx%d" % (os.path.basename(path), w, h,
                                                                         TEST_PNG_MAX[0], TEST_PNG_MAX[1]))
        if not (0 < n <= 216000) or not (1000 <= fps1000 <= 120000):
            raise Refused("%s: %d frames at %.3f fps" % (os.path.basename(path), n, fps1000 / 1000.0))
        idx = f.read(4 * (n + 1))
    if len(idx) != 4 * (n + 1):
        raise Refused("%s: the frame index is cut short" % os.path.basename(path))
    off = struct.unpack("<%dI" % (n + 1), idx)
    if off[0] < 32 + 4 * (n + 1) or off[-1] > size or any(b <= a for a, b in zip(off, off[1:])):
        raise Refused("%s: the frame index is broken" % os.path.basename(path))
    return w, h, fps1000 / 1000.0, n


def jpeg_frames(stream, chunk=1 << 20):
    """The JPEGs of an MJPEG byte stream (ffmpeg -f image2pipe), one bytes each.  A frame is
    walked by its segment lengths up to the scan, then to the EOI marker: inside the scan an
    0xFF is always followed by 0x00 or a restart marker, so FF D9 there is the end; before it
    a table's bytes could hold anything, which is why those are skipped by length."""
    buf = b""
    eof = False

    def need(n):
        nonlocal buf, eof
        while len(buf) < n and not eof:
            more = stream.read(chunk)
            if not more:
                eof = True
            buf += more
        return len(buf) >= n

    while True:
        if not need(2):
            if buf.strip(b"\x00"):
                raise Refused("the video's frames end in %d stray bytes" % len(buf))
            return
        if buf[:2] != b"\xff\xd8":
            raise Refused("the video's frames are not JPEG (%r)" % buf[:4])
        pos = 2
        while True:
            if not need(pos + 4):
                raise Refused("a JPEG frame is cut short")
            if buf[pos] != 0xFF:
                raise Refused("a JPEG frame has a broken header")
            marker = buf[pos + 1]
            if marker == 0xFF:
                pos += 1
                continue
            seglen = struct.unpack(">H", buf[pos + 2:pos + 4])[0]
            if marker == 0xDA:                    # the scan: on to the end marker
                pos += 2 + seglen
                break
            pos += 2 + seglen
        while True:
            at = buf.find(b"\xff\xd9", pos)
            if at >= 0:
                end = at + 2
                break
            pos = max(pos, len(buf) - 1)
            if eof or not need(len(buf) + 1):
                raise Refused("a JPEG frame has no end")
        yield buf[:end]
        buf = buf[end:]


def jpeg_size(data):
    """(width, height) from a JPEG's SOF segment, or None."""
    pos = 2
    while pos + 9 < len(data):
        if data[pos] != 0xFF:
            return None
        marker = data[pos + 1]
        seglen = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[pos + 5:pos + 9])
            return w, h
        pos += 2 + seglen
    return None


def audio_stream_count(path):
    """How many sound tracks a file has (ffprobe, else ffmpeg's banner); 0 if it cannot tell."""
    probe = find_ffmpeg("ffprobe")
    if probe:
        r = subprocess.run([probe, "-v", "error", "-select_streams", "a", "-show_entries",
                            "stream=index", "-of", "csv=p=0", path],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return len([x for x in r.stdout.split() if x.strip()])
    ff = find_ffmpeg()
    if not ff:
        return 0
    r = subprocess.run([ff, "-hide_banner", "-i", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True)
    return len(re.findall(r"Stream #\S+.*: Audio:", r.stderr))


def write_padv(frames, out, fps):
    """JPEG frames (an iterable of bytes, every one the same size) -> the .padv `out`.
    -> (width, height, frame count)."""
    tmp = out + ".frames"
    offs = []
    size = None
    try:
        with open(tmp, "wb") as f:
            for fr in frames:
                d = jpeg_size(fr)
                if d is None:
                    raise Refused("a video frame's JPEG header does not read")
                if size is None:
                    size = d
                elif d != size:
                    raise Refused("video frames change size (%dx%d, then %dx%d)" % (size + d))
                offs.append(f.tell())
                f.write(fr)
            end = f.tell()
        n = len(offs)
        if not n:
            raise Refused("the video gave no frames")
        if n > 216000:
            raise Refused("the video has %d frames, over 216000" % n)
        base = 32 + 4 * (n + 1)
        with open(out + ".part", "wb") as o:
            o.write(PADV_MAGIC + struct.pack("<6I", size[0], size[1], int(round(fps * 1000)), n, 0, 0))
            o.write(struct.pack("<%dI" % (n + 1), *([base + x for x in offs] + [base + end])))
            with open(tmp, "rb") as f:
                shutil.copyfileobj(f, o, 1 << 20)
        os.replace(out + ".part", out)
        return size[0], size[1], n
    finally:
        for q in (tmp, out + ".part"):
            if os.path.exists(q):
                os.remove(q)


def _test_padv(src, out, work, log=say):
    """A video as the TEST CARD plays it: every frame, fitted DOWN to the screen (never
    enlarged), at its own rate up to TEST_VIDEO_MAX_FPS, the first TEST_VIDEO_MAX_SECONDS,
    each frame a 4:4:4 JPEG (the colour is not halved) -> 'WxH, N frames at F fps'."""
    ff = find_ffmpeg()
    if not ff:
        raise Refused("a test video needs ffmpeg")
    fps = probe_fps(src, default=30, stream=video_stream(src) or 0) or 30
    fps = min(float(fps), float(TEST_VIDEO_MAX_FPS))
    vf = ("scale='min(%d,iw)':'min(%d,ih)':force_original_aspect_ratio=decrease:flags=lanczos,"
          "fps=%s,format=yuvj444p" % (TEST_PNG_MAX[0], TEST_PNG_MAX[1], ("%.6f" % fps).rstrip("0").rstrip(".")))
    cmd = [ff, "-v", "error", "-i", src, "-map", "0:v:%d" % 0, "-an", "-sn",
           "-t", "%d" % TEST_VIDEO_MAX_SECONDS, "-vf", vf, "-c:v", "mjpeg", "-q:v", str(PADV_QUALITY),
           "-f", "image2pipe", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        w, h, n = write_padv(jpeg_frames(p.stdout), out, fps)
    except Exception:
        p.kill()
        p.wait()
        raise
    err = p.stderr.read().decode("utf-8", "replace").strip()
    if p.wait() != 0:
        if os.path.exists(out):
            os.remove(out)
        raise Refused("the video does not convert: %s" % (err.splitlines()[-1] if err else "ffmpeg failed"))
    return "%dx%d, %d frames at %g fps, %s" % (w, h, n, fps, fmt_bytes(os.path.getsize(out)))


def _menu_wide_file(a, key, name):
    """``(path or None, own)`` for --backdrop / --soundtrack.  *own* is a copy read off a card:
    that says nothing about what made it, and naming it as the source would find another card's
    file there later."""
    path = (getattr(a, key, None) or "").strip()
    if path in ("", "none"):
        return None, False
    if not os.path.isfile(path):
        raise Refused("--%s %s: not a file" % (key, path))
    return path, os.path.basename(path) == name and \
        os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(path)), "media.json"))


def _aside(src, target, work):
    """*src*, or a copy of it in *work* when it is the very file about to be written."""
    if os.path.exists(target) and os.path.samefile(src, target):
        return shutil.copy(src, os.path.join(work, "own-" + os.path.basename(target)))
    return src


def _prepare_soundtrack(src, out, work, log=say):
    """soundtrack.wav: the whole song, so that its loop is the song's own; one over
    SOUNDTRACK_MAX_SECONDS is cut there and faded out."""
    target = os.path.join(out, SOUNDTRACK_FILE)
    song = _aside(src, target, work)
    whole = _duration_of(song)
    cut = bool(whole) and whole > SOUNDTRACK_MAX_SECONDS + 0.05
    normalise_wav(song, target, SOUNDTRACK_MAX_SECONDS, SOUNDTRACK_FADE_MS if cut else 0)
    log("  %s: %s (%s)" % (SOUNDTRACK_FILE, src, "the first %.4g s of %.4g s, faded out" % (SOUNDTRACK_MAX_SECONDS, whole)
                           if cut else "%.4g s" % whole if whole else "whole"))


def cmd_prepare(a):
    global TEST_PNG_MAX
    if getattr(a, "screen", None):
        # PAD-1586: a Spike 3 test card's screen is 1920x1080, not Spike 2's 1360x768 LCD
        TEST_PNG_MAX = parse_size(a.screen)
    images = [a.primary] + list(a.extra or [])
    n = len(images)
    out = check_output_dir(a.out)
    os.makedirs(out, exist_ok=True)
    # THE PANEL IS SIZED BY THE CARDS, NOT THE IMAGES.  A random card stands for
    # several images and the menu draws one panel for it, so a jukebox of forty
    # song sets is a TWO card menu - sizing its pictures for forty would hand
    # the selector a thumbnail to blow up.  --cards is how the caller says so;
    # without it every image has a card of its own, which is the old rule.
    ncards = int(getattr(a, "cards", 0) or 0) or n
    size = parse_size(a.size) if a.size else panel_size_for(ncards)
    backdrop, own_backdrop = _menu_wide_file(a, "backdrop", BACKDROP_FILE)
    soundtrack, own_soundtrack = _menu_wide_file(a, "soundtrack", SOUNDTRACK_FILE)
    tile, tile_gif = full_still_size(ncards), full_gif_size(ncards)
    fill = set(getattr(a, "fill", None) or [])
    group_fill = set(getattr(a, "group_fill", None) or [])
    for i in sorted(fill):
        if not 0 <= i < n:
            raise Refused("--fill %d: there are %d images" % (i, n))
    arts = [parse_art_spec(s) for s in parse_index_spec(a.art, n, "auto")]
    anims = [parse_anim_spec(s, a.start, a.seconds, a.fps) for s in parse_index_spec(a.anim, n, "none")]
    musics = parse_index_spec(a.music, n, "none")
    # --sound-confirm's bare value is the menu-wide fallback; 'N=' entries are per image
    confirm_wide, confirm_each = parse_sound_specs(a.sound_confirm, n, "auto")
    group_members = parse_group_members(getattr(a, "group_members", None))
    keep = parse_keep_specs(getattr(a, "keep_sound", None), n, group_members)
    for i, spec in enumerate(confirm_each):
        if spec is not None and "confirm:%d" % i not in keep:
            parse_sound_spec(spec, CONFIRM_IDX)          # refuse a bad one before any work
    group_art = parse_group_specs(getattr(a, "group_art", None), "group-art")
    group_anim = parse_group_specs(getattr(a, "group_anim", None), "group-anim")
    group_music = parse_group_specs(getattr(a, "group_music", None), "group-music")
    group_confirm = parse_group_specs(getattr(a, "group_confirm", None), "group-confirm")
    for g in sorted(set(group_art) | set(group_anim) | set(group_music)
                    | set(group_confirm)):
        if g not in group_members:
            raise Refused("--group-art/--group-anim %d: no --group-members %d=... to draw from" % (g, g))
    logo_files = {}
    for spec in getattr(a, "logo", None) or []:
        idx, sep, path = str(spec).partition("=")
        if not sep or not idx.strip().isdigit() or not 0 <= int(idx) < n:
            raise Refused("--logo %r: expected N=PICTURE, where N is one of the %d images" % (spec, n))
        if not os.path.isfile(path):
            raise Refused("--logo %s: %s is not a file" % (idx, path))
        logo_files[int(idx)] = path
    tests_in = [parse_test_spec(t) for t in (getattr(a, "test", None) or [])]
    if len(tests_in) > TEST_MAX:
        raise Refused("--test: %d test pictures; the menu takes at most %d" % (len(tests_in), TEST_MAX))
    # THE LAYERED TEST (Simon, 2026-11-23): K=PATH puts a scene overlay (.pado, made by
    # pinball_decryptor.plugins.stern.layered_test) over test K's video
    overlays = {}
    for spec in getattr(a, "test_overlay", None) or []:
        idx, sep, path = str(spec).partition("=")
        if not sep or not idx.strip().isdigit() or not 0 <= int(idx) < len(tests_in):
            raise Refused("--test-overlay %r: expected K=PATH, K one of the %d --test items" % (spec, len(tests_in)))
        if tests_in[int(idx)][2] not in ("video", "clip"):
            raise Refused("--test-overlay %s: test %s is not a TEST CARD video (video: or clip:)" % (spec, idx))
        with open(path, "rb") as f:
            if f.read(8) != b"PADOVL01":
                raise Refused("--test-overlay %s: not a scene overlay (.pado)" % path)
        overlays[int(idx)] = path
    visual_only = bool(getattr(a, "visual_only", False))
    say("prepare: %d image%s, panel %dx%d, out %s%s"
        % (n, "" if n == 1 else "s", size[0], size[1], out, " (visual only)" if visual_only else ""))
    work = tempfile.mkdtemp(prefix="selectmedia_prep_", dir=a.work)
    sources = {}
    cards = {}
    rows = []
    specs = []

    def card(path):
        if path not in cards:
            ci = open_card(path)
            part = games_part(ci)
            cards[path] = (ci, part, title_dir(ci, part))
        return cards[path]

    groups_out = {}
    try:
        for g in sorted(group_members):
            groups_out[g] = _prepare_group(
                g, group_members[g], group_art.get(g), group_anim.get(g),
                images, tile if g in group_fill else size, out, work, card, logo_files=logo_files,
                anim_size=tile_gif if g in group_fill else None,
                music=(None if visual_only or "gmusic:%d" % g in keep
                       else group_music.get(g)),
                confirm=(None if visual_only or "gconfirm:%d" % g in keep
                         else group_confirm.get(g)),
                sources=sources)
            for what in () if visual_only else ("music", "confirm"):
                src = keep.get("g%s:%d" % (what, g))
                if src:
                    groups_out[g][what] = _keep_sound(src, "g%s%d.wav" % (what, g), out)
        if backdrop:
            bsize = parse_size(a.backdrop_size) if getattr(a, "backdrop_size", None) else BACKDROP_SIZE
            bout = os.path.join(out, BACKDROP_FILE)
            fill_png(_aside(backdrop, bout, work), bout, bsize, whole_logo=False)
            say("  background: %s -> %s %dx%d, %s" % (os.path.basename(backdrop), BACKDROP_FILE, bsize[0], bsize[1],
                                                      fmt_bytes(os.path.getsize(bout))))
        if soundtrack and not visual_only:
            _prepare_soundtrack(soundtrack, out, work)
        for i, img in enumerate(images):
            full = i in fill
            art = _prepare_art(i, img, arts[i], tile if full else size, out, work, card, full=full)
            anim = _prepare_anim(i, img, anims[i], tile_gif if full else size, out, work, card=card, full=full)
            if "music:%d" % i in keep:
                music = _keep_sound(keep["music:%d" % i], "music%d.wav" % i, out)
                musics[i] = _kept_source(musics[i])
            else:
                music = _prepare_music(i, musics[i], out)
            rows.append([art, anim, music, None])
            specs.append((arts[i]["spec"], anims[i]["spec"],
                          _kept_source(confirm_each[i]) if "confirm:%d" % i in keep
                          else confirm_each[i], musics[i]))
        if visual_only:
            move = confirm = None
            say("  sounds: skipped (--visual-only)")
        else:
            if "move" in keep:
                move = _keep_sound(keep["move"], "move.wav", out)
            else:
                move = _sound_default(a.sound_move, sources, a.primary, MOVE_IDX, MOVE_MAX_SECONDS, 0,
                                      "click", os.path.join(out, "move.wav"), say,
                                      MOVE_FILE_MAX_SECONDS, MOVE_FILE_FADE_MS)
            if "confirm" in keep:
                confirm = _keep_sound(keep["confirm"], "confirm.wav", out)
            else:
                confirm = _sound_default(confirm_wide, sources, a.primary, CONFIRM_IDX, CONFIRM_SECONDS,
                                         CONFIRM_FADE_MS, "chime", os.path.join(out, "confirm.wav"), say)
            for i, img in enumerate(images):
                if "confirm:%d" % i in keep:
                    rows[i][3] = _keep_sound(keep["confirm:%d" % i], "confirm%d.wav" % i, out)
                else:
                    rows[i][3] = _prepare_confirm(i, img, confirm_each[i], out, sources, say)
        # THE TEST PICTURES (PAD-1279): a visual-only run (the GUI's preview) has no use
        # for them - the menu's own picture never shows them
        tests_out = []
        if not visual_only:
            for k, (path, label, kind) in enumerate(tests_in):
                got = _prepare_test(k, path, out, work, want=kind)
                ent = {"file": got["file"], "label": label, "source": path}
                if kind:
                    ent["kind"] = "video" if kind == "clip" else kind
                if got.get("sound"):
                    ent["sound"] = got["sound"]
                pado = os.path.join(out, os.path.splitext(got["file"])[0] + ".pado")
                if k in overlays:
                    shutil.copyfile(overlays[k], pado)
                    ent["overlay"] = os.path.basename(pado)
                    # Simon (2026-11-26): "Layered tests have their own area rather than being grouped into videos"
                    ent["kind"] = "layered"
                    say("  test %d: a scene over it, %s" % (k, fmt_bytes(os.path.getsize(pado))))
                elif os.path.exists(pado):
                    os.remove(pado)
                tests_out.append(ent)
    finally:
        for s in sources.values():
            s.close()
        shutil.rmtree(work, ignore_errors=True)
    # ONE PEAK FOR EVERY SOUND (--peak-dbfs; mkjjpmulti.py passes it for a JJP machine,
    # item 120): the move and confirm sounds, each image's own confirm and music, and a
    # random card's - whatever this run wrote or kept.  A cached file was levelled when
    # it was written and reads as already at the mark.  A sound kept off the loaded card
    # stays as the card had it.
    if getattr(a, "peak_dbfs", None) is not None:
        names = [move, confirm, SOUNDTRACK_FILE if soundtrack else None] + [r[2] for r in rows] + [r[3] for r in rows]
        for g in sorted(groups_out):
            names += [groups_out[g].get("music"), groups_out[g].get("confirm")]
        kept = set(k.replace(":", "") + ".wav" for k in keep)
        for nm in sorted(set(x for x in names if x and x not in kept)):
            say("  " + level_wav(os.path.join(out, nm), a.peak_dbfs))
    # The two menu sounds' own sources, so a set whose sound was CHANGED (the
    # file is still there, from a different source) reads as stale.  None on a
    # --visual-only run, which renders no menu sound at all.
    man_groups = [{"members": group_members[g],
                   "art": groups_out[g].get("art"),
                   "anim": groups_out[g].get("anim"),
                   "music": groups_out[g].get("music"),
                   "confirm": groups_out[g].get("confirm"),
                   "art_source": group_art.get(g),
                   "anim_source": group_anim.get(g),
                   "music_source": (None if visual_only else
                                    _kept_source(group_music.get(g)) if "gmusic:%d" % g in keep
                                    else group_music.get(g)),
                   "confirm_source": (None if visual_only else
                                      _kept_source(group_confirm.get(g)) if "gconfirm:%d" % g in keep
                                      else group_confirm.get(g))}
                  for g in sorted(group_members)]
    m = build_manifest(rows, move, confirm, a.volume, sources=specs,
                       sound_move_source=(None if visual_only else _kept_source(a.sound_move)
                                          if "move" in keep else a.sound_move),
                       sound_confirm_source=(None if visual_only else _kept_source(confirm_wide)
                                             if "confirm" in keep else confirm_wide),
                       groups=man_groups, backdrop=BACKDROP_FILE if backdrop else None,
                       backdrop_source=None if own_backdrop else backdrop,
                       soundtrack=SOUNDTRACK_FILE if soundtrack and not visual_only else None,
                       soundtrack_source=None if own_soundtrack else soundtrack)
    if tests_out:
        m["tests"] = tests_out
    with open(os.path.join(out, "media.json"), "w", encoding="utf-8") as f:
        json.dump(m, f, indent=2)
        f.write("\n")
    # stale files from an earlier run of a bigger set would ride along in the budget
    sweep_stale(out, m, visual_only)
    say("media.json: " + json.dumps(m))
    check_media_dir(out)
    return 0


# ============================================================================ CLI
def _add_work(s):
    s.add_argument("--work", default=os.environ.get("SELECTMEDIA_WORK") or None,
                   help="scratch directory for temporaries (default: the system temp dir)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="selectmedia.py",
                                 description="media preparation for the Spike 2 boot selector (item 90)")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True

    s = sub.add_parser("logo", help="the title's logo off a card, scaled to the panel")
    s.add_argument("card")
    s.add_argument("out")
    s.add_argument("--size", default="512x288")
    s.set_defaults(fn=cmd_logo)

    s = sub.add_parser("anim", help="an animated GIF from a video or '<card.raw>:attract'")
    s.add_argument("source")
    s.add_argument("out")
    s.add_argument("--size", default=None, help="WxH (default 512x288, the contract's cap)")
    s.add_argument("--seconds", type=float, default=GIF_MAX_SECONDS,
                   help="the loop's length (default and cap %g s)" % GIF_MAX_SECONDS)
    s.add_argument("--fps", type=int, default=None,
                   help="pin a rate; default = the source's own, up to %d" % GIF_MAX_NATIVE_FPS)
    s.add_argument("--start", type=float, default=0.0, help="seconds into the source")
    _add_work(s)
    s.set_defaults(fn=cmd_anim)

    s = sub.add_parser("sound", help="one sound decoded off a card (needs its params cache)")
    s.add_argument("card")
    s.add_argument("idx", type=int)
    s.add_argument("out")
    s.add_argument("--max-seconds", type=float, default=2.0)
    s.add_argument("--fade-ms", type=int, default=200)
    s.add_argument("--params-cache", default=None,
                   help="an extra directory to look for <fp>.r2.pkl in (e.g. the Windows %%TEMP%% copy from WSL)")
    _add_work(s)
    s.set_defaults(fn=cmd_sound)

    s = sub.add_parser("synth", help="the built-in click / chime")
    s.add_argument("kind", choices=("click", "chime"))
    s.add_argument("out")
    s.set_defaults(fn=cmd_synth)

    s = sub.add_parser("wav", help="any audio -> pcm_s16le 44100 Hz stereo")
    s.add_argument("src")
    s.add_argument("out")
    s.add_argument("--max-seconds", type=float, default=None)
    s.add_argument("--fade-ms", type=int, default=0)
    s.set_defaults(fn=cmd_wav)

    s = sub.add_parser("prepare", help="the whole media set + media.json")
    s.add_argument("--primary", required=True)
    s.add_argument("--extra", action="append", default=[])
    s.add_argument("--out", required=True)
    s.add_argument("--art", action="append", default=[], metavar="N=PATH|VIDEO@T|auto|none",
                   help="still art per image; VIDEO@T = the frame T seconds into an mp4/mov/mkv/avi/webm/flv")
    s.add_argument("--anim", action="append", default=[], metavar="N=PATH|auto|none[@START[:SECONDS[:FPS]]]",
                   help="animation per image; '@START[:SECONDS[:FPS]]' overrides --start/--seconds/--fps for it")
    s.add_argument("--music", action="append", default=[],
                   metavar="N=PATH[@SECONDS]|none",
                   help="a music bed for image N, cut to SECONDS (default %g) "
                        "and faded out - the selector loops it, and the whole "
                        "media set must fit the budget"
                        % MUSIC_MAX_SECONDS)
    s.add_argument("--test", action="append", default=[], metavar="[KIND:]PATH[|LABEL]",
                   help="a test picture, video or sound for the menu's Settings > Test "
                        "pictures (PAD-1279), in order, up to %d; a picture is kept pixel "
                        "for pixel (only fitted down to the screen), a video becomes a "
                        "menu-sized clip.  KIND (image, video, scene, sound) puts it in that "
                        "list of a TEST CARD: a video then plays whole, in full colour "
                        "(a .padv, up to %d s)" % (TEST_MAX, TEST_VIDEO_MAX_SECONDS))
    s.add_argument("--test-overlay", action="append", default=[], metavar="K=PATH",
                   help="a scene overlay (.pado: python -m pinball_decryptor.plugins.stern."
                        "layered_test) over --test item K's video, 0-based: the layered test")
    s.add_argument("--sound-move", default="auto", metavar="PATH|auto|synth|none")
    s.add_argument("--sound-confirm", action="append", default=[],
                   metavar="PATH|auto|synth|none | N=PATH|auto|synth|none",
                   help="the menu-wide confirm sound (a bare value, the default 'auto'); "
                        "'N=...' gives image N its own confirm<N>.wav ('auto' = that image's "
                        "own card, 'none' = it falls back to the menu-wide one)")
    s.add_argument("--keep-sound", action="append", default=[], metavar="SLOT=WAV",
                   help="take this finished WAV for SLOT exactly as it is, whatever that slot's own "
                        "option says (that is only recorded): move, confirm, music:N, confirm:N, "
                        "gmusic:G or gconfirm:G")
    s.add_argument("--cards", type=int, default=0, metavar="N",
                   help="how many CARDS the menu draws (default: one per image) - a random "
                        "card stands for several images, and the pictures are sized for the "
                        "panel the menu actually draws")
    s.add_argument("--group-members", action="append", default=[], metavar="G=A,B,C",
                   help="which IMAGES random card G rolls between - its picture is drawn from "
                        "their logos (repeatable, one per group)")
    s.add_argument("--group-art", action="append", default=[], metavar="G=STYLE|PATH|none",
                   help="random card G's still: a style (%s), a picture file, or none"
                        % "/".join(sorted(GROUP_ART_STYLES)))
    s.add_argument("--group-anim", action="append", default=[], metavar="G=STYLE|none",
                   help="random card G's animation: %s, or none"
                        % " / ".join(sorted(GROUP_ANIM_STYLES)))
    s.add_argument("--group-music", action="append", default=[], metavar="G=WAV|none",
                   help="random card G's own music bed - a card is a card, and its bed is "
                        "not its first member's")
    s.add_argument("--group-confirm", action="append", default=[], metavar="G=SPEC|none",
                   help="random card G's own confirm sound: auto (off its first member's "
                        "card), auto@IDX, synth, a WAV, or none for the menu's")
    s.add_argument("--fill", action="append", type=int, default=[], metavar="N",
                   help="image N's picture and animation cover its whole tile, the name drawn over "
                        "them (repeatable); a logo with see-through edges is kept whole")
    s.add_argument("--group-fill", action="append", type=int, default=[], metavar="G",
                   help="the same for random card G")
    s.add_argument("--backdrop", default=None, metavar="PATH|none",
                   help="a picture (or a video's first frame) behind the whole menu, cropped to "
                        "cover the screen")
    s.add_argument("--soundtrack", default=None, metavar="PATH|none",
                   help="one song looped under the whole menu, whole (over %g s it is cut); a card "
                        "with its own music plays that instead" % SOUNDTRACK_MAX_SECONDS)
    s.add_argument("--backdrop-size", default=None, metavar="WxH",
                   help="the size it is made at (default %dx%d)" % BACKDROP_SIZE)
    s.add_argument("--logo", action="append", default=[], metavar="N=PICTURE",
                   help="image N's logo for a random card's styles, instead of reading it off "
                        "the card - for an image that is not a Stern card (a BOF .fun)")
    s.add_argument("--visual-only", action="store_true",
                   help="art/anim (+music) only: no move/confirm sounds, none pulled off a card (the GUI preview)")
    s.add_argument("--volume", type=int, default=DEFAULT_VOLUME)
    s.add_argument("--peak-dbfs", type=float, default=None, metavar="DB",
                   help="scale every sound and music bed this run writes so its peak sits at DB "
                        "dBFS (e.g. -12; default: leave levels as the sources have them)")
    s.add_argument("--size", default=None, help="panel WxH (default by image count)")
    s.add_argument("--screen", default=None,
                   help="the machine's screen WxH the test pictures and clips are fitted to "
                        "(default 1360x768, Spike 2's LCD; a Spike 3 machine's is 1920x1080)")
    s.add_argument("--seconds", type=float, default=GIF_MAX_SECONDS,
                   help="animation length (default and cap %g s)" % GIF_MAX_SECONDS)
    s.add_argument("--fps", type=int, default=GIF_MAX_NATIVE_FPS,
                   help="the rate when a source's own cannot be read (an --anim ':FPS' pins one)")
    s.add_argument("--start", type=float, default=0.0, help="seconds into the animation source")
    _add_work(s)
    s.set_defaults(fn=cmd_prepare)

    s = sub.add_parser("check", help="validate a media directory")
    s.add_argument("dir")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("info", help="describe media files")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_info)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except Refused as e:
        say("refused: %s" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
