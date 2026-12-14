"""PAD-2100: the end-of-game music WAV on other builds of Cactus Canyon.

PAD-2099 found pin's game_over_music_proc by its exact bytes, four `bl`
offsets included, so a pin rebuilt with any code moved would not match and
Extract silently wrote no ``*_mu_GameOverMusic.wav``.  The calls now match
any `bl`, and Extract says when it cannot give the end of game a file.
"""

import pytest

from pinball_decryptor.plugins.cgc import cc_usb_audio as U
from pinball_decryptor.plugins.cgc import pipeline as cgc_pipeline

from tests.test_cgc_cactus_canyon import _bank, _tone
from tests.test_pad2099_cc_game_over_music import GM, _pin


def _rebuilt(pin=None):
    """*pin* with every `bl` in the routine pointing somewhere else, as a
    rebuild of the program moves them; still valid Thumb-2 `bl`s."""
    pin = bytearray(pin or _pin())
    k = pin.find(U._GAME_OVER_PROC[:4])
    for n, o in enumerate(U._GAME_OVER_BLS):
        pin[k + o] ^= 0x11 * (n + 1)
        pin[k + o + 1] = 0xF0 | ((pin[k + o + 1] + n + 1) & 0x07)
        pin[k + o + 2] ^= 0x5A
    assert bytes(pin) != _pin()
    return bytes(pin)


def test_a_rebuilt_pin_is_still_recognised():
    assert U.game_over_patch_state(_rebuilt()) == "stock"
    assert U.game_over_patch_state(_rebuilt(_pin(U.GAME_OVER_CMD))) \
        == "patched"


def test_a_rebuilt_pin_is_patched_at_the_one_immediate(tmp_path):
    p = tmp_path / "pin"
    p.write_bytes(_rebuilt())
    assert U.set_game_over_music(str(p), True)
    new = p.read_bytes()
    k = new.find(U._GAME_OVER_PROC[:4])
    diff = [i for i, (a, b) in enumerate(zip(_rebuilt(), new)) if a != b]
    assert diff == [k + U._GAME_OVER_IMM]
    assert new[k + U._GAME_OVER_IMM] == U.GAME_OVER_CMD
    assert U.set_game_over_music(str(p), False)
    assert p.read_bytes() == _rebuilt()


@pytest.mark.parametrize("off", [0x02, 0x0A, 0x16, 0x1A, 0x1F])
def test_other_code_still_has_to_match(off):
    # Only the bl offsets are free: any other changed byte is another routine.
    pin = bytearray(_pin())
    k = pin.find(U._GAME_OVER_PROC)
    pin[k + off] ^= 0x01
    assert U.game_over_patch_state(bytes(pin)) == ""


def test_not_a_bl_where_a_bl_was_does_not_match():
    pin = bytearray(_pin())
    k = pin.find(U._GAME_OVER_PROC)
    pin[k + U._GAME_OVER_BLS[0] + 1] = 0x20       # a 16-bit movs, not a bl
    assert U.game_over_patch_state(bytes(pin)) == ""


def test_two_copies_of_the_routine_are_refused():
    assert U.game_over_patch_state(_pin() + _rebuilt()) == ""


def _extract(tmp_path, pin):
    out = tmp_path / "out"
    (out / "ccdata").mkdir(parents=True)
    card = _bank(tmp_path, [("callout.wav", _tone(4000, 3)),
                            (GM, _tone(9000, 5))])
    (out / "ccdata" / "usb.so").write_bytes(open(card, "rb").read())
    if pin is not None:
        (out / "pin").write_bytes(pin)
    p = cgc_pipeline.ExtractPipeline.__new__(cgc_pipeline.ExtractPipeline)
    p.output_dir = str(out)
    logs = []
    p._log = lambda m, level="info": logs.append((level, m))
    p._progress = lambda *a, **k: None
    p._check_cancel = lambda: None
    n = p._extract_usb_audio({"data_dir": "ccdata"})
    wavs = sorted(x.name for x in (out / "new_audio").glob("*GameOver*"))
    return n, wavs, logs


def test_extract_writes_the_wav_for_a_rebuilt_pin(tmp_path):
    pytest.importorskip("numpy")
    n, wavs, logs = _extract(tmp_path, _rebuilt())
    assert n == 3 and wavs == ["0002_" + U.GAME_OVER_NAME]
    assert not any("can't be given its own file" in m for _l, m in logs)


def test_extract_says_why_when_there_is_no_wav(tmp_path):
    pytest.importorskip("numpy")
    n, wavs, logs = _extract(tmp_path, b"\x00" * 300)
    assert n == 2 and wavs == []
    assert ("warning", "  This game version's end-of-game music can't be "
            "given its own file, so it stays the Gold Mine Multiball song.") \
        in logs
