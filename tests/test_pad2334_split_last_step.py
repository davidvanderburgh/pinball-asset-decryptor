"""PAD-2334: the song splitter leaves out the model's slow last step and does
it with numpy."""
import pytest

from pinball_decryptor.core import stem_split as s

np = pytest.importorskip("numpy")
f = s._field


def _node(ins, outs):
    return f(1, b"".join(f(1, i) for i in ins) + b"".join(f(2, o) for o in outs)
             + f(4, b"Op"))


def _weight(name):
    return f(5, f(8, name) + f(9, b"\0" * 300))


def _model(*nodes):
    graph = b"".join(nodes) + _weight(b"w1") + _weight(b"w2") \
        + f(11, f(1, b"mix")) + f(12, f(1, b"stems")) + f(13, f(1, b"a"))
    return f(1, 8) + f(7, graph) + f(8, f(2, 17))


MODEL = _model(_node([b"mix", b"w1"], [b"a"]), _node([b"a"], [b"b"]),
               _node([b"a", b"b", b"w2"], [b"stems"]))


def _names(data, number, name):
    graph = next(x for x in s._fields(data, 0, len(data)) if x[0] == 7)
    out = []
    for k, _a, i, e in s._fields(data, graph[2], graph[3]):
        if k == number:
            out += [data[p:q] for n, _b, p, q in s._fields(data, i, e)
                    if n == name]
    return out


def test_only_what_the_new_end_needs_is_kept():
    got = s.ending_at(MODEL, [(b"a", (1, 2)), (b"b", (1, 300))])
    assert _names(got, 1, 2) == [b"a", b"b"]
    assert _names(got, 5, 8) == [b"w1"]
    assert _names(got, 11, 1) == [b"mix"]
    assert _names(got, 12, 1) == [b"a", b"b"]
    # what stands before and after the graph is untouched
    assert got.startswith(f(1, 8)) and got.endswith(f(8, f(2, 17)))


@pytest.mark.parametrize("data", [
    MODEL[:-20], b"", b"\xff" * 40, _model(_node([b"mix"], [b"stems"]))])
def test_another_file_is_refused(data):
    with pytest.raises((ValueError, IndexError)):
        s.ending_at(data, [(b"a", (1,))])


def test_a_spectrum_becomes_the_sound_it_was_made_of():
    t = np.arange(s.SEGMENT) / s.RATE
    song = np.stack([np.sin(2 * np.pi * 440 * t),
                     0.5 * np.sin(2 * np.pi * 3000 * t)])
    # the model's first step: 336 windowed frames, scaled by 1/64
    room = np.pad(song, ((0, 0), (1536, 4096)), mode="reflect")
    w = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(4096) / 4096)
    z = np.stack([np.fft.rfft(room[:, i * 1024:i * 1024 + 4096] * w)[:, :2048]
                  for i in range(336)], 2) / 64
    got = s._to_sound(np.stack([z.real, z.imag], 1).astype(np.float32))
    assert got.shape == song.shape and got.dtype == np.float32
    middle = slice(4096, -4096)
    assert np.abs(got - song)[:, middle].max() < 1e-3


@pytest.mark.parametrize("why", ["another model", "runtime says no", "fine"])
def test_the_whole_model_is_the_way_back(monkeypatch, tmp_path, why):
    opened = []

    class Ort:
        short = False

        def __init__(self, library, model, threads):
            opened.append(type(model))
            if why == "runtime says no" and isinstance(model, bytes):
                raise RuntimeError("bad graph")
    path = tmp_path / "m.onnx"
    path.write_bytes(MODEL)
    monkeypatch.setattr(s, "_Ort", Ort)
    if why != "another model":
        monkeypatch.setattr(s, "SPECTRUM", (b"a", (1,)))
        monkeypatch.setattr(s, "WAVE", (b"b", (1,)))
    ort = s._open_model("lib", str(path))
    assert ort.short is (why == "fine")
    assert opened == {"another model": [str], "fine": [bytes],
                      "runtime says no": [bytes, str]}[why]
