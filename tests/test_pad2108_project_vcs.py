"""PAD-2108: an extracted project folder comes ready for source control.

core.project_vcs writes the ignore file the project's pick asks for (Git by
default), keeps a user's own lines, and for "Git repository" makes the
repository with the media in LFS.  A repository folder is never an asset.
"""

import os
import shutil
import subprocess
import types
from pathlib import Path

import pytest

from pinball_decryptor.core import project_vcs as V

APP_PY = Path(__file__).resolve().parents[1] / "pinball_decryptor" / "app.py"
GIT = shutil.which("git")


def _project(tmp_path):
    p = tmp_path / "proj"
    for rel in ("audio/a.wav", "images/b.png", "build/card.img", "logs/project.log",
                ".write_cache/x.bin", ".orig/audio/a.wav", "modes/m/mode.json"):
        f = p / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    for name in (".checksums.md5", ".pinproj", ".hashcache.json", ".staged_changes.json",
                 ".extract_source.json", "stock.raw"):
        (p / name).write_text("{}", encoding="utf-8")
    return p


def test_names_match_the_modules_that_own_them():
    from pinball_decryptor.core import team_sync, video
    assert V.PROBE_CACHE == video.PROBE_CACHE_FILE
    assert V.TEAM_SYNC_STATE == team_sync.STATE_NAME


def test_git_block_leaves_out_app_state_only(tmp_path):
    text = V.block("git", str(tmp_path))
    lines = text.splitlines()
    assert lines[0] == V.BEGIN and lines[-1] == V.END
    for want in ("/build/", "/logs/", "/.write_cache/", "/.hashcache.json", "/.pinproj",
                 "/.extract_source.json", "/*.img", "/*.raw", "*.tmp", "Thumbs.db"):
        assert want in lines
    # the records an edit is measured against stay in the repository
    for kept in (".checksums.md5", ".staged_changes.json", ".orig", "modes", "card_files"):
        assert not any(kept in ln for ln in lines if not ln.startswith("#"))


def test_merge_keeps_user_lines_and_is_stable(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    gi = p / ".gitignore"
    gi.write_text("my-notes.txt\r\n", encoding="utf-8", newline="")
    V.apply(str(p), "git")
    first = gi.read_text(encoding="utf-8")
    assert first.startswith(V.BEGIN) and first.rstrip().endswith("my-notes.txt")
    # user edits after the block survive a rewrite, and a rewrite with nothing new is no write
    gi.write_text(first + "extra/\n", encoding="utf-8")
    mtime = gi.stat().st_mtime_ns
    V.apply(str(p), "git")
    assert gi.stat().st_mtime_ns == mtime
    assert gi.read_text(encoding="utf-8").count(V.BEGIN) == 1
    assert "extra/" in gi.read_text(encoding="utf-8")


def test_custom_build_folder_inside_the_project_is_ignored(tmp_path):
    from pinball_decryptor.core import project_file
    p = tmp_path / "proj"
    p.mkdir()
    project_file.save(project_file.anchor_path(str(p)), manufacturer_key="stern", paths={},
                      extract_options={}, build_dir=str(p / "out" / "cards"))
    assert "/out/cards/" in V.block("git", str(p)).splitlines()
    project_file.update_anchor(str(p), build_dir=str(tmp_path / "elsewhere"))
    assert not any("elsewhere" in ln for ln in V.block("git", str(p)).splitlines())


def test_other_tools_and_none(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    V.apply(str(p), "none")
    assert os.listdir(p) == []
    V.apply(str(p), "p4")
    assert "/build/" in (p / ".p4ignore").read_text(encoding="utf-8").splitlines()
    V.apply(str(p), "hg")
    hg = (p / ".hgignore").read_text(encoding="utf-8").splitlines()
    assert hg[1] == "syntax: rootglob" and "build/**" in hg and ".pinproj" in hg
    # a user's lines after the block keep Mercurial's own default syntax
    assert hg[hg.index(V.END) - 1] == "syntax: regexp"
    assert V.normalise("bogus") == V.DEFAULT == "git"
    assert not (p / ".git").exists()


@pytest.mark.skipif(GIT is None, reason="needs git")
def test_git_repository_ignores_only_app_state(tmp_path):
    p = _project(tmp_path)
    logs = []
    V.apply(str(p), "git_repo", lambda t, l: logs.append((t, l)))
    assert (p / ".git").is_dir()
    assert any("Made a Git repository" in t for t, _l in logs)

    def ignored(rel):
        return subprocess.run([GIT, "check-ignore", "-q", rel], cwd=p).returncode == 0

    for rel in ("build/card.img", "logs/project.log", ".write_cache/x.bin", ".pinproj",
                ".hashcache.json", ".extract_source.json", "stock.raw"):
        assert ignored(rel), rel
    for rel in ("audio/a.wav", "images/b.png", ".orig/audio/a.wav", ".checksums.md5",
                ".staged_changes.json", "modes/m/mode.json", ".gitignore"):
        assert not ignored(rel), rel
    if subprocess.run([GIT, "lfs", "version"], capture_output=True).returncode == 0:
        attrs = (p / ".gitattributes").read_text(encoding="utf-8")
        assert "*.wav filter=lfs diff=lfs merge=lfs -text" in attrs
    # a second pass makes no second repository and says nothing new
    logs.clear()
    V.apply(str(p), "git_repo", lambda t, l: logs.append((t, l)))
    assert logs == []


@pytest.mark.skipif(GIT is None, reason="needs git")
def test_project_inside_a_working_copy_gets_no_repository_of_its_own(tmp_path):
    subprocess.run([GIT, "init", "-q", str(tmp_path)], check=True)
    p = _project(tmp_path)
    logs = []
    V.apply(str(p), "git_repo", lambda t, l: logs.append(t))
    assert not (p / ".git").exists() and (p / ".gitignore").is_file()
    # said, not silent (PAD-2108 reopen)
    assert any("already inside the Git repository" in t for t in logs)


def test_the_two_git_picks_say_which_one_runs_git_init():
    labels = dict(V.CHOICES)
    assert ".gitignore only" in labels["git"] and "git init" not in labels["git"]
    assert "git init" in labels["git_repo"]


def test_no_git_on_the_pc_still_writes_the_ignore_file(tmp_path, monkeypatch):
    from pinball_decryptor.core import team_git
    monkeypatch.setattr(team_git, "git_exe", lambda: None)
    p = _project(tmp_path)
    logs = []
    V.apply(str(p), "git_repo", lambda t, l: logs.append((t, l)))
    assert (p / ".gitignore").is_file() and not (p / ".git").exists()
    assert any(l == "warning" and "isn't installed" in t for t, l in logs)


def test_a_repository_is_never_an_asset(tmp_path):
    from pinball_decryptor.core import checksums, project_bundle
    from pinball_decryptor.plugins.spooky.pipeline import WritePipeline as SpookyBase
    p = _project(tmp_path)
    (p / ".checksums.md5").unlink()
    (p / ".git" / "objects").mkdir(parents=True)
    (p / ".git" / "objects" / "ab12").write_bytes(b"blob")
    (p / ".gitignore").write_text("x\n", encoding="utf-8")
    assert {".git", ".hg", ".svn"} <= checksums.NON_ASSET_DIRS
    checksums.generate_checksums(str(p))
    base = checksums.read_checksums(str(p))
    assert "audio/a.wav" in base and not any(r.startswith(".git") for r in base)
    rels = [r for r, _p in project_bundle._project_files(str(p))]
    assert "audio/a.wav" in rels and not any(r.startswith(".git") for r in rels)
    # Spooky's Write change scan: no repository files, no build output as "added"
    (p / ".git" / "objects" / "cd34").write_bytes(b"blob")
    _changed, added, _removed = SpookyBase._scan_changes(types.SimpleNamespace(assets_dir=str(p)))
    assert not any(a.startswith((".git/", "build/", "logs/")) for a in added), added


def test_a_finished_extract_sets_the_folder_up():
    src = APP_PY.read_text(encoding="utf-8")
    i = src.index("write_extract_source(out_path, in_path)")
    assert "project_vcs.apply" in src[i:i + 800]


def test_extract_tab_pick_round_trips_and_applies(tmp_path):
    from tests.webui_harness import web_app
    from tests.test_webui_extract import _settle, _svc
    with web_app(tmp_path, mfr="stern") as w:
        svc = _svc(w)
        st = w.state("extract")
        assert st["vcs"] == "git"
        assert [c["value"] for c in st["vcs_choices"]] == [k for k, _l in V.CHOICES]
        proj = tmp_path / "out"
        proj.mkdir()
        w.call("ui.set", "extract", "output", str(proj))
        _settle(w)
        # opening a project shows its pick and writes nothing
        w.run(svc.set_extract_options, {"vcs": "hg"})
        _settle(w)
        assert w.state("extract")["vcs"] == "hg" and not (proj / ".hgignore").exists()
        assert w.run(svc.get_extract_options)["vcs"] == "hg"
        # a pick on a folder that is not extracted yet waits for its extract
        w.call("ui.set", "extract", "vcs", "p4")
        _settle(w)
        assert not (proj / ".p4ignore").exists()
        # a pick on an extracted project applies at once
        (proj / ".checksums.md5").write_text("", encoding="utf-8")
        w.call("ui.set", "extract", "vcs", "git")
        _settle(w)
        assert (proj / ".gitignore").read_text(encoding="utf-8").startswith(V.BEGIN)
        # a rebuild of the ticks (same maker again) keeps a pick made on screen
        w.call("ui.set", "extract", "vcs", "git_repo")
        _settle(w)
        w.run(svc.on_manufacturer, w.window.ctx.app._current_mfr)
        _settle(w)
        assert w.state("extract")["vcs"] == "git_repo"
        w.run(svc.set_extract_options, {})
        assert w.run(svc.get_extract_options)["vcs"] == "git"
