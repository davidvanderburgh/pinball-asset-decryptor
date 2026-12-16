"""PAD-2129: Mod Pack on American Pinball and Pedretti Gaming.

A pack exported from one extract and imported into a fresh extract of the same
update builds the same output (checked by decoding both builds).  Proven on the
real files too (Legends of Valhalla 26.08.22, Funhouse 2.0 1.0, TOTAN Remake
0.99.2), with and without the own-media recipe.
"""
import pytest

from pinball_decryptor.core import modpack
from pinball_decryptor.core.checksums import read_baseline_any
from tests import synthetic
from tests._runner import run_pipeline_sync

NOP = dict(log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None,
           progress_cb=lambda *a, **k: None, done_cb=lambda *a, **k: None)


def _extract(mfr, src, out):
    out.mkdir()
    r = run_pipeline_sync(mfr.make_extract_pipeline(str(src), str(out), **NOP))
    assert r.success, r.log_text()


def _write(mfr, src, assets, dest):
    r = run_pipeline_sync(mfr.make_write_pipeline(str(src), str(assets), str(dest), **NOP))
    assert r.success, r.log_text()


def _flip(path):
    data = bytearray(path.read_bytes())
    data[-1] ^= 0x5A
    path.write_bytes(bytes(data))


CASES = {
    "ap": (lambda d: synthetic.make_ap_aes_pkg(d / "houdini-gamecode_99.01.01.pkg"),
           "game.txt"),
    "fh2": (lambda d: synthetic.make_fh2_code(d / "pinball-fh2-10.code"),
            "sound packs/Funhouse_20" + synthetic.FH2_SOUND),
    "totan": (lambda d: synthetic.make_totan_zip(d / "totan.zip"),
              "sounds/0000_TUNE_GENIE.wav"),
}


@pytest.mark.parametrize("key", ["ap", "pedretti"])
def test_mod_pack_is_offered(manufacturers_by_key, key):
    assert manufacturers_by_key[key].capabilities.modpack


@pytest.mark.parametrize("case", sorted(CASES))
def test_pack_into_a_fresh_extract_builds_the_same(manufacturers_by_key, tmp_path, case):
    make, rel = CASES[case]
    mfr = manufacturers_by_key["ap" if case == "ap" else "pedretti"]
    src = make(tmp_path)
    ext = src.suffix
    a, b = tmp_path / "a", tmp_path / "b"
    _extract(mfr, src, a)
    _flip(a / rel)
    _write(mfr, src, a, tmp_path / ("out_a" + ext))

    pack = tmp_path / "pack.zip"
    n, _ = modpack.export_mod_pack(str(a), str(pack))
    assert n == 1

    _extract(mfr, src, b)
    res = modpack.import_mod_pack(str(pack), str(b))
    assert res["applied"] == [rel] and not res["skipped"]
    _write(mfr, src, b, tmp_path / ("out_b" + ext))

    # decode both builds: the same files, the change in both
    xa, xb = tmp_path / "xa", tmp_path / "xb"
    _extract(mfr, tmp_path / ("out_a" + ext), xa)
    _extract(mfr, tmp_path / ("out_b" + ext), xb)
    built_a, built_b = read_baseline_any(str(xa)), read_baseline_any(str(xb))
    assert built_a == built_b
    assert built_a[rel] != read_baseline_any(str(a))[rel]   # the stock file's md5
