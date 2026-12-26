"""PAD-2505: a mode's own sounds, its lights and its wait for a multiball on every Spike 3 title's newest build: the
gates, the inserts' shot masks (s3ties), the music carriers' picker, the music that lasts as long as its mode, and the
proof's own checks."""
import importlib.util
import json
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from pinball_decryptor.plugins.stern import accessibility as AC
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_sounds as MS
from pinball_decryptor.plugins.stern import spike3_write as W

ROOT = Path(__file__).resolve().parents[1]
PORTS = sorted((ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "ports" / "spike3").glob("*.port"))
NEWEST = ("ac_dc_remastered_0_87", "fallout_le_0_83", "pokemon_le_0_88", "pokemon_pro_0_88", "star_wars_2025_le_0_98",
          "star_wars_2025_pro_0_98", "star_wars_elg_1_10", "transformers_mtmte_le_1_00",
          "walking_dead_remastered_le_0_95")


def _load(name, *rel):
    path = ROOT.joinpath("tools", "spike3_emu", *rel)
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ties():
    return _load("s3ties", "s3ties.py")


@pytest.fixture(scope="module")
def proof():
    return _load("partsproof", "proofs", "partsproof.py")


# ---- the gates ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", NEWEST)
def test_the_newest_build_of_every_title_has_all_three(key):
    prof = MP.profiles()[key + "_spike3"]
    assert not {k for k, _why in prof.cannot} & {"own_sound", "lights", "stack"}


def test_no_newer_build_is_missing_from_the_list():
    sys.path.insert(0, str(ROOT / "scripts"))
    import parity
    assert {p.key for p in parity.newest_spike3()} == {k + "_spike3" for k in NEWEST}


def test_an_older_build_still_says_why_not():
    why = dict(MP.profiles()["fallout_le_0_82_spike3"].cannot)
    assert {"own_sound", "lights", "stack"} <= set(why) and all(why.values())


@pytest.mark.parametrize("title", sorted(MS.TITLES_A64))
def test_a_titles_carriers_are_apart_and_carry_its_spoken_words_too(title):
    c = MS.TITLES_A64[title]
    ids = list(c.calls) + list(c.music)
    assert len(set(ids)) == len(ids) and len(c.calls) == 5 and c.music and c.swap
    key = "%s_%s_spike3" % (title[0], title[1].replace(".", "_"))
    assert key not in AC.SPEAK_CARRIERS_A64             # one table says it, not two
    assert AC.carrier_calls(MP.profiles()[key]) == tuple(c.calls)


# ---- the inserts' shots ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("port", PORTS, ids=lambda p: p.stem)
def test_every_tie_names_a_light_and_a_switch_of_the_port(ties, port):
    text = port.read_text(encoding="utf-8")
    want = ties.masks(text.splitlines())
    if not want:
        assert port.stem.startswith("star_wars_elg")
        return
    assert all(want.values())
    again, n = ties.tie_port(text)
    assert again == text and n >= 10                    # the port on disk is what the table makes


# ---- a mode's music lasts ----------------------------------------------------------------------------------------
def _tone(path, secs, hz=770, rate=44100):
    t = np.arange(int(secs * rate)) / rate
    a = (np.sin(2 * np.pi * hz * t) * 9000).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(a.tobytes())
    return str(path)


def test_music_is_repeated_past_the_record_it_stands_in_for(tmp_path):
    wav = _tone(tmp_path / "m.wav", 6.0)
    floor = 44 * 44100
    a = W._new_pcm(W.NewRecord(wav, 2, 1, 2, 3, MS.bed_min_frames(30, floor), floor), np)
    assert a.shape[1] == 2 and floor <= len(a) < floor + 7 * 44100
    second = np.abs(a[:len(a) // 44100 * 44100, 0]).reshape(-1, 44100).max(1)
    assert second.min() > 8000                          # no second of it is silent


def test_music_outlasts_a_mode_longer_than_its_record(tmp_path):
    wav = _tone(tmp_path / "m.wav", 6.0)
    floor = 10 * 44100
    assert len(W._new_pcm(W.NewRecord(wav, 2, 1, 2, 3, MS.bed_min_frames(60, floor), floor), np)) >= 63 * 44100


def test_a_call_and_a_very_short_music_file_stay_as_they_are(tmp_path):
    call = _tone(tmp_path / "c.wav", 1.5)
    assert len(W._new_pcm(W.NewRecord(call, 1, 1, 2, 3), np)) == int(1.5 * 44100)
    blip = _tone(tmp_path / "b.wav", 0.3)
    assert len(W._new_pcm(W.NewRecord(blip, 2, 1, 2, 3, 44100, 44100), np)) == int(0.3 * 44100)


# ---- the proof's checks ------------------------------------------------------------------------------------------
def _log(*rows):
    return [(t, "[mode] own sound: music 508 " + x) for t, x in rows]


def test_the_proof_fails_music_that_stops(proof):
    runs = proof.music_runs(_log((10, "started"), (40, "fades out at the end (was playing, 0 restart(s))")))
    assert runs == [(10, 40)]
    assert proof.music_kept(runs, [(10, 16, 1.0)]) == (30, 6)
    assert proof.music_kept(runs, [(10, 20, 1.0), (21, 41, 1.0)]) == (30, 30)
    assert proof.music_kept([], [(1, 2, 1.0)]) == (0.0, 0.0)


def test_the_proof_tells_a_blink_from_a_pulse(proof):
    assert proof.lamp_does(np.array([[0], [255]] * 15)) == "blink"
    assert proof.lamp_does(np.array([[v] for v in range(40, 250, 3)])) == "pulse"
    assert proof.lamp_does(np.array([[90]] * 6)) == "still"


# ---- the matrix --------------------------------------------------------------------------------------------------
def test_the_matrix_has_a_row_for_each_part():
    sys.path.insert(0, str(ROOT / "scripts"))
    import parity
    rows = {r["row"]: r["cells"] for r in parity.matrix()["rows"]}
    for row in ("A mode's own sounds", "A mode's lights", "Keep a mode and the game's multiball apart"):
        assert rows[row]["Spike 3"] == "on" and rows[row]["Spike 2"] == "on" and rows[row]["JJP"] == "on"
        assert "" not in rows[row].values()             # every other cell ticks or says why not


def test_the_matrix_reads_jersey_jacks_mode_keys_whole():
    sys.path.insert(0, str(ROOT / "scripts"))
    import parity
    jjp = SimpleNamespace(key="jjp", current_era="")
    assert parity._mode_key("sound_start", "lamps")(jjp)
    assert not parity._mode_key("no_such_key")(jjp)


def test_the_coin_mechanisms_line_is_no_light():
    """a mode that pulses every insert must not switch the coin mechanism on and off"""
    ports = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "ports"
    named = [p.name for p in ports.rglob("*.port")
             if any(ln.startswith("lamp ") and "COIN ENABLE" in ln for ln in p.read_text(encoding="utf-8").splitlines())]
    assert named == []


def test_a_light_is_looked_for_on_the_board_the_games_list_says(proof, tmp_path, monkeypatch, capsys):
    """Fallout's flashers are group 10, the tenth board of its list, which is board 12"""
    n = 60 * 15
    t, b = np.arange(n) / 15.0, np.zeros((n, proof.NODES * proof.IDX), np.uint8)
    b[:, 12 * proof.IDX + 3] = (np.arange(n) * 11) % 251
    np.savez(tmp_path / "p.npz", t=t, b=b, pcm=np.zeros(n, np.int64),
             log=json.dumps([[5.0, "1000 [mode] %s START (x)" % proof.MODE_NAME]]))
    (tmp_path / "pcm").write_bytes(b"")
    (tmp_path / "a.port").write_text("lamp 9            0              FLASHER  # lamp 9, I/O group 10 index 3, at 0,0\n")
    monkeypatch.setattr(proof, "tones", lambda pcm, rate: {hz: [] for _n, hz, _s in proof.TONES})
    monkeypatch.setattr(proof, "boards", lambda game: [2, 4, 7, 14, 0, 1, 8, 9, 10, 12])
    for game, says in (("the game", "1 pulse, 0 neither"), ("", "0 pulse, 1 neither")):
        proof.check(str(tmp_path / "p.npz"), str(tmp_path / "pcm"), str(tmp_path / "a.port"), game=game)
        assert says in capsys.readouterr().out


def test_star_wars_pro_098_has_its_own_light_numbers():
    """0.98 put 276 topper lights ahead of the inserts, as on the LE; with 0.84's numbers a mode lit the cabinet"""
    def lights(port):
        text = (ROOT / "tools/spike2_emu/modes/sdk/ports/spike3" / (port + ".port")).read_text(encoding="utf-8")
        got = {}
        for ln in text.splitlines():
            if ln.startswith(("lamp ", "cablamp ")):
                got.setdefault(ln.split("  #")[0].split(None, 3)[3].strip(), ln.split()[1])
        return got
    old, new, le = lights("star_wars_2025_pro-0.84"), lights("star_wars_2025_pro-0.98"), lights("star_wars_2025_le-0.98")
    assert old["LEFT OUTLANE"] == "129" and new["LEFT OUTLANE"] == le["LEFT OUTLANE"] == "405"
    assert old.keys() == new.keys()
    first = [int(v.split(",")[0]) for v in (old["EXPRESSION LIGHTING L 1"], new["EXPRESSION LIGHTING L 1"])]
    assert first[1] - first[0] == 276
    assert new["SPEAKER L 1"] == old["SPEAKER L 1"]      # ahead of the topper: unmoved
