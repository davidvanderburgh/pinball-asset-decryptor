"""Split a song on the graphics card (PAD-2334).

The same model :mod:`core.stem_split` runs on the processor, run by the build
of onnxruntime that has Microsoft's DirectML in it, so the maker of the card
does not matter.  :func:`split` does the song there, or says None and the
processor does it.

The first try of the whole model at once took a card off the bus until the PC
was switched off.  So the card gets the model as twelve small ones, one after
the other, with DirectML's own merging of steps switched off, and a note on
disk says that a card is in use.  A note still there afterwards means that
card failed, or took the PC with it: it is not used again.
"""

import ctypes
import json
import os
import sys
import time

from . import payloads, stem_split

RUNTIME = "onnxruntime-directml"
#: What is used of it: (the file inside the archive, its size, its SHA-256)
FILES = (
    ("onnxruntime/capi/onnxruntime.dll", 21056032,
     "6091711eca0f42b6a2555e651f1fba8e3139c3ae67e9e008b7b48a128558bc69"),
    ("onnxruntime/capi/DirectML.dll", 18527816,
     "b07437b62e1589805eb2345899eabd598da07cbc592ae327186d995efa689ac5"),
)
#: A card with less memory of its own than this is not used, bytes.  Leaves
#: out the graphics built into most processors, which are no faster.
MEMORY_MIN = 3.5e9
#: No word from the helper for this long: the card hangs, seconds.
PATIENCE = 120
#: The largest difference from the processor's result a card may show.
CLOSE = 2e-3
#: Where it is written down how a card did with songs, see :func:`_started`.
#: Other work a card does has a file of its own (:mod:`core.cutout_card`).
NOTE = "stem_split-card.json"

#: Where the model is cut: what each small one hands on, with its shape.  The
#: names are the ones the model has after onnxruntime's basic clean-up.
PIECES = (
    (
     (b"/Unsqueeze_32_output_0",
      (1, 1, 1, 1)),
     (b"/Unsqueeze_31_output_0",
      (1, 1, 1, 1)),
     (b"/tencoder.0/Mul_2_output_0",
      (1, 48, 85995)),
     (b"/tencoder.1/Mul_2_output_0",
      (1, 96, 21499)),
     (b"/tencoder.2/Mul_1_output_0",
      (1, 192, 5375)),
     (b"/tencoder.2/dconv/layers.0/layers.0.0/Conv_output_0",
      (1, 24, 5375)),
    ),
    (
     (b"/tencoder.2/Mul_2_output_0",
      (1, 192, 5375)),
     (b"/tencoder.3/Mul_2_output_0",
      (1, 384, 1344)),
     (b"/crosstransformer/Add_9_output_0",
      (1, 1344, 512)),
     (b"gemm_output_reshape_arg_token_4",
      (1344, 512)),
    ),
    (
     (b"/crosstransformer/layers_t.0/norm_out/Add_output_0",
      (1, 512, 1344)),
     (b"Transpose_token_290_out0",
      (1344, 1, 512)),
     (b"/ReduceMean_1_output_0",
      (1, 1, 1, 1)),
     (b"/Sqrt_output_0",
      (1, 1, 1, 1)),
     (b"/Add_2_output_0",
      (1, 48, 512, 336)),
     (b"/encoder.1/Reshape_output_0",
      (128, 96, 336)),
     (b"/encoder.1/dconv/layers.0/layers.0.4/Reshape_1_output_0",
      (128, 192, 336)),
    ),
    (
     (b"/encoder.1/Mul_2_output_0",
      (1, 96, 128, 336)),
     (b"/encoder.2/Mul_2_output_0",
      (1, 192, 32, 336)),
     (b"/encoder.3/dconv/Add_output_0",
      (8, 384, 336)),
     (b"/encoder.3/dconv/layers.1/layers.1.3/Conv_output_0",
      (8, 768, 336)),
    ),
    (
     (b"/encoder.3/Mul_2_output_0",
      (1, 384, 8, 336)),
     (b"/crosstransformer/layers.0/norm_out/Add_output_0",
      (1, 512, 2688)),
     (b"/crosstransformer/layers.0/norm_out/Transpose_1_output_0",
      (1, 2688, 512)),
     (b"/crosstransformer/layers_t.0/norm_out/Transpose_1_output_0",
      (1, 1344, 512)),
     (b"/crosstransformer/layers_t.1/Add_output_0",
      (1, 1344, 512)),
     (b"/crosstransformer/layers_t.1/linear1/Add_output_0",
      (1, 1344, 2048)),
    ),
    (
     (b"/crosstransformer/layers_t.2/norm_out/Add_output_0",
      (1, 512, 1344)),
     (b"Transpose_token_296_out0",
      (1344, 1, 512)),
     (b"/crosstransformer/layers.1/norm_out/Reshape_output_0",
      (1, 1, 1376256)),
    ),
    (
     (b"/crosstransformer/layers.2/norm_out/Add_output_0",
      (1, 512, 2688)),
     (b"/crosstransformer/layers.2/norm_out/Transpose_1_output_0",
      (1, 2688, 512)),
     (b"/crosstransformer/layers_t.2/norm_out/Transpose_1_output_0",
      (1, 1344, 512)),
     (b"Transpose_token_299_out0",
      (1344, 1, 512)),
     (b"/crosstransformer/layers_t.4/self_attn/Add_output_0",
      (1344, 1, 1536)),
     (b"/crosstransformer/layers_t.4/self_attn/Slice_1_output_0",
      (1344, 1, 512)),
    ),
    (
     (b"/tdecoder.1/Mul_output_0",
      (1, 192, 5375)),
     (b"/tdecoder.1/dconv/layers.0/layers.0.3/Conv_output_0",
      (1, 384, 5375)),
    ),
    (
     (b"/tdecoder.3/dconv/Add_output_0",
      (1, 48, 85995)),
     (b"/tdecoder.3/dconv/layers.1/layers.1.3/Conv_output_0",
      (1, 96, 85995)),
    ),
    (
     (b"/Add_4_output_0",
      (1, 4, 2, 343980)),
     (b"/Unsqueeze_24_output_0",
      (1, 1, 1, 1, 1)),
     (b"/Unsqueeze_23_output_0",
      (1, 1, 1, 1, 1)),
     (b"/crosstransformer/layers.4/Add_output_0",
      (1, 2688, 512)),
     (b"gemm_output_reshape_arg_token_280",
      (2688, 512)),
    ),
    (
     (b"/decoder.2/rewrite/Conv_output_0",
      (1, 192, 128, 336)),
    ),
    (
     (b"/Reshape_8_output_0",
      (1, 4, 2, 2, 2048, 336)),
    ),
)


# -------------------------------------------------------------------- the card
class _Desc(ctypes.Structure):
    """DXGI_ADAPTER_DESC1"""
    _fields_ = [("name", ctypes.c_uint16 * 128), ("vendor", ctypes.c_uint32),
                ("device", ctypes.c_uint32), ("board", ctypes.c_uint32),
                ("revision", ctypes.c_uint32), ("memory", ctypes.c_size_t),
                ("system", ctypes.c_size_t), ("shared", ctypes.c_size_t),
                ("luid", ctypes.c_uint32 * 2), ("flags", ctypes.c_uint32)]


def cards():
    """``(number, name, id, bytes of its own memory)`` of each graphics card,
    as Windows counts them.  Only asks Windows; nothing runs on a card."""
    P, U = ctypes.c_void_p, ctypes.c_uint32

    def _method(thing, at, *types):
        table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(P)))[0]
        call = ctypes.WINFUNCTYPE(ctypes.c_int32, P, *types)(table[at])
        return lambda *args: call(thing, *args)
    # IID_IDXGIFactory1
    iid = (ctypes.c_ubyte * 16).from_buffer_copy(bytes.fromhex(
        "78ae0a776ff2ba4da829253c83d1b387"))
    factory, out = P(), []
    make = ctypes.WinDLL("dxgi").CreateDXGIFactory1
    make.argtypes, make.restype = [P, P], ctypes.c_int32
    if make(iid, ctypes.byref(factory)) < 0:
        return []
    try:
        for i in range(32):
            card, d = P(), _Desc()
            if _method(factory, 12, U, P)(i, ctypes.byref(card)) < 0:
                break                                   # EnumAdapters1
            try:
                if _method(card, 10, P)(ctypes.byref(d)) >= 0 \
                        and not d.flags & 2:            # GetDesc1; software
                    name = bytes(d.name).decode("utf-16-le", "replace")
                    out.append((i, name.split("\0")[0].strip(),
                                "%04x-%04x-%08x" % (d.vendor, d.device,
                                                    d.board), d.memory))
            finally:
                _method(card, 2)()                      # Release
    finally:
        _method(factory, 2)()
    return out


def chosen(*notes):
    """The card to use, as in :func:`cards`, or None.  One that is in use or
    failed by any of the files *notes* (for songs: :data:`NOTE`) is not."""
    # parity: DirectML is part of Windows only; other systems use the processor
    if sys.platform != "win32" or stem_split.platform_key() != "win-x64" \
            or os.environ.get("PAD_SPLIT_CARD") == "0":
        return None
    try:
        able = [c for c in cards() if c[3] >= MEMORY_MIN]
    except (OSError, AttributeError, ValueError):
        return None
    best = max(able, key=lambda c: c[3], default=None)
    if best is None or any(_note(n).get(_key(best), {}).get("trying")
                           for n in notes or (NOTE,)):
        return None
    return best


# -------------------------------------------------------------------- the note
def _key(card):
    return card[2] + " " + FILES[0][2][:12]     # a new library: a new chance


def _note_path(name=NOTE):
    return os.path.join(payloads.cache_root(), name)


def _note(name=NOTE):
    try:
        with open(_note_path(name), encoding="utf-8") as f:
            got = json.load(f)
        return {k: v for k, v in got.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def _save(note, name=NOTE):
    from .audio_slots import replace_with_retry
    path = _note_path(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(note, f, indent=1)
        f.flush()
        os.fsync(f.fileno())            # it has to outlive a PC that goes off
    replace_with_retry(path + ".tmp", path)


def _started(card, name=NOTE):
    note = _note(name)
    note.setdefault(_key(card), {}).update(trying=True, name=card[1])
    _save(note, name)


def trusted(name=NOTE):
    """Whether the card in use gave the right result before."""
    return any(v.get("trying") and v.get("checked")
               for v in _note(name).values())


def finished(checked=False, name=NOTE):
    """The card in use did nothing wrong."""
    note = _note(name)
    for v in note.values():
        if v.get("trying") and not v.get("failed"):
            v["trying"] = False
            if checked:
                v["checked"] = True
    try:
        _save(note, name)
    except OSError:
        pass


def _failed(card, why, name=NOTE):
    note = _note(name)
    note.setdefault(_key(card), {}).update(trying=True, failed=str(why)[:300])
    try:
        _save(note, name)
    except OSError:
        pass


# ---------------------------------------------------------------- the download
def _paths():
    folder = os.path.join(payloads.cache_root(),
                          "stem_split-" + FILES[0][2][:12])
    return [os.path.join(folder, f[0].rsplit("/", 1)[-1]) for f in FILES]


def _here():
    return all(stem_split._sized(p, f[1]) for p, f in zip(_paths(), FILES))


def library():
    """The library that uses a card, or None when it is not here, or was
    damaged (then the next use fetches it again)."""
    if not _here():
        return None
    try:
        if any(payloads.file_sha256(p) != f[2]
               for p, f in zip(_paths(), FILES)):
            for p in _paths():
                os.remove(p)
            return None
    except OSError:
        return None
    return _paths()[0]


def download_size(*notes):
    """Bytes to download before a card can be used; 0 without such a card.
    *notes* as for :func:`chosen`."""
    if _here() or chosen(*notes) is None:
        return 0
    return payloads.HOST_PAYLOADS[RUNTIME].size


def fetch(progress=None, cancel=None, log=None, what="song splitter",
          work="the split"):
    """Download what a card needs.  Not having it is no error: the processor
    does the work then."""
    if os.environ.get("PAD_NO_TOOL_DOWNLOAD"):
        return False
    try:
        path = payloads.ensure_cached(
            payloads.HOST_PAYLOADS[RUNTIME], log=log, cancel=cancel,
            progress=lambda done, _size: progress and progress(done, _size))
        for f, dest in zip(FILES, _paths()):
            stem_split.unpack_member(path, *f, dest, "graphics card part")
        os.remove(path)
    except payloads.DownloadCancelled:
        raise stem_split.Cancelled() from None
    except (OSError, RuntimeError) as e:
        if log:
            log("Could not get the graphics card part of the %s, so the "
                "processor does %s: %s" % (what, work, e))
        return False
    return True


# ------------------------------------------------------------------- the split
def split(src, tmp, model, progress=None, cancel=None, log=None):
    """Split *src* into the folder *tmp* on the graphics card.  The helper's
    last word, or None when the processor has to do it."""
    card = chosen()
    lib = library() if card is not None else None
    if lib is None:
        return None
    say = log or (lambda text: None)
    try:
        _started(card)
    except OSError:
        return None                     # no note, no card
    say("Splitting on the graphics card (%s)." % card[1])
    try:
        info = stem_split._run_worker(src, tmp, lib, model, progress,
                                      cancel, card=card[0], patience=PATIENCE)
    except stem_split.Cancelled as e:
        if e.silent < PATIENCE / 2:
            finished()
        raise
    except stem_split.SplitError:
        finished()
        raise
    except stem_split.CardFailed as e:
        if e.again:
            finished()
            say("The graphics card could not split the song this time, so the "
                "processor does it: %s" % e)
        else:
            _failed(card, e)
            say("The graphics card could not split the song, so the processor "
                "does it, now and from now on: %s" % e)
        return None
    finished(checked=True)
    return info


def worth_another_try(e):
    """Whether *e* says nothing about the card itself: no memory free, on the
    card (a game is open, say) or in the PC, or trouble with a file."""
    return isinstance(e, (MemoryError, OSError)) \
        or "8007000E" in str(e).upper() or "bad allocation" in str(e)


# ------------------------------------------------------------------ the helper
class Basic(stem_split._Ort):
    """A model on the processor with onnxruntime's basic clean-up only.  This
    library fails to open the subject finder with more ("Cannot parse data from
    external tensors", onnxruntime 1.23.0)."""
    AT = dict(stem_split._Ort.AT, level=23)

    def _prepare(self, options):
        self._call("level", (self.C.c_void_p, self.C.c_int), options, 1)


class _Clean(stem_split._Ort):
    """onnxruntime's basic clean-up of a model, saved as the file *to*."""
    AT = dict(stem_split._Ort.AT, level=23, save=11)
    to = ""

    def _prepare(self, options):
        P = self.C.c_void_p
        self._call("level", (P, self.C.c_int), options, 1)
        self._call("save", (P, self.C.c_wchar_p), options, self.to)


class _Piece(stem_split._Ort):
    """A model on the graphics card *number*."""
    AT = dict(stem_split._Ort.AT, level=23, no_pattern=17, setting=130)
    number = 0

    def _prepare(self, options):
        C = self.C
        P = C.c_void_p
        self._call("no_pattern", (P,), options)
        self._call("level", (P, C.c_int), options, 1)
        self._call("setting", (P, C.c_char_p, C.c_char_p), options,
                   b"ep.dml.disable_graph_fusion", b"1")
        use = self.lib.OrtSessionOptionsAppendExecutionProvider_DML
        use.argtypes, use.restype = [P, C.c_int], P
        self._check(use(options, self.number))


class Pieces:
    """The model as :data:`PIECES`, run one after the other."""

    def __init__(self, make, model, folder, library):
        """*make(bytes)* opens one small model."""
        clean = cleaned(library, model, folder)
        known, self.runs = {b"mix": (1, 2, stem_split.SEGMENT)}, []
        for outs in PIECES:
            piece, ins = stem_split.cut(clean, outs, known)
            self.runs.append((make(piece), ins, outs))
            known.update(outs)

    def vocals(self, mix):
        import numpy as np
        have = {b"mix": np.ascontiguousarray(mix[None], np.float32)}
        for ort, ins, outs in self.runs:
            got = ort.run([(n, have[n]) for n in ins], outs)
            have.update((name, x) for (name, _shape), x in zip(outs, got))
        return stem_split.joined(have[stem_split.SPECTRUM[0]],
                                 have[stem_split.WAVE[0]])


def cleaned(library, model, folder):
    """*model* (a path, or bytes) after onnxruntime's basic clean-up, bytes.
    *folder* holds the file it goes through."""
    path = os.path.join(folder, "clean.onnx")
    try:
        _clean(library, model, path)
        with open(path, "rb") as f:
            return f.read()
    finally:
        if os.path.exists(path):
            os.remove(path)


def _clean(library, model, path):
    _Clean.to = os.path.abspath(path)
    _Clean(library, model, stem_split._threads())


def _music():
    """A segment of made-up sound, the same every time."""
    import numpy as np
    t = np.arange(stem_split.SEGMENT) / stem_split.RATE
    voice = sum(np.sin(2 * np.pi * 220 * k * t + 3 * np.sin(2 * np.pi * 5 * t))
                / k for k in range(1, 12)) * (np.sin(2 * np.pi * t) > 0)
    noise = np.random.default_rng(2334).normal(size=(2, len(t)))
    return (0.1 * voice + 0.03 * noise).astype(np.float32)


def _same(got, want):
    import numpy as np
    return np.abs(got - want).max() <= CLOSE


def check(card, processor, x=None, same=_same):
    """Raise unless *card* gives the result *processor* does, and sooner.
    *x* is what they work on, a piece of sound when it is None."""
    x = _music() if x is None else x
    times = []
    for infer in (processor, card, card):       # a card's first run is slow
        at = time.perf_counter()
        got = infer(x)
        times.append(time.perf_counter() - at)
        if infer is processor:
            want = got
        elif not same(got, want):               # not a number, too
            raise RuntimeError("its result is not right")
    if times[2] >= times[0]:
        raise RuntimeError("it is slower than the processor")


def on_card(library, number):
    """What opens a small model (bytes) on card *number*."""
    ctypes.CDLL(os.path.join(os.path.dirname(library), "DirectML.dll"))
    _Piece.number = number
    return lambda piece: _Piece(library, piece, 3)


def open_model(library, model, folder, number):
    """The model ready to run on card *number*, checked against the processor
    the first time that card is used."""
    make = on_card(library, number)
    with open(model, "rb") as f:
        short = stem_split.ending_at(
            f.read(), (stem_split.SPECTRUM, stem_split.WAVE))
    pieces = Pieces(make, short, folder, library)
    if not trusted():
        ort = stem_split._Ort(library, short, stem_split._threads())
        ort.short = True
        check(pieces.vocals, ort.vocals)
    return pieces
