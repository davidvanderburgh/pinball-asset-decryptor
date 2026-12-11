"""A music-bank re-encode settles each song's codec entry once (fast; no boot,
no card).

``_resolve_entry`` caches a ``(scale, chan)`` only when a probe reads clear
audio in the first 0.6 s.  A song whose head does not lands in the weak map, and
every later call runs that probe again before it looks there.  The stereo
encoder asks for the entry two or three times per 200-frame block, so on Foo
Fighters LE a single song in music_cat05, 13 or 17 re-probed ~115,000 times
(~10 hours) whatever replacement it was given: the Write looked hung.
``_settle_bank_slots`` resolves those keys once before the encode, the way the
cat-0 encoders already do with ``warm_slots_for_grown``.
"""
import multiprocessing as mp

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern.spike2.emulator import Spike2Emu

# One scale's dispatch sub-slots: 0 = stereo codec, 1 = the mono codec.
FN = {(0, 0): 0xA000, (0, 1): 0xA004, (0, 2): 0xA008, (0, 3): 0xA00C}
PLACE = {v: k for k, v in FN.items()}

# A song whose first seconds read as noise through every entry (quiet head),
# and one that reads as clear audio through the mono codec.
QUIET = {((0, 0), 0.6): (0.671, 6468.0), ((0, 0), 3.5): (0.657, 6415.0),
         ((0, 1), 0.6): (0.843, 6412.0), ((0, 1), 3.5): (0.827, 6440.0),
         ((0, 2), 0.6): (0.848, 6406.0), ((0, 2), 3.5): (0.825, 6405.0),
         ((0, 3), 0.6): (0.843, 6413.0), ((0, 3), 3.5): (0.827, 6440.0)}
CLEAR = {((0, 1), 0.6): (0.017, 3503.0), ((0, 1), 3.5): (0.042, 3096.0),
         ((0, 3), 0.6): (0.017, 3504.0), ((0, 3), 3.5): (0.042, 3096.0),
         ((0, 0), 0.6): (0.676, 6435.0), ((0, 0), 3.5): (0.667, 6428.0)}


def _emu(by_idx):
    """A generic-build Spike2Emu with no card: slot resolution is real, each
    probe is counted."""
    emu = Spike2Emu.__new__(Spike2Emu)
    emu._generic = True
    emu._slot_cache = {}
    emu._slot_candidates = lambda p: [(FN[pl], pl) for pl in sorted(FN)]
    emu.probes = 0

    def metrics(p, fnv, secs):
        emu.probes += 1
        return by_idx[p["idx"]].get((PLACE[fnv], secs), (0.85, 6400.0))
    emu._slot_metrics = metrics
    return emu


def _song(idx, scale=27, **kw):
    return dict(idx=idx, scale=scale, chan=1, length=9_000_000, **kw)


def test_without_settling_a_quiet_song_is_probed_on_every_call():
    """The bug: the weak answer is right, but costs a probe pass every time."""
    emu = _emu({0: QUIET})
    song = _song(0)
    emu.recover_entry(song)
    first = emu.probes
    for _ in range(10):
        emu.recover_entry(song)
    assert emu.probes > first + 10


def test_a_quiet_single_song_bank_is_probed_once():
    emu = _emu({0: QUIET})
    song = _song(0)
    weak_answer = _emu({0: QUIET}).recover_entry(dict(song))
    E._settle_bank_slots(emu, [song], [0])
    settled = emu.probes
    for _ in range(1000):
        assert emu.recover_entry(song) == weak_answer
    assert emu.probes == settled
    assert emu._slot_cache == {(27, 1): weak_answer}
    assert emu._weak_slots() == {}


def test_an_unedited_song_of_the_bank_decides_the_key():
    emu = _emu({0: QUIET, 1: CLEAR})
    rows = [_song(0), _song(1)]
    E._settle_bank_slots(emu, rows, [0])
    assert emu._slot_cache == {(27, 1): FN[(0, 1)]}
    assert emu.recover_entry(rows[0]) == FN[(0, 1)]


def test_a_clear_edited_song_settles_as_it_always_did():
    emu = _emu({0: CLEAR})
    E._settle_bank_slots(emu, [_song(0)], [0])
    assert emu._slot_cache == {(27, 1): FN[(0, 1)]}
    settled = emu.probes
    emu.recover_entry(_song(0))
    assert emu.probes == settled


def test_unedited_keys_are_left_alone():
    emu = _emu({0: CLEAR, 1: QUIET})
    E._settle_bank_slots(emu, [_song(0), _song(1, scale=28)], [0])
    assert (28, 1) not in emu._slot_cache


def test_a_song_that_cannot_resolve_is_left_to_the_encode():
    emu = _emu({0: QUIET})

    def boom(p):
        raise RuntimeError("no decode")
    emu.recover_entry = boom
    E._settle_bank_slots(emu, [_song(0)], [0])
    assert emu._slot_cache == {}


# ---- Cancel while a bank is still encoding ------------------------------

class _NeverDone:
    def next(self, timeout=None):
        raise mp.TimeoutError


class _Pool:
    terminated = False

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def imap_unordered(self, fn, tasks):
        return _NeverDone()

    def terminate(self):
        _Pool.terminated = True


class _Ctx:
    Pool = _Pool


def test_cancel_stops_a_bank_that_is_still_encoding(monkeypatch):
    from pinball_decryptor.plugins.stern.spike2 import parallel
    monkeypatch.setattr(E, "_FORCE_SERIAL_ENCODE", False)
    monkeypatch.setattr(E, "_BANK_CANCEL_POLL_S", 0.01)
    monkeypatch.setattr(parallel, "emulators_that_fit", lambda per, want: want)
    monkeypatch.setattr(mp, "get_context", lambda method: _Ctx)
    _Pool.terminated = False
    asks = []

    def cancel():
        asks.append(1)
        return len(asks) > 3          # the user cancels while it runs

    tasks = [("g", "i", 1, c, "sc", [(0, "w")], {}) for c in (5, 13)]
    assert E._run_bank_encode(tasks, lambda *a, **k: None, None, cancel) is None
    assert _Pool.terminated


def test_a_single_bank_runs_where_cancel_can_stop_it(monkeypatch):
    """A Write that replaces one song is one bank: it used to encode in the
    app's own process, where Cancel waited for the whole song."""
    from pinball_decryptor.plugins.stern.spike2 import parallel
    monkeypatch.setattr(E, "_FORCE_SERIAL_ENCODE", False)
    monkeypatch.setattr(E, "_BANK_CANCEL_POLL_S", 0.01)
    monkeypatch.setattr(parallel, "emulators_that_fit", lambda per, want: 1)
    monkeypatch.setattr(mp, "get_context", lambda method: _Ctx)

    def in_process(*a, **k):
        raise AssertionError("encoded in the app's own process")
    monkeypatch.setattr(E, "_derive_encode_bank", in_process)
    _Pool.terminated = False
    asks = []

    def cancel():
        asks.append(1)
        return len(asks) > 3

    tasks = [("g", "i", 1, 17, "sc", [(0, "w")], {})]
    assert E._run_bank_encode(tasks, lambda *a, **k: None, None, cancel) is None
    assert _Pool.terminated
