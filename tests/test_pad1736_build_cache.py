"""PAD-1736: a card build keeps each WHOLE chain encode (a sound bank of the
modes' own, image.bin's appended records) and replays it, with no firmware run,
when nothing it is made of changed."""
import os

import pytest

from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern import engine as E


class _BodyCache:
    """The build's per-record cache, as far as the result cache needs it."""

    def __init__(self, root):
        self.dir = os.path.join(root, ".write_cache", "chain")
        os.makedirs(self.dir, exist_ok=True)
        self.base_key = "card-and-encoder"
        self.used, self.hits = set(), 0


def _write(path, data):
    with open(path, "wb") as f:
        f.write(data)


def test_result_cache_round_trip_checks_the_file_and_prunes(tmp_path):
    c = E._ChainResultCache(str(tmp_path), "base", "banks")
    src = tmp_path / "bank.bin"
    _write(src, b"finished bank" * 1000)
    k = c.key("bank", 1, "abc")
    assert k != c.key("bank", 1, "abd")
    c.put(k, ([{"idx": 0}], 7), file_from=str(src))
    out = tmp_path / "out.bin"
    _write(out, b"staged")
    c2 = E._ChainResultCache(str(tmp_path), "base", "banks")
    assert c2.get(k, file_to=str(out)) == ([{"idx": 0}], 7)
    assert out.read_bytes() == src.read_bytes() and c2.hits == 1
    # a kept file that no longer matches its md5 is a miss, and the staged file stays
    with open(os.path.join(c2.dir, k + ".file"), "r+b") as f:
        f.write(b"X")
    _write(out, b"staged")
    c3 = E._ChainResultCache(str(tmp_path), "base", "banks")
    assert c3.get(k, file_to=str(out)) is None and out.read_bytes() == b"staged"
    # another card or encoder is another key
    assert E._ChainResultCache(str(tmp_path), "other", "banks").key("bank", 1, "abc") != k
    # what a build did not use goes
    c3.prune()
    assert os.listdir(c3.dir) == []


def _jobs(tmp_path, n=4):
    jobs = []
    for c in range(1, n + 1):
        wav = tmp_path / ("song%d.wav" % c)
        _write(wav, b"RIFF song %d" % c)
        bank = tmp_path / ("image-sc%02d.bin" % c)
        _write(bank, b"staged %d" % c)
        jobs.append(BB.BankJob(c, str(bank), [], {100 + c: str(wav)}))
    img = tmp_path / "image.bin"
    _write(img, b"image.bin")
    return jobs, str(img)


def _encoder(monkeypatch):
    runs = []

    def run(gr, img, jobs, params, np, log, loops=(), gains=None, level_refs=None,
            progress=None, cancel=None, body_cache=None, revalidate=None):
        runs.append(([j.cat for j in jobs], revalidate))
        out = []
        for j in jobs:
            with open(j.path, "ab") as f:
                f.write(b" + encoded")
            out.append(([{"idx": 0, "host": j.cat}], "rev"))
        return out
    monkeypatch.setattr(BB, "_encode_banks_run", run)
    return runs


def test_unchanged_banks_are_taken_whole_and_only_a_changed_one_is_encoded(
        tmp_path, monkeypatch):
    runs = _encoder(monkeypatch)
    proj = tmp_path / "proj"
    params = [{"idx": 1, "scale": 3}]
    logs = []
    jobs, img = _jobs(tmp_path)
    first = BB.encode_banks("gr", img, jobs, params, None, lambda m, lv="info": logs.append(m),
                            body_cache=_BodyCache(str(proj)))
    assert runs == [([1, 2, 3, 4], None)]
    finished = [open(j.path, "rb").read() for j in jobs]

    # the next build stages the same banks afresh: every one is taken whole
    jobs, img = _jobs(tmp_path)
    logs.clear()
    again = BB.encode_banks("gr", img, jobs, params, None, lambda m, lv="info": logs.append(m),
                            body_cache=_BodyCache(str(proj)))
    assert runs == [([1, 2, 3, 4], None)] and again == first
    assert [open(j.path, "rb").read() for j in jobs] == finished
    assert any("4 of 4" in m and "no firmware run" in m for m in logs)

    # one song changed: that bank alone is encoded, handed the kept stub
    jobs, img = _jobs(tmp_path)
    _write(jobs[2].wavs[103], b"RIFF a new song")
    BB.encode_banks("gr", img, jobs, params, None, lambda *a: None,
                    body_cache=_BodyCache(str(proj)))
    assert runs[-1] == ([3], "rev")


@pytest.mark.parametrize("change", ["loop", "gain", "ref", "image", "stock", "staged", "places"])
def test_anything_a_bank_is_made_of_changes_its_key(tmp_path, change):
    c = E._ChainResultCache(str(tmp_path / "proj"), "base", "banks")
    jobs, img = _jobs(tmp_path, n=1)
    job = jobs[0]
    ref_wav = tmp_path / "ref.wav"
    _write(ref_wav, b"reference")
    params = [{"idx": 1, "scale": 3}]
    refs = {101: E._LEVEL_WAV + str(ref_wav)}

    def key(loops=(), gains=None, params=params, job=job):
        c._img_md5 = c._stock = None
        return BB.bank_key(c, "gr", img, job, params, set(loops), gains, refs)
    k0 = key()
    assert k0 is not None and key() == k0
    if change == "loop":
        assert key(loops={101}) != k0
    elif change == "gain":
        assert key(gains={101: -3.0}) != k0
    elif change == "ref":
        _write(ref_wav, b"another reference")
        assert key() != k0
    elif change == "image":
        _write(img, b"another image.bin")
        assert key() != k0
    elif change == "stock":
        assert key(params=[{"idx": 1, "scale": 4}]) != k0
    elif change == "staged":
        _write(job.path, b"staged otherwise")
        assert key() != k0
    else:
        assert key(job=BB.BankJob(job.cat, job.path, [object()], job.wavs)) != k0


def test_no_project_folder_means_no_result_cache(tmp_path, monkeypatch):
    runs = _encoder(monkeypatch)
    jobs, img = _jobs(tmp_path, n=2)

    class NoDir:
        used, hits = set(), 0
    for body_cache in (None, NoDir()):
        BB.encode_banks("gr", img, jobs, [], None, lambda *a: None, body_cache=body_cache)
    assert runs == [([1, 2], None), ([1, 2], None)]


def test_image_chain_kept_whole_runs_no_firmware(tmp_path, monkeypatch):
    """image.bin's appended records: the second build of the same staged image.bin,
    table and sounds returns the first's result without booting an emulator."""
    from pinball_decryptor.plugins.stern.spike2 import emulator as EM
    from pinball_decryptor.plugins.stern.spike2 import parallel as PAR
    staged = tmp_path / "image.bin"
    _write(staged, b"staged image.bin")
    wav = tmp_path / "music.wav"
    _write(wav, b"RIFF music")
    params = [{"idx": 5, "scale": 3, "pred16": 0},
              {"idx": 2600, "grown": True, "shadows": 2540, "length": 9000}]
    proj = str(tmp_path / "proj")
    made = {}

    class Boom:
        def __init__(self, *a, **k):
            raise AssertionError("a firmware emulator was started")
    # first build: no kept result, so it reaches the emulators (stubbed to fail);
    # its result is put by hand as a finished walk would
    monkeypatch.setattr(EM, "Spike2Emu", Boom)
    monkeypatch.setattr(PAR, "start_block_pool", lambda *a, **k: None)
    body = _BodyCache(proj)
    with pytest.raises(AssertionError):
        E._chain_encode_appended("gr", str(staged), params, {2600: str(wav)}, None,
                                 lambda *a: None, loops={2600}, body_cache=body)
    rc = E._chain_result_cache(body, "image")
    keys = []
    orig_key = E._ChainResultCache.key

    def spy(self, *parts):
        k = orig_key(self, *parts)
        if parts and parts[0] == "image":
            keys.append(k)
        return k
    monkeypatch.setattr(E._ChainResultCache, "key", spy)
    with pytest.raises(AssertionError):
        E._chain_encode_appended("gr", str(staged), params, {2600: str(wav)}, None,
                                 lambda *a: None, loops={2600}, body_cache=body)
    made["value"] = ({0x1000: b"body"}, [dict(p) for p in params])
    rc.put(keys[-1], made["value"])
    logs = []
    got = E._chain_encode_appended("gr", str(staged), params, {2600: str(wav)}, None,
                                   lambda m, lv="info": logs.append(m), loops={2600},
                                   body_cache=_BodyCache(proj))
    assert got == made["value"]
    assert any("no firmware run" in m for m in logs)
    # another sound file, or the loop dropped: walked again
    for kw, change in (({"loops": {2600}}, lambda: _write(wav, b"RIFF other")),
                       ({"loops": set()}, lambda: _write(wav, b"RIFF music"))):
        change()
        with pytest.raises(AssertionError):
            E._chain_encode_appended("gr", str(staged), params, {2600: str(wav)}, None,
                                     lambda *a: None, body_cache=_BodyCache(proj), **kw)
