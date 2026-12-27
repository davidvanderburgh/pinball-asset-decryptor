"""PAD-2578: overnight updates on every maker PAD can download from: the app's own update path, with nobody to ask."""
import os
import time
from types import SimpleNamespace as NS

import pytest

from pinball_decryptor.core import checksums, code_watch, executor, overnight as rules, registry, staged_changes
from pinball_decryptor.core import version_file as VF
from pinball_decryptor.core.game_update import UpdateRefused
from pinball_decryptor import overnight as run_module
from pinball_decryptor.webui import multi_games, shellx_get, shellx_machines
from pinball_decryptor.webui.multiboot_backend import BACKENDS
from tests.test_pad2553_overnight import at, until
from tests.webui_harness import web_app

EXT = {"jjp": ".iso", "bof": ".fun", "ap": ".pkg", "spooky": ".pkg", "dp": ".zip", "cgc": ".img"}


def put(folder, files):
    for rel, data in files.items():
        p = os.path.join(folder, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
    checksums.generate_checksums(folder)


@pytest.mark.parametrize("key, era, offers", [
    ("stern", "spike1", True), ("stern", "spike2", True), ("stern", "spike3", True), ("stern", "sam", False),
    ("jjp", "", True), ("bof", "", True), ("spooky", "", True), ("pb", "", True), ("dp", "", True), ("ap", "", True),
    ("cgc", "", True), ("pedretti", "", False), ("williams", "", False)])
def test_who_is_updated_overnight(key, era, offers):
    registry.load_plugins()
    assert rules.offered(NS(key=key, current_era=era)) is offers


class Maker:
    """The app with one machine of *key* on 1.0 whose maker has 1.1 out, at two at night."""

    def __init__(self, w, tmp, key, monkeypatch):
        self.w, self.tmp, self.o, self.built = w, tmp, w.app.overnight, []
        self.new = str(tmp / "down" / ("sonic@1.1" + EXT[key]))
        mfr = type(registry.get_manufacturer(key))

        class Pipe:
            def __init__(self, work, done):
                self.work, self.done = work, done

            def run(self):
                self.work()
                self.done(True, "done")

        def write(out):
            self.built.append(out)
            with open(out, "wb") as f:
                f.write(b"built")
        monkeypatch.setattr(mfr, "make_extract_pipeline", lambda s, raw, ws, log, ph, pr, done, **kw: Pipe(
            lambda: put(ws, {"g/a.ogg": b"A", "g/cfg.txt": b"stock"}), done))
        monkeypatch.setattr(mfr, "make_write_pipeline", lambda s, raw, ws, out, log, ph, pr, done, **kw: Pipe(
            lambda: write(out), done))
        monkeypatch.setattr(w.app, "_stage_pending_audio", lambda ws: (1, 1, []))
        svc = w.window.service("shellx")

        def download(mid, target, kind, folder, then, ended=None):
            open(self.new, "wb").write(b"new")
            ended("done", "", self.new, False)
        monkeypatch.setattr(svc, "_sg_target", lambda mid: {"mfr": key})
        monkeypatch.setattr(svc, "_sg_start", download)
        monkeypatch.setattr(svc, "_machines_check", lambda force=False: False)
        monkeypatch.setattr(run_module.OvernightRunner, "_no_room", staticmethod(lambda r: ""))
        self.clock, self.o.last_used = at(2), at(0)
        self.o.now = lambda: self.clock

    def night(self):
        asked = len(self.w.asked)
        assert until(self.o.free)                       # the page's own look at the machine's file is over
        self.w.run(self.o.tick)
        end = time.time() + 40
        while self.o.active and time.time() < end:
            self.w.drain()
            time.sleep(0.05)
        assert not self.o.active and len(self.w.asked) == asked, self.w.asked[asked:]
        if "ready" in self.w.app._settings["machines"][0]:
            assert until(lambda: self.w.state("shellx")["machines"]["rows"][0]["ready"])
        return self.w.state("shellx")["machines"]["rows"][0]


@pytest.fixture
def night(tmp_path, monkeypatch):
    made = []

    def make(key):
        def identify(_mfr, path, project=""):
            game, _at, rest = os.path.basename(path or "").partition("@")
            ver = os.path.splitext(rest)[0]
            return {"game": game, "title": game.title(), "version": ver, "order": VF._numbers(ver)}
        monkeypatch.setattr(VF, "identify", identify)
        monkeypatch.setattr(code_watch, "allowed", lambda: True)
        proj, old = tmp_path / "mine", tmp_path / ("sonic@1.0" + EXT[key])
        old.write_bytes(b"old" * 100)
        (tmp_path / "down").mkdir()
        put(str(proj), {"g/a.ogg": b"A", "g/gone.ogg": b"G", "g/cfg.txt": b"stock"})
        mine = tmp_path / "mine.ogg"
        mine.write_bytes(b"MINE")
        staged_changes.save(str(proj), {"audio": {"g/a.ogg": str(mine), "g/gone.ogg": str(mine)}})
        (proj / "g" / "cfg.txt").write_bytes(b"my own words")
        real = shellx_machines.MachinesMixin._machine_row
        monkeypatch.setattr(shellx_machines.MachinesMixin, "_machine_row", lambda self, m, f: dict(
            real(self, m, f), newer="1.1", can_get=True, transfer=True, update_why=""))
        entry = {"id": "m1", "name": "Sonic", "manufacturer": key, "added": "", "card": str(old), "size": 1,
                 "print": "p", "sidx": "", "label": "Sonic 1.0", "official": True, "address": "", "project": str(proj)}
        app = web_app(tmp_path, settings={"machines": [entry], "overnight_updates": True, "machine_code_watch": True,
                                          shellx_get.DIR_KEY: str(tmp_path / "down")})
        w = app.__enter__()
        made.append(app)
        assert until(lambda: w.state("shellx")["machines"]["rows"])
        return Maker(w, tmp_path, key, monkeypatch)
    yield make
    for app in made:
        app.__exit__(None, None, None)


@pytest.mark.parametrize("key", ["jjp", "bof", "ap", "spooky", "dp", "cgc"])
def test_a_night_moves_the_project_and_builds(night, key):
    n = night(key)
    row = n.night()
    assert row["ready"], n.o.state["tried"]
    ready = n.w.app._settings["machines"][0]["ready"]
    ws, = ready["workspaces"]
    assert ready["build"] == n.built[0] and open(ready["build"], "rb").read() == b"built"
    assert open(os.path.join(ws, "g", "cfg.txt"), "rb").read() == b"my own words"
    assert staged_changes.load(ws)["audio"] == {"g/a.ogg": str(n.tmp / "mine.ogg")}
    assert any("gone.ogg" in s for s in ready["left"])
    # the machine's own file is as it was, and still the machine's
    assert row["card"].endswith("sonic@1.0" + EXT[key]) and open(row["card"], "rb").read() == b"old" * 100


def test_a_build_there_already_keeps_its_file_and_the_new_one_its_name(night):
    n = night("bof")
    mfr = registry.get_manufacturer("bof")
    open(n.new, "wb").write(b"new")
    theirs = VF.port_jobs(mfr, str(n.tmp / "mine"), [n.new], str(n.tmp))[0]["output"]
    os.makedirs(os.path.dirname(theirs))
    open(theirs, "wb").write(b"theirs")
    n.night()
    assert open(theirs, "rb").read() == b"theirs"
    assert os.path.basename(n.built[0]) == os.path.basename(theirs) and n.built[0] != theirs


def test_a_file_that_is_no_newer_is_refused_once_not_asked_about(night, monkeypatch):
    n = night("jjp")
    n.new = str(n.tmp / "down" / "tron@1.1.iso")
    n.night()
    t = n.o.state["tried"]["m1"]
    assert t["state"] == rules.REFUSED and "Tron" in t["note"] and not n.built


# ---- a multi-boot --------------------------------------------------------------------------------------------
class Panel:
    _msg, _busy = "", False

    def __init__(self, key, paths):
        self._backend, self._loaded_card, self.did = BACKENDS[key], "old", []
        self._rows = [NS(path=p, members=None, keep=False) for p in paths]

    def replace_image(self, path, index):
        self.did.append((index, path))
        return True

    def update_card(self, after=None):
        self.did.append("written")
        after()
        return True


class Quiet:
    def __init__(self, refuse=False):
        self.said, self.jobs, self.failed, self.note, self.refuse = [], [], None, "", refuse

    def prepare(self, job):
        if self.refuse:
            raise UpdateRefused("There is already a project")
        self.jobs.append(job)

    def more(self, ws, lines):
        self.said += lines

    def fail(self, text, refused=False, **_k):
        self.failed = (text, refused)

    def stopped(self, results):
        return False

    def watch(self, panel):
        self.watched = True


def multi(monkeypatch, tmp_path, key, plan, jobs=(), state="ok", gone=False, refuse=False):
    from pinball_decryptor import app as A

    def asks(*a, **k):
        raise AssertionError("asked: %r" % (a,))
    for how in ("showwarning", "showinfo", "showerror", "askyesno", "askyesnocancel"):
        monkeypatch.setattr(A.messagebox, how, asks)
    paths = [str(tmp_path / "a"), str(tmp_path / "b")]
    for p in paths[1 if gone else 0:]:
        open(p, "wb").close()
    panel, quiet, done = Panel(key, paths), Quiet(refuse), []
    app = NS(window=NS(_is_running=lambda: False), msg_queue=NS(put=lambda m: None), _ask_on_ui=asks)
    app._run_update_jobs = lambda js, raw, label, after, more=False, quiet=None: after([(j, state, "why") for j in js])
    A.App._ask_file_multiboot(app, panel, "old", "new", "Alien 5.0", plan, {0: "A", 1: "B"}, ["a", "b"], list(jobs),
                              [i for i, k, _w in plan if k == "stock"], lambda *a: done.append(a), lambda fn: fn(), quiet)
    return panel, quiet, done


@pytest.mark.parametrize("key", ["jjp", "bof", "ap", "pb", "spooky", "dp"])
def test_a_multi_boot_is_updated_with_nobody_asked(monkeypatch, tmp_path, key):
    job = {"rows": [1], "output": "new-b", "project": "p"}
    panel, quiet, done = multi(monkeypatch, tmp_path, key, [(0, "stock", ""), (1, "project", "p")], [job])
    assert panel.did == [(0, "new"), (1, "new-b"), "written"] and done and quiet.jobs == [job] and quiet.watched
    assert quiet.failed is None and bool(quiet.note) == (key == "dp")


def test_what_stops_a_multi_boot_is_kept_for_the_morning(monkeypatch, tmp_path):
    plan = [(0, "keep", "x"), (1, "stock", "")]
    panel, quiet, done = multi(monkeypatch, tmp_path, "ap", plan, gone=True)
    assert not panel.did and quiet.failed[1] and "not on this computer" in quiet.failed[0]
    job = {"rows": [1], "output": "o", "project": "p"}
    panel, quiet, done = multi(monkeypatch, tmp_path, "jjp", [(1, "project", "p")], [job], refuse=True)
    assert not panel.did and quiet.failed == ("There is already a project", True)
    panel, quiet, done = multi(monkeypatch, tmp_path, "jjp", [(1, "project", "p")], [job], state="skipped")
    assert not panel.did and quiet.failed == ("why", True) and quiet.said == ["B is not updated: why"]


def test_a_multi_boot_is_copied_to_a_folder_of_its_own_under_its_own_name(tmp_path, monkeypatch):
    card = tmp_path / "dune.fun"
    card.write_bytes(b"multi" * 1000)
    drove, svc = [], NS(_sg_cancel=NS(is_set=lambda: False), _sg_set=lambda **k: None)
    run = NS(row={"card": str(card), "newer": "1.1", "shared_move": True, "noun": "update file"}, over=False,
             record={"partial": []}, fail=lambda *a, **k: drove.append(a))
    (tmp_path / "dune (1.1)").mkdir()
    me = NS(_svc=lambda: svc, save=lambda: None, free=lambda: True, _drive=lambda r: drove.append(r.copy), _media=None,
            app=NS(window=NS(ctx=NS(loop=NS(post=lambda fn, *a: fn(*a))))))
    run_module.OvernightRunner._copy(me, run)
    assert until(lambda: drove)
    assert drove == [str(tmp_path / "dune (1.1) (2)" / "dune.fun")] and open(drove[0], "rb").read() == b"multi" * 1000
    assert run.record["partial"] == [str(tmp_path / "dune (1.1) (2)")]


def test_a_multi_boot_nothing_can_be_swapped_into_is_left_alone(monkeypatch):
    monkeypatch.setattr(multi_games, "cached", lambda p, platform: {"titles": ["a", "b"]})
    assert multi_games.fixed("cgc", "x.img") and not multi_games.fixed("jjp", "x.iso")
    r = {"newer": "2.0", "multi_fixed": True, "project": "p"}
    assert "Multi-boot tab" in shellx_machines.update_why(r)


def test_no_password_prompt_at_night(monkeypatch):
    ex = executor.NativeExecutor()
    monkeypatch.setattr(ex, "root_route", lambda: "pkexec")
    monkeypatch.setattr(executor, "asks_nobody", True)
    with pytest.raises(executor.CommandError, match="nobody was there"):
        ex.run_root("true")


# ------------------------------------------------- Looney Tunes: a sound goes back too
def _sample(pcm, rate=22050):
    """A small AudioStreamWAV .sample as Godot 4 writes one (16-bit mono)."""
    import struct

    def text(s):
        b = s.encode() + b"\0"
        return struct.pack("<I", len(b)) + b
    names = ["data", "format", "mix_rate", "stereo"]
    pad = b"\0" * (-len(pcm) % 4)
    props = (struct.pack("<III", 0, 31, len(pcm)) + pcm + pad + struct.pack("<III", 1, 3, 1)
             + struct.pack("<III", 2, 3, rate) + struct.pack("<III", 3, 2, 0))
    head = b"RSRC" + struct.pack("<IIIII", 0, 0, 4, 1, 5) + text("AudioStreamWAV") + b"\0" * 64
    return (head + struct.pack("<I", len(names)) + b"".join(text(n) for n in names) + struct.pack("<I", 0)
            + struct.pack("<I", 1) + text("local://0") + struct.pack("<Q", 0) + text("AudioStreamWAV")
            + struct.pack("<I", len(names)) + props + b"RSRC")


def test_a_looney_sound_goes_back_into_the_pck(tmp_path):
    import wave

    from pinball_decryptor.plugins.spooky import godot as G
    from tests.test_pad2158_replace_images import _pck_binary, _pck_read
    old = _sample(b"\1\0" * 400)
    raw = tmp_path / "_pck_contents" / ".godot" / "imported"
    raw.mkdir(parents=True)
    (raw / "hi.wav-abc.sample").write_bytes(old)
    b = tmp_path / "game" / "main.x86_64"
    b.parent.mkdir()
    key = "res://.godot/imported/hi.wav-abc.sample"
    _pck_binary(b, [(key, old), ("res://x.txt", b"same")])
    audio = tmp_path / "_extracted_assets" / "audio"
    audio.mkdir(parents=True)
    with wave.open(str(audio / "hi.wav-abc.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(22050)
        w.writeframes(b"\7\0" * 100)
    assert G.apply_pck_texture_edits(str(tmp_path), str(b), [], sounds=["hi.wav-abc.wav"]) == 1
    got = _pck_read(b)
    assert b"\7\0" * 100 in got[key] and b"\1\0" * 9 not in got[key]
    assert got["res://x.txt"] == b"same"
    G.apply_pck_texture_edits(str(tmp_path), str(b), [])          # put back to stock: so is the game
    assert _pck_read(b)[key] == old
    with pytest.raises(ValueError, match="not a sound"):
        G.apply_pck_texture_edits(str(tmp_path), str(b), [], sounds=["nope.wav"])


@pytest.mark.parametrize("index, spike1, want", [
    ("primus-1_03_0.sidx", True, ("primus", "1.03.0")),         # the card's own record wins over the file's name
    ("", True, ("kiss_le", "1.40.0")),                          # the first Spike 1 card has none: its file name
    ("primus-1_03_0.sidx", False, None),                        # not a Spike 1 card
])
def test_a_spike1_card_says_its_own_build(monkeypatch, index, spike1, want):
    from pinball_decryptor.plugins.stern import formats, spike1_video_modes as S1
    monkeypatch.setattr(formats, "parse_mbr_partitions", lambda p: [])
    monkeypatch.setattr(formats, "is_spike1_card_parts", lambda parts: spike1)
    monkeypatch.setattr(formats, "is_spike1_early_parts", lambda parts: False)
    monkeypatch.setattr(S1, "_index_name", lambda p: index)
    assert S1.card_build("C:/cards/kiss_le-1_40_0.raw") == want
