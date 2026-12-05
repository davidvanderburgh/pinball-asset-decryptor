"""The Service menu tab says why it could not read a project's settings (Simon, 2026-12-05: "Yes, add logging").

Once, just after a start, every setting on the tab showed "Not set up yet" - Music Mode on a project with 6 music
modes, Handicap - and nothing said why: the read's error was swallowed.  It now goes in the log, once per reason.
"""
from pinball_decryptor.plugins.stern import service_menu as SM
from pinball_decryptor.webui.tabs.svcmenu import ServiceMenuTab


def _tab(said):
    tab = object.__new__(ServiceMenuTab)
    tab.log = lambda text, level="info": said.append((text, level))
    return tab


def test_a_failed_read_is_logged_once_and_again_after_it_works(tmp_path, monkeypatch):
    said = []
    tab = _tab(said)
    real = SM.wanted

    def broken(project, honour_off=True):
        raise KeyError("rows")
    monkeypatch.setattr(SM, "wanted", broken)
    rows = tab._settings(str(tmp_path))
    assert rows and not any(r["on"] for r in rows)                  # still shown, as off
    tab._settings(str(tmp_path))
    assert len(said) == 1
    text, level = said[0]
    assert level == "warning" and "could not read this project's settings" in text and "KeyError" in text
    assert "test_svcmenu_read_log.py line" in text

    monkeypatch.setattr(SM, "wanted", real)
    tab._settings(str(tmp_path))                                    # works: nothing said
    assert len(said) == 1
    monkeypatch.setattr(SM, "wanted", broken)
    tab._settings(str(tmp_path))                                    # fails again later: said again
    assert len(said) == 2


def test_the_tab_follows_the_project_folder_itself():
    """Simon (2026-12-05): a project opened while the Service menu tab was shown kept the map of the project before
    until Read again - the window never calls on_project, so the tab watches the project folder as Modes does."""
    import types
    hooks = []
    var = types.SimpleNamespace(trace_add=lambda mode, fn: hooks.append((mode, fn)))
    tab = object.__new__(ServiceMenuTab)
    tab._modes = lambda: types.SimpleNamespace(_project_var=lambda: var)
    posted = []
    tab.ctx = types.SimpleNamespace(loop=types.SimpleNamespace(post=lambda fn, *a: posted.append(fn)))
    tab._follow_project()
    tab._follow_project()                                           # hooked once
    assert [m for m, _f in hooks] == ["write"]
    shown = []
    tab.shown = lambda: True
    tab.publish = lambda: shown.append(1)
    hooks[0][1]()
    assert posted and posted[0] == tab._project_moved
    posted[0]()
    assert shown == [1]
