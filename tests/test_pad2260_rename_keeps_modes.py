"""PAD-2260: renaming a sound keeps everything set on it, its music modes above all."""
import json
import os

import pytest

from pinball_decryptor.core import checksums, mod_transfer, mode_log, slot_rename, staged_changes
from pinball_decryptor.plugins.stern import dj_mixer as DJ

from tests.test_gui_audio_rename import _load, _rename, _rows, _wait, _wav
from tests.test_pad2172_mixer_names_existing_project import (  # noqa: F401
    FILES, SONGS, _program, _project, boxes)
from tests.webui_harness import web_app

OLD = "audio/" + FILES[10]
NEW = "audio/idx0010 - GODZILLA.wav"


def _set_up(tmp_path):
    """A project whose song 10 has a replacement, music modes, levels, EQ and a profile."""
    assets = _project(tmp_path)
    mods = tmp_path / "mods"
    mods.mkdir()
    f = {}
    for k in ("main", "m2", "m3", "t2", "m2t2"):
        f[k] = str(mods / (k + ".wav"))
        _wav(f[k])
    saved = {
        "audio": {OLD: f["main"]}, "audio_loop": {OLD: True},
        "audio_levels": {OLD: -3.0},
        "sound_modes": {
            "names": ["", "Metal", "Remix"],
            "slots": {OLD: {"2": f["m2"], "3": f["m3"]}},
            "levels": {OLD: {"2": -4.0}},
            "turns": {OLD: [f["t2"]]}, "random": [OLD],
            "mode_turns": {OLD: {"2": [f["m2t2"]]}}},
    }
    staged_changes.save(assets, saved)
    return assets, f


def test_naming_songs_from_the_mixer_keeps_their_music_modes(tmp_path, boxes, monkeypatch):  # noqa: F811
    assets, f = _set_up(tmp_path)
    raw, _ids = _program(SONGS)
    monkeypatch.setattr(DJ, "project_program", lambda p, card=None: (raw, "card.raw"))
    with web_app(tmp_path, mfr="stern") as w:
        _load(w, assets)
        svc = w.window.service("audio")
        assert set(svc._modes.get(OLD, {})) == {2, 3}, svc._modes
        assert w.call("audio.name_mixer_songs") is True
        assert _wait(w, lambda: NEW in _rows(w) and not w.state("audio")["scanning"],
                     timeout=20), (_rows(w), boxes)
        assert set(svc._modes.get(NEW, {})) == {2, 3}, svc._modes
        assert svc._turns.get(NEW) and NEW in svc._random and svc._mode_turns.get(NEW)
        svc._save_staged_changes()
    saved = staged_changes.load(assets)
    sm = saved["sound_modes"]
    assert OLD not in json.dumps(saved)
    assert set(sm["slots"][NEW]) == {"2", "3"}
    assert sm["levels"][NEW] == {"2": -4.0}
    assert saved["audio"][NEW] == f["main"] and saved["audio_levels"][NEW] == -3.0
    with web_app(tmp_path / "again", mfr="stern") as w:
        _load(w, assets)
        assert set(w.window.service("audio")._modes.get(NEW, {})) == {2, 3}


def test_a_typed_name_keeps_them_too(tmp_path):
    assets, f = _set_up(tmp_path)
    new = "audio/idx0010 - Main theme.wav"
    with web_app(tmp_path, mfr="stern") as w:
        svc = _load(w, assets)
        _rename(w, OLD, "Main theme", "music")
        assert set(svc._modes[new]) == {2, 3} and svc._assign[new] == f["main"]
        assert w.call("audio.rename", new, "", "music") is True        # and back to its bare number
        assert set(svc._modes["audio/idx0010.wav"]) == {2, 3}
    sm = staged_changes.load(assets)["sound_modes"]
    assert list(sm["slots"]) == ["audio/idx0010.wav"] and sm["random"] == ["audio/idx0010.wav"]


def test_a_rename_behind_the_open_tab_keeps_them(tmp_path):
    """Auto-name renames while the tab holds the project: a save in the middle and the rescan at
    the end both follow it."""
    assets, f = _set_up(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _load(w, assets)
        with slot_rename.Batch(assets) as batch:
            batch.rename(OLD, NEW)
            w.run(svc._save_staged_changes)
            assert set(staged_changes.load(assets)["sound_modes"]["slots"]) == {NEW}
        w.run(svc._scan_async)
        assert _wait(w, lambda: NEW in _rows(w) and not w.state("audio")["scanning"])
        assert set(svc._modes[NEW]) == {2, 3} and svc._assign[NEW] == f["main"]
        w.run(svc._save_staged_changes)
    saved = staged_changes.load(assets)
    assert OLD not in json.dumps(saved) and set(saved["sound_modes"]["slots"][NEW]) == {"2", "3"}


def test_a_stopped_auto_name_leaves_what_it_renamed_whole(tmp_path):
    assets, _f = _set_up(tmp_path)
    with pytest.raises(RuntimeError):
        with slot_rename.Batch(assets) as batch:
            batch.rename(OLD, NEW)
            raise RuntimeError("cancelled")
    assert set(staged_changes.load(assets)["sound_modes"]["slots"]) == {NEW}
    assert checksums.changed_rels(assets, [NEW]) == set()


def test_saved_names_and_music_id_keep_them(tmp_path, monkeypatch):
    from pinball_decryptor.core import musicid, name_memory
    assets, _f = _set_up(tmp_path)
    md5 = checksums.read_baseline_any(assets)[OLD]
    monkeypatch.setattr(name_memory, "load", lambda: {md5.lower(): "Saved"})
    assert name_memory.apply_saved_names(assets) == 1
    saved = "audio/idx0010 - Saved.wav"
    assert set(staged_changes.load(assets)["sound_modes"]["slots"]) == {saved}
    os.rename(os.path.join(assets, saved), os.path.join(assets, "audio", "idx0010.wav"))
    slot_rename.renamed(assets, {saved: "audio/idx0010.wav"})
    p = musicid.MusicIdPipeline(assets, *([lambda *a: None] * 4), client_key="K")
    assert p._rename([("audio/idx0010.wav", "Song", "Band", 1.0)]) == 1
    assert set(staged_changes.load(assets)["sound_modes"]["slots"]) == {"audio/idx0010 - Band - Song.wav"}


def test_only_the_rename_helper_moves_the_baseline():
    """A renamer that moves the baseline by itself forgets the settings."""
    root = os.path.dirname(os.path.dirname(slot_rename.__file__))
    found = []
    for d, _s, files in os.walk(root):
        for n in files:
            if n.endswith(".py") and n not in ("checksums.py", "slot_rename.py"):
                with open(os.path.join(d, n), encoding="utf-8") as fh:
                    if "rename_in_baseline" in fh.read():
                        found.append(n)
    assert not found


def test_rekey_moves_chains_paths_profiles_and_transfers(tmp_path):
    a, b, c = "audio/idx1.wav", "audio/idx2.wav", "audio/idx3.wav"
    full = os.path.join(str(tmp_path), "audio", "idx1.wav")
    data = {"audio": {a: "x", b: "y"}, "audio_cut_rels": [b, a], "jukebox_music": [a],
            "audio_profiles": {"sets": {"2": {"levels": {a: 3}}}},
            "transfers": {"o": {"audio": {a: "x"}, "sound_modes": {b: {"2": full}}}}}
    assert slot_rename.rekey(data, {a: b, b: c}, str(tmp_path))
    assert data["audio"] == {b: "x", c: "y"} and data["audio_cut_rels"] == [c, b]
    assert data["jukebox_music"] == [b] and data["audio_profiles"]["sets"]["2"]["levels"] == {b: 3}
    assert data["transfers"]["o"] == {"audio": {b: "x"}, "sound_modes": {
        c: {"2": os.path.join(str(tmp_path), "audio", "idx2.wav")}}}
    assert not slot_rename.rekey(data, {"audio/none.wav": "audio/other.wav"})


def test_since_only_tells_what_holds_on_disk(tmp_path):
    (tmp_path / "audio").mkdir()
    folder = str(tmp_path)
    (tmp_path / "audio" / "a.wav").write_bytes(b"1")
    with slot_rename.Batch(folder) as batch:
        batch.rename("audio/a.wav", "audio/b.wav")
        batch.rename("audio/b.wav", "audio/c.wav")
    assert batch.done == {"audio/a.wav": "audio/c.wav"}
    got, mark = slot_rename.since(folder, 0)
    assert got == {"audio/a.wav": "audio/c.wav", "audio/b.wav": "audio/c.wav"}
    assert slot_rename.since(folder, mark) == ({}, mark)
    (tmp_path / "audio" / "a.wav").write_bytes(b"1")                 # extracted again
    os.remove(tmp_path / "audio" / "c.wav")
    assert slot_rename.since(folder, 0)[0] == {}


# -- a project an earlier version already took the modes from -------------------

def _lost_project(tmp_path, how):
    """Song 10 was named by an earlier version: its modes are under the old name, in the settings
    (*how* "settings") or only in what a mod transfer wrote down ("transfer")."""
    assets, f = _set_up(tmp_path)
    data = staged_changes.load(assets)
    os.rename(os.path.join(assets, OLD), os.path.join(assets, NEW))
    checksums.rename_in_baseline(assets, {OLD: NEW})
    for k in ("audio", "audio_loop", "audio_levels"):
        data[k] = {NEW: v for v in data[k].values()}
    if how == "transfer":
        data["transfers"] = {"c:/old": {"sound_modes": {
            OLD: {"2": f["m2"], "3": f["m3"], "t2": f["t2"]}}}}
        data["sound_modes"] = {"names": ["", "Metal", "Remix"], "slots": {}, "levels": {}}
    staged_changes.save(assets, data)
    return assets, f


@pytest.mark.parametrize("how", ["settings", "transfer"])
def test_opening_the_project_offers_the_lost_modes_back(tmp_path, monkeypatch, how):
    from pinball_decryptor.webui import compat
    assets, f = _lost_project(tmp_path, how)
    asked = []
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda t, m, **k: asked.append((t, m)) or True)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _load(w, assets)
        assert _wait(w, lambda: set(svc._modes.get(NEW, {})) == {2, 3}), (asked, svc._modes)
        assert svc._turns[NEW] == [f["t2"]]
    assert len(asked) == 1 and "1 sound(s) lost their music modes" in asked[0][1]
    with web_app(tmp_path / "again", mfr="stern") as w:
        svc = _load(w, assets)
        assert set(svc._modes[NEW]) == {2, 3}
    assert len(asked) == 1


def test_a_no_is_not_asked_again(tmp_path, monkeypatch):
    from pinball_decryptor.webui import compat
    assets, _f = _lost_project(tmp_path, "transfer")
    asked = []
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda t, m, **k: asked.append(m) and False)
    for d in ("one", "two"):
        with web_app(tmp_path / d, mfr="stern") as w:
            svc = _load(w, assets)
            assert _wait(w, lambda: asked)
            w.run(lambda: None)
            assert not svc._modes
    assert len(asked) == 1


def test_lost_modes_leaves_alone_what_it_cannot_be_sure_of(tmp_path):
    f = str(tmp_path / "m.wav")
    _wav(f)
    data = {"transfers": {"o": {"sound_modes": {
        "audio/idx0001.wav": {"2": f}, "audio/idx0002.wav": {"2": f},
        "audio/idx0003.wav": {"2": str(tmp_path / "gone.wav")}, "audio/idx0004.wav": {"2": f}}}},
        "sound_modes": {"slots": {"audio/idx0002 - B.wav": {"2": f}}}}
    rels = ["audio/idx0001 - A.wav", "audio/idx0001 - A again.wav",      # two of them: which one?
            "audio/idx0002 - B.wav",                                     # set again by hand
            "audio/idx0003 - C.wav", "audio/idx0004 - D.wav"]
    lost = slot_rename.lost_modes(data, rels)
    assert lost["sounds"] == ["audio/idx0004 - D.wav"]
    assert lost["gone"] == [str(tmp_path / "gone.wav")]
    assert slot_rename.lost_modes({"transfers": {"o": {"sound_modes": {rels[4]: {"2": f}}}}}, rels) is None


# -- Transfer Mods ---------------------------------------------------------------

def test_transfer_keeps_shots_and_a_mode_only_sounds_settings(tmp_path):
    from tests.test_pad494_mod_routes import BOC, TITLE, _extract
    src, tgt = tmp_path / "old", tmp_path / "new"
    a, b, a2, b2 = ("audio/idx0001 - T.wav", "audio/idx0002.wav",
                    "audio/idx0007.wav", "audio/idx0001.wav")
    _extract(src, {a: TITLE, b: BOC})
    _extract(tgt, {a2: TITLE, b2: BOC})
    shots = [{"mode": 3, "mode_name": "M", "switch": 5, "switch_name": "S", "file": r"C:\m\s.wav"}]
    staged_changes.save(str(src), {
        "audio_levels": {a: 3, b: -2}, "audio_eq": {a: {"bass": 2}}, "audio_cut_rels": [a],
        "jukebox_music": [b],
        "sound_modes": {"names": [], "slots": {a: {"2": r"C:\m\t.wav"}}, "levels": {}, "shots": shots}})
    plan = mod_transfer.plan_transfer(str(src), str(tgt))
    mod_transfer.apply_transfer(str(src), str(tgt), plan)
    got = staged_changes.load(str(tgt))
    assert got["audio_levels"] == {a2: 3, b2: -2}
    assert got["audio_eq"] == {a2: {"bass": 2}} and got["audio_cut_rels"] == [a2]
    assert got["jukebox_music"] == [b2]
    assert got["sound_modes"]["shots"] == shots and set(got["sound_modes"]["slots"]) == {a2}


# -- only the project's log still knows (the version before wiped the old names' record) ---------

def _log(assets, *lines, name="project.log", at="2026-12-20 10:00:%02d"):
    os.makedirs(os.path.join(assets, "logs"), exist_ok=True)
    with open(os.path.join(assets, "logs", name), "a", encoding="utf-8") as fh:
        fh.writelines("[%s] %s\n" % (at % n, ln) for n, ln in enumerate(lines))


def _wiped(tmp_path):
    """Song 10 was given modes in the app, renamed by an earlier version, and a change saved after
    that dropped them. Its other pick still says which folder its files are in."""
    assets, f = _set_up(tmp_path)
    data = staged_changes.load(assets)
    os.rename(os.path.join(assets, OLD), os.path.join(assets, NEW))
    checksums.rename_in_baseline(assets, {OLD: NEW})
    data = {"audio": {NEW: f["main"]}}
    staged_changes.save(assets, data)
    _log(assets,
         "Replace Audio: %s ← gone.wav, for music mode 2 (Metal)." % OLD,
         "Replace Audio: %s ← m2.wav, for music mode 2 (Metal (live) ← x)." % OLD,
         "Replace Audio: %s plays m2t2.wav in turn in mode 2 (Metal) (sound 2 of 2)." % OLD,
         "Replace Audio: %s's sound for music mode 2 (Metal) plays at -4 dB." % OLD,
         "Replace Audio: %s ← m3.wav, for music mode 3 (Remix)." % OLD,
         "Replace Audio: %s plays t2.wav in turn (sound 2 of 2)." % OLD,
         "Replace Audio: %s plays its 2 sounds at random." % OLD,
         "Replace Audio: %s ← main.wav, for music mode 4 (mode 4)." % OLD,
         "Replace Audio: %s no longer has a sound for music mode 4 (mode 4)." % OLD)
    return assets, f


def _boxes(monkeypatch, yes=True, folder=""):
    from pinball_decryptor.webui import compat
    got = []
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda t, m, **k: got.append((t, m)) or yes)
    monkeypatch.setattr(compat.messagebox, "showinfo", lambda t, m, **k: got.append((t, m)))
    monkeypatch.setattr(compat.filedialog, "askdirectory", lambda **k: folder)
    return got


def _lost(assets, look_in=None, again=False):
    data = staged_changes.load(assets)
    rels = ["audio/" + n for n in os.listdir(os.path.join(assets, "audio"))]
    return data, slot_rename.lost_modes(data, rels, mode_log.read(assets, data, look_in), again)


def test_modes_only_the_log_remembers_are_offered_and_restored(tmp_path, monkeypatch):
    assets, f = _wiped(tmp_path)
    got = _boxes(monkeypatch)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _load(w, assets)
        assert _wait(w, lambda: set(svc._modes.get(NEW, {})) == {2, 3}), (got, svc._modes)
        assert svc._modes[NEW] == {2: f["m2"], 3: f["m3"]}
        assert svc._mode_turns[NEW] == {2: [f["m2t2"]]} and svc._turns[NEW] == [f["t2"]]
        assert svc._mode_levels[NEW] == {2: -4} and svc._random == {NEW}
    assert [t for t, _m in got] == ["Put music modes back?"]
    with web_app(tmp_path / "again", mfr="stern") as w:
        assert set(_load(w, assets)._modes[NEW]) == {2, 3}
    assert len(got) == 1


def test_a_no_stays_a_no_until_the_user_looks_again(tmp_path, monkeypatch):
    assets, f = _wiped(tmp_path)
    got = _boxes(monkeypatch, yes=False)
    with web_app(tmp_path, mfr="stern") as w:
        _load(w, assets)
        assert _wait(w, lambda: "modes_let_go" in staged_changes.load(assets)), got
    with web_app(tmp_path / "again", mfr="stern") as w:
        svc = _load(w, assets)
        assert len(got) == 1 and not svc._modes
        got = _boxes(monkeypatch)
        assert w.call("audio.find_lost_modes") is True
        assert _wait(w, lambda: svc._modes.get(NEW) == {2: f["m2"], 3: f["m3"]}), got


def test_the_check_always_answers(tmp_path, monkeypatch):
    got = _boxes(monkeypatch)
    assets = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _load(w, assets)
        assert got == []
        assert w.call("audio.find_lost_modes") is True
        assert _wait(w, lambda: got)
    assert got[0][0] == "Find lost music modes" and "No lost music modes" in got[0][1]


def test_files_that_moved_are_asked_for(tmp_path, monkeypatch):
    assets, f = _wiped(tmp_path)
    new = tmp_path / "moved" / "deep"
    new.mkdir(parents=True)
    for k in ("m2", "m3", "t2", "m2t2"):
        os.replace(f[k], new / (k + ".wav"))
    got = _boxes(monkeypatch, folder=str(tmp_path / "moved"))
    with web_app(tmp_path, mfr="stern") as w:
        svc = _load(w, assets)
        assert _wait(w, lambda: set(svc._modes.get(NEW, {})) == {2, 3}), got
        assert svc._modes[NEW][2] == str(new / "m2.wav") and svc._turns[NEW] == [str(new / "t2.wav")]
    assert [t for t, _m in got] == ["Find the music files?"] and "m2.wav" in got[0][1]


def test_missing_files_are_told_once(tmp_path, monkeypatch):
    assets, f = _wiped(tmp_path)
    for k in ("m2", "m3", "t2", "m2t2"):
        os.remove(f[k])
    got = _boxes(monkeypatch, yes=False)
    with web_app(tmp_path, mfr="stern") as w:
        _load(w, assets)
        assert _wait(w, lambda: "modes_let_go" in staged_changes.load(assets)), got
    with web_app(tmp_path / "again", mfr="stern") as w:
        _load(w, assets)
    assert len(got) == 1


def test_modes_set_again_are_kept(tmp_path):
    assets, f = _wiped(tmp_path)
    data = staged_changes.load(assets)
    data["sound_modes"] = {"names": [], "slots": {NEW: {"2": f["main"]}}, "levels": {}}
    staged_changes.save(assets, data)
    data, lost = _lost(assets)
    assert lost["slots"] == {NEW: {"3": f["m3"], "t2": f["t2"]}}
    slot_rename.restore_modes(data, lost)
    assert data["sound_modes"]["slots"][NEW] == {"2": f["main"], "3": f["m3"]}
    assert data["sound_modes"]["turns"] == {NEW: [f["t2"]]}


def test_two_files_of_one_name_are_not_guessed_between(tmp_path):
    assets, f = _wiped(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    (other / "m2.wav").write_bytes(b"another song")
    (other / "x.wav").write_bytes(b"x")
    data = staged_changes.load(assets)
    data["audio"]["audio/" + FILES[11]] = str(other / "x.wav")
    staged_changes.save(assets, data)
    _d, lost = _lost(assets)
    assert "2" not in lost["slots"][NEW] and "m2t2" not in lost["slots"][NEW]
    assert "m2.wav" in lost["gone"]
    assert _lost(assets, str(other.parent / "mods"))[1]["slots"][NEW]["2"] == f["m2"]


@pytest.mark.parametrize("how", ["reset", "revert", "extract"])
def test_what_the_user_started_over_is_not_brought_back(tmp_path, how):
    assets, _f = _wiped(tmp_path)
    if how == "extract":
        _log(assets, "Extracted 2 Spike 2 sound(s) -> x", at="2026-12-20 11:00:%02d")
    else:
        with open(os.path.join(assets, ".history.log"), "a", encoding="utf-8") as fh:
            fh.write("2026-12-20 11:00:00  " + (
                "reset  Replaced sounds back as extracted\n" if how == "reset"
                else "revert  all staged replacements/edits cleared\n"))
    assert _lost(assets, again=True)[1] is None


def test_rolled_logs_are_read_oldest_first_and_a_taken_off_mode_stays_off(tmp_path):
    assets, f = _wiped(tmp_path)
    os.rename(os.path.join(assets, "logs", "project.log"), os.path.join(assets, "logs", "project.log.1"))
    _log(assets, "Replace Audio: %s no longer has a sound for music mode 2 (Metal)." % OLD,
         "[WARNING] Replace Audio: something else", at="2026-12-20 12:00:%02d")
    assert _lost(assets)[1]["slots"] == {NEW: {"3": f["m3"], "t2": f["t2"]}}


def test_modes_under_the_sounds_own_name_only_come_up_when_asked(tmp_path):
    assets, f = _set_up(tmp_path)
    staged_changes.save(assets, {"audio": {OLD: f["main"]}})
    _log(assets, "Replace Audio: %s ← m3.wav, for music mode 3 (Remix)." % OLD)
    assert _lost(assets)[1] is None
    assert _lost(assets, again=True)[1]["slots"] == {OLD: {"3": f["m3"]}}


def test_a_file_renamed_outside_the_app_keeps_its_modes_on_a_rescan(tmp_path):
    assets, f = _set_up(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        svc = _load(w, assets)
        os.rename(os.path.join(assets, OLD), os.path.join(assets, NEW))
        w.run(svc._scan_async)
        assert _wait(w, lambda: NEW in _rows(w) and not w.state("audio")["scanning"])
        assert svc._modes[NEW] == {2: f["m2"], 3: f["m3"]} and svc._assign == {NEW: f["main"]}


def test_the_lines_the_app_writes_are_the_ones_it_reads(tmp_path, monkeypatch):
    """Pick, set the loudness and take off in the app; read its own log back."""
    from pinball_decryptor.webui import compat
    assets, f = _set_up(tmp_path)
    staged_changes.save(assets, {"audio": {OLD: f["main"]}})
    with web_app(tmp_path, mfr="stern") as w:
        svc = _load(w, assets)
        lines = []
        monkeypatch.setattr(svc, "log", lambda t, level="info": lines.append(t))
        monkeypatch.setattr(svc, "_modes_why", lambda rel: "")
        monkeypatch.setattr(svc, "_turns_why", lambda rel: "")
        monkeypatch.setattr(svc, "_ask_audio_files", lambda title: [f["m2"], f["m2t2"]])
        monkeypatch.setattr(compat.simpledialog, "askstring", lambda *a, **k: "-4")
        w.run(lambda: svc._mode_action("mode_pick:2", OLD))
        w.run(lambda: svc._mode_action("mode_level:2", OLD))
        w.run(lambda: svc._mode_action("mode_pick:3", OLD))
        w.run(lambda: svc._mode_action("mode_off:3", OLD))
    _log(assets, *lines)
    got = mode_log.replay(assets)[0][slot_rename.sound_id(OLD)]
    assert set(got) == {2} and got[2]["file"] == "m2.wav" and got[2]["db"] == -4
    assert [t[0] for t in got[2]["turns"]] == ["m2t2.wav"]


def test_the_answer_stays_in_its_project(tmp_path):
    """The note of what was answered is about this project's log: another project asks for itself."""
    from pinball_decryptor.core import project_carry
    src = {slot_rename.LET_GO_KEY: {"at": "2026-12-20 10:00:00", "gone": []}}
    tgt = {}
    project_carry.apply_sections(src, tgt, str(tmp_path), [])
    assert slot_rename.LET_GO_KEY not in tgt
