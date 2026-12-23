"""PAD-2326: an extract keeps the sounds it decodes, and the next extract of
that card copies them.

A Deadpool Pro extract took 12.5 minutes, 9 of them decoding what the last one
had decoded.  What must hold: a kept copy is found by what it is made from, a
damaged one is never given out, a stopped extract leaves none, and the lot
stays inside its share of the card cache's limit.
"""

import ast
import json
import os
import re
import shutil
import struct
import subprocess
import threading
import time

import pytest

from pinball_decryptor.core import card_hash, config, extract_feed, pad_temp
from pinball_decryptor.core import sound_store as S
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import kept_sounds as K
from tests.conftest import HAS_BASH

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY, KEY2, KEY3 = ("%064x" % n for n in (1, 2, 3))


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(pad_temp, "temp_dir", lambda: str(tmp_path / "temp"))
    (tmp_path / "temp").mkdir()
    (tmp_path / "cfg").mkdir()
    monkeypatch.setattr(config, "SETTINGS_FILE", str(tmp_path / "cfg" / "settings.json"))
    monkeypatch.setattr(card_hash, "HASH_CACHE", str(tmp_path / "cfg" / "hashes.json"))
    monkeypatch.setattr(S, "KEEP_FREE", 0)
    monkeypatch.delenv("PAD_KEEP_SOUNDS", raising=False)
    return tmp_path / "temp" / S.FOLDER


def _file(folder, name, data):
    p = folder / name
    p.write_bytes(data)
    return str(p)


def _keep(tmp_path, key, files):
    w = S.Writer(key)
    for name, data in files.items():
        assert w.add(name, _file(tmp_path, "src", data))
    assert w.commit()
    return os.path.join(S.root(), key + ".pack")


def _names(folder):
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


# -- the store --------------------------------------------------------------
def test_what_goes_in_comes_out(tmp_path, store):
    big = os.urandom(3 << 20)
    _keep(tmp_path, KEY, {"0": b"", "1": b"abc", "2": big})
    with S.open_pack(KEY) as pack:
        assert sorted(pack.names()) == ["0", "1", "2"]
        for name, data in (("0", b""), ("1", b"abc"), ("2", big)):
            out = tmp_path / ("o" + name)
            assert pack.restore(name, str(out)) and out.read_bytes() == data
        assert not pack.restore("9", str(tmp_path / "o9"))
    assert _names(store) == [KEY + ".pack"]
    assert S.open_pack(KEY2) is None


def test_a_damaged_sound_is_not_given_out_and_the_next_extract_mends_it(tmp_path, store):
    path = _keep(tmp_path, KEY, {"1": b"A" * 1000, "2": b"B" * 1000})
    with open(path, "r+b") as f:
        f.seek(1500)
        f.write(b"x")
    out = tmp_path / "out.wav"
    out.write_bytes(b"what was there")
    with S.open_pack(KEY) as pack:
        assert not pack.restore("2", str(out))
        assert out.read_bytes() == b"what was there" and not os.path.exists(str(out) + ".part")
        assert pack.restore("1", str(tmp_path / "one"))
    _keep(tmp_path, KEY, {"2": b"B" * 1000})            # decoded again, "1" carried over
    with S.open_pack(KEY) as pack:
        assert pack.restore("2", str(out)) and out.read_bytes() == b"B" * 1000
        assert pack.restore("1", str(out)) and out.read_bytes() == b"A" * 1000


def test_a_damaged_sound_is_not_carried_over(tmp_path):
    path = _keep(tmp_path, KEY, {"1": b"A" * 1000, "2": b"B" * 1000})
    with open(path, "r+b") as f:
        f.write(b"x")
    _keep(tmp_path, KEY, {"3": b"C"})
    with S.open_pack(KEY) as pack:
        assert sorted(pack.names()) == ["2", "3"]


@pytest.mark.parametrize("harm", ("short", "index", "footer", "empty", "junk"))
def test_a_pack_that_is_not_whole_is_no_pack(tmp_path, harm):
    path = _keep(tmp_path, KEY, {"1": b"A" * 5000})
    data = open(path, "rb").read()
    at = struct.unpack("<8sQQ32s", data[-56:])[1]
    data = {"short": data[:-100], "index": data[:at + 5] + b"~" + data[at + 6:],
            "footer": data[:-20] + b"\0" * 20, "empty": b"", "junk": b"PADSND01" * 50}[harm]
    with open(path, "wb") as f:
        f.write(data)
    assert S.open_pack(KEY) is None
    assert not os.path.exists(path)


def test_a_stopped_or_empty_run_keeps_nothing(tmp_path, store):
    w = S.Writer(KEY)
    w.add("1", _file(tmp_path, "src", b"abc"))
    w.abort()
    assert not w.commit() and _names(store) == []
    assert not S.Writer(KEY2).commit() and _names(store) == []


def test_two_extracts_at_once_of_one_card(tmp_path, store):
    src = _file(tmp_path, "src", b"abc")
    a, b = S.Writer(KEY), S.Writer(KEY)
    assert a.add("1", src) and not b.add("1", src)
    assert not b.commit() and a.commit()
    assert _names(store) == [KEY + ".pack"]


def test_no_room_no_copy_no_error(tmp_path, store, monkeypatch):
    src = _file(tmp_path, "src", b"abc")
    monkeypatch.setattr(S, "KEEP_FREE", 1 << 60)
    assert not S.Writer(KEY).add("1", src)
    monkeypatch.setattr(S, "KEEP_FREE", 0)
    assert not S.Writer(KEY, need=S.limit_bytes() + 1).add("1", src)
    assert _names(store) == []


def test_a_disk_that_fills_while_writing(tmp_path, store):
    w = S.Writer(KEY)
    assert w.add("1", _file(tmp_path, "src", b"abc"))

    class Full:
        def tell(self):
            return 3

        def write(self, _b):
            raise OSError(28, "No space left on device")

        def close(self):
            pass
    w._f.close()
    w._f = Full()
    assert not w.add("2", str(tmp_path / "src"))
    assert not w.commit() and _names(store) == []


def test_off_switch(tmp_path, store, monkeypatch):
    _keep(tmp_path, KEY, {"1": b"abc"})
    monkeypatch.setenv("PAD_KEEP_SOUNDS", "0")
    assert S.open_pack(KEY) is None and not S.Writer(KEY2).add("1", str(tmp_path / "src"))


def test_the_least_recently_used_goes_first(tmp_path, store):
    now = time.time()
    for i, key in enumerate((KEY, KEY2, KEY3)):
        p = _keep(tmp_path, key, {"1": b"x" * 10000})
        os.utime(p, (now - 1000 + i, now - 1000 + i))
    S.open_pack(KEY).close()                              # used now
    size = os.path.getsize(p)
    S.trim(2 * size)
    assert _names(store) == [KEY + ".pack", KEY3 + ".pack"]


def test_the_limit_is_a_quarter_of_the_card_caches(tmp_path, store):
    assert S.limit_bytes() == 10 << 30
    S.note_limit(64)
    assert S.limit_bytes() == 16 << 30
    _keep(tmp_path, KEY, {"1": b"x"})
    S.note_limit(0)                                       # no limit: the default share
    assert S.limit_bytes() == 10 << 30 and S.has(KEY)


def test_a_lowered_limit_trims_now(tmp_path, monkeypatch):
    _keep(tmp_path, KEY, {"1": b"x" * 5000})
    monkeypatch.setattr(S, "SHARE", 1 << 20)              # 1 GB: 1024 bytes
    S.note_limit(1)
    assert not S.has(KEY)


def test_a_card_is_known_while_its_sets_are_kept(tmp_path):
    sha = "ab" * 32
    p = _keep(tmp_path, KEY, {"1": b"x"})
    S.save_card(sha, 1234, "tag", [KEY])
    assert S.knows_card_size(1234) and not S.knows_card_size(1235)
    assert S.load_card(sha, "tag") == [KEY]
    assert S.load_card(sha, "other decoder") is None
    os.remove(p)
    assert S.load_card(sha, "tag") is None


def test_the_folder_is_the_apps_and_listed():
    e = next(e for e in pad_temp.REGISTRY if e.prefix == S.FOLDER) \
        if hasattr(pad_temp, "REGISTRY") else None
    src = open(pad_temp.__file__, encoding="utf-8").read()
    assert '_n("%s", SHARED' % S.FOLDER in src
    assert e is None or e.kept


# -- the keys ---------------------------------------------------------------
def test_equal_lists_have_one_spelling():
    import numpy as np
    a = {"idx": 1, "k": b"\x01\x02", "t": (1, 2), "a": np.arange(3, dtype="u4")}
    b = {"a": np.arange(3, dtype="u4"), "t": [1, 2], "k": bytearray(b"\x01\x02"), "idx": 1}
    assert K._canonical([a]) == K._canonical([b])
    for k, v in (("idx", 2), ("k", b"\x01\x03"), ("t", (2, 1)), ("a", np.arange(3, dtype="u2"))):
        assert K._canonical([dict(a, **{k: v})]) != K._canonical([a])


def test_every_module_the_decoder_uses_is_in_its_key():
    here = os.path.join(os.path.dirname(E.__file__), "spike2")

    def uses(name):
        out = set()
        for n in ast.walk(ast.parse(open(os.path.join(here, name + ".py"), encoding="utf-8").read())):
            if isinstance(n, ast.ImportFrom) and n.level == 1:
                out |= {n.module} if n.module else {a.name for a in n.names}
        return out
    #: parallel's sound-bank side, which decodes none of a card's own sounds
    other = {"parallel": {"category"}}
    for name in K._DECODER_MODULES:
        assert uses(name) - other.get(name, set()) <= set(K._DECODER_MODULES), name
    for name in K._BANK_MODULES:
        assert uses(name) <= set(K._DECODER_MODULES + K._BANK_MODULES), name


def test_an_app_update_keeps_them_and_a_changed_decoder_does_not(monkeypatch):
    import pinball_decryptor
    K._code_digest.cache_clear()
    was = K._code_digest(K._DECODER_MODULES)
    monkeypatch.setattr(pinball_decryptor, "__version__", "99.0")
    K._code_digest.cache_clear()
    assert K._code_digest(K._DECODER_MODULES) == was
    real = E._source_code_digest
    monkeypatch.setattr(E, "_source_code_digest", lambda b: real(b) + b"x")
    K._code_digest.cache_clear()
    assert K._code_digest(K._DECODER_MODULES) != was
    K._code_digest.cache_clear()


def _inputs(tmp_path, game=b"game", image=b"image"):
    d = tmp_path / "work"
    d.mkdir(exist_ok=True)
    return K.Inputs(_file(d, "game_real", game), _file(d, "image.bin", image))


def test_the_board_firmware_is_part_of_it(tmp_path):
    a = _inputs(tmp_path).digest()
    assert _inputs(tmp_path).digest() == a
    _file(tmp_path / "work", "netbridge_1.hex", b"fw")
    assert _inputs(tmp_path).digest() != a


# -- a card's own sounds ----------------------------------------------------
class Feed(extract_feed._NoFeed if hasattr(extract_feed, "_NoFeed") else object):
    def __init__(self):
        self.got, self.bad, self.hook = [], [], None

    def next_wanted(self, among):
        return None

    def landed(self, rel, final=False):
        self.got.append(rel)
        if self.hook:
            self.hook(rel)

    def failed(self, rel):
        self.bad.append(rel)


def _data(i):
    return b"RIFF%d" % i * 50


def _run(tmp_path, monkeypatch, out, n=40, names=None, bad=(), feed=None, stop_at=None,
         inputs=None, alone_ok=False):
    """One extract's sounds; returns (idx decoded, the log, the run)."""
    decoded, logs = [], []
    params = [{"idx": i, "length": 100, "chan": 1, "findkey": b"k%d" % i} for i in range(n)]
    names = names or {i: "idx%04d.wav" % i for i in range(n)}
    os.makedirs(out / "audio", exist_ok=True)
    feed = feed or Feed()
    stop = []

    def decode(rels, output_dir, f, cancel):
        again = []
        for rel, p in rels.items():
            if cancel():
                break
            if p["idx"] in bad:
                again.append(rel)
                continue
            decoded.append(p["idx"])
            with open(os.path.join(output_dir, *rel.split("/")), "wb") as fh:
                fh.write(_data(p["idx"]))
            f.landed(rel, final=True)
            if stop_at is not None and len(decoded) >= stop_at:
                stop.append(1)
        return len(decoded), again

    def pool(gr, img, sounds, output_dir, log, progress, cancel, nw, log_line=None, feed=None):
        return decode(sounds, output_dir, feed, cancel)
    monkeypatch.setattr(E, "_parallel_decode", pool)
    monkeypatch.setattr(E, "_decode_workers", lambda *a: 4)
    monkeypatch.setattr(E._SoundRun, "_alone", lambda self, rels, progress: decode(
        {r: self.sounds[r] for r in rels}, self.output_dir, self, self.cancel) and None)
    run = E._SoundRun("gr", "img", params, names, str(out), lambda m, lv="": logs.append(m),
                      lambda: bool(stop), None, feed,
                      keep=K.Sounds(inputs or _inputs(tmp_path), params))
    run.start()
    try:
        run.finish(lambda *a: None)
    finally:
        run.stop()
    return decoded, logs, run


def _wavs(out):
    return {fn: (out / "audio" / fn).read_bytes() for fn in os.listdir(out / "audio")}


def test_the_second_extract_decodes_nothing(tmp_path, monkeypatch):
    first, logs, _ = _run(tmp_path, monkeypatch, tmp_path / "a")
    assert len(first) == 40 and not any("Copied" in m for m in logs)
    feed = Feed()
    again, logs, run = _run(tmp_path, monkeypatch, tmp_path / "b", feed=feed)
    assert again == [] and run.copied == 40
    assert "Copied 40 sounds kept from an earlier extract of this card." in logs
    assert not any("Decoding" in m for m in logs)
    assert _wavs(tmp_path / "a") == _wavs(tmp_path / "b") and len(feed.got) == 40


def test_new_names_take_the_same_sounds(tmp_path, monkeypatch):
    _run(tmp_path, monkeypatch, tmp_path / "a")
    names = {i: "idx%04d - BOOM.wav" % i for i in range(40)}
    again, _l, _r = _run(tmp_path, monkeypatch, tmp_path / "b", names=names)
    assert again == [] and _wavs(tmp_path / "b")["idx0007 - BOOM.wav"] == _data(7)


@pytest.mark.parametrize("what", ({"game": b"game2"}, {"image": b"image2"}))
def test_another_card_decodes(tmp_path, monkeypatch, what):
    _run(tmp_path, monkeypatch, tmp_path / "a")
    again, _l, _r = _run(tmp_path, monkeypatch, tmp_path / "b", inputs=_inputs(tmp_path, **what))
    assert len(again) == 40


def test_only_the_damaged_one_is_decoded_again(tmp_path, monkeypatch, store):
    _run(tmp_path, monkeypatch, tmp_path / "a")
    pack = store / _names(store)[0]
    data = bytearray(pack.read_bytes())
    data[data.index(_data(9)) + 5] ^= 1
    pack.write_bytes(data)
    again, _l, run = _run(tmp_path, monkeypatch, tmp_path / "b")
    assert again == [9] and run.copied == 39
    assert _wavs(tmp_path / "a") == _wavs(tmp_path / "b")
    assert _run(tmp_path, monkeypatch, tmp_path / "c")[0] == []       # mended


def test_a_sound_that_never_decodes_is_tried_again_and_costs_no_rewrite(
        tmp_path, monkeypatch, store):
    _run(tmp_path, monkeypatch, tmp_path / "a", bad={5})
    pack = store / _names(store)[0]
    before = pack.read_bytes()
    monkeypatch.setattr(S.Writer, "_start", lambda self: pytest.fail("rewritten"))
    again, _l, run = _run(tmp_path, monkeypatch, tmp_path / "b", bad={5})
    assert again == [] and run.copied == 39 and pack.read_bytes() == before


def test_a_stopped_extract_keeps_none(tmp_path, monkeypatch, store):
    _run(tmp_path, monkeypatch, tmp_path / "a", stop_at=10)
    assert _names(store) == []


def test_a_sound_edited_as_soon_as_it_lands_is_kept_as_decoded(tmp_path, monkeypatch):
    feed = Feed()
    feed.hook = lambda rel: (tmp_path / "a" / rel).write_bytes(b"mine")
    _run(tmp_path, monkeypatch, tmp_path / "a", feed=feed)
    _run(tmp_path, monkeypatch, tmp_path / "b")
    assert _wavs(tmp_path / "b")["idx0003.wav"] == _data(3)


def test_editing_a_copied_sound_leaves_the_kept_one(tmp_path, monkeypatch):
    _run(tmp_path, monkeypatch, tmp_path / "a")
    _run(tmp_path, monkeypatch, tmp_path / "b")
    with open(tmp_path / "b" / "audio" / "idx0003.wav", "r+b") as f:
        f.write(b"mine")
    _run(tmp_path, monkeypatch, tmp_path / "c")
    assert _wavs(tmp_path / "c")["idx0003.wav"] == _data(3)


def test_a_store_that_breaks_only_costs_time(tmp_path, monkeypatch):
    monkeypatch.setattr(K.Sounds, "open", lambda self, need: (_ for _ in ()).throw(OSError("no")))
    got, logs, _r = _run(tmp_path, monkeypatch, tmp_path / "a")
    assert len(got) == 40 and len(_wavs(tmp_path / "a")) == 40


# -- the music banks --------------------------------------------------------
def _bank(tmp_path, cat, count):
    d = tmp_path / "work"
    d.mkdir(exist_ok=True)
    head = bytearray(0x200)
    from pinball_decryptor.plugins.stern.spike2 import masterdir as MD
    struct.pack_into("<I", head, MD.HDR_COUNT, count)
    head[0x1f0] = cat
    p = d / ("image-sc%02d.bin" % cat)
    p.write_bytes(bytes(head))
    return str(p)


class Reader:
    def __init__(self, banks):
        self.banks, self.read = banks, []

    def iter_regular_files(self, min_size=0):
        return [("/spk/" + os.path.basename(b), 1, b) for b in self.banks]

    def extract_file(self, node, op):
        self.read.append(node)
        if os.path.abspath(node) != os.path.abspath(op):
            shutil.copyfile(node, op)


@pytest.fixture
def banks(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern.spike2 import category as C
    from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
    monkeypatch.setattr(SB, "is_pad_bank", lambda p: "sc99" in p)
    monkeypatch.setattr(C, "read_category_id", lambda p: open(p, "rb").read()[0x1f0])
    monkeypatch.setattr(K, "_menu_cats", lambda p: set())
    st = {"decoded": [], "lose": set()}

    def decode(gr, img, files, out, on_bank=None, **k):
        n = 0
        for p in files:
            cat = open(p, "rb").read()[0x1f0]
            st["decoded"].append(cat)
            for i in range(3):
                if (cat, i) in st["lose"]:
                    continue
                name = "music_cat%02d_%04d%s.wav" % (cat, i, " - SONG" if i == 1 else "")
                with open(os.path.join(out, name), "wb") as f:
                    f.write(b"%d.%d" % (cat, i) * 100)
                n += 1
            on_bank(cat)
        return n
    monkeypatch.setattr(C, "extract_category_audio_parallel", decode)
    card = _file(tmp_path, "card.raw", b"the whole card")
    st["paths"] = [_bank(tmp_path, 1, 3), _bank(tmp_path, 2, 3)]

    def go(out, names=True, card=card, extra=()):
        st["decoded"] = []
        (tmp_path / out / "audio").mkdir(parents=True, exist_ok=True)
        inputs = _inputs(tmp_path)
        r = Reader(st["paths"] + list(extra))
        logs, feed = [], Feed()
        work = tmp_path / "w2"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        n = E._extract_category_banks(
            r, inputs.gr_path, inputs.img_path, str(work), str(tmp_path / out / "audio"),
            lambda m, lv="": logs.append(m), None, lambda: False, feed=feed,
            kept=K.Banks(inputs, card, names, lambda: False))
        return n, st["decoded"], r.read, logs, feed
    st["go"] = go
    return st


def test_the_second_extract_never_looks_at_the_banks(tmp_path, banks):
    n, decoded, read, _l, _f = banks["go"]("a")
    assert (n, decoded, len(read)) == (6, [1, 2], 2)
    n, decoded, read, logs, feed = banks["go"]("b")
    assert (n, decoded, read) == (6, [], [])
    assert _wavs(tmp_path / "a") == _wavs(tmp_path / "b") and len(feed.got) == 6
    assert "Copied 6 songs kept from an earlier extract of this card." in logs


def test_another_file_of_the_same_banks_copies_them_too(tmp_path, banks):
    banks["go"]("a")
    other = _file(tmp_path, "other.raw", b"the whole card, changed")
    n, decoded, read, _l, _f = banks["go"]("b", card=other)
    assert (n, decoded, len(read)) == (6, [], 2)
    assert banks["go"]("c", card=other)[2] == []          # and is known from then on
    assert banks["go"]("d", card=None)[1] == []           # an SD card in a reader


def test_a_bank_that_lost_a_song_is_not_kept(tmp_path, banks):
    banks["lose"] = {(2, 0)}
    banks["go"]("a")
    banks["lose"] = set()
    n, decoded, read, _l, _f = banks["go"]("b")
    assert (n, decoded, len(read)) == (6, [2], 2)
    assert len(_wavs(tmp_path / "b")) == 6


def test_a_damaged_song_sends_its_bank_the_ordinary_way(tmp_path, banks, store):
    banks["go"]("a")
    for fn in _names(store):
        if fn.endswith(".pack"):
            p = store / fn
            b = bytearray(p.read_bytes())
            if b"2.1" in b:
                b[b.index(b"2.1")] ^= 1
                p.write_bytes(b)
    n, decoded, _read, _l, _f = banks["go"]("b")
    assert (n, decoded) == (6, [2])
    assert _wavs(tmp_path / "a") == _wavs(tmp_path / "b")
    assert banks["go"]("c")[2] == []                      # mended


def test_other_naming_is_another_set_and_a_named_song_replaces_the_plain(tmp_path, banks):
    banks["go"]("a")
    assert banks["go"]("b", names=False)[1] == [1, 2]
    (tmp_path / "c" / "audio").mkdir(parents=True)
    (tmp_path / "c" / "audio" / "music_cat01_0001.wav").write_bytes(b"old")
    banks["go"]("c")
    assert "music_cat01_0001.wav" not in _wavs(tmp_path / "c")


def test_a_bank_whose_names_could_not_be_worked_out_is_not_kept(tmp_path, banks, monkeypatch):
    inputs = _inputs(tmp_path)
    out = tmp_path / "x"
    out.mkdir()
    monkeypatch.setattr(K, "_menu_cats", lambda p: {1})
    b = K.Banks(inputs, None, True, lambda: False)
    b._keys = {banks["paths"][0]: KEY}
    for i in range(3):
        (out / ("music_cat01_%04d.wav" % i)).write_bytes(b"x")
    b.keep(1, str(out))
    assert not S.has(KEY)
    os.replace(out / "music_cat01_0000.wav", out / "music_cat01_0000 - A.wav")
    b.keep(1, str(out))
    assert S.has(KEY)


def test_a_card_with_banks_of_the_apps_own_is_always_looked_at(tmp_path, banks):
    own = _bank(tmp_path, 99, 1)
    banks["go"]("a", extra=[own])
    n, decoded, read, _l, _f = banks["go"]("b", extra=[own])
    assert (n, decoded, len(read)) == (6, [], 3)


# -- the limit --------------------------------------------------------------
@pytest.mark.skipif(not HAS_BASH, reason="needs bash")
def test_the_rig_counts_them_under_the_card_caches_limit():
    cm = open(os.path.join(ROOT, "tools", "spike2_emu", "cardmount.sh"), encoding="utf-8").read()
    funcs = "".join(re.search(r"^%s\(\) \{.*?(?:^\}| \})\n" % n, cm, re.S | re.M).group(0)
                    for n in ("cache_limit_file", "kept_sounds_kb", "cache_used_kb"))
    script = """
set -u
T=$(mktemp -d); CACHE=$T/cache; STORE_ROOT=$T/none; mkdir -p "$CACHE" "$T/sounds"
store_capped() { false; }
%s
head -c 300000 /dev/zero > "$CACHE/a.raw"; head -c 700000 /dev/zero > "$T/sounds/x.pack"
a=$(cache_used_kb); echo "$a $(kept_sounds_kb)"
export PAD_KEPT_SOUNDS=$T/sounds
echo "$(( $(cache_used_kb) - a )) $(kept_sounds_kb)"
unset PAD_KEPT_SOUNDS
echo "$(( $(cache_used_kb) - a ))"
rm -r "$T/sounds"; echo "$(( $(cache_used_kb) - a ))"
rm -rf "$T"
""" % funcs
    out = subprocess.run(["bash", "-s"], input=script.replace("\r", "").encode(),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         timeout=60).stdout.decode().split("\n")
    a, none = map(int, out[0].split())
    more, sounds = map(int, out[1].split())
    assert a >= 292 and none == 0
    assert more == sounds >= 683
    assert int(out[2]) == sounds                          # remembered for a sweep
    assert int(out[3]) == 0                               # gone


def test_the_app_names_the_folder_once_there_is_one(monkeypatch, store):
    from pinball_decryptor.webui import emulate_core as EC
    monkeypatch.setattr(EC, "_wsl_path", lambda p: "/mnt/c/kept")
    monkeypatch.setattr(EC.sys, "platform", "win32")
    assert EC._kept_sounds_env() == []
    os.makedirs(store)
    assert EC._kept_sounds_env() == ["PAD_KEPT_SOUNDS=/mnt/c/kept"]
    monkeypatch.setattr(EC.sys, "platform", "linux")
    assert EC._kept_sounds_env() == ["PAD_KEPT_SOUNDS=" + str(store)]
    monkeypatch.setattr(EC.sys, "platform", "darwin")
    assert EC._kept_sounds_env() == []


def test_the_size_line_is_read():
    from pinball_decryptor.webui.emulate_core import parse_cache_meta
    t = "limit\t64\t5000\t/x\tdisk\nsounds\t1200\ndisk\t1\t2\n"
    assert parse_cache_meta(t)["sounds_kb"] == 1200
    assert parse_cache_meta(t.replace("sounds", "other"))["sounds_kb"] == 0


@pytest.mark.parametrize("code", ("de", "es", "fr"))
def test_the_tile_translates(code):
    from pinball_decryptor.webui import i18n
    out = i18n.catalog(code).lookup(i18n.normalize(
        "30.00 GiB used of its 40.00 GiB cap, 3.10 GiB of it sounds kept for faster extracts"))
    assert out and "kept" not in out
