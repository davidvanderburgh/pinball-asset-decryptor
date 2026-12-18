"""PAD-2204: the Spike 3 Editions and Music Mode walk (tools/spike3_emu/proofs/edmusproof.sh + edmus.py) - its
arguments, the row found by name on the grown menu, the presses of one walk, the tone measure, the verdict file and
a whole check on made-up run files. No rig: edmusproof.sh runs it."""
import importlib.util
import json
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROOFS = ROOT / "tools" / "spike3_emu" / "proofs"


@pytest.fixture(scope="module")
def E():
    spec = importlib.util.spec_from_file_location("edmus", PROOFS / "edmus.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_parse_args_good(E):
    assert E.parse_args(["stage", "card", "out"]) == ("stage", ["card", "out"], {})
    assert E.parse_args(["stage", "card", "out", "--port", "p.port"])[2] == {"port": "p.port"}
    assert E.parse_args(["walk", "3", "2", "0", "1", "3"])[0] == "walk"
    assert E.parse_args(["walk", "3", "2", "0", "1", "3", "frames", "m3"])[1][-1] == "m3"
    assert E.parse_args(["mark", "d", "m", "fire_3"])[0] == "mark"
    assert E.parse_args(["check", "out"]) == ("check", ["out"], {})


@pytest.mark.parametrize("argv", [
    [], ["nope"], ["stage", "card"], ["check"], ["check", "a", "b"],
    ["walk", "3", "2", "0", "1", "3", "frames"],          # frames dir without a tag
    ["walk", "3", "x", "0", "1", "3"], ["walk", "3", "-1", "0", "1", "3"],
    ["check", "out", "--port", "p"], ["stage", "c", "o", "--bad", "x"], ["stage", "c", "o", "--port"],
])
def test_parse_args_bad(E, argv):
    with pytest.raises(ValueError):
        E.parse_args(argv)


MENU = {
    "machine_list": ["Game Settings", "Attract Mode", "Audio Content", "Coin Settings"],
    "pages": [
        {"path": "Adjustments > Machine Settings > Audio Content", "rows": [
            {"key": "a1", "caption": "Volume"}, {"key": "musickey", "caption": "MUSIC MODE (*)"}]},
        {"path": "Adjustments > Machine Settings > Attract Mode", "rows": [
            {"key": "x", "caption": "Attract Music"}, {"key": "x2", "caption": "Edition"}]},
        {"name": "Hidden Page", "rows": [{"key": "lost", "caption": "Lost"}]},
    ],
}


def test_find_row_by_key_and_caption(E):
    rank, row, path, r = E.find_row(MENU, key="musickey")
    assert (rank, row, path) == (2, 1, "Adjustments > Machine Settings > Audio Content")
    assert r["caption"] == "MUSIC MODE (*)"
    assert E.find_row(MENU, caption="music mode")[:2] == (2, 1)
    assert E.find_row(MENU, caption="EDITION")[:2] == (1, 1)


def test_find_row_missing(E):
    assert E.find_row(MENU, key="lost") is None            # its page is not in Machine Settings' list
    assert E.find_row(MENU, key="nobody") is None
    assert E.find_row({}, caption="Edition") is None


def test_screen_rank(E):
    ml = ["Machine Operation", "LCD/Lamp", "Audio Settings", "Audio Content", "Attract Mode"]
    assert E.screen_rank(ml, "Machine Operation") == 0
    assert E.screen_rank(ml, "LCD/Lamp") == 3                 # Device Enables, Coil Settings shown before it
    assert E.screen_rank(ml, "Audio Content") == 5            # WD Remastered LE 0.95's screen
    assert E.screen_rank(ml, "Nowhere") is None
    assert E.screen_rank(["Machine Operation", "Device Enables", "Audio Content"], "Audio Content") == 3
    assert E.screen_rank(["LCD/Lamp", "Audio Content"], "Audio Content") == 1


def test_walk_steps(E):
    up = E.walk_steps(2, 1, 1, 3)
    assert up[0][0] == E.DOOR and up[-1][0] == E.DOOR
    buttons = [(b, n) for b, n, _w, _what in up]
    assert (E.NEXT, 2) in buttons and (E.NEXT, E.ADJUSTMENTS_AT) in buttons
    assert all(n > 0 for _b, n in buttons)
    down = E.walk_steps(0, 0, 3, 1)
    assert (E.PREV, 2) in [(b, n) for b, n, _w, _what in down]
    # rank 0 and row 0 drop their NEXT presses; the value presses stay
    assert len(down) == len(up) - 2
    same = [(b, n) for b, n, _w, _what in E.walk_steps(0, 0, 2, 2)]
    assert same.count((E.NEXT, E.ADJUSTMENTS_AT)) == 1 and (E.NEXT, E.MACHINE_AT) in same
    assert not any(b == E.PREV for b, _n in same) and len([b for b, _n in same if b == E.NEXT]) == 2


def _tone(hz, secs=0.5, rate=48000, amp=8000.0):
    return [amp * math.sin(2 * math.pi * hz * i / rate) for i in range(int(secs * rate))]


def test_tone_share(E):
    assert E.tone_share(_tone(700), 48000, 700) > 90
    assert E.tone_share(_tone(700), 48000, 1100) < 5
    assert E.tone_share([0.0] * 1000, 48000, 700) == 0.0
    assert E.tone_share([1.0, 2.0], 48000, 700) == 0.0


def test_verdict_round_trip(E):
    text = E.verdict_lines([(True, "one"), (False, "two words")])
    assert text.splitlines()[0] == "VERDICT FAIL"
    ok, checks = E.parse_verdict(text)
    assert not ok and checks == [(True, "one"), (False, "two words")]
    assert E.parse_verdict(E.verdict_lines([(True, "a")]))[0]
    assert E.verdict_lines([]).startswith("VERDICT FAIL")
    assert E.parse_verdict("PASS a\n") == (False, [])


def test_modes_logged_and_order(E):
    log = ["x music modes: mode 3 from here on", "music modes: mode 3 from here on",
           "other", "music modes: mode 1 from here on", "music modes: mode 2 from here on"]
    assert E.modes_logged(log) == [3, 1, 2]
    assert E.in_order([1, 3, 1, 2], (3, 1, 2))
    assert not E.in_order([3, 2, 1], (3, 1, 2))


def test_pcm_formats(E):
    text = ("[s3alsa] 'default': 44100 Hz, 1 ch, format 2\n"
            "[s3alsa] 'hw:0,0': 48000 Hz, 2 ch, format 2\n[s3alsa] 'default': 48000 Hz, 2 ch, format 2\n")
    assert E.pcm_formats(text) == {"default": (48000, 2, 2), "hw:0,0": (48000, 2, 2)}


def _pcm(chunks, rate=48000):
    """Stereo S16_LE bytes of each (kind, secs): a tone in Hz, or 'game' (a mix of two other notes)."""
    import numpy as np
    out = []
    for kind, secs in chunks:
        t = np.arange(int(secs * rate)) / rate
        x = (np.sin(2 * np.pi * 300 * t) + 0.8 * np.sin(2 * np.pi * 1900 * t)) * 6000 if kind == "game" \
            else np.sin(2 * np.pi * kind * t) * 8000
        out.append(np.repeat(x.astype("<i2"), 2).tobytes())
    return out


def _run(tmp_path, nv, chunks, log_modes=(3, 1, 2), rate=48000, fmt_file="run.out"):
    parts = _pcm(chunks, rate)
    (tmp_path / "pcm.default").write_bytes(b"".join(parts))
    edges = [0]
    for p in parts:
        edges.append(edges[-1] + len(p))
    marks = []
    for i, m in enumerate((3, 1, 2)):
        marks.append({"label": "fire_%d" % m, "t": 100.0 + 3 * i, "pcm": {"default": edges[i]}})
        marks.append({"label": "end_%d" % m, "t": 101.0 + 3 * i, "pcm": {"default": edges[i + 1]}})
    (tmp_path / "marks.jsonl").write_text("".join(json.dumps(m) + "\n" for m in marks))
    if fmt_file:
        (tmp_path / fmt_file).write_text("[s3alsa] 'default': %d Hz, 2 ch, format 2\n" % rate)
    (tmp_path / "mode.log").write_text("".join("music modes: mode %d from here on\n" % m for m in log_modes))
    (tmp_path / "nv.txt").write_text("".join("%s %s\n" % kv for kv in nv.items()))


def test_check_pass(E, tmp_path, capsys):
    _run(tmp_path, {"music_3": 3, "music_1": 1, "music_2": 2, "edition": 2},
         [(1100, 1.0), ("game", 1.0), (700, 1.0)])
    assert E.check(str(tmp_path)) == 0
    ok, checks = E.parse_verdict((tmp_path / "verdict.txt").read_text())
    assert ok and len(checks) == 8


def test_check_fails_on_wrong_tone_and_read_back(E, tmp_path, capsys):
    _run(tmp_path, {"music_3": 3, "music_1": 1, "music_2": "none (no record)", "edition": 1},
         [(700, 1.0), ("game", 1.0), (700, 1.0)], log_modes=(3, 2))
    assert E.check(str(tmp_path)) == 1
    ok, checks = E.parse_verdict((tmp_path / "verdict.txt").read_text())
    failed = [line for good, line in checks if not good]
    assert not ok
    assert any("Music Mode 3: the request played the 1100 Hz tone" in l for l in failed)
    assert any("set to 2 in the menu, the store reads none" in l for l in failed)
    assert any(l.startswith("the runtime took modes 3, 2") for l in failed)
    assert any(l.startswith("Edition set to 2") for l in failed)


def test_check_with_nothing(E, tmp_path, capsys):
    assert E.check(str(tmp_path)) == 1
    assert (tmp_path / "verdict.txt").read_text().startswith("VERDICT FAIL")


@pytest.mark.parametrize("fmt_file", ["alsa.txt", None])
def test_check_44k(E, tmp_path, capsys, fmt_file):
    """The game's stream at 44.1 kHz: the rate comes from s3alsa's line in the game's stderr (alsa.txt), or failing
    that from how fast the PCM grew between the marks (1 s of sound per 1 s of marks here, with 2 s gaps)."""
    _run(tmp_path, {"music_3": 3, "music_1": 1, "music_2": 2, "edition": 2},
         [(1100, 1.0), ("game", 1.0), (700, 1.0)], rate=44100, fmt_file=fmt_file)
    if fmt_file is None:   # the marks' pace: make the gaps real by spacing the times by the bytes
        marks = [json.loads(l) for l in (tmp_path / "marks.jsonl").read_text().splitlines()]
        for m in marks:
            m["t"] = m["pcm"]["default"] / (44100 * 4.0)
        (tmp_path / "marks.jsonl").write_text("".join(json.dumps(m) + "\n" for m in marks))
    assert E.check(str(tmp_path)) == 0


def test_rate_from_marks(E):
    marks = [{"t": 10.0, "pcm": {"default": 0}}, {"t": 15.0, "pcm": {"default": 5 * 44100 * 4 + 999}}]
    assert E.rate_from_marks(marks, "default") == 44100
    assert E.rate_from_marks(marks[:1], "default") is None
    assert E.rate_from_marks(marks, "other") is None
