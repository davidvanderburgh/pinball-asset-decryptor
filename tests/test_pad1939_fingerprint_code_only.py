"""PAD-1939: the audio encoder fingerprint follows the encoder's code only.

A reworded docstring in spike2/category.py (v1.707.14 -> v1.711.7) changed the
fingerprint, so every project encoded every sound again after the update: 47
minutes for a Godzilla with 46 sound banks of music modes, where the same build
on an unchanged fingerprint took 27 s.  Comments, docstrings and line numbers
no longer count, in the encoder modules digested whole or in the engine
functions followed by the closure digest.
"""
import inspect
import os
import types

from pinball_decryptor.plugins.stern import engine as E


def _module(src):
    m = types.ModuleType("pad1939_fake")
    exec(compile(src, "pad1939_fake.py", "exec"), m.__dict__)
    return m


_SRC = '''
_SCALE = 3

def _encode(x):
    """Encodes x."""
    return _helper(x) * _SCALE

def _helper(x):
    """Measures x."""
    return len(x)

class _Kept:
    """Keeps things."""
    @property
    def size(self):
        """How big."""
        return _helper("abc")

def _keep():
    return _Kept().size
'''

ROOTS = ["_encode", "_keep"]


def test_a_docstring_the_encoder_reaches_does_not_change_the_closure_digest():
    base = E._code_closure_digest(_module(_SRC), ROOTS)
    for a, b in (('"""Encodes x."""', '"""Encodes x, see the notes."""'),
                 ('"""Measures x."""', '"""Counts x."""'),
                 ('"""How big."""', '"""Its size."""'),
                 ('"""Keeps things."""', '"""Holds things."""')):
        assert E._code_closure_digest(_module(_SRC.replace(a, b)), ROOTS) == base, a


def test_code_the_encoder_reaches_still_changes_the_closure_digest():
    base = E._code_closure_digest(_module(_SRC), ROOTS)
    for a, b in (("return len(x)", "return len(x) + 1"), ("_SCALE = 3", "_SCALE = 4"),
                 ('return _helper("abc")', 'return _helper("abcd")')):
        assert E._code_closure_digest(_module(_SRC.replace(a, b)), ROOTS) != base, a


def test_the_docstring_is_found_before_python_3_14(monkeypatch):
    def f():
        "doc"
        return "x"

    def g():
        return "x"

    monkeypatch.delattr(inspect, "CO_HAS_DOCSTRING", raising=False)
    assert E._code_docstring_index(f.__code__, f.__doc__) == 0
    assert E._code_docstring_index(g.__code__, g.__doc__) == -1
    # a constant that only looks like it is never taken for the docstring
    assert E._code_docstring_index(g.__code__, None) == -1


_FILE = b'''"""A module.

See ``plans/spike2_multicat_handoff.md``.
"""

import os

# a comment
def probe(x):
    """Probe x."""
    return os.path.join(x, "y")
'''


def test_an_encoder_module_is_digested_by_its_code():
    base = E._source_code_digest(_FILE)
    same = (_FILE.replace(b"See ``plans/spike2_multicat_handoff.md``.",
                          b"See the old spike2 multicat handoff notes.")
            .replace(b"# a comment", b"# another comment\n\n")
            .replace(b'"""Probe x."""', b'"""Look at x."""'))
    assert E._source_code_digest(same) == base
    assert E._source_code_digest(_FILE.replace(b'"y"', b'"z"')) != base
    # a function whose only statement was its docstring still differs from one with code
    assert E._source_code_digest(b'def f():\n    "d"\n') != E._source_code_digest(
        b'def f():\n    return 1\n')


def test_a_file_that_does_not_parse_is_digested_by_its_bytes():
    assert E._source_code_digest(b"def (:") == b"def (:"


def test_the_real_category_module_ignores_its_docstring():
    path = os.path.join(os.path.dirname(E.__file__), "spike2", "category.py")
    data = open(path, "rb").read()
    reworded = data.replace(b"A bad guess", b"A wrong guess", 1)
    assert reworded != data
    assert E._source_code_digest(reworded) == E._source_code_digest(data)


def test_the_staging_and_picture_keys_follow_code_only(monkeypatch, tmp_path):
    """Sound staging, picture staging and the card's picture cache are keyed
    the same way: a docstring edit to their converter keeps every kept result."""
    from pinball_decryptor.core import audio_slots as AS, image_slots as IS
    from pinball_decryptor.core import code_digest as CD
    from pinball_decryptor.plugins.stern import dds

    def keys():
        AS._staging_print[:] = []
        IS._CONVERTER_KEYS.clear()
        return AS._staging_code(), IS._converter_key(False), IS._converter_key(True), \
            E._picture_cache_recipe()

    real = CD.file_code_digest
    base = keys()
    assert not any(k.startswith("app-") for k in base) and base[0].startswith("code-")
    reworded = {}
    for mod in (AS, dds):
        data = open(mod.__file__, "rb").read()
        new = data.replace(b'"""', b'"""Reworded. ', 1)
        assert new != data
        reworded[os.path.normcase(os.path.abspath(mod.__file__))] = new

    def fake(path, _real=real):
        got = reworded.get(os.path.normcase(os.path.abspath(path)))
        return CD.source_code_digest(got) if got is not None else _real(path)

    monkeypatch.setattr(CD, "file_code_digest", fake)
    assert keys() == base
    reworded = {k: v + b"\nX = 1\n" for k, v in reworded.items()}
    changed = keys()
    assert changed[0] != base[0] and changed[3] != base[3]
    AS._staging_print[:] = []
    IS._CONVERTER_KEYS.clear()
