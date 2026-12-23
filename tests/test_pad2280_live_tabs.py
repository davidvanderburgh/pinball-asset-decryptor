"""PAD-2280: the Audio and Video tabs list, and take picks for, the files a
running Extract has still to write."""

import os

import pytest

from pinball_decryptor.core import checksums, staged_changes
from pinball_decryptor.core.extract_feed import ExtractFeed
from tests.test_webui_audio import _wait, _wav
from tests.webui_harness import web_app

A, B, C = ("audio/idx0001 - Jackpot.wav", "audio/idx0002 - Drain.wav",
           "audio/idx0003 - Tilt.wav")


class Run:
    """An Extract into *folder*, stepped by hand, wired as the app wires it."""

    def __init__(self, w, folder):
        self.w, self.folder = w, folder
        os.makedirs(folder, exist_ok=True)
        w.run(lambda: w.window.write_assets_var.set(folder))
        self.feed = ExtractFeed(folder, listener=lambda f, fresh: w.ctx.loop.post(
            w.window.on_extract_progress, f, fresh))
        self.feed.begin()

    def land(self, rel, seconds=0.3):
        _wav(os.path.join(self.folder, *rel.split("/")), seconds=seconds)
        self.feed.landed(rel, final=True)
        self.feed.settle()

    def end(self, success=True):
        if success:
            checksums.generate_checksums(self.folder)
        self.feed.finish(success)
        self.w.drain()
        if success:
            self.w.run(self.w.window.invalidate_asset_scans)


@pytest.fixture
def live(tmp_path):
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        run = Run(w, str(tmp_path / "proj"))
        w.call("ui.select_tab", "audio")
        run.feed.expect("audio", [(A, 2.0, 0), (B, 3.0, 0), (C, 4.0, 0)])
        assert _wait(w, lambda: len(_rows(w)) == 3), w.state("audio")
        yield w, run
        run.feed.finish(False)


def _rows(w):
    return {r["k"]: r for r in w.state("audio")["rows"]}


def _picks(folder):
    return staged_changes.load(folder).get("audio") or {}


def _pick(w, tmp_path, rel):
    new = str(tmp_path / "new.wav")
    _wav(new)
    w.answers.append(new)
    assert w.call("audio.choose", rel) is True
    return new


def test_every_sound_is_a_row_before_any_is_written(live):
    w, run = live
    rows = _rows(w)
    assert all(r["w"] and r["fmt"] == "Waiting…" for r in rows.values())
    assert rows[B]["len"] not in ("", "—")
    run.land(A)
    assert _wait(w, lambda: not _rows(w)[A]["w"])
    assert _rows(w)[A]["fmt"] != "Waiting…" and _rows(w)[B]["w"]


def test_a_pick_for_a_sound_not_written_yet_survives_the_end(live, tmp_path):
    w, run = live
    new = _pick(w, tmp_path, B)
    w.call("audio.select", [B])
    for rel in (A, B, C):
        run.land(rel)
    run.end()
    assert _wait(w, lambda: not any(r.get("w") for r in _rows(w).values())
                 and not w.state("audio")["scanning"])
    svc = w.window.service("audio")
    assert svc._assign == {B: new}
    assert svc._sel == [B]
    assert list(_picks(run.folder)) == [B]
    assert set(checksums.read_baseline_any(run.folder)) == {A, B, C}


def test_a_mark_on_a_sound_not_written_yet_survives_the_end_and_the_map_counts_it(live):
    """PAD-2288's marks: they are in the project, not in the file that is still to come."""
    w, run = live
    assert w.call("audio.set_mark", [B], "checked") is True
    assert _rows(w)[B]["w"] and _rows(w)[B]["mk"] == "checked"
    for rel in (A, B, C):
        run.land(rel)
    assert _wait(w, lambda: not any(r.get("w") for r in _rows(w).values()))
    assert _rows(w)[B]["mk"] == "checked"
    run.end()
    w.call("ui.select_tab", "retheme")
    assert _wait(w, lambda: w.state("retheme").get("all") and not w.state("retheme")["busy"])
    counts = w.state("retheme")["all"]
    assert (counts["total"], counts["checked"], counts["left"]) == (3, 1, 2), counts


def test_play_on_a_waiting_sound_puts_it_next_and_plays_it(live):
    w, run = live
    svc = w.window.service("audio")
    w.call("audio.play_row", C)
    assert run.feed.next_wanted([A, B, C]) == C
    played = []
    load = svc._pane_load
    svc._pane_load = lambda pane, path, *a, **k: (
        played.append((pane, k.get("rel"), k.get("autoplay"))),
        load(pane, path, *a, **k))[1]
    run.land(C)
    assert _wait(w, lambda: ("orig", C, True) in played), played


def test_splitting_a_sound_still_to_come_says_so_and_a_picked_song_splits(
        live, tmp_path, monkeypatch):
    """PAD-2286's split reads the sound's own file, which may be half written."""
    from pinball_decryptor.webui import split_song
    w, run = live
    said = []
    monkeypatch.setattr(split_song.compat.messagebox, "showinfo",
                        lambda title, text, **k: said.append(text))
    svc = w.window.service("audio")
    path = os.path.join(run.folder, *B.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"RIFF")
    assert w.run(lambda: svc._split_open(B)) is False
    assert "not reached this sound yet" in said[0]
    _pick(w, tmp_path, B)
    assert w.run(lambda: svc._split_open(B)) is True
    assert len(said) == 1


def test_a_sound_that_failed_leaves_the_list_and_its_pick_is_named(live, tmp_path):
    w, run = live
    _pick(w, tmp_path, B)
    logged = []
    w.window.service("audio").log = lambda t, l="info": logged.append(t)
    run.feed.failed(B)
    run.feed.settle()
    assert _wait(w, lambda: set(_rows(w)) == {A, C})
    assert any("Drain" in t and "could not be extracted" in t for t in logged)


def test_a_file_nobody_listed_first_gets_its_row(live):
    w, run = live
    song = "audio/music/song 01.wav"
    run.land(song)
    assert _wait(w, lambda: song in _rows(w))
    assert _rows(w)[B]["w"] and not _rows(w)[song].get("w")


def test_a_stopped_run_closes_the_tab_and_keeps_the_picks(live, tmp_path):
    from pinball_decryptor.webui.extract_helpers import extract_state
    w, run = live
    _pick(w, tmp_path, B)
    assert extract_state(run.folder)["open"] == ["audio"]
    run.land(A)
    run.end(False)
    state = extract_state(run.folder)
    assert state["incomplete"] and not state["extracted"] and not state["extracting"]
    assert list(_picks(run.folder)) == [B]
    assert w.app._extract_in_the_way(run.folder) is True
    # the Write window says so before a card is picked, and builds nothing
    card = tmp_path / "card.raw"
    card.write_bytes(b"\0" * 4096)
    w.window.write_upd_var.set(str(card))
    w.call("ui.select_tab", "write")
    w.call("write.primary")
    dlg = w.state("write")["flash_dlg"]
    assert not dlg["can_build"] and not dlg["build"]
    assert "stopped before the end" in dlg["cannot_build_reason"]


def test_what_the_card_brings_back_joins_a_pick_made_meanwhile(live, tmp_path):
    w, run = live
    new = _pick(w, tmp_path, B)
    data = staged_changes.load(run.folder)
    data["audio"][A] = new
    staged_changes.save(run.folder, data)
    run.feed.picks_restored()
    assert _wait(w, lambda: set(w.window.service("audio")._assign) == {A, B})


def test_a_look_at_the_folder_that_outlasts_the_start_of_a_second_extract(
        tmp_path, monkeypatch):
    """The tab was reading the folder as the run began, and shows the earlier
    Extract's files.  The run lists the same names, so none of them is new:
    they are all still to come and the list has to be read again."""
    import threading

    from pinball_decryptor.core import audio_slots
    folder = str(tmp_path / "proj")
    for rel in (A, B):
        _wav(os.path.join(folder, *rel.split("/")), seconds=0.3)
    checksums.generate_checksums(folder)
    real = audio_slots.scan_audio_slots
    reading, go_on = threading.Event(), threading.Event()

    def slow(*a, **k):
        slots = real(*a, **k)
        reading.set()
        go_on.wait(20)
        return slots

    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        monkeypatch.setattr(audio_slots, "scan_audio_slots", slow)
        w.run(lambda: w.window.write_assets_var.set(folder))
        w.call("ui.select_tab", "audio")
        assert reading.wait(20)
        run = Run(w, folder)
        tab = w.window.service("audio")
        assert _wait(w, lambda: tab._live_feed is run.feed)
        go_on.set()
        assert _wait(w, lambda: not w.state("audio")["scanning"])
        run.feed.expect("audio", [(A, 2.0, 0), (B, 3.0, 0)])
        assert _wait(w, lambda: len(_rows(w)) == 2
                     and all(r.get("w") for r in _rows(w).values())), _rows(w)
        run.feed.finish(False)


def test_the_video_tab_lists_waiting_clips_and_takes_a_pick(tmp_path):
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        run = Run(w, str(tmp_path / "proj"))
        w.call("ui.select_tab", "video")
        clips = ["video/a.mp4", "video/b.mp4"]
        run.feed.expect("video", [(r, 0, 64) for r in clips])
        rows = lambda: {r["rel"]: r for r in w.state("video")["rows"]}
        assert _wait(w, lambda: set(rows()) == set(clips))
        assert all(r["w"] and r["fmt"] == "Waiting…" for r in rows().values())
        new = tmp_path / "new.mp4"
        new.write_bytes(b"\1" * 80)
        w.answers.append(str(new))
        w.call("video.choose", clips[1])
        for rel in clips:
            path = os.path.join(run.folder, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(b"\0" * 64)
            run.feed.landed(rel, final=True)
        run.end()
        assert _wait(w, lambda: not any(r["w"] for r in rows().values()))
        assert list(w.window.service("video")._assign) == [clips[1]]
