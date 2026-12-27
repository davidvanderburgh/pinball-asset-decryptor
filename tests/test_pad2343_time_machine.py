"""PAD-2343: the project time machine takes a whole project back to an earlier moment, and forward again."""
import hashlib
import json
import os
import shutil
import time

import pytest

from pinball_decryptor.core import checksums, history_log, project_file, project_ops, staged_changes, staged_originals
from pinball_decryptor.core import time_machine as tm


def put(path, data):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def md5(data):
    return hashlib.md5(data).hexdigest()


STOCK = {"audio/idx0001.wav": b"one" * 50, "audio/idx0002.wav": b"two" * 50, "audio/idx0003.wav": b"three" * 50,
         "images/logo.png": b"logo" * 20, "video/intro.mp4": b"intro" * 90, "text/strings.tsv": b"id\ttext\n1\tHELLO\n"}


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"
    for rel, data in STOCK.items():
        put(p / rel, data)
    put(p / ".checksums.md5", "".join("%s\t%s\n" % (r, md5(d)) for r, d in STOCK.items()))
    old = time.time() - 9000
    for rel in list(STOCK) + [".checksums.md5"]:
        os.utime(str(p / rel), (old, old))
    put(p / ".pinproj", json.dumps({"kind": project_file._KIND, "format": 2, "manufacturer": "bof",
                                         "notes": "", "paths": {}}))
    return str(p)


@pytest.fixture
def mine(tmp_path):
    put(tmp_path / "mine" / "song.wav", b"my song" * 40)
    return str(tmp_path / "mine" / "song.wav")


def tree(project, *roots):
    """``{file: bytes}`` of what a going back must bring back."""
    out = {}
    for root in (project,) + roots:
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x != tm.DIR]
            for f in files:
                if f in (".hashcache.json", ".history.log"):
                    continue
                path = os.path.join(d, f)
                with open(path, "rb") as g:
                    out[os.path.relpath(path, root).replace("\\", "/") + "@" + os.path.basename(root)] = g.read()
    return out


def edit(project, rel, data):
    """What a tab does: the stock file is put aside, then written over."""
    staged_originals.snapshot(project, rel, checksums.read_baseline_any(project).get(rel))
    put(os.path.join(project, *rel.split("/")), data)


def save_picks(project, **kw):
    data = staged_changes.load(project)
    data.update(kw)
    staged_changes.save(project, data)


def everything(project, modes, mine):
    save_picks(project, audio={"audio/idx0001.wav": mine}, score_colors={"p1": "#ff0000"})
    edit(project, "images/logo.png", b"my logo")
    edit(project, "video/intro.mp4", b"my intro")
    edit(project, "text/strings.tsv", b"id\ttext\n1\tGOODBYE\n")
    put(os.path.join(project, "modes", "frenzy", "mode.json"), json.dumps({"name": "Frenzy", "song": mine}))
    put(os.path.join(project, "scene_edits.json"), json.dumps({"a": {"x": 1}, "b": {"x": 2}}))
    put(os.path.join(modes, "party.json"), "{}")
    project_file.update_anchor(project, notes="day two")


def test_a_whole_project_goes_back_and_forward_again(proj, mine, tmp_path):
    modes = str(tmp_path / "settings" / "Dune")
    put(os.path.join(modes, "old.json"), '{"n": 1}')
    roots = {"bof:Dune": modes}
    a = tm.take(proj, "Built a.raw", roots)
    one = tree(proj, modes)
    everything(proj, modes, mine)
    os.remove(os.path.join(modes, "old.json"))
    two = tree(proj, modes)
    p, left = tm.go_back(proj, a, roots)
    assert tree(proj, modes) == one
    assert left["safety"] and p.changes == {"sounds": 1, "videos": 1, "images": 1, "text": 1, "scenes": 3, "modes": 3,
                                            "settings": 1}
    tm.go_back(proj, left, roots)
    assert tree(proj, modes) == two
    tm.go_back(proj, tm.point(proj, a["id"]), roots)
    assert tree(proj, modes) == one
    assert not tm.unfinished(proj) and not os.path.exists(os.path.join(proj, tm.DIR, "swap"))
    assert not os.path.exists(os.path.join(modes, ".padswap"))


def test_what_came_back_is_seen_as_changed_by_the_quick_look(proj):
    edit(proj, "images/logo.png", b"my logo")
    a = tm.take(proj)
    edit(proj, "images/logo.png", STOCK["images/logo.png"])
    edit(proj, "audio/idx0002.wav", b"later")
    tm.go_back(proj, a)
    assert sorted(checksums.all_changed(proj, quick=True)) == ["images/logo.png"]
    assert staged_originals.snapshot_rels(proj) == {"images/logo.png"}


def test_a_pick_staged_since_goes_back_to_the_stock_sound(proj, mine):
    a = tm.take(proj)
    save_picks(proj, audio={"audio/idx0001.wav": mine})
    edit(proj, "audio/idx0001.wav", b"converted")
    b = tm.take(proj)
    assert list(b["picked"]) == ["audio/idx0001.wav"] and "audio/idx0001.wav" not in b["files"]
    assert not tm.has_piece(proj, b["picked"]["audio/idx0001.wav"])
    tm.go_back(proj, a)
    assert tree(proj)["audio/idx0001.wav@proj"] == STOCK["audio/idx0001.wav"]
    tm.go_back(proj, b)
    assert staged_changes.load(proj)["audio"] == {"audio/idx0001.wav": mine}


@pytest.mark.parametrize("how", ["changed", "deleted"])
def test_a_picked_file_that_changed_comes_back_beside_the_users_own(proj, mine, how):
    save_picks(proj, audio={"audio/idx0001.wav": mine})
    a = tm.take(proj)
    if how == "changed":
        put(mine, b"a new take")
    else:
        os.remove(mine)
    save_picks(proj, audio={"audio/idx0001.wav": mine, "audio/idx0002.wav": mine})
    _p, left = tm.go_back(proj, a)
    got = staged_changes.load(proj)["audio"]
    assert list(got) == ["audio/idx0001.wav"]
    assert got["audio/idx0001.wav"] == os.path.join(proj, "Restored files", "song.wav")
    with open(got["audio/idx0001.wav"], "rb") as f:
        assert f.read() == b"my song" * 40
    if how == "changed":
        with open(mine, "rb") as f:
            assert f.read() == b"a new take"
    else:
        assert not os.path.exists(mine)
    tm.go_back(proj, left)
    assert staged_changes.load(proj)["audio"] == {"audio/idx0001.wav": mine, "audio/idx0002.wav": mine}
    assert not os.path.exists(os.path.join(proj, "Restored files"))


def test_a_picked_file_written_over_counts_as_its_sound(proj, mine):
    save_picks(proj, audio={"audio/idx0001.wav": mine})
    a = tm.take(proj)
    put(mine, b"a new take")
    save_picks(proj, audio={"audio/idx0001.wav": mine, "audio/idx0002.wav": mine})
    b = tm.take(proj)
    assert tm.changes(proj, a, b) == {"sounds": 2}


def test_a_renamed_song_gets_its_old_name_back(proj):
    a = tm.take(proj)
    one = tree(proj)
    os.rename(os.path.join(proj, "audio", "idx0002.wav"), os.path.join(proj, "audio", "idx0002 - Tune.wav"))
    checksums.rename_in_baseline(proj, {"audio/idx0002.wav": "audio/idx0002 - Tune.wav"})
    two = tree(proj)
    _p, left = tm.go_back(proj, a)
    now = tree(proj)
    assert checksums.read_baseline_any(proj) == {r: md5(d) for r, d in STOCK.items()}
    assert {k: v for k, v in now.items() if "checksums" not in k} == {k: v for k, v in one.items()
                                                                      if "checksums" not in k}
    assert not checksums.all_changed(proj)
    tm.go_back(proj, left)
    assert {k: v for k, v in tree(proj).items() if "checksums" not in k} == {k: v for k, v in two.items()
                                                                            if "checksums" not in k}


def test_another_card_in_the_folder_is_refused(proj):
    a = tm.take(proj)
    put(os.path.join(proj, "audio", "idx0001.wav"), b"another game")
    base = checksums.read_baseline_any(proj)
    base["audio/idx0001.wav"] = md5(b"another game")
    put(os.path.join(proj, ".checksums.md5"), "".join("%s\t%s\n" % kv for kv in base.items()))
    before = tree(proj)
    assert tm.why_not(proj, a) == tm.OTHER_CARD
    with pytest.raises(tm.TimeMachineError):
        tm.go_back(proj, a)
    assert tree(proj) == before


def test_files_only_the_card_has_are_named(proj):
    a = tm.take(proj)
    put(os.path.join(proj, "images", "logo.png"), b"written with no snapshot")
    p = tm.plan(proj, a)
    assert p.ok and p.need_card == ["images/logo.png"]


def test_a_deleted_stock_file_goes_missing_again(proj):
    os.remove(os.path.join(proj, "images", "logo.png"))
    a = tm.take(proj)
    assert a["gone"] == ["images/logo.png"]
    put(os.path.join(proj, "images", "logo.png"), STOCK["images/logo.png"])
    _p, left = tm.go_back(proj, a)
    assert not os.path.exists(os.path.join(proj, "images", "logo.png"))
    tm.go_back(proj, left)
    assert tree(proj)["images/logo.png@proj"] == STOCK["images/logo.png"]


@pytest.mark.parametrize("at", range(0, 14, 3))
def test_a_failure_halfway_leaves_the_project_as_it_was(proj, mine, tmp_path, monkeypatch, at):
    modes = str(tmp_path / "settings" / "Dune")
    os.makedirs(modes)
    a = tm.take(proj, "", {"m": modes})
    everything(proj, modes, mine)
    before = tree(proj, modes)
    real, n = tm._move, [0]

    def fail(src, dst):
        n[0] += 1
        if n[0] == at + 1:
            raise PermissionError(13, "in use")
        real(src, dst)
    monkeypatch.setattr(tm, "_move", fail)
    with pytest.raises(tm.TimeMachineError, match="as it was"):
        tm.go_back(proj, a, {"m": modes})
    assert n[0] > at
    assert tree(proj, modes) == before and not tm.unfinished(proj)


def test_a_crash_halfway_is_put_right_when_the_project_opens(proj, mine, tmp_path, monkeypatch):
    modes = str(tmp_path / "settings" / "Dune")
    os.makedirs(modes)
    a = tm.take(proj, "", {"m": modes})
    everything(proj, modes, mine)
    before = tree(proj, modes)
    real, n, rec = tm._move, [0], tm.recover

    def die(src, dst):
        n[0] += 1
        if n[0] > 7:
            raise SystemExit
        real(src, dst)
    monkeypatch.setattr(tm, "_move", die)
    monkeypatch.setattr(tm, "recover", lambda p: True)
    with pytest.raises(SystemExit):
        tm.go_back(proj, a, {"m": modes})
    assert tm.unfinished(proj) and tree(proj, modes) != before
    # and the putting right dies halfway too
    n[0] = 5
    with pytest.raises(SystemExit):
        rec(proj)
    monkeypatch.setattr(tm, "_move", real)
    assert rec(proj) and tree(proj, modes) == before and not tm.unfinished(proj)


def test_cancel_changes_nothing(proj, mine, tmp_path):
    a = tm.take(proj)
    everything(proj, str(tmp_path / "m"), mine)
    before = tree(proj)
    asked = []

    def cancel():
        asked.append(1)
        return len(asked) > 12
    with pytest.raises(tm.Cancelled):
        tm.go_back(proj, a, cancel=cancel)
    assert tree(proj) == before


def test_nothing_new_makes_no_point_but_a_build_is_noted(proj):
    a = tm.take(proj)
    assert tm.take(proj) is None
    b = tm.take(proj, "Built x.raw", mark=True)
    assert b["id"] == a["id"] and [m["why"] for m in b["marks"]] == ["Built x.raw"]
    assert len(tm.points(proj)) == 1


def test_a_big_file_with_no_room_is_kept_when_going_back_takes_it_out(proj, monkeypatch):
    monkeypatch.setattr(tm, "BIG", 1000)                        # the song is over it, the point's own list of files is not
    monkeypatch.setattr(tm, "KEEP_FREE", 1 << 60)
    monkeypatch.setattr(tm, "_BASES", {})                       # nor is that list there from an earlier test
    a = tm.take(proj)
    put(os.path.join(proj, "Music mode files", "long.wav"), b"L" * 5000)
    b = tm.take(proj)
    ent = b["files"]["Music mode files/long.wav"]
    assert not tm.has_piece(proj, ent)
    two = tree(proj)
    _p, left = tm.go_back(proj, a)
    assert tm.has_piece(proj, ent) and "Music mode files/long.wav@proj" not in tree(proj)
    tm.go_back(proj, left)
    assert tree(proj) == two


def test_a_big_file_nobody_kept_is_said(proj, monkeypatch):
    monkeypatch.setattr(tm, "BIG", 1000)      # the song is over it, the point's own list of files is not
    monkeypatch.setattr(tm, "KEEP_FREE", 1 << 60)
    put(os.path.join(proj, "Music mode files", "long.wav"), b"L" * 5000)
    a = tm.take(proj)
    os.remove(os.path.join(proj, "Music mode files", "long.wav"))
    p = tm.plan(proj, a)
    assert not p.ok and p.missing[0][0] == "Music mode files/long.wav"


def test_a_file_written_during_its_copy_is_read_again(proj, monkeypatch):
    path = os.path.join(proj, "modes", "m.json")
    put(path, "first")
    real, n = tm._copy, [0]

    def copy(src, dst, cancel=None):
        if src == path and not n[0]:
            n[0] = 1
            put(path, "second one")
        return real(src, dst, cancel)
    monkeypatch.setattr(tm, "_copy", copy)
    a = tm.take(proj)
    assert a["files"]["modes/m.json"][0] == md5(b"second one") and tm.has_piece(proj, a["files"]["modes/m.json"])


@pytest.mark.parametrize("folder,kind,rel", [("Cut songs", "audio", "audio/idx0001.wav"),
                                             ("Cut clips", "video", "video/clip.mp4")])
def test_a_moved_project_folder_goes_back_too(proj, tmp_path, folder, kind, rel):
    own = os.path.join(proj, folder, "part" + rel[-4:])
    put(own, b"part")
    put(os.path.join(proj, "modes", "m.json"), json.dumps({"song": own.replace("\\", "/")}))
    save_picks(proj, **{kind: {rel: own}})
    a = tm.take(proj)
    save_picks(proj, **{kind: {}})
    new = str(tmp_path / "moved")
    shutil.move(proj, new)
    tm.go_back(new, tm.point(new, a["id"]))
    here = os.path.join(new, folder, "part" + rel[-4:])
    with open(os.path.join(new, ".staged_changes.json"), encoding="utf-8") as f:
        assert json.load(f)[kind] == {rel: here}
    with open(os.path.join(new, "modes", "m.json"), encoding="utf-8") as f:
        assert os.path.normpath(json.load(f)["song"]) == here


def test_too_many_points_are_thinned_and_the_limit_holds(proj):
    now = time.time()
    path = os.path.join(proj, "modes", "m.bin2")
    for i in range(60):                                 # four a day for 15 days
        put(path, bytes([i]) * 1000)
        tm.take(proj, "Built x" if i == 8 else "", now=now - (60 - i) * 6 * 3600)
    pts = tm.points(proj)
    young = [p for p in pts if now - p["time"] < 2 * tm.DAY]
    assert len(young) == 7 and 18 <= len(pts) <= 24 and any(p["why"] for p in pts)
    assert len(tm._pieces(proj)) <= 2 * len(pts) + 3    # what nothing uses went
    gone = tm.prune(proj, cap=5000, now=now, dry=True)
    assert gone and len(tm.points(proj)) == len(pts)
    tm.prune(proj, cap=5000, now=now)
    left = tm.points(proj)
    assert left[0]["id"] == pts[0]["id"] and sum(s for _m, s in tm._pieces(proj)) <= 5000


def test_the_state_going_back_left_outlives_the_limit(proj):
    a = tm.take(proj, now=time.time() - 60)
    put(os.path.join(proj, "modes", "m.bin2"), b"x" * 4000)
    _p, left = tm.go_back(proj, a, now=time.time() - 30)
    put(os.path.join(proj, "modes", "n.bin2"), b"y")
    tm.take(proj)
    tm.prune(proj, cap=10)
    assert left["id"] in [p["id"] for p in tm.points(proj)]


def test_off_deletes_the_copies_and_makes_no_more(proj):
    tm.take(proj)
    tm.set_limit_gb(proj, 0)
    assert tm.take(proj) is None and not tm.points(proj) and tm.usage(proj) == 0
    tm.set_limit_gb(proj, 2)
    assert tm.limit_gb(proj) == 2 and tm.take(proj)


def test_what_a_point_leaves_out(proj):
    for rel in ("build/card.raw", "logs/a.log", ".write_cache/x", "card.img", ".history.log", ".git/HEAD",
                "stock/.checksums.md5", "stock/a.wav"):
        put(os.path.join(proj, rel), b"x")
    assert set(tm.take(proj)["files"]) == {".pinproj"}


def test_no_point_while_there_is_no_extract_or_it_is_archived(proj):
    project_file.update_anchor(proj, archived=True)
    with pytest.raises(tm.Busy):
        tm.take(proj)
    project_file.update_anchor(proj, archived=False)
    os.remove(os.path.join(proj, ".checksums.md5"))
    with pytest.raises(tm.Busy):
        tm.take(proj)


def test_a_copy_of_a_project_leaves_the_kept_copies_behind(proj):
    tm.take(proj)
    assert not [r for _a, r in project_ops.iter_fork_files(proj) if r.startswith(tm.DIR)]


def test_a_moved_projects_picture_picks_are_its_own(proj, tmp_path):
    put(os.path.join(proj, "Pixel edits", "a.png"), b"p")
    put(os.path.join(proj, "Restored files", "b.wav"), b"w")
    save_picks(proj, image={"images/logo.png": r"Z:\old\Pixel edits\a.png"},
               audio={"audio/idx0001.wav": r"Z:\old\Restored files\b.wav"})
    data = staged_changes.load(proj)
    assert data["image"]["images/logo.png"] == os.path.join(proj, "Pixel edits", "a.png")
    assert data["audio"]["audio/idx0001.wav"] == os.path.join(proj, "Restored files", "b.wav")


def test_the_history_tells_who_listens(proj):
    seen = []
    history_log.WATCHERS.append(seen.append)
    try:
        history_log.record(proj, "x  y")
        history_log.record(proj, [])
    finally:
        history_log.WATCHERS.remove(seen.append)
    assert seen == [proj]
