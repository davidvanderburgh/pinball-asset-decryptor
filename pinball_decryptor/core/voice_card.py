"""PAD-2707: listen to the callouts on the graphics card.

The same speaker model :mod:`core.voice_groups` runs on the processor, a sound at a time there.  A card wants many sounds
at once and few different lengths, so here they go in batches of the :data:`SHAPES`, blank at the end.  The model is
changed so that the blank part does not count: before each step that looks at its neighbours in time, whatever is past a
sound's end is set to 0, which is what the model itself sees there when the sound is alone.  The last step, an average
over time, is done here over each sound's own length.  So a print is the same one the processor gives.
"""

import queue
import threading

from . import model_card, stem_card, stem_split

JOB = model_card.Job("voices-card.json", "voice listener", "the listening")
#: (10 ms steps in time, sounds at a time).  Long sounds go fewer at a time: no batch is much more work than another.
SHAPES = ((160, 8), (240, 8), (320, 8), (400, 8), (480, 8), (560, 8), (640, 8), (800, 4), (960, 4), (1280, 4), (1500, 2))
#: This many sounds are read before they are sorted by length and put in batches.
WINDOW = 512
#: How far a number of a print may be from the processor's (a print is of length 1).
CLOSE = 1e-3

BANDS = 80
_ENDS = (b"/fuse_mode1234/Add_1_output_0", 512, 3)
#: Where the model is cut: ``(name, channels, how many times the time is halved there)`` of what each part hands on.
PIECES = (
    ((b"/layer1/layer1.2/relu_3/Clip_output_0", 64, 0),),
    ((b"/layer2/layer2.3/relu_3/Clip_output_0", 128, 1), (b"/fuse_mode12/Add_1_output_0", 128, 1)),
    ((b"/layer3/layer3.2/relu_3/Clip_output_0", 256, 2),),
    ((b"/layer3/layer3.5/relu_3/Clip_output_0", 256, 2), (b"/fuse_mode123/Add_1_output_0", 256, 2)),
    (_ENDS,),
)


def _halved(n, times):
    for _ in range(times):
        n = (n + 1) // 2
    return n


def _keep(level):
    return b"keep%d" % level


def masked(model):
    """The *model*'s file (bytes) with a multiplication before each step 3 wide: by the new input ``keep0`` to
    ``keep3``, one for each length the time has in it.  And the weights of its last step, ``(192 x 10240, 192)``."""
    import numpy as np
    field, fields = stem_split._field, stem_split._fields
    b = memoryview(model)
    graph = next(f for f in fields(b, 0, len(b)) if f[0] == 7)
    level, last, out = {b"x": 0}, {}, []
    for number, at, start, end in fields(b, graph[2], graph[3]):
        if number == 5:                         # TensorProto: name 8, raw_data 9
            t = {k: (s, e) for k, _a, s, e in fields(b, start, end) if k in (8, 9)}
            name = bytes(b[slice(*t[8])])
            if name.startswith(b"seg_1."):
                last[name] = np.frombuffer(b[slice(*t[9])], "<f4")
        if number != 1:
            out.append(bytes(b[at:end]))
            continue
        ins, outs, kind, wide, stride = [], [], b"", 1, 1
        for k, _a, s, e in fields(b, start, end):       # NodeProto: input 1, output 2, op_type 4, attribute 5
            if k in (1, 2, 4):
                text = bytes(b[s:e])
                if k == 1:
                    ins.append(text)
                elif k == 2:
                    outs.append(text)
                else:
                    kind = text
            elif k == 5:
                name, ints = b"", []
                for a, _q, s2, e2 in fields(b, s, e):   # AttributeProto: name 1, ints 8
                    if a == 1:
                        name = bytes(b[s2:e2])
                    elif a == 8:                        # each below 128, on its own or packed
                        ints += b[s2:e2]
                if name == b"kernel_shape":
                    wide = ints[-1]
                elif name == b"strides":
                    stride = ints[-1]
        depth = max(level.get(i, 0) for i in ins or [b""])
        if kind == b"Conv" and wide == 3:
            new = b"kept_" + outs[0]
            out.append(field(1, b"".join([field(1, ins[0]), field(1, _keep(depth)), field(2, new), field(3, new),
                                          field(4, b"Mul")])))
            out.append(field(1, b"".join(field(1, new) if k == 1 and bytes(b[s:e]) == ins[0] else bytes(b[a:e])
                                         for k, a, s, e in fields(b, start, end))))
        else:
            out.append(bytes(b[at:end]))
        for name in outs:
            level[name] = depth + (kind == b"Conv" and stride == 2)
    if level.get(_ENDS[0]) != _ENDS[2]:
        raise ValueError("a different model")
    bias = last[b"seg_1.bias"]
    return (b"".join([bytes(b[:graph[1]]), field(7, b"".join(out)), bytes(b[graph[3]:])]),
            last[b"seg_1.weight"].reshape(len(bias), -1), bias)


def batches(lengths):
    """``[(shape, [index, ...])]`` for sounds of these *lengths*, short ones first.  Each batch is as full as its shape
    allows, but for one."""
    order, out = sorted(range(len(lengths)), key=lambda i: -lengths[i]), []
    while order:
        shape = next(s for s in SHAPES if s[0] >= lengths[order[0]])
        out.append((shape, order[:shape[1]]))
        order = order[shape[1]:]
    return out[::-1]


class Prints:
    """The model for batches of sounds.  *make* opens a small model, see :class:`model_card.Chain`."""

    def __init__(self, make, model):
        self.make, self.chains = make, {}
        self.model, self.weight, self.bias = masked(model)

    def _chain(self, shape):
        if shape not in self.chains:
            time, count = shape
            takes = {_keep(n): (count, 1, 1, _halved(time, n)) for n in range(4)}
            takes[b"x"] = (count, time, BANDS)
            self.chains[shape] = model_card.Chain(self.make, self.model, takes, [
                [(name, (count, wide, BANDS >> n, _halved(time, n))) for name, wide, n in piece] for piece in PIECES])
        return self.chains[shape]

    def of(self, shape, sounds):
        """A print of length 1 for each of *sounds* (as :func:`voice_groups.features` gives them), at most as many as
        the *shape* takes."""
        import numpy as np
        time, count = shape
        x = np.zeros((count, time, BANDS), "f4")
        long = np.zeros(count, int)
        for i, f in enumerate(sounds):
            x[i, :len(f)], long[i] = f, len(f)
        feeds = {b"x": x}
        for n in range(4):
            feeds[_keep(n)] = (np.arange(_halved(time, n)) < _halved(long, n)[:, None]).astype("f4")[:, None, None]
        y, out = self._chain(shape).run(feeds)[0], []
        for i in range(len(sounds)):
            z = y[i, ..., :_halved(int(long[i]), 3)].astype("f8")
            mean = z.mean(-1)
            spread = np.sqrt(((z - mean[..., None]) ** 2).sum(-1) / (z.shape[-1] - 1) + 1e-8)
            p = self.weight @ np.concatenate([mean.ravel(), spread.ravel()]) + self.bias
            size = np.linalg.norm(p)
            if not (np.isfinite(size) and size > 0):
                raise RuntimeError("its result is not usable")
            out.append((p / size).astype("<f4"))
        return out


# ------------------------------------------------------------------------ the worker
def _made_up():
    """Eight made-up sounds, the same every time."""
    import numpy as np
    r = np.random.default_rng(2707)
    out = []
    for n in range(8):
        t, band = np.arange(150 + 23 * n)[:, None], np.arange(BANDS)[None]
        f = (3 * np.sin(band / (3 + n) + np.sin(t / 9)) + 2 * np.sin(t / (4 + n)) + r.normal(0, 1, (len(t), BANDS)))
        out.append((f - f.mean(0)).astype("f4"))
    return out


def _same(got, want):
    import numpy as np
    return np.abs(np.array(got) - np.array(want)).max() <= CLOSE


def check(prints, whole):
    """Raise unless *prints* gives what the model as it was made gives on the processor, and sooner.  *whole*: that
    model, used as :mod:`core.voice_groups` does, a sound on each thread."""
    from concurrent.futures import ThreadPoolExecutor
    import numpy as np

    def alone(f):
        p = whole.infer(b"x", f[None], b"embedding", (1, len(prints.bias)))[0]
        return p / np.linalg.norm(p)
    with ThreadPoolExecutor(8) as pool:
        stem_card.check(lambda x: prints.of((320, 8), x), lambda x: list(pool.map(alone, x)), _made_up(), _same)


def open_model(library, path, number):
    """:class:`Prints` on card *number*, checked against the processor the first time that card is used."""
    with open(path, "rb") as f:
        model = f.read()
    prints = Prints(stem_card.on_card(library, number), model)
    if not JOB.trusted():
        prints._chain((320, 8))                             # opening it is not part of the race
        whole = stem_card.Basic(library, model, 1)
        try:
            check(prints, whole)
        finally:
            whole.close()
    return prints


def listen(prints, ready, pool, paths):
    """``(index, print)`` of each of *paths*, None for a sound with nothing in it; and None alone while the card waits
    for the disk.  *ready(path)* gives a sound as the model takes it, on the threads of *pool*, ahead of the card."""
    todo = queue.Queue(64)

    def read():
        try:
            for at in range(0, len(paths), WINDOW):
                sounds = list(pool.map(ready, paths[at:at + WINDOW]))
                todo.put((None, [(at + i, None) for i, s in enumerate(sounds) if s is None]))
                some = [(at + i, s) for i, s in enumerate(sounds) if s is not None]
                for shape, which in batches([len(s) for _i, s in some]):
                    todo.put((shape, [some[i] for i in which]))
            todo.put(None)
        except Exception as e:                              # noqa: BLE001 - told where the card's work is waited for
            todo.put(e)
    threading.Thread(target=read, daemon=True, name="pad-voice-read").start()
    while True:
        try:
            got = todo.get(timeout=5)
        except queue.Empty:
            yield None
            continue
        if got is None:
            return
        if isinstance(got, MemoryError):
            raise got
        if isinstance(got, Exception):
            raise OSError("a sound could not be read: %s" % got) from got       # not the card's fault
        shape, sounds = got
        done = [None] * len(sounds) if shape is None else prints.of(shape, [s for _i, s in sounds])
        for (i, _s), p in zip(sounds, done):
            yield i, p
