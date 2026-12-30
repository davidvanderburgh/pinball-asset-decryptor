"""Hidden personal data in the pictures, videos and sounds brought into PAD.

Simon (2026-12-04): "in Pad, every single image brought in - needs to be checked if it has personal EXIF data and if it
does, remove it", and "It is important that the authors file locations, name, personal info is NOT included". A photo
can carry the place it was taken (GPS), the camera and its serial number, the owner's or author's name and comments; a
video or a sound can carry an artist, a title, a comment, the date and a location. None of it is needed to show or play
the file, and a card PAD writes is shared with other people.

:func:`found` says what a file carries; :func:`clean_copy` writes a copy without it and :func:`clean_in_place` cleans
PAD's own copy. The user's own files are never changed: PAD cleans its copies and what it writes to a card.

What is kept, because it changes how the file looks or plays:

- a picture's orientation (a phone photo taken sideways still stands the right way up) and its colour profile (ICC);
- a video's or sound's streams, untouched: only the container's tags go (ffmpeg ``-c copy``, no re-encoding).

Pictures are cleaned by dropping the metadata parts of the file itself (JPEG segments, PNG / WebP chunks, GIF
extension blocks), so the picture data is not decoded or re-saved; every cleaned picture is decoded again and compared
with the original pixel for pixel, and a file that does not match (or cannot be read) is left as it was and reported.
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

PICTURE_EXTS = frozenset({".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".tga",
                          ".dds", ".heic", ".heif"})
MEDIA_EXTS = frozenset({".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".wmv", ".mpg", ".mpeg", ".ts", ".m2ts",
                        ".ogv", ".flv", ".3gp", ".wav", ".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac",
                        ".wma", ".aif", ".aiff", ".aifc", ".caf", ".ac3"})

_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

# EXIF tags, by what they say about the person (the TIFF / EXIF tag numbers)
_EXIF_KINDS = {
    "GPS location": (0x8825,),                                   # GPSInfo
    "camera": (0x010F, 0x0110, 0xA431, 0xA435, 0xA434, 0xA433),  # Make, Model, body / lens serials, lens model / make
    "owner or author": (0x013B, 0x8298, 0xA430, 0x9C9D),         # Artist, Copyright, CameraOwnerName, XPAuthor
    "comments": (0x010E, 0x9286, 0x9C9C, 0x9C9F, 0x9C9E),        # ImageDescription, UserComment, XPComment/Subject/Keywords
    "dates": (0x0132, 0x9003, 0x9004),                           # DateTime, DateTimeOriginal, DateTimeDigitized
    "software": (0x0131,),                                       # Software
}
ORIENTATION = 0x0112

# container tags a video / sound may keep: technical, not about anyone (ffprobe's names)
_MEDIA_TECHNICAL = frozenset({"major_brand", "minor_version", "compatible_brands", "language", "handler_name",
                              "vendor_id", "duration", "encoder", "rotate", "timecode", "alpha_mode"})
_DEFAULT_HANDLERS = frozenset({"VideoHandler", "SoundHandler", "SubtitleHandler", "DataHandler", ""})


def kind_of(path):
    """``"picture"``, ``"media"`` or ``""`` (a file PAD does not check), by its extension."""
    ext = os.path.splitext(path)[1].lower()
    return "picture" if ext in PICTURE_EXTS else "media" if ext in MEDIA_EXTS else ""


# ---------------------------------------------------------------- what a file carries

def found(path):
    """What hidden personal data *path* carries, as short words for a log line ("GPS location", "camera", ...); an
    empty list when it carries none or is not a picture, video or sound."""
    return _look(path)[0]


def _look(path):
    """``(:func:`found`'s words, whether the file could be read)``: no words for one that could not says nothing."""
    k = kind_of(path)
    try:
        if k == "picture":
            return _picture_found(path), True
        if k == "media":
            tags = _media_tags(path)
            return ([], False) if tags is None else (_media_found(path, tags), True)
    except Exception:                                   # noqa: BLE001 - unreadable: nothing found
        return [], False
    return [], True


def _picture_found(path):
    from PIL import Image
    out = []
    with Image.open(path) as im:
        try:
            exif = im.getexif()
        except Exception:                               # noqa: BLE001 - a broken EXIF block
            exif = {}
        tags = set(exif.keys()) if exif else set()
        try:
            tags |= set(exif.get_ifd(0x8769).keys()) if exif else set()   # the EXIF sub-IFD (dates, serials, comments)
        except Exception:                               # noqa: BLE001
            pass
        for word, nums in _EXIF_KINDS.items():
            if tags & set(nums):
                out.append(word)
        info = {str(k).lower(): v for k, v in (im.info or {}).items()}
        if any(k in info for k in ("xmp", "xml:com.adobe.xmp")):
            out.append("XMP data")
        if any(k in info for k in ("comment", "description", "author", "title", "copyright", "creation time",
                                   "software", "disclaimer", "source", "warning")):
            out.append("text notes")
        if "iptc" in info or "photoshop" in info:
            out.append("IPTC data")
    raw = _head(path)
    if b"Exif\x00\x00" in raw and not out and tags - {ORIENTATION}:
        out.append("other EXIF data")
    return list(dict.fromkeys(out))


def _head(path, n=1 << 20):
    with open(path, "rb") as f:
        return f.read(n)


def _media_found(path, tags=None):
    tags = _media_tags(path) if tags is None else tags
    if tags is None:
        return []
    personal = [k for k, v in tags if _personal_tag(k, v)]
    if not personal:
        return []
    words = []
    low = [k.lower() for k in personal]
    if any("location" in k or "gps" in k or "xyz" in k for k in low):
        words.append("GPS location")
    if any(k in ("artist", "album_artist", "author", "composer", "copyright", "performer", "publisher", "encoded_by")
           for k in low):
        words.append("owner or author")
    if any(k in ("make", "model") or "com.apple.quicktime.make" in k or "com.apple.quicktime.model" in k
           or "com.android" in k for k in low):
        words.append("camera")
    if any(k in ("comment", "description", "synopsis", "title", "album", "lyrics", "keywords") for k in low):
        words.append("comments")
    if any("date" in k or "creation_time" in k or k == "year" for k in low):
        words.append("dates")
    return words or ["tags"]


def _personal_tag(key, value):
    k = key.lower()
    if k in _MEDIA_TECHNICAL:
        if k == "handler_name":
            return str(value).strip() not in _DEFAULT_HANDLERS
        if k == "encoder":
            return not re.match(r"^(Lav[cf]|libx26[45]|x26[45]|libvorbis|libopus|libmp3lame|LAME)", str(value))
        return False
    return True


def _media_tags(path):
    """Every container and stream tag of *path* as ``[(key, value)]``, or None when ffprobe cannot read it."""
    from . import audio
    probe = audio.find_ffprobe()
    if not probe:
        return None
    try:
        r = subprocess.run([probe, "-v", "error", "-show_entries", "format_tags:stream_tags:chapter_tags",
                            "-of", "default=nw=1", path], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60, creationflags=_FLAGS)
    except Exception:                                   # noqa: BLE001
        return None
    if r.returncode != 0:
        return None
    out = []
    for line in r.stdout.splitlines():
        if line.startswith("TAG:") and "=" in line:
            k, v = line[4:].split("=", 1)
            out.append((k, v))
    return out


def streams_hash(path):
    """A hash of the pictures and sound in the clip *path*, whatever tags it carries; "" when it cannot be read."""
    from . import audio
    ffmpeg = audio.find_ffmpeg()
    if not ffmpeg:
        return ""
    try:
        r = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-i", path, "-map", "0:v?", "-map", "0:a?", "-c", "copy",
                            "-f", "streamhash", "-hash", "md5", "-"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300, creationflags=_FLAGS)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


# ---------------------------------------------------------------- cleaning

class Result:
    """What :func:`clean_copy` did: *removed* (words, empty when the file carried nothing), *problem* (why a file
    that carries data could not be cleaned: it was copied as it is), *sure* (False: it could not be read, so whether
    it carries any is not known)."""

    def __init__(self, removed=(), problem="", sure=True):
        self.removed = list(removed)
        self.sure = sure
        self.problem = problem

    def __bool__(self):
        return bool(self.removed)

    def line(self, name):
        """The log line for file *name*, or ""."""
        if self.problem:
            return "Could not remove hidden data from %s (%s): %s." % (name, ", ".join(self.removed) or "unknown",
                                                                      self.problem)
        if self.removed:
            return "Removed hidden data from %s: %s." % (name, ", ".join(self.removed))
        return ""


def clean_copy(src, dst):
    """Copy *src* to *dst* without its hidden personal data. *dst* may be a folder (the file keeps its name). The
    original is never changed. Returns a :class:`Result`."""
    if os.path.isdir(dst):
        dst = os.path.join(dst, os.path.basename(src))
    words, sure = _look(src)
    if not words:
        if os.path.abspath(src) != os.path.abspath(dst):
            shutil.copyfile(src, dst)
        return Result(sure=sure)
    k = kind_of(src)
    fd, tmp = tempfile.mkstemp(suffix=os.path.splitext(src)[1], dir=os.path.dirname(os.path.abspath(dst)) or None)
    os.close(fd)
    try:
        why = _clean_picture(src, tmp) if k == "picture" else _clean_media(src, tmp)
        if not why and found(tmp):
            why = "some of it is still there after cleaning"
        if why:
            os.remove(tmp)
            if os.path.abspath(src) != os.path.abspath(dst):
                shutil.copyfile(src, dst)
            return Result(words, why)
        os.replace(tmp, dst)
        return Result(words)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def clean_in_place(path):
    """Clean PAD's own copy *path* (never a user's file). Returns a :class:`Result`."""
    return clean_copy(path, path)


# -- pictures

def _clean_picture(src, dst):
    """Write *src* without its metadata to *dst*; returns "" or why it could not."""
    with open(src, "rb") as f:
        data = f.read()
    try:
        if data[:2] == b"\xff\xd8":
            out = _jpeg(data)
        elif data[:8] == b"\x89PNG\r\n\x1a\n":
            out = _png(data)
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            out = _gif(data)
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            out = _webp(data)
        else:
            return _resave(src, dst)
    except Exception as e:                              # noqa: BLE001 - a file not laid out as its format says
        return "the file is not laid out as expected (%s)" % e
    with open(dst, "wb") as f:
        f.write(out)
    return _same_pixels(src, dst)


def _orientation(data):
    """The EXIF orientation of picture bytes *data* (1 = as stored)."""
    try:
        import io
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            return int(im.getexif().get(ORIENTATION, 1) or 1)
    except Exception:                                   # noqa: BLE001
        return 1


def _orientation_exif(o, tiff_only=False):
    """A minimal EXIF block holding only the orientation *o* (big-endian TIFF), with the JPEG "Exif\\0\\0" lead
    unless *tiff_only* (PNG's eXIf chunk)."""
    tiff = b"MM\x00\x2a" + struct.pack(">I", 8) + struct.pack(">H", 1) + struct.pack(">HHIHH", ORIENTATION, 3, 1, o, 0)
    tiff += struct.pack(">I", 0)
    return tiff if tiff_only else b"Exif\x00\x00" + tiff


def _jpeg(data):
    o = _orientation(data)
    out = bytearray(b"\xff\xd8")
    i = 2
    put_exif = o != 1
    while i < len(data):
        if data[i] != 0xFF:
            raise ValueError("JPEG segment marker missing at %d" % i)
        marker = data[i + 1]
        if marker == 0xFF:                              # fill byte
            i += 1
            continue
        if marker in (0xD9,):                           # end of image
            out += data[i:i + 2]
            i += 2
            break
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:    # no length
            out += data[i:i + 2]
            i += 2
            continue
        seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
        seg = data[i:i + 2 + seg_len]
        body = data[i + 4:i + 2 + seg_len]
        if marker == 0xDA:                              # start of scan: the picture data to the end, as it is
            if put_exif:
                out += b"\xff\xe1" + struct.pack(">H", len(_orientation_exif(o)) + 2) + _orientation_exif(o)
                put_exif = False
            out += data[i:]
            return bytes(out)
        keep = True
        if marker == 0xE1:                              # APP1: EXIF or XMP
            keep = False
        elif marker == 0xE2:                            # APP2: keep the colour profile only (MPF / FlashPix go)
            keep = body.startswith(b"ICC_PROFILE\x00")
        elif marker == 0xED or marker == 0xFE:          # APP13 (IPTC / Photoshop), COM (comment)
            keep = False
        elif 0xE3 <= marker <= 0xEF and marker != 0xEE:  # other app segments; APP14 (Adobe colour transform) stays
            keep = False
        if marker in (0xE0,) and put_exif:              # after JFIF
            out += seg
            out += b"\xff\xe1" + struct.pack(">H", len(_orientation_exif(o)) + 2) + _orientation_exif(o)
            put_exif = False
        elif keep:
            out += seg
        i += 2 + seg_len
    return bytes(out)


_PNG_DROP = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"}


def _png(data):
    import zlib
    o = _orientation(data)
    out = bytearray(data[:8])
    i = 8
    put = o != 1
    while i < len(data):
        n = struct.unpack(">I", data[i:i + 4])[0]
        typ = data[i + 4:i + 8]
        chunk = data[i:i + 12 + n]
        if typ == b"IDAT" and put:
            body = _orientation_exif(o, tiff_only=True)
            out += struct.pack(">I", len(body)) + b"eXIf" + body + struct.pack(">I", zlib.crc32(b"eXIf" + body))
            put = False
        if typ not in _PNG_DROP:
            out += chunk
        i += 12 + n
        if typ == b"IEND":
            break
    return bytes(out)


def _gif(data):
    out = bytearray(data[:13])
    flags = data[10]
    i = 13
    if flags & 0x80:                                    # global colour table
        size = 3 * (2 ** ((flags & 7) + 1))
        out += data[i:i + size]
        i += size

    def sub_blocks(j):
        while True:
            n = data[j]
            j += 1 + n
            if n == 0:
                return j

    while i < len(data):
        b = data[i]
        if b == 0x3B:                                   # trailer
            out += data[i:i + 1]
            break
        if b == 0x21:                                   # extension
            label = data[i + 1]
            end = sub_blocks(i + 2)
            keep = True
            if label == 0xFE:                           # comment
                keep = False
            elif label == 0xFF:                         # application: only the loop counts stay
                ident = data[i + 3:i + 14]
                keep = ident in (b"NETSCAPE2.0", b"ANIMEXTS1.0")
            if keep:
                out += data[i:end]
            i = end
            continue
        if b == 0x2C:                                   # image descriptor
            pf = data[i + 9]
            j = i + 10
            if pf & 0x80:
                j += 3 * (2 ** ((pf & 7) + 1))
            j += 1                                      # LZW minimum code size
            end = sub_blocks(j)
            out += data[i:end]
            i = end
            continue
        raise ValueError("GIF block 0x%02x at %d" % (b, i))
    return bytes(out)


def _webp(data):
    out = bytearray()
    i = 12
    while i + 8 <= len(data):
        typ = data[i:i + 4]
        n = struct.unpack("<I", data[i + 4:i + 8])[0]
        chunk = bytearray(data[i:i + 8 + n + (n & 1)])
        if typ == b"VP8X":
            chunk[8] &= ~(0x08 | 0x04) & 0xFF          # no EXIF, no XMP
        if typ not in (b"EXIF", b"XMP "):
            out += chunk
        i += 8 + n + (n & 1)
    return b"RIFF" + struct.pack("<I", 4 + len(out)) + b"WEBP" + bytes(out)


def _resave(src, dst):
    """Formats without a part-by-part cleaner (TIFF, BMP, TGA, ...): saved again with no metadata, lossless formats
    only; returns "" or why not."""
    from PIL import Image
    ext = os.path.splitext(src)[1].lower()
    if ext in (".heic", ".heif"):
        return "this picture format can't be cleaned without converting it"
    with Image.open(src) as im:
        im.load()
        fmt = im.format
        kw = {}
        icc = im.info.get("icc_profile")
        if icc:
            kw["icc_profile"] = icc
        if fmt == "TIFF":
            kw["compression"] = im.info.get("compression", "tiff_lzw") or "tiff_lzw"
        clean = im.copy()
        clean.info = {}
        clean.save(dst, format=fmt, **kw)
    return _same_pixels(src, dst)


def _same_pixels(a, b):
    """"" when pictures *a* and *b* decode to the same pixels, else why not."""
    from PIL import Image
    try:
        with Image.open(a) as x, Image.open(b) as y:
            n = getattr(x, "n_frames", 1) or 1
            if (getattr(y, "n_frames", 1) or 1) != n or x.size != y.size:
                return "the cleaned picture would not match the original"
            for f in range(n):
                x.seek(f)
                y.seek(f)
                if x.convert("RGBA").tobytes() != y.convert("RGBA").tobytes():
                    return "the cleaned picture would not match the original"
    except Exception as e:                              # noqa: BLE001
        return "the cleaned picture could not be read back (%s)" % e
    return ""


# -- videos and sounds

def _clean_media(src, dst):
    from . import audio
    ff = audio.find_ffmpeg()
    if not ff:
        return "ffmpeg is not installed"
    # the picture and sound tracks only: a timecode or other data track (DaVinci Resolve writes one) is not needed to
    # play the clip and an mp4 cannot take it back without its labels; an attached picture (a song's cover) goes too
    cmd = [ff, "-v", "error", "-y", "-i", src, "-map", "0:V?", "-map", "0:a?", "-map_metadata", "-1", "-map_chapters",
           "-1", "-c", "copy",
           "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact"]
    if os.path.splitext(dst)[1].lower() in (".mp4", ".m4v", ".mov", ".m4a", ".3gp"):
        cmd += ["-movflags", "+faststart"]
    try:
        r = subprocess.run(cmd + [dst], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=3600, creationflags=_FLAGS)
    except Exception as e:                              # noqa: BLE001
        return "ffmpeg could not run (%s)" % e
    if r.returncode != 0 or not os.path.isfile(dst) or os.path.getsize(dst) == 0:
        return "ffmpeg could not copy it (%s)" % (r.stderr.strip().splitlines()[-1:] or ["?"])[0]
    if _streams(src) != _streams(dst):
        return "the cleaned copy's streams would not match the original"
    return ""


def media_clean_args():
    """The ffmpeg OUTPUT options (they go after the inputs, before the output file) that leave every container and
    stream tag out of a conversion PAD runs anyway: no title, artist, comment, date or location, and no encoder tag.
    Only the container's own fields: the encoding itself is unchanged."""
    return ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact"]


def with_clean_args(cmd):
    """ffmpeg command list *cmd* (its last item the output file) with :func:`media_clean_args` put just before the
    output; *cmd* unchanged when it already has them."""
    cmd = list(cmd)
    if "-map_metadata" in cmd or len(cmd) < 2:
        return cmd
    return cmd[:-1] + media_clean_args() + cmd[-1:]


# ---------------------------------------------------------------- reporting and the Write's check

_reporter = None


def set_reporter(fn):
    """*fn(text, level)* hears each "Removed hidden data from ..." line (the app's log); None stops it."""
    global _reporter
    _reporter = fn


def report(result, name):
    """Send *result*'s line for file *name* to the reporter (nothing when the file carried nothing)."""
    text = result.line(name) if result is not None else ""
    if text and _reporter is not None:
        try:
            _reporter(text, "warning" if result.problem else "info")
        except Exception:                               # noqa: BLE001 - a log is never a reason to fail
            pass


def bring_in(src, dst):
    """Copy a file the user brought in (*src*, never changed) to PAD's *dst* without its hidden data, and say what
    was removed. The one call for every place PAD copies a user's picture, video or sound."""
    if not kind_of(src):
        if os.path.isdir(dst):
            dst = os.path.join(dst, os.path.basename(src))
        shutil.copyfile(src, dst)
        return Result()
    r = clean_copy(src, dst)
    report(r, os.path.basename(src))
    return r


def tidy(path, name=None):
    """Clean PAD's own file *path* in place and say what was removed (``name`` for the log, default its file name).
    Quick for a clean file: a picture's header is read, a clip is asked of ffprobe once per size and date."""
    if not kind_of(path) or not os.path.isfile(path):
        return Result()
    seen = _seen()
    key = _key(path)
    if key is not None and key in seen:
        return Result()
    r = clean_in_place(path)
    report(r, name or os.path.basename(path))
    if not r.problem:
        k2 = _key(path)
        if k2 is not None:
            seen.add(k2)
            _seen_dirty[0] = True
    return r


def tidy_all(paths):
    """:func:`tidy` each of *paths*, then remember the clean ones on disk, so the next Write of a big project does
    not ask ffprobe about the same clips again. Returns how many files had hidden data removed."""
    n = 0
    for p in paths:
        if tidy(p):
            n += 1
    _save_seen()
    return n


_clean_seen = None
_seen_dirty = [False]
_SEEN_MAX = 50000


def _seen_file():
    from . import config
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "hidden_data_checked.json")


def _seen():
    """The files already found clean, as ``(path, size, mtime_ns)`` (kept on disk between sessions)."""
    global _clean_seen
    if _clean_seen is None:
        import json
        _clean_seen = set()
        try:
            with open(_seen_file(), encoding="utf-8") as f:
                for row in json.load(f):
                    _clean_seen.add((row[0], int(row[1]), int(row[2])))
        except (OSError, ValueError, TypeError, IndexError):
            pass
    return _clean_seen


def _save_seen():
    import json
    if not _seen_dirty[0] or _clean_seen is None:
        return
    rows = [list(k) for k in _clean_seen][-_SEEN_MAX:]
    try:
        os.makedirs(os.path.dirname(_seen_file()), exist_ok=True)
        tmp = _seen_file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rows, f)
        os.replace(tmp, _seen_file())
        _seen_dirty[0] = False
    except OSError:
        pass


def _key(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (os.path.normcase(os.path.abspath(path)), st.st_size, int(st.st_mtime_ns))


def _streams(path):
    """Each stream's codec, size and sample layout, to check a cleaned copy against its original."""
    from . import audio
    probe = audio.find_ffprobe()
    if not probe:
        return None
    try:
        r = subprocess.run([probe, "-v", "error", "-show_entries",
                            "stream=codec_type,codec_name,width,height,sample_rate,channels,nb_frames:"
                            "stream_disposition=attached_pic",
                            "-of", "compact", path], capture_output=True, text=True, timeout=120, creationflags=_FLAGS)
    except Exception:                                   # noqa: BLE001
        return None
    # the picture and sound tracks a clean copy keeps (not data tracks, not an attached picture)
    lines = [re.sub(r"\|nb_frames=(N/A|\d+)", "", ln) for ln in r.stdout.strip().splitlines()
             if ("codec_type=video" in ln or "codec_type=audio" in ln) and "attached_pic=1" not in ln
             and not ln.startswith("stream_group")]      # a group (the timecode's) lists its streams again
    lines = [re.sub(r"\|disposition:attached_pic=\d", "", ln) for ln in lines]
    return lines
