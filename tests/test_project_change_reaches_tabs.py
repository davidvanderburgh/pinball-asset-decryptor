"""Every tab hears that the project changed (Simon, 2026-12-05).

A project opened while the Service menu tab was shown kept the map of the project before until Read again: the tabs'
on_project hook (Service menu, Play options, Attract, Lights, Network, Plugins, Color, Mod Pack, Video modes...) was
never called - nothing sent it. The window now follows the project folder and tells every tab once per change.
"""
from tests.webui_harness import web_app


def test_a_new_project_folder_reaches_every_tab_once(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    with web_app(tmp_path, mfr="stern") as w:
        w.drain()
        heard = []
        for ns in ("svcmenu", "playopts", "network"):
            svc = w.window.service(ns)
            monkeypatch.setattr(svc, "on_project", lambda folder, ns=ns: heard.append((ns, folder)))
        var = w.window.write_assets_var
        w.run(var.set, str(a))
        w.drain()
        assert sorted(heard) == sorted((ns, str(a)) for ns in ("svcmenu", "playopts", "network"))
        heard.clear()
        w.run(var.set, str(a))                       # the same folder again: nothing new to tell
        w.drain()
        assert heard == []
        w.run(var.set, str(b))
        w.drain()
        assert {f for _n, f in heard} == {str(b)} and len(heard) == 3


def test_the_modes_tab_reads_a_new_project_once(tmp_path, monkeypatch):
    """PR #68 review: the Modes tab follows the project folder itself, so the window's word must not read it again."""
    a = tmp_path / "a"
    a.mkdir()
    with web_app(tmp_path, mfr="stern") as w:
        w.drain()
        modes = w.window.service("modes")
        calls = []
        real = modes._on_project_changed
        monkeypatch.setattr(modes, "_on_project_changed", lambda: (calls.append(1), real()))
        w.run(w.window.write_assets_var.set, str(a))
        w.drain()
        assert modes._project_hooked is not None and len(calls) == 1
