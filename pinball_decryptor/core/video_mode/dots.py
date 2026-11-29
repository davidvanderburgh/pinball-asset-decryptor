"""Dot-matrix screens (PAD-1676): the pictures a dots renderer samples, made once here for the app and the machine.

The renderer is C (``engine/vm_dots.c``), the same in the app's dots preview (WebAssembly) and on a dot-matrix
machine (the CGC runtime), so a frame is the same dots in both by construction, provided both are handed the same
pictures. Those are made here, nowhere else: each picture the engine names (its quads' ``atlas``), as the machine
build gets it (``plugins/stern/video_mode_build.pictures``: its file, or the placeholder drawn for it), cut to 1/8
(``texel_scale`` 8, the plan's section 4) by averaging each 8 x 8 block of premultiplied texels, in integers. Font
sheets are left out: a dots panel draws words with its own dot font (``vm_wordrun``).

The set's bytes (``set_blob``): ``VMDS``, u16 version 1, u16 count, then per picture u16 atlas, u16 w, u16 h, u16 0,
u32 offset into the texels; then the texels (premultiplied RGBA, rows top down).
"""
import struct

#: the stage's 4:1 band a 128 x 32 panel shows: 1360 x 340 from band_top
BAND_W, BAND_H = 1360, 340
BAND_TOP_DEFAULT = 214
DOTS_W, DOTS_H = 128, 32
TEXEL = 8
FONT_ATLAS_BASE = 1000
SET_MAGIC = b"VMDS"
SET_VERSION = 1
PANELS = ("colour", "mono")
#: the dot colour of a mono panel (the remakes' DMD amber)
MONO_RGB = 0xFF8C1A


def band_top(doc):
    """Where the band starts on the stage, kept inside it."""
    stage = (doc or {}).get("stage") or {}
    h = int(stage.get("height", 768) or 768)
    try:
        v = int(round(float(((stage.get("dots") or {}).get("band_top", BAND_TOP_DEFAULT)))))
    except (TypeError, ValueError):
        v = BAND_TOP_DEFAULT
    return max(0, min(max(0, h - BAND_H), v))


def phase_bands(doc, phase_ids):
    """``[(engine phase index, band top)]`` for each phase with a band of its own (``dots_band_top``), in the
    engine's phase order (the compiler's ``names["phases"]``)."""
    by_id = {p.get("id"): p for p in (doc or {}).get("phases") or []}
    out = []
    for i, pid in enumerate(phase_ids or []):
        v = (by_id.get(pid) or {}).get("dots_band_top")
        if v is None:
            continue
        try:
            out.append((i, max(0, min(768 - BAND_H, int(round(float(v)))))))
        except (TypeError, ValueError):
            continue
    return out


def eighth(img):
    """``(w, h, bytes)``: an image at 1/8, premultiplied RGBA, each texel the rounded mean of its 8 x 8 block
    (blocks past the edge count as clear)."""
    import numpy as np
    a = np.asarray(img.convert("RGBA"), dtype=np.uint32)
    h0, w0 = a.shape[:2]
    alpha = a[:, :, 3:4]
    pm = np.concatenate([(a[:, :, :3] * alpha + 127) // 255, alpha], axis=2)
    w, h = (w0 + TEXEL - 1) // TEXEL, (h0 + TEXEL - 1) // TEXEL
    pad = np.zeros((h * TEXEL, w * TEXEL, 4), dtype=np.uint32)
    pad[:h0, :w0] = pm
    s = pad.reshape(h, TEXEL, w, TEXEL, 4).sum(axis=(1, 3))
    out = ((s + 32) // 64).astype(np.uint8)
    return w, h, out.tobytes()


def picture_set(pictures):
    """``[(atlas, w, h, bytes)]`` from the machine build's ``[(name 'a<atlas>', image)]``, fonts left out."""
    out = []
    for name, img in pictures:
        atlas = int(str(name).lstrip("a"))
        if atlas >= FONT_ATLAS_BASE:
            continue
        w, h, px = eighth(img)
        out.append((atlas, w, h, px))
    return out


def set_blob(pset):
    head = SET_MAGIC + struct.pack("<HH", SET_VERSION, len(pset))
    rows, data, off = [], [], 0
    for atlas, w, h, px in pset:
        rows.append(struct.pack("<HHHHI", atlas, w, h, 0, off))
        data.append(px)
        off += len(px)
    return head + b"".join(rows) + b"".join(data)


def read_set(blob):
    """The set back: ``[(atlas, w, h, bytes)]`` (tests, the proof)."""
    if blob[:4] != SET_MAGIC:
        raise ValueError("not a dots picture set")
    _, n = struct.unpack_from("<HH", blob, 4)
    base = 8 + 12 * n
    out = []
    for i in range(n):
        atlas, w, h, _, off = struct.unpack_from("<HHHHI", blob, 8 + 12 * i)
        out.append((atlas, w, h, blob[base + off:base + off + w * h * 4]))
    return out


def set_bytes(pset):
    """What the set holds in memory: its texels."""
    return sum(len(px) for _, _, _, px in pset)
