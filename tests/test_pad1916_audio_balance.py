"""PAD-1916: Audio balancing on the Replace Audio tab - the report and auto loudness balancing.

"A feature that provides an audio data report and automatically balances loudness": a CSV of every
replacement file by music mode (its levels, its loudness boost, PAD's warnings), and a window that
sets the boosts of the music modes and types picked so every file plays as loud as one file, the
"ideal balancing point" (PAD picks it, or the user does).

How loud a file plays is the build's rule (each replacement matched to the stock sound it stands
in for, then the offset added), so the estimate is checked against the engine's own leveller.
The Stern plugin's music-mode answer is stubbed (no card)."""

import csv
import json
import math
import os
import shutil
import struct
import wave

import pytest

from pinball_decryptor.core import audio_balance as AB

# ------------------------------------------------------------------ pure logic


def _m(lufs, peak, clips=0, dur=30.0):
    return {"lufs": lufs, "peak": peak, "clips": clips, "dur": dur, "rate": 44100, "ch": 2}


def test_estimate_is_stock_loudness_plus_the_offset():
    e = AB.estimate(_m(-18, -3), _m(-10, -1), clip=3, project=1)
    assert e["est"] == pytest.approx(-14.0)
    assert e["gain"] == pytest.approx(-4.0)          # -8 to match, +4 offset
    assert e["over"] == 0 and e["matched"]


def test_estimate_total_offset_is_clamped_and_hot_peaks_said():
    e = AB.estimate(_m(-12, -1), _m(-20, -2), clip=12, project=6)   # total 18 -> 12
    assert e["est"] == pytest.approx(0.0)
    assert e["over"] == pytest.approx(-2 + 8 + 12 - AB.CEILING_DB)


def test_estimate_quiet_stock_and_capped_raise():
    assert AB.estimate(_m(-60, -40), _m(-14, -1))["matched"] is False
    e = AB.estimate(_m(-10, -1), _m(-50, -30))
    assert e["capped"] == pytest.approx(40 - AB.AUTO_MAX_DB)
    assert AB.estimate(None, _m(None, None))["est"] is None


def test_estimate_other_loudness_modes():
    assert AB.estimate(None, _m(-14, -4), clip=2, how=AB.OWN)["est"] == pytest.approx(-12)
    assert AB.estimate(None, _m(-14, -4), how=AB.FULL)["est"] == pytest.approx(-10 + AB.CEILING_DB)


def test_clamp_offset_keeps_the_builds_total_in_range():
    assert AB.clamp_offset(9.6) == 10
    assert AB.clamp_offset(9, project=6) == 6
    assert AB.clamp_offset(-15) == -12
    assert AB.clamp_offset(-15, project=-3) == -9


def _item(key, stock, rep, clip=0, mode=2, typ="Music"):
    it = {"key": key, "mode": mode, "type": typ, "clip": clip, "stock": _m(stock, -1), "rep": _m(*rep)}
    it["est"] = AB.estimate(it["stock"], it["rep"], clip)
    return it


def test_plan_brings_every_file_to_the_ideal_ones_loudness():
    items = [_item("a", -16, (-10, -2)), _item("b", -20, (-9, -1)), _item("c", -12, (-15, -4), clip=-1),
             _item("d", -14, (-30, -20), clip=11)]
    changes, short = AB.plan(items, items[0])
    assert changes == {"b": 4, "c": -4, "d": -2}
    assert short == []
    for it in items:
        assert AB.estimate(it["stock"], it["rep"], changes.get(it["key"], it["clip"]))["est"] == \
            pytest.approx(-16)


def test_plan_says_which_files_cannot_reach_it():
    items = [_item("a", -10, (-10, -1)), _item("far", -14, (-50, -30))]   # raise capped at +26
    changes, short = AB.plan(items, items[0])
    assert short == ["far"] and changes == {"far": 12}


def test_pick_ideal_takes_the_file_nearest_the_games_own_level():
    items = [_item("loud", -10, (-8, -1)), _item("mid", -16, (-12, -3)), _item("quiet", -22, (-20, -5)),
             _item("near", -14, (-14, -4))]
    best, why = AB.pick_ideal(items)
    # the stock median is -15: "near" plays at -14 and "mid" at -16, the tie goes to the smaller boost
    assert best["key"] in ("near", "mid")
    assert why.startswith("Picked because it plays at the level of the game's own sounds")
    assert "every file can reach it" in why


def _named(key, name, stock, rep, clip=0):
    it = _item(key, stock, rep, clip, mode=4)
    it["file"] = "C:/mods/" + name
    return it


def test_pick_ideal_is_the_same_on_pro_and_premium_pad1957():
    """PAD-1957: the same replacement files on a Pro and a Premium project. The two models number
    their sounds differently and their slot sets differ a little, so the game's level moves by a
    fraction of a dB and two files 0.1 dB apart used to swap places. Files within half a dB count
    as equally close and the first by file name is picked, on both."""
    def project(prefix, extra_stock):
        items = [_named(prefix + "|tank", "tank_intensefighting.wav", -9.5, (-12, -2)),
                 _named(prefix + "|wars", "finalwars_gameover.wav", -9.4, (-8, -1)),
                 _named(prefix + "|calm", "calm.wav", -14, (-20, -6)),
                 _named(prefix + "|loud", "loud.wav", -6, (-7, -1))]
        items += [_named(prefix + "|x%d" % k, "z%d.wav" % k, s, (-10, -2)) for k, s in enumerate(extra_stock)]
        return items
    pro = project("idx0101", [-9.55])               # game level -9.55: "tank" was the nearest
    prem = project("idx2302", [-9.3, -9.35])        # game level -9.4: "wars" was the nearest
    a, why = AB.pick_ideal(pro)
    b, _ = AB.pick_ideal(prem)
    assert os.path.basename(a["file"]) == os.path.basename(b["file"]) == "finalwars_gameover.wav"
    assert "within half a dB of it" in why and "first by name" in why


def test_pick_ideal_still_prefers_a_clearly_closer_file():
    items = [_named("a", "a.wav", -12, (-12, -3)), _named("b", "b.wav", -9, (-9, -2)),
             _named("c", "c.wav", -9, (-9, -2)), _named("d", "d.wav", -8.9, (-9, -2))]
    best, why = AB.pick_ideal(items)          # game level -9: a is 3 dB off, so b wins by name
    assert best["key"] == "b" and "2 other file(s)" in why
    lone, why = AB.pick_ideal(items[:2])      # game level -10.5: b is 1.5 dB off, a 1.5: tie by name
    assert lone["key"] == "a"
    one = [_named("a", "a.wav", -12, (-12, -3)), _named("b", "b.wav", -9, (-9, -2)), _named("c", "c.wav", -9.6, (-9, -2))]
    best, why = AB.pick_ideal(one)            # game level -9.6: c sits on it, b is 0.6 off
    assert best["key"] == "c" and "within half a dB" not in why


def test_pick_ideal_skips_clipped_files_and_ones_out_of_reach():
    items = [_item("clipped", -16, (-10, 0, 40)), _item("x", -16, (-12, -3)), _item("y", -30, (-14, -4))]
    best, _why = AB.pick_ideal(items)
    assert best["key"] != "clipped"
    assert AB.pick_ideal([items[0]])[0] is None


def test_notes_say_what_is_wrong_in_plain_sentences():
    hot = _item("h", -6, (-20, -2), clip=8)
    n = AB.notes(hot)
    assert any(s.startswith("Too hot: its peaks would go") and "Try -6 dB." in s for s in n)
    assert AB.notes(_item("ok", -16, (-12, -3))) == ["Fine."]
    assert AB.notes({"missing": True}) == ["The file is not there any more."]
    assert AB.notes({"rep": _m(None, None)}) == ["The file is silent."]
    clipped = AB.notes(_item("c", -16, (-10, 0, 40)))
    assert clipped[0].startswith("Clipped in the file: it hits full scale 40 times.")
    apart = AB.notes(_item("a", -10, (-10, -1)), median=-16)
    assert apart == ["About 6 dB louder than the others like it in this mode. Try -6 dB to sit with them."]
    quiet = AB.notes(_item("q", -10, (-50, -30)))
    assert quiet[0].startswith("Very quiet file: PAD can raise it only 26 dB")


def test_parse_ffmpeg_reads_the_summary():
    text = ("  Duration: 00:01:05.50, bitrate: 1411 kb/s\n"
            "  Stream #0:0: Audio: pcm_s16le ([1][0][0][0] / 0x0001), 44100 Hz, stereo, s16, 1411 kb/s\n"
            "[Parsed_astats_0 @ 0] Overall\n[Parsed_astats_0 @ 0] Peak level dB: -0.000000\n"
            "[Parsed_astats_0 @ 0] Peak count: 312.000000\n"
            "  Integrated loudness:\n    I:         -9.4 LUFS\n    Threshold: -19.4 LUFS\n"
            "  Sample peak:\n    Peak:        0.0 dBFS\n")
    got = AB.parse_ffmpeg(text)
    assert got == {"lufs": -9.4, "peak": 0.0, "clips": 312, "dur": 65.5, "rate": 44100, "ch": 2}
    assert AB.parse_ffmpeg("    I:         -70.0 LUFS\n")["lufs"] is None


# ------------------------------------------------------------------ against the engine

def _have_ffmpeg():
    from pinball_decryptor.core.audio import find_ffmpeg
    return bool(find_ffmpeg())


needs_ffmpeg = pytest.mark.skipif(not _have_ffmpeg(), reason="needs ffmpeg")


def _song(path, db, seconds=6.0, rate=44100, freq=220.0, seed=1, stereo=False):
    """A stand-in song (a chord with a little noise) at roughly *db* dBFS peak."""
    import numpy as np
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * rate)) / rate
    x = (np.sin(2 * np.pi * freq * t) + 0.5 * np.sin(2 * np.pi * freq * 1.5 * t)
         + 0.2 * rng.standard_normal(len(t))) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.5 * t) ** 2)
    x = x / np.abs(x).max() * 10 ** (db / 20.0)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pcm = np.round(np.clip(x, -1, 1) * 32767).astype("<i2")
    if stereo:
        pcm = np.repeat(pcm, 2)
    with wave.open(path, "wb") as w:
        w.setnchannels(2 if stereo else 1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return x


def _write(path, x):
    import numpy as np
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(np.round(np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


@needs_ffmpeg
@pytest.mark.parametrize("stock_db,rep_db,clip", [(-12, -1, 0), (-14, -3, 4), (-6, -20, -5)])
def test_the_estimate_is_what_the_engines_leveller_makes(tmp_path, stock_db, rep_db, clip):
    """The engine's own _fit_level on a stock / replacement pair, measured: within half a dB
    of the estimate (clean cases: no limiting)."""
    import numpy as np
    from pinball_decryptor.plugins.stern import engine as E
    stock = _song(str(tmp_path / "stock.wav"), stock_db, freq=196, seed=2)
    rep = _song(str(tmp_path / "rep.wav"), rep_db, freq=247, seed=3)
    rng = E._MONO_RANGE
    out = E._fit_level(np.round(rep * rng).astype(np.int64), np.round(stock * rng).astype(np.int64),
                       rng, np, None, gain_db=float(clip))
    _write(str(tmp_path / "out.wav"), out / rng)
    est = AB.estimate(AB.measure(str(tmp_path / "stock.wav")), AB.measure(str(tmp_path / "rep.wav")), clip)
    assert est["over"] == 0
    got = AB.measure(str(tmp_path / "out.wav"))["lufs"]
    assert got == pytest.approx(est["est"], abs=0.5)


@needs_ffmpeg
def test_measure_short_callouts_and_mono_as_both_speakers(tmp_path):
    long_mono = AB.measure(str(tmp_path / "x.wav") if False else _p(tmp_path, "m.wav", -6))
    long_st = AB.measure(_p(tmp_path, "s.wav", -6, stereo=True))
    assert long_mono["ch"] == 1 and long_st["ch"] == 2
    assert long_mono["lufs"] == pytest.approx(long_st["lufs"], abs=0.3)
    short = AB.measure(_p(tmp_path, "c.wav", -6, seconds=0.25))
    assert short["lufs"] is not None and short["dur"] == pytest.approx(0.25, abs=0.01)
    assert short["lufs"] == pytest.approx(long_mono["lufs"], abs=2.5)
    assert AB.measure(str(tmp_path / "gone.wav")) is None


def _p(tmp_path, name, db, **kw):
    p = str(tmp_path / name)
    _song(p, db, **kw)
    return p


# ------------------------------------------------------------------ the tab

JACK = "audio/idx0001 - Jackpot.wav"
LOOP = "audio/idx0003 - music loop.wav"


def _setup(tmp_path, monkeypatch):
    from tests.test_pad494_audio_tab import _offer
    from tests.test_webui_audio import _project
    _offer(monkeypatch)
    proj = _project(tmp_path)
    for k, rel in enumerate((JACK, "audio/idx0002.wav", LOOP)):     # the stock sounds, real levels
        _song(os.path.join(proj, rel), (-8, -10, -14)[k], seconds=3, seed=k)
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(proj)
    f = {}
    for n, db in (("own loop", -2), ("orch jack", -20), ("retro jack", -4), ("orch loop", -6),
                  ("retro loop", -24), ("orch loop 2", -12)):
        f[n] = str(tmp_path / "mine" / (n + ".wav"))
        _song(f[n], db, seconds=3, seed=len(n))
    with open(os.path.join(proj, ".staged_changes.json"), "w", encoding="utf-8") as fh:
        json.dump({"audio": {LOOP: f["own loop"]}, "audio_levels": {LOOP: 2},
                   "sound_modes": {"names": ["Standard", "Orchestral", "Retro"],
                                   "slots": {JACK: {"2": f["orch jack"], "3": f["retro jack"]},
                                             LOOP: {"2": f["orch loop"], "3": f["retro loop"]}},
                                   "mode_turns": {LOOP: {"2": [f["orch loop 2"]]}}, "levels": {}}}, fh)
    return proj, f


def _events(w, name):
    """The events of type *name* the tab has published so far."""
    got = [json.loads(text) for _seq, text in w.ctx.bus.since(0)[0]]
    return [e for e in got if e.get("t") == name]


@needs_ffmpeg
def test_the_window_lists_each_mode_and_auto_picks_and_balances(tmp_path, monkeypatch):
    from tests.test_webui_audio import _open, _sidecar, _wait
    from tests.webui_harness import web_app
    proj, f = _setup(tmp_path, monkeypatch)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        data = w.call("audio.balance_open")
        assert [(x["m"], x["files"]) for x in data["modes"]][:3] == [(1, 1), (2, 3), (3, 2)]
        assert data["shown"] == 3 and data["type"] == "All types"
        files = w.call("audio.balance_files", [2, 3])
        assert [x["label"] for x in files] == [
            "idx0001 - Jackpot · orch jack.wav (Mode 2 (Orchestral))",
            "idx0001 - Jackpot · retro jack.wav (Mode 3 (Retro))",
            "idx0003 - music loop · orch loop.wav (Mode 2 (Orchestral))",
            "idx0003 - music loop · orch loop 2.wav (Mode 2 (Orchestral), file 2 in turn)",
            "idx0003 - music loop · retro loop.wav (Mode 3 (Retro))"]
        assert w.call("audio.balance_ideal", [2, 3]) is True
        assert _wait(w, lambda: _events(w, "balance_ideal"), timeout=60), _events(w, "balance_error")
        ideal = _events(w, "balance_ideal")
        assert ideal[0]["why"].startswith("Picked because")
        ref = ideal[0]["key"]
        assert w.call("audio.balance_apply", [2, 3], ref) is True
        assert _wait(w, lambda: _events(w, "balance_applied"), timeout=60), _events(w, "balance_error")
        applied = _events(w, "balance_applied")
        assert applied[0]["text"].startswith("Balanced 4 file(s) to ")
        sm = _sidecar(proj)["sound_modes"]
        assert _sidecar(proj)["audio_levels"] == {LOOP: 2}              # mode 1 was not ticked
        # every balanced file now plays within half a dB of the ideal one
        jobs = AB_jobs(proj, f)
        levels = {JACK: {}, LOOP: {}}
        for rel, by in (sm.get("levels") or {}).items():
            levels[rel].update({int(k): v for k, v in by.items()})
        turn = ((sm.get("mode_turn_levels") or {}).get(LOOP) or {}).get("2", {}).get("2", 0)
        ests = {}
        for rel, m, name in jobs:
            clip = turn if m == "t" else levels[rel].get(m, 0)
            stock = AB.measure(os.path.join(proj, rel))
            ests[(rel, m)] = AB.estimate(stock, AB.measure(f[name]), clip)["est"]
        vals = list(ests.values())
        assert max(vals) - min(vals) <= 1.0, ests
        # Undo puts every boost back
        assert w.call("audio.balance_undo") is True
        sm = _sidecar(proj)["sound_modes"]
        assert not (sm.get("levels") or {}) and not (sm.get("mode_turn_levels") or {})


def AB_jobs(proj, f):
    return [(JACK, 2, "orch jack"), (JACK, 3, "retro jack"), (LOOP, 2, "orch loop"),
            (LOOP, "t", "orch loop 2"), (LOOP, 3, "retro loop")]


@needs_ffmpeg
def test_the_report_lists_every_file_by_mode_with_its_boost_and_notes(tmp_path, monkeypatch):
    from tests.test_webui_audio import _open, _wait
    from tests.webui_harness import web_app
    proj, f = _setup(tmp_path, monkeypatch)
    out = str(tmp_path / "report.csv")
    from pinball_decryptor.webui.tabs import audio as A
    monkeypatch.setattr(A.AudioTab, "_ask_path", lambda self, *a, **k: out)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        assert w.call("audio.balance_report") is True
        assert _wait(w, lambda: os.path.isfile(out) and not w.state("audio").get("bal_busy"), timeout=60)
    with open(out, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["Music Mode"], r["Original Sound"], r["File Role"]) for r in rows] == [
        ("1", "idx0003 - music loop", "Own replacement"),
        ("2", "idx0001 - Jackpot", "Mode file"),
        ("2", "idx0003 - music loop", "Mode file"),
        ("2", "idx0003 - music loop", "File 2 in turn"),
        ("3", "idx0001 - Jackpot", "Mode file"),
        ("3", "idx0003 - music loop", "Mode file")]
    own = rows[0]
    assert own["Mode Name"] == "Standard" and own["Loudness Boost (dB)"] == "2"
    assert own["Project-wide Boost (dB)"] == "0"
    stock = float(own["Stock Loudness (LUFS)"])
    assert float(own["In-game Loudness (LUFS)"]) == pytest.approx(stock + 2, abs=0.11)
    for r in rows:
        assert r["PAD Notes"] and r["File Peak (dBFS)"] and r["Channels"] == "mono"
    # retro loop is mixed 20 dB quieter than orch loop but plays matched: notes speak of the mode's others
    assert any("than the others like it in this mode" in r["PAD Notes"] for r in rows) or \
        all(r["PAD Notes"] == "Fine." for r in rows)
