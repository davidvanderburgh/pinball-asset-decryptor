"""PAD-494 on the Replace Audio tab: a sound's files for the other MUSIC MODES.

The row menu's "Music modes" (choose / play / take off a mode's sound, name the modes), the
row's badge and words, the sidecar (``sound_modes``) a Write reads, and a slot or a game that
cannot have them saying why. The Stern plugin's answer is stubbed (no card)."""

import os

from pinball_decryptor.webui.shellx_common import reveal_menu_label
from tests.test_webui_audio import _open, _project, _sidecar, _wav
from tests.webui_harness import web_app

REL = "audio/idx0001 - Jackpot.wav"


def _offer(monkeypatch, why="", slots=None):
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    monkeypatch.setattr(SMo, "offer", lambda project, rels, probe=True: (
        why, {rel: (slots or {}).get(rel, "") for rel in rels}))


def _row(w, rel):
    return next(r for r in w.state("audio")["rows"] if r["k"] == rel)


def _modes_entry(w, rel):
    items = w.call("audio.menu", rel, [rel])
    return next((i for i in items if str(i.get("label", "")).startswith("Music modes")), None)


def _labels(entry):
    return [s["label"] for s in entry["submenu"] if not s.get("sep")]


def test_a_sound_takes_a_file_for_another_music_mode(tmp_path, monkeypatch):
    _offer(monkeypatch)
    proj = _project(tmp_path)
    mine = str(tmp_path / "mine" / "Orchestral jackpot.wav")
    _wav(mine)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        entry = _modes_entry(w, REL)
        assert entry["label"] == "Music modes" and entry["icon"] == "music"
        # four modes to start with, named as the tester asked: Standard, Custom A, Custom B...
        assert _labels(entry) == ["Mode 2 (Custom A): choose a sound…",
                                  "Mode 3 (Custom B): choose a sound…",
                                  "Mode 4 (Custom C): choose a sound…",
                                  "Add a music mode…", "Name the music modes…"]
        w.answers.append(mine)
        assert w.call("audio.menu_action", "mode_pick:2", REL) is True
        assert w.asked[-1]["title"] == "Choose the sound %s plays in music mode 2 (Custom A)" % REL
        assert _sidecar(proj)["sound_modes"] == {"names": [], "slots": {REL: {"2": os.path.normpath(mine)}},
                                                 "levels": {}}
        r = _row(w, REL)
        assert r["md"] == [2]
        assert r["md_tip"] == ("Music modes - the machine's MUSIC MODE setting picks which plays: "
                               "mode 1 (Standard): the game's own sound; "
                               "mode 2 (Custom A): Orchestral jackpot.wav. MUSIC MODE is not on the card "
                               "yet: tick Music Mode on the Service menu tab to put it there.")   # PAD-1393 round 3
        # a slot with a mode's file is a change the build makes
        assert w.state("audio")["status"].startswith("1 of 3 slots changed")
        # the modes' names, one line
        from pinball_decryptor.webui import compat
        monkeypatch.setattr(compat.simpledialog, "askstring",
                            lambda *a, **k: " Standard ,  Orchestral Score ")
        assert w.call("audio.menu_action", "mode_names", REL) is True
        assert _sidecar(proj)["sound_modes"]["names"] == ["Standard", "Orchestral Score"]
        entry = _modes_entry(w, REL)
        assert entry["label"] == "Music modes (1)"
        assert _labels(entry) == ["Mode 2 (Orchestral Score): change Orchestral jackpot.wav…",
                                  "Mode 3 (Custom B): choose a sound…",
                                  "Mode 4 (Custom C): choose a sound…",
                                  "Play mode 2's sound (Orchestral jackpot.wav)",
                                  "Loudness of mode 2's sound (0 dB)…",
                                  "Take off mode 2's sound (Orchestral jackpot.wav)",
                                  reveal_menu_label("Orchestral jackpot.wav"),
                                  "Add a music mode…", "Name the music modes…"]
        assert w.call("audio.menu_action", "mode_play:2", REL) is True
        assert w.state("audio")["panes"]["rep"]["name"] == \
            "Mode 2 (Orchestral Score): Orchestral jackpot.wav"
    # a fresh session has them back, and taking the file off keeps the names
    with web_app(tmp_path / "again", mfr="stern", era="spike2") as w:
        _open(w, proj)
        assert _row(w, REL)["md"] == [2]
        assert w.call("audio.menu_action", "mode_off:2", REL) is True
        assert "md" not in _row(w, REL)
        assert _sidecar(proj)["sound_modes"] == {"names": ["Standard", "Orchestral Score"], "slots": {},
                                                 "levels": {}}


def test_a_mode_file_has_a_loudness_of_its_own(tmp_path, monkeypatch):
    """"Are we able to make the individual loudness setting specific to mode files" - a tester
    who levelled ten songs for their mode files: the song's own box is its own replacement's,
    and each mode file has one of its own (the menu, or the box while it is in the pane)."""
    from pinball_decryptor.webui import compat
    _offer(monkeypatch)
    proj = _project(tmp_path)
    mine = str(tmp_path / "mine" / "Orchestral jackpot.wav")
    _wav(mine)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        w.answers.extend([mine, mine])
        assert w.call("audio.menu_action", "mode_pick:2", REL) is True
        assert w.call("audio.menu_action", "mode_pick:3", REL) is True
        w.call("audio.select", [REL])
        st = w.state("audio")
        assert (st["level_label"], st["level_all"]) == ("", True)   # "Loudness for this clip"
        w.call("audio.set_level", REL, "5")
        assert _sidecar(proj)["audio_levels"] == {REL: 5}
        assert _sidecar(proj)["sound_modes"]["levels"] == {}       # the mode files are not moved
        # the menu: mode 2's own
        monkeypatch.setattr(compat.simpledialog, "askstring", lambda *a, **k: "-4")
        assert w.call("audio.menu_action", "mode_level:2", REL) is True
        assert _sidecar(proj)["sound_modes"]["levels"] == {REL: {"2": -4}}
        assert "Loudness of mode 2's sound (-4 dB)…" in _labels(_modes_entry(w, REL))
        assert "mode 2 (Custom A): Orchestral jackpot.wav at -4 dB; " \
               "mode 3 (Custom B): Orchestral jackpot.wav." in _row(w, REL)["md_tip"]
        # playing mode 3's sound makes the box that file's own
        assert w.call("audio.menu_action", "mode_play:3", REL) is True
        st = w.state("audio")
        assert (st["level"], st["level_label"], st["level_all"]) == (
            "0", "Mode 3's loudness:", False)
        w.call("audio.set_level", REL, "7")
        assert _sidecar(proj)["sound_modes"]["levels"] == {REL: {"2": -4, "3": 7}}
        assert _sidecar(proj)["audio_levels"] == {REL: 5}           # the song's own, untouched
        assert _row(w, REL)["lvl"] == "+5 dB"
        # its own replacement back in the pane: the box is the song's again
        import time
        for rel in ("audio/idx0002.wav", REL):
            w.call("audio.select", [rel])
            time.sleep(0.6)                                       # the row loads 250 ms on
            w.drain()
        st = w.state("audio")
        assert (st["level"], st["level_label"], st["level_all"]) == ("5", "", True)
        # taking a file off takes its loudness with it
        assert w.call("audio.menu_action", "mode_off:2", REL) is True
        assert _sidecar(proj)["sound_modes"]["levels"] == {REL: {"3": 7}}


def test_a_project_from_before_keeps_its_mode_files_loudness(tmp_path, monkeypatch):
    """A record saved before mode files had a loudness of their own: its builds gave each one its
    song's offset, so each starts there (the song's own offset stays the song's)."""
    import json
    _offer(monkeypatch)
    proj = _project(tmp_path)
    mine = str(tmp_path / "mine" / "Orchestral jackpot.wav")
    _wav(mine)
    with open(os.path.join(proj, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio_levels": {REL: 3},
                   "sound_modes": {"names": [], "slots": {REL: {"2": mine, "4": mine}}}}, f)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        assert "Loudness of mode 2's sound (+3 dB)…" in _labels(_modes_entry(w, REL))
        w.call("audio.select", [REL])
        w.call("audio.set_level", REL, "1")
        side = _sidecar(proj)
        assert side["audio_levels"] == {REL: 1}
        assert side["sound_modes"]["levels"] == {REL: {"2": 3, "4": 3}}


def test_more_music_modes_can_be_added_up_to_the_games_most(tmp_path, monkeypatch):
    """"Can the user create more than 3 audio modes?" - four to start with, then up to eight."""
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    from pinball_decryptor.webui import compat
    _offer(monkeypatch)
    proj = _project(tmp_path)
    mine = str(tmp_path / "mine" / "Heisei.wav")
    _wav(mine)
    asked = []
    monkeypatch.setattr(compat.simpledialog, "askstring",
                        lambda title, prompt, initialvalue="", **k: asked.append(initialvalue) or " Heisei  Era ")
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        assert w.call("audio.menu_action", "mode_add", REL) is True
        assert asked[-1] == "Custom D"
        assert _sidecar(proj)["sound_modes"]["names"] == [
            "Standard", "Custom A", "Custom B", "Custom C", "Heisei Era"]
        labels = _labels(_modes_entry(w, REL))
        assert labels[3] == "Mode 5 (Heisei Era): choose a sound…"
        # the same file can go in more than one mode
        w.answers.extend([mine, mine])
        assert w.call("audio.menu_action", "mode_pick:5", REL) is True
        assert w.call("audio.menu_action", "mode_pick:3", REL) is True
        assert _row(w, REL)["md"] == [3, 5]
        assert _sidecar(proj)["sound_modes"]["slots"] == {
            REL: {"3": os.path.normpath(mine), "5": os.path.normpath(mine)}}
        for _ in range(3):
            assert w.call("audio.menu_action", "mode_add", REL) is True
        labels = _labels(_modes_entry(w, REL))
        assert "Mode %d (Heisei Era): choose a sound…" % SMo.MAX_MODES in labels
        assert "Add a music mode…" not in labels                 # eight is the most
        assert w.call("audio.menu_action", "mode_add", REL) is False


def test_a_sound_that_cannot_have_modes_says_why(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    _offer(monkeypatch, slots={REL: SMo.NOT_SOUND})
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        assert _labels(_modes_entry(w, REL)) == ["Why not this sound?"]
        assert w.call("audio.menu_action", "mode_pick:2", REL) is False
        w.answers.append("ok")
        assert w.call("audio.menu_action", "mode_why", REL) is True
        assert w.asked[-1]["message"] == SMo.NOT_SOUND


def test_no_music_modes_where_the_plugin_has_none(tmp_path):
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="cgc") as w:      # PAD-2358 gave BoF, AP and DP music modes
        _open(w, proj)
        assert _modes_entry(w, REL) is None


def test_jjp_project_of_no_known_game_says_why(tmp_path):
    # PAD-2134: JJP has music modes now; a project whose sounds match no game says why it can't have them
    from pinball_decryptor.plugins import mode_sounds as MS
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        _open(w, proj)
        assert _labels(_modes_entry(w, REL)) == ["Why not this sound?"]
        w.answers.append("ok")
        assert w.call("audio.menu_action", "mode_why", REL) is True
        assert w.asked[-1]["message"] == MS.NO_TITLE
