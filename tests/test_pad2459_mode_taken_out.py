"""PAD-2459: taking a mode out costs a build no more than one with nothing changed.

A mode's sounds share sound banks with other modes' sounds.  With the mode gone, its
record stays in a bank that is otherwise the last build's, so that bank comes out of the
cache as it is; a bank that changes anyway drops it, and nothing of the mode is played.

Fast, no card and no firmware (the PAD-1765 and PAD-1783 fixtures)."""
import json
import types

import pytest

from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern import bank_reuse as BR
from pinball_decryptor.plugins.stern import card_size as CS
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern.spike2 import masterdir as MD
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
from tests.test_pad606_game_sounds_in_banks import _Reader, _image, _rec
from tests.test_pad1765_bank_reuse import _BodyCache, _idents, _unit, _write, fakes  # noqa: F401

MB = 1_000_000


# ---- which banks keep a sound that is not in the project any more ------------------------
def _kept(live, left, was, limit=MB, same=None):
    units = [_unit(i, n) for i, n in live.items()]
    return _idents(BR.split_units_kept(units, was, limit=limit, same=same, left={
        (i,): _unit(i, n) for i, n in left.items()}))


WAS = [[[1], [2], [3]], [[4], [5]]]


def test_a_bank_keeps_the_sound_in_its_place():
    assert _kept({1: 300_000, 3: 300_000, 4: 1000, 5: 1000}, {2: 100_000}, WAS) == [
        [(1,), (2,), (3,)], [(4,), (5,)]]


def test_a_bank_with_none_of_its_sounds_left_is_not_kept():
    assert _kept({4: 1000, 5: 1000}, {1: 1000, 2: 1000, 3: 1000}, WAS) == [[(4,), (5,)]]


def test_a_bank_that_changes_anyway_drops_the_sound():
    # a new sound goes into the bank (2 has the more room), one is missing, one is changed
    assert _kept({1: 100_000, 3: 100_000, 4: 450_000, 5: 450_000, 9: 200_000}, {2: 100_000},
                 WAS) == [[(1,), (3,), (9,)], [(4,), (5,)]]
    assert _kept({1: 1000, 4: 1000, 5: 1000}, {2: 1000}, WAS)[0] == [(1,)]
    assert _kept({1: 1000, 3: 1000, 4: 1000, 5: 1000}, {2: 1000}, WAS,
                 same=lambda i: i != 3)[0] == [(1,), (3,)]


def test_a_new_sound_takes_the_room_of_one_left_in():
    # 1 + 2 + 9 would not fit, 1 + 9 does: no bank more for a sound nothing plays
    assert _kept({1: 500_000, 9: 400_000}, {2: 400_000}, [[[1], [2]]]) == [[(1,), (9,)]]


def test_too_many_banks_gives_up_the_smallest_and_not_all():
    sizes = {1: 700_000, 2: 650_000, 3: 200_000, 4: 150_000, 5: 100_000}
    units = [_unit(i, n) for i, n in sizes.items()]
    was = [[[1]], [[2]], [[3]], [[4], [5]]]

    def split(p, some):
        return BR.split_units_kept(p, some, limit=MB)
    got = BR.split_parts_within([units], was, 3, split)
    assert len(got) == 3
    assert [(1,)] in _idents(got) and [(2,)] in _idents(got)    # only small ones were given up
    assert BR.split_parts_within([units], was, 1, split) is None
    assert BR.split_parts_within([units], [], 9, split) is None
    assert BR.bytes_as_before(got, was) < BR.bytes_as_before(
        BR.split_units_kept(units, was, limit=MB), was)


# ---- the kept bank with it ---------------------------------------------------------------
PARAMS = [{"idx": i, "scale": i} for i in range(1, 9)]


def _bank(tmp_path, wavs, image=b"image.bin"):
    out = {}
    for i, w in wavs.items():
        if not isinstance(w, BR.LeftWav):
            _write(tmp_path / ("s%d.wav" % i), w)
            w = str(tmp_path / ("s%d.wav" % i))
        out[i] = w
    _write(tmp_path / "image-sc05.bin", b"staged")
    _write(tmp_path / "image.bin", image)
    return [BB.BankJob(5, str(tmp_path / "image-sc05.bin"), [], out)]


def _encode(tmp_path, jobs, loops=(), gains=None, refs=None, cache=True):
    return BR.encode_banks("gr", str(tmp_path / "image.bin"), jobs, PARAMS, None,
                           lambda *a: None, loops=loops, gains=gains, level_refs=refs,
                           body_cache=_BodyCache(str(tmp_path / "proj")) if cache else None)


@pytest.fixture
def plan(tmp_path):
    E._sound_plan_begin(str(tmp_path / "proj"))
    yield E._SOUND_PLAN
    E._sound_plan_end()


def _first(tmp_path, plan):
    """A build of sounds 1 and 2, and sound 2 as a later build without its mode has it."""
    got = _encode(tmp_path, _bank(tmp_path, {1: b"one", 2: b"two"}), loops={2},
                  gains={1: -1.5, 2: 2.25}, refs={2: 7})
    made = json.loads(json.dumps(plan.now))["made"]
    assert plan.now["made_base"] == "card-and-encoder"
    assert made["1"][1:] == [False, -1.5, 1] and made["2"][1:] == [True, 2.25, 7]
    return got, BR.LeftWav(2, *made["2"])


@pytest.mark.parametrize("image", [b"image.bin", b"another image.bin"])
def test_the_bank_is_the_last_builds_with_the_mode_gone(tmp_path, fakes, plan, image):  # noqa: F811
    got, left = _first(tmp_path, plan)
    done = (tmp_path / "image-sc05.bin").read_bytes()
    # the build no longer knows the sound: no loop, gain or reference of its own
    again = _encode(tmp_path, _bank(tmp_path, {1: b"one", 2: left}, image), gains={1: -1.5})
    assert again[0][0] == got[0][0] and fakes.runs == [[5]]
    assert (tmp_path / "image-sc05.bin").read_bytes() == done
    # and it can stay for the build after, and come back as it was
    assert plan.now["made"]["2"] == [left.md5, True, 2.25, 7]
    _encode(tmp_path, _bank(tmp_path, {1: b"one", 2: b"two"}, image), loops={2},
            gains={1: -1.5, 2: 2.25}, refs={2: 7})
    assert fakes.runs == [[5]]


def test_a_sound_with_no_file_is_never_encoded(tmp_path, fakes, plan):  # noqa: F811
    _got, left = _first(tmp_path, plan)
    with pytest.raises(BR.LeftBankMiss, match="image-sc05"):            # its neighbour changed
        _encode(tmp_path, _bank(tmp_path, {1: b"ONE", 2: left}), gains={1: -1.5})
    fakes.bad.add(5)                                                    # the check fails
    with pytest.raises(BR.LeftBankMiss):
        _encode(tmp_path, _bank(tmp_path, {1: b"one", 2: left}, b"other"), gains={1: -1.5})
    with pytest.raises(BR.LeftBankMiss):                                # no cache
        _encode(tmp_path, _bank(tmp_path, {1: b"one", 2: left}), cache=False)
    assert fakes.runs == [[5]]


def test_a_sound_matched_to_a_file_is_not_noted(tmp_path, fakes, plan):  # noqa: F811
    _write(tmp_path / "ref.wav", b"ref")
    _encode(tmp_path, _bank(tmp_path, {1: b"one", 2: b"two"}),
            refs={2: E._LEVEL_WAV + str(tmp_path / "ref.wav")})
    assert set(plan.now["made"]) == {"1"}


# ---- builds through the planner ----------------------------------------------------------
#: mode: {idx: bytes}
MODES = {"a": {1: 2 * MB, 2: MB}, "b": {3: 2 * MB, 4: MB}, "c": {5: 3 * MB, 6: MB}}


def _build(monkeypatch, tmp_path, modes, game=None, none_left=False, edit=None):
    """One build's plan for *modes* in the project ``proj``; ``(plan, left, log)``."""
    sizes = {i: n for m in modes.values() for i, n in m.items()}
    sizes.update(game or {})
    img = _image(tmp_path)
    grows = {i: (100, n // 4) for i, n in sizes.items()}
    edits = {}
    for i in sizes:
        f = tmp_path / ("s%d.wav" % i)
        _write(f, b"%d %d" % (i, (edit or {}).get(i, 0)))
        edits[i] = str(f)
    params = [{"idx": i, "chan": 2, "length": 100, "findkey": bytes([i]) * 8}
              for i in range(1, 12)]
    used = [{"idx": i, "request": 900 + i, "music": n > MB, "swap": True, "name": m.upper(),
             "key": "s"} for m, s in modes.items() for i, n in s.items()]
    monkeypatch.delenv("PAD_STERN_AUDIO_CACHE", raising=False)
    monkeypatch.setenv(BB.BANK_CAP_ENV, "1000")
    monkeypatch.setattr(SB, "BANK_SLICE", 5 * MB)
    monkeypatch.setattr(SB, "MAPPED_MAX", 400 * MB)
    monkeypatch.setattr(E, "_read_stock_directory",
                        lambda gr, im: MD.Directory(b"".join(_rec(i) for i in range(13)), 13,
                                                    0x9000, 0))
    logged = []
    E._sound_plan_begin(str(tmp_path / "proj"))
    E._SOUND_PLAN.none_left = none_left
    try:
        for u in used:
            E._host_note("mode|%s|%d" % (u["name"], u["idx"]), u["idx"], u["request"])
        left = E._left_sounds(lambda: {"key"}, grows, edits)
        user = {i: grows[i] for i in game or ()}
        plan = E._plan_sound_banks(
            "game", str(img), params, edits, grows, user, used, _Reader(), None, None,
            lambda t, *a: logged.append(t), game_sids={i: 500 + i for i in game or ()},
            left=left)[0]
        E._sound_plan_made("key", {
            str(i): list(E._SOUND_PLAN.prev["made"][str(i)]) if i in plan.left else
            [E._ChainResultCache.file_md5(w), False, None, i] for i, w in plan.wavs.items()})
        flag = getattr(E._SOUND_PLAN, "left_in", False)
        E._sound_plan_save()
    finally:
        E._sound_plan_end()
    assert flag == bool(plan.left)
    return plan, left, logged


def _banks(plan):
    return {int(c): [e.idx for e in g] for c, g in plan.banks}


def _without(*names):
    return {m: s for m, s in MODES.items() if m not in names}


def test_a_mode_taken_out_changes_no_bank_it_shared(monkeypatch, tmp_path):
    first, left, _ = _build(monkeypatch, tmp_path, MODES)
    was = _banks(first)
    assert not left and not first.left
    home = next(g for g in was.values() if 2 in g)
    assert len(home) > 1
    gone = [m for m, s in MODES.items() if any(i in s for i in home if i != 2) and m != "a"]
    assert gone                                 # sound 2 shares its bank with another mode's
    plan, left, logged = _build(monkeypatch, tmp_path, _without("a"))
    shared = {c: g for c, g in was.items() if any(i not in (1, 2) for i in g)}
    assert _banks(plan) == shared
    assert set(plan.left) == {i for g in shared.values() for i in g if i in (1, 2)}
    assert all(isinstance(plan.wavs[i], BR.LeftWav) and i in plan.grows for i in plan.left)
    assert plan.left[2].entry == {"idx": 2, "request": 902, "music": False, "swap": True}
    assert len([t for t in logged if "no longer in the project stay" in t]) == 1
    assert not [t for t in logged if "idx 2" in t or "A's" in t]
    # the build after that, with nothing changed
    again, _l, _ = _build(monkeypatch, tmp_path, _without("a"))
    assert _banks(again) == shared and set(again.left) == set(plan.left)
    # and with the mode put back: the shared banks as they were, none left in
    back, _l, _ = _build(monkeypatch, tmp_path, MODES)
    assert not back.left and {c: g for c, g in _banks(back).items() if c in shared} == shared


def test_a_changed_neighbour_or_a_new_sound_drops_it(monkeypatch, tmp_path):
    first, _l, _ = _build(monkeypatch, tmp_path, MODES)
    mate = next(i for g in _banks(first).values() if 2 in g for i in g if i > 2)
    plan, left, _ = _build(monkeypatch, tmp_path, _without("a"), edit={mate: 1})
    assert 2 in left and 2 not in plan.left and 2 not in plan.wavs
    # once dropped it is forgotten
    _plan2, left, _ = _build(monkeypatch, tmp_path, _without("a"), edit={mate: 1})
    assert 2 not in left


def test_a_record_in_use_again_is_not_left(monkeypatch, tmp_path):
    _build(monkeypatch, tmp_path, MODES)
    plan, left, _ = _build(monkeypatch, tmp_path, _without("a"), game={2: MB})
    assert 2 not in left and 2 not in plan.left and plan.game[2] == 502


def test_an_older_plan_another_encoder_or_a_second_try_leaves_none(monkeypatch, tmp_path):
    _build(monkeypatch, tmp_path, MODES)
    path = tmp_path / "proj" / E._SOUND_PLAN_FILE
    saved = path.read_text(encoding="utf-8")
    assert not _build(monkeypatch, tmp_path, _without("a"), none_left=True)[1]
    for change in ({"made": None}, {"grow": None}, {"made_base": "other"}, {"made": {"2": 3}},
                   {"grow": {"2": ["x"]}}):
        path.write_text(json.dumps({**json.loads(saved), **change}), encoding="utf-8")
        plan, left, _ = _build(monkeypatch, tmp_path, _without("a"))
        assert not left and not plan.left, change
    path.write_text(saved, encoding="utf-8")
    assert _build(monkeypatch, tmp_path, _without("a"))[1]


# ---- the second try ----------------------------------------------------------------------
@pytest.mark.parametrize("err", [BR.LeftBankMiss("image-sc05.bin"), E.SoundRoomError("no room"),
                                 CS.WontFit(2, 1)])
def test_what_cannot_be_kept_is_built_without(monkeypatch, tmp_path, err):
    rounds, logged = [], []

    def inner(*a, **k):
        rounds.append(getattr(E._SOUND_PLAN, "none_left", False))
        E._HOLE_WRITES.writes.append(len(rounds))
        if len(rounds) == 1:
            E._SOUND_PLAN.left_in = True
            raise err
        assert E._HOLE_WRITES.writes == [2]
        return (None, None, None, None, None)
    monkeypatch.setattr(E, "_compute_patches_inner", inner)
    args = (None, None, str(tmp_path), lambda t, *a: logged.append(t), None, None)
    E._compute_patches_rounds(*args)
    assert rounds == [False, True] and "without them" in logged[0]

    def always(*a, **k):
        E._SOUND_PLAN.left_in = False
        raise err
    monkeypatch.setattr(E, "_compute_patches_inner", always)
    with pytest.raises(type(err)):
        E._compute_patches_rounds(*args)


# ---- image.bin's own sounds --------------------------------------------------------------
def test_image_bin_s_own_sounds_outlive_a_build_with_nothing_changed(tmp_path):
    def build(image=(), bank=()):
        c = E._ChainBodyCache.__new__(E._ChainBodyCache)
        c.dir, c.used, c.hits = str(tmp_path), set(), 0
        for k in bank:
            c.put(k, 1, b"bank")
        seen = set(c.used)
        for k in image:
            c.put(k, 2, b"body")
        BR.keep_image_sounds(c, seen)
        c.prune()
        return {p.stem for p in tmp_path.glob("*.bin")}
    assert build(["a", "b"], ["x"]) == {"a", "b", "x"}
    assert build() == {"a", "b"}                    # the whole result was kept: none asked for
    assert build(bank=["y"]) == {"a", "b", "y"}
    assert build(["b", "c"]) == {"b", "c"}          # only the last build's
    (tmp_path / "image.json").write_text("not json")
    assert build() == set()
    BR.keep_image_sounds(None, set())


def test_the_log_never_says_one_plays():
    said = []
    wav = BR.LeftWav(12, "m", False, None, 12)
    log = E._left_quiet(lambda t, *a: said.append((t, a)), {12: types.SimpleNamespace(wav=wav)})
    log("Modes: %s's own call plays from sound bank image-sc05.bin" % wav, "info")
    log("Modes: KIRYU's own call plays from sound bank image-sc05.bin", "info")
    assert said == [("Modes: KIRYU's own call plays from sound bank image-sc05.bin", ("info",))]


def test_banks_kept_by_earlier_releases_are_still_good():
    """None of this is part of what a sound is encoded by: a change of the fingerprint
    would encode every sound of every project again."""
    names = {"_left_sounds", "_left_give_up", "_left_quiet", "_sound_plan_made",
             "_plan_sound_banks"}
    assert not names & set(E._AUDIO_ENCODER_ROOTS)
