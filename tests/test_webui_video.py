"""The web Replace Video tab (webui/tabs/video.py): the state each
manufacturer gets, every page action with its questions answered, the
sidecar it keeps, and the attributes the run logic reads off the window."""

import csv
import json
import os
import subprocess
import time

import pytest

from tests.webui_harness import web_app

VIDEO_MFRS = ["stern", "jjp", "spooky", "pb", "dp", "ap", "bof"]


def _wait(w, pred, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        st = w.state("video")
        if pred(st):
            return st
        time.sleep(0.05)
    raise AssertionError("timed out; video state: %r" % {
        k: v for k, v in w.state("video").items() if k != "rows"})


def _project(tmp_path, names=("video/attract.mp4", "video/intro.mp4",
                              "video/sub/boss.mp4")):
    """A project folder with clip-named files (not real video: the scan
    walk never opens them, and a failed probe is a normal "—" row)."""
    import hashlib
    root = tmp_path / "proj"
    lines = []
    for rel in names:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\0" * 64)
        lines.append("%s\t%s\n" % (rel, hashlib.md5(b"\0" * 64).hexdigest()))
    # the extract's baseline: what "changed on disk" is measured against
    (root / ".checksums.md5").write_text("".join(lines), encoding="utf-8")
    return root


def _mine(tmp_path, name="mine.mp4"):
    d = tmp_path / "mine"
    d.mkdir(exist_ok=True)
    p = d / name
    p.write_bytes(b"\1" * 32)
    return p


def _set_project(w, folder):
    """Point the shared project folder at *folder*.  Another tab's trace
    failing on the way is that tab's problem (its own tests say so), not
    this one's: the value is stored before any trace runs."""
    def _set():
        try:
            w.window.write_assets_var.set(str(folder))
        except Exception:                               # noqa: BLE001
            pass
    w.run(_set)


def _scan(w, folder):
    _set_project(w, folder)
    w.call("video.scan")
    return _wait(w, lambda st: not st.get("scanning") and st.get("rows"))


def _rels(st):
    return [st["rows"][i]["rel"] for i in st["view"]]


def _row(st, rel):
    return next(r for r in st["rows"] if r["rel"] == rel)


# ------------------------------------------------------------ manufacturers
@pytest.mark.parametrize("mfr", VIDEO_MFRS)
def test_manufacturer_state(tmp_path, mfr):
    with web_app(tmp_path, mfr=mfr) as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs["video"]["visible"]
        st = w.state("video")
        assert st["rows"] == [] and st["view"] == []
        # PAD-2127: every maker with a Video tab checks its clips
        assert st["quality_report"] is True
        assert st["stern"] is (mfr == "stern")
        assert st["trim_tip"].startswith("When on, a replacement longer")
        note = (w.window.current_mfr.video_length_note() or "").strip()
        if note:
            assert st["trim_tip"].endswith(note)
        assert st["preview"]["rep"]["hint"] == "no replacement assigned"
        assert st["empty"] == ("Set the project folder on the Extract tab, "
                               "then click Scan.")
        # the run logic's reads are real, not stand-ins
        win = w.window
        for name in ("video_trim_var", "video_no_conversion_var",
                     "pending_video_assignments"):
            getattr(win, name)
        assert not {"video_trim_var", "video_no_conversion_var"} & set(
            getattr(win, "missing_exports", {}) or {})


@pytest.mark.parametrize("mfr,era", [("cgc", None), ("williams", None),
                                     ("stern", "whitestar"),
                                     ("stern", "spike1")])
def test_hidden_where_the_plugin_has_no_video(tmp_path, mfr, era):
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        if mfr not in {m.key for m in w.window.manufacturers}:
            pytest.skip("no %s plugin" % mfr)
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert not tabs["video"]["visible"]
        assert w.window.pending_video_assignments(str(tmp_path)) is None


# ------------------------------------------------------------------- scan
def test_scan_lists_slots_and_selects_the_first(tmp_path):
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        st = _scan(w, proj)
        assert _rels(st) == ["video/attract.mp4", "video/intro.mp4",
                             "video/sub/boss.mp4"]
        r = _row(st, "video/sub/boss.mp4")
        assert r["name"] == "boss.mp4" and r["dir"] == "video/sub/"
        assert r["rep"] == "Choose…" and r["rep_cls"] == ""
        st = _wait(w, lambda s: s["preview"]["rel"] == "video/attract.mp4")
        assert st["preview"]["orig"]["title"] == "Original"
        assert st["select"]["rels"] == ["video/attract.mp4"]
        st = _wait(w, lambda s: "still checking" not in s["status"])
        assert st["status"] == "0 of 3 slots changed"
        assert any("Video scan started." in l["text"]
                   for l in w.run(w.window.log_history))


def test_empty_folder_and_cancel(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with web_app(tmp_path, mfr="jjp") as w:
        _set_project(w, empty)
        w.call("video.scan")
        st = _wait(w, lambda s: not s["scanning"])
        assert st["empty"] == "No replaceable video found in this folder."
        _set_project(w, "")
        w.call("video.scan")
        st = _wait(w, lambda s: not s["scanning"])
        assert st["empty"].startswith("Set the project folder")
        w.call("video.cancel_scan")
        assert w.state("video")["empty"] == ("Scan canceled — click Scan to "
                                             "try again.")


def test_search_filter_and_sort(tmp_path):
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="spooky") as w:
        _scan(w, proj)
        w.call("ui.set", "video", "search", "INTRO")
        st = w.state("video")
        assert _rels(st) == ["video/intro.mp4"]
        assert st["status"].startswith("0 of 3 slots changed  (1 shown)")
        w.call("ui.set", "video", "search", "")
        w.call("video.sort", "#0")
        st = w.state("video")
        assert st["sort"] == {"key": "#0", "desc": True}
        assert _rels(st)[0] == "video/sub/boss.mp4"
        w.call("video.sort", "len")         # Length defaults to longest first
        assert w.state("video")["sort"] == {"key": "len", "desc": True}


# ------------------------------------------------------------------- picks
def test_pick_persists_and_feeds_the_build(tmp_path):
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    with web_app(tmp_path, mfr="spooky") as w:
        _scan(w, proj)
        w.answers.append(str(mine))
        assert w.call("video.choose", "video/intro.mp4") is True
        st = w.state("video")
        r = _row(st, "video/intro.mp4")
        assert r["rep"] == "mine.mp4" and r["rep_cls"] == "picked"
        assert st["status"].startswith("1 of 3 slots changed")
        assert st["can_clear"] is True
        assert w.asked[-1]["title"] == ("Choose a replacement for "
                                        "video/intro.mp4")
        log = [l["text"] for l in w.run(w.window.log_history)]
        assert any(t.startswith("Replace Video: video/intro.mp4 ← mine.mp4")
                   for t in log)
        side = json.loads((proj / ".staged_changes.json")
                          .read_text(encoding="utf-8"))
        assert side["video"] == {"video/intro.mp4": str(mine)}
        assert side["replacement_names"]["video/intro.mp4"] == "mine.mp4"
        assert side["video_trim"] is False
        pend = w.window.pending_video_assignments(str(proj))
        slots, assigns, trim, noconv, asis, lengths, sharp = pend
        assert assigns == {"video/intro.mp4": str(mine)}
        assert "video/attract.mp4" in slots
        assert (trim, noconv, asis, lengths, sharp) == (False, False, {}, {}, frozenset())
        assert w.window.pending_video_assignments(str(tmp_path)) is None
        assert w.window.replacement_folder_mismatches(str(proj)) == []
        other = tmp_path / "other"
        other.mkdir()
        mism = w.window.replacement_folder_mismatches(str(other))
        assert ("video", 1, str(proj)) in mism
        # Show: Changed narrows to the pick; the choice is persisted
        w.call("video.set_change_filter", "Changed")
        assert _rels(w.state("video")) == ["video/intro.mp4"]
        w.call("video.set_change_filter", "Unchanged")
        assert "video/intro.mp4" not in _rels(w.state("video"))
        side = json.loads((proj / ".staged_changes.json")
                          .read_text(encoding="utf-8"))
        assert side["video_change_filter"] == "Unchanged"
    # a fresh session restores the pick and the filter from the sidecar
    with web_app(tmp_path / "again", mfr="spooky") as w:
        st = _scan(w, proj)
        assert _row(st, "video/intro.mp4")["rep"] == "mine.mp4"
        assert st["change_filter"] == "Unchanged"


def test_cancelled_picker_changes_nothing(tmp_path):
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="ap") as w:
        _scan(w, proj)
        assert w.call("video.choose", "video/intro.mp4") is False
        assert not (proj / ".staged_changes.json").exists()


def test_as_is_pick_of_the_wrong_type_offers_to_convert(tmp_path):
    proj = _project(tmp_path)
    mov = _mine(tmp_path, "clip.mov")
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        w.call("video.set_no_conversion", True)
        assert w.state("video")["trim_enabled"] is False
        w.answers += [str(mov), "yes"]
        w.call("video.choose", "video/attract.mp4")
        q = w.asked[-1]
        assert q["title"] == "Using your files as-is"
        assert "can't tell what kind of video clip.mov is" in q["message"]
        side = json.loads((proj / ".staged_changes.json")
                          .read_text(encoding="utf-8"))
        assert side["video_asis_slots"] == {"video/attract.mp4": False}
        assert side["video_no_conversion"] is True
        # one clip set to be converted: trim applies again
        assert w.state("video")["trim_enabled"] is True
        pend = w.window.pending_video_assignments(str(proj))
        assert pend[3] is True and pend[4] == {"video/attract.mp4": False}


def test_turning_as_is_on_warns_about_picks_it_would_reject(tmp_path):
    proj = _project(tmp_path)
    mov = _mine(tmp_path, "clip.mov")
    with web_app(tmp_path, mfr="dp") as w:
        _scan(w, proj)
        w.answers.append(str(mov))
        w.call("video.choose", "video/intro.mp4")
        w.answers.append("ok")
        w.call("video.set_no_conversion", True)
        q = w.asked[-1]
        assert q["title"] == "Using your files as-is"
        assert "rejected at build time" in q["message"]
        assert w.window.video_no_conversion_var.get() is True


def test_per_clip_conversion(tmp_path):
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        _scan(w, proj)
        w.answers.append(str(mine))
        w.call("video.choose", "video/intro.mp4")
        info = w.call("video.row_menu", ["video/intro.mp4"])
        assert info["asis"] == "box" and info["follow"] == "convert"
        assert info["has_pick"] and info["can_clear"]
        assert info["stern"] is False
        w.call("video.set_asis", "video/intro.mp4", True)
        assert w.call("video.row_menu",
                      ["video/intro.mp4"])["asis"] == "asis"
        st = _wait(w, lambda s: _row(s, "video/intro.mp4")["conv"]
                   .startswith("• "))
        w.call("video.set_asis", "video/intro.mp4", None)
        log = [l["text"] for l in w.run(w.window.log_history)]
        assert any("follows the box below again (converted)" in t
                   for t in log)
        multi = w.call("video.row_menu", ["video/intro.mp4",
                                          "video/attract.mp4"])
        assert multi == {"multi": True, "rows": 2, "targets": 1, "csave": None, "ff": None,
                         "sharp": multi["sharp"]}


# ---------------------------------------------------------------- clearing
def test_clear_one_and_all(tmp_path):
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    with web_app(tmp_path, mfr="pb") as w:
        _scan(w, proj)
        w.answers.append(str(mine))
        w.call("video.choose", "video/intro.mp4")
        assert w.call("video.clear", ["video/intro.mp4"]) == 1
        assert _row(w.state("video"), "video/intro.mp4")["rep"] == "Choose…"
        assert w.state("video")["can_clear"] is False
        # nothing left: the button says so
        w.call("video.clear_all")
        assert w.asked[-1]["message"] == ("Nothing is picked on this tab, so "
                                          "there is nothing to clear.")
        for rel in ("video/intro.mp4", "video/attract.mp4"):
            w.answers.append(str(mine))
            w.call("video.choose", rel)
        w.answers.append("no")
        assert w.call("video.clear_all") == 0
        assert "Clear all 2 replacements on this tab?" in \
            w.asked[-1]["message"]
        assert "none of your own files are touched" in w.asked[-1]["message"]
        w.answers.append("yes")
        assert w.call("video.clear_all") == 2
        side = json.loads((proj / ".staged_changes.json")
                          .read_text(encoding="utf-8"))
        assert side["video"] == {}
        assert w.window.pending_video_assignments(str(proj)) is None


def test_clear_puts_an_applied_original_back(tmp_path):
    from pinball_decryptor.core import staged_originals
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        # a build applied a replacement: the slot has a .orig snapshot
        target = proj / "video" / "intro.mp4"
        staged_originals.snapshot(str(proj), "video/intro.mp4", None)
        target.write_bytes(b"replacement bytes")
        w.call("video.scan")
        # "not scanning" is already true before the rescan starts: wait for
        # what the rescan finds (the wait fails the test if it never comes)
        st = _wait(w, lambda s: not s["scanning"] and s["can_clear"])
        assert st["can_clear"] is True
        w.answers.append("yes")
        assert w.call("video.clear_all") == 1
        assert target.read_bytes() == b"\0" * 64


def test_replace_from_folder(tmp_path):
    proj = _project(tmp_path)
    mine = tmp_path / "bw"
    (mine / "deep").mkdir(parents=True)
    (mine / "Attract.MOV").write_bytes(b"x")
    (mine / "deep" / "boss.mp4").write_bytes(b"x")
    (mine / "unrelated.mp4").write_bytes(b"x")
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        # refuses the project folder itself
        w.answers.append(str(proj / "video"))
        assert w.call("video.replace_from_folder") is False
        assert "part of the project folder" in w.asked[-1]["message"]
        w.answers += [str(mine), "yes"]
        assert w.call("video.replace_from_folder") is True
        msg = w.asked[-1]["message"]
        assert msg.startswith("Use 2 file(s) from")
        assert "1 of them are a different file type" in msg
        st = w.state("video")
        assert _row(st, "video/attract.mp4")["rep"] == "Attract.MOV"
        assert _row(st, "video/sub/boss.mp4")["rep"] == "boss.mp4"
        log = [l["text"] for l in w.run(w.window.log_history)]
        assert any("named like no slot on this tab: unrelated.mp4" in t
                   for t in log)


def test_export_csv(tmp_path):
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    out = tmp_path / "out" / "video_slots.csv"
    out.parent.mkdir()
    with web_app(tmp_path, mfr="ap") as w:
        w.call("video.export_csv")
        assert "the video table is empty" in w.asked[-1]["message"]
        _scan(w, proj)
        w.answers += [str(mine), str(out)]
        w.call("video.choose", "video/intro.mp4")
        assert w.call("video.export_csv") is True
        rows = list(csv.reader(out.open(encoding="utf-8-sig")))
        assert rows[0] == ["Original Video", "Length", "Resolution",
                           "Format", "Audio", "Replacement", "Convert",
                           "Changed On Disk", "Color Profile"]
        assert [r[0] for r in rows[1:]] == ["video/attract.mp4",
                                            "video/intro.mp4",
                                            "video/sub/boss.mp4"]
        assert rows[2][5] == str(mine)


# ------------------------------------------------------------- fan-outs
def test_fan_outs(tmp_path):
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        w.answers.append(str(mine))
        w.call("video.choose", "video/intro.mp4")
        seq = w.state("video")["stop_seq"]
        w.run(w.window.stop_all_preview_playback)
        assert w.state("video")["stop_seq"] == seq + 1
        # invalidate keeps the picks' folder identity for the mismatch check
        w.run(lambda: w.window.invalidate_asset_scans(False))
        assert w.window.replacement_folder_mismatches(str(proj)) == []
        w.run(w.window.reload_assets_tabs)
        st = _wait(w, lambda s: not s["scanning"] and s["rows"])
        assert _row(st, "video/intro.mp4")["rep"] == "mine.mp4"
        w.run(lambda: w.window.clear_replace_assignments(str(proj)))
        assert w.window.pending_video_assignments(str(proj)) is None
        side = json.loads((proj / ".staged_changes.json")
                          .read_text(encoding="utf-8"))
        assert not side.get("video")
        w.run(w.window.refresh_after_revert)
        _wait(w, lambda s: "still checking" not in s["status"])


def test_menu_and_dialog_calls(tmp_path):
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        info = w.call("video.row_menu", ["video/intro.mp4"])
        assert info["stern"] is True and info["has_pick"] is False
        assert info["reveal"] in ("Show in File Explorer", "Reveal in Finder",
                                  "Show in File Manager")
        # the fake clip never probes: "What this slot needs" says so
        assert w.call("video.target_spec", "video/intro.mp4") is None
        assert w.asked[-1]["title"] == "What this slot needs"
        w.call("video.play", "video/intro.mp4", "rep")
        assert w.asked[-1]["title"] == "No Replacement"
        w.call("video.play", "video/intro.mp4", "orig")
        st = w.state("video")
        assert st["play"]["side"] == "orig"
        assert st["preview"]["rel"] == "video/intro.mp4"
        # Check card…
        assert w.call("video.quality_open") is True
        q = w.state("video")["quality"]
        assert q["open"] and q["summary"] == ("Pick a card image and press "
                                             "Check.")
        w.call("video.quality_check", str(tmp_path / "nope.raw"))
        assert w.asked[-1]["title"] == "Pick a card image"
        w.call("video.quality_close")
        assert w.state("video")["quality"]["open"] is False


# ------------------------------------------- the panes follow the selection
def test_choose_previews_the_row_it_picks_for(tmp_path):
    """Tk: a Replacement-cell click, a double-click and Enter select the
    row and <<TreeviewSelect>> loads it, so the panes show the row the
    picker is for (picked or cancelled) and the pick lands in them."""
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        _wait(w, lambda s: s["preview"]["rel"] == "video/attract.mp4")
        # cancelled picker: the row is still the one on show
        assert w.call("video.choose", "video/intro.mp4") is False
        st = w.state("video")
        assert st["preview"]["rel"] == "video/intro.mp4"
        assert st["preview"]["rep"]["path"] is None
        # a pick on another row: its panes, with the new replacement
        w.answers.append(str(mine))
        assert w.call("video.choose", "video/sub/boss.mp4") is True
        st = w.state("video")
        assert st["preview"]["rel"] == "video/sub/boss.mp4"
        assert st["preview"]["rep"]["path"] == str(mine)
        assert st["preview"]["rep"]["label"] == "mine.mp4"
        assert st["preview"]["can_clear"] is True
        assert st["select"]["rels"] == ["video/sub/boss.mp4"]


def test_a_clip_dropped_on_a_row_is_its_replacement(tmp_path):
    """PAD-838: a video dropped on a row from the desktop answers the row's
    picker, and shows in that row's panes."""
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        n = len(w.asked)
        w.ctx.drops.put([str(mine)])
        assert w.call("ui.drop_arm", ["mine.mp4"]) is True
        assert w.call("video.choose", "video/sub/boss.mp4") is True
        assert len(w.asked) == n                 # no picker opened
        st = w.state("video")
        assert st["preview"]["rel"] == "video/sub/boss.mp4"
        assert st["preview"]["rep"]["path"] == os.path.normpath(str(mine))


def test_selecting_the_row_on_show_keeps_it_playing(tmp_path):
    """Tk _video_preview_selected: the row already loaded is left alone
    (a click on it while it plays doesn't restart it); ▶ on an empty pane
    (Tk _video_activate_pane) loads the row and plays that pane."""
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        st = _wait(w, lambda s: s["preview"]["rel"] == "video/attract.mp4")
        seq, play = st["preview"]["orig"]["seq"], st["play"]["seq"]
        assert w.call("video.select", "video/attract.mp4", "orig") is True
        st = w.state("video")
        assert st["preview"]["orig"]["seq"] == seq
        assert st["play"]["seq"] == play
        assert w.call("video.activate_pane", "video/attract.mp4",
                      "rep") is True
        st = w.state("video")
        assert st["preview"]["orig"]["seq"] > seq
        assert st["play"] == {"side": "rep", "seq": play + 1}
        # a different row still loads, resuming on the pane that played
        w.call("video.select", "video/intro.mp4", "orig")
        st = w.state("video")
        assert st["preview"]["rel"] == "video/intro.mp4"
        assert st["play"] == {"side": "orig", "seq": play + 2}


def test_clear_reselects_the_cleared_rows(tmp_path):
    """Tk re-selects what a clear dropped (the page then previews the
    first of them, as <<TreeviewSelect>> did)."""
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    with web_app(tmp_path, mfr="dp") as w:
        _scan(w, proj)
        for rel in ("video/intro.mp4", "video/sub/boss.mp4"):
            w.answers.append(str(mine))
            w.call("video.choose", rel)
        w.answers.append("yes")
        assert w.call("video.clear", ["video/sub/boss.mp4",
                                      "video/intro.mp4"]) == 2
        st = w.state("video")
        assert set(st["select"]["rels"]) == {"video/intro.mp4",
                                             "video/sub/boss.mp4"}


# --------------------------------------------------------- rail count
def test_rail_badge_counts_the_changed_slots(tmp_path):
    proj = _project(tmp_path)
    mine = _mine(tmp_path)

    def badge(w):
        return {t["ns"]: t for t in w.state("shell")["tabs"]}["video"][
            "badge"]

    with web_app(tmp_path, mfr="spooky") as w:
        _scan(w, proj)
        assert badge(w) is None
        for rel in ("video/intro.mp4", "video/attract.mp4"):
            w.answers.append(str(mine))
            w.call("video.choose", rel)
        assert badge(w) == 2
        w.call("video.clear", ["video/intro.mp4"])
        assert badge(w) == 1
        w.call("ui.pick_manufacturer", "jjp")
        w.drain()
        assert badge(w) is None


# ------------------------------------------------------- column widths
def test_column_widths_persist(tmp_path):
    """Tk _persist_tree_columns: only the dragged columns are kept (and
    added to the ones dragged before); Tk's own "video" entry is left for
    the Tk app."""
    tk_widths = {"#0": 431, "len": 143}
    with web_app(tmp_path, mfr="stern",
                 settings={"column_widths": {"video": tk_widths}}) as w:
        assert w.state("video")["widths"] == {}
        assert w.call("video.save_widths",
                      {"rel": 300.4, "len": 5, "bogus": 90,
                       "fmt": True}) is True
        assert w.call("video.save_widths", {"fmt": 150}) is True
        assert w.call("video.save_widths", {"len": 2}) is False
        saved = w.app._settings["column_widths"]
        assert saved["video_cols"] == {"rel": 300, "fmt": 150}
        assert saved["video"] == tk_widths
        assert w.state("video")["widths"] == {"rel": 300, "fmt": 150}
    # a restart restores them
    with web_app(tmp_path / "again", mfr="stern", settings={
            "column_widths": {"video_web": {"rel": 300, "rep": 0,
                                            "aud": "x"}}}) as w:
        assert w.state("video")["widths"] == {"rel": 300}
        # an earlier build's key: moved over on the next drag
        assert w.call("video.save_widths", {"seen": 120}) is True
        assert w.app._settings["column_widths"] == {"video_cols": {"rel": 300, "seen": 120}}
    # PAD-2442: a set the zoom fault saved (every column) is not used
    grown = dict.fromkeys(("rel", "len", "res", "fmt", "aud", "org", "rep"), 400)
    with web_app(tmp_path / "grown", mfr="stern",
                 settings={"column_widths": {"video_web": grown}}) as w:
        assert w.state("video")["widths"] == {}


# -------------------------------------------------------- Check card…
def test_check_card_report_is_dropped_on_close_and_on_a_switch(tmp_path):
    """VideoQualityDialog: Close (or ×, Escape) stops the check and the next
    Check card… starts a fresh report; a manufacturer switch drops it too."""
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window._by_ns["video"]
        w.call("video.quality_open")
        svc._q_clips = ["x"]
        w.run(lambda: svc._quality_set(rows=[{"name": "a"}]))
        # open again: the same report is raised, not rebuilt
        w.call("video.quality_open")
        assert w.state("video")["quality"]["rows"] == [{"name": "a"}]
        scan = svc._q_scan
        w.call("video.quality_close")
        q = w.state("video")["quality"]
        assert q["open"] is False and q["rows"] == []
        assert svc._q_cancel is True and svc._q_scan == scan + 1
        w.call("video.quality_open")
        svc._q_cancel = False
        svc._q_clips = ["x"]
        w.call("ui.pick_manufacturer", "jjp")
        w.drain()
        assert svc._q_cancel is True and svc._q_clips == []
        assert w.state("video")["quality"]["open"] is False


# ------------------------------------------------ real clips (needs ffmpeg)
def _ffmpeg():
    from pinball_decryptor.core.video import find_ffmpeg, find_ffprobe
    return find_ffmpeg() if (find_ffmpeg() and find_ffprobe()) else None


@pytest.mark.skipif(not _ffmpeg(), reason="needs ffmpeg + ffprobe")
def test_real_clips_probe_poster_and_proxy(tmp_path):
    ff = _ffmpeg()
    proj = tmp_path / "proj" / "video"
    proj.mkdir(parents=True)
    for name, codec in (("a.mp4", ["-c:v", "libx264", "-pix_fmt",
                                   "yuv420p"]),
                        ("b.mov", ["-c:v", "mpeg4"])):
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=size=320x180:rate=30:duration=1"]
                       + codec + [str(proj / name)], check=True,
                       timeout=60)
    with web_app(tmp_path, mfr="stern") as w:
        st = _scan(w, proj.parent)
        st = _wait(w, lambda s: all(r["res"] not in ("…",)
                                    for r in s["rows"]))
        a = _row(st, "video/a.mp4")
        assert a["res"] == "320×180" and a["len"] == "0:01"
        assert a["fmt"].startswith("MP4 h264")
        b = _row(st, "video/b.mov")
        assert b["fmt_bad"] is True          # Stern: not H.264
        st = _wait(w, lambda s: s["preview"]["orig"].get("poster"))
        pane = st["preview"]["orig"]
        assert pane["facts"]["codec"] == "h264"
        assert os.path.isfile(pane["poster"])
        w.call("video.select", "video/b.mov")
        st = _wait(w, lambda s: s["preview"]["rel"] == "video/b.mov"
                   and s["preview"]["orig"].get("facts"))
        assert st["preview"]["note"]["kind"] == "err"
        assert "WRONG FORMAT" in st["preview"]["note"]["text"]
        seq = st["preview"]["orig"]["seq"]
        w.call("video.make_proxy", "orig", seq, "mp4")
        st = _wait(w, lambda s: s["preview"]["orig"].get("proxy")
                   or s["preview"]["orig"].get("proxy_err"), timeout=60)
        assert st["preview"]["orig"]["proxy_err"] == ""
        assert os.path.getsize(st["preview"]["orig"]["proxy"]) > 0
        spec = w.call("video.target_spec", "video/a.mp4")
        assert ["Video codec", "H264"] in spec["spec"]
        assert "ffmpeg" in spec["cmd"]


# ------------------------------------------------ "Best quality…" (Stern)
def _fake_search(monkeypatch, found, seen=None):
    """SternManufacturer.find_video_sources answering *found*
    ``{rel: (path or None, sure, trimmed, card_copy)}``."""
    from pinball_decryptor.core import source_match as sm
    from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer

    def fake(self, card, stock, assets_dir, roots, cache_dir=None, log=None,
             progress=None, cancel=None):
        if seen is not None:
            seen.update(card=card, stock=stock, roots=roots,
                        cache_dir=cache_dir)
        matches, clips = {}, {}
        for rel, (path, sure, trimmed, copy) in found.items():
            src = (sm.SourceFile(path=path, size=8_000_000, duration=4.0,
                                 width=1920, height=1080) if path else None)
            matches[rel] = sm.Match(key=rel, best=src, score=0.99 if src
                                    else 0.4, sure=sure, trimmed=trimmed,
                                    card_copy=copy)
            clips[rel] = sm.Clip(rel, "", 4.0, 1360, 768, 30.0)
        return {"matches": matches, "clips": clips, "unnamed": [],
                "sources": len(found)}

    monkeypatch.setattr(SternManufacturer, "find_video_sources", fake)


def test_best_quality_option_is_kept_per_project(tmp_path):
    proj = _project(tmp_path)
    other = _project(tmp_path / "b")
    with web_app(tmp_path, mfr="stern") as w:
        st = _scan(w, proj)
        assert st["best_supported"] is True and st["best_quality"] is False
        assert w.call("video.set_best_quality", True) is True
        side = json.loads((proj / ".staged_changes.json").read_text())
        assert side["video_best_quality"] is True
        # a project that never said is at the default, not the last one's
        _scan(w, other)
        assert w.state("video")["best_quality"] is False
        _scan(w, proj)
        assert w.state("video")["best_quality"] is True


@pytest.mark.parametrize("mfr", ["jjp", "spooky"])
def test_source_search_is_offered_off_stern(tmp_path, mfr):
    # PAD-2127: the source search runs on every maker.  JJP pins each
    # clip's byte size, so it gets no Best quality tick there.
    with web_app(tmp_path, mfr=mfr) as w:
        st = w.state("video")
        assert st["best_supported"] is True
        assert st["words"]["noun"] == "image"
        assert st["words"]["best_tick"] is (mfr != "jjp")


def test_best_quality_window_finds_and_uses_the_files(tmp_path, monkeypatch):
    proj = _project(tmp_path)
    card, stock = tmp_path / "built.raw", tmp_path / "stock.raw"
    card.write_bytes(b"x")
    stock.write_bytes(b"y")
    folder = tmp_path / "masters"
    folder.mkdir()
    a, b, c = (folder / "a_master.mov", folder / "b_master.mp4",
               folder / "c_long.mp4")
    for p in (a, b, c):
        p.write_bytes(b"z")
    seen = {}
    _fake_search(monkeypatch, {
        "video/attract.mp4": (str(a), True, False, False),
        "video/intro.mp4": (str(b), False, False, False),
        "video/sub/boss.mp4": (str(c), True, True, False),
    }, seen)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        assert w.call("video.best_open") is True
        b0 = w.state("video")["best"]
        assert b0["open"] and "No replacements are picked" in b0["summary"]
        # nothing picked yet: Find says what is missing
        w.call("video.best_set", "card", "")
        assert w.call("video.best_find") is False
        assert "Pick the built card" in w.asked[-1]["message"]
        for k, v in (("card", card), ("stock", stock), ("folder", folder)):
            w.call("video.best_set", k, str(v))
        assert w.call("video.best_find") is True
        st = _wait(w, lambda s: not s["best"]["busy"] and s["best"]["rows"])
        best = st["best"]
        assert seen["roots"] == [str(folder)]
        assert seen["cache_dir"] == os.path.join(str(proj), ".write_cache",
                                                 "fingerprints")
        rows = {r["rel"]: r for r in best["rows"]}
        assert rows["video/intro.mp4"]["note"].startswith("worth a look")
        assert "needs Trim / pad" in rows["video/sub/boss.mp4"]["note"]
        assert best["found"] == 3 and best["can_apply"]
        # untick one, then use the rest; the longer file asks about Trim
        w.call("video.best_use_row", "video/intro.mp4", False)
        w.answers.append("no")
        assert w.call("video.best_apply") is True
        assert "longer than the clip" in w.asked[-1]["message"]
        side = json.loads((proj / ".staged_changes.json").read_text())
        assert side["video"] == {"video/attract.mp4": str(a)}
        assert side["video_best_quality"] is True
        assert w.state("video")["best_quality"] is True
        # and again, saying yes to Trim this time
        w.answers.append("yes")
        w.call("video.best_use_row", "video/intro.mp4", True)
        w.call("video.best_apply")
        side = json.loads((proj / ".staged_changes.json").read_text())
        assert side["video"] == {"video/attract.mp4": str(a),
                                 "video/intro.mp4": str(b),
                                 "video/sub/boss.mp4": str(c)}
        assert side["video_trim"] is True
        w.call("video.best_close")
        assert w.state("video")["best"]["open"] is False


def test_a_card_copy_does_not_replace_a_pick_the_project_has(tmp_path,
                                                             monkeypatch):
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    extract = tmp_path / "old_extract"
    extract.mkdir()
    (extract / "attract.mp4").write_bytes(b"c")
    _fake_search(monkeypatch, {
        "video/attract.mp4": (str(extract / "attract.mp4"), True, False,
                              True)})
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        w.answers.append(str(mine))
        w.call("video.choose", "video/attract.mp4")
        w.call("video.best_open")
        for k, v in (("card", mine), ("stock", tmp_path / "mine"),
                     ("folder", extract)):
            w.call("video.best_set", k, str(v))
        (tmp_path / "stock.raw").write_bytes(b"s")
        w.call("video.best_set", "stock", str(tmp_path / "stock.raw"))
        w.call("video.best_find")
        st = _wait(w, lambda s: not s["best"]["busy"] and s["best"]["rows"])
        row = st["best"]["rows"][0]
        assert row["use"] is False
        assert "already on the card untouched" in row["note"]


def test_open_in_default_app(tmp_path, monkeypatch):
    """PAD-208: the row menu hands the clip (and its pick) to the OS."""
    from pinball_decryptor.webui import shellx_common
    opened = []
    monkeypatch.setattr(shellx_common, "open_in_default_app",
                        lambda p: opened.append(p))
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    with web_app(tmp_path, mfr="spooky") as w:
        _scan(w, proj)
        assert w.call("video.row_menu",
                      ["video/intro.mp4"])["open_rep"] is False
        assert w.call("video.open_default", "video/intro.mp4") is True
        assert os.path.normcase(opened[-1]) == os.path.normcase(
            str(proj / "video" / "intro.mp4"))
        w.answers.append(str(mine))
        w.call("video.choose", "video/intro.mp4")
        assert w.call("video.row_menu",
                      ["video/intro.mp4"])["open_rep"] is True
        assert w.call("video.open_default", "video/intro.mp4", "rep") is True
        assert opened[-1] == str(mine)
        assert w.call("video.open_default", "video/nope.mp4") is False


def test_a_clip_can_choose_its_own_length(tmp_path):
    # PAD-215: the Trim / pad box is tab-wide; one clip can say stock, full
    # or a typed number of seconds, and that reaches the build and survives
    # a fresh session.
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    rel = "video/intro.mp4"
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        w.answers.append(str(mine))
        w.call("video.choose", rel)
        assert w.call("video.row_menu", [rel])["length"] == "box"
        w.answers.append("6")
        assert w.call("video.set_length", rel, "custom") is True
        assert w.asked[-1]["title"] == "Clip length"
        menu = w.call("video.row_menu", [rel])
        assert (menu["length"], menu["length_secs"]) == ("custom", 6.0)
        assert _row(w.state("video"), rel)["len"].endswith("• 6 s")
        assert w.window.pending_video_assignments(str(proj))[5] == {rel: 6.0}
        # Cancel on the prompt keeps what was there
        w.answers.append("cancel")
        assert w.call("video.set_length", rel, "custom") is False
        assert w.call("video.set_length", rel, "full") is True
        side = json.loads((proj / ".staged_changes.json")
                          .read_text(encoding="utf-8"))
        assert side["video_length_slots"] == {rel: "full"}
    with web_app(tmp_path / "again", mfr="stern") as w:
        _scan(w, proj)
        assert w.call("video.row_menu", [rel])["length"] == "full"
        w.call("video.set_length", rel, None)
        assert w.window.pending_video_assignments(str(proj))[5] == {}


def test_color_column_locks_the_games_own_clips(tmp_path):
    """PAD-334: like a Scenes layer, a stock clip shows a lock and a replaced
    one a red (own colors) or green (corrected) switch."""
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        st = _scan(w, proj)
        if not w.run(lambda: w.window.service("video")._per_file_colour()):
            pytest.skip("this manufacturer corrects the files on the display")
        assert all(r["col_lock"] and r["col"] is None for r in st["rows"])
        w.answers.append(str(mine))
        assert w.call("video.choose", "video/intro.mp4") is True
        r = _row(w.state("video"), "video/intro.mp4")
        assert not r["col_lock"] and r["col"] is False
        assert w.call("video.set_color", "video/intro.mp4", True)
        r = _row(w.state("video"), "video/intro.mp4")
        assert r["col"] is True and r["col_own"] is True
        assert _row(w.state("video"), "video/attract.mp4")["col_lock"] is True
        assert w.call("video.set_color", "video/attract.mp4", True) is False


def test_color_column_has_no_lock_where_the_display_corrects(tmp_path):
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        st = _scan(w, proj)
        assert not any(r["col_lock"] for r in st["rows"])


def test_advanced_unlocks_the_games_own_clips(tmp_path):
    """PAD-336: the Advanced box gives a stock clip its own Color switch
    (the Every replaced video box never reaches it), the sidecar keeps it,
    and unticking locks the clips again and puts a built one back."""
    from pinball_decryptor.core import colour_profile, staged_originals
    proj = _project(tmp_path)
    rel = "video/attract.mp4"
    with web_app(tmp_path, mfr="stern") as w:
        st = _scan(w, proj)
        if not w.run(lambda: w.window.service("video")._per_file_colour()):
            pytest.skip("this manufacturer corrects the files on the display")
        assert st["color_offered"] is True and st["color_stock"] is False
        assert w.call("video.set_color", rel, True) is False
        assert w.call("video.set_color_stock", True) is True
        r = _row(w.state("video"), rel)
        assert not r["col_lock"] and r["col"] is False and r["col_stock"]
        assert w.call("video.set_color", rel, True) is True
        assert _row(w.state("video"), rel)["col"] is True
        side = json.loads((proj / ".staged_changes.json")
                          .read_text(encoding="utf-8"))
        assert side["video_color_stock"] is True
        assert colour_profile.stock_video_rels(side) == [rel]
    with web_app(tmp_path / "again", mfr="stern") as w:
        _scan(w, proj)
        assert w.state("video")["color_stock"] is True
        assert _row(w.state("video"), rel)["col"] is True
        # as a build leaves it: the original kept, the slot re-encoded
        staged_originals.snapshot(str(proj), rel, None)
        (proj / "video" / "attract.mp4").write_bytes(b"recoloured")
        assert w.call("video.set_color_stock", False) is True
        r = _row(w.state("video"), rel)
        assert r["col_lock"] and r["col"] is None
        assert (proj / "video" / "attract.mp4").read_bytes() != b"recoloured"
        side = json.loads((proj / ".staged_changes.json")
                          .read_text(encoding="utf-8"))
        assert "video_color_stock" not in side
        assert not colour_profile.stock_video_rels(side)


# ------------------------------------------------------- random clips (PAD-446)
def _offer(monkeypatch, why="", slots=None):
    """The Stern plugin's answer for which slots can play clips at random,
    without a card: *slots* {rel: why not} ("" = can)."""
    from pinball_decryptor.plugins.stern import clip_variants as CV
    monkeypatch.setattr(CV, "offer", lambda project, rels, probe=True: (
        why, {rel: (slots or {}).get(rel, "") for rel in rels}))


def test_a_slot_the_game_plays_by_name_takes_random_clips(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import clip_variants as CV
    _offer(monkeypatch, slots={"video/attract.mp4": CV.NOT_BANK})
    proj = _project(tmp_path)
    one, two, three = (_mine(tmp_path, n) for n in ("b.mp4", "c.mp4", "d.mp4"))
    rel = "video/intro.mp4"
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        info = w.call("video.row_menu", [rel])["variants"]
        assert info == {"why": "", "n": 0, "max": CV.MAX_EXTRA, "files": []}
        w.answers.append([str(one), str(two)])
        assert w.call("video.add_variants", rel) is True
        assert w.asked[-1]["multiple"] is True
        assert w.asked[-1]["title"] == ("Choose clips the game can play at random "
                                        "in place of video/intro.mp4")
        st = w.state("video")
        r = _row(st, rel)
        assert r["var"] == 2 and r["rep"] == "Choose…"
        # a slot given random clips is a change the build makes
        assert st["status"].startswith("1 of 3 slots changed")
        w.call("video.set_change_filter", "Changed")
        assert _rels(w.state("video")) == [rel]
        w.call("video.set_change_filter", "All")
        assert r["var_tip"] == ("Plays one of 3 clips at random each time, and none of "
                                "them again in the same game until all have played: "
                                "the game's own clip, b.mp4, c.mp4.")
        side = json.loads((proj / ".staged_changes.json").read_text(encoding="utf-8"))
        assert side["video_variants"] == {rel: [str(one), str(two)]}
        assert any(l["text"].startswith("Replace Video: video/intro.mp4 ← b.mp4, "
                                        "c.mp4, played at random (3 clips")
                   for l in w.run(w.window.log_history))
        # the note under the panes says it on the selected row
        w.call("video.select", rel)
        st = _wait(w, lambda s: (s["preview"].get("note") or {}).get("kind") == "info")
        assert st["preview"]["note"]["text"] == r["var_tip"]
        # a replacement is the slot's own clip in the turn
        w.answers.append(str(three))
        w.call("video.choose", rel)
        assert "d.mp4, b.mp4, c.mp4." in _row(w.state("video"), rel)["var_tip"]
        info = w.call("video.row_menu", [rel])["variants"]
        assert [f["name"] for f in info["files"]] == ["b.mp4", "c.mp4"]
        assert w.call("video.remove_variant", rel, 0) is True
        side = json.loads((proj / ".staged_changes.json").read_text(encoding="utf-8"))
        assert side["video_variants"] == {rel: [str(two)]}
    # a fresh session has them back
    with web_app(tmp_path / "again", mfr="stern") as w:
        st = _scan(w, proj)
        assert _row(st, rel)["var"] == 1
        assert w.call("video.clear_variants", rel) is True
        assert _row(w.state("video"), rel)["var"] == 0
        side = json.loads((proj / ".staged_changes.json").read_text(encoding="utf-8"))
        assert "video_variants" not in side


def test_a_slot_that_cannot_vary_says_why(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import clip_variants as CV
    _offer(monkeypatch, slots={"video/attract.mp4": CV.NOT_BANK})
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        info = w.call("video.row_menu", ["video/attract.mp4"])["variants"]
        assert info["why"] == CV.NOT_BANK and info["n"] == 0
        w.answers.append([str(_mine(tmp_path))])
        assert w.call("video.add_variants", "video/attract.mp4") is False
        assert w.call("video.variants_why", "video/attract.mp4") is True
        assert w.asked[-1]["title"] == "Random clips"
        assert not (proj / ".staged_changes.json").exists()
    # the whole title refused: every slot says the title's reason
    _offer(monkeypatch, why=CV.NO_TITLE)
    with web_app(tmp_path / "again", mfr="stern") as w:
        _scan(w, proj)
        assert w.call("video.row_menu", ["video/intro.mp4"])["variants"]["why"] == CV.NO_TITLE


def test_random_clips_are_not_offered_where_the_plugin_has_none(tmp_path):
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="cgc") as w:      # PAD-2135 gave JJP, Spooky and PB random clips, PAD-2358 BoF and DP (AP says why not)
        _scan(w, proj)
        assert w.call("video.row_menu", ["video/intro.mp4"])["variants"] is None
        assert w.call("video.add_variants", "video/intro.mp4") is False
        assert _row(w.state("video"), "video/intro.mp4")["var"] == 0


def test_a_shorter_pick_is_offered_a_loop(tmp_path, monkeypatch):
    # PAD-1226: a replacement shorter than the clip it replaces asks whether
    # to loop it to the stock clip's length; Yes sets the clip's length to
    # "loop" (the row menu's new choice), No leaves it as it was, and a clip
    # with its own length already picked is not asked.
    from pinball_decryptor.core import video as core_video
    from pinball_decryptor.webui.tabs.video import VideoTab
    monkeypatch.setattr(core_video, "probe_duration", lambda _p: 89.0)
    monkeypatch.setattr(VideoTab, "_stock_seconds", lambda self, rel: 296.0)
    proj = _project(tmp_path)
    mine = _mine(tmp_path)
    rel = "video/intro.mp4"
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        w.answers += [str(mine), "yes"]
        assert w.call("video.choose", rel) is True
        q = w.asked[-1]
        assert q["title"] == "Shorter than the clip it replaces"
        assert "runs 1:29" in q["message"] and "runs 4:56" in q["message"]
        assert w.call("video.row_menu", [rel])["length"] == "loop"
        assert _row(w.state("video"), rel)["len"].endswith("• loop")
        assert w.window.pending_video_assignments(str(proj))[5] == {rel: "loop"}

        # No keeps the clip following the box
        assert w.call("video.set_length", rel, None) is True
        w.answers += [str(mine), "no"]
        n = len(w.asked)
        assert w.call("video.choose", rel) is True
        assert len(w.asked) == n + 2
        assert w.call("video.row_menu", [rel])["length"] == "box"

        # a clip whose length is already its own is not asked
        assert w.call("video.set_length", rel, "full") is True
        w.answers.append(str(mine))
        n = len(w.asked)
        assert w.call("video.choose", rel) is True
        assert len(w.asked) == n + 1
        assert w.call("video.row_menu", [rel])["length"] == "full"

        # a file only a fraction of a second short (both read 3:20) is not
        # asked: looping it would only flash its opening
        assert w.call("video.set_length", rel, None) is True
        for near in (199.6, 199.2):
            monkeypatch.setattr(VideoTab, "_stock_seconds",
                                lambda self, rel: 200.1)
            monkeypatch.setattr(core_video, "probe_duration",
                                lambda _p, n=near: n)
            # a file of its own: the tab keeps each file's probed length
            # (PAD-1232), so re-picking mine.mp4 would still read 1:29
            w.answers.append(str(_mine(tmp_path, "near%d.mp4" % (near * 10))))
            n = len(w.asked)
            assert w.call("video.choose", rel) is True
            assert len(w.asked) == n + 1
            assert w.call("video.row_menu", [rel])["length"] == "box"

        # and the row menu sets it directly, surviving a fresh session
        assert w.call("video.set_length", rel, "loop") is True
    with web_app(tmp_path / "again", mfr="stern") as w:
        _scan(w, proj)
        assert w.call("video.row_menu", [rel])["length"] == "loop"


def test_vs_stock_column_sorts_and_speed_choice(tmp_path, monkeypatch):
    # PAD-1232 (DoomWalrus666): each picked file says how much shorter or
    # longer it runs than the stock clip and the speed change that would
    # make it run exactly as long; the column sorts by it; "stretch" is the
    # row menu's new length choice, shown in Length, kept with the project,
    # and the Replacement player is told the stock length to play it at.
    import os as _os
    from pinball_decryptor.core import video as core_video
    from pinball_decryptor.webui.tabs.video import VideoTab
    secs = {"short.mp4": 9.75, "long.mp4": 12.5}
    monkeypatch.setattr(core_video, "probe_duration",
                        lambda p: secs.get(_os.path.basename(str(p)), 0.0))
    monkeypatch.setattr(VideoTab, "_stock_secs",
                        lambda self, rel, probe=False: 10.0)
    proj = _project(tmp_path)
    short, long_ = _mine(tmp_path, "short.mp4"), _mine(tmp_path, "long.mp4")
    a, b = "video/attract.mp4", "video/intro.mp4"
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        assert _row(w.state("video"), a)["fit"] == ""
        w.answers.append(str(long_))
        assert w.call("video.choose", a) is True
        w.answers.append(str(short))
        assert w.call("video.choose", b) is True   # 0.25 s short: no loop asked
        st = _wait(w, lambda st: _row(st, a)["fit"] not in ("", "…")
                   and _row(st, b)["fit"] not in ("", "…"))
        assert _row(st, b)["fit"] == "−0.25 s • 2.5% slower"
        assert _row(st, a)["fit"] == "+2.50 s • 25% faster"
        assert "2.5% slower" in " ".join(_row(st, b)["fit_tip"]["lines"])

        assert w.call("video.sort", "fit") is True
        order = [r for r in _rels(w.state("video")) if r in (a, b)]
        assert order == [b, a]                      # the most short first
        w.call("video.sort", "fit")
        order = [r for r in _rels(w.state("video")) if r in (a, b)]
        assert order == [a, b]

        w.call("video.select", b)
        assert w.state("video")["preview"]["rep"].get("fit_to") is None
        assert w.call("video.set_length", b, "stretch") is True
        st = w.state("video")
        assert _row(st, b)["len"].endswith("• speed")
        assert _row(st, b)["fit_cls"] == "on"
        assert w.call("video.row_menu", [b])["length"] == "stretch"
        assert st["preview"]["rep"]["fit_to"] == 10.0
        assert w.window.pending_video_assignments(str(proj))[5] == {
            b: "stretch"}
    with web_app(tmp_path / "again", mfr="stern") as w:
        _scan(w, proj)
        assert w.call("video.row_menu", [b])["length"] == "stretch"


def test_gap_words():
    from pinball_decryptor.webui.tabs.video import _gap_words
    assert _gap_words(9.75, 10.0) == "−0.25 s • 2.5% slower"
    assert _gap_words(10.02, 10.0) == "same length"
    assert _gap_words(30.0, 15.0) == "+15.0 s • 100% faster"
    assert _gap_words(100.0, 200.0) == "−1:40 • 50% slower"


# ------------------------------------------- PAD-1527: Play sequentially
def _svc(w):
    return w.window._by_ns["video"]


def _finish(w, side="orig"):
    """The page reports the pane's clip played to its end."""
    st = w.state("video")
    return w.call("video.clip_finished", side, st["preview"][side]["path"])


def test_play_sequentially_follows_the_sort_and_stops_at_the_end(tmp_path):
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        w.call("ui.set", "video", "play_through", True)
        w.call("video.sort", "#0")                     # Z-A
        order = _rels(w.state("video"))
        assert order[0] == "video/sub/boss.mp4"
        w.call("video.select", order[0], None)
        _finish(w)
        _wait(w, lambda s: s["preview"]["rel"] == order[1])
        w.call("video.select", order[-1], None)
        lines = []
        w.run(lambda: setattr(_svc(w), "log", lambda m, *a, **k: lines.append(m)))
        play = w.state("video")["play"]["seq"]
        assert _finish(w) is False
        time.sleep(0.3)
        w.drain()
        st = w.state("video")
        assert st["preview"]["rel"] == order[-1] and st["play"]["seq"] == play
        assert any("end of the list" in m for m in lines)


def test_play_sequentially_on_replacement_falls_back_to_original(tmp_path):
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        w.call("ui.set", "video", "play_through", True)
        svc = _svc(w)
        mine = str(_mine(tmp_path))
        # Replacement on attract and boss, none on intro (the list: attract, intro, boss)
        w.run(lambda: svc._assign.update({"video/attract.mp4": mine,
                                          "video/sub/boss.mp4": mine}))
        w.run(lambda: svc._load_track("video/attract.mp4", None))
        seq = (w.state("video").get("play") or {}).get("seq") or 0
        assert _finish(w, "rep") is True
        # the row loads its panes before it says which one plays: wait for
        # the play step itself, not just the preview (macOS caught the gap)
        st = _wait(w, lambda s: s["preview"]["rel"] == "video/intro.mp4"
                   and ((s.get("play") or {}).get("seq") or 0) > seq)
        assert st["play"]["side"] == "orig"
        # a next row that has a replacement plays it there
        w.run(lambda: svc._assign.update({"video/intro.mp4": mine}))
        w.run(lambda: svc._load_track("video/intro.mp4", None))
        seq = (w.state("video").get("play") or {}).get("seq") or 0
        assert _finish(w, "rep") is True
        st = _wait(w, lambda s: s["preview"]["rel"] == "video/sub/boss.mp4"
                   and ((s.get("play") or {}).get("seq") or 0) > seq)
        assert st["play"]["side"] == "rep"


@pytest.mark.parametrize("how", ["stop", "click", "tab"])
def test_play_sequentially_step_is_dropped(tmp_path, how):
    """■, a click on another row, or another tab drops the queued step."""
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        w.call("ui.set", "video", "play_through", True)
        svc = _svc(w)

        def _race():
            assert svc.clip_finished("orig", svc.get("preview")["orig"]["path"]) is True
            if how == "stop":
                svc.stopped()
            elif how == "click":
                svc.select("video/sub/boss.mp4")
            else:
                svc.on_tab_changed("audio")
        w.run(_race)
        time.sleep(0.4)
        w.drain()
        want = "video/sub/boss.mp4" if how == "click" else "video/attract.mp4"
        assert w.state("video")["preview"]["rel"] == want


def test_play_sequentially_is_remembered(tmp_path):
    proj = _project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        w.call("ui.set", "video", "play_through", True)
        svc = _svc(w)
        assert svc._pref("video_play_through", bool) is True
        assert w.app._settings.get("video_play_through") is True


def test_use_graphics_card_is_off_then_remembered(tmp_path, monkeypatch):
    """PAD-2279: this PC's own setting, off until ticked, and a PC whose card
    does not work says so."""
    from pinball_decryptor.core import build_encoder
    from pinball_decryptor.webui.tabs import video as tab
    monkeypatch.delenv("PAD_BUILD_ENCODER", raising=False)
    monkeypatch.setattr(build_encoder, "available", lambda ffmpeg: False)
    before = build_encoder.enabled()
    try:
        # a maker the option starts off for
        with web_app(tmp_path, mfr="bof") as w:
            assert w.state("video")["gpu"] is False
            assert w.state("video")["gpu_tip"] == tab.GPU_TIP
            assert build_encoder.enabled() is False
            w.call("video.set_gpu", True)
            assert w.state("video")["gpu"] is True
            assert build_encoder.enabled() is True
            assert w.app._settings.get("video_gpu_encode") is True
            w.call("video.gpu_check")
            st = _wait(w, lambda st: st.get("gpu_ok") is False)
            assert st["gpu_tip"] == tab.NO_GPU_TIP
            w.call("video.set_gpu", False)
            assert build_encoder.enabled() is False
            assert not w.app._settings.get("video_gpu_encode")
    finally:
        build_encoder.set_enabled(before)


@pytest.mark.parametrize("era, kept, want", [
    ("spike2", None, True), ("spike3", None, False), ("spike1", None, False),
    ("spike2", False, False), ("spike3", True, True)])
def test_graphics_card_starts_on_for_spike_2_only(
        tmp_path, monkeypatch, era, kept, want):
    """PAD-2279: a Spike 2 machine's video chip was tested with these clips,
    so it is on there; what the user ticked or unticked always wins."""
    from pinball_decryptor.core import build_encoder
    from pinball_decryptor.webui.tabs import video as tab
    monkeypatch.delenv("PAD_BUILD_ENCODER", raising=False)
    before = build_encoder.enabled()
    kw = {} if kept is None else {"settings": {"video_gpu_encode": kept}}
    try:
        with web_app(tmp_path, mfr="stern", era=era, **kw) as w:
            assert w.state("video")["gpu"] is want
            assert build_encoder.enabled() is want
            assert w.state("video")["gpu_tip"] == (
                tab.GPU_TIP_ON if era == "spike2" else tab.GPU_TIP)
            # another game's own default is not remembered as a choice
            assert w.app._settings.get("video_gpu_encode") is kept
    finally:
        build_encoder.set_enabled(before)
