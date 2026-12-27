"""PAD-2482: every maker's Write carries the project in its card or update, and Extract gives it back."""
import gzip
import hashlib
import json
import os
import tarfile
import types
import wave
import zipfile

import pytest

from pinball_decryptor.core import project_bundle as PB, project_carrier as PC, staged_changes, title_modes as TM
from pinball_decryptor.core.checksums import generate_checksums, read_baseline_any
from pinball_decryptor.plugins.cgc import pipeline as CGC
from tests import synthetic
from tests._runner import run_pipeline_sync
from tests.test_cgc_mac_portable import _HAVE as CGC_HAVE, _build_installer, _extract as _cgc_extract, _run as _cgc_run
from tests.test_pad2220_cgc_direct_card import _build_direct_card
from tests.test_pad2363_title_modes import CAPS, MINE, pcs, storm  # noqa: F401

NOP = dict(log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None, progress_cb=lambda *a, **k: None,
           done_cb=lambda *a, **k: None)
SETTING = {"score_colors": {"1": "#ff0000"}}

#: maker, how its original is made, the file name of what Write makes
MAKERS = {
    "ap": ("ap", lambda d: synthetic.make_ap_aes_pkg(d / "houdini-gamecode_99.01.01.pkg"), "out.pkg"),
    "dp": ("dp", lambda d: synthetic.make_tbl_zip(d / "TBL-v1.00.zip", version="1.00"), "TBL-v1.01.zip"),
    "pb": ("pb", lambda d: synthetic.make_pb_upd(d / "abba.upd", game_key="abba"), "out.upd"),
    "spooky-targz": ("spooky", lambda d: synthetic.make_spooky_targz(d / "2025.12.19.ed"), "2025.12.20.ed"),
    "spooky-tar": ("spooky", lambda d: synthetic.make_spooky_plain_tar(d / "2025.12.19.looney"), "2025.12.20.looney"),
    "spooky-p3": ("spooky", lambda d: synthetic.make_spooky_p3_zip(d / "Jetsons_Code.zip"), "Jetsons_out.zip"),
    "spooky-pkg": ("spooky", lambda d: synthetic.make_spooky_aes_pkg(d / "rm-gamecode-test.pkg"), "rm-gamecode-2.pkg"),
    "fh2": ("pedretti", lambda d: synthetic.make_fh2_code(d / "pinball-fh2-10.code"), "pinball-fh2-11.code"),
    "totan": ("pedretti", lambda d: synthetic.make_totan_zip(d / "totan.zip"), "totan_out.zip"),
}
every = pytest.mark.parametrize("which", list(MAKERS))


class Maker:
    def __init__(self, by_key, which, tmp):
        self.key, make, self.out_name = MAKERS[which]
        self.mfr, self.tmp, self.logs = by_key[self.key], tmp, []
        (tmp / "in").mkdir()
        self.src = make(tmp / "in")

    def extract(self, path, name):
        out = self.tmp / name
        out.mkdir(exist_ok=True)
        r = run_pipeline_sync(self.mfr.make_extract_pipeline(str(path), str(out), **NOP))
        assert r.success, r.log_text()
        return out

    def write(self, project, name, original=None):
        original = original or self.src
        d = self.tmp / name
        d.mkdir()
        p = self.mfr.make_write_pipeline(str(original), str(project), str(d / self.out_name), **NOP)
        p.carry = PC.Carrier(str(project), self.mfr, source=str(original), log=lambda t, *a: self.logs.append(t))
        r = run_pipeline_sync(p)
        p.carry.close()
        assert r.success, r.log_text()
        return d / self.out_name

    def found(self, built, project):
        """The bundle's manifest and where it can be read from: the file, else what the decrypt kept."""
        man = PC.peek(self.mfr, str(built))
        if man != PC.UNKNOWN:
            return man, str(built)
        return PC.peek(self.mfr, PC.stash_path(str(project))), PC.stash_path(str(project))


def settings(project, **kw):
    data = staged_changes.load(str(project))
    data.update(kw)
    staged_changes.save(str(project), data)


def change(project, n):
    """Edit one of the game's files: some makers refuse a Write with nothing changed."""
    sound = project / "sounds" / "0000_TUNE_GENIE.wav"
    if sound.is_file():                                 # TOTAN's have to stay a sound
        with wave.open(str(sound), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
            w.writeframes(bytes([n]) * 9600)
        return
    rels = [r for r in sorted(read_baseline_any(str(project))) if (project / r).is_file()]
    rel = next((r for r in rels if r.endswith(synthetic.FH2_SOUND)), rels[0])
    (project / rel).write_bytes(b"OggS-changed-%d" % n)


@every
def test_standard_round_trip(which, manufacturers_by_key, tmp_path):
    m = Maker(manufacturers_by_key, which, tmp_path)
    one = m.extract(m.src, "one")
    settings(one, **SETTING)
    change(one, 1)
    built = m.write(one, "w1")
    two = m.extract(built, "two")
    man, at = m.found(built, two)
    assert man and man["kind"] == "settings" and man["level"] == "standard", m.logs
    assert man["original"] == {"name": os.path.basename(str(m.src)), "size": os.path.getsize(m.src)}
    assert not [r for r in read_baseline_any(str(two)) if PC.NAME in r]     # never one of the game's files
    PC.bring_back(m.mfr, at, str(two), str(built))
    assert staged_changes.load(str(two))["score_colors"] == SETTING["score_colors"]
    PC.drop_stash(str(two))
    # a Write from the built one holds one project, not two; Minimum takes it away
    change(two, 2)
    again = m.write(two, "w2", original=built)
    assert abs(os.path.getsize(again) - os.path.getsize(built)) < 4096
    PC.set_level(str(two), "minimum")
    clean = m.write(two, "w3", original=built)
    three = m.extract(clean, "three")
    assert m.found(clean, three)[0] is None
    assert not list(three.rglob(PC.NAME))


@every
def test_full_round_trip(which, manufacturers_by_key, tmp_path):
    m = Maker(manufacturers_by_key, which, tmp_path)
    one = m.extract(m.src, "one")
    settings(one, **SETTING)
    change(one, 1)
    (one / "notes.txt").write_bytes(b"mine")
    PC.set_level(str(one), "full")
    built = m.write(one, "w1")
    seen = m.extract(built, "seen")
    man, at = m.found(built, seen)
    assert man and man["level"] == "full" and man.get("kind") != "settings", m.logs
    fresh = m.extract(m.src, "fresh")
    PC.bring_back(m.mfr, at, str(fresh), str(m.src))
    assert staged_changes.load(str(fresh))["score_colors"] == SETTING["score_colors"]
    assert (fresh / "notes.txt").read_bytes() == b"mine"
    assert PC.level(str(fresh)) == "full"


@every
def test_nothing_to_carry_changes_nothing(which, manufacturers_by_key, tmp_path):
    m = Maker(manufacturers_by_key, which, tmp_path)
    one = m.extract(m.src, "one")
    change(one, 1)
    built = m.write(one, "w1")
    assert m.found(built, m.extract(built, "two"))[0] is None
    if which in ("spooky-tar", "spooky-targz", "spooky-p3", "totan", "fh2", "pb"):   # the rest encrypt with a new IV
        PC.set_level(str(one), "minimum")
        body = lambda p: gzip.decompress(p) if p[:2] == b"\x1f\x8b" else p           # noqa: E731
        off = m.write(one, "w2").read_bytes()
        assert hashlib.md5(body(off)).digest() == hashlib.md5(body(built.read_bytes())).digest()


# ---- the tail: an archive every reader still takes whole ------------------------------------
@pytest.mark.parametrize("gz", [True, False])
@pytest.mark.parametrize("size", [0, 1, 511, 65535, 65536, 200001])
def test_the_tail_reads_back_and_comes_off(gz, size, tmp_path):
    t = tmp_path / "a.tar"
    with tarfile.open(t, "w:gz" if gz else "w") as z:
        z.add(__file__, "game/one.py")
    plain = t.read_bytes()
    pad = tmp_path / "x"
    pad.write_bytes(os.urandom(size))
    for _ in range(2):                                  # a second one takes the first one's place
        PC.append_tail(str(t), str(pad))
    with open(t, "rb") as f:
        _start, segs = PC._tail_at(f)
        assert PC.Pieces(f, segs).readall() == pad.read_bytes()
    with tarfile.open(t) as z:
        assert z.getnames() == ["game/one.py"]
    if gz:
        assert gzip.decompress(t.read_bytes()).startswith(gzip.decompress(plain))
        assert PC.gz_tail_size(t.read_bytes()[-PC.GZ_MARK:][:16]) == len(t.read_bytes()) - len(plain)
    assert not zipfile.is_zipfile(t)                    # PAD and the updaters tell a zip by its end
    assert PC.drop_tail(str(t)) and t.read_bytes() == plain
    assert not PC.drop_tail(str(t))


# ---- a card can come from anyone ------------------------------------------------------------
def _zip(path, members, compress=zipfile.ZIP_STORED):
    with zipfile.ZipFile(path, "w", compress) as z:
        for n, d in members:
            z.writestr(n, d)
    return str(path)


def test_a_hostile_bundle_is_refused(tmp_path, manufacturers_by_key):
    ap, man = manufacturers_by_key["ap"], json.dumps({"files": []})
    good = hashlib.sha256(b"x").hexdigest()
    (tmp_path / "d").mkdir()
    for i, members in enumerate([
            [(PB.MANIFEST, man), ("../evil", b"x")],
            [(PB.MANIFEST, man), ("0" * 64, b"x")],
            [("other", b"x")],
            [(PB.MANIFEST, "[]"), (good, b"x")]]):
        p = _zip(tmp_path / "d" / PC.NAME, members)
        with pytest.raises((PB.BundleError, ValueError)):
            PC.read(ap, p, str(tmp_path / ("o%d" % i)))
    p = _zip(tmp_path / "d" / PC.NAME, [(PB.MANIFEST, man), (good, b"x")], zipfile.ZIP_DEFLATED)
    with pytest.raises(PB.BundleError):
        PC.read(ap, p, str(tmp_path / "deflated"))
    assert PC.peek(ap, p) is None
    assert not (tmp_path / "evil").exists()


# ---- the title's modes -----------------------------------------------------------------------
@pytest.mark.parametrize("cap", CAPS)
def test_the_modes_travel_and_never_overwrite(cap, pcs, tmp_path):  # noqa: F811
    a, b = pcs(cap, "a", "b")
    storm(a)
    a.on()
    c = PC.Carrier(a.project, a.mfr)
    got = c.packed()
    kept = tmp_path / PC.NAME
    kept.write_bytes(open(got, "rb").read())
    c.close()
    b.on()
    man = PC.bring_back(b.mfr, str(kept), b.project)
    assert "Fire Storm" in man[TM.RECORD_KEY]["names"] and "Fire Storm" in b.modes() and b.read("boom.wav") == "RIFFboom"
    b.put("fire_storm.mode", MINE.replace("30", "45"))   # the person's own version stays
    PC.bring_back(b.mfr, str(kept), b.project)
    assert "seconds = 45" in b.read("fire_storm.mode")
    saved = [os.path.join(d, f) for d, _s, fs in os.walk(os.path.join(b.project, "Restored files")) for f in fs]
    assert any("seconds = 30" in open(p, encoding="latin-1").read() for p in saved if p.endswith(".mode"))


def test_a_whole_project_that_does_not_fit_goes_as_its_settings(tmp_path, manufacturers_by_key):
    m = Maker(manufacturers_by_key, "ap", tmp_path)
    one = m.extract(m.src, "one")
    settings(one, **SETTING)
    change(one, 1)
    (one / "notes.txt").write_bytes(os.urandom(300000))
    PC.set_level(str(one), "full")
    logs = []
    c = PC.Carrier(str(one), m.mfr, log=lambda t, *a: logs.append(t))
    try:
        assert os.path.getsize(c.packed(room=100000)) < 100000 and "only its settings" in logs[0]
        assert c.packed(room=10) is None
    finally:
        c.close()


def test_who_carries_it_and_who_cannot(manufacturers_by_key):
    for key in ("jjp", "spooky", "pb", "bof", "ap", "dp", "cgc", "pedretti"):
        assert PC.offered(manufacturers_by_key[key]), key
        assert manufacturers_by_key[key].capabilities.write
    assert PC.cannot(manufacturers_by_key["bof"], "bonjovi") and PC.cannot(manufacturers_by_key["dp"], "aaiw")
    assert not PC.offered(None) and not PC.offered(types.SimpleNamespace(key="nobody"))
    assert PC.offered(types.SimpleNamespace(key="stern", current_era="spike1"))          # PAD-2533


# ---- the app: asked before, or after the decrypt ---------------------------------------------
class _App:
    """Only what App's carried-project methods use."""
    from pinball_decryptor.app import App as _A
    _wrap_done_for_carried, _carried_restore = _A._wrap_done_for_carried, _A._carried_restore
    _ask_carried_original = _A._ask_carried_original

    def __init__(self, mfr, says):
        self._current_mfr, self.says, self.asked = mfr, says, []
        self._cancel_requested = self._carried_asked = False
        self.msg_queue = types.SimpleNamespace(put=lambda m: None)
        self.window = types.SimpleNamespace(write_upd_var=types.SimpleNamespace(set=lambda v: None))

    def _ask_carried(self, man, to, after=False):
        self.asked.append((man["level"], to, after))
        return self.says

    def _on_ui_wait(self, fn):
        return fn()

    def _wire_pipeline(self, p):
        pass


def test_the_app_asks_first_and_extracts_the_original(tmp_path, manufacturers_by_key):
    m = Maker(manufacturers_by_key, "ap", tmp_path)
    one = m.extract(m.src, "one")
    settings(one, **SETTING)
    change(one, 1)
    PC.set_level(str(one), "full")
    built = m.write(one, "w1")
    beside = m.src.parent / built.name
    beside.write_bytes(built.read_bytes())
    for says, want in ((None, None), (False, {}), (True, {"carried": True, "stock": str(m.src)})):
        app = _App(m.mfr, says)
        assert app._carried_restore(str(beside)) == want
        assert app.asked == [("full", "update", False)] and app._carried_asked
    out = m.extract(m.src, "out")
    done = []
    app._wrap_done_for_carried(lambda ok, text="": done.append((ok, text)), str(beside), str(out), want, {})(True, "Done")
    assert done[0][0] and "The project is restored." in done[0][1]
    assert staged_changes.load(str(out))["score_colors"]


@pytest.mark.parametrize("lvl", ["standard", "full"])
@pytest.mark.parametrize("says", [True, False])
def test_an_encrypted_update_is_asked_about_after(lvl, says, tmp_path, manufacturers_by_key):
    m = Maker(manufacturers_by_key, "spooky-targz", tmp_path)       # any maker: only the stash matters
    one = m.extract(m.src, "one")
    settings(one, **SETTING)
    change(one, 1)
    PC.set_level(str(one), lvl)
    built = m.write(one, "w1")
    beside = m.src.parent / "built.pkg"
    beside.write_bytes(built.read_bytes())
    out = m.extract(built, "out")
    assert PC.stash(m.mfr, str(built), str(out))
    app, done = _App(m.mfr, says), []
    again = {"make": lambda src, cb: m.mfr.make_extract_pipeline(src, str(out), **dict(NOP, done_cb=cb))}
    app._wrap_done_for_carried(lambda ok, text="": done.append((ok, text)), str(beside), str(out), {}, again)(True, "Done")
    assert app.asked == [(lvl, "update", True)] and done[0][0]
    assert ("restored" in done[0][1]) == says
    assert bool(staged_changes.load(str(out)).get("score_colors")) == says
    assert not (out / PC.STASH_DIR).exists()


# ---- a CGC card: a file at the root of the partition the machine boots or installs from -------
@pytest.mark.skipif(not CGC_HAVE, reason="needs e2fsprogs (mke2fs, debugfs) and xxd on a Linux or Mac host")
@pytest.mark.parametrize("kind", ["installer", "direct"])
def test_cgc_card_round_trip(kind, tmp_path, monkeypatch, manufacturers_by_key):
    mfr = manufacturers_by_key["cgc"]
    assets = {"afmdata/one.bin": os.urandom(70001), "afmdata/two.bin": os.urandom(5000), "emumm.cfg": b"cfg=1\n"}
    img = (_build_installer if kind == "installer" else _build_direct_card)(tmp_path, assets)
    monkeypatch.setattr(CGC.WritePipeline, "_MIN_PLAUSIBLE_EMMC", 1)
    monkeypatch.setattr(CGC, "CC_BANK_HEADROOM", 0)     # these cards are smaller than it
    one = tmp_path / "one"
    _cgc_extract(img, one)
    settings(one, **SETTING)

    def write(src, project, name, n):
        (project / "afmdata" / "two.bin").write_bytes(b"changed %d" % n)
        out, logs = tmp_path / name / img.name, []
        out.parent.mkdir()
        p = CGC.WritePipeline(str(src), str(project), str(out), lambda t, *a, **k: logs.append(t),
                              lambda *a, **k: None, lambda *a, **k: None, None)
        p.carry = PC.Carrier(str(project), mfr, source=str(src), log=lambda t, *a: logs.append(t))
        _cgc_run(p)
        p.carry.close()
        return out, logs
    built, logs = write(img, one, "w1", 1)
    man = PC.peek(mfr, str(built))
    assert man and man["level"] == "standard", "\n".join(logs)
    two = tmp_path / "two"
    _cgc_extract(built, two)
    assert (two / "afmdata" / "two.bin").read_bytes() == b"changed 1" and not list(two.rglob(PC.NAME))
    PC.bring_back(mfr, str(built), str(two), str(built))
    assert staged_changes.load(str(two))["score_colors"] == SETTING["score_colors"]
    PC.set_level(str(two), "full")
    again, logs = write(built, two, "w2", 2)
    assert PC.peek(mfr, str(again))["level"] == "full", logs
    PC.set_level(str(two), "minimum")
    clean, logs = write(again, two, "w3", 3)
    assert PC.peek(mfr, str(clean)) is None, logs


@pytest.mark.parametrize("key", ["spooky", "bof"])
def test_an_openpgp_update_is_unknown_and_never_an_error(key, tmp_path, manufacturers_by_key):
    """Read as an AP-key package, an OpenPGP message states a nonsense size: Halloween's H78 update crashed on it."""
    f = tmp_path / "code_H78.pkg"
    f.write_bytes(bytes.fromhex("8c0d040903087131081ff94e") + b"\x91" * 400000)
    mfr = manufacturers_by_key[key]
    assert PC.peek(mfr, str(f)) == PC.UNKNOWN
    with PC.open_bundle(mfr, str(f)) as got:
        assert got == PC.UNKNOWN


def test_the_set_aside_project_is_never_a_project_file(tmp_path):
    (tmp_path / "a.png").write_bytes(b"a")
    kept = tmp_path / PC.STASH_DIR
    kept.mkdir()
    (kept / PC.NAME).write_bytes(b"zip")
    generate_checksums(str(tmp_path))
    assert set(read_baseline_any(str(tmp_path))) == {"a.png"}
