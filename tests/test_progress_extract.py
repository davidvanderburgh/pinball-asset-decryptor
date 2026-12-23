"""DragonRR (2026-12-07): "no long delays where there is no movement whilst work is being done" - PR 2 of
PLAN-progress-bar.md, the Stern Spike 2 Extract.  An Extract of a 17 GB Heisei card sat at "Decoding sound 2534/2534,
100%" for 4 min 40 s: the music modes' files PAD keeps in its own sound banks were decoded with no progress at all.
The Extract now names each step it runs (the line under the bar), counts the banks as they finish (by size), and shows
the card checks that run after "Completed"."""
import os

from pinball_decryptor.plugins.stern import engine
from pinball_decryptor.plugins.stern import pipeline as P


def _pipe(restore=None):
    p = P.SternExtractPipeline.__new__(P.SternExtractPipeline)
    p.restore_project = restore
    return p


def test_the_steps_are_in_run_order_and_only_the_ones_this_run_has():
    keys = [k for k, _l, _s in _pipe()._plan_steps()]
    assert keys[0] == "detect" and keys[-1] == "readback"
    assert "restore" not in keys and "rebuild" not in keys
    assert keys.index("sounds") < keys.index("music_modes") < keys.index("songs") < keys.index("checksums")
    settings = [k for k, _l, _s in _pipe({"settings": True})._plan_steps()]
    assert settings[0] == "restore_read" and settings[-1] == "restore" and "rebuild" not in settings
    whole = [k for k, _l, _s in _pipe({"original_out": "x.raw"})._plan_steps()]
    assert whole[:2] == ["restore_read", "rebuild"]
    stock = [k for k, _l, _s in _pipe({"stock": "official.raw"})._plan_steps()]
    assert "rebuild" not in stock


class _Reader:
    def __init__(self, names):
        self.names = names

    def iter_regular_files(self, min_size=1):
        for n in self.names:
            yield "godzilla_le/" + n, 0, n

    def extract_file(self, node, op):
        with open(op, "wb") as f:
            f.write(b"x")


def test_the_music_modes_files_are_a_step_counted_bank_by_bank(monkeypatch, tmp_path):
    from pinball_decryptor.plugins.stern.spike2 import category, soundbank
    monkeypatch.setattr(soundbank, "is_pad_bank", lambda p: True)
    monkeypatch.setattr(category, "read_category_id", lambda p: int(os.path.basename(p)[8:10]))

    def fake_parallel(gr, img, paths, out, log=None, cancel=None, only=None, progress_bytes=None, **kw):
        progress_bytes(200, 300, 1, 2)                  # the bigger bank first
        progress_bytes(300, 300, 2, 2)
        return 3
    monkeypatch.setattr(category, "extract_category_audio_parallel", fake_parallel)
    steps, counts = [], []
    engine._extract_category_banks(
        _Reader(["image-sc36.bin", "image-sc37.bin"]), "gr", "img", str(tmp_path), str(tmp_path / "audio"),
        lambda *a, **k: None, lambda d, t, w="": counts.append((d, t, w)), lambda: False,
        pad_banks={36: {1}, 37: {2}}, pad_dir=str(tmp_path / "modes"), step=steps.append)
    assert steps == ["music_modes"]
    assert counts == [(200, 300, "Music mode files: bank 1 of 2"), (300, 300, "Music mode files: bank 2 of 2")]


def test_an_extract_without_a_plan_counts_as_before(monkeypatch, tmp_path):
    from pinball_decryptor.plugins.stern.spike2 import category, soundbank
    monkeypatch.setattr(soundbank, "is_pad_bank", lambda p: False)
    monkeypatch.setattr(category, "read_category_id", lambda p: 3)
    seen = {}

    def fake_parallel(gr, img, paths, out, log=None, progress=None, cancel=None, names=False, progress_bytes=None, **k):
        seen["bytes"] = progress_bytes
        progress(1, 2)
        return 1
    monkeypatch.setattr(category, "extract_category_audio_parallel", fake_parallel)
    counts = []
    engine._extract_category_banks(
        _Reader(["image-sc03.bin"]), "gr", "img", str(tmp_path), str(tmp_path), lambda *a, **k: None,
        lambda d, t, w="": counts.append((d, t, w)), lambda: False)
    assert seen["bytes"] is None and counts == [(50, 100, "Decoding music bank 1/2")]


def test_the_engine_names_its_steps_and_passes_each_jobs_own_counts():
    import inspect
    src = inspect.getsource(engine.extract_all)
    for key in ("image_bin", "video", "pictures", "textures", "radium", "spine", "text", "codec", "derive",
                "names", "sounds"):
        assert '_step("%s")' % key in src
    assert "progress(max(0, c - 15), 85, d)" in src      # the decoders' 15-100 is the sounds' own 0-85
    keys = [k for k, _l, _s in P.SternExtractPipeline.PLAN_STEPS]
    for key in ("image_bin", "music_modes", "songs", "checksums", "readback"):
        assert key in keys


def test_making_the_original_card_again_counts_the_copy(monkeypatch, tmp_path):
    from pinball_decryptor.core import sparse_card
    from pinball_decryptor.plugins.stern import project_on_card as POC
    from pinball_decryptor.core import project_bundle as PB
    monkeypatch.setattr(PB, "read_manifest", lambda d: {"undo": [{"kind": "absent", "path": "/games/x"}]})

    class _Stop(Exception):
        pass

    def fake_copy(src, dst, progress=None, cancel=None):
        progress(1 << 30, 2 << 30)
        raise _Stop()
    monkeypatch.setattr(sparse_card, "sparse_copy", fake_copy)
    said = []
    try:
        POC.rebuild_original("built.raw", str(tmp_path), str(tmp_path / "o.raw"),
                             progress=lambda d, t, w="": said.append((d, t, w)))
    except _Stop:
        pass
    assert said == [(1 << 30, 2 << 30, "Copying the card: 1024 of 2048 MB")]


def test_the_card_checks_after_an_extract_are_shown(monkeypatch, tmp_path):
    from pinball_decryptor import app as A
    from pinball_decryptor.core import card_hash, lineage

    class _Mfr:
        def card_version(self, p):
            return None, False

        def stock_check(self, p, deep=True):
            return None
    monkeypatch.setattr(lineage, "card_print", lambda p, measure=True: None)

    def fake_sha(path, progress=None):
        progress(1, 4)
        progress(4, 4)
        return None
    monkeypatch.setattr(card_hash, "card_sha256", fake_sha)
    said = []
    A.App._record_extract_facts(object(), "card.raw", str(tmp_path), _Mfr(), lambda *a: None, status=said.append)
    assert said[0] == "Checking the card: its version..."
    assert "Checking the card: reading it all for its hash 25%" in said
    assert said[-1] == "Checking the card: reading it all for its hash 100%"


def test_a_category_not_ticked_has_no_steps():
    """PR #75 review: an unticked category's steps never run, so they are not on the bar to be jumped over."""
    p = _pipe()
    p.extract_categories = {"audio": False, "video": True, "images": False, "text": True}
    keys = [k for k, _l, _s in p._plan_steps()]
    assert "video" in keys and "text" in keys
    for gone in ("sounds", "music_modes", "songs", "codec", "pictures", "spine"):
        assert gone not in keys


def test_the_engine_says_early_which_music_steps_this_card_has_not():
    """PR #75 review: Heisei V1.5 Standard (no music modes' banks, no song banks) sat at 38% through Sounds and
    jumped to 96% at Checksums - the engine now passes those steps over as soon as image.bin is read."""
    import inspect
    src = inspect.getsource(engine.extract_all)
    assert src.index('_skip("music_modes")') < src.index('_step("codec")')
    assert '_skip("music_modes", "songs")' in src
    assert src.count("_skip(*audio_steps)") == 1          # sounds this card cannot read: no audio steps
