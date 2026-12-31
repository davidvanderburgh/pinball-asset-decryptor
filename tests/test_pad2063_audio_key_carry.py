"""PAD-2063: v1.781.7 (PR #85) added a level reference for the card's own sounds
encoded as they are.  The edit moved both audio cache keys with no carry, and a
Godzilla project whose 89 music-mode sound banks an earlier build had kept
encoded them all again after the update (47 minutes; the build before took 30 s).

The carry tables now chain: an entry for a release under the same rule names the
parts of its code that differ, and that code's key is looked up again, so this
release takes the entries v1.781.7-v1.781.9, v1.781.2-v1.781.6 and v1.736.1-v1.780
kept.  The pin below fails the next edit that moves a key, so whoever makes it
either carries it (``tools/audio_key_carry.py``) or says the re-encode is meant.
"""
import hashlib
import os
import sys
import types

import pytest

from pinball_decryptor.plugins.stern import engine as E

HERE = os.path.dirname(os.path.abspath(E.__file__))

#: The code parts' sha1s of this release's audio keys, ``{python: (encoder, chain)}``.
#: An edit that moves one fails :func:`test_the_audio_keys_are_pinned`.
PINNED = {
    (3, 12): ("eb6ef3442fe1fa06c64156e4f364b48f29ca1076",
              "0138c3c12e1616cc06b22fc2e5b03dc7b4d8f273"),
    (3, 14): ("61b90a44fd4f4d1348da4d42125382defe5b3da8",
              "bc3795fa57bec98f55ffc5b5b90d85c0f3fc35ce"),
}


@pytest.fixture(autouse=True)
def _fresh_prints():
    E._encoder_print[:] = []
    E._chain_print[:] = []
    yield
    E._encoder_print[:] = []
    E._chain_print[:] = []


def _raw():
    """``(digests, mine, chain parts)`` of this code, nothing carried."""
    from pinball_decryptor.core.code_digest import reached_code_digests
    from pinball_decryptor.plugins.stern import bank_build
    digests = {}
    for rel in E._AUDIO_ENCODER_MODULES:
        with open(os.path.join(HERE, *rel.split("/")), "rb") as f:
            digests[rel] = hashlib.sha1(E._source_code_digest(f.read())).digest()
    mine = E._code_closure_digest(E, E._AUDIO_ENCODER_ROOTS, skip=E._AUDIO_CACHE_PLUMBING)
    chain = E._audio_chain_code_parts(E, bank_build, HERE, reached_code_digests, types)
    return digests, mine, chain


def test_the_audio_keys_are_pinned():
    pin = PINNED.get(sys.version_info[:2])
    if pin is None:
        pytest.skip("no pin for this Python")
    digests, mine, chain = _raw()
    enc = hashlib.sha1(E._encoder_code(digests, mine)).hexdigest()
    ch = hashlib.sha1(E._chain_code(*chain)).hexdigest()
    assert (enc, ch) == pin, (
        "The Stern audio encoder's code changed: after the update every project encodes "
        "its sounds again (47 minutes for a Godzilla with music modes). If the edit "
        "encodes every kept sound as before, run `python tools/audio_key_carry.py "
        "<the last release>` on Python 3.12 and 3.14, add what it prints to "
        "engine._ENCODER_KEY_CARRIED / _CHAIN_KEY_CARRIED, and pin the new values "
        "here. If it changes what is encoded, pin the new values and say so under "
        "the ticket's decisions.")


def test_this_release_carries_the_released_bank_keys():
    if sys.version_info[:2] not in PINNED:
        pytest.skip("no carry entries for this Python")
    digests, mine, chain = _raw()
    key, carried = E._audio_chain_fingerprints()
    # v2.210.0-v2.260.2, v2.200.0, v2.172.1, v2.161.2, v2.71.0, v2.69.0-v2.70.0, v1.930.0, v1.781.7-v1.781.9, v1.781.2-v1.781.6,
    # v1.736.1-v1.780: ten keys
    assert carried is not None and len(carried) == 10 and len(set(carried)) == 10
    assert key not in carried
    # the per-sound key is the released one: its code is carried whole
    old = E._ENCODER_KEY_CARRIED[hashlib.sha1(E._encoder_code(digests, mine)).hexdigest()]
    assert isinstance(old, dict) and E._encoder_code_carried(digests, mine) != \
        E._encoder_code(digests, mine)


def test_a_dict_entry_is_followed_to_the_next(monkeypatch):
    digests, mine, (files, bank, me) = _raw()
    new = hashlib.sha1(E._chain_code(files, bank, me)).hexdigest()
    mid = hashlib.sha1(E._chain_code(files, "b" * 32, me)).hexdigest()
    rule = ((tuple((r, "00" * 20) for r in files)), "c" * 32, "d" * 32)
    monkeypatch.setattr(E, "_CHAIN_KEY_CARRIED", {new: {"bank": "b" * 32}, mid: rule})
    key, carried = E._audio_chain_fingerprints()
    assert len(carried) == 2
    E._chain_print[:] = []
    monkeypatch.setattr(E, "_CHAIN_KEY_CARRIED", {new: {"bank": "b" * 32}})
    _k, only = E._audio_chain_fingerprints()
    assert _k == key and only == carried[:1]
    E._chain_print[:] = []
    monkeypatch.setattr(E, "_CHAIN_KEY_CARRIED", {})
    assert E._audio_chain_fingerprints() == (key, None)


def test_an_encoder_entry_swaps_the_parts_that_differ(monkeypatch):
    digests, mine, _chain = _raw()
    new = hashlib.sha1(E._encoder_code(digests, mine)).hexdigest()
    monkeypatch.setattr(E, "_ENCODER_KEY_CARRIED",
                        {new: {"files": {"bank_build.py": "ab" * 20}, "mine": "e" * 32}})
    got = E._encoder_code_carried(digests, mine)
    want = dict(digests, **{"bank_build.py": bytes.fromhex("ab" * 20)})
    assert got == E._encoder_code(want, "e" * 32)
    # PAD-2056's kind, a closure digest, is the last step
    nxt = hashlib.sha1(E._encoder_code(want, "e" * 32)).hexdigest()
    monkeypatch.setattr(E, "_ENCODER_KEY_CARRIED",
                        {new: {"files": {"bank_build.py": "ab" * 20}, "mine": "e" * 32},
                         nxt: "f" * 32})
    assert E._encoder_code_carried(digests, mine) == E._encoder_code(want, "f" * 32)


def test_a_module_the_earlier_release_did_not_have_is_left_out(monkeypatch):
    """PAD-2451 added spike2/batch.py: the key before it had no such part."""
    digests, mine, (files, bank, me) = _raw()
    rel = "spike2/batch.py"
    less = {r: d for r, d in digests.items() if r != rel}
    new = hashlib.sha1(E._encoder_code(digests, mine)).hexdigest()
    monkeypatch.setattr(E, "_ENCODER_KEY_CARRIED", {new: {"files": {rel: None}}})
    got = E._encoder_code_carried(digests, mine)
    assert got == E._encoder_code(less, mine) and rel.encode() not in got
    code = E._chain_code({r: d for r, d in files.items() if r != rel}, bank, me)
    assert rel.encode() not in code and rel.encode() in E._chain_code(files, bank, me)


def test_the_entries_are_well_formed():
    for tail, old in list(E._ENCODER_KEY_CARRIED.items()) + list(E._CHAIN_KEY_CARRIED.items()):
        assert len(tail) == 40 and int(tail, 16) >= 0
        if isinstance(old, dict):
            assert set(old) <= {"files", "mine", "bank", "me"}
            for d in old.get("files", {}).values():
                assert d is None or len(bytes.fromhex(d)) == 20   # None: no such module then
            for k in ("mine", "bank", "me"):
                assert k not in old or len(old[k]) == 32
    for name in ("_encoder_code", "_encoder_code_carried", "_chain_code",
                 "_audio_chain_code_parts", "_ref_key"):
        assert name in E._AUDIO_CACHE_PLUMBING


def test_an_entry_under_an_older_carried_key_is_taken(tmp_path, monkeypatch):
    gr = tmp_path / "game_real"
    gr.write_bytes(b"\x7fELF" + b"\0" * 64)
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF" + b"\1" * 40)
    monkeypatch.setattr(E, "_chain_print", [("chain-new", ("chain-mid", "chain-old"))])
    c = E._ChainBodyCache(str(tmp_path), str(gr), b"ident")
    k = c.key("bank3", {"rate": 1}, b"\0" * 8, str(wav), 1.5, True)
    assert len(k.carried_all) == 2 and k.carried == k.carried_all[0]
    old = E._ChainBodyCache.__new__(E._ChainBodyCache)
    old.dir, old.used, old.hits = c.dir, set(), 0
    old.put(k.carried_all[1], 7, b"kept long ago")
    assert c.get(k) == (7, b"kept long ago")
    assert not os.path.exists(os.path.join(c.dir, k.carried_all[1] + ".bin"))
    # the bank results cache too
    r = E._chain_result_cache(c, "banks")
    rk = r.key("bank", 2, "x")
    kept = tmp_path / "kept.bin"
    kept.write_bytes(b"bank")
    olds = E._ChainResultCache(str(tmp_path / ".write_cache"), c.carried_base[1], "banks")
    olds.put(rk.carried_all[1], {"n": 1}, str(kept))
    out = tmp_path / "out.bin"
    assert r.get(rk, str(out)) == {"n": 1} and out.read_bytes() == b"bank"


def test_an_as_is_sound_is_kept_apart_from_a_level_matched_one(tmp_path):
    w = tmp_path / "song.wav"
    w.write_bytes(b"RIFF" + b"\2" * 40)
    md5 = lambda p: hashlib.md5(open(p, "rb").read()).hexdigest()   # noqa: E731
    wav = E._ref_key(E._LEVEL_WAV + str(w), md5)
    asis = E._ref_key(E._LEVEL_ASIS + str(w), md5)
    # a WAV reference keys as it always did, so its kept banks are still found
    assert wav == ("wav", md5(str(w)))
    assert asis == ("asis", md5(str(w))) and asis != wav
    assert E._ref_key(12, md5) == repr(12) and E._ref_key(None, md5) == "None"


def test_the_bank_keys_tell_as_is_from_wav(tmp_path):
    from pinball_decryptor.plugins.stern import bank_build as BB
    from pinball_decryptor.plugins.stern import bank_reuse as BR

    class _Cache:
        file_md5 = staticmethod(lambda p: hashlib.md5(open(p, "rb").read()).hexdigest())

        @staticmethod
        def key(*parts):
            return hashlib.md5(repr(parts).encode()).hexdigest()

    w = tmp_path / "song.wav"
    w.write_bytes(b"RIFF" + b"\3" * 40)
    bank = tmp_path / "image-sc01.bin"
    bank.write_bytes(b"\0" * 64)
    job = types.SimpleNamespace(wavs={5: str(w)}, path=str(bank), places=[], cat=1)
    params = [{"idx": 5, "body_off": 0, "length": 10}]
    keys = {}
    for kind in (E._LEVEL_WAV, E._LEVEL_ASIS):
        refs = {5: kind + str(w)}
        keys[kind] = BR.bank_own_key(_Cache, job, params, (), None, refs)
    assert None not in keys.values() and keys[E._LEVEL_WAV] != keys[E._LEVEL_ASIS]
    assert BB  # (bank_key reads the staged image.bin as well; _ref_key is the shared part)


@pytest.mark.parametrize("carried", [("chain-old",), ("chain-mid", "chain-old")])
def test_a_bank_an_earlier_release_kept_is_used_as_it_is(tmp_path, monkeypatch, carried):
    """The bank key holds a key of its own (the stock rows') and its note names the
    bank's own key as it was then: both are taken under the carried fingerprint, so
    the banks an earlier release encoded are used with no firmware run."""
    from pinball_decryptor.plugins.stern import bank_build as BB
    from pinball_decryptor.plugins.stern import bank_reuse as BR
    gr = tmp_path / "game_real"
    gr.write_bytes(b"\x7fELF" + b"\3" * 64)
    img = tmp_path / "image.bin"
    img.write_bytes(b"\4" * 256)
    song, mine = tmp_path / "song.wav", tmp_path / "mine.wav"
    song.write_bytes(b"RIFF" + b"\5" * 40)
    mine.write_bytes(b"RIFF" + b"\6" * 40)
    params = [{"idx": 5, "body_off": 0, "length": 100, "scale": 3},
              {"idx": 12, "body_off": 100, "length": 50, "scale": 2}]
    refs = {5: E._LEVEL_WAV + str(song), 6: 12}
    jobs = []
    for cat, wavs in ((1, {5: str(mine)}), (2, {6: str(mine)})):
        bank = tmp_path / ("image-sc%02d.bin" % cat)
        bank.write_bytes(bytes([cat]) * 512)
        jobs.append(types.SimpleNamespace(wavs=wavs, path=str(bank), places=[], cat=cat))
    monkeypatch.setattr(E, "_chain_print", [("chain-new", carried)])
    body = E._ChainBodyCache(str(tmp_path), str(gr), b"ident")
    olds = E._ChainResultCache(os.path.dirname(body.dir), body.carried_base if
                               isinstance(body.carried_base, str) else body.carried_base[-1],
                               "banks")
    for j in jobs:                          # what the earlier release kept
        key = BB.bank_key(olds, str(gr), str(img), j, params, set(), None, refs)
        own = BR.bank_own_key(olds, j, params, set(), None, refs)
        open(j.path + ".enc", "wb").write(b"encoded %d" % j.cat)
        olds.put(own, ([{"idx": j.cat}], 0x40), file_from=j.path + ".enc")
        olds.put(key, {"own": own})

    def no_run(*a, **k):
        raise AssertionError("a kept bank was encoded again")
    monkeypatch.setattr(BB, "_encode_banks_run", no_run)
    for _ in range(2):                      # and the build after keeps finding them
        for j in jobs:                      # each build stages the stock bank
            open(j.path, "wb").write(bytes([j.cat]) * 512)
        out = BR.encode_banks(str(gr), str(img), jobs, params, None, lambda *a: None,
                              level_refs=refs, body_cache=body)
        assert [r[0] for r in out] == [[{"idx": 1}], [{"idx": 2}]]
        assert [open(j.path, "rb").read() for j in jobs] == [b"encoded 1", b"encoded 2"]
