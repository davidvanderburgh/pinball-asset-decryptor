"""PAD-2073: Export replacements / backup modpack copies the whole project.

DoomWalrus666: the export should hold "every single asset, setting and feature", so applying it to a fresh
extract of the stock game gives the project back, identical; and exporting again into the same folder should
update only what changed.  Before, the record carried a fixed list of sidecar sections (co-op play, handicap and
the other features were lost) and none of the project's own files (lights recordings, co-op pictures, a mode's
build output).  Remote access keys and online connection details stay out, as on a card's project bundle.
"""
import json
import os
import time
import zipfile

from pinball_decryptor.core import replacement_export as rx, staged_changes


def _file(path, data=b"x" * 64):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "wb") as f:
        f.write(data)
    return str(path)


def test_the_record_carries_every_feature_but_private_and_view_keys(tmp_path):
    staged = {"video": {"video/a.mp4": _file(tmp_path / "a.mp4")},
              "coop_play": {"on": True}, "handicap": {"on": True, "levels": 3},
              "online_coop": {"on": True, "url": "https://x", "join_key": "k", "mode": "team"},
              "extras": {"ssh": {"key": "PRIVATE"}},
              "video_change_filter": "changed", "image_hide_unused": True, "image_changed_only": True,
              "empty_feature": {}}
    rec = rx.make_record(staged, {}, str(tmp_path / "out"))["records"]
    assert rec["coop_play"] == {"on": True} and rec["handicap"] == {"on": True, "levels": 3}
    assert rec["online_coop"] == {"on": True, "mode": "team"}          # no address, no join key
    for left_out in ("extras", "video_change_filter", "image_hide_unused", "image_changed_only", "empty_feature"):
        assert left_out not in rec
    assert rx.features_words(rec) == "the settings of 3 features (co-op play, handicap, online co-op)"


def test_an_untrusted_record_cannot_set_remote_access_or_connections(tmp_path):
    dest = tmp_path / "export"
    dest.mkdir()
    (dest / rx.RECORD_NAME).write_text(json.dumps(
        {"format": rx.RECORD_FORMAT, "version": rx.RECORD_VERSION, "records": {
            "extras": {"ssh": {"key": "THEIRS"}}, "score_feed": {"on": True, "url": "https://evil"},
            "coop_play": {"on": False}}}), encoding="utf-8")
    _rec, records, _missing = rx.read_record(str(dest / rx.RECORD_NAME))
    assert records == {"score_feed": {"on": True}, "coop_play": {"on": False}}


def test_import_takes_a_feature_whole_and_merges_slots(tmp_path):
    mine = {"video": {"video/a.mp4": "A", "video/b.mp4": "B"}, "handicap": {"on": True, "levels": 2}}
    data, _n = rx.import_record(mine, {"video": {"video/b.mp4": "B2"}, "handicap": {"on": False}})
    assert data["video"] == {"video/a.mp4": "A", "video/b.mp4": "B2"}
    assert data["handicap"] == {"on": False}


def test_project_files_are_its_own_not_the_extracts(tmp_path):
    import hashlib
    project = tmp_path / "p"
    _file(project / "audio" / "stock.wav", b"stock")
    (project / ".checksums.md5").write_text("audio/stock.wav\t%s\n" % hashlib.md5(b"stock").hexdigest(),
                                            encoding="utf-8")
    _file(project / "cab_rec" / "boss fight.json", b"{}")
    _file(project / "coop" / "player2.png", b"PNG")
    _file(project / "modes" / "rush" / "mode.json", b"{}")
    _file(project / "modes" / "rush" / "machine" / "rush.c", b"int x;")
    named = _file(project / "mine" / "clip.mp4", b"clip")
    staged = {"video": {"video/a.mp4": named}}
    staged_changes.save(str(project), staged)
    got = sorted(rx.project_files(str(project), staged=staged))
    assert got == ["cab_rec/boss fight.json", "coop/player2.png", "modes/rush/machine/rush.c", "modes/rush/mode.json"]
    # what Modes.zip holds is left to it; its build output, which the zip leaves out, still comes here
    got = rx.project_files(str(project), staged=staged, modes={"modes/rush/mode.json"})
    assert "modes/rush/mode.json" not in got and "modes/rush/machine/rush.c" in got
    assert "modes/rush/machine/rush.c" not in rx.project_files(str(project), staged=staged, modes=True)
    assert rx.in_mode_folder("modes/rush/machine/rush.c") and not rx.in_mode_folder("modes/stock.json")


def test_import_project_files_refuses_paths_outside_the_project(tmp_path):
    dest = tmp_path / "export"
    _file(dest / rx.PROJECT_DIR / "cab_rec" / "a.json", b"rec")
    _file(tmp_path / "outside.txt", b"no")
    project = tmp_path / "p"
    project.mkdir()
    done, gone = rx.import_project_files(str(project), str(dest / rx.RECORD_NAME),
                                         ["cab_rec/a.json", "../outside.txt", "C:/x.txt", ".staged_changes.json",
                                          "cab_rec/gone.json"])
    assert done == ["cab_rec/a.json"] and gone == ["cab_rec/gone.json"]
    assert (project / "cab_rec" / "a.json").read_bytes() == b"rec"
    assert not (project / ".staged_changes.json").exists()


def test_an_unchanged_zip_is_left_as_it_was(tmp_path):
    def zip_at(path, when):
        with zipfile.ZipFile(str(path), "w") as z:
            z.writestr(zipfile.ZipInfo("pad_modes.json", date_time=when), b"{}")
        return str(path)
    old = zip_at(tmp_path / "Modes.zip", (2026, 1, 1, 0, 0, 0))
    before = os.stat(old).st_mtime_ns
    rx._put_part(zip_at(tmp_path / "new.zip", (2026, 12, 12, 1, 2, 4)), old)       # only the entry's time differs
    assert os.stat(old).st_mtime_ns == before and not (tmp_path / "new.zip").exists()
    with zipfile.ZipFile(str(tmp_path / "new.zip"), "w") as z:
        z.writestr("pad_modes.json", b"{1}")
    rx._put_part(str(tmp_path / "new.zip"), old)
    with zipfile.ZipFile(old) as z:
        assert z.read("pad_modes.json") == b"{1}"


def _until(w, pred, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        if pred():
            return True
        time.sleep(0.05)
    return False


def _export(w, project, dest):
    w.run(lambda: w.window.write_assets_var.set(project))
    st = w.call("shellx.export_open")
    w.call("shellx.export_set_dest", dest)
    w.answers.append("ok")
    assert w.call("shellx.export_run")
    assert _until(w, lambda: w.state("shellx")["job"] is None
                  and os.path.isfile(os.path.join(dest, rx.RECORD_NAME)))
    w.call("shellx.export_close")
    return st


def test_a_backup_rebuilds_the_project_and_a_second_export_copies_nothing(tmp_path):
    from pinball_decryptor.plugins.stern import mode_project as MP
    from tests.test_pad1015_replacement_export import _stock_project
    from tests.webui_harness import web_app
    mine, _glyph = _stock_project(tmp_path, "mine")
    slug, _spec = MP.new_mode(mine, spec=MP.ModeSpec(name="TARGET RUSH", title=MP.GODZILLA_PRO_1_15.key))
    _file(os.path.join(mine, "modes", slug, "machine", "build.json"), b'{"built": 1}')
    _file(os.path.join(mine, "modes", slug, ".versions", "1.json"), b'{"v": 1}')
    _file(os.path.join(mine, "cab_rec", "boss fight.json"), b'{"frames": []}')
    _file(os.path.join(mine, "coop", "player2.png"), b"\x89PNG player 2")
    clip = _file(tmp_path / "lib" / "intro.mp4", b"clip")
    staged_changes.save(mine, {"video": {"video/intro.mp4": clip}, "coop_play": {"on": True},
                               "handicap": {"on": True}, "extras": {"ssh": {"key": "PRIVATE"}},
                               "video_change_filter": "changed"})
    fresh, _g = _stock_project(tmp_path, "fresh")
    dest = str(tmp_path / "export")
    with web_app(tmp_path / "h", mfr="stern") as w:
        st = _export(w, mine, dest)
        assert st["head"].startswith("Copies this whole project into one folder")
        assert "every setting, feature and mode" in st["head"]
        rec = json.loads(open(os.path.join(dest, rx.RECORD_NAME), encoding="utf-8").read())
        assert rec["version"] == 2
        assert rec["records"]["coop_play"] == {"on": True} and rec["records"]["handicap"] == {"on": True}
        assert "extras" not in rec["records"] and "video_change_filter" not in rec["records"]
        assert {"cab_rec/boss fight.json", "coop/player2.png"} <= set(rec["project_files"])
        with zipfile.ZipFile(os.path.join(dest, rx.MODES_NAME)) as z:
            in_zip = set(z.namelist())
        for rel in ("modes/%s/machine/build.json" % slug, "modes/%s/.versions/1.json" % slug):
            assert (rel in in_zip) != (rel in rec["project_files"]), rel          # one or the other, never both

        # exporting again rewrites only the record: the copies, Modes.zip and the project's own files stay
        stamps = {}
        for root, _ds, fs in os.walk(dest):
            for f in fs:
                if f != rx.RECORD_NAME:
                    stamps[os.path.join(root, f)] = os.stat(os.path.join(root, f)).st_mtime_ns
        time.sleep(0.05)
        _export(w, mine, dest)
        assert {p: os.stat(p).st_mtime_ns for p in stamps} == stamps

        w.run(lambda: w.window.write_assets_var.set(fresh))
        w.answers.extend(["yes", "ok"])
        assert w.call("shellx.import_replacements", os.path.join(dest, rx.RECORD_NAME))
        q = [a for a in w.asked if a.get("title") == "Import replacements / backup modpack"][0]["message"]
        assert "the settings of 2 features (co-op play, handicap)" in q
    data = staged_changes.load(fresh)
    assert data["coop_play"] == {"on": True} and data["handicap"] == {"on": True}
    assert "extras" not in data
    assert [s for s, _ in MP.list_modes(fresh)[0]] == [slug]
    for rel, body in (("cab_rec/boss fight.json", b'{"frames": []}'), ("coop/player2.png", None),
                      ("modes/%s/machine/build.json" % slug, b'{"built": 1}'),
                      ("modes/%s/.versions/1.json" % slug, b'{"v": 1}')):
        path = os.path.join(fresh, *rel.split("/"))
        assert os.path.isfile(path), rel
        if body is not None:
            with open(path, "rb") as f:
                assert f.read() == body
