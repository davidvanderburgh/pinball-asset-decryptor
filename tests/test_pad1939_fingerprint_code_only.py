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


# ---- the chain caches follow the chain encode's own code ----------------------------------
def _swap(monkeypatch, module, name, src):
    """*module*.*name* replaced by the function *src* compiled in that module's globals."""
    ns = {}
    exec(compile(src, module.__file__, "exec"), vars(module), ns)
    fn = types.FunctionType(ns[name].__code__, vars(module), name)
    monkeypatch.setattr(module, name, fn)


def _fresh():
    E._chain_print[:] = []
    E._encoder_print[:] = []
    return E._audio_chain_fingerprint(), E._audio_encoder_fingerprint()


def test_bank_layout_code_leaves_the_chain_fingerprint_alone(monkeypatch):
    chain, whole = _fresh()
    assert chain.startswith("chain-") and whole.startswith("enc-")
    # the music-mode descriptor work of v1.718.0 / v1.720.4 was in code like this
    _swap(monkeypatch, E, "_build_sound_banks",
          "def _build_sound_banks(*a, **k):\n    return 'laid out another way'\n")
    chain2, whole2 = _fresh()
    assert whole2 != whole
    assert chain2 == chain
    E._chain_print[:] = []
    E._encoder_print[:] = []


def test_chain_encode_code_moves_the_chain_fingerprint(monkeypatch):
    from pinball_decryptor.plugins.stern import bank_build
    chain, _ = _fresh()
    _swap(monkeypatch, bank_build, "verify_bank",
          "def verify_bank(*a, **k):\n    return 'checked another way'\n")
    assert _fresh()[0] != chain
    monkeypatch.undo()
    assert _fresh()[0] == chain
    _swap(monkeypatch, E, "_chain_encoded",
          "def _chain_encoded(*a, **k):\n    return 'encoded another way'\n")
    assert _fresh()[0] != chain
    E._chain_print[:] = []
    E._encoder_print[:] = []


def test_the_chain_fingerprint_never_reaches_the_bank_layout():
    from pinball_decryptor.plugins.stern import bank_build
    reached = set()
    E._code_closure_digest(bank_build, E._BANK_ENCODE_ROOTS, reached)
    g = vars(E)
    roots = set(E._AUDIO_CHAIN_ROOTS) | {n for n in reached if isinstance(
        g.get(n), (types.FunctionType, type)) and g[n].__module__ == E.__name__}
    E._code_closure_digest(E, sorted(roots), reached)
    for name in ("_build_sound_banks", "_mode_descriptor_table", "_bank_mode_descs",
                 "_repoint_descriptors", "compose_descriptor", "write_bank_tables",
                 "plan_spill", "stage_bank"):
        assert name not in reached, name


def test_the_chain_body_cache_is_keyed_on_the_chain_fingerprint(tmp_path):
    gr = tmp_path / "game_real"
    gr.write_bytes(b"\x7fELF" + b"\0" * 64)
    c = E._ChainBodyCache(str(tmp_path), str(gr), b"ident")
    assert c.base_key == E._audio_cache_base_key(str(gr), b"ident",
                                                 E._audio_chain_fingerprint())
    assert c.base_key != E._audio_cache_base_key(str(gr), b"ident")


# ---- the spike2 codec counts by the part of it the chain reaches -------------------------
def _code_part(here):
    from pinball_decryptor.core.code_digest import reached_code_digests
    from pinball_decryptor.plugins.stern import bank_build
    return E._audio_chain_code_part(E, bank_build, str(here), reached_code_digests, types)


def _spike2_copy(tmp_path):
    import os
    import shutil
    src = os.path.join(os.path.dirname(E.__file__), "spike2")
    shutil.copytree(src, str(tmp_path / "spike2"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.so", "*.pyd"))
    return tmp_path


def _append(path, text):
    with open(str(path), "a", encoding="utf-8") as f:
        f.write("\n\n" + text)


def test_an_extract_only_edit_leaves_the_chain_key_alone(tmp_path):
    # v1.736.1 changed nothing but Extract's progress in spike2/category.py, and
    # a Godzilla project encoded its 50 banks of modes' music again: 56 minutes
    here = _spike2_copy(tmp_path)
    before = _code_part(here)
    _append(here / "spike2" / "category.py",
            "def extract_category_audio_parallel(*a, progress_bytes=None, **k):\n"
            "    return 'reports its progress another way'\n")
    assert _code_part(here) == before


def test_codec_code_the_chain_runs_moves_the_chain_key(tmp_path):
    here = _spike2_copy(tmp_path)
    before = _code_part(here)
    _append(here / "spike2" / "codec.py",
            "def decode_word(*a, **k):\n    return 'decoded another way'\n")
    assert _code_part(here) != before


def test_a_new_module_constant_of_the_codec_moves_the_chain_key(tmp_path):
    here = _spike2_copy(tmp_path)
    before = _code_part(here)
    _append(here / "spike2" / "codec.py", "SOMETHING_NEW = 3\n")
    assert _code_part(here) != before


def test_cache_plumbing_leaves_the_chain_key_alone(monkeypatch):
    chain, _ = _fresh()
    _swap(monkeypatch, E, "_audio_cache_base_key",
          "def _audio_cache_base_key(*a, **k):\n    return 'keyed another way'\n")
    _swap(monkeypatch, E, "_chain_result_cache",
          "def _chain_result_cache(*a, **k):\n    return None\n")
    monkeypatch.setattr(E._ChainBodyCache, "prune", lambda self: None)
    assert _fresh()[0] == chain
    E._chain_print[:] = []
    E._encoder_print[:] = []


def test_the_carried_key_rebuilds_the_released_rule():
    # the code part of v1.736.1 to v1.779.0's key, kept for code that encodes the same
    import hashlib
    for tail_sha, old in E._CHAIN_KEY_CARRIED.items():
        assert len(tail_sha) == 40
        if not isinstance(old, tuple):
            continue                    # PAD-2063: a release before under this rule
        files, bank, me = old
        assert len(bank) == 32 and len(me) == 32
        assert [r for r, _ in files] == [r for r in E._AUDIO_ENCODER_MODULES
                                         if r.startswith("spike2/")
                                         and r not in ("spike2/batch.py",       # PAD-2451, later
                                                       "spike2/lanes.py")]     # PAD-2598
    E._chain_print[:] = []
    key, carried = E._audio_chain_fingerprints()
    E._chain_print[:] = []
    assert key.startswith("chain-")
    assert carried is None or (all(c.startswith("chain-") for c in carried)
                               and key not in carried)


def _carried_body_cache(tmp_path, monkeypatch):
    gr = tmp_path / "game_real"
    gr.write_bytes(b"\x7fELF" + b"\0" * 64)
    monkeypatch.setattr(E, "_chain_print", [("chain-new", "chain-old")])
    return E._ChainBodyCache(str(tmp_path), str(gr), b"ident")


def test_the_body_cache_takes_an_entry_kept_under_the_carried_key(tmp_path, monkeypatch):
    import os
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF" + b"\1" * 40)
    c = _carried_body_cache(tmp_path, monkeypatch)
    assert c.carried_base and c.carried_base != c.base_key
    k = c.key("bank3", {"rate": 1}, b"\0" * 8, str(wav), 1.5, True)
    assert k.carried and k.carried != k
    # what the released app kept: the same entry under its own key
    old = E._ChainBodyCache.__new__(E._ChainBodyCache)
    old.dir, old.used, old.hits = c.dir, set(), 0
    old.put(k.carried, 12, b"encoded")
    assert c.get(k) == (12, b"encoded")
    assert os.path.exists(os.path.join(c.dir, k + ".bin"))
    assert not os.path.exists(os.path.join(c.dir, k.carried + ".bin"))
    c.prune()
    assert c.get(k) == (12, b"encoded")


def test_the_result_cache_takes_an_entry_kept_under_the_carried_key(tmp_path, monkeypatch):
    body = _carried_body_cache(tmp_path, monkeypatch)
    c = E._chain_result_cache(body, "banks")
    assert c.carried_base == body.carried_base
    k = c.key("bank", 1, "abc")
    kept = tmp_path / "kept.bin"
    kept.write_bytes(b"bank bytes")
    old = E._ChainResultCache(str(tmp_path / ".write_cache"), body.carried_base, "banks")
    assert old.key("bank", 1, "abc") == k.carried
    old.put(k.carried, {"n": 3}, str(kept))
    out = tmp_path / "out.bin"
    assert c.get(k, str(out)) == {"n": 3}
    assert out.read_bytes() == b"bank bytes"
    c.prune()
    assert E._chain_result_cache(body, "banks").get(c.key("bank", 1, "abc")) == {"n": 3}


def test_without_a_carried_key_nothing_else_is_looked_for(tmp_path, monkeypatch):
    gr = tmp_path / "game_real"
    gr.write_bytes(b"\x7fELF" + b"\0" * 64)
    monkeypatch.setattr(E, "_chain_print", [("chain-new", None)])
    c = E._ChainBodyCache(str(tmp_path), str(gr), b"ident")
    assert c.carried_base is None
    assert c.key("image", {}, b"", str(gr)).carried is None


# ---- the music mode loudness check is kept per file --------------------------------------
def _room_rig(tmp_path, monkeypatch):
    import numpy as np
    from pinball_decryptor.plugins.stern.spike2 import emulator as EM
    gr = tmp_path / "game_real"
    gr.write_bytes(b"\x7fELF" + b"\0" * 64)
    img = tmp_path / "image.bin"
    img.write_bytes(b"\1" * 4096)
    wavs = {}
    for host in (5, 6):
        w = tmp_path / ("m%d.wav" % host)
        w.write_bytes(b"RIFF" + bytes([host]) * 64)
        wavs[host] = str(w)
    boots, measured = [], []

    class FakeEmu:
        def __init__(self, *a):
            boots.append(a)

        def close(self):
            pass

    monkeypatch.setattr(EM, "Spike2Emu", FakeEmu)
    monkeypatch.setattr(E, "_match_loudness_enabled", lambda: True)
    monkeypatch.setattr(E, "_port_moves_voices", lambda prof, elf: True)

    def measure(emu, byidx, p, ref, wav, loop, total, np):
        measured.append(wav)
        return 4.0
    monkeypatch.setattr(E, "_mode_room_db", measure)
    params = [{"idx": 5, "chan": 1}, {"idx": 6, "chan": 2}]
    used = [{"host": 5, "slot": 5, "mode": 1}, {"host": 6, "slot": 6, "mode": 2}]
    logs = []

    def run(**kw):
        return E._mode_room_steps(str(gr), str(img), params, used, wavs, {}, {1: 0, 2: 0}, set(),
                                  object(), np, lambda m, *a: logs.append(m), assets_dir=str(tmp_path), **kw)
    return run, boots, measured, wavs


def test_the_music_mode_room_is_measured_once_and_kept(tmp_path, monkeypatch):
    run, boots, measured, wavs = _room_rig(tmp_path, monkeypatch)
    first = run()
    assert first and len(measured) == 2 and len(boots) == 1
    assert (tmp_path / ".write_cache" / "mode_room.json").exists()
    del measured[:], boots[:]
    assert run() == first
    assert measured == [] and boots == []                # nothing measured, no emulator booted


def test_the_room_kept_by_an_earlier_release_that_encodes_the_same_is_used(tmp_path, monkeypatch):
    """PAD-2678: 102 files were measured again, 9.5 minutes, in the first build after an update whose encoder gives
    the same: the encoded songs were kept under the carried fingerprints and the measures were not."""
    run, boots, measured, wavs = _room_rig(tmp_path, monkeypatch)
    monkeypatch.setattr(E, "_audio_chain_fingerprints", lambda: ("chain-old", None))
    first = run()
    del measured[:], boots[:]
    monkeypatch.setattr(E, "_audio_chain_fingerprints", lambda: ("chain-new", ("chain-mid", "chain-old")))
    assert run() == first
    assert measured == [] and boots == []
    # kept again under this release's own fingerprint
    monkeypatch.setattr(E, "_audio_chain_fingerprints", lambda: ("chain-new", None))
    assert run() == first and measured == []
    # an encoder that gives something else measures again
    monkeypatch.setattr(E, "_audio_chain_fingerprints", lambda: ("chain-other", None))
    run()
    assert len(measured) == 2


def test_only_the_files_that_are_measured_are_counted(tmp_path, monkeypatch):
    run, boots, measured, wavs = _room_rig(tmp_path, monkeypatch)
    said = []
    run(measuring=lambda i, n: said.append((i, n)))
    assert said == [(0, 2), (1, 2), (2, 2)]
    del said[:]
    run(measuring=lambda i, n: said.append((i, n)))
    assert said == []                                    # all kept: the build never names the step


def test_a_changed_music_mode_file_is_measured_again(tmp_path, monkeypatch):
    import os
    import time
    run, boots, measured, wavs = _room_rig(tmp_path, monkeypatch)
    run()
    del measured[:], boots[:]
    with open(wavs[6], "ab") as f:
        f.write(b"more")
    t = time.time() + 5
    os.utime(wavs[6], (t, t))
    run()
    assert measured == [wavs[6]] and len(boots) == 1


def test_the_room_cache_stays_out_when_the_audio_caches_are_off(tmp_path, monkeypatch):
    run, boots, measured, wavs = _room_rig(tmp_path, monkeypatch)
    monkeypatch.setenv("PAD_STERN_AUDIO_CACHE", "0")
    run()
    run()
    assert len(measured) == 4
    assert not (tmp_path / ".write_cache" / "mode_room.json").exists()


# ---- attract item clips are converted once, not every build ------------------------------
def _attract_rig(tmp_path, monkeypatch):
    from pinball_decryptor.core import video_slots as VS
    from pinball_decryptor.plugins.stern import attract_items as AI
    proj = tmp_path / "proj"
    (proj / "video").mkdir(parents=True)
    (proj / "video" / "attract.mp4").write_bytes(b"\0" * 4096)
    src = tmp_path / "making-of.mp4"
    src.write_bytes(b"\1" * 8192)
    made = []

    def stage(target, rep, **k):
        made.append(rep)
        with open(target.abs_path, "wb") as f:
            f.write(b"\2" * 2048)
        return True, ""
    monkeypatch.setattr(VS, "stage_replacement", stage)
    monkeypatch.setattr(VS, "_clip_bitrate", lambda p: 2500000)
    out = proj / AI.CACHE_DIR / "item1.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)

    def run():
        return AI._stage(str(proj), "video/attract.mp4", None, str(src), str(out))
    return run, made, src, out


def test_an_attract_clip_is_converted_once(tmp_path, monkeypatch):
    run, made, src, out = _attract_rig(tmp_path, monkeypatch)
    assert run() == str(out) and len(made) == 1
    assert run() == str(out) and len(made) == 1          # the next build keeps it


def test_an_attract_clip_kept_at_another_size_is_made_again(tmp_path, monkeypatch):
    """PAD-2680: clips an older build made at a bigger replacement's size stayed on every card after it."""
    from types import SimpleNamespace
    from pinball_decryptor.core import video as V
    from pinball_decryptor.plugins.stern import attract_items as AI
    _run, made, src, out = _attract_rig(tmp_path, monkeypatch)
    slot = SimpleNamespace(width=1360, height=768)
    real = {"size": (1794, 1012)}
    monkeypatch.setattr(V, "detect_video_info", lambda p: SimpleNamespace(width=real["size"][0],
                                                                          height=real["size"][1]))

    def run():
        return AI._stage(str(tmp_path / "proj"), "video/attract.mp4", slot, str(src), str(out))
    run()
    run()
    assert len(made) == 2                                # the kept clip is too big: made again
    real["size"] = (1360, 768)
    run()
    assert len(made) == 2                                # the right size: kept


def test_a_changed_attract_clip_is_converted_again(tmp_path, monkeypatch):
    import os
    import time
    run, made, src, out = _attract_rig(tmp_path, monkeypatch)
    run()
    src.write_bytes(b"\3" * 9000)
    t = time.time() + 5
    os.utime(str(src), (t, t))
    run()
    assert len(made) == 2
    out.write_bytes(b"something else")                   # the made file touched: made again
    run()
    assert len(made) == 3


# ---- the co-op clips are kept between builds --------------------------------------------------------------------------

def _coop_make(made, calls, tag=b"clip"):
    def make():
        calls.append(made)
        with open(made, "wb") as f:
            f.write(tag)
    return make


def test_a_coop_clip_is_made_once_and_then_kept(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_write as MW
    monkeypatch.delenv("PAD_STERN_AUDIO_CACHE", raising=False)
    project, scratch = tmp_path / "proj", tmp_path / "scratch"
    project.mkdir(), scratch.mkdir()
    src = project / "intro.mp4"
    src.write_bytes(b"video one")
    made, calls = str(scratch / "PadCoopIntro.mp4"), []
    MW._coop_kept(str(project), made, [str(src)], ("intro", 1360, 768, "ffmpeg"), _coop_make(made, calls, b"A"))
    os.remove(made)
    MW._coop_kept(str(project), made, [str(src)], ("intro", 1360, 768, "ffmpeg"), _coop_make(made, calls, b"B"))
    assert len(calls) == 1 and open(made, "rb").read() == b"A"
    src.write_bytes(b"video two")                                       # a new video: made again
    MW._coop_kept(str(project), made, [str(src)], ("intro", 1360, 768, "ffmpeg"), _coop_make(made, calls, b"C"))
    assert len(calls) == 2 and open(made, "rb").read() == b"C"
    MW._coop_kept(str(project), made, [str(src)], ("intro", 1280, 720, "ffmpeg"), _coop_make(made, calls, b"D"))
    assert len(calls) == 3                                              # another frame size: made again


def test_a_coop_clip_is_not_kept_without_a_project_or_with_the_cache_off(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_write as MW
    project = tmp_path / "proj"
    project.mkdir()
    made, calls = str(tmp_path / "PadCoopClip1.mp4"), []
    for _ in range(2):
        MW._coop_kept("", made, [], ("window",), _coop_make(made, calls))
    monkeypatch.setenv("PAD_STERN_AUDIO_CACHE", "0")
    for _ in range(2):
        MW._coop_kept(str(project), made, [], ("window",), _coop_make(made, calls))
    assert len(calls) == 4 and not (project / ".write_cache").exists()
