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
