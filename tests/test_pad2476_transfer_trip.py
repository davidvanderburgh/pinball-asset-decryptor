"""PAD-2476: the Mod Pack page draws a transfer: every kind of change with how many went over and which stayed behind,
in the same numbers the transfer itself reports."""
import os
import queue
import re
from types import SimpleNamespace

import pytest

from pinball_decryptor import app as A
from pinball_decryptor.core import checksums, mod_port, mod_transfer, staged_changes, text_manifest
from pinball_decryptor.core import transfer_groups as TG
from pinball_decryptor.core.registry import get_manufacturer, load_plugins
from tests.webui_harness import web_app


def _put(root, rel, data):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)


def _extract(root, files, text=()):
    for rel, data in files.items():
        _put(root, rel, data)
    checksums.generate_checksums(root)
    if text:
        text_manifest.save(root, [{"path": p, "original": o, "replacement": r} for p, o, r in text])


def _shared(tmp_path):
    """A project on a maker with plain files: 3 sounds (1 gone), 1 picture, 2 lines of text (1 gone), an edited file."""
    load_plugins()
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    stock = {"game/snd/%s.ogg" % n: n.encode() * 9 for n in "abc"}
    stock.update({"game/img/logo.png": b"logo", "game/cfg/x.cfg": b"cfg", "game/t.py": b"t"})
    _extract(src, stock, text=[("game/t.py", "GO", "LOS"), ("game/t.py", "BYE", "CIAO")])
    _put(src, "game/cfg/x.cfg", b"mine")
    new = {k: v for k, v in stock.items() if k != "game/snd/c.ogg"}
    _extract(tgt, new, text=[("game/t.py", "GO", "")])
    mine = str(tmp_path / "mine.bin")
    _put(str(tmp_path), "mine.bin", b"mine")
    staged_changes.save(src, {"audio": {"game/snd/%s.ogg" % n: mine for n in "abc"}, "image": {"game/img/logo.png": mine}})
    return src, tgt


def _indexed(tmp_path):
    """The same on Stern, whose slots are numbered: one lands, one is gone, one number is a different sound now."""
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _extract(src, {"audio/idx000%d.wav" % i: bytes([64 + i]) * (400 * i) for i in (1, 2, 3)})
    _extract(tgt, {"audio/idx0001.wav": b"A" * 400, "audio/idx0002.wav": b"Z" * 5000})
    mine = str(tmp_path / "mine.bin")
    _put(str(tmp_path), "mine.bin", b"mine")
    staged_changes.save(src, {"audio": {"audio/idx000%d.wav" % i: mine for i in (1, 2, 3)}})
    return src, tgt


def _by_kind(trip):
    return {g["kind"]: (g["carried"], g["left"]) for g in trip["groups"]}


def _trip(plan, res=None, stage="done", **kw):
    return TG.trip("t", "port", stage, {"name": "a", "ver": ""}, {"name": "b", "ver": ""}, plan, res, **kw)


# ------------------------------------------------------------------ the numbers
def test_groups_say_what_was_written_and_what_was_not(tmp_path):
    src, tgt = _shared(tmp_path)
    layout = get_manufacturer("jjp").version_layout(src)
    plan = mod_transfer.plan_transfer(src, tgt, layout=layout)
    ready = _trip(plan, stage="ready")
    res = mod_transfer.apply_transfer(src, tgt, plan, layout=layout)
    done = _trip(plan, res)
    want = {"audio": (2, 1), "image": (1, 0), "text": (1, 1), "edited": (1, 0)}
    assert _by_kind(ready) == _by_kind(done) == want
    assert (done["carried"], done["left"]) == (5, 2)
    for kind in ("audio", "image", "text", "edited"):
        assert want[kind][0] == res[kind]
    # each one named here is named in the log, with the same reason
    said = "\n".join(t for _lv, t in mod_transfer.plan_detail_lines(plan))
    left = [n for g in done["groups"] for n in g["names"]]
    assert len(left) == 2
    for n in left:
        assert n["name"].strip('"').split('"')[0] in said and n["why"] in said


@pytest.mark.parametrize("flagged", [False, True])
def test_a_reused_number_goes_over_only_when_asked(tmp_path, flagged):
    src, tgt = _indexed(tmp_path)
    plan = mod_transfer.plan_transfer(src, tgt)
    assert plan["totals"]["flagged"] == 1
    res = mod_transfer.apply_transfer(src, tgt, plan, include_flagged=flagged)
    got = _trip(plan, res, include_flagged=flagged)
    assert _by_kind(got) == {"audio": (res["audio"], 3 - res["audio"])}
    assert res["audio"] == (2 if flagged else 1)
    whys = [n["why"] for n in got["groups"][0]["names"]]
    assert (TG.REUSED in whys) is not flagged


def test_a_file_that_would_not_copy_stays_behind():
    plan = {"edited": {"matched": [{"rel": "a"}, {"rel": "b"}]}}
    (g,) = TG.groups(plan, {"edited": 1})
    assert (g["carried"], g["left"], g["names"], g["more"]) == (1, 1, [], 1)


def test_settings_the_new_project_has_are_kept_not_left():
    plan = {"defaults": {"x": [{"key": "a"}, {"key": "b"}, {"key": "c"}]}}
    (g,) = TG.groups(plan, {"defaults": 1})
    assert (g["carried"], g["left"], g["kept"]) == (1, 0, 2)


def test_a_long_list_is_cut_but_counted():
    plan = {"video": {"dropped": [{"rel": "v%d.mp4" % i} for i in range(TG.NAMES_CAP + 5)]}}
    (g,) = TG.groups(plan, {})
    assert (g["left"], len(g["names"]), g["more"]) == (TG.NAMES_CAP + 5, TG.NAMES_CAP, 5)


def test_modes():
    names = ["Candy", "Boats"]
    assert TG.modes_of({"state": "none", "names": []}) is None
    assert TG.modes_of({"state": "carry", "names": names}) == {"carried": 2, "left": []}
    got = TG.modes_of({"state": "carry", "names": names}, ["Boats"])
    assert got["carried"] == 1 and got["left"] == [{"name": "Candy", "why": TG.OWN_MODES}]
    assert TG.modes_of({"state": "unknown", "names": names})["left"][0]["why"] == TG.NO_MODES
    (g,) = TG.groups({}, {}, modes=got)
    assert (g["kind"], g["carried"], g["left"]) == ("modes", 1, 1)


def test_nothing_to_draw():
    assert _trip({}, {}) is None


# ------------------------------------------------------------------ Port + build
def _port(src, tgt, mfr, gate=None):
    """(what the page was told, the chain's summary) of a real chain that makes the new project and builds nothing."""
    drawn = []
    a = A.App.__new__(A.App)
    a.msg_queue, a._cancel_requested, a._settings = queue.Queue(), False, {}
    a._report_news = lambda *x, **k: None
    a._current_mfr = mfr
    a.window = SimpleNamespace(_show_trip=drawn.append)
    a._run_port_chain(src, [{"workspace": tgt, "raw": "Wonka-v03.03.iso", "output": "o", "build": False}], gate)
    done = None
    while not a.msg_queue.empty():
        m = a.msg_queue.get()
        if isinstance(m, A.UiCallMsg):
            m.fn()
        elif isinstance(m, A.DoneMsg):
            done = m
    return drawn, done


def test_port_draws_ready_then_done_in_the_summary_s_numbers(tmp_path):
    src, tgt = _shared(tmp_path)
    drawn, done = _port(src, tgt, get_manufacturer("jjp"))
    assert [t["stage"] for t in drawn] == ["clear", "ready", "done"]
    assert drawn[1]["id"] == drawn[2]["id"]
    got = _by_kind(drawn[2])
    n = [int(x) for x in re.search(r"(\d+) audio, (\d+) video, (\d+) image, (\d+) text", done.summary).groups()]
    assert n == [got.get(k, (0, 0))[0] for k in ("audio", "video", "image", "text")] == [2, 0, 1, 1]
    assert "1 edited file(s) carried" in done.summary and got["edited"][0] == 1


def test_port_with_no_place_for_anything_shows_it_all_left(tmp_path):
    src, tgt = str(tmp_path / "old"), str(tmp_path / "new")
    _extract(src, {"audio/idx0001.wav": b"A" * 400})
    _extract(tgt, {"audio/idx0009.wav": b"Q" * 9000})
    _put(str(tmp_path), "m.bin", b"m")
    staged_changes.save(src, {"audio": {"audio/idx0001.wav": str(tmp_path / "m.bin")}})
    drawn, _done = _port(src, tgt, SimpleNamespace())
    assert drawn[-1]["stage"] == "done" and _by_kind(drawn[-1]) == {"audio": (0, 1)}


@pytest.mark.parametrize("error", [mod_port.PortSkip("stopped"), RuntimeError("disk")])
def test_port_stopped_or_failed_takes_the_picture_away(tmp_path, error):
    src, tgt = _shared(tmp_path)

    def gate(*_a):
        raise error
    drawn, _done = _port(src, tgt, get_manufacturer("jjp"), gate)
    assert [t["stage"] for t in drawn] == ["clear", "ready", "gone"]
    assert drawn[1]["id"] == drawn[2]["id"]
    assert not staged_changes.load(tgt).get("audio")


# ------------------------------------------------------------------ Transfer mods
def _advanced(monkeypatch, src, tgt, yes, fail=False):
    drawn, asked = [], []
    layout = get_manufacturer("jjp").version_layout(src)
    plan = mod_transfer.plan_transfer(src, tgt, layout=layout)
    a = A.App.__new__(A.App)
    a.msg_queue, a._current_mfr = queue.Queue(), get_manufacturer("jjp")
    a.window = SimpleNamespace(_show_trip=drawn.append, append_log=lambda *x: None)
    a._transfer_applied = lambda s, t, res, *x: asked.append(res)

    def worker(work, done, *x, **k):
        try:
            res = work()
        except OSError:
            return
        finally:
            while not a.msg_queue.empty():
                a.msg_queue.get().fn()
        done(res)
    a._transfer_worker = worker
    monkeypatch.setattr(A.messagebox, "askyesno", lambda *x, **k: yes)
    if fail:
        monkeypatch.setattr(mod_transfer, "apply_transfer", lambda *x, **k: (_ for _ in ()).throw(OSError("full")))
    a._confirm_apply_transfer(src, tgt, plan)
    return drawn, asked


def test_transfer_mods_draws_what_was_written(tmp_path, monkeypatch):
    src, tgt = _shared(tmp_path)
    drawn, (res,) = _advanced(monkeypatch, src, tgt, True)
    assert [t["stage"] for t in drawn] == ["ready", "done"]
    assert drawn[1]["target"] == tgt and drawn[1]["route"] == "transfer"
    assert _by_kind(drawn[1])["audio"] == (res["audio"], 1)


@pytest.mark.parametrize("yes,fail", [(False, False), (True, True)])
def test_transfer_mods_declined_or_failed(tmp_path, monkeypatch, yes, fail):
    drawn, applied = _advanced(monkeypatch, *_shared(tmp_path), yes, fail)
    assert [t["stage"] for t in drawn] == ["ready", "gone"] and not applied


# ------------------------------------------------------------------ the page
def test_the_ends_say_their_versions(tmp_path):
    from pinball_decryptor.core import extract_source
    iso = tmp_path / "Wonka-v03.02.iso"
    iso.write_bytes(b"x")
    d = tmp_path / "proj"
    d.mkdir()
    extract_source.write_extract_source(str(d), str(iso))
    assert A._trip_side(str(d)) == {"name": "proj", "ver": "03.02"}
    assert A._trip_side(str(tmp_path / "none"), "x.iso") == {"name": "x.iso", "ver": ""}


def test_the_tab_keeps_replaces_and_clears(tmp_path):
    new, other = tmp_path / "new", tmp_path / "other"
    new.mkdir()
    other.mkdir()

    def t(i, route="port", stage="ready"):
        return dict(id=i, route=route, stage=stage, old={}, new={}, target=str(new), groups=[], also=[], carried=1, left=0)
    with web_app(tmp_path, mfr="stern") as w:
        def show(trip):
            w.run(lambda: w.window._show_trip(trip))
            w.drain()

        def ids():
            return [(x["id"], x["stage"]) for x in w.state("modpack")["trips"]]

        def project(folder):
            w.run(lambda: w.window.write_assets_var.set(str(folder)))
            w.drain()
        show(t("a"))
        show(t("b", "transfer"))
        show(t("a", stage="done"))
        assert ids() == [("a", "done"), ("b", "ready")]
        show({"id": "b", "stage": "gone"})
        assert ids() == [("a", "done")]
        show(t("c", "transfer", "done"))
        show({"route": "port", "stage": "clear"})
        assert ids() == [("c", "done")]
        project(new)                # Transfer mods opens the new project itself: its picture stays
        assert ids() == [("c", "done")]
        project(other)
        assert ids() == []


@pytest.mark.parametrize("lang", ["de", "fr", "es"])
def test_the_picture_is_translated(lang):
    from pinball_decryptor.webui import i18n
    cat = i18n.catalog(lang)
    said = [label for _k, label, _p, _l in TG.KINDS] + [TG.NO_MODES, TG.OWN_MODES, TG.REUSED, "Default settings", "Custom modes"]
    said += ["the new version has no matching %s" % lacks for _k, _l, _p, lacks in TG.KINDS]
    said += ["26 changes ready to move", "22 changes moved to the new version, 4 stay behind", "2 stay behind", "1 stays behind",
             "that file is not in the new version", "that line is not in the file any more"]
    assert [s for s in said if not cat.lookup(s)] == []
    assert "22" in cat.lookup("22 changes moved to the new version, 4 stay behind")
