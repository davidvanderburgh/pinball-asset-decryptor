"""PAD-1740: "Apply to all shown" reaches the music modes' files.

"I would like to be able to set a bulk loudness adjustment for each music mode individually, or every
single music mode all at once" - the box's offset on one music mode's files, or every music mode's,
for the sounds the list is showing (files in turn with a mode included), the sounds' own replacements
untouched. The Stern plugin's answer is stubbed (no card)."""

import json
import os

from tests.test_pad494_audio_tab import _offer
from tests.test_webui_audio import _open, _project, _sidecar, _wav
from tests.webui_harness import web_app

JACK = "audio/idx0001 - Jackpot.wav"
LOOP = "audio/idx0003 - music loop.wav"


def _setup(tmp_path, monkeypatch):
    _offer(monkeypatch)
    proj = _project(tmp_path)
    f = {}
    for n in ("orch jack", "retro jack", "orch loop", "retro loop", "orch loop 2"):
        f[n] = str(tmp_path / "mine" / (n + ".wav"))
        _wav(f[n])
    with open(os.path.join(proj, ".staged_changes.json"), "w", encoding="utf-8") as fh:
        json.dump({"audio_levels": {JACK: 2},
                   "sound_modes": {"names": ["Standard", "Orchestral", "Retro"],
                                   "slots": {JACK: {"2": f["orch jack"], "3": f["retro jack"]},
                                             LOOP: {"2": f["orch loop"], "3": f["retro loop"]}},
                                   "mode_turns": {LOOP: {"2": [f["orch loop 2"]]}}, "levels": {}}}, fh)
    return proj


def test_the_box_offers_each_music_mode_and_every_one(tmp_path, monkeypatch):
    proj = _setup(tmp_path, monkeypatch)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        assert w.state("audio")["level_modes"] == [
            {"m": 2, "label": "Mode 2 (Orchestral)", "files": 3},
            {"m": 3, "label": "Mode 3 (Retro)", "files": 2}]
        # one mode: its files (the one in turn too), nothing else
        w.answers.append("yes")
        assert w.call("audio.level_apply_all", "4", "mode:2") is True
        assert w.asked[-1]["message"].startswith(
            "Set the loudness offset to +4 dB on mode 2 (Orchestral)'s 3 file(s) for the 2 sound(s)")
        sm = _sidecar(proj)["sound_modes"]
        assert sm["levels"] == {JACK: {"2": 4}, LOOP: {"2": 4}}
        assert sm["mode_turn_levels"] == {LOOP: {"2": {"2": 4}}}
        assert _sidecar(proj)["audio_levels"] == {JACK: 2}              # own replacements untouched
        rows = {r["k"]: r for r in w.state("audio")["rows"]}
        assert "orch jack.wav at +4 dB" in rows[JACK]["md_tip"]
        # every mode
        w.answers.append("yes")
        assert w.call("audio.level_apply_all", "-2", "modes") is True
        assert "every music mode's 5 file(s)" in w.asked[-1]["message"]
        sm = _sidecar(proj)["sound_modes"]
        assert sm["levels"] == {JACK: {"2": -2, "3": -2}, LOOP: {"2": -2, "3": -2}}
        assert sm["mode_turn_levels"] == {LOOP: {"2": {"2": -2}}}
        assert _sidecar(proj)["audio_levels"] == {JACK: 2}
        # No leaves it as it was; 0 clears
        w.answers.append("no")
        assert w.call("audio.level_apply_all", "6", "modes") is False
        assert _sidecar(proj)["sound_modes"]["levels"][JACK] == {"2": -2, "3": -2}
        w.answers.append("yes")
        assert w.call("audio.level_apply_all", "0", "mode:3") is True
        assert w.asked[-1]["message"].startswith("Clear the loudness offset on mode 3 (Retro)'s 2 file(s)")
        sm = _sidecar(proj)["sound_modes"]
        assert sm["levels"] == {JACK: {"2": -2}, LOOP: {"2": -2}}


def test_only_the_listed_sounds_and_the_own_scope_stays_as_before(tmp_path, monkeypatch):
    proj = _setup(tmp_path, monkeypatch)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        svc = w.window.service("audio")
        w.run(lambda: setattr(svc, "_visible_rels", [LOOP]))
        w.answers.append("yes")
        assert w.call("audio.level_apply_all", "3", "modes") is True
        assert "for the 1 sound(s)" in w.asked[-1]["message"]
        sm = _sidecar(proj)["sound_modes"]
        assert sm["levels"] == {LOOP: {"2": 3, "3": 3}}
        # a mode none of the listed sounds has: said, nothing set
        w.run(lambda: setattr(svc, "_visible_rels", ["audio/idx0002.wav"]))
        assert w.call("audio.level_apply_all", "3", "mode:2") is False
        assert "None of the sounds listed has a file for mode 2 (Orchestral)" in w.asked[-1]["message"]
        assert w.call("audio.level_apply_all", "3", "mode:x") is False
        # the own scope (and no scope, as the button sent before) is the sounds' own offset
        w.run(lambda: setattr(svc, "_visible_rels", [JACK, LOOP]))
        w.answers.append("yes")
        assert w.call("audio.level_apply_all", "5") is True
        assert _sidecar(proj)["audio_levels"] == {JACK: 5, LOOP: 5}
        assert _sidecar(proj)["sound_modes"]["levels"] == {LOOP: {"2": 3, "3": 3}}
