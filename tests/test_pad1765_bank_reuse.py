"""PAD-1765: one changed mode costs a build one or two sound banks, not all of them.

A bank is kept by what it is made of (not by the card around it) and checked again on
the new card; each file keeps the host record and the bank the build before gave it; and
the audio caches' key no longer follows the folder the app runs from or the card's size."""
import os
import types

import pytest

from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern import bank_reuse as BR
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB


class _BodyCache:
    def __init__(self, root):
        self.dir = os.path.join(root, ".write_cache", "chain")
        os.makedirs(self.dir, exist_ok=True)
        self.base_key = "card-and-encoder"
        self.used, self.hits = set(), 0


def _write(path, data):
    with open(path, "wb") as f:
        f.write(data)


# ---- which sounds share a bank -----------------------------------------------------------
def _unit(idx, size):
    return SB.BankUnit([SB.BankEdit(idx, None, 0, size, size)])


def _idents(banks):
    return [[BR.unit_ident(u) for u in b] for b in banks]


def test_one_more_sound_changes_one_bank_and_keeps_the_rest():
    limit = 1_000_000
    sizes = {1: 600_000, 2: 500_000, 3: 380_000, 4: 300_000, 5: 250_000, 6: 200_000}
    units = [_unit(i, n) for i, n in sizes.items()]
    was = _idents(SB.split_units(units, limit=limit))
    # one more, bigger than most: packed afresh it moves the others along
    more = units + [_unit(7, 450_000)]
    fresh = _idents(SB.split_units(more, limit=limit))
    assert sum(1 for b in was if b not in fresh) >= 2
    kept = _idents(BR.split_units_kept(more, was, limit=limit))
    assert sorted(i for b in kept for (i,) in b) == [1, 2, 3, 4, 5, 6, 7]
    changed = [b for b in kept if b not in was]
    assert len(changed) == 1 and (7,) in changed[0]
    assert all(SB.unit_bytes(b) <= limit for b in BR.split_units_kept(more, was, limit=limit))


def test_a_sound_that_left_leaves_the_other_banks_alone():
    limit = 1_000_000
    units = [_unit(i, n) for i, n in ((1, 600_000), (2, 500_000), (3, 380_000),
                                      (4, 300_000), (5, 250_000))]
    was = _idents(SB.split_units(units, limit=limit))
    less = [u for u in units if BR.unit_ident(u) != (3,)]
    kept = _idents(BR.split_units_kept(less, was, limit=limit))
    assert sum(1 for b in kept if b not in was) <= 1
    assert sorted(i for b in kept for (i,) in b) == [1, 2, 4, 5]


def test_kept_members_that_no_longer_fit_are_placed_again():
    limit = 1_000_000
    was = [[(1,), (2,)]]
    grown = [_unit(1, 700_000), _unit(2, 700_000)]
    banks = BR.split_units_kept(grown, was, limit=limit)
    assert len(banks) == 2 and all(SB.unit_bytes(b) <= limit for b in banks)
    # nothing kept: every unit is placed, none twice
    banks = BR.split_units_kept(grown, None, limit=limit)
    assert sorted(i for b in _idents(banks) for (i,) in b) == [1, 2]


# ---- the kept banks ----------------------------------------------------------------------
def _jobs(tmp_path, cats=(1, 2, 3, 4), image=b"image.bin"):
    jobs = []
    for n, c in enumerate(cats, 1):
        wav = tmp_path / ("song%d.wav" % n)
        if not wav.exists():
            _write(wav, b"RIFF song %d" % n)
        bank = tmp_path / ("image-sc%02d.bin" % c)
        _write(bank, b"staged %d" % n)
        jobs.append(BB.BankJob(c, str(bank), [], {100 + n: str(wav)}))
    img = tmp_path / "image.bin"
    _write(img, image)
    return jobs, str(img)


@pytest.fixture
def fakes(monkeypatch):
    """The firmware's part of an encode and of a check, counted."""
    f = types.SimpleNamespace(runs=[], checks=[], bad=set())

    def run(gr, img, jobs, params, np, log, loops=(), gains=None, level_refs=None,
            progress=None, cancel=None, body_cache=None, revalidate=None):
        f.runs.append([j.cat for j in jobs])
        out = []
        for j in jobs:
            with open(j.path, "ab") as fh:
                fh.write(b" + encoded")
            out.append(([{"idx": 0, "host": sorted(j.wavs)[0]}], "rev"))
        return out

    def recheck(gr, img, jobs, cands, rev, log, cancel=None):
        f.checks.append(sorted(jobs[i].cat for i in cands))
        return {i: "rev" for i in cands if jobs[i].cat not in f.bad}
    monkeypatch.setattr(BB, "_encode_banks_run", run)
    monkeypatch.setattr(BR, "_recheck_banks", recheck)
    monkeypatch.setattr(BB, "known_revalidate", lambda gr, img: "rev")
    return f


def _build(tmp_path, jobs, img, logs=None):
    logs = [] if logs is None else logs
    return BR.encode_banks("gr", img, jobs, [{"idx": 1, "scale": 3}], None,
                           lambda m, lv="info": logs.append(m),
                           body_cache=_BodyCache(str(tmp_path / "proj")))


def test_a_changed_card_keeps_every_bank_it_did_not_change(tmp_path, fakes):
    jobs, img = _jobs(tmp_path)
    first = _build(tmp_path, jobs, img)
    assert fakes.runs == [[1, 2, 3, 4]] and fakes.checks == []
    finished = [open(j.path, "rb").read() for j in jobs]

    # the same card again: used as they are, nothing checked
    jobs, img = _jobs(tmp_path)
    logs = []
    assert _build(tmp_path, jobs, img, logs) == first
    assert fakes.runs == [[1, 2, 3, 4]] and fakes.checks == []
    assert any("4 of 4" in m and "no firmware run" in m for m in logs)

    # a mode more: image.bin differs and the banks have other numbers.  None is encoded:
    # each is checked on the new image.bin and used
    jobs, img = _jobs(tmp_path, cats=(2, 3, 4, 5), image=b"image.bin with a mode more")
    logs = []
    again = _build(tmp_path, jobs, img, logs)
    assert fakes.runs == [[1, 2, 3, 4]] and fakes.checks == [[2, 3, 4, 5]]
    assert [r[0] for r in again] == [r[0] for r in first]
    assert [open(j.path, "rb").read() for j in jobs] == finished
    assert not [n for n in os.listdir(str(tmp_path)) if n.endswith(".kept")]
    assert any("Checked again" in m and "4 of 4" in m for m in logs)

    # and that card again needs no check
    jobs, img = _jobs(tmp_path, cats=(2, 3, 4, 5), image=b"image.bin with a mode more")
    _build(tmp_path, jobs, img)
    assert fakes.runs == [[1, 2, 3, 4]] and fakes.checks == [[2, 3, 4, 5]]


def test_only_the_bank_with_the_changed_song_is_encoded(tmp_path, fakes):
    jobs, img = _jobs(tmp_path)
    _build(tmp_path, jobs, img)
    _write(tmp_path / "song3.wav", b"RIFF a new song")
    jobs, img = _jobs(tmp_path, image=b"another image.bin")
    _build(tmp_path, jobs, img)
    assert fakes.runs == [[1, 2, 3, 4], [3]] and fakes.checks == [[1, 2, 4]]


def test_a_kept_bank_that_fails_its_check_is_encoded_again(tmp_path, fakes):
    jobs, img = _jobs(tmp_path)
    _build(tmp_path, jobs, img)
    fakes.bad = {2}
    jobs, img = _jobs(tmp_path, image=b"another image.bin")
    staged = open(jobs[1].path, "rb").read()
    _build(tmp_path, jobs, img)
    assert fakes.runs == [[1, 2, 3, 4], [2]]
    # encoded from the staged file, never from the copy that failed
    assert open(jobs[1].path, "rb").read() == staged + b" + encoded"
    assert not [n for n in os.listdir(str(tmp_path)) if n.endswith(".kept")]


def test_no_project_folder_encodes_everything(tmp_path, fakes):
    jobs, img = _jobs(tmp_path)
    BR.encode_banks("gr", img, jobs, [], None, lambda *a: None, body_cache=None)
    BR.encode_banks("gr", img, jobs, [], None, lambda *a: None, body_cache=None)
    assert fakes.runs == [[1, 2, 3, 4], [1, 2, 3, 4]] and fakes.checks == []


def test_a_banks_own_key_is_what_it_is_made_of(tmp_path):
    c = E._ChainResultCache(str(tmp_path / "proj"), "base", "banks")
    jobs, img = _jobs(tmp_path, cats=(1,))
    job = jobs[0]
    params = [{"idx": 101, "scale": 3}, {"idx": 7, "scale": 1}, {"idx": 8, "scale": 1}]

    def key(job=job, params=params, loops=(), gains=None, refs=None):
        return BR.bank_own_key(c, job, params, set(loops), gains, refs)
    k0 = key()
    assert k0 is not None and key() == k0
    # the card around it: another number, another image.bin, another record's row
    assert key(job=BB.BankJob(9, job.path, [], job.wavs)) == k0
    _write(img, b"another image.bin")
    assert key(params=[params[0], {"idx": 7, "scale": 5}, params[2]]) == k0
    # the bank itself
    assert key(loops={101}) != k0
    assert key(gains={101: -3.0}) != k0
    assert key(params=[{"idx": 101, "scale": 4}] + params[1:]) != k0
    assert key(refs={101: 8}) != k0
    assert key(refs={101: 8}) != key(refs={101: 8},
                                     params=params[:2] + [{"idx": 8, "scale": 2}])
    assert key(job=BB.BankJob(1, job.path, [object()], job.wavs)) != k0
    _write(job.wavs[101], b"RIFF another song")
    k1 = key()
    assert k1 != k0
    _write(job.path, b"staged otherwise")
    assert key() != k1


def test_a_check_holds_every_field_a_derive_reads():
    row = {"idx": 5, "body_off": 64, "length": 900, "scale": 2, "chan": 1,
           "_rawobj": b"\x01" * 0x30, "identity": b"id", "key0": 3, "findkey": 9,
           "host": 77, "grown": True}
    assert BR._rows_same([row], [dict(row, host=1, grown=False)])
    assert BR._rows_same([row], [dict(row, _rawobj=b"\x01" * 0x20 + b"\x02" * 0x10)])
    for f, v in (("findkey", 10), ("length", 901), ("body_off", 80), ("scale", 3),
                 ("_rawobj", b"\x02" * 0x30)):
        assert not BR._rows_same([row], [dict(row, **{f: v})]), f
    assert not BR._rows_same([row], [row, row])


# ---- each file keeps its host --------------------------------------------------------------
def _plan(tmp_path, monkeypatch):
    monkeypatch.delenv("PAD_STERN_AUDIO_CACHE", raising=False)
    E._sound_plan_begin(str(tmp_path))


def test_the_plan_is_kept_in_the_project_and_read_by_the_next_build(tmp_path, monkeypatch):
    _plan(tmp_path, monkeypatch)
    try:
        assert E._host_kept("a") is None and E._hosts_held("a") == set()
        E._host_note("a", 10)
        E._host_note("b", 11, request="song")
        E._SOUND_PLAN.now["banks"] = [[[10], [11]]]
        E._sound_plan_save()
        E._sound_plan_begin(str(tmp_path))
        assert E._host_kept("a") == [None, 10] and E._host_kept("b") == ["song", 11]
        assert E._hosts_held("a") == {11} and E._hosts_held("new") == {10, 11}
        assert E._SOUND_PLAN.prev["banks"] == [[[10], [11]]]
        # a round starts this build's choices again, never the last build's
        E._host_note("c", 12)
        E._sound_plan_round()
        assert E._SOUND_PLAN.now == {"hosts": {}, "banks": []} and E._host_kept("a")
        # the cache switched off: nothing read, nothing kept
        monkeypatch.setenv("PAD_STERN_AUDIO_CACHE", "0")
        E._sound_plan_begin(str(tmp_path))
        assert E._host_kept("a") is None
        E._host_note("z", 1)
        E._sound_plan_save()
    finally:
        E._sound_plan_end()
    monkeypatch.delenv("PAD_STERN_AUDIO_CACHE")
    E._sound_plan_begin(str(tmp_path))
    try:
        assert E._host_kept("z") is None and E._host_kept("a") == [None, 10]
    finally:
        E._sound_plan_end()
    # outside a build nothing is kept and nothing fails
    assert E._host_kept("a") is None and E._hosts_held("a") == set()
    E._host_note("a", 1)
    E._sound_plan_save()


def test_a_file_keeps_its_host_and_a_new_file_takes_none_of_the_others(tmp_path, monkeypatch):
    params = [{"idx": i, "length": n, "chan": 2, "findkey": 1}
              for i, n in ((10, 100), (11, 80), (12, 60), (13, 40))]
    slot = {"idx": 1, "chan": 2}
    # afresh: the longest record no longer than the file
    assert E._sound_mode_host(params, slot, 100, {}, set(), ident="new") == 10
    _plan(tmp_path, monkeypatch)
    try:
        E._host_note("a", 11)
        E._host_note("b", 10)
        E._sound_plan_save()
        E._sound_plan_begin(str(tmp_path))
        # the file the last build gave 11 has it again, though 10 is longer and free
        assert E._sound_mode_host(params, slot, 100, {}, set(), ident="a") == 11
        # a new file leaves 10 and 11 to the files that had them
        assert E._sound_mode_host(params, slot, 100, {}, set(), ident="new") == 12
        # unless no other record will do
        assert E._sound_mode_host(params[:2], slot, 100, {}, set(), ident="new") == 10
        # a kept host that is taken, edited or now too long is not kept
        assert E._sound_mode_host(params, slot, 100, {}, {11}, ident="a") == 12
        assert E._sound_mode_host(params, slot, 100, {11: "x"}, set(), ident="a") == 12
        assert E._sound_mode_host(params, slot, 70, {}, set(), ident="a") == 12
    finally:
        E._sound_plan_end()


# ---- the audio caches' key -----------------------------------------------------------------
_SRC = '''
import os
_SCALE = 3


def _encode(x):
    return x * _SCALE, os.path.dirname(__file__), __name__
'''


def _module(path):
    m = types.ModuleType("pad1765_fake")
    m.__file__ = path
    exec(compile(_SRC, "pad1765_fake.py", "exec"), m.__dict__)
    return m


def test_the_encoder_fingerprint_does_not_follow_the_folder_the_app_runs_from():
    a = E._code_closure_digest(_module(r"C:\Program Files\App\engine.py"), ["_encode"])
    b = E._code_closure_digest(_module("/home/someone/work/tickets/PAD-1/engine.py"),
                               ["_encode"])
    assert a == b
    m = _module("x.py")
    m._SCALE = 4
    assert E._code_closure_digest(m, ["_encode"]) != a


def test_the_cards_size_and_the_previews_folder_are_not_part_of_a_sounds_key(
        tmp_path, monkeypatch):
    gr = tmp_path / "game_real"
    gr.write_bytes(b"\x7fELF" + b"\0" * 64)
    for k in ("PAD_STERN_CARD_SIZE", "PAD_STERN_PREVIEW_DIR", "PAD_STERN_AUDIO_RAW"):
        monkeypatch.delenv(k, raising=False)
    a = E._audio_cache_base_key(str(gr), b"ident")
    monkeypatch.setenv("PAD_STERN_CARD_SIZE", "32G")
    monkeypatch.setenv("PAD_STERN_PREVIEW_DIR", r"C:\out\my card previews")
    assert E._audio_cache_base_key(str(gr), b"ident") == a
    # an option that shapes an encode still is
    monkeypatch.setenv("PAD_STERN_AUDIO_RAW", "1")
    assert E._audio_cache_base_key(str(gr), b"ident") != a
