"""PAD-2056: the per-sound audio caches' key leaves the caches' own code out.

v1.781.2 (PAD-1939) left the cache code out of the music-mode banks' key, but
the encoder fingerprint, which keys every other kept sound, still digested it.
Its edits to the caches moved that fingerprint, and a Godzilla project where
one sound had changed encoded every replaced sound again: 56 minutes where a
build took 33.  The fingerprint now skips :data:`_AUDIO_CACHE_PLUMBING`, and
the key the released rule gave this release's encoder is carried, so the
change of rule costs no project a re-encode.
"""
import hashlib
import sys
import types

import pytest

from pinball_decryptor.plugins.stern import engine as E


def _swap(monkeypatch, module, name, src):
    ns = {}
    exec(compile(src, module.__file__, "exec"), vars(module), ns)
    monkeypatch.setattr(module, name, types.FunctionType(ns[name].__code__, vars(module), name))


@pytest.fixture(autouse=True)
def _fresh_prints():
    E._encoder_print[:] = []
    E._chain_print[:] = []
    yield
    E._encoder_print[:] = []
    E._chain_print[:] = []


def _enc():
    E._encoder_print[:] = []
    return E._audio_encoder_fingerprint()


def test_cache_plumbing_leaves_the_encoder_key_alone(monkeypatch):
    enc = _enc()
    assert enc.startswith("enc-")
    # the kind of edit v1.781.2 made: how the caches key, keep and find entries
    _swap(monkeypatch, E, "_audio_cache_base_key",
          "def _audio_cache_base_key(*a, **k):\n    return 'keyed another way'\n")
    _swap(monkeypatch, E, "_carried_key",
          "def _carried_key(*a, **k):\n    return None\n")
    _swap(monkeypatch, E, "_chain_result_cache",
          "def _chain_result_cache(*a, **k):\n    return None\n")
    monkeypatch.setattr(E._AudioBodyCache, "prune", lambda self: None, raising=False)
    monkeypatch.setattr(E._ChainBodyCache, "prune", lambda self: None)
    monkeypatch.setattr(E, "_CHAIN_KEY_CARRIED", {})
    assert _enc() == enc


def test_encoder_code_still_moves_the_encoder_key(monkeypatch):
    enc = _enc()
    _swap(monkeypatch, E, "_encode_mono",
          "def _encode_mono(*a, **k):\n    return 'encoded another way'\n")
    assert _enc() != enc
    monkeypatch.undo()
    assert _enc() == enc


def _parts():
    import numpy
    import unicorn
    import os
    head = hashlib.md5(b"audio-encoder %d " % E._AUDIO_ENCODER_REV)
    head.update(repr((sys.version_info[:2], numpy.__version__,
                      getattr(unicorn, "__version__", ""))).encode())
    here = os.path.dirname(os.path.abspath(E.__file__))
    files = b""
    for rel in E._AUDIO_ENCODER_MODULES:
        with open(os.path.join(here, *rel.split("/")), "rb") as f:
            files += rel.encode() + b"\0" + hashlib.sha1(E._source_code_digest(f.read())).digest()
    mine = E._code_closure_digest(E, E._AUDIO_ENCODER_ROOTS, skip=E._AUDIO_CACHE_PLUMBING)
    return head, files, mine


def test_a_carried_entry_gives_the_released_key(monkeypatch):
    head, files, mine = _parts()
    tail = hashlib.sha1(files + mine.encode()).hexdigest()
    monkeypatch.setattr(E, "_ENCODER_KEY_CARRIED", {})
    h = head.copy()
    h.update(files + mine.encode())
    assert _enc() == "enc-" + h.hexdigest()
    monkeypatch.setattr(E, "_ENCODER_KEY_CARRIED", {tail: "f" * 32})
    h = head.copy()
    h.update(files + b"f" * 32)
    assert _enc() == "enc-" + h.hexdigest()
    # an entry for other code is never taken
    monkeypatch.setattr(E, "_ENCODER_KEY_CARRIED", {"0" * 40: "f" * 32})
    h = head.copy()
    h.update(files + mine.encode())
    assert _enc() == "enc-" + h.hexdigest()


def test_the_carried_entries_are_well_formed():
    for tail, old in E._ENCODER_KEY_CARRIED.items():
        assert len(tail) == 40 and int(tail, 16) >= 0
        if isinstance(old, dict):
            continue                    # PAD-2063: a release before (test_pad2063_*)
        assert len(old) == 32 and int(old, 16) >= 0
    assert "_ENCODER_KEY_CARRIED" in E._AUDIO_CACHE_PLUMBING

