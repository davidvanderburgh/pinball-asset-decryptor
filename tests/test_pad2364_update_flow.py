"""PAD-2364: Port + build and Update to a new version in the app, on a maker whose new version is a file of its own."""
import os
import types

import pytest

from pinball_decryptor.core import registry, version_file as VF
from tests.webui_harness import web_app


@pytest.fixture
def named(monkeypatch):
    """Files whose title and version is what their name says: ``game@1.2.iso``."""
    def identify(_mfr, path, project=""):
        game, _at, rest = os.path.basename(path or "").partition("@")
        ver = os.path.splitext(rest)[0]
        return {"game": game, "title": game.title(), "version": ver, "order": VF._numbers(ver)}
    monkeypatch.setattr(VF, "identify", identify)


def _maker(name=lambda original, n: n):
    return types.SimpleNamespace(key="jjp", display="Maker", patch_only=lambda p, a="": "", write_name_for=name,
                                 write_output_suffix="",
                                 force_write_ext=lambda n: n)


def test_two_versions_with_one_file_name_get_a_folder_each(tmp_path, monkeypatch):
    """Barrels of Fun calls every version of a game the same."""
    vers = iter(["1.1", "1.2"])
    monkeypatch.setattr(VF, "identify", lambda *a: {"game": "d", "title": "D", "version": next(vers), "order": ()})
    raws = []
    for d in "ab":
        (tmp_path / d).mkdir()
        (tmp_path / d / "dune.fun").write_bytes(d.encode())
        raws.append(str(tmp_path / d / "dune.fun"))
    jobs = VF.port_jobs(_maker(), str(tmp_path / "mine"), raws, str(tmp_path))
    assert len({j["workspace"] for j in jobs}) == len({j["output"] for j in jobs}) == 2
    assert [("1.1" in j["workspace"], "1.2" in j["workspace"]) for j in jobs] == [(True, False), (False, True)]


@pytest.mark.parametrize("key", ["jjp", "spooky", "pb", "bof", "ap", "dp", "cgc", "pedretti"])
def test_a_build_never_lands_on_the_makers_own_file(tmp_path, named, key):
    raw = tmp_path / "game@1.2.bin"
    raw.write_bytes(b"x")
    job = VF.port_jobs(registry.get_manufacturer(key), str(tmp_path / "mine"), [str(raw)], str(tmp_path))[0]
    assert os.path.normcase(job["output"]) != os.path.normcase(str(raw))


def test_a_build_keeps_the_name_the_machine_looks_for(tmp_path):
    """Barrels of Fun's updater takes dune.fun and no other name; version and project are on the folder."""
    raw = tmp_path / "dune.fun"
    raw.write_bytes(b"x")
    job = VF.port_jobs(registry.get_manufacturer("bof"), str(tmp_path / "mine"), [str(raw)], str(tmp_path))[0]
    assert os.path.basename(job["output"]) == "dune.fun"
    assert "mine" in os.path.basename(os.path.dirname(job["output"]))


def test_another_game_is_refused(tmp_path, named):
    for n in ("sonic@1.bin", "sonic@2.bin", "tron@2.bin"):
        (tmp_path / n).write_bytes(b"x")
    own, new, other = (str(tmp_path / n) for n in ("sonic@1.bin", "sonic@2.bin", "tron@2.bin"))
    assert VF.other_games(_maker(), "", own, [new]) == ""
    assert "Tron" in VF.other_games(_maker(), "", own, [new, other])


def _wait(w, done):
    import time
    for _ in range(600):
        w.drain()
        if done():
            return
        time.sleep(0.05)
    raise AssertionError("still running")


def test_update_moves_the_project_and_asks_about_what_is_left(tmp_path, monkeypatch, named):
    """From the row's button to the built file, with the maker's own Extract and Write stood in for."""
    from pinball_decryptor.core import checksums, staged_changes
    proj = tmp_path / "mine"

    def extract(folder, files):
        for rel, data in files.items():
            p = os.path.join(folder, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)
        checksums.generate_checksums(folder)

    extract(str(proj), {"g/a.ogg": b"A", "g/gone.ogg": b"G", "g/cfg.txt": b"stock"})
    mine = tmp_path / "mine.ogg"
    mine.write_bytes(b"MINE")
    staged_changes.save(str(proj), {"audio": {"g/a.ogg": str(mine), "g/gone.ogg": str(mine)}})
    (proj / "g" / "cfg.txt").write_bytes(b"my own words")
    old, new = tmp_path / "sonic@1.0.iso", tmp_path / "sonic@1.1.iso"
    old.write_bytes(b"old"), new.write_bytes(b"new")
    built = []

    class Pipe:
        def __init__(self, work, done):
            self.work, self.done = work, done

        def run(self):
            self.work()
            self.done(True, "done")

    with web_app(tmp_path, mfr="jjp") as w:
        mfr = type(w.app._current_mfr)
        monkeypatch.setattr(mfr, "make_extract_pipeline", lambda self, raw, ws, log, ph, pr, done, **kw: Pipe(
            lambda: extract(ws, {"g/a.ogg": b"A", "g/b.ogg": b"B", "g/cfg.txt": b"stock"}), done))
        monkeypatch.setattr(mfr, "make_write_pipeline", lambda self, raw, ws, out, log, ph, pr, done, **kw: Pipe(
            lambda: open(out, "wb").write(b"built"), done))
        monkeypatch.setattr(w.app, "_stage_pending_audio", lambda ws: (2, 2, []))
        w.answers.extend([str(new), "yes", "yes"])
        w.run(lambda: w.app._start_machine_update("m1", str(proj), str(old),
                                                  on_built=lambda *a, **k: built.append(a)))
        _wait(w, lambda: built or not w.app._port_active)
        said = "\n".join("%s\n%s" % (q.get("title"), q.get("message", "")) for q in w.asked)
        assert built, said
    out, ws, raw = built[0]
    assert raw == str(new) and open(out, "rb").read() == b"built"
    assert staged_changes.load(ws)["audio"] == {"g/a.ogg": str(mine)}
    assert open(os.path.join(ws, "g", "cfg.txt"), "rb").read() == b"my own words"
    assert "Update to Sonic 1.1?" in said and "gone.ogg" in said


def test_the_question_names_each_file_under_its_line():
    from pinball_decryptor.core import game_update
    _title, words = game_update.question({"carried": [], "clean": False, "modes": "", "left_out": [
        "Transfer: 1 picture replacement(s) NOT carried:", "    graphics/old.png: gone"]}, build=False)
    assert "\n  - 1 picture replacement(s) NOT carried:\n      graphics/old.png: gone\n" in words


def test_a_rig_takes_a_build_with_spaces_in_its_name():
    """The app names a moved build "<file> - <project>": a path cut at its spaces read as "not Python 2"."""
    import glob
    import os
    import re
    tools = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
    bad = []
    for path in glob.glob(os.path.join(tools, "*_emu", "run_game.sh")):
        with open(path, encoding="utf-8") as f:
            bad += ["%s: %s" % (path, line.strip()) for line in f
                    if re.search(r'find "\$(BUILD|G)".*\| xargs (?!-d|-0)', line)]
    assert not bad
