"""PAD-1886: a shared mode sound never copies the record under another carrier.

The co-op intro's sound and the awards ceremony's music (and the attract flipper, shot and spoken-score sounds) ride
the first carrier, a request the game never plays, whose record the modes leave alone. On David's Heisei + daveyvandy
modes card the modes' own calls had taken every carrier's record but 1247's and 979's; SHIN GODZILLA's beam then
picked 1247's record (sound idx 1788) as the copy it grows on request 1259, and the co-op sounds were left out of the
build. Fast: fake records, no card."""
import wave

import pytest

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern.spike2 import emulator as EMU


def _wav(path, seconds):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\0\0" * int(44100 * seconds))
    return str(path)


def _rec(idx, seconds):
    return {"idx": idx, "length": int(44100 * seconds), "chan": 1, "findkey": bytes([idx & 0xff]) * 8}


@pytest.fixture
def game(monkeypatch, tmp_path):
    """Carriers 900 / 901 play records 1 (3.0 s) / 2 (2.9 s); records 11 (2.5 s) and 12 (2.0 s) are other mono
    sounds."""
    carrier = {900: 1, 901: 2}

    def request_record(elf, head, params, sites, request, mask):
        if request not in carrier:
            raise MW.ModeWriteError("request %d names 16 records, not one sound record" % request)
        return carrier[request]
    monkeypatch.setattr(MW, "request_record", request_record)
    monkeypatch.setattr(EMU, "firmware_build_supported", lambda path: False)
    monkeypatch.setattr(E, "_desc_key_mask", lambda params, sites: 0)
    (tmp_path / "game").write_bytes(b"\0" * 64)
    (tmp_path / "image.bin").write_bytes(b"\0" * 64)
    return [_rec(1, 3.0), _rec(2, 2.9), _rec(11, 2.5), _rec(12, 2.0)]


def _call(tmp_path, slug, cue, seconds):
    return {"slug": slug, "name": slug.upper(), "key": "call:" + cue, "music": False, "swap": True,
            "wav": _wav(tmp_path / ("%s_%s.wav" % (slug, cue)), seconds), "candidates": [900, 901], "request": 900}


def _grow(tmp_path, params, own):
    return E._mode_own_sounds_grow(str(tmp_path / "game"), str(tmp_path / "image.bin"), params, [], {}, {}, own,
                                   str(tmp_path / "work"), lambda *a, **k: None)


def test_calls_copy_plain_records_and_leave_the_carriers_records_alone(game, tmp_path):
    own = [_call(tmp_path, "king_caesar", "absorb", 2.4), _call(tmp_path, "final_wars", "beam", 1.9)]
    edits, _grows, used = _grow(tmp_path, game, own)
    hosts = {u["slug"]: u["idx"] for u in used}
    assert set(hosts.values()) <= {11, 12}              # never record 1 or 2, though each was free
    assert 1 not in edits and 2 not in edits
    # so a carrier is left for the co-op intro's sound (and the attract, shot and spoken-score sounds)
    busy = set(edits) | {u["idx"] for u in used}
    assert {1, 2} - busy == {1, 2}


def test_a_call_no_plain_record_fits_still_takes_its_carriers_own(game, tmp_path):
    params = [p for p in game if p["idx"] in (1, 2)]
    edits, _grows, used = _grow(tmp_path, params, [_call(tmp_path, "king_caesar", "absorb", 2.4)])
    assert [u["idx"] for u in used] == [2] and 2 in edits    # the shortest carrier that holds it, as before
