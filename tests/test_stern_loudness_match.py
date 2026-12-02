"""PAD-1772: replacements are levelled to the stock sound's LOUDNESS (ITU-R
BS.1770, the LUFS meter), not its plain RMS, and the limiter's loss is made
up.  A tester had to add +4 to +5 dB to every Godzilla music replacement: RMS
counts bass at full weight, and the soft limiter took loudness back off the
peaks the match had pushed over the ceiling."""
import numpy as np
import pytest

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import spike1

FS = 44100.0
R = E._STEREO_RANGE


def _tone(freq, amp, secs=4.0, fs=FS):
    t = np.arange(int(fs * secs)) / fs
    return np.sin(2 * np.pi * freq * t) * amp


@pytest.mark.parametrize("fs", [44100.0, 48000.0, 24000.0])
def test_loudness_reads_the_standard_reference_tone(fs):
    # BS.1770: a full-scale 997 Hz sine in one channel reads -3.01 LUFS, in
    # both channels 0.0
    s = np.round(_tone(997, R, fs=fs)).astype(np.int64)
    # (24 kHz: the bilinear design warps a little near Nyquist)
    tol = 0.02 if fs >= 44100 else 0.05
    assert E._loudness(s, R, np, fs=fs) == pytest.approx(-3.01, abs=tol)
    st = np.stack([s, s], 1)
    assert E._loudness(st, R, np, fs=fs) == pytest.approx(0.0, abs=tol)


def test_loudness_gates_out_silence_and_reads_none_for_it():
    s = np.round(_tone(997, R * 0.1)).astype(np.int64)
    padded = np.concatenate([s, np.zeros(len(s) * 3, np.int64)])
    # only the blocks straddling the tone's end differ
    assert E._loudness(padded, R, np) == pytest.approx(E._loudness(s, R, np),
                                                       abs=0.3)
    assert E._loudness(np.zeros(1000, np.int64), R, np) is None
    assert E._loudness(np.zeros(0, np.int64), R, np) is None


def _mix(parts):
    return np.stack([parts, parts], 1)


def test_bass_heavy_replacement_lands_on_stock_loudness():
    # stock: mid-range bed; replacement: the same notes over a big low end.
    # An RMS match counts the 60 Hz at full weight and leaves the result
    # audibly under stock; the loudness match lands on it.
    stock = _mix(_tone(1000, R * 0.3) + _tone(2500, R * 0.15))
    repl = _mix(_tone(60, R * 0.25) + _tone(1000, R * 0.06))
    stock = np.round(stock).astype(np.int64)
    repl = np.round(repl).astype(np.int64)
    out = E._fit_level(repl, stock, R, np, 0.97)
    target = E._loudness(stock, R, np)
    assert E._loudness(out, R, np) == pytest.approx(target, abs=0.2)
    old = np.round(repl * (E._active_rms(stock, np) / E._active_rms(repl, np)))
    assert E._loudness(old.astype(np.int64), R, np) < target - 3.0


def test_limiter_loss_is_made_up_against_a_hot_stock_bed():
    # stock Godzilla music measures -5 to -9 LUFS; a dynamic track matched to
    # it has its peaks folded down by the limiter, which used to cost several
    # dB of loudness
    stock = np.round(_mix(_tone(440, R * 0.6))).astype(np.int64)  # ~-4.7 LUFS
    env = 0.15 + 0.85 * (np.arange(int(FS * 4)) % 22050 < 2000)
    repl = np.round(_mix(_tone(440, R * 0.4) * env)).astype(np.int64)
    target = E._loudness(stock, R, np)
    out = E._fit_level(repl, stock, R, np, 0.97)
    assert np.abs(out).max() < R * 0.97
    assert E._loudness(out, R, np) == pytest.approx(target, abs=0.3)
    # what the RMS match left behind
    g = E._active_rms(stock, np) / E._active_rms(repl, np)
    old = E._soft_limit(repl * g, R * 0.97, np)
    assert E._loudness(old, R, np) < target - 2.0


def test_offset_is_relative_to_stock_loudness(monkeypatch):
    stock = np.round(_mix(_tone(1000, R * 0.2))).astype(np.int64)
    repl = np.round(_mix(_tone(200, R * 0.5))).astype(np.int64)
    target = E._loudness(stock, R, np)
    out = E._fit_level(repl, stock, R, np, 0.97, gain_db=4.0)
    assert E._loudness(out, R, np) == pytest.approx(target + 4.0, abs=0.2)
    monkeypatch.setenv("PAD_STERN_MATCH_GAIN_DB", "-3")
    out = E._fit_level(repl, stock, R, np, 0.97)
    assert E._loudness(out, R, np) == pytest.approx(target - 3.0, abs=0.2)


def test_spike1_match_level_uses_loudness_too():
    lim = 32767.0
    stock = (_tone(1000, 9000, secs=2) + _tone(2500, 4000, secs=2))[:, None]
    repl = (_tone(60, 8000, secs=2) + _tone(1000, 2000, secs=2))[:, None]
    out = spike1._match_level(repl, stock)
    assert np.abs(out).max() <= lim
    assert E._loudness(out, lim, np) == pytest.approx(
        E._loudness(stock, lim, np), abs=0.2)


def test_spike1_match_level_reads_the_slot_rate():
    lim = 32767.0
    fs = 24000.0
    stock = _tone(1000, 9000, secs=2, fs=fs)[:, None]
    repl = (_tone(60, 8000, secs=2, fs=fs) + _tone(3000, 1500, secs=2, fs=fs))[:, None]
    out = spike1._match_level(repl, stock, rate=fs)
    assert E._loudness(out, lim, np, fs=fs) == pytest.approx(
        E._loudness(stock, lim, np, fs=fs), abs=0.2)
