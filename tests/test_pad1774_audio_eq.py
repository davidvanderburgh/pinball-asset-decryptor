"""PAD-1774: EQ and mastering for audio replacements.

The per-sound settings, the ffmpeg chain they make, staging a replacement
through it (every manufacturer's sounds go through the same staging), the
match to the stock sound, and the Replace Audio tab's EQ window calls."""

import json
import os
import re
import wave

import numpy as np
import pytest

from pinball_decryptor.core import audio, audio_eq, audio_slots
from pinball_decryptor.core import checksums

needs_ffmpeg = pytest.mark.skipif(not audio.find_ffmpeg(),
                                  reason="needs ffmpeg")

RATE = 44100


def _write(path, x, rate=RATE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    x = np.clip(x, -1, 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((x * 32767).astype("<i2").tobytes())


def _read(path):
    with wave.open(path, "rb") as w:
        n = w.getnframes()
        data = np.frombuffer(w.readframes(n), dtype="<i2")
        return data.astype(float) / 32768, w.getframerate()


def _tone_power(x, rate, f):
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    freqs = np.fft.rfftfreq(len(x), 1.0 / rate)
    sel = (freqs > f * 0.9) & (freqs < f * 1.1)
    return 10 * np.log10(spec[sel].sum() + 1e-20)


def _two_tones(seconds=1.0):
    t = np.arange(int(seconds * RATE)) / RATE
    return 0.3 * np.sin(2 * np.pi * 60 * t) + 0.3 * np.sin(2 * np.pi * 2000 * t)


# ---------------------------------------------------------------- settings

def test_default_settings_make_no_chain():
    assert audio_eq.filter_chain({}) == ""
    assert audio_eq.filter_chain(dict(audio_eq.DEFAULTS)) == ""
    assert audio_eq.compact(dict(audio_eq.DEFAULTS)) == {}
    assert not audio_eq.is_active(None)
    assert audio_eq.describe({}) == ""


def test_chain_has_each_stage_in_order_and_a_limiter_that_does_not_normalise():
    eq = {"hp": 100, "ls_g": -3, "b1_g": 2, "b2_g": -4, "hs_g": 1.5,
          "lp": 9000, "deess": 1, "comp": 2, "gain": 3}
    chain = audio_eq.filter_chain(eq)
    names = [re.sub(r"^(\[\w+\])+", "", p).split("=")[0]
             for p in re.split("[,;]", chain)]
    assert names == ["highpass", "lowshelf", "equalizer", "equalizer",
                     "highshelf", "lowpass",
                     # the de-esser (PAD-2758)
                     "aresample", "acrossover", "acompressor", "amix",
                     "volume",
                     "acompressor", "volume", "alimiter"]
    assert "level=0" in chain.split(",")[-1]


def test_settings_are_clamped_and_kept_compact():
    n = audio_eq.normalize({"hp": 5, "ls_g": 40, "b1_q": 0, "comp": 9,
                            "gain": "x", "bogus": 1, "lp": -3})
    assert n["hp"] == 20 and n["ls_g"] == 12 and n["b1_q"] == 0.3
    assert n["comp"] == 3 and n["gain"] == 0.0 and n["lp"] == 0
    assert "bogus" not in n
    assert audio_eq.compact({"hp": 120, "ls_f": 150}) == {"hp": 120}


@needs_ffmpeg
def test_every_preset_runs_in_ffmpeg(tmp_path):
    src = str(tmp_path / "in.wav")
    _write(src, _two_tones(0.3))
    for name, eq in audio_eq.PRESETS:
        out = str(tmp_path / "out.wav")
        assert audio_eq.render_wav(src, out, eq), name
        assert os.path.getsize(out) > 1000


# ---------------------------------------------------------------- staging

def _project(tmp_path, ext=".wav"):
    folder = str(tmp_path / "proj")
    stock = os.path.join(folder, "audio", "callout.wav")
    t = np.arange(RATE) / RATE
    _write(stock, 0.2 * np.sin(2 * np.pi * 1000 * t))
    if ext == ".ogg":
        ogg = stock[:-4] + ".ogg"
        assert audio.transcode_to(stock, ogg, audio.detect_audio_info(stock))
        os.remove(stock)
    checksums.generate_checksums(folder)
    slots = {s.rel_path: s for s in audio_slots.scan_audio_slots(folder)}
    return folder, slots


@needs_ffmpeg
@pytest.mark.parametrize("ext", [".wav", ".ogg"])
def test_staging_applies_the_eq(tmp_path, ext):
    folder, slots = _project(tmp_path, ext)
    rel = "audio/callout" + ext
    rep = str(tmp_path / "mine.wav")
    _write(rep, _two_tones())
    lines = []
    staged, bad = audio_slots.stage_replacements(
        slots, {rel: rep}, assets_dir=folder,
        log_cb=lambda t, l="info": lines.append(t),
        eq_by_rel={rel: {"hp": 400}})
    assert (staged, bad) == (1, [])
    assert any("EQ: high-pass 400 Hz" in t for t in lines)
    out = str(tmp_path / "check.wav")
    assert audio_eq.render_wav(slots[rel].abs_path, out, {})
    x, rate = _read(out)
    # the 60 Hz tone is cut far below the 2 kHz one it came in level with
    assert _tone_power(x, rate, 2000) - _tone_power(x, rate, 60) > 20


@needs_ffmpeg
def test_staging_without_eq_keeps_the_bass_and_a_changed_eq_converts_again(
        tmp_path):
    folder, slots = _project(tmp_path)
    rel = "audio/callout.wav"
    rep = str(tmp_path / "mine.wav")
    _write(rep, _two_tones())
    audio_slots.stage_replacements(slots, {rel: rep}, assets_dir=folder)
    x, rate = _read(slots[rel].abs_path)
    assert abs(_tone_power(x, rate, 2000) - _tone_power(x, rate, 60)) < 3

    lines = []
    log = lambda t, l="info": lines.append(t)               # noqa: E731
    audio_slots.stage_replacements(slots, {rel: rep}, assets_dir=folder,
                                   log_cb=log)
    assert any("already converted" in t for t in lines)      # cache kept it
    lines.clear()
    audio_slots.stage_replacements(slots, {rel: rep}, assets_dir=folder,
                                   log_cb=log, eq_by_rel={rel: {"hp": 400}})
    assert not any("already converted" in t for t in lines)
    x, rate = _read(slots[rel].abs_path)
    assert _tone_power(x, rate, 2000) - _tone_power(x, rate, 60) > 20
    # the same EQ again: nothing to convert
    lines.clear()
    audio_slots.stage_replacements(slots, {rel: rep}, assets_dir=folder,
                                   log_cb=log, eq_by_rel={rel: {"hp": 400}})
    assert any("already converted" in t for t in lines)


@needs_ffmpeg
def test_a_big_boost_is_limited_not_clipped(tmp_path):
    src = str(tmp_path / "in.wav")
    _write(src, _two_tones())
    out = str(tmp_path / "out.wav")
    assert audio_eq.render_wav(src, out, {"gain": 18, "b2_g": 12})
    x, _r = _read(out)
    assert np.abs(x).max() < 0.97


# ---------------------------------------------------------------- matching

def _match_case(tmp_path):
    """A stock sound band-limited to 300 Hz-3.5 kHz with a lift at 1 kHz,
    10 dB down and steady; a full-range replacement, much louder, whose
    level jumps up and down."""
    rng = np.random.default_rng(7)
    n = RATE * 4
    white = rng.standard_normal(n) * 0.1
    raw = str(tmp_path / "white.wav")
    _write(raw, white)
    stock = str(tmp_path / "stock.wav")
    import subprocess
    subprocess.run([audio.find_ffmpeg(), "-v", "error", "-y", "-i", raw, "-af",
                    "highpass=f=300,highpass=f=300,lowpass=f=3500,"
                    "lowpass=f=3500,equalizer=f=1000:t=q:w=1:g=6,volume=-10dB",
                    "-ar", "22050", stock], check=True)
    env = np.where((np.arange(n) // (RATE // 2)) % 2 == 0, 1.0, 0.15)
    rep = str(tmp_path / "rep.wav")
    _write(rep, white * 3 * env)
    return stock, rep


def _tone_error(a, b):
    c = np.array(audio_eq._CENTRES)
    use = (c >= 100) & (c <= 10000)
    d = (a["bands"] - b["bands"])[use]
    d = d - d.mean()
    return float(np.sqrt(np.mean(d ** 2)))


@needs_ffmpeg
def test_match_stock_brings_tone_evenness_and_loudness_close(tmp_path):
    stock, rep = _match_case(tmp_path)
    eq, why = audio_eq.match_stock(stock, rep)
    assert why is None
    assert 200 <= eq["hp"] <= 400 and 2500 <= eq["lp"] <= 4500
    assert eq["comp"] >= 2
    s = audio_eq.measure(audio_eq.decode_mono(stock))
    before = audio_eq.measure(audio_eq.decode_mono(rep))
    after = audio_eq.measure(audio_eq.decode_mono(rep, eq))
    assert _tone_error(after, s) < 0.5 * _tone_error(before, s)
    assert abs(after["level"] - s["level"]) < 1.0
    assert after["spread"] < before["spread"] - 5


@needs_ffmpeg
def test_match_stock_says_why_it_cannot(tmp_path):
    silent = str(tmp_path / "silent.wav")
    _write(silent, np.zeros(RATE))
    loud = str(tmp_path / "loud.wav")
    _write(loud, _two_tones())
    eq, why = audio_eq.match_stock(silent, loud)
    assert eq is None and "stock sound" in why
    eq, why = audio_eq.match_stock(loud, silent)
    assert eq is None and "replacement" in why


def test_the_fit_tracks_ffmpegs_own_filter_shapes():
    """The response the match fits with is the one ffmpeg applies: a
    high-pass is -3 dB at its corner, a +6 dB bell is +6 dB at its centre."""
    r = audio_eq.response_db({"hp": 1000}, [1000.0, 8000.0])
    assert abs(r[0] + 3) < 0.2 and abs(r[1]) < 0.2
    r = audio_eq.response_db({"b1_f": 1000, "b1_g": 6}, [1000.0])
    assert abs(r[0] - 6) < 0.05


# ---------------------------------------------------------------- the tab

def _sidecar(folder):
    with open(os.path.join(folder, ".staged_changes.json"),
              encoding="utf-8") as f:
        return json.load(f)


@needs_ffmpeg
@pytest.mark.parametrize("mfr", ["stern", "jjp"])
def test_tab_eq_window_sets_matches_and_applies_to_all(tmp_path, mfr):
    from tests.test_webui_audio import _open, _project as _tab_project, _wait
    from tests.webui_harness import web_app
    folder = _tab_project(tmp_path)
    rel = "audio/idx0001 - Jackpot.wav"
    rep = str(tmp_path / "mine.wav")
    _write(rep, _two_tones())
    with web_app(tmp_path, mfr=mfr) as w:
        _open(w, folder)
        w.call("audio.select", [rel])
        assert w.call("audio.eq_open", rel) is None          # no file yet
        assert w.state("audio")["eq_enabled"] is False
        w.answers.append(rep)
        w.call("audio.choose", rel)
        w.call("audio.select", [rel])
        assert _wait(w, lambda: w.state("audio")["eq_enabled"] is True)
        data = w.call("audio.eq_open", rel)
        assert data["eq"] == audio_eq.DEFAULTS
        assert [p["name"] for p in data["presets"]][0] == \
            "Small cabinet speakers"
        assert data["can_match"] is True

        got = w.call("audio.eq_set", rel, dict(data["eq"], hp=120, comp=1))
        assert got["desc"] == "high-pass 120 Hz, light compressor"
        assert _sidecar(folder)["audio_eq"] == {rel: {"hp": 120, "comp": 1}}
        assert w.state("audio")["eq_desc"] == got["desc"]
        # the Replacement pane plays and draws the EQ'd copy
        assert _wait(w, lambda: w.state("audio")["panes"]["rep"].get("eq")
                     == got["desc"], timeout=20)
        rep_pane = w.state("audio")["panes"]["rep"]
        assert os.path.basename(rep_pane["path"]).startswith("eq-")
        assert rep_pane["name"] == "mine.wav"

        assert w.call("audio.eq_match", rel) is True
        assert _wait(w, lambda: w.state("audio")["eq_busy"] is False,
                     timeout=60)
        assert _sidecar(folder)["audio_eq"][rel] != {"hp": 120, "comp": 1}

        # Apply to all shown: only the sounds that have a replacement
        w.answers.append("yes")
        assert w.call("audio.eq_apply_all", {"lp": 5000}) is True
        assert _sidecar(folder)["audio_eq"] == {rel: {"lp": 5000}}
        # Reset takes it off and out of the file
        w.call("audio.eq_set", rel, dict(audio_eq.DEFAULTS))
        assert _sidecar(folder)["audio_eq"] == {}


@needs_ffmpeg
def test_build_reads_the_saved_eq(tmp_path):
    """The write's staging gets each sound's EQ from the project file."""
    from tests.test_webui_audio import _open, _project as _tab_project, _wait
    from tests.webui_harness import web_app
    folder = _tab_project(tmp_path)
    rel = "audio/idx0002.wav"
    rep = str(tmp_path / "mine.wav")
    _write(rep, _two_tones(), rate=8000)
    with web_app(tmp_path, mfr="jjp") as w:
        _open(w, folder)
        w.answers.append(rep)
        w.call("audio.choose", rel)
        w.call("audio.select", [rel])
        assert _wait(w, lambda: w.state("audio")["eq_enabled"] is True)
        w.call("audio.eq_set", rel, {"hp": 300})
        app = w.app
        seen = {}
        real = audio_slots.stage_replacements

        def spy(*a, **k):
            seen.update(k.get("eq_by_rel") or {})
            return real(*a, **k)
        audio_slots.stage_replacements = spy
        try:
            pending, staged, bad = w.run(
                lambda: app._stage_pending_audio(folder))
        finally:
            audio_slots.stage_replacements = real
        assert (pending, staged, bad) == (1, 1, [])
        assert seen == {rel: {"hp": 300}}
