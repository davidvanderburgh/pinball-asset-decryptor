"""PAD-2390: an extract of a SAM game file keeps its decoded sounds, and the
next one of that file copies them (core.sound_store, PAD-2326)."""

import os
import zipfile

import pytest

from pinball_decryptor.core import config, pad_temp
from pinball_decryptor.core import sound_store as S
from pinball_decryptor.core.extract_feed import NoFeed
from pinball_decryptor.plugins.pinmame_classic import sam_sound
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import kept_sounds as K
from pinball_decryptor.plugins.stern import sam_audio
from tests.test_stern_sam_audio import _register, make_image

SONG = list(range(2, 2 + sam_sound.SONG_MIN_PIECES + 1))
N = 24


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(pad_temp, "temp_dir", lambda: str(tmp_path / "temp"))
    (tmp_path / "temp").mkdir()
    (tmp_path / "cfg").mkdir()
    monkeypatch.setattr(config, "SETTINGS_FILE", str(tmp_path / "cfg" / "settings.json"))
    monkeypatch.setattr(S, "KEEP_FREE", 0)
    monkeypatch.delenv("PAD_KEEP_SOUNDS", raising=False)
    K._sam_code_digest.cache_clear()
    yield tmp_path / "temp" / S.FOLDER
    K._sam_code_digest.cache_clear()


@pytest.fixture
def rom(tmp_path, monkeypatch):
    # every sample at one rate, as a song's pieces are
    data, pcms = make_image(n_sounds=N, kinds=[1], songs=[SONG])
    return _register(tmp_path, monkeypatch, data, pcms)[0]


@pytest.fixture
def decoded(monkeypatch):
    """How many samples were decoded, a song's pieces among them."""
    calls, real = [], sam_sound.decode_adpcm
    monkeypatch.setattr(sam_sound, "decode_adpcm",
                        lambda raw, n: calls.append(n) or real(raw, n))
    return calls


def _extract(rom, out, **kw):
    lines = []
    got = sam_audio.extract_all(rom, str(out), log=lambda m, *a: lines.append(m), **kw)
    return got, lines


def _tree(out):
    return {os.path.relpath(os.path.join(d, f), out).replace("\\", "/"):
            open(os.path.join(d, f), "rb").read()
            for d, _, fs in os.walk(out) for f in fs}


def _packs(store):
    return sorted(p.name for p in store.glob("*")) if store.exists() else []


def test_the_next_extract_copies_them(rom, tmp_path, store, decoded):
    first = _extract(rom, tmp_path / "a")
    assert first[0]["songs"] == 1 and len(decoded) == N + len(SONG)
    decoded.clear()
    seen = []
    again = _extract(rom, tmp_path / "b", progress=lambda *a: seen.append(a))
    assert not decoded
    assert again[0] == first[0]
    a, b = _tree(tmp_path / "a"), _tree(tmp_path / "b")
    assert len(a) == N + 1 and a == b
    assert "Copied %d sounds kept from an earlier extract of this game file." % (N + 1) in again[1]
    assert not any(x.startswith("Decoded") for x in again[1])
    assert seen[-1][:2] == (N + 1, N + 1)
    assert len(_packs(store)) == 1


def test_what_is_kept_is_what_a_plain_extract_writes(rom, tmp_path, store, monkeypatch):
    _extract(rom, tmp_path / "a")
    _extract(rom, tmp_path / "b")
    monkeypatch.setenv("PAD_KEEP_SOUNDS", "0")
    kept = _packs(store)
    _extract(rom, tmp_path / "c")
    assert _tree(tmp_path / "b") == _tree(tmp_path / "c")
    assert _packs(store) == kept


def test_off_keeps_nothing(rom, tmp_path, store, decoded, monkeypatch):
    monkeypatch.setenv("PAD_KEEP_SOUNDS", "0")
    _extract(rom, tmp_path / "a")
    decoded.clear()
    _extract(rom, tmp_path / "b")
    assert decoded and not _packs(store)


def test_names_with_the_length_use_the_same_ones(rom, tmp_path, decoded):
    _extract(rom, tmp_path / "a")
    decoded.clear()
    _extract(rom, tmp_path / "b", duration_names=True)
    assert not decoded
    a, b = _tree(tmp_path / "a"), _tree(tmp_path / "b")
    assert set(a) != set(b)
    assert {k.split(" - ")[-1].split("/")[-1]: v for k, v in b.items()} == {
        k.split(" - ")[-1].split("/")[-1]: v for k, v in a.items()}


def test_a_zip_and_the_file_in_it_share_them(rom, tmp_path, decoded):
    z = str(tmp_path / "game.zip")
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(rom, "MT999LE.BIN")
    _extract(z, tmp_path / "a")
    decoded.clear()
    _extract(rom, tmp_path / "b")
    assert not decoded and _tree(tmp_path / "a") == _tree(tmp_path / "b")


def test_another_game_file_decodes_its_own(rom, tmp_path, monkeypatch, store, decoded):
    _extract(rom, tmp_path / "a")
    decoded.clear()
    (tmp_path / "other").mkdir()
    other = _register(tmp_path / "other", monkeypatch,
                      *make_image(n_sounds=N, kinds=[2], songs=[SONG]))[0]
    _extract(other, tmp_path / "b")
    assert len(decoded) == N + len(SONG) and len(_packs(store)) == 2


def test_an_app_update_keeps_them_and_a_changed_decoder_does_not(monkeypatch):
    import pinball_decryptor
    was = K._sam_code_digest()

    def now():
        K._sam_code_digest.cache_clear()
        return K._sam_code_digest()
    monkeypatch.setattr(pinball_decryptor, "__version__", "99.0")
    assert now() == was
    with monkeypatch.context() as m:
        real = E._source_code_digest
        m.setattr(E, "_source_code_digest", lambda b: real(b) + b"x")
        assert now() != was
    with monkeypatch.context() as m:             # the WAV writer is part of it
        m.setattr(sam_audio._write_pcm, "__code__", (lambda path, pcm, rate: 0).__code__)
        assert now() != was
    assert now() == was


def test_the_decoder_uses_no_other_module_of_ours():
    """One it starts to use belongs in kept_sounds._sam_code_digest."""
    import ast
    with open(sam_sound.__file__, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    assert not [n for n in ast.walk(tree)
                if isinstance(n, ast.ImportFrom) and n.level]


def test_a_damaged_one_is_decoded_again_and_mended(rom, tmp_path, store, decoded):
    _extract(rom, tmp_path / "a")
    pack = store / _packs(store)[0]
    offset = S._read_index(str(pack))["s5"][0]
    raw = bytearray(pack.read_bytes())
    raw[offset + 60] ^= 0xFF
    pack.write_bytes(raw)
    decoded.clear()
    _got, lines = _extract(rom, tmp_path / "b")
    assert len(decoded) == 1 and "Decoded 1 WAVs" in lines
    assert _tree(tmp_path / "a") == _tree(tmp_path / "b")
    decoded.clear()
    _extract(rom, tmp_path / "c")
    assert not decoded and _tree(tmp_path / "a") == _tree(tmp_path / "c")


@pytest.mark.parametrize("kept", [False, True])
def test_a_cancelled_extract_keeps_nothing_new(rom, tmp_path, store, kept):
    if kept:
        _extract(rom, tmp_path / "a")
    before = {n: (store / n).read_bytes() for n in _packs(store)}
    asked = []
    with pytest.raises(sam_audio.SamAudioCancelled):
        _extract(rom, tmp_path / "b", cancel=lambda: asked.append(1) or len(asked) > 8)
    assert {n: (store / n).read_bytes() for n in _packs(store)} == before


class Feed(NoFeed):
    """Edits every sound the moment it hears of it; *play* is wanted first."""

    def __init__(self, out, play=None):
        self.out, self.play, self.got = str(out), play, []

    def next_wanted(self, among):
        return self.play if self.play in among else None

    def in_order(self, items, rel):
        todo = {rel(i): i for i in items}
        while todo:
            yield todo.pop(self.next_wanted(todo) or next(iter(todo)))

    def landed(self, rel, final=False):
        self.got.append(rel)
        with open(os.path.join(self.out, *rel.split("/")), "wb") as f:
            f.write(b"edited")


def test_an_edit_made_at_once_is_not_kept(rom, tmp_path, monkeypatch):
    _extract(rom, tmp_path / "a", feed=Feed(tmp_path / "a"))
    _extract(rom, tmp_path / "b")
    monkeypatch.setenv("PAD_KEEP_SOUNDS", "0")
    _extract(rom, tmp_path / "c")
    assert _tree(tmp_path / "b") == _tree(tmp_path / "c")


def test_play_pressed_on_one_makes_it_come_first(rom, tmp_path, monkeypatch):
    monkeypatch.setattr(K, "COPIERS", 1)
    monkeypatch.setenv("PAD_KEEP_SOUNDS", "0")
    _extract(rom, tmp_path / "names")
    monkeypatch.delenv("PAD_KEEP_SOUNDS")
    song = "music/" + os.listdir(tmp_path / "names" / "music")[0]
    for out in ("a", "b"):                       # decoded, then copied
        feed = Feed(tmp_path / out, song)
        _extract(rom, tmp_path / out, feed=feed)
        assert feed.got[0] == song
        assert len(feed.got) == len(set(feed.got)) == N + 1


@pytest.mark.parametrize("what", ["open_pack", "file", "full"])
def test_a_store_that_breaks_costs_only_the_time(rom, tmp_path, store, decoded, monkeypatch, what):
    _extract(rom, tmp_path / "a")
    decoded.clear()
    if what == "open_pack":
        def broken(key):
            raise RuntimeError("broken")
        monkeypatch.setattr(S, "open_pack", broken)
    elif what == "file":
        (store / _packs(store)[0]).write_bytes(b"not a pack")
    else:
        (store / _packs(store)[0]).unlink()
        monkeypatch.setattr(S, "KEEP_FREE", 1 << 60)
    _got, lines = _extract(rom, tmp_path / "b")
    assert len(decoded) == N + len(SONG)
    assert _tree(tmp_path / "a") == _tree(tmp_path / "b")
    assert any("could not be read" in x for x in lines) == (what == "open_pack")
