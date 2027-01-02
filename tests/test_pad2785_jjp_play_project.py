"""PAD-2785: the Jersey Jack emulator plays the open project over the original ISO.

Three parts: the layer the rig keeps (tools/jjp_emu/layer.py), the Write's own steps handing their files to it instead
of to an ISO (plugins/jjp/play_project.py), and the Emulate tab's Start.
"""

import importlib.util
import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import threading
import types

import pytest

from pinball_decryptor.core import lay_over
from pinball_decryptor.plugins.jjp import pipeline as P
from pinball_decryptor.plugins.jjp import play_project
from tests.webui_harness import web_app

EMU = pathlib.Path(__file__).resolve().parents[1] / "tools" / "jjp_emu"


# ------------------------------------------------------------------ the layer on the rig
@pytest.fixture
def rig(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("jjp_layer", EMU / "layer.py")
    layer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(layer)
    monkeypatch.setattr(os, "chown", lambda *a: None, raising=False)        # the rig is root, a test is not
    root = tmp_path / "root"
    for rel, data in {"jjpe/gen1/g/audio/a.wav": b"stock a", "jjpe/gen1/g/audio/b.wav": b"stock b",
                      "jjpe/gen1/g/video/c.webm": b"stock c", "etc/issue": b"stock"}.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    r = types.SimpleNamespace(layer=layer, root=root, kept=tmp_path / "edits0", n=0)

    def manifest(put=(), keep=(), **more):
        r.n += 1
        d = tmp_path / ("lay%d" % r.n)
        d.mkdir()
        rows = []
        for i, (rel, data, _key) in enumerate(put):
            (d / str(i)).write_bytes(data)
            rows.append([rel, str(i), None])
        (d / "manifest.json").write_text(json.dumps(
            {"version": 1, "put": rows, "keys": {rel: key for rel, _d, key in put}, "keep": dict(keep), **more}))
        return str(d)

    def run(what, *args):
        return layer.main([what, "--layer", str(r.kept), *args])

    def start(put=(), keep=()):
        """What watch.sh does; the exit code of its last step."""
        d = manifest(put, keep)
        rc = run("check", d)
        return run("apply", "--root", str(root), d) if rc == layer.TO_DO else rc

    r.manifest, r.run, r.start = manifest, run, start
    return r


def _tree(top):
    top = pathlib.Path(top)
    return {p.relative_to(top).as_posix(): p.read_bytes() for p in top.rglob("*") if p.is_file()}


A, B, C = "jjpe/gen1/g/audio/a.wav", "jjpe/gen1/g/audio/b.wav", "jjpe/gen1/g/video/c.webm"


def _have(rig, capsys):
    capsys.readouterr()
    assert rig.run("have") == 0
    return json.loads(capsys.readouterr().out)


def test_the_layer_holds_the_changed_files_and_the_game_stays(rig, capsys):
    before = _tree(rig.root)
    assert _have(rig, capsys) == {}
    assert rig.start([(A, b"mine a", "k1"), ("etc/issue", b"mine", "k2")]) == 0
    assert "2 edited files over the original game (2 new, 0 from before)" in capsys.readouterr().out
    assert _tree(rig.kept / "tree") == {A: b"mine a", "etc/issue": b"mine"}
    assert _have(rig, capsys) == {A: "k1", "etc/issue": "k2"}
    assert _tree(rig.root) == before
    assert not (rig.kept / "tmp").exists()


def test_a_later_start_only_lays_what_changed(rig, capsys):
    rig.start([(A, b"mine a", "k1"), (B, b"mine b", "k2")])
    there = os.stat(rig.kept / "tree" / A)
    capsys.readouterr()
    assert rig.start(keep={A: "k1", B: "k2"}) == 0
    assert capsys.readouterr().out == ""                    # nothing to do: the jail can stand
    assert rig.start([(B, b"mine b again", "k3")], {A: "k1"}) == 0
    assert "2 edited files over the original game (1 new, 1 from before)" in capsys.readouterr().out
    assert os.stat(rig.kept / "tree" / A).st_mtime_ns == there.st_mtime_ns
    assert _tree(rig.kept / "tree") == {A: b"mine a", B: b"mine b again"}


def test_an_edit_taken_back_gives_the_stock_file_back(rig, capsys):
    rig.start([(A, b"mine a", "k1"), (C, b"mine c", "k2")])
    assert rig.start(keep={A: "k1"}) == 0
    assert _tree(rig.kept / "tree") == {A: b"mine a"}
    assert not (rig.kept / "tree/jjpe/gen1/g/video").exists()
    assert rig.start() == 0                                 # no edits left at all
    assert _have(rig, capsys) == {}


def test_a_file_that_did_not_arrive_whole_is_made_again(rig, capsys):
    rig.start([(A, b"mine a", "k1"), (B, b"mine b", "k2")])
    (rig.kept / "tree" / A).write_bytes(b"min")
    assert _have(rig, capsys) == {B: "k2"}
    d = rig.manifest(keep={A: "k1", B: "k2"})
    assert rig.run("check", d) == rig.layer.FAILED          # never a half file in a game
    assert "Press Start again" in capsys.readouterr().err
    assert rig.start([(A, b"mine a", "k1")], {B: "k2"}) == 0
    assert _tree(rig.kept / "tree") == {A: b"mine a", B: b"mine b"}


def test_a_start_cut_off_halfway_claims_nothing_it_lacks(rig, capsys, monkeypatch):
    rig.start([(A, b"mine a", "k1"), (B, b"mine b", "k2")])
    real = rig.layer.put

    def cut(root, kept, at, src):
        if at == B:
            raise KeyboardInterrupt
        return real(root, kept, at, src)

    monkeypatch.setattr(rig.layer, "put", cut)
    with pytest.raises(KeyboardInterrupt):
        rig.start([(A, b"new a", "k3"), (B, b"new b", "k4")])
    assert _have(rig, capsys) == {}
    monkeypatch.setattr(rig.layer, "put", real)
    assert rig.start([(A, b"new a", "k3"), (B, b"new b", "k4")]) == 0
    assert _tree(rig.kept / "tree") == {A: b"new a", B: b"new b"}


def test_what_the_last_run_wrote_over_a_changed_file_goes(rig, tmp_path):
    rig.start([(A, b"mine a", "k1")])
    up = tmp_path / "up"
    for rel in (A, B, "jjpe/settings"):
        (up / rel).parent.mkdir(parents=True, exist_ok=True)
        (up / rel).write_bytes(b"the run's")
    assert rig.run("clear", "--up", str(up)) == 0
    assert sorted(_tree(up)) == sorted([B, "jjpe/settings"])


@pytest.mark.parametrize("bad", ["../x", "/etc/passwd", "a/../../b", ""])
def test_a_path_outside_the_game_is_refused(rig, bad):
    assert rig.start([(bad, b"x", "k")]) == rig.layer.FAILED
    assert not (rig.kept / "tree").exists() or _tree(rig.kept / "tree") == {}


@pytest.mark.parametrize("more", [{"tree": "t"}, {"remove": ["x"]}, {"version": 2}])
def test_a_list_it_does_not_know_is_refused(rig, more):
    assert rig.run("check", rig.manifest(**more)) == rig.layer.FAILED


def test_a_file_in_a_folder_the_game_lacks_is_said(rig, capsys):
    assert rig.start([("jjpe/none/x", b"x", "k"), (A, b"mine a", "k1")]) == 0
    assert "left out, the game has no folder for it: jjpe/none/x" in capsys.readouterr().out
    assert _tree(rig.kept / "tree") == {A: b"mine a"}


@pytest.mark.skipif(sys.platform == "win32", reason="Linux links, modes: the rig's side")
def test_links_and_modes_are_the_games_own(rig, capsys):
    (rig.root / "usr/bin").mkdir(parents=True)
    (rig.root / "usr/bin/tool").write_bytes(b"stock")
    os.chmod(rig.root / "usr/bin/tool", 0o755)
    os.chmod(rig.root / "usr", 0o711)
    os.symlink("usr/bin", rig.root / "bin")
    os.symlink("/../../..", rig.root / "out")               # its "/" is the game's, never this computer's
    assert rig.start([("bin/tool", b"mine", "k"), ("out/new", b"x", "k2")]) == 0
    tree = rig.kept / "tree"
    assert _tree(tree) == {"usr/bin/tool": b"mine", "new": b"x"}
    assert not (tree / "bin").exists()                      # a folder there would hide the link
    assert stat.S_IMODE(os.stat(tree / "usr/bin/tool").st_mode) == 0o755
    assert stat.S_IMODE(os.stat(tree / "usr").st_mode) == 0o711
    assert stat.S_IMODE(os.stat(tree / "new").st_mode) == 0o644
    assert _have(rig, capsys) == {"bin/tool": "k", "out/new": "k2"}


# ------------------------------------------------------------------ the scripts
def test_the_kept_game_is_never_the_folder_that_is_written():
    jail = (EMU / "jail.sh").read_text(encoding="utf-8")
    assert "lowerdir=$WANT,upperdir=$JJP_OVL/up" in jail
    watch = (EMU / "watch.sh").read_text(encoding="utf-8")
    assert watch.index("JJP_LAYER=\"\"") < watch.index("PAD_PROJECT:-")      # a start with no project has no layer


def test_the_scripts_are_linux_text_and_parse():
    bash = shutil.which("bash")
    for name in ("project.sh", "watch.sh", "jail.sh", "unjail.sh", "mount.sh", "padpath.sh", "display.sh",
                 "jjpcuse.sh", "dongle.sh"):
        data = (EMU / name).read_bytes().replace(b"\r\n", b"\n")
        if bash and sys.platform != "win32":                # on Windows that is WSL's, and it may be off
            assert subprocess.run([bash, "-n"], input=data, capture_output=True).returncode == 0, name


# ------------------------------------------------------------------ the Write's steps, for the emulator
def _pipe(tmp_path, have=()):
    assets = tmp_path / "project"
    assets.mkdir(exist_ok=True)
    changed = []
    for name in ("a.wav", "b.wav"):
        (assets / name).write_bytes(b"edit of " + name.encode())
        changed.append(("g/audio/" + name, str(assets / name)))
    (tmp_path / "game.iso").write_bytes(b"iso")
    (tmp_path / "fl.dat").write_bytes(b"list")
    pipe = P.StandaloneModPipeline.__new__(P.StandaloneModPipeline)
    pipe.__dict__.update(
        image_path=str(tmp_path / "game.iso"), fl_dat_path=str(tmp_path / "fl.dat"), assets_folder=str(assets),
        changed_files=changed, keep_full_length_paths=set(), lay_over=lay_over.LayOver(str(tmp_path / "lay")),
        said=[], made=[], _title_label="")
    os.makedirs(tmp_path / "lay", exist_ok=True)
    pipe.log = lambda text, level="info": pipe.said.append((level, text))
    pipe.lay_over.have = dict(have)
    return pipe


@pytest.fixture
def no_rig(monkeypatch):
    """The Write's encrypt step stood in for; where its files go is the pipeline's own."""
    monkeypatch.setattr(play_project, "_open_kept", lambda pipe, p: None)

    def encrypt(pipe):
        for rel, path in pipe.changed_files:
            pipe.log("a line for every step")
            with open(path, "rb") as f:
                pipe._debugfs_replace_file("/jjpe/gen1/" + rel, f.read()[::-1], {}, "0")
            pipe._note_laid(rel, "/jjpe/gen1/" + rel)
            pipe.made.append(rel)
    monkeypatch.setattr(P.StandaloneModPipeline, "_phase_encrypt_standalone", encrypt)


def test_a_first_start_makes_every_file_and_the_next_only_the_new_one(tmp_path, no_rig):
    one = _pipe(tmp_path)
    play_project._files(one, P)
    assert one.made == ["g/audio/a.wav", "g/audio/b.wav"] and one.said == []
    keys = one.lay_over.keys
    assert sorted(keys) == ["jjpe/gen1/g/audio/a.wav", "jjpe/gen1/g/audio/b.wav"] and all(keys.values())

    again = _pipe(tmp_path)                                 # the same project, its files dated the same from here
    for _rel, path in one.changed_files:
        os.utime(path, ns=(10**18, 10**18))
    keys = {"jjpe/gen1/" + r: k for r, k in play_project.file_keys(one).items()}
    again.lay_over.have = dict(keys)
    play_project._files(again, P)
    assert again.made == [] and again.lay_over.keeps == keys and again.lay_over.changed == 2

    third = _pipe(tmp_path)
    for name in ("a.wav", "b.wav"):
        os.utime(tmp_path / "project" / name, ns=(10**18, 10**18))
    (tmp_path / "project" / "b.wav").write_bytes(b"another sound")
    third.lay_over.have = dict(keys)
    play_project._files(third, P)
    assert third.made == ["g/audio/b.wav"] and list(third.lay_over.keeps) == ["jjpe/gen1/g/audio/a.wav"]
    assert len(third.changed_files) == 2 and third.lay_over.changed == 2


def test_the_key_is_everything_a_file_is_made_from(tmp_path):
    pipe = _pipe(tmp_path)
    rel = "g/audio/a.wav"
    seen = {play_project.file_keys(pipe)[rel]}
    pipe.keep_full_length_paths = {rel}                     # the tick box for a longer sound
    seen.add(play_project.file_keys(pipe)[rel])
    (tmp_path / "fl.dat").write_bytes(b"another list")      # another game version's file list
    seen.add(play_project.file_keys(pipe)[rel])
    (tmp_path / "game.iso").write_bytes(b"another iso")
    seen.add(play_project.file_keys(pipe)[rel])
    assert len(seen) == 4


def test_a_file_that_cannot_be_made_is_counted(tmp_path, no_rig, monkeypatch):
    def encrypt(pipe):
        pipe.log("a.wav did not convert", "error")
        pipe.lay_over.put("jjpe/gen1/g/audio/b.wav", b"b")
    monkeypatch.setattr(P.StandaloneModPipeline, "_phase_encrypt_standalone", encrypt)
    pipe = _pipe(tmp_path)
    play_project._files(pipe, P)
    assert pipe.said == [("error", "a.wav did not convert")]
    assert pipe.lay_over.changed == 1
    assert pipe.lay_over.notes == ["1 changed file is left out. The log says why."]


def test_the_emulators_copy_cannot_be_written(tmp_path):
    pipe = _pipe(tmp_path)
    for write in (lambda: pipe._debugfs_run("rm /x", writable=True),
                  lambda: pipe._debugfs_script_cmd(["rm /x"], writable=True)):
        with pytest.raises(P.CommandError):
            write()
    pipe._date, pipe._wsl_img = 0, "/x/sda3.raw"
    assert "debugfs -w" not in pipe._debugfs_script_cmd(["ls /"])


# ------------------------------------------------------------------ the Emulate tab
def _start(w, monkeypatch, job, rc=0):
    """Press Start with the rig stood in for; the commands it ran."""
    from pinball_decryptor.webui import rig as _rig
    svc = w.window.service("emulate_jjp")
    ran, done = [], threading.Event()

    def launch(cmd, timeout=1800):
        ran.append(" ".join(cmd))
        if "project.sh" in ran[-1] and not rc:
            (pathlib.Path(job.folder) / "have.json").write_text('{"x": "k"}')
        return rc, False
    monkeypatch.setattr(svc, "_project_job", lambda picked=None: job)
    monkeypatch.setattr(svc, "_project_env", lambda j: ["PAD_PROJECT=/lay"] if j else [])
    monkeypatch.setattr(svc, "_refuse_off", lambda: False)
    monkeypatch.setattr(svc, "_attach_dongle", lambda: True)
    monkeypatch.setattr(svc, "_run_launch", launch)
    monkeypatch.setattr(svc, "_learn_key", lambda *a: None)
    monkeypatch.setattr(svc, "_window_shown", lambda *a: True)
    monkeypatch.setattr(svc, "_project_end", lambda j: None)
    monkeypatch.setattr(svc, "_release", done.set)
    monkeypatch.setattr(_rig, "wsl_path", lambda p: "/mnt/" + str(p).replace("\\", "/").replace(":", "").lower())
    svc.jjp_emulate_iso_var.set("C:/picked/built.iso")
    svc._start_async()
    assert done.wait(20)
    w.drain()
    return svc, ran, "\n".join(e["text"] for e in w.window.log_history())


@pytest.fixture
def on_windows(monkeypatch):
    from pinball_decryptor.webui import emulate_jjp_core as jjp
    monkeypatch.setattr(jjp, "platform_ok", lambda: True)
    monkeypatch.setattr(jjp, "rig_available", lambda: True)


def _job(tmp_path):
    return types.SimpleNamespace(original="C:/isos/original.iso", folder=str(tmp_path),
                                 lay=types.SimpleNamespace(have={}))


def test_start_plays_the_original_with_the_projects_files(tmp_path, monkeypatch, on_windows):
    with web_app(tmp_path, mfr="jjp") as w:
        job = _job(tmp_path)
        _svc, ran, log = _start(w, monkeypatch, job)
        assert [("project.sh" in c, "watch.sh" in c) for c in ran] == [(True, False), (False, True)]
        assert "have.json" in ran[0] and "\\" not in ran[0].split("project.sh")[1]
        assert job.lay.have == {"x": "k"}
        assert "PAD_PROJECT=/lay" in ran[1] and "original.iso" in ran[1] and "built.iso" not in ran[1]
        assert "playing the original ISO plus your project's changes. Nothing is written to it." in log


def test_a_built_iso_and_a_try_it_start_as_before(tmp_path, monkeypatch, on_windows):
    with web_app(tmp_path, mfr="jjp") as w:
        svc, ran, log = _start(w, monkeypatch, None)
        assert len(ran) == 1 and "built.iso" in ran[0] and "PAD_PROJECT" not in ran[0]
        assert "project's changes" not in log
        svc._try_modes = ("C:/modes", "two modes")
        monkeypatch.setattr(svc, "_modes_env", lambda m: [])
        _svc, ran, log = _start(w, monkeypatch, _job(tmp_path))
        assert not any("PAD_PROJECT" in c or "project.sh" in c for c in ran)


def test_a_project_the_rig_cannot_lay_over_is_said(tmp_path, monkeypatch, on_windows):
    from pinball_decryptor.webui.emulate_project import PROJECT_EXIT, PROJECT_EXIT_TEXT
    with web_app(tmp_path, mfr="jjp") as w:
        _svc, ran, log = _start(w, monkeypatch, _job(tmp_path), rc=PROJECT_EXIT)
        assert len(ran) == 1 and PROJECT_EXIT_TEXT in log


def test_the_projects_modes_go_with_the_program_that_plays_them(tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service("emulate_jjp")
        lay = types.SimpleNamespace(modes_dir="m", modes_so="s")
        assert svc._project_modes_env(lay, lambda p: "/r/" + p) == ["JJP_MODS_SO=/r/s", "JJP_MODS_DIR=/r/m"]
        lay.modes_so = ""
        assert svc._project_modes_env(lay, str) == []
