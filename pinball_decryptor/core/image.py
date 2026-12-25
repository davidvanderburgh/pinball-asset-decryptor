"""Image processing for replacement assets — probing, format-matched scaling,
thumbnails for the embedded preview, and byte-budget recompression.

The Replace-Image GUI tab lets users swap a game's loose image files.  A
replacement of (almost) any format is matched to the slot it replaces — scaled
to the slot's pixel dimensions and saved in the slot's container — then written
over the original so the normal Write pipeline repacks it.  This is the Pillow
layer beneath that (the image analogue of :mod:`core.video`'s ffmpeg layer):

  - Metadata detection (format / WxH / mode / alpha)
  - A thumbnail for the in-tab preview pane
  - Scaling an arbitrary input into the slot's format + resolution
  - Recompressing to fit a byte budget (for size-neutral in-place patching,
    e.g. Stern Spike 2)

Pillow is optional; every entry point degrades gracefully (returns None / a
clear ``(False, msg)``) when it's missing, so importing this module never
requires it.
"""

import io
import os

try:
    from PIL import Image
    _PIL_OK = True
except Exception:                       # pragma: no cover - Pillow optional
    Image = None
    _PIL_OK = False

# Image containers we treat as replaceable slots.
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tga", ".webp")

# Replacement inputs the user may drop in (Pillow reads more than we list as
# slots; this is just the picker's file filter).
REPLACEMENT_EXTS = IMAGE_EXTS + (".tiff", ".tif", ".ico")

# Pillow save format per output extension.
_EXT_FORMAT = {
    ".png": "PNG", ".bmp": "BMP", ".gif": "GIF", ".tga": "TGA",
    ".webp": "WEBP", ".jpg": "JPEG", ".jpeg": "JPEG",
}


# ---------------------------------------------------------------------------
# Picture formats Pillow can't read (PAD-2158)
# ---------------------------------------------------------------------------
#
# A plugin whose game keeps pictures in a format of its own (The Big
# Lebowski's single-frame .cdmd stills) registers a codec for the extension:
#
#   is_slot(path) -> bool         is this file a picture (not a clip)?
#   open(path) -> PIL.Image       the picture, RGBA
#   save(im, dst_path, ref_path)  write *im* (already the slot's size) to
#                                 *dst_path* in the format, laid out like the
#                                 original at *ref_path*
#
# Info, thumbnails and staging below then treat the file like any picture,
# so the Images tab needs no special case.  The video side has the same
# hook for .cdmd clips (core.video.register_backend).
_CODECS = {}


def register_codec(ext, codec):
    """Let *codec* read and write pictures with extension *ext*."""
    _CODECS[ext.lower()] = codec


def codec_for(path):
    """The registered codec for *path*'s extension, or ``None``."""
    return _CODECS.get(os.path.splitext(path or "")[1].lower())


def codec_exts():
    """Every extension a registered codec handles."""
    return tuple(_CODECS)


def open_picture(path):
    """*path* as a ``PIL.Image``, through its codec when it has one.  The
    caller closes it.  Raises like ``Image.open`` on failure."""
    codec = codec_for(path)
    if codec is not None:
        return codec.open(path)
    return Image.open(path)


def pil_available():
    """True when Pillow is importable (the Replace-Image tab needs it)."""
    return _PIL_OK


class ImageInfo:
    """Metadata for an image file (from Pillow)."""

    def __init__(self, path, fmt="", width=0, height=0, mode="",
                 has_alpha=False):
        self.path = path
        self.fmt = fmt              # "PNG", "JPEG", …
        self.width = width
        self.height = height
        self.mode = mode            # "RGBA", "RGB", "P", …
        self.has_alpha = has_alpha

    def __repr__(self):
        return (f"ImageInfo({self.fmt}, {self.width}x{self.height}, "
                f"{self.mode}{', alpha' if self.has_alpha else ''})")


def _has_alpha(im):
    return im.mode in ("RGBA", "LA", "PA") or (
        im.mode == "P" and "transparency" in im.info)


def detect_image_info(path):
    """Detect image metadata via Pillow, or ``None`` when unavailable / not an
    image Pillow understands (the slot still lists, just without dimensions)."""
    if not _PIL_OK or not path or not os.path.isfile(path):
        return None
    codec = codec_for(path)
    try:
        with open_picture(path) as im:
            fmt = (os.path.splitext(path)[1][1:].upper() if codec
                   else im.format or "")
            return ImageInfo(path, fmt, im.width, im.height,
                             im.mode, _has_alpha(im))
    except Exception:
        return None


def detect_image_info_bytes(data, name=""):
    """:func:`detect_image_info` for image bytes with no file behind them —
    the Partitions tab reads its preview out of the card's ext4 filesystem."""
    if not _PIL_OK or not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as im:
            return ImageInfo(name, im.format or "", im.width, im.height,
                             im.mode, _has_alpha(im))
    except Exception:
        return None


# The image editors' transparency checkerboard: both black and white art
# reads against it in either app theme (a black font glyph on the dark theme
# was invisible — the preview canvas matched the glyph).
_CHECKER_LIGHT = (204, 204, 204, 255)
_CHECKER_DARK = (153, 153, 153, 255)
_CHECKER_SQ = 8


def _checkerboard(size):
    """An RGBA checkerboard of *size*, drawn only behind the image itself so
    its true bounds stay visible against the canvas."""
    w, h = size
    bg = Image.new("RGBA", size, _CHECKER_LIGHT)
    dark = Image.new("RGBA", (_CHECKER_SQ, _CHECKER_SQ), _CHECKER_DARK)
    for y in range(0, h, _CHECKER_SQ):
        for x in range(0, w, _CHECKER_SQ):
            if (x // _CHECKER_SQ + y // _CHECKER_SQ) % 2:
                bg.paste(dark, (x, y))
    return bg


def _fit_png(im, max_w, max_h, rgb_fn=None):
    """PNG bytes of the open image *im* fitted to ``max_w`` x ``max_h``.

    An image smaller than the pane (font glyph slices are usually a few dozen
    pixels) is upscaled by a whole-number factor with nearest-neighbour so it
    stays crisp and inspectable; anything with transparency is composited over
    the standard checkerboard.  *rgb_fn* (PAD-463): a function of the fitted
    picture's colours (an ``uint8`` height x width x 3 array) giving the
    colours to show, run before the checkerboard goes behind it.
    """
    im = im.convert("RGBA")
    max_w = max(1, int(max_w))
    max_h = max(1, int(max_h))
    if im.width > max_w or im.height > max_h:
        im.thumbnail((max_w, max_h))
    else:
        k = min(max_w // im.width, max_h // im.height)
        if k >= 2:
            im = im.resize((im.width * k, im.height * k), Image.NEAREST)
    if rgb_fn is not None:
        import numpy as np
        a = np.asarray(im)
        rgb = np.ascontiguousarray(rgb_fn(np.ascontiguousarray(a[..., :3])),
                                   np.uint8)
        im = Image.fromarray(np.dstack([rgb, a[..., 3]]), "RGBA")
    if im.getchannel("A").getextrema()[0] < 255:
        bg = _checkerboard(im.size)
        bg.alpha_composite(im)
        im = bg
    buf = io.BytesIO()
    # PAD-464: a preview is shown and dropped: the fastest packing (a third
    # of the time; the Scenes frames are written the same way)
    im.save(buf, "PNG", compress_level=1)
    return buf.getvalue()


def thumbnail_png(path, max_w, max_h, rgb_fn=None):
    """Return PNG bytes of *path* scaled to fit ``max_w`` x ``max_h`` (aspect
    preserved), for the tab's preview pane, or ``None`` on failure.
    *rgb_fn*: see :func:`_fit_png`."""
    if not _PIL_OK or not path or not os.path.isfile(path):
        return None
    try:
        with open_picture(path) as im:
            return _fit_png(im, max_w, max_h, rgb_fn)
    except Exception:
        return None


def thumbnail_png_bytes(data, max_w, max_h):
    """:func:`thumbnail_png` for image bytes that were never a file on disk.

    The Partitions tab reads its preview straight out of the card image's ext4
    filesystem, so there is no path to hand Pillow — and extracting a file to a
    temp dir just to look at it is what the tab was trying to save the user
    from ("no preview for images. Would it be possible to preview common
    formats such as images?", batch 30).
    """
    if not _PIL_OK or not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as im:
            return _fit_png(im, max_w, max_h)
    except Exception:
        return None


#: What a font specimen spells out.  Kept to plain ASCII: a Stern card's fonts
#: are Latin UI faces, and a glyph the font lacks renders as a blank box that
#: reads as a broken preview.
_FONT_SPECIMEN = ("ABCDEFGHIJKLM", "abcdefghijklm", "0123456789 !?$%")


def font_sample_png(data, max_w, max_h, text=None):
    """PNG bytes of a short specimen set in the TrueType/OpenType font in
    *data*, or ``None`` when it isn't a font Pillow can load.

    Same question as the images ("maybe fonts?"): a card carries several
    ``.ttf``/``.otf`` files and nothing about the name says what they look
    like.  Rendered black-on-transparent and composited over the same
    checkerboard as the image previews, so it reads on either theme.
    """
    if not _PIL_OK or not data:
        return None
    try:
        from PIL import ImageDraw, ImageFont
    except Exception:                   # pragma: no cover - Pillow optional
        return None
    lines = tuple(text) if text else _FONT_SPECIMEN
    max_w = max(1, int(max_w))
    max_h = max(1, int(max_h))
    try:
        # Pick the largest size that fits the pane's width, then let the fitter
        # scale it down if the specimen is still too tall.
        size = max(8, min(44, max_h // (len(lines) + 1)))
        font = ImageFont.truetype(io.BytesIO(data), size)
        probe = Image.new("RGBA", (1, 1))
        draw = ImageDraw.Draw(probe)
        widths, heights = [], []
        for line in lines:
            box = draw.textbbox((0, 0), line, font=font)
            widths.append(box[2] - box[0])
            heights.append(box[3] - box[1])
        line_h = max(heights or [size]) + max(2, size // 4)
        im = Image.new("RGBA", (max(1, max(widths or [1])) + 4,
                                line_h * len(lines) + 4), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        for i, line in enumerate(lines):
            draw.text((2, 2 + i * line_h), line, font=font,
                      fill=(0, 0, 0, 255))
        return _fit_png(im, max_w, max_h)
    except Exception:
        return None


def _format_for(ext):
    return _EXT_FORMAT.get(ext.lower())


def _on_black(im):
    """*im* as RGB, what is see-through in it black.  A plain convert only drops the see-through part, and so shows
    the colours a cut-out picture still has under it: its old background (PAD-2462)."""
    if not _has_alpha(im):
        return im.convert("RGB")
    im = im.convert("RGBA")
    base = Image.new("RGBA", im.size, (0, 0, 0, 255))
    base.alpha_composite(im)
    out = base.convert("RGB")
    out.info = im.info
    return out


def _prep_mode(im, fmt, alpha):
    """Return *im* in a mode the target *fmt* can save (JPEG has no alpha)."""
    if fmt == "JPEG":
        return _on_black(im)
    if alpha:
        return im.convert("RGBA") if im.mode != "RGBA" else im
    # Keep palette images as-is for PNG/GIF/BMP; otherwise normalise to RGB(A).
    if im.mode in ("RGBA", "RGB", "P", "L"):
        return im
    return im.convert("RGBA" if _has_alpha(im) else "RGB")


def _kept_info(info):
    """Simon (2026-12-04): "every single image brought in - needs to be checked if it has personal EXIF data and if it
    does, remove it" - of a picture's own notes only its colour profile goes on into a saved copy (a JPEG or GIF
    comment the user's file carried does not; core/hidden_data)."""
    icc = (info or {}).get("icc_profile")
    return {"icc_profile": icc} if icc else {}


def transcode_image_to(src_path, dst_path, original_info, keep_size=False,
                       colour=None):
    """Scale *src_path* to *original_info*'s pixel dimensions and save it into
    *dst_path*, whose extension selects the output format.  Preserves alpha
    where the target format supports it.  Returns ``(ok, detail)``.

    *keep_size* skips the scaling: the picture keeps its own dimensions (a
    slot whose Write can re-size it, PAD-154).

    *colour*, a :class:`core.colour_profile.Profile`, is applied to the
    picture on its way out (PAD-305)."""
    if not _PIL_OK:
        return False, "need Pillow to convert images"
    ext = os.path.splitext(dst_path)[1].lower()
    codec = codec_for(dst_path)
    fmt = "PNG" if codec else _format_for(ext)
    if fmt is None:
        return False, f"unsupported target format {ext}"
    try:
        with open_picture(src_path) as im:
            im.load()
            actions = []
            alpha = bool(original_info and original_info.has_alpha)
            if (not keep_size and original_info and original_info.width > 0
                    and original_info.height > 0
                    and (im.width != original_info.width
                         or im.height != original_info.height)):
                im = im.resize((original_info.width, original_info.height),
                               Image.LANCZOS)
                actions.append(f"→{original_info.width}x{original_info.height}")
            if colour is not None:
                im = colour.apply_image(im)
                actions.append(colour.label())
            if codec is not None:
                codec.save(im.convert("RGBA"), dst_path,
                           original_info.path if original_info else None)
                return True, ", ".join(actions)
            im = _prep_mode(im, fmt, alpha)
            save_kw = {}
            if fmt == "PNG":
                save_kw = {"optimize": True}
            elif fmt == "JPEG":
                save_kw = {"quality": 92}
            im.info = _kept_info(im.info)        # Simon (2026-12-04): no comments or other hidden data
            im.save(dst_path, fmt, **save_kw)
        return True, ", ".join(actions)
    except (OSError, ValueError) as e:
        return False, str(e)


def recompress_image_to_size(src_path, dst_path, max_bytes,
                             original_info=None):
    """Save *src_path* into *dst_path* (same format / dimensions) at no more
    than *max_bytes*.

    Used for size-neutral in-place patching (Stern Spike 2): the new image must
    fit the original file's byte slot.  PNG is squeezed via max compression then
    palette quantization (fewer colours); JPEG via lower quality.  Returns
    ``(ok, detail)`` — *detail* is the final byte size on success, else an error.
    The caller pads the (``<= max_bytes``) result up to the exact slot size.
    """
    if not _PIL_OK:
        return False, "need Pillow to shrink images"
    if max_bytes <= 0:
        return False, "no byte budget"
    ext = os.path.splitext(dst_path)[1].lower()
    fmt = _format_for(ext)
    if fmt is None:
        return False, f"unsupported target format {ext}"
    try:
        with Image.open(src_path) as im:
            im.load()
            alpha = bool(original_info and original_info.has_alpha) or _has_alpha(im)

            def _write(image, **kw):
                buf = io.BytesIO()
                image.info = _kept_info(image.info)    # no comments or other hidden data
                image.save(buf, fmt, **kw)
                data = buf.getvalue()
                return data

            attempts = []
            if fmt == "JPEG":
                base = _on_black(im)
                for q in (92, 85, 75, 60, 45, 30):
                    attempts.append(lambda q=q: _write(base, quality=q,
                                                       optimize=True))
            elif fmt == "PNG":
                base = im if im.mode in ("RGBA", "RGB", "P", "L") else \
                    im.convert("RGBA" if alpha else "RGB")
                attempts.append(lambda: _write(base, optimize=True,
                                               compress_level=9))
                for colors in (256, 128, 64, 32, 16):
                    attempts.append(
                        lambda c=colors: _write(
                            base.convert("RGBA" if alpha else "RGB").quantize(
                                colors=c,
                                method=getattr(Image, "FASTOCTREE", 2)),
                            optimize=True, compress_level=9))
            else:
                attempts.append(lambda: _write(im, optimize=True))

            best = None
            for make in attempts:
                try:
                    data = make()
                except Exception:
                    continue
                if 0 < len(data) <= max_bytes:
                    with open(dst_path, "wb") as f:
                        f.write(data)
                    return True, str(len(data))
                if best is None or len(data) < best:
                    best = len(data)
        return False, (f"smallest re-encode was {best} > {max_bytes} bytes"
                       if best else "could not re-encode to fit")
    except (OSError, ValueError) as e:
        return False, str(e)
