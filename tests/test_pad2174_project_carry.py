"""PAD-2174: a project moved onto a new version of the game carries everything, not only the replaced
pictures, clips and sounds: its add-ons (co-op, split flipper, practice, the Service menu rows ...), its
per-slot settings, its own files (random clips, music mode files, co-op pictures, notes) and the game's own
modes' changes."""
import os

from pinball_decryptor.core import checksums, mod_transfer, project_carry, staged_changes
from pinball_decryptor.plugins.stern import stock_modes as S


def _put(root, rel, data=b"x"):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def _extract(root, files):
    for rel, data in files.items():
        _put(root, rel, data)
    checksums.generate_checksums(root)


STOCK = {"audio/idx0001.wav": b"SOUND-A" * 100, "audio/idx0002.wav": b"SOUND-B" * 100,
         "video/intro.mp4": b"INTRO" * 50, "video/gone.mp4": b"GONE" * 50, "images/a.png": b"PNG-A" * 30}


def _pair(tmp_path, new_files=None):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _extract(src, STOCK)
    new = dict(STOCK) if new_files is None else new_files
    _extract(tgt, new)
    return src, tgt


def test_add_ons_and_settings_carry_whole(tmp_path):
    src, tgt = _pair(tmp_path)
    coop = {"on": True, "menu": True, "characters": {"list": [{"name": "SHODAIGOJI"}]}}
    staged_changes.save(src, {
        "audio": {"audio/idx0001.wav": r"C:\r\a.wav"},
        "coop_play": coop, "battle": {"on": True}, "practice_save": {"on": True}, "handicap": {"on": True},
        "service_menu": {"order": ["coop_play", "handicap"], "on": ["coop_play"]},
        "extras": {"ssh": {"enabled": True}}, "editions": {"list": ["Heisei"]},
        "score_colors_written": {"x": 1},              # about the card the old project last wrote
        "audio_change_filter": "changed"})            # what a tab shows, not the project
    staged_changes.save(tgt, {"handicap": {"on": False}})     # set on the new extract already: stays

    plan = mod_transfer.plan_transfer(src, tgt)
    assert set(plan["sections"]["carried"]) == {"coop_play", "battle", "practice_save", "service_menu",
                                                "extras", "editions"}
    assert plan["sections"]["kept"] == ["handicap"]
    res = mod_transfer.apply_transfer(src, tgt, plan)
    got = staged_changes.load(tgt)
    assert got["coop_play"] == coop and got["battle"] == {"on": True}
    assert got["service_menu"]["order"] == ["coop_play", "handicap"]
    assert got["extras"] == {"ssh": {"enabled": True}}
    assert got["handicap"] == {"on": False}
    assert "score_colors_written" not in got and "audio_change_filter" not in got
    assert "co-op and team play" in mod_transfer.carried_words(res)
    lines = " ".join(t for _l, t in mod_transfer.plan_detail_lines(plan))
    assert "carried as they are" in lines and "split flipper" in lines and "already has its own handicap" in lines


def test_add_ons_alone_are_something_to_transfer(tmp_path):
    """A project with only add-ons is not "nothing to transfer" (the Update skipped it)."""
    src, tgt = _pair(tmp_path)
    staged_changes.save(src, {"coop_play": {"on": True}})
    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["totals"]["transfer"] >= 1


def test_per_slot_settings_follow_their_slots(tmp_path):
    new = dict(STOCK)
    new.pop("video/gone.mp4")
    new.pop("audio/idx0001.wav")
    new["audio/idx0009.wav"] = STOCK["audio/idx0001.wav"]       # the sound moved index
    new["audio/idx0001.wav"] = b"ANOTHER" * 100                 # and its old index holds another
    src, tgt = _pair(tmp_path, new)
    staged_changes.save(src, {
        "audio": {"audio/idx0001.wav": r"C:\r\a.wav"},
        "grow_keep_whole": ["audio/idx0001.wav"],
        "video_asis_slots": ["video/intro.mp4", "video/gone.mp4"],
        "image_keep_size": {"images/a.png": True},
        "replacement_names": {"audio/idx0001.wav": "Theme", "video/intro.mp4": "Intro"},
        "scene_variants": {"names": ["Day", "Night"], "images": {"1": {"images/a.png": r"C:\n.png",
                                                                       "images/none.png": r"C:\z.png"}}}})
    plan = mod_transfer.plan_transfer(src, tgt)
    res = mod_transfer.apply_transfer(src, tgt, plan)
    got = staged_changes.load(tgt)
    assert got["grow_keep_whole"] == ["audio/idx0009.wav"]
    assert got["video_asis_slots"] == ["video/intro.mp4"]
    assert got["image_keep_size"] == {"images/a.png": True}
    assert got["replacement_names"] == {"audio/idx0009.wav": "Theme", "video/intro.mp4": "Intro"}
    assert got["scene_variants"]["images"] == {"1": {"images/a.png": r"C:\n.png"}}
    assert res["slots_lost"] == 2


def test_own_files_go_into_the_new_project_and_settings_follow(tmp_path):
    src, tgt = _pair(tmp_path)
    clip = _put(src, "Random clip files/intro__PadVar2.mp4", b"CLIP")
    song = _put(src, "Music mode files/song.wav", b"SONG")
    _put(src, "coop/character_1.png", b"PIC")
    _put(src, "My notes/plan.txt", b"notes")
    _put(src, "modes/m1/mode.json", b"{}")                    # the modes: game_update checks and carries them
    _put(src, "scene_edits_built.json", b"{}")                 # what the last Write built
    _put(src, "build/out.raw", b"card")
    outside = str(tmp_path / "elsewhere.wav")
    _put(str(tmp_path), "elsewhere.wav", b"E")
    staged_changes.save(src, {
        "video_variants": {"video/intro.mp4": [clip]},
        "sound_modes": {"names": ["", "Rock"], "slots": {"audio/idx0001.wav": {"1": song}}},
        "coop_play": {"on": True, "characters": {"list": [{"picture": "coop/character_1.png",
                                                          "video": outside}]}}})
    plan = mod_transfer.plan_transfer(src, tgt)
    rels = {r for r, _s in plan["files"]}
    assert rels == {"Random clip files/intro__PadVar2.mp4", "Music mode files/song.wav",
                    "coop/character_1.png", "My notes/plan.txt"}
    res = mod_transfer.apply_transfer(src, tgt, plan)
    assert res["files"] == 4
    new_clip = os.path.join(tgt, "Random clip files", "intro__PadVar2.mp4")
    assert open(new_clip, "rb").read() == b"CLIP"
    assert os.path.isfile(os.path.join(tgt, "coop", "character_1.png"))
    assert not os.path.exists(os.path.join(tgt, "modes"))
    assert not os.path.exists(os.path.join(tgt, "scene_edits_built.json"))
    got = staged_changes.load(tgt)
    assert os.path.normcase(got["video_variants"]["video/intro.mp4"][0]) == os.path.normcase(new_clip)
    assert os.path.normcase(got["sound_modes"]["slots"]["audio/idx0001.wav"]["1"]) == \
        os.path.normcase(os.path.join(tgt, "Music mode files", "song.wav"))
    assert got["coop_play"]["characters"]["list"][0] == {"picture": "coop/character_1.png", "video": outside}
    # a second transfer finds them there and carries nothing twice
    assert mod_transfer.plan_transfer(src, tgt)["files"] == []


def test_a_file_that_cannot_go_over_keeps_its_old_path(tmp_path, monkeypatch):
    src, tgt = _pair(tmp_path)
    clip = _put(src, "Random clip files/c.mp4", b"CLIP")
    staged_changes.save(src, {"video_variants": {"video/intro.mp4": [clip]}})

    def no(*_a, **_k):
        raise OSError("no")
    monkeypatch.setattr(os, "link", no)
    monkeypatch.setattr(project_carry.shutil, "copy2", no)
    plan = mod_transfer.plan_transfer(src, tgt)
    res = mod_transfer.apply_transfer(src, tgt, plan)
    assert res["files"] == 0
    assert staged_changes.load(tgt)["video_variants"]["video/intro.mp4"] == [clip]
    assert any(level == "warning" and "keep that folder" in t for level, t in res["carry_lines"])


# ---------------------------------------------------------------- the game's own modes, onto another build
def _num(mode_id, key, value, kind="movwt"):
    return S.Number(mode_id=mode_id, key=key, value=value, kind=kind, args=(0x1000 + mode_id,), words=(),
                    klass="")


def _builds():
    old = S.Build(game="godzilla_pro", version="1.15", sha1="a" * 40,
                  modes={1: S.Mode(id=1, cls="cmode_battle_vs_ebirah"), 2: S.Mode(id=2, cls="cmode_hedorah")},
                  numbers=[_num(1, "start.caward_add", 250000), _num(1, "title_msg", 3257, "movw"),
                           _num(2, "seconds", 30, "imm"), _num(1, "audit_started", 249, "imm")])
    # the new build numbers its modes differently, loads one award another way, changed a message number,
    # and has no Hedorah
    new = S.Build(game="godzilla_pro", version="1.16.0", sha1="b" * 40,
                  modes={7: S.Mode(id=7, cls="cmode_battle_vs_ebirah")},
                  numbers=[_num(7, "start.caward_add", 200000, "imm"), _num(7, "title_msg", 3262, "movw"),
                           _num(7, "audit_started", 249, "imm")])
    return old, new


def test_stock_mode_changes_move_onto_the_new_build_by_mode_name():
    old, new = _builds()
    rec = {"build": old.id, "values": {"1.start.caward_add": 500000, "1.title_msg": 3300, "2.seconds": 45,
                                       "1.audit_started": 249},
           "touched": ["1.start.caward_add", "2.seconds"]}
    moved, lost = S.rebased(rec, new, [old, new])
    assert moved == {"build": new.id, "values": {"7.start.caward_add": 500000, "7.audit_started": 249},
                     "touched": ["7.start.caward_add"]}
    assert lost == ["1.title_msg", "2.seconds"]
    assert S.rebased(rec, old, [old, new]) == (None, [])            # already its own build
    assert S.rebased(rec, new, [new]) == (None, [])                 # the old build's table is not here


def test_modes_tab_reads_a_carried_record(tmp_path):
    old, new = _builds()
    data = {S.STAGE_KEY: {"build": old.id, "values": {"1.start.caward_add": 500000}, "touched": []}}
    orig = S.tables
    S.tables = lambda: [old, new]
    try:
        vals, _touched = S._record(data, new)
    finally:
        S.tables = orig
    assert vals == {"7.start.caward_add": 500000}


# ---- a port grows a card the project doesn't fit (DoomWalrus666's 16 GB project onto an 8 GB card) ----
def test_port_grow_picks_the_size_the_refusal_names(monkeypatch):
    from pinball_decryptor.plugins.stern import card_size as cs
    monkeypatch.setattr(cs, "supported", lambda: True)
    r = cs.WontFit(4.86e9, 333e6, fits="16G", fits_room=7.85e9, fixed=True)
    assert cs.port_grow(r) == "16G"
    assert cs.port_grow(r, tried=["16G"]) is None             # once per size
    r32 = cs.WontFit(9e9, 7.85e9, fits="32G", fixed=True, current="16G")
    assert cs.port_grow(r32, tried=["16G"]) == "32G"
    assert cs.port_grow(cs.WontFit(9e9, 1e9, fixed=True)) is None   # nothing fits
    assert cs.port_grow(cs.CardSizeError("multi-boot")) is None
    assert cs.port_grow(cs.WontFit(9e9, 1e9, fits="16G", fixed=True,
                                   current="32G")) is None    # never smaller
    monkeypatch.setattr(cs, "supported", lambda: False)
    assert cs.port_grow(r) is None


def _chain_app(pipes, monkeypatch):
    """A window-less App whose port chain runs only its real write()."""
    import queue
    from types import SimpleNamespace
    from pinball_decryptor import app as A
    from pinball_decryptor.core import mod_port
    a = A.App.__new__(A.App)
    a.msg_queue = queue.Queue()
    a._cancel_requested = False
    a._settings = {"card_size": ""}
    a._report_news = lambda *x, **k: None
    seen = []

    def make(raw, ws, out, *cbs, **kw):
        seen.append(os.environ.get("PAD_STERN_CARD_SIZE"))
        return pipes.pop(0)
    a._current_mfr = SimpleNamespace(make_write_pipeline=make)
    real = mod_port.run_ports
    monkeypatch.setattr(mod_port, "run_ports", lambda jobs, ex, tr, st, wr, lg, c: real(
        jobs, ex, lambda ws: "3 video transferred", lambda ws: None, wr, lg, c))
    monkeypatch.setattr(mod_port, "has_baseline", lambda ws: True)
    monkeypatch.setattr("pinball_decryptor.core.build_output.ensure_dir_for", lambda p: None)
    return a, seen


class _Pipe:
    def __init__(self, app_box, refusal=None):
        self.refusal = refusal
        self.card_size_refusal = None
        self.box = app_box

    def run(self):
        ok = self.refusal is None
        self.card_size_refusal = self.refusal
        self.box[0](ok, "built" if ok else str(self.refusal))


def test_the_port_builds_a_card_again_for_the_size_that_holds_it(monkeypatch):
    from pinball_decryptor.plugins.stern import card_size as cs
    from pinball_decryptor import app as A
    monkeypatch.setattr(cs, "supported", lambda: True)
    monkeypatch.delenv("PAD_STERN_CARD_SIZE", raising=False)
    box = [None]
    pipes = [_Pipe(box, cs.WontFit(4.86e9, 333e6, fits="16G", fits_room=7.85e9, fixed=True)),
             _Pipe(box)]
    a, seen = _chain_app(pipes, monkeypatch)
    real_runner = A.App._port_sub_runner

    def runner(self):
        out = real_runner(self)
        box[0] = out[3].step_done
        return out
    monkeypatch.setattr(A.App, "_port_sub_runner", runner)
    a._run_port_chain("PROJECT", [{"workspace": "ws", "raw": "gz.8G.raw", "output": "o.raw"}])
    assert seen == [None, "16G"]                  # own size first, then 16 GB
    msgs = []
    while not a.msg_queue.empty():
        msgs.append(a.msg_queue.get())
    logs = " ".join(getattr(m, "text", "") for m in msgs)
    assert "built again for a 16 GB SD card" in logs
    done = [m for m in msgs if type(m).__name__ == "DoneMsg"][0]
    assert done.success
    assert "Ported the project onto 1 of 1" in done.summary
    assert "built for a 16 GB SD card, so the machine needs one that big" in done.summary
    assert os.environ.get("PAD_STERN_CARD_SIZE") is None    # this card alone


def test_the_port_gives_up_when_no_size_holds_it(monkeypatch):
    from pinball_decryptor.plugins.stern import card_size as cs
    from pinball_decryptor import app as A
    monkeypatch.setattr(cs, "supported", lambda: True)
    monkeypatch.delenv("PAD_STERN_CARD_SIZE", raising=False)
    box = [None]
    pipes = [_Pipe(box, cs.WontFit(70e9, 333e6, largest="64G", largest_room=60e9, fixed=True))]
    a, seen = _chain_app(pipes, monkeypatch)
    real_runner = A.App._port_sub_runner

    def runner(self):
        out = real_runner(self)
        box[0] = out[3].step_done
        return out
    monkeypatch.setattr(A.App, "_port_sub_runner", runner)
    a._run_port_chain("PROJECT", [{"workspace": "ws", "raw": "gz.8G.raw", "output": "o.raw"}])
    assert seen == [None]
    msgs = []
    while not a.msg_queue.empty():
        msgs.append(a.msg_queue.get())
    done = [m for m in msgs if type(m).__name__ == "DoneMsg"][0]
    assert not done.success and "FAILED" in done.summary
