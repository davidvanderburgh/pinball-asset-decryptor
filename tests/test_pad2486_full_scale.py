"""PAD-2486: "Normalize each replacement to full scale" on every maker with Replace Audio, beside
"Keep each replacement's own level" where a build can do that, and Profile vs stock on every maker."""

import csv
import math
import os
import struct
import subprocess
import wave

import pytest

from pinball_decryptor.core import audio_balance as AB
from pinball_decryptor.core import audio_profile, registry
from pinball_decryptor.core.audio import detect_audio_info, find_ffmpeg
from pinball_decryptor.core.audio_slots import AudioSlot, _audio_recipe, stage_replacements

needs_ffmpeg = pytest.mark.skipif(not find_ffmpeg(), reason="needs ffmpeg")
STAMP = {"loudness_v": AB.HOW_VERSION}


def _tone(path, amp, seconds=1.0, rate=44100, channels=1, burst=False):
    """A 440 Hz tone; *burst* adds one short loud moment, so its peak and loudness differ."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    n = int(seconds * rate)
    out = bytearray()
    for i in range(n):
        a = amp * (4 if burst and n // 2 < i < n // 2 + rate // 50 else 1)
        out += struct.pack("<h", int(a * math.sin(2 * math.pi * 440 * i / rate))) * channels
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(out))
    return path


def _slot(path, rel):
    return AudioSlot(rel_path=rel, abs_path=path, ext=os.path.splitext(path)[1],
                     info=detect_audio_info(path), size=os.path.getsize(path))


def _stage(tmp_path, rep, rel="sound/a.wav", project=0, clip=0, how=AB.FULL, **slot_kw):
    path = str(tmp_path / "proj" / rel)
    wav = _tone(os.path.splitext(path)[0] + ".wav", 3000, **slot_kw)
    if path != wav:
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-i", wav, path], check=True)
        os.remove(wav)
    log = []
    done, failed = stage_replacements(
        {rel: _slot(path, rel)}, {rel: rep}, log_cb=lambda m, *a: log.append(m),
        assets_dir=str(tmp_path / "proj"), level_by_rel={rel: clip}, level_rule={"how": how, "project": project})
    assert done and not failed, failed
    return AB.measure(path)["peak"], "\n".join(log)


# -- which rule a saved setting means ---------------------------------------

@pytest.mark.parametrize("adv, how, stern2", [
    ({}, AB.MATCH, AB.MATCH),
    ({"loudness": "nonsense"}, AB.MATCH, AB.MATCH),
    (dict(STAMP, loudness="match"), AB.MATCH, AB.MATCH),
    (dict(STAMP, loudness="full"), AB.FULL, AB.FULL),
    (dict(STAMP, loudness="own"), AB.OWN, AB.FULL),
    ({"loudness": "full"}, AB.OWN, AB.FULL),        # saved when "full" kept the file's own level
])
def test_level_how(adv, how, stern2):
    assert AB.level_how(adv) == how
    assert AB.level_how(adv, own=False) == stern2


@pytest.mark.parametrize("adv, how", [
    ({}, AB.MATCH), (dict(STAMP, loudness="full"), AB.FULL), (dict(STAMP, loudness="own"), AB.OWN),
    ({"loudness": "full"}, AB.OWN)])
def test_the_app_mirrors_the_rule_into_the_environment(monkeypatch, adv, how):
    from pinball_decryptor.app import App
    for var in ("PAD_STERN_MATCH_LOUDNESS", AB.OWN_ENV):
        monkeypatch.setenv(var, "0")
    app = type("A", (), {"_AUDIO_ADV_DEFAULTS": App._AUDIO_ADV_DEFAULTS})()
    App._apply_audio_advanced_env(app, adv)
    try:
        assert AB.how_from_env() == how
        from pinball_decryptor.plugins.stern import engine
        assert engine._match_loudness_enabled() == (how == AB.MATCH)
    finally:
        App._apply_audio_advanced_env(app, {})
    assert AB.OWN_ENV not in os.environ and "PAD_STERN_MATCH_LOUDNESS" not in os.environ


def test_every_maker_with_replace_audio_offers_both():
    registry.load_plugins()
    makers = [m for m in registry.all_manufacturers() if m.capabilities.replace_audio]
    assert len(makers) >= 9
    for m in makers:
        assert AB.normalize_offered(m) and audio_profile.offered(m), m.key


# -- a replacement staged into a loose-file maker's project -----------------

@needs_ffmpeg
@pytest.mark.parametrize("rel", ["sound/a.wav", "sound/a.ogg"])
@pytest.mark.parametrize("slot_kw, rep_kw", [
    ({}, {}),
    ({"channels": 2, "rate": 48000}, {"rate": 22050}),
    ({"rate": 22050}, {"channels": 2}),
])
def test_a_quiet_file_lands_at_full_scale(tmp_path, rel, slot_kw, rep_kw):
    rep = _tone(str(tmp_path / "in" / "r.wav"), 1500, burst=True, **rep_kw)
    peak, log = _stage(tmp_path, rep, rel, **slot_kw)
    assert abs(peak - AB.CEILING_DB) <= 0.25 and peak <= 0
    assert "normalized to full scale" in log


@needs_ffmpeg
def test_a_loud_file_comes_down_to_the_ceiling_and_a_silent_one_stays(tmp_path):
    loud = _tone(str(tmp_path / "in" / "l.wav"), 32767)
    assert abs(_stage(tmp_path, loud)[0] - AB.CEILING_DB) <= 0.25
    silent = _tone(str(tmp_path / "in" / "s.wav"), 0)
    peak, log = _stage(tmp_path, silent, "sound/b.wav")
    assert (peak is None or peak < -90) and "full scale" not in log


@needs_ffmpeg
@pytest.mark.parametrize("rel", ["sound/a.wav", "sound/a.ogg"])
def test_the_offsets_go_on_top(tmp_path, rel):
    rep = _tone(str(tmp_path / "in" / "r.wav"), 1500, burst=True)
    down, _log = _stage(tmp_path, rep, rel, project=-4, clip=-2)
    assert abs(down - (AB.CEILING_DB - 6)) <= 0.3
    at0 = _stage(tmp_path / "z", rep, rel)[0]
    up, log = _stage(tmp_path / "u", rep, rel, project=6)
    assert up <= 0 and "+6 dB" in log
    flat = AB.measure(str(tmp_path / "z" / "proj" / rel))["lufs"]
    driven = AB.measure(str(tmp_path / "u" / "proj" / rel))["lufs"]
    assert at0 <= 0 and driven - flat > 3           # louder, with its peaks folded


@needs_ffmpeg
def test_own_level_is_still_the_files_own(tmp_path):
    rep = _tone(str(tmp_path / "in" / "r.wav"), 3276)
    assert abs(_stage(tmp_path, rep, how=AB.OWN)[0] + 20) <= 0.1


@needs_ffmpeg
def test_measure_reads_the_peak_after_the_filters(tmp_path):
    rep = _tone(str(tmp_path / "r.wav"), 3276)
    assert abs(AB.measure(rep)["peak"] + 20) < 0.1
    assert abs(AB.measure(rep, "volume=10dB")["peak"] + 10) < 0.1


def test_the_staging_recipe_tells_the_rules_apart(tmp_path):
    a = _tone(str(tmp_path / "a.wav"), 1000, seconds=0.1)
    got = {_audio_recipe(_slot(a, "a.wav"), a, a, False,
                         level={"how": how, "project": 0, "clip": 0, "stock": a})
           for how in (AB.MATCH, AB.FULL, AB.OWN)}
    assert len(got) == 3


# -- SAM and Spike 1 --------------------------------------------------------

def test_sam_and_spike1_normalize_and_drive():
    np = pytest.importorskip("numpy")
    from pinball_decryptor.plugins.stern import spike1
    rep = (1000 * np.sin(np.linspace(0, 400, 24000))).astype(np.float32)[:, None]
    orig = rep * 5

    def peak(db, how="full"):
        return 20 * math.log10(float(np.abs(spike1._match_level(rep, orig, db, how=how)).max()) / 32767)
    assert abs(peak(0) - AB.CEILING_DB) < 0.01
    assert abs(peak(-6) - (AB.CEILING_DB - 6)) < 0.01
    assert AB.CEILING_DB - 1 < peak(6) <= 0
    assert abs(peak(0, "own") - 20 * math.log10(1000 / 32767)) < 0.01
    assert not spike1._match_level(rep * 0, orig, 0, how="full").any()


# -- the dialog -------------------------------------------------------------

@pytest.mark.parametrize("mfr, era", [("jjp", None), ("pedretti", None), ("stern", "sam"),
                                      ("stern", "spike1")])
def test_dialog_offers_full_scale_and_own_level(tmp_path, mfr, era):
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        data = w.call("audio.advanced_get")
        assert [c["value"] for c in data["loudness"]] == ["match", "full", "own"]
        for how in ("full", "own"):
            w.call("audio.advanced_set", dict(data["cfg"], loudness=how))
            assert w.call("audio.advanced_get")["cfg"]["loudness"] == how
            assert w.app._audio_level_rule()["how"] == how


def test_a_setting_saved_before_reads_as_own_level(tmp_path):
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        w.call("audio.advanced_set", {"loudness": "own"})
        # Spike 2 cannot keep a file's own level: the row says what it does, and OK leaves the setting
        data = w.call("audio.advanced_get")
        assert data["cfg"]["loudness"] == "full" and data["own"] is False
        w.call("audio.advanced_set", data["cfg"])
        assert w.app._settings["audio_advanced"]["loudness"] == "own"


# -- Profile vs stock -------------------------------------------------------

def test_profile_covers_any_makers_sounds(tmp_path):
    pytest.importorskip("numpy")
    from pinball_decryptor.core import staged_originals
    from pinball_decryptor.core.checksums import generate_checksums, read_checksums
    proj = tmp_path / "p"
    for name in ("a", "b", "c"):
        _tone(str(proj / "sound" / (name + ".wav")), 2000, seconds=0.3, rate=48000)
    generate_checksums(str(proj))
    base = read_checksums(str(proj))["sound/c.wav"]
    staged_originals.snapshot(str(proj), "sound/c.wav", base)
    _tone(str(proj / "sound" / "c.wav"), 30000, seconds=0.3, rate=48000)

    class Mfr:
        key = "jjp"
    logged = []
    path, sounds, replaced, flagged = audio_profile.run(Mfr, str(proj), lambda m, lv="info": logged.append(m))
    assert (sounds, replaced, flagged) == (3, 1, 1)
    rows = {r["file"]: r for r in csv.DictReader(open(path, encoding="utf-8"))}
    assert rows["sound/a.wav"]["status"] == "stock" and rows["sound/a.wav"]["dur_s"] == "0.3"
    assert abs(int(rows["sound/a.wav"]["centroid_hz"]) - 440) < 5       # at the file's own rate
    assert rows["sound/c.wav"]["status"] == "replaced" and "hotter peak" in rows["sound/c.wav"]["flags"]
    assert float(rows["sound/c.wav"]["stock_peak_dbfs"]) < -20
    # the report sits in the project folder: no build may take it for a changed file
    from pinball_decryptor.core.checksums import TRACKING_SIDECARS
    assert audio_profile.CSV_NAME in TRACKING_SIDECARS


@needs_ffmpeg
def test_profile_reads_ogg_and_long_files(tmp_path):
    np = pytest.importorskip("numpy")
    wav = _tone(str(tmp_path / "a.wav"), 8000, seconds=0.5)
    ogg = str(tmp_path / "a.ogg")
    subprocess.run([find_ffmpeg(), "-v", "error", "-i", wav, ogg], check=True)
    got = audio_profile.profile(*audio_profile.load(ogg))
    assert abs(got["peak_dbfs"] + 12.2) < 0.7 and abs(got["centroid_hz"] - 440) < 30
    # past one block, the tone's pitch must not move
    t = np.arange(audio_profile._BLOCK * 2 + 5000) / 44100.0
    assert abs(audio_profile.profile(5000 * np.sin(2 * np.pi * 440 * t))["centroid_hz"] - 440) < 3
