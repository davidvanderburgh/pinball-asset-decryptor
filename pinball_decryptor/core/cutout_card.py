"""PAD-2650: find the subject of a picture on the graphics card.

The same model :mod:`core.cutout` runs on the processor, the way :mod:`core.stem_card` splits songs: Microsoft's
DirectML build of onnxruntime, the model as several small ones run one after the other, and a note on disk while a card
is in use, so a card that failed or took the PC with it is not used again.  The note is one of its own: a card that
fails here still splits songs.

Three steps of this model look 9 or 49 times at every spot of a picture and hold all of that at once, 3.5 GB in the
largest one.  They are done a strip of rows at a time (:class:`Rows`): only the shapes written in the model change.
"""

import collections
import struct

from . import stem_card, stem_split

#: Where it is written down how a card did with cut-outs, see :func:`stem_card._started`
NOTE = "cutout-card.json"
_PICTURE = (b"input_image", (1, 3, 1024, 1024))
RESULT = (b"output_image", (1, 1, 1024, 1024))

#: A step done in strips: the part of the model it is in, its name, the height and width of what it works on, how many
#: spots it looks at (a square of this side) and the number of strips.
Rows = collections.namedtuple("Rows", "block name side look strips")

#: Where the model is cut: what each small one hands on, with its shape.  The names are the ones the model has after
#: onnxruntime's basic clean-up.
PIECES = (
    (
        (b"/decoder/ipt_blk2/conv_out/Conv_output_0", (1, 48, 256, 256)),
        (b"/Concat_2_output_0", (1, 192, 256, 256)),
        (b"/decoder/lateral_block2/conv/Conv_output_0", (1, 192, 256, 256)),
        (b"/decoder/ipt_blk3/conv_out/Conv_output_0", (1, 96, 128, 128)),
        (b"/bb/layers.1/blocks.1_1/Add_1_output_0", (1, 4096, 192)),
        (b"/bb/layers.1/blocks.1/Add_1_output_0", (1, 16384, 192)),
        (b"/Concat_4_output_0", (1, 384, 128, 128)),
        (b"/decoder/lateral_block3/conv/Conv_output_0", (1, 384, 128, 128)),
        (b"/decoder/ipt_blk4/conv1/Conv_output_0", (1, 64, 64, 64)),
    ),
    (
        (b"/decoder/ipt_blk4/conv_out/Conv_output_0", (1, 192, 64, 64)),
        (b"/bb/layers.2/blocks.5_1/Add_1_output_0", (1, 1024, 384)),
        (b"/Resize_3_output_0", (1, 384, 64, 64)),
        (b"/bb/layers.2/blocks.4/Add_output_0", (1, 4096, 384)),
    ),
    (
        (b"/bb/layers.2/blocks.5/Add_1_output_0", (1, 4096, 384)),
        (b"/decoder/lateral_block4/conv/Conv_output_0", (1, 768, 64, 64)),
        (b"/decoder/ipt_blk5/conv_out/Conv_output_0", (1, 192, 32, 32)),
        (b"/Resize_7_output_0", (1, 768, 32, 32)),
        (b"/Resize_6_output_0", (1, 384, 32, 32)),
        (b"/Resize_5_output_0", (1, 192, 32, 32)),
        (b"/bb/layers.2/downsample/reduction_1/MatMul_output_0", (1, 256, 768)),
    ),
    (
        (b"/decoder/decoder_block4/conv_in/Conv_output_0", (1, 64, 32, 32)),
    ),
    (
        (b"/decoder/decoder_block2/relu_in/Relu_output_0", (1, 64, 128, 128)),
        (b"/decoder/decoder_block2/dec_att/global_avg_pool/global_avg_pool.3/Relu_output_0", (1, 256, 1, 1)),
        (b"/decoder/decoder_block2/dec_att/aspp_deforms.2/atrous_conv/Reshape_18_output_0", (1, 1, 1, 49, 128, 128)),
        (b"/decoder/decoder_block2/dec_att/aspp_deforms.2/atrous_conv/Add_output_0", (1, 1, 49, 2, 128, 128)),
    ),
    Rows(b"/decoder/decoder_block2", b"aspp_deforms.2", 128, 7, 8),
    (
        (b"/decoder/decoder_block1/relu_in/Relu_output_0", (1, 64, 256, 256)),
        (b"/decoder/decoder_block1/dec_att/global_avg_pool/global_avg_pool.3/Relu_output_0", (1, 256, 1, 1)),
        (b"/decoder/decoder_block1/dec_att/aspp_deforms.2/atrous_conv/Reshape_18_output_0", (1, 1, 1, 49, 256, 256)),
        (b"/decoder/decoder_block1/dec_att/aspp_deforms.2/atrous_conv/Add_output_0", (1, 1, 49, 2, 256, 256)),
        (b"/decoder/decoder_block1/dec_att/aspp_deforms.1/atrous_conv/Add_output_0", (1, 1, 9, 2, 256, 256)),
        (b"/decoder/decoder_block1/dec_att/aspp_deforms.1/atrous_conv/Reshape_18_output_0", (1, 1, 1, 9, 256, 256)),
    ),
    Rows(b"/decoder/decoder_block1", b"aspp_deforms.2", 256, 7, 8),
    Rows(b"/decoder/decoder_block1", b"aspp_deforms.1", 256, 3, 4),
    (
        (b"output_image", (1, 1, 1024, 1024)),
    ),
)


def _ends(step):
    """What a :class:`Rows` step takes in and gives, ``(name, shape)`` each, one strip of it: the picture (all of it),
    where to look, how much each spot counts; and the result."""
    at, rows = step.block + b"/dec_att/" + step.name, step.side // step.strips
    spots = step.look ** 2
    return (((step.block + b"/relu_in/Relu_output_0", (1, 64, step.side, step.side)),
             (at + b"/atrous_conv/Add_output_0", (1, 1, spots, 2, rows, step.side)),
             (at + b"/atrous_conv/Reshape_18_output_0", (1, 1, 1, spots, rows, step.side))),
            (at + b"/bn/BatchNormalization_output_0", (1, 256, rows, step.side)))


def _strip(model, step):
    """The small *model* of a :class:`Rows` step for one strip: the shapes written in it made fewer rows high."""
    side, rows, look = step.side, step.side // step.strips, step.look
    out, changed = bytearray(model), 0
    b = memoryview(model)
    graph = next(f for f in stem_split._fields(b, 0, len(b)) if f[0] == 7)
    for number, _at, start, end in stem_split._fields(b, graph[2], graph[3]):
        if number != 5:                                     # TensorProto: data_type 2, raw_data 9
            continue
        raw = next(((s, e) for k, _a, s, e in stem_split._fields(b, start, end) if k == 9), None)
        if raw is None or raw[1] - raw[0] not in (32, 48):  # 4 or 6 whole numbers
            continue
        kind = "<%dq" % ((raw[1] - raw[0]) // 8)
        v = list(struct.unpack(kind, b[raw[0]:raw[1]]))
        if len(v) == 6 and v[4:] == [side, side]:
            v[4] = rows
        elif v[2:] == [look * look * side * side, 1]:
            v[2] = look * look * rows * side
        elif v[2:] == [look * side, look * side]:
            v[2] = look * rows
        else:
            continue
        out[raw[0]:raw[1]] = struct.pack(kind, *v)
        changed += 1
    if changed != 5:
        raise ValueError("a different model")
    return bytes(out)


class Pieces:
    """The model as :data:`PIECES`, run one after the other."""

    def __init__(self, make, model, folder, library):
        """*make(bytes)* opens one small model."""
        clean = stem_card.cleaned(library, model, folder)
        known, self.runs = dict([_PICTURE]), []
        for piece in PIECES:
            if isinstance(piece, Rows):
                takes, gives = _ends(piece)
                small, ins = stem_split.cut(clean, [gives], dict(takes))
                self.runs.append((make(_strip(small, piece)), ins, [gives], piece))
                known[gives[0]] = gives[1][:2] + (piece.side, piece.side)
            else:
                small, ins = stem_split.cut(clean, piece, known)
                self.runs.append((make(small), ins, piece, None))
                known.update(piece)

    @staticmethod
    def do(run, have, keep):
        """One of :attr:`runs`: takes what it needs from *have* and puts what it gives there.  *keep*: what holds those
        values, for :meth:`stem_split._Ort.let_go`."""
        import numpy as np
        ort, ins, outs, step = run
        if step is None:
            got = ort.run([(n, have[n]) for n in ins], outs, keep)
            have.update((name, a) for (name, _s), a in zip(outs, got))
            return
        name, rows, parts = outs[0][0], step.side // step.strips, []
        for at in range(0, step.side, rows):
            parts += ort.run([(n, have[n] if n.endswith(b"/Relu_output_0") else have[n][..., at:at + rows, :])
                              for n in ins], outs, keep)
        have[name] = np.concatenate(parts, 2)

    def infer(self, _name, x, _out, _shape):
        """What the whole model gives for *x*, called as :meth:`stem_split._Ort.infer` is."""
        have, held = {_PICTURE[0]: x}, []
        try:
            for run in self.runs:
                held.append((run[0], []))
                self.do(run, have, held[-1][1])
            return have[RESULT[0]].copy()
        finally:
            for ort, keep in held:
                ort.let_go(keep)


# -------------------------------------------------------------------- the card
def download_size():
    """Bytes to download before a card can be used; 0 without such a card."""
    return stem_card.download_size(NOTE, stem_card.NOTE)


def fetch(progress=None, cancel=None, log=None):
    return stem_card.fetch(progress, cancel, log, "subject cutter", "the work")


def begin():
    """``(card, library)`` to cut on, noted as in use, or None: the processor does it.  A card that failed to split a
    song is left alone too: it is the same library and the same card."""
    card = stem_card.chosen(NOTE, stem_card.NOTE)
    library = stem_card.library() if card is not None else None
    if library is None:
        return None
    try:
        stem_card._started(card, NOTE)
    except OSError:
        return None                                         # no note, no card
    return card, library


def finished(checked=False):
    """The card in use did nothing wrong."""
    stem_card.finished(checked, NOTE)


def failed(card, why):
    stem_card._failed(card, why, NOTE)


# ------------------------------------------------------------------ the helper
def _picture():
    """A made-up picture for the model: a ball on a table, the same every time."""
    import numpy as np
    y, x = np.mgrid[0:1024, 0:1024].astype(np.float32)
    a = np.stack([x / 8, 60 + y / 10, 90 + y / 12], 2) + np.random.default_rng(2650).normal(0, 4, (1024, 1024, 3))
    ball = (x - 512) ** 2 + (y - 540) ** 2 < 280 ** 2
    light = np.clip(1.1 - np.hypot(x - 420, y - 430) / 560, 0.2, 1)
    a[ball] = (light[..., None] * (235, 70, 40))[ball]
    return np.clip(a, 0, 255).astype(np.uint8)


def same(got, want):
    """Whether two results of the model show the same subject.  A pixel at the edge may come out a little different: the
    model looks there for the nearest spot, and a card rounds in another place than a processor."""
    import numpy as np
    got, want = (1 / (1 + np.exp(-np.clip(a, -40, 40))) for a in (got, want))
    apart = np.abs(got - want)
    return apart.mean() <= 1e-3 and (apart > 0.1).mean() <= 1e-3


def open_model(library, model, folder, number, ready):
    """The model ready to run on card *number*, checked against the processor the first time that card is used.
    *ready(picture)* makes the model's input of a picture's pixels."""
    pieces = Pieces(stem_card.on_card(library, number), model, folder, library)
    if not stem_card.trusted(NOTE):
        ort = stem_split._Ort(library, model, stem_split._threads())
        try:
            stem_card.check(*([lambda x, m=m: m.infer(_PICTURE[0], x, *RESULT) for m in (pieces, ort)]
                              + [ready(_picture()), same]))
        finally:
            ort.close()
    return pieces
